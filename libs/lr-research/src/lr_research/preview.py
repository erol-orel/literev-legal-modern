"""Partial results published while a research runs (``on_snapshot``).

The memo takes minutes to write, but most of its raw material exists long
before: the plan, the provisions, the decisions selected and, one by one, what
the reader verified in each of them. :class:`Preview` collects that material
and publishes the whole preview after every step (docs/legal-research.md,
"Partial results"). It never shows the writer's text: only the plan and the
records the engine itself builds, with the quotes, points and amounts the
reading stage checked against each decision.
"""

from __future__ import annotations

import copy

from collections.abc import Callable
from typing import Any

from .memo import case_law_record, decision_identity
from .model import Candidate, Plan, ReadDecision, StatuteEntry
from .references import format_label

SnapshotCallback = Callable[[dict[str, Any]], None]

STATUS_PENDING = "pending"
STATUS_READ = "read"
STATUS_FAILED = "failed"


class Preview:
    """Accumulate the run's verified material and publish it.

    Every method adds to the preview and calls ``publish`` with a deep copy
    of the whole of it, so the receiver may keep or change what it gets.
    Decisions are keyed by ``(source, record_key)``: a decision selected
    again (citation chaining) keeps its reading.

    Parameters
    ----------
    publish
        Receives each snapshot; ``None`` builds nothing.
    """

    def __init__(self, publish: SnapshotCallback | None) -> None:
        self._publish = publish
        self._state: dict[str, Any] = {}
        self._decisions: dict[tuple[str, str], dict[str, Any]] = {}

    def plan(self, plan: Plan) -> None:
        """The planner's analysis: facts to establish, scenarios, issues."""
        self._state.update(
            language=plan.language,
            title=plan.title,
            facts=plan.facts,
            missing_facts=list(plan.missing_facts),
            scenarios=[
                {"id": scenario.id, "condition": scenario.condition}
                for scenario in plan.scenarios
            ],
            issues=[
                {"id": issue.id, "question": issue.question}
                for issue in plan.issues
            ],
        )
        self._send()

    def statutes(self, entries: list[StatuteEntry]) -> None:
        """The provisions found; keyword-search hits are provisional."""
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
            if candidate.key not in self._decisions:
                self._decisions[candidate.key] = {
                    **decision_identity(candidate),
                    "leading": candidate.leading,
                    "status": STATUS_PENDING,
                }
        self._state["decisions_found"] = found
        self._send()

    def read(self, read: ReadDecision) -> None:
        """One completed reading: its checked record, or its failure.

        A decision the reader found irrelevant leaves the preview, as it
        will leave the memo.
        """
        key = read.candidate.key
        if read.relevance_level == "none":
            self._decisions.pop(key, None)
        elif read.ok:
            record = case_law_record(read)
            record.pop("id")
            self._decisions[key] = {**record, "status": STATUS_READ}
        else:
            self._decisions[key] = {
                **decision_identity(read.candidate),
                "leading": read.candidate.leading,
                "status": STATUS_FAILED,
            }
        self._send()

    def _send(self) -> None:
        if self._publish is None:
            return
        snapshot = dict(self._state)
        if "decisions_found" in snapshot:
            snapshot["decisions"] = list(self._decisions.values())
        self._publish(copy.deepcopy(snapshot))
