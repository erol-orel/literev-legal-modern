"""Tests for ``manage.py import_geneva_export`` against an in-memory cluster."""

from __future__ import annotations

import io
import json

from pathlib import Path
from typing import Any, Iterable, Iterator
from unittest import mock

import pytest

from django.core.management import call_command
from django.core.management.base import CommandError

from literev.management.commands import import_geneva_export as command


class FakeIndices:
    def __init__(self, cluster: FakeCluster) -> None:
        self.cluster = cluster
        self.created: dict[str, dict[str, Any]] = {}

    def exists(self, *, index: str) -> bool:
        return index in self.cluster.docs or index in self.cluster.aliases

    def exists_alias(self, *, name: str) -> bool:
        return name in self.cluster.aliases

    def get_alias(self, *, name: str) -> dict[str, Any]:
        return {i: {"aliases": {name: {}}} for i in self.cluster.aliases[name]}

    def get_mapping(self, *, index: list[str]) -> dict[str, Any]:
        return {
            name: {
                "mappings": {"properties": {"decision_date": {"type": "date"}}}
            }
            for name in index
        }

    def create(self, *, index: str, **body: Any) -> None:
        assert not self.exists(index=index)
        self.created[index] = body
        self.cluster.docs[index] = {}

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
        self.aliases: dict[str, set[str]] = {}
        self.indices = FakeIndices(self)
        self.refuse_ids: set[str] = set()

    def add(self, name: str, docs: int, *, alias: str = "") -> None:
        self.docs[name] = {str(i): {} for i in range(docs)}
        if alias:
            self.aliases.setdefault(alias, set()).add(name)

    def ping(self) -> bool:
        return True

    def resolve(self, names: str | list[str]) -> list[str]:
        if isinstance(names, list):
            return [i for name in names for i in self.resolve(name)]
        return sorted(self.aliases.get(names, ())) or [names]

    def count(self, *, index: str | list[str]) -> dict[str, int]:
        return {"count": sum(len(self.docs[n]) for n in self.resolve(index))}

    def streaming_bulk(
        self, _client: Any, actions: Iterable[dict[str, Any]], **_: Any
    ) -> Iterator[tuple[bool, dict[str, Any]]]:
        for action in actions:
            item = {"_index": action["_index"], "_id": action["_id"]}
            if action["_id"] in self.refuse_ids:
                yield False, {"index": {**item, "error": "mapper_parsing"}}
                continue
            self.docs[action["_index"]][action["_id"]] = action["_source"]
            yield True, {"index": item}

    def chamber(self, alias: str) -> dict[str, dict[str, Any]]:
        (index,) = self.aliases[alias]
        assert index.startswith(f"{alias}-")
        return self.docs[index]


def _export(tmp_path: Path, records: list[dict[str, Any]]) -> Path:
    path = tmp_path / "decis_internet.json"
    path.write_text(
        "\n".join(json.dumps(record) for record in records) + "\n",
        encoding="utf-8",
    )
    return path


def _record(key: int, collection: str, **extra: Any) -> dict[str, Any]:
    return {
        "cle_fiche": str(key),
        "coll_nom": collection,
        "datedecision": "11.03.2025",
        "document_text": f"Décision {key}",
        **extra,
    }


RECORDS = [
    _record(1, "acjc"),
    _record(2, "DAS"),
    _record(3, "ata"),
    _record(4, "pcpr"),
    _record(5, "tapi"),
]


