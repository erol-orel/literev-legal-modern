"""Reading stage: the model reads each kept decision; the engine checks it.

For each decision the model receives the issues it matched and the best
passages (the search highlights, or windows cut around the query terms in the
full text, plus the end of the decision where the operative part states the
amounts). It extracts the holding, relevance, stance, pinpoint, one verbatim
quote and the amounts awarded. The engine then checks the quote, every amount
and the pinpoint against the decision's text and drops or flags what it
cannot find. A failing read never stops the run.
"""

from __future__ import annotations

import logging
import re

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from typing import Any

from lr_contracts.research import CaseLawSearchPort, LLMPort

from .i18n import t
from .llm import SchemaError, as_text, call_json
from .model import (
    RELEVANCE_LEVELS,
    STANCES,
    Amount,
    Candidate,
    Plan,
    ReadDecision,
)
from .prompts import reading_messages
from .quantum import categorize
from .text import (
    extract_numbers,
    format_number,
    match_quote,
    number_values,
    query_terms,
    window_spans,
)

logger = logging.getLogger(__name__)

MAX_READ_CHARS = 12000
MIN_PASSAGE_CHARS = 1500
WINDOW_CHARS = 1600
TAIL_CHARS = 1500
READ_MAX_TOKENS = 1500
QUOTE_VERIFIED_MIN = 90.0
QUOTE_KEEP_MIN = 75.0

_PINPOINT_NUMBER_RE = re.compile(r"\d+(?:\.\d+)*[a-z]?")
_CURRENCIES = {
    "CHF": "CHF",
    "FR": "CHF",
    "FR.": "CHF",
    "FRS": "CHF",
    "SFR": "CHF",
    "SFR.": "CHF",
    "FRANCS": "CHF",
    "FRANKEN": "CHF",
    "FRANCHI": "CHF",
    "EUR": "EUR",
    "€": "EUR",
    "EURO": "EUR",
    "EUROS": "EUR",
}
_UNITS = {
    "per_day": "per_day",
    "per day": "per_day",
    "daily": "per_day",
    "day": "per_day",
    "total": "total",
    "lump_sum": "total",
    "lump sum": "total",
    "percent": "percent",
    "percentage": "percent",
    "%": "percent",
}


def build_excerpts(
    candidate: Candidate, full_text: str, terms: list[str]
) -> list[tuple[str, str]]:
    """Choose what the model reads from one decision.

    Parameters
    ----------
    candidate
        The decision with its search passages.
    full_text
        The decision's full text, or ``""`` when unavailable.
    terms
        Folded query terms to cut windows around.

    Returns
    -------
    list[tuple[str, str]]
        ``(label, text)`` pairs within ``MAX_READ_CHARS``.
    """
    excerpts: list[tuple[str, str]] = []
    used = 0
    for passage in candidate.passages:
        if used >= MAX_READ_CHARS:
            break
        piece = passage[: MAX_READ_CHARS - used]
        excerpts.append((str(len(excerpts) + 1), piece))
        used += len(piece)
    if not full_text:
        return excerpts
    covered_until = 0
    if used < MIN_PASSAGE_CHARS:
        if len(full_text) <= MAX_READ_CHARS - used:
            return [*excerpts, ("Full text", full_text.strip())]
        tail = TAIL_CHARS if len(full_text) > 2 * WINDOW_CHARS else 0
        budget = MAX_READ_CHARS - used - tail
        spans = window_spans(
            full_text, terms, window=WINDOW_CHARS, budget=budget
        ) or [(0, budget)]
        for start, end in spans:
            excerpts.append(
                (str(len(excerpts) + 1), full_text[start:end].strip())
            )
            used += end - start
        covered_until = spans[-1][1]
    budget = min(TAIL_CHARS, MAX_READ_CHARS - used)
    if budget >= 300 and len(full_text) > budget:
        start = max(covered_until, len(full_text) - budget)
        space = full_text.find(" ", start)
        ending = full_text[space:].strip() if space >= 0 else ""
        if ending:
            excerpts.append(("End of the decision (operative part)", ending))
    return excerpts


