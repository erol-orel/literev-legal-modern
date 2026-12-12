"""Django adapters for the commentary index (``lr_commentary``).

The framework-free work (onlinekommentar.ch client, parsing, documents,
lookups) lives in ``libs/lr-commentary``; this module wires it to the app's
Elasticsearch settings for the statute API (the commentaries on an article),
the coverage page, the research engine (``commentary_store`` is the app's
``DoctrinePort``) and ``manage.py import_commentaries``.

``settings.COMMENTARY_INDEX`` is an alias. Every import is a full rebuild:
it fills a new version (``commentary_paragraphs-20261212150000``), checks it
and swaps the alias atomically (``lr_search.swap_alias``), so readers never
see a half-built index. The versions the served index already holds with
the same date are copied from it instead of fetched again
(:class:`ServedIndex`), which keeps a weekly refresh to a few dozen requests.
"""

from __future__ import annotations

import logging

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from django.conf import settings
from elasticsearch import ApiError, TransportError
from elasticsearch.helpers import bulk, scan

from literev.libs import statutes as statute_wiring
from lr_commentary import (
    LANGUAGES,
    MAPPING_VERSION,
    ElasticsearchCommentaryStore,
    ImportReport,
    Listed,
    OnlineKommentarClient,
    import_commentaries,
    index_mapping,
    iter_bulk_actions,
    mapping_version,
)
from lr_search import (
    alias_state,
    swap_alias,
    swap_refusal,
    versioned_index_name,
)

__all__ = [
    "CommentaryImportRefused",
    "CommentaryRebuild",
    "ServedIndex",
    "article_commentaries",
    "commentary_store",
    "describe_report",
    "rebuild_commentary_index",
]

logger = logging.getLogger(__name__)

#: Most margin paragraphs a reused version may have (the longest
#: commentaries have a few hundred).
MAX_PARAGRAPHS = 2000


def _body(response: Any) -> Any:
    return getattr(response, "body", response)


def commentary_store(
    client: Any | None = None,
) -> ElasticsearchCommentaryStore:
    """``DoctrinePort`` over the configured commentary index (alias).

    ``client`` defaults to the app's Elasticsearch client
    (``literev.libs.statutes.elasticsearch_client``).
    """
    return ElasticsearchCommentaryStore(
        client
        if client is not None
        else statute_wiring.elasticsearch_client(),
        index=settings.COMMENTARY_INDEX,
    )


def article_commentaries(
    sr: str, article: str, lang: str, client: Any | None = None
) -> list[dict[str, Any]]:
    """The commentaries on an article for the statute API, ``[]`` when
    the commentary index is missing or unavailable (the article is shown
    without them)."""
    try:
        return commentary_store(client).commentaries(sr, article, lang=lang)
    except (ApiError, TransportError) as error:
        logger.warning("Commentaries unavailable: %s", type(error).__name__)
        return []


# -- import ---------------------------------------------------------------


class CommentaryImportRefused(RuntimeError):
    """The new index failed a check; the served index is unchanged."""


@dataclass(frozen=True, slots=True)
class _ServedVersion:
    date: str
    paragraphs: int