def run(cluster: FakeCluster, *args: str) -> tuple[str, str]:
    out, err = io.StringIO(), io.StringIO()
    with (
        mock.patch.object(command.Command, "_client", return_value=cluster),
        mock.patch(
            "elasticsearch.helpers.streaming_bulk", cluster.streaming_bulk
        ),
    ):
        call_command("import_geneva_export", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


def test_builds_each_chamber_as_a_new_aliased_version(tmp_path: Path) -> None:
    cluster = FakeCluster()
    path = _export(tmp_path, RECORDS)

    out, _ = run(cluster, str(path))

    civil = cluster.chamber("chambre_civile")
    assert sorted(civil) == ["1", "2"]
    assert civil["1"]["record_key"] == "1"
    assert civil["1"]["collector_name"] == "acjc"
    assert civil["1"]["decision_date"] == "2025-03-11"
    assert sorted(cluster.chamber("chambre_administrative")) == ["3"]
    assert sorted(cluster.chamber("chambre_penale")) == ["4"]
    assert "Skipped collections: tapi (1)" in out
    created = next(iter(cluster.indices.created.values()))
    assert "analysis" in json.dumps(created)


def test_replaces_the_previous_version(tmp_path: Path) -> None:
    cluster = FakeCluster()
    cluster.add(
        "chambre_penale-20250101000000000000", 1, alias="chambre_penale"
    )
    path = _export(tmp_path, [_record(4, "parp")])

    out, _ = run(cluster, str(path), "--chamber", "chambre_penale")

    assert "chambre_penale-20250101000000000000" not in cluster.docs
    assert sorted(cluster.chamber("chambre_penale")) == ["4"]
    assert "removed chambre_penale-20250101000000000000" in out


def test_concrete_index_needs_the_migration_flag(tmp_path: Path) -> None:
    cluster = FakeCluster()
    cluster.add("chambre_penale", 1)
    path = _export(tmp_path, [_record(4, "parp")])

    with pytest.raises(CommandError, match="--migrate-concrete-index"):
        run(cluster, str(path), "--chamber", "chambre_penale")
    assert set(cluster.docs) == {"chambre_penale"}

    run(
        cluster,
        str(path),
        "--chamber",
        "chambre_penale",
        "--migrate-concrete-index",
    )
    assert sorted(cluster.chamber("chambre_penale")) == ["4"]


def test_truncated_export_is_refused(tmp_path: Path) -> None:
    cluster = FakeCluster()
    cluster.add(
        "chambre_penale-20250101000000000000", 100, alias="chambre_penale"
    )
    path = _export(tmp_path, [_record(4, "parp")])

    with pytest.raises(CommandError, match="min-ratio"):
        run(cluster, str(path), "--chamber", "chambre_penale")

    assert cluster.aliases["chambre_penale"] == {
        "chambre_penale-20250101000000000000"
    }
    assert set(cluster.docs) == {"chambre_penale-20250101000000000000"}


def test_refused_documents_leave_every_chamber_unchanged(
    tmp_path: Path,
) -> None:
    cluster = FakeCluster()
    cluster.refuse_ids = {"4"}
    path = _export(tmp_path, RECORDS)

    with pytest.raises(CommandError, match="refused"):
        run(cluster, str(path))

    assert cluster.aliases == {}
    assert cluster.docs == {}


def test_repeated_key_keeps_the_last_record(tmp_path: Path) -> None:
    cluster = FakeCluster()
    path = _export(
        tmp_path,
        [_record(1, "acjc"), _record(1, "acjc", document_text="corrigé")],
    )

    out, _ = run(cluster, str(path), "--chamber", "chambre_civile")

    assert cluster.chamber("chambre_civile")["1"]["document_text"] == "corrigé"
    assert "1 repeated keys" in out


def test_decisions_are_indexed_in_french(tmp_path: Path) -> None:
    """The export records no language: without one, a Geneva decision loses
    the language boost of French searches."""
    cluster = FakeCluster()
    path = _export(
        tmp_path, [_record(1, "acjc"), _record(4, "parp", language="de")]
    )

    run(cluster, str(path), "--chamber", "chambre_civile,chambre_penale")

    assert cluster.chamber("chambre_civile")["1"]["language"] == "fr"
    # A language the export does record is kept.
    assert cluster.chamber("chambre_penale")["4"]["language"] == "de"


def test_unknown_date_format_is_indexed_without_the_date(
    tmp_path: Path,
) -> None:
    cluster = FakeCluster()
    path = _export(tmp_path, [_record(4, "parp", datedecision="2025-03-11")])

    _, err = run(cluster, str(path), "--chamber", "chambre_penale")

    assert cluster.chamber("chambre_penale")["4"]["decision_date"] is None
    assert "1 decision(s) had dates in an unknown format" in err


def test_dry_run_reports_counts_and_touches_nothing(tmp_path: Path) -> None:
    cluster = FakeCluster()
    path = _export(tmp_path, RECORDS)

    out, _ = run(cluster, str(path), "--dry-run")

    assert "chambre_civile: 2 decisions" in out
    assert "Records read: 5" in out
    assert cluster.docs == {}


def test_json_array_export_is_refused_with_the_conversion(
    tmp_path: Path,
) -> None:
    path = tmp_path / "export.json"
    path.write_text(json.dumps(RECORDS), encoding="utf-8")

    with pytest.raises(CommandError, match="jq -c"):
        run(FakeCluster(), str(path), "--dry-run")


def test_unknown_chamber_is_refused(tmp_path: Path) -> None:
    path = _export(tmp_path, RECORDS)

    with pytest.raises(CommandError, match="Unknown chamber"):
        run(FakeCluster(), str(path), "--chamber", "chambre_fiscale")
