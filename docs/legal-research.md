# Legal research assistant

A lawyer types a question in plain language, for example « éventuelle
indemnisation d'une prostituée qui a fait 4,5 mois de détention préventive »,
and gets back a research memo: the short answer, the legal issues, the statutes
with their text, the relevant decisions of the Federal Supreme Court, the
cantonal courts and the European Court of Human Rights, the amounts courts
award, the arguments on both sides, the procedure and deadlines, and a
preparation checklist for the hearing. Every statement in the memo points to a
statute article or a decision that the lawyer can open in one click.

Unlike the project workflow (boolean query → clustering → refinement → RAG over
a selected set), the research assistant needs no setup: it plans its own
searches across all sources. A memo can be handed off to a project for a deeper,
document-by-document review.

This document is the contract between the pieces that build it. Field names,
endpoint paths and JSON keys below are binding; change them here first.

## Pieces and ownership

| Piece              | Location                                                             | Responsibility                                                     |
| ------------------ | -------------------------------------------------------------------- | ------------------------------------------------------------------ |
| Source registry    | `src/backend/literev/libs/sources.py`                                | One `SourceInfo` per case-law index: label, level, canton          |
| Cantonal courts    | `literev/libs/entscheidsuche.py`, `import_entscheidsuche`            | All cantonal courts on entscheidsuche.ch, registered as sources    |
| ECHR               | `libs/lr-echr/`, `manage.py import_echr`                             | HUDOC judgments and decisions into the `echr` case-law index       |
| Statutes           | `libs/lr-fedlex/`, `manage.py import_fedlex`, `api/statutes.py`      | Federal acts from Fedlex, one ES document per article and language |
| Research engine    | `libs/lr-research/`                                                  | Framework-free pipeline: plan, retrieve, read, write, verify       |
| Django integration | `literev/libs/research/`, `literev/api/research.py`, `LegalResearch` | Adapters for the ports, model, Celery task, REST API, Word export  |
| Frontend           | `src/frontend/src/pages/research-*.tsx`, `components/research/`      | Question composer, progress, memo, sources, history                |

Shared types and ports live in `lr_contracts.research`: `CaseLawHit`,
`StatuteArticle`, `StatuteParagraph`, `CaseLawSearchPort`, `StatutePort`,
`LLMPort`. The engine depends only on those ports.

## Data

### Case-law indexes

One Elasticsearch index per source; the index name is the source key from
`literev.libs.sources.SOURCES`. Every importer writes documents with the
existing fields read by `lr_search.collectors`:

`record_key`, `document_text`, `document`, `collector_name`, `decision_date`,
`decision_type`, `procedure_type`, `descriptors`, `standards`, `result`,
`summary`, `language`.

Importers should also set these optional fields when the source provides them
(the research assistant displays them and falls back gracefully when absent):

| Field                    | Example                                                                      | Meaning                               |
| ------------------------ | ---------------------------------------------------------------------------- | ------------------------------------- |
| `court`                  | `Tribunal fédéral`                                                           | Court name as shown to users          |
| `canton`                 | `GE`, `CH`, empty for international courts                                   | Jurisdiction                          |
| `citation`               | `6B_1234/2020`, `ATF 147 IV 73`, `X c. Suisse, n° 12345/19, 12 janvier 2021` | How a lawyer cites the decision       |
| `url`                    | `https://entscheidsuche.ch/docs/...html`                                     | Public link to the original           |
| `title`                  | short subject line                                                           | Displayed under the citation          |
| `credit`                 | `© ECHR-CEDH`                                                               | Attribution the UI must display       |
| `ocr`                    | `true`                                                                       | Text comes from OCR of a scan         |
| `unofficial_translation` | `true`                                                                       | ECHR text not translated by the Court |

ECHR documents also carry `ecli`, `importance` (1 = key case), `articles`
(Convention articles, e.g. `5-5`; filter with `articles.keyword`),
`application_numbers` and `respondents`. They exist in French and English
(separate documents, many cases in only one language), so research queries the
`echr` source in both.

The ECHR source key is `echr` (level `international`, canton empty). It is the
only ECHR source: entscheidsuche's ECHR collection (`CH_BGE_012`) is kept out of
`atf`.

Indexes use Elasticsearch's dynamic mapping: `decision_date` is a date and every
other field is text with a `.keyword` sub-field, so exact filters use
`canton.keyword`, `language.keyword`, `citation.keyword`. `decision_date` is
missing for undated decisions, and upstream language tags are unreliable, so
search treats the requested languages as a preference rather than a filter.

