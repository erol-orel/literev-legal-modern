"""Lawyers' feedback on research memos (docs/legal-research.md).

A lawyer rates a completed memo (useful or not, with an optional comment)
and flags the decisions it cites that are not relevant to the question. The
feedback is stored per research and user (``ResearchFeedback``) and exported
as JSON lines (``manage.py export_research_feedback``) for the reviewers who
grow ``scripts/research_gold_set.json``.
"""

from __future__ import annotations

import datetime as dt

from typing import Any, Iterable, Iterator

from django.contrib.auth.models import User

from literev.libs.text_cleaning import clean_text
from literev.models import LegalResearch, ResearchFeedback

COMMENT_MAX_LENGTH = 2000
# Unknown ids named in a validation error.
ERROR_LISTED_IDS = 5


def memo_decision_ids(research: LegalResearch) -> list[str]:
    """The ids (``S1``…) of the decisions in the research's memo."""
    return [decision["id"] for decision in _memo_decisions(research)]


def _memo(research: LegalResearch) -> dict[str, Any]:
    return research.result if isinstance(research.result, dict) else {}


def _memo_decisions(research: LegalResearch) -> list[dict[str, Any]]:
    decisions = _memo(research).get("case_law")
    if not isinstance(decisions, list):
        return []
    return [
        decision
        for decision in decisions
        if isinstance(decision, dict) and isinstance(decision.get("id"), str)
    ]


def normalize_not_relevant(
    research: LegalResearch, ids: Iterable[str] | None
) -> list[str]:
    """De-duplicate the flagged decision ids; each must be in the memo.

    Raises
    ------
    ValueError
        Naming the ids that are not decisions of the memo.
    """
    flagged = list(
        dict.fromkeys(str(value).strip() for value in ids or [] if value)
    )
    known = set(memo_decision_ids(research))
    unknown = [value for value in flagged if value not in known]
    if unknown:
        shown = ", ".join(unknown[:ERROR_LISTED_IDS])
        raise ValueError(f"Not decisions of this memo: {shown}.")
    return flagged


def get_feedback(
    user: User, research: LegalResearch
) -> ResearchFeedback | None:
    """The user's feedback on ``research``, or ``None``."""
    return ResearchFeedback.objects.filter(
        research=research, user=user
    ).first()


def save_feedback(
    user: User,
    research: LegalResearch,
    *,
    rating: int | None,
    comment: str,
    not_relevant: list[str],
) -> ResearchFeedback:
    """Replace the user's feedback on ``research`` (created on first use)."""
    feedback, _ = ResearchFeedback.objects.update_or_create(
        research=research,
        user=user,
        defaults={
            "rating": rating,
            "comment": clean_text(comment or "").strip(),
            "not_relevant": not_relevant,
        },
    )
    return feedback


def _flagged(feedback: ResearchFeedback) -> list[str]:
    value = feedback.not_relevant
    return [str(item) for item in value] if isinstance(value, list) else []


def feedback_payload(feedback: ResearchFeedback | None) -> dict[str, Any]:
    """The feedback object of the contract (empty when none was given)."""
    if feedback is None:
        return {
            "rating": None,
            "comment": "",
            "not_relevant": [],
            "updated_at": None,
        }
    return {
        "rating": feedback.rating,
        "comment": feedback.comment,
        "not_relevant": _flagged(feedback),
        "updated_at": feedback.updated_at,
    }


def export_record(feedback: ResearchFeedback) -> dict[str, Any]:
    """One feedback as a self-contained record for gold-set reviewers.

    The question, the memo's provisions and decisions (each with whether
    the lawyer flagged it as not relevant and the reader's stance), the
    rating and the comment. The account is left out, but the question and
    the comment are copied verbatim and may hold client facts: handle the
    export as confidential.
    """
    research = feedback.research
    memo = _memo(research)
    flagged = set(_flagged(feedback))
    statutes = memo.get("legal_bases")
    if not isinstance(statutes, list):
        statutes = []
    options = research.options if isinstance(research.options, dict) else {}
    return {
        "research_id": research.pk,
        "updated_at": feedback.updated_at.isoformat(),
        "language": memo.get("language", ""),
        "question": research.question,
        "title": research.title,
        "options": {
            "sources": list(options.get("sources") or []),
            "languages": list(options.get("languages") or []),
        },
        "rating": feedback.rating,
        "comment": feedback.comment,
        "statutes": [
            basis.get("label", "")
            for basis in statutes
            if isinstance(basis, dict)
        ],
        "decisions": [
            {
                "id": decision["id"],
                "citation": decision.get("citation", ""),
                "court": decision.get("court", ""),
                "decision_date": decision.get("decision_date", ""),
                "pinpoint": decision.get("pinpoint", ""),
                "source": decision.get("source", ""),
                "record_key": decision.get("record_key", ""),
                "stance": decision.get("stance"),
                "not_relevant": decision["id"] in flagged,
            }
            for decision in _memo_decisions(research)
        ],
    }


def export_feedback(
    since: dt.datetime | None = None,
) -> Iterator[dict[str, Any]]:
    """Every feedback (updated at or after ``since``), oldest first."""
    queryset = ResearchFeedback.objects.select_related("research").order_by(
        "updated_at", "id"
    )
    if since is not None:
        queryset = queryset.filter(updated_at__gte=since)
    for feedback in queryset.iterator():
        yield export_record(feedback)
