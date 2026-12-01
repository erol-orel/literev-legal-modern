# lr-research

Framework-free legal research engine. A lawyer asks a question in French,
German, Italian or English — for example « éventuelle indemnisation d'une
prostituée qui a fait 4,5 mois de détention préventive » — and the engine
returns a research memo: short answer, legal issues, statutes with their text,
federal, cantonal and ECHR decisions with verified quotes and pinpoints, the
amounts courts award, arguments on both sides, procedure and deadlines, court
preparation, risks, and a verification report.

The engine talks to the outside world only through the three ports of
`lr_contracts.research` (`CaseLawSearchPort`, `StatutePort`, `LLMPort`), so it
runs against Elasticsearch and a chat model in the app and against in-memory
fakes in tests. The binding contract (stages, percents, memo JSON) is
[docs/legal-research.md](../../docs/legal-research.md).

## Public API

```python
from lr_research import ResearchError, ResearchOptions, ResearchPorts, run_research

memo = run_research(
    question,
    ResearchPorts(case_law=..., statutes=..., llm=...),
    ResearchOptions(sources=None, languages=("fr", "de", "it")),
    on_progress=lambda stage, percent, message: ...,
)
```

- `ResearchOptions`: `sources` (`None` or empty = every source; pass the
  explicit list to get a complete `sources_without_results`), `languages` (Swiss
  query languages), `include_international` (English queries against the `echr`
  source), `max_decisions` (12), `per_level_min` (2), `max_workers` (4, for
  searches and LLM reads), `parent_context` (earlier question and memo summary
  for a follow-up — context only, never a source), `context_tokens` (32768: the
  chat model's context window; the writing brief is trimmed so that it and the
  memo fit).
- `on_progress(stage, percent, message)` is called from the calling thread with
  the stage names and percent ranges of the contract, percents never decrease,
  and messages are in the question's language (« Recherche de jurisprudence (fr,
  de, it, en)… »). An exception raised by the callback propagates unchanged,
  which lets the caller cancel a run: reads not yet started are dropped and the
  engine does not wait for the ones in flight.
- Every failure is raised as `ResearchError` with `stage` set and a fixed
  message in the question's language; technical details go to the log, never to
  the lawyer. It pickles, so it can cross a Celery boundary.
- Also exported: `STAGES` (stage, start, end) and `parse_reference` /
  `parse_references` for statute references.

## Pipeline

| Stage       | %      | What happens                                                                                                                                                                                                                                                                                                                                                                                                                                          |
| ----------- | ------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `planning`  | 0–15   | One LLM call: language, facts as stated, assumptions, missing facts, issues; per issue the candidate legal bases with a reason, 2–4 keyword queries per language (plus English for the ECHR) and 1–2 **adverse** queries aimed at decisions that reduced or refused such claims. Procedure and evidence notes are kept as hypotheses.                                                                                                                 |
| `statutes`  | 15–30  | Each reference is parsed (`art. 429 al. 1 let. c CPP`, `Art. 431 Abs. 2 StPO`, `art. 5 par. 5 CEDH`, `art. 8 CEDH et 13 Cst.`, `art. 41 ss CO`…) and fetched with `StatutePort.get` (the port falls back across languages); a paragraph or letter the article does not have is dropped with a warning. Each issue is then searched for up to two more articles. Deduplicated by `(sr, article)`, planner references first, numbered `L1…`.            |
| `case_law`  | 30–55  | Up to 60 searches (same-word queries merged; each issue's first queries first), each in its own language (English only against `echr`), concurrently. Hits merge by `(source, record_key)`; each search adds a rank-based score computed within the hit's court level (BM25 and reranker scores of different levels are not comparable), plus bonuses for extra issues and leading decisions (ATF/BGE/DTF, Grand Chamber).                            |
| `reading`   | 55–80  | Selection: the best decision of every issue first, then `per_level_min` per court level, then two decisions found mainly by adverse queries, then the best remaining ones, up to `max_decisions`. Per decision: full text via `fetch_text`, excerpts (search passages, or windows where the query terms are densest, plus the operative part). The LLM extracts holding, relevance, stance, issues, pinpoint, one verbatim quote and amounts awarded. |
| `writing`   | 80–95  | One LLM call with a numbered brief: facts, issues (with their statutes and decisions, or the exact sentence to open with when none was found or read), statute texts, decision readings (verified quotes only), a deterministic **QUANTUM** table and the planner's practice notes, trimmed to fit `context_tokens`. The model writes only the analytical fields; source records, `search_trace` and the disclaimer come from the engine.             |
| `verifying` | 95–100 | Deterministic checks, below.                                                                                                                                                                                                                                                                                                                                                                                                                          |

Decisions the reader judged irrelevant (`relevance_level: none`) are dropped;
the others are numbered `S1…` by relevance, leading decisions first, then
retrieval rank. A failing read becomes a warning and an "unread" record built
from the database summary.

## What the engine guarantees

Every text the model wrote — the memo's fields and the reader's holdings — goes
through the same checks. What cannot be traced to a retrieved source is removed
or flagged in `verification.warnings`, never passed through silently.

- **No invented source.** Citation brackets in any form (`[S1-S3]`,
  `[S1, consid. 3.2]`, `(S2)`, `[S1](https://…)`) become canonical `[S1]`
  markers of retrieved sources only; links and raw URLs are removed. A sentence
  whose only citations named unknown sources is removed.
- **No invented prose citation.** Decisions named in prose (ATF/BGE/DTF with
  list continuations, `6B_1234/2020` and `1P.573/1999`, Geneva-style
  `ACPR/123/2021`, `CREP 2020/456`, `SK.2019.25`, ECtHR application numbers and
  case names) and articles (`art. 429 al. 1 let. c CPP`, `Art. 5 Abs. 5 EMRK`,
  `art. 6 Convention de Lugano`) must match a retrieved decision or statute
  (including the paragraph and letter); otherwise the sentence is removed. A
  marker right after a prose citation is corrected to that citation's source,
  and a prose pinpoint must be a considérant heading of that decision. The
  reader may cite what the decision itself cites.
- **Verified quotes.** A quote is located in the decision's own text (full text,
  or the excerpts read when it is unavailable — never the database summary)
  after normalizing case, whitespace, typographic quotes, dashes and line-end
  hyphenation. Parts between `[…]` need four words or more, in source order, at
  most 300 characters apart. Found (score ≥ 90): the source's own wording
  replaces the model's copy. Otherwise the quote is dropped: a paraphrase can
  invert a holding. Quotations in the memo (« », „ “, “ ”, " ", ‹ ›, ‘ ’, 15
  characters or more) are checked against the sources cited in their sentence
  and replaced by the source wording, or their sentence is removed.
