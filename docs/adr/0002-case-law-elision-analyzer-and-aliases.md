# ADR 0002 — Elision analyzer on case-law text, every source behind an alias

- **Status:** Proposed
- **Date:** 2026-12-04
- **Deciders:** LiteRev maintainers
- **Supersedes:** —

## Context

The case-law indexes (one per source: the Geneva chambers, the entscheidsuche
courts, `echr`) were created by dynamic mapping, so their text fields used the
`standard` analyzer. It keeps an elided article glued to its word: « l'autorité
» is the single token `l'autorité`, and a search for `autorité` misses every
decision that writes the word only after an article. On the local sample,
`autorité AND expulsion` found 95 decisions out of 347, and
`indemnisation AND acquittement` 276 out of 477 (measurements in
[services/elasticsearch.md](../services/elasticsearch.md#case-law-text-analyzer)).
Project searches (boolean queries) and the research assistant both read these
fields.

An analyzer cannot change on an existing index: the data has to be copied into
a new one. The entscheidsuche courts already live behind aliases over versioned
indexes (`<source>-<timestamp>`, `lr_search.swap_alias`). The Geneva chambers
(restored from a snapshot or loaded by `DataLoader`) and `echr` are concrete
indexes named after the source.

## Decision

1. **One body for every case-law index**, `lr_search.case_law_index_body()`:
   `title`, `descriptors`, `summary` and `document_text` use `case_law_text`
   (standard tokenizer, an `elision` filter with Lucene's French and Italian
   articles, lowercase). No stemming, stop words or ASCII folding. Field names,
   `.keyword` sub-fields and every other field stay as dynamic mapping made
   them. `_meta.lr_case_law_mapping` records the body version, so a rebuild can
   tell stale indexes. Every importer creates new indexes with it.
2. **Every case-law source becomes an alias** over `<source>-<timestamp>`.
   Existing indexes are rebuilt in place with `manage.py reindex_case_law`
   (`_reindex` into a new version, count check, atomic alias swap that deletes
   the old index). The Geneva chambers and `echr` are migrated once with
   `--migrate-concrete-index`.

## Consequences

- French and Italian queries find more decisions and their BM25 scores shift;
  German and English queries are unchanged. Project result sets get larger, and
  research rankings change for French queries.
- Hits report the versioned index name. Code that derives a source from
  `_index` maps `<source>-<digits>` back to the source (research
  `_resolve_source_key`). The Geneva chambers' `collector_name` holds the
  collection code (`ata`, `acjc`), not the source key, so it cannot be the
  fallback for them.
- Snapshots hold versioned indexes and their alias. The auto-restore script
  restores an alias from its versions and fails loudly when the snapshot has
  nothing for a name. A snapshot taken before the migration restores the old
  mapping, so a new snapshot is taken afterwards.
- Settings applied by name (the `es-legal-setup` write block) go through the
  alias to the version it currently names, and are reapplied after a rebuild.
- A rebuild needs disk for a second copy of the index and a maintenance window:
  writes made during the copy are not carried over.
- Reversing the analyzer is another rebuild with a new body version.

## Alternatives considered

- **The `french` / `italian` language analyzers.** They stem and drop stop
  words. The retrieval audit measured stemming worse for ranking, and one index
  holds decisions in several languages, so no single language analyzer fits.
- **A second sub-field (`document_text.elided`)** next to the current one. It
  roughly doubles the size of the largest field, and every query builder
  (projects, research, highlighting) would have to target the new field.
- **Fixing it at query time only.** Impossible: the indexed tokens are
  `l'autorité`, and a bare `autorité` cannot match them without wildcards.
- **Keeping concrete indexes** (delete, recreate under the same name, reindex
  from a temporary copy). Searches would fail or see a partial index during the
  copy, and a failure half-way leaves the source empty. The alias swap never
  shows readers a missing or half-built index.
