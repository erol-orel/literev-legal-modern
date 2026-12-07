# Elasticsearch

Elasticsearch stores Swiss legal court decisions and is the primary document source for all downstream processing (NLP classification, clustering, and vector search via ChromaDB).

---

## Cluster Configuration

| Setting | Value |
|---------|-------|
| Nodes | `es-legal-1`, `es-legal-2`, `es-legal-3` (3-node cluster) |
| Port | `9200` |
| Docker Compose | [`containers/compose.elasticsearch.yaml`](../../containers/compose.elasticsearch.yaml) |
| Roles | `master,data,data_hot,ingest,transform`; machine learning off (`xpack.ml.enabled=false`), since no feature uses it |
| Disk watermarks | 75 % / 85 % / 95 % (low, high, flood stage): `reindex_case_law` needs room for a second copy of an index |

Three indices are maintained, one per legal chamber:

| Index | Description |
|-------|-------------|
| `chambre_penale` | Penal court decisions |
| `chambre_civile` | Civil court decisions |
| `chambre_administrative` | Administrative court decisions |

Every other case-law source is one index per court, named after its source key
in the registry [`src/backend/literev/libs/sources.py`](../../src/backend/literev/libs/sources.py):
the federal courts (`bundesgericht`, `atf`, `bundesstrafgericht`, …) and every
cantonal court published on entscheidsuche.ch (`vd_tc`, `ge_tp`, `zh_og`,
`ti_trap`, …). They are filled by `manage.py import_entscheidsuche` (see
[Importing court decisions from entscheidsuche.ch](#importing-court-decisions-from-entscheidsuchech)).

---

## Environment Variables

Stored in `.envs/.elasticsearch.env` (generated from `.envs/.elasticsearch.env.tpl`):

```bash
ES_HOST_URL=http://localhost:9200   # Elasticsearch URL
ES_USERNAME=elastic                  # Basic auth username
ES_PASSWORD=...                      # Basic auth password
ES_SSL_CERTS=False                   # Path to CA cert, or False to disable
ES_INDICES=chambre_penale,chambre_civile,chambre_administrative
```

Additional Django settings in [`src/backend/config/settings/base.py`](../../src/backend/config/settings/base.py):

```python
ES_HOST_URL  = os.environ.get("ES_HOST_URL")
ES_USERNAME  = os.environ.get("ES_USERNAME")
ES_PASSWORD  = os.environ.get("ES_PASSWORD")
ES_SSL_CERTS = os.environ.get("ES_SSL_CERTS", False)
ES_SLICES    = getattr(settings, "ES_SLICES", 1)   # scroll parallelism
```

---

## Raw Document Format

Source documents are JSONL or JSON files exported from the court data provider. Each document uses French field names internally:

| Source field (French) | Indexed as | Description |
|----------------------|------------|-------------|
| `cle_fiche` | `record_key` | Unique document ID — used as the ES `_id` |
| `coll_nom` | `collector_name` | Decision series (`acjc`, `ata`, `parp`…); it decides the chamber source, see [Rebuilding the Geneva chambers](#rebuilding-the-geneva-chambers) |
| `document_text` | `document_text` | Plain text content of the decision |
| `document` | `document` | HTML version of the decision |
| `datedecision` / `dt_decision` | `decision_date` | Date of decision (source: `DD.MM.YYYY`) |
| `procedure` | `procedure_type` | Type of legal procedure |
| `decision` | `decision_type` | Type of decision (e.g., `ACJC/385/2025`) |
| `resume` | `summary` | Summary text |
| `normes` | `standards` | Referenced legal standards |
| `descripteurs` | `descriptors` | Keyword descriptors |
| `parties` | `parties` | Parties involved |
| `recours` | `recours` | Appeals array — each entry contains `chambre`, `date_debut`, `date_fin`, `type_recours`, `ts_creat`, `ts_modif` |
| `importance` | `importance` | Importance level |
| `publieinternet` | `published_internet` | Whether published online |
| `rectification` | `rectification` | Correction flag |

---

## Document Loading Pipeline

The full load is handled by [`scripts/elasticsearch_loader.py`](../../scripts/elasticsearch_loader.py), which contains four cooperating classes:

### DataReader
Reads a JSONL or JSON file line-by-line and yields raw document dicts.

### DataNormalizer
Normalizes date fields from the source format (`DD.MM.YYYY` or `DD/MM/YY HH:MM:SS.ffffff`) to ISO format (`YYYY-MM-DD`).

### DataTranslator
Renames French field names to their English equivalents (see table above).

### DataLoader
Orchestrates the load into Elasticsearch:

```python
DataLoader.load_into_es(
    es_client,
    index_name,
    chamber_filter=None,   # optional: load only one chamber
    op_type="index",       # "index" allows upserts on same record_key
)
```

**What it does:**
1. Creates the index, when it is missing, with the [case-law text analyzer](#case-law-text-analyzer); an existing index keeps its mapping
2. Reads normalized documents via `DataReader`
3. Validates that `record_key` (`cle_fiche`) is present — skips and logs if missing
4. Calls `es_client.index(index=index_name, document=doc, id=record_key, op_type="index")`
5. Tracks and logs created, updated, and failed document counts

An intermediate normalized file `{index_name}_parsed_{TIMESTAMP}.json` is saved alongside the raw file. If it already exists, normalization is skipped (idempotent re-runs).

## Rebuilding the Geneva chambers

`chambre_civile`, `chambre_administrative` and `chambre_penale` are loaded from
one export of the Geneva court's database, `decis_internet.json`: JSON Lines,
one decision per line, with the French fields above. This repository does not
record who produces the export or how often. Its `coll_nom` field names the
decision series, and each chamber source holds these series. The mapping and
the counts are the previous team's, from their last recorded load (issue 408
of the previous repository):

| Source                   | Series (`coll_nom`)                        | Decisions then |
| ------------------------ | ------------------------------------------ | -------------- |
| `chambre_civile`         | acjc, sommaires, cabl, caph, das, dcso     | 24,630         |
| `chambre_administrative` | ata, dccr, cst, atas                       | 52,881         |
| `chambre_penale`         | parp, pcpr                                 | 9,864          |

`atas` (Chambre des assurances sociales) and `cst` (Chambre
constitutionnelle) are the series of the entscheidsuche sources `ge_cj_014`
and `ge_cj_015`, so the same decisions may be in two sources; see
[federal-court-integration.md](../federal-court-integration.md).

To load a new export:

1. Split it by series (absolute paths; in the container, under the mounted
   `/opt/data`):

   ```bash
   makim elasticsearch.split-geneva-export \
       --export /opt/data/json_raw/decis_internet.json \
       --out-dir /opt/data/json_raw/geneva/
   ```

   It writes `chambre_civile.json`, `chambre_administrative.json`,
   `chambre_penale.json` and `unmapped.json`, and prints the count of each
   series. A line that is not a JSON object stops it before anything is
   written. Check `unmapped.json`: a new series needs an entry in
   `GENEVA_CHAMBER_SERIES` (`management/commands/split_geneva_export.py`).

2. Lift the write block that `es-legal-setup` puts on the three sources:

   ```bash
   curl -X PUT "$ES_HOST_URL/chambre_civile/_settings" \
       -H 'Content-Type: application/json' -d '{"index.blocks.write": false}'
   ```

3. Load each file into its source:

   ```bash
   makim elasticsearch.index-json --index-name chambre_civile \
       --raw-json /opt/data/json_raw/geneva/chambre_civile.json \
       --path-json /opt/data/json_raw/geneva/
   ```

   The loader upserts by `record_key` (`cle_fiche`): new decisions are added
   and changed ones replaced, but a decision missing from the export stays in
   the index.

4. Check the counts against the split's, per series:

   ```bash
   curl "$ES_HOST_URL/chambre_civile/_search" -H 'Content-Type: application/json' \
       -d '{"size": 0, "aggs": {"series": {"terms": {"field": "collector_name.keyword", "size": 50}}}}'
   ```

5. Rerun `es-legal-setup` to put the write block back, then take a snapshot.

To drop the decisions an export no longer has, load the file into a new empty
index instead, check it, and point the source's alias at it in one `_aliases`
call that removes the old index (as `reindex_case_law` does,
[ADR 0002](../adr/0002-case-law-elision-analyzer-and-aliases.md)). The RAG
section embeddings only cover the decisions they were built from
([hybrid-retrieval.md](../hybrid-retrieval.md)): a new decision gets no
section context in a project question until it is embedded.

---

## Importing court decisions from entscheidsuche.ch

**Files:** [`src/backend/literev/management/commands/import_entscheidsuche.py`](../../src/backend/literev/management/commands/import_entscheidsuche.py) (paging, full-text downloads, bulk indexing, alias swap), [`src/backend/literev/libs/entscheidsuche.py`](../../src/backend/literev/libs/entscheidsuche.py) (court list, record mapping) and [`src/backend/literev/libs/entscheidsuche_text.py`](../../src/backend/literev/libs/entscheidsuche_text.py) (text extraction and cleaning). Full guide: [federal-court-integration.md](../federal-court-integration.md).

```bash
cd src/backend
python manage.py import_entscheidsuche --source bundesgericht,atf --language fr \
    --query "429 CPP détention indemnité tort moral"     # targeted sample
python manage.py import_entscheidsuche --canton VD,GE --from-date 2020-01-01
python manage.py import_entscheidsuche --all             # every registered court
python manage.py import_entscheidsuche --source zh_og --limit 5 --dry-run
python manage.py import_entscheidsuche --canton VS --recreate-index  # rebuild
```

- **Source:** the public endpoint `https://entscheidsuche.ch/_search_KI.php/elasticsearch` (`POST /_search` only). Scroll is not available there, so the importer pages with `search_after` (sort: score with `--query`, then date, then id) until an empty page, and limits every query to the decision indexes (`_index` prefix `entscheidsuche.v2-`; the endpoint also serves embedding chunks). Pages that time out or lose a decision shard are retried, then fail the court; 429/5xx answers are retried by the HTTP session. Requests are spaced by `--delay` (default 0.2 s) and carry the User-Agent `literev-legal-importer/1.0 (+<ENTSCHEIDSUCHE_CONTACT_URL>)`.
- **Full text:** entscheidsuche cuts the text at 100,000 characters (about 10,800 decisions); the importer downloads those originals (HTML or PDF) and indexes their full text, else the cut text with `truncated: true`.
- **Destination:** one alias per court, named after the source key, over a versioned index `<key>-<timestamp>` (`--index` overrides the name for a single court, but never with another registered source key). Documents are bulk-indexed (`--bulk-size`, default 500) under their `record_key`, so re-runs overwrite instead of duplicating. `--recreate-index` imports into a new version and, only if the court imported without errors, swaps the alias onto it in one atomic `_aliases` call that also deletes the previous versions (`lr_search.swap_alias`); on failure the new index is deleted and the old one stays. It refuses `--query`, `--limit`, `--language` and dates unless `--allow-partial-recreate` is given, and refuses to delete anything but versions of the alias: a concrete index called `<key>` (imported before aliases were used) is replaced only with `--migrate-concrete-index`.
- **Failures:** a failed bulk action is logged and counted, and the run exits non-zero when more actions failed than `--max-failures` (default 0); a court whose import fails is reported and the run continues, then exits non-zero listing the problems.
- **Fields:** the collector fields of [Raw Document Format](#raw-document-format) (`record_key`, `document_text`, `collector_name`, `decision_date`, `decision_type`, `procedure_type`, `descriptors`, `summary`, `standards`, `language`, …) plus `court`, `canton`, `citation`, `url`, `title` (see [legal-research.md](../legal-research.md)), `decision_year`, `truncated` and `scraped_at` (the day entscheidsuche scraped the record). `document` is empty: the plain text is rendered. `decision_date` is set only when the day is known; `decision_year` also when only the year is.
- **Mapping:** each new version is created with `lr_search.case_law_index_body()`: `title`, `descriptors`, `summary` and `document_text` use the [case-law text analyzer](#case-law-text-analyzer). The other fields are dynamic: `decision_date` and `scraped_at` become `date`s, `decision_year` a number, `truncated` a boolean; every other field is `text` with a `.keyword` sub-field, so exact filters use `canton.keyword`, `language.keyword`, `citation.keyword`, `record_key.keyword`.
- **Date filter of searches:** `lr_query.date_range_filter` matches a document whose `decision_date` is in the range or, without `decision_date`, whose `decision_year` is in the range's years or missing, so undated decisions are no longer dropped by date-bounded searches.

Makim wrapper: `makim federal.import` (same options, runs in the app container when `USE_CONTAINER=true`).

---

## Case-law text analyzer

**Files:** [`libs/lr-search/src/lr_search/case_law_mapping.py`](../../libs/lr-search/src/lr_search/case_law_mapping.py) (`case_law_index_body`) and [`src/backend/literev/management/commands/reindex_case_law.py`](../../src/backend/literev/management/commands/reindex_case_law.py).

Every case-law index (the Geneva chambers, the entscheidsuche courts, `echr`) is created by its importer (`import_entscheidsuche`, `import_echr`, `DataLoader.load_into_es`) with `case_law_index_body()`. Its four searched text fields, `title`, `descriptors`, `summary` and `document_text`, use the `case_law_text` analyzer: standard tokenizer, an `elision` filter with Lucene's French and Italian articles (`l`, `d`, `qu`, `jusqu`, `dell`, `all`, `un`, … with a straight or typographic apostrophe, any case), then lowercase. No stemming, stop words or ASCII folding. Field names, the `.keyword` sub-fields and every other field are unchanged, and the index's `_meta.lr_case_law_mapping` records the body version.

Indexes built before by dynamic mapping use the `standard` analyzer, which indexes « l'autorité » as the single token `l'autorité`: a search for `autorité` misses every decision that writes the word only after an article. Measured on reindexed copies of the local development sample (about 3,800 decisions; it holds no Geneva chamber index, so the French figures come from `ge_tp`, the federal courts and the Romandie courts; the Italian row is over every local index):

| Query | Dynamic mapping | `case_law_text` |
| --- | --- | --- |
| `autorité AND expulsion` | 95 | 347 |
| `indemnisation AND acquittement` | 276 | 477 |
| `arresto AND indennità` | 30 | 39 |
| `"droit d'être entendu"` | 303 | 377 |
| `"art. 429 al. 1 let. c CPP"` | 125 | 451 |

German queries, English (`echr`) queries and phrases without an article (`"tort moral"`, `"détention provisoire"`) return the same hits. Numbers such as `10'000` and words such as `aujourd'hui` stay whole. Highlighting still wraps the original form (`<em>l'autorité</em>`), phrase queries keep their positions, and the index size is unchanged. Hit counts and BM25 scores of French and Italian queries rise, so project result sets get larger.

**Rebuilding an existing index.** The analyzer of an existing index cannot change in place. `reindex_case_law` copies the indexes behind each source inside Elasticsearch (`_reindex`, nothing is downloaded again) into a new `<source>-<timestamp>` created with the body (other fields keep the old index's types), checks that the source still names the indexes it copied and that every document arrived, and swaps the alias named after the source onto the copy in one atomic `_aliases` call that also deletes the previous index (`lr_search.swap_alias`). Transient errors while it follows the copy are retried. On any failure, Ctrl-C included, it cancels the copy task, waits for it to stop, then deletes the new index, so no orphan index is left; if the task cannot be stopped it keeps the new index and prints the `_tasks/<id>/_cancel` call and the index to delete. Sources already on the current version are skipped (`--force` rebuilds them anyway).

```bash
cd src/backend
python manage.py reindex_case_law --all --dry-run          # plan, and which sources need the flag
python manage.py reindex_case_law \
    --source chambre_penale,chambre_civile,chambre_administrative,echr \
    --migrate-concrete-index                               # concrete indexes
python manage.py reindex_case_law --all --migrate-concrete-index
```

- `--migrate-concrete-index` is required for a concrete index named like the source (the Geneva chambers restored from a snapshot or loaded by `DataLoader`, `echr`, and courts imported before aliases were used); without it the command refuses before copying anything. `--dry-run` lists those sources as "would be refused" instead of failing.
- Run it in a maintenance window per source. Writes made into a source during its copy are not carried over: new documents make the count check fail (the source is left unchanged), but updates to existing documents are lost silently. Pause imports into the source, and expect a project that is scrolling the old index at the swap to fail. An import that swaps the alias during the copy wins: the command then leaves the source alone.
- It needs free disk for a second copy of the index being rebuilt.
- A court re-imported with `import_entscheidsuche --recreate-index` already gets the new mapping and needs no rebuild.
- After the migration the Geneva chambers and `echr` are aliases over `<source>-<timestamp>`. Hits report the versioned index name; the research assistant maps it back to the source (`libs/research/case_law.py`). The write block `es-legal-setup` puts on the Geneva chambers goes through the alias to the version it names, so rerun it after the rebuild. Take a new snapshot afterwards: a restore from an older snapshot brings back the dynamic mapping (see [Snapshot & Restore](#snapshot--restore)).

Makim wrapper: `makim django.reindex-case-law --all --migrate-concrete-index` (also `--source`, `--force`, `--dry-run`).

---

## Makim Tasks

Defined in [`.makim.yaml`](../.makim.yaml):

```bash
# Load a raw JSON/JSONL file into an Elasticsearch index
makim elasticsearch.index-json \
    --index-name chambre_penale \
    --raw-json /opt/data/json_raw/output.json \
    --path-json /opt/data/json_raw/

# Split the Geneva export into one file per chamber source
makim elasticsearch.split-geneva-export \
    --export /opt/data/json_raw/decis_internet.json \
    --out-dir /opt/data/json_raw/geneva/

# Count documents in an index
makim elasticsearch.count-docs-in-index --index-name chambre_penale

# Fetch documents from ES, create a Project record, and launch Celery processing
makim elasticsearch.process-documents
```

---

## Querying from the Application

**File:** [`src/backend/literev/libs/collectors.py`](../../src/backend/literev/libs/collectors.py) — `ElasticSearchCollector`

```python
collector = ElasticSearchCollector(index_name="chambre_penale")

# Boolean query with date range — returns list[MetaData]
docs = collector.collect_documents(
    search_query="droit de propriété AND voisinage",
    date_begin="2020-01-01",
    date_end="2024-12-31",
)

# All documents — no filtering
all_docs = collector.collect_all_documents()

# Document count
n = collector.count_all_documents()
```

Uses the ES **Scroll API** (page size 1000, 15-minute timeout). `ES_SLICES` controls parallel scroll shards.

Each result is a `MetaData` dataclass with fields: `doc_id`, `chamber`, `document_text`, `document_html_text`, `procedure_type`, `decision_type`, `decision_date`, `descriptors`, `summary`, `standards`, `result`, `es_score`, `record_key`.

Boolean queries are translated to ES DSL by `process_search_query_elasticsearch()` in [`src/backend/literev/libs/parsing.py`](../../src/backend/literev/libs/parsing.py).

---

## Snapshot & Restore

**File:** [`containers/elasticsearch_restore/restore_if_missing.py`](../../containers/elasticsearch_restore/restore_if_missing.py)

On container startup:
1. Checks which configured indices are missing (a name is missing when neither an index nor an alias has it)
2. Registers the snapshot repository from the mounted snapshots volume
3. Restores missing indices from the latest available snapshot. A name is restored from the index of that name or, once the source is an alias (after `reindex_case_law` or `import_entscheidsuche --recreate-index`), from its versions `<name>-<digits>` in the snapshot, together with the alias. A name the snapshot holds nothing for makes the script exit with an error instead of reporting success
4. Optionally notifies via Discord webhook (`DISCORD_WEBHOOK_URL`)

---

## Data Flow

```
Raw JSONL / JSON file
        │
        ▼
scripts/elasticsearch_loader.py
  ├── DataReader      — parse file line-by-line
  ├── DataNormalizer  — DD.MM.YYYY → YYYY-MM-DD
  ├── DataTranslator  — French field names → English
  └── DataLoader      — es.index(id=record_key, op_type="index")
        │
        ▼
Elasticsearch Index
(chambre_penale | chambre_civile | chambre_administrative)
        │
        ▼
ElasticSearchCollector  (src/backend/literev/libs/collectors.py)
  └── collect_documents() — Scroll API, boolean DSL
        │
        ▼
Django Document model (PostgreSQL) + downstream NLP pipeline
(sentence splitting → classification → ChromaDB embeddings)
See: pipeline.md
```
