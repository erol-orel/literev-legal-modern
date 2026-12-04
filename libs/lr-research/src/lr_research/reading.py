"""Reading stage: the model reads each kept decision; the engine checks it.

For each decision the model receives the issues it matched and the best
passages (the search highlights, windows cut around the query terms in the
full text, and the end of the decision where the operative part states the
amounts; leading decisions get twice the budget). It extracts the holding,
relevance, stance, one verbatim quote, rules of practice with their quotes,
the leading decisions the court relies on, and the amounts awarded with the
days they compensate and their legal basis. The engine then checks every
quote, amount, day count, basis and cited decision against the decision's own
text, takes the pinpoint from the considérant under which the verified quote
stands, and drops what it cannot find. A failing read never stops the run.

An ATF is the published extract of a Federal Court judgment. When a search
also returned that judgment (``Candidate.twin``), the model reads its
passages, facts and operative part too, within the same budget: they hold the
amounts the extract leaves out. Text from either version is accepted; a quote
found only in the judgment is pinpointed in it (``6B_478/2016 consid. 4``).
"""

from __future__ import annotations

import logging
import re
import threading
import unicodedata

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from typing import Any

from lr_contracts.research import CaseLawHit, CaseLawSearchPort, LLMPort

from .citations import find_decision_citations
from .i18n import t
from .llm import SchemaError, as_text, call_json
from .model import (
    RELEVANCE_LEVELS,
    STANCES,
    Amount,
    Candidate,
    Plan,
    Point,
    ReadDecision,
)
from .prompts import reading_messages
from .references import (
    find_references,
    parse_reference,
    same_act,
    same_article,
)
from .text import (
    QUOTE_MIN_SCORE,
    best_quote_match,
    day_values,
    format_number,
    heading_before,
    money_values,
    number_values,
    percent_values,
    query_terms,
    window_spans,
)

logger = logging.getLogger(__name__)

MAX_READ_CHARS = 12000
LEADING_READ_CHARS = 24000
WINDOW_CHARS = 1600
TAIL_CHARS = 1500
READ_MAX_TOKENS = 2500
MAX_POINTS = 3
MAX_CITED = 8
# Characters of an ATF's budget read from the judgment it was published from.
TWIN_READ_CHARS = 8000
_FACTS_RE = re.compile(r"^\s*(?:Faits|Sachverhalt|Fatti)\s*:", re.MULTILINE)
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
_AMOUNT_RE = re.compile(
    r"\d[\d'\N{RIGHT SINGLE QUOTATION MARK}\N{NO-BREAK SPACE}"
    r"\N{NARROW NO-BREAK SPACE} ]*(?:[.,]\d+)?"
)
_PINPOINT_PREFIX = {"de": "E.", "en": "§", "fr": "consid.", "it": "consid."}