### Statute index `fedlex_articles`

One document per article per language. Document id: `{sr}:{lang}:{article}` (for
example `312.0:fr:429`).

| Field          | Type    | Example                                                                                     |
| -------------- | ------- | ------------------------------------------------------------------------------------------- |
| `sr`           | keyword | `312.0`                                                                                     |
| `act_abbr`     | keyword | `CPP` (abbreviation in `lang`)                                                              |
| `act_abbrs`    | keyword | `["CPP", "StPO"]` (all languages, for lookup)                                               |
| `act_title`    | text    | `Code de procédure pénale suisse`                                                           |
| `lang`         | keyword | `fr`, `de`, `it`                                                                            |
| `article`      | keyword | `429`, `5a`                                                                                 |
| `article_sort` | integer | `429` (numeric part, for ordering)                                                          |
| `heading`      | text    | `Prétentions`                                                                               |
| `text`         | text    | full article text, paragraphs separated by newlines                                         |
| `paragraphs`   | object  | `[{"number": "1", "text": "...", "letters": [["a", "..."]]}]`                               |
| `section_path` | text    | `["Titre 10 Frais de procédure, indemnités et réparation du tort moral", "Chapitre 3 ..."]` |
| `url`          | keyword | Fedlex URL of the act with the article anchor                                               |
| `version_date` | keyword | date of the consolidated version                                                            |
| `valid_until`  | keyword | end date of that version (`dateEndApplicability`), empty when open-ended                    |

`url` pins the consolidated version (`…/eli/cc/2010/267/20250401/fr#art_429`) so
the link always shows the text that was indexed. Fedlex publishes new
consolidated versions ahead of time; a version whose `valid_until` has passed
must be re-imported, and `section_path` is exposed on `StatuteArticle` so the UI
can show where an article sits (two articles can share a bare heading such as «
Droit »). Repealed articles are not indexed, so `get` returns nothing for them.

`lr_fedlex` also provides `parse_reference("art. 429 al. 1 let. c CPP")` →
`(act="CPP", article="429", paragraph="1", letter="c")`, recognising French,
German and Italian forms (`Art. 429 Abs. 1 lit. c StPO`,
`art. 429 cpv. 1 lett. c CPP`) and the common act abbreviations (CPP/StPO,
CP/StGB, CC/ZGB, CO/OR, Cst./BV, LTF/BGG, CEDH/EMRK/CEDU, LP/SchKG, LAVI/OHG,
LEI/AIG, …) mapped to SR numbers.

## Pipeline

`lr_research.run_research(question, ports, options, on_progress)` runs these
stages and reports progress through the callback
(`on_progress(stage: str, percent: int, message: str)`):

| Stage       | Percent | What happens                                                                                                                                                                                                |
| ----------- | ------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `planning`  | 0–15    | LLM analyses the question: language, facts as stated, missing facts, legal issues; for each issue the candidate legal bases (article references) and keyword search queries in French, German and Italian.  |
| `statutes`  | 15–30   | Resolve every candidate reference with `StatutePort.get`; add `StatutePort.search` hits per issue; deduplicate.                                                                                             |
| `case_law`  | 30–55   | Run each query through `CaseLawSearchPort.search` in each language; merge by `(source, record_key)`; keep the best decisions per level (federal, cantonal, international) so the memo is not all one court. |
| `reading`   | 55–80   | For each kept decision (bounded concurrency), LLM reads the excerpts below and extracts: holding, relevance to the issue, pinpoint (consid.), a verbatim quote, and any amounts awarded.                    |
| `writing`   | 80–95   | LLM writes the memo JSON (schema below), citing only the provided statutes (`L1`, `L2`, …) and decisions (`S1`, `S2`, …).                                                                                   |
| `verifying` | 95–100  | Deterministic checks: every citation id exists; every quote is found in the decision text (fuzzy match); statements citing nothing are listed; numbers in the memo that appear in no source are flagged.    |

The engine must never invent a source: anything the LLM cites that was not
retrieved is dropped and reported in `verification.warnings`. When the corpus
has nothing relevant for an issue, the memo says so instead of answering from
the model's memory.

### Reading excerpts

