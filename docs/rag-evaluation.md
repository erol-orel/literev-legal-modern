# Measuring RAG answer quality

In legal work a wrong answer is a liability, not a bug ticket. You cannot
improve — or safely change — what you do not measure, so every change to
retrieval, prompts, or the embedding model should be scored
against a **fixed gold set** before it ships. `scripts/eval_rag.py` is that
scorer: standalone (no Django, no app imports), it reports the three axes a
jurist actually cares about.

## What it measures

| Metric | Question it answers |
| --- | --- |
| **Verdict accuracy** | Did the closed-question verdict (oui / non / peut-être / mixte) match the labelled answer? |
| **Citation precision / recall** | Of the decisions cited, how many were relevant; of the relevant decisions, how many were surfaced? (micro = pooled, macro = per-case average) |
| **Faithfulness** | Mean Ragas grounding score across the cited answers (already stored as `confidence_score`). |

Citation **recall** is the retrieval-quality signal — it is what search
changes move. Citation **precision** and **verdict accuracy** are the answering-quality
signals — what prompt and model changes move. Watching them separately tells
you *which* stage a change helped or hurt.

## The two inputs

Two JSON files, joined by a case `id`:

- **`gold.json`** — the labels, written once by hand: `{id, question,
  expected_verdict?, relevant_ids?}`. See `scripts/eval_gold.sample.json`.
  Everything but `id` is optional; a case with no `expected_verdict` is simply
  skipped for verdict accuracy, etc., so a partial gold set still works.
- **`predictions.json`** — one run of the pipeline over those same cases:
  `{id, verdict|counts, cited_ids, confidence_scores?}`. See
  `scripts/eval_predictions.sample.json`.

`relevant_ids` / `cited_ids` should use whatever stable id you trust to compare
decisions — the Elasticsearch `record_key` is the natural choice.

## Producing a predictions dump

Run the pipeline over each gold question (same document set as the case), then
for each `ProjectRAG` read its `stats.classification_stats.counts` for the
verdict and its `ProjectDocumentRAG` rows for the cited decisions and
`confidence_score`s. A short management command or a loop over the RAG API
(`/api/project/project-documents-rag/?project_rag=<id>`) emits the `predictions.json`
shape directly. Keep the gold set in the repo; regenerate predictions per
change.

## The loop

```bash
# 1. Baseline on the current main:
python scripts/eval_rag.py --gold gold.json --predictions before.json --json before.metrics.json

# 2. Make a change (e.g. swap the prompt), re-run the pipeline,
#    dump after.json, then:
python scripts/eval_rag.py --gold gold.json --predictions after.json --json after.metrics.json

# 3. Compare before.metrics.json / after.metrics.json — ship only if the axis
#    you targeted improved and nothing else regressed.
```

