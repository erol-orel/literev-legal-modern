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
from .reading import amount_kind
from .text import (
    NUMBER_PATTERN,
    Duration,
    Figure,
    apply_edits,
    durations_by_unit,
    durations_in_days,
    extract_numbers,
    find_durations,
    find_money,
    fold,
    format_number,
    money_ranges,
    money_values,
    number_values,
    range_opening,
    sentence_spans,
)
from .writing import STEP_FIELDS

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
    """What a calculation may rest on, and the sums it must leave alone.

    ``rate_texts`` gives, per source id, the texts a rate may be read in:
    the verified quotes, points and awards of a decision, the text of a
    statute. ``question`` is the lawyer's question and ``facts`` the facts
    as stated. ``known_money`` holds the other sums the sources ground (the
    sums the decisions read write or award): a figure equal to one is never
    rewritten.
    """

    rate_texts: dict[str, list[str]]
    question: str
    facts: str = ""
    known_money: frozenset[float] = frozenset()

    @property
    def told(self) -> str:
        """The question and the facts."""
        return f"{self.question}\n{self.facts}"


_EURO_RE = re.compile(r"EUR|€|euro", re.IGNORECASE)


def _currency(label: str) -> str:
    """The currency a sum of money is written in: ``EUR`` or ``CHF``."""
    return "EUR" if _EURO_RE.search(label) else "CHF"


# A salary word, on folded text (« Monatslohn », « salaire mensuel »,
# « stipendio », « wages »).
_SALARY_RE = re.compile(
    r"\w*(?:lohn|gehalt|salaire|salari[oa]|stipendi|retribuzion|einkommen"
    r"|revenu)\w*|\b(?:salary|salaries|wages?)\b"
)
_SALARY_NUMBER_RE = re.compile(
    rf"(?<![\d.,'\N{{RIGHT SINGLE QUOTATION MARK}}])(?:{NUMBER_PATTERN})"
)


def salary_values(text: str) -> set[float]:
    """The salaries ``text`` writes without a currency (« Monatslohn
    5'600 », « salaire mensuel de 6'500.- », « 6'000.- Monatsgehalt »): a
    number of 100 or more at most 25 characters after a salary word, or 15
    before it."""
    folded = fold(text or "")
    words = [match.span() for match in _SALARY_RE.finditer(folded)]
    values: set[float] = set()
    for match in _SALARY_NUMBER_RE.finditer(folded):
        start, end = match.span()
        if any(
            0 <= start - word_end <= 25 or 0 <= word_start - end <= 15
            for word_start, word_end in words
        ):
            values |= {v for v in number_values(match.group(0)) if v >= 100}
    return values


def _told_money(sources: CalculationSources, currency: str) -> set[float]:
    """The sums of the question and the facts in ``currency``, with the
    salaries they write without a currency when they name no other one."""
    figures = find_money(sources.told)
    values = {
        value
        for figure in figures
        if _currency(figure.label) == currency
        for end in figure.values
        for value in end
    }
    if all(_currency(figure.label) == currency for figure in figures):
        values |= salary_values(sources.told)
    return values


def _rate_ok(
    rate: dict[str, Any] | None,
    ids: list[str],
    sources: CalculationSources,
    currency: str,
) -> bool:
    """Whether the rate is written in a cited source (a verified quote,
    point or award, a statute's text) or in the question or the facts (a
    salary, with or without its currency), in the calculation's currency."""
    if not rate:
        return True
    if (rate.get("currency") or currency) != currency:
        return False
    written = _told_money(sources, currency)
    for source_id in ids:
        for text in sources.rate_texts.get(source_id, []):
            written |= money_values(text) | extract_numbers(text)
    value = round(float(rate["amount"]), 2)
    return value in {round(known, 2) for known in written}


# How far a quantity may be from a duration the sources give: one day (a
# span counted with or without its first day), or 0.02 month (rounding of
# 28/31 to 2.9).
QUANTITY_TOLERANCE = {"day": 1.0, "month": 0.02}

