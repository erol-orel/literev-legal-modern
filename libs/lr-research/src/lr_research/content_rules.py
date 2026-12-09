"""Content rules of the memo that the engine enforces itself.

What the writing prompt asks and the engine can check is checked here, on
the memo dict, after the citation checks of :mod:`lr_research.verifying`:

- ``amounts.calculation``: the rate must be written in a verified quote or
  point of a cited decision, in a cited statute or in the question; the
  quantity (days, months) must come from the question, its dates or a cited
  source; the arithmetic is recomputed. Otherwise the figure is not
  determined and the short answer does not state it.
- one stance per decision: a decision is not argued for and against the
  client;
- every deadline has the event it runs from;
- ``assessment.confidence`` agrees with what was found (forum practice, any
  decision at all);
- no issue id (``I3``) in the texts a lawyer reads.

See docs/legal-research.md, "Memo v2 fields".
"""

from __future__ import annotations

import calendar
import re

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from .i18n import canton_name, t
from .markers import MARKER_RE, marker_ids
from .text import (
    apply_edits,
    durations_by_unit,
    durations_in_days,
    extract_numbers,
    find_money,
    fold,
    format_number,
    money_values,
    number_word_values,
    sentence_spans,
)

# Relative tolerance when comparing a figure with its recomputation.
TOLERANCE = 0.01


def _close(a: float, b: float, tolerance: float = TOLERANCE) -> bool:
    return abs(a - b) <= max(0.5, tolerance * max(abs(a), abs(b)))


def _number(value: float) -> int | float:
    value = round(value, 2)
    return int(value) if float(value).is_integer() else value


# Dates in the question -----------------------------------------------------

_MONTHS = {
    **dict.fromkeys(("janvier", "januar", "gennaio", "january", "jan"), 1),
    **dict.fromkeys(("fevrier", "februar", "febbraio", "february", "feb"), 2),
    **dict.fromkeys(("mars", "marz", "marzo", "march", "mar"), 3),
    **dict.fromkeys(("avril", "april", "aprile", "apr"), 4),
    **dict.fromkeys(("mai", "maggio", "may"), 5),
    **dict.fromkeys(("juin", "juni", "giugno", "june", "jun"), 6),
    **dict.fromkeys(("juillet", "juli", "luglio", "july", "jul"), 7),
    **dict.fromkeys(("aout", "august", "agosto", "aug"), 8),
    **dict.fromkeys(("septembre", "september", "settembre", "sep"), 9),
    **dict.fromkeys(("octobre", "oktober", "ottobre", "october", "oct"), 10),
    **dict.fromkeys(("novembre", "november", "nov"), 11),
    **dict.fromkeys(
        ("decembre", "dezember", "dicembre", "december", "dec"), 12
    ),
}
_DATE_RE = re.compile(
    r"\b(?P<day>[1-3]?\d)(?:\.|er|er\.)?\s*(?P<month>"
    + "|".join(sorted(_MONTHS, key=len, reverse=True))
    + r")\b"
)


def question_dates(text: str) -> list[tuple[int, int]]:
    """The ``(day, month)`` dates written in ``text`` (« 3. März »,
    « 12 février », « le 1er mai »), in order."""
    dates = []
    for match in _DATE_RE.finditer(fold(text or "")):
        day, month = int(match.group("day")), _MONTHS[match.group("month")]
        if 1 <= day <= calendar.monthrange(2023, month)[1] or (
            month == 2 and day == 29
        ):
            dates.append((day, month))
    return dates


def date_day_spans(text: str) -> set[float]:
    """Days between two dates of ``text``, in a common and a leap year
    (« 12. Februar » to « 3. März »: 19 or 20 days)."""
    dates = question_dates(text)
    spans: set[float] = set()
    for year in (2023, 2024):
        ordinals = [
            sum(calendar.monthrange(year, m)[1] for m in range(1, month)) + day
            for day, month in dates
        ]
        for i, first in enumerate(ordinals):
            for second in ordinals[i + 1 :]:
                if first != second:
                    spans.add(float(abs(first - second)))
    return spans


