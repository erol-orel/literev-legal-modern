"""Django adapters for the statute indexes (``lr_fedlex``).

The framework-free work (Fedlex and silgeneve downloads, parsing, documents,
lookups) lives in ``libs/lr-fedlex``; this module wires it to the app's
Elasticsearch settings for the statute API, the ``import_fedlex``,
``fedlex_status`` and ``import_silgeneve`` commands and the legal research
engine (``get_statute_store`` is the app's ``StatutePort``: federal law
from ``settings.FEDLEX_INDEX`` and Geneva law from ``settings.RSGE_INDEX``,
see ``lr_fedlex.CombinedStatuteStore``).

The catalogue of acts (``lr_fedlex.default_catalogue``) reads the acts in
force from ``settings.FEDLEX_CATALOGUE_PATH`` (written by ``manage.py
build_fedlex_catalogue``) when the file exists, else the packaged
placeholder; :func:`use_catalogue_setting` runs when the app starts.

``settings.FEDLEX_INDEX`` is an alias. The documents live in versioned
indexes (``fedlex_articles-20261201153000``): an incremental import writes
into the index behind the alias, a full rebuild fills a new index and swaps
the alias atomically at the end (when every curated act imported and few
other imports failed, see ``lr_fedlex.rebuild_refusal``), so readers never
see a half-built index; a rebuild that stops keeps its index for
``import_fedlex --recreate --resume``. An index created before aliases were
used (a concrete index named like the alias) is replaced by the first full
rebuild. The alias helpers are shared with the court importer
(``lr_search.aliases``).

A rebuild holds a lock in its index's mapping (``_meta.lr_fedlex_rebuild``:
the run that fills it and when it last said so, :class:`RebuildLock`), so
a second ``--recreate`` neither deletes nor resumes an index another run
is filling; a lock without a heartbeat for :data:`REBUILD_LOCK_TTL` is left
by a run that was killed and no longer counts.

The mapping also records the act/language pairs the imports found not
published on Fedlex (no Akoma Ntoso version), as
``_meta.lr_fedlex_unpublished`` (``{sr: {lang: latest version date}}``), so
``fedlex_status`` tells them from missing ones and ``import_fedlex --stale``
asks again only once Fedlex has a newer version of the act.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import functools

from typing import Any, Mapping, Sequence

from django.conf import settings
from elasticsearch.helpers import bulk

from lr_contracts import StatuteArticle
from lr_fedlex import (
    MAPPING_VERSION,
    ActImport,
    CantonalStatuteStore,
    CatalogueSource,
    CombinedStatuteStore,
    ElasticsearchStatuteStore,
    GenevaStatuteStore,
    article_doc_id,
    find_act,
    geneva_catalogue,
    index_mapping,
    iter_bulk_actions,
    mapping_version,
    stale_delete_refusal,
    stale_documents_query,
    use_catalogue_file,
)
from lr_legal.legal_refs import fedlex_anchor
from lr_search import versioned_index_name

__all__ = [
    "REBUILD_LOCK_TTL",
    "IndexWrite",
    "RebuildLock",
    "create_versioned_index",
    "describe_catalogue",
    "elasticsearch_client",
    "get_statute_store",
    "index_act_import",
    "index_documents",
    "prune_acts",
    "rebuild_lock",
    "release_rebuild_lock",
    "statute_payload",
    "unpublished_versions",
    "use_catalogue_setting",
    "write_rebuild_lock",
    "write_unpublished_versions",
]

#: Time without a heartbeat after which a rebuild lock no longer counts.
REBUILD_LOCK_TTL = dt.timedelta(minutes=15)
_LOCK_KEY = "lr_fedlex_rebuild"
_UNPUBLISHED_KEY = "lr_fedlex_unpublished"


def use_catalogue_setting() -> None:
    """Read the generated acts of the catalogue from
    ``settings.FEDLEX_CATALOGUE_PATH`` (the packaged placeholder while that
    file does not exist; see ``lr_fedlex.use_catalogue_file``)."""
    use_catalogue_file(getattr(settings, "FEDLEX_CATALOGUE_PATH", None))


def describe_catalogue(source: CatalogueSource) -> str:
    """One line on the catalogue in use: its file (or the packaged one), act
    counts, reference date, SHA-256 and, for an unusable file, why."""
    catalogue = source.catalogue
    counts = (
        f"{len(catalogue.generated)} acts in force"
        + (f" on {source.in_force_on}" if source.in_force_on else "")
        + f" beside {len(catalogue.curated)} curated acts"
    )
    sha = f"SHA-256 {source.sha256 or '-'}"
    if not source.packaged:
        return (
            f"Catalogue {source.path} (written {source.modified}): "
            f"{counts}; {sha}."
        )
    packaged = f"Catalogue: the packaged one ({counts}; {sha})"
    if source.error:
        return f"{packaged}; {source.path} is unusable: {source.error}."
    if source.path:
        return (
            f"{packaged}; {source.path} is not built yet "
            "(`manage.py build_fedlex_catalogue`)."
        )
    return f"{packaged}."


@functools.lru_cache(maxsize=4)
def _client(host: str, username: str, password: str, verify: bool) -> Any:
    from elasticsearch import Elasticsearch

    return Elasticsearch(
        [host], basic_auth=(username, password), verify_certs=verify
    )


def elasticsearch_client() -> Any:
    """Elasticsearch client for the app's cluster (``ES_*`` settings).

    One client (and connection pool) is kept per configuration.
    """
    return _client(
        str(getattr(settings, "ES_HOST_URL", "") or ""),
        str(getattr(settings, "ES_USERNAME", "") or ""),
        str(getattr(settings, "ES_PASSWORD", "") or ""),
        bool(getattr(settings, "ES_SSL_CERTS", False)),
    )


def get_statute_store(client: Any | None = None) -> CombinedStatuteStore:
    """``StatutePort`` over the configured statute indexes (aliases):
    federal law (``FEDLEX_INDEX``), Geneva law (``RSGE_INDEX``) and the
    law of the cantons publishing on LexWork (``CANTONAL_INDEX``).

    ``client`` defaults to :func:`elasticsearch_client`; the research runner
    passes the client it shares with the case-law search.
    """
    es = client if client is not None else elasticsearch_client()
    return CombinedStatuteStore(
        ElasticsearchStatuteStore(es, index=settings.FEDLEX_INDEX),
        GenevaStatuteStore(es, index=settings.RSGE_INDEX),
        CantonalStatuteStore(es, index=settings.CANTONAL_INDEX),
    )


def statute_payload(article: StatuteArticle) -> dict[str, Any]:
    """JSON payload of a statute article (``StatuteArticle`` fields).

    ``paragraphs[].letters`` is a list of ``[label, text]`` pairs and
    ``section_path`` a list of titles, outermost first.
    """
    payload = dataclasses.asdict(article)
    payload["paragraphs"] = [
        {
            "number": paragraph.number,
            "text": paragraph.text,
            "letters": [list(letter) for letter in paragraph.letters],
        }
        for paragraph in article.paragraphs
    ]
    payload["section_path"] = list(article.section_path)
    return payload


def _body(response: Any) -> dict[str, Any]:
    body = getattr(response, "body", response)
    return body if isinstance(body, dict) else {}


def _mappings(client: Any, index: str) -> dict[str, Any]:
    entry = _body(client.indices.get_mapping(index=index)).get(index, {})
    mappings = entry.get("mappings") if isinstance(entry, dict) else None
    return mappings if isinstance(mappings, dict) else {}


def index_mapping_version(client: Any, index: str) -> int:
    """``lr_fedlex`` mapping version of ``index`` (0 for older indexes)."""
    return mapping_version(_mappings(client, index))


@dataclasses.dataclass(frozen=True)
class RebuildLock:
    """The run filling a rebuild index and its last heartbeat (UTC)."""

    owner: str
    heartbeat: dt.datetime

    def fresh(self, now: dt.datetime | None = None) -> bool:
        """Whether the run gave a sign of life within the TTL of ``now``
        (the current time by default)."""
        moment = now or dt.datetime.now(dt.UTC)
        return moment - self.heartbeat < REBUILD_LOCK_TTL


def _meta(client: Any, index: str) -> dict[str, Any]:
    meta = _mappings(client, index).get("_meta")
    return dict(meta) if isinstance(meta, dict) else {}


def rebuild_lock(client: Any, index: str) -> RebuildLock | None:
    """The lock in ``index``'s mapping, ``None`` when there is none."""
    lock = _meta(client, index).get(_LOCK_KEY)
    if not isinstance(lock, dict):
        return None
    try:
        heartbeat = dt.datetime.fromisoformat(str(lock.get("heartbeat")))
    except ValueError:
        return None
    if heartbeat.tzinfo is None:
        heartbeat = heartbeat.replace(tzinfo=dt.UTC)
    return RebuildLock(str(lock.get("owner") or ""), heartbeat)


