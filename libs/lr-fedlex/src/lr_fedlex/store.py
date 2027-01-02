"""``StatutePort`` over the statute indexes.

:class:`ElasticsearchStatuteStore` reads the federal index
(``fedlex_articles``), :class:`GenevaStatuteStore` the Geneva one
(``rsge_articles``, :mod:`lr_fedlex.geneva`), :class:`CantonalStatuteStore`
the other cantons' (``cantonal_articles``, :mod:`lr_fedlex.cantonal`), and
:class:`CombinedStatuteStore` all three: a Geneva designation (rsGE number,
or an abbreviation with a Geneva marker) is read from the Geneva index, one
of another canton (``BE 161.1``, ``GSOG/BE``) from the cantonal index,
everything else from the federal one.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import logging
import re

from typing import Any, Mapping, Sequence

from lr_contracts import StatuteArticle

from .articles import normalize_article
from .cantonal import (
    CANTONAL_INDEX_NAME,
    CANTONAL_SOURCES,
    cantonal_designation,
    cantonal_sr,
    split_cantonal_sr,
)
from .catalogue import (
    CURATED_KINDS,
    LANGUAGES,
    _written_key,
    default_catalogue,
)
from .geneva import (
    CANTON,
    RSGE_INDEX_NAME,
    GenevaCatalogue,
    geneva_catalogue,
    is_geneva_designation,
    normalize_rsge_number,
    split_canton,
)
from .index import INDEX_NAME, article_doc_id, statute_from_source

__all__ = [
    "ACT_KIND_WEIGHTS",
    "CantonalStatuteStore",
    "CombinedStatuteStore",
    "ElasticsearchStatuteStore",
    "GenevaStatuteStore",
    "StatuteIndexError",
    "language_preference",
    "search_body",
]

logger = logging.getLogger(__name__)

_SR_RE = re.compile(r"(?:(?:RS|SR)\s*)?(\d+(?:\.\d+)*)", re.IGNORECASE)

#: Factor applied to an article's search score by the kind of its act
#: (:data:`lr_fedlex.ACT_KINDS`): the Constitution, the codes and the other
#: curated acts first, then federal acts, Federal Council and Federal
#: Assembly ordinances, and the ordinances of departments and offices
#: (and regulations, decrees, ...). A much better match still wins: an
#: ordinance article whose note names the question outranks a code
#: article that merely mentions its words.
ACT_KIND_WEIGHTS: dict[str, float] = {
    "core": 1.0,
    "treaty": 0.75,
    "act": 0.9,
    "ordinance": 0.75,
    "departmental": 0.6,
    "other": 0.6,
}
#: Best BM25 hits re-ranked by :data:`ACT_KIND_WEIGHTS` (at least ``size``).
RESCORE_WINDOW = 100
#: Days after the end of an act's last version before the search leaves it
#: out: Fedlex can publish the next version late, but an ordinance limited in
#: time (COVID-19, 2022) stays on its list of acts in force.
LAPSED_AFTER_DAYS = 60
#: Hits read when looking up an abbreviation the catalogue does not know.
_ABBREVIATION_HITS = 12


class StatuteIndexError(RuntimeError):
    """The statute index is missing or answered with an error.

    Raised instead of returning "not found", so a broken or absent index is
    never mistaken for an article that does not exist.
    """


def language_preference(lang: str) -> tuple[str, ...]:
    """``lang`` first, then the other indexed languages (fr, de, it)."""
    requested = (lang or "").strip().lower()
    others = tuple(code for code in LANGUAGES if code != requested)
    return (requested, *others) if requested in LANGUAGES else LANGUAGES


def _status(exc: Exception) -> int | None:
    """HTTP status of an Elasticsearch client error, if any."""
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status
    meta = getattr(exc, "meta", None)
    status = getattr(meta, "status", None)
    return status if isinstance(status, int) else None


def _body(response: Any) -> Mapping[str, Any]:
    body = getattr(response, "body", response)
    return body if isinstance(body, Mapping) else {}


def search_body(query: str, lang: str, size: int) -> dict[str, Any]:
    """BM25 query over one language of the index.

    ``combined_fields`` scores the query terms across the marginal notes
    (``heading_full``, boosted), the section titles and the article text as
    one field, so an article whose note says "Indemnités et réparation du
    tort moral" and whose text says "privation de liberté" matches
    "indemnité détention tort moral" (the search analyzers add the legal
    synonyms). Act titles and an exact phrase in the text add to the score.

    The best :data:`RESCORE_WINDOW` hits are then re-ranked: each score is
    multiplied by the weight of the act's kind (:data:`ACT_KIND_WEIGHTS`);
    a document without ``act_kind`` keeps its score. Acts whose version
    ended more than :data:`LAPSED_AFTER_DAYS` ago are left out (``get``
    still finds them by name).
    """
    lapsed = dt.date.today() - dt.timedelta(days=LAPSED_AFTER_DAYS)
    functions: list[dict[str, Any]] = [
        {"filter": {"term": {"act_kind": kind}}, "weight": weight}
        for kind, weight in ACT_KIND_WEIGHTS.items()
        if weight != 1.0
    ]
    # Core acts and documents without a kind.
    functions.append({"weight": 1.0})
    return {
        "size": size,
        "query": {
            "bool": {
                "filter": [{"term": {"lang": lang}}],
                # An open-ended version has an empty ``valid_until``.
                "must_not": [
                    {
                        "range": {
                            "valid_until": {
                                "gt": "0",
                                "lt": lapsed.isoformat(),
                            }
                        }
                    }
                ],
                "must": [
                    {
                        "combined_fields": {
                            "query": query,
                            "fields": [
                                f"heading_full.{lang}^2",
                                f"section_path.{lang}",
                                f"text.{lang}",
                            ],
                        }
                    }
                ],
                "should": [
                    {
                        "match": {
                            f"act_title.{lang}": {"query": query, "boost": 0.5}
                        }
                    },
                    {
                        "match_phrase": {
                            f"text.{lang}": {"query": query, "slop": 3}
                        }
                    },
                ],
            }
        },
        "rescore": {
            "window_size": max(size, RESCORE_WINDOW),
            "query": {
                "rescore_query": {
                    "function_score": {
                        "query": {"match_all": {}},
                        "functions": functions,
                        "score_mode": "first",
                        "boost_mode": "replace",
                    }
                },
                "query_weight": 1.0,
                "rescore_query_weight": 1.0,
                "score_mode": "multiply",
            },
        },
    }


class ElasticsearchStatuteStore:
    """Statute lookup and BM25 search over ``fedlex_articles``.

    Parameters
    ----------
    client
        An ``elasticsearch.Elasticsearch`` client (or anything with the same
        ``mget`` and ``search`` methods).
    index
        Index (or alias) name.

    Raises :class:`StatuteIndexError` when the index does not exist or
    answers with errors; "not found" (``None`` / ``[]``) always means that
    the index is healthy and has no such article.
    """

    def __init__(self, client: Any, index: str = INDEX_NAME) -> None:
        self.client = client
        self.index = index

    def get(
        self, act: str, article: str, *, lang: str
    ) -> StatuteArticle | None:
        """Article ``article`` of ``act`` in ``lang``.

        ``act`` is any abbreviation in any language (``CPP``, ``StPO``,
        ``cst``) or an SR number (``312.0``). When the article does not exist
        in ``lang`` the other languages are tried, French first. An
        abbreviation the catalogue refuses to resolve (two acts use it, or it
        is withheld, such as ``LPA``) finds nothing: the SR number names
        such an act. Like the catalogue, the abbreviation of an act other
        than the curated ones matches only as written: ``LPAC`` (a Geneva
        act) does not find the Water Protection Act, whose Italian
        abbreviation is ``LPAc``.
        """
        designation = normalize_article(article)
        if not designation or not act or not str(act).strip():
            return None
        if default_catalogue().ambiguous(str(act)):
            return None
        preference = language_preference(lang)
        sr = self._resolve_sr(str(act))
        if sr is None:
            return self._get_by_abbreviation(str(act), designation, preference)
        return self._first(
            [article_doc_id(sr, code, designation) for code in preference]
        )

    def _first(self, ids: Sequence[str]) -> StatuteArticle | None:
        """The first of the documents ``ids`` the index holds."""
        try:
            response = self.client.mget(index=self.index, ids=ids)
        except Exception as exc:
            if _status(exc) == 404:
                raise StatuteIndexError(
                    f"statute index '{self.index}' does not exist"
                ) from exc
            raise
        found: dict[str, Mapping[str, Any]] = {}
        for doc in _body(response).get("docs", []):
            if not isinstance(doc, Mapping):
                continue
            error = doc.get("error")
            if error:
                # A missing index answers mget with 200 and per-doc errors.
                reason = (
                    error.get("type") if isinstance(error, Mapping) else error
                )
                raise StatuteIndexError(
                    f"statute index '{self.index}' failed: {reason}"
                )
            source = doc.get("_source")
            if doc.get("found") and isinstance(source, Mapping):
                found[str(doc.get("_id"))] = source
        for doc_id in ids:
            if doc_id in found:
                return statute_from_source(found[doc_id])
        return None

    def search(
        self, query: str, *, lang: str, size: int = 10, canton: str = ""
    ) -> list[StatuteArticle]:
        """BM25 search over notes, section titles and text in ``lang``.

        Matching uses the ``lang`` analyzers (stemming, elision, stop words,
        legal synonyms). Returns the best ``size`` articles, best first.
        ``canton`` is ignored: this index holds federal law only
        (:class:`CombinedStatuteStore` adds a canton's).
        """
        text = (query or "").strip()
        if not text or size <= 0:
            return []
        language = (lang or "").strip().lower()
        if language not in LANGUAGES:
            language = LANGUAGES[0]
        return self._search(search_body(text, language, size))

    def _search(self, body: dict[str, Any]) -> list[StatuteArticle]:
        return [statute_from_source(source) for source in self._sources(body)]

    def _sources(self, body: dict[str, Any]) -> list[Mapping[str, Any]]:
        try:
            response = self.client.search(index=self.index, **body)
        except Exception as exc:
            if _status(exc) == 404:
                raise StatuteIndexError(
                    f"statute index '{self.index}' does not exist"
                ) from exc
            raise
        payload = _body(response)
        shards = payload.get("_shards")
        if isinstance(shards, Mapping) and shards.get("failed"):
            raise StatuteIndexError(
                f"statute index '{self.index}': {shards.get('failed')} "
                "shard(s) failed"
            )
        hits = payload.get("hits", {}).get("hits", [])
        return [
            hit["_source"]
            for hit in hits
            if isinstance(hit, Mapping)
            and isinstance(hit.get("_source"), Mapping)
        ]

    @staticmethod
    def _resolve_sr(act: str) -> str | None:
        known = default_catalogue().find(act)
        if known is not None:
            return known.sr
        match = _SR_RE.fullmatch(act.strip())
        return match.group(1) if match else None

    def _get_by_abbreviation(
        self, act: str, designation: str, preference: Sequence[str]
    ) -> StatuteArticle | None:
        """Lookup by an abbreviation that is not in the catalogue.

        The index matches abbreviations in any case; an article of an act
        other than the curated ones is kept only when the act has the
        abbreviation as written (case kept, dots and spaces ignored).
        Nothing is returned when indexed articles of several acts carry the
        abbreviation: picking one would be a guess.
        """
        body = {
            "size": _ABBREVIATION_HITS,
            "query": {
                "bool": {
                    "filter": [
                        {"term": {"act_abbrs": act.strip()}},
                        {"term": {"article": designation}},
                    ]
                }
            },
        }
        written = _written_key(act.strip())
        results = [
            statute_from_source(source)
            for source in self._sources(body)
            if source.get("act_kind") in CURATED_KINDS
            or any(
                _written_key(str(abbreviation)) == written
                for abbreviation in source.get("act_abbrs") or ()
            )
        ]
        if len({result.sr for result in results}) > 1:
            return None
        for code in preference:
            for result in results:
                if result.lang == code:
                    return result
        return results[0] if results else None


class GenevaStatuteStore(ElasticsearchStatuteStore):
    """Statute lookup and BM25 search over the Geneva index ``rsge_articles``.

    ``get`` takes an rsGE number (``E 5 10``) or an abbreviation, with or
    without the canton (``LPA``, ``LPA/GE``, ``Cst./GE``): this index holds
    Geneva law only. Geneva law is French: ``lang`` is ignored. The
    articles returned carry ``canton`` ``GE``.
    """

    def __init__(
        self,
        client: Any,
        index: str = RSGE_INDEX_NAME,
        catalogue: GenevaCatalogue | None = None,
    ) -> None:
        super().__init__(client, index)
        self.catalogue = catalogue or geneva_catalogue()

    def get(
        self, act: str, article: str, *, lang: str = "fr"
    ) -> StatuteArticle | None:
        """Article ``article`` of the Geneva act ``act``."""
        designation = normalize_article(article)
        if not designation or not act or not str(act).strip():
            return None
        number = normalize_rsge_number(str(act))
        base, canton = split_canton(str(act))
        if canton not in (None, CANTON):
            return None
        if number is None:
            known = self.catalogue.find(base, marked=canton == CANTON)
            number = known.number if known else None
        if number is not None:
            found = self._first([article_doc_id(number, "fr", designation)])
        else:
            found = self._by_abbreviation(base, designation)
        return _cantonal(found)

    def search(
        self, query: str, *, lang: str = "fr", size: int = 10, canton: str = ""
    ) -> list[StatuteArticle]:
        """BM25 search over the Geneva articles (French)."""
        text = (query or "").strip()
        if not text or size <= 0:
            return []
        return [
            article
            for article in (
                _cantonal(found)
                for found in self._search(search_body(text, "fr", size))
            )
            if article is not None
        ]

    def _by_abbreviation(
        self, abbreviation: str, designation: str
    ) -> StatuteArticle | None:
        """An act the catalogue does not list, by the abbreviation its
        documents carry; nothing when several acts carry it."""
        body = {
            "size": _ABBREVIATION_HITS,
            "query": {
                "bool": {
                    "filter": [
                        {"term": {"act_abbrs": abbreviation.strip()}},
                        {"term": {"article": designation}},
                    ]
                }
            },
        }
        results = [
            statute_from_source(source) for source in self._sources(body)
        ]
        if len({result.sr for result in results}) != 1:
            return None
        return results[0]


def _cantonal(article: StatuteArticle | None) -> StatuteArticle | None:
    if article is None:
        return None
    return dataclasses.replace(article, canton=CANTON)


class CantonalStatuteStore(ElasticsearchStatuteStore):
    """Statute lookup and BM25 search over the cantonal index
    ``cantonal_articles``: the acts of the cantons other than Geneva
    (:data:`lr_fedlex.CANTONAL_SOURCES`).

    ``get`` takes an act with its canton: its systematic number
    (``BE 161.1``, ``161.1/BE``) or its abbreviation in any of its languages
    (``GSOG/BE``, ``LOJM BE``). ``search`` searches one canton's law. An
    act is read in ``lang`` when the canton publishes it in ``lang``, else
    in its other languages. The articles returned carry their ``canton``.
    """

    def __init__(self, client: Any, index: str = CANTONAL_INDEX_NAME) -> None:
        super().__init__(client, index)

    @staticmethod
    def handles(canton: str) -> bool:
        """Whether the index may hold the law of ``canton``."""
        return (canton or "").strip().upper() in CANTONAL_SOURCES

    def get(
        self, act: str, article: str, *, lang: str
    ) -> StatuteArticle | None:
        """Article ``article`` of the cantonal act ``act``."""
        designation = normalize_article(str(article or "").replace("§", " "))
        located = cantonal_designation(str(act or ""))
        if not designation or located is None:
            return None
        canton, number, abbreviation = located
        preference = language_preference(lang)
        if number:
            sr = cantonal_sr(canton, number)
            found = self._first(
                [article_doc_id(sr, code, designation) for code in preference]
            )
        else:
            found = self._by_abbreviation(
                canton, abbreviation, designation, preference
            )
        return _with_canton(found)

    def _by_abbreviation(
        self,
        canton: str,
        abbreviation: str,
        designation: str,
        preference: Sequence[str],
    ) -> StatuteArticle | None:
        """The article of the canton's act bearing ``abbreviation``;
        nothing when several of its acts bear it."""
        body = {
            "size": _ABBREVIATION_HITS,
            "query": {
                "bool": {
                    "filter": [
                        {"prefix": {"sr": f"{canton} "}},
                        {"term": {"act_abbrs": abbreviation.strip()}},
                        {"term": {"article": designation}},
                    ]
                }
            },
        }
        results = [
            statute_from_source(source) for source in self._sources(body)
        ]
        if len({result.sr for result in results}) != 1:
            return None
        for code in preference:
            for result in results:
                if result.lang == code:
                    return result
        return results[0]

    def search(
        self, query: str, *, lang: str, size: int = 10, canton: str = ""
    ) -> list[StatuteArticle]:
        """BM25 search over the articles of ``canton``, in ``lang`` when the
        canton's acts are published in it, else in its other languages
        (the first that has a match)."""
        text = (query or "").strip()
        code = (canton or "").strip().upper()
        if not text or size <= 0 or not self.handles(code):
            return []
        for language in language_preference(lang):
            body = search_body(text, language, size)
            body["query"]["bool"]["filter"].append(
                {"prefix": {"sr": f"{code} "}}
            )
            found = [
                article
                for article in map(_with_canton, self._search(body))
                if article is not None
            ]
            if found:
                return found
        return []


def _with_canton(article: StatuteArticle | None) -> StatuteArticle | None:
    """``article`` with the canton its ``sr`` (``BE 161.1``) names."""
    if article is None:
        return None
    located = split_cantonal_sr(article.sr)
    return dataclasses.replace(article, canton=located[0] if located else "")


class CombinedStatuteStore:
    """``StatutePort`` over federal law and, when given, cantonal law.

    ``get`` reads a Geneva designation (:func:`lr_fedlex.is_geneva_designation`:
    an rsGE number, or an abbreviation followed by a Geneva marker) from the
    Geneva store, one of another canton (:func:`lr_fedlex.cantonal_designation`)
    from the cantonal store and anything else from the federal one, so a bare
    abbreviation is always federal here. ``search`` searches federal law
    and, with a ``canton`` whose law is indexed, adds its best articles after
    the federal ones (at most half of ``size``, at least one), so a forum's
    law never displaces a federal result; a cantonal index that fails then
    adds nothing (the failure is logged).
    """

    def __init__(
        self,
        federal: ElasticsearchStatuteStore,
        geneva: GenevaStatuteStore | None = None,
        cantonal: CantonalStatuteStore | None = None,
    ) -> None:
        self.federal = federal
        self.geneva = geneva
        self.cantonal = cantonal

    def get(
        self, act: str, article: str, *, lang: str
    ) -> StatuteArticle | None:
        """Article ``article`` of ``act``, federal or cantonal."""
        if act and is_geneva_designation(str(act)):
            if self.geneva is None:
                return None
            return self.geneva.get(act, article, lang=lang)
        if act and cantonal_designation(str(act)) is not None:
            if self.cantonal is None:
                return None
            return self.cantonal.get(act, article, lang=lang)
        return self.federal.get(act, article, lang=lang)

    def search(
        self, query: str, *, lang: str, size: int = 10, canton: str = ""
    ) -> list[StatuteArticle]:
        """The best ``size`` federal articles, then the canton's best.

        With a ``canton`` whose law is indexed (``GE``, or a canton of the
        cantonal index), at most ``max(1, size // 2)`` of its articles follow
        the federal ones: the forum's law is added, never put in place of a
        federal article.
        """
        federal = self.federal.search(query, lang=lang, size=size)
        code = (canton or "").strip().upper()
        local_size = max(1, size // 2)
        try:
            if code == CANTON and self.geneva is not None:
                local = self.geneva.search(query, lang="fr", size=local_size)
            elif self.cantonal is not None and self.cantonal.handles(code):
                local = self.cantonal.search(
                    query, lang=lang, size=local_size, canton=code
                )
            else:
                return federal
        except Exception:
            logger.warning(
                "Cantonal statute search failed (%s); federal results only.",
                code,
                exc_info=True,
            )
            return federal
        return [*federal, *local]
