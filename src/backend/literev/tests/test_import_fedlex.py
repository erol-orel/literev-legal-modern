"""``manage.py import_fedlex`` with patched HTTP and a fake Elasticsearch.

The command runs the real ``lr_fedlex.FedlexClient`` over a fake ``requests``
session that answers the SPARQL query and serves a small Akoma Ntoso file
(and its HTML rendering), so resolution, download, parsing, the HTML repair,
document building and the Elasticsearch writes are all exercised without
network. The fake cluster keeps indexes, aliases and documents, so the alias
swap and the refusals are checked on its state.
"""

from __future__ import annotations

import copy
import json

from dataclasses import dataclass, field
from io import StringIO
from typing import Any
from unittest import mock

import pytest

from django.core.management import call_command
from django.core.management.base import CommandError

from literev.libs import statutes as statutes_lib
from lr_fedlex import (
    MAPPING_VERSION,
    FedlexAct,
    FedlexClient,
    find_act,
    index_mapping,
)

COMMAND = "literev.management.commands.import_fedlex"
ALIAS = "fedlex_articles"
FILE_URL = (
    "https://fedlex.data.admin.ch/filestore/fedlex.data.admin.ch/eli/cc/"
    "2010/267/20250401/fr/xml/fedlex-data-admin-ch-eli-cc-2010-267-"
    "20250401-fr-xml-4.xml"
)
HTML_URL = FILE_URL.replace("/xml/", "/html/").replace(
    "-xml-4.xml", "-html-4.html"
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
<paragraph eId="art_430/para"><content><p>L'autorité pénale peutréduire l'indemnité.</p></content></paragraph></article>
<article eId="art_431"><num><b>Art. 431</b><authorialNote><p>Abrogé par le ch. I</p></authorialNote></num></article>
</title></body></act></akomaNtoso>
""".encode()
HTML = """<html><body>
<article id="art_429"><h6>Art. 429</h6><div class="collapseable">
<p>Si le prévenu est acquitté, il a droit à:</p>
<dl><dt>c.</dt><dd>une réparation du tort moral.</dd></dl></div></article>
<article id="art_430"><h6>Art. 430</h6><div class="collapseable">
<p>L'autorité pénale peut réduire l'indemnité.</p></div></article>
</body></html>""".encode()


def _sparql_answer(
    *langs: str,
    version: str = "2025-04-01",
    valid_until: str = "2026-12-31",
    html: bool = False,
) -> bytes:
    codes = {"fr": "FRA", "de": "DEU", "it": "ITA"}
    formats = [("xml", FILE_URL)] + ([("html", HTML_URL)] if html else [])
    bindings = [
        {
            "act": {"value": "https://fedlex.data.admin.ch/eli/cc/2010/267"},
            "lang": {"value": codes[lang]},
            "validFrom": {"value": version},
            "validUntil": {"value": valid_until},
            "format": {"value": file_format},
            "url": {"value": url.replace("/fr/", f"/{lang}/")},
        }
        for lang in langs
        for file_format, url in formats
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

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        if method == "POST":
            return self.sparql
        if url in self.files:
            return FakeResponse(200, self.files[url])
        return FakeResponse(404)


def _session(*langs: str, html: bool = False, **sparql: Any) -> FakeSession:
    files = {FILE_URL.replace("/fr/", f"/{lang}/"): AKN for lang in langs}
    if html:
        files.update(
            {HTML_URL.replace("/fr/", f"/{lang}/"): HTML for lang in langs}
        )
    return FakeSession(
        FakeResponse(200, _sparql_answer(*langs, html=html, **sparql)), files
    )


@dataclass
class FakeIndex:
    mappings: dict[str, Any]
    docs: dict[str, dict[str, Any]] = field(default_factory=dict)


def _matches(
    query: dict[str, Any], doc_id: str, source: dict[str, Any]
) -> bool:
    """The ``bool`` queries the importer sends (term filters, ids)."""
    clauses = query["bool"]
    for clause in clauses.get("filter", []):
        ((name, value),) = clause["term"].items()
        if source.get(name) != value:
            return False
    for clause in clauses.get("must_not", []):
        if doc_id in clause["ids"]["values"]:
            return False
    return True


class FakeIndices:
    def __init__(self, cluster: FakeElasticsearch) -> None:
        self.cluster = cluster
        self.created: list[str] = []
        self.deleted: list[str] = []
        self.alias_actions: list[list[dict[str, Any]]] = []

    def exists_alias(self, *, name: str) -> bool:
        return name in self.cluster.aliases

    def get_alias(self, *, name: str) -> dict[str, Any]:
        return {
            index: {"aliases": {name: {}}}
            for index in self.cluster.aliases[name]
        }

    def exists(self, *, index: str) -> bool:
        return (
            index in self.cluster.index_store or index in self.cluster.aliases
        )

    def create(
        self, *, index: str, settings: Any, mappings: dict[str, Any]
    ) -> None:
        assert not self.exists(index=index), index
        self.cluster.index_store[index] = FakeIndex(copy.deepcopy(mappings))
        self.created.append(index)

    def delete(self, *, index: str) -> None:
        del self.cluster.index_store[index]
        for names in self.cluster.aliases.values():
            names.discard(index)
        self.deleted.append(index)

    def get_mapping(self, *, index: str) -> dict[str, Any]:
        return {
            name: {"mappings": self.cluster.index_store[name].mappings}
            for name in self.cluster.resolve(index)
        }

    def update_aliases(self, *, actions: list[dict[str, Any]]) -> None:
        self.alias_actions.append(actions)
        for action in actions:
            ((kind, spec),) = action.items()
            if kind == "remove_index":
                del self.cluster.index_store[spec["index"]]
                for names in self.cluster.aliases.values():
                    names.discard(spec["index"])
            elif kind == "remove":
                self.cluster.aliases[spec["alias"]].discard(spec["index"])
            else:
                assert spec["index"] in self.cluster.index_store
                self.cluster.aliases.setdefault(spec["alias"], set()).add(
                    spec["index"]
                )

    def refresh(self, *, index: str) -> None:
        self.cluster.resolve(index)


class FakeElasticsearch:
    def __init__(self) -> None:
        self.index_store: dict[str, FakeIndex] = {}
        self.aliases: dict[str, set[str]] = {}
        self.indices = FakeIndices(self)
        self.deleted_by_query: list[str] = []

    def resolve(self, name: str) -> list[str]:
        if name in self.aliases:
            return sorted(self.aliases[name])
        assert name in self.index_store, name
        return [name]

    def add_index(
        self,
        name: str,
        docs: list[dict[str, Any]] | None = None,
        *,
        alias: str | None = ALIAS,
        mapping_version: int = MAPPING_VERSION,
    ) -> None:
        mappings = copy.deepcopy(index_mapping()["mappings"])
        if mapping_version:
            mappings["_meta"]["lr_fedlex_mapping"] = mapping_version
        else:
            mappings.pop("_meta")
        self.index_store[name] = FakeIndex(
            mappings,
            {
                f"{doc['sr']}:{doc['lang']}:{doc['article']}": doc
                for doc in docs or []
            },
        )
        if alias:
            self.aliases.setdefault(alias, set()).add(name)

    def documents(self, name: str = ALIAS) -> dict[str, dict[str, Any]]:
        (index,) = self.resolve(name)
        return self.index_store[index].docs

    def _hits(
        self, index: str, query: dict[str, Any]
    ) -> list[tuple[str, Any]]:
        return [
            (doc_id, source)
            for name in self.resolve(index)
            for doc_id, source in self.index_store[name].docs.items()
            if _matches(query, doc_id, source)
        ]

    def search(
        self, *, index: str, query: dict[str, Any], **kw: Any
    ) -> dict[str, Any]:
        hits = sorted(
            self._hits(index, query),
            key=lambda hit: hit[1].get("version_date", ""),
            reverse=True,
        )
        return {
            "hits": {
                "total": {"value": len(hits), "relation": "eq"},
                "hits": [
                    {"_id": doc_id, "_source": source}
                    for doc_id, source in hits[: kw.get("size", 10)]
                ],
            }
        }

    def count(self, *, index: str, query: dict[str, Any]) -> dict[str, int]:
        return {"count": len(self._hits(index, query))}

    def delete_by_query(
        self, *, index: str, query: dict[str, Any], **kw: Any
    ) -> dict[str, int]:
        hits = self._hits(index, query)
        for name in self.resolve(index):
            for doc_id, _ in hits:
                self.index_store[name].docs.pop(doc_id, None)
        self.deleted_by_query.append(index)
        return {"deleted": len(hits)}


def _old_doc(
    article: str, version: str = "2025-04-01", lang: str = "fr"
) -> dict[str, Any]:
    return {
        "sr": "312.0",
        "lang": lang,
        "article": article,
        "version_date": version,
        "text": f"old {article}",
    }


def _run(
    session: FakeSession,
    es: FakeElasticsearch | None,
    *args: str,
    bulk_errors: list[Any] | None = None,
) -> tuple[str, str, mock.Mock]:
    def fake_bulk(
        client: FakeElasticsearch, actions: Any, **kwargs: Any
    ) -> tuple[int, list[Any]]:
        written = 0
        for action in actions:
            (name,) = client.resolve(action["_index"])
            client.index_store[name].docs[action["_id"]] = action["_source"]
            written += 1
        return written, list(bulk_errors or [])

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
    return out.getvalue(), err.getvalue(), es_factory


def test_dry_run_parses_without_touching_elasticsearch() -> None:
    out, _, es_factory = _run(
        _session("fr"), None, "--acts", "CPP", "--languages", "fr", "--dry-run"
    )
    es_factory.assert_not_called()
    assert (
        "CPP (SR 312.0) fr: would index 2 articles of version 2025-04-01 "
        "(valid until 2026-12-31; 1 repealed articles and 0 other provisions "
        "left out; 0 words repaired from the HTML)"
    ) in out
    assert "no HTML of this version to check the XML text" in out
    assert '"article": "429"' in out
    assert '"valid_until": "2026-12-31"' in out
    assert (
        "Would index 2 articles of 1 acts (fr) into 'fedlex_articles'." in out
    )


def test_first_import_creates_a_versioned_index_behind_the_alias() -> None:
    es = FakeElasticsearch()
    out, _, _ = _run(
        _session("fr", html=True),
        es,
        "--acts",
        "StPO",
        "--languages",
        "fr",
        "-v",
        "2",
    )
    (created,) = es.indices.created
    assert created.startswith("fedlex_articles-")
    assert es.aliases == {ALIAS: {created}}
    mappings = es.index_store[created].mappings
    assert mappings["dynamic"] == "strict"
    assert mappings["_meta"]["lr_fedlex_mapping"] == MAPPING_VERSION
    docs = es.documents()
    assert sorted(docs) == ["312.0:fr:429", "312.0:fr:430"]
    source = docs["312.0:fr:429"]
    assert source["act_abbr"] == "CPP"
    assert source["url"] == (
        "https://www.fedlex.admin.ch/eli/cc/2010/267/fr"
        "?version=20250401#art_429"
    )
    assert source["valid_until"] == "2026-12-31"
    assert source["heading_full"] == "Prétentions"
    assert source["paragraphs"][0]["letters"] == [
        ["c", "une réparation du tort moral."]
    ]
    assert "RO 2023" not in source["text"]
    # The glued word is split from the HTML of the same version.
    assert "peut réduire" in docs["312.0:fr:430"]["text"]
    assert (
        "CPP (SR 312.0) fr: repaired art_430: peutréduire -> peut réduire"
        in out
    )
    assert f"Created index '{created}'." in out
    assert "CPP (SR 312.0) fr: indexed 2 of 2 articles of version" in out
    # A fresh index has nothing stale to remove.
    assert es.deleted_by_query == []


def test_incremental_import_updates_in_place_and_removes_stale() -> None:
    es = FakeElasticsearch()
    es.add_index(
        "fedlex_articles-1",
        [
            _old_doc("429"),
            _old_doc("430"),
            _old_doc("431"),
            _old_doc("429", lang="de"),
        ],
    )
    out, _, _ = _run(
        _session("fr"), es, "--acts", "312.0", "--languages", "fr"
    )
    assert es.indices.created == []
    assert es.indices.alias_actions == []
    docs = es.documents()
    # Updated in place, the repealed 431 removed, German untouched.
    assert sorted(docs) == ["312.0:de:429", "312.0:fr:429", "312.0:fr:430"]
    assert docs["312.0:fr:429"]["heading"] == "Prétentions"
    assert docs["312.0:de:429"]["text"] == "old 429"
    assert es.deleted_by_query == ["fedlex_articles-1"]
    assert "removed 1 stale" in out


def test_custom_index_alias() -> None:
    es = FakeElasticsearch()
    es.add_index("statutes_test-1", [], alias="statutes_test")
    _run(
        _session("fr"),
        es,
        "--acts",
        "CPP",
        "--languages",
        "fr",
        "--index",
        "statutes_test",
    )
    assert sorted(es.documents("statutes_test")) == [
        "312.0:fr:429",
        "312.0:fr:430",
    ]


def test_incremental_import_checks_the_mapping_version() -> None:
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", [], mapping_version=0)
    with pytest.raises(CommandError, match="mapping version 0, the code"):
        _run(_session("fr"), es, "--acts", "CPP", "--languages", "fr")
    assert es.documents() == {}


def test_recreate_cannot_be_combined_with_acts() -> None:
    es = FakeElasticsearch()
    with pytest.raises(CommandError, match="cannot be combined with --acts"):
        _run(_session("fr"), es, "--acts", "CPP", "--recreate")
    assert es.indices.created == []


def _cpp_only(names: Any) -> list[FedlexAct]:
    """Stands in for the whole catalogue in --recreate runs."""
    act = find_act("CPP")
    assert act is not None
    return [act]


def test_recreate_swaps_the_alias_when_every_act_imported() -> None:
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", [_old_doc("1")])
    with mock.patch(f"{COMMAND}.resolve_acts", _cpp_only):
        out, _, _ = _run(_session("fr"), es, "--languages", "fr", "--recreate")
    (created,) = es.indices.created
    assert es.aliases == {ALIAS: {created}}
    assert "fedlex_articles-1" not in es.index_store
    assert sorted(es.documents()) == ["312.0:fr:429", "312.0:fr:430"]
    (actions,) = es.indices.alias_actions
    # Dropping the previous version and moving the alias is one atomic step.
    assert actions == [
        {"remove_index": {"index": "fedlex_articles-1"}},
        {"add": {"index": created, "alias": ALIAS}},
    ]
    assert f"Alias '{ALIAS}' now points to '{created}'." in out


def test_recreate_refuses_an_alias_over_indexes_it_did_not_version() -> None:
    es = FakeElasticsearch()
    es.add_index("statutes_manual", [_old_doc("1")])
    with (
        mock.patch(f"{COMMAND}.resolve_acts", _cpp_only),
        pytest.raises(CommandError, match="statutes_manual"),
    ):
        _run(_session("fr"), es, "--languages", "fr", "--recreate")
    assert es.indices.created == []
    assert es.aliases == {ALIAS: {"statutes_manual"}}


def test_recreate_replaces_a_legacy_concrete_index() -> None:
    es = FakeElasticsearch()
    es.add_index(ALIAS, [_old_doc("1")], alias=None, mapping_version=0)
    with mock.patch(f"{COMMAND}.resolve_acts", _cpp_only):
        _run(_session("fr"), es, "--languages", "fr", "--recreate")
    (created,) = es.indices.created
    (actions,) = es.indices.alias_actions
    # Removing the concrete index and adding the alias is one atomic step.
    assert actions == [
        {"remove_index": {"index": ALIAS}},
        {"add": {"index": created, "alias": ALIAS}},
    ]
    assert set(es.index_store) == {created}
    assert sorted(es.documents()) == ["312.0:fr:429", "312.0:fr:430"]


def test_incremental_import_into_a_legacy_index_asks_for_a_rebuild() -> None:
    es = FakeElasticsearch()
    es.add_index(ALIAS, [], alias=None, mapping_version=0)
    with pytest.raises(CommandError, match="--recreate"):
        _run(_session("fr"), es, "--acts", "CPP", "--languages", "fr")


def test_failed_recreate_keeps_the_previous_index() -> None:
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", [_old_doc("1")])
    with (
        mock.patch(f"{COMMAND}.resolve_acts", _cpp_only),
        pytest.raises(CommandError, match="still serves the previous index"),
    ):
        # German is not published: one import fails.
        _run(_session("fr"), es, "--languages", "fr,de", "--recreate")
    (created,) = es.indices.created
    assert es.indices.deleted == [created]
    assert es.aliases == {ALIAS: {"fedlex_articles-1"}}
    assert list(es.documents()) == ["312.0:fr:1"]


def test_recreate_interrupted_by_an_error_drops_the_new_index() -> None:
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", [_old_doc("1")])
    with (
        mock.patch(f"{COMMAND}.resolve_acts", _cpp_only),
        mock.patch(
            f"{COMMAND}.index_act_import", side_effect=RuntimeError("boom")
        ),
        pytest.raises(RuntimeError, match="boom"),
    ):
        _run(_session("fr"), es, "--languages", "fr", "--recreate")
    (created,) = es.indices.created
    assert es.indices.deleted == [created]
    assert es.aliases == {ALIAS: {"fedlex_articles-1"}}


def test_large_drop_in_articles_is_refused() -> None:
    es = FakeElasticsearch()
    # 40 indexed articles; the new version keeps 2: a partial parse.
    old = [_old_doc(str(n)) for n in range(400, 440)]
    es.add_index("fedlex_articles-1", old)
    with pytest.raises(CommandError, match="1 import\\(s\\) failed") as raised:
        _run(_session("fr"), es, "--acts", "CPP", "--languages", "fr")
    assert "would remove 38 of 40 indexed articles" in str(raised.value)
    assert es.deleted_by_query == []
    assert sorted(es.documents()) == sorted(
        f"312.0:fr:{n}" for n in range(400, 440)
    )


def test_older_version_is_refused() -> None:
    es = FakeElasticsearch()
    es.add_index(
        "fedlex_articles-1",
        [_old_doc("429", "2026-01-01"), _old_doc("430", "2026-01-01")],
    )
    with pytest.raises(CommandError) as raised:
        _run(_session("fr"), es, "--acts", "CPP", "--languages", "fr")
    assert "older than the indexed version 2026-01-01" in str(raised.value)
    assert es.documents()["312.0:fr:429"]["text"] == "old 429"


def test_failures_are_reported_and_fail_the_command() -> None:
    session = FakeSession(FakeResponse(200, _sparql_answer("fr")), {})
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", [_old_doc("429")])
    with pytest.raises(CommandError, match="2 import\\(s\\) failed"):
        _run(session, es, "--acts", "CPP", "--languages", "fr,de")
    assert es.deleted_by_query == []
    assert list(es.documents()) == ["312.0:fr:429"]


def test_bulk_errors_keep_the_previous_documents() -> None:
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", [_old_doc("429"), _old_doc("428")])
    with pytest.raises(CommandError, match="bulk errors"):
        _run(
            _session("fr"),
            es,
            "--acts",
            "CPP",
            "--languages",
            "fr",
            bulk_errors=[{"index": {"error": "mapper_parsing_exception"}}],
        )
    assert es.deleted_by_query == []
    assert "312.0:fr:428" in es.documents()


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