def write_rebuild_lock(
    client: Any, index: str, owner: str, now: dt.datetime | None = None
) -> None:
    """Record ``owner`` as the run filling ``index``, alive at ``now``.

    The other ``_meta`` entries (the mapping version) are kept.
    """
    meta = _meta(client, index)
    moment = now or dt.datetime.now(dt.UTC)
    meta[_LOCK_KEY] = {
        "owner": owner,
        "heartbeat": moment.isoformat(timespec="seconds"),
    }
    client.indices.put_mapping(index=index, meta=meta)


def release_rebuild_lock(client: Any, index: str, owner: str) -> None:
    """Remove the lock of ``index`` when ``owner`` holds it."""
    meta = _meta(client, index)
    lock = meta.get(_LOCK_KEY)
    if isinstance(lock, dict) and lock.get("owner") == owner:
        del meta[_LOCK_KEY]
        client.indices.put_mapping(index=index, meta=meta)


def unpublished_versions(
    client: Any, index: str
) -> dict[tuple[str, str], str]:
    """The act/language pairs recorded as not published on Fedlex.

    ``index`` is an index or an alias (the records of every index behind
    it). Returns ``{(sr, lang): version_date}``, the act's latest version on
    Fedlex when the pair was found without an Akoma Ntoso version.
    """
    pairs: dict[tuple[str, str], str] = {}
    for entry in _body(client.indices.get_mapping(index=index)).values():
        mappings = entry.get("mappings") if isinstance(entry, dict) else None
        meta = mappings.get("_meta") if isinstance(mappings, dict) else None
        record = meta.get(_UNPUBLISHED_KEY) if isinstance(meta, dict) else None
        if not isinstance(record, dict):
            continue
        for sr, languages in record.items():
            if not isinstance(languages, dict):
                continue
            for lang, version_date in languages.items():
                pairs[(str(sr), str(lang))] = str(version_date or "")
    return pairs


