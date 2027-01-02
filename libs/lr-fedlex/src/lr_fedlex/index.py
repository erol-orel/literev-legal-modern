"""Elasticsearch documents for the ``fedlex_articles`` statute index.

One document per article and language, with the stable id
``{sr}:{lang}:{article}`` (``312.0:fr:429``) so a re-import overwrites in
place. The fields are those of ``docs/legal-research.md``, plus
``heading_full`` (the marginal notes above the article and its heading).

``heading``, ``heading_full``, ``text``, ``act_title`` and ``section_path``
are analysed with the standard analyzer plus ``.fr`` / ``.de`` / ``.it``
sub-fields that stem in each language (the same chains as Elasticsearch's
``french`` / ``german`` / ``italian`` analyzers). Their search analyzers add
a small set of legal synonyms (``détention`` / ``privation de liberté``,
``Haft`` / ``Freiheitsentzug``, ``licenziamento`` / ``disdetta``, ...).
``act_abbrs`` uses a normalizer that ignores case, dots, spaces and hyphens,
so ``cst``, ``Cst.`` and ``CST`` match alike. ``act_kind`` is the act's kind
(:data:`lr_fedlex.ACT_KINDS`), which search ranking weighs, and
``version_articles`` the number of articles of the indexed version in that
language: an act whose documents are fewer was not written completely (an
interrupted import), and is imported again. ``act_entry`` fingerprints the
catalogue entry the documents copy (:func:`act_entry`): when a new catalogue
renames an act, its documents are written again.

The mapping carries ``_meta.lr_fedlex_mapping``; an index built with an
older mapping must be rebuilt (``import_fedlex --recreate``).
"""

from __future__ import annotations

import hashlib
import json

from typing import Any, Iterable, Iterator, Mapping, Sequence

from lr_contracts import StatuteArticle, StatuteParagraph

from .articles import article_sort_key
from .catalogue import LANGUAGES, FedlexAct
from .parser import ParsedArticle

__all__ = [
    "INDEX_NAME",
    "MAPPING_VERSION",
    "SYNONYMS",
    "act_entry",
    "article_doc_id",
    "article_document",
    "index_mapping",
    "iter_bulk_actions",
    "mapping_version",
    "paragraphs_from_source",
    "stale_delete_refusal",
    "stale_documents_query",
    "statute_from_source",
]

INDEX_NAME = "fedlex_articles"
#: Bumped whenever fields or analyzers change; see :func:`mapping_version`.
MAPPING_VERSION = 3

#: Search-time synonyms per language (Solr format, applied after lower-case
#: and elision, before stop words and stemming).
SYNONYMS: dict[str, tuple[str, ...]] = {
    "fr": (
        "détention, privation de liberté, emprisonnement, incarcération",
        "détention provisoire, détention préventive",
        "licenciement, résiliation, congé",
        "tort moral, réparation morale",
        "responsabilité délictuelle, responsabilité aquilienne, acte illicite",
        "délictuel, délictuelle, illicite",
        "droit d'être entendu, droit d'être entendues",
        "indemnité, indemnisation, dédommagement",
    ),
    "de": (
        "haft, freiheitsentzug, freiheitsentziehung, inhaftierung",
        "untersuchungshaft, u-haft",
        "kündigung, entlassung",
        "genugtuung, schmerzensgeld",
        "unerlaubte handlung, delikt",
        "rechtliches gehör, anspruch auf gehör",
        "entschädigung, schadenersatz",
    ),
    "it": (
        "detenzione, privazione della libertà, carcerazione, incarcerazione",
        "carcerazione preventiva, detenzione preventiva",
        "licenziamento, disdetta",
        "torto morale, riparazione morale",
        "atto illecito, responsabilità aquiliana",
        "diritto di essere sentito, diritto di essere sentiti",
        "indennità, indennizzo, risarcimento",
    ),
}

_ELISION_ARTICLES = {
    "fr": [
        "l",
        "m",
        "t",
        "qu",
        "n",
        "s",
        "j",
        "d",
        "c",
        "jusqu",
        "quoiqu",
        "lorsqu",
        "puisqu",
    ],
    "it": [
        "c",
        "l",
        "all",
        "dall",
        "dell",
        "nell",
        "sull",
        "coll",
        "pell",
        "gl",
        "agl",
        "dagl",
        "degl",
        "negl",
        "sugl",
        "un",
        "m",
        "t",
        "s",
        "v",
        "d",
    ],
}
_STEMMERS = {"fr": "light_french", "de": "light_german", "it": "light_italian"}
_STOP_WORDS = {"fr": "_french_", "de": "_german_", "it": "_italian_"}


def _analysis() -> dict[str, Any]:
    filters: dict[str, Any] = {}
    analyzers: dict[str, Any] = {}
    for lang in LANGUAGES:
        before: list[str] = []
        if lang in _ELISION_ARTICLES:
            filters[f"{lang}_elision"] = {
                "type": "elision",
                "articles_case": True,
                "articles": _ELISION_ARTICLES[lang],
            }
            before.append(f"{lang}_elision")
        before.append("lowercase")
        filters[f"{lang}_stop"] = {
            "type": "stop",
            "stopwords": _STOP_WORDS[lang],
        }
        filters[f"{lang}_stemmer"] = {
            "type": "stemmer",
            "language": _STEMMERS[lang],
        }
        filters[f"{lang}_synonyms"] = {
            "type": "synonym_graph",
            "synonyms": list(SYNONYMS[lang]),
        }
        after = [f"{lang}_stop"]
        if lang == "de":
            after.append("german_normalization")
        after.append(f"{lang}_stemmer")
        analyzers[f"{lang}_text"] = {
            "tokenizer": "standard",
            "filter": [*before, *after],
        }
        analyzers[f"{lang}_search"] = {
            "tokenizer": "standard",
            "filter": [*before, f"{lang}_synonyms", *after],
        }
    return {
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
        "filter": filters,
        "analyzer": analyzers,
    }


