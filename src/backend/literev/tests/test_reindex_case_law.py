"""Tests for ``manage.py reindex_case_law`` against an in-memory cluster."""

from __future__ import annotations

import io

from typing import Any, Callable
from unittest import mock

import pytest

from django.core.management import call_command
from django.core.management.base import CommandError
from elasticsearch import ApiError
from elasticsearch import ConnectionError as ESConnectionError

from literev.management.commands import reindex_case_law as command
from lr_search import case_law_index_body

DYNAMIC_PROPERTIES: dict[str, Any] = {
    "decision_date": {"type": "date"},
    "language": {
        "type": "text",
        "fields": {"keyword": {"type": "keyword", "ignore_above": 256}},
    },
    "document_text": {
        "type": "text",
        "fields": {"keyword": {"type": "keyword", "ignore_above": 256}},
    },
}


class FakeIndices:
    def __init__(self, cluster: FakeCluster) -> None:
        self.cluster = cluster
        self.created: dict[str, dict[str, Any]] = {}
        self.deleted: list[str] = []

    def exists(self, *, index: str) -> bool:
        return index in self.cluster.docs or index in self.cluster.aliases

    def exists_alias(self, *, name: str) -> bool:
        return name in self.cluster.aliases

    def get_alias(self, *, name: str) -> dict[str, Any]:
        return {i: {"aliases": {name: {}}} for i in self.cluster.aliases[name]}

    def get_mapping(self, *, index: str | list[str]) -> dict[str, Any]:
        return {
            name: {"mappings": self.cluster.mappings[name]}
            for name in self.cluster.resolve(index)
        }

    def create(self, *, index: str, **body: Any) -> None:
        assert not self.exists(index=index)
        self.created[index] = body
        self.cluster.docs[index] = {}
        self.cluster.mappings[index] = body["mappings"]

    def refresh(self, *, index: str) -> None:
        assert index in self.cluster.docs

    def delete(self, *, index: str, ignore_unavailable: bool) -> None:
        self.deleted.append(index)
        self.cluster.docs.pop(index, None)

    def update_aliases(self, *, actions: list[dict[str, Any]]) -> None:
        for action in actions:
            if "remove_index" in action:
                self.cluster.docs.pop(action["remove_index"]["index"])
                for targets in self.cluster.aliases.values():
                    targets.discard(action["remove_index"]["index"])
        for action in actions:
            if "add" in action:
                add = action["add"]
                assert add["alias"] not in self.cluster.docs
                self.cluster.aliases.setdefault(add["alias"], set()).add(
                    add["index"]
                )


class FakeTasks:
    """The copy task: one poll while running, then done.

    ``errors`` are raised by the next polls, in order; ``on_poll`` runs at
    each poll (e.g. to swap the alias during the copy).
    """

    def __init__(self, cluster: FakeCluster) -> None:
        self.cluster = cluster
        self.polls = 0
        self.errors: list[BaseException] = []
        self.cancelled: list[str] = []
        self.cancel_error: Exception | None = None
        self.on_poll: Callable[[], None] = lambda: None

    def get(self, *, task_id: str) -> dict[str, Any]:
        self.on_poll()
        if self.errors:
            raise self.errors.pop(0)
        self.polls += 1
        if self.polls == 1 and not self.cancelled:
            return {"completed": False, "task": {"status": {"created": 1}}}
        return {"completed": True, "response": self.cluster.task_response}

    def cancel(self, *, task_id: str) -> None:
        if self.cancel_error is not None:
            raise self.cancel_error
        self.cancelled.append(task_id)


class FakeCluster:
    """Indexes (documents and mappings), aliases, reindex and count."""

    def __init__(self) -> None:
        self.docs: dict[str, dict[str, dict[str, Any]]] = {}
        self.mappings: dict[str, dict[str, Any]] = {}
        self.aliases: dict[str, set[str]] = {}
        self.indices = FakeIndices(self)
        self.tasks = FakeTasks(self)
        self.task_response: dict[str, Any] = {"failures": []}
        self.drop_one = False
        self.reindexed_from: Any = None

    def add(self, name: str, docs: int, *, alias: str = "") -> None:
        self.docs[name] = {str(i): {"document_text": "x"} for i in range(docs)}
        self.mappings[name] = {"properties": dict(DYNAMIC_PROPERTIES)}
        if alias:
            self.aliases.setdefault(alias, set()).add(name)

    def resolve(self, names: str | list[str]) -> list[str]:
        if isinstance(names, list):
            return [i for name in names for i in self.resolve(name)]
        return sorted(self.aliases.get(names, ())) or [names]

    def ping(self) -> bool:
        return True

    def reindex(
        self,
        *,
        source: dict[str, Any],
        dest: dict[str, str],
        wait_for_completion: bool,
    ) -> dict[str, str]:
        assert wait_for_completion is False
        self.reindexed_from = source["index"]
        copied: dict[str, dict[str, Any]] = {}
        for name in self.resolve(source["index"]):
            copied.update(self.docs[name])
        if self.drop_one:
            copied.pop(next(iter(copied)))
        self.docs[dest["index"]].update(copied)
        return {"task": "node:1"}

    def count(self, *, index: str | list[str]) -> dict[str, int]:
        return {"count": sum(len(self.docs[n]) for n in self.resolve(index))}


