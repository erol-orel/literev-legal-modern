"""The dates a text writes, and the days between them.

One reader of dates for French, German, Italian and English: « le 1er mai »,
« 3. März 2024 », « March 3, 2024 », « 15.11.2023 », « 15.11.23 »,
« 15/11/2023 », « 2023-11-15 », and the start of a period that leaves its
month or year to its end (« du 1er au 30 avril 2024 », « vom 3.3. bis
17.3.2024 »).
"""

from __future__ import annotations

import calendar
import re

from datetime import date

from .text import fold

_MONTHS = {
    **dict.fromkeys(
        ("janvier", "januar", "gennaio", "january", "janv", "jan"), 1
    ),
    **dict.fromkeys(
        ("fevrier", "februar", "febbraio", "february", "fevr", "feb"), 2
    ),
    **dict.fromkeys(("mars", "marz", "marzo", "march", "mar"), 3),
    **dict.fromkeys(("avril", "april", "aprile", "avr", "apr"), 4),
    **dict.fromkeys(("mai", "maggio", "may"), 5),
    **dict.fromkeys(("juin", "juni", "giugno", "june", "jun"), 6),
    **dict.fromkeys(("juillet", "juli", "luglio", "july", "juil", "jul"), 7),
    **dict.fromkeys(("aout", "august", "agosto", "aug"), 8),
    **dict.fromkeys(("septembre", "september", "settembre", "sept", "sep"), 9),
    **dict.fromkeys(
        ("octobre", "oktober", "ottobre", "october", "oct", "okt"), 10
    ),
    **dict.fromkeys(("novembre", "november", "nov"), 11),
    **dict.fromkeys(
        ("decembre", "dezember", "dicembre", "december", "dec", "dez"), 12
    ),
}
#: A month's name, as a pattern over folded text.
MONTH_NAME = "|".join(sorted(_MONTHS, key=len, reverse=True))
_YEAR = r"(?:19|20)\d{2}"
#: A day and its month in words, with its year when written, as a pattern
#: over folded text (« 3 mars 2021 », « 1er mai », « 8. Juni 2017 »).
WRITTEN_DATE = (
    rf"[1-3]?\d(?:\.|er|st|nd|rd|th)?\s*(?:{MONTH_NAME})\b\.?(?:\s+{_YEAR}\b)?"
)
_DATE_RES = (
    re.compile(
        rf"\b(?P<day>[1-3]?\d)(?:\.|er\b\.?|st\b|nd\b|rd\b|th\b)?\s*"
        rf"(?P<month>{MONTH_NAME})\b\.?(?:,?\s+(?P<year>{_YEAR})\b)?"
    ),
    # « March 3, 2024 »: with its year, or the start of a period.
    re.compile(
        rf"\b(?P<month>{MONTH_NAME})\s+(?P<day>[1-3]?\d)(?:st|nd|rd|th)?"
        rf"(?:,?\s+(?P<year>{_YEAR})\b|(?=\s+(?:to|until)\s))"
    ),
    # A numeric date needs its year.
    re.compile(
        r"(?<![\d./])(?P<day>[0-3]?\d)(?P<sep>[./])(?P<month>[01]?\d)(?P=sep)"
        rf"(?P<year>{_YEAR}|\d{{2}})(?![\d./]\d|\d)"
    ),
    re.compile(
        rf"(?<![\d-])(?P<year>{_YEAR})-(?P<month>[01]\d)-(?P<day>[0-3]\d)"
        r"(?!\d)"
    ),
)
# The start of a period just before its end: a day, or a day and a month in
# figures, that takes the rest from the date after it.
_START_RE = re.compile(
    r"(?<![\d.,/'])(?P<day>[1-3]?\d)(?:er\b|st\b|nd\b|rd\b|th\b)?"
    r"(?:[./](?P<month>[01]?\d))?[./]?\s*"
    r"(?:\b(?:au|bis(?:\s+(?:zum|am))?|al|to(?:\s+the)?|until(?:\s+the)?"
    r"|et\s+le|und(?:\s+dem)?|e\s+il|and(?:\s+the)?)\s+"
    r"|all['\N{RIGHT SINGLE QUOTATION MARK}]|[-\N{EN DASH}]\s*)$"
)

# A date: day, month and, when written, year.
Date = tuple[int, int, int | None]


def question_dates(text: str) -> list[Date]:
    """The dates written in ``text`` (see the module's documentation), in
    order, with their year when it is written; the start of a period takes
    from its end the month and the year it leaves out."""
    folded = fold(text or "")
    found: dict[int, tuple[int, Date]] = {}
    for pattern in _DATE_RES:
        for match in pattern.finditer(folded):
            if any(
                start < match.end() and match.start() < end
                for start, (end, _) in found.items()
            ):
                continue
            month, year = match["month"], match["year"]
            value = (
                int(match["day"]),
                _MONTHS[month] if month in _MONTHS else int(month),
                _full_year(year) if year else None,
            )
            if _exists(value):
                found[match.start()] = (match.end(), value)
    for start, (_, (day, month_number, year_number)) in list(found.items()):
        opening = _START_RE.search(folded, max(0, start - 40), start)
        if opening is None or any(
            begin < opening.end() and opening.start() < end
            for begin, (end, _) in found.items()
        ):
            continue
        own_month = int(opening["month"] or month_number)
        value = (int(opening["day"]), own_month, year_number)
        if own_month > month_number and year_number is not None:
            value = (value[0], own_month, year_number - 1)
        if _exists(value) and (own_month != month_number or value[0] < day):
            found[opening.start()] = (opening.end(), value)
    return [value for _, (_, value) in sorted(found.items())]


def _full_year(written: str) -> int:
    year = int(written)
    if year >= 100:
        return year
    return year + (1900 if year >= 50 else 2000)


def _exists(value: Date) -> bool:
    day, month, year = value
    return 1 <= month <= 12 and 1 <= day <= _month_length(month, year)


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
