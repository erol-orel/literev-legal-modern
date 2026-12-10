"""The statute articles a keyword query or a legal basis names.

The planner opens most queries with the article and the act they search
(« 429 CPP tort moral », « Art. 321 Abs. 2 ZPO Berufung ») and sometimes
names one further in (« Beschwerde 319 ZPO Frist »). Comparing the articles
its queries name with its legal bases tells which bases it searched for:
the memo's ``search_trace`` records it, and the plan's caps keep those
bases first.
"""

from __future__ import annotations

import re

from collections.abc import Iterable

from lr_fedlex.articles import normalize_article
from lr_fedlex.catalogue import find_act

from .model import PlannedIssue
from .references import canonical_act, parse_references

# An article number, its paragraphs, letters or items if any, then a word
# that may be an act's abbreviation (checked against the catalogue):
# « 429 CPP », « 321 al. 2 CPC », « 337c Abs. 1 OR ».
_MENTION_RE = re.compile(
    r"(?<![\w.,'])(\d{1,4}[a-z]{0,6})"
    r"(?:\s+(?i:al|abs|cpv|let|lit|lett|ch|ziff|n|par|para|§)\.?\s*\w{1,4})*"
    r"\s+([A-Z][A-Za-z]{0,9}\.?)(?![\w])"
)
# A year before an act (« dès 2011 CPP ») is not an article.
_FIRST_YEAR = 1900

Article = tuple[str, str]


def _act_key(act: str) -> str:
    """An act as compared: its catalogue abbreviation, lower case, no
    final dot (``Cst.`` and ``BV`` are ``cst``)."""
    return canonical_act(act).lower().rstrip(".")


def _article_key(article: str) -> str:
    return (normalize_article(article) or article).strip().lower()


def named_articles(texts: Iterable[str]) -> frozenset[Article]:
    """The ``(act, article)`` pairs ``texts`` name.

    Parameters
    ----------
    texts
        Keyword queries or legal-basis references.

    Returns
    -------
    frozenset[tuple[str, str]]
        Each article as ``(act, article)``: the act's catalogue
        abbreviation in lower case without a final dot (``cpc`` for « ZPO »
        or « CPC »), the article lower case (``429``, ``337c``). An article
        is named in the reference forms the statutes stage parses (« art.
        29 Cst », « 429 al. 1 CPP ») or anywhere as a number followed by an
        act of the catalogue (« Beschwerde 319 ZPO Frist »).
    """
    found: set[Article] = set()
    for text in texts:
        for reference in parse_references(text):
            found.add(
                (_act_key(reference.act), _article_key(reference.article))
            )
        for match in _MENTION_RE.finditer(text or ""):
            number, act = match.group(1), match.group(2).rstrip(".")
            digits = re.match(r"\d+", number)
            if digits and int(digits.group()) >= _FIRST_YEAR:
                continue
            if find_act(act) is not None:
                found.add((_act_key(act), _article_key(number)))
    return frozenset(found)


def issue_queries(issue: PlannedIssue) -> list[str]:
    """Every keyword query the planner wrote for ``issue``: rule, adverse
    and ECHR queries, all languages."""
    return [
        query
        for pool in (issue.queries, issue.adverse_queries, issue.echr_queries)
        for queries in pool.values()
        for query in queries
    ]


def is_queried(reference: str, queried: frozenset[Article]) -> bool:
    """Whether a legal basis names an article of ``queried``."""
    return bool(named_articles([reference]) & queried)
