"""Import scopes: which HUDOC documents the ``echr`` source holds.

Swiss courts and lawyers rely on the Court's leading case law whatever the
respondent State (Salduz v. Turkey, Ibrahim and Others v. the United Kingdom,
Paradiso and Campanelli v. Italy), not only on the cases against Switzerland.
The ``leading`` scope is the union of five HUDOC searches, run in this order
so that an interrupted import already holds the most useful documents:

1. ``switzerland``: every judgment, decision and Commission report against
   Switzerland (any formation, any importance);
2. ``grand-chamber``: every Grand Chamber judgment and decision, any State;
3. ``key-judgments``: every judgment that is a key case or of level 1, any
   State;
4. ``key-decisions``: every decision that is a key case, any State;
5. ``chamber-level-2``: every Chamber judgment of level 2, any State.

Left out, for the other States: Chamber judgments of level 3, which HUDOC
describes as of little legal interest (applications of existing case law,
friendly settlements, strike-outs); committee judgments, which by definition
apply well-established case law; and decisions that are not key cases
(mostly inadmissibility decisions). Each part is a plain HUDOC query
(:class:`lr_echr.query.HudocQuery`); a document found by several parts is
imported once. See ``docs/echr-integration.md`` for the counts and the run
time.
"""

from __future__ import annotations

import datetime

from dataclasses import dataclass

from lr_echr.query import DEFAULT_COLLECTIONS, HudocQuery

SWISS_RESPONDENT = "CHE"


@dataclass(frozen=True, slots=True)
class ScopePart:
    """One HUDOC search of an import scope.

    Attributes
    ----------
    name
        Short identifier (``grand-chamber``), shown in the import's output.
    description
        What the part covers, in plain English.
    query
        The HUDOC filters of the part.
    """

    name: str
    description: str
    query: HudocQuery


def leading_scope(
    *,
    languages: tuple[str, ...] = ("FRE", "ENG"),
    since: datetime.date | None = None,
    until: datetime.date | None = None,
    articles: tuple[str, ...] = (),
) -> tuple[ScopePart, ...]:
    """Return the parts of the ``leading`` scope, most useful first.

    Parameters
    ----------
    languages
        HUDOC language codes applied to every part.
    since, until
        Inclusive date bounds applied to every part.
    articles
        Convention articles (HUDOC notation) applied to every part.

    Returns
    -------
    tuple[ScopePart, ...]
        Every case against Switzerland, then, for every State, the Grand
        Chamber judgments and decisions, the key-case and level 1
        judgments, the key-case decisions and the Chamber judgments of
        level 2.

    Raises
    ------
    ValueError
        When a filter value is invalid (see :class:`HudocQuery`).
    """

    def part(
        name: str,
        description: str,
        *,
        collections: tuple[str, ...],
        respondents: tuple[str, ...] = (),
        importance: tuple[int, ...] = (),
    ) -> ScopePart:
        query = HudocQuery(
            respondents=respondents,
            collections=collections,
            languages=languages,
            since=since,
            until=until,
            articles=articles,
            importance=importance,
        )
        return ScopePart(name, description, query)

    return (
        part(
            "switzerland",
            "every case against Switzerland",
            respondents=(SWISS_RESPONDENT,),
            collections=DEFAULT_COLLECTIONS,
        ),
        part(
            "grand-chamber",
            "Grand Chamber judgments and decisions, every State",
            collections=("GRANDCHAMBER",),
        ),
        part(
            "key-judgments",
            "key-case and level 1 judgments, every State",
            collections=("JUDGMENTS",),
            importance=(1, 2),
        ),
        part(
            "key-decisions",
            "key-case decisions, every State",
            collections=("DECISIONS",),
            importance=(1,),
        ),
        part(
            "chamber-level-2",
            "Chamber judgments of level 2, every State",
            collections=("CHAMBER",),
            importance=(3,),
        ),
    )
