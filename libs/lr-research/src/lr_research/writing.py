"""Writing stage: the model writes the memo from the numbered sources.

The model writes only the analytical parts of the memo. The records of the
statutes and decisions (``legal_bases``, ``case_law``), the verification
report, the search trace and the disclaimer are filled by the engine.
"""

from __future__ import annotations

import re

from typing import Any

from lr_contracts.research import (
    MEMO_MAX_NEXT_STEPS,
    MEMO_MAX_SCENARIOS,
    LLMPort,
)

from .llm import CallTrace, SchemaError, as_text, as_text_list, call_json
from .markers import MARKER_RE
from .text import number_values

# The memo's output cap: at 10,000 the memos of the gold set filled 94 to
# 99 % of it. The Django port caps it at RESEARCH_LLM_MAX_OUTPUT_TOKENS
# (16,384 by default), reasoning headroom on top.
WRITE_MAX_TOKENS = 14000
CONFIDENCE_LEVELS = ("high", "medium", "low")


def citation_ids(value: object) -> list[str]:
    """Normalize a ``citations`` list: ``["[s1]", "L2"]`` -> ``["S1", "L2"]``.

    Entries that are not ids are kept upper-cased so that verification can
    report them; non-strings are dropped.
    """
    ids: list[str] = []
    for entry in value if isinstance(value, list) else []:
        if not isinstance(entry, str):
            continue
        token = entry.strip().strip("[]").replace(" ", "").upper()
        if token and token not in ids:
            ids.append(token)
    return ids


def _confidence(value: object) -> str:
    text = as_text(value, 20).lower()
    return text if text in CONFIDENCE_LEVELS else "low"


# A list number the model wrote itself (« 1. », « 2) », « IV. »): the
# memo's numbered lists are numbered by the page and the Word export, so a
# kept number would read « 1. 1. ». Digits or a roman numeral, then « . » or
# « ) » and a space, so « 4.5 mois » and « Art. 429 » stay as written.
_LIST_NUMBER = re.compile(r"^\s*(?:\d{1,2}|[IVX]{1,5})[.)]\s+")


def _unnumbered(items: list[str]) -> list[str]:
    """Drop the list number each item starts with, if any."""
    return [_LIST_NUMBER.sub("", item, count=1) or item for item in items]


def _cited_items(
    value: object, fields: tuple[str, ...]
) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for entry in value if isinstance(value, list) else []:
        if isinstance(entry, str):
            entry = {fields[0]: entry}
        if not isinstance(entry, dict):
            continue
        item: dict[str, Any] = {
            name: as_text(entry.get(name), 4000) for name in fields
        }
        if not any(item.values()):
            continue
        item["citations"] = citation_ids(entry.get("citations"))
        items.append(item)
    return items[:30]


def _days(value: object) -> int | float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value <= 0:
        return None
    return int(value) if float(value).is_integer() else value


def _figure(value: object) -> int | float | None:
    """A figure the model gave as a number or a string (« 27'400 »)."""
    if isinstance(value, str):
        values = number_values(value.strip().removeprefix("CHF").strip())
        value = max(values) if values else None
    return _days(value)


# Lines of a calculation, one per head of claim. A longer one is never
# summed in part: it is marked (``lines_cut``) and stays undetermined.
MAX_COMPONENTS = 12
# Characters of the name of a base a line is counted in (« salaire »).
MAX_BASE_CHARS = 80


def _rate(value: object, unit: str) -> dict[str, Any] | None:
    if isinstance(value, (int, float, str)) and not isinstance(value, bool):
        value = {"amount": value}
    if not isinstance(value, dict):
        return None
    amount = _figure(value.get("amount"))
    if amount is None:
        return None
    return {
        "amount": amount,
        "currency": as_text(value.get("currency"), 10).upper() or "CHF",
        "unit": "per_month" if unit == "month" else "per_day",
        "citations": citation_ids(value.get("citations")),
    }