@dataclass
class ServedIndex:
    """What the served commentary index holds, for a rebuild to reuse.

    ``versions`` maps each indexed language version (commentary id) to its
    date and number of paragraphs; ``known_original`` each work to its
    original language; ``documents`` counts the index.
    """

    client: Any
    alias: str
    reusable: bool
    documents: int = 0
    versions: dict[str, _ServedVersion] = field(default_factory=dict)
    known_original: dict[str, str] = field(default_factory=dict)
    reused_documents: int = 0

    @classmethod
    def read(cls, client: Any, alias: str) -> ServedIndex | None:
        """Read the served index; ``None`` when the alias names none.

        An index of another mapping version is counted (for the size
        check) but not reused.
        """
        state = alias_state(client, alias)
        if not state.exists:
            return None
        mappings = _body(client.indices.get_mapping(index=alias)) or {}
        versions = {
            mapping_version((entry or {}).get("mappings") or {})
            for entry in mappings.values()
        }
        served = cls(
            client=client,
            alias=alias,
            reusable=versions == {MAPPING_VERSION},
            documents=int(_body(client.count(index=alias)).get("count", 0)),
        )
        if not served.reusable:
            return served
        for hit in scan(
            client,
            index=alias,
            query={"query": {"term": {"position": 1}}},
            _source=[
                "commentary_id",
                "date",
                "paragraphs",
                "work_key",
                "original_language",
            ],
        ):
            source = hit.get("_source") or {}
            served.versions[str(source.get("commentary_id"))] = _ServedVersion(
                date=str(source.get("date") or ""),
                paragraphs=int(source.get("paragraphs") or 0),
            )
            if source.get("original_language"):
                served.known_original[str(source.get("work_key"))] = str(
                    source["original_language"]
                )
        return served

    def reuse(self, listed: Listed) -> list[dict[str, Any]] | None:
        """The indexed documents of a version listed with the same date,
        ``None`` when it must be fetched (new, changed or incomplete)."""
        version = self.versions.get(listed.id)
        if version is None or version.date != listed.date:
            return None
        if not 0 < version.paragraphs <= MAX_PARAGRAPHS:
            return None
        response = self.client.search(
            index=self.alias,
            query={"term": {"commentary_id": listed.id}},
            size=version.paragraphs,
            sort=[{"position": "asc"}],
        )
        hits = (_body(response).get("hits") or {}).get("hits") or []
        if len(hits) != version.paragraphs:
            return None
        self.reused_documents += len(hits)
        return [{"_id": hit["_id"], **hit["_source"]} for hit in hits]


@dataclass
class CommentaryRebuild:
    """A finished rebuild: the new index, what it replaced and holds."""

    index: str
    removed: list[str]
    indexed: int
    report: ImportReport


def _problems(
    report: ImportReport,
    errors: Sequence[Any],
    stored: int,
    previous: int,
    *,
    min_ratio: float,
    max_failed: float,
) -> list[str]:
    problems: list[str] = []
    versions = sum(report.listed.values())
    if not versions:
        problems.append("onlinekommentar.ch listed no commentary")
    if errors:
        problems.append(
            f"{len(errors)} paragraph(s) were refused by Elasticsearch "
            f"(first: {errors[0]})"
        )
    if versions and len(report.failed) > max_failed * versions:
        problems.append(
            f"{len(report.failed)} of {versions} versions could not be "
            f"fetched (more than {max_failed:.0%}; first: {report.failed[0]})"
        )
    if min_ratio > 0 and previous and stored < min_ratio * previous:
        problems.append(
            f"{stored} paragraphs would replace {previous} (below "
            f"--min-ratio {min_ratio})"
        )
    return problems


