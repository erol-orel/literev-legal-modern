"""Assemble the memo dict (docs/legal-research.md, "Memo (result)").

The analytical fields come from the writing stage; the records of statutes
and decisions, the search trace and the disclaimer come from the engine's own
data, so the model never writes a source record.
"""

from __future__ import annotations

from typing import Any

from lr_contracts.research import COURT_LEVELS

from .case_law import CaseLawResult, canton_of, search_record
from .i18n import t
from .markers import MARKER_RE
from .model import LEVELS, Candidate, Plan, ReadDecision, StatuteEntry
from .quantum import build_comparables
from .references import format_label


def _number(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


def legal_basis_record(entry: StatuteEntry) -> dict[str, Any]:
    """The memo record of one statute article."""
    article = entry.article
    return {
        "id": entry.id,
        "label": format_label(article, entry.paragraph, entry.letter),
        "sr": article.sr,
        "act": article.act_abbr,
        "article": article.article,
        "paragraph": entry.paragraph,
        "letter": entry.letter,
        "heading": article.heading,
        "text": article.text,
        "url": article.url,
        "relevance": entry.relevance,
    }


def decision_identity(candidate: Candidate) -> dict[str, Any]:
    """Where a decision comes from and how it is cited (no reading yet)."""
    hit = candidate.hit
    return {
        "source": hit.source,
        "record_key": hit.record_key,
        "court": hit.court,
        "level": hit.level,
        "canton": canton_of(hit),
        "citation": hit.citation,
        "decision_date": hit.decision_date or "",
        "language": hit.language,
        "url": hit.url,
    }


def decision_assessment(decision: ReadDecision) -> dict[str, Any]:
    """The reading stage's assessment of a decision, as recorded.

    ``stance``, ``relevance_level`` and ``former_law`` come from the model's
    reading and are left out when the decision could not be read (their
    values would be defaults, not an assessment); ``issues`` and ``leading``
    are always known.
    """
    assessment: dict[str, Any] = {
        "issues": list(decision.issues),
        "leading": decision.candidate.leading,
    }
    if decision.ok:
        assessment.update(
            relevance_level=decision.relevance_level,
            stance=decision.stance,
            former_law=decision.former_law,
        )
    return assessment


def case_law_record(decision: ReadDecision) -> dict[str, Any]:
    """The memo record of one decision."""
    return {
        "id": decision.id,
        **decision_identity(decision.candidate),
        "holding": decision.holding,
        "relevance": decision.relevance,
        **decision_assessment(decision),
        "pinpoint": decision.pinpoint,
        "quote": decision.quote,
        "quote_verified": decision.quote_verified,
        "points": [
            {
                "rule": point.rule,
                "quote": point.quote,
                "pinpoint": point.pinpoint,
                "quote_verified": True,
            }
            for point in decision.points
        ],
        "cited": list(decision.cited),
        "amounts": [
            {
                "amount": _number(amount.amount),
                "currency": amount.currency,
                "unit": amount.unit,
                "context": amount.context,
                "days": _number(amount.days) if amount.days else None,
                "basis": amount.basis,
            }
            for amount in decision.amounts
        ],
    }


def reconcile_issues(
    plan: Plan, written: list[dict[str, Any]], warnings: list[str]
) -> list[dict[str, Any]]:
    """Align the written issues with the planned ones.

    Written issues are matched by id; issues with an unknown or duplicate id
    fill the planned issues the writer skipped, in order, and any left over
    are appended with new ids. A planned issue nobody wrote is kept with an
    explicit "not analysed" statement and a warning.
    """
    language = plan.language
    planned_ids = [issue.id for issue in plan.issues]
    by_id: dict[str, dict[str, Any]] = {}
    spare: list[dict[str, Any]] = []
    for issue in written:
        if issue["id"] in planned_ids and issue["id"] not in by_id:
            by_id[issue["id"]] = issue
        else:
            spare.append(issue)
    result: list[dict[str, Any]] = []
    for planned in plan.issues:
        found = by_id.get(planned.id) or (spare.pop(0) if spare else None)
        if found is None:
            warnings.append(
                t("warn.issue_not_written", language, id=planned.id)
            )
            found = {
                "question": planned.question,
                "analysis": t("statement.issue_not_analysed", language),
                "conclusion": "",
                "confidence": "low",
                "citations": [],
            }
        issue = {**found, "id": planned.id}
        issue["question"] = issue["question"] or planned.question
        result.append(issue)
    for extra in spare:
        if extra["analysis"] or extra["conclusion"]:
            result.append({**extra, "id": f"I{len(result) + 1}"})
    return result


def search_trace(
    plan: Plan,
    case_law: CaseLawResult,
    decisions: list[ReadDecision],
    statutes_considered: int,
) -> dict[str, Any]:
    """The memo's ``search_trace``, with per-level coverage.

    ``levels`` counts, per court level, how many decisions the searches
    ``found``, how many were ``read`` and how many were ``retained`` in the
    memo; a practice level (administrative authorities, private tribunals)
    is listed only when the searches found decisions of it.
    ``sources_without_results`` lists the searched sources that returned
    nothing. ``queries`` (the keyword searches run, with their kind and
    issues), ``dropped`` (those the cap left out), ``similar`` (the semantic
    searches of the dense leg, empty without it), ``forum_canton`` and
    ``regime_changes`` let the retrieval be replayed without the model
    (``scripts/replay_retrieval.py``).
    """
    levels = {
        level: {
            "found": sum(1 for c in case_law.ranked if c.hit.level == level),
            "read": sum(1 for c in case_law.selected if c.hit.level == level),
            "retained": sum(
                1 for d in decisions if d.candidate.hit.level == level
            ),
        }
        for level in LEVELS
    }
    levels = {
        level: counts
        for level, counts in levels.items()
        if level in COURT_LEVELS or counts["found"]
    }
    return {
        "forum_canton": plan.forum_canton,
        "regime_changes": [
            {"act": change.act, "since": change.since}
            for change in plan.regime_changes
        ],
        "queries": [
            search_record(search)
            for search in case_law.searches
            if search.kind != "similar"
        ],
        "dropped": [search_record(search) for search in case_law.dropped],
        "similar": [
            search_record(search)
            for search in case_law.searches
            if search.kind == "similar"
        ],
        "sources_searched": list(case_law.sources_searched),
        "decisions_considered": len(case_law.ranked),
        "statutes_considered": statutes_considered,
        "levels": levels,
        "sources_without_results": list(case_law.sources_without_results),
    }


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for item in value.values() for s in _strings(item)]
    if isinstance(value, list):
        return [s for item in value for s in _strings(item)]
    return []