def _component(entry: dict[str, Any]) -> dict[str, Any] | None:
    unit = as_text(entry.get("unit"), 20).lower()
    unit = (
        "month"
        if unit.startswith(("month", "mois", "monat", "mes"))
        else "day"
    )
    quantity = _figure(entry.get("quantity", entry.get("days")))
    rate = _rate(entry.get("rate"), unit)
    # The base a line is counted in when the question does not give it
    # (« salaire »: « 2 à 4 mois de salaire »); a line with a rate has none.
    base = "" if rate else as_text(entry.get("base"), MAX_BASE_CHARS)
    low, high = _figure(entry.get("low")), _figure(entry.get("high"))
    # A sum without its quantity and rate is kept: it is part of the total,
    # and the checks say it cannot be verified.
    if all(v is None for v in (quantity, rate, low, high)) and not base:
        return None
    return {
        "label": as_text(entry.get("label"), 200),
        "basis": as_text(entry.get("basis"), 120),
        "quantity": quantity,
        "quantity_high": _figure(entry.get("quantity_high")),
        "unit": unit,
        "base": base,
        "rate": rate,
        "low_rate": _rate(entry.get("low_rate"), unit),
        "low": low,
        "high": high,
        "citations": citation_ids(entry.get("citations")),
    }


def _calculation(value: object) -> dict[str, Any] | None:
    """The client's figure as the model proposes it, one component per head
    (days times daily rate, months times monthly salary…); the verifying stage
    checks and recomputes it and sets ``determined`` and ``reason``. A
    component counted in a base the question does not give names it
    (``base``) and has no rate; ``missing_bases`` lists those bases when the
    model could give no component. A single component given at the top level (``days``, ``rate``) is read
    as one component."""
    if not isinstance(value, dict):
        return None
    entries = value.get("components")
    if not isinstance(entries, list) or not entries:
        entries = [value] if value.get("rate") else []
    components = [
        component
        for entry in entries
        if isinstance(entry, dict)
        for component in [_component(entry)]
        if component is not None
    ]
    calculation: dict[str, Any] = {
        "text": as_text(value.get("text"), 1500),
        "basis": as_text(value.get("basis"), 120),
        "components": components[:MAX_COMPONENTS],
        "low": _figure(value.get("low")),
        "high": _figure(value.get("high")),
        "currency": as_text(value.get("currency"), 10).upper() or "CHF",
        "interest": as_text(value.get("interest"), 1000),
        "citations": citation_ids(value.get("citations")),
        # The bases the figure needs that the question does not give.
        "missing_bases": as_text_list(
            value.get("missing_bases"), MAX_COMPONENTS, MAX_BASE_CHARS
        ),
    }
    if not (calculation["text"] or components or calculation["missing_bases"]):
        return None
    if len(components) > MAX_COMPONENTS:
        calculation["lines_cut"] = True
    return calculation


STEP_FIELDS = ("action", "deadline", "trigger", "authority")


def step_order(step: dict[str, Any], *, now: bool) -> tuple[bool, int]:
    """Urgency rank of a next step: what the client can do at the present
    stage before what a later act will open (``now`` false: the appeal
    against a decision only announced); at one stage, a deadline that
    forfeits a right first, then any other deadline, then the rest."""
    if step.get("forfeiture"):
        rank = 0
    else:
        rank = 1 if step.get("deadline") else 2
    return not now, rank


def _next_steps(value: object) -> list[dict[str, Any]]:
    """The next steps, most urgent first (stable within a rank), at most
    ``MEMO_MAX_NEXT_STEPS``.

    An optional v2 field read tolerantly: one step given as an object or a
    sentence instead of a list is kept, anything else is dropped.
    """
    if isinstance(value, (dict, str)):
        value = [value]
    steps: list[tuple[tuple[bool, int], dict[str, Any]]] = []
    for entry in value if isinstance(value, list) else []:
        if isinstance(entry, str):
            entry = {"action": entry}
        if not isinstance(entry, dict):
            continue
        step: dict[str, Any] = {
            name: as_text(entry.get(name), 1000) for name in STEP_FIELDS
        }
        if not step["action"]:
            continue
        # A label of a table cell: its sources are the step's.
        step["deadline_short"] = MARKER_RE.sub(
            "", as_text(entry.get("deadline_short"), 120)
        ).strip()
        step["forfeiture"] = entry.get("forfeiture") is True
        step["citations"] = citation_ids(entry.get("citations"))
        now = entry.get("open_now") is not False
        steps.append((step_order(step, now=now), step))
    steps.sort(key=lambda ranked: ranked[0])
    return [step for _, step in steps[:MEMO_MAX_NEXT_STEPS]]


# Themes of « À compléter » the writer may give.
MAX_THEMES = 6
# Facts the question establishes, as the writer lists them.
MAX_ESTABLISHED = 5