# A duration set as a bound (« ne peut excéder six mois », « bis zu sechs
# Monaten », « den Lohn für sechs Monate nicht übersteigen »), on folded
# text around the duration.
_BOUND_RE = re.compile(
    r"jusqu'?\s?a\b|\bau (?:plus|maximum)\b|\bmaximum\b|\bmaximal\w*"
    r"|\bdepass\w*|\bexced\w*|\bhochstens\b|\bbis zu\b|\bubersteig\w*"
    r"|\buberschreit\w*|\bfino a\b|\bal massimo\b|\bsuperi\w*|\bsuperar\w*"
    r"|\becced\w*|\bup to\b|\bat most\b|\bexceed\w*|\b(?:no|not) more than\b"
)


def _bound(folded: str, duration: Duration) -> bool:
    """Whether ``duration`` is written as a bound in ``folded``."""
    before = re.split(
        r"[.;:]\s", folded[max(0, duration.start - 40) : duration.start]
    )[-1]
    after = re.split(
        r"[.;:](?:\s|$)", folded[duration.end : duration.end + 60]
    )[0]
    return bool(_BOUND_RE.search(before) or _BOUND_RE.search(after))


def _in_unit(duration: Duration, unit: str) -> set[float]:
    if unit == "month":
        return set(duration.values) if duration.unit == "month" else set()
    if duration.unit == "week":
        return {round(value * 7, 2) for value in duration.values}
    return set(duration.values) if duration.unit == "day" else set()


def _source_durations(
    unit: str, ids: list[str], sources: CalculationSources
) -> tuple[set[float], set[float]]:
    """The durations in ``unit`` the sources ``ids`` write: those a statute
    sets (« Kündigungsfrist von zwei Monaten »), and those that may only
    end a range (a statute's bound, any duration a decision writes)."""
    fixed: set[float] = set()
    ends: set[float] = set()
    for source_id in ids:
        statute = source_id.startswith("L")
        for text in sources.rate_texts.get(source_id, []):
            folded = fold(text)
            for duration in find_durations(text):
                values = _in_unit(duration, unit)
                if statute and not _bound(folded, duration):
                    fixed |= values
                else:
                    ends |= values
    return fixed, ends


def _quantities(
    unit: str,
    ids: list[str],
    sources: CalculationSources,
    *,
    end: bool = False,
) -> set[float]:
    """The days or months a quantity of a line citing ``ids`` may be.

    Only durations count, never a bare number (a year, a salary, the day
    of a date). A single quantity is a duration of the question or the
    facts (for days, also a span between two of their dates; for months,
    also plus the rest of the month a date leaves: 2 months + 28/31 of
    March), or a duration a statute the line cites sets (« Kündigungsfrist
    von zwei Monaten »). The end of a range (``end``) may also be 0, a
    bound a statute the line cites sets (« darf den Lohn für sechs Monate
    nicht übersteigen ») or a duration a decision the line cites writes
    (« zwei bis drei Monatslöhne »). A decision's own duration (the 274
    days its appellant spent in detention) is never alone the client's.
    """
    told = sources.told
    fixed, ends = _source_durations(unit, ids, sources)
    if unit == "month":
        months = durations_by_unit(told).get("month", set()) | fixed
        fractions = month_fractions(told)
        singles = (
            months
            | fractions
            | {round(m + f, 4) for m in months for f in fractions}
        )
    else:
        singles = durations_in_days(told) | date_day_spans(told) | fixed
    return singles | ends | {0.0} if end else singles


def _quantity_ok(
    value: float | None,
    unit: str,
    ids: list[str],
    sources: CalculationSources,
    *,
    end: bool = False,
) -> bool:
    if value is None:
        return True
    tolerance = QUANTITY_TOLERANCE.get(unit, QUANTITY_TOLERANCE["day"])
    return any(
        abs(float(value) - known) <= tolerance
        for known in _quantities(unit, ids, sources, end=end)
    )


