"""« Décisions qui appliquent cet article »: the decisions citing an article.

``GET /api/project/statutes/<act>/<article>/cited-by/`` (see
docs/legal-research.md). Like « Cité par » for a decision, no citation
graph is needed: the case-law indexes are searched for the article's
citations (``art. 429 CPP``, ``Art. 429 Abs. 1 lit. c StPO``, ``art. 429
cpv. 1 lett. c CPP``; ``lr_fedlex.article_citation_forms``, from the
article's own paragraphs and letters in the statute index), matched as
phrases without slop (``lr_search.article_citing_query``), most recent
first, and the highlighted fragments around them are the passages.

The search engine sees neither case nor punctuation, so each passage is
read again by the citation parser (``lr_fedlex.article_references``): a
passage whose citation is not the article of the federal act (``art. 36
Cst./NE``, a withheld abbreviation) is not shown, and a decision without
any confirmed passage is left out of its page (``unconfirmed`` counts
them). ``total`` is the number of decisions the search matched, an upper
bound of those that cite the article.

A decision taken before the article had its current meaning is not
counted (the CPP's cantonal codes before 2011, the 1874 Constitution, the
Criminal Code's general part before its 2007 revision:
``lr_fedlex.article_citations.RENUMBERED``), nor, for an act that is no
treaty, a decision of the ECtHR; a cantonal decision cites an act outside
the curated ones only when it also gives its SR number or title
(``LPers``, the Geneva staff act, is not the federal one).

A count and a page are cached for :data:`CACHE_TTL_S` (a decision page
links many articles, and the page of a much-cited article takes seconds to
search; the case law changes once a week), and a search gives up after
:data:`SEARCH_TIMEOUT_S`
seconds without retrying, so a slow cluster never holds a worker long.
A search Elasticsearch cut short (``timed_out``) counted only what its
shards reached by then: its answer says so (``timed_out``), the page
shows no number for it, and it is never cached.
"""

from __future__ import annotations

import hashlib
import re

from typing import Any

from django.core.cache import cache

from literev.libs.research.case_law import (
    CaseLawUnavailable,
    describe_error,
    outcome_of,
)
from literev.libs.research.cited_by import (
    CITING_SOURCE_FIELDS,
    MAX_PAGE,
    PAGE_SIZE,
    case_law_header,
    hit_metadata,
    hits_total,
    run_msearch,
)
from literev.libs.research.es_client import elasticsearch_client
from literev.libs.sources import SOURCES
from literev.libs.statutes import get_statute_store
from lr_contracts import StatuteArticle
from lr_fedlex import (
    CANTONAL_SUFFIXES,
    ArticleCitationForms,
    StatuteReference,
    article_citation_forms,
    article_references,
    default_catalogue,
    format_reference,
)
from lr_search import (
    MAX_CITING_WINDOW,
    article_citing_query,
    cited_by_body,
    cited_by_count_body,
    split_highlight,
)

__all__ = [
    "CACHE_TTL_S",
    "MAX_PAGE",
    "PAGE_SIZE",
    "SEARCH_TIMEOUT_S",
    "article_forms",
    "statute_cited_by",
]

# A sentence break after « art. » makes a fragment start at its dot
# (". 429 al. 1 let. a CPP pour les dépenses …").
_CUT_ARTICLE_RE = re.compile(r"^\s*\.\s*\d")
#: How long an article's count or page is cached, in seconds.
CACHE_TTL_S = 3600
#: How long one search may take, in seconds: Elasticsearch stops there
#: (``timeout``) and the client waits a little longer, without retrying.
SEARCH_TIMEOUT_S = 10


def _cache_key(act: str, article: str, lang: str, page: int | None) -> str:
    """The key of an article's count (``page`` ``None``) or of a page."""
    digest = hashlib.sha256(f"{act}|{article}|{lang}".encode()).hexdigest()
    if page is None:
        return f"statute-cited-by-count:{digest[:32]}"
    return f"statute-cited-by-page:{digest[:32]}:{page}"


def _case_law_client() -> Any:
    """The shared case-law client, without retries and with a short wait."""
    return elasticsearch_client().options(
        request_timeout=SEARCH_TIMEOUT_S + 5,
        max_retries=0,
        retry_on_timeout=False,
    )


def article_forms(statute: StatuteArticle) -> ArticleCitationForms | None:
    """How decisions cite ``statute``; ``None`` when they cannot be found
    (an act outside the catalogue, or without an abbreviation it
    resolves)."""
    act = default_catalogue().find(statute.sr)
    if act is None:
        return None
    paragraphs = [
        (paragraph.number, [label for label, _ in paragraph.letters])
        for paragraph in statute.paragraphs
    ]
    return article_citation_forms(act, statute.article, paragraphs)