def _to_complete(value: object) -> list[dict[str, Any]]:
    """What the lawyer must still obtain, by theme, at most
    :data:`MAX_THEMES`: an optional field read tolerantly, a theme with
    neither question nor document dropped."""
    themes: list[dict[str, Any]] = []
    for entry in value if isinstance(value, list) else []:
        if not isinstance(entry, dict):
            continue
        theme = {
            "theme": as_text(entry.get("theme"), 120),
            "stakes": as_text(entry.get("stakes"), 200),
            "questions": as_text_list(entry.get("questions")),
            "documents": as_text_list(entry.get("documents")),
        }
        if theme["questions"] or theme["documents"]:
            themes.append(theme)
    return themes[:MAX_THEMES]


def _amount_items(value: object) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for entry in value if isinstance(value, list) else []:
        for item in _cited_items([entry], ("label", "value")):
            details = entry if isinstance(entry, dict) else {}
            item["days"] = _days(details.get("days"))
            item["basis"] = as_text(details.get("basis"), 120)
            items.append(item)
    return items[:30]


RATINGS = ("good", "uncertain", "poor")


def _scenarios(value: object) -> list[object]:
    """The scenarios as a list, read tolerantly like the next steps: one
    scenario given as an object is kept; anything else that is not a list
    (« "A" ») gives none, and the entries that are no object are dropped
    by the caller."""
    if isinstance(value, dict):
        return [value]
    return value if isinstance(value, list) else []


def _rating(value: object) -> str:
    """A rating of the client's chances, ``""`` when the writer gave none."""
    rating = as_text(value, 20).lower()
    return rating if rating in RATINGS else ""


def _overall_rating(value: object, scenarios: list[dict[str, Any]]) -> str:
    """The rating of the case: the one every scenario has, else the
    writer's, else ``uncertain``."""
    ratings = {scenario["rating"] for scenario in scenarios}
    if len(ratings) == 1 and "" not in ratings:
        return str(ratings.pop())
    return _rating(value) or "uncertain"


def _assessment(value: dict[str, Any]) -> dict[str, Any]:
    scenarios = []
    for entry in _scenarios(value.get("scenarios")):
        if not isinstance(entry, dict):
            continue
        scenario = {
            "id": as_text(entry.get("id"), 3).upper(),
            "condition": as_text(entry.get("condition"), 600),
            "outcome": as_text(entry.get("outcome"), 3000),
            "rating": _rating(entry.get("rating")),
            "amount_range": as_text(entry.get("amount_range"), 200),
            "citations": citation_ids(entry.get("citations")),
        }
        if scenario["condition"] or scenario["outcome"]:
            scenarios.append(scenario)
    chances = value.get("chances")
    chances = chances if isinstance(chances, dict) else {}
    action = value.get("next_action")
    if isinstance(action, str):
        action = {"action": action}
    action = action if isinstance(action, dict) else {}
    confidence = value.get("confidence")
    if isinstance(confidence, str):
        confidence = {"level": confidence}
    confidence = confidence if isinstance(confidence, dict) else {}
    level = as_text(confidence.get("level"), 20).lower()
    return {
        "scenarios": scenarios[:MEMO_MAX_SCENARIOS],
        "chances": {
            "rating": _overall_rating(chances.get("rating"), scenarios),
            "reason": as_text(chances.get("reason"), 1500),
        },
        "confidence": {
            "level": level if level in CONFIDENCE_LEVELS else "medium",
            "reason": as_text(confidence.get("reason"), 1500),
        },
        "next_action": {
            "action": as_text(action.get("action"), 1000),
            "deadline": as_text(action.get("deadline"), 600),
            "citations": citation_ids(action.get("citations")),
        },
    }


def _section(raw: dict[str, Any], key: str) -> dict[str, Any]:
    value = raw.get(key)
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise SchemaError(f'"{key}" must be a JSON object')
    return value


def _list(
    raw: dict[str, Any], key: str, *, strings: bool = False
) -> list[Any]:
    value = raw.get(key)
    if value is None:
        return []
    if strings and isinstance(value, str):
        return [value]
    if not isinstance(value, list):
        raise SchemaError(f'"{key}" must be a JSON list')
    return value