def write_unpublished_versions(
    client: Any, index: str, pairs: Mapping[tuple[str, str], str]
) -> None:
    """Record ``pairs`` (see :func:`unpublished_versions`) in the mapping of
    the concrete ``index``, replacing the previous record; the other
    ``_meta`` entries (mapping version, rebuild lock) are kept."""
    meta = _meta(client, index)
    record: dict[str, dict[str, str]] = {}
    for (sr, lang), version_date in sorted(pairs.items()):
        record.setdefault(sr, {})[lang] = version_date
    if record:
        meta[_UNPUBLISHED_KEY] = record
    else:
        meta.pop(_UNPUBLISHED_KEY, None)
    client.indices.put_mapping(index=index, meta=meta)


def create_versioned_index(client: Any, alias: str) -> str:
    """Create an empty index for ``alias`` with the current mapping."""
    name = versioned_index_name(alias)
    mapping = index_mapping()
    client.indices.create(
        index=name,
        settings=mapping["settings"],
        mappings=mapping["mappings"],
    )
    return name


@dataclasses.dataclass(frozen=True)
class IndexWrite:
    """Outcome of writing one act/language import."""

    indexed: int = 0
    deleted: int = 0
    errors: tuple[Any, ...] = ()
    refused: str = ""


def _indexed(client: Any, index: str, sr: str, lang: str) -> tuple[int, str]:
    """Count and newest version of an act's documents in ``lang``."""
    response = _body(
        client.search(
            index=index,
            size=1,
            query=stale_documents_query(sr, lang, ()),
            sort=[{"version_date": {"order": "desc"}}],
            source=["version_date"],
            track_total_hits=True,
        )
    )
    hits = response.get("hits", {})
    total = hits.get("total", {})
    count = int(total.get("value", 0)) if isinstance(total, dict) else 0
    newest = ""
    for hit in hits.get("hits", []):
        newest = str(hit.get("_source", {}).get("version_date") or "")
    return count, newest


