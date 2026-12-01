"""``manage.py import_fedlex`` with patched HTTP and a fake Elasticsearch.

The command runs the real ``lr_fedlex.FedlexClient`` over a fake ``requests``
session that answers the SPARQL query and serves a small Akoma Ntoso file,
so resolution, download, parsing, document building and the Elasticsearch
writes are all exercised without network.
"""

from __future__ import annotations

import json

from dataclasses import dataclass
from io import StringIO
from typing import Any
from unittest import mock

import pytest

from django.core.management import call_command
from django.core.management.base import CommandError

from literev.libs import statutes as statutes_lib
from lr_fedlex import FedlexClient

COMMAND = "literev.management.commands.import_fedlex"
FILE_URL = (
    "https://fedlex.data.admin.ch/filestore/fedlex.data.admin.ch/eli/cc/"
    "2010/267/20250401/fr/xml/fedlex-data-admin-ch-eli-cc-2010-267-"
    "20250401-fr-xml-4.xml"
)
AKN = """<?xml version="1.0" encoding="UTF-8"?>
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
<act name="publicLaw"><meta><identification source="#ch.bk">
<FRBRWork><FRBRuri value="https://fedlex.data.admin.ch/eli/cc/2010/267/20250401"/>
<FRBRnumber value="312.0"/>
<FRBRname xml:lang="fr" value="Code de procédure pénale suisse" shortForm="CPP"/>
</FRBRWork>
<FRBRExpression><FRBRdate date="2025-04-01" name="jolux:dateApplicability"/>
<FRBRlanguage language="fr"/></FRBRExpression>
</identification></meta>
<body><title eId="tit_10"><num>Titre 10</num><heading>Frais</heading>
<article eId="art_429"><num><b>Art. 429</b></num><heading>Prétentions</heading>
<paragraph eId="art_429/para_1"><num>1</num><content><blockList>
<listIntroduction>Si le prévenu est acquitté, il a droit à:</listIntroduction>
<item><num>c. </num><p>une réparation du tort moral.<authorialNote><p>RO 2023 468</p></authorialNote></p></item>
</blockList></content></paragraph></article>
<article eId="art_430"><num><b>Art. 430</b></num><heading>Réduction</heading>
<paragraph eId="art_430/para"><content><p>L'autorité pénale peut réduire l'indemnité.</p></content></paragraph></article>
<article eId="art_431"><num><b>Art. 431</b><authorialNote><p>Abrogé par le ch. I</p></authorialNote></num></article>
</title></body></act></akomaNtoso>
""".encode()


def _sparql_answer(*langs: str) -> bytes:
    codes = {"fr": "FRA", "de": "DEU", "it": "ITA"}
    bindings = [
        {
            "act": {"value": "https://fedlex.data.admin.ch/eli/cc/2010/267"},
            "lang": {"value": codes[lang]},
            "validFrom": {"value": "2025-04-01"},
            "format": {"value": "xml"},
            "url": {"value": FILE_URL.replace("/fr/", f"/{lang}/")},
        }
        for lang in langs
    ]
    return json.dumps({"results": {"bindings": bindings}}).encode()


@dataclass
class FakeResponse:
    status_code: int
    content: bytes = b""


