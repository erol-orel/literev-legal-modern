# Section indexes (`<source>_sections`)

Each of these Elasticsearch indexes holds one source's decisions cut into
chunks, each chunk with its embedding. They serve one thing: the decisions
outside a dossier closest in meaning to one of its own, on the theme map
(`libs/research/similar.py`, `similar_decisions`: the decision's cached
embedding, one `knn` sub-search per court level, its closest chunk per
decision). Neither the case-law searches (BM25) nor the questions to the
decisions (read whole) use them. Searching by meaning and reranking were
measured for the research and removed: see
[rag-evaluation.md](rag-evaluation.md), « What was tried ».

### Builders (`lr_search.hybrid`, `lr_search.indexing`)

`lr_search.hybrid` holds the mapping builders: pure dict transforms,
unit-tested without a cluster. `section_index_mapping(dims)` puts the BM25
`text` _and_ the quantized (`int8_hnsw`) `section_vector` on one document, so
one store holds both. The vector is indexed but left
out of the stored `_source` (`_source.excludes`), and `_meta.lr_section_mapping`
records `SECTION_MAPPING_VERSION` (1); see
[Compact section indexes](#compact-section-indexes-reindex_sections).
`section_copy_mapping` turns an older index's mapping into that one (same
fields, same vector `dims`, similarity and index options) and
`vectors_in_source` tells whether an index still stores its vectors in
`_source`.

`lr_search.indexing` is the write-side companion: `section_document(…)` builds
the `_source` (BM25 `text` + the dense `section_vector` on one document),
`section_doc_id(…)` gives each chunk a stable id, `bulk_index_action(…)` and
`iter_section_bulk_actions(…)` turn chunks into ES bulk actions, and
`iter_batches(…)` streams the corpus without holding it in memory. On the read
side, `group_hits_by_section(…)` turns hits back into per-section blocks.

### Building the section indexes (`embed_sections_to_es`)

`manage.py embed_sections_to_es` builds the section indexes. For each section
source it:

1. **Cuts the decisions into chunks.** It scrolls the source's case-law index
   and cuts each decision into chunks with `lr_legal.section_chunks`. Its
   parts, found by `split_decision` from their headings, give the sections:
   the text before the facts (an ATF's headnote, the Regeste) is `Majeure`, the
   facts `Mineure-Faits`, the reasoning `Mineure-Subsommation` and the
   operative part `Conclusion`; a decision whose parts cannot be placed is one
   `Mineure-Subsommation` block. Each part is cut at line breaks into chunks of
   at most 1,200 characters. On 200 random ATF, 99 % split into their parts
   and 98 % have a headnote, about 17 chunks of 900 characters per decision.
   The Geneva chambers' indexes hold chunks of another cutting (sentences
   classified one by one, 132 characters on average), copied from the vector
   store used before Elasticsearch (ChromaDB, removed in December 2026, see
   [ADR 0001](adr/0001-consolidate-retrieval-and-inference.md));
   `--recreate` over a chamber replaces them with this cutting.
2. **Re-embeds the text** with `settings.HYBRID_EMBED_ENGINE` (default `openai`:
   `text-embedding-3-large`, 3072-dim). `--engine openai|hactar` overrides it
   for one run.
3. **Bulk-indexes** `text` + `section_vector` into `<source>_sections`. On the
   first write it creates `<source>_sections-<timestamp>` with the dims of the
   embedded vectors and points the alias `<source>_sections` at it; writes,
   `--skip-existing` and the section retrieval go through the alias. An index built
   before aliases were used (a concrete `<source>_sections`) is written to as
   it is.

Each chunk's id is derived from its decision, its section and its position in
that section, so a re-run overwrites in place instead of duplicating. A plain
re-run still re-embeds, and pays for, every chunk. `--skip-existing` resumes an
interrupted run instead: for each batch it asks Elasticsearch which ids are
already indexed and embeds only the missing chunks. It never recreates the
index, and on an index that does not exist yet it is a normal fresh build. The
ids match across runs because every decision is cut whole, so they do not
depend on the scroll order.

