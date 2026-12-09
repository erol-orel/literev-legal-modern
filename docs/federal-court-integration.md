# Swiss federal and cantonal courts (entscheidsuche.ch, DE / FR / IT)

This guide explains how Swiss court decisions — the federal courts and every
cantonal court published on [entscheidsuche.ch](https://entscheidsuche.ch) —
become searchable sources in `literev-legal`: the source registry, the importer,
the document schema and the court list. The published practice of federal and
cantonal authorities and the Swiss sports tribunals, which are not courts, are
imported the same way as sources of their own levels (§4).

> **Language note.** Swiss courts publish in **German, French and Italian** —
> not English. "Native language" here means DE/FR/IT. Optional English
> machine-translation is a separate, additive feature.

---

## 1. How a "source" works

A _source_ is **one Elasticsearch index** (or an alias pointing to one), named
after the source key. The single list of sources is the registry
[`src/backend/literev/libs/sources.py`](../src/backend/literev/libs/sources.py)
(`SOURCES`: key, French label, level `federal` / `cantonal` / `international`
for the courts or `administrative` / `arbitration` for the bodies that are not
courts, canton, `section_rag`). Everything else derives from it:

- `literev.libs.search` — `SEARCH_SOURCE_OPTIONS` / `SEARCH_SOURCE_VALUES` (the
  validation gate) and `get_search_source_options()`, which Django passes to the
  React search page as `search.sources` (`value`, `label`, `level`, `canton`,
  `available`). `available` says whether the source's index or alias exists in
  this deployment's Elasticsearch (index list cached 5 minutes; when
  Elasticsearch cannot be asked every source is reported available, and the
  failure is remembered for 30 seconds).
- The search page offers the available sources in a searchable picker grouped
  into federal courts, cantonal courts by canton, international courts and then,
  apart, "Administrative practice" (authorities) and "Arbitration", each
  group with a tri-state "select all" box; the filter matches the court label,
  the key and the canton's French, German, Italian and Romansh names ("Basel",
  "Genf", "Wallis", "Grigioni"…). Sources that are not imported are hidden, with
  a count. Nothing is pre-selected: a project searches only the courts the
  lawyer chose. The preview and the confirmation warn when more than 5,000
  decisions match.
- `literev.libs.entscheidsuche` — `FEDERAL_COURTS` / `CANTONAL_COURTS` /
  `ADMINISTRATIVE_BODIES` / `ARBITRAL_TRIBUNALS`: which entscheidsuche records
  make up each source (§4).
- The research assistant (see [legal-research.md](legal-research.md)) reads
  `level` and `canton` to group decisions in the memo.

At search time, `literev.tasks.back_get_documents` loops over
`project.selected_indices` and runs one `ElasticSearchCollector(index_name)` per
index (`src/backend/literev/libs/collectors.py`), mapping each ES hit into a
per-project `Document` row (`src/backend/literev/libs/pipeline.py`
`create_document_db`).