def run(cluster: FakeCluster, *args: str) -> tuple[str, str]:
    out, err = io.StringIO(), io.StringIO()
    with (
        mock.patch.object(command.Command, "_client", return_value=cluster),
        mock.patch.object(command, "POLL_INTERVAL_S", 0),
    ):
        call_command("reindex_case_law", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


def _version_of(cluster: FakeCluster, alias: str) -> str:
    (index,) = cluster.aliases[alias]
    assert index.startswith(f"{alias}-")
    return index


def test_rebuilds_an_aliased_source_with_the_case_law_mapping() -> None:
    cluster = FakeCluster()
    cluster.add("zh_og-1", 3, alias="zh_og")

    output, _ = run(cluster, "--source", "zh_og")

    new_index = _version_of(cluster, "zh_og")
    assert len(cluster.docs[new_index]) == 3
    assert "zh_og-1" not in cluster.docs
    # Other fields keep their old types; the text fields get the analyzer.
    assert cluster.indices.created == {
        new_index: case_law_index_body(DYNAMIC_PROPERTIES)
    }
    properties = cluster.mappings[new_index]["properties"]
    assert properties["decision_date"] == {"type": "date"}
    assert properties["document_text"]["analyzer"] == "case_law_text"
    assert (
        f"zh_og: 3 documents, alias now points to {new_index} "
        "(removed zh_og-1)." in output
    )
    assert "1/? documents copied" in output
    # The copy reads the indexes planned, not whatever the alias names later.
    assert cluster.reindexed_from == ["zh_og-1"]


def test_concrete_index_needs_the_migration_flag() -> None:
    cluster = FakeCluster()
    cluster.add("chambre_penale", 2)

    with pytest.raises(CommandError, match="--migrate-concrete-index"):
        run(cluster, "--source", "chambre_penale")
    assert cluster.indices.created == {}

    run(cluster, "--source", "chambre_penale", "--migrate-concrete-index")
    new_index = _version_of(cluster, "chambre_penale")
    assert len(cluster.docs[new_index]) == 2
    assert "chambre_penale" not in cluster.docs


def test_refuses_everything_before_copying_anything() -> None:
    cluster = FakeCluster()
    cluster.add("zh_og-1", 1, alias="zh_og")
    cluster.add("echr", 1)

    with pytest.raises(CommandError, match="'echr' is a concrete index"):
        run(cluster, "--source", "zh_og,echr")
    assert cluster.indices.created == {}
    assert cluster.aliases == {"zh_og": {"zh_og-1"}}


def test_up_to_date_indexes_are_skipped_unless_forced() -> None:
    cluster = FakeCluster()
    cluster.add("vd_tc-1", 1, alias="vd_tc")
    cluster.mappings["vd_tc-1"] = case_law_index_body()["mappings"]

    output, _ = run(cluster, "--source", "vd_tc")
    assert "vd_tc: already up to date, skipped." in output
    assert "Nothing to rebuild." in output
    assert cluster.indices.created == {}

    run(cluster, "--source", "vd_tc", "--force")
    assert _version_of(cluster, "vd_tc") != "vd_tc-1"


def test_incomplete_copy_leaves_the_source_unchanged() -> None:
    cluster = FakeCluster()
    cluster.add("zh_og-1", 3, alias="zh_og")
    cluster.drop_one = True

    with pytest.raises(CommandError, match="2 of 3 documents were copied"):
        run(cluster, "--source", "zh_og")
    assert cluster.aliases == {"zh_og": {"zh_og-1"}}
    (created,) = cluster.indices.created
    assert cluster.indices.deleted == [created]
    assert created not in cluster.docs


def test_failed_copy_leaves_the_source_unchanged() -> None:
    cluster = FakeCluster()
    cluster.add("zh_og-1", 1, alias="zh_og")
    cluster.task_response = {"failures": [{"cause": "mapper_parsing"}]}

    with pytest.raises(CommandError, match="the copy failed"):
        run(cluster, "--source", "zh_og")
    assert cluster.aliases == {"zh_og": {"zh_og-1"}}


def test_all_dry_run_lists_existing_sources_only() -> None:
    cluster = FakeCluster()
    cluster.add("zh_og-1", 1, alias="zh_og")
    cluster.add("chambre_civile", 1)

    output, _ = run(cluster, "--all", "--dry-run", "--migrate-concrete-index")

    assert "chambre_civile: would rebuild chambre_civile." in output
    assert "zh_og: would rebuild zh_og-1." in output
    assert "vd_tc" not in output
    assert cluster.indices.created == {}


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ((), "Give either --source or --all."),
        (("--all", "--source", "zh_og"), "Give either --source or --all."),
        (("--source", "nope"), "Unknown source"),
    ],
)
def test_needs_known_sources(args: tuple[str, ...], message: str) -> None:
    with pytest.raises(CommandError, match=message):
        run(FakeCluster(), *args)