def month_fractions(text: str) -> set[float]:
    """The rest of the month after each date of ``text``, as a fraction of
    that month, counted from the date or from the day after (« 3. März »:
    29/31 or 28/31 of March)."""
    fractions: set[float] = set()
    for day, month in question_dates(text):
        length = calendar.monthrange(2023, month)[1]
        for rest in (length - day, length - day + 1):
            if 0 < rest <= length:
                fractions.add(round(rest / length, 4))
    return fractions


# The calculation ------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CalculationSources:
    """What a calculation may rest on.

    ``rate_texts`` gives, per source id, the texts a rate may be read in:
    the verified quotes and points of a decision, the text of a statute.
    ``question`` is the lawyer's question and ``facts`` the facts as stated.
    """

    rate_texts: dict[str, list[str]]
    question: str
    facts: str = ""


def _rate_ok(
    rate: dict[str, Any] | None,
    ids: list[str],
    sources: CalculationSources,
) -> bool:
    if not rate:
        return True
    value = float(rate["amount"])
    texts = [text for i in ids for text in sources.rate_texts.get(i, [])]
    written: set[float] = set()
    for text in texts:
        written |= money_values(text) | extract_numbers(text)
    written |= extract_numbers(sources.question)
    return any(_close(value, known, 0.0) for known in written)


def _quantities(
    unit: str, ids: list[str], sources: CalculationSources
) -> set[float]:
    """The days or months a quantity may be: those of the question and the
    facts (and, for days, the spans between their dates), those the cited
    sources write, and the sum of two of them (2 months + 28/31 of March)."""
    told = f"{sources.question}\n{sources.facts}"
    texts = [text for i in ids for text in sources.rate_texts.get(i, [])]
    found: set[float] = set(extract_numbers(sources.question))
    if unit == "month":
        for text in [told, *texts]:
            found |= durations_by_unit(text).get("month", set())
            found |= number_word_values(text)
        found |= month_fractions(told)
    else:
        found |= durations_in_days(told) | date_day_spans(told)
        for text in texts:
            found |= durations_by_unit(text).get("day", set())
    values = sorted(found)
    sums = {round(a + b, 4) for i, a in enumerate(values) for b in values[i:]}
    return found | sums


def _quantity_ok(
    value: float | None,
    unit: str,
    ids: list[str],
    sources: CalculationSources,
) -> bool:
    if value is None:
        return True
    return any(
        _close(value, known, 0.02) for known in _quantities(unit, ids, sources)
    )


def check_component(
    component: dict[str, Any],
    calculation_ids: list[str],
    sources: CalculationSources,
    language: str,
) -> str:
    """Check and recompute one line of the calculation, in place.

    Returns the reason it is not determined, or ``""``.
    """
    rate = component.get("rate")
    low_rate = component.get("low_rate")
    quantity = component.get("quantity")
    if not rate or quantity is None:
        component.update(low=None, high=None)
        return t("calculation.incomplete", language)
    ids = list(
        dict.fromkeys([*component.get("citations", []), *calculation_ids])
    )
    for given in (rate, low_rate):
        if given and not _rate_ok(given, given["citations"] or ids, sources):
            component.update(low=None, high=None)
            return t("calculation.no_rate", language)
    unit = component.get("unit", "day")
    high_quantity = component.get("quantity_high")
    if not (
        _quantity_ok(quantity, unit, ids, sources)
        and _quantity_ok(high_quantity, unit, ids, sources)
    ):
        component.update(low=None, high=None)
        return t("calculation.no_days", language)
    low_value = float(quantity) * float((low_rate or rate)["amount"])
    high_value = float(high_quantity or quantity) * float(rate["amount"])
    component["low"] = _number(min(low_value, high_value))
    component["high"] = _number(max(low_value, high_value))
    return ""