def index_act_import(
    client: Any, index: str, result: ActImport, *, fresh: bool = False
) -> IndexWrite:
    """Write one act/language import to ``index`` (see
    :func:`index_documents`)."""
    return index_documents(
        client,
        index,
        sr=result.act.sr,
        lang=result.lang,
        documents=result.documents,
        version_date=result.version_date,
        fresh=fresh,
    )


def index_documents(
    client: Any,
    index: str,
    *,
    sr: str,
    lang: str,
    documents: Sequence[Mapping[str, Any]],
    version_date: str,
    fresh: bool = False,
) -> IndexWrite:
    """Write the ``documents`` of act ``sr`` in ``lang`` to ``index``.

    On an index that already holds the act (``fresh=False``) the write is
    refused when the source returned an older version than the indexed
    one, and the stale articles are not deleted when they are more than a
    few percent of the act (see :func:`lr_fedlex.stale_delete_refusal`).
    Otherwise documents are upserted by their stable id and the act's
    documents in that language that are no longer part of the current
    version are deleted (only when every document was written, so a partial
    failure never removes the previous text). Federal acts
    (:func:`index_act_import`) and Geneva acts (``import_silgeneve``) are
    written alike.
    """
    keep = [
        article_doc_id(doc["sr"], doc["lang"], doc["article"])
        for doc in documents
    ]
    stale_query = stale_documents_query(sr, lang, keep)
    if not fresh:
        count, newest = _indexed(client, index, sr, lang)
        stale = int(
            _body(client.count(index=index, query=stale_query)).get("count", 0)
        )
        refusal = stale_delete_refusal(
            indexed=count,
            stale=stale,
            indexed_version=newest,
            new_version=version_date,
        )
        if refusal:
            return IndexWrite(refused=refusal)
    indexed, errors = bulk(
        client,
        iter_bulk_actions(index, documents),
        chunk_size=500,
        raise_on_error=False,
        max_retries=3,
        request_timeout=120,
    )
    error_list = tuple(errors) if isinstance(errors, list) else ()
    deleted = 0
    if not error_list and not fresh:
        response = client.delete_by_query(
            index=index,
            query=stale_query,
            conflicts="proceed",
            refresh=True,
        )
        deleted = int(_body(response).get("deleted", 0))
    return IndexWrite(indexed=int(indexed), deleted=deleted, errors=error_list)


def prune_acts(client: Any, index: str, srs: list[str]) -> int:
    """Delete every document of the acts ``srs`` from ``index``.

    Used for acts that left the catalogue (repealed since it was
    generated); returns the number of documents deleted.
    """
    if not srs:
        return 0
    response = client.delete_by_query(
        index=index,
        query={"terms": {"sr": list(srs)}},
        conflicts="proceed",
        refresh=True,
    )
    return int(_body(response).get("deleted", 0))


def check_mapping(client: Any, index: str) -> str:
    """Why ``index`` cannot receive documents of the current mapping."""
    version = index_mapping_version(client, index)
    if version != MAPPING_VERSION:
        return (
            f"index '{index}' has mapping version {version}, the code "
            f"expects {MAPPING_VERSION}; rebuild it with "
            "`manage.py import_fedlex --recreate`"
        )
    return ""


def norm_url(code: str, article: str | None, lang: str) -> str | None:
    """The page of an article cited by its act's abbreviation.

    Any federal act in force (the Fedlex catalogue, by abbreviation in any
    language or SR number), at the article's anchor, else any Geneva act
    (the rsGE catalogue), at the act's page; ``None`` for an act neither
    catalogue knows.
    """
    act = find_act(code)
    if act is not None:
        return act.url(lang, fedlex_anchor(article) if article else None)
    local = geneva_catalogue().find(code)
    return local.url if local is not None else None