def validate_written(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize the model's memo JSON.

    Parameters
    ----------
    raw
        The model's JSON object.

    Returns
    -------
    dict[str, Any]
        The analytical part of the memo, with every key of the schema present.

    Raises
    ------
    SchemaError
        When ``short_answer`` is empty or ``issues`` is not a list.
    """
    short_answer = as_text(raw.get("short_answer"), 6000)
    if not short_answer:
        raise SchemaError('"short_answer" is missing or empty')
    raw_issues = raw.get("issues")
    if not isinstance(raw_issues, list):
        raise SchemaError('"issues" must be a list with one entry per issue')
    issues: list[dict[str, Any]] = []
    for entry in raw_issues:
        if not isinstance(entry, dict):
            raise SchemaError(
                'each entry of "issues" must be an object with "id", '
                '"question", "analysis", "conclusion", "confidence" and '
                '"citations"'
            )
        issues.append(
            {
                "id": as_text(entry.get("id"), 10).upper(),
                "question": as_text(entry.get("question"), 600),
                "analysis": as_text(entry.get("analysis"), 15000),
                "conclusion": as_text(entry.get("conclusion"), 3000),
                "confidence": _confidence(entry.get("confidence")),
                "citations": citation_ids(entry.get("citations")),
            }
        )
    facts = _section(raw, "facts")
    amounts = _section(raw, "amounts")
    arguments = _section(raw, "arguments")
    preparation = _section(raw, "court_preparation")
    assessment = _section(raw, "assessment")
    draft = _section(raw, "draft")
    for key in ("for", "against"):
        _list(arguments, key)
    _list(amounts, "items")
    _list(raw, "procedure")
    for key in ("risks", "follow_up_questions", "gaps"):
        _list(raw, key, strings=True)
    conclusions = raw.get("conclusions")
    if isinstance(conclusions, dict):  # {"1": "…", "2": "…"}: optional, v2
        conclusions = list(conclusions.values())
    _list(draft, "outline", strings=True)
    return {
        "title": as_text(raw.get("title"), 200),
        "short_answer": short_answer,
        "assessment": _assessment(assessment),
        "facts": {
            "established": as_text_list(
                facts.get("established"), limit=MAX_ESTABLISHED, size=400
            ),
            "summary": as_text(facts.get("summary"), 4000),
            "assumptions": as_text_list(facts.get("assumptions")),
            "missing_facts": as_text_list(facts.get("missing_facts")),
        },
        "issues": issues,
        "next_steps": _next_steps(raw.get("next_steps")),
        "amounts": {
            "summary": as_text(amounts.get("summary"), 6000),
            "calculation": _calculation(amounts.get("calculation")),
            "items": _amount_items(amounts.get("items")),
        },
        "arguments": {
            "for": _cited_items(arguments.get("for"), ("text",)),
            "against": _cited_items(arguments.get("against"), ("text",)),
        },
        "procedure": [
            {**step, "step": _LIST_NUMBER.sub("", step["step"], count=1)}
            for step in _cited_items(
                raw.get("procedure"),
                (
                    "step",
                    "details",
                    "deadline",
                    "deadline_short",
                    "trigger",
                    "authority",
                ),
            )
        ],
        "court_preparation": {
            "checklist": as_text_list(preparation.get("checklist")),
            "evidence": as_text_list(preparation.get("evidence")),
            "client_questions": as_text_list(
                preparation.get("client_questions")
            ),
            "pleading_outline": _unnumbered(
                as_text_list(preparation.get("pleading_outline"))
            ),
        },
        "draft": {
            "title": as_text(draft.get("title"), 300),
            "outline": _unnumbered(
                as_text_list(draft.get("outline"), limit=30, size=3000)
            ),
        },
        "to_complete": _to_complete(raw.get("to_complete")),
        "conclusions": _unnumbered(
            as_text_list(conclusions, limit=5, size=3000)
        ),
        "risks": as_text_list(raw.get("risks")),
        "gaps": as_text_list(raw.get("gaps")),
        "follow_up_questions": as_text_list(raw.get("follow_up_questions")),
    }


def write_memo(
    llm: LLMPort,
    *,
    system: str,
    user: str,
    max_tokens: int,
    retry_max_tokens: int,
    trace: CallTrace | None = None,
) -> dict[str, Any]:
    """Run the writing stage with prompts built by the pipeline.

    ``trace``, when given, is filled with the repair retry and the replies
    cut off at the output limit (:class:`~lr_research.llm.CallTrace`).

    Returns
    -------
    dict[str, Any]
        The validated analytical part of the memo.

    Raises
    ------
    ValueError
        When the reply is unusable even after the repair retry.
    """
    return call_json(
        llm,
        system=system,
        user=user,
        validate=validate_written,
        max_tokens=max_tokens,
        retry_max_tokens=retry_max_tokens,
        trace=trace,
    )