def check_component(
    component: dict[str, Any],
    calculation_ids: list[str],
    sources: CalculationSources,
    language: str,
    currency: str = "CHF",
) -> str:
    """Check and recompute one line of the calculation, in place.

    The rate may rest on the rate's own citations, else the line's and the
    calculation's; the quantity only on what the line itself cites.
    Returns the reason it is not determined, or ``""``.
    """
    rate = component.get("rate")
    low_rate = component.get("low_rate")
    quantity = component.get("quantity")
    if not rate or quantity is None:
        component.update(low=None, high=None)
        return t("calculation.incomplete", language)
    ids = list(component.get("citations", []))
    rate_ids = list(dict.fromkeys([*ids, *calculation_ids]))
    for given in (rate, low_rate):
        if given and not _rate_ok(
            given, given["citations"] or rate_ids, sources, currency
        ):
            component.update(low=None, high=None)
            return t("calculation.no_rate", language)
    unit = component.get("unit", "day")
    high_quantity = component.get("quantity_high")
    ranged = high_quantity is not None
    if not (
        _quantity_ok(quantity, unit, ids, sources, end=ranged)
        and _quantity_ok(high_quantity, unit, ids, sources, end=True)
    ):
        component.update(low=None, high=None)
        return t("calculation.no_days", language)
    low_value = float(quantity) * float((low_rate or rate)["amount"])
    high_value = float(high_quantity or quantity) * float(rate["amount"])
    component["low"] = _number(min(low_value, high_value))
    component["high"] = _number(max(low_value, high_value))
    return ""


Pair = tuple[float, float]


def _pair(low: object, high: object) -> Pair | None:
    """``(low, high)`` of two figures the model wrote, either may be
    missing."""
    values = [
        float(value)
        for value in (low, high)
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    ]
    if not values:
        return None
    return min(values), max(values)


def _products(component: dict[str, Any]) -> Pair | None:
    """What the line's own quantities and rates make, before any check."""
    rate = component.get("rate")
    quantity = component.get("quantity")
    if not rate or quantity is None:
        return None
    high_quantity = component.get("quantity_high")
    low = float(quantity) * float(
        (component.get("low_rate") or rate)["amount"]
    )
    high = float(high_quantity or quantity) * float(rate["amount"])
    return min(low, high), max(low, high)


@dataclass(frozen=True, slots=True)
class _Stated:
    """The figures the model wrote, before any check: its totals, each
    line's figures and products, its rates."""

    totals: Pair | None
    lines: list[Pair | None]
    products: list[Pair | None]
    rates: frozenset[float]


def _stated(calculation: dict[str, Any]) -> _Stated:
    components = calculation.get("components", [])
    return _Stated(
        totals=_pair(calculation.get("low"), calculation.get("high")),
        lines=[_pair(c.get("low"), c.get("high")) for c in components],
        products=[_products(c) for c in components],
        rates=frozenset(
            float(rate["amount"])
            for c in components
            for rate in (c.get("rate"), c.get("low_rate"))
            if rate
        ),
    )


def _equal(a: float, b: float) -> bool:
    return abs(a - b) <= 0.5


def _among(value: float, values: Iterable[float]) -> bool:
    return any(_equal(value, known) for known in values)


# Approximation words written before a figure (« environ CHF 27'000 »).
_APPROX_RE = re.compile(
    r"\b(?:environ|env\."
    r"|approximativement|quelque|plus\s+de|pr[eè]s\s+de"
    r"|rund|ungef[äa]hr|etwa|circa|ca\.|zirka|knapp|[üu]ber|mehr\s+als"
    r"|approssimativamente|oltre|quasi|about|approximately|approx\."
    r"|around|roughly|some|over|more\s+than)\s*$",
    re.IGNORECASE,
)
# The « .-- » after a sum (« Fr. 27'400.-- »).
_DASH_AFTER_RE = re.compile(r"\.[-\N{EN DASH}\N{EM DASH}]{1,2}")


def _rounds(value: float, targets: Iterable[float]) -> bool:
    """Whether ``value`` is a round figure (a multiple of 100, 500, 1'000,
    5'000…) that rounds one of ``targets`` to its last non-zero place."""
    step = 0.0
    unit = 100.0
    while unit <= value:
        for size in (unit, 5 * unit):
            if value % size == 0:
                step = size
        unit *= 10
    return step > 0 and any(
        abs(value - target) <= step / 2 for target in targets
    )


