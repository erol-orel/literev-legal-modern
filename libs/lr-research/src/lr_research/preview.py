"""Partial results published while a research runs (``on_snapshot``).

The memo takes minutes to write, but most of its raw material exists long
before: the issues planned, the provisions, the decisions selected and, one
by one, what the reader found in each of them. :class:`Preview` collects that
material and publishes the whole preview after every step (docs/legal-
research.md, "Partial results"). It never shows the writer's text. What the
reader wrote about a decision goes through the verifier's own checks first
(:func:`~lr_research.verifying.check_reader_fields`), so the preview shows
it as the memo will; of the plan, only the issues and the facts missing are
shown, as the research plan, unchecked.
"""

from __future__ import annotations

import copy
import dataclasses
import logging

from collections.abc import Callable
from typing import Any

from .chaining import dedupe_reads
from .memo import case_law_record, decision_assessment, decision_identity
from .model import Candidate, Plan, ReadDecision, StatuteEntry
from .references import format_label
from .verifying import (
    SourceIndex,
    StatuteSource,
    check_reader_fields,
    decision_source,
)

logger = logging.getLogger(__name__)

SnapshotCallback = Callable[[dict[str, Any]], None]

STATUS_PENDING = "pending"
STATUS_READ = "read"
STATUS_FAILED = "failed"

# The id a decision is checked under: markers are removed before the checks,
# so it only has to be a decision id of the per-decision source index.
_OWN_ID = "S1"

Key = tuple[str, str]


class Preview:
    """Accumulate the run's material and publish it.

    Every method adds to the preview and calls ``publish`` with a deep copy
    of the whole of it, so the receiver may keep or change what it gets.
    Decisions are keyed by ``(source, record_key)``; a judgment read under
    two keys (its ATF citation and its docket) is shown once, as the memo
    merges it.

    Parameters
    ----------
    publish
        Receives each snapshot; ``None`` builds nothing.
    """

    def __init__(self, publish: SnapshotCallback | None) -> None:
        self._publish = publish
        self._language = ""
        self._canton = ""
        self._titles: dict[str, str] = {}
        self._statutes: list[StatuteEntry] = []
        self._state: dict[str, Any] = {}
        self._decisions: dict[Key, dict[str, Any]] = {}
        self._reads: dict[Key, ReadDecision] = {}
        self._records: dict[Key, dict[str, Any]] = {}

    def plan(self, plan: Plan) -> None:
        """The research plan: the issues and the facts missing."""
        self._language = plan.language
        self._canton = plan.forum_canton
        self._titles = {issue.id: issue.question for issue in plan.issues}
        self._state.update(
            language=plan.language,
            missing_facts=list(plan.missing_facts),
            issues=[
                {"id": issue.id, "question": issue.question}
                for issue in plan.issues
            ],
        )
        self._send()

    def statutes(self, entries: list[StatuteEntry]) -> None:
        """The provisions found; keyword-search hits are provisional."""
        self._statutes = list(entries)
        self._state["statutes"] = [
            {
                "id": entry.id,
                "label": format_label(
                    entry.article, entry.paragraph, entry.letter
                ),
                "act": entry.article.act_abbr,
                "article": entry.article.article,
                "heading": entry.article.heading,
                "url": entry.article.url,
                "from_plan": entry.from_plan,
            }
            for entry in entries
        ]
        self._send()

    def decisions(self, candidates: list[Candidate], found: int) -> None:
        """Decisions selected for reading, out of ``found`` search results."""
        for candidate in candidates:
            self._add(candidate)
        self._state["decisions_found"] = found
        self._send()

    def found(self, records: list[dict[str, Any]]) -> None:
        """Every decision the searches found, best first (the memo's
        ``search_trace.found``, :func:`~lr_research.memo.found_records`):
        the lawyer can go through them while the decisions are read."""
        self._state["found"] = records
        self._send()

    def read(self, read: ReadDecision) -> None:
        """One completed reading: its checked record, or its failure.

        A decision the reader found irrelevant leaves the preview, as it
        will leave the memo.
        """
        key = read.candidate.key
        self._add(read.candidate)
        self._reads[key] = read
        if read.ok and read.relevance_level != "none":
            self._records[key] = self._checked_record(read)
        self._send()

    def _add(self, candidate: Candidate) -> None:
        if candidate.key not in self._decisions:
            self._decisions[candidate.key] = {
                **decision_identity(candidate),
                "leading": candidate.leading,
                "status": STATUS_PENDING,
            }

    def _checked_record(self, read: ReadDecision) -> dict[str, Any]:
        """The memo record of ``read``, its reader texts checked.

        Checked against the decision's own text and the provisions found:
        stricter than the memo, whose checks also see the other decisions.
        When the checks fail, the reader's texts are left out.
        """
        record = case_law_record(read)
        record["id"] = _OWN_ID
        try:
            check_reader_fields(
                record,
                SourceIndex(
                    [decision_source(_OWN_ID, read)],
                    [
                        StatuteSource(id=entry.id, article=entry.article)
                        for entry in self._statutes
                    ],
                    self._canton,
                ),
                self._language,
                self._titles,
            )
        except Exception:
            logger.exception(
                "Preview: could not check the reading of %s",
                read.candidate.hit.citation,
            )
            record.update(holding="", relevance="")
            for point in record["points"]:
                point["rule"] = ""
        del record["id"]
        return record

    def _entries(self) -> list[dict[str, Any]]:
        """The decisions in selection order, twins merged as in the memo."""
        kept = {
            read.candidate.key: read
            for read in dedupe_reads(
                [
                    # dedupe_reads merges issues into the reading it keeps:
                    # work on copies, the pipeline still owns the readings.
                    dataclasses.replace(read, issues=list(read.issues))
                    for read in self._reads.values()
                ]
            )
        }
        entries: list[dict[str, Any]] = []
        for key, entry in self._decisions.items():
            if key not in self._reads:
                entries.append(entry)
                continue
            read = kept.get(key)
            if read is None or read.relevance_level == "none":
                continue
            if read.ok:
                entries.append(
                    {
                        **self._records[key],
                        "issues": list(read.issues),
                        "status": STATUS_READ,
                    }
                )
            else:
                entries.append(
                    {
                        **decision_identity(read.candidate),
                        **decision_assessment(read),
                        "status": STATUS_FAILED,
                    }
                )
        return entries

    def _send(self) -> None:
        if self._publish is None:
            return
        snapshot = dict(self._state)
        if "decisions_found" in snapshot:
            snapshot["decisions"] = self._entries()
        self._publish(copy.deepcopy(snapshot))
