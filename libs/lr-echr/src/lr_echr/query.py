"""Build HUDOC search queries.

HUDOC (https://hudoc.echr.coe.int) answers ``GET /app/query/results`` with a
JSON page of metadata rows. The request takes a query in HUDOC's own syntax
(``field="value"`` clauses joined with ``AND`` / ``OR`` / ``NOT``), the list of
columns to return (``select``), a mandatory ``sort`` (the endpoint answers 404
without it) and ``start`` / ``length`` for paging::

    {"resultcount": 1426,
     "results": [{"columns": {"itemid": "001-253455", ...}}, ...]}

The filters below were checked against the live API (2026): ``respondent``
holds ISO 3166 alpha-3 codes, ``documentcollectionid2`` the collection and
formation (``JUDGMENTS``, ``DECISIONS``, ``GRANDCHAMBER``, ``CHAMBER``,
``COMMITTEE``, ...), ``languageisocode`` the document language (``FRE``,
``ENG``), ``kpdate`` the date of the judgment or decision, and ``article="5"``
matches Article 5 and every paragraph of it (``5-1``, ``5-1-c``, ...).
``importance="1"`` filters on the importance column HUDOC returns with every
row (``1`` to ``4``), in the same ``field="value"`` form; unlike the others it
has not been checked against the live API yet, so ``import_echr
--count-only`` shows what it matches before an import relies on it.
"""

from __future__ import annotations

import datetime
import re

from dataclasses import dataclass
from typing import Sequence

HUDOC_RESULTS_URL = "https://hudoc.echr.coe.int/app/query/results"
HUDOC_TEXT_URL = "https://hudoc.echr.coe.int/app/conversion/docx/html/body"
# PDF rendition; for scanned documents it carries the OCR text layer.
HUDOC_PDF_URL = "https://hudoc.echr.coe.int/app/conversion/pdf/"

# HUDOC language codes this package maps, and the app's language codes.
# French and English are the Court's official languages; German and Italian
# documents are third-party translations or summaries.
LANGUAGE_CODES: dict[str, str] = {
    "FRE": "fr",
    "ENG": "en",
    "GER": "de",
    "ITA": "it",
}
OFFICIAL_LANGUAGES: frozenset[str] = frozenset({"fr", "en"})

# Collections and formations accepted as ``documentcollectionid2`` filters.
# ``REPORTS`` holds the former Commission's reports on the merits (Article 31
# of the Convention before 1998).
COLLECTIONS: frozenset[str] = frozenset(
    {
        "JUDGMENTS",
        "DECISIONS",
        "REPORTS",
        "GRANDCHAMBER",
        "CHAMBER",
        "COMMITTEE",
        "ADMISSIBILITY",
        "ADMISSIBILITYCOM",
        "DECCOMMISSION",
    }
)
DEFAULT_COLLECTIONS: tuple[str, ...] = ("JUDGMENTS", "DECISIONS", "REPORTS")

# HUDOC importance codes, as the ``importance`` column and filter hold them:
# 1 is a key case, 2 to 4 are the Court's levels 1 (high), 2 (medium) and 3
# (low importance: applications of existing case law, friendly settlements,
# strike-outs).
IMPORTANCE_LEVELS: dict[int, str] = {
    1: "key case",
    2: "level 1",
    3: "level 2",
    4: "level 3",
}

# Metadata columns requested for every record (see ``records.HudocRecord``).
SELECT_COLUMNS: tuple[str, ...] = (
    "itemid",
    "docname",
    "appno",
    "doctype",
    "doctypebranch",
    "documentcollectionid2",
    "kpdate",
    "judgementdate",
    "decisiondate",
    "languageisocode",
    "respondent",
    "importance",
    "conclusion",
    "article",
    "ecli",
    "separateopinion",
    "isplaceholder",
    "publishedby",
    "extractedappno",
)

# Newest first, ties broken by the unique itemid. Sorting on kpdate alone is
# not stable across pages: documents of the same day were seen twice while
# another was never returned (live check, November 2026).
DEFAULT_SORT = "kpdate Descending,itemid Ascending"

# Excludes press releases and legacy statements of facts (HECOMOLD/HFCOMOLD),
# as the HUDOC web interface does.
_BASE_CLAUSE = (
    "contentsitename:ECHR AND "
    "(NOT (doctype=PR OR doctype=HFCOMOLD OR doctype=HECOMOLD))"
)
_RESPONDENT_RE = re.compile(r"^[A-Z]{3}$")
_ARTICLE_RE = re.compile(r"^(?:P\d+-)?\d+(?:-[0-9a-z]+)*$")
_ITEMID_RE = re.compile(r"^\d{3}-\d+(?:-\d+)*$")


