"""Tests for ``manage.py reindex_sections``.

The command is ``reindex_case_law`` over the section indexes; the copy,
cancel and swap logic is tested in ``test_reindex_case_law.py``. These tests
pin what differs: the alias names, the compact mapping, the replicas, the
vector checks, the merge and the planning output. The last tests run the
command against a disposable cluster (``TEST_ES_URL``) when one is given.
"""

from __future__ import annotations

import io
import os
import uuid

from collections.abc import Iterator
from fnmatch import fnmatchcase
from typing import Any
from unittest import mock

import pytest

from django.core.management import call_command
from django.core.management.base import CommandError

from literev.management.commands import reindex_case_law as base
from literev.management.commands import reindex_sections as command
from lr_search import (
    SECTION_MAPPING_VERSION,
    section_copy_mapping,
    section_index_mapping,
    section_mapping_version,
)
from lr_search.hybrid import DEFAULT_VECTOR_FIELD

VECTOR = DEFAULT_VECTOR_FIELD
# An index as embed_sections_to_es created it before mapping version 1.
OLD_MAPPINGS: dict[str, Any] = {
    "properties": section_index_mapping(4)["mappings"]["properties"]
}


class FakeIndices:
    def __init__(self, cluster: FakeCluster) -> None:
        self.cluster = cluster
        self.created: dict[str, dict[str, Any]] = {}
        self.deleted: list[str] = []
        self.put: list[tuple[str, dict[str, Any]]] = []
        self.flushed: list[str] = []
        self.merged: list[str] = []
        self.merged_into: list[int] = []

    def exists(self, *, index: str) -> bool:
        return index in self.cluster.docs or index in self.cluster.aliases

    def exists_alias(self, *, name: str) -> bool:
        return name in self.cluster.aliases

    def get_alias(self, *, name: str) -> dict[str, Any]:
        return {i: {"aliases": {name: {}}} for i in self.cluster.aliases[name]}

    def get_mapping(self, *, index: str) -> dict[str, Any]:
        return {
            name: {"mappings": self.cluster.mappings[name]}
            for name in self.cluster.resolve(index)
        }

    def get_settings(self, *, index: str) -> dict[str, Any]:
        return {
            name: {"settings": {"index": dict(self.cluster.settings[name])}}
            for name in self.cluster.resolve(index)
        }

    def put_settings(self, *, index: str, settings: dict[str, Any]) -> None:
        self.put.append((index, settings))
        self.cluster.settings[index].update(settings["index"])

    def stats(
        self, *, index: str, metric: str = "", level: str = ""
    ) -> dict[str, Any]:
        def entry(name: str) -> dict[str, Any]:
            size = self.cluster.sizes.get(name, 0)
            replicas = int(self.cluster.settings[name]["number_of_replicas"])
            return {
                "primaries": {
                    "docs": {"count": len(self.cluster.docs[name])},
                    "store": {"size_in_bytes": size},
                    "segments": {"count": self.cluster.segments[name]},
                },
                "total": {"store": {"size_in_bytes": size * (1 + replicas)}},
            }

        def shards(name: str) -> dict[str, Any]:
            last = len(self.cluster.docs[name]) - 1
            lease = 0 if self.cluster.leases_stuck else last + 1
            copy = {
                "routing": {"primary": True},
                "docs": {"count": len(self.cluster.docs[name])},
                "segments": {"count": self.cluster.segments[name]},
                "seq_no": {"max_seq_no": last},
                "retention_leases": {"leases": [{"retaining_seq_no": lease}]},
            }
            # Its replicas: their segments are not the primary's.
            replicas = int(self.cluster.settings[name]["number_of_replicas"])
            replica = {**copy, "routing": {"primary": False}, "segments": {}}
            return {"shards": {"0": [copy] + [replica] * replicas}}

        return {
            "indices": {
                name: {
                    **entry(name),
                    **(shards(name) if level == "shards" else {}),
                }
                for name in self.cluster.resolve(index)
            }
        }

    def create(
        self,
        *,
        index: str,
        mappings: dict[str, Any],
        settings: dict[str, Any] | None = None,
    ) -> None:
        assert not self.exists(index=index)
        self.created[index] = {"mappings": mappings, "settings": settings}
        self.cluster.docs[index] = {}
        self.cluster.mappings[index] = mappings
        self.cluster.settings[index] = dict(
            (settings or {}).get("index", {"number_of_replicas": "1"})
        )
        self.cluster.segments[index] = 4  # a copy writes several segments

    def refresh(self, *, index: str) -> None:
        assert index in self.cluster.docs

    def flush(self, *, index: str) -> None:
        self.flushed.append(index)

    def forcemerge(
        self, *, index: str, max_num_segments: int, wait_for_completion: bool
    ) -> dict[str, str]:
        assert wait_for_completion is False
        assert index in self.cluster.docs
        self.merged.append(index)
        self.merged_into.append(max_num_segments)
        if not self.cluster.merge_fails:
            self.cluster.segments[index] = min(
                self.cluster.segments[index], max_num_segments
            )
        return {"task": "node:2"}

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
    def __init__(self, cluster: FakeCluster) -> None:
        self.cluster = cluster
        self.cancelled: list[str] = []

    def get(self, *, task_id: str) -> dict[str, Any]:
        failed = int(self.cluster.merge_fails)
        return {
            "completed": True,
            # A copy reports failures, a merge its shards.
            "response": {
                "failures": [],
                "_shards": {
                    "total": 1,
                    "successful": 1 - failed,
                    "failed": failed,
                },
            },
        }

    def cancel(self, *, task_id: str) -> None:
        self.cancelled.append(task_id)