def drop_uncited_search_statutes(
    memo: dict[str, Any], statutes: list[StatuteEntry]
) -> None:
    """Remove the articles found by keyword search that the memo never cites.

    The planner's references always stay. Run after verification, when every
    citation is a canonical ``[L1]`` marker or a ``citations`` entry.
    """
    searched = {entry.id for entry in statutes if not entry.from_plan}
    if not searched:
        return
    cited: set[str] = set()
    for key, value in memo.items():
        if key in {"legal_bases", "verification", "search_trace"}:
            continue
        for text in _strings(value):
            cited.update(MARKER_RE.findall(text))
            if text in searched:
                cited.add(text)
    memo["legal_bases"] = [
        basis
        for basis in memo["legal_bases"]
        if basis["id"] not in searched or basis["id"] in cited
    ]


def engine_gaps(
    plan: Plan,
    issue_status: dict[str, str],
    case_law: CaseLawResult,
) -> list[str]:
    """What the research could not cover, stated by the engine itself."""
    language = plan.language
    gaps = [t("gap.cantonal_law", language)]
    for issue in plan.issues:
        status = issue_status.get(issue.id, "none")
        if status == "none":
            gaps.append(
                t(
                    "gap.no_decision",
                    language,
                    id=issue.id,
                    question=issue.question,
                )
            )
        elif status == "not_read":
            gaps.append(
                t(
                    "gap.not_read",
                    language,
                    id=issue.id,
                    question=issue.question,
                )
            )
    if case_law.sources_without_results:
        gaps.append(
            t(
                "gap.sources_without_results",
                language,
                sources=", ".join(case_law.sources_without_results),
            )
        )
    return gaps


def assemble_memo(
    *,
    question: str,
    plan: Plan,
    written: dict[str, Any],
    statutes: list[StatuteEntry],
    decisions: list[ReadDecision],
    case_law: CaseLawResult,
    statutes_considered: int,
    warnings: list[str],
    issue_status: dict[str, str] | None = None,
) -> dict[str, Any]:
    """Build the memo dict; ``verification`` is filled by the verifying stage.

    Parameters
    ----------
    question
        The lawyer's question.
    plan
        The research plan.
    written
        Output of the writing stage.
    statutes, decisions
        Numbered sources.
    case_law
        Outcome of the case-law stage.
    statutes_considered
        Distinct statute articles retrieved.
    warnings
        Collects warnings raised while assembling.
    issue_status
        Per issue: ``retained``, ``not_read`` or ``none`` (for the gaps).

    Returns
    -------
    dict[str, Any]
        The memo, with every key of the schema.
    """
    language = plan.language
    facts = written["facts"]
    gaps = list(written["gaps"])
    for gap in engine_gaps(plan, issue_status or {}, case_law):
        if gap not in gaps:
            gaps.append(gap)
    return {
        "language": language,
        "title": written["title"] or plan.title or question.strip()[:120],
        "short_answer": written["short_answer"],
        "assessment": written["assessment"],
        "facts": {
            "summary": facts["summary"] or plan.facts,
            "assumptions": facts["assumptions"] or list(plan.assumptions),
            "missing_facts": facts["missing_facts"]
            or list(plan.missing_facts),
        },
        "issues": reconcile_issues(plan, written["issues"], warnings),
        "legal_bases": [legal_basis_record(entry) for entry in statutes],
        "case_law": [case_law_record(decision) for decision in decisions],
        "amounts": {
            **written["amounts"],
            "comparables": build_comparables(decisions),
        },
        "arguments": written["arguments"],
        "procedure": written["procedure"],
        "court_preparation": written["court_preparation"],
        "draft": written["draft"],
        "risks": written["risks"],
        "gaps": gaps,
        "follow_up_questions": written["follow_up_questions"],
        "verification": {
            "citations_total": 0,
            "citations_verified": 0,
            "quotes_total": 0,
            "quotes_verified": 0,
            "unsupported_statements": [],
            "warnings": [],
        },
        "search_trace": search_trace(
            plan, case_law, decisions, statutes_considered
        ),
        "disclaimer": t("disclaimer", language),
    }