The model reads at most 12,000 characters of a decision (24,000 for a leading
decision). `lr_legal.split_decision` first locates the decision's facts,
reasoning and operative part from their headings (« En fait », « Erwägungen »,
« Par ces motifs », « Demnach erkennt », « Per questi motivi », « THE LAW »,
and the phrasings of individual courts); it returns `None` rather than guess.
A heading listed in a table of contents (a title such as « TABLE DES
MATIÈRES », entries ending with page numbers, or HUDOC's outline of headings
before a judgment) is skipped for its occurrence in the text; a « Par ces
motifs » sentence of the reasoning (« Pour ces motifs, on ne saurait… »), a
lower court's dispositif quoted after « a statué comme suit » and a judge's
« For these reasons, I voted… » in a separate opinion are not operative
parts. `lr_research.reading.build_excerpts` then chooses, in this order:

| Structure found                    | Excerpts, in order                                                                                                                                                                                                            |
| ---------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| decision fits the budget           | `Full text`                                                                                                                                                                                                                   |
| operative part or reasoning found  | `Operative part` (up to 40% of the budget: a longer one is read from its first half of that, to a line end, and the lines where the query terms are densest, else its end), the search passages not already in it, `Reasoning` windows where the query terms are densest (numbered windows of the text before the operative part when the reasoning has no heading), `End of the decision` (its last 1,500 characters, when no operative part was found: the ruling may stand inline at the end of the reasoning), `Facts (beginning)` (its first 1,500 characters) |
| nothing found (`split_decision` is `None`) | the search passages, windows of the whole text where the query terms are densest, and the last 1,500 characters labelled `End of the decision` (it may hold signatures or appendices rather than the operative part)  |

The excerpts are labelled `[label]` in the reading prompt; passages are
numbered.

Measured with real ES highlights for three benchmark-style queries per
language (indemnity for unjustified detention), every excerpt attributed to
the part of the decision it comes from. "Sample" is the 30 hand-checked
decisions of the processing audit (federal, ATF, cantonal; fr/de/it), whose
reference operative part runs to the appeal instructions. "Held-out" is the
evaluation keys set aside while the splitter was built (53 decisions), keeping
the 47 in French, German or Italian where the splitter finds the reasoning; 41
of them have an operative part, which is what the operative columns score. Its
reference spans are the splitter's own spans, checked by eye (its first pass
got 5 of their 159 parts wrong; those were then fixed, so the set is no longer
strictly held out). Indemnity lines are the operative part's mentions of art.
429, indemnité, Entschädigung, Genugtuung, indennità, riparazione, tort moral.

| Set      | Excerpts                               | Header | Facts | Reasoning | Operative | Trailer | Operative part ≥80% read | Indemnity lines of the operative part read | End excerpt without operative text |
| -------- | -------------------------------------- | ------ | ----- | --------- | --------- | ------- | ------------------------ | ------------------------------------------ | ---------------------------------- |
| sample   | before (passages, windows, blind tail) | 6%     | 20%   | 59%       | 10%       | 5%      | 13/26                    | 58% (all of them in 7/17)                  | 6                                  |
| sample   | structured                             | 2%     | 17%   | 67%       | 13%       | 1%      | 19/26                    | 96% (15/17)                                | 0                                  |
| held-out | before                                 | 4%     | 23%   | 57%       | 10%       | 7%      | 22/41                    | 70% (15/29)                                | 11                                 |
| held-out | structured                             | 1%     | 16%   | 66%       | 16%       | 1%      | 35/41                    | 99% (27/29)                                | 0                                  |

Long operative parts (Geneva police court, Zurich, Ticino criminal court)
were first cut at 3,000 characters (88% and 91% of the indemnity lines).
Reading 40% of the budget from their beginning only reads 92% and 95%;
its first half and the lines where the query terms are densest read 96% and
99%. The lines still missed in the sample (two Geneva police court
judgments) follow the signature: the appeal instructions and the fee table of
the defence counsel, which `split_decision` leaves out of the operative part.
When no operative part is found, the decision's last characters are read
again. Of the 98 such decisions of the import (more than 12,000 characters,
not ATF) under the splitter's first version, whose ending only 21 then read,
74 now have their last characters read; 23 of the other 24 now have an
operative part, read as such (inline Commission rulings, « FOR THOSE
REASONS »), and the last one ends with PDF metadata. Of the 74 decisions
without an operative part under the current splitter, 73 have the end of
their reasoning read.

### Model context