def check_calculation(
    memo: dict[str, Any],
    sources: CalculationSources,
    warn: Callable[..., None],
    language: str,
) -> set[float]:
    """Check ``amounts.calculation`` in place; return the figures it
    determines (its totals and each line's), to ground them elsewhere.

    The model's totals are replaced by the recomputed ones. When a line
    cannot be checked, the calculation is not determined: ``low`` and
    ``high`` become ``None``, ``text`` says why, and the sentences of the
    short answer stating a figure the model proposed are replaced by that
    statement.
    """
    calculation = memo.get("amounts", {}).get("calculation")
    if not calculation:
        return set()
    proposed = {
        float(value)
        for value in (calculation.get("low"), calculation.get("high"))
        if value
    }
    for component in calculation.get("components", []):
        proposed |= {
            float(value)
            for value in (component.get("low"), component.get("high"))
            if value
        }
    reason = ""
    for component in calculation.get("components", []):
        found = check_component(
            component, calculation.get("citations", []), sources, language
        )
        reason = reason or found
    components = calculation.get("components", [])
    if not components:
        reason = t("calculation.incomplete", language)
    if reason:
        calculation.update(
            determined=False, reason=reason, low=None, high=None
        )
        statement = t("calculation.undetermined", language, reason=reason)
        calculation["text"] = statement
        warn("warn.calculation_undetermined", reason=reason)
        memo["short_answer"] = _without_figures(
            memo["short_answer"], proposed, statement
        )
        return set()
    low = sum(float(c["low"]) for c in components)
    high = sum(float(c["high"]) for c in components)
    given = (calculation.get("low"), calculation.get("high"))
    if any(
        value is not None and not _close(float(value), computed)
        for value, computed in zip(given, (low, high), strict=True)
    ):
        warn(
            "warn.calculation_recomputed",
            result=_money(calculation, low, high),
        )
    calculation.update(
        determined=True, reason="", low=_number(low), high=_number(high)
    )
    first = components[0]
    if first.get("unit", "day") == "day":
        calculation.update(
            days=first["quantity"],
            rate=first["rate"],
            low_rate=first.get("low_rate"),
        )
    determined = {low, high}
    for component in components:
        determined |= {float(component["low"]), float(component["high"])}
    return {round(value, 2) for value in determined}


def _money(calculation: dict[str, Any], low: float, high: float) -> str:
    """« CHF 27'400 », or « CHF 16'260 - 27'460 » for a range."""
    currency = calculation.get("currency") or "CHF"
    if _close(low, high, 0.0):
        return f"{currency} {format_number(low)}"
    return f"{currency} {format_number(low)} \N{EN DASH} {format_number(high)}"


def _without_figures(text: str, figures: set[float], statement: str) -> str:
    """``text`` without the sentences stating one of ``figures``, and with
    ``statement`` instead (once)."""
    edits = []
    for start, end in sentence_spans(text):
        values = {
            value
            for figure in find_money(text[start:end])
            for end_values in figure.values
            for value in end_values
        }
        if any(
            _close(value, figure) for value in values for figure in figures
        ):
            edits.append((start, end, ""))
    if not edits:
        return text
    cleaned = apply_edits(text, edits).strip()
    if fold(statement) in fold(cleaned):
        return cleaned
    return f"{cleaned} {statement}".strip()


# One stance per decision -----------------------------------------------------


def _drop_citing(item: dict[str, Any], source_id: str) -> None:
    """Remove from an argument the sentences citing ``source_id``."""
    text = item["text"]
    marker = f"[{source_id}]"
    edits = [
        (start, end, "")
        for start, end in sentence_spans(text)
        if marker in text[start:end]
    ]
    item["text"] = apply_edits(text, edits).strip()
    item["citations"] = [i for i in item["citations"] if i != source_id]