def read_budget(candidate: Candidate) -> int:
    """Characters the model reads from a decision (more for leading ones).

    An ATF read with its docket judgment leaves ``TWIN_READ_CHARS`` to it.
    """
    budget = LEADING_READ_CHARS if candidate.leading else MAX_READ_CHARS
    return budget - TWIN_READ_CHARS if candidate.twin else budget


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
        ``(label, text)`` pairs within :func:`read_budget`: the search
        passages, then (when they fill less than half the budget) windows of
        the full text where the terms are densest, then the decision's end.
    """
    budget = read_budget(candidate)
    excerpts: list[tuple[str, str]] = []
    used = 0
    for passage in candidate.passages:
        if used >= budget:
            break
        piece = passage[: budget - used]
        excerpts.append((str(len(excerpts) + 1), piece))
        used += len(piece)
    if not full_text:
        return excerpts
    covered_until = 0
    if used < budget // 2:
        if len(full_text) <= budget - used:
            return [*excerpts, ("Full text", full_text.strip())]
        tail = TAIL_CHARS if len(full_text) > 2 * WINDOW_CHARS else 0
        room = budget - used - tail
        spans = window_spans(
            full_text, terms, window=WINDOW_CHARS, budget=room
        ) or [(0, room)]
        for start, end in spans:
            excerpts.append(
                (str(len(excerpts) + 1), full_text[start:end].strip())
            )
            used += end - start
        covered_until = spans[-1][1]
    room = min(TAIL_CHARS, budget - used)
    if room >= 300 and len(full_text) > room:
        start = max(covered_until, len(full_text) - room)
        space = full_text.find(" ", start)
        ending = full_text[space:].strip() if space >= 0 else ""
        if ending:
            excerpts.append(("End of the decision (operative part)", ending))
    return excerpts


def twin_excerpts(
    candidate: Candidate, text: str, published: str
) -> list[tuple[str, str]]:
    """Choose what the model reads from the judgment an ATF was published from.

    Parameters
    ----------
    candidate
        The ATF, with its ``twin`` and ``twin_passages``.
    text
        The judgment's full text, or ``""`` when unavailable.
    published
        The ATF's text, whose passages are not repeated.

    Returns
    -------
    list[tuple[str, str]]
        ``(label, text)`` pairs within ``TWIN_READ_CHARS``, labelled with the
        docket: the judgment's search passages not in the ATF (at most half
        the budget), then its facts and its end (the operative part).
    """
    if candidate.twin is None:
        return []
    docket = candidate.twin.citation or candidate.twin.record_key
    folded = " ".join(published.split())
    excerpts: list[tuple[str, str]] = []
    used = 0
    for passage in candidate.twin_passages:
        if used >= TWIN_READ_CHARS // 2:
            break
        if " ".join(passage.split()) in folded:
            continue
        piece = passage[: TWIN_READ_CHARS // 2 - used]
        excerpts.append((f"{docket}, {len(excerpts) + 1}", piece))
        used += len(piece)
    room = TWIN_READ_CHARS - used
    if not text.strip():
        return excerpts
    if len(text) <= room:
        return [*excerpts, (f"{docket}, full text", text.strip())]
    facts = _FACTS_RE.search(text)
    start = facts.start() if facts else 0
    ending = min(TAIL_CHARS, room // 2)
    stop = start + room - ending
    tail = max(stop, len(text) - ending)
    pieces = [
        (f"{docket}, facts", text[start:stop].strip()),
        (
            f"{docket}, end of the judgment (operative part)",
            text[tail:].strip(),
        ),
    ]
    return [*excerpts, *((label, piece) for label, piece in pieces if piece)]


def _parse_amount(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    match = _AMOUNT_RE.search(as_text(value, 60))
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
                "days": _parse_amount(entry.get("days")),
                "basis": as_text(entry.get("basis"), 120),
                "context": as_text(entry.get("context"), 400),
            }
        )
    return amounts[:12]


def _points(value: object) -> list[dict[str, str]]:
    points: list[dict[str, str]] = []
    for entry in value if isinstance(value, list) else []:
        if not isinstance(entry, dict):
            continue
        rule = as_text(entry.get("rule"), 500)
        quote = as_text(entry.get("quote"), 1200)
        if rule and quote:
            points.append({"rule": rule, "quote": quote})
    return points[:MAX_POINTS]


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
    cited = raw.get("cited")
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
        "quote": as_text(raw.get("quote"), 1500),
        "points": _points(raw.get("points")),
        "cited": [
            as_text(entry, 120)
            for entry in (cited if isinstance(cited, list) else [])
            if as_text(entry, 120)
        ][:MAX_CITED],
        "amounts": _amounts(raw.get("amounts")),
        "former_law": raw.get("former_law") is True,
    }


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
        The research plan (issues, memo language, regime changes).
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


class _Evidence:
    """The decision's own text, for checking what the model extracted.

    ``twin_text`` is the judgment an ATF was published from: what the model
    extracted may come from either version.
    """

    def __init__(
        self, text: str, candidate: Candidate, twin_text: str = ""
    ) -> None:
        self.own = unicodedata.normalize("NFC", text)
        self.twin = unicodedata.normalize("NFC", twin_text)
        self.text = f"{self.own}\n\n{self.twin}" if self.twin else self.own
        self.candidate = candidate
        self.money = money_values(self.text)
        self.percents = percent_values(self.text)
        self.days = day_values(self.text)

    def quote(self, quote: str) -> tuple[str, str]:
        """The verified source wording of ``quote`` and its pinpoint.

        A quote found in the ATF is pinpointed in it; one found only in the
        judgment it was published from, in that judgment, under its docket.
        """
        if not quote:
            return "", ""
        hit, text, docket = self.candidate.hit, self.own, ""
        match = best_quote_match(quote, [text])
        twin = self.candidate.twin
        missed = match.score < QUOTE_MIN_SCORE or not match.text
        if missed and twin is not None and self.twin:
            hit, text = twin, self.twin
            docket = twin.citation or twin.record_key
            match = best_quote_match(quote, [text])
        if match.score < QUOTE_MIN_SCORE or not match.text:
            return "", ""
        paragraphs = hit.level == "international"
        number = heading_before(text, match.start, paragraphs=paragraphs)
        prefix = (
            "§"
            if paragraphs
            else _PINPOINT_PREFIX.get(hit.language, "consid.")
        )
        pinpoint = f"{prefix} {number}" if number else ""
        return match.text, " ".join(
            part for part in (docket, pinpoint) if part
        )

    def basis(self, basis: str) -> str:
        """``basis`` when it names an article the decision itself cites."""
        reference = parse_reference(basis)
        if reference is None:
            return ""
        for found in find_references(self.text):
            for cited in found.references:
                if same_article(cited.article, reference.article) and (
                    same_act(cited.act, reference.act)
                ):
                    return basis
        return ""

    def cited(self, entries: list[str]) -> list[str]:
        """The cited decisions found in the text, as the text writes them."""
        in_text = {c.key: c for c in find_decision_citations(self.text)}
        found: list[str] = []
        for entry in entries:
            for citation in find_decision_citations(entry):
                source = in_text.get(citation.key)
                if source is None:
                    continue
                label = self.text[source.start : source.stop].strip(" ,;")
                label = re.sub(r"\s+", " ", label)
                if label not in found:
                    found.append(label)
        return found


def _fetch(case_law: CaseLawSearchPort, hit: CaseLawHit) -> str:
    """The decision's full text, or ``""`` when it cannot be fetched."""
    try:
        return case_law.fetch_text(hit.source, hit.record_key) or ""
    except Exception:
        logger.exception("Could not fetch %s/%s", hit.source, hit.record_key)
        return ""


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
    full_text = _fetch(case_law, hit)
    excerpts = build_excerpts(
        candidate, full_text, query_terms(candidate.queries)
    )
    # What the decision itself says: its full text, or the excerpts read when
    # the full text is unavailable. The database summary is never evidence.
    own_text = full_text or "\n\n".join(text for _, text in excerpts)
    twin_text = ""
    if candidate.twin is not None:
        judgment = _fetch(case_law, candidate.twin)
        more = twin_excerpts(candidate, judgment, own_text)
        excerpts += more
        twin_text = judgment or "\n\n".join(text for _, text in more)
    source_text = f"{own_text}\n\n{twin_text}" if twin_text else own_text
    if not source_text.strip() and not hit.summary:
        return _unread(candidate, language, "")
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
        regime_changes=plan.regime_changes,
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

    evidence = _Evidence(own_text, candidate, twin_text)
    warnings: list[str] = []
    quote, pinpoint = evidence.quote(data["quote"])
    if data["quote"] and not quote:
        warnings.append(
            t("warn.quote_dropped", language, decision=candidate.display)
        )
    points: list[Point] = []
    for entry in data["points"]:
        point_quote, point_pinpoint = evidence.quote(entry["quote"])
        if not point_quote:
            warnings.append(
                t("warn.point_dropped", language, decision=candidate.display)
            )
            continue
        points.append(Point(entry["rule"], point_quote, point_pinpoint))
    amounts: list[Amount] = []
    for entry in data["amounts"]:
        value = round(entry["amount"], 2)
        found = value in (
            evidence.percents if entry["unit"] == "percent" else evidence.money
        )
        if not found:
            shown = format_number(entry["amount"])
            label = (
                f"{shown} %"
                if entry["unit"] == "percent"
                else f"{entry['currency']} {shown}"
            )
            warnings.append(
                t(
                    "warn.amount_dropped",
                    language,
                    amount=label,
                    decision=candidate.display,
                )
            )
            continue
        days = entry["days"]
        amounts.append(
            Amount(
                amount=entry["amount"],
                currency=entry["currency"],
                unit=entry["unit"],
                context=entry["context"],
                days=days
                if days is not None and days in evidence.days
                else None,
                basis=evidence.basis(entry["basis"]),
            )
        )
    return ReadDecision(
        candidate=candidate,
        ok=True,
        holding=data["holding"],
        relevance=data["relevance"],
        relevance_level=data["relevance_level"],
        stance=data["stance"],
        pinpoint=pinpoint,
        quote=quote,
        quote_verified=bool(quote),
        amounts=amounts,
        issues=data["issues"] or list(candidate.issues),
        source_text=source_text,
        warnings=warnings,
        points=points,
        cited=evidence.cited(data["cited"]),
        former_law=data["former_law"],
    )