def _multilingual_text() -> dict[str, Any]:
    return {
        "type": "text",
        "fields": {
            lang: {
                "type": "text",
                "analyzer": f"{lang}_text",
                "search_analyzer": f"{lang}_search",
            }
            for lang in LANGUAGES
        },
    }


def index_mapping() -> dict[str, Any]:
    """Settings and mappings of the ``fedlex_articles`` index."""
    return {
        "settings": {
            "number_of_shards": 1,
            # One replica when the cluster has a second node to hold it,
            # none on a single node, which the default of one replica would
            # leave yellow for good.
            "auto_expand_replicas": "0-1",
            "analysis": _analysis(),
        },
        "mappings": {
            "dynamic": "strict",
            "_meta": {"lr_fedlex_mapping": MAPPING_VERSION},
            "properties": {
                "sr": {"type": "keyword"},
                "act_abbr": {"type": "keyword"},
                "act_abbrs": {"type": "keyword", "normalizer": "abbreviation"},
                "act_title": _multilingual_text(),
                "act_kind": {"type": "keyword"},
                "lang": {"type": "keyword"},
                "article": {"type": "keyword"},
                "article_sort": {"type": "integer"},
                "heading": _multilingual_text(),
                "heading_full": _multilingual_text(),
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
                "valid_until": {"type": "keyword"},
                "version_articles": {"type": "integer"},
                "act_entry": {"type": "keyword"},
            },
        },
    }


def mapping_version(mappings: Mapping[str, Any]) -> int:
    """``_meta.lr_fedlex_mapping`` of an index mapping (0 when absent)."""
    meta = mappings.get("_meta") if isinstance(mappings, Mapping) else None
    version = meta.get("lr_fedlex_mapping") if isinstance(meta, Mapping) else 0
    return version if isinstance(version, int) else 0


def article_doc_id(sr: str, lang: str, article: str) -> str:
    """Stable document id, e.g. ``312.0:fr:429``."""
    return f"{sr}:{lang}:{article}"


def act_entry(act: FedlexAct) -> str:
    """Fingerprint of the catalogue entry an act's documents copy.

    The documents carry the act's abbreviations, titles, kind and ELI path
    (in ``url``); a catalogue build that changes them changes this value, so
    the import writes the act again although its version did not change.
    """
    payload = json.dumps(
        [
            act.eli,
            act.abbreviations,
            act.titles,
            act.aliases,
            act.kind,
        ],
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def article_document(
    act: FedlexAct,
    lang: str,
    article: ParsedArticle,
    *,
    version_date: str,
    valid_until: str = "",
    version_articles: int = 0,
    entry: str = "",
) -> dict[str, Any]:
    """The ``_source`` of one article in one language.

    ``url`` pins the consolidated version and points at the article anchor;
    ``version_articles`` is the number of articles of the version in
    ``lang`` (0 when unknown). ``entry`` is the :func:`act_entry` of the
    catalogue entry the import started from (default: of ``act``), so that
    an act linked with another ELI than its catalogue entry's is still
    recognised as built from that entry.
    """
    return {
        "sr": act.sr,
        "act_abbr": act.abbreviation(lang),
        "act_abbrs": list(act.all_abbreviations),
        "act_title": act.title(lang),
        "act_kind": act.kind,
        "lang": lang,
        "article": article.article,
        "article_sort": article_sort_key(article.article),
        "heading": article.heading,
        "heading_full": article.heading_full,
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
        "url": act.url(lang, article.eid, version=version_date),
        "version_date": version_date,
        "valid_until": valid_until,
        "version_articles": version_articles,
        "act_entry": entry or act_entry(act),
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


#: Share of an act's indexed articles a re-import may remove: of the version
#: indexed already, where a loss means a partial parse, and of a later one,
#: whose revision can repeal or renumber many (the Patents Ordinance of 1
#: January 2027 removed 92 of 211).
MAX_REMOVED_SHARE = 0.05
MAX_REVISED_SHARE = 0.5


def stale_delete_refusal(
    *,
    indexed: int,
    stale: int,
    indexed_version: str,
    new_version: str,
) -> str:
    """Why an incremental re-import must not replace an act, or ``""``.

    Refuses when the source (Fedlex, silgeneve) returned a version older
    than the indexed one, and when the new text would remove at least 3
    articles and more than :data:`MAX_REMOVED_SHARE` of the indexed ones
    (:data:`MAX_REVISED_SHARE` when it is a later version): that is what a
    partial parse looks like, and a larger repeal is better applied with a
    full rebuild. Refusing a real revision would leave a text no longer in
    force in the index.
    """
    later = bool(indexed_version) and new_version > indexed_version
    max_share = MAX_REVISED_SHARE if later else MAX_REMOVED_SHARE
    if indexed_version and new_version and new_version < indexed_version:
        return (
            f"the published version {new_version} is older than the indexed "
            f"version {indexed_version}"
        )
    if stale >= 3 and stale > indexed * max_share:
        return (
            f"the new version would remove {stale} of {indexed} indexed "
            "articles; rebuild the index (--recreate) if that is expected"
        )
    return ""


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
    section_path = source.get("section_path")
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
        section_path=tuple(
            str(part) for part in section_path if isinstance(part, str)
        )
        if isinstance(section_path, list)
        else (),
        valid_until=str(source.get("valid_until") or ""),
    )
