"""The commentary index: settings, mapping and bulk actions.

``commentary_paragraphs`` (an alias over versioned indexes, see
``lr_search.aliases``) holds one document per margin paragraph and
language version (:mod:`lr_commentary.mapping`). ``text`` and ``headings``
are analysed in each language (``text.de``, ``text.fr``, ``text.it``,
``text.en``: Elasticsearch's language analyzers, stemming and stop words);
a search reads the field of the version's language. Every other field is a
keyword, a number or stored only.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import Any

from lr_commentary.client import LANGUAGES

#: Default alias of the commentary index.
INDEX_NAME = "commentary_paragraphs"
#: Bumped when the mapping changes; a rebuild is then required.
MAPPING_VERSION = 1
_META_KEY = "lr_commentary_mapping"
_ANALYZERS = {
    "de": "german",
    "fr": "french",
    "it": "italian",
    "en": "english",
}


def _multilingual_text() -> dict[str, Any]:
    return {
        "type": "text",
        "fields": {
            lang: {"type": "text", "analyzer": _ANALYZERS[lang]}
            for lang in LANGUAGES
        },
    }


def _stored(kind: str = "keyword") -> dict[str, Any]:
    return {"type": kind, "index": False}


def index_mapping() -> dict[str, Any]:
    """Settings and mappings of the commentary index."""
    keyword = {"type": "keyword"}
    return {
        "settings": {
            "number_of_shards": 1,
            "auto_expand_replicas": "0-1",
            "analysis": {
                "normalizer": {
                    "abbreviation": {
                        "type": "custom",
                        "filter": ["lowercase", "asciifolding"],
                    }
                }
            },
        },
        "mappings": {
            "dynamic": "strict",
            "_meta": {_META_KEY: MAPPING_VERSION},
            "properties": {
                "source": keyword,
                "commentary_id": keyword,
                "work_key": keyword,
                "original_id": keyword,
                "original": {"type": "boolean"},
                "language": keyword,
                "original_language": keyword,
                "translated": {"type": "boolean"},
                "title": {"type": "keyword"},
                "kind": keyword,
                "articles": keyword,
                "subdivision": _stored(),
                "act_abbr": keyword,
                "act_abbrs": {
                    "type": "keyword",
                    "normalizer": "abbreviation",
                },
                "sr": keyword,
                "act_id": keyword,
                "act_title": _stored(),
                "number": keyword,
                "position": {"type": "integer"},
                "paragraphs": {"type": "integer"},
                "text": _multilingual_text(),
                "headings": _multilingual_text(),
                "footnotes": {"type": "integer"},
                "authors": keyword,
                "editors": keyword,
                "citation": _stored(),
                "citation_stem": _stored(),
                "citation_long": _stored(),
                "date": {"type": "date", "format": "strict_date"},
                "url": _stored(),
                "commentary_url": _stored(),
                "pdf_url": _stored(),
                "licence": keyword,
                "licence_url": _stored(),
            },
        },
    }


def mapping_version(mappings: Mapping[str, Any]) -> int:
    """``_meta.lr_commentary_mapping`` of an index mapping (0 if absent)."""
    meta = mappings.get("_meta") if isinstance(mappings, Mapping) else None
    version = meta.get(_META_KEY) if isinstance(meta, Mapping) else 0
    return version if isinstance(version, int) else 0


def iter_bulk_actions(
    documents: Iterable[Mapping[str, Any]], index: str
) -> Iterator[dict[str, Any]]:
    """``_bulk`` index actions for documents carrying their ``_id``."""
    for document in documents:
        source = {k: v for k, v in document.items() if k != "_id"}
        if not source.get("date"):
            source.pop("date", None)
        yield {
            "_op_type": "index",
            "_index": index,
            "_id": document["_id"],
            "_source": source,
        }