def _figure_span(text: str, figure: Figure) -> tuple[int, int, bool]:
    """Where ``figure`` stands in ``text`` (a range from its opening word,
    the approximation word before it and a « .-- » after it included), and
    whether it has an approximation word."""
    start = figure.start + text[figure.start : figure.end].find(figure.label)
    end = start + len(figure.label)
    start = min(start, range_opening(text, figure))
    dash = _DASH_AFTER_RE.match(text, end)
    if dash:
        end = dash.end()
    approx = _APPROX_RE.search(text, 0, start)
    if not approx:
        return start, end, False
    # « d'environ CHF 27'000 »: the elided word stays.
    elided = text[approx.start() - 1 : approx.start()] in (
        "'",
        "\N{RIGHT SINGLE QUOTATION MARK}",
    )
    return (start if elided else approx.start()), end, True


def _rewrite_figures(
    text: str,
    choose: Callable[[float, bool], str | None],
    currency: str = "CHF",
    keep: Callable[[Figure], bool] | None = None,
) -> tuple[str, bool]:
    """``text`` with each sum of money in ``currency`` for which ``choose(
    value, approximate)`` returns a text replaced by it, unless ``keep(
    figure)``: a range as a whole, with the approximation word before it
    and a « .-- » after it. A sum in another currency is never replaced."""
    edits: list[tuple[int, int, str]] = []
    for figure in money_ranges(text):
        if _currency(figure.label) != currency:
            continue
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
        if replacement is None or (keep is not None and keep(figure)):
            continue
        edits.append((start, end, replacement))
    if not edits:
        return text, False
    return apply_edits(text, edits), True


@dataclass(frozen=True, slots=True)
class _Text:
    """A text of the memo the calculation's figures may stand in, with the
    citations of the item it belongs to."""

    get: Callable[[], str]
    put: Callable[[str], None]
    citations: tuple[str, ...] = ()


def _entry(
    container: dict[str, Any], key: str, citations: object = ()
) -> _Text:
    def get() -> str:
        value = container.get(key)
        return value if isinstance(value, str) else ""

    def put(value: str) -> None:
        container[key] = value

    ids = tuple(citations) if isinstance(citations, (list, tuple)) else ()
    return _Text(get, put, ids)


def _listed(items: list[Any], index: int) -> _Text:
    def get() -> str:
        value = items[index]
        return value if isinstance(value, str) else ""

    def put(value: str) -> None:
        items[index] = value

    return _Text(get, put)


def _page_one_fields(memo: dict[str, Any]) -> Iterable[_Text]:
    """What page 1 states besides the short answer: the scenarios, the
    reasons of the chances and the confidence, the next action and its
    deadline, each next step's action, deadline, trigger and authority,
    the main risk (the first), and the conclusions."""
    assessment = memo.get("assessment") or {}
    for scenario in assessment.get("scenarios") or []:
        ids = scenario.get("citations") or ()
        yield _entry(scenario, "outcome", ids)
        yield _entry(scenario, "amount_range", ids)
    for key in ("chances", "confidence"):
        if isinstance(assessment.get(key), dict):
            yield _entry(assessment[key], "reason")
    action = assessment.get("next_action")
    if isinstance(action, dict):
        for key in ("action", "deadline"):
            yield _entry(action, key, action.get("citations") or ())
    for step in memo.get("next_steps") or []:
        for key in STEP_FIELDS:
            yield _entry(step, key, step.get("citations") or ())
    risks = memo.get("risks")
    if isinstance(risks, list) and risks:
        yield _listed(risks, 0)
    conclusions = memo.get("conclusions")
    if isinstance(conclusions, list):
        for index in range(len(conclusions)):
            yield _listed(conclusions, index)


# A sum the client or a party claims is never the calculation's figure.
_AMOUNT_KINDS_KEPT = ("claimed", "costs", "other")


def _amount_fields(memo: dict[str, Any]) -> Iterable[_Text]:
    """``amounts.summary`` and the value of each of ``amounts.items``,
    but an item claimed, of costs or of another kind (its label decides)."""
    amounts = memo.get("amounts") or {}
    yield _entry(amounts, "summary")
    for item in amounts.get("items") or []:
        if not isinstance(item, dict):
            continue
        label = item.get("label")
        kind = amount_kind("", label if isinstance(label, str) else "")
        if kind not in _AMOUNT_KINDS_KEPT:
            yield _entry(item, "value", item.get("citations") or ())


