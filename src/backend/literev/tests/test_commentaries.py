"""The commentary index import (``libs.commentaries``, ``manage.py
import_commentaries``) against an in-memory cluster and a fake
onlinekommentar.ch."""

from __future__ import annotations

import io

from typing import Any, Iterable, Iterator
from unittest import mock

import pytest

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import override_settings

from literev.libs import commentaries
from literev.libs.commentaries import (
    CommentaryImportRefused,
    ServedIndex,
    describe_report,
    rebuild_commentary_index,
)
from lr_commentary import (
    MAPPING_VERSION,
    ImportReport,
    Listed,
    OnlineKommentarError,
)

ALIAS = "commentary_paragraphs"


def _item(
    commentary_id: str, language: str, title: str, date: str = "2025-03-01"
) -> dict[str, Any]:
    slug = "stpo429"
    return {
        "id": commentary_id,
        "title": title,
        "date": date,
        "language": language,
        "authors": [{"id": "a1", "name": "Anna Muster"}],
        "editors": [{"id": "e1", "name": "Ben Beispiel"}],
        "legislative_act": {
            "id": "act-stpo",
            "title": "Criminal Procedure Code",
        },
        "link": f"https://onlinekommentar.ch/api/commentaries/{commentary_id}",
        "html_link": f"https://onlinekommentar.ch/{language}/kommentare/{slug}",
        "pdf_link": "",
    }


LISTING = {
    "de": [_item("de-429", "de", "Art. 429 StPO")],
    "fr": [_item("fr-429", "fr", "Art. 429 CPP")],
    "it": [_item("it-429", "it", "Art. 429 CPP")],
    "en": [_item("en-429", "en", "Art. 429 CrimPC")],
}
CONTENT = {
    "de": (
        "<h2>I. Entschädigung</h2>"
        '<p id="p1"><span class="paragraph-nr">1</span> Die beschuldigte '
        'Person hat Anspruch.<footnote data-content="BGE 142 IV 237">'
        "BGE 142 IV 237</footnote></p>"
        '<p id="p2"><span class="paragraph-nr">2</span> Genugtuung.</p>'
    ),
    "fr": (
        "<h2>I. Indemnité</h2>"
        '<p id="p1"><span class="paragraph-nr">1</span> Le prévenu a '
        "droit à une indemnité.</p>"
        '<p id="p2"><span class="paragraph-nr">2</span> Tort moral.</p>'
    ),
    "it": (
        '<p id="p1"><span class="paragraph-nr">1</span> Indennità.</p>'
        '<p id="p2"><span class="paragraph-nr">2</span> Riparazione.</p>'
    ),
    "en": (
        '<p id="p1"><span class="paragraph-nr">1</span> Compensation.</p>'
        '<p id="p2"><span class="paragraph-nr">2</span> Satisfaction.</p>'
    ),
}


class FakeSource:
    """onlinekommentar.ch: the listing above; details of every version."""

    def __init__(self, failing: Iterable[str] = ()) -> None:
        self.failing = set(failing)
        self.fetched: list[str] = []
        self.requests = 0

    def iter_listing(self, language: str) -> Iterator[dict[str, Any]]:
        self.requests += 1
        yield from LISTING[language]

    def fetch_detail(self, item: dict[str, Any]) -> dict[str, Any]:
        self.requests += 1
        self.fetched.append(item["id"])
        if item["id"] in self.failing:
            raise OnlineKommentarError("HTTP 500")
        language = item["id"].split("-")[0]
        listed = next(i for i in LISTING[language] if i["id"] == item["id"])
        return {
            **listed,
            "suggested_citation_short": "OK-Muster, Art. 429 StPO N. XXX.",
            "suggested_citation_long": "Anna Muster, Kommentierung zu Art. 429 StPO",
            "content": CONTENT[language],
        }

    def fetch_original_language(self, html_link: str) -> str | None:
        self.requests += 1
        return "de"


class FakeIndices:
    def __init__(self, cluster: FakeCluster) -> None:
        self.cluster = cluster

    def exists(self, *, index: str) -> bool:
        return index in self.cluster.docs

    def exists_alias(self, *, name: str) -> bool:
        return name in self.cluster.aliases

    def get_alias(self, *, name: str) -> dict[str, Any]:
        return {i: {"aliases": {name: {}}} for i in self.cluster.aliases[name]}

    def get_mapping(self, *, index: str) -> dict[str, Any]:
        return {
            name: {"mappings": {"_meta": self.cluster.meta[name]}}
            for name in self.cluster.resolve(index)
        }

    def create(self, *, index: str, **body: Any) -> None:
        assert index not in self.cluster.docs
        self.cluster.docs[index] = {}
        self.cluster.meta[index] = body["mappings"]["_meta"]

    def refresh(self, *, index: str) -> None:
        assert index in self.cluster.docs

    def delete(self, *, index: str, ignore_unavailable: bool) -> None:
        self.cluster.docs.pop(index, None)

    def update_aliases(self, *, actions: list[dict[str, Any]]) -> None:
        for action in actions:
            if "remove_index" in action:
                name = action["remove_index"]["index"]
                self.cluster.docs.pop(name)
                for targets in self.cluster.aliases.values():
                    targets.discard(name)
        for action in actions:
            if "add" in action:
                add = action["add"]
                self.cluster.aliases.setdefault(add["alias"], set()).add(
                    add["index"]
                )


