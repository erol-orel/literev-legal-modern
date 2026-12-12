"""Read every commentary and build its index documents, work by work.

:func:`import_commentaries` lists the commentaries in each language (one
request per page of 50), gathers the language versions of each commentary
(:func:`lr_commentary.works.group_works`), and for each work:

1. reuses the documents of the versions already indexed with the same
   date (the caller's ``reuse``), and fetches the others (one request each);
2. finds the original language: from the versions' footnotes (only the
   original has any), else from what the served index knew, else from the
   commentary page (one request);
3. maps the work to the SR number its official abbreviations name
   (:func:`lr_commentary.acts.resolve_sr`);
4. yields the documents of every version, one per margin paragraph.

Requests go one at a time through :class:`OnlineKommentarClient` (spaced,
retried). A version that fails is reported and left out; the run goes on.
"""

from __future__ import annotations

import collections
import logging

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from lr_commentary.acts import resolve_sr
from lr_commentary.client import (
    LANGUAGES,
    OnlineKommentarClient,
    OnlineKommentarError,
)
from lr_commentary.content import count_footnotes, parse_content
from lr_commentary.mapping import paragraph_documents
from lr_commentary.works import (
    Listed,
    Work,
    group_works,
    original_by_footnotes,
)
from lr_fedlex import find_act

logger = logging.getLogger(__name__)

#: Fields a reused document takes again from its work (they depend on the
#: other versions, on the catalogue of acts and on the original language).
WORK_FIELDS = (
    "work_key",
    "original_id",
    "original",
    "original_language",
    "translated",
    "sr",
    "act_abbrs",
)

Reuse = Callable[[Listed], "list[dict[str, Any]] | None"]


@dataclass
class ImportReport:
    """What an import read, reused, built and left out."""

    listed: dict[str, int] = field(default_factory=dict)
    works: int = 0
    fetched: int = 0
    reused: int = 0
    pages: int = 0
    documents: int = 0
    documents_by_language: collections.Counter[str] = field(
        default_factory=collections.Counter
    )
    works_by_act: collections.Counter[str] = field(
        default_factory=collections.Counter
    )
    originals: collections.Counter[str] = field(
        default_factory=collections.Counter
    )
    failed: list[str] = field(default_factory=list)
    without_paragraphs: list[str] = field(default_factory=list)
    original_unknown: list[str] = field(default_factory=list)
    unmapped: dict[str, set[str]] = field(default_factory=dict)


def _label(listed: Listed) -> str:
    return f"{listed.title} ({listed.language}, {listed.id})"


def _act_label(work: Work) -> str:
    """How the import log names a work's act: German abbreviation and the
    API's act title."""
    version = work.versions.get("de") or work.first()
    abbreviation = version.parts.act_abbr or "?"
    title = version.act_title or "no legislative act"
    return f"{abbreviation} ({title})"


def _footnotes(documents: Sequence[Mapping[str, Any]]) -> int:
    return sum(int(document.get("footnotes") or 0) for document in documents)


def import_commentaries(
    client: OnlineKommentarClient,
    *,
    languages: Sequence[str] = LANGUAGES,
    reuse: Reuse | None = None,
    known_original: Mapping[str, str] | None = None,
    find: Callable[[str], Any] = find_act,
    limit: int = 0,
    report: ImportReport | None = None,
    on_work: Callable[[int, int], None] | None = None,
) -> Iterator[list[dict[str, Any]]]:
    """Yield the index documents of every commentary, one work at a time.

    Parameters
    ----------
    client
        The onlinekommentar.ch client.
    languages
        Versions to read; the four by default (the original is needed to
        cite, the translations to search in the reader's language).
    reuse
        ``reuse(listed)`` returns the indexed documents of a version when
        the served index holds it with the same date, else ``None``.
    known_original
        Original language per work key, as the served index knew it.
    find
        Catalogue lookup (``lr_fedlex.find_act``).
    limit
        Stop after this many works (0: all).
    report
        Filled as the import goes.
    on_work
        Called as ``on_work(done, total)`` after each work.

    Yields
    ------
    list[dict[str, Any]]
        The documents of one work (every version read), ``_id`` included.

    Raises
    ------
    OnlineKommentarError
        When a list page cannot be read: without the full list, the
        import must not replace the index.
    """
    report = report if report is not None else ImportReport()
    known_original = known_original or {}
    listed: list[Listed] = []
    for language in languages:
        items = [
            Listed.from_item(item) for item in client.iter_listing(language)
        ]
        report.listed[language] = len(items)
        listed += items
    works = group_works(listed)
    if limit:
        works = works[:limit]
    report.works = len(works)
    for done, work in enumerate(works, start=1):
        documents = _work_documents(
            client, work, reuse, known_original, find, report
        )
        if documents:
            report.documents += len(documents)
            for document in documents:
                report.documents_by_language[str(document["language"])] += 1
            yield documents
        if on_work is not None:
            on_work(done, len(works))