def _query(forms: ArticleCitationForms) -> dict[str, Any]:
    return article_citing_query(
        forms.articles,
        forms.acts,
        paragraph_markers=forms.paragraph_markers,
        paragraphs=forms.paragraphs,
        letter_markers=forms.letter_markers,
        letters=forms.letters,
        following=forms.following,
        bare_paragraphs=forms.bare_paragraphs,
        cantonal_suffixes=CANTONAL_SUFFIXES,
        designations=forms.designations,
        designation_free_indices=[
            info.key for info in SOURCES if info.canton == "CH"
        ],
        since=forms.since,
        excluded_indices=(
            []
            if forms.treaty
            else [
                info.key for info in SOURCES if info.level == "international"
            ]
        ),
    )


def _passage(
    fragment: Any, forms: ArticleCitationForms
) -> dict[str, Any] | None:
    """A highlighted fragment, when it cites the article; its highlights
    are the citations the parser confirms."""
    if not isinstance(fragment, str):
        return None
    text, _ = split_highlight(fragment)
    references = article_references(text, forms.sr, forms.article)
    if not references and _CUT_ARTICLE_RE.match(text):
        text = "art" + text.lstrip()
        references = article_references(text, forms.sr, forms.article)
    if not references:
        return None
    return {
        "text": text,
        "highlights": [
            [reference.start, reference.end] for reference in references
        ],
    }


def _citing_decision(
    hit: dict[str, Any], forms: ArticleCitationForms
) -> dict[str, Any] | None:
    meta = hit_metadata(hit)
    if meta is None:
        return None
    fragments = (hit.get("highlight") or {}).get("document_text") or []
    passages = [
        passage
        for passage in (_passage(fragment, forms) for fragment in fragments)
        if passage is not None
    ]
    if not passages:
        return None
    return {
        **meta,
        "outcome": outcome_of(hit.get("_source") or {}),
        "passages": passages,
    }


def statute_cited_by(
    act: str,
    article: str,
    *,
    lang: str = "fr",
    page: int = 1,
    count_only: bool = False,
    client: Any | None = None,
    statute_client: Any | None = None,
) -> dict[str, Any] | None:
    """The decisions citing a statute article, most recent first.

    Parameters
    ----------
    act, article
        The article, as for the statute API: an abbreviation in any
        language or an SR number, and the article number.
    lang
        Language of the article's label (``citation``).
    page
        1-based page of :data:`PAGE_SIZE` decisions, at most
        :data:`MAX_PAGE`.
    count_only
        Only count the decisions (``results`` stays empty): one cheap
        search, for a link's count.
    client, statute_client
        Elasticsearch clients of the case law and of the statute index;
        the shared ones by default.

    Returns
    -------
    dict | None
        The "Statute cited-by object" of docs/legal-research.md, or
        ``None`` when the article is not in the statute index or is a
        Geneva article (not searched for yet).

    Raises
    ------
    lr_fedlex.StatuteIndexError, elasticsearch.ApiError, TransportError
        When the statute index is missing or failing.
    CaseLawUnavailable
        When the case-law search fails.
    """
    page = max(1, min(int(page), MAX_PAGE))
    key = _cache_key(act, article, lang, None if count_only else page)
    cached = cache.get(key)
    if isinstance(cached, dict):
        return cached
    statute = get_statute_store(statute_client).get(act, article, lang=lang)
    if statute is None or statute.canton:
        # The forms a Geneva article is cited in are not built yet.
        return None
    forms = article_forms(statute)
    offset = (page - 1) * PAGE_SIZE
    result: dict[str, Any] = {
        "sr": statute.sr,
        "act": statute.act_abbr,
        "article": statute.article,
        "lang": statute.lang,
        "citation": format_reference(
            StatuteReference(
                act=statute.act_abbr, sr=statute.sr, article=statute.article
            ),
            statute.lang,
        ),
        "phrases": list(forms.examples) if forms is not None else [],
        "since": (forms.since or None) if forms is not None else None,
        "page": page,
        "page_size": PAGE_SIZE,
        "total": 0,
        "timed_out": False,
        "unconfirmed": 0,
        "has_more": False,
        "results": [],
    }
    if forms is None:
        return result
    query = _query(forms)
    body = (
        cited_by_count_body(query)
        if count_only
        else cited_by_body(
            query,
            source_fields=CITING_SOURCE_FIELDS,
            offset=offset,
            size=PAGE_SIZE,
        )
    )
    body["timeout"] = f"{SEARCH_TIMEOUT_S}s"
    es = client if client is not None else _case_law_client()
    [item] = run_msearch(es, [case_law_header(), body])
    if item.get("error"):
        raise CaseLawUnavailable(
            "Statute cited-by search failed: " + describe_error(item["error"])
        )
    result["total"] = hits_total(item)
    # A search cut short counted only what its shards reached by then:
    # the number is no bound of anything, and is kept for no one.
    result["timed_out"] = item.get("timed_out") is True
    if not count_only:
        hits = (item.get("hits") or {}).get("hits") or []
        decisions = (_citing_decision(hit, forms) for hit in hits)
        result["results"] = [decision for decision in decisions if decision]
        result["unconfirmed"] = len(hits) - len(result["results"])
        result["has_more"] = offset + PAGE_SIZE < min(
            result["total"], MAX_CITING_WINDOW
        )
    if not result["timed_out"]:
        cache.set(key, result, CACHE_TTL_S)
    return result
