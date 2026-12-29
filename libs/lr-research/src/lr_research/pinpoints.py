"""The pinpoints the memo gives: which considérant of which text.

A pinpoint is checked number by number against the decision
(:func:`check_pinpoint`): a number that heads no considérant goes, alone; one
that heads a considérant of the full judgment only, left out of the published
ATF, says so with the judgment's docket (« ATF 139 IV 243 consid. 3.2
(6B_53/2013, non publié) »), for a reader of the ATF would not find it.

A sum has a considérant of its own: :func:`considerant_of_sums` tells when
the considérant cited holds none of the figures of its clause while others of
the decision do (« ACPR/5/2025 consid. 4.2 accorde CHF 47'160 pour 262
jours », awarded in consid. 3.3).
"""

from __future__ import annotations

import re

from collections.abc import Callable
from dataclasses import dataclass, field

from lr_legal.structure import split_decision

from .citations import PINPOINT_ITEM, PINPOINT_SEPARATOR
from .text import (
    Figure,
    find_durations,
    find_money,
    heading_before,
    heading_found,
    pinpoint_found,
    pinpoint_numbers,
)

_PREFIX_RE = re.compile(r"\D*")
_ITEM_RE = re.compile(PINPOINT_ITEM)
_SEPARATOR_RE = re.compile(PINPOINT_SEPARATOR)
_CONJUNCTIONS = {"fr": "et", "de": "und", "it": "e", "en": "and"}
_NUMBER_RE = re.compile(r"(\d+(?:\.\d+)*)([a-z]?)")


@dataclass(frozen=True, slots=True)
class CheckedPinpoint:
    """A pinpoint after its check: ``text`` as it should be written (``""``
    when nothing is left of it), the numbers ``dropped``, and whether a part
    of it is ``unpublished``."""

    text: str
    dropped: list[str] = field(default_factory=list)
    unpublished: bool = False


def split_pinpoint(pinpoint: str) -> tuple[str, list[tuple[str, str]]]:
    """The prefix of a pinpoint and its items, each with what joins it to
    the one before: ``consid. 2.2.1 et 3.1-3.2`` -> ``("consid. ", [("",
    "2.2.1"), (" et ", "3.1-3.2")])``."""
    prefix = _PREFIX_RE.match(pinpoint)
    position = prefix.end() if prefix else 0
    items: list[tuple[str, str]] = []
    joint = ""
    while item := _ITEM_RE.match(pinpoint, position):
        items.append((joint, item.group(0)))
        separator = _SEPARATOR_RE.match(pinpoint, item.end())
        if separator is None:
            break
        joint, position = separator.group(0), separator.end()
    return pinpoint[: prefix.end()] if prefix else "", items


def _joined(items: list[tuple[str, str]], last: str = "") -> str:
    """The items kept, joined as they were, the last one by ``last`` when
    given: the list lost its own last one."""
    text = items[0][1]
    for position, (joint, item) in enumerate(items[1:], start=1):
        final = last and position == len(items) - 1
        text += (last if final else joint) + item
    return text


def may_be_missing(pinpoint: str, text: str) -> bool:
    """Whether the numbers of ``pinpoint`` may head considérants the text
    leaves out or whose heading it lost (« (…) » in an ATF, a scan): the
    considérant that follows each is there."""
    for number in pinpoint_numbers(pinpoint):
        digits = number.rstrip("abcdefghijklmnopqrstuvwxyz")
        head, _, tail = digits.rpartition(".")
        following = f"{int(tail) + 1}"
        if not heading_found(
            f"{head}.{following}" if head else following, text
        ):
            return False
    return True


def check_pinpoint(
    pinpoint: str,
    text: str,
    *,
    published: str = "",
    docket: str = "",
    note: str = "",
    language: str = "fr",
    in_parenthesis: bool = False,
) -> CheckedPinpoint:
    """Check each number of ``pinpoint`` against the decision's headings.

    Parameters
    ----------
    pinpoint
        As the memo writes it: ``consid. 3.1 et 4.2.2``.
    text
        Everything read of the decision.
    published
        The ATF alone when ``text`` also holds the full judgment; ``""``
        otherwise.
    docket, note
        The full judgment's docket and « non publié » in the memo's
        language, written after a considérant the ATF leaves out.
    language
        The memo's language.
    in_parenthesis
        Whether the pinpoint already stands between parentheses.
    """
    if not pinpoint_numbers(pinpoint) or (
        pinpoint_found(pinpoint, published or text)
    ):
        return CheckedPinpoint(pinpoint)
    prefix, items = split_pinpoint(pinpoint)
    kept: list[tuple[str, str]] = []
    unpublished: list[tuple[str, str]] = []
    dropped: list[str] = []
    for joint, item in items:
        if pinpoint_found(item, published or text):
            kept.append((joint, item))
        elif published and docket and pinpoint_found(item, text):
            unpublished.append((joint, item))
        elif pinpoint_found(item, text):
            kept.append((joint, item))
        else:
            dropped.append(item)
    last = items[-1][0] if items else ""
    conjunction = f" {_CONJUNCTIONS.get(language, 'et')} "
    parts = [_joined(kept, "" if unpublished else last)] if kept else []
    if unpublished:
        source = f"{docket}, {note}"
        source = f", {source}" if in_parenthesis else f" ({source})"
        parts.append(_joined(unpublished, last) + source)
    if not parts:
        return CheckedPinpoint("", dropped)
    # The published ones first: the docket closes the list.
    return CheckedPinpoint(
        prefix + conjunction.join(parts), dropped, bool(unpublished)
    )