**Date filter of project searches.** `lr_query.date_range_filter` keeps a
decision when its `decision_date` lies in the range, or — when it has no
`decision_date` — when its `decision_year` lies in the range's years or is
unknown too. Before, every search silently dropped undated decisions (all of
Appenzell Ausserrhoden's, hundreds of Basel-Stadt and Graubünden ones); now they
are found, at the cost of undated decisions showing up in date-bounded searches.
This applies to every source, the Geneva chambers included. The project's
**Decision Year** refinement agrees (`select_functions.get_documents_by_year_range`):
a document without `decision_date` matches every year range, and excluding a
range does not drop it. `Document` stores no `decision_year`, so a year-only
decision counts as undated there, whatever the range.

Per-chamber RAG additionally maps the source string to a ChromaDB collection in
`src/backend/literev/libs/chroma_utils.py` (`CHAMBER_COLLECTION_FALLBACKS`).
Only the sources registered before the full cantonal coverage keep
`section_rag=True` (Geneva chambers, the five original federal courts and the
nine original cantonal courts); every source added since uses the generic RAG
pipeline until its section embeddings are built and `section_rag` is switched
on.

---

## 2. Prerequisites

| Prerequisite                                                                  | Why                                                                                                                       | Where                                                                             |
| ----------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| Outbound HTTPS to `entscheidsuche.ch`                                         | The importer reads the public search endpoint and downloads originals (§3).                                               | —                                                                                 |
| Elasticsearch                                                                 | Destination of the imported decisions.                                                                                    | `ES_HOST_URL`, `ES_USERNAME`, `ES_PASSWORD`, `ES_SSL_CERTS` in `settings/base.py` |
| **`OPENAI_API_KEY`**                                                          | Embeddings (`text-embedding-3-large`) + RAG answers (`CHAT_MODEL`). The model is already multilingual — no swap needed. | `settings/base.py`; read lazily by `chroma_utils` / `lr_legal`                    |
| **spaCy models** `de_core_news_sm`, `it_core_news_sm` (and `fr_core_news_sm`) | Lemmatisation for clustering preprocessing per language.                                                                  | installed in the conda/pip environment                                            |
| `lingua-language-detector`, `rapidfuzz`, `pypdf`                              | Language re-detection, abstract comparison, text of PDF originals (§3).                                                   | app dependencies (`pyproject.toml`)                                               |
| `ENTSCHEIDSUCHE_CONTACT_URL` (optional)                                       | Contact URL in the importer's User-Agent for long crawls.                                                                 | `settings/base.py`, `.env`                                                        |

entscheidsuche.ch is a non-profit open-data portal; confirm licensing and
attribution for your deployment before ingesting.

---

## 3. Importing: `manage.py import_entscheidsuche`

### The entscheidsuche endpoint

The importer reads `https://entscheidsuche.ch/_search_KI.php/elasticsearch`
(`--source-url`), the Elasticsearch 8 proxy behind the entscheidsuche.ch search
box. It only accepts `POST /_search`: there is no scroll (the `scroll` parameter
is ignored and no `_scroll_id` comes back), so pages are fetched with
`search_after` on a stable sort (date, then id; best matches first with
`--query`). The same endpoint serves about 5 million embedding chunks besides
the ~800,000 decisions, so every query is limited to the decision indexes with
`{"prefix": {"_index": "entscheidsuche.v2-"}}` (`--index-prefix`). The former
`https://entscheidsuche.pansoft.de:9200` cluster is not reachable on port 443
and is no longer used; `search_after` is the single code path, and it also works
against a plain Elasticsearch given with `--source-url` (pass
`--index-prefix ''` if its index names differ).

Every page is checked: an error answer fails the court at once; a page that
timed out or lost a shard of a decision index (`_shards.failures` on an
`entscheidsuche.v2-` index) is retried twice with back-off, then fails the court
(failures of embedding indexes are ignored). A hit without sort values fails the
court. Paging stops only on an empty page, and a warning is printed when fewer
decisions arrived than the endpoint reported. HTTP 429 and 5xx are retried by
the HTTP session. Requests are spaced by `--delay` seconds (default 0.2) and
identify themselves as `literev-legal-importer/1.0`, followed by
`(+<ENTSCHEIDSUCHE_CONTACT_URL>)` when that setting is set.

### Selecting courts

| Option                     | Effect                                                                               |
| -------------------------- | ------------------------------------------------------------------------------------ |
| _(none)_                   | The Federal Supreme Court (`bundesgericht`).                                         |
| `--source KEY[,KEY…]`      | These sources, in this order (repeatable).                                           |
| `--canton XX[,XX…]`        | Every registered court and authority of these cantons (`CH` = federal).              |
| `--level LEVEL`            | Every registered source of that level: `federal`, `cantonal`, `administrative`, `arbitration`. |
| `--all`                    | Every registered source (narrowed by `--canton` / `--level` when given).             |
| `--index NAME`             | Write into another index than the source key (one court only, e.g. a scratch index). |

Each court is imported into the index named after its source key.

### Filtering

| Option                      | Effect                                                                                                                                                                                                                                                                                                                                   |
| --------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--language de/fr/it`       | Only decisions in that language. Records whose recorded language is not de/fr/it are fetched too, their language is re-detected from the text, and only the requested language is kept.                                                                                                                                                  |
| `--query TEXT`              | Full-text filter (Elasticsearch `simple_query_string`, all words required, `"phrase"`, `\|` for OR, `-` to exclude) over the same fields and boosts as the entscheidsuche search box; the best matches are imported first.                                                                                                               |
| `--from-date` / `--to-date` | Decision date range (`YYYY-MM-DD`, inclusive). Upstream is asked for whole years up to the next 1 January plus the undated records (year-only dates are stored as 1 January upstream: an ATF decided in June 2017 is dated 2017-01-01), then each decision is kept on the date read from it, or on its year when only the year is known. |
| `--limit N`                 | At most N documents per court (0 or more).                                                                                                                                                                                                                                                                                               |

### Writing

Documents are written with the Elasticsearch `_bulk` helper (`--bulk-size`,
default 500) under their `record_key`, so a re-run overwrites rather than
duplicates. A failed bulk action (e.g. a mapping conflict) is logged and
counted; the run exits with an error when more actions failed than
`--max-failures` (default 0) allows. A court whose import fails (endpoint or
Elasticsearch error) is reported and the run continues with the next court, then
exits with an error listing the problems. `--dry-run` maps and counts without
writing and prints the first three documents. One summary line is printed per
court:

```
vd_tc: 566 matching, imported 566 (skipped 0 without text, 0 in another language, 0 outside the dates).
```

Every index the importer creates is a version `<key>-<UTC timestamp>` behind
the alias `<key>`: the first import of a court fills such an index and points
the alias at it; later imports without `--recreate-index` write through the
alias. The importer never creates a concrete index called `<key>`.

**`--recreate-index`** rebuilds a court without a gap and without risk: the
decisions go into a new version, and only when the court imported without
errors (within `--max-failures`), imported something and listed as many records
as entscheidsuche counted (a listing that ends early is a glitch, not the end of
the court), one atomic `_aliases` call points the alias at it and deletes the
previous versions. On any failure the new index is deleted and the old one is
left untouched. Because it replaces the whole index, it refuses `--query`,
`--limit`, `--language` and the dates unless `--allow-partial-recreate` says
that a subset is intended (as for the local samples). The new version keeps the
state of the scheduled update (its mark, records to read again and baseline
day), and an import of the whole court that listed and wrote every record
records it as that update's baseline
([Keeping the sources current](#keeping-the-sources-current-managepy-update_entscheidsuche));
a partial rebuild starts without that state.

The swap (`lr_search.swap_alias`, shared with the Fedlex statute importer) only
deletes versions of the alias. Before fetching anything, the importer refuses a
rebuild when the alias also points to another index, or when `<key>` is a
concrete index — typically one imported before aliases were used. If that index
holds this court's decisions, `--migrate-concrete-index` lets the rebuild
replace it (it is deleted in the same atomic call); the flag never applies to an
`--index` other than the court's own source key. `--index` cannot name another
registered source (`--source zh_og --index chambre_penale` is refused), so a
typo cannot write into, or delete, an index this tool cannot rebuild.

### Full text of long decisions

entscheidsuche cuts `attachment.content` at 100,000 characters: 10,765 decisions
are cut (`content_length` 100,000; 1,725 at the Zurich Obergericht, 1,099 at the
Vaud Tribunal cantonal, 992 at the Federal Administrative Court, 214 at the
Federal Supreme Court…), e.g. 6B_333/2025 stops at 99,992 characters, before its
operative part. For those the importer downloads the original
(`attachment.content_url`; 8,485 PDF, 2,280 HTML) and extracts its text — HTML
with the standard library parser, PDF with `pypdf` — and indexes the full text
when it is longer than the cut one. When the download or the extraction fails,
the cut text is indexed with `truncated: true` and the summary line counts it
("full text downloaded for N, M left truncated"). Scanned PDFs without a text
layer stay truncated. The URL comes from the upstream record, so only `https`
URLs on `entscheidsuche.ch` and `www.entscheidsuche.ch` (default port, no
credentials) are fetched — the only hosts found in a sample of every court's
records — and redirects are followed by hand, at most three and only within the
same host; any other URL leaves the decision truncated.

### Examples

```bash
cd src/backend
# Preview 5 French Federal Supreme Court decisions
python manage.py import_entscheidsuche --language fr --limit 5 --dry-run
# Targeted French sample from four courts
python manage.py import_entscheidsuche --source bundesgericht,atf,ge_tp,vd_tc \
    --language fr --query "429 CPP détention indemnité tort moral"
# Every court of Vaud and Geneva since 2020
python manage.py import_entscheidsuche --canton VD,GE --from-date 2020-01-01
# Rebuild Valais from scratch (alias swap); the first rebuild of an index
# imported before aliases were used also needs --migrate-concrete-index
python manage.py import_entscheidsuche --canton VS --recreate-index
# The authorities' practice, then the sports tribunals (§4)
python manage.py import_entscheidsuche --level administrative
python manage.py import_entscheidsuche --level arbitration
# Everything (about 800,000 decisions)
python manage.py import_entscheidsuche --all
```

`--canton CH` and `--canton AG` (or any canton with a registered authority)
import that canton's authorities with its courts; add `--level cantonal` (or
`federal`) to import only the courts.

The makim wrapper takes the same options
(`makim federal.import --source atf --language fr --query "429 CPP"`,
`--canton`, `--level`, `--all`, `--from-date`, `--to-date`, `--limit`,
`--max-failures`, `--recreate-index`, `--migrate-concrete-index`, `--dry-run`)
and runs the command in the
app container when `USE_CONTAINER=true`
([`scripts/import_entscheidsuche.sh`](../scripts/import_entscheidsuche.sh)).

### Keeping the sources current: `manage.py update_entscheidsuche`

An imported source is kept current by reading what entscheidsuche scraped since
its last update, not by importing a date range again.
`update_entscheidsuche` takes the importer's selection (`--source`, `--canton`,
`--level`, `--all`; one of them is required) and, per source, lists the records
scraped since the source's high-water mark, downloads only those its index
lacks, and writes them like the importer
([`update_entscheidsuche.py`](../src/backend/literev/management/commands/update_entscheidsuche.py),
on the helpers of
[`entscheidsuche_update.py`](../src/backend/literev/libs/entscheidsuche_update.py),
shared with the Geneva chambers' `update_geneva_chambers`).

**The high-water mark, per source.** A run reads the records scraped on or
after `--since`, by default the source's mark less `--overlap-days` (14). The
mark is kept in the source's own index, in the mapping's `_meta`
(`lr_entscheidsuche_update`), so it survives restarts, container rebuilds and
snapshot restores:

- `scraped_through`: the newest real scrape date a run listed from its default
  start or an earlier one. It never moves back, and nothing else moves it: not
  a run with a later `--since` (it says so: `--since is after the default
start …: the mark stays where it was.`), nor a run stopped by `--limit`, nor
  the importer writing recent decisions. It moves a source forward when a
  week's records were all indexed already: entscheidsuche re-scrapes whole
  courts in waves (40,814, 15,562, 41,856, 97,793 and 12,641 records in five
  recent weeks), and without it every run would list such a wave again.
- **Seed.** The first run on an index (no mark yet) takes the newest real
  `scraped_at` the index holds (what the importer read) and keeps it as the
  mark at once, so a later write cannot move it. With no real scrape date at
  all, the newest decision stands in for the start (a decision is scraped
  after it is taken) and no mark is kept until a real scrape date is listed;
  an index holding no dated decision fails the source with a message asking
  for `--since`.
- `retries`: the records a run could not write (rejected by Elasticsearch,
  or listed but not returned when read by id), by id, each with the number of
  runs that failed it and its scrape date. The next runs read them by id first
  (`terms` on `id` within the court), whatever the listing window: the window
  never widens for them, and a record of 2001 does not make every run list 25
  years of a court. A record failing in its first run and in three retries is
  given up: the run names it (`Given up after 3 more runs, no longer read
  again nor counted: …`) with the way to read it again once the cause is fixed
  (`--forget-retries`, then `--since` its oldest real scrape date; when none
  has one, the output says so and names no date), and it no longer counts
  toward the exit status nor is read when a later listing holds it again
  (`N given-up record(s) listed again and passed over`). The importer keeps
  the documents it had rejected here too (a rebuild swapped in under
  `--max-failures`: the mark it carries vouches for records the new index
  lacks).
- `given_up`: the latest 20 records given up, with the day. A record leaves
  the list when a listing holds it with a real scrape date after that day
  (scraped again, perhaps corrected upstream: it is read again), or when the
  index holds it whole (an import wrote it).
- `dropped_since` / `dropped_decided_since`: the floor. At most 100 records are
  kept by id: more failures in one run point at a cause (a mapping conflict,
  an outage), not at records to chase one by one. The others are listed again
  by date instead: the listing and the decided window start no later than
  their oldest real scrape date (`dropped_since`), and the decided window no
  later than the oldest decision date of those without one
  (`dropped_decided_since`; placeholder, missing or future scrape dates are no
  dates). The mark moves on meanwhile: the floor, not the mark, holds them,
  since the decided window follows the newest decision. A complete run from
  the floor that leaves none over lifts it (`The failed records behind the
  floor (…) were read: the floor is lifted.`); a record with neither date is
  named (`only a baseline run lists them again`), never given a made-up date.
- `baseline_completed`: the day a run listing every record (`--since
2023-01-01`) finished: not stopped by `--limit` or an error, its listing
  complete, no failure beyond the records kept to read again. An import of a
  whole court into a new index that listed and wrote every record records it
  too. An interrupted baseline (or a short listing or read) leaves it unset,
  and every run's summary names the sources still without one
  (`N source(s) without a completed baseline run …`).
- `recorded_at`: when the state last changed.

The placeholder scrape date `2023-01-01` never counts as a scrape date: not for
the seed, not for the mark. The state is read and written on the one index
behind the source's alias, beside the case-law mapping version
(`lr_case_law_mapping`) Elasticsearch would otherwise drop, since it replaces
`_meta` whole; an alias over two indexes fails the source.

`update_entscheidsuche --source S --forget-retries` clears a source's records
to read again, its given-up list and its floor by hand, keeping the mark and
the baseline day (with `--dry-run`: what it would clear); a run with `--since`
then reads the records again.

**One run at a time.** Two runs at once would each write back the records to
read again as they read them at their start, the later one dropping what the
other added. Every run that writes (an update, a baseline, `--since`,
`--forget-retries`) takes an exclusive `flock` on
`$LITEREV_CACHE_DIR/locks/update_entscheidsuche.lock` without waiting; while
another run holds it, the command exits non-zero at once, before asking
entscheidsuche or Elasticsearch anything:

```
CommandError: another update_entscheidsuche run holds the lock /opt/data/literev/cache/locks/update_entscheidsuche.lock (pid 4242, since 2026-12-09T05:13:00+00:00): nothing was read or written; run again once it has finished.
```

The kernel releases the lock when the run ends, however it ends (the file stays,
emptied). A dry run writes nothing and reads without the lock, beside a running
update. The lock covers runs that share `LITEREV_CACHE_DIR` (the app and Celery
containers of one deployment mount the same volume), so a `LITEREV_CACHE_DIR`
that is not an absolute path (an empty `LITEREV_CACHE_DIR=` line in `.env`
reads as the working directory) stops the run before anything is read; as a
second guard, every
save reads `_meta` again first and keeps the records to read again and the
given-up records the run did not touch, the later mark and the earlier floor.
The cron line's own `flock -n` only skips a cron run while the previous one is
still going.

**Rebuilds keep the state.** `reindex_case_law` and
`import_entscheidsuche --recreate-index` create the new index with the old
index's `lr_entscheidsuche_update`, read before the copy starts (it claims no
more than the copy holds). The importer's rebuild of a whole court is swapped
in only when its listing reached the count entscheidsuche gave; when it also
wrote every record, it records `baseline_completed` and clears the records to
read again (it read them all). A rebuild of a subset
(`--allow-partial-recreate`) starts without state: its index holds what the
operator chose, not what the mark vouches for, and its first update seeds from
its documents as after a first import.

**The first run on a deployment.** The seed trusts the importer: a source an
import touched recently (the former Monday cron
`import_entscheidsuche --canton GE --from-date "-90 days"` wrote recent Geneva
decisions with this week's scrape date) would start three weeks back and miss
what was published late before it. Run the update once over everything, which
lists every record (about 900 light requests), downloads what the indexes lack
and, once more, the originals of the texts the imports left cut (about 10,000,
one request each, at most three tries in all), and records a sound mark for
every source: about 1.5 hours at the default delay, more where indexes lack
many records. Each source records `baseline_completed` when its own run
finishes; an interrupted baseline (Ctrl-C, a lost connection, `--limit`)
leaves the sources it did not finish without it, named in the summary: run
the same command again, it resumes (what was written is held and skipped).

```bash
python manage.py update_entscheidsuche --all --dry-run --since 2023-01-01   # what it would read
python manage.py update_entscheidsuche --all --since 2023-01-01
```

A `--since` at or before the default start records the mark like a default
run; only a later one leaves it.

**Why a decision published late is not missed.** `scrapedate` is the day
entscheidsuche found the record, not the day it was decided: a judgment taken in
March and published by the court in October is scraped in October, after the
mark, and the next run lists it. Reading by decision date (the former
`import_entscheidsuche --from-date "-90 days"` cron) loses it as soon as its
date leaves the window. The 14-day overlap reads again the two weeks before the
mark, for a record that reaches the proxy's index days after the scrape date it
carries; records already held cost a line of a listing, not a download. A second
window covers the 44 % of records entscheidsuche stamps with the placeholder
scrape date `2023-01-01` (356,865 of 805,147 in December 2026; scrapers that set
none): every record decided since the source's newest decision, less the same
overlap, is listed too, whatever its scrape date. A source whose records all
carry the placeholder (`lu_rr`) is read by that window alone and lists only its
recent decisions. What neither window sees is a record published late _and_
stamped with the placeholder: an occasional
`update_entscheidsuche --all --since 2023-01-01` (the baseline run above) lists
every record again and downloads only what is missing.

**Listing, then reading.**

1. **Listing.** One request per 1,000 records returns only their `id`,
   `scrapedate` and `date` (sorted by scrape date, then id, read with
   `search_after`); a page shorter than the count is recognised as the last,
   so a source with fewer than 1,000 records in the window costs one request.
   A listing that ends before the count (an empty page too early: an
   upstream glitch, not the end) leaves the mark where it was and fails the
   source (`the listing ended after N of the M records entscheidsuche
counted`), as `--limit` leaves it; what it read is written.
2. **Comparing.** Each page's ids are looked up in the source's index (one
   `ids` query, which must answer from every shard: a partial answer fails the
   source rather than take held records for new ones): a record the index
   lacks is read (_new_); one held with `truncated: true` is read again to
   complete its text when its original is due (_truncated_, below); any other
   held record is skipped, even when entscheidsuche scraped it again, unless
   `--refresh-rescraped` (_rescraped_: after an upstream correction, for
   example; a wave then downloads in full).
3. **Reading.** The records to write are fetched by id, 100 per request
   (`--batch-size`), each read paging on its own count (an id listed twice
   in a run is read once and written once, from its newest scrape), and mapped
   with `map_hit` as the
   importer maps them (same fields, same `record_key`, `collector_name` the
   source key). A text cut at 100,000 characters is completed from the
   original as in [Full text of long decisions](#full-text-of-long-decisions).
   A cut text never replaces a full text the index holds (a re-scraped record
   whose original fails is left as indexed: « kept with their indexed full
   text »).
4. **Cut texts.** A document written with a cut text carries
   `full_text_attempts` and `full_text_attempted` (the day). Its original is
   downloaded again only when the record is listed again, at most every 28
   days, and three times in all (an import that left no count counts as one):
   a scanned PDF without a text layer never downloads, and a dormant court's
   records stay in the decision window week after week.
5. **Writing.** Through the source's alias, with `require_alias`: an alias a
   rebuild (`--recreate-index`, `reindex_case_law`) swaps during the run is
   written into, and one it removes refuses the documents instead of being
   created as a dynamic index; the source then fails and its state is left as
   it was. An index imported before aliases were used is written by its name.
   The alias must point at one index whose mapping keeps `record_key` a
   string; documents are written under `record_key`, so a document is
   overwritten, never duplicated; a write block on the index is lifted for
   the writing and put back afterwards, also on failure. Copies of one
   decision in two sources (an ATF and its Federal Court docket, `ge_cj_014`
   and `chambre_administrative`) are left as they are and merged at read time
   ([Duplicates across sources](#duplicates-across-sources)).

**Never creates an index.** A selected source without an index or alias is
skipped with a line saying so (`zh_sr: skipped, no index; import it first with
import_entscheidsuche --source zh_sr.`), and nothing is asked of entscheidsuche
for it. The Geneva chambers (`chambre_*`) are refused: they are updated by
`update_geneva_chambers` ([geneva-corpus.md](geneva-corpus.md)).

**Polite.** entscheidsuche is a volunteer service. Every request of a run
(listing, reading and original downloads, across all sources) waits for one
pace, `--delay` seconds (0.5; the importer's default is 0.2, but nobody waits
on a scheduled run), and goes through the importer's session: the
`literev-legal-importer/1.0` User-Agent (with `ENTSCHEIDSUCHE_CONTACT_URL`),
retries of HTTP 429 and 5xx with back-off. After three sources in a row fail
upstream, the run stops rather than try the others (a skipped source, which
asks nothing, does not break the count).

**Resumable.** Records are read oldest scraped first, and the mark moves only
at the end of a run, so an interrupted run (or one stopped by `--limit`) is
resumed by running it again: what it wrote is held and skipped, the rest is
read. Records that failed are read again by id. A run that fails before its
save (entscheidsuche or the index unreachable) changes no state: no retry is
spent. A read by id that ends with an empty page before the count
entscheidsuche gave is an upstream glitch, like a short listing: the source
fails (`N read(s) by id ended before the count entscheidsuche gave …`), the
mark stays, and its records are kept to read by id next run without a failed
run counted (`runs: 0`).

**Output and exit status.** One line per source, then a summary with the number
of requests made:

```
bundesgericht: since 2026-11-18, decided since 2026-11-20: 412 listed, 371 already indexed; 41 new, 0 updated, 0 skipped without text, full text downloaded for 1, 0 left truncated, 0 failed.
vd_tc: since 2026-11-16, decided since 2026-11-12: 96 listed, 96 already indexed; 0 new, 0 updated, 0 skipped without text, 0 failed.
116 source(s): 114 checked, 2 skipped (no index), 0 failed; 1032 new, 3 updated, 4 skipped without text, 0 failed; 183 requests to entscheidsuche, 3917 records received.
```

A source with failures adds `, N listed but not returned` and a line
`N record(s) that failed (rejected or not returned) are read again by id next
run.`; the next run says what became of them (`N record(s) that failed before:
X now indexed, Y failed again.`) and names those it gives up. One with cut
texts not due adds how many. `--dry-run` lists and compares only: per source,
how many records are listed, already indexed and would be read, and why
(`would read 41 (41 new)`, `retried` for a record read again by id), with the
first three record keys; it writes nothing, not even the seed. The command
exits with an error when failed sources, short listings or reads, rejected
documents and records listed but not returned together exceed `--max-failures`
(default 0; a record given up after its last retry is not counted), or when the
run stopped because entscheidsuche kept failing; a skipped source is not a
failure.

| Option                            | Default     | Effect                                                                                                                                                |
| --------------------------------- | ----------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--source/--canton/--level/--all` | —           | Which sources, as for the importer (required).                                                                                                        |
| `--since YYYY-MM-DD`              | mark        | Read the records scraped on/after this date; a date after the default start keeps the mark.                                                           |
| `--overlap-days N`                | 14          | Days read again before the mark (and before the newest decision, for the decision window).                                                            |
| `--refresh-rescraped`             | off         | Also download the held records entscheidsuche scraped again.                                                                                          |
| `--limit N`                       | 0           | Read at most N records per source (the mark then stays put).                                                                                          |
| `--batch-size` / `--list-size`    | 100 / 1,000 | Records per reading / listing request.                                                                                                                |
| `--delay S`                       | 0.5         | Seconds between requests to entscheidsuche.                                                                                                           |
| `--max-failures N`                | 0           | Failed sources, short listings or reads, rejected documents and records not returned allowed before the run fails (given-up records are not counted). |
| `--forget-retries`                | off         | Only clear the records to read again, the given-up list and the floor of the selected sources (with `--dry-run`: say what).                           |
| `--dry-run`                       | off         | List and compare; download and write nothing.                                                                                                         |

```bash
cd src/backend
python manage.py update_entscheidsuche --all --dry-run   # what a run would read
python manage.py update_entscheidsuche --all --since 2023-01-01   # once, the baseline
python manage.py update_entscheidsuche --all             # weekly
python manage.py update_entscheidsuche --source vd_tc --since 2026-01-01
python manage.py update_entscheidsuche --source vd_tc --forget-retries --dry-run
makim federal.update --all                               # the same through makim
```

**Request volume.** A typical week (155 to 2,923 records scraped across
entscheidsuche in recent weeks, a three-week window per source) costs one
listing request for each imported source (at most 116, sources reading only
their recent decisions included), one reading request per source with records
to write (100 records per request), one download per new text cut upstream
(about 1.3 % of the records), and the due retries of cut texts still in a
window (each at most three times, 28 days apart): about 150 to 250 requests, a
few minutes at 0.5 s. A re-scrape wave adds one light listing request per
1,000 re-scraped records of the courts it touches (40 to 100) and no download.
The baseline run lists about 900 pages once, reads what the indexes lack, and
tries once more the originals of the texts the imports left cut (about 10,000
downloads, most of its 1.5 hours).

**Scheduled run.** Weekly, on the VM of
[deployment-hetzner.md](deployment-hetzner.md), on Wednesday morning, away from
the Geneva chambers' update (Monday 03:37) and the Fedlex jobs (daily 04:17,
Sunday 02:43, the 1st of the month 01:11; [statutes.md](statutes.md)), once the
baseline run above has been made:

