"""Legal doctrine: the open-access commentaries of onlinekommentar.ch.

The commentaries on Swiss federal law that onlinekommentar.ch publishes
under CC BY 4.0, article by article, as an Elasticsearch index of margin
paragraphs (« N. 12 ») the research engine can quote and cite.

* :mod:`lr_commentary.client` - the JSON API, read politely.
* :mod:`lr_commentary.titles` - what a title comments (articles, part of an
  article, preliminary remarks, act abbreviation).
* :mod:`lr_commentary.content` - the HTML split into margin paragraphs.
* :mod:`lr_commentary.works` - the four language versions of a commentary,
  and which one is the original.
* :mod:`lr_commentary.acts` - the SR number of the act, from the Fedlex
  catalogue.
* :mod:`lr_commentary.mapping` / :mod:`lr_commentary.index` - the index
  documents, mapping and bulk actions.
* :mod:`lr_commentary.importer` - list, fetch (or reuse) and build every
  commentary's documents.
* :mod:`lr_commentary.store` - the ``DoctrinePort`` and the lookups of the
  statute API and the coverage page.
"""

from .acts import OFFICIAL_LANGUAGES, resolve_sr
from .client import (
    BASE_URL,
    LANGUAGES,
    MIN_INTERVAL_S,
    USER_AGENT,
    OnlineKommentarClient,
    OnlineKommentarError,
)
from .content import MarginParagraph, count_footnotes, parse_content
from .importer import WORK_FIELDS, ImportReport, import_commentaries
from .index import (
    INDEX_NAME,
    MAPPING_VERSION,
    index_mapping,
    iter_bulk_actions,
    mapping_version,
)
from .mapping import (
    LICENCE,
    LICENCE_URL,
    PUBLISHER,
    SOURCE,
    citation_stem,
    paragraph_documents,
    short_citation,
)
from .store import (
    PRELIMINARY_WEIGHT,
    ElasticsearchCommentaryStore,
    passage_from_source,
)
from .titles import TitleParts, parse_title
from .works import Listed, Work, group_works, original_by_footnotes

__all__ = [
    "BASE_URL",
    "INDEX_NAME",
    "LANGUAGES",
    "LICENCE",
    "LICENCE_URL",
    "MAPPING_VERSION",
    "MIN_INTERVAL_S",
    "OFFICIAL_LANGUAGES",
    "PRELIMINARY_WEIGHT",
    "PUBLISHER",
    "SOURCE",
    "USER_AGENT",
    "WORK_FIELDS",
    "ElasticsearchCommentaryStore",
    "ImportReport",
    "Listed",
    "MarginParagraph",
    "OnlineKommentarClient",
    "OnlineKommentarError",
    "TitleParts",
    "Work",
    "citation_stem",
    "count_footnotes",
    "group_works",
    "import_commentaries",
    "index_mapping",
    "iter_bulk_actions",
    "mapping_version",
    "original_by_footnotes",
    "paragraph_documents",
    "parse_content",
    "parse_title",
    "passage_from_source",
    "resolve_sr",
    "short_citation",
]