class FakeCluster:
    def __init__(self) -> None:
        self.docs: dict[str, dict[str, dict[str, Any]]] = {}
        self.meta: dict[str, dict[str, Any]] = {}
        self.aliases: dict[str, set[str]] = {}
        self.indices = FakeIndices(self)
        self.refuse_ids: set[str] = set()

    def ping(self) -> bool:
        return True

    def resolve(self, name: str) -> list[str]:
        return sorted(self.aliases.get(name, ())) or [name]

    def served(self) -> dict[str, dict[str, Any]]:
        (index,) = self.aliases[ALIAS]
        return self.docs[index]

    def count(self, *, index: str) -> dict[str, int]:
        return {"count": sum(len(self.docs[n]) for n in self.resolve(index))}

    def search(self, *, index: str, query: dict[str, Any], **_: Any) -> Any:
        wanted = query["term"]["commentary_id"]
        hits = [
            {"_id": key, "_source": source}
            for name in self.resolve(index)
            for key, source in self.docs[name].items()
            if source["commentary_id"] == wanted
        ]
        hits.sort(key=lambda hit: hit["_source"]["position"])
        return {"hits": {"hits": hits}}

    def scan(self, _client: Any, *, index: str, **_: Any) -> Iterator[Any]:
        for name in self.resolve(index):
            for source in self.docs[name].values():
                if source["position"] == 1:
                    yield {"_source": source}

    def bulk(
        self, _client: Any, actions: Iterable[dict[str, Any]], **_: Any
    ) -> tuple[int, list[Any]]:
        done, errors = 0, []
        for action in actions:
            if action["_id"] in self.refuse_ids:
                errors.append({"index": {"_id": action["_id"]}})
                continue
            self.docs[action["_index"]][action["_id"]] = action["_source"]
            done += 1
        return done, errors


@pytest.fixture
def cluster() -> Iterator[FakeCluster]:
    fake = FakeCluster()
    with (
        mock.patch.object(commentaries, "bulk", side_effect=fake.bulk),
        mock.patch.object(commentaries, "scan", side_effect=fake.scan),
    ):
        yield fake


def test_first_import_builds_the_index_and_maps_the_act(
    cluster: FakeCluster,
) -> None:
    source = FakeSource()

    rebuild = rebuild_commentary_index(cluster, source, alias=ALIAS)  # type: ignore[arg-type]

    assert cluster.aliases[ALIAS] == {rebuild.index}
    assert rebuild.removed == []
    assert rebuild.indexed == 8
    documents = cluster.served()
    assert sorted(documents) == sorted(
        f"{lang}-429:{n}" for lang in ("de", "fr", "it", "en") for n in (1, 2)
    )
    german = documents["de-429:1"]
    assert german["sr"] == "312.0"
    assert german["original"] is True
    assert german["citation"] == "OK-Muster, Art. 429 StPO N. 1"
    assert german["licence"] == "CC BY 4.0"
    french = documents["fr-429:1"]
    assert (french["original_id"], french["translated"]) == ("de-429", True)
    assert rebuild.report.originals == {"de": 1}
    assert cluster.meta[rebuild.index] == {
        "lr_commentary_mapping": MAPPING_VERSION
    }


def test_refresh_reuses_unchanged_versions(cluster: FakeCluster) -> None:
    rebuild_commentary_index(cluster, FakeSource(), alias=ALIAS)  # type: ignore[arg-type]
    changed = _item("fr-429", "fr", "Art. 429 CPP", date="2026-12-01")
    source = FakeSource()

    with mock.patch.dict(LISTING, {"fr": [changed]}):
        second = rebuild_commentary_index(cluster, source, alias=ALIAS)  # type: ignore[arg-type]

    assert source.fetched == ["fr-429"]
    assert second.report.reused == 3
    assert len(second.removed) == 1
    assert cluster.served()["fr-429:1"]["date"] == "2026-12-01"
    assert cluster.served()["de-429:2"]["original"] is True


def test_no_reuse_fetches_everything(cluster: FakeCluster) -> None:
    rebuild_commentary_index(cluster, FakeSource(), alias=ALIAS)  # type: ignore[arg-type]
    source = FakeSource()

    rebuild_commentary_index(cluster, source, alias=ALIAS, reuse=False)  # type: ignore[arg-type]

    assert len(source.fetched) == 4


def test_too_many_failures_or_refused_paragraphs_keep_the_served_index(
    cluster: FakeCluster,
) -> None:
    first = rebuild_commentary_index(cluster, FakeSource(), alias=ALIAS)  # type: ignore[arg-type]

    with pytest.raises(CommentaryImportRefused, match="1 of 4 versions"):
        rebuild_commentary_index(
            cluster,
            FakeSource(failing=["it-429"]),  # type: ignore[arg-type]
            alias=ALIAS,
            reuse=False,
        )
    cluster.refuse_ids = {"en-429:2"}
    with pytest.raises(CommentaryImportRefused, match="1 paragraph"):
        rebuild_commentary_index(
            cluster,
            FakeSource(),  # type: ignore[arg-type]
            alias=ALIAS,
            reuse=False,
        )

    assert cluster.aliases[ALIAS] == {first.index}
    assert sorted(cluster.docs) == [first.index]