The writing brief (`ResearchOptions.context_tokens`) is sized from the model
that writes the memo: `RESEARCH_HACTAR_MAX_CONTEXT` (default 131,072) when
`USE_HACTAR_LLM` is on, else `RESEARCH_LLM_MAX_CONTEXT` (default 128,000 for
`gpt-4.1-mini`). The writing stage keeps a third of the context (at most
10,000 tokens) for the answer and fits the brief in the rest, dropping detail
level by level (`prompts.DETAIL_LEVELS`) only when it does not fit; with
128,000 tokens a brief of 28 statutes and 14 decisions keeps every detail
(level 0). A reading call needs at most about 14,000 tokens (24,000
characters of excerpts and up to about 9,000 of instructions, question,
issues and database summary, at three characters a token, plus 2,500 tokens
of answer), so its budget is fixed and fits any supported model.

Each request's timeout is sized to its prompt and its output: 30 s plus the
requested output tokens at 40 tokens a second, capped by
`RESEARCH_LLM_TIMEOUT_S`, plus the prompt's tokens at 500 a second, all within
the call's `RESEARCH_LLM_DEADLINE_S`. A writing brief that fills Hactar's
131,072-token context gets about four minutes to be read on top of the time to
write. Hactar's latency and memory use at that context size are unmeasured:
the 500 tokens a second is an assumption, and a smaller
`RESEARCH_HACTAR_MAX_CONTEXT` keeps the brief (and the GPU memory Ollama
reserves for `num_ctx`) smaller until they are measured.

## REST API

All endpoints require authentication; a research belongs to its creator and only
its creator can read or delete it.

| Method | Path                                                 | Body / query                                                                | Response                                 |
| ------ | ---------------------------------------------------- | --------------------------------------------------------------------------- | ---------------------------------------- |
| POST   | `/api/project/research/`                             | `{"question": str, "sources"?: [str], "languages"?: [str], "parent"?: int}` | `201` research object (status `pending`) |
| GET    | `/api/project/research/`                             | —                                                                           | list of research summaries, newest first |
| GET    | `/api/project/research/<id>/`                        | —                                                                           | research object                          |
| DELETE | `/api/project/research/<id>/`                        | —                                                                           | `204`                                    |
| GET    | `/api/project/research/<id>/report.docx/`            | —                                                                           | Word memo                                |
| GET    | `/api/project/decisions/<source>/<path:record_key>/` | —                                                                           | decision object                          |
| GET    | `/api/project/statutes/<act>/<article>/`             | `?lang=fr`                                                                  | `StatuteArticle` as JSON                 |

`parent` makes the new research a follow-up: the engine receives the parent's
question and memo summary as context.

Validation and status codes:

- `400` for invalid input: the question must be 10–2,000 characters; `sources`
  must be registered source keys; `languages` must be among `fr`, `de`, `it`;
  `parent` must be one of the user's own completed research.
- `404` for another user's research, an unknown source or a missing decision or
  article.
- `409` for `report.docx` before the research is completed.
- `429` when the user already has `RESEARCH_MAX_RUNNING_PER_USER` research
  pending or running.
- `503` from the decisions endpoint when Elasticsearch is unreachable.

While a research is pending, `stage` is `planning`; `title` is derived from the
question until the memo provides one.

Research summary (list items):

```json
{
  "id": 12,
  "question": "...",
  "title": "Indemnisation pour 4,5 mois de détention provisoire",
  "status": "completed",
  "created_at": "2026-11-30T10:00:00Z",
  "parent": null
}
```

Research object:

```json
{
  "id": 12,
  "question": "...",
  "title": "...",
  "status": "pending | running | completed | failed",
  "stage": "planning | statutes | case_law | reading | writing | verifying | done",
  "progress": 0,
  "message": "Recherche de jurisprudence (fr, de, it)…",
  "error": "",
  "parent": null,
  "options": { "sources": [], "languages": [] },
  "created_at": "...",
  "updated_at": "...",
  "result": null
}
```

Decision object:

```json
{
  "source": "bundesgericht",
  "record_key": "CH_BGer_006_6B-1234-2020_2021-03-01",
  "court": "Tribunal fédéral",
  "level": "federal",
  "canton": "CH",
  "citation": "6B_1234/2020",
  "decision_date": "2021-03-01",
  "language": "fr",
  "title": "...",
  "url": "https://...",
  "credit": "",
  "ocr": false,
  "unofficial_translation": false,
  "text": "full text",
  "sections": {
    "facts": [812, 3790],
    "reasoning": [3790, 13267],
    "operative": [13267, 13749]
  }
}
```

