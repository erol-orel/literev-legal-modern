# ADR 0006 — Section RAG on Elasticsearch only; ChromaDB removed

- **Status:** Accepted, then superseded (2027-01-01): decisions are read whole and
  the `<source>_sections` indexes, with their code, are removed
- **Date:** 2026-12-16
- **Deciders:** LiteRev maintainers
- **Supersedes:** — (carries out the "retire Chroma" part of
  [ADR 0001](0001-consolidate-retrieval-and-inference.md))

## Context

The project section RAG read each decision's section chunks from one of two
stores: ChromaDB collections (one per source, on disk under
`$LITEREV_CACHE_DIR/chroma_db`), or the Elasticsearch `<source>_sections`
indexes behind `HYBRID_RETRIEVAL_ENABLED`. Production has run on the
Elasticsearch path since the section indexes of the Geneva chambers were
migrated from Chroma (`embed_sections_to_es`); the research assistant's dense
leg reads the same indexes. Chroma was kept only as the flag's other branch and
as the source of that migration.

The `chromadb` package then carried four security advisories, all in its HTTP
server, with no patched release. The app never ran that server (it used the
embedded `PersistentClient`), but the dependency stayed in every image and kept
the alerts open, along with a dependency tree of its own (onnxruntime,
OpenTelemetry, kubernetes, uvicorn…).

## Decision

Section RAG reads Elasticsearch `<source>_sections` only.

- `chromadb` and `chroma-hnswlib` are no longer dependencies. The Chroma reads
  (`chroma_utils`, the collection fallbacks, the Chroma and SQLite readers of
  `embed_sections_to_es`) and the Chroma-only commands (`run_chromadb_embeddings`,
  `get_record_keys`, makim `federal.embed`, `django.run-embeddings`,
  `django.get-record-keys`) are removed.
- `HYBRID_RETRIEVAL_ENABLED` is removed: there is no other path. So are the
  per-source query engines of the Chroma collections (`SECTION_EMBED_ENGINE`,
  `FEDERAL_EMBED_ENGINE`); `HYBRID_EMBED_ENGINE` is the one engine of the
  section indexes and their queries.
- A single-source project gets the section pipeline when its source's
  `<source>_sections` index exists and holds chunks
  (`es_section_retrieval.has_section_index`); otherwise the generic pipeline,
  as before. `rag_section_status` reports the section indexes.
- `embed_sections_to_es` builds an index from the source's case-law index only
  (the former `--reader es`); the option is gone.
- The section answer prompt and model call live in `libs/section_rag.py`, the
  embedding engines in `libs/embeddings.py`, the shared lazy OpenAI client in
  `libs/openai_client.py`.

## Alternatives rejected

- **Pin `chromadb` and dismiss the alerts.** The vulnerable code is the HTTP
  server, which the app does not start; but the package would stay unpatched in
  every image for a code path production no longer uses.
- **Keep a Chroma reader in `embed_sections_to_es` (SQLite, no client).** It
  only served the one-time migration, which is done; the chamber indexes are in
  Elasticsearch and its snapshots.

## Consequences

- Rebuilding a Geneva chamber's section index can no longer reuse its Chroma
  chunks (single classified sentences): `embed_sections_to_es --recreate` cuts
  the chamber's decisions by their parts instead, as for the federal sources.
  The current chamber indexes keep their migrated chunks until rebuilt; back
  them up in an Elasticsearch snapshot.
- The `$LITEREV_CACHE_DIR/chroma_db` directory on a deployment is no longer
  read and can be archived, then deleted.
- `HYBRID_RETRIEVAL_ENABLED` and `FEDERAL_EMBED_ENGINE` left in a `.env` are
  ignored.