def test_a_much_smaller_index_is_refused(cluster: FakeCluster) -> None:
    rebuild_commentary_index(cluster, FakeSource(), alias=ALIAS)  # type: ignore[arg-type]

    with (
        mock.patch.dict(LISTING, {"it": [], "en": []}),
        pytest.raises(CommentaryImportRefused, match="4 paragraphs would"),
    ):
        rebuild_commentary_index(cluster, FakeSource(), alias=ALIAS)  # type: ignore[arg-type]


def test_a_concrete_index_named_like_the_alias_is_never_replaced(
    cluster: FakeCluster,
) -> None:
    cluster.docs[ALIAS] = {}

    with pytest.raises(CommentaryImportRefused, match="concrete index"):
        rebuild_commentary_index(cluster, FakeSource(), alias=ALIAS)  # type: ignore[arg-type]


def test_served_index_of_another_mapping_is_not_reused(
    cluster: FakeCluster,
) -> None:
    rebuild = rebuild_commentary_index(cluster, FakeSource(), alias=ALIAS)  # type: ignore[arg-type]
    cluster.meta[rebuild.index] = {"lr_commentary_mapping": 0}

    served = ServedIndex.read(cluster, ALIAS)

    assert served is not None
    assert (served.reusable, served.documents, served.versions) == (
        False,
        8,
        {},
    )
    assert ServedIndex.read(cluster, "missing") is None


def test_reuse_needs_the_same_date_and_every_paragraph(
    cluster: FakeCluster,
) -> None:
    rebuild = rebuild_commentary_index(cluster, FakeSource(), alias=ALIAS)  # type: ignore[arg-type]
    served = ServedIndex.read(cluster, ALIAS)
    assert served is not None
    same = Listed.from_item(LISTING["de"][0])
    newer = Listed.from_item(
        _item("de-429", "de", "Art. 429 StPO", "2027-01-01")
    )

    reused = served.reuse(same)
    assert reused is not None
    assert [d["_id"] for d in reused] == ["de-429:1", "de-429:2"]
    assert served.reuse(newer) is None
    del cluster.docs[rebuild.index]["de-429:2"]
    assert served.reuse(same) is None


def test_report_lists_unmapped_acts() -> None:
    report = ImportReport(
        listed={"de": 2, "fr": 2},
        works=2,
        fetched=4,
        documents=10,
    )
    report.documents_by_language.update({"de": 5, "fr": 5})
    report.originals.update({"de": 2})
    report.works_by_act.update({"312.0": 1, "LugÜ (Lugano Convention)": 1})
    report.unmapped["LugÜ (Lugano Convention)"] = {"LugÜ", "CL"}
    report.failed.append("Art. 1 BV (fr, x): HTTP 500")

    lines = describe_report(report)

    assert lines[0] == "Listed: de 2, fr 2 (2 works)."
    assert "Works per act (SR): 312.0 1." in lines
    assert (
        "  LugÜ (Lugano Convention): 1 work(s), abbreviations CL, LugÜ"
        in lines
    )
    assert "Failed: 1" in lines


def _command(*args: str, cluster: FakeCluster | None = None) -> str:
    out = io.StringIO()
    with (
        mock.patch(
            "literev.management.commands.import_commentaries."
            "OnlineKommentarClient",
            return_value=FakeSource(),
        ) as client,
        mock.patch(
            "literev.management.commands.import_commentaries."
            "elasticsearch_client",
            return_value=cluster,
        ),
        mock.patch(
            "literev.management.commands.import_commentaries."
            "refresh_commentary_coverage"
        ) as refresh,
    ):
        call_command("import_commentaries", *args, stdout=out)
    assert client.call_args.kwargs == {"min_interval": 1.5}
    if cluster is not None and "--dry-run" not in args:
        refresh.assert_called_once_with(cluster)
    return out.getvalue()


def test_command_dry_run_writes_nothing() -> None:
    output = _command("--dry-run", "--limit", "1")

    assert "Listed: de 1, fr 1, it 1, en 1 (1 works)." in output
    assert "Paragraphs: 8 (de 2, en 2, fr 2, it 2)." in output
    assert "Requests to onlinekommentar.ch: 8" in output


def test_command_limit_needs_dry_run() -> None:
    with pytest.raises(CommandError, match="--limit only goes with --dry-run"):
        call_command("import_commentaries", "--limit", "2")


@override_settings(COMMENTARY_INDEX=ALIAS)
def test_command_rebuilds_and_reports(cluster: FakeCluster) -> None:
    output = _command(cluster=cluster)

    (index,) = cluster.aliases[ALIAS]
    assert f"{ALIAS} now points to {index} (8 paragraphs)." in output
    assert "Works per act (SR): 312.0 1." in output