`sections` gives the offsets `[start, end)` of the decision's parts in `text`,
as found by `lr_legal.split_decision`: `facts`, `reasoning` and `operative`
(the operative part, up to the signature or the appeal instructions). The
offsets count Unicode code points (Python string indexes). JavaScript indexes
strings in UTF-16 code units, so a client converts them before
`text.slice(start, end)` when the text holds characters outside the Basic
Multilingual Plane (an emoji quoted from a message takes two code units). Any
key is missing when that part was not found, and
`sections` is `null` when no part was found (headings missing, a published
extract, an OCR text without them). Each part starts at its heading; the text
before the first part (court, parties) and after the operative part
(signatures, appeal instructions, appendices) belongs to none.

`credit` is the attribution the viewer must display with the text
(`© ECHR-CEDH` for ECHR documents, or the translator's credit of an unofficial
translation), empty when the source requires none; `ocr` is true when the text
comes from OCR of a scanned document; `unofficial_translation` is true for ECHR
texts translated outside the Court.

## Memo (`result`)

Text fields are Markdown. Inline citations use `[L1]` for statutes and `[S1]`
for decisions; the frontend turns them into links to the corresponding item.

```json
{
  "language": "fr",
  "title": "Indemnisation pour 4,5 mois de détention provisoire",
  "short_answer": "Markdown, 3–8 sentences, with [L1]/[S1] citations.",
  "assessment": {
    "scenarios": [
      {
        "id": "A",
        "condition": "Acquittement ou classement",
        "outcome": "Markdown with citations",
        "amount_range": "CHF 13'700 – 20'550",
        "citations": ["L1", "S1"]
      }
    ],
    "chances": { "rating": "good | uncertain | poor", "reason": "Markdown" },
    "next_action": {
      "action": "Chiffrer et justifier les prétentions",
      "deadline": "Markdown, tied to the statute that sets it",
      "citations": ["L3"]
    }
  },
  "facts": {
    "summary": "Facts as understood from the question.",
    "assumptions": ["Assumption the analysis relies on"],
    "missing_facts": [
      "Fact the lawyer must establish, e.g. how the proceedings ended"
    ]
  },
  "issues": [
    {
      "id": "I1",
      "question": "Droit à une indemnité pour la détention subie",
      "analysis": "Markdown with citations",
      "conclusion": "Markdown",
      "confidence": "high | medium | low",
      "citations": ["L1", "S2"]
    }
  ],
  "legal_bases": [
    {
      "id": "L1",
      "label": "Art. 429 al. 1 let. c CPP",
      "sr": "312.0",
      "act": "CPP",
      "article": "429",
      "paragraph": "1",
      "letter": "c",
      "heading": "Prétentions",
      "text": "Article text as stored",
      "url": "https://www.fedlex.admin.ch/...#art_429",
      "relevance": "Why it matters here"
    }
  ],
  "case_law": [
    {
      "id": "S1",
      "source": "bundesgericht",
      "record_key": "...",
      "court": "Tribunal fédéral",
      "level": "federal | cantonal | international",
      "canton": "CH",
      "citation": "6B_1234/2020",
      "decision_date": "2021-03-01",
      "language": "fr",
      "url": "https://...",
      "holding": "What the court decided, in one or two sentences",
      "relevance": "Why it matters for this question",
      "pinpoint": "consid. 2.3",
      "quote": "Verbatim excerpt",
      "quote_verified": true,
      "points": [
        {
          "rule": "Rule of practice the decision states",
          "quote": "Verbatim excerpt supporting it",
          "pinpoint": "consid. 3.1",
          "quote_verified": true
        }
      ],
      "cited": ["ATF 149 IV 289"],
      "amounts": [
        {
          "amount": 200,
          "currency": "CHF",
          "unit": "per_day | total | percent",
          "context": "tort moral pour détention injustifiée",
          "days": 22,
          "basis": "art. 429 al. 1 let. c CPP"
        }
      ]
    }
  ],
  "amounts": {
    "summary": "Markdown: the ranges courts award and how they are computed",
    "items": [
      {
        "label": "Tort moral",
        "value": "CHF …",
        "citations": ["S1"],
        "days": 137,
        "basis": "art. 429 al. 1 let. c CPP"
      }
    ],
    "comparables": [
      {
        "source_id": "S1",
        "court": "Tribunal fédéral",
        "year": 2017,
        "amount": 200,
        "currency": "CHF",
        "unit": "per_day",
        "days": 22,
        "daily_rate": 200,
        "basis": "art. 429 al. 1 let. c CPP",
        "context": "tort moral pour détention injustifiée"
      }
    ]
  },
  "arguments": {
    "for": [{ "text": "Markdown", "citations": ["S1"] }],
    "against": [{ "text": "Markdown", "citations": ["L2"] }]
  },
  "procedure": [
    {
      "step": "Requête d'indemnisation",
      "details": "Markdown",
      "deadline": "…",
      "citations": ["L1"]
    }
  ],
  "court_preparation": {
    "checklist": ["…"],
    "evidence": ["Documents to gather"],
    "client_questions": ["Questions to ask the client"],
    "pleading_outline": ["Outline of the oral argument"]
  },
  "risks": ["Markdown"],
  "draft": {
    "title": "Requête en indemnisation (art. 429 CPP)",
    "outline": ["Markdown: one numbered part of the filing per item"]
  },
  "gaps": [
    "What could not be found or checked, e.g. no cantonal decision on …"
  ],
  "follow_up_questions": ["Suggested next questions"],
  "verification": {
    "citations_total": 14,
    "citations_verified": 14,
    "quotes_total": 6,
    "quotes_verified": 5,
    "unsupported_statements": ["Sentence that cites no source"],
    "warnings": ["Dropped citation S9: not among the retrieved decisions"]
  },
  "search_trace": {
    "queries": [
      {
        "language": "fr",
        "query": "indemnité détention provisoire injustifiée tort moral"
      }
    ],
    "sources_searched": ["bundesgericht", "echr", "..."],
    "sources_without_results": ["echr"],
    "levels": {
      "federal": { "found": 40, "read": 6, "retained": 5 },
      "cantonal": { "found": 45, "read": 4, "retained": 3 },
      "international": { "found": 2, "read": 2, "retained": 1 }
    },
    "decisions_considered": 87,
    "statutes_considered": 12
  },
  "disclaimer": "Short professional-use disclaimer in the memo language"
}
```

