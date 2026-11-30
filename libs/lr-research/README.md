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
from lr_research import (
    ResearchError,
    ResearchOptions,
    ResearchPorts,
    run_research,
)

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
  for a follow-up).
- `on_progress(stage, percent, message)` is called from the calling thread with
  the stage names and percent ranges of the contract, percents never decrease,
  and messages are in the question's language (« Recherche de jurisprudence (fr,
  de, it, en)… »). An exception raised by the callback propagates unchanged,
  which lets the caller cancel a run.
- Every failure is raised as `ResearchError` with `stage` set and a message in
  the question's language. It pickles, so it can cross a Celery boundary.
- Also exported: `STAGES` (stage, start, end) and `parse_reference` /
  `parse_references` for statute references.

## Pipeline

| Stage       | %      | What happens                                                                                                                                                                                                                                                                                                                                                                                                                   |
| ----------- | ------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `planning`  | 0–15   | One LLM call: language, facts as stated, assumptions, missing facts, issues; per issue the candidate legal bases with a reason, 2–4 keyword queries per language (plus English for the ECHR) and 1–2 **adverse** queries aimed at decisions that reduced or refused such claims. Procedure and evidence notes are kept as hypotheses.                                                                                          |
| `statutes`  | 15–30  | Each reference is parsed (`art. 429 al. 1 let. c CPP`, `Art. 431 Abs. 2 StPO`, `art. 5 par. 5 CEDH`, `Article 5(5) ECHR`, `art. 41 ss CO`…) and fetched with `StatutePort.get`, memo language first; a paragraph or letter the article does not have is dropped with a warning. Each issue is then searched for up to two more articles. Deduplicated by `(sr, article)`, planner references first, numbered `L1…`.            |
| `case_law`  | 30–55  | Every query runs in its own language (English only against `echr`), concurrently. Hits merge by `(source, record_key)`; the score sums the normalized retrieval scores, adds a bonus per extra issue matched and a bonus for leading decisions (ATF/BGE/DTF, ECtHR Grand Chamber). Selection keeps `max_decisions`, guaranteeing `per_level_min` federal/cantonal/international decisions, two adverse ones and one per issue. |
| `reading`   | 55–80  | Per decision (thread pool): full text via `fetch_text`, excerpts = search passages, or windows cut where the query terms are densest, plus the end of the decision (operative part, where amounts are). The LLM extracts holding, relevance, stance, issues, pinpoint, one verbatim quote and the amounts awarded. A failing read becomes a warning and an "unread" record built from the database summary.                    |
| `writing`   | 80–95  | One LLM call with a numbered brief: facts, issues (with their statutes and decisions, or `NO DECISION FOUND`), statute texts, decision readings (verified quotes only), a deterministic **QUANTUM** table and the planner's practice notes. The model writes only the analytical fields; `legal_bases`, `case_law`, `search_trace` and the disclaimer come from the engine.                                                    |
| `verifying` | 95–100 | Deterministic checks, below.                                                                                                                                                                                                                                                                                                                                                                                                   |

Decisions the reader judged irrelevant (`relevance_level: none`) are dropped;
the others are numbered `S1…` by relevance, leading decisions first, then
retrieval rank.

## What the engine guarantees

- **No invented source.** Every `[Lx]`/`[Sx]` marker and every `citations` entry
  must name a retrieved source; anything else is removed and reported in
  `verification.warnings`. `[S1, S2]` is normalized to `[S1] [S2]`.
- **Verified quotes.** A decision's quote is located in its full text (or the
  passages the model read) after normalizing case, whitespace, typographic
  quotes and dashes and line-end hyphenation; elisions (`[…]`) are checked
  segment by segment. Score ≥ 90: the source's own characters replace the
  model's copy and `quote_verified` is true. 75–90: kept, marked unverified,
  warned. Below 75: dropped and warned. Passages the memo puts between « » are
  checked against the sources cited in the same paragraph.
- **Checked amounts and pinpoints.** Each amount the reader extracts must appear
  in the decision's text, and each number of a pinpoint (`consid. 3.1`,
  `E. 4.2`, `§ 45`) too; otherwise it is dropped with a warning.
- **Quantum from the decisions.** Amounts are grouped by head of loss (moral
  damage, material loss, costs, other), unit and currency with count, lowest,
  highest and median and the decision ids; the writer is told to use those
  figures.
- **Explicit gaps.** An issue with no decision starts with « Aucune décision
  pertinente n'a été trouvée dans les sources consultées pour cette question. »
  (in the memo language) and its confidence is capped; a memo with no decision
  at all says so in the short answer. An issue that cites nothing is `low`.
- **Flagged assertions.** Sentences of the short answer and issue analyses, and
  arguments, that cite nothing go to `unsupported_statements`. A procedure step
  with a numeric deadline that cites no statute is warned. CHF/EUR amounts and
  day counts that appear in no source are warned, unless they are an explicit
  product of figures in the same sentence (`135 × 200 = CHF 27'000`) or, for
  days, a number of months from the sources (`4,5 mois` → 135 jours).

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
lack required fields get exactly one repair retry naming the problem.

Fixed texts (progress messages, warnings, the statements the engine inserts, the
disclaimer) are in [`i18n.py`](src/lr_research/i18n.py) in French, German,
Italian and English.

## Additions to the contract

`search_trace` carries two keys beyond docs/legal-research.md:

```json
"levels": {
  "federal": {"found": 40, "read": 6, "retained": 5},
  "cantonal": {"found": 22, "read": 4, "retained": 4},
  "international": {"found": 0, "read": 0, "retained": 0}
},
"sources_without_results": ["echr"]
```

`case_law[].canton` uses a `canton` attribute on the hit when the port provides
one; otherwise `CH` for federal decisions, empty for international ones, and the
canton prefix of the source key for cantonal ones (`vd_tc` → `VD`, empty when
the key has none). `decision_date` is `""` when unknown.

## Layout

- `src/lr_research/`: `pipeline.py` (`run_research`), one module per stage
  (`planning`, `statutes`, `case_law`, `reading`, `writing`, `verifying`),
  `prompts.py`, `i18n.py`, `references.py`, `text.py` (normalization, quote
  matching, sentences, numbers, excerpts), `quantum.py`, `memo.py`, `llm.py`.
- `tests/`: fake ports and a realistic French corpus in `research_fixtures.py`
  (including the ATF 143 IV 339 consid. 3.1 benchmark of 200 fr. per day),
  end-to-end and unit tests. No network.

## Development

```bash
uv run --python 3.11 --with pytest --with-editable libs/lr-contracts \
  --with-editable libs/lr-research pytest libs/lr-research/tests
makim tests.lib --lib lr-research
```
