# lr-research

Framework-free legal research engine. A lawyer asks a question in French,
German, Italian or English — for example « éventuelle indemnisation d'une
prostituée qui a fait 4,5 mois de détention préventive » — and the engine
returns a research memo: short answer and assessment per scenario, legal issues,
statutes with their text, federal, cantonal and ECHR decisions with verified
quotes, pinpoints and rules of practice, the amounts courts award as
comparables, the client's figure computed and checked, next steps (a deadline
that forfeits a right first), arguments on both sides, procedure and deadlines
with their trigger and authority, court preparation, the conclusions to file,
risks, gaps, and a verification report.

The engine talks to the outside world only through the three ports of
`lr_contracts.research` (`CaseLawSearchPort`, `StatutePort`, `LLMPort`), plus
the optional `SimilarCaseLawPort` (`ResearchPorts.similar_case_law`, the
semantic searches fused with the keyword ones; without it the search is keyword
only), so it runs against Elasticsearch and a chat model in the app and against
in-memory fakes in tests. Statute citations are read with
`lr_fedlex.references`, the project's one citation grammar (acts resolved to
their SR number through the Fedlex catalogue); `references.py` only adds what it
does not read: English forms (`Article 5(5)(c) ECHR`, `read with`, `et seq.`)
and acts written as full names
(`de la Convention européenne des droits de l'homme`) or generic names kept as
unknown acts (`Convention de Lugano`). The binding contract (stages, percents,
memo JSON) is [docs/legal-research.md](../../docs/legal-research.md).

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
    on_snapshot=lambda preview: ...,
)
```

- `ResearchOptions`: `sources` (`None` or empty = every source; pass the
  explicit list to get a complete `sources_without_results`), `languages` (Swiss
  query languages), `include_international` (English and French queries against
  the `echr` source), `max_decisions` (12), `per_level_min` (2), `max_workers`
  (4, for searches and LLM reads), `parent_context` (earlier question and memo
  summary for a follow-up — context only, never a source), `context_tokens`
  (32768: the chat model's context window; the writing brief is trimmed so that
  it and the memo fit).
- `on_progress(stage, percent, message)` is called from the calling thread with
  the stage names and percent ranges of the contract, percents never decrease,
  and messages are in the question's language (« Recherche de jurisprudence (fr,
  de, it, en)… »). An exception raised by the callback propagates unchanged,
  which lets the caller cancel a run: reads not yet started are dropped and the
  engine does not wait for the ones in flight.
- `on_snapshot(preview)` receives the partial results of the contract ("Partial
  results"): the plan's issues and missing facts, the statutes found, the
  decisions selected and each reading as it completes, only with the quotes,
  points and amounts the reading stage verified, and its holding, relevance and
  rules after the verifier's own checks (`check_reader_fields`) against that
  decision and the statutes found. Each call gets a fresh copy of the whole
  preview, from the calling thread, under the same exception rule as
  `on_progress`.
- Every failure is raised as `ResearchError` with `stage` set and a fixed
  message in the question's language; technical details go to the log, never to
  the lawyer. It pickles, so it can cross a Celery boundary.
- Also exported: `STAGES` (stage, start, end) and `parse_reference` /
  `parse_references` for statute references.

## Pipeline

| Stage       | %      | What happens                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |
| ----------- | ------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `planning`  | 0–15   | One LLM call: language, facts as stated, lay terms translated into statutory ones (`terminology`), assumptions, missing facts, and one **scenario** per state of a decisive open fact (acquittal / conviction…) instead of an assumption (at most three; a fact the question states is not branched on); then at most four issues in the order a court decides them (entitlement and the governing scenario first; collateral consequences included). Per issue: every legal basis with a reason (completeness over caution, with the time-limit and court-holiday articles of each procedural step), 2–4 article-anchored keyword queries per language in that language's statutory vocabulary, 1–2 **adverse** queries, and ECHR queries in English and French naming the respondent State. `regime_changes` records a change of the governing law, with the provisions that changed. Every cap that cuts the plan (4 issues, 12 bases per issue, 4 queries per language) is a warning. The forum's procedural articles are then added to the plan whatever the planner listed (`procedure.py`: the claim, remedies, limitation and waiver of the area of law the plan shows).                                                                                                                                             |
| `statutes`  | 15–30  | Each reference is parsed (`art. 429 al. 1 let. c CPP`, `Art. 431 Abs. 2 StPO`, `art. 5 par. 5 CEDH`, `art. 429 al. 1 et 2 CPP`, `Art. 336 Abs. 1-3 OR`, `Art. 337c Abs. 1 i.V.m. Art. 337 OR`, `art. 41 ss CO`, `Art. 429 bis 431 StPO` (a range: the articles inside it are fetched too), `Art. 1 SchlT ZGB`…) and fetched with `StatutePort.get` (the port falls back across languages); a paragraph or letter the article does not have is dropped with a warning. Each issue is then searched for up to two more articles of the acts the planner's references belong to (a keyword match in an unrelated act is noise); those the memo ends up not citing are dropped after verification. Deduplicated by `(sr, article)`, planner references first, numbered `L1…`, at most 28 (a warning says when more were found).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| `case_law`  | 30–55  | Up to 60 searches (same-word queries merged; each issue's first queries first), each in its own language (ECHR queries only against `echr`), concurrently. Hits merge by `(source, record_key)`. Each search gives a decision a rank-based contribution within its court level (BM25 and reranker scores of different levels are not comparable); its score is the **mean of its three best contributions**, so a small language pool that returns the same decisions to every query cannot outweigh a decision ranking first in a few searches of a larger pool. A small bonus goes to decisions ranking among the first five for several issues; decisions in another language than the question's (leading ones excepted) keep 80 % of their score; leading decisions (ATF/BGE/DTF, Grand Chamber) get a bonus. A decision dated before a reported regime change keeps half its score.                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| `reading`   | 55–80  | Selection, up to `max_decisions`: the best decision of every issue, then `per_level_min` per court level (only among decisions scoring at least a quarter of the best one), then every leading decision that ranks among the first three of some search and scores at least half the best one, then two decisions found mainly by adverse queries, then the best remaining ones. Leading decisions take at most half the budget and decisions in another language than the question's at most a quarter, unless nothing else is left. Per decision: full text via `fetch_text`, excerpts (search passages, or windows where the query terms are densest, plus the operative part; leading decisions get twice the budget). The LLM extracts holding, relevance, stance, issues, one verbatim quote, up to three rules of practice with their quotes, the decisions it relies on, and the amounts awarded with the days they compensate and their legal basis. Then **citation chaining**: the decisions the relevant readings cite most (leading ones first) are taken from the search results, or looked up by citation and accepted only if the hit is that decision; cited decisions missing from the index are skipped until four are found (at most twelve tried). A judgment read twice (ATF and docket) is kept once. |
| `writing`   | 80–95  | One LLM call with a numbered brief: facts, terminology, scenarios, regime changes, issues (with their statutes and decisions, or the exact sentence to open with when none was found or read), statute texts with their version date, decision readings (verified quotes, points and cited authorities only), the deterministic **COMPARABLES** table with daily-rate ranges per legal basis, and the planner's practice notes, trimmed to fit `context_tokens`. The model writes only the analytical fields (including `assessment`, `next_steps`, `amounts.calculation`, `conclusions` and `gaps`); source records, comparables, `search_trace` and the disclaimer come from the engine.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| `verifying` | 95–100 | Deterministic checks, below.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                 |

Decisions the reader judged irrelevant (`relevance_level: none`) are dropped;
the others are numbered `S1…` by relevance, leading decisions first, then
retrieval rank. A failing read becomes a warning and an "unread" record built
from the database summary.

## What the engine guarantees

Every text the model wrote — the memo's fields and the reader's holdings and
rules of practice — goes through the same checks. What cannot be traced to a
retrieved source is removed or flagged in `verification.warnings`, never passed
through silently.

- **No invented source.** Citation brackets in any form (`[S1-S3]`,
  `[S1, consid. 3.2]`, `(S2)`, `[S1](https://…)`) become canonical `[S1]`
  markers of retrieved sources only; links and raw URLs are removed. A sentence
  whose only citations named unknown sources is removed.
- **No invented prose citation.** Decisions named in prose (ATF/BGE/DTF with
  list continuations, `6B_1234/2020` and `1P.573/1999`, Geneva-style
  `ACPR/123/2021`, `CREP 2020/456`, `SK.2019.25`, ECtHR application numbers and
  case names) and articles (`art. 429 al. 1 let. c CPP`, `Art. 5 Abs. 5 EMRK`,
  `art. 6 Convention de Lugano`) must match a retrieved decision or statute
  (including the paragraph and letter; in a range such as
  `Art. 429 bis 431 StPO`, only the articles it names); otherwise the sentence
  is removed. A marker right after a prose citation is corrected to that
  citation's source, and a prose pinpoint must be a considérant heading of that
  decision. A decision that a retrieved decision cites may be named only as
  relayed — « ATF 146 IV 231 consid. 2.3.2, cité in [S1] » — and only if S1's
  own text cites it. The reader may cite what the decision itself cites.
- **Verified quotes.** A quote is located in the decision's own text (full text,
  or the excerpts read when it is unavailable — never the database summary)
  after normalizing case, whitespace, typographic quotes, dashes and line-end
  hyphenation. Parts between `[…]` need four words or more, in source order, at
  most 300 characters apart. Found (score ≥ 90): the source's own wording
  replaces the model's copy. Otherwise the quote is dropped: a paraphrase can
  invert a holding. Rules of practice whose quote is not found are dropped.
  Quotations in the memo (« », „ “, “ ”, " ", ‹ ›, ‘ ’, 15 characters or more)
  are checked against the sources cited in their sentence and replaced by the
  source wording, or their sentence is removed.