class FakeClusterApi:
    def __init__(self, cluster: FakeCluster) -> None:
        self.cluster = cluster
        self.waited: list[tuple[str, str]] = []

    def health(
        self,
        *,
        index: str,
        wait_for_status: str = "",
        timeout: str = "",
    ) -> dict[str, Any]:
        if wait_for_status:
            self.waited.append((index, wait_for_status))
            return {
                "status": "yellow",
                "timed_out": self.cluster.replicas_stuck,
                "initializing_shards": 0,
                "unassigned_shards": 1,
            }
        return {"status": self.cluster.health}

    def get_settings(
        self, *, include_defaults: bool, flat_settings: bool
    ) -> dict[str, Any]:
        prefix = "cluster.routing.allocation.disk.watermark."
        return {
            "persistent": {f"{prefix}high": "88%"},
            "transient": {},
            "defaults": {
                f"{prefix}low": "85%",
                f"{prefix}high": "90%",
                f"{prefix}flood_stage": "95%",
            },
        }


class FakeCat:
    def __init__(self, cluster: FakeCluster) -> None:
        self.cluster = cluster

    def segments(
        self, *, index: str, format: str, bytes: str
    ) -> list[dict[str, Any]]:
        """Each primary's segments: its chunks and store split evenly."""
        rows = []
        for name in self.cluster.resolve(index):
            count = self.cluster.segments[name]
            chunks = len(self.cluster.docs[name])
            size = self.cluster.sizes.get(name, 0)
            for i in range(count):
                row = {"shard": "0", "prirep": "p"}
                row["docs.count"] = str(chunks // count + (i < chunks % count))
                row["size"] = str(size // count + (i == 0) * (size % count))
                rows.append(row)
                rows.append({**row, "prirep": "r"})  # never counted
        return rows

    def allocation(self, *, format: str, bytes: str) -> list[dict[str, Any]]:
        return [
            {
                "node": "es-1",
                "disk.used": "222000000000",
                "disk.avail": "72000000000",
                "disk.total": "294000000000",
                "disk.percent": "75",
            },
            {"node": "UNASSIGNED", "disk.total": None},
        ]


class FakeCluster:
    """Section indexes (chunks, mappings, settings), aliases, reindex."""

    def __init__(self) -> None:
        self.docs: dict[str, dict[str, dict[str, Any]]] = {}
        self.mappings: dict[str, dict[str, Any]] = {}
        self.settings: dict[str, dict[str, Any]] = {}
        self.sizes: dict[str, int] = {}
        self.segments: dict[str, int] = {}
        self.aliases: dict[str, set[str]] = {}
        self.indices = FakeIndices(self)
        self.tasks = FakeTasks(self)
        self.cluster = FakeClusterApi(self)
        self.cat = FakeCat(self)
        self.health = "green"
        self.replicas_stuck = False
        self.lose_vector = False
        self.leases_stuck = False
        self.merge_fails = False
        self.copied_with: dict[str, Any] = {}

    def add(
        self,
        name: str,
        chunks: int,
        *,
        alias: str = "",
        mappings: dict[str, Any] | None = None,
        replicas: int = 1,
        size: int = 0,
        segments: int = 3,
    ) -> None:
        self.docs[name] = {
            str(i): {"text": f"chunk {i}", VECTOR: [0.1, 0.2, 0.3, 0.4]}
            for i in range(chunks)
        }
        self.mappings[name] = mappings or OLD_MAPPINGS
        self.settings[name] = {
            "number_of_shards": "1",
            "number_of_replicas": str(replicas),
        }
        self.sizes[name] = size
        self.segments[name] = segments
        if alias:
            self.aliases.setdefault(alias, set()).add(name)

    def resolve(self, names: str | list[str]) -> list[str]:
        if isinstance(names, list):
            return [i for name in names for i in self.resolve(name)]
        return sorted(self.aliases.get(names, ())) or [names]

    def options(self, **_: Any) -> FakeCluster:
        return self

    def ping(self) -> bool:
        return True

    def _source(self, index: str, doc: dict[str, Any]) -> dict[str, Any]:
        """What ``_source`` keeps of ``doc``: the mapping's excludes."""
        excludes = self.mappings[index].get("_source", {}).get("excludes", [])
        return {
            field: value
            for field, value in doc.items()
            if not any(fnmatchcase(field, pattern) for pattern in excludes)
        }

    def reindex(
        self,
        *,
        source: dict[str, Any],
        dest: dict[str, str],
        wait_for_completion: bool,
    ) -> dict[str, str]:
        assert wait_for_completion is False
        self.copied_with = source
        for name in self.resolve(source["index"]):
            for doc_id, doc in self.docs[name].items():
                self.docs[dest["index"]][doc_id] = self._source(name, doc)
        if self.lose_vector:
            next(iter(self.docs[dest["index"]].values())).pop(VECTOR)
        return {"task": "node:1"}

    def count(
        self, *, index: str | list[str], query: dict[str, Any] | None = None
    ) -> dict[str, int]:
        field = (query or {}).get("exists", {}).get("field")
        return {
            "count": sum(
                1
                for name in self.resolve(index)
                for doc in self.docs[name].values()
                if field is None or field in doc
            )
        }


def run(
    cluster: FakeCluster, *args: str, err: io.StringIO | None = None
) -> tuple[str, str]:
    """Run the command; ``err`` keeps its errors when it raises."""
    out, err = io.StringIO(), err or io.StringIO()
    with (
        mock.patch.object(command.Command, "_client", return_value=cluster),
        mock.patch.object(base, "POLL_INTERVAL_S", 0),
        mock.patch.object(command, "MERGE_POLL_INTERVAL_S", 0),
    ):
        call_command("reindex_sections", *args, stdout=out, stderr=err)
    return out.getvalue(), err.getvalue()


def _version_of(cluster: FakeCluster, alias: str) -> str:
    (index,) = cluster.aliases[alias]
    assert index.startswith(f"{alias}-")
    return index


def test_compacts_a_concrete_section_index() -> None:
    cluster = FakeCluster()
    cluster.add("atf_sections", 3, replicas=1)
    cluster.add("atf-1", 5, alias="atf")  # the case-law index stays

    output, _ = run(cluster, "--source", "atf", "--migrate-concrete-index")

    new_index = _version_of(cluster, "atf_sections")
    assert "atf_sections" not in cluster.docs
    # Every chunk kept its vector, which _source no longer holds.
    assert all(VECTOR in doc for doc in cluster.docs[new_index].values())
    assert cluster._source(new_index, cluster.docs[new_index]["0"]) == {
        "text": "chunk 0"
    }
    created = cluster.indices.created[new_index]
    assert (
        created["mappings"] == section_copy_mapping(OLD_MAPPINGS)["mappings"]
    )
    assert section_mapping_version(created["mappings"]) == (
        SECTION_MAPPING_VERSION
    )
    # Copied without replicas or refresh, then given the old index's.
    assert created["settings"] == {
        "index": {
            "number_of_shards": 1,
            "number_of_replicas": 0,
            "refresh_interval": "-1",
        }
    }
    assert cluster.indices.put == [
        (
            new_index,
            {"index": {"number_of_replicas": 1, "refresh_interval": None}},
        )
    ]
    assert cluster.cluster.waited == [(new_index, "green")]
    assert cluster.copied_with == {
        "index": ["atf_sections"],
        "size": command.COPY_BATCH_SIZE,
    }
    # Then merged, once the retention leases passed its last chunk.
    assert cluster.indices.flushed == [new_index]
    assert cluster.indices.merged == [new_index]
    assert cluster.segments[new_index] == 1
    assert (
        f"atf_sections: 3 documents, alias now points to {new_index} "
        f"(removed atf_sections). {new_index} merged into 1 segment(s): "
        "store 0.0 GB primaries, 0.0 GB total." in output
    )
    assert cluster.aliases["atf"] == {"atf-1"}
    assert len(cluster.docs["atf-1"]) == 5


def test_replicas_that_follow_the_nodes_keep_that_rule() -> None:
    """A section index whose replicas follow the cluster's nodes keeps the
    rule on its copy: a fixed count would turn a single node yellow."""
    cluster = FakeCluster()
    cluster.add("atf_sections-1", 2, alias="atf_sections", replicas=0)
    cluster.settings["atf_sections-1"]["auto_expand_replicas"] = "0-1"

    run(cluster, "--source", "atf")

    new_index = _version_of(cluster, "atf_sections")
    assert cluster.indices.put == [
        (
            new_index,
            {
                "index": {
                    "auto_expand_replicas": "0-1",
                    "refresh_interval": None,
                }
            },
        )
    ]


def test_a_yellow_index_is_copied_to_yellow() -> None:
    cluster = FakeCluster()
    cluster.add("vd_tc_sections-1", 2, alias="vd_tc_sections")
    cluster.health = "yellow"

    run(cluster, "--source", "vd_tc")

    new_index = _version_of(cluster, "vd_tc_sections")
    assert cluster.cluster.waited == [(new_index, "yellow")]


def test_compact_merged_indexes_are_skipped_and_never_copied() -> None:
    cluster = FakeCluster()
    compact = section_index_mapping(4)["mappings"]
    cluster.add(
        "atf_sections-1",
        2,
        alias="atf_sections",
        mappings=compact,
        segments=1,
    )

    output, _ = run(cluster, "--source", "atf")
    assert "atf_sections: already up to date, skipped." in output

    # --force would copy chunks without their vectors: refused.
    with pytest.raises(CommandError, match="a copy would lose them"):
        run(cluster, "--source", "atf", "--force")
    assert cluster.indices.created == {}
    assert cluster.indices.merged == []
    assert cluster.aliases == {"atf_sections": {"atf_sections-1"}}


def test_compact_indexes_with_several_segments_are_merged_only() -> None:
    """Built by embed_sections_to_es: merged in place, never copied."""
    cluster = FakeCluster()
    compact = section_index_mapping(4)["mappings"]
    cluster.add(
        "atf_sections-1",
        2,
        alias="atf_sections",
        mappings=compact,
        segments=5,
    )
    # A concrete index needs no --migrate-concrete-index: nothing is swapped.
    cluster.add("vd_tc_sections", 1, mappings=compact, segments=2)

    output, _ = run(cluster, "--source", "atf,vd_tc")

    assert cluster.indices.created == {}
    assert cluster.indices.merged == ["atf_sections-1", "vd_tc_sections"]
    assert cluster.aliases == {"atf_sections": {"atf_sections-1"}}
    assert (
        "atf_sections: atf_sections-1 merged into 1 segment(s): store "
        "0.0 GB primaries, 0.0 GB total." in output
    )
    output, _ = run(cluster, "--source", "atf,vd_tc")
    assert "atf_sections: already up to date, skipped." in output
    assert "vd_tc_sections: already up to date, skipped." in output


def test_a_failed_merge_keeps_the_copy_and_is_merged_by_a_rerun() -> None:
    cluster = FakeCluster()
    cluster.add("atf_sections", 3)
    cluster.merge_fails = True
    err = io.StringIO()

    with pytest.raises(CommandError, match=r"1 source\(s\) not merged"):
        run(cluster, "--source", "atf", "--migrate-concrete-index", err=err)

    # The copy is complete and swapped in; only its merge is missing.
    new_index = _version_of(cluster, "atf_sections")
    assert "atf_sections" not in cluster.docs
    assert cluster.segments[new_index] == 4
    assert "left unchanged" not in err.getvalue()
    assert "run the command again for this source" in err.getvalue()

    cluster.merge_fails = False
    output, _ = run(cluster, "--source", "atf")

    assert cluster.indices.merged == [new_index, new_index]
    assert list(cluster.indices.created) == [new_index]
    assert f"atf_sections: {new_index} merged into 1 segment(s)" in output


def test_max_segments_merges_into_that_many_and_plans_by_shard() -> None:
    cluster = FakeCluster()
    cluster.add("atf_sections", 3)
    compact = section_index_mapping(4)["mappings"]
    # Compact: one with more segments than the merge leaves, one with fewer.
    cluster.add("vd_tc_sections", 1, mappings=compact, segments=12)
    cluster.add("zh_og_sections", 1, mappings=compact, segments=7)

    output, _ = run(
        cluster,
        "--source",
        "atf,vd_tc,zh_og",
        "--migrate-concrete-index",
        "--max-segments",
        "10",
    )

    new_index = _version_of(cluster, "atf_sections")
    assert cluster.indices.merged == [new_index, "vd_tc_sections"]
    assert cluster.indices.merged_into == [10, 10]
    # The leases are waited for and the copy flushed as for one segment.
    assert cluster.indices.flushed == [new_index, "vd_tc_sections"]
    assert cluster.segments["vd_tc_sections"] == 10
    assert "zh_og_sections: already up to date, skipped." in output
    assert f"{new_index} merged into 4 segment(s)" in output


def test_dry_run_shows_what_merging_a_compact_index_rewrites() -> None:
    """Its segments are known: the merge's work, and the disk it frees."""
    cluster = FakeCluster()
    compact = section_index_mapping(4)["mappings"]
    # Swapped in unmerged (--no-merge, or a merge Elasticsearch dropped).
    cluster.add(
        "chambre_penale_sections-1",
        12,
        alias="chambre_penale_sections",
        mappings=compact,
        replicas=0,
        size=12_000_000_000,
        segments=12,
    )

    output, _ = run(
        cluster,
        "--source",
        "chambre_penale",
        "--dry-run",
        "--max-segments",
        "10",
    )

    # The 3 smallest of its 12 segments are rewritten, the 9 largest left.
    assert output.splitlines()[1:3] == [
        "  merge into at most 10 segments per shard: rewrites 3 chunks in 3 "
        "segment(s) (3.0 GB now, about 0.0 GB merged), leaves 9.0 GB as it "
        "is; the HNSW graph is built again over 3 chunks in one shard, "
        "reading their int8 vectors (0.0 GB) at random: minutes to hours "
        "while they fit in the page cache, days when they do not. It cannot "
        "be cancelled.",
        "  disk used: about 222.0 GB (76%) at the peak, 219.0 GB (74%) after.",
    ]
    assert cluster.indices.merged == []


def test_a_large_index_left_in_segments_says_what_a_full_merge_frees() -> None:
    cluster = FakeCluster()
    cluster.add("vd_tc_sections", 4, replicas=0)
    run(cluster, "--source", "vd_tc", "--migrate-concrete-index", "--no-merge")
    new_index = _version_of(cluster, "vd_tc_sections")
    # 4 chunks of 4 dims are about 4 KB once merged: 1 GB of recovery source.
    cluster.sizes[new_index] = 1_000_000_000

    # Its 4 segments are not above 4: nothing to merge.
    output, _ = run(cluster, "--source", "vd_tc", "--max-segments", "4")
    assert output.splitlines() == [
        "vd_tc_sections: already up to date, skipped.",
        "Nothing to rebuild.",
    ]
    output, _ = run(cluster, "--source", "vd_tc", "--max-segments", "3")
    assert (
        f"vd_tc_sections: {new_index} merged into 3 segment(s): store 1.0 GB "
        "primaries, 1.0 GB total. About 0.0 GB total once merged into one "
        "segment per shard: run the command again for this source "
        "(--max-segments 1, the default), off-hours." in output
    )
    output, _ = run(cluster, "--source", "vd_tc")
    assert f"{new_index} merged into 1 segment(s): store 1.0 GB" in output
    assert "About" not in output


def test_no_merge_swaps_the_copy_in_and_a_rerun_merges_it() -> None:
    cluster = FakeCluster()
    cluster.add("atf_sections", 3)

    output, _ = run(
        cluster, "--source", "atf", "--migrate-concrete-index", "--no-merge"
    )

    # Copied, checked and swapped as always; no lease wait, flush or merge.
    new_index = _version_of(cluster, "atf_sections")
    assert "atf_sections" not in cluster.docs
    assert cluster.cluster.waited == [(new_index, "green")]
    assert cluster.indices.flushed == []
    assert cluster.indices.merged == []
    assert cluster.segments[new_index] == 4
    assert (
        f"atf_sections: 3 documents, alias now points to {new_index} "
        f"(removed atf_sections). {new_index} not merged (--no-merge): store "
        "0.0 GB primaries, 0.0 GB total." in output
    )

    # Compact now: --no-merge leaves it alone, a run without merges it.
    output, _ = run(cluster, "--source", "atf", "--no-merge")
    assert "atf_sections: already up to date, skipped." in output
    output, _ = run(cluster, "--source", "atf")
    assert cluster.indices.merged == [new_index]
    assert cluster.indices.merged_into == [1]
    assert list(cluster.indices.created) == [new_index]
    assert f"atf_sections: {new_index} merged into 1 segment(s)" in output


@pytest.mark.parametrize(
    "args",
    [
        ("--no-merge", "--max-segments", "3"),
        ("--max-segments", "0"),
        ("--max-segments", "ten"),
    ],
)
def test_merge_options_are_checked(args: tuple[str, ...]) -> None:
    cluster = FakeCluster()
    cluster.add("atf_sections", 1)

    with pytest.raises(CommandError):
        run(cluster, "--source", "atf", *args)
    assert cluster.indices.created == {}


def test_retention_leases_that_lag_leave_the_copy_unmerged() -> None:
    cluster = FakeCluster()
    cluster.add("atf_sections", 3)
    cluster.leases_stuck = True

    with (
        mock.patch.object(command, "LEASES_TIMEOUT_S", 0),
        pytest.raises(CommandError, match="retention leases of 2 shard"),
    ):
        run(cluster, "--source", "atf", "--migrate-concrete-index")

    # Neither the primary nor its replica: a merge now would keep the
    # recovery source, so it is not started.
    assert cluster.indices.merged == []
    assert _version_of(cluster, "atf_sections") in cluster.docs


def test_a_copy_without_every_vector_is_not_swapped_in() -> None:
    cluster = FakeCluster()
    cluster.add("atf_sections", 3)
    cluster.lose_vector = True

    with pytest.raises(CommandError, match="2 of 3 chunks of the copy have"):
        run(cluster, "--source", "atf", "--migrate-concrete-index")

    (created,) = cluster.indices.created
    assert cluster.indices.deleted == [created]
    assert set(cluster.docs) == {"atf_sections"}
    assert cluster.aliases == {}


def test_replicas_that_are_never_allocated_leave_the_source_alone() -> None:
    cluster = FakeCluster()
    cluster.add("atf_sections", 1)
    cluster.replicas_stuck = True

    with (
        mock.patch.object(command, "REPLICAS_TIMEOUT_S", 0),
        pytest.raises(CommandError, match="did not get green"),
    ):
        run(cluster, "--source", "atf", "--migrate-concrete-index")

    assert set(cluster.docs) == {"atf_sections"}
    assert cluster.aliases == {}


def test_several_indexes_behind_the_alias_are_refused() -> None:
    cluster = FakeCluster()
    cluster.add("atf_sections-1", 1, alias="atf_sections")
    cluster.add("atf_sections-2", 1, alias="atf_sections")

    with pytest.raises(CommandError, match="a section index is one index"):
        run(cluster, "--source", "atf")
    assert cluster.indices.created == {}


def test_smallest_first_and_dry_run_sizes() -> None:
    cluster = FakeCluster()
    cluster.add("chambre_civile_sections", 4, replicas=0, size=62_400_000_000)
    cluster.add("atf_sections", 2, replicas=1, size=16_000_000_000)
    cluster.add(
        "bundesgericht_sections-1",
        3,
        alias="bundesgericht_sections",
        mappings=section_index_mapping(4)["mappings"],
        replicas=0,
        size=1_000_000_000,
        segments=7,
    )

    output, _ = run(cluster, "--all", "--dry-run", "--migrate-concrete-index")

    def graph(chunks: int) -> str:
        return (
            f"the HNSW graph is built again over {chunks} chunks in one "
            "shard, reading their int8 vectors (0.0 GB) at random: minutes "
            "to hours while they fit in the page cache, days when they do "
            "not. It cannot be cancelled."
        )

    def one_segment(chunks: int) -> str:
        return (
            "  merge into one segment per shard: every chunk is rewritten and "
            + graph(chunks)
        )

    # Disk used: 222 GB of 294 GB; each source's peak and what is left. The
    # segments of the compact index are known: what its merge rewrites too.
    assert output.splitlines() == [
        "bundesgericht_sections: would merge bundesgericht_sections-1 "
        "(7 segments in its largest shard, 1 shard(s)): 3 chunks of 4 dims, "
        "0 replica(s); store 1.0 GB primaries, 1.0 GB total; about 0.0 GB "
        "total once compacted.",
        "  merge into one segment per shard: rewrites 3 chunks in 7 "
        "segment(s) (1.0 GB now, about 0.0 GB merged); " + graph(3),
        "  disk used: about 222.0 GB (76%) at the peak, 221.0 GB (75%) after.",
        "atf_sections: would compact atf_sections: 2 chunks of 4 dims, "
        "1 replica(s); store 16.0 GB primaries, 32.0 GB total; about 0.0 GB "
        "total once compacted.",
        one_segment(2),
        "  disk used: about 253.0 GB (86%) at the peak, 189.0 GB (64%) after.",
        "chambre_civile_sections: would compact chambre_civile_sections: 4 "
        "chunks of 4 dims, 0 replica(s); store 62.4 GB primaries, 62.4 GB "
        "total; about 0.0 GB total once compacted.",
        one_segment(4),
        "  disk used: about 251.4 GB (86%) at the peak, 126.6 GB (43%) after.",
        "disk of es-1: 72.0 GB free of 294.0 GB (75 % used).",
        "disk watermarks: low 85%, high 88%, flood_stage 95%.",
    ]
    assert cluster.indices.created == {}
    assert cluster.indices.merged == []

    # Merging into ten segments per shard: the compact index in seven is
    # left alone, and the copies may keep their size, so the disk after
    # each source is a range and the peaks count the worst case.
    output, _ = run(
        cluster,
        "--all",
        "--dry-run",
        "--migrate-concrete-index",
        "--max-segments",
        "10",
    )
    ten = (
        "  merge into at most 10 segments per shard: only the smallest "
        "segments of a shard are rewritten, as many as it takes to leave 10, "
        "the most recent ones, which hold most of the recovery source left "
        "after the copy. Cheaper than one segment, but the segments left "
        "keep theirs."
    )
    assert output.splitlines() == [
        "bundesgericht_sections: already up to date, skipped.",
        "atf_sections: would compact atf_sections: 2 chunks of 4 dims, "
        "1 replica(s); store 16.0 GB primaries, 32.0 GB total; about 0.0 GB "
        "total once compacted.",
        ten,
        "  disk used: about 254.0 GB (86%) at the peak, between 190.0 GB "
        "(65%) and 222.0 GB (76%) after.",
        "chambre_civile_sections: would compact chambre_civile_sections: 4 "
        "chunks of 4 dims, 0 replica(s); store 62.4 GB primaries, 62.4 GB "
        "total; about 0.0 GB total once compacted.",
        ten,
        "  disk used: about 284.4 GB (97%) at the peak, between 127.6 GB "
        "(43%) and 222.0 GB (76%) after.",
        "disk of es-1: 72.0 GB free of 294.0 GB (75 % used).",
        "disk watermarks: low 85%, high 88%, flood_stage 95%.",
    ]

    output, _ = run(
        cluster, "--all", "--dry-run", "--migrate-concrete-index", "--no-merge"
    )
    lines = output.splitlines()
    assert lines[0] == "bundesgericht_sections: already up to date, skipped."
    assert (
        lines[2]
        == lines[5]
        == (
            "  no merge (--no-merge): every segment keeps the recovery source it "
            "holds until the command, run again for this source, merges it "
            "(--dry-run then shows what that merge rewrites)."
        )
    )
    assert lines[6] == (
        "  disk used: about 284.4 GB (97%) at the peak, between 127.6 GB "
        "(43%) and 222.0 GB (76%) after."
    )
    assert cluster.indices.merged == []

    output, _ = run(cluster, "--all", "--migrate-concrete-index")
    rebuilding = [line for line in output.splitlines() if "rebuilding" in line]
    assert rebuilding == [
        "bundesgericht_sections: rebuilding…",
        "atf_sections: rebuilding…",
        "chambre_civile_sections: rebuilding…",
    ]


def test_the_estimate_counts_five_bytes_per_dimension() -> None:
    size = command.IndexSize(
        chunks=2_205_569,
        dims=3072,
        shards=1,
        replicas=1,
        segments=1,
        primaries=0,
        total=0,
        shard_segments=1,
        shard_chunks=2_205_569,
    )
    assert 35e9 < size.estimate < 37e9
    assert size.estimate_total == 2 * size.estimate
    # What a merge into one segment reads at random: 6.8 GB of int8 vectors.
    assert (
        "2,205,569 chunks in one shard, reading their int8 vectors (6.8 GB)"
        in (command._graph_cost(size.shard_chunks, size.dims))
    )


# -- against a disposable cluster ---------------------------------------------

VECTORS = {
    "1": [1.0, 0.0, 0.0, 0.0],
    "2": [0.0, 1.0, 0.0, 0.0],
    "3": [0.0, 0.0, 1.0, 0.0],
}


@pytest.fixture
def es(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Any, str]]:
    """A client for ``TEST_ES_URL`` and an alias name of its own.

    The command's ``atf`` source is pointed at that alias, never at a real
    source's section index; every index named after it is deleted after.
    """
    url = os.environ.get("TEST_ES_URL", "")
    if not url:
        pytest.skip("TEST_ES_URL is not set")
    from elasticsearch import Elasticsearch

    client = Elasticsearch(url, request_timeout=60)
    if not client.ping():
        pytest.skip(f"No Elasticsearch at {url}")
    alias = f"test-reindex-sections-{uuid.uuid4().hex[:8]}"
    monkeypatch.setattr(command.Command, "_alias", lambda self, source: alias)
    try:
        yield client, alias
    finally:
        for name in client.indices.get(index=f"{alias}*"):
            client.indices.delete(index=name, ignore_unavailable=True)


def _write_chunks(client: Any, index: str, *, refresh_each: bool) -> None:
    for doc_id, vector in VECTORS.items():
        client.index(
            index=index,
            id=doc_id,
            document={
                "record_key": "ATF-1",
                "source": "atf",
                "section": "Majeure",
                "text": f"chunk {doc_id}",
                VECTOR: vector,
            },
            refresh=refresh_each,
        )
    client.indices.refresh(index=index)


def _run_real(client: Any, *args: str) -> str:
    out = io.StringIO()
    with (
        mock.patch.object(command.Command, "_client", return_value=client),
        mock.patch.object(base, "POLL_INTERVAL_S", 0.5),
        mock.patch.object(command, "MERGE_POLL_INTERVAL_S", 0.2),
    ):
        call_command("reindex_sections", "--source", "atf", *args, stdout=out)
    return out.getvalue()


def _check_search(client: Any, alias: str) -> str:
    """kNN finds the chunks, whose ``_source`` lacks the vector."""
    (index,) = client.indices.get_alias(name=alias)
    assert index.startswith(f"{alias}-")
    mappings = client.indices.get_mapping(index=alias)[index]["mappings"]
    assert section_mapping_version(mappings) == SECTION_MAPPING_VERSION
    assert client.get(index=alias, id="2")["_source"] == {
        "record_key": "ATF-1",
        "source": "atf",
        "section": "Majeure",
        "text": "chunk 2",
    }
    hits = client.search(
        index=alias,
        knn={
            "field": VECTOR,
            "query_vector": [0.1, 0.9, 0.0, 0.0],
            "k": 3,
            "num_candidates": 10,
            "filter": [{"term": {"record_key": "ATF-1"}}],
        },
        source=["section", "text"],
    )["hits"]["hits"]
    assert [hit["_id"] for hit in hits] == ["2", "1", "3"]
    segments = client.indices.stats(index=index, metric="segments")
    assert segments["indices"][index]["primaries"]["segments"]["count"] == 1
    return str(index)


def test_compacts_a_real_index(es: tuple[Any, str]) -> None:
    """The whole command on ``TEST_ES_URL``: kNN works on the copy."""
    client, alias = es
    client.indices.create(
        index=alias,
        mappings=OLD_MAPPINGS,
        settings={"number_of_replicas": 0},
    )
    _write_chunks(client, alias, refresh_each=False)

    output = _run_real(client, "--migrate-concrete-index")

    index = _check_search(client, alias)
    assert f"{index} merged into 1 segment(s)" in output
    settings = client.indices.get_settings(index=index)[index]["settings"]
    assert settings["index"]["number_of_replicas"] == "0"
    assert "refresh_interval" not in settings["index"]


def _recovery_source(client: Any, index: str) -> int:
    """Bytes of ``index``'s ``_recovery_source`` (read from every segment)."""
    fields = client.indices.disk_usage(index=index, run_expensive_tasks=True)[
        index
    ]["fields"]
    return int(fields.get("_recovery_source", {}).get("total_in_bytes", 0))


def _compact_index(client: Any, alias: str) -> str:
    """A compact index behind ``alias``, one chunk per segment (3)."""
    index = f"{alias}-1"
    body = section_index_mapping(4)
    body["settings"] = {**body.get("settings", {}), "number_of_replicas": 0}
    client.indices.create(index=index, **body)
    client.indices.put_alias(index=index, name=alias)
    _write_chunks(client, alias, refresh_each=True)
    return index


def test_merging_drops_the_recovery_source(es: tuple[Any, str]) -> None:
    """A compact index in several segments is merged, never copied.

    Its chunks were indexed with a filtered ``_source``, so Elasticsearch
    kept each one's whole source as ``_recovery_source`` until the merge.
    """
    client, alias = es
    index = _compact_index(client, alias)
    assert _recovery_source(client, index) > 0

    output = _run_real(client)

    assert _check_search(client, alias) == index
    assert f"{alias}: {index} merged into 1 segment(s)" in output
    assert _recovery_source(client, index) == 0


def test_a_merge_into_several_segments_keeps_the_rest(
    es: tuple[Any, str],
) -> None:
    """Only the segments a merge rewrites lose their recovery source.

    Into 2 segments, Elasticsearch merges the 2 smallest of the 3 and
    leaves the third as it is; a run with the default merges it.
    """
    client, alias = es
    index = _compact_index(client, alias)
    before = _recovery_source(client, index)
    # The dry run reads the segments: 2 of the 3 one-chunk segments.
    assert (
        "merge into at most 2 segments per shard: rewrites 2 chunks in 2 "
        "segment(s)" in _run_real(client, "--max-segments", "2", "--dry-run")
    )

    output = _run_real(client, "--max-segments", "2")

    assert f"{alias}: {index} merged into 2 segment(s)" in output
    assert 0 < _recovery_source(client, index) < before
    assert f"{alias}: already up to date, skipped." in _run_real(
        client, "--max-segments", "2"
    )
    output = _run_real(client)
    assert f"{alias}: {index} merged into 1 segment(s)" in output
    assert _check_search(client, alias) == index
    assert _recovery_source(client, index) == 0


def test_no_merge_swaps_a_real_copy_in_and_leaves_it_whole(
    es: tuple[Any, str],
) -> None:
    """The copy is searchable unmerged; a later run merges it."""
    client, alias = es
    client.indices.create(
        index=alias,
        mappings=OLD_MAPPINGS,
        settings={"number_of_replicas": 0},
    )
    _write_chunks(client, alias, refresh_each=False)

    output = _run_real(client, "--migrate-concrete-index", "--no-merge")

    (index,) = client.indices.get_alias(name=alias)
    assert f"{index} not merged (--no-merge)" in output
    assert _recovery_source(client, index) > 0
    # A chunk written since, as embed_sections_to_es would: a 2nd segment.
    client.index(
        index=alias,
        id="4",
        document={
            "record_key": "ATF-2",
            "source": "atf",
            "section": "Conclusion",
            "text": "chunk 4",
            VECTOR: [0.0, 0.0, 0.0, 1.0],
        },
        refresh=True,
    )
    output = _run_real(client)
    assert f"{alias}: {index} merged into 1 segment(s)" in output
    assert _check_search(client, alias) == index
    assert _recovery_source(client, index) == 0
