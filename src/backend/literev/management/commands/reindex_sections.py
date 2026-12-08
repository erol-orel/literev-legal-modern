"""Compact the section indexes: copy each without the vector in ``_source``.

Section indexes built before section mapping version 1 store every chunk's
vector twice: indexed (raw float32, an int8 copy and the HNSW graph, what
the ``knn`` search reads) and as JSON text in ``_source``, about two thirds
of the index. This command copies ``<source>_sections`` inside Elasticsearch
(``_reindex`` reads the vectors from the old ``_source``, nothing is
embedded again) into ``<source>_sections-<timestamp>`` created with
:func:`lr_search.section_copy_mapping` (same fields, same vector ``dims``,
similarity and index options, the vector left out of ``_source``), points
the alias ``<source>_sections`` at the copy and deletes the old index in one
``_aliases`` call, then merges the copy. The copy, wait, cancel-and-clean-up
and swap are ``reindex_case_law``'s, with the same options.

The merge is what makes the copy small. Elasticsearch keeps the whole
original source of every chunk indexed with a filtered ``_source``
(``_recovery_source``, for replicas and peer recoveries) until a merge
rewrites the chunk after every shard copy's retention lease has passed it:
right after the copy, the copy is as large as the old index. After the swap
the command waits until the leases have passed the copy's last operation
(Elasticsearch syncs them every 30 s), flushes it and force-merges it into
one segment per shard, which drops the recovery source. Merging after the
swap keeps the peak at one extra copy of the index; before it, the old
index, the copy and the merged copy would be on disk together.

What else it adds for the section indexes:

- the copy is made with the old index's number of shards, no replica and no
  refresh; then it gets the old index's replicas and refresh interval, and
  the swap waits until its replicas are allocated (the old index's health);
- before the swap every chunk of the copy must have a vector;
- an index whose ``_source`` already lacks the vectors is never copied, even
  with ``--force`` (its copy would have none). It is merged when it has
  more than one segment per shard: an index built by
  ``embed_sections_to_es``, or one whose merge failed;
- sources are compacted smallest first, and ``--dry-run`` prints each
  index's chunks, dims, replicas, store size and estimated size once
  compacted, the disk used during and after each source (summed over the
  data nodes), the free disk of every data node and the disk watermarks.

Examples
--------
Plan, with sizes and disk::

    python manage.py reindex_sections --all --dry-run

Compact one source (the indexes built before aliases are concrete)::

    python manage.py reindex_sections --source atf --migrate-concrete-index

Run it per source, smallest first, checking the disk before each: the copy
needs room for a second copy of the index until the swap deletes the old
one. Writes into a section index during its copy are not carried over
(pause ``embed_sections_to_es`` for that source). A merge that fails after
the swap leaves the copy in place, complete and searchable but not yet
smaller; the command exits with an error and running it again for that
source merges it. Stopping the command during a merge does not stop the
merge in Elasticsearch. See docs/hybrid-retrieval.md.
"""

from __future__ import annotations

import dataclasses
import time

from typing import Any

from django.core.management.base import CommandError

from literev.management.commands import reindex_case_law as base
from lr_search import (
    SECTION_MAPPING_VERSION,
    section_copy_mapping,
    section_index_name,
    section_mapping_version,
    vectors_in_source,
)
from lr_search.hybrid import DEFAULT_VECTOR_FIELD

# How long the copy's replicas may take to be allocated.
REPLICAS_TIMEOUT_S = 3600.0
# How long the retention leases may take to pass the copy's last operation
# (Elasticsearch syncs them every 30 s).
LEASES_TIMEOUT_S = 600.0
# Between two checks of a merge, which takes hours on the largest index.
MERGE_POLL_INTERVAL_S = 30.0
# Chunks per batch of the copy: a chunk's source holds its vector as
# 40-70 KB of JSON, so the default 1,000 would make batches of 70 MB.
COPY_BATCH_SIZE = 250
# Estimate of a compact chunk: 4 bytes per dimension for the float32
# vector, 1 for its int8 copy, plus the HNSW graph, text and ids
# (measured: 15.4 KB of vector data per 3,072-dim chunk).
_BYTES_PER_DIM = 5
_BYTES_PER_CHUNK = 1_000
_WATERMARKS = ("low", "high", "flood_stage")


@dataclasses.dataclass(frozen=True)
class SectionPlan(base.Plan):
    """What to do with one section index.

    ``merge_only`` is set for an index whose ``_source`` already lacks the
    vectors but that has not been merged: it is merged, never copied.
    """

    merge_only: bool = False