def _work_documents(
    client: OnlineKommentarClient,
    work: Work,
    reuse: Reuse | None,
    known_original: Mapping[str, str],
    find: Callable[[str], Any],
    report: ImportReport,
) -> list[dict[str, Any]]:
    fetched: dict[str, tuple[dict[str, Any], list[Any]]] = {}
    reused: dict[str, list[dict[str, Any]]] = {}
    footnotes: dict[str, int] = {}
    for language, version in work.versions.items():
        stored = reuse(version) if reuse is not None else None
        if stored:
            reused[language] = stored
            footnotes[language] = _footnotes(stored)
            report.reused += 1
            continue
        try:
            detail = client.fetch_detail(
                {"id": version.id, "link": version.link}
            )
        except OnlineKommentarError as error:
            report.failed.append(f"{_label(version)}: {error}")
            continue
        report.fetched += 1
        paragraphs = parse_content(str(detail.get("content") or ""))
        if not paragraphs:
            report.without_paragraphs.append(_label(version))
            continue
        fetched[language] = (detail, paragraphs)
        footnotes[language] = count_footnotes(str(detail.get("content") or ""))
    if not fetched and not reused:
        return []

    original = original_by_footnotes(footnotes) or known_original.get(
        work.key, ""
    )
    if not original:
        try:
            report.pages += 1
            original = (
                client.fetch_original_language(work.first().html_link) or ""
            )
        except OnlineKommentarError as error:
            logger.warning("Original language unknown: %s", error)
    if original not in work.versions:
        original = ""
    work.original_language = original
    if original:
        report.originals[original] += 1
    else:
        report.original_unknown.append(_label(work.first()))
    # The version cited: the original, else (unknown) the one with the
    # most footnotes, else German, else any.
    standing = original or max(
        (lang for lang in (*fetched, *reused)),
        key=lambda lang: (footnotes.get(lang, 0), lang == "de"),
    )
    original_id = work.versions[standing].id

    abbreviations = [
        (language, version.parts.act_abbr)
        for language, version in work.versions.items()
    ]
    sr = resolve_sr(abbreviations, find=find)
    act_abbrs = sorted(
        {version.parts.act_abbr for version in work.versions.values()} - {""}
    )
    report.works_by_act[sr or _act_label(work)] += 1
    if not sr:
        report.unmapped.setdefault(_act_label(work), set()).update(act_abbrs)

    work_fields = {
        "work_key": work.key,
        "original_id": original_id,
        "original_language": original,
        "sr": sr,
        "act_abbrs": act_abbrs,
    }
    documents: list[dict[str, Any]] = []
    for language, (detail, paragraphs) in fetched.items():
        documents += paragraph_documents(
            work.versions[language],
            detail,
            paragraphs,
            work_key=work.key,
            original_id=original_id,
            original_language=original,
            sr=sr,
            act_abbrs=act_abbrs,
        )
    for language, stored in reused.items():
        version = work.versions[language]
        for document in stored:
            refreshed = dict(document)
            refreshed.update(work_fields)
            refreshed["original"] = version.id == original_id
            refreshed["translated"] = bool(original and language != original)
            documents.append(refreshed)
    return documents
