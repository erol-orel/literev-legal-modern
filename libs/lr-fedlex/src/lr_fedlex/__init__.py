"""Swiss federal legislation from Fedlex as an article-level statute index.

* :mod:`lr_fedlex.catalogue` - the federal acts in force, with SR number,
  ELI path and abbreviations/titles in fr, de and it: the hand-curated acts
  lawyers use most, then the acts listed from Fedlex.
* :mod:`lr_fedlex.inventory` - list the acts in force from Fedlex into a
  catalogue file, which :func:`use_catalogue_file` makes the catalogue's
  generated part.
* :mod:`lr_fedlex.references` - parse ``art. 429 al. 1 let. c CPP`` and the
  German/Italian forms into structured references.
* :mod:`lr_fedlex.article_citations` - the words of the citations of one
  article, to find the decisions that apply it.
* :mod:`lr_fedlex.client` - find the current consolidated version of an act
  through the Fedlex SPARQL endpoint and download its Akoma Ntoso XML.
* :mod:`lr_fedlex.parser` - split an act into articles and paragraphs.
* :mod:`lr_fedlex.index` / :mod:`lr_fedlex.store` - the ``fedlex_articles``
  Elasticsearch index and the ``StatutePort`` implementation over it.
* :mod:`lr_fedlex.htmlcheck` - repair words the XML glued together using
  the HTML manifestation of the same version.
* :mod:`lr_fedlex.importer` - download, parse and build index documents.
* :mod:`lr_fedlex.status` - indexed versions that expired or will expire.
"""

from .article_citations import (
    CANTONAL_SUFFIXES,
    ArticleCitationForms,
    article_citation_forms,
    article_references,
)
from .articles import (
    FINAL_TITLE,
    article_sort_key,
    expand_article_range,
    normalize_article,
)
from .catalogue import (
    ACT_KINDS,
    CATALOGUE,
    CATALOGUE_RECHECK_S,
    LANGUAGES,
    ActCatalogue,
    CatalogueSource,
    FedlexAct,
    ambiguous_abbreviation,
    catalogue_source,
    default_catalogue,
    find_act,
    load_catalogue,
    use_catalogue_file,
)
from .client import (
    SPARQL_URL,
    FedlexClient,
    FedlexError,
    FedlexManifestation,
    PublishedFormats,
    build_formats_query,
    build_versions_query,
    published_formats,
    select_current,
)
from .htmlcheck import html_article_words, repair_articles
from .importer import ActImport, import_act, rebuild_refusal, resolve_acts
from .index import (
    INDEX_NAME,
    MAPPING_VERSION,
    SYNONYMS,
    act_entry,
    article_doc_id,
    article_document,
    index_mapping,
    iter_bulk_actions,
    mapping_version,
    stale_delete_refusal,
    stale_documents_query,
    statute_from_source,
)
from .inventory import (
    INVENTORY_PAGE,
    MAX_DROP_SHARE,
    VERSION_PREFIXES,
    CatalogueBuild,
    CatalogueRefusal,
    acts_from_rows,
    build_catalogue,
    build_inventory_query,
    build_latest_versions_query,
    catalogue_json,
    catalogue_problems,
    latest_versions,
    list_acts,
    write_catalogue_file,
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
from .status import (
    MAX_PRUNED_ACTS,
    MIN_KEPT,
    IndexedVersion,
    IndexSize,
    article_count,
    index_size,
    indexed_versions,
    obsolete_srs,
    prune_refusal,
    settled_version,
    shrink_refusal,
    version_status,
    versions_by_act,
)
from .store import (
    ACT_KIND_WEIGHTS,
    ElasticsearchStatuteStore,
    StatuteIndexError,
    language_preference,
    search_body,
)

__all__ = [
    "ACT_KINDS",
    "ACT_KIND_WEIGHTS",
    "CANTONAL_SUFFIXES",
    "CATALOGUE",
    "CATALOGUE_RECHECK_S",
    "FINAL_TITLE",
    "INDEX_NAME",
    "INVENTORY_PAGE",
    "LANGUAGES",
    "MAPPING_VERSION",
    "MAX_DROP_SHARE",
    "MAX_PRUNED_ACTS",
    "MIN_KEPT",
    "SPARQL_URL",
    "SYNONYMS",
    "VERSION_PREFIXES",
    "ActCatalogue",
    "ActImport",
    "ArticleCitationForms",
    "CatalogueBuild",
    "CatalogueRefusal",
    "CatalogueSource",
    "ElasticsearchStatuteStore",
    "FedlexAct",
    "FedlexClient",
    "FedlexError",
    "FedlexManifestation",
    "FedlexParseError",
    "IndexSize",
    "IndexedVersion",
    "ParsedAct",
    "ParsedArticle",
    "PublishedFormats",
    "StatuteIndexError",
    "StatuteReference",
    "act_entry",
    "acts_from_rows",
    "ambiguous_abbreviation",
    "article_citation_forms",
    "article_count",
    "article_doc_id",
    "article_document",
    "article_references",
    "article_sort_key",
    "article_text",
    "build_catalogue",
    "build_formats_query",
    "build_inventory_query",
    "build_latest_versions_query",
    "build_versions_query",
    "catalogue_json",
    "catalogue_problems",
    "catalogue_source",
    "default_catalogue",
    "expand_article_range",
    "extract_references",
    "find_act",
    "format_reference",
    "html_article_words",
    "import_act",
    "index_mapping",
    "index_size",
    "indexed_versions",
    "iter_bulk_actions",
    "language_preference",
    "latest_versions",
    "list_acts",
    "load_catalogue",
    "mapping_version",
    "normalize_article",
    "obsolete_srs",
    "parse_act",
    "parse_reference",
    "prune_refusal",
    "published_formats",
    "rebuild_refusal",
    "repair_articles",
    "resolve_acts",
    "search_body",
    "select_current",
    "settled_version",
    "shrink_refusal",
    "stale_delete_refusal",
    "stale_documents_query",
    "statute_from_source",
    "use_catalogue_file",
    "version_status",
    "versions_by_act",
    "write_catalogue_file",
]
