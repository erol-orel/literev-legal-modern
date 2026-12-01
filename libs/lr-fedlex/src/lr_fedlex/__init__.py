"""Swiss federal legislation from Fedlex as an article-level statute index.

* :mod:`lr_fedlex.catalogue` - the federal acts lawyers use most, with SR
  number, ELI path and abbreviations/titles in fr, de and it.
* :mod:`lr_fedlex.references` - parse ``art. 429 al. 1 let. c CPP`` and the
  German/Italian forms into structured references.
* :mod:`lr_fedlex.client` - find the current consolidated version of an act
  through the Fedlex SPARQL endpoint and download its Akoma Ntoso XML.
* :mod:`lr_fedlex.parser` - split an act into articles and paragraphs.
* :mod:`lr_fedlex.index` / :mod:`lr_fedlex.store` - the ``fedlex_articles``
  Elasticsearch index and the ``StatutePort`` implementation over it.
* :mod:`lr_fedlex.importer` - download, parse and build index documents.
"""

from .articles import (
    FINAL_TITLE,
    article_sort_key,
    expand_article_range,
    normalize_article,
)
from .catalogue import CATALOGUE, LANGUAGES, FedlexAct, find_act
from .client import (
    SPARQL_URL,
    FedlexClient,
    FedlexError,
    FedlexManifestation,
    build_versions_query,
    select_current,
)
from .importer import ActImport, import_act, resolve_acts
from .index import (
    INDEX_NAME,
    article_doc_id,
    article_document,
    index_mapping,
    iter_bulk_actions,
    stale_documents_query,
    statute_from_source,
)
from .parser import (
    FedlexParseError,
    ParsedAct,
    ParsedArticle,
    article_text,
    parse_act,
)
from .references import (
    StatuteReference,
    extract_references,
    format_reference,
    parse_reference,
)
from .store import ElasticsearchStatuteStore, language_preference

__all__ = [
    "CATALOGUE",
    "FINAL_TITLE",
    "INDEX_NAME",
    "LANGUAGES",
    "SPARQL_URL",
    "ActImport",
    "ElasticsearchStatuteStore",
    "FedlexAct",
    "FedlexClient",
    "FedlexError",
    "FedlexManifestation",
    "FedlexParseError",
    "ParsedAct",
    "ParsedArticle",
    "StatuteReference",
    "article_doc_id",
    "article_document",
    "article_sort_key",
    "article_text",
    "build_versions_query",
    "expand_article_range",
    "extract_references",
    "find_act",
    "format_reference",
    "import_act",
    "index_mapping",
    "iter_bulk_actions",
    "language_preference",
    "normalize_article",
    "parse_act",
    "parse_reference",
    "resolve_acts",
    "select_current",
    "stale_documents_query",
    "statute_from_source",
]