The other options are `--source` (comma-separated keys; default all section
sources), `--batch-size` (default 128), `--limit` (max chunks per source),
`--recreate` (drop and rebuild the index) and `--dry-run` (read and count only).
A source that fails is reported and skipped; the others still run.

`--recreate` deletes the index(es) behind the alias by their own names
(Elasticsearch refuses to delete through an alias), or the concrete
`<source>_sections` of an older build, then creates a new version behind the
alias. The source has no section index until the rebuild has written its chunks
again (its projects use the generic pipeline meanwhile), so run it in a
maintenance window.
Building the new version beside the old one and swapping at the end was not
chosen: it needs disk for both, and an interrupted build could not be resumed
with `--skip-existing`, which reads the index the alias names. `--recreate`
refuses, before anything is read or embedded, when the alias names an index
that is not one of its versions (`<source>_sections-<digits>`).

Once a build is complete, merge the index:
`python manage.py reindex_sections --source <source>` (the command prints it at
the end). Until then each chunk written may also keep its whole source, vector
included, as Elasticsearch's recovery source (see
[Compact section indexes](#compact-section-indexes-reindex_sections)), up to
about three times the merged size.

### Questions to the decisions do not use the vectors

Until 31 December 2026 a project over one source with a section index was
answered from the chunks closest to the question, about 40 % of a decision. Each
decision is now read whole. On 64 answers over 32 decisions (Geneva chambers and
ATF), a blind comparison preferred the whole decision for 52 and the chunks for
4; faithfulness rose from 0.94 to 0.98. The `<source>_sections` indexes serve «
similar decisions » on the theme map alone.

### Building a source's section index on a deployment

The searches by meaning take in a source as soon as its `<source>_sections`
index holds chunks; there is no flag. Build it on the target after a normal deploy:

```bash
# 1. Build the ES section index(es): cut the source's decisions and embed them
#    with HYBRID_EMBED_ENGINE (default openai: needs OPENAI_API_KEY and is
#    billed per token). Start small to smoke-test, then run the full corpus.
makim django.embed-sections --source atf --limit 200   # first look
makim django.embed-sections --source atf               # the whole source

# 1b. If the build stops part-way (e.g. the API credits run out), resume with
#     manage.py: the makim task does not pass --skip-existing, and re-running
#     it re-embeds every chunk. From src/backend/, with .env exported:
python manage.py embed_sections_to_es --source atf --skip-existing
#     or in the app container (what the makim task does with USE_CONTAINER=true):
sugar compose run --service literev \
  --cmd "python manage.py embed_sections_to_es --source atf --skip-existing" -- --rm
```

The embed step is deliberately **not** run automatically by `deploy_now.sh`: it
is a large one-time job per source.

**Note on the embedding model:** the section indexes use one engine,
`HYBRID_EMBED_ENGINE` (default `openai`: `text-embedding-3-large`, 3072-dim), to
build the index and to embed queries, so the whole section corpus shares one
vector space. `HYBRID_EMBED_ENGINE=hactar` moves both sides to Hactar's
`HACTAR_EMBED_MODEL` (`mxbai-embed-large`, ~1024-dim), but an index's `dims` are
fixed when it is created, so switching engines means rebuilding every section
index with `--recreate`.

## Compact section indexes (`reindex_sections`)

### Why

The section indexes built before mapping version 1 store each chunk's vector
twice: indexed (what `knn` reads) and as JSON text in `_source`. On production
(December 2026), with 3,072-dim `int8_hnsw` vectors:

| Index                             | Chunks    | Store   | Per chunk | Compact, estimated |
| --------------------------------- | --------- | ------- | --------- | ------------------ |
| `atf_sections`                    | 350,278   | 16.0 GB | 45.7 KB   | about 5.7 GB       |
| `chambre_penale_sections`         | 542,594   | 24.2 GB | 44.6 KB   | about 8.9 GB       |
| `chambre_civile_sections`         | 1,400,230 | 62.4 GB | 44.6 KB   | about 22.9 GB      |
| `chambre_administrative_sections` | 2,205,569 | 99.7 GB | 45.2 KB   | about 36.1 GB      |
| total                             | 4,498,671 | 202 GB  |           | about 74 GB        |

What a compact chunk keeps, measured on a local index of 30,000 random
3,072-dim chunks (Elasticsearch 8.14, the production version):

- the raw float32 vector, 12,288 bytes (4 per dimension), which `int8_hnsw`
  keeps on disk to quantize again at each merge;
- its int8 copy, 3,072 bytes plus a correction per vector, which the HNSW
  search reads;
- the HNSW graph, under 100 bytes per chunk;
- in all 15.4 KB of vector data per chunk, plus the text, ids and doc values
  (about 0.5 to 1.5 KB per chunk for these sections).

The estimate the command prints is 5 bytes per dimension plus 1 KB per chunk
(16.4 KB at 3,072 dims), a little above what was measured. The rest of today's
45 KB, about 29 KB, is the vector's JSON text in `_source`, compressed. Nothing
about the vectors changes: the copy indexes the same float32 values, read from
the old `_source`, with the same `dims`, similarity and index options. No
dimension is cut and nothing is embedded again. The int8 quantiles are computed
again per segment, as on every merge of the old index, so kNN scores may move in
the last decimals.

Building `bundesgericht` (180,248 decisions) compact from the start: at the ATF
rate of about 17 chunks per decision, about 3.1 million chunks, so about 50 GB
once merged (about 140 GB in the old format).

### What `reindex_sections` does

For each `<source>_sections`, smallest first:

1. **Copy.** `_reindex` inside Elasticsearch into
   `<source>_sections-<timestamp>`, created with `section_copy_mapping` (the
   vector out of `_source`), the old index's number of shards, **no replica and
   no refresh** (replicas indexed with the primary would build every HNSW graph
   twice and need their disk from the start), in batches of 250 chunks.
2. **Finish.** Give the copy the old index's replicas (its
   `auto_expand_replicas` rule, else its `number_of_replicas`) and
   `refresh_interval` (the replicas are then copied from the primary as
   files), refresh it, check that **every chunk of the copy has a vector** (an
   `exists` count equal to the old count), and wait until the copy is as
   healthy as the old index (green, or yellow on a one-node cluster with
   replicas; it gives up after an hour).
