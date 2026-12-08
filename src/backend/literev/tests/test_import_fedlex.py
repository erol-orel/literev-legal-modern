"""``manage.py import_fedlex`` with patched HTTP and a fake Elasticsearch.

The command runs the real ``lr_fedlex.FedlexClient`` over a fake ``requests``
session that answers the SPARQL query and serves a small Akoma Ntoso file
(and its HTML rendering), so resolution, download, parsing, the HTML repair,
document building and the Elasticsearch writes are all exercised without
network. The fake cluster keeps indexes, aliases and documents, and answers
the composite aggregation of the indexed versions, so the alias swap, the
refusals, the skipping of settled versions and the pruning are checked on
its state.
"""

from __future__ import annotations

import copy
import fnmatch
import json

from dataclasses import dataclass, field
from io import StringIO
from pathlib import Path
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
    act_entry,
    find_act,
    index_mapping,
    use_catalogue_file,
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
#: Fields of the composite aggregation of ``lr_fedlex.indexed_versions``.
VERSION_KEY = (
    "sr",
    "lang",
    "version_date",
    "valid_until",
    "version_articles",
    "act_entry",
)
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
        self.queries = 0
        self.downloads: list[str] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        if method == "POST":
            self.queries += 1
            return self.sparql
        self.downloads.append(url)
        if url in self.files:
            return FakeResponse(200, self.files[url])
        return FakeResponse(404)


def _akn(lang: str) -> bytes:
    """The French test file, declared in ``lang``."""
    return AKN.replace(
        b'<FRBRlanguage language="fr"/>',
        f'<FRBRlanguage language="{lang}"/>'.encode(),
    )


def _session(*langs: str, html: bool = False, **sparql: Any) -> FakeSession:
    files = {
        FILE_URL.replace("/fr/", f"/{lang}/"): _akn(lang) for lang in langs
    }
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
    """The queries the importer sends (term filters, ids, SR lists)."""
    if "terms" in query:
        ((name, values),) = query["terms"].items()
        return source.get(name) in values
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

    def get(self, *, index: str) -> dict[str, Any]:
        return {
            name: {}
            for name in self.cluster.index_store
            if fnmatch.fnmatchcase(name, index)
        }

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

    def _versions(self, index: str) -> dict[str, Any]:
        """One composite-aggregation page holding every bucket."""
        counts: dict[tuple[Any, ...], int] = {}
        for name in self.resolve(index):
            for source in self.index_store[name].docs.values():
                key = tuple(source.get(field) or None for field in VERSION_KEY)
                counts[key] = counts.get(key, 0) + 1
        buckets = [
            {"key": dict(zip(VERSION_KEY, key, strict=True)), "doc_count": n}
            for key, n in sorted(counts.items(), key=str)
        ]
        return {"aggregations": {"versions": {"buckets": buckets}}}

    def search(
        self, *, index: str, query: dict[str, Any] | None = None, **kw: Any
    ) -> dict[str, Any]:
        if "aggs" in kw:
            return self._versions(index)
        assert query is not None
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
    article: str,
    version: str = "2025-04-01",
    lang: str = "fr",
    *,
    sr: str = "312.0",
    valid_until: str = "",
    version_articles: int = 0,
    entry: str = "",
) -> dict[str, Any]:
    return {
        "sr": sr,
        "lang": lang,
        "article": article,
        "version_date": version,
        "valid_until": valid_until,
        "version_articles": version_articles,
        "act_entry": entry,
        "text": f"old {article}",
    }


def _settled(
    lang: str = "fr",
    valid_until: str = "2026-12-31",
    articles: int = 2,
    entry: str | None = None,
) -> list[dict[str, Any]]:
    """CPP's current version (the one the fake Fedlex serves), whole, built
    from CPP's catalogue entry unless ``entry`` says otherwise."""
    cpp = find_act("CPP")
    assert cpp is not None
    return [
        _old_doc(
            article,
            lang=lang,
            valid_until=valid_until,
            version_articles=articles,
            entry=act_entry(cpp) if entry is None else entry,
        )
        for article in ("429", "430")
    ]


