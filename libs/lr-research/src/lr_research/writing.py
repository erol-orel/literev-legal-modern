"""Writing stage: the model writes the memo from the numbered sources.

The model writes only the analytical parts of the memo. The records of the
statutes and decisions (``legal_bases``, ``case_law``), the verification
report, the search trace and the disclaimer are filled by the engine.
"""

from __future__ import annotations

import re

from typing import Any

from lr_contracts.research import LLMPort

from .llm import SchemaError, as_text, as_text_list, call_json

WRITE_MAX_TOKENS = 10000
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


def _assessment(value: dict[str, Any]) -> dict[str, Any]:
    scenarios = []
    for entry in _list(value, "scenarios"):
        if not isinstance(entry, dict):
            continue
        scenario = {
            "id": as_text(entry.get("id"), 3).upper(),
            "condition": as_text(entry.get("condition"), 600),
            "outcome": as_text(entry.get("outcome"), 3000),
            "amount_range": as_text(entry.get("amount_range"), 200),
            "citations": citation_ids(entry.get("citations")),
        }
        if scenario["condition"] or scenario["outcome"]:
            scenarios.append(scenario)
    chances = value.get("chances")
    chances = chances if isinstance(chances, dict) else {}
    rating = as_text(chances.get("rating"), 20).lower()
    action = value.get("next_action")
    if isinstance(action, str):
        action = {"action": action}
    action = action if isinstance(action, dict) else {}
    return {
        "scenarios": scenarios[:6],
        "chances": {
            "rating": rating if rating in RATINGS else "uncertain",
            "reason": as_text(chances.get("reason"), 1500),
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
    _list(draft, "outline", strings=True)
    return {
        "title": as_text(raw.get("title"), 200),
        "short_answer": short_answer,
        "assessment": _assessment(assessment),
        "facts": {
            "summary": as_text(facts.get("summary"), 4000),
            "assumptions": as_text_list(facts.get("assumptions")),
            "missing_facts": as_text_list(facts.get("missing_facts")),
        },
        "issues": issues,
        "amounts": {
            "summary": as_text(amounts.get("summary"), 6000),
            "items": _amount_items(amounts.get("items")),
        },
        "arguments": {
            "for": _cited_items(arguments.get("for"), ("text",)),
            "against": _cited_items(arguments.get("against"), ("text",)),
        },
        "procedure": [
            {**step, "step": _LIST_NUMBER.sub("", step["step"], count=1)}
            for step in _cited_items(
                raw.get("procedure"), ("step", "details", "deadline")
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
) -> dict[str, Any]:
    """Run the writing stage with prompts built by the pipeline.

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
    )
