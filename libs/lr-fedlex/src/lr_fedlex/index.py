"""Elasticsearch documents for the ``fedlex_articles`` statute index.

One document per article and language, with the stable id
``{sr}:{lang}:{article}`` (``312.0:fr:429``) so a re-import overwrites in
place. The fields are those of ``docs/legal-research.md``; ``heading``,
``text``, ``act_title`` and ``section_path`` are analysed with the standard
analyzer plus ``.fr`` / ``.de`` / ``.it`` sub-fields that stem in each
language, and ``act_abbrs`` uses a normalizer that ignores case, dots,
spaces and hyphens, so ``cst``, ``Cst.`` and ``CST`` match alike.
"""

from __future__ import annotations

from typing import Any, Iterable, Iterator, Mapping, Sequence

from lr_contracts import StatuteArticle, StatuteParagraph

from .articles import article_sort_key
from .catalogue import LANGUAGES, FedlexAct
from .parser import ParsedArticle

__all__ = [
    "INDEX_NAME",
    "article_doc_id",
    "article_document",
    "index_mapping",
    "iter_bulk_actions",
    "paragraphs_from_source",
    "stale_documents_query",
    "statute_from_source",
]

INDEX_NAME = "fedlex_articles"

_LANGUAGE_ANALYZERS = {"fr": "french", "de": "german", "it": "italian"}


def _multilingual_text() -> dict[str, Any]:
    return {
        "type": "text",
        "fields": {
            lang: {"type": "text", "analyzer": analyzer}
            for lang, analyzer in _LANGUAGE_ANALYZERS.items()
        },
    }


def index_mapping() -> dict[str, Any]:
    """Settings and mappings of the ``fedlex_articles`` index."""
    return {
        "settings": {
            "number_of_shards": 1,
            "analysis": {
                "char_filter": {
                    "abbreviation_punctuation": {
                        "type": "pattern_replace",
                        "pattern": "[\\s.\\-'\u2019]+",
                        "replacement": "",
                    }
                },
                "normalizer": {
                    "abbreviation": {
                        "type": "custom",
                        "char_filter": ["abbreviation_punctuation"],
                        "filter": ["lowercase", "asciifolding"],
                    }
                },
            },
        },
        "mappings": {
            "dynamic": "strict",
            "properties": {
                "sr": {"type": "keyword"},
                "act_abbr": {"type": "keyword"},
                "act_abbrs": {"type": "keyword", "normalizer": "abbreviation"},
                "act_title": _multilingual_text(),
                "lang": {"type": "keyword"},
                "article": {"type": "keyword"},
                "article_sort": {"type": "integer"},
                "heading": _multilingual_text(),
                "text": _multilingual_text(),
                "paragraphs": {
                    "type": "object",
                    "properties": {
                        "number": {"type": "keyword"},
                        "text": {"type": "text", "index": False},
                        "letters": {"type": "text", "index": False},
                    },
                },
                "section_path": _multilingual_text(),
                "url": {"type": "keyword", "index": False},
                "version_date": {"type": "keyword"},
            },
        },
    }


def article_doc_id(sr: str, lang: str, article: str) -> str:
    """Stable document id, e.g. ``312.0:fr:429``."""
    return f"{sr}:{lang}:{article}"


def article_document(
    act: FedlexAct,
    lang: str,
    article: ParsedArticle,
    *,
    version_date: str,
) -> dict[str, Any]:
    """The ``_source`` of one article in one language."""
    return {
        "sr": act.sr,
        "act_abbr": act.abbreviation(lang),
        "act_abbrs": list(act.all_abbreviations),
        "act_title": act.title(lang),
        "lang": lang,
        "article": article.article,
        "article_sort": article_sort_key(article.article),
        "heading": article.heading,
        "text": article.text,
        "paragraphs": [
            {
                "number": paragraph.number,
                "text": paragraph.text,
                "letters": [list(letter) for letter in paragraph.letters],
            }
            for paragraph in article.paragraphs
        ],
        "section_path": list(article.section_path),
        "url": act.url(lang, article.eid),
        "version_date": version_date,
    }


def iter_bulk_actions(
    index: str, documents: Iterable[Mapping[str, Any]]
) -> Iterator[dict[str, Any]]:
    """Bulk ``index`` actions (upsert by stable id) for article documents."""
    for document in documents:
        yield {
            "_op_type": "index",
            "_index": index,
            "_id": article_doc_id(
                str(document["sr"]),
                str(document["lang"]),
                str(document["article"]),
            ),
            "_source": dict(document),
        }


def stale_documents_query(
    sr: str, lang: str, keep_ids: Sequence[str]
) -> dict[str, Any]:
    """Query matching an act's documents in ``lang`` not in ``keep_ids``.

    Used after a re-import to delete articles that disappeared from the
    current version (for example because they were repealed).
    """
    query: dict[str, Any] = {
        "bool": {
            "filter": [{"term": {"sr": sr}}, {"term": {"lang": lang}}],
        }
    }
    if keep_ids:
        query["bool"]["must_not"] = [{"ids": {"values": list(keep_ids)}}]
    return query


def paragraphs_from_source(value: Any) -> tuple[StatuteParagraph, ...]:
    """Rebuild :class:`StatuteParagraph` objects from a stored document."""
    if not isinstance(value, list):
        return ()
    paragraphs = []
    for item in value:
        if not isinstance(item, Mapping):
            continue
        letters = []
        for letter in item.get("letters") or ():
            if isinstance(letter, (list, tuple)) and len(letter) == 2:
                letters.append((str(letter[0]), str(letter[1])))
        paragraphs.append(
            StatuteParagraph(
                number=str(item.get("number") or ""),
                text=str(item.get("text") or ""),
                letters=tuple(letters),
            )
        )
    return tuple(paragraphs)


def statute_from_source(source: Mapping[str, Any]) -> StatuteArticle:
    """Turn a stored document into a :class:`StatuteArticle`."""
    lang = str(source.get("lang") or "")
    return StatuteArticle(
        sr=str(source.get("sr") or ""),
        act_abbr=str(source.get("act_abbr") or ""),
        act_title=str(source.get("act_title") or ""),
        lang=lang if lang else LANGUAGES[0],
        article=str(source.get("article") or ""),
        heading=str(source.get("heading") or ""),
        text=str(source.get("text") or ""),
        url=str(source.get("url") or ""),
        version_date=str(source.get("version_date") or ""),
        paragraphs=paragraphs_from_source(source.get("paragraphs")),
    )