def _parse_amount(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    text = as_text(value, 60)
    match = re.search(r"\d[\d'\u2019\u00a0\u202f ]*(?:[.,]\d+)?", text)
    if not match:
        return None
    values = number_values(match.group(0).strip())
    return max(values) if values else None


def _amounts(value: object) -> list[dict[str, Any]]:
    amounts: list[dict[str, Any]] = []
    for entry in value if isinstance(value, list) else []:
        if not isinstance(entry, dict):
            continue
        amount = _parse_amount(entry.get("amount"))
        if amount is None:
            continue
        unit = _UNITS.get(as_text(entry.get("unit"), 30).lower(), "total")
        currency = _CURRENCIES.get(
            as_text(entry.get("currency"), 10).upper(), ""
        )
        if unit != "percent" and not currency:
            currency = "CHF"
        if unit == "percent":
            currency = ""
        amounts.append(
            {
                "amount": amount,
                "currency": currency,
                "unit": unit,
                "context": as_text(entry.get("context"), 400),
            }
        )
    return amounts[:12]


def validate_reading(
    raw: dict[str, Any], issue_ids: list[str]
) -> dict[str, Any]:
    """Normalize the model's reading of one decision.

    Raises
    ------
    SchemaError
        When the reply has no ``holding``.
    """
    if not isinstance(raw.get("holding"), str):
        raise SchemaError('the reply must contain a "holding" string')
    level = as_text(raw.get("relevance_level"), 20).lower()
    stance = as_text(raw.get("stance"), 20).lower()
    issues = raw.get("issues")
    return {
        "relevance_level": level if level in RELEVANCE_LEVELS else "low",
        "stance": stance if stance in STANCES else "neutral",
        "issues": [
            i
            for i in (issues if isinstance(issues, list) else [])
            if isinstance(i, str) and i in issue_ids
        ],
        "holding": as_text(raw.get("holding"), 1200),
        "relevance": as_text(raw.get("relevance"), 800),
        "pinpoint": as_text(raw.get("pinpoint"), 80),
        "quote": as_text(raw.get("quote"), 1500),
        "amounts": _amounts(raw.get("amounts")),
    }


def pinpoint_found(pinpoint: str, text: str) -> bool:
    """Whether every number of ``pinpoint`` (``consid. 3.1``) is in ``text``."""
    numbers = _PINPOINT_NUMBER_RE.findall(pinpoint)
    return all(
        re.search(rf"(?<![\d.]){re.escape(number)}(?!\d)", text)
        for number in numbers
    )


def _unread(
    candidate: Candidate, language: str, source_text: str
) -> ReadDecision:
    hit = candidate.hit
    return ReadDecision(
        candidate=candidate,
        ok=False,
        holding=hit.summary.strip()[:600] if hit.summary else "",
        relevance=t("decision.not_read", language),
        relevance_level="low",
        stance="neutral",
        pinpoint="",
        quote="",
        quote_verified=False,
        amounts=[],
        issues=list(candidate.issues),
        source_text=source_text,
        warnings=[t("warn.read_failed", language, decision=candidate.display)],
    )


def read_one(
    candidate: Candidate,
    *,
    question: str,
    plan: Plan,
    case_law: CaseLawSearchPort,
    llm: LLMPort,
) -> ReadDecision:
    """Read and check one decision; never raises.

    Parameters
    ----------
    candidate
        The decision to read.
    question
        The lawyer's question.
    plan
        The research plan (issues, memo language).
    case_law
        Case-law port, for the full text.
    llm
        Chat-model port.

    Returns
    -------
    ReadDecision
        The checked reading, or an unread record with a warning.
    """
    try:
        return _read(
            candidate, question=question, plan=plan, case_law=case_law, llm=llm
        )
    except Exception:
        logger.exception("Reading %s failed", candidate.display)
        return _unread(candidate, plan.language, "")


def _read(
    candidate: Candidate,
    *,
    question: str,
    plan: Plan,
    case_law: CaseLawSearchPort,
    llm: LLMPort,
) -> ReadDecision:
    language = plan.language
    hit = candidate.hit
    try:
        full_text = case_law.fetch_text(hit.source, hit.record_key) or ""
    except Exception:
        logger.exception("Could not fetch %s/%s", hit.source, hit.record_key)
        full_text = ""
    excerpts = build_excerpts(
        candidate, full_text, query_terms(candidate.queries)
    )
    excerpt_text = "\n\n".join(text for _, text in excerpts)
    if hit.summary:
        excerpt_text = f"{excerpt_text}\n\n{hit.summary}".strip()
    source_text = full_text or excerpt_text
    if not excerpt_text:
        return _unread(candidate, language, source_text)
    issues = [
        i for i in plan.issues if i.id in candidate.issues
    ] or plan.issues
    issue_ids = [issue.id for issue in plan.issues]
    system, user = reading_messages(
        question,
        language=language,
        issues=issues,
        candidate=candidate,
        excerpts=excerpts,
    )
    try:
        data = call_json(
            llm,
            system=system,
            user=user,
            validate=lambda raw: validate_reading(raw, issue_ids),
            max_tokens=READ_MAX_TOKENS,
        )
    except Exception:
        logger.exception("Reading %s failed", candidate.display)
        return _unread(candidate, language, source_text)

    texts = [text for text in (full_text, excerpt_text) if text]
    warnings: list[str] = []
    quote, verified = _check_quote(data["quote"], texts)
    if data["quote"] and not quote:
        warnings.append(
            t("warn.quote_dropped", language, decision=candidate.display)
        )
    elif quote and not verified:
        warnings.append(
            t("warn.quote_unverified", language, decision=candidate.display)
        )
    numbers = set().union(*(extract_numbers(text) for text in texts))
    amounts: list[Amount] = []
    for entry in data["amounts"]:
        if round(entry["amount"], 2) not in numbers:
            shown = format_number(entry["amount"])
            warnings.append(
                t(
                    "warn.amount_dropped",
                    language,
                    amount=f"{entry['currency']} {shown}".strip(),
                    decision=candidate.display,
                )
            )
            continue
        amounts.append(
            Amount(
                amount=entry["amount"],
                currency=entry["currency"],
                unit=entry["unit"],
                context=entry["context"],
                category=categorize(entry["context"]),
            )
        )
    pinpoint = data["pinpoint"]
    if pinpoint and not any(pinpoint_found(pinpoint, text) for text in texts):
        warnings.append(
            t(
                "warn.pinpoint_dropped",
                language,
                pinpoint=pinpoint,
                decision=candidate.display,
            )
        )
        pinpoint = ""
    return ReadDecision(
        candidate=candidate,
        ok=True,
        holding=data["holding"],
        relevance=data["relevance"],
        relevance_level=data["relevance_level"],
        stance=data["stance"],
        pinpoint=pinpoint,
        quote=quote,
        quote_verified=verified,
        amounts=amounts,
        issues=data["issues"] or list(candidate.issues),
        source_text=source_text,
        warnings=warnings,
    )


def _check_quote(quote: str, texts: list[str]) -> tuple[str, bool]:
    """Return the quote to keep and whether it is verified.

    A quote found (score >= ``QUOTE_VERIFIED_MIN``) is replaced by the exact
    source characters; a near miss (>= ``QUOTE_KEEP_MIN``) is kept but
    marked unverified; anything else is dropped.
    """
    if not quote:
        return "", False
    best_score, best_text = 0.0, ""
    for text in texts:
        match = match_quote(quote, text)
        if match.score > best_score:
            best_score, best_text = match.score, match.text
        if best_score >= QUOTE_VERIFIED_MIN:
            break
    if best_score >= QUOTE_VERIFIED_MIN and best_text:
        return best_text, True
    if best_score >= QUOTE_KEEP_MIN:
        return quote, False
    return "", False


def read_decisions(
    candidates: list[Candidate],
    *,
    question: str,
    plan: Plan,
    case_law: CaseLawSearchPort,
    llm: LLMPort,
    max_workers: int,
    on_step: Callable[[int, int], None],
) -> list[ReadDecision]:
    """Read the selected decisions concurrently.

    ``on_step(done, total)`` is called from the calling thread as each read
    completes. Results keep the order of ``candidates``.
    """
    if not candidates:
        return []
    results: list[ReadDecision | None] = [None] * len(candidates)
    with ThreadPoolExecutor(
        max_workers=max(1, min(max_workers, len(candidates)))
    ) as pool:
        futures: dict[Future[ReadDecision], int] = {
            pool.submit(
                read_one,
                candidate,
                question=question,
                plan=plan,
                case_law=case_law,
                llm=llm,
            ): index
            for index, candidate in enumerate(candidates)
        }
        try:
            for done, future in enumerate(as_completed(futures), start=1):
                results[futures[future]] = future.result()
                on_step(done, len(candidates))
        except BaseException:
            for future in futures:
                future.cancel()
            raise
    return [result for result in results if result is not None]