def _run(
    session: FakeSession,
    es: FakeElasticsearch | None,
    *args: str,
    bulk_errors: list[Any] | None = None,
    err: StringIO | None = None,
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

    out, err = StringIO(), err or StringIO()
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


def _cpp_only(names: Any, catalogue: Any = None) -> list[FedlexAct]:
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


def test_failed_recreate_keeps_the_previous_index_and_resumes() -> None:
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", [_old_doc("1")])
    with (
        mock.patch(f"{COMMAND}.resolve_acts", _cpp_only),
        pytest.raises(CommandError) as raised,
    ):
        # German is not published: a curated act failed.
        _run(_session("fr"), es, "--languages", "fr,de", "--recreate")
    message = str(raised.value)
    assert message.startswith(
        "curated act(s) failed: StPO (SR 312.0) de; 'fedlex_articles' still "
        "serves the previous index."
    )
    assert "`import_fedlex --recreate --resume`" in message
    (created,) = es.indices.created
    # The rebuild is kept for --resume; readers still get the old index.
    assert es.indices.deleted == []
    assert sorted(es.documents(created)) == ["312.0:fr:429", "312.0:fr:430"]
    assert es.aliases == {ALIAS: {"fedlex_articles-1"}}
    assert list(es.documents()) == ["312.0:fr:1"]

    # German is published now: the French text, already whole in the
    # rebuild, is not downloaded again.
    session = _session("fr", "de")
    with mock.patch(f"{COMMAND}.resolve_acts", _cpp_only):
        out, _, _ = _run(
            session, es, "--languages", "fr,de", "--recreate", "--resume"
        )
    assert es.indices.created == [created]
    assert f"Resuming index '{created}'." in out
    assert session.downloads == [FILE_URL.replace("/fr/", "/de/")]
    assert es.aliases == {ALIAS: {created}}
    assert "fedlex_articles-1" not in es.index_store
    assert sorted(es.documents()) == [
        "312.0:de:429",
        "312.0:de:430",
        "312.0:fr:429",
        "312.0:fr:430",
    ]
    assert "1 act versions imported, 1 up to date, 0 failed." in out


def test_recreate_with_a_write_error_keeps_the_new_index() -> None:
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", [_old_doc("1")])
    with (
        mock.patch(f"{COMMAND}.resolve_acts", _cpp_only),
        mock.patch(
            f"{COMMAND}.index_act_import", side_effect=RuntimeError("boom")
        ),
        pytest.raises(CommandError, match="still serves the previous index"),
    ):
        _run(_session("fr"), es, "--languages", "fr", "--recreate")
    (created,) = es.indices.created
    assert es.indices.deleted == []
    assert created in es.index_store
    assert es.aliases == {ALIAS: {"fedlex_articles-1"}}


def test_interrupted_recreate_keeps_the_new_index() -> None:
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", [_old_doc("1")])
    err = StringIO()
    with (
        mock.patch(f"{COMMAND}.resolve_acts", _cpp_only),
        mock.patch(
            f"{COMMAND}.index_act_import", side_effect=KeyboardInterrupt
        ),
        pytest.raises(KeyboardInterrupt),
    ):
        _run(_session("fr"), es, "--languages", "fr", "--recreate", err=err)
    (created,) = es.indices.created
    assert created in es.index_store
    assert es.aliases == {ALIAS: {"fedlex_articles-1"}}
    assert (
        f"Stopped; '{ALIAS}' still serves the previous index. '{created}' "
        "is kept: continue it with `import_fedlex --recreate --resume`."
    ) in err.getvalue()


def _ordinance(sr: str = "999.1") -> FedlexAct:
    """A generated act; the fake Fedlex serves it CPP's file (wrong SR)."""
    return FedlexAct(
        sr=sr,
        eli=f"eli/cc/2000/{sr}",
        abbreviations=(),
        titles=(("fr", "Ordonnance"),),
        kind="ordinance",
    )


def test_recreate_tolerates_a_few_failed_generated_acts() -> None:
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", [_old_doc("1")])
    acts = [*_cpp_only(None), _ordinance()]
    with (
        mock.patch(f"{COMMAND}.resolve_acts", return_value=acts),
        pytest.raises(CommandError) as raised,
    ):
        _run(_session("fr"), es, "--languages", "fr", "--recreate")
    # One of two imports failed: more than 5%, refused.
    assert str(raised.value).startswith(
        "1 of 2 imports failed, more than 5%; 'fedlex_articles' still serves"
    )
    assert es.aliases == {ALIAS: {"fedlex_articles-1"}}
    first = es.indices.created[0]

    with (
        mock.patch(f"{COMMAND}.resolve_acts", return_value=acts),
        pytest.raises(CommandError) as raised,
    ):
        _run(
            _session("fr"),
            es,
            "--languages",
            "fr",
            "--recreate",
            "--max-failures",
            "50",
        )
    # The unfinished rebuild of the first run was deleted, the new one
    # swapped in, and the failure still fails the command.
    (_, created) = es.indices.created
    assert es.indices.deleted == [first]
    assert es.aliases == {ALIAS: {created}}
    assert str(raised.value) == (
        "1 import(s) failed:\nSR 999.1 fr: file is SR 312.0, expected 999.1"
    )


def test_resume_needs_an_unfinished_rebuild() -> None:
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", [_old_doc("1")])
    with pytest.raises(CommandError, match="no unfinished rebuild"):
        _run(_session("fr"), es, "--recreate", "--resume")
    assert es.indices.created == []


def test_settled_versions_are_not_downloaded_again() -> None:
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", _settled())
    session = _session("fr")
    out, _, _ = _run(
        session, es, "--acts", "CPP", "--languages", "fr", "-v", "2"
    )
    assert session.queries == 1
    assert session.downloads == []
    assert "CPP (SR 312.0) fr: version 2025-04-01 is up to date" in out
    assert "0 act versions imported, 1 up to date, 0 failed." in out
    assert es.documents()["312.0:fr:429"]["text"] == "old 429"

    # --force downloads it again.
    _run(session, es, "--acts", "CPP", "--languages", "fr", "--force")
    assert session.downloads == [FILE_URL]
    assert es.documents()["312.0:fr:429"]["heading"] == "Prétentions"


@pytest.mark.parametrize(
    "docs",
    [
        # An import stopped after one of the two articles.
        _settled()[:1],
        # Indexed before documents recorded their version's article count.
        [_old_doc("429"), _old_doc("430")],
        # The end date changed on Fedlex since the import.
        _settled(valid_until=""),
        # The catalogue entry changed (a new catalogue renamed the act).
        _settled(entry="0123456789abcdef"),
    ],
)
def test_unsettled_versions_are_imported_again(
    docs: list[dict[str, Any]],
) -> None:
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", docs)
    session = _session("fr")
    out, _, _ = _run(session, es, "--acts", "CPP", "--languages", "fr")
    assert session.downloads == [FILE_URL]
    assert {doc["version_articles"] for doc in es.documents().values()} == {2}
    assert "1 act versions imported, 0 up to date, 0 failed." in out


def test_stale_imports_only_what_is_due() -> None:
    es = FakeElasticsearch()
    # French current and whole; German expired; Italian missing.
    es.add_index(
        "fedlex_articles-1",
        _settled() + _settled("de", valid_until="2020-01-01"),
    )
    session = _session("de", "it")
    out, _, _ = _run(session, es, "--acts", "CPP", "--stale")
    assert session.queries == 1
    assert sorted(session.downloads) == sorted(
        FILE_URL.replace("/fr/", f"/{lang}/") for lang in ("de", "it")
    )
    assert "2 act versions imported, 0 up to date, 0 failed." in out

    # Nothing due: Fedlex is not asked.
    session = _session("fr")
    out, _, _ = _run(
        session, es, "--acts", "CPP", "--languages", "fr", "--stale"
    )
    assert session.queries == 0
    assert "0 act versions imported, 1 up to date, 0 failed." in out


def test_a_failed_act_does_not_stop_the_run() -> None:
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", [])
    acts = [_ordinance(), *_cpp_only(None)]
    with (
        mock.patch(f"{COMMAND}.resolve_acts", return_value=acts),
        pytest.raises(CommandError, match="1 import\\(s\\) failed") as raised,
    ):
        _run(_session("fr"), es, "--acts", "999.1,CPP", "--languages", "fr")
    assert "SR 999.1 fr: file is SR 312.0, expected 999.1" in str(raised.value)
    assert sorted(es.documents()) == ["312.0:fr:429", "312.0:fr:430"]


def test_errors_in_a_row_give_up() -> None:
    es = FakeElasticsearch()
    es.add_index("fedlex_articles-1", [])
    acts = [_ordinance(f"999.{n}") for n in range(1, 13)]
    importer = mock.Mock(side_effect=RuntimeError("cluster down"))
    with (
        mock.patch(f"{COMMAND}.resolve_acts", return_value=acts),
        mock.patch(f"{COMMAND}.import_act", importer),
        pytest.raises(CommandError, match="10 acts in a row failed"),
    ):
        _run(_session("fr"), es, "--acts", "999.1", "--languages", "fr")
    assert importer.call_count == 10


def test_an_unusable_catalogue_file_stops_a_full_run(tmp_path: Path) -> None:
    path = tmp_path / "catalogue_acts.json"
    path.write_text("{not json", encoding="utf-8")
    use_catalogue_file(path)
    try:
        es = FakeElasticsearch()
        es.add_index("fedlex_articles-1", _settled())
        # The packaged acts alone would shrink the index.
        with pytest.raises(CommandError, match="is unusable"):
            _run(_session("fr"), es, "--languages", "fr")
        with pytest.raises(CommandError, match="is unusable"):
            _run(_session("fr"), es, "--languages", "fr", "--recreate")
        assert sorted(es.documents()) == ["312.0:fr:429", "312.0:fr:430"]
        # A single act still imports.
        out, _, _ = _run(
            _session("fr"), es, "--acts", "CPP", "--languages", "fr"
        )
        assert f"{path} is unusable" in out
    finally:
        statutes_lib.use_catalogue_setting()


def test_full_run_prunes_acts_that_left_the_catalogue() -> None:
    es = FakeElasticsearch()
    es.add_index(
        "fedlex_articles-1",
        [*_settled(), _old_doc("1", sr="999.1"), _old_doc("2", sr="999.1")],
    )
    with mock.patch(f"{COMMAND}.resolve_acts", _cpp_only):
        out, _, _ = _run(_session("fr"), es, "--languages", "fr")
    assert sorted(es.documents()) == ["312.0:fr:429", "312.0:fr:430"]
    assert (
        "Removed 2 articles of 1 acts that left the catalogue (SR 999.1)."
    ) in out


def test_pruning_most_of_the_index_is_refused() -> None:
    es = FakeElasticsearch()
    obsolete = [_old_doc("1", sr=f"999.{n}") for n in range(1, 6)]
    es.add_index("fedlex_articles-1", _settled() + obsolete)
    with (
        mock.patch(f"{COMMAND}.resolve_acts", _cpp_only),
        pytest.raises(CommandError, match="Not pruned: 5 of 6 indexed acts"),
    ):
        _run(_session("fr"), es, "--languages", "fr")
    assert len(es.documents()) == 7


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
        # The Animal Protection Act's French abbreviation, withheld: in
        # decisions LPA is mostly a cantonal procedure act.
        (("--acts", "LPA"), "give the SR number: LPA"),
        (("--resume",), "--resume continues a --recreate rebuild"),
        (("--stale", "--force"), "cannot be combined with --recreate or"),
        (("--max-failures", "150"), "--max-failures must be between"),
        (("--languages", "fr,en"), "--languages must list some of"),
        (("--languages", ""), "--languages must list some of"),
    ],
)
def test_invalid_arguments(args: tuple[str, ...], message: str) -> None:
    with pytest.raises(CommandError, match=message):
        call_command("import_fedlex", *args, "--dry-run", stdout=StringIO())