```cron
# m h dom mon dow
13 5 * * 3 flock -n /tmp/literev-courts-update.lock /home/deploy/deploy/dc.sh exec -T literev python manage.py update_entscheidsuche --all >> /home/deploy/logs/courts-update.log 2>&1
```

It replaces the former Geneva line
`makim federal.import --canton GE --from-date "$(date -d "-90 days" +\%F)"`,
which downloaded every Geneva decision of the last 90 days each week: the Geneva
courts and authorities registered here (`ge_cj_014`, `ge_tapi`, …) are in
`--all`, and the Monday line now runs `update_geneva_chambers` alone. Remove
that line before the baseline run, so no import moves the Geneva sources'
scrape dates afterwards.

**What these runs do not refresh.** They write the decisions into the case-law
indexes, which is all that search, the research assistant's lexical search,
« Cited by » and the generic RAG pipeline read. They do not build:

- **Section embeddings** (`<source>_sections`), read by the research
  assistant's dense leg (`RESEARCH_DENSE_ENABLED`, off by default) and by the
  project section RAG with `HYBRID_RETRIEVAL_ENABLED`. A project question over a
  decision without sections cuts its own text at question time
  (`lr_legal.question_section_chunks`); the dense leg does not see it. To add
  them, run `embed_sections_to_es --reader es --source <key> --skip-existing`
  per source after the update ([hybrid-retrieval.md](hybrid-retrieval.md)): it
  embeds only the chunks its index lacks, but each new decision costs embedding
  calls to OpenAI (or Hactar, `--engine`), so it is not scheduled. Not for the Geneva chambers (see
  [geneva-corpus.md](geneva-corpus.md)).
- **Chroma collections** (`makim federal.embed`, `run_chromadb_embeddings`): the
  project section RAG's default store is not refreshed either; the same
  question-time cutting answers the new decisions.