# A finite verb of claiming, on folded text: « la cliente réclame CHF
# 30'000 » is her claim, whatever the calculation finds. The infinitive of
# an action (« Réclamer CHF 27'400 ») is the memo's own figure.
_CLAIM_RE = re.compile(
    r"\b(?:reclam(?:e|es|ent|ait|aient|ee|ees)|demand(?:e|es|ent|ait|aient)"
    r"|conclu(?:t|ent|ait)|pretend(?:ent)?|verlangt|verlangen|fordert|fordern"
    r"|beantragt|beantragen|geltend|chied(?:e|ono|eva)|rivendic\w+"
    r"|claims?|claimed|seeks|sought|demands?|demanded)\b"
)


def _clause(text: str, start: int, end: int, figure: Figure) -> str:
    """The clause of the sentence ``text[start:end]`` that holds
    ``figure``: between the semicolons or colons around it."""
    cut = max(
        text.rfind(";", start, figure.start),
        text.rfind(":", start, figure.start),
    )
    stops = [
        found
        for found in (
            text.find(";", figure.end, end),
            text.find(":", figure.end, end),
        )
        if found >= 0
    ]
    return text[cut + 1 if cut >= 0 else start : min(stops, default=end)]


@dataclass(frozen=True, slots=True)
class _Guard:
    """What protects a figure from being rewritten or blanked.

    A figure is left as written when it equals a sum of the question, the
    facts or a source (``known``); when its sentence cites a decision the
    calculation does not rest on, or a source that writes it; when its
    clause states a claim. Leaving a figure the calculation does not
    confirm is reported (``warn.calculation_figure_kept``).
    """

    sources: CalculationSources
    calculation_ids: frozenset[str]
    known: frozenset[float]
    warn: Callable[..., None]

    def protects(
        self, text: str, citations: tuple[str, ...]
    ) -> Callable[[Figure], bool]:
        """Whether a figure of ``text`` (an item citing ``citations``) is
        protected; a protected figure is reported."""
        spans = sentence_spans(text)

        def protected(figure: Figure) -> bool:
            start, end = next(
                ((s, e) for s, e in spans if s <= figure.start < e),
                (0, len(text)),
            )
            clause = _clause(text, start, end, figure)
            # The markers of the figure's clause, else of its sentence,
            # else the item's citations.
            ids = (
                tuple(MARKER_RE.findall(clause))
                or tuple(MARKER_RE.findall(text[start:end]))
                or citations
            )
            values = [value for found in figure.values for value in found]
            kept = (
                any(_among(value, self.known) for value in values)
                or any(
                    source_id.startswith("S")
                    and source_id not in self.calculation_ids
                    for source_id in ids
                )
                or any(
                    _among(value, self._numbers(source_id))
                    for source_id in ids
                    for value in values
                )
                or bool(_CLAIM_RE.search(fold(clause)))
            )
            if kept:
                self.report(figure)
            return kept

        return protected

    def report(self, figure: Figure) -> None:
        """Report a figure left as written that the calculation does not
        confirm."""
        self.warn("warn.calculation_figure_kept", figure=figure.label)

    def _numbers(self, source_id: str) -> set[float]:
        numbers: set[float] = set()
        for text in self.sources.rate_texts.get(source_id, []):
            numbers |= money_values(text) | extract_numbers(text)
        return numbers


def _guard(
    calculation: dict[str, Any],
    sources: CalculationSources,
    warn: Callable[..., None],
) -> _Guard:
    ids = set(calculation.get("citations", []))
    for component in calculation.get("components", []):
        ids |= set(component.get("citations", []))
        for rate in (component.get("rate"), component.get("low_rate")):
            if rate:
                ids |= set(rate.get("citations", []))
    known = money_values(sources.told) | salary_values(sources.told)
    for texts in sources.rate_texts.values():
        for text in texts:
            known |= money_values(text)
    return _Guard(
        sources=sources,
        calculation_ids=frozenset(ids),
        known=frozenset(known | sources.known_money),
        warn=warn,
    )


