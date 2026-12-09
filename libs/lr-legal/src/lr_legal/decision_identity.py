"""Which records of different sources are the same court decision.

A decision can be held by two sources: the Geneva Chambre des assurances
sociales publishes its rulings (``ATAS/1030/2014``) both in the court's
export, held by ``chambre_administrative``, and on entscheidsuche.ch,
imported as ``ge_cj_014``. Their keys differ per source, so such records are
matched by what identifies the decision:

- its *decision number*: a series of three to six capitals, the number and
  the year, the way Geneva numbers its rulings (``ATA/975/2025``,
  ``ACJC/1352/2025``, ``DCSO/868/26`` with a two-digit year);
- else its case number on its date, within one series (``A/1951/2013`` on
  ``2014-09-29`` in the ``ATAS``): a case leads to several decisions, but
  rarely to two of one court on one day. The case number follows a case
  through its instances (the TAPI's ``JTAPI`` and the Chambre
  administrative's ``ATA``, the Tribunal pénal and the ``ACPR``), so it only
  identifies a decision together with the series of the court that took it:
  the record's own decision number's, else the series its source is known
  to number in. A record with neither is matched by decision number only.

Two records with different decision numbers are never the same decision.
:func:`duplicate_groups` groups the records of a result list that are the
same decision, the richest first, so a caller keeps one record per decision.
"""

from __future__ import annotations

import re

from collections.abc import Iterable, Sequence
from dataclasses import dataclass

from .case_citations import docket_phrase

__all__ = [
    "DECISION_NUMBER_RE",
    "DecisionRecord",
    "decision_number",
    "duplicate_groups",
    "find_decision_number",
    "identity_keys",
    "number_variants",
    "same_decision",
]

DECISION_NUMBER_RE = re.compile(
    r"(?<![A-Za-z0-9/])(?P<series>[A-Z]{3,6})\s?/\s?(?P<number>\d{1,6})"
    r"\s?/\s?(?P<year>\d{4}|\d{2})(?![\d/])"
)
# The court's own number heads the decision: within the first lines of the
# Geneva rulings sampled (at most 650 characters in, after the summary
# heading of the Chambre civile's "sommaires").
_HEAD_CHARS = 1000
# A two-digit year from 50 on is 19xx (the DCSO numbers of 2006: "/06").
_CENTURY_PIVOT = 50
# A header line holding only the decision number, maybe in parentheses.
_LONE_NUMBER_RE = re.compile(
    r"\(?\s*(?P<number>[A-Z]{3,6}\s?/[\d\s/]+?)\s*\)?"
)
_NUMBER_KEY = "no"
_CASE_KEY = "case"


def _year(written: str) -> int:
    year = int(written)
    if len(written) == 2:
        year += 1900 if year >= _CENTURY_PIVOT else 2000
    return year


def _normalized(match: re.Match[str]) -> str:
    return f"{match['series']}/{int(match['number'])}/{_year(match['year'])}"


def decision_number(reference: str) -> str | None:
    """A decision number, normalised, or ``None`` if ``reference`` is not one.

    Parameters
    ----------
    reference
        A reference as a source records it (``ATA/0975/2025``,
        ``DCSO/868/26``, ``A/1951/2013``).

    Returns
    -------
    str | None
        ``SERIES/number/yyyy`` without leading zeros and with a four-digit
        year (``ATA/975/2025``, ``DCSO/868/2026``); ``None`` for anything
        else, a case number such as ``A/1951/2013`` included (its series
        has fewer than three letters).
    """
    match = DECISION_NUMBER_RE.fullmatch(" ".join((reference or "").split()))
    return _normalized(match) if match else None


def number_variants(number: str) -> tuple[str, ...]:
    """The ways a source may write a decision number.

    ``DCSO/868/2026`` and ``DCSO/868/26`` (Geneva writes some series with a
    two-digit year); ``()`` when ``number`` is not a decision number.
    """
    normalised = decision_number(number)
    if normalised is None:
        return ()
    series, count, year = normalised.split("/")
    return (normalised, f"{series}/{count}/{year[2:]}")


def _case_pattern(case: str) -> re.Pattern[str] | None:
    parts = [part for part in re.split(r"\s*/\s*", case.strip()) if part]
    if len(parts) < 2:
        return None
    body = r"\s?/\s?".join(re.escape(part) for part in parts)
    return re.compile(rf"(?<![A-Za-z0-9/]){body}(?![\d/])")


def find_decision_number(
    text: str,
    series: Iterable[str],
    *,
    cases: Iterable[str],
    year: int | None = None,
) -> str | None:
    """The court's own decision number at the head of a decision's text.

    The header gives it on the line of the case number
    (``C/4866/2025 ACJC/1352/2025``, ``A/1963/2020 ICC/IFD JTAPI/323/2021``);
    older rulings on a line of its own (``DCSO/36/09``,
    ``(CAPH/115/2007)``). A number anywhere else, such as the « Vu l'arrêt
    AARP/98/2022 » of an ordinance, is a decision the text cites.

    Parameters
    ----------
    text
        The decision's text, from its start (the header).
    series
        The series the court numbers its decisions in (``ACJC``, ``CAPH``).
        Numbers of other series in the header are the lower court's
        (``JTPI/7739/2023``) and are skipped.
    cases
        The record's own case numbers (``P/16296/2020``).
    year
        The decision's year, when known: a number of another year (give or
        take one) is a decision the header cites, not the decision's own.

    Returns
    -------
    str | None
        The first such number, in the first :data:`_HEAD_CHARS` characters,
        on a line holding one of ``cases``, else on a line holding nothing
        else, as written there with its whitespace removed
        (``DCSO/868/26``); ``None`` otherwise.
    """
    wanted = frozenset(series)
    patterns = [
        pattern for pattern in map(_case_pattern, cases) if pattern is not None
    ]

    def own(line: str) -> str | None:
        for match in DECISION_NUMBER_RE.finditer(line):
            if match["series"] not in wanted:
                continue
            if year is not None and abs(_year(match["year"]) - year) > 1:
                continue
            return f"{match['series']}/{match['number']}/{match['year']}"
        return None

    lines = text[:_HEAD_CHARS].splitlines()
    for line in lines:
        if any(pattern.search(line) for pattern in patterns):
            number = own(line)
            if number is not None:
                return number
    for line in lines:
        match = _LONE_NUMBER_RE.fullmatch(line.strip())
        if match is not None:
            number = own(match["number"])
            if number is not None:
                return number
    return None