Start with 20–50 hand-labelled cases spanning the chambers and the Tribunal
fédéral, in all three languages; grow the set whenever a real answer is wrong
(add it as a case so the mistake can't silently return).

## Research memos (`lr-research`)

The legal research assistant (see [legal-research.md](legal-research.md)) has
its own gold set and scorer, because a memo is judged differently from a
verdict: a specialist checks whether it cites the provisions and leading
decisions they would cite, makes the points they would make, and holds up to its
own verification.

- **Gold set** — `scripts/research_gold_set.json`: eight questions across fields
  of law (criminal procedure, employment, tenancy, debt enforcement,
  immigration, family, data protection, civil liability) in French, German and
  Italian. Each case lists `must_cite_statutes`, `must_cite_decisions` (with
  their considérants), `key_points` a specialist would make, and the
  `verified_sources` the labels were checked against. G1 also lists
  `must_cite_awards`: five Geneva awards of detention compensation (ACPR/532/2018,
  ACPR/604/2022, ACPR/434/2014, AARP/328/2015, AARP/605/2013, each read in the
  saved runs or the engine's fixtures), so that cantonal retrieval shows. A key
  point is a string, or `{"text": …, "range": {"low": …, "tolerance": …}}` for a
  figure that must be computed as a range (G1#3: 13'700 to 27'400 fr.).
- **Candidates** — `scripts/research_gold_candidates.json`: sixteen more
  questions (G9 to G24: social insurance, construction, inheritance, road
  traffic, initial rent, maintenance after divorce, medical liability, pre-trial
  detention, expulsion, family reunification, intercantonal tax, directors'
  liability, insurance contract, child abduction, Lugano), in the same format
  with `status` `to_validate` and, where the law is unsettled, `to_check`. Their
  provisions exist in the statute index, their decisions and considérants in the
  `atf` index (30 December 2026), but no lawyer has read them: they enter the
  gold set one by one, once validated. One plan each and the searches, no memo:
  35 gold decisions of 35 found, 30 shown to the choosing model, 62 articles of
  63 planned. They are leading cases, the easiest to find.
- **Scorer** — `scripts/eval_research.py`, standalone (no Django; it imports the
  framework-free `lr_research` parsers, from the checkout when the library is
  not installed). Scorer v2 is the default; `--legacy` prints scorer v1's table,
  so earlier runs stay comparable, and the JSON output holds both (`cases` and
  `summary` are v2's, `legacy` v1's, `scorer` and `rules` the versions).

| Metric           | Question it answers (scorer v2)                                                                                                                                                                                                                                          |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Statutes**     | Of the gold provisions (one per paragraph or letter), how many are in the memo's `legal_bases`? A whole article or paragraph covers its subdivisions; the wrong paragraph does not count.                                                                                |
| Statutes, split  | `strict`: the basis names the gold paragraph and letter. `articles`: each gold article once, unweighted. `planner`: covered by a basis the planner chose; `engine`: only by a basis the engine added itself (its relevance is one of the engine's reasons, `lr_research.procedure`); `in prose`: missed by `legal_bases` but cited in the memo's own text. |
| **Decisions**    | Of the gold decisions and awards, how many did the memo retrieve and analyse (`case_law`), matched by citation? `awards` counts the awards alone. `mentioned` also counts those only named, outside `search_trace` and `case_law[].cited`.                                |
| **Pinpoints**    | Of the gold decisions retrieved that have a gold considérant, how many carry it (record pinpoint or a rule of practice)?                                                                                                                                                 |
| **Key points**   | Of the gold points, how many does the memo cover? Matched by language-neutral keywords (the decisions, articles and figures above 31 a point names), at least half of them; a `range` point by the calculation (a range, low below high, whose low end is within the tolerance). |
| **Verification** | `citations ok`; `reader ok`, the quotes, points and amounts the reading stage found in the decision's text against all it extracted (`verification.reader_verified` / `reader_total`); warnings; unsupported statements recounted with the frozen rules (below).        |
| **Practice**     | Would a lawyer use it? Page 1 (short answer, chances, confidence and next steps) within 350 words with a determined figure; deadlines with their trigger; at most four issues of at most 250 words; at most three scenarios; gaps without source keys or issue ids; no inline « (montant non vérifié) » labels; arguments on both sides. Each rule is reported as the share of memos that pass it, beside what the checks removed or left unverified. |
| **Note**         | With `--note`: the gold decisions, provisions and key points found in the text of the exported note, beside the JSON's.                                                                                                                                                 |

Statutes and decisions recall are the research-quality signals (planning,
search, citation chaining, the search after reading); key points move with the writing prompt; the
verification columns show how much the checks had to remove.

```bash
# Score memos saved as <case id>.json (the API's `result`, or the bare memo):
python scripts/eval_research.py --memos memos/ --json scores.json

# Run the engine on the gold questions first, with real ports. The factory
# returns lr_research.ResearchPorts (for example a module that calls
# django.setup() and builds the Django adapters):
python scripts/eval_research.py --ports my_ports:build --memos memos/

# One case only:
python scripts/eval_research.py --memos memos/ --only G1-crim-detention-compensation

# Scorer v1's table, to compare with runs scored before scorer v2:
python scripts/eval_research.py --memos memos/ --legacy

# The exported note as well: rendered from each memo (python-docx, no Django),
# or read from a directory of <case id>.docx (the Word export) or .txt files:
python scripts/eval_research.py --memos memos/ --note
python scripts/eval_research.py --memos memos/ --note exported-notes/
```

`--note` renders the note with `literev.libs.research.report
.build_research_docx(memo, question=…, mode="note")`, the default Word export,
which imports no Django. Where python-docx is missing, export the notes from the
app instead (« Mémo (Word) » on the research page, that is
`GET /api/project/research/<id>/report.docx/?mode=note`), save each as
`<case id>.docx` in
one directory and pass it to `--note`; a `<case id>.txt` with the note's text
works too. A case without a note is marked `missing` in the note table.

The table lists each case and the macro averages, then the statutes split, the
practice table, the note table with `--note`, and what each memo missed
(provisions, provisions named in prose but not in `legal_bases`, decisions, key
point numbers). Keyword coverage is a proxy: read the uncovered points before
concluding that the memo is wrong. Add a case whenever a real memo misses
something a specialist would have found.

#### Scorer v2

Scorer v2 (December 2026) answers the peer audit of the scorer, which found
metrics that moved with the engine's definitions rather than with the memos:

- **Unsupported statements** were the engine's own list, and each version
  redefines what it leaves out: the same saved memos counted 7.2, 5.5 and 4.3
  per memo under three versions. Every memo is now recounted with one frozen
  copy of the rules, `scripts/eval_research_unsupported.py` (`RULES_VERSION`),
  copied from `lr_research.verifying` and extended: German and Italian advice in
  the infinitive (« Originaldaten sichern. », « Die Belege sind zu sichern. »,
  « Ricostruire subito le entrate. ») is advice, not a legal assertion; the
  reasons of the chances and the confidence, the next action, the next steps,
  the conclusions and the calculation's text are read too. The stored count is
  kept in the JSON (`unsupported_stored`) and in `--legacy`. Do not change the
  frozen rules to follow the engine; change them only with a new
  `RULES_VERSION`, noted here.
- **The range key point** (G1#3) was covered in 27 of 27 memos by its small
  figures (5, 100, 137, 200) while 10 gave a range: it is now checked on
  `amounts.calculation` (determined, `low` below `high`, `low` within 1'500 of
  13'700). Figures up to 31 are no keywords of any point.
- **`mentioned`** counted decisions found only in `search_trace` or in the
  decisions a read decision cites (`case_law[].cited`): 14 % of its hits. Both
  are left out.
- **Statutes** are split as above, and an article is counted once in
  `articles`, so a point with three letters no longer weighs three times.
- **`quotes ok`** was 100 % by construction (the reader blanks the quotes it
  cannot find); `reader ok` counts what the reading stage dropped. For memos
  stored before `verification.reader_total`, the scorer counts the records'
  quotes, points and amounts and the reading warnings of those dropped.
- **Pinpoints** are scored over the gold decisions found that have a gold
  considérant, not over all those found.
- **Cantonal citations** without an engine key are keyed by the scorer: Ticino
  « 38.2014.61 », Vaud « CACI 20 janvier 2015/35 » (as « CACI 2015/35 »),
  Neuchâtel « CACIV.2016.26 » and Zurich « FV230138 ».
- **The note**: the JSON holds more than the lawyer reads; `--note` scores the
  exported note beside it.

`verification.removed` counts every removal since the same change in the engine
(it counted distinct warnings before), so compare it only between memos of the
same engine version.

### Replaying the retrieval (`scripts/replay_retrieval.py`)

Decisions recall mixes the planner, the search, citation chaining and the
search after reading. To measure a retrieval change alone (query building, rank
fusion, the reading-set quotas, the Elasticsearch body), replay
the case-law stage without the model: the script runs a stored research's
recorded searches again (`lr_research.case_law.run_searches`; not those of the
search after reading, kind `after_reading`, which the reads wrote), or validates a hand-written plan as a
planner reply and runs `lr_research.case_law.search_case_law`, against the
Django adapter on `ES_HOST_URL` (read-only) and, for each of the case's
`must_cite_decisions`, prints its rank among all decisions, its rank within its
court level, its best rank within its level in a single search, whether the
model choosing the reading set sees it, whether it is in the reading set and
how many decisions found cite it (an ATF also matches through the docket it was
published from). Changes to how the searches are built (the budget,
deduplication, the forum searches) show on a hand-written plan, or on a stored
research with `--rebuild`, which builds its recorded searches, run and dropped,
anew; without it a stored research runs the searches it ran. `MRR` is the mean
of 1 / rank within the level, 0 for a gold decision not retrieved. A gold
decision missing from the indexes cannot be found: compare runs on the same
indexes. `scripts/diagnose_gold.py` takes the same plans and says why each gold
decision is missed or ranked low (not indexed, dropped by the budget, matched
too low, excluded by the language filter, lacking words of the query;
[legal-research.md](legal-research.md), "Case-law searches").

A plan whose searches did not all run whole is **invalid**: the port reported a
partial or failed search (`warnings`: shards that failed, a court level that
could not be searched) or the engine reported failed searches. The report marks
it `INVALID` with the warnings, the JSON has `valid: false` and `warnings`, and
the total leaves it out (and says how many plans it left out): a sweep that
compares variants on partial searches compares the failures, not the variants.
Each plan gets a port of its own, because the Django adapter reports each
warning once for its lifetime. The replay scores `must_cite_decisions` only, as
before; the G1 awards are scored by `eval_research.py`.

```bash
# A hand-written plan (scripts/retrieval_plans/<case id>.json):
python scripts/replay_retrieval.py scripts/retrieval_plans/G1-crim-detention-compensation.json

# The searches a real research ran (its search_trace), scored as G1:
python scripts/replay_retrieval.py research-42.json --case G1-crim-detention-compensation
# The same plan, its searches built anew (budget, forum searches):
python scripts/replay_retrieval.py research-42.json --case G1-crim-detention-compensation --rebuild

# Why each gold decision is missed:
python scripts/diagnose_gold.py research-42.json --case G1-crim-detention-compensation --rebuild

# What the forum canton's searches bring:
python scripts/replay_retrieval.py plan.json --no-forum

# Try a constant before changing it:
python scripts/replay_retrieval.py plan.json --set lr_research.case_law:MAX_SEARCHES=80
python scripts/replay_retrieval.py plan.json \
    --set 'literev.libs.research.case_law:KEYWORD_MINIMUM_SHOULD_MATCH="60%"'
```

The G1 plan in `scripts/retrieval_plans/` was written by hand during the
retrieval audit, knowing the gold set, so compare variants of it with each
other, not with a planner's plan. The review of that work wrote three more plans
before measuring (R1 German, Landesverweisung, forum BE; R2 Italian, art. 429
CPP, forum TI; R3 French, expulsion, forum VD) and scored them on silver sets:
the decisions in the question's language whose text holds the matter's two key
phrases (a lexical definition, which favours a stricter lexical match). On the
local sample (7 of G1's 11 gold decisions indexed), decisions read out of 12,
with the forum searches:

| Plan (relevant decisions) | Keyword queries | + `minimum_should_match` 75 % (shipped) | + 75 % and HyDE (removed) |
| ------------------------- | --------------- | --------------------------------------- | ------------------------- |
| G1 fr/GE (11 gold)        | 2, MRR 0.13     | 4, MRR 0.19                             | 3, MRR 0.17               |
| R1 de/BE (59 silver)      | 6, MRR 0.06     | 8, MRR 0.10                             | 7, MRR 0.10               |
| R2 it/TI (57 silver)      | 5, MRR 0.12     | 8, MRR 0.13                             | 5, MRR 0.11               |
| R3 fr/VD (123 silver)     | 3, MRR 0.02     | 6, MRR 0.05                             | 4, MRR 0.04               |

`minimum_should_match` 75 % on the Swiss keyword searches (rule, adverse,
forum) reads more relevant decisions on all four plans; 60 % was equal or
worse, and no search returned nothing. The ECHR queries were not measured and
match on any term. None of the four plans has a query over 12 words, so there
is no length cut-off. It does not lift every relevant decision: in G1, ATF 143
IV 339 falls from 67th to 89th among the federal decisions while ATF 137 IV 352
and ATF 146 IV 332 rise into the reading set. A phrase signal (the leading article pair, or
word bigrams, as a boosted `should` clause) never helped. All 66 keyword
searches instead of the 60 kept by the cap changed nothing. Scoring the forum
reserve on a decision's best hit, and reading the judgment an ATF was published
from, left these reading sets as they were: the forum's decisions were already
read, and no local ATF carries `dockets` yet (a re-import fills them).

**HyDE was tried and removed.** The planner wrote, per issue, two or three
sentences in the style of a considérant, in two languages, searched as plain
full-text queries before the keyword searches. On all four plans it lowered the
relevant decisions read (table above). It cost about 75 % more Elasticsearch
time per research: a 30–60-word query took a median 537 ms against 148 ms for a
keyword query, and G1 ran 14 of them. In R3 (an expulsion question) it ranked
ATF 143 IV 339, on compensation for detention, first among the federal decisions
and had it read: the two French passages matched it on common words. HyDE is
meant for dense retrieval, where the passage's embedding is compared with the
documents'; as a BM25 query its common words match everywhere, and rank fusion
gives the first hit of every search full weight. Do not bring it back.

**What was tried: search by meaning and reranking (December 2026).** None did
better than the keyword searches with rank fusion (the dense leg read one more
gold decision, had one fewer in the pool and took three to seven times longer);
all were removed on 31 December 2026.

| Tried | Measured on | Result | Keyword searches |
| ----- | ----------- | ------ | ---------------- |
| kNN over section chunks fused by rank (the « dense leg ») | 12 stored plans, 41 gold decisions | 11 read, 28 in the chooser's pool, 50 to 120 s a plan, two plans timed out | 10 read, 29 in the pool, 17 s |
| One vector per decision, alone | 24 questions, 60 gold decisions: how many among the first 10 | 17 | 42 |
| The same, fused with the keyword ranking | same | 32 | 42 |
| Cross-encoder, small (`mMARCO MiniLM`), best mix | same, 300 candidates each | 41 | 42 |
| Cross-encoder, large (`bge-reranker-v2-m3`), best mix | same | 42 | 42 |
| The same, scored per issue, best mix | same | 43 (29 among the first 5, about 45 s an issue) | 42 (31 among the first 5) |

The reranked candidates were those the keyword searches had found, and the gold
decisions are often leading cases: a set of hard questions validated by lawyers
is what could change this verdict, not another model.

**Recall levers.** Replayed on the server (9 plans, 41 gold decisions, the
production indexes), gold decisions read by the quotas (the replay runs no
model: the quota selection, not the model's choice), in the chooser's pool and
found by some search. Until the third round, runs of the same code differed by
1 or 2 decisions read; since every sub-search carries a stable `preference`,
repeated runs give the same decisions.

| Code                                                    | Read | Pool | Found | MRR  | Time  |
| ------------------------------------------------------- | ---- | ---- | ----- | ---- | ----- |
| Deployed (first round)                                  | 8    | –    | –     | 0.11 | 230 s |
| Co-citation, budget by language, two forum searches     | 13   | 21   | 30    | 0.21 | 494 s |
| The same without co-citation (`AUTHORITY_POOL=0`)       | 6    | 16   | 27    | 0.08 | 488 s |
| The same with `SEARCH_SIZE` 40                          | 14   | 24   | 33    | 0.22 | 544 s |
| main (second round)                                     | 8    | –    | –     | 0.11 |       |
| + `BEST_SHARE`, floors, seats, chooser signals (4d2c1c9) | 16   |      |       | 0.25 |       |
| + `LONG_QUERY_TERMS` 5, first form                      | 17   | 28   |       |      |       |
| 4d2c1c9 without co-citation (`AUTHORITY_POOL=0`)        | 7    |      |       |      |       |
| After review, `MAX_SEARCHES` 60 (third round, ef1a823)  | 11   | 22   | 32    | 0.22 | 313 s |
| The same without the long-query match                   | 13   | 21   | 32    | 0.23 | 363 s |
| The same with `MAX_SEARCHES` 96 (kept)                  | 12   | 23   | 35    | 0.24 | 594 s |
| `MAX_SEARCHES` 96 without the long-query match          | 12   | 23   | 34    | 0.20 | 550 s |

In the second round no lever moved beyond the noise: the first long-query form
(the article and act required of every decision found, those holding 75 % of
the words included) read 17 against 16, within the 1 or 2 between runs;
`BEST_SHARE` (0 or 0.5 against 0.25), `MAX_SEARCHES` 60 and three seats for the
most cited decisions stayed within it too, and co-citation is still what most
of the gain rests on. After review the seats were removed (under a tight budget
they took the places of the forum's and of recent leading decisions),
`MAX_SEARCHES` went back to 60, and the long-query match became the strict match
or the looser one with the article and act (their scores summed; a long query
without an article and act matches as a short one since the second review).
The third round, repeatable, measured them: with 60 searches the cap left 430
of the gold set's searches out, three of them ranking a gold decision first to
eighth, and the gold read fell from 16 to 11; 96 leaves 174 out and finds,
pools and ranks the most (35 / 23 / 0.24), for about twice the search time, so
`MAX_SEARCHES` is 96 again. The long-query match pays only with that cap (found
35 against 34, MRR 0.24 against 0.20; with 60 it read 2 fewer), so it stays on.
The decisions read differ by one between the variants, which the quotas tip
either way: found and MRR are the steadier signals, and the model chooses from
the pool in production. The seats of the most cited decisions stay removed. On the local G1 plan (7 of 11 gold decisions indexed), read /
pool / MRR: origin 3 / – / 0.17; 4d2c1c9 5 / 6 / 0.21; `BEST_SHARE` 0 (the
plain mean) 5 / 6 / 0.22, 0.5 4 / 6 / 0.22; `SEARCH_SIZE` 20 4 / 6 / 0.18; no
seats 4 / 6 / 0.22 (ATF 149 IV 289 read in place of ATF 143 IV 339);
`LONG_QUERY_TERMS` 5, first form, 3 / 6 / 0.12: one plan decides nothing.

```bash
python scripts/replay_retrieval.py plans/*.json --set lr_research.case_law:BEST_SHARE=0
python scripts/replay_retrieval.py plans/*.json --set literev.libs.research.case_law:LONG_QUERY_TERMS=null
```