def _scrub_undetermined(
    memo: dict[str, Any],
    targets: set[float],
    guard: _Guard,
    currency: str,
    statement: str,
    language: str,
) -> None:
    """Replace by a placeholder each figure equal to one of ``targets``
    (or, after an approximation word, rounding one) on page 1, in the
    conclusions and in ``amounts``; the short answer also says why. A
    range goes as a whole; a protected figure stays."""
    placeholder = t("calculation.placeholder", language)

    def choose(value: float, approximate: bool) -> str | None:
        if value > 0 and (
            _among(value, targets) or (approximate and _rounds(value, targets))
        ):
            return placeholder
        return None

    short = memo.get("short_answer") or ""
    short, changed = _rewrite_figures(
        short, choose, currency, guard.protects(short, ())
    )
    if changed and fold(statement) not in fold(short):
        short = f"{short.rstrip()} {statement}"
    memo["short_answer"] = short
    for field_ in (*_page_one_fields(memo), *_amount_fields(memo)):
        text = field_.get()
        new, changed = _rewrite_figures(
            text, choose, currency, guard.protects(text, field_.citations)
        )
        if changed:
            field_.put(new)


def _corrected(
    figure: Figure, corrections: dict[float, float], ranges: dict[Pair, Pair]
) -> list[tuple[int, int, str]] | None:
    """The edits writing ``figure`` as recomputed: a range whose two ends
    are a wrong pair (both ends rewritten, the words around them kept), a
    single sum equal to a wrong figure; ``None`` for anything else."""
    if len(figure.spans) == 2:
        right = next(
            (
                new
                for (low, high), new in ranges.items()
                if _among(low, figure.values[0])
                and _among(high, figure.values[1])
            ),
            None,
        )
        if right is None:
            return None
        (low_start, low_end), (high_start, high_end) = figure.spans
        if _equal(*right):
            return [(low_start, high_end, format_number(right[0]))]
        return [
            (low_start, low_end, format_number(right[0])),
            (high_start, high_end, format_number(right[1])),
        ]
    right_value = next(
        (
            new
            for wrong, new in corrections.items()
            if _among(wrong, figure.values[0])
        ),
        None,
    )
    if right_value is None:
        return None
    start, end = figure.spans[0]
    return [(start, end, format_number(right_value))]


def _correct_figures(
    text: str,
    corrections: _Corrections,
    currency: str,
    guard: _Guard,
    citations: tuple[str, ...],
) -> str:
    """``text`` with each figure the model got wrong written as recomputed
    (:func:`_corrected`). A sum in another currency, a protected figure, or
    a wrong figure written in a way not safely rewritten (a range with one
    wrong end, a figure that maps to two values) stays, and is reported."""
    keep = guard.protects(text, citations)
    edits: list[tuple[int, int, str]] = []
    for figure in money_ranges(text):
        if _currency(figure.label) != currency:
            continue
        new = (
            _corrected(figure, corrections.singles, corrections.ranges)
            if figure.spans
            else None
        )
        if new is None:
            if any(
                _among(wrong, end)
                for end in figure.values
                for wrong in corrections.wrongs
            ):
                guard.report(figure)
            continue
        if not keep(figure):
            edits += new
    return apply_edits(text, edits) if edits else text


def _rewrite_recomputed(
    memo: dict[str, Any],
    corrections: _Corrections,
    guard: _Guard,
    currency: str,
) -> None:
    """Write the recomputed figures where the model wrote its own wrong
    ones: the short answer, page 1, the conclusions, ``amounts`` and the
    calculation's text."""
    calculation = memo["amounts"]["calculation"]
    fields = [
        _entry(memo, "short_answer"),
        _entry(calculation, "text", calculation.get("citations") or ()),
        *_page_one_fields(memo),
        *_amount_fields(memo),
    ]
    for field_ in fields:
        text = field_.get()
        new = _correct_figures(
            text, corrections, currency, guard, field_.citations
        )
        if new != text:
            field_.put(new)


@dataclass(frozen=True, slots=True)
class _Corrections:
    """The model's wrong figures: ``singles`` maps each one to its single
    recomputed value, ``ranges`` each wrong (low, high) to the recomputed
    one, ``wrongs`` holds every wrong figure (also those that map to two
    values, which stay as written)."""

    singles: dict[float, float]
    ranges: dict[Pair, Pair]
    wrongs: frozenset[float]


