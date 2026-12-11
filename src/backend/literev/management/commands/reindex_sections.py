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
rewrites the chunk after every shard copy's retention lease has passed it.
Right after a short copy, the copy is as large as the old index; during a
long one, Elasticsearch's own merges already drop it from the older chunks,
and the most recent segments, the smallest, keep it. After the swap the
command waits until the leases have passed the copy's last operation
(Elasticsearch syncs them every 30 s), flushes it and force-merges it.
Merging after the swap keeps the peak at one extra copy of the index;
before it, the old index, the copy and the merged copy would be on disk
together. The merge is chosen with:

- ``--max-segments 1`` (the default): one segment per shard. Every chunk
  is rewritten, so all the recovery source goes, but each shard's HNSW
  graph is built again over all its chunks: hours to days on the largest
  indexes when their int8 vectors do not fit in the page cache, and a force
  merge cannot be cancelled (only a restart of the node stops it);
- ``--max-segments N``: at most N segments per shard. Elasticsearch merges
  only the smallest segments of a shard, as many as it takes to leave N
  (none when it has no more): after a long copy, the recent ones that hold
  most of the recovery source left, for a fraction of the cost. The
  segments it leaves keep theirs until a later merge into one segment;
- ``--no-merge``: none. The copy is swapped in as it is.

Running the command again for a source merges an index left with more
segments per shard than the merge leaves: after ``--no-merge`` or ``N``,
off-hours, or after a merge that failed or that a restart stopped.

What else it adds for the section indexes:

- the copy is made with the old index's number of shards, no replica and no
  refresh; then it gets the old index's replicas and refresh interval, and
  the swap waits until its replicas are allocated (the old index's health);
- before the swap every chunk of the copy must have a vector;
- an index whose ``_source`` already lacks the vectors is never copied, even
  with ``--force`` (its copy would have none). It is merged when a shard
  has more segments than the merge leaves: an index built by
  ``embed_sections_to_es``, or one left unmerged;
- sources are compacted smallest first, and ``--dry-run`` prints each
  index's chunks, dims, replicas, store size and estimated size once
  compacted, the merge that would run and its cost (for an index already
  compact, the chunks and bytes it rewrites, from its segments), the disk
  used during and after each source (summed over the data nodes; a range
  when the merge may leave recovery source), the free disk of every data
  node and the disk watermarks.

Examples
--------
Plan, with sizes and disk::

    python manage.py reindex_sections --all --dry-run

Compact one source (the indexes built before aliases are concrete)::

    python manage.py reindex_sections --source atf --migrate-concrete-index

Compact a large one on a small host, and merge it into one segment later,
off-hours::

    python manage.py reindex_sections --source chambre_civile \\
        --migrate-concrete-index --max-segments 10
    python manage.py reindex_sections --source chambre_civile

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

import argparse
import dataclasses
import time

from typing import Any

from django.core.management.base import CommandError, CommandParser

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
# The int8 copy of a vector: a byte per dimension plus a float correction.
_INT8_CORRECTION_BYTES = 4
# An index in several segments per shard this far above the estimate still
# holds recovery source that a merge into one segment would free.
_HELD_MARGIN = 1.25
_WATERMARKS = ("low", "high", "flood_stage")


@dataclasses.dataclass(frozen=True)
class SectionPlan(base.Plan):
    """What to do with one section index.

    ``merge_only`` is set for an index whose ``_source`` already lacks the
    vectors but that has a shard in more segments than the merge leaves:
    it is merged, never copied.
    """

    merge_only: bool = False


@dataclasses.dataclass(frozen=True)
class IndexSize:
    """What one section index holds and takes on disk.

    ``segments`` and ``chunks`` count every primary shard;
    ``shard_segments`` and ``shard_chunks`` are the most that one primary
    shard holds (a merge works shard by shard).
    """

    chunks: int
    dims: int
    shards: int
    replicas: int
    segments: int
    primaries: int
    total: int
    shard_segments: int
    shard_chunks: int

    @property
    def estimate(self) -> int:
        """Bytes of the primaries once compacted and merged, an estimate."""
        return _compact(self.chunks, self.dims)

    @property
    def estimate_total(self) -> int:
        """Bytes of every shard copy once compacted and merged."""
        return self.estimate * (1 + self.replicas)


@dataclasses.dataclass(frozen=True)
class MergeWork:
    """What a merge into N segments per shard rewrites in an index.

    In each primary shard with more than N segments, the merge rewrites
    the smallest ones, as many as it takes to leave N (measured on
    Elasticsearch 8.14); the others are left as they are, with any
    recovery source they hold.
    """

    segments: int
    chunks: int
    size: int
    kept: int
    # The most chunks rewritten in one shard: one HNSW graph to build.
    shard_chunks: int


def _compact(chunks: int, dims: int) -> int:
    """Bytes of ``chunks`` compacted and merged, an estimate."""
    return chunks * (dims * _BYTES_PER_DIM + _BYTES_PER_CHUNK)


def _gb(size: int) -> str:
    return f"{size / 1e9:,.1f} GB"


def _merge_only(plan: base.Plan) -> bool:
    return isinstance(plan, SectionPlan) and plan.merge_only


def _into(max_segments: int) -> str:
    if max_segments == 1:
        return "into one segment per shard"
    return f"into at most {max_segments} segments per shard"


def _graph_cost(chunks: int, dims: int) -> str:
    """What building one shard's HNSW graph again over ``chunks`` costs."""
    vectors = chunks * (dims + _INT8_CORRECTION_BYTES)
    return (
        f"the HNSW graph is built again over {chunks:,} chunks in one "
        f"shard, reading their int8 vectors ({_gb(vectors)}) at random: "
        "minutes to hours while they fit in the page cache, days when they "
        "do not. It cannot be cancelled."
    )


def _positive(value: str) -> int:
    """``--max-segments``: a whole number of at least 1."""
    try:
        number = int(value)
    except ValueError:
        number = 0
    if number < 1:
        raise argparse.ArgumentTypeError(
            f"expected a whole number of at least 1, not {value!r}"
        )
    return number


def _replicas(settings: dict[str, Any]) -> dict[str, Any]:
    """The replica setting of the copy: the old index's own.

    An index whose replicas follow the cluster's nodes
    (``auto_expand_replicas``) keeps that rule, so a single-node cluster
    stays green; otherwise the copy gets the old index's replica count.
    """
    expand = settings.get("auto_expand_replicas")
    if expand and str(expand) != "false":
        return {"auto_expand_replicas": str(expand)}
    return {"number_of_replicas": int(settings.get("number_of_replicas", 1))}


def _stored(size: IndexSize) -> str:
    """An index's store, and what a merge into one segment would free."""
    stored = f"store {_gb(size.primaries)} primaries, {_gb(size.total)} total."
    if (
        size.shard_segments > 1
        and size.total > size.estimate_total * _HELD_MARGIN
    ):
        stored += (
            f" About {_gb(size.estimate_total)} total once merged into one "
            "segment per shard: run the command again for this source "
            "(--max-segments 1, the default), off-hours."
        )
    return stored


def _copy_merge(size: IndexSize, max_segments: int | None) -> str:
    """The merge of the copy of an index of ``size``, and what it costs.

    The copy's segments are not known before it is made.
    """
    if max_segments is None:
        return (
            "no merge (--no-merge): every segment keeps the recovery source "
            "it holds until the command, run again for this source, merges "
            "it (--dry-run then shows what that merge rewrites)."
        )
    if max_segments > 1:
        return (
            f"merge {_into(max_segments)}: only the smallest segments of a "
            "shard are rewritten, as many as it takes to leave "
            f"{max_segments}, the most recent ones, which hold most of the "
            "recovery source left after the copy. Cheaper than one segment, "
            "but the segments left keep theirs."
        )
    graph = _graph_cost(size.shard_chunks, size.dims)
    return f"merge {_into(1)}: every chunk is rewritten and {graph}"


def _merge_cost(work: MergeWork, dims: int, max_segments: int) -> str:
    """What merging an index's present segments rewrites and costs."""
    kept = f", leaves {_gb(work.kept)} as it is" if work.kept else ""
    graph = _graph_cost(work.shard_chunks, dims)
    return (
        f"merge {_into(max_segments)}: rewrites {work.chunks:,} chunks in "
        f"{work.segments} segment(s) ({_gb(work.size)} now, about "
        f"{_gb(_compact(work.chunks, dims))} merged){kept}; {graph}"
    )


class Command(base.Command):
    help = (
        "Compact the section indexes (<source>_sections): copy each "
        "without the vector in _source, swap their alias, merge the copy."
    )

    # The copy swapped in by the last _rebuild; set by handle: the sources
    # whose merge failed, and the segments per shard a merge leaves (None:
    # no merge).
    _copied: str
    _merge_failures: list[str]
    _max_segments: int | None

    def add_arguments(self, parser: CommandParser) -> None:
        super().add_arguments(parser)
        merge = parser.add_mutually_exclusive_group()
        merge.add_argument(
            "--max-segments",
            type=_positive,
            default=1,
            metavar="N",
            help=(
                "After the swap, force-merge the index into at most N "
                "segments per shard (default 1: every chunk is rewritten, "
                "which frees all the disk). Above 1 only the smallest "
                "segments are merged: cheaper, but the others keep their "
                "recovery source until a later merge."
            ),
        )
        merge.add_argument(
            "--no-merge",
            action="store_true",
            help=(
                "Swap the copy in without merging it; running the command "
                "again for the source later merges it."
            ),
        )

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
        # Compact already: merged when a shard has more segments than the
        # merge leaves (no swap, so no refusal), never copied.
        size = self._size(client, index)
        if (
            self._max_segments is not None
            and size.shard_segments > self._max_segments
        ):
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
                    **_replicas(settings),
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
        if self._max_segments is None:
            return (
                f"{done} {index} not merged (--no-merge): "
                f"{_stored(self._size(client, index))}"
            )
        try:
            self._merge(client, index, self._max_segments)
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
            f"{done} {index} merged into {size.segments} segment(s): "
            f"{_stored(size)}"
        )

    def _merge(self, client: Any, index: str, max_segments: int) -> None:
        """Merge ``index`` into at most ``max_segments`` segments per shard.

        Only the segments the merge rewrites lose their recovery source:
        all of them with one segment per shard; with more, the smallest
        ones of each shard, as many as it takes to leave ``max_segments``.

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
                index=index,
                max_num_segments=max_segments,
                wait_for_completion=False,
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
            client.indices.stats(
                index=index, metric="docs,store,segments", level="shards"
            )
        )["indices"][index]
        primaries = [
            copy
            for copies in stats.get("shards", {}).values()
            for copy in copies
            if copy.get("routing", {}).get("primary")
        ]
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
            shard_segments=max(
                (int(copy["segments"]["count"]) for copy in primaries),
                default=0,
            ),
            shard_chunks=max(
                (int(copy["docs"]["count"]) for copy in primaries), default=0
            ),
        )

    def _merge_work(
        self, client: Any, index: str, max_segments: int
    ) -> MergeWork:
        """What merging ``index`` into ``max_segments`` per shard rewrites."""
        shards: dict[str, list[tuple[int, int]]] = {}
        for row in base._body(
            client.cat.segments(index=index, format="json", bytes="b")
        ):
            if row.get("prirep") == "p":
                shards.setdefault(str(row["shard"]), []).append(
                    (int(row["size"]), int(row["docs.count"]))
                )
        segments = chunks = size = kept = most = 0
        for found in shards.values():
            found.sort(reverse=True)
            # A shard with no more segments than that is not merged.
            left = max_segments - 1 if len(found) > max_segments else None
            kept += sum(bytes_ for bytes_, _ in found[:left])
            if left is None:
                continue
            rewritten = found[left:]
            shard_chunks = sum(docs for _, docs in rewritten)
            segments += len(rewritten)
            chunks += shard_chunks
            size += sum(bytes_ for bytes_, _ in rewritten)
            most = max(most, shard_chunks)
        return MergeWork(
            segments=segments,
            chunks=chunks,
            size=size,
            kept=kept,
            shard_chunks=most,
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

        def used_after(best: int, worst: int) -> str:
            if best == worst:
                return f"{_gb(best)}{share(best)}"
            return (
                f"between {_gb(best)}{share(best)} and "
                f"{_gb(worst)}{share(worst)}"
            )

        lines = []
        # Disk used once the sources so far are done: every index compact,
        # and every index as large as before, which is all that a merge
        # leaving several segments per shard (or none) guarantees.
        best = worst = used
        for plan in plans:
            alias = plan.state.alias
            if plan.refusal:
                lines.append(f"{alias}: would be refused: {plan.refusal}")
                continue
            (index,) = plan.state.indices
            size = self._size(client, index)
            compact = min(size.total, size.estimate_total)
            if _merge_only(plan) and self._max_segments is not None:
                action = (
                    f"would merge {index} ({size.shard_segments} segments "
                    f"in its largest shard, {size.shards} shard(s))"
                )
                work = self._merge_work(client, index, self._max_segments)
                merge = _merge_cost(work, size.dims, self._max_segments)
                # Every shard copy: the merged segments are written beside
                # the ones they replace, which are deleted after.
                merged = min(work.size, _compact(work.chunks, size.dims)) * (
                    1 + size.replicas
                )
                peak = worst + merged
                done = merged - work.size * (1 + size.replicas)
                best, worst = best + done, worst + done
            else:
                action = f"would compact {index}"
                merge = _copy_merge(size, self._max_segments)
                # A second copy of the index until the swap deletes it.
                peak = worst + size.total
                best += compact - size.total
                if self._max_segments == 1:
                    worst += compact - size.total
            lines.append(
                f"{alias}: {action}: {size.chunks:,} chunks of {size.dims} "
                f"dims, {size.replicas} replica(s); store "
                f"{_gb(size.primaries)} primaries, {_gb(size.total)} total; "
                f"about {_gb(compact)} total once compacted."
            )
            lines.append(f"  {merge}")
            lines.append(
                f"  disk used: about {_gb(peak)}{share(peak)} at the peak, "
                f"{used_after(best, worst)} after."
            )
        return lines + self._disk(client)

    # -- entry point -----------------------------------------------------

    def handle(self, *args: Any, **options: Any) -> None:
        self._merge_failures = []
        self._max_segments = (
            None if options["no_merge"] else options["max_segments"]
        )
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