def one_stance(memo: dict[str, Any], warn: Callable[..., None]) -> None:
    """A decision cited both for and against the client stays on one side:
    ``against`` when the reader found it adverse, ``for`` when favourable,
    the first side otherwise. Arguments left empty are dropped."""
    sides = memo["arguments"]

    def cited(side: str) -> list[str]:
        ids: list[str] = []
        for item in sides[side]:
            for source_id in [*marker_ids(item["text"]), *item["citations"]]:
                if source_id.startswith("S") and source_id not in ids:
                    ids.append(source_id)
        return ids

    stances = {d["id"]: d.get("stance", "") for d in memo["case_law"]}
    labels = {d["id"]: d.get("citation") or d["id"] for d in memo["case_law"]}
    against = set(cited("against"))
    for source_id in cited("for"):
        if source_id not in against:
            continue
        lose = "for" if stances.get(source_id) == "adverse" else "against"
        for item in sides[lose]:
            if (
                source_id in item["citations"]
                or f"[{source_id}]" in item["text"]
            ):
                _drop_citing(item, source_id)
        sides[lose] = [item for item in sides[lose] if item["text"]]
        warn("warn.stance_conflict", decision=labels.get(source_id, source_id))


# Deadlines, confidence, issue ids -------------------------------------------------


def complete_triggers(memo: dict[str, Any], language: str) -> None:
    """A deadline without the event it runs from says that it must be
    confirmed (next steps, and procedure steps of v2 memos)."""
    unknown = t("step.trigger_unknown", language)
    for step in [*memo.get("next_steps", []), *memo.get("procedure", [])]:
        if "trigger" in step and step.get("deadline") and not step["trigger"]:
            step["trigger"] = unknown


def settle_confidence(
    memo: dict[str, Any], forum_canton: str, language: str
) -> None:
    """``assessment.confidence`` agrees with what was found: ``low`` when no
    decision was retained; at most ``medium`` when the question names a
    forum canton and no decision of its courts was read; the reason says
    why."""
    assessment = memo.get("assessment") or {}
    confidence = assessment.get("confidence")
    if not confidence:
        return
    notes = []
    if not memo["case_law"]:
        confidence["level"] = "low"
        notes.append(t("confidence.no_decision", language))
    elif forum_canton and not any(
        d.get("level") == "cantonal" and d.get("canton") == forum_canton
        for d in memo["case_law"]
    ):
        if confidence["level"] == "high":
            confidence["level"] = "medium"
        notes.append(
            t(
                "confidence.no_forum_practice",
                language,
                canton=canton_name(forum_canton, language),
            )
        )
    for note in notes:
        if fold(note) not in fold(confidence["reason"]):
            confidence["reason"] = f"{confidence['reason']} {note}".strip()


_ISSUE_ID_RE = re.compile(r"\bI(\d{1,2})\b")
_ISSUE_LIST_RE = re.compile(
    r"\s*\(\s*I\d{1,2}(?:\s*(?:,|/|et|und|e|and)\s*I\d{1,2})*\s*\)"
)
_QUOTES = {"fr": ("« ", " »"), "it": ("«", "»"), "de": ("«", "»")}
TITLE_CHARS = 90


def scrub_issue_ids(
    texts: Iterable[tuple[Callable[[], str], Callable[[str], None]]],
    titles: dict[str, str],
    language: str,
) -> None:
    """Replace the issue ids written in the memo's texts by the issue's
    question (« I3 » becomes « Montant du tort moral »); an id in brackets
    after the words it stands for is removed."""
    opening, closing = _QUOTES.get(language, ('"', '"'))

    def title(match: re.Match[str]) -> str:
        question = titles.get(f"I{match.group(1)}")
        if not question:
            return match.group(0)
        if len(question) > TITLE_CHARS:
            question = question[:TITLE_CHARS].rsplit(" ", 1)[0] + "…"
        return f"{opening}{question.rstrip(' ?.')}{closing}"

    for get, put in texts:
        text = get()
        if not text or not _ISSUE_ID_RE.search(MARKER_RE.sub("", text)):
            continue
        text = _ISSUE_LIST_RE.sub("", text)
        put(_ISSUE_ID_RE.sub(title, text))
