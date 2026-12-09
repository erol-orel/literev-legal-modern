"""Content rules of the memo that the engine enforces itself.

What the writing prompt asks and the engine can check is checked here, on
the memo dict, after the citation checks of :mod:`lr_research.verifying`:

- ``amounts.calculation``: the rate must be written in a verified quote,
  point or award of a cited decision, in a cited statute or, as a sum of
  money, in the question; the quantity (days, months) must be a duration
  or a span of dates of the question or the facts, or a duration a cited
  source writes; the arithmetic is recomputed and a wrong total is
  corrected where page 1 states it. Otherwise the figure is not determined
  and page 1 and the conclusions do not state it;
- one stance per decision: a decision the reader found favourable or
  adverse and argued on both sides is reported (never deleted);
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
from datetime import date
from typing import Any

from .i18n import canton_name, t
from .markers import MARKER_RE, marker_ids
from .text import (
    Figure,
    apply_edits,
    durations_by_unit,
    durations_in_days,
    extract_numbers,
    find_money,
    fold,
    format_number,
    money_values,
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
    + r")\b\.?(?:\s+(?P<year>(?:19|20)\d{2})\b)?"
)
# « 15.11.2023 », « 3.3.2024 »: a numeric date needs its year.
_NUMERIC_DATE_RE = re.compile(
    r"(?<![\d.])(?P<day>[0-3]?\d)\.(?P<month>[01]?\d)\."
    r"(?P<year>(?:19|20)\d{2})(?![\d])"
)

# A date of the question: day, month and, when written, year.
Date = tuple[int, int, int | None]


def question_dates(text: str) -> list[Date]:
    """The dates written in ``text`` (« 3. März », « 12 février 2024 »,
    « le 1er mai », « 15.11.2023 »), in order, with their year when it is
    written."""
    folded = fold(text or "")
    found: list[tuple[int, Date]] = []
    for match in _DATE_RE.finditer(folded):
        year = int(match.group("year")) if match.group("year") else None
        found.append(
            (
                match.start(),
                (int(match.group("day")), _MONTHS[match.group("month")], year),
            )
        )
    for match in _NUMERIC_DATE_RE.finditer(folded):
        found.append(
            (
                match.start(),
                (
                    int(match.group("day")),
                    int(match.group("month")),
                    int(match.group("year")),
                ),
            )
        )
    dates = []
    for _, (day, month, year) in sorted(found):
        if 1 <= month <= 12 and 1 <= day <= _month_length(month, year):
            dates.append((day, month, year))
    return dates


def _month_length(month: int, year: int | None) -> int:
    # Without a year, February may have 29 days.
    return calendar.monthrange(2024 if year is None else year, month)[1]


def _days_between(first: Date, second: Date, base: int) -> int | None:
    """Days between two dates; a missing year is the one (around the
    written year, or ``base``) that makes the span shortest, so « du 15
    novembre au 30 mars » is 136 days, not 230."""
    one_year, two_year = first[2], second[2]
    pairs: list[tuple[int, int]]
    if one_year and two_year:
        pairs = [(one_year, two_year)]
    elif one_year:
        pairs = [(one_year, one_year + shift) for shift in (-1, 0, 1)]
    elif two_year:
        pairs = [(two_year + shift, two_year) for shift in (-1, 0, 1)]
    else:
        pairs = [(base, base + shift) for shift in (-1, 0, 1)]
    spans = []
    for year_one, year_two in pairs:
        try:
            one = date(year_one, first[1], first[0])
            two = date(year_two, second[1], second[0])
        except ValueError:
            continue
        spans.append(abs((two - one).days))
    return min(spans) if spans else None


def date_day_spans(text: str) -> set[float]:
    """Days between two dates of ``text``, counted both ways (without the
    first day, and with it: detention days are counted inclusively), in a
    common and a leap year when the year is not written (« 12. Februar » to
    « 3. März »: 19 to 21 days; « du 15 novembre 2023 au 30 mars 2024 »:
    136 or 137 days)."""
    dates = question_dates(text)
    spans: set[float] = set()
    for i, first in enumerate(dates):
        for second in dates[i + 1 :]:
            for base in (2023, 2024):
                days = _days_between(first, second, base)
                if days:
                    spans |= {float(days), float(days + 1)}
    return spans


def month_fractions(text: str) -> set[float]:
    """The rest of the month after each date of ``text``, as a fraction of
    that month, counted from the date or from the day after (« 3. März »:
    29/31 or 28/31 of March)."""
    fractions: set[float] = set()
    for day, month, year in question_dates(text):
        lengths = (
            {_month_length(month, year)} if year or month != 2 else {28, 29}
        )
        for length in lengths:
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
    currency: str,
) -> bool:
    """Whether the rate is written in a cited source (a verified quote,
    point or award, a statute's text) or, as a sum of money, in the
    question (a salary), in the calculation's currency."""
    if not rate:
        return True
    if (rate.get("currency") or currency) != currency:
        return False
    value = float(rate["amount"])
    texts = [text for i in ids for text in sources.rate_texts.get(i, [])]
    written: set[float] = set(money_values(sources.question))
    for text in texts:
        written |= money_values(text) | extract_numbers(text)
    return round(value, 2) in {round(known, 2) for known in written}


# How far a quantity may be from a duration the sources give: one day (a
# span counted with or without its first day), or 0.02 month (rounding of
# 28/31 to 2.9).
QUANTITY_TOLERANCE = {"day": 1.0, "month": 0.02}


def _quantities(
    unit: str, ids: list[str], sources: CalculationSources
) -> set[float]:
    """The days or months a quantity may be.

    Only durations count, never a bare number (a year, a salary, the day of
    a date): for days, the durations of the question and the facts (months
    as 28 to 31 days each), the spans between their dates, and the days the
    cited sources write; for months, the months of the question, the facts
    and the cited sources (« Kündigungsfrist von zwei Monaten », « deux à
    trois mois de salaire »), alone or plus the rest of the month a date of
    the question leaves (2 months + 28/31 of March).
    """
    told = f"{sources.question}\n{sources.facts}"
    texts = [text for i in ids for text in sources.rate_texts.get(i, [])]
    if unit == "month":
        months: set[float] = set()
        for text in [told, *texts]:
            months |= durations_by_unit(text).get("month", set())
        fractions = month_fractions(told)
        return (
            months
            | fractions
            | {round(m + f, 4) for m in months for f in fractions}
        )
    days = durations_in_days(told) | date_day_spans(told)
    for text in texts:
        days |= durations_by_unit(text).get("day", set())
    return days


def _quantity_ok(
    value: float | None,
    unit: str,
    ids: list[str],
    sources: CalculationSources,
) -> bool:
    if value is None:
        return True
    tolerance = QUANTITY_TOLERANCE.get(unit, QUANTITY_TOLERANCE["day"])
    return any(
        abs(float(value) - known) <= tolerance
        for known in _quantities(unit, ids, sources)
    )


def check_component(
    component: dict[str, Any],
    calculation_ids: list[str],
    sources: CalculationSources,
    language: str,
    currency: str = "CHF",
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
        if given and not _rate_ok(
            given, given["citations"] or ids, sources, currency
        ):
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


def _proposed(calculation: dict[str, Any]) -> list[tuple[float, str]]:
    """The figures the model proposed, before any check: its totals, each
    line's, the products of each line's quantities and rates, and the sums
    its text states other than the rates. Each with what it stands for:
    ``low``/``high`` (the totals) or ``c<n>low``/``c<n>high`` (line n)."""
    proposed: list[tuple[float, str]] = []
    for key in ("low", "high"):
        if calculation.get(key):
            proposed.append((float(calculation[key]), key))
    rates: set[float] = set()
    for number, component in enumerate(calculation.get("components", [])):
        for key in ("low", "high"):
            if component.get(key):
                proposed.append((float(component[key]), f"c{number}{key}"))
        quantities = [
            float(q)
            for q in (
                component.get("quantity"),
                component.get("quantity_high"),
            )
            if q is not None
        ]
        for rate in (component.get("rate"), component.get("low_rate")):
            if rate:
                rates.add(float(rate["amount"]))
                proposed += [
                    (q * float(rate["amount"]), "") for q in quantities
                ]
    for figure in find_money(calculation.get("text", "")):
        for end in figure.values:
            proposed += [(value, "") for value in end if value not in rates]
    return [(value, key) for value, key in proposed if value > 0]


# Approximation words written before a figure (« environ CHF 27'000 »).
_APPROX_RE = re.compile(
    r"(?<!['\N{RIGHT SINGLE QUOTATION MARK}])\b(?:environ|env\."
    r"|approximativement|quelque|plus\s+de|pr[eè]s\s+de"
    r"|rund|ungef[äa]hr|etwa|circa|ca\.|zirka|knapp|[üu]ber|mehr\s+als"
    r"|approssimativamente|oltre|quasi|about|approximately|approx\."
    r"|around|roughly|some|over|more\s+than)\s*$",
    re.IGNORECASE,
)
# A figure the model rounded is still its figure: within 5 %, or 15 %
# after an approximation word.
_ROUNDING = 0.05
_ROUNDING_APPROX = 0.15


def _figure_span(text: str, figure: Figure) -> tuple[int, int, bool]:
    """Where ``figure`` stands in ``text``, the approximation word before
    it included, and whether it has one."""
    start = figure.start + text[figure.start : figure.end].find(figure.label)
    end = start + len(figure.label)
    approx = _APPROX_RE.search(text, 0, start)
    if approx:
        return approx.start(), end, True
    return start, end, False


def _rewrite_figures(
    text: str, choose: Callable[[float, bool], str | None]
) -> tuple[str, bool]:
    """``text`` with each sum of money for which ``choose(value,
    approximate)`` returns a text replaced by it (a range as a whole, with
    the approximation word before it)."""
    edits: list[tuple[int, int, str]] = []
    for figure in find_money(text):
        start, end, approximate = _figure_span(text, figure)
        replacement = next(
            (
                new
                for end_values in figure.values
                for value in sorted(end_values)
                if (new := choose(value, approximate)) is not None
            ),
            None,
        )
        if replacement is not None:
            edits.append((start, end, replacement))
    if not edits:
        return text, False
    return apply_edits(text, edits), True


def _page_one_fields(
    memo: dict[str, Any],
) -> Iterable[tuple[Callable[[], str], Callable[[str], None]]]:
    """Getters and setters of what page 1 states, and the conclusions."""

    def item(container: dict[str, Any], key: str) -> tuple[Any, Any]:
        def put(value: str) -> None:
            container[key] = value

        return (lambda: container.get(key) or ""), put

    assessment = memo.get("assessment") or {}
    for scenario in assessment.get("scenarios", []):
        yield item(scenario, "outcome")
        yield item(scenario, "amount_range")
    for key in ("chances", "confidence"):
        if isinstance(assessment.get(key), dict):
            yield item(assessment[key], "reason")
    if isinstance(assessment.get("next_action"), dict):
        yield item(assessment["next_action"], "action")
    for step in memo.get("next_steps", []):
        yield item(step, "action")
    conclusions = memo.get("conclusions")
    if isinstance(conclusions, list):
        for index in range(len(conclusions)):

            def get(index: int = index) -> str:
                return str(conclusions[index])

            def put(value: str, index: int = index) -> None:
                conclusions[index] = value

            yield get, put


def _near(value: float, figure: float, approximate: bool) -> bool:
    share = _ROUNDING_APPROX if approximate else _ROUNDING
    return abs(value - figure) <= max(0.5, share * figure)


def _scrub_undetermined(
    memo: dict[str, Any],
    proposed: list[tuple[float, str]],
    asked: set[float],
    statement: str,
    language: str,
) -> None:
    """Replace, on page 1 and in the conclusions, each figure the model
    proposed (or rounded) by a placeholder; the short answer also says why.
    Sums the question states (a salary) are left alone."""
    figures = [value for value, _ in proposed]
    placeholder = t("calculation.placeholder", language)

    def choose(value: float, approximate: bool) -> str | None:
        if value in asked:
            return None
        if any(_near(value, figure, approximate) for figure in figures):
            return placeholder
        return None

    short, changed = _rewrite_figures(memo.get("short_answer", ""), choose)
    if changed and fold(statement) not in fold(short):
        short = f"{short.rstrip()} {statement}"
    memo["short_answer"] = short
    for get, put in _page_one_fields(memo):
        text, changed = _rewrite_figures(get(), choose)
        if changed:
            put(text)


def _rewrite_recomputed(
    memo: dict[str, Any],
    corrections: dict[float, float],
    currency: str,
) -> None:
    """Write the recomputed figure where the model wrote its own wrong
    total: page 1, the conclusions and the calculation's text."""

    def choose(value: float, approximate: bool) -> str | None:
        for wrong, right in corrections.items():
            if _close(value, wrong):
                return f"{currency} {format_number(right)}"
        return None

    memo["short_answer"], _ = _rewrite_figures(
        memo.get("short_answer", ""), choose
    )
    calculation = memo["amounts"]["calculation"]
    calculation["text"], _ = _rewrite_figures(
        calculation.get("text", ""), choose
    )
    for get, put in _page_one_fields(memo):
        text, changed = _rewrite_figures(get(), choose)
        if changed:
            put(text)


def check_calculation(
    memo: dict[str, Any],
    sources: CalculationSources,
    warn: Callable[..., None],
    language: str,
) -> set[float]:
    """Check ``amounts.calculation`` in place; return the figures it
    determines (its totals and each line's), to ground them elsewhere.

    The model's totals are replaced by the recomputed ones, and where page
    1, the conclusions or the calculation's text state a total the model
    got wrong, the recomputed one is written instead. When a line cannot be
    checked, the calculation is not determined: ``low`` and ``high`` become
    ``None``, ``text`` says why, and every figure the model proposed (or a
    rounding of it) is replaced on page 1 and in the conclusions by a
    placeholder, the short answer saying why.
    """
    calculation = memo.get("amounts", {}).get("calculation")
    if not calculation:
        return set()
    currency = calculation.get("currency") or "CHF"
    proposed = _proposed(calculation)
    components = calculation.get("components", [])
    reason = ""
    for component in components:
        found = check_component(
            component,
            calculation.get("citations", []),
            sources,
            language,
            currency,
        )
        reason = reason or found
    if not components:
        reason = t("calculation.incomplete", language)
    if reason:
        calculation.update(
            determined=False, reason=reason, low=None, high=None
        )
        statement = t("calculation.undetermined", language, reason=reason)
        calculation["text"] = statement
        warn("warn.calculation_undetermined", reason=reason)
        _scrub_undetermined(
            memo,
            proposed,
            money_values(sources.question),
            statement,
            language,
        )
        return set()
    low = sum(float(c["low"]) for c in components)
    high = sum(float(c["high"]) for c in components)
    computed = {"low": low, "high": high}
    for number, component in enumerate(components):
        computed[f"c{number}low"] = float(component["low"])
        computed[f"c{number}high"] = float(component["high"])
    corrections = {
        value: computed[key]
        for value, key in proposed
        if key and not _close(value, computed[key])
    }
    # A wrong figure that is also a right one elsewhere stays.
    corrections = {
        wrong: right
        for wrong, right in corrections.items()
        if not any(_close(wrong, value) for value in computed.values())
    }
    if corrections:
        warn(
            "warn.calculation_recomputed",
            result=_money(calculation, low, high),
        )
        _rewrite_recomputed(memo, corrections, currency)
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


# One stance per decision -----------------------------------------------------


def one_stance(memo: dict[str, Any], warn: Callable[..., None]) -> None:
    """Warn when a decision the reader found clearly favourable or adverse
    is argued both for and against the client.

    Nothing is deleted: a decision may support one point and defeat
    another, and a sentence citing it often cites other decisions too. A
    ``mixed`` or ``neutral`` decision may stand on both sides.
    """
    sides = memo["arguments"]

    def cited(side: str) -> set[str]:
        ids: set[str] = set()
        for item in sides[side]:
            ids |= {
                source_id
                for source_id in [
                    *marker_ids(item["text"]),
                    *item["citations"],
                ]
                if source_id.startswith("S")
            }
        return ids

    stances = {d["id"]: d.get("stance", "") for d in memo["case_law"]}
    labels = {d["id"]: d.get("citation") or d["id"] for d in memo["case_law"]}
    both = cited("for") & cited("against")
    for source_id in sorted(both, key=lambda i: (len(i), i)):
        if stances.get(source_id) in {"favourable", "adverse"}:
            warn(
                "warn.stance_conflict",
                decision=labels.get(source_id, source_id),
            )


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