3. **Swap.** The `reindex_case_law` checks (the alias still names the index it
   copied, the copy holds as many chunks), then one `_aliases` call points the
   alias at the copy and **deletes the old index**. Any failure up to here,
   Ctrl-C included, cancels the copy and deletes it: the source is left as it
   was.
4. **Merge.** Wait until every shard copy's retention lease has passed the
   copy's last operation (Elasticsearch syncs them every 30 s; it gives up after
   10 minutes), flush, and force-merge the copy: into one segment per shard by
   default, into at most N with `--max-segments N`, not at all with
   `--no-merge` (see [Choosing the merge](#choosing-the-merge)).

Step 4 is what frees the disk. When `_source` is filtered, Elasticsearch keeps
each newly written document's whole original source as `_recovery_source`, for
replicas and peer recoveries, until a merge rewrites the document after every
retention lease has passed it. Right after a short copy, the copy is as large as
the old index (measured on 30,000 chunks: 62.5 KB per chunk against 63.7 KB).
During a long one, Elasticsearch's own merges already drop it from the older
chunks: they run all along the copy, and a flush (every minute) and the leases
(every 30 s) soon pass the chunks they rewrite. The recent segments, the
smallest, keep it. After a merge into one segment, 15.4 KB per chunk. Merging
before the swap would need the old index, the copy and the merged copy at once;
after it, the peak stays at one extra copy of the index. A merge that fails
leaves the copy swapped in, complete and searchable, only large: the command
exits with an error, and running it again for that source merges it.

Indexes already compact are never copied, even with `--force`: their `_source`
has no vector, so the copy would have none (the command refuses). They are
merged when a shard has more segments than the merge leaves (one built by
`embed_sections_to_es`, one left by `--max-segments` or `--no-merge`, or one
whose merge failed), and skipped otherwise. A merge does not rewrite a shard
that has no more segments than it leaves, so a small index whose copy ends in
one segment per shard keeps its recovery source; the production indexes are far
too large for that.

### Choosing the merge

| Option                       | What it rewrites                                                                               | Disk freed                                                         | Cost                                                                                                                                               |
| ---------------------------- | ---------------------------------------------------------------------------------------------- | ------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--max-segments 1` (default) | every chunk, into one segment per shard                                                        | all the recovery source                                            | each shard's HNSW graph built again over all its chunks: hours to days on the largest indexes when their int8 vectors do not fit in the page cache |
| `--max-segments N`           | the smallest segments of each shard, as many as it takes to leave N (none when it has no more) | theirs; after a long copy, most of what the copy's own merges left | one HNSW graph per shard over the chunks of those segments                                                                                         |
| `--no-merge`                 | nothing                                                                                        | only what the copy's own merges dropped                            | none                                                                                                                                               |

What the measurements say (Elasticsearch 8.14, the production version):

- **A merge into N segments only rewrites the smallest ones.** Six segments of
  3,000, 1,500, 800, 400, 200 and 100 chunks merged into 3: the four smallest
  became one segment and lost their recovery source, the two largest kept
  theirs (8.3 MB of the 11.1 MB stayed). A second merge into 3 did nothing; a
  merge into 1 dropped it all. The disposable-cluster test
  `test_a_merge_into_several_segments_keeps_the_rest` checks this.
- **A long copy sheds most of it by itself.** A scaled model of a production
  copy: 60,000 chunks of 256 dims, the copy slowed down to 6 minutes, with
  flushes every 10 s and merges capped at 60 MB to stand for the production
  minute and 5 GB. The old index was 328.9 MB; right after the copy, 175.2 MB
  (65.5 MB of recovery source left, in the ten most recent, smallest segments);
  merged into 10 segments, 148.5 MB (42.2 MB left, 2.8 s); merged into one,
  86.4 MB (none left, 34 s).
- **On the 15 GB VM, one segment is what hurts.** The merge of
  `chambre_penale_sections` (542,594 chunks) into one segment ran for over 7
  hours, reading the disk and writing nothing for hours: building its HNSW graph
  reads the int8 vectors (1.7 GB) at random, and they did not stay in the page
  cache. `chambre_civile` (1.4 million chunks, 4.3 GB of int8 vectors) and
  `chambre_administrative` (2.2 million, 6.8 GB) would take days.

So, on a host of about 15 GB of RAM, compact the indexes above about 500,000
chunks with **`--max-segments 10`**, and the smaller ones (`atf`) with the
default. Elasticsearch's own merges make segments of up to 5 GB, which hold most
of the chunks and little recovery source; ten leaves the largest of them and
rewrites the recent ones. With 10 segments a kNN search visits up to ten graphs
per shard: the section RAG's search, filtered to one decision, barely notices;
an unfiltered one is slower. After the merge the
command prints the store and, when it is still more than 25 % above the
estimate, about what a merge into one segment would leave.

A later merge into one segment frees the rest and speeds up kNN. Run it
off-hours, once per source: `python manage.py reindex_sections --source <source>`
(it waits for the leases and flushes first). `--dry-run` shows what it rewrites
(chunks and GB, the int8 vectors its graph build reads) and the disk after.
RAG keeps working meanwhile, but the merge loads the disk and cannot be
cancelled: only a restart of the node stops it, which leaves the index complete
and searchable, as it was before the merge.

`--no-merge` stops after the swap. A `--dry-run --max-segments N` for a few N
then shows what each merge would rewrite and leave, read from the index's
segments, and a run with the chosen N does it.

With `--max-segments` above 1 or `--no-merge`, the dry run shows the disk after
each source as a range: compacted, or as large as before (all that such a merge
guarantees until the copy is made). The peaks of the following sources count
the upper end.

**Never `_reindex` or `_update_by_query` a compact index, nor change its
documents with the `_update` API**: these read `_source`, so the result has no
vectors. The command refuses to copy one, and no code path does it. Move a
compact index to another cluster with a snapshot (not with the remote
`_reindex` of [deployment-hetzner.md](deployment-hetzner.md), which suits the
case-law indexes only), or rebuild it with `embed_sections_to_es --recreate`.

### Runbook: compacting production

Production is one Elasticsearch node on the Hetzner VM (8.14.3, 294 GB disk,
222 GB used, no replicas; see [infrastructure.md](infrastructure.md)). A node's
default disk watermarks apply unless set otherwise: low 85 %, high 90 %, flood
stage 95 %. At the flood stage Elasticsearch blocks writes to every index on the
node (it lifts the block itself below the high watermark): a copy that reaches
it fails and is deleted, but imports fail meanwhile too. A copy needs room for a
second copy of its index until the swap deletes the old one, so work one source
at a time, smallest first: each one frees room for the next.

Run the commands from `src/backend/` in the app container (or
`makim django.reindex-sections …` with the same options).

**0. Before you start.**

- Pause the writers of these section indexes: no `embed_sections_to_es` run for
  these sources. RAG questions keep working: the alias always names a complete
  index (a search running at the moment of a swap may fail).
- Rollback after a swap means rebuilding the index with
  `embed_sections_to_es --recreate`, which embeds every chunk again and is
  billed. To avoid that, snapshot the four indexes first if a repository on
  **another disk** is registered (`GET _snapshot`); one on the same disk would
  take the room the compaction needs. A failure before the swap needs no
  rollback: the copy is deleted and the source left as it was.
- Note what step 3 compares: the chunk counts
  (`GET _cat/indices/*_sections*?v&h=index,docs.count,pri.store.size,store.size`)
  and one probe vector per source, read while `_source` still holds it:

  ```bash
  # $ES: however you reach Elasticsearch on the VM, with its credentials.
  for s in atf chambre_penale chambre_civile chambre_administrative; do
    curl -s "$ES/${s}_sections/_search?size=1" -H 'Content-Type: application/json' \
      -d '{"_source":["record_key","section_vector"]}' > "/tmp/${s}_probe.json"
  done
  ```

**1. Plan.**

```bash
python manage.py reindex_sections --all --dry-run --migrate-concrete-index
```

It lists the sources smallest first with their chunks, dims, replicas, store
size (primaries and total) and estimated size once compacted, the merge that
would follow and its cost, and the disk used at each one's peak and after it
(summed over the data nodes, counting the sources before it as compacted), then
each node's free disk and the watermarks in force. With the figures above and
the default merge into one segment:

| Source                            | Peak used       | After           |
| --------------------------------- | --------------- | --------------- |
| (start)                           |                 | 222.0 GB (76 %) |
| `atf_sections`                    | 238.0 GB (81 %) | 211.7 GB (72 %) |
| `chambre_penale_sections`         | 235.9 GB (80 %) | 196.4 GB (67 %) |
| `chambre_civile_sections`         | 258.8 GB (88 %) | 156.9 GB (53 %) |
| `chambre_administrative_sections` | 256.6 GB (87 %) | 93.3 GB (32 %)  |

Keep a margin of about 10 GB above the peak for the copy's translog and for
merges, which write a merged segment (up to 5 GB) before deleting its parts. Do
not start a source whose peak plus that margin reaches the flood stage (279 GB
here); stay below the high watermark (265 GB) where you can. Anything else
written to the disk meanwhile counts too. The indexes built before aliases are
concrete, hence `--migrate-concrete-index`. Plan each large source again with
the merge it will get (`--source chambre_civile --dry-run --max-segments 10`):
its disk after is then a range, and the next source's peak counts its upper end
(the index as large as before).

**2. Compact, one source at a time.** On the 15 GB VM, the three chambers merge
into 10 segments ([Choosing the merge](#choosing-the-merge)):

```bash
python manage.py reindex_sections --source atf --migrate-concrete-index
python manage.py reindex_sections --source chambre_penale --migrate-concrete-index --max-segments 10
python manage.py reindex_sections --source chambre_civile --migrate-concrete-index --max-segments 10
python manage.py reindex_sections --source chambre_administrative --migrate-concrete-index --max-segments 10
```

Run them in `tmux` or `screen`: the copy of `chambre_administrative` takes hours
(locally, about 250 chunks per second copied and 320 per second merged into one
segment while the vectors fit in memory). Between two sources, check the disk
(`GET _cat/allocation?v`) and the previous source (step 3). `--all` does the
same in one run, smallest first, without stopping for those checks, and with one
merge for every source.

The command prints the copy's progress, then
`atf_sections: N documents, alias now points to atf_sections-<timestamp> (removed atf_sections). atf_sections-<timestamp> merged into 1 segment(s): store … primaries, … total.`
After a merge into more segments, or `--no-merge`, the line ends with what a
merge into one segment would leave when the index is still more than 25 % above
it (`About … GB total once merged into one segment per shard …`). Ctrl-C during
the copy cancels the copy and deletes it; during the merge, the merge goes on in
Elasticsearch (run the command again later: it merges an index left unmerged).

A merge into one segment that runs for too long (`chambre_penale_sections`,
December 2026: over 7 hours) cannot be cancelled. Follow it with
`GET _tasks?actions=*forcemerge*&detailed` and
`GET _cat/segments/chambre_penale_sections*?v`. Either let it finish, or restart
Elasticsearch, the only way to stop it: searches fail until the node is back,
and the index stays complete and searchable as it was before the merge. Then
`python manage.py reindex_sections --source chambre_penale --dry-run --max-segments 10`
shows what a merge into 10 would rewrite, and the same command without
`--dry-run` runs it.

**3. Verify each source.**

```bash
# The alias names one version, with as many chunks as before, near the estimate.
curl -s "$ES/_cat/aliases/atf_sections?v"
curl -s "$ES/_cat/indices/atf_sections*?v&h=index,docs.count,pri.store.size,store.size"
# Mapping version 1 with the vector out of _source; one segment per shard (at
# most 10 with --max-segments 10).
curl -s "$ES/atf_sections/_mapping" | jq '.[].mappings | {_meta, _source}'
curl -s "$ES/atf_sections/_stats/segments" | jq '._all.primaries.segments.count'
# Every chunk has a vector: the same number as docs.count.
curl -s "$ES/atf_sections/_count" -H 'Content-Type: application/json' \
  -d '{"query":{"exists":{"field":"section_vector"}}}'
# A chunk's _source has no vector.
curl -s "$ES/atf_sections/_doc/$(jq -r '.hits.hits[0]._id' /tmp/atf_probe.json)" | jq '._source | keys'
# kNN with the probe vector finds the probe chunk first, with a score near 1.
jq '{knn: {field: "section_vector", k: 5, num_candidates: 100,
           query_vector: .hits.hits[0]._source.section_vector,
           filter: [{term: {record_key: .hits.hits[0]._source.record_key}}]},
     _source: ["section"]}' /tmp/atf_probe.json \
  | curl -s "$ES/atf_sections/_search" -H 'Content-Type: application/json' -d @- \
  | jq '.hits.hits[] | {_id, _score}'
jq '.hits.hits[0]._id' /tmp/atf_probe.json
```

Then the source's chunk count (`GET <source>_sections/_count`).

**4. Afterwards.** Take a new snapshot if you keep them: one taken before holds
the old format. Merge `bundesgericht_sections` once its build is complete:
`python manage.py reindex_sections --source bundesgericht` (`--dry-run` shows
what the merge rewrites and the size it should reach; on the 15 GB VM, add
`--max-segments 10`: about 3.1 million chunks). When the disk or kNN speed calls
for it, merge the indexes left in 10 segments into one, off-hours, one source
per night: `python manage.py reindex_sections --source chambre_civile`
(`--dry-run` first).

**Rollback.** A failure before the swap needs none. After the swap the old index
is gone, and the copy holds the same vectors, so there is normally nothing to
roll back. To return to the old index anyway, delete the version the alias
names (which removes the alias) and restore `<source>_sections` from the
snapshot of step 0, or rebuild it with
`embed_sections_to_es --source <source> --recreate`.