- **Pinpoints from the text.** The model is never asked for a pinpoint: the
  engine takes the considérant (`consid. 3.1`, `E. 4.1`, `§ 45`) under which the
  verified quote stands, and leaves it empty rather than guess.
- **Checked extractions.** An amount the reader extracts must be written next to
  a currency (or as a percentage) in the decision; its day count must appear in
  the decision and its legal basis must be an article the decision cites,
  otherwise they are dropped. Cited decisions are kept only as the decision
  writes them.
- **Comparables from the decisions.** `amounts.comparables` has one row per
  amount awarded (court, year, amount, days, implied daily rate, basis),
  computed by the engine. The brief gives daily-rate ranges per legal basis and
  currency, never mixing bases (200 fr. for unjustified detention and 35 fr. for
  excess detention are different things) and counting one award once.
- **Explicit gaps.** An issue without a decision opens with « Aucune décision
  pertinente n'a été trouvée… » (or, when decisions were found but none could be
  read, says so); sentences relying on courts or case law are removed there (a
  sentence stating what a statute provides, or about the client's own case,
  stays, but not a court's holding or practice, even with an article) and its
  confidence drops. A memo with no decision says so in the short answer. `gaps`
  adds, after the writer's own, what the engine knows it missed: cantonal law
  (unless the writer said it), issues without decisions (named by their
  question), and the forum canton when none of its courts' decisions was read;
  never source keys, issue ids or the list of courts without results.
- **Flagged assertions.** Sentences of the short answer, issue analyses, the
  amounts summary and risks, conclusions of uncited issues, and arguments,
  amount items, procedure steps and scenario outcomes that cite nothing go to
  `unsupported_statements`.
- **Grounded figures.** CHF/EUR amounts (ranges and millions included) must be
  amounts the reader extracted, sums written next to a currency in a retrieved
  text, or figures of the question; an explicit computation in the sentence is
  accepted when its operands are grounded, and an estimate equal to a duration
  of the question times a daily rate of the comparables is accepted as such. Day
  counts must come from the question (months converted at 28–31 days), a
  retrieved statute, or a decision cited in the sentence. A time limit (in the
  procedure, the next action or the prose) must carry the marker of the statute
  that sets it, and that statute's text must state the duration; otherwise a
  warning is given and a `deadline` field is marked « (à vérifier) » in the memo
  itself. An ungrounded sum or number of days is left without a label in the
  text and counted in `verification.unverified`; `verification.removed` counts
  what the checks deleted. The implied daily rates of the comparables and the
  figures of a determined calculation are grounded. Page numbers, years and
  docket numbers ground nothing. Swiss formats are one number: `69'795`,
  `69 795`, `Fr. 5'000.–`, `5000 francs`, `12'021 fr. 40` (centimes).
- **Checked calculation** (`content_rules.py`). `amounts.calculation` has one
  line per head of claim (days or months times a rate), each checked on its own.
  Each rate must be in a verified quote, point or award of a decision the line
  cites, a statute it cites or a sum of the question (a salary, with or without
  its currency), in the calculation's currency. A single quantity must be a
  duration of the question (in words too, « einem Monat », halves too, « 4,5
  mois », « quatre mois et demi », « viereinhalb Monate »; months read as days
  at 28 to 31 a month, 4.5 months as 126 to 140 days, months and days added), a
  span of its dates (years included), the rest of a month, or a duration a
  statute the line cites sets for the client: its only duration, or the one of
  the tier the question's years of service fall in (art. 335c and 336c CO); each
  end of a range is grounded the same way, the lower end may be 0 and the upper
  end a statute's maximum the line cites when its label says it is a ceiling («
  höchstens sechs Monatslöhne »); a range with equal ends is a single quantity;
  a decision's durations are another person's, never the client's quantity nor
  an end of its range; within one day or 0.02 month. The facts the writer states
  ground nothing. When every line is determined the totals are recomputed, and a
  wrong figure the model wrote is replaced by the recomputed one where it is
  exactly the model's (a range only when both ends are; a range recomputed to
  one sum reads as one: « se situe entre … et … » becomes « se situe à … », «
  liegt zwischen » « liegt bei », « è tra » « è di »). Otherwise the calculation
  is not determined: a determined line's wrong figure is still recomputed, and
  the model's totals and the failing lines' figures, written exactly or rounded
  after « environ » (a threshold, « über », « plus de », is no approximation),
  become « [montant à chiffrer] » (a range as a whole), and the short answer
  says why. Both rewrites touch the memo's texts (short answer, scenarios,
  reasons, next action and steps, risks, conclusions, issues' analysis and
  conclusion, arguments, court preparation, the draft's outline) and `amounts`,
  and never a protected figure: one in a quotation, a sum of the question (in
  words too, « trente mille francs », « 30 000.- », « 30k »), a sum in another
  currency, a past award whose subject is not the client (« la Chambre a alloué
  CHF 14'000 »), and a sum a source its sentence speaks of holds (a decision's
  verified texts and the sums the reading found it awarded or claimed): a
  sentence naming a decision (« Dans l'ACPR/9001/2099 », with or without its
  marker) or pointing at one (« cet arrêt ») speaks of the decisions it cites, a
  sum for another duration than the client's (« pour 70 jours ») of any decision
  holding it, any other sentence of its statutes only (a statute only where its
  marker stands in the sentence). When the calculation is determined, a figure
  citing only decisions the calculation does not use is protected too, but not a
  range the calculation gives one end of (the client's estimate), and so is a
  claim stated with a finite verb (a passive one, « peut être réclamée », only
  when it names the client). A protected figure the calculation does not confirm
  is reported (`warn.calculation_figure_kept`, in `verification.unverified`),
  and a wrong figure equal to a decision's award gives
  `warn.calculation_figure_is_award`.
- **Content rules** (`content_rules.py`). One stance per decision (a decision
  found favourable or adverse and argued for and against gives a warning;
  nothing is deleted); every deadline has the event it runs from;
  `assessment.confidence` drops when the forum canton's practice was not read;
  no issue id in any text; the statutes the memo does not cite are dropped.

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

## Evaluation

`scripts/eval_research.py` scores memos against the gold set
`scripts/research_gold_set.json` (eight questions across fields of law and
languages): recall of the provisions and leading decisions a specialist would
cite, pinpoints, coverage of the key points (by the decisions, articles and
figures each point names), the memo's own verification ratios, and the practice
rules of a usable memo (page 1 short with a determined figure, deadlines with
their trigger, at most four issues of at most 250 words and three scenarios,
gaps without keys or ids, no inline labels, both sides argued). It needs no
Django; `--ports module:function` runs the engine with real ports first. See
[docs/rag-evaluation.md](../../docs/rag-evaluation.md).

```bash
python scripts/eval_research.py --memos memos/            # score saved memos
python scripts/eval_research.py --memos memos/ --json scores.json
python scripts/eval_research.py --ports my_ports:build --memos memos/
```

## Additions to the contract

`search_trace.levels` and `search_trace.sources_without_results` (recorded in
docs/legal-research.md) give per-level coverage. `case_law[].canton` follows
`CaseLawHit.canton`, falling back to `CH` for federal decisions and the canton
prefix of the source key for cantonal ones; `decision_date` is `""` when
unknown. The optional keys of the contract (`assessment`, `case_law[].points`,
`case_law[].cited`, the `days`/`basis` of amounts, `amounts.comparables`,
`gaps`, and each decision's `issues` and `leading`) are always present in the
engine's memos, empty when there is nothing to say. Since v2 the engine writes
`conclusions` instead of `draft`, and adds `next_steps`,
`assessment.confidence`, `amounts.calculation`, the `trigger` and `authority` of
deadlines, and each decision's `outcome`, `facts`, `former_law_note` and
`cited_in_body` (see "Memo v2 fields" in docs/legal-research.md); `stance`,
`relevance_level`, `former_law` and `former_law_note` are present for every
decision the model read; `days` is `null` when unknown, and every point's
`quote_verified` is `true` because unverified points are dropped.

## Layout

- `src/lr_research/`: `pipeline.py` (`run_research`), one module per stage
  (`planning`, `statutes`, `case_law`, `reading`, `writing`, `verifying`),
  `prompts.py`, `i18n.py`, `references.py` (statute citations over
  `lr_fedlex.references`), `citations.py` (decision citations in prose),
  `markers.py` (citation markers), `text.py` (normalization, quote matching,
  sentences, figures, excerpts), `quantum.py` (comparables), `chaining.py`
  (citation chaining), `procedure.py` (the forum's procedural articles),
  `content_rules.py` (calculation and memo content rules), `memo.py`,
  `preview.py` (partial results), `llm.py`.
- `tests/`: `citation_cases.py`, one table of statute citations checked against
  parsing, prose search and verification; fake ports and a French corpus in
  `research_fixtures.py` (an excerpt of the real ATF 143 IV 339, current Fedlex
  texts, and decisions that say they are fictitious), end-to-end and unit tests,
  `test_regressions.py` with one test per finding of the independent review, and
  the scoring of the evaluation script. No network.

## Development

```bash
uv run --python 3.11 --with pytest --with-editable libs/lr-contracts \
  --with-editable libs/lr-research pytest libs/lr-research/tests
makim tests.lib --lib lr-research
```
