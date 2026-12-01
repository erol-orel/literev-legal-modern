"""``StatutePort`` over the ``fedlex_articles`` Elasticsearch index."""

from __future__ import annotations

import logging
import re

from typing import Any, Mapping, Sequence

from lr_contracts import StatuteArticle

from .articles import normalize_article
from .catalogue import LANGUAGES, find_act
from .index import INDEX_NAME, article_doc_id, statute_from_source

__all__ = ["ElasticsearchStatuteStore", "language_preference"]

logger = logging.getLogger(__name__)

_SR_RE = re.compile(r"(?:(?:RS|SR)\s*)?(\d+(?:\.\d+)*)", re.IGNORECASE)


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


class ElasticsearchStatuteStore:
    """Statute lookup and BM25 search over ``fedlex_articles``.

    Parameters
    ----------
    client
        An ``elasticsearch.Elasticsearch`` client (or anything with the same
        ``mget`` and ``search`` methods).
    index
        Index name.

    A missing index behaves like an empty one: ``get`` returns ``None`` and
    ``search`` an empty list.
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
        in ``lang`` the other languages are tried, French first.
        """
        designation = normalize_article(article)
        if not designation or not act or not str(act).strip():
            return None
        preference = language_preference(lang)
        sr = self._resolve_sr(str(act))
        if sr is None:
            return self._get_by_abbreviation(str(act), designation, preference)
        ids = [article_doc_id(sr, code, designation) for code in preference]
        try:
            response = self.client.mget(index=self.index, ids=ids)
        except Exception as exc:
            if _status(exc) == 404:
                return None
            raise
        found = {
            doc.get("_id"): doc.get("_source")
            for doc in _body(response).get("docs", [])
            if isinstance(doc, Mapping) and doc.get("found")
        }
        for doc_id in ids:
            source = found.get(doc_id)
            if isinstance(source, Mapping):
                return statute_from_source(source)
        return None

    def search(
        self, query: str, *, lang: str, size: int = 10
    ) -> list[StatuteArticle]:
        """BM25 search over headings, article text and act titles in ``lang``.

        Matching uses the ``lang`` analyzer (stemming, elision, stop words).
        Returns the best ``size`` articles, best first.
        """
        text = (query or "").strip()
        if not text or size <= 0:
            return []
        language = (lang or "").strip().lower()
        if language not in LANGUAGES:
            language = LANGUAGES[0]
        body = {
            "size": size,
            "query": {
                "bool": {
                    "filter": [{"term": {"lang": language}}],
                    "must": [
                        {
                            "multi_match": {
                                "query": text,
                                "type": "most_fields",
                                "fields": [
                                    f"heading.{language}^2",
                                    f"text.{language}",
                                    f"section_path.{language}",
                                    f"act_title.{language}^0.5",
                                ],
                            }
                        }
                    ],
                    "should": [
                        {
                            "match_phrase": {
                                f"text.{language}": {"query": text, "slop": 3}
                            }
                        }
                    ],
                }
            },
        }
        return self._search(body)

    def _search(self, body: dict[str, Any]) -> list[StatuteArticle]:
        try:
            response = self.client.search(index=self.index, **body)
        except Exception as exc:
            if _status(exc) == 404:
                return []
            raise
        hits = _body(response).get("hits", {}).get("hits", [])
        return [
            statute_from_source(hit["_source"])
            for hit in hits
            if isinstance(hit, Mapping)
            and isinstance(hit.get("_source"), Mapping)
        ]

    @staticmethod
    def _resolve_sr(act: str) -> str | None:
        known = find_act(act)
        if known is not None:
            return known.sr
        match = _SR_RE.fullmatch(act.strip())
        return match.group(1) if match else None

    def _get_by_abbreviation(
        self, act: str, designation: str, preference: Sequence[str]
    ) -> StatuteArticle | None:
        """Lookup by an abbreviation that is not in the catalogue."""
        body = {
            "size": len(preference),
            "query": {
                "bool": {
                    "filter": [
                        {"term": {"act_abbrs": act.strip()}},
                        {"term": {"article": designation}},
                    ]
                }
            },
        }
        results = self._search(body)
        for code in preference:
            for result in results:
                if result.lang == code:
                    return result
        return results[0] if results else None