def _covers(cited: str, number: str) -> bool:
    """Whether considérant ``number`` is ``cited`` or a part of it; an
    undivided number also stands for its own letters, unread."""
    one, other = _NUMBER_RE.fullmatch(cited), _NUMBER_RE.fullmatch(number)
    if one is None or other is None:
        return cited == number
    parent, child = one[1].split("."), other[1].split(".")
    if child[: len(parent)] != parent:
        return False
    return not (one[2] and other[2]) or one[2] == other[2]


def _in_range(low: str, high: str, number: str) -> bool:
    """Whether ``number`` is between two considérants of one level."""
    ends = [[int(p) for p in re.findall(r"\d+", n)] for n in (low, high)]
    value = [int(p) for p in re.findall(r"\d+", number)][: len(ends[0])]
    return (
        len(ends[0]) == len(ends[1]) == len(value)
        and ends[0][:-1] == ends[1][:-1] == value[:-1]
        and ends[0][-1] <= value[-1] <= ends[1][-1]
    )


def cites_considerant(pinpoint: str, number: str) -> bool:
    """Whether ``pinpoint`` covers the considérant ``number``."""
    for _, item in split_pinpoint(pinpoint)[1]:
        numbers = pinpoint_numbers(item)
        if any(_covers(cited, number) for cited in numbers) or (
            len(numbers) == 2 and _in_range(numbers[0], numbers[1], number)
        ):
            return True
    return False


# A sum given as the value in dispute (admissibility, costs) is not what the
# court awarded.
_VALUE_IN_DISPUTE_RE = re.compile(
    r"valeur\s+litigieuse|Streitwert|valore\s+litigioso|value\s+in\s+dispute"
    r"|amount\s+in\s+dispute",
    re.IGNORECASE,
)
Finder = Callable[[str], list[Figure]]


def _written_durations(text: str) -> list[Figure]:
    return [
        Figure(text[d.start : d.end], (d.values,), d.start, d.end)
        for d in find_durations(text)
    ]


def _considerants(texts: list[str], wanted: Figure, find: Finder) -> set[str]:
    """The considérants in which the figure ``wanted`` is written, the
    operative part and the value in dispute left out."""
    values = frozenset().union(*wanted.values)
    found: set[str] = set()
    for text in texts:
        parts = split_decision(text)
        end = parts.operative[0] if parts and parts.operative else len(text)
        for figure in find(text):
            if figure.start >= end or values.isdisjoint(
                frozenset().union(*figure.values)
            ):
                continue
            before = text[max(0, figure.start - 120) : figure.start]
            after = text[figure.end : figure.end + 60]
            around = before.split("\n\n")[-1] + " " + after.split("\n\n")[0]
            if _VALUE_IN_DISPUTE_RE.search(around):
                continue
            number = heading_before(text, figure.start, paragraphs=False)
            if number:
                found.add(number)
    return found


def considerant_of_amount(amount: float, text: str) -> str:
    """The one considérant of ``text`` in which the sum ``amount`` is
    written, the operative part and the value in dispute left out; ``""``
    when none or several hold it (stated, then discussed again)."""
    wanted = Figure("", (frozenset({amount}),), 0, 0)
    found = _considerants([text], wanted, find_money)
    return found.pop() if len(found) == 1 else ""


def considerant_of_sums(clause: str, pinpoint: str, texts: list[str]) -> str:
    """Where the sums of ``clause`` are when ``pinpoint`` has no figure of it.

    Parameters
    ----------
    clause
        What the memo says of the decision right after citing it.
    pinpoint
        The considérant it cites.
    texts
        The decision's texts (the ATF, then the full judgment).

    Returns
    -------
    str
        The one considérant that has every sum, one of them there only, or
        ``""`` when the pinpoint stands: the clause has no sum, one of its
        figures (a sum, a duration) is in the considérant cited, a sum is in
        no considérant (stated in the facts only: the considérant cited may
        well be why it was confirmed), or several could be meant.
    """
    sums = find_money(clause)
    if not sums:
        return ""
    for duration in _written_durations(clause):
        found = _considerants(texts, duration, _written_durations)
        if any(cites_considerant(pinpoint, number) for number in found):
            return ""
    places: list[set[str]] = []
    for figure in sums:
        found = _considerants(texts, figure, find_money)
        if not found or any(
            cites_considerant(pinpoint, number) for number in found
        ):
            return ""
        places.append(found)
    common = set.intersection(*places)
    if len(common) == 1 and any(place == common for place in places):
        return common.pop()
    return ""