- **Checked amounts and pinpoints.** An amount the reader extracts must be
  written next to a currency (or as a percentage) in the decision; a pinpoint
  must be a considérant heading (`3.1` opening a line or a sentence — not
  `ATF … consid. 3.1` quoted inside another considérant).
- **Quantum from the decisions.** Amounts are grouped by head of loss, unit and
  currency with count, lowest, highest and median and the decision ids.
- **Explicit gaps.** An issue without a decision opens with « Aucune décision
  pertinente n'a été trouvée… » (or, when decisions were found but none could be
  read, says so); sentences relying on courts or case law are removed there and
  its confidence drops. A memo with no decision says so in the short answer.
- **Flagged assertions.** Sentences of the short answer, issue analyses, the
  amounts summary and risks, conclusions of uncited issues, and arguments,
  amount items and procedure steps that cite nothing go to
  `unsupported_statements`.
- **Grounded figures.** CHF/EUR amounts (ranges and millions included) must be
  amounts the reader extracted, sums written next to a currency in a retrieved
  text, or figures of the question; an explicit computation in the sentence is
  accepted when its operands are grounded. Day counts must come from the
  question (months converted at 28–31 days), a retrieved statute, or a decision
  cited in the sentence. A time limit must cite the statute whose text states
  that duration. Page numbers, years and docket numbers ground nothing.

## Prompts

The prompts are the product. They live in
[`prompts.py`](src/lr_research/prompts.py) as readable constants —
`PLANNING_SYSTEM`, `READING_SYSTEM`, `WRITING_SYSTEM` and their schemas — with
builders for the user messages. They are written as a senior Swiss litigator
briefs a junior associate: think through facts, issues in the order a court
decides them, every legal basis including alternatives and grounds for reduction
or refusal, the governing procedural code (time limits and court holidays differ
between CPP, CPC and LTF), evidence, and the adverse authority. Instructions are
in English; every text the model writes is requested in the question's language,
quotes stay in the decision's language, and each prompt forbids inventing
sources, articles, considérants or amounts. JSON replies that do not parse or
lack required fields (wrong types included) get exactly one repair retry naming
the problem, with a larger output cap and a request to be concise.

Fixed texts (progress messages, warnings, the statements the engine inserts, the
disclaimer, error messages) are in [`i18n.py`](src/lr_research/i18n.py) in
French, German, Italian and English.

## Additions to the contract

`search_trace.levels` and `search_trace.sources_without_results` (recorded in
docs/legal-research.md) give per-level coverage. `case_law[].canton` follows
`CaseLawHit.canton`, falling back to `CH` for federal decisions and the canton
prefix of the source key for cantonal ones; `decision_date` is `""` when
unknown.

## Layout

- `src/lr_research/`: `pipeline.py` (`run_research`), one module per stage
  (`planning`, `statutes`, `case_law`, `reading`, `writing`, `verifying`),
  `prompts.py`, `i18n.py`, `references.py` (article references), `citations.py`
  (decision citations in prose), `markers.py` (citation markers), `text.py`
  (normalization, quote matching, sentences, figures, excerpts), `quantum.py`,
  `memo.py`, `llm.py`.
- `tests/`: fake ports and a realistic French corpus in `research_fixtures.py`,
  end-to-end and unit tests, and `test_regressions.py` with one test per finding
  of the independent review. No network.

## Development

```bash
uv run --python 3.11 --with pytest --with-editable libs/lr-contracts \
  --with-editable libs/lr-research pytest libs/lr-research/tests
makim tests.lib --lib lr-research
```