def identity_keys(
    references: Iterable[str],
    *,
    canton: str,
    decision_date: str | None,
    series: Iterable[str] = (),
) -> frozenset[str]:
    """The keys under which a record is the same decision as another.

    Parameters
    ----------
    references
        The record's references: its decision number and case number in
        any order (``ATAS/1030/2014``, ``A/1951/2013``); values that are
        neither, such as a court label, add no key.
    canton
        The record's canton (``GE``); keys of different cantons never meet.
    decision_date
        The decision's date (ISO, a time is ignored), needed for a case
        number to count.
    series
        The series the record's court numbers its decisions in, when its
        source tells (``("ATAS",)`` for ``ge_cj_014``); used when the
        references hold no decision number.

    Returns
    -------
    frozenset[str]
        ``GE|no|ATAS/1030/2014`` per decision number, and
        ``GE|case|ATAS|a/1951/2013|2014-09-29`` per other reference that
        :func:`~lr_legal.case_citations.docket_phrase` finds distinctive,
        per series (the decision numbers', else ``series``), when the date
        is known. Without a series a case number adds no key: one case
        number is shared by the decisions of every instance.
    """
    day = (decision_date or "")[:10]
    region = (canton or "").strip().upper()
    numbers: set[str] = set()
    phrases: set[str] = set()
    for reference in references:
        number = decision_number(reference)
        if number is not None:
            numbers.add(number)
            continue
        phrase = docket_phrase(reference)
        if phrase:
            phrases.add(phrase.casefold())
    keys = {f"{region}|{_NUMBER_KEY}|{number}" for number in numbers}
    courts = {number.split("/")[0] for number in numbers} or {
        str(name).strip().upper() for name in series if str(name).strip()
    }
    if day:
        keys.update(
            f"{region}|{_CASE_KEY}|{court}|{phrase}|{day}"
            for court in courts
            for phrase in phrases
        )
    return frozenset(keys)


def _numbers(keys: frozenset[str]) -> frozenset[str]:
    return frozenset(key for key in keys if f"|{_NUMBER_KEY}|" in key)


def same_decision(first: frozenset[str], second: frozenset[str]) -> bool:
    """Whether two records with these :func:`identity_keys` are one decision.

    They share a key and do not carry two different decision numbers (a
    decision on the merits and one on costs in one case on one day).
    """
    if not first & second:
        return False
    numbers, other = _numbers(first), _numbers(second)
    return not numbers or not other or bool(numbers & other)


@dataclass(frozen=True, slots=True)
class DecisionRecord:
    """What :func:`duplicate_groups` needs to know of one record.

    Parameters
    ----------
    source
        The source (index) holding the record.
    level
        Its court level (``cantonal``); records of different levels are
        never merged.
    keys
        Its :func:`identity_keys`.
    richness
        How much the record holds (filled fields); the richest of a decision
        is kept.
    """

    source: str
    level: str
    keys: frozenset[str]
    richness: int


def duplicate_groups(records: Sequence[DecisionRecord]) -> list[list[int]]:
    """Group the records that are the same decision.

    Records are taken richest first (ties in order). Each record not yet in
    a group takes every record not yet in one that is the same decision
    (:func:`same_decision`), has its level and comes from a source the
    group does not hold yet: two records of one source are two decisions.

    Parameters
    ----------
    records
        The records, e.g. the hits of several searches, each once.

    Returns
    -------
    list[list[int]]
        Groups of two or more indexes into ``records``, the record to keep
        first, then the others in the order taken; records alone in their
        group are left out.
    """
    holders: dict[str, list[int]] = {}
    for index, record in enumerate(records):
        for key in record.keys:
            holders.setdefault(key, []).append(index)
    order = sorted(
        range(len(records)),
        key=lambda index: (-records[index].richness, index),
    )
    rank = {index: position for position, index in enumerate(order)}
    taken: set[int] = set()
    groups: list[list[int]] = []
    for first in order:
        if first in taken:
            continue
        head = records[first]
        group = [first]
        sources = {head.source}
        keys = head.keys
        candidates = sorted(
            {
                other
                for key in head.keys
                for other in holders[key]
                if other != first and other not in taken
            },
            key=rank.__getitem__,
        )
        for other in candidates:
            record = records[other]
            if (
                record.source in sources
                or record.level != head.level
                or not same_decision(keys, record.keys)
            ):
                continue
            group.append(other)
            sources.add(record.source)
            keys = keys | record.keys
        if len(group) > 1:
            taken.update(group)
            groups.append(group)
    return groups