def _corrections(
    stated: _Stated, computed: list[tuple[Pair | None, Pair]]
) -> _Corrections:
    """Compare each figure the model wrote with its recomputation; a wrong
    figure equal to a right one elsewhere, or to a rate, is no wrong."""
    rights = [value for _, pair in computed for value in pair]
    mapped: dict[float, set[float]] = {}
    ranges: dict[Pair, Pair] = {}
    for written, right in computed:
        if written is None:
            continue
        if not (_equal(written[0], right[0]) and _equal(written[1], right[1])):
            ranges[written] = right
        for wrong, new in zip(written, right):
            if not _equal(wrong, new):
                mapped.setdefault(wrong, set()).add(round(new, 2))
    wrongs = {
        wrong
        for wrong in mapped
        if wrong > 0
        and not _among(wrong, rights)
        and not _among(wrong, stated.rates)
    }
    return _Corrections(
        singles={
            wrong: next(iter(mapped[wrong]))
            for wrong in wrongs
            if len(mapped[wrong]) == 1
        },
        ranges=ranges,
        wrongs=frozenset(wrongs),
    )


def check_calculation(
    memo: dict[str, Any],
    sources: CalculationSources,
    warn: Callable[..., None],
    language: str,
) -> set[float]:
    """Check ``amounts.calculation`` in place; return the figures it
    determines (its totals and each determined line's), to ground them
    elsewhere.

    Each line is determined on its own. When every line is, the totals are
    recomputed and a figure the model got wrong is written as recomputed
    on page 1, in the conclusions, in ``amounts`` and in the calculation's
    text, only where it is exactly the model's wrong figure (a range only
    when both ends are). When a line is not, the calculation is not
    determined: ``low`` and ``high`` become ``None``, ``text`` says why, and
    each figure exactly equal to the model's total or to an undetermined
    line's figure (or rounding one after « environ ») is replaced by a
    placeholder there, the short answer saying why; a determined line's
    figure stays. A figure equal to a sum of the question, the facts or a
    source, in a sentence citing a decision the calculation does not rest
    on or a source writing it, in a claim, or in another currency, is never
    touched.
    """
    calculation = (memo.get("amounts") or {}).get("calculation")
    if not calculation:
        return set()
    currency = calculation.get("currency") or "CHF"
    stated = _stated(calculation)
    guard = _guard(calculation, sources, warn)
    components = calculation.get("components", [])
    reasons = [
        check_component(
            component,
            calculation.get("citations", []),
            sources,
            language,
            currency,
        )
        for component in components
    ]
    good = [
        (float(component["low"]), float(component["high"]))
        for component, reason in zip(components, reasons)
        if not reason
    ]
    reason = next((found for found in reasons if found), "")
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
            _undetermined(stated, reasons, good),
            guard,
            currency,
            statement,
            language,
        )
        return {round(value, 2) for pair in good for value in pair}
    low = sum(pair[0] for pair in good)
    high = sum(pair[1] for pair in good)
    corrections = _corrections(
        stated, [(stated.totals, (low, high)), *zip(stated.lines, good)]
    )
    if corrections.wrongs or corrections.ranges:
        warn(
            "warn.calculation_recomputed",
            result=_money(calculation, low, high),
        )
        _rewrite_recomputed(memo, corrections, guard, currency)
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
    for pair in good:
        determined |= set(pair)
    return {round(value, 2) for value in determined}


def _undetermined(
    stated: _Stated, reasons: list[str], good: list[Pair]
) -> set[float]:
    """The figures an undetermined calculation leaves without ground: the
    model's totals (as written and as its lines make them) and each figure
    of a line not determined, but a rate or a determined line's figure."""
    pairs = [stated.totals]
    if stated.products and all(stated.products):
        pairs.append(
            (
                sum(pair[0] for pair in stated.products if pair),
                sum(pair[1] for pair in stated.products if pair),
            )
        )
    for index, reason in enumerate(reasons):
        if reason:
            pairs += [stated.lines[index], stated.products[index]]
    rights = [value for pair in good for value in pair]
    return {
        value
        for pair in pairs
        if pair
        for value in pair
        if value > 0
        and not _among(value, rights)
        and not _among(value, stated.rates)
    }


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