def read_decisions(
    candidates: list[Candidate],
    *,
    question: str,
    plan: Plan,
    case_law: CaseLawSearchPort,
    llm: LLMPort,
    max_workers: int,
    on_step: Callable[[int, int], None],
    on_read: Callable[[ReadDecision], None] | None = None,
) -> list[ReadDecision]:
    """Read the selected decisions concurrently.

    ``on_read(read)`` then ``on_step(done, total)`` are called from the
    calling thread as each read completes. Results keep the order of
    ``candidates``. When a callback raises (the run is cancelled), reads not
    yet started never call the model and the engine does not wait for the
    ones in flight.
    """
    if not candidates:
        return []
    results: list[ReadDecision | None] = [None] * len(candidates)
    stop = threading.Event()

    def guarded(candidate: Candidate) -> ReadDecision | None:
        if stop.is_set():
            return None
        return read_one(
            candidate, question=question, plan=plan, case_law=case_law, llm=llm
        )

    pool = ThreadPoolExecutor(
        max_workers=max(1, min(max_workers, len(candidates)))
    )
    futures: dict[Future[ReadDecision | None], int] = {
        pool.submit(guarded, candidate): index
        for index, candidate in enumerate(candidates)
    }
    try:
        for done, future in enumerate(as_completed(futures), start=1):
            read = future.result()
            results[futures[future]] = read
            if read is not None and on_read is not None:
                on_read(read)
            on_step(done, len(candidates))
    except BaseException:
        stop.set()
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    pool.shutdown(wait=True)
    return [result for result in results if result is not None]
