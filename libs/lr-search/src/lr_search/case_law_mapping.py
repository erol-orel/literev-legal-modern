"""Settings and mappings of the case-law indexes.

The case-law indexes (one per source) were created by dynamic mapping, so
their text fields used the ``standard`` analyzer, which keeps an elided
article glued to its word: « l'autorité » is indexed as ``l'autorité`` and a
search for ``autorité`` misses every decision that only writes it after an
article (58 % of the French decisions containing the word, in the local
sample). The text fields searched by projects and the research assistant
use ``case_law_text`` instead: the standard tokenizer, an elision filter
that strips French and Italian articles (« l' », « d' », « qu' »,
« dell' », « all' », « un' »…, straight or typographic apostrophe, any
case), then lowercase. No stemming, stop words or ASCII folding: the audit
measured stemming worse for ranking, and the other fields of an index keep
their (dynamic) mapping, so ``.keyword`` filters work as before.

Changing the analyzer of an existing index needs a rebuild: the importers
create new indexes with :func:`case_law_index_body`, and
``manage.py reindex_case_law`` rebuilds an existing one.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

__all__ = [
    "AUTO_EXPAND_REPLICAS",
    "CASE_LAW_ANALYZER",
    "CASE_LAW_MAPPING_VERSION",
    "CASE_LAW_TEXT_FIELDS",
    "ELISION_ARTICLES",
    "case_law_index_body",
    "case_law_mapping_version",
]

# Bumped whenever the body changes, so a rebuild can tell stale indexes.
CASE_LAW_MAPPING_VERSION = 1
_META_KEY = "lr_case_law_mapping"
CASE_LAW_ANALYZER = "case_law_text"

# One replica when the cluster has a second node to hold it, none on a
# single node: Elasticsearch's default of one replica leaves a single-node
# cluster yellow for good, which hides a real yellow or red alert.
AUTO_EXPAND_REPLICAS = "0-1"
CASE_LAW_TEXT_FIELDS: tuple[str, ...] = (
    "title",
    "descriptors",
    "summary",
    "document_text",
)
# Lucene's default elided articles of the French and Italian analyzers
# (FrenchAnalyzer / ItalianAnalyzer DEFAULT_ARTICLES), written without the
# apostrophe as the ES ``elision`` filter expects. A token loses the part
# before its first apostrophe (straight or typographic) only when that part is one of these,
# so « 10'000 », « aujourd'hui » or « Hans' » are left alone.
ELISION_ARTICLES: tuple[str, ...] = (
    # French
    "c",
    "d",
    "j",
    "jusqu",
    "l",
    "lorsqu",
    "m",
    "n",
    "puisqu",
    "qu",
    "quoiqu",
    "s",
    "t",
    # Italian (besides c, d, l, m, s, t)
    "agl",
    "all",
    "coll",
    "dagl",
    "dall",
    "degl",
    "dell",
    "gl",
    "negl",
    "nell",
    "pell",
    "sugl",
    "sull",
    "un",
    "v",
)


def _text_field() -> dict[str, Any]:
    # The ``.keyword`` sub-field is the one dynamic mapping adds, so exact
    # filters and aggregations behave as on the old indexes.
    return {
        "type": "text",
        "analyzer": CASE_LAW_ANALYZER,
        "fields": {"keyword": {"type": "keyword", "ignore_above": 256}},
    }


def case_law_index_body(
    properties: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """``settings`` and ``mappings`` for a new case-law index.

    Parameters
    ----------
    properties
        Mapping properties to keep, e.g. those of the index being rebuilt,
        so its other fields keep their types. The text fields
        (:data:`CASE_LAW_TEXT_FIELDS`) are always replaced; fields not
        listed stay dynamic.

    Returns
    -------
    dict[str, Any]
        Keyword arguments for ``client.indices.create``.
    """
    fields = dict(properties or {})
    fields.update({name: _text_field() for name in CASE_LAW_TEXT_FIELDS})
    return {
        "settings": {
            "auto_expand_replicas": AUTO_EXPAND_REPLICAS,
            "analysis": {
                "filter": {
                    "case_law_elision": {
                        "type": "elision",
                        "articles_case": True,
                        "articles": list(ELISION_ARTICLES),
                    }
                },
                "analyzer": {
                    CASE_LAW_ANALYZER: {
                        "type": "custom",
                        "tokenizer": "standard",
                        "filter": ["case_law_elision", "lowercase"],
                    }
                },
            },
        },
        "mappings": {
            "_meta": {_META_KEY: CASE_LAW_MAPPING_VERSION},
            "properties": fields,
        },
    }


def case_law_mapping_version(mappings: Mapping[str, Any]) -> int:
    """The case-law mapping version of an index (0 for a dynamic one).

    Parameters
    ----------
    mappings
        The index's ``mappings`` (as ``indices.get_mapping`` returns them).

    Returns
    -------
    int
        ``_meta.lr_case_law_mapping``, or 0 when absent.
    """
    meta = mappings.get("_meta") if isinstance(mappings, Mapping) else None
    version = meta.get(_META_KEY) if isinstance(meta, Mapping) else 0
    return version if isinstance(version, int) else 0
