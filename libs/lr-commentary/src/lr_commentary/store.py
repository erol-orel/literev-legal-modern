"""Reading the commentary index: the ``DoctrinePort`` and the article API.

:meth:`ElasticsearchCommentaryStore.passages` finds the margin paragraphs
of the commentaries on one article that match a query best (BM25 on the
version in the reader's language, preliminary remarks weighed down) and
returns the original's paragraph of the same number, so what is quoted and
cited is the authors' own text. :meth:`~ElasticsearchCommentaryStore.
commentaries` describes the commentaries on an article for the statute
API, :meth:`~ElasticsearchCommentaryStore.coverage` counts the index for
the coverage page.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from lr_commentary.client import LANGUAGES
from lr_commentary.index import INDEX_NAME
from lr_commentary.mapping import SOURCE
from lr_contracts.research import DoctrinePassage

#: Weight of a preliminary remark's paragraph against an article
#: commentary's, for the same text match.
PRELIMINARY_WEIGHT = 0.7
_SUMMARY_FIELDS = (
    "commentary_id",
    "work_key",
    "original_id",
    "language",
    "original_language",
    "translated",
    "title",
    "kind",
    "articles",
    "subdivision",
    "act_abbr",
    "sr",
    "paragraphs",
    "authors",
    "editors",
    "citation_stem",
    "citation_long",
    "date",
    "commentary_url",
    "pdf_url",
    "licence",
    "licence_url",
)


def _body(response: Any) -> Mapping[str, Any]:
    body = getattr(response, "body", response)
    return body if isinstance(body, Mapping) else {}


def _hits(response: Any) -> list[Mapping[str, Any]]:
    hits = _body(response).get("hits") or {}
    return [hit for hit in hits.get("hits") or () if isinstance(hit, Mapping)]


def _strings(value: Any) -> tuple[str, ...]:
    if isinstance(value, list):
        return tuple(str(item) for item in value if str(item))
    return (str(value),) if value else ()


def passage_from_source(
    source: Mapping[str, Any], article: str, score: float = 0.0
) -> DoctrinePassage:
    """A :class:`DoctrinePassage` from an indexed paragraph."""
    return DoctrinePassage(
        source=str(source.get("source") or SOURCE),
        key=f"{source.get('commentary_id')}:{source.get('number')}",
        sr=str(source.get("sr") or ""),
        article=article,
        act=str(source.get("act_abbr") or ""),
        title=str(source.get("title") or ""),
        number=str(source.get("number") or ""),
        text=str(source.get("text") or ""),
        language=str(source.get("language") or ""),
        citation=str(source.get("citation") or ""),
        citation_long=str(source.get("citation_long") or ""),
        authors=_strings(source.get("authors")),
        editors=_strings(source.get("editors")),
        url=str(source.get("url") or ""),
        date=str(source.get("date") or ""),
        licence=str(source.get("licence") or ""),
        licence_url=str(source.get("licence_url") or ""),
        translated=bool(source.get("translated")),
        headings=_strings(source.get("headings")),
        score=score,
    )


class ElasticsearchCommentaryStore:
    """The commentary index, read.

    Parameters
    ----------
    client
        An ``elasticsearch.Elasticsearch`` client.
    index
        The index or alias (:data:`lr_commentary.index.INDEX_NAME`).
    """

    def __init__(self, client: Any, index: str = INDEX_NAME) -> None:
        self.client = client
        self.index = index

    @staticmethod
    def _article_filter(sr: str, article: str) -> list[dict[str, Any]]:
        return [{"term": {"sr": sr}}, {"term": {"articles": article}}]

    def passages(
        self, sr: str, article: str, query: str, *, lang: str, size: int = 3
    ) -> list[DoctrinePassage]:
        """The paragraphs on an article that match ``query`` best.

        Parameters
        ----------
        sr, article
            The statute article (SR number, canonical article number).
        query
            Words to match (an issue, the question).
        lang
            The reader's language; the version in that language is
            searched (the original's when there is none in it).
        size
            At most this many paragraphs, best first.

        Returns
        -------
        list[DoctrinePassage]
            The original's paragraphs, or the version searched when the
            original is not indexed (``translated`` then tells).
        """
        if not sr or not article or size <= 0:
            return []
        language = lang if lang in LANGUAGES else LANGUAGES[0]
        found = self._search_passages(sr, article, query, language, size)
        if not found:
            # No version in that language: the originals, each searched in
            # its own language.
            found = self._search_passages(sr, article, query, "", size)
        return self._originals(found, article)

    def _search_passages(
        self, sr: str, article: str, query: str, language: str, size: int
    ) -> list[tuple[Mapping[str, Any], float]]:
        filters = self._article_filter(sr, article)
        if language:
            filters.append({"term": {"language": language}})
            fields = [f"text.{language}", f"headings.{language}^0.5"]
        else:
            filters.append({"term": {"original": True}})
            fields = [f"text.{lang}" for lang in LANGUAGES]
        must: dict[str, Any] = (
            {
                "multi_match": {
                    "query": query,
                    "fields": fields,
                    "type": "most_fields",
                }
            }
            if query.strip()
            else {"match_all": {}}
        )
        body = {
            "size": size,
            "query": {
                "function_score": {
                    "query": {"bool": {"filter": filters, "must": [must]}},
                    "functions": [
                        {
                            "filter": {"term": {"kind": "preliminary"}},
                            "weight": PRELIMINARY_WEIGHT,
                        }
                    ],
                    "boost_mode": "multiply",
                }
            },
            "sort": ["_score", {"position": "asc"}],
        }
        return [
            (hit.get("_source") or {}, float(hit.get("_score") or 0.0))
            for hit in _hits(self.client.search(index=self.index, **body))
        ]

    def _originals(
        self,
        found: list[tuple[Mapping[str, Any], float]],
        article: str,
    ) -> list[DoctrinePassage]:
        wanted = [
            f"{source.get('original_id')}:{source.get('number')}"
            for source, _ in found
            if not source.get("original") and source.get("original_id")
        ]
        originals: dict[str, Mapping[str, Any]] = {}
        if wanted:
            response = self.client.mget(index=self.index, ids=wanted)
            for doc in _body(response).get("docs") or ():
                if isinstance(doc, Mapping) and doc.get("found"):
                    originals[str(doc.get("_id"))] = doc.get("_source") or {}
        passages: list[DoctrinePassage] = []
        seen: set[str] = set()
        for source, score in found:
            key = f"{source.get('original_id')}:{source.get('number')}"
            chosen = originals.get(key, source)
            passage = passage_from_source(chosen, article, score)
            if passage.key in seen:
                continue
            seen.add(passage.key)
            passages.append(passage)
        return passages

    def commentaries(
        self, sr: str, article: str, *, lang: str
    ) -> list[dict[str, Any]]:
        """The commentaries on an article, for the statute API.

        One entry per commentary: the version in ``lang`` when there is
        one, else the original. Article commentaries first, then
        preliminary remarks, each in title order.

        Returns
        -------
        list[dict[str, Any]]
            ``title``, ``kind``, ``subdivision``, ``language``,
            ``original_language``, ``translated``, ``authors``,
            ``editors``, ``citation`` (the short citation without a margin
            number), ``citation_long``, ``date``, ``paragraphs``, ``url``,
            ``pdf_url``, ``licence``, ``licence_url`` and ``source``.
        """
        if not sr or not article:
            return []
        body = {
            "size": 100,
            "query": {"bool": {"filter": self._article_filter(sr, article)}},
            "collapse": {"field": "commentary_id"},
            "_source": list(_SUMMARY_FIELDS),
        }
        versions: dict[str, dict[str, Mapping[str, Any]]] = {}
        for hit in _hits(self.client.search(index=self.index, **body)):
            source = hit.get("_source") or {}
            work = str(source.get("work_key") or source.get("commentary_id"))
            versions.setdefault(work, {})[str(source.get("language"))] = source
        language = lang if lang in LANGUAGES else LANGUAGES[0]
        entries: list[dict[str, Any]] = []
        for by_language in versions.values():
            any_version = next(iter(by_language.values()))
            original = str(any_version.get("original_language") or "")
            chosen = (
                by_language.get(language)
                or by_language.get(original)
                or any_version
            )
            entries.append(
                {
                    "source": SOURCE,
                    "title": str(chosen.get("title") or ""),
                    "kind": str(chosen.get("kind") or ""),
                    "subdivision": str(chosen.get("subdivision") or ""),
                    "language": str(chosen.get("language") or ""),
                    "original_language": original,
                    "translated": bool(chosen.get("translated")),
                    "authors": list(_strings(chosen.get("authors"))),
                    "editors": list(_strings(chosen.get("editors"))),
                    "citation": str(chosen.get("citation_stem") or ""),
                    "citation_long": str(chosen.get("citation_long") or ""),
                    "date": str(chosen.get("date") or ""),
                    "paragraphs": int(chosen.get("paragraphs") or 0),
                    "url": str(chosen.get("commentary_url") or ""),
                    "pdf_url": str(chosen.get("pdf_url") or ""),
                    "licence": str(chosen.get("licence") or ""),
                    "licence_url": str(chosen.get("licence_url") or ""),
                }
            )
        entries.sort(
            key=lambda entry: (
                entry["kind"] != "article",
                entry["subdivision"],
                entry["title"],
            )
        )
        return entries

    def coverage(self) -> dict[str, Any]:
        """What the index holds, for the coverage page.

        Returns
        -------
        dict[str, Any]
            ``commentaries`` (works, each counted once whatever its
            languages), ``mapped`` (those on an act of the statute index),
            ``acts`` (acts of the statute index commented),
            ``paragraphs`` (margin paragraphs of the originals) and
            ``latest_date`` (the most recent commentary, ``YYYY-MM-DD``).
        """
        body = {
            "size": 0,
            "track_total_hits": True,
            "aggs": {
                "works": {"cardinality": {"field": "work_key"}},
                "originals": {"filter": {"term": {"original": True}}},
                "mapped": {
                    "filter": {"bool": {"must_not": {"term": {"sr": ""}}}},
                    "aggs": {
                        "works": {"cardinality": {"field": "work_key"}},
                        "acts": {"cardinality": {"field": "sr"}},
                    },
                },
                "latest": {"max": {"field": "date", "format": "yyyy-MM-dd"}},
            },
        }
        aggs = (
            _body(self.client.search(index=self.index, **body)).get(
                "aggregations"
            )
            or {}
        )

        def value(*path: str) -> Any:
            node: Any = aggs
            for key in path:
                node = node.get(key) if isinstance(node, Mapping) else None
            return node

        latest = value("latest", "value_as_string")
        return {
            "commentaries": int(value("works", "value") or 0),
            "mapped": int(value("mapped", "works", "value") or 0),
            "acts": int(value("mapped", "acts", "value") or 0),
            "paragraphs": int(value("originals", "doc_count") or 0),
            "latest_date": str(latest)[:10] if latest else None,
        }
