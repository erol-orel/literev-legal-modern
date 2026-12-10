# Hybrid retrieval (BM25 + dense) → rerank

This note answers a concrete question: **how should decisions be retrieved and
ranked, which method is fastest, which recalls the most, and should the dense
side run on Hactar or on the VM?** It also specifies exactly what it would take
to turn hybrid retrieval on for the results table, because — unlike reranking —
it is **not** a flag-flip: it requires re-indexing the corpus with vectors.

Two pieces have shipped: section RAG can read its chunks from Elasticsearch
instead of ChromaDB, with a plain dense kNN query (see
[Section RAG retrieval on Elasticsearch](#section-rag-retrieval-on-elasticsearch)),
and the research assistant can add a dense leg to its case-law search, fused
with BM25 client-side (see
[The research assistant's dense leg](#the-research-assistants-dense-leg),
behind `RESEARCH_DENSE_ENABLED`, off by default).

## Where we are today

The retrieval pipeline for the results table is:

```
Elasticsearch BM25 (lexical)  →  cross-encoder rerank of top-K  →  top-N
```

- **BM25** is the only _candidate generator_. A decision is retrievable only if
  it shares tokens with the query (after the boolean-query parsing in
  `lr-query`). Elasticsearch stores the raw document; there is **no
  `dense_vector` field** in the search indexes (see
  `libs/etl.py::DataLoader.load_into_es`).
- **Reranking** (`libs/reranking.py`, shipped, `RERANK_ENABLED`) reorders the
  BM25 top-K by semantic relevance with a cross-encoder. See
  [`reranking.md`](./reranking.md).
- The **dense** vectors that do exist serve the RAG answer path, not candidate
  generation for the results table: the ChromaDB section embeddings
  (`libs/chroma_utils.py`, `libs/rag_classes.py`) and their copy in the
  Elasticsearch `<source>_sections` indexes, read behind
  `HYBRID_RETRIEVAL_ENABLED` (`libs/es_section_retrieval.py`).

The key consequence: **reranking cannot recover a decision BM25 never
returned.** It fixes _ordering_, not _recall_. If the query and a relevant
decision share no surface tokens — synonymy ("congé" vs "résiliation"),
paraphrase, or cross-lingual (a French query over a German BGE) — BM25 drops it
before the reranker ever sees it. That gap is exactly what a dense retriever
closes. A model-written passage searched with BM25 (HyDE without the dense leg)
does not: the research assistant tried it, read fewer relevant decisions with
it and dropped it ([rag-evaluation.md](rag-evaluation.md)).

## The four pipelines, on speed and recall

Numbers below are order-of-magnitude, drawn from public first-stage retrieval
benchmarks (BEIR / MS MARCO style) and this stack's shape (Swiss multilingual
legal text, a top-K rerank on CPU). Treat them as _relative_ guidance; the
[benchmark harness](#measuring-it-on-the-vm) produces real numbers for this
corpus.

| Pipeline                       | Recall@50 (relative)                         | Added latency / query   | Infra needed                                                 |
| ------------------------------ | -------------------------------------------- | ----------------------- | ------------------------------------------------------------ |
| **1. BM25 only**               | baseline                                     | ~10–30 ms (ES)          | none (today)                                                 |
| **2. BM25 → rerank** (shipped) | **same candidates**, much better ordering    | +150–400 ms (CPU, K=50) | reranker on VM                                               |
| **3. Hybrid BM25+dense, RRF**  | **+10–25 pts** on paraphrase / cross-lingual | +20–60 ms (added kNN)   | dense vectors in ES; client-side fusion or a paid ES license |
| **4. Hybrid → rerank**         | best recall **and** ordering                 | +170–460 ms             | both                                                         |

Reading the table:

- **Fastest:** BM25 only. Hybrid adds a second (kNN) query. Elasticsearch's
  native `rrf` retriever runs both legs and fuses them server-side, but it is a
  paid feature: on the VM's basic license it returns 403. On the basic license
  the two legs are two searches fused in Python, so the added cost is one more
  kNN round trip — still tens of ms, small next to the reranker.
- **Highest recall:** anything with the **dense** branch (3 or 4). This is the
  only lever that raises recall; reranking (2) does not. On multilingual legal
  corpora the dense branch is worth the most precisely where BM25 is weakest —
  French↔German↔Italian and synonym-heavy legal phrasing.
- **Best overall:** **4 — hybrid → rerank.** Dense widens the candidate net, RRF
  fuses lexical + semantic robustly, and the cross-encoder gives the final
  precise ordering. Latency stays dominated by the reranker you already accepted
  for (2), so going from 2→4 is almost free on the clock while adding the recall
  that 2 can't.

### Why RRF (not a weighted score sum)

Reciprocal Rank Fusion combines the two result lists by _rank_, not by score:
`score(d) = Σ 1 / (k + rank_i(d))`. BM25 scores and cosine similarities live on
different, non-comparable scales, so a weighted sum needs per-query tuning and
is brittle. RRF needs no score normalization and is the robust default. Keep the
cross-encoder as the final precision stage on top of the fused set.

RRF does not need Elasticsearch's `rrf` retriever: the formula is a few lines
over two ranked lists. The native retriever is a licensed feature that the VM's
basic license rejects with a 403, so on this deployment the fusion has to run
client-side unless the license changes.

## Hactar or the VM for the dense vectors?

The dense branch needs an embedding model to (a) embed every decision once at
index time and (b) embed each query at search time.

**Recommendation: embed on-prem with Hactar's `mxbai-embed-large`, index the
vectors into the VM's Elasticsearch.**

- **Privacy first.** Decision text is privileged. Hactar (`hactar.unige.ch`) is
  the university's own gateway; `mxbai-embed-large` (~1024-dim) is multilingual
  and strong enough for _first-stage_ dense recall — the cross-encoder cleans up
  final ordering, so the dense model only has to get relevant docs into the
  candidate set, not rank them perfectly.
- **Cost.** On-prem embeddings are free per query; OpenAI
  `text-embedding-3-large` (used for the ChromaDB section RAG) is higher quality
  (3072-dim) but costs per token and sends the corpus off-prem — an easy no for
  bulk-embedding the whole lexical corpus.
- **Consistency.** You must use the **same** model for index-time and query-time
  embeddings, and the ES `dense_vector` `dims` must match the model (1024 for
  mxbai). Re-embedding the corpus if you later switch models is the expensive
  part — pick mxbai and stay.

Do **not** use Hactar for reranking (it has no cross-encoder endpoint; see
`reranking.md`) — only for embeddings. Reranker stays on the VM.

This recommendation is for the planned decision-level index behind the results
table, which has not been built. The section indexes that did ship use
`HYBRID_EMBED_ENGINE`, which defaults to OpenAI (`text-embedding-3-large`,
3072-dim): the Geneva chambers' Chroma section vectors were built with OpenAI,
and the migration stays in that vector space.

## What it takes to turn on for the results table (rollout)

Hybrid candidate generation is a deliberate, VM-validated project, not a config
flag, because step 2 rewrites the index:

1. **Mapping.** Add a `dense_vector` field (`dims: 1024`, `index: true`,
   `similarity: cosine`) to each search index's mapping.
2. **Re-index with vectors.** Extend the ingest (`libs/etl.py`) to embed each
   decision via Hactar at load time and write the vector alongside the document.
   This is a full re-index of the corpus — the costly, one-time step.
3. **Query.** Run the BM25 leg and a `knn` leg on the query embedding and fuse
   them with RRF. Elasticsearch's single-request version (an `rrf` retriever)
   needs a paid license; on the VM's basic license, send the two searches
   separately and fuse the ranked lists client-side (the unused `rrf` body
   builder was removed from `lr_search.hybrid`). Route the results table + RAG
   candidate selection through
   it behind a flag of its own (`HYBRID_RETRIEVAL_ENABLED` already gates the
   section RAG path below), falling back to today's BM25 path when off or on any
   error (same safety contract as reranking).
4. **Keep the reranker last.** Feed the fused top-K into
   `reranking.rerank_documents` unchanged.

Ship it flag-gated and default-off, exactly like reranking, so it is safe to
merge before the re-index has run on a given environment.

## What is implemented

### Builders (`lr_search.hybrid`, `lr_search.indexing`)

`lr_search.hybrid` holds the mapping builders: pure dict transforms,
unit-tested without a cluster. `section_index_mapping(dims)` puts the BM25
`text` _and_ the quantized (`int8_hnsw`) `section_vector` on one document, so
lexical and dense retrieval can hit one store. The vector is indexed but left
out of the stored `_source` (`_source.excludes`), and `_meta.lr_section_mapping`
records `SECTION_MAPPING_VERSION` (1); see
[Compact section indexes](#compact-section-indexes-reindex_sections).
`section_copy_mapping` turns an older index's mapping into that one (same
fields, same vector `dims`, similarity and index options) and
`vectors_in_source` tells whether an index still stores its vectors in
`_source`. There is no fused query builder:
the `rrf` retriever returns 403 on the VM's basic license, so the planned
candidate generation fuses client-side (see the rollout above).

`lr_search.indexing` is the write-side companion: `section_document(…)` builds
the `_source` (BM25 `text` + the dense `section_vector` on one document),
`section_doc_id(…)` gives each chunk a stable id, `bulk_index_action(…)` and
`iter_section_bulk_actions(…)` turn chunks into ES bulk actions, and
`iter_batches(…)` streams the corpus without holding it in memory. On the read
side, `group_hits_by_section(…)` turns hits back into per-section blocks.

### Building the section indexes (`embed_sections_to_es`)

`manage.py embed_sections_to_es` is the Chroma → ES migration bridge. For each
section source it:

1. **Reads the existing section chunks.** The default `--reader sqlite` opens
   Chroma's SQLite store (`chroma.sqlite3`) read-only and streams its metadata
   segment, so it never loads the HNSW index; loading that index runs out of
   memory on large collections (`chambre_administrative` has more than 2M
   chunks). `--reader chroma` goes through the Chroma client instead.
   `--reader es` needs no Chroma: it scrolls the source's case-law index and
   cuts each decision into chunks with `lr_legal.section_chunks`. Its parts,
   found by `split_decision` from their headings, give the sections: the text
   before the facts (an ATF's headnote, the Regeste) is `Majeure`, the facts
   `Mineure-Faits`, the reasoning `Mineure-Subsommation` and the operative
   part `Conclusion`; a decision whose parts cannot be placed is one
   `Mineure-Subsommation` block. Each part is cut at line breaks into chunks of
   at most 1,200 characters. On 200 random ATF, 99 % split into their parts
   and 98 % have a headnote, about 17 chunks of 900 characters per decision
   (the Geneva chunks, classified sentence by sentence, average 132).
2. **Re-embeds the text** with `settings.HYBRID_EMBED_ENGINE` (default `openai`:
   `text-embedding-3-large`, 3072-dim). `--engine openai|hactar` overrides it
   for one run.
3. **Bulk-indexes** `text` + `section_vector` into `<source>_sections`. On the
   first write it creates `<source>_sections-<timestamp>` with the dims of the
   embedded vectors and points the alias `<source>_sections` at it; writes,
   `--skip-existing` and every reader go through the alias. An index built
   before aliases were used (a concrete `<source>_sections`) is written to as
   it is.

Each chunk's id is derived from its decision, its section and its position in
that section, so a re-run overwrites in place instead of duplicating. A plain
re-run still re-embeds, and pays for, every chunk. `--skip-existing` resumes an
interrupted run instead: for each batch it asks Elasticsearch which ids are
already indexed and embeds only the missing chunks. It never recreates the
index, and on an index that does not exist yet it is a normal fresh build. The
ids match across runs because the SQLite reader always yields chunks in the same
order; the `es` reader cuts every decision whole, so its ids do not depend on
the scroll order either.

The other options are `--source` (comma-separated keys; default all section
sources), `--batch-size` (default 128), `--limit` (max chunks per source),
`--recreate` (drop and rebuild the index) and `--dry-run` (read and count only).
A source that fails is reported and skipped; the others still run.

`--recreate` deletes the index(es) behind the alias by their own names
(Elasticsearch refuses to delete through an alias), or the concrete
`<source>_sections` of an older build, then creates a new version behind the
alias. The source has no section index until the rebuild has written its chunks
again, so run it in a maintenance window or with `HYBRID_RETRIEVAL_ENABLED` off.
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

### Section RAG retrieval on Elasticsearch

With `HYBRID_RETRIEVAL_ENABLED=true` (default off), the section-RAG worker
(`rag_pdf.get_answer_document_worker`) reads each decision's chunks from
Elasticsearch through
`literev.libs.es_section_retrieval.get_best_section_chunks_es`:

- The question is embedded once per RAG run (`embed_section_query`) with
  `HYBRID_EMBED_ENGINE`, the engine the index was built with.
- For each decision, one plain dense `knn` query runs over `section_vector` in
  `<source>_sections`, filtered to that decision's `record_key`. It returns
  `HYBRID_SEARCH_SIZE` hits (default 40, with
  `num_candidates = max(3 × size, 100)`).
- The hits are grouped into the same `{section: [text, …]}` blocks the Chroma
  path returns, with at most `HYBRID_TOP_K_PER_SECTION` chunks per section
  (default 8).

There is no BM25 leg and no RRF. The RRF retriever returned 403 on the VM's
basic license (#79), and within a single decision the dense leg already picks
out the relevant chunks; the Chroma path it replaces was dense-only too. With
the flag off, the Chroma path is used unchanged. With it on, there is no
fallback to Chroma: if retrieval fails for a decision, that decision gets the
worker's empty default answer. On either path, a decision the index holds no
chunk of (outside the Majeure), such as one a Geneva chamber received from
entscheidsuche after its index was built, is cut into sections from its own
text instead (`lr_legal.question_section_chunks`: per section the 8 chunks
sharing most words with the question, in text order).

The section-vs-generic dispatch follows the same flag: with it on, a project's
source gets the section pipeline when its `<source>_sections` index exists and
is non-empty (`es_section_retrieval.has_section_index`), so a missing or
damaged Chroma store no longer downgrades the Geneva chambers to the generic
pipeline. `manage.py rag_section_status` reports the store in use and its
counts.

### The research assistant's dense leg

The research assistant's case-law search is BM25 only unless
`RESEARCH_DENSE_ENABLED=true`. With it on, the same `<source>_sections`
indexes serve candidate generation across decisions (the contract is in
[legal-research.md](legal-research.md), « Semantic searches (the dense leg) »):

- The texts are each issue's statement with the facts as stated, and the
  whole question: at most nine, embedded in **one** request with
  `HYBRID_EMBED_ENGINE` (`es_section_retrieval.embed_section_queries`, 20 s
  timeout), only when a selected source's section index holds chunks (one
  `count` over the `<source>_sections` aliases first).
- One plain `knn` sub-search per text and court level (federal, cantonal,
  international: practice has no section index), all in one `msearch`
  (`k` = `RESEARCH_DENSE_K`, 50; `num_candidates` =
  `RESEARCH_DENSE_NUM_CANDIDATES`, 200), returning the chunks' `record_key`,
  `source` and `text` (the vector is not in `_source`).
- Chunks are grouped per decision (best chunk score, up to three closest
  chunks as passages) and the decisions' metadata read from their case-law
  indexes with one `mget` (`literev/libs/research/similar.py`).
- Fusion is client-side, by rank within each court level, in the engine
  (`lr_research.case_law.merge_hits`): a semantic search counts as one more
  search, weighted `SIMILAR_WEIGHT` (1.0). No `rrf` retriever, no score sum:
  BM25 and cosine scores are not on one scale.
- It fails open: any failure is logged by type and the research goes on with
  BM25. It runs beside the keyword searches, so it adds about the embedding
  request's time to the case-law stage only when that request is slower than
  the keyword searches.

A source gets the dense leg once its section index is built; the federal
courts' (`bundesgericht`) follows when it is. Measure it with the replay
(`python scripts/replay_retrieval.py … --dense` against `--no-dense`, see
[legal-research.md](legal-research.md)) before switching it on.

### Enabling it on a deployment

ES section retrieval is one idempotent build step plus a flag, done on the
target after a normal deploy:

```bash
# 1. Build the ES section index(es). Reads Chroma's SQLite store and re-embeds
#    with HYBRID_EMBED_ENGINE (default openai: needs OPENAI_API_KEY and is
#    billed per token). Start small to smoke-test, then run the full corpus.
makim django.embed-sections --source chambre_civile --limit 200   # first look
makim django.embed-sections                                       # all sources

# 1b. If the build stops part-way (e.g. the API credits run out), resume with
#     manage.py: the makim task does not pass --skip-existing, and re-running
#     it re-embeds every chunk. From src/backend/, with .env exported:
python manage.py embed_sections_to_es --skip-existing
#     or in the app container (what the makim task does with USE_CONTAINER=true):
sugar compose run --service literev \
  --cmd "python manage.py embed_sections_to_es --skip-existing" -- --rm

# 2. Verify answer parity against the Chroma path (ask a few known questions,
#    or run the offline harness — see docs/rag-evaluation.md).

# 3. Flip the flag and redeploy once parity looks good: set
#    HYBRID_RETRIEVAL_ENABLED=true in .env (and keep HYBRID_EMBED_ENGINE equal
#    to the engine the index was built with), then
./scripts/deploy_now.sh --skip-deps --skip-build
```

The embed step is deliberately **not** run automatically by `deploy_now.sh` — it
is a large one-time job, and the flag stays a manual opt-in so retrieval only
switches to Elasticsearch after parity is confirmed. Once it is, the ChromaDB
path can be retired.

**Note on the embedding model:** the ES path uses one engine,
`HYBRID_EMBED_ENGINE` (default `openai`: `text-embedding-3-large`, 3072-dim), to
build the index and to embed queries, so the whole section corpus shares one
vector space. `HYBRID_EMBED_ENGINE=hactar` moves both sides to Hactar's
`HACTAR_EMBED_MODEL` (`mxbai-embed-large`, ~1024-dim), but an index's `dims` are
fixed when it is created, so switching engines means rebuilding with
`--recreate`. The per-source `SECTION_EMBED_ENGINE` split (OpenAI for the Geneva
chambers, `FEDERAL_EMBED_ENGINE` for the federal courts) lives only in the
Chroma path and is removed when Chroma is retired, not as a separate step.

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
an unfiltered one (the research dense leg) is slower. After the merge the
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

Then `python manage.py rag_section_status` (the source's chunk count) and, with
`HYBRID_RETRIEVAL_ENABLED` on, a RAG question on a project of that source.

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

## Measuring it on the VM

`scripts/bench_retrieval.py` is a standalone benchmark (plain `elasticsearch`
client, no Django) that reports **latency percentiles** and, given a small
labelled query→relevant-record_key set, **recall@k** for BM25 today and for the
hybrid query once vectors are indexed. Run it against the live index after each
rollout step to replace the order-of-magnitude table above with real numbers for
this corpus:

```bash
# latency only (works today, BM25):
python scripts/bench_retrieval.py --index <index> --queries scripts/bench_queries.sample.json

# with a labelled set, prints recall@k too:
python scripts/bench_retrieval.py --index <index> --queries labelled.json --k 10 20 50
```

`--mode hybrid` sends the native `rrf` retriever, so on the VM's basic license
it gets the same 403 the section path did. Until the fusion moves client-side or
the license changes, only `--mode bm25` runs there.

## Bottom line

- Reranking (shipped) was the right first move: the biggest _ordering_ win, a
  pure flag-flip, safe to leave on.
- **Hybrid → rerank is the best method** for both recall and precision, and the
  dense branch is the _only_ thing that raises recall. It is worth doing.
- It is gated on a one-time re-index of the decisions with vectors in the VM's
  Elasticsearch (the recommendation above is on-prem Hactar `mxbai-embed-large`)
  and, on the basic license, on fusing the BM25 and kNN results client-side.
  Keep the reranker as the final stage and validate the gain with
  `scripts/bench_retrieval.py`.
- Section RAG retrieval already runs on Elasticsearch, as dense kNN over the
  OpenAI section vectors migrated from Chroma, behind
  `HYBRID_RETRIEVAL_ENABLED`.
- The research assistant's case-law search can fuse a dense leg over the same
  section indexes with its BM25 searches, client-side by rank, behind
  `RESEARCH_DENSE_ENABLED` (off until the replay shows its gain).
