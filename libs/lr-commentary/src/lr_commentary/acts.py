"""The federal act a commentary comments, as the statute index knows it.

Each commentary's title names its act by the abbreviation of its language
(``Art. 429 StPO``, ``Art. 429 CPP``, ``Art. 429 CPP``, ``Art. 429
CrimPC``). The German, French and Italian abbreviations are the official
ones the statute index uses; :func:`resolve_sr` looks them up in the
``lr_fedlex`` catalogue and keeps the SR number they agree on, so ``art.
429 CPP`` finds its commentary. The work's own titles decide, not the
legislative act the API files it under: the platform files a few
commentaries under another act (an ``Art. 26 DBG`` under the Federal Act
on Data Protection). English abbreviations are the platform's own
(``FDTA``, ``CrimPC``) and are not looked up.

An act the catalogue does not hold (treaties other than the ECHR and the
UN Covenant II, such as the Lugano Convention or the Cybercrime
Convention) stays unmapped: its commentaries are indexed without an SR
number and listed by the import.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from typing import Any

from lr_fedlex import find_act

#: Languages whose abbreviations are the official ones.
OFFICIAL_LANGUAGES: tuple[str, ...] = ("de", "fr", "it")


def resolve_sr(
    abbreviations: Iterable[tuple[str, str]],
    *,
    find: Callable[[str], Any] = find_act,
) -> str:
    """The SR number the official abbreviations of a commentary name.

    Parameters
    ----------
    abbreviations
        ``(language, abbreviation)`` pairs, from the titles of the
        commentary's language versions.
    find
        Catalogue lookup returning an act with an ``sr`` attribute, or
        ``None`` (``lr_fedlex.find_act``).

    Returns
    -------
    str
        The SR number most of the official abbreviations resolve to; empty
        when none resolves or two acts tie.
    """
    votes: Counter[str] = Counter()
    for language, abbreviation in abbreviations:
        if language not in OFFICIAL_LANGUAGES or not abbreviation:
            continue
        act = find(abbreviation)
        sr = str(getattr(act, "sr", "") or "") if act is not None else ""
        if sr:
            votes[sr] += 1
    ranked = votes.most_common(2)
    if not ranked:
        return ""
    if len(ranked) == 2 and ranked[0][1] == ranked[1][1]:
        return ""
    return ranked[0][0]