def rebuild_commentary_index(
    client: Any,
    source: OnlineKommentarClient,
    *,
    alias: str | None = None,
    reuse: bool = True,
    min_ratio: float = 0.9,
    max_failed: float = 0.02,
    report: ImportReport | None = None,
    on_work: Callable[[int, int], None] | None = None,
) -> CommentaryRebuild:
    """Import every commentary into a new index and swap the alias to it.

    Parameters
    ----------
    client
        Elasticsearch client.
    source
        The onlinekommentar.ch client.
    alias
        The alias readers search (``settings.COMMENTARY_INDEX``).
    reuse
        Copy the versions the served index holds with the same date
        instead of fetching them.
    min_ratio
        Refuse a new index with fewer paragraphs than this share of the
        served one (0 disables the check).
    max_failed
        Refuse when more than this share of the versions failed.
    report
        Filled as the import goes (also when it is refused).
    on_work
        Progress callback, ``on_work(done, total)``.

    Returns
    -------
    CommentaryRebuild
        The new index and the indexes it replaced.

    Raises
    ------
    CommentaryImportRefused
        When the alias cannot be swapped safely or the new index fails a
        check; the new index is deleted and the served one is unchanged.
    lr_commentary.OnlineKommentarError
        When the list of commentaries cannot be read (same outcome).
    """
    alias = alias or settings.COMMENTARY_INDEX
    report = report if report is not None else ImportReport()
    refusal = swap_refusal(alias_state(client, alias))
    if refusal:
        raise CommentaryImportRefused(refusal)
    served = ServedIndex.read(client, alias)
    index = versioned_index_name(alias)
    client.indices.create(index=index, **index_mapping())
    try:
        indexed = 0
        errors: list[Any] = []
        for documents in import_commentaries(
            source,
            languages=LANGUAGES,
            reuse=served.reuse
            if served and served.reusable and reuse
            else None,
            known_original=served.known_original if served else None,
            report=report,
            on_work=on_work,
        ):
            done, failed = bulk(
                client,
                iter_bulk_actions(documents, index),
                chunk_size=500,
                raise_on_error=False,
                max_retries=3,
                request_timeout=120,
            )
            indexed += int(done)
            errors += failed if isinstance(failed, list) else []
        client.indices.refresh(index=index)
        stored = int(_body(client.count(index=index)).get("count", 0))
        problems = _problems(
            report,
            errors,
            stored,
            served.documents if served else 0,
            min_ratio=min_ratio,
            max_failed=max_failed,
        )
        late = swap_refusal(alias_state(client, alias), index)
        if late:
            problems.append(late)
        if problems:
            raise CommentaryImportRefused("; ".join(problems))
        removed = swap_alias(client, alias, index)
    except BaseException:
        client.indices.delete(index=index, ignore_unavailable=True)
        raise
    return CommentaryRebuild(
        index=index, removed=removed, indexed=indexed, report=report
    )


def describe_report(report: ImportReport, *, limit: int = 20) -> list[str]:
    """The import log: what was listed, read, built and left out, with the
    acts the statute catalogue does not know (unmapped)."""
    listed = ", ".join(
        f"{language} {count}" for language, count in report.listed.items()
    )
    lines = [
        f"Listed: {listed or 'nothing'} ({report.works} works).",
        f"Versions fetched: {report.fetched}, reused: {report.reused}; "
        f"commentary pages read: {report.pages}.",
        f"Paragraphs: {report.documents} ("
        + ", ".join(
            f"{language} {count}"
            for language, count in sorted(report.documents_by_language.items())
        )
        + ").",
        "Original languages: "
        + (
            ", ".join(
                f"{language} {count}"
                for language, count in report.originals.most_common()
            )
            or "none"
        )
        + ".",
    ]
    mapped = sorted(
        (sr, count)
        for sr, count in report.works_by_act.items()
        if sr not in report.unmapped
    )
    if mapped:
        lines.append(
            "Works per act (SR): "
            + ", ".join(f"{sr} {count}" for sr, count in mapped)
            + "."
        )
    if report.unmapped:
        lines.append(
            "Unmapped acts (not in the statute catalogue, indexed without "
            "an SR number):"
        )
        for label, abbreviations in sorted(report.unmapped.items()):
            lines.append(
                f"  {label}: {report.works_by_act.get(label, 0)} work(s), "
                f"abbreviations {', '.join(sorted(abbreviations)) or '-'}"
            )
    for title, entries in (
        ("Failed", report.failed),
        ("Without margin paragraphs", report.without_paragraphs),
        ("Original language unknown", report.original_unknown),
    ):
        if entries:
            lines.append(f"{title}: {len(entries)}")
            lines += [f"  {entry}" for entry in entries[:limit]]
            if len(entries) > limit:
                lines.append(f"  ... and {len(entries) - limit} more")
    return lines