@dataclass(frozen=True, slots=True)
class HudocQuery:
    """Filters for a HUDOC search.

    Parameters
    ----------
    respondents
        Respondent states as ISO alpha-3 codes (``CHE`` for Switzerland).
    collections
        Collections or formations to include (any of :data:`COLLECTIONS`).
        ``JUDGMENTS`` and ``DECISIONS`` cover every formation; Commission
        decisions (before November 1998) are part of ``DECISIONS`` and its
        reports on the merits form ``REPORTS``.
    languages
        HUDOC language codes (keys of :data:`LANGUAGE_CODES`); ``GER`` and
        ``ITA`` select unofficial translations and summaries.
    since, until
        Inclusive bounds on the judgment / decision date.
    articles
        Convention articles in HUDOC notation (``5``, ``5-5``, ``P1-1``);
        a document matches when it concerns any of them.
    importance
        HUDOC importance codes (keys of :data:`IMPORTANCE_LEVELS`: ``1`` for
        a key case, ``2`` to ``4`` for levels 1 to 3); empty means any.
    """

    respondents: tuple[str, ...] = ("CHE",)
    collections: tuple[str, ...] = DEFAULT_COLLECTIONS
    languages: tuple[str, ...] = ("FRE", "ENG")
    since: datetime.date | None = None
    until: datetime.date | None = None
    articles: tuple[str, ...] = ()
    importance: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        for level in self.importance:
            if level not in IMPORTANCE_LEVELS:
                raise ValueError(
                    f"Invalid HUDOC importance {level!r}: expected 1 (key "
                    "case), 2, 3 or 4 (levels 1 to 3)."
                )
        for respondent in self.respondents:
            if not _RESPONDENT_RE.match(respondent):
                raise ValueError(
                    f"Invalid respondent state {respondent!r}: expected an "
                    "ISO 3166 alpha-3 code such as 'CHE'."
                )
        for collection in self.collections:
            if collection not in COLLECTIONS:
                raise ValueError(
                    f"Unknown HUDOC collection {collection!r}; expected one "
                    f"of {', '.join(sorted(COLLECTIONS))}."
                )
        for language in self.languages:
            if language not in LANGUAGE_CODES:
                raise ValueError(
                    f"Unsupported HUDOC language {language!r}; expected one "
                    f"of {', '.join(LANGUAGE_CODES)}."
                )
        for article in self.articles:
            if not _ARTICLE_RE.match(article):
                raise ValueError(
                    f"Invalid Convention article {article!r}: use HUDOC "
                    "notation such as '5', '5-5' or 'P1-1'."
                )
        if not self.collections:
            raise ValueError("At least one HUDOC collection is required.")
        if not self.languages:
            raise ValueError("At least one HUDOC language is required.")
        if self.since and self.until and self.since > self.until:
            raise ValueError("'since' must not be after 'until'.")


def _or_clause(field: str, values: tuple[str, ...]) -> str:
    return "(" + " OR ".join(f'({field}="{value}")' for value in values) + ")"


def _date_value(day: datetime.date) -> str:
    return f"{day.isoformat()}T00:00:00.0Z"


def build_query(query: HudocQuery) -> str:
    """Return the HUDOC query string for ``query``.

    Parameters
    ----------
    query
        The filters to apply.

    Returns
    -------
    str
        A query such as ``contentsitename:ECHR AND (...) AND
        ((respondent="CHE")) AND ((languageisocode="FRE") OR ...)``.
    """
    clauses = [_BASE_CLAUSE]
    if query.respondents:
        clauses.append(_or_clause("respondent", query.respondents))
    clauses.append(_or_clause("documentcollectionid2", query.collections))
    if query.importance:
        clauses.append(
            _or_clause(
                "importance", tuple(str(level) for level in query.importance)
            )
        )
    clauses.append(_or_clause("languageisocode", query.languages))
    if query.since or query.until:
        bounds = []
        if query.since:
            bounds.append(f'kpdate>="{_date_value(query.since)}"')
        if query.until:
            bounds.append(f'kpdate<="{_date_value(query.until)}"')
        clauses.append("(" + " AND ".join(bounds) + ")")
    if query.articles:
        clauses.append(_or_clause("article", query.articles))
    return " AND ".join(clauses)


def build_params(
    query: HudocQuery,
    *,
    start: int = 0,
    length: int = 500,
    sort: str = DEFAULT_SORT,
    select: Sequence[str] = SELECT_COLUMNS,
) -> dict[str, str]:
    """Return the request parameters for one page of results.

    Parameters
    ----------
    query
        The filters to apply.
    start
        Zero-based offset of the first row.
    length
        Number of rows in the page.
    sort
        HUDOC sort expression; the endpoint requires one.
    select
        Columns to return.

    Returns
    -------
    dict[str, str]
        Parameters for ``GET`` :data:`HUDOC_RESULTS_URL`.
    """
    return {
        "query": build_query(query),
        "select": ",".join(select),
        "sort": sort,
        "start": str(start),
        "length": str(length),
    }


def build_itemid_query(itemids: Sequence[str]) -> str:
    """Return a HUDOC query selecting documents by ``itemid``.

    Parameters
    ----------
    itemids
        HUDOC document ids (``001-253455``).

    Returns
    -------
    str
        ``contentsitename:ECHR AND ((itemid="...") OR ...)``.

    Raises
    ------
    ValueError
        When an id is not a HUDOC id.
    """
    for itemid in itemids:
        if not _ITEMID_RE.match(itemid):
            raise ValueError(f"Invalid HUDOC itemid {itemid!r}.")
    return "contentsitename:ECHR AND " + _or_clause("itemid", tuple(itemids))