### Data quirks handled by the mapper

All verified against the live data (November–December 2026):

- **No usable text.** Scanned PDFs without OCR and placeholders
  (`RÉPUBLIQUE ET CANTON DE GENÈVE POUVOIR JUDICIAIRE`, `1102 [...]`) carry a
  near-empty `attachment.content`; records with fewer than 200 letters are
  skipped ("without text" in the summary).
- **Bogus languages.** Those empty records are tagged `lt`, `sl`, `ro`… (6,476
  `lt` and 318 `sl` in GE_CJ alone); Obwalden records carry no language at all.
  A recorded language other than de/fr/it is re-detected from the text with
  lingua (`en` and other languages give an empty `language`).
- **Dates.** A full upstream date is kept, except 1 January: no court sits on
  that public holiday, and upstream uses it when only the year is known (ATF and
  TPF volumes, Thurgau's yearbooks: 1,261 TG records, 687 TPF) and as the
  placeholder `2021-01-01` of undated records (id ending in `_nodate` or
  `_0000-00-00`; all 1,856 Appenzell Ausserrhoden records, 325 at the
  Basel-Stadt Appellationsgericht, 843 at the Graubünden Kantonsgericht…). The
  date is then read from the text: with a known year, any date of that year or
  the one before in the header (`6B_478/2016 du 8 juin 2017`,
  `21. Extrait de l'arrêt … du 1er juillet 2008`) or the closing lines
  (`Obergericht, 9. März 2005, ZR.2005.1`); for an undated record only a date
  tied to the decision in the first 800 characters (`ENTSCHEID vom 2. Mai 2017`,
  `Zirkulationsbeschluss vom 8. Juni 2011`) or in the closing line
  (`ZK2 14 18 Urteil vom 16. September 2014`, `KGP 20.09.2005`). When only the
  year is known, `decision_date` stays empty and `decision_year` carries the
  year, so the year is never shown as a 1 January date; when nothing is known
  both are empty. No year is guessed from a collection's volume: the ARGVP 1988
  volume republishes decisions from 1913 to 1978.
- **Site chrome.** Thurgau's Obergericht publishes through Confluence: the
  navigation ("Skip to main content … Entscheide RBOG …") before the breadcrumb
  and the footer ("Copyright Kanton Thurgau / Powered by Scroll Sites &
  Atlassian Confluence") are removed.
- **Encoding.** Old Thurgau texts are UTF-8 read as Latin-1 (`TÃ¤tlichkeit`,
  `Â§ 49`); they are re-decoded. Soft hyphens of PDF line breaks
  (`Scheidungs- verfahrens`) are joined so the words stay searchable.
- **PDF settings.** Some Valais PDFs carry their Acrobat distiller settings in
  the text (`/PDFXTrapped /False`, `<FEFF0627…>` hex strings); those lines are
  removed, and a record left without text is skipped.
- **Collection page slices.** TPF entries and pre-1954 ATF are page slices of a
  printed volume: the text may open with the end of the previous decision and
  close with the start of the next one. The entry is kept from its own numbered
  heading (`21. Extrait de l'arrêt … dans la cause`,
  `11. Auszug aus dem Präsidialentscheid … in Sachen`,
  `64. Urtheil vom 18. Juni 1892 in Sachen`) to the next decision's heading and
  its running header (`TPF 2008 88`). The ARGVP collection (Appenzell
  Ausserrhoden) numbers its entries; a record is cut to the line holding its
  number (`3009`) and titled by its first sentence. Some pre-1954 ATF are
  Fraktur OCR with heavy errors (`ß. CI vilrechtsptlege …`); they cannot be
  repaired and are indexed as they are.
- **Abstracts.** HTML, the `Regeste` heading, "Diese Zusammenfassung existiert
  nur auf Französisch"-style notes, repeated segments and scraper debris
  (`java.util.HashMap`, `siehe PKG-Dokument`) are removed. An abstract that only
  copies the start of the text (Valais stores the first 500 characters;
  page-slice collections their uncut start) is not a summary. Segments clearly
  written in another language than the decision are dropped (Fribourg files
  German keywords on French decisions): `summary` stays empty rather than being
  in the wrong language. An abstract that only lists provisions (Geneva's
  Tribunal pénal: `CP.139; CP.146; LMDPu10`) goes, deduplicated, to `standards`.
- **Zurich digest.** Zurich records (217 of 300 Obergericht decisions sampled)
  repeat, after the signatures, a tab-indented digest of the decision
  (`\tBeschluss vom 8. Januar 2013`, `\tErwägungen:`, the operative points and
  the appeal notice): it duplicated the operative part in search results and
  quotes. It is cut when it starts in the second half of the text, after a
  blank line, with an `Urteil` / `Beschluss` / `Verfügung vom <date>` heading,
  and every line from there on is indented; otherwise the text is kept.
- **Neuchâtel statute appendix.** Tribunal cantonal records (`ne_tc`; 40 of 50
  decisions sampled) append, after the closing `Neuchâtel, le 29 juin 2021`
  line, the text of the articles applied (`Art. 429 CPP`, `Prétentions`, …),
  which made the decision match searches for those articles' wording. It is cut
  after the last closing line of that form when what follows starts with an
  `Art.` heading, is at most half the text and holds no word of an operative
  part or of a notice of appeal (`Par ces motifs`, `Rejette`, `voies de
  droit`, `recours en matière`, `LTF`). The other Neuchâtel courts are never
  cut. Both cleaners are narrow on
  purpose: none cut anything in the other indexed courts, and a decision is
  never cut when in doubt
  ([`entscheidsuche_text.py`](../src/backend/literev/libs/entscheidsuche_text.py)).
- **Standards from the text.** `standards` used to hold only the provisions an
  abstract lists, so most courts had none. It now also lists the federal
  articles the text cites, read with the research engine's reference parser
  (`lr_research.references.find_references`), as `<ACT>.<article>` in the
  catalogue's French abbreviation (`CPP.429`, `Cst.29`, `LTF.105`), the most
  cited first, without the appeal and costs provisions every Federal Court
  judgment cites (`LTF.42`, `66`, `68`, `78`, `90`, `100`); at most 20 tokens
  and 480 characters.

These cleanups, `standards` and `scraped_at` apply when a court is imported or
re-imported; documents already indexed keep their old text and fields until
then (`--recreate-index` rebuilds a court behind its alias).

---

## 4. Registered courts

### What counts as a court

A body is registered when it decides cases as part of the judiciary or as an
independent appeal or supervisory authority — courts and tribunals of every
instance, appeal and estimation commissions (tax appeals, administrative
appeals, expropriation), and the supervisory authorities for lawyers, notaries
and debt enforcement that the cantons attach to their courts — and when
entscheidsuche holds its decisions as individual documents with text.
Governments (Conseil fédéral, Regierungsrat, Conseil d'État), departments and
administrative authorities, which decide as the executive, and the private
sports tribunals are not courts: they are registered at the `administrative`
and `arbitration` levels, never at a court level (see "Administrative
authorities and sports tribunals" below). User uploads, unidentified bodies,
annual reports that store a whole volume as one record (Appenzell Innerrhoden's
`AI_XX`) and collections without text (Obwalden) are not registered.

### One source per court

Each entscheidsuche record is filed under
`hierarchy = [canton, court, chamber]`. The court (`hierarchy[1]`, e.g. `ZH_OG`)
is the natural source: it is what lawyers cite and filter on, it keeps the
existing keys (`vd_tc`, `ge_tp`, …) and it is stable. Chambers would be too fine
(Vaud's Tribunal cantonal alone has 22) and the scraper families (`AG_Gerichte`,
`VD_Omni`) mix courts with governments and departments. So every court is one
source, keyed by its lower-cased `hierarchy[1]` code, labelled
`<canton in French> — <court in French> (<original name>)`, with level
`cantonal` and its canton code. The exceptions are deliberate:

- **ATF** (`atf`) leaves out chamber `CH_BGE_012`: those are the European Court
  of Human Rights judgments concerning Switzerland, which belong to the
  international `echr` source (HUDOC).
- **Valais.** entscheidsuche files every Valais decision under `VS_BZG` (chamber
  `VS_BZG_999`, "autres"); `VS_TC`, `VS_SRK` and `VS_AG` are empty. The body is
  the first word of `meta`: `KGVS` for the cantonal court (4,397 records, case
  numbers `C1 17 184`…), `TD…` and `BG…` for the district courts (`TDSIO`,
  `TDMAR`, `TDENT`, `BGVIS`, `BGBRI`…: 286), `KRK` for the cantonal tax appeal
  commission (9) and `TRA` for the labour court (7). `vs_tc`, `vs_bzg`, `vs_srk`
  and `vs_ag` select those (and their own empty codes, should entscheidsuche
  file them there one day). The `vs_tc` and `vs_bzg` keys and labels are
  unchanged (they are stored on projects). **Deployment note:** an index
  imported before this split holds all Valais decisions in `vs_bzg`; rebuild
  with `import_entscheidsuche --canton VS --recreate-index` (plus
  `--migrate-concrete-index` if `vs_bzg` is still a concrete index).
- **Appenzell Ausserrhoden.** The ARGVP collection (`AR_KG_005`) mixes decisions
  of the Obergericht (`meta` `OG`, 524), of the Kantonsgericht (`KG`, 82) and of
  the government (`Verwaltung`, 581). The Obergericht's go to `ar_og` with the
  `AR_OG` records, the Kantonsgericht's to `ar_kg`, the government's to the
  administrative source `ar_vb`.
- **Aargau** files one AGVE entry of the Obergericht under `AG_JL` (« Justiz-
  leitung », the Obergericht's administration): it goes to `ag_og`.
- **Geneva Cour de justice** (`GE_CJ`, 90,839 decisions in 15 chambers,
  December 2026): its chambers are told apart by the decision series their
  headers give (`C/4866/2025 ACJC/1352/2025`). The `chambre_*` sources come from
  the court's export ([geneva-corpus.md](geneva-corpus.md)), which stops in
  October 2025; `manage.py update_geneva_chambers` adds the newer decisions from
  the chambers below, mapped to the export's collection
  ([`geneva_update.GENEVA_FEEDS`](../src/backend/literev/libs/geneva_update.py)):

  | Chamber     | Name                                                            | Series     | Decisions | Since 2025-10 | Goes to                                   |
  | ----------- | --------------------------------------------------------------- | ---------- | --------- | ------------- | ----------------------------------------- |
  | `GE_CJ_001` | Chambre civile                                                  | ACJC       | 8,374     | 702           | `chambre_civile`, collection `acjc`       |
  | `GE_CJ_002` | Chambre civile (sommaires)                                      | ACJC       | 5,983     | 1,166         | `chambre_civile`, `sommaires`             |
  | `GE_CJ_003` | Chambre des prud'hommes                                         | CAPH, ACJC | 2,712     | 116           | `chambre_civile`, `caph`                  |
  | `GE_CJ_004` | Chambre des baux et loyers                                      | ACJC       | 3,172     | 269           | `chambre_civile`, `cabl`                  |
  | `GE_CJ_005` | Assistance juridique                                            | DAAJ       | 1,838     | 226           | none: not in the export                   |
  | `GE_CJ_006` | Chambre de surveillance                                         | DAS        | 2,484     | 254           | `chambre_civile`, `das`                   |
  | `GE_CJ_007` | Chambre de surveillance des offices des poursuites et faillites | DCSO       | 4,696     | 321           | `chambre_civile`, `dcso`                  |
  | `GE_CJ_008` | Commission de taxation des honoraires d'avocats (until 2008)    | ATAX       | 18        | 0             | none                                      |
  | `GE_CJ_009` | Chambre pénale d'appel et de révision                           | AARP, OARP | 4,371     | 456           | `chambre_penale`, `parp`                  |
  | `GE_CJ_010` | Chambre pénale (before 2011)                                    | ACJP       | 93        | 0             | none                                      |
  | `GE_CJ_011` | Chambre pénale de recours                                       | ACPR       | 7,005     | 1,208         | `chambre_penale`, `pcpr`                  |
  | `GE_CJ_012` | Chambre d'accusation (before 2011)                              | OCA        | 95        | 0             | none                                      |
  | `GE_CJ_013` | Chambre administrative                                          | ATA        | 21,888    | 1,077         | `chambre_administrative`, `ata`           |
  | `GE_CJ_014` | Chambre des assurances sociales                                 | ATAS       | 27,791    | 1,244         | **registered** as `ge_cj_014`             |
  | `GE_CJ_015` | Chambre constitutionnelle                                       | ACST       | 319       | 51            | **registered** as `ge_cj_015`             |

  The evidence for each line: the export's collections per chamber
  (`lr_search.geneva_export.GENEVA_COLLECTIONS`: `chambre_civile` acjc,
  sommaires, cabl, caph, das, dcso; `chambre_administrative` ata, dccr, cst,
  atas; `chambre_penale` parp, pcpr), the series read in the headers of sampled
  decisions of each chamber (`DCSO/868/26` has a two-digit year; the prud'hommes
  rulings are `CAPH` until 2024 and `ACJC` since; `GE_CJ_009` also issues
  ordinances, `OARP`), and three decisions of the export found upstream:
  ACJC/1352/2025 = `GE_CJ_002_C-4866-2025_2025-10-06`, ACPR/813/2025 =
  `GE_CJ_011_P-19546-2024_2025-10-07`, ATA/975/2025 =
  `GE_CJ_013_A-2770-2025_2025-09-08`. A dry run of `update_geneva_chambers`
  prints, per chamber, the collection of the records it found already present:
  the check of this mapping on the production indexes.

  `GE_CJ_014` (ATAS) and `GE_CJ_015` (ACST) are also in the export's
  `chambre_administrative` (collections `atas`, 26,458 decisions in May 2026,
  and `cst`, 268): the same decisions in two sources. They stay registered (they
  continue after the export, and about 4,484 `GE_CJ_014` records have no text
  upstream, so some ATAS exist only in `chambre_administrative`); the copies are
  merged where results are shown. 2,006 TAPI judgments (`ge_tapi`, JTAPI) were
  also reported there, but the export has no TAPI collection, and in the
  repository's samples a JTAPI number is only the appealed decision (`source`)
  of an ATA ruling: a different decision, never merged. `GET
  chambre_administrative/_count` with
  `{"query": {"prefix": {"decision_type.keyword": "JTAPI/"}}}` settles it; any
  JTAPI there is merged like the ATAS. The
  Geneva courts with a series in
  [`entscheidsuche.GENEVA_SERIES`](../src/backend/literev/libs/entscheidsuche.py)
  (`ge_cj_014`, `ge_cj_015`, `ge_tapi`, `ge_capj`) are cited by the decision
  number of their header (`citation_style="geneva"`: `citation` is
  `ATAS/1030/2014`, `decision_type` keeps the case number `A/1951/2013`), so a
  research search and a project read one decision once: see
  [Duplicates across sources](#duplicates-across-sources).

The registry tests (`test_cantonal_sources.py`) check every code of the live
hierarchy aggregation (saved in
`src/backend/literev/tests/data/entscheidsuche/hierarchy_counts.json`, with the
chamber counts and the first words of `meta` for the split courts) is either
registered or listed with a reason in `entscheidsuche.UNREGISTERED_CODES`, that
every registered court has documents, that the `meta` splits cover each record
exactly once, and that each court's Elasticsearch filter selects the same
records as its Python matcher. To refresh the fixture, POST
`{"size":0,"query":{"bool":{"filter":[{"prefix":{"_index":"entscheidsuche.v2-"}}]}},"aggs":{"h":{"terms":{"field":"hierarchy","size":2000}}}}`
to the endpoint.

### Mapped fields

Besides the fields the collector reads (§5), every document carries the optional
fields of the research contract ([legal-research.md](legal-research.md)):

| Field           | Value                                                                                                                                                                                                                                                                                                                                                                                                                   |
| --------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `court`         | French court name: `Tribunal fédéral`, `Tribunal pénal fédéral`, `Tribunal supérieur (Obergericht)`… (the label without its canton); for the JAAC, the authority of the record's chamber.                                                                                                                                                                                                                                                                                    |
| `canton`        | `CH` for the federal courts and authorities, empty for the sports tribunals, the two-letter canton otherwise.                                                                                                                                                                                                                                                                                                                                                           |
| `citation`      | The case number as the court writes it: `6B_1374/2021` (Federal Supreme Court since 2007), `1P.573/1999` (before 2007, recorded `1P-573/1999`), `I 106/95` (former Federal Insurance Court, recorded `I_106/1995`), `UH110338`, `60.2018.3`, `C1 17 184`… Leading decisions in the decision's language: `ATF 143 IV 339` (fr), `BGE 143 IV 339` (de), `DTF 143 IV 339` (it), parts `Ia`/`Ib` normalised from `IA`/`IB`. |
| `url`           | `attachment.content_url`, the original PDF/HTML on entscheidsuche.ch (present on every record with text).                                                                                                                                                                                                                                                                                                               |
| `title`         | Subject line: the first sentence of the abstract (for an ATF, the regeste heading: cited articles and subject; sentences do not end at ordinals such as `vom 21.`, Roman numerals or abbreviations), else the `Objet` / `Gegenstand` / `Oggetto` paragraph (Federal Supreme Court), a `betreffend …` line (Zurich) or a line in parentheses (Valais), else the provisions; cut at 200 characters.                       |
| `decision_year` | The year of the decision, also when only the year is known (`decision_date` then stays empty).                                                                                                                                                                                                                                                                                                                          |
| `truncated`     | `true` when the text is entscheidsuche's cut text because the full text could not be downloaded.                                                                                                                                                                                                                                                                                                                        |
| `scraped_at`    | The day entscheidsuche scraped the record (`YYYY-MM-DD`, from its `scrapedate`), or `null`; tells how fresh a document's text is.                                                                                                                                                                                                                                                                                       |
| `dockets`       | Leading decisions (`atf`) only: the case number(s) the ATF was published from, read from the header line that names them, before the abstract (`6B_478/2016 du 8 juin 2017`, `1P.573/1999`, `U 123/04` for the former Federal Insurance Court); another docket of the header is not one; `[]` otherwise. Research treats the ATF and that decision as one judgment. |

`procedure_type` is the registry label, `decision_type` the first case number,
`summary` the cleaned abstract, `standards` the provisions an abstract lists
followed by the federal articles the text cites (§3, data quirks) and
`descriptors` entscheidsuche's own title line.

### Federal courts

| Court (`hierarchy`)         | Source key                  | Label                                                      | Decisions |
| --------------------------- | --------------------------- | ---------------------------------------------------------- | --------- |
| `CH_BGer`                   | `bundesgericht`             | Tribunal fédéral (Bundesgericht)                           | 180,071   |
| `CH_BGE` minus `CH_BGE_012` | `atf`                       | Tribunal fédéral — arrêts principaux (ATF)                 | 20,894    |
| `CH_BGB`                    | `atf_avant_1954`            | Tribunal fédéral — arrêts principaux 1875-1953 (ATF)       | 14,739    |
| `CH_BVGE`                   | `bundesverwaltungsgericht`  | Tribunal administratif fédéral                             | 95,461    |
| `CH_BSTG`                   | `bundesstrafgericht`        | Tribunal pénal fédéral                                     | 11,968    |
| `CH_PATG`                   | `bundespatentgericht`       | Tribunal fédéral des brevets                               | 233       |
| `CH_MKG`                    | `militaerkassationsgericht` | Tribunal militaire de cassation (Militärkassationsgericht) | 104       |

`atf` is the officially published leading-decisions series of the Tribunal
fédéral — a curated subset with its own record keys, registered as a distinct
source so it can be searched on its own; `atf_avant_1954` holds volumes 1-79
(1875-1953), digitised by the University of Bern.

### Cantonal courts

Document counts are those of the live hierarchy aggregation (December 2026); 90
courts in 25 cantons.

| Canton | Court (`hierarchy`)             | Source key  | Label                                                                                                                            | Decisions |
| ------ | ------------------------------- | ----------- | -------------------------------------------------------------------------------------------------------------------------------- | --------- |
| AG     | `AG_AK`                         | `ag_ak`     | Argovie — Commission des avocats (Anwaltskommission)                                                                             | 62        |
| AG     | `AG_AUK`                        | `ag_auk`    | Argovie — Commission de surveillance (Aufsichtskommission)                                                                       | 21        |
| AG     | `AG_JG`                         | `ag_jg`     | Argovie — Tribunal de la magistrature (Justizgericht)                                                                            | 6         |
| AG     | `AG_OG`, `AG_JL`                | `ag_og`     | Argovie — Tribunal supérieur (Obergericht)                                                                                       | 9,539     |
| AG     | `AG_SVWG`                       | `ag_svwg`   | Argovie — Tribunal administratif spécial (Spezialverwaltungsgericht)                                                             | 1,381     |
| AI     | `AI_BZG`                        | `ai_bzg`    | Appenzell Rhodes-Intérieures — Tribunal de district (Bezirksgericht)                                                             | 32        |
| AR     | `AR_KG` (meta `KG`)             | `ar_kg`     | Appenzell Rhodes-Extérieures — Tribunal cantonal (Kantonsgericht)                                                                | 82        |
| AR     | `AR_OG`, `AR_KG` (meta `OG`)    | `ar_og`     | Appenzell Rhodes-Extérieures — Tribunal supérieur (Obergericht)                                                                  | 1,193     |
| BE     | `BE_AK`                         | `be_ak`     | Berne — Autorité de surveillance des avocats (Anwaltsaufsichtsbehörde)                                                           | 70        |
| BE     | `BE_OG`                         | `be_og`     | Berne — Cour suprême (Obergericht)                                                                                               | 6,095     |
| BE     | `BE_SRK`                        | `be_srk`    | Berne — Commission des recours en matière fiscale (Steuerrekurskommission)                                                       | 369       |
| BE     | `BE_VG`                         | `be_vg`     | Berne — Tribunal administratif                                                                                                   | 11,834    |
| BL     | `BL_EG`                         | `bl_eg`     | Bâle-Campagne — Tribunal d'expropriation (Enteignungsgericht)                                                                    | 165       |
| BL     | `BL_KG`                         | `bl_kg`     | Bâle-Campagne — Tribunal cantonal (Kantonsgericht)                                                                               | 8,539     |
| BL     | `BL_SG`                         | `bl_sg`     | Bâle-Campagne — Tribunal fiscal (Steuergericht)                                                                                  | 760       |
| BL     | `BL_ZMG`                        | `bl_zmg`    | Bâle-Campagne — Tribunal des mesures de contrainte (Zwangsmassnahmengericht)                                                     | 78        |
| BS     | `BS_APG`                        | `bs_apg`    | Bâle-Ville — Cour d'appel (Appellationsgericht)                                                                                  | 8,877     |
| BS     | `BS_SVG`                        | `bs_svg`    | Bâle-Ville — Tribunal des assurances sociales (Sozialversicherungsgericht)                                                       | 2,271     |
| FR     | `FR_TC`                         | `fr_tc`     | Fribourg — Tribunal cantonal                                                                                                     | 14,888    |
| GE     | `GE_CAPJ`                       | `ge_capj`   | Genève — Cour d'appel du pouvoir judiciaire                                                                                      | 73        |
| GE     | `GE_CJ_014`                     | `ge_cj_014` | Genève — Cour de justice, Chambre des assurances sociales                                                                        | 27,790    |
| GE     | `GE_CJ_015`                     | `ge_cj_015` | Genève — Cour de justice, Chambre constitutionnelle                                                                              | 319       |
| GE     | `GE_TAPI`                       | `ge_tapi`   | Genève — Tribunal administratif de première instance                                                                             | 2,997     |
| GE     | `GE_TP`                         | `ge_tp`     | Genève — Tribunal pénal                                                                                                          | 830       |
| GL     | `GL_KG`                         | `gl_kg`     | Glaris — Tribunal cantonal (Kantonsgericht)                                                                                      | 9         |
| GL     | `GL_OG`                         | `gl_og`     | Glaris — Tribunal supérieur (Obergericht)                                                                                        | 259       |
| GL     | `GL_VG`                         | `gl_vg`     | Glaris — Tribunal administratif (Verwaltungsgericht)                                                                             | 459       |
| GR     | `GR_KG`                         | `gr_kg`     | Grisons — Tribunal cantonal (Kantonsgericht)                                                                                     | 8,223     |
| GR     | `GR_VG`                         | `gr_vg`     | Grisons — Tribunal administratif (Verwaltungsgericht)                                                                            | 6,801     |
| JU     | `JU_TC`                         | `ju_tc`     | Jura — Tribunal cantonal                                                                                                         | 1,180     |
| JU     | `JU_TPI`                        | `ju_tpi`    | Jura — Tribunal de première instance                                                                                             | 33        |
| LU     | `LU_AUK`                        | `lu_auk`    | Lucerne — Autorités de surveillance et commissions (Aufsichtsbehörden und Kommissionen)                                          | 107       |
| LU     | `LU_BZG`                        | `lu_bzg`    | Lucerne — Tribunaux de première instance (Erstinstanzliche Gerichte)                                                             | 9         |
| LU     | `LU_KG`                         | `lu_kg`     | Lucerne — Tribunal cantonal (Kantonsgericht)                                                                                     | 788       |
| LU     | `LU_OG`                         | `lu_og`     | Lucerne — Tribunal supérieur (Obergericht)                                                                                       | 1,204     |
| LU     | `LU_SA`                         | `lu_sa`     | Lucerne — Tribunal arbitral des assurances sociales (Schiedsgericht Sozialversicherungsrecht)                                    | 2         |
| LU     | `LU_VWG`                        | `lu_vwg`    | Lucerne — Tribunal administratif (Verwaltungsgericht)                                                                            | 1,415     |
| NE     | `NE_ARA`                        | `ne_ara`    | Neuchâtel — Autorité de recours des avocates, des avocats et du notariat                                                         | 9         |
| NE     | `NE_ASL`                        | `ne_asl`    | Neuchâtel — Autorité de surveillance LP                                                                                          | 57        |
| NE     | `NE_ASS`                        | `ne_ass`    | Neuchâtel — Autorité supérieure de surveillance LP                                                                               | 56        |
| NE     | `NE_ATS`                        | `ne_ats`    | Neuchâtel — Autorité tutélaire de surveillance                                                                                   | 49        |
| NE     | `NE_CA`                         | `ne_ca`     | Neuchâtel — Autorité de surveillance des avocats                                                                                 | 10        |
| NE     | `NE_CN`                         | `ne_cn`     | Neuchâtel — Autorité de surveillance du notariat                                                                                 | 1         |
| NE     | `NE_TC`                         | `ne_tc`     | Neuchâtel — Tribunal cantonal                                                                                                    | 7,663     |
| NE     | `NE_TR`                         | `ne_tr`     | Neuchâtel — Tribunaux régionaux                                                                                                  | 13        |
| NW     | `NW_OG`                         | `nw_og`     | Nidwald — Tribunaux (Gerichte)                                                                                                   | 578       |
| SG     | `SG_ABSK`                       | `sg_absk`   | Saint-Gall — Autorité de surveillance en matière de poursuite et de faillite (Aufsichtsbehörde für Schuldbetreibung und Konkurs) | 14        |
| SG     | `SG_HG`                         | `sg_hg`     | Saint-Gall — Tribunal de commerce (Handelsgericht)                                                                               | 55        |
| SG     | `SG_KG`                         | `sg_kg`     | Saint-Gall — Tribunal cantonal (Kantonsgericht)                                                                                  | 1,099     |
| SG     | `SG_VG`                         | `sg_vg`     | Saint-Gall — Tribunal administratif (Verwaltungsgericht)                                                                         | 2,864     |
| SG     | `SG_VSG`                        | `sg_vsg`    | Saint-Gall — Tribunal des assurances (Versicherungsgericht)                                                                      | 7,696     |
| SG     | `SG_VWEK`                       | `sg_vwek`   | Saint-Gall — Commission de recours administrative (Verwaltungsrekurskommission)                                                  | 1,182     |
| SH     | `SH_OG`                         | `sh_og`     | Schaffhouse — Tribunal supérieur (Obergericht)                                                                                   | 1,166     |
| SO     | `SO_OG`                         | `so_og`     | Soleure — Tribunal supérieur (Obergericht)                                                                                       | 4,003     |
| SO     | `SO_SK`                         | `so_sk`     | Soleure — Commission d'estimation (Schätzungskommission)                                                                         | 4         |
| SO     | `SO_STG`                        | `so_stg`    | Soleure — Tribunal fiscal (Steuergericht)                                                                                        | 624       |
| SO     | `SO_VG`                         | `so_vg`     | Soleure — Tribunal administratif (Verwaltungsgericht)                                                                            | 2,435     |
| SO     | `SO_VSG`                        | `so_vsg`    | Soleure — Tribunal des assurances (Versicherungsgericht)                                                                         | 2,452     |
| SZ     | `SZ_KG`                         | `sz_kg`     | Schwytz — Tribunal cantonal (Kantonsgericht)                                                                                     | 3,491     |
| SZ     | `SZ_VG`                         | `sz_vg`     | Schwytz — Tribunal administratif (Verwaltungsgericht)                                                                            | 2,271     |
| TG     | `TG_OG`                         | `tg_og`     | Thurgovie — Tribunal supérieur (Obergericht)                                                                                     | 2,261     |
| TI     | `TI_CARP`                       | `ti_carp`   | Tessin — Cour d'appel et de révision pénale (Corte di appello e di revisione penale)                                             | 499       |
| TI     | `TI_CATI`                       | `ti_cati`   | Tessin — Chambre de droit fiscal (Camera di diritto tributario)                                                                  | 4,293     |
| TI     | `TI_CRP`                        | `ti_crp`    | Tessin — Chambre des recours pénale (Camera dei ricorsi penali)                                                                  | 1,431     |
| TI     | `TI_GIAR`                       | `ti_giar`   | Tessin — Juge de l'instruction et de l'arrestation (Giudice dell'istruzione e dell'arresto)                                      | 1,024     |
| TI     | `TI_PP`                         | `ti_pp`     | Tessin — Président de la Pretura penale (Presidente della Pretura penale)                                                        | 5,348     |
| TI     | `TI_TCA`                        | `ti_tca`    | Tessin — Tribunal cantonal administratif (Tribunale cantonale amministrativo)                                                    | 6,894     |
| TI     | `TI_TCAS`                       | `ti_tcas`   | Tessin — Tribunal cantonal des assurances (Tribunale cantonale delle assicurazioni)                                              | 13,288    |
| TI     | `TI_TE`                         | `ti_te`     | Tessin — Tribunal d'expropriation (Tribunale di espropriazione)                                                                  | 575       |
| TI     | `TI_TPC`                        | `ti_tpc`    | Tessin — Tribunal pénal cantonal (Tribunale penale cantonale)                                                                    | 1,548     |
| TI     | `TI_TRAC`                       | `ti_trac`   | Tessin — Tribunal d'appel, droit civil (Tribunale di appello, diritto civile)                                                    | 21,714    |
| TI     | `TI_TRAP`                       | `ti_trap`   | Tessin — Tribunal d'appel, droit pénal (Tribunale di appello, diritto penale)                                                    | 1,308     |
| TI     | `TI_TRPI`                       | `ti_trpi`   | Tessin — Tribunal de la planification (Tribunale della pianificazione)                                                           | 1,262     |
| UR     | `UR_OG`                         | `ur_og`     | Uri — Tribunal supérieur (Obergericht)                                                                                           | 435       |
| VD     | `VD_TC`                         | `vd_tc`     | Vaud — Tribunal cantonal                                                                                                         | 93,351    |
| VD     | `VD_TN`                         | `vd_tn`     | Vaud — Tribunal neutre                                                                                                           | 8         |
| VS     | `VS_AG`, `VS_BZG` (meta `TRA`)  | `vs_ag`     | Valais — Tribunal du travail (Arbeitsgericht)                                                                                    | 7         |
| VS     | `VS_BZG` (meta `TD*`/`BG*`)     | `vs_bzg`    | Valais — Tribunaux de district                                                                                                   | 286       |
| VS     | `VS_SRK`, `VS_BZG` (meta `KRK`) | `vs_srk`    | Valais — Commission cantonale de recours en matière fiscale (Kantonale Steuerrekurskommission)                                   | 9         |
| VS     | `VS_TC`, `VS_BZG` (meta `KGVS`) | `vs_tc`     | Valais — Tribunal cantonal                                                                                                       | 4,397     |
| ZG     | `ZG_OG`                         | `zg_og`     | Zoug — Tribunal supérieur (Obergericht)                                                                                          | 1,390     |
| ZG     | `ZG_VG`                         | `zg_vg`     | Zoug — Tribunal administratif (Verwaltungsgericht)                                                                               | 1,474     |
| ZH     | `ZH_BK`                         | `zh_bk`     | Zurich — Tribunaux de district (Bezirksgerichte)                                                                                 | 197       |
| ZH     | `ZH_BRK`                        | `zh_brk`    | Zurich — Tribunal des recours en matière de construction (Baurekursgericht)                                                      | 1,238     |
| ZH     | `ZH_HG`                         | `zh_hg`     | Zurich — Tribunal de commerce (Handelsgericht)                                                                                   | 4,728     |
| ZH     | `ZH_KSG`                        | `zh_ksg`    | Zurich — Tribunal de cassation (Kassationsgericht)                                                                               | 1,461     |
| ZH     | `ZH_OG`                         | `zh_og`     | Zurich — Tribunal supérieur (Obergericht)                                                                                        | 30,438    |
| ZH     | `ZH_SRK`                        | `zh_srk`    | Zurich — Tribunal des recours en matière fiscale (Steuerrekursgericht)                                                           | 879       |
| ZH     | `ZH_SVG`                        | `zh_svg`    | Zurich — Tribunal des assurances sociales (Sozialversicherungsgericht)                                                           | 34,942    |
| ZH     | `ZH_VG`                         | `zh_vg`     | Zurich — Tribunal administratif (Verwaltungsgericht)                                                                             | 12,168    |

### Administrative authorities and sports tribunals (not courts)

Governments, departments and administrative authorities decide as the
executive, and the Swiss sports tribunals are private arbitral bodies: they
are not courts. Their published decisions still matter (the Federal Council
and the JAAC on federal administrative law, the competition commission, a
canton's practice in building or land-register matters), so they are
registered as sources of two levels that are not court levels,
`administrative` and `arbitration` (`entscheidsuche.ADMINISTRATIVE_BODIES`,
`entscheidsuche.ARBITRAL_TRIBUNALS`; `lr_contracts.research.PRACTICE_LEVELS`).
Their labels say what they are, federal ones as « Confédération — … », the
sports tribunals as « Arbitrage — … »; research treats their decisions as
practice, never as case law (see [legal-research.md](legal-research.md),
"Practice"), and the source picker lists them apart, under "Administrative
practice" and "Arbitration". None has section embeddings
(`section_rag=False`).

| Level            | `hierarchy`                           | Source key | Label                                                                                                                     | Citation                            | Decisions |
| ---------------- | ------------------------------------- | ---------- | ------------------------------------------------------------------------------------------------------------------------- | ----------------------------------- | --------- |
| `administrative` | `CH_BR`                               | `ch_br`    | Confédération — Conseil fédéral, décisions sur recours (Bundesrat)                                                        | `Conseil fédéral, 8 octobre 2025`   | 19        |
| `administrative` | `CH_VB` minus 013, 021, 027           | `ch_vb`    | Confédération — Jurisprudence des autorités administratives de la Confédération (JAAC/VPB)                                | `JAAC 64.92` / `VPB` / `GAAC`       | 2,337     |
| `administrative` | `CH_EDÖB` minus 002                   | `ch_edoeb` | Confédération — Préposé fédéral à la protection des données et à la transparence (EDÖB)                                   | `PFPDT, 5 novembre 2026`            | 613       |
| `administrative` | `CH_WBK`                              | `ch_wbk`   | Confédération — Commission de la concurrence (WEKO)                                                                       | `COMCO 22-0429` / `WEKO`            | 109       |
| `administrative` | `AG_RR`                               | `ag_rr`    | Argovie — Conseil d'État (Regierungsrat)                                                                                  | case number                         | 309       |
| `administrative` | `AG_VB`                               | `ag_vb`    | Argovie — Départements (Verwaltungsbehörden)                                                                              | case number                         | 107       |
| `administrative` | `AG_BV`                               | `ag_bv`    | Argovie — Département des constructions, des transports et de l'environnement (Departement Bau, Verkehr und Umwelt)       | case number                         | 139       |
| `administrative` | `AG_BG`                               | `ag_bg`    | Argovie — Recueil de décisions en droit de la construction (Entscheidsammlung Baugesetzgebung)                            | `EBVU 21.108`, else dated           | 242       |
| `administrative` | `AG_GB`                               | `ag_gb`    | Argovie — Registre foncier et notariat, décisions administratives et judiciaires (Entscheide Grundbuch und Notariat)      | dated                               | 10        |
| `administrative` | `AR_KG` (meta `Verwaltung`)           | `ar_vb`    | Appenzell Rhodes-Extérieures — Conseil d'État et administration (Regierungsrat und Verwaltung)                            | `ARGVP 1988 1001`                   | 581       |
| `administrative` | `BE_VB`                               | `be_vb`    | Berne — Directions cantonales (Verwaltungsbehörden)                                                                       | case number                         | 2,766     |
| `administrative` | `LU_RR`                               | `lu_rr`    | Lucerne — Conseil d'État (Regierungsrat)                                                                                  | `RRE Nr. 1191`                      | 291       |
| `administrative` | `LU_BKD`                              | `lu_bkd`   | Lucerne — Département de la formation et de la culture (Bildungs- und Kulturdepartement)                                  | case number                         | 14        |
| `administrative` | `LU_GSD`                              | `lu_gsd`   | Lucerne — Département de la santé et des affaires sociales (Gesundheits- und Sozialdepartement)                           | case number                         | 18        |
| `administrative` | `LU_JSD`                              | `lu_jsd`   | Lucerne — Département de la justice et de la sécurité (Justiz- und Sicherheitsdepartement)                                | case number                         | 36        |
| `administrative` | `LU_AVW`                              | `lu_avw`   | Lucerne — Autres autorités administratives (andere Verwaltungsbehörden)                                                   | case number                         | 81        |
| `administrative` | `SG_DEP`                              | `sg_dep`   | Saint-Gall — Départements (Departemente)                                                                                  | case number                         | 840       |
| `arbitration`    | `TA_SST`                              | `ta_sst`   | Arbitrage — Tribunal du sport suisse (Schweizer Sportgericht)                                                             | `TSS 2025/E/68`                     | 70        |
| `arbitration`    | `TA_DZK`                              | `ta_dzk`   | Arbitrage — Chambre disciplinaire du sport suisse (Disziplinarkammer des Schweizer Sports)                                 | case number                         | 48        |

The counts are upstream records (December 2026); records without usable text
are skipped at import, so an index can hold fewer. The federal authorities and
the sports tribunals decide in the three languages; a cantonal authority in its
canton's. The sports tribunals have no canton (`canton` empty; entscheidsuche
files them under the pseudo-canton `TA`).

How the mapper reads these records (`entscheidsuche.split_references`,
`citation`):

- **Court name.** `court` is the body's French name without the canton
  (« Conseil fédéral », « Conseil d'État (Regierungsrat) »). The JAAC gathers
  decisions of many authorities, one chamber each: `court` is the authority of
  the record's chamber (`CH_VB_008` « Conseil fédéral », `CH_VB_003` « Office
  fédéral de la justice », `CH_VB_031` « Commission suisse de recours en
  matière d'asile »…, `EntscheidsucheCourt.authorities`). The former federal
  appeal commissions it publishes stay at the `administrative` level, as the
  JAAC itself classes them.
- **Case numbers.** These collections record subjects and web paths as
  references (`Flügel und Klaviere`, `/de/dokumente/…`). A reference holding a
  `/` path or an archive number is dropped; any other is the subject line
  (`descriptors`, and the title before the text's own). When no case number
  remains, it is read from the head of the text (first 2,500 characters) with
  the body's `number_pattern`: the JAAC number of the issue heading
  (`2016.8 (S. 62–70)` → `JAAC 2016.8`), the competition commission's file
  number (`22-0429`), the decision quoted in an Aargau building-law extract
  (« Aus dem Entscheid … (EBVU 21.108) »).
- **Citation.** `jaac` style: `JAAC` / `VPB` / `GAAC` and the number in the
  decision's language; `competition` style: `COMCO` / `WEKO` and the file
  number; a body without case numbers (`dated` style, and an advice of the
  competition commission without a file number) is cited by its name and the
  date in French: `Conseil fédéral, 8 octobre 2025`, `PFPDT, 5 novembre 2026`.
  `decision_type` stays empty when there is no case number.

To check an import, compare `GET <source>/_count` with the `Decisions` column,
less the records the import summary reports "without text"; refresh the
upstream counts as described under "One source per court".

### Not registered

| `hierarchy` | Decisions | Reason                                                                                                                         |
| ----------- | --------- | ------------------------------------------------------------------------------------------------------------------------------ |
| `AG_UPL`    | 1         | user uploads of mixed origin, without a reliable court                                                                         |
| `AI_XX`     | 32        | annual reports: each record is a whole volume of decisions                                                                     |
| `AR_UPL`    | 1         | user uploads of mixed origin, without a reliable court                                                                         |
| `BE_UPL`    | 20        | user uploads of mixed origin, without a reliable court                                                                         |
| `CH_UPL`    | 5         | user uploads of mixed origin, without a reliable court                                                                         |
| `FR_UPL`    | 1         | user uploads of mixed origin, without a reliable court                                                                         |
| `GE_CJ`     | 90,730    | chambers 001-004, 006, 007, 009, 011 and 013 feed the chambre\_\* Geneva sources (manage.py update_geneva_chambers); 005 (legal aid) and the former chambers 008, 010 and 012 are in no source; GE_CJ_014 and GE_CJ_015 are registered separately |
| `LU_UPL`    | 1         | user uploads of mixed origin, without a reliable court                                                                         |
| `OW_OG`     | 749       | abstracts only, cut at 250 characters: no decision text on entscheidsuche, whose copy of the original is empty                 |
| `OW_UPL`    | 2         | user uploads of mixed origin, without a reliable court                                                                         |
| `OW_VB`     | 226       | abstracts only, cut at 250 characters: no decision text on entscheidsuche, whose copy of the original is empty                 |
| `OW_VG`     | 1,226     | abstracts only, cut at 250 characters: no decision text on entscheidsuche, whose copy of the original is empty                 |
| `SH_UPL`    | 1         | user uploads of mixed origin, without a reliable court                                                                         |
| `TG_UPL`    | 2         | user uploads of mixed origin, without a reliable court                                                                         |
| `VD_SR`     | 1         | one record without decision text (a 150-character stub)                                                                       |
| `VD_UPL`    | 1         | user uploads of mixed origin, without a reliable court                                                                         |
| `VS_UPL`    | 1         | user uploads of mixed origin, without a reliable court                                                                         |
| `ZG_UPL`    | 47        | user uploads of mixed origin, without a reliable court                                                                         |
| `ZH_SOBE`   | 2         | two unidentified records without a case number                                                                                 |
| `ZH_UPL`    | 4         | user uploads of mixed origin, without a reliable court                                                                         |

Chambers left out of a registered body (`excluded_codes`):

| Chamber       | Decisions | Reason                                                                                     |
| ------------- | --------- | ------------------------------------------------------------------------------------------ |
| `CH_VB_013`   | 134       | ECtHR judgments and decisions in the JAAC: the `echr` source (HUDOC) holds them            |
| `CH_VB_021`   | 28        | decisions of the UN Committee against Torture: neither Swiss nor administrative practice   |
| `CH_VB_027`   | 2         | two cantonal court decisions the JAAC reprinted                                            |
| `CH_EDÖB_002` | 6         | the commissioner's appeals (« Weiterzüge »): court rulings, not the commissioner's practice |

- **Obwalden** has no registered source: its three collections (`OW_OG`,
  `OW_VB`, `OW_VG`) only carry an abstract cut at 250 characters on
  entscheidsuche (`content_length` 0, empty copy of the original HTML; the
  original site `rechtsprechung.ow.ch` did not resolve when checked in
  December 2026). Indexing abstract-only documents would let research quote
  and cite a decision nobody can read, so they stay out until a source with
  the decision texts exists.

Registration makes a source **searchable**. Building its section embeddings is a
separate, per-source step (`federal.embed`) whose cost/quality should be weighed
per court; switch the source's `section_rag` on afterwards.

### Duplicates across sources

Two sources can hold one decision: the export's `chambre_administrative` holds
the ATAS of `ge_cj_014` and the ACST of `ge_cj_015` (until October 2025).
Nothing is deleted from either index: the copies are
merged where results are shown, by the decision's identity
([`lr_legal.decision_identity`](../libs/lr-legal/src/lr_legal/decision_identity.py)):

- its **decision number**, a series of three to six capitals, the number and
  the year, normalised (`ATAS/1030/2014`; `DCSO/868/26` = `DCSO/868/2026`);
- else its **case number on its date within the series of its court**
  (`A/1951/2013` on 2014-09-29 in the `ATAS`). A case number follows the case
  through its instances (the TAPI's `JTAPI` and the Chambre administrative's
  `ATA`, the Tribunal pénal's judgment and the `ACPR`), so it counts only with
  the series of the court that decided: the record's own decision number's,
  else the series its source numbers in
  ([`geneva_update.document_series`](../src/backend/literev/libs/geneva_update.py):
  per collection in a chamber source, `entscheidsuche.source_series` for the
  courts cited by number). A record with neither (`ge_tp`, whose judgments
  carry no number) is matched by decision number only;
- two records with different decision numbers are never one decision (a
  merits ruling and a costs ruling in one case on one day), two records of one
  source neither, and only records of one court level and canton meet.

The richest record of a decision is kept: in research, a hit with its whole
text before a `truncated` one, then the hit with most of summary, title, URL,
language and date, filled with the others' (one call in
`lr_research.case_law.merge_hits`, see
[legal-research.md](legal-research.md)); in a project, the document with most
of HTML, summary, descriptors, provisions, outcome, language and date (the
export's), the others deleted from the project once every index is collected
([`project_documents.py`](../src/backend/literev/libs/project_documents.py)).

In a project the export's documents (decision number in `decision_type`, case
number in `procedure_type`) meet the entscheidsuche documents by the decision
number of their `citation` (`ATAS/1030/2014`, read by the collector), else by
case number and date in the source's series. Research hits carry only their
`citation`, so research merges by decision number: a copy cited by its case
number (no number in its header) is shown beside the other rather than risk
merging two instances' decisions. Both use `lr_legal.identity_keys`.

---

## 5. The Elasticsearch document schema

`lr_search.collectors.get_all_documents_from_es_response` reads these `_source`
fields (see `libs/lr-search/src/lr_search/collectors.py`); the importer fills
them, plus the optional fields of §4:

| ES field                                                                                 | Maps to `Document.`  | Notes                                                                              |
| ---------------------------------------------------------------------------------------- | -------------------- | ---------------------------------------------------------------------------------- |
| `document_text`                                                                          | `raw_document_text`  | **Required** — docs without it are skipped. Full plain text used for search + NLP. |
| `document`                                                                               | `document_html_text` | Empty for entscheidsuche: the plain text renders through the raw-text fallback.    |
| `collector_name`                                                                         | `chamber`            | The source key, e.g. `bundesgericht`                                               |
| `record_key`                                                                             | `record_key`         | entscheidsuche id, e.g. `CH_BGer_006_6B-1374-2021_2023-01-18`; also the ES `_id`   |
| `decision_type`, `decision_date`, `procedure_type`, `descriptors`, `standards`, `result` | same names           | `decision_date` drives the date-range filter (with `decision_year`, §1)            |
| `language`                                                                               | `language`           | `de` / `fr` / `it`, or empty                                                       |

The importer creates each new index with `lr_search.case_law_index_body()`: the
searched text fields (`title`, `descriptors`, `summary`, `document_text`) use the
`case_law_text` analyzer, which strips elided French and Italian articles
(`l'autorité` → `autorité`, `dell'autorità` → `autorità`), and keep a `.keyword`
sub-field. Every other field stays dynamic: `decision_date` and `scraped_at` are
`date`s,
`decision_year` a number, `truncated` a boolean, the rest `text` with a
`.keyword` sub-field, so exact filters use `canton.keyword`, `language.keyword`,
`citation.keyword`. After `--recreate-index` the source key is an alias of a
timestamped index; searches and document lookups by key work the same. Indexes
built before the analyzer existed are rebuilt with `manage.py reindex_case_law`
(see [Elasticsearch](services/elasticsearch.md#case-law-text-analyzer)).

---

## 6. Making it multilingual

The embedding model is already multilingual; the remaining work is in the
preprocessing runtime and (optionally) persistence:

- **Preprocessing** (`libs/lr-preprocessing/src/lr_preprocessing/`) — **done.**
  `utils.detect_language` now returns `fr`/`de`/`it` (or `None` for unsupported
  text), and `utils.lemmatize` / `pipeline.clean_corpus` select the per-language
  spaCy model and stopwords. German/Italian decisions are no longer discarded.
  **The only remaining step is installing the optional spaCy models** —
  `de_core_news_sm` and `it_core_news_sm` — in the runtime; without them the
  pipeline still ingests DE/IT text but skips lemmatization (lower cluster
  quality, no data loss).
- **Prompts** — **done for per-document RAG.** `rag_pdf.py` detects the
  decision's language and answers/summarises in DE/FR/IT accordingly. The
  section-based summary prompts in `chroma_utils.py` and the boolean-query
  helper in `nlp.py` remain French-oriented (optional follow-up).
- **`Document.language`** — persisted from the `language` field the importer
  writes on each ES document.

---

## 7. Already in place

- **Legal-article deep-linking** — cited articles in RAG answers and on the
  document page link to the official **Fedlex** text (`lr_legal.legal_refs`),
  covering the core federal codes (CC/ZGB, CO/OR, CP/StGB, Cst/BV/Cost, CPC/ZPO,
  CPP/StPO, LTF/BGG) across all three languages, plus the common **Geneva
  cantonal** codes (Cst-GE, LPA, LOJ, LPAC/RPAC, LIPAD, LaLP …) linking to their
  rsGE act page on silgeneve.ch. Unmapped codes degrade to plain text.
- **Multi-source plumbing** — `selected_indices` is a list; the search page
  selects any number of sources; ingestion loops over them; the query builder
  and collectors are per-index.
- **entscheidsuche.ch importer** — `manage.py import_entscheidsuche` imports any
  registered court, federal or cantonal (§3).
- **Language-aware preprocessing** — DE/FR/IT are detected and preprocessed;
  non-supported languages are discarded, DE/IT are kept (§6).
- **Section-based RAG** — `literev.tasks` (`get_nl_rag_ans`,
  `task_rag_result_table`) dispatches via
  `_section_source_for(selected_indices)` to the section-based
  `CustomRagAnswersGenerator` only for a **single-source** project whose source
  is in `search.SECTION_SOURCES` (`section_rag=True`, §1) and has a
  section-embedded Chroma collection (`chroma_utils.has_section_collection`).
  Every other project — a source without section embeddings, or **several
  sources** — uses the generic `RagAnswersManager`, which reads each decision's
  own text, so every decision always gets an answer with context. The section
  pipeline cannot serve a multi-source project: it reads all decisions from one
  source's collection, and `Document.chamber` (the importer's `collector_name`,
  e.g. `ata` for Geneva) does not identify the source of a decision. Section
  answers for multi-source projects need a per-document source on `Document` and
  a summary format that merges both pipelines.

---

## 8. End-to-end checklist

1. Import the decisions — `makim federal.import --source bundesgericht` (or
   `--all`, `--canton …`, §3). The sources are already registered.
2. Install the optional DE/IT spaCy models (`de_core_news_sm`,
   `it_core_news_sm`) for best clustering quality on German/Italian (§6).
   Without them, ingestion still works (lemmatization is skipped).
3. Run RAG/embedding ingestion (`makim federal.embed --index <source>`) with
   `OPENAI_API_KEY` set, per source, then switch the source's `section_rag` on.
   Once a source's collection carries per-section (`Majeure` / `Mineure-Faits` /
   `Mineure-Subsommation` / `Conclusion`) chunks, it uses the section-based RAG
   pipeline (§7); until then it uses the generic one.
4. Per-document RAG answers are already returned in the decision's language; the
   section-summary/boolean-query prompts remain an optional follow-up (§6).
5. Keep the imported sources current with the weekly `update_entscheidsuche`
   cron line
   ([Keeping the sources current](#keeping-the-sources-current-managepy-update_entscheidsuche),
   §3); it adds no section embeddings.