class FakeSession:
    def __init__(self, sparql: FakeResponse, files: dict[str, bytes]) -> None:
        self.sparql = sparql
        self.files = files
        self.calls: list[tuple[str, str]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((method, url))
        if method == "POST":
            return self.sparql
        if url in self.files:
            return FakeResponse(200, self.files[url])
        return FakeResponse(404)


class FakeIndices:
    def __init__(self, exists: bool) -> None:
        self.present = exists
        self.created: list[dict[str, Any]] = []
        self.deleted: list[str] = []
        self.refreshed: list[str] = []

    def exists(self, *, index: str) -> bool:
        return self.present

    def create(self, *, index: str, **body: Any) -> None:
        self.present = True
        self.created.append({"index": index, **body})

    def delete(self, *, index: str) -> None:
        self.present = False
        self.deleted.append(index)

    def refresh(self, *, index: str) -> None:
        self.refreshed.append(index)


class FakeElasticsearch:
    def __init__(self, exists: bool = False) -> None:
        self.indices = FakeIndices(exists)
        self.deleted_by_query: list[dict[str, Any]] = []

    def delete_by_query(
        self, *, index: str, query: dict[str, Any], **kw: Any
    ) -> dict[str, int]:
        self.deleted_by_query.append({"index": index, "query": query, **kw})
        return {"deleted": 2}


def _run(
    session: FakeSession,
    es: FakeElasticsearch | None,
    *args: str,
    bulk_result: tuple[int, list[Any]] | None = None,
) -> tuple[str, str, list[dict[str, Any]], mock.Mock]:
    written: list[dict[str, Any]] = []

    def fake_bulk(
        client: Any, actions: Any, **kwargs: Any
    ) -> tuple[int, list[Any]]:
        written.extend(actions)
        return bulk_result or (len(written), [])

    out, err = StringIO(), StringIO()
    es_factory = mock.Mock(return_value=es)
    with (
        mock.patch(
            f"{COMMAND}.FedlexClient",
            lambda: FedlexClient(session=session, sleep=lambda _: None),  # type: ignore[arg-type]
        ),
        mock.patch(f"{COMMAND}.elasticsearch_client", es_factory),
        mock.patch.object(statutes_lib, "bulk", fake_bulk),
    ):
        call_command("import_fedlex", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue(), written, es_factory


def _session(*langs: str) -> FakeSession:
    return FakeSession(
        FakeResponse(200, _sparql_answer(*langs)),
        {FILE_URL.replace("/fr/", f"/{lang}/"): AKN for lang in langs},
    )


def test_dry_run_parses_without_touching_elasticsearch() -> None:
    out, _, written, es_factory = _run(
        _session("fr"), None, "--acts", "CPP", "--languages", "fr", "--dry-run"
    )
    es_factory.assert_not_called()
    assert written == []
    assert (
        "CPP (SR 312.0) fr: would index 2 articles of version 2025-04-01 "
        "(1 repealed articles and 0 other provisions left out)"
    ) in out
    assert '"article": "429"' in out
    assert (
        "Would index 2 articles of 1 acts (fr) into 'fedlex_articles'." in out
    )


def test_import_creates_the_index_and_writes_stable_ids() -> None:
    es = FakeElasticsearch(exists=False)
    out, _, written, _ = _run(
        _session("fr"), es, "--acts", "StPO", "--languages", "fr"
    )
    assert es.indices.created[0]["index"] == "fedlex_articles"
    assert es.indices.created[0]["mappings"]["dynamic"] == "strict"
    assert [action["_id"] for action in written] == [
        "312.0:fr:429",
        "312.0:fr:430",
    ]
    source = written[0]["_source"]
    assert source["act_abbr"] == "CPP"
    assert (
        source["url"]
        == "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429"
    )
    assert source["paragraphs"][0]["letters"] == [
        ["c", "une réparation du tort moral."]
    ]
    assert "RO 2023" not in source["text"]
    stale = es.deleted_by_query[0]
    assert stale["query"]["bool"]["must_not"] == [
        {"ids": {"values": ["312.0:fr:429", "312.0:fr:430"]}}
    ]
    assert es.indices.refreshed == ["fedlex_articles"]
    assert "Created index 'fedlex_articles'." in out
    assert "CPP (SR 312.0) fr: indexed 2 of 2 articles of version" in out
    assert "removed 2 stale" in out


def test_rerun_keeps_the_index_and_custom_index_name() -> None:
    es = FakeElasticsearch(exists=True)
    _, _, written, _ = _run(
        _session("fr"),
        es,
        "--acts",
        "312.0",
        "--languages",
        "fr",
        "--index",
        "statutes_test",
    )
    assert es.indices.created == []
    assert written[0]["_index"] == "statutes_test"
    assert es.indices.refreshed == ["statutes_test"]


def test_recreate_drops_the_index_first() -> None:
    es = FakeElasticsearch(exists=True)
    _run(
        _session("fr"), es, "--acts", "CPP", "--languages", "fr", "--recreate"
    )
    assert es.indices.deleted == ["fedlex_articles"]
    assert len(es.indices.created) == 1


def test_failures_are_reported_and_fail_the_command() -> None:
    session = FakeSession(FakeResponse(200, _sparql_answer("fr")), {})
    es = FakeElasticsearch(exists=True)
    with pytest.raises(CommandError, match="2 import\\(s\\) failed"):
        _run(session, es, "--acts", "CPP", "--languages", "fr,de")
    assert es.deleted_by_query == []


def test_bulk_errors_keep_the_previous_documents() -> None:
    es = FakeElasticsearch(exists=True)
    with pytest.raises(CommandError, match="bulk errors"):
        _run(
            _session("fr"),
            es,
            "--acts",
            "CPP",
            "--languages",
            "fr",
            bulk_result=(
                1,
                [{"index": {"error": "mapper_parsing_exception"}}],
            ),
        )
    assert es.deleted_by_query == []


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("--acts", "CPP,LPAC"), "not in the Fedlex catalogue: LPAC"),
        (("--languages", "fr,en"), "--languages must list some of"),
        (("--languages", ""), "--languages must list some of"),
    ],
)
def test_invalid_arguments(args: tuple[str, ...], message: str) -> None:
    with pytest.raises(CommandError, match=message):
        call_command("import_fedlex", *args, "--dry-run", stdout=StringIO())