Ids are stable but may have gaps (`L1`, `L2`, `L5`): statute articles that a
keyword search added and the memo never cites are dropped after verification,
and markers are not renumbered. Amounts and day counts in memo text that no
retrieved source supports are kept but marked in place — « CHF 7'777 (montant
non vérifié) », « (durée non vérifiée) », and deadlines « (à vérifier) » — in
the memo's language.

In `case_law`, `decision_date` is an empty string when the decision is undated,
and `canton` follows `CaseLawHit.canton`. In `search_trace`, `levels` counts the
decisions per court level that the searches found, that were read in depth and
that the memo retained; `sources_without_results` lists the searched sources
that returned nothing, so the UI can show coverage gaps honestly.

`assessment`, `case_law[].points`, `case_law[].cited`, the `days`/`basis` keys
of amounts, `amounts.comparables`, `draft` and `gaps` are optional: consumers
must render a memo without them. `assessment.scenarios` branches the answer on
facts the question leaves open (for example how the proceedings ended) instead
of assuming them. `amounts.comparables` is built by the engine from the amounts
extracted from the decisions it read — never by the model — with the implied
daily rate when both an amount and a number of days are known. `cited` lists
decisions a retrieved decision relies on; the memo may mention them only as
"cited in [S1]".

The memo is written in the language of the question. Sources in other languages
are cited as they are; quotes stay in their original language.

## Frontend

- `/research` — composer with example questions, source and language filters,
  and the list of previous research.
- `/research/:id` — progress while running (stages above), then the memo in the
  order a lawyer reads it on a Monday morning: bottom line (short answer,
  chances, next action and its deadline), scenarios, missing facts, the
  calculation (amounts and comparables), the analysis by issue, arguments for
  and against, procedure, court preparation (pleading outline, evidence, client
  questions, checklist), draft outline, legal bases and case law (grouped by
  level), risks and gaps, then verification and the search trace collapsed. Each
  `[L…]`/`[S…]` marker links to its item; decisions open in the decision viewer.
  Actions: copy, Word export, follow-up question, open the searches as a
  project.
- `/decision/:source/*` — full-text viewer for any case-law index document.