def test_dry_run_lists_refusals_instead_of_failing() -> None:
    cluster = FakeCluster()
    cluster.add("zh_og-1", 1, alias="zh_og")
    cluster.add("echr", 1)

    output, _ = run(cluster, "--all", "--dry-run")

    assert "zh_og: would rebuild zh_og-1." in output
    assert "echr: would be refused: 'echr' is a concrete index" in output
    assert "add --migrate-concrete-index." in output
    assert cluster.indices.created == {}


def _assert_unchanged(cluster: FakeCluster) -> None:
    assert cluster.aliases == {"zh_og": {"zh_og-1"}}
    (created,) = cluster.indices.created
    assert cluster.indices.deleted == [created]
    assert set(cluster.docs) == {"zh_og-1"}


def test_transient_polling_errors_are_retried() -> None:
    cluster = FakeCluster()
    cluster.add("zh_og-1", 2, alias="zh_og")
    cluster.tasks.errors = [
        ESConnectionError("reset"),
        ApiError("busy", mock.MagicMock(status=503), {}),
    ]

    output, err = run(cluster, "--source", "zh_og")

    assert "zh_og: 2 documents, alias now points to" in output
    assert err.count("checking the copy failed") == 2
    assert cluster.tasks.cancelled == []


def test_polling_failure_cancels_the_copy_before_deleting() -> None:
    cluster = FakeCluster()
    cluster.add("zh_og-1", 1, alias="zh_og")
    cluster.tasks.errors = [ESConnectionError("down")] * (
        command.POLL_RETRIES + 1
    )

    with pytest.raises(CommandError, match="zh_og: "):
        run(cluster, "--source", "zh_og")

    assert cluster.tasks.cancelled == ["node:1"]
    _assert_unchanged(cluster)


def test_interrupt_cancels_the_copy_before_deleting() -> None:
    cluster = FakeCluster()
    cluster.add("zh_og-1", 1, alias="zh_og")
    cluster.tasks.errors = [KeyboardInterrupt()]

    with pytest.raises(KeyboardInterrupt):
        run(cluster, "--source", "zh_og")

    assert cluster.tasks.cancelled == ["node:1"]
    _assert_unchanged(cluster)


def test_copy_that_cannot_be_stopped_keeps_its_index() -> None:
    cluster = FakeCluster()
    cluster.add("zh_og-1", 1, alias="zh_og")
    cluster.tasks.errors = [ApiError("bad", mock.MagicMock(status=400), {})]
    cluster.tasks.cancel_error = ESConnectionError("down")
    err = io.StringIO()

    with (
        mock.patch.object(command.Command, "_client", return_value=cluster),
        mock.patch.object(command, "POLL_INTERVAL_S", 0),
        pytest.raises(CommandError),
    ):
        call_command("reindex_case_law", "--source", "zh_og", stderr=err)

    # Deleting it while the copy may still run would let the copy create it
    # again with a dynamic mapping; the operator is told what to clean up.
    (created,) = cluster.indices.created
    assert cluster.indices.deleted == []
    assert created in cluster.docs
    assert cluster.aliases == {"zh_og": {"zh_og-1"}}
    assert "POST _tasks/node:1/_cancel" in err.getvalue()
    assert f"delete the index {created}" in err.getvalue()


def test_source_swapped_during_the_copy_is_left_alone() -> None:
    cluster = FakeCluster()
    cluster.add("zh_og-1", 1, alias="zh_og")

    def import_swaps_the_alias() -> None:
        if "zh_og-2" not in cluster.docs:
            cluster.add("zh_og-2", 1)
            cluster.aliases["zh_og"] = {"zh_og-2"}
            cluster.docs.pop("zh_og-1")

    cluster.tasks.on_poll = import_swaps_the_alias

    with pytest.raises(CommandError, match="zh_og changed during the copy"):
        run(cluster, "--source", "zh_og")

    assert cluster.aliases == {"zh_og": {"zh_og-2"}}
    (created,) = cluster.indices.created
    assert cluster.indices.deleted == [created]
    assert "zh_og-2" in cluster.docs