@dataclasses.dataclass(frozen=True)
class IndexSize:
    """What one section index holds and takes on disk."""

    chunks: int
    dims: int
    shards: int
    replicas: int
    segments: int
    primaries: int
    total: int

    @property
    def estimate(self) -> int:
        """Bytes of the primaries once compacted and merged, an estimate."""
        return self.chunks * (self.dims * _BYTES_PER_DIM + _BYTES_PER_CHUNK)

    @property
    def estimate_total(self) -> int:
        """Bytes of every shard copy once compacted and merged."""
        return self.estimate * (1 + self.replicas)


def _gb(size: int) -> str:
    return f"{size / 1e9:,.1f} GB"


def _merge_only(plan: base.Plan) -> bool:
    return isinstance(plan, SectionPlan) and plan.merge_only


class Command(base.Command):
    help = (
        "Compact the section indexes (<source>_sections): copy each "
        "without the vector in _source, swap their alias, merge the copy."
    )

    # The copy swapped in by the last _rebuild, and the sources whose merge
    # failed (set by handle).
    _copied: str
    _merge_failures: list[str]

    def _alias(self, source: str) -> str:
        return section_index_name(source)

    def _is_current(self, mappings: dict[str, Any]) -> bool:
        return section_mapping_version(mappings) >= SECTION_MAPPING_VERSION

    def _mappings(self, client: Any, index: str) -> dict[str, Any]:
        return dict(
            base._body(client.indices.get_mapping(index=index))[index][
                "mappings"
            ]
        )

    def _settings(self, client: Any, index: str) -> dict[str, Any]:
        return dict(
            base._body(client.indices.get_settings(index=index))[index][
                "settings"
            ]["index"]
        )

    def _plan(
        self, client: Any, source: str, replace_concrete: bool
    ) -> base.Plan:
        found = super()._plan(client, source, replace_concrete)
        plan = SectionPlan(
            source=found.source,
            state=found.state,
            current=found.current,
            refusal=found.refusal,
        )
        if not plan.state.exists:
            return plan
        alias = plan.state.alias
        if len(plan.state.indices) > 1:
            return dataclasses.replace(
                plan,
                refusal=(
                    f"'{alias}' names {', '.join(plan.state.indices)}: a "
                    "section index is one index."
                ),
            )
        (index,) = plan.state.indices
        if vectors_in_source(self._mappings(client, index)):
            return plan
        # Compact already: merged if need be (no swap, so no refusal), never
        # copied.
        size = self._size(client, index)
        if size.segments > size.shards:
            return dataclasses.replace(
                plan, current=False, refusal="", merge_only=True
            )
        return dataclasses.replace(
            plan,
            current=True,
            refusal=(
                f"the vectors of '{alias}' are not in _source: a copy would "
                "lose them. Rebuild it with embed_sections_to_es --recreate."
            ),
        )

    # -- the copy --------------------------------------------------------

    def _index_body(self, client: Any, plan: base.Plan) -> dict[str, Any]:
        (index,) = plan.state.indices
        settings = self._settings(client, index)
        return {
            **section_copy_mapping(self._mappings(client, index)),
            # Replicas come once the copy is complete, as files copied from
            # the primary: indexing them with it would build every HNSW
            # graph twice and need their disk from the start.
            "settings": {
                "index": {
                    "number_of_shards": int(settings["number_of_shards"]),
                    "number_of_replicas": 0,
                    "refresh_interval": "-1",
                }
            },
        }

    def _copy_source(self, indices: list[str]) -> dict[str, Any]:
        return {"index": indices, "size": COPY_BATCH_SIZE}

    def _finish_copy(
        self, client: Any, plan: base.Plan, new_index: str
    ) -> None:
        self._copied = new_index
        (index,) = plan.state.indices
        settings = self._settings(client, index)
        client.indices.put_settings(
            index=new_index,
            settings={
                "index": {
                    "number_of_replicas": int(
                        settings.get("number_of_replicas", 1)
                    ),
                    # None resets the interval to the cluster default.
                    "refresh_interval": settings.get("refresh_interval"),
                }
            },
        )
        client.indices.refresh(index=new_index)
        expected = base._body(client.count(index=index))["count"]
        vectors = base._body(
            client.count(
                index=new_index,
                query={"exists": {"field": DEFAULT_VECTOR_FIELD}},
            )
        )["count"]
        if vectors != expected:
            raise base.RebuildFailed(
                f"{vectors} of {expected} chunks of the copy have a vector"
            )
        self._wait_for_replicas(client, index, new_index)

    def _wait_for_replicas(
        self, client: Any, index: str, new_index: str
    ) -> None:
        """Wait until the copy is as healthy as ``index``.

        Raises
        ------
        RebuildFailed
            When its replicas are not allocated within
            :data:`REPLICAS_TIMEOUT_S` (e.g. a node is past the low disk
            watermark).
        """
        status = base._body(client.cluster.health(index=index))["status"]
        wanted = "green" if status == "green" else "yellow"
        deadline = time.monotonic() + REPLICAS_TIMEOUT_S
        while True:
            # Answers 408 with ``timed_out`` while the status is not reached.
            health = base._body(
                client.options(ignore_status=408).cluster.health(
                    index=new_index, wait_for_status=wanted, timeout="30s"
                )
            )
            if not health.get("timed_out"):
                return
            if time.monotonic() > deadline:
                raise base.RebuildFailed(
                    f"the copy did not get {wanted} within "
                    f"{REPLICAS_TIMEOUT_S:.0f} s (see GET "
                    "_cluster/allocation/explain and the disk watermarks)"
                )
            self.stdout.write(
                f"  waiting for the copy's replicas: "
                f"{health.get('initializing_shards', 0)} initializing, "
                f"{health.get('unassigned_shards', 0)} unassigned…"
            )
            time.sleep(base.POLL_INTERVAL_S)

    # -- the merge -------------------------------------------------------

    def _rebuild(
        self, client: Any, plan: base.Plan, replace_concrete: bool
    ) -> str:
        alias = plan.state.alias
        if _merge_only(plan):
            (index,) = plan.state.indices
            done = f"{alias}:"
        else:
            done = super()._rebuild(client, plan, replace_concrete)
            index = self._copied
        try:
            self._merge(client, index)
        except Exception as error:
            # The copy is swapped in: complete and searchable, only larger.
            self._merge_failures.append(f"{alias}: {error}")
            self.stderr.write(
                f"{alias}: merging {index} failed: {error}. It is complete "
                "and searchable but keeps the recovery source; run the "
                "command again for this source to merge it."
            )
            return f"{done} {index} not merged."
        size = self._size(client, index)
        return (
            f"{done} {index} merged into {size.segments} segment(s): store "
            f"{_gb(size.primaries)} primaries, {_gb(size.total)} total."
        )

    def _merge(self, client: Any, index: str) -> None:
        """Merge ``index`` into one segment per shard.

        Raises
        ------
        RebuildFailed
            When the retention leases do not pass the index's last
            operation within :data:`LEASES_TIMEOUT_S` (a merge would keep
            the recovery source), or the merge fails on a shard.
        """
        self._wait_for_leases(client, index)
        client.indices.flush(index=index)
        task_id = base._body(
            client.indices.forcemerge(
                index=index, max_num_segments=1, wait_for_completion=False
            )
        )["task"]
        while not (task := self._task(client, task_id)).get("completed"):
            self.stdout.write(
                f"  merging {index}: "
                f"{self._size(client, index).segments} segments…"
            )
            time.sleep(MERGE_POLL_INTERVAL_S)
        shards = task.get("response", {}).get("_shards", {})
        if task.get("error") or shards.get("failed"):
            raise base.RebuildFailed(
                "the merge failed: "
                f"{task.get('error') or shards.get('failures') or shards}"
            )

    def _leases_behind(self, client: Any, index: str) -> int:
        """Shard copies of ``index`` that still retain its last operation.

        A merge keeps the recovery source of every operation at or above a
        retention lease of the shard.
        """
        shards = base._body(client.indices.stats(index=index, level="shards"))[
            "indices"
        ][index]["shards"]
        return sum(
            1
            for copies in shards.values()
            for copy in copies
            if any(
                lease["retaining_seq_no"] <= copy["seq_no"]["max_seq_no"]
                for lease in copy.get("retention_leases", {}).get("leases", [])
            )
        )

    def _wait_for_leases(self, client: Any, index: str) -> None:
        deadline = time.monotonic() + LEASES_TIMEOUT_S
        while behind := self._leases_behind(client, index):
            if time.monotonic() > deadline:
                raise base.RebuildFailed(
                    f"the retention leases of {behind} shard copy(ies) of "
                    f"{index} did not pass its last operation within "
                    f"{LEASES_TIMEOUT_S:.0f} s (see GET "
                    f"{index}/_stats?level=shards)"
                )
            self.stdout.write(
                f"  waiting for the retention leases of {index} "
                f"({behind} shard copy(ies) behind)…"
            )
            time.sleep(base.POLL_INTERVAL_S)

    # -- planning output -------------------------------------------------

    def _size(self, client: Any, index: str) -> IndexSize:
        stats = base._body(
            client.indices.stats(index=index, metric="docs,store,segments")
        )["indices"][index]
        settings = self._settings(client, index)
        vector = (
            self._mappings(client, index)
            .get("properties", {})
            .get(DEFAULT_VECTOR_FIELD, {})
        )
        return IndexSize(
            chunks=int(stats["primaries"]["docs"]["count"]),
            dims=int(vector.get("dims", 0)),
            shards=int(settings.get("number_of_shards", 1)),
            replicas=int(settings.get("number_of_replicas", 0)),
            segments=int(stats["primaries"]["segments"]["count"]),
            primaries=int(stats["primaries"]["store"]["size_in_bytes"]),
            total=int(stats["total"]["store"]["size_in_bytes"]),
        )

    def _order(self, client: Any, plans: list[base.Plan]) -> list[base.Plan]:
        # Each swap frees more than its copy took, so the small indexes
        # make room for the large ones.
        return sorted(
            plans,
            key=lambda plan: self._size(client, plan.state.indices[0]).total,
        )

    def _nodes(self, client: Any) -> list[dict[str, Any]]:
        """The data nodes' disk (``_cat/allocation``, in bytes)."""
        return [
            node
            for node in base._body(
                client.cat.allocation(format="json", bytes="b")
            )
            if node.get("disk.total")  # not the UNASSIGNED row
        ]

    def _disk(self, client: Any) -> list[str]:
        lines = [
            f"disk of {node['node']}: {_gb(int(node['disk.avail']))} free "
            f"of {_gb(int(node['disk.total']))} "
            f"({node['disk.percent']} % used)."
            for node in self._nodes(client)
        ]
        flat = base._body(
            client.cluster.get_settings(
                include_defaults=True, flat_settings=True
            )
        )
        merged = {**flat.get("defaults", {}), **flat.get("persistent", {})}
        merged.update(flat.get("transient", {}))
        prefix = "cluster.routing.allocation.disk.watermark."
        marks = ", ".join(
            f"{name} {merged.get(prefix + name, '?')}" for name in _WATERMARKS
        )
        lines.append(f"disk watermarks: {marks}.")
        return lines

    def _dry_run_report(
        self, client: Any, plans: list[base.Plan]
    ) -> list[str]:
        nodes = self._nodes(client)
        used = sum(int(node["disk.used"]) for node in nodes)
        capacity = sum(int(node["disk.total"]) for node in nodes)

        def share(size: int) -> str:
            return f" ({size / capacity:.0%})" if capacity else ""

        lines = []
        for plan in plans:
            alias = plan.state.alias
            if plan.refusal:
                lines.append(f"{alias}: would be refused: {plan.refusal}")
                continue
            (index,) = plan.state.indices
            size = self._size(client, index)
            after = min(size.total, size.estimate_total)
            if _merge_only(plan):
                action = (
                    f"would merge {index} ({size.segments} segments, "
                    f"{size.shards} shard(s))"
                )
                # The merged segments are written beside the old ones.
                peak = used + after
            else:
                action = f"would compact {index}"
                # A second copy of the index until the swap deletes it.
                peak = used + size.total
            lines.append(
                f"{alias}: {action}: {size.chunks:,} chunks of {size.dims} "
                f"dims, {size.replicas} replica(s); store "
                f"{_gb(size.primaries)} primaries, {_gb(size.total)} total; "
                f"about {_gb(after)} total once compacted."
            )
            used += after - size.total
            lines.append(
                f"  disk used: about {_gb(peak)}{share(peak)} at the peak, "
                f"{_gb(used)}{share(used)} after."
            )
        return lines + self._disk(client)

    # -- entry point -----------------------------------------------------

    def handle(self, *args: Any, **options: Any) -> None:
        self._merge_failures = []
        messages = []
        try:
            super().handle(*args, **options)
        except CommandError as error:
            messages.append(str(error))
        if self._merge_failures:
            messages.append(
                f"{len(self._merge_failures)} source(s) not merged (run the "
                "command again for them): " + "; ".join(self._merge_failures)
            )
        if messages:
            raise CommandError(" ".join(messages))
