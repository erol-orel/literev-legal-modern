# Legal research assistant

A lawyer types a question in plain language, for example « éventuelle
indemnisation d'une prostituée qui a fait 4,5 mois de détention préventive »,
and gets back a research memo: the short answer, the legal issues, the statutes
with their text, the relevant decisions of the Federal Supreme Court, the
cantonal courts and the European Court of Human Rights (and, marked as
practice rather than case law, of federal and cantonal authorities and the
sports tribunals), the amounts courts award, the arguments on both sides, the procedure and deadlines, and a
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
| Courts, authorities | `literev/libs/entscheidsuche.py`, `import_entscheidsuche`           | Federal and cantonal courts, authorities and sports tribunals on entscheidsuche.ch, registered as sources |
| ECHR               | `libs/lr-echr/`, `manage.py import_echr`                             | HUDOC judgments and decisions into the `echr` case-law index       |
| Statutes           | `libs/lr-fedlex/`, `manage.py import_fedlex`, `api/statutes.py`      | Federal acts from Fedlex, one ES document per article and language |
| Geneva statutes    | `libs/lr-fedlex/` (`geneva`, `silgeneve`), `manage.py import_silgeneve` | Geneva acts from silgeneve.ch (rsGE), one ES document per article  |
| Doctrine           | `libs/lr-commentary/`, `manage.py import_commentaries`, `literev/libs/commentaries.py` | Onlinekommentar.ch commentaries (CC BY 4.0), one ES document per margin paragraph and language ([doctrine.md](doctrine.md)) |
| Research engine    | `libs/lr-research/`                                                  | Framework-free pipeline: plan, retrieve, read, write, verify       |
| Django integration | `literev/libs/research/`, `literev/api/research.py`, `LegalResearch` | Adapters for the ports, model, Celery task, REST API, Word export  |
| Frontend           | `src/frontend/src/pages/*dossier*.tsx`, `components/research/`, `components/dossier/` | Dossier list, question composer, progress, memo, Sources tab |

Shared types and ports live in `lr_contracts.research`: `CaseLawHit`,
`StatuteArticle`, `StatuteParagraph`, `CaseLawSearchPort`, `StatutePort`,
`LLMPort`, the optional `SimilarCaseLawPort` (the dense leg of the
case-law searches, below) and the optional `DoctrinePort` with its
`DoctrinePassage` (the commentaries' margin paragraphs, [Doctrine](#doctrine-d)).
The engine depends only on those ports.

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
| `canton`                 | `GE`, `CH`, empty for international courts and arbitral tribunals            | Jurisdiction                          |
| `citation`               | `6B_1234/2020`, `ATF 147 IV 73`, `X c. Suisse, n° 12345/19, 12 janvier 2021` | How a lawyer cites the decision       |
| `url`                    | `https://entscheidsuche.ch/docs/...html`                                     | Public link to the original           |
| `title`                  | short subject line                                                           | Displayed under the citation          |
| `credit`                 | `© ECHR-CEDH`                                                               | Attribution the UI must display       |
| `ocr`                    | `true`                                                                       | Text comes from OCR of a scan         |
| `unofficial_translation` | `true`                                                                       | ECHR text not translated by the Court |
| `dockets`                | `["6B_478/2016"]`                                                            | Docket(s) a leading decision (ATF) was published from |

ECHR documents also carry `ecli`, `importance` (1 = key case, 2 to 4 = levels 1
to 3), `grand_chamber`, `articles` (Convention articles, e.g. `5-5`; filter with
`articles.keyword`), `application_numbers` and `respondents`. The `echr` index
holds every case against Switzerland and the Court's leading case law against
every State (`docs/echr-integration.md`, « Scope »). They exist in French and
English (separate documents, many cases in only one language), so research
queries the `echr` source in both.

`dockets` is read at import from the line of an ATF's header that names the
judgment it was published from (`6B_478/2016 du 8 juin 2017`,
`6B_611/2012 / 6B_693/2012 vom …`, `1P.573/1999`, `U 123/04` for the former
Federal Insurance Court; `lr_research.citations.published_from`); a docket
printed elsewhere in the header, such as the judgment a revision request
concerns, is another judgment. It is empty for every other decision. The
case-law adapter returns it as `CaseLawHit.aliases`, and research then treats
the ATF and the Federal Court decision it was published from as one judgment,
cited as the ATF. Documents imported before the field existed carry no
`dockets`: their twins are still merged after reading, from the same header
line, and a re-import fills the field.

The ECHR source key is `echr` (level `international`, canton empty). It is the
only ECHR source: entscheidsuche's ECHR collection (`CH_BGE_012`) is kept out of
`atf`.

### Practice: decisions of bodies that are not courts

Besides the courts, entscheidsuche.ch publishes decisions of bodies that are
not courts. They are sources of two **practice levels**, never of a court
level (`lr_contracts.research.PRACTICE_LEVELS`):

| Level            | Bodies                                                                                                                                                       | Canton                     |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------- |
| `administrative` | The Federal Council (appeals), the JAAC/VPB, the data protection commissioner, the competition commission; cantonal governments and departments (AG, AR, BE, LU, SG) | `CH`, or the canton        |
| `arbitration`    | The Swiss Sport Tribunal and the disciplinary chamber of Swiss sport (private tribunals)                                                                     | empty                      |

Their labels say what they are (« Confédération — Conseil fédéral, décisions
sur recours (Bundesrat) », « Lucerne — Conseil d'État (Regierungsrat) »,
« Arbitrage — Tribunal du sport suisse (Schweizer Sportgericht) »); the
registry and import are described in
[federal-court-integration.md](federal-court-integration.md). Their decisions
are practice, not case law, and every piece treats them so:

- **Search.** `CaseLawSearchPort.search` returns up to `size` court decisions
  (`COURT_LEVELS`), then at most `PRACTICE_SHARE` (a quarter) of `size` more
  (rounded up) from the practice levels, each level in its own sub-search,
  which asks for no more than that: practice never takes the place of a court
  decision.
- **Ranking and selection.** A practice decision keeps `PRACTICE_FACTOR`
  (0.7) of its fused score; at most `practice_cap(max_decisions)` (a quarter
  of the reading set, at least 1) are read; the practice levels have no
  `per_level_min`; an issue's guaranteed decision is a court decision whenever
  one was found for it, practice answering an issue only when no court
  decision did.
- **Choosing.** The model sees practice candidates marked `ADMINISTRATIVE
  PRACTICE (not a court)` or `ARBITRATION (private tribunal, not a state
  court)`, is told the cap, and its picks beyond the cap are left out.
- **Reading and writing.** The reader names the body that decided instead of
  "the court"; the writer calls such a decision administrative practice
  (pratique administrative, Verwaltungspraxis, prassi amministrativa) or an
  arbitral award, never case law or a court, and gives it less weight than
  the court decisions.
- **Verifying.** In a sentence citing only practice and naming no court,
  « jurisprudence », « Rechtsprechung », « giurisprudenza » and « case law »
  become « pratique administrative », « Verwaltungspraxis », « prassi
  amministrativa » and « administrative practice » (« pratique arbitrale »…
  for an arbitral tribunal), with the warning `warn.practice_relabelled` in
  `verification.warnings`. A sentence naming a court is left alone: it may
  rightly speak of that court's case law.
- **Memo.** A practice decision keeps its `level` in `case_law`; in
  `search_trace.levels` a practice level appears only when the searches found
  decisions of it.
- **Word export and page.** The case-law appendix is headed « Jurisprudence et
  pratique » (« Rechtsprechung und Praxis », « Giurisprudenza e prassi »,
  "Case law and practice") when it lists practice, which is grouped after the
  court levels under « Pratique administrative (autorités qui ne sont pas des
  tribunaux) » and « Arbitrage (tribunaux privés, pas des tribunaux
  étatiques) »; the overview table and the running preview mark each practice
  decision, and the decision viewer badges it « not a court » with a note.

The text fields `title`, `descriptors`, `summary` and `document_text` use the
`case_law_text` analyzer (`lr_search.case_law_index_body`: standard tokenizer,
elision of French and Italian articles, lowercase, no stemming), so `autorité`
matches « l'autorité ». Other fields are mapped dynamically: `decision_date` is
a date and every other field is text with a `.keyword` sub-field, so exact
filters use `canton.keyword`, `language.keyword`, `citation.keyword`. `decision_date` is
missing for undated decisions, and upstream language tags are unreliable, so
search treats the requested languages as a preference rather than a filter.

### Statute index `fedlex_articles`

One document per article per language. Document id: `{sr}:{lang}:{article}` (for
example `312.0:fr:429`).

| Field              | Type    | Example                                                                                     |
| ------------------ | ------- | ------------------------------------------------------------------------------------------- |
| `sr`               | keyword | `312.0`                                                                                     |
| `act_abbr`         | keyword | `CPP` (abbreviation in `lang`)                                                              |
| `act_abbrs`        | keyword | `["CPP", "StPO"]` (all languages, for lookup)                                               |
| `act_title`        | text    | `Code de procédure pénale suisse`                                                           |
| `lang`             | keyword | `fr`, `de`, `it`                                                                            |
| `article`          | keyword | `429`, `5a`                                                                                 |
| `article_sort`     | integer | `429` (numeric part, for ordering)                                                          |
| `heading`          | text    | `Prétentions`                                                                               |
| `text`             | text    | full article text, paragraphs separated by newlines                                         |
| `paragraphs`       | object  | `[{"number": "1", "text": "...", "letters": [["a", "..."]]}]`                               |
| `section_path`     | text    | `["Titre 10 Frais de procédure, indemnités et réparation du tort moral", "Chapitre 3 ..."]` |
| `url`              | keyword | Fedlex URL of the act with the article anchor                                               |
| `version_date`     | keyword | date of the consolidated version                                                            |
| `valid_until`      | keyword | end date of that version (`dateEndApplicability`), empty when open-ended                    |
| `act_kind`         | keyword | `core` (curated act), `act`, `ordinance`, `departmental`, `other`; weighs search ranking    |
| `version_articles` | integer | articles of that version in `lang`; fewer documents mean an interrupted import              |
| `act_entry`        | keyword | fingerprint of the act's catalogue entry; a changed entry makes the import rewrite the act  |

The index covers every federal act of the internal Classified Compilation in
force (the Constitution, federal acts, Federal Assembly and Federal Council
ordinances, departmental and office ordinances), plus the two curated treaties
(ECHR, UN Covenant II); see [statutes.md](statutes.md#catalogue).
`StatutePort.search` ranks equal matches core acts first, then acts, ordinances
and departmental ordinances (a rescore by `act_kind`), so a much better match in
an ordinance still comes first. `StatutePort.get` returns `None` for an
abbreviation that several acts write the same way or that is withheld because
the corpus uses it for a cantonal act (`LPA`); the SR number always works.

`url` pins the consolidated version (`…/eli/cc/2010/267/20250401/fr#art_429`) so
the link always shows the text that was indexed. Fedlex publishes new
consolidated versions ahead of time; a version whose `valid_until` has passed
must be re-imported, and `section_path` is exposed on `StatuteArticle` so the UI
can show where an article sits (two articles can share a bare heading such as «
Droit »). Repealed articles are not indexed, so `get` returns nothing for them.

`lr_fedlex` also provides `parse_reference("art. 429 al. 1 let. c CPP")` →
`(act="CPP", article="429", paragraph="1", letter="c")`, recognising French,
German and Italian forms (`Art. 429 Abs. 1 lit. c StPO`,
`art. 429 cpv. 1 lett. c CPP`) and the act abbreviations (CPP/StPO, CP/StGB,
CC/ZGB, CO/OR, Cst./BV, LTF/BGG, CEDH/EMRK/CEDU, LP/SchKG, LAVI/OHG, LEI/AIG, …
and the unambiguous official abbreviations of every act in force: LCD/UWG,
LCart/KG, OLT 1/ArGV 1, …) mapped to SR numbers.

A numbered item (« ch. / Ziff. / n. / cifra ») named without a paragraph is
no paragraph: the engine's `ArticleReference` keeps it as `item` (« Art. 128
Ziff. 3 OR », « Art. 83 lit. c Ziff. 2 BGG »; a treaty's numbers are its
paragraphs, « Art. 5 Ziff. 5 EMRK »). The statutes stage and the verifier
(`statutes.check_subdivision`) find it as the article's paragraph of that
number where the index stores the points so (art. 197 ch. 2 Cst.: kept as
that paragraph, as before), else as a list item of the article (art. 128 CO)
or an item written in the named letter's text (art. 83 let. c LTF). The
entry then cites the article, or its letter, without the item; an item the
article does not have is dropped with a warning like a paragraph.

### Geneva statute index `rsge_articles`

Geneva cantonal law is indexed beside the federal acts, from the official
Recueil systématique genevois (rsGE) on silgeneve.ch
([statutes.md](statutes.md#geneva-statutes-silgeneve)): the acts the
corpus and the memos cite most (procedure, courts, costs, State liability,
police, administration, construction, tax), and any act imported by its
rsGE number. The documents have the mapping and fields of `fedlex_articles`,
in their own alias `RSGE_INDEX` (default `rsge_articles`, over versioned
indexes like the federal one), so a Geneva import or rebuild never touches
the federal index. Document id: `{rsGE number}:fr:{article}`
(`E 4 10:fr:10a`).

| Field                    | Geneva value                                                                                      |
| ------------------------ | ------------------------------------------------------------------------------------------------- |
| `sr`                     | the rsGE number: `E 4 10`                                                                         |
| `act_abbr` / `act_abbrs` | the official abbreviation: `LaCP` (the constitution: `Cst-GE`)                                    |
| `act_title`              | `Loi d'application du code pénal suisse et d'autres lois fédérales en matière pénale`             |
| `lang`                   | `fr`: Geneva law exists in French only                                                            |
| `article`                | the canonical designation, as for federal acts: `10a` for art. 10A                                |
| `url`                    | the act's page, `https://silgeneve.ch/legis/data/rsg_e4_10.htm` (silgeneve has no article anchor) |
| `version_date`           | « Dernières modifications au … » of the page: the date of the text in force                       |
| `valid_until`            | empty: silgeneve publishes the text in force only                                                 |
| `act_kind`               | `act` (the constitution and the laws), `ordinance` (règlements), `other`                          |

`StatuteArticle.canton` is `GE` for a Geneva article and empty for federal
law (the index does not store it: the Geneva store sets it); `sr` is then the
rsGE number. A Geneva act is designated, for the `StatutePort`, the statute
API and the citation parser alike:

- by its rsGE number: `E 4 10` (also `rsGE E 4 10`, `RSG E 4 10`);
- by its abbreviation followed by the canton: `LPA/GE`, `LPA-GE`, `LPA GE`,
  `LPA genevoise`, `Cst./GE` (the constitution, officially `Cst-GE`);
- by its bare abbreviation (`LaCP`, `LREC`, `LPA`) only where the canton is
  known to be Geneva (the text of a Geneva decision, the memo and the
  planner's bases of a research whose forum canton is `GE`: the parser's
  `canton="GE"`), and only when the abbreviation names no federal act there.
  A curated federal act always wins (`CPP` is the federal code in Geneva too,
  `Cst.` the federal constitution); a federal act generated from Fedlex with
  the abbreviation of a Geneva act wins only when the text gives its SR
  number or title; a withheld one (`LPA`, `LOJ`, `LPol`, `LCI`, `LIPP`,
  `LIP`) is the Geneva act. `StatuteReference.canton` (`GE`) and
  `cantonal_sr` (`E 5 10`) are then set and `sr` stays empty.

Another canton's marker (`LPA/VD`, `KV ZH`) names no indexed act. The memo
labels a Geneva article with the canton (`Art. 62 al. 1 LPA/GE`, the
constitution `Art. 36 Cst-GE`), so its prose citations name the canton
wherever they are read, and the writing brief gives its rsGE number
(`(rsGE E 5 10)` where a federal act shows `(RS 312.0)`). The checks match a
Geneva citation only to a retrieved Geneva article of that act, never to a
federal article of the same number, and a federal citation never to a Geneva
article.

`StatutePort.get(act, article, lang=...)` reads a Geneva designation (rsGE
number, or an abbreviation with a Geneva marker) from the Geneva index and
everything else from the federal one: a bare abbreviation is always looked up
as federal there. `StatutePort.search(query, lang=..., size=..., canton="GE")`
keeps the federal results and adds the best Geneva articles (searched in
French) after them, at most half of `size` (at least one), so the forum's law
never displaces a federal article; without `canton` only federal law is
searched.

### Cantonal statute index `cantonal_articles`

The acts in force of every canton but Geneva (its own index) and Schwyz (not
read) are indexed in
`CANTONAL_INDEX` (default `cantonal_articles`), with the mapping and fields of
`fedlex_articles`, one document per article and language the canton publishes it
in ([statutes.md](statutes.md#statutes-of-the-other-cantons)). `sr` is
the canton and the act's number (`BE 161.1`) and `StatuteArticle.canton` the
canton. Such an act is designated by that number (`BE 161.1`, `161.1/BE`) or by
its abbreviation with the canton (`LOJM/BE`, `GSOG BE`); with a forum canton of
the index, the planner's references written without the canton and left
unresolved by lr_fedlex (`art. 2 LOJM`) are looked up first as the forum's act,
then as written, and `StatutePort.search(..., canton=...)` adds the forum's best
articles after the federal ones, in the run's language when the canton publishes
in it, else in its other languages. The memo shows such an article's number as
is (`BE 161.1`, never `RS BE 161.1`). VD, NE, ZH, SZ, JU and TI are not indexed
(their own formats or PDFs only): their acts stay unresolved.

## Pipeline

`lr_research.run_research(question, ports, options, on_progress, on_snapshot)`
runs these stages and reports progress through the callback
(`on_progress(stage: str, percent: int, message: str)`) and partial results
through `on_snapshot(preview: dict)` (see "Partial results" below):

| Stage       | Percent | What happens                                                                                                                                                                                                |
| ----------- | ------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `planning`  | 0–15    | LLM analyses the question: language, facts as stated, missing facts, legal issues, the forum canton; for each issue the candidate legal bases (article references), keyword search queries in French, German and Italian (one without the claim's article for a side point the courts decide apart from it: the lawfulness of an activity, the validity of a contract, proof of income). |
| `statutes`  | 15–30   | Resolve every candidate reference with `StatutePort.get` (with the forum canton `GE`, the Geneva acts too: « art. 4 LREC », « art. 62 LPA/GE »; with a forum of the cantonal index, its acts: « art. 2 LOJM », « art. 2 LOJM/BE »); add `StatutePort.search` hits per issue (with `canton` the forum's when its law is indexed); deduplicate; keep at most 28 plus the articles the engine requests: the forum's procedural articles, the claim's own, the interest rate and the Convention articles searched, first, whoever listed them (`procedure.py`), then the issues taking turns so each keeps its first references, and each issue's acts taking turns among its references (the appeal to the Federal Supreme Court, art. 100 LTF, after a dozen CPP articles was cut).                                                                                             |
| `case_law`  | 30–55   | Run each issue's searches of the forum canton's courts and its keyword queries, each language its share of the budget, through `CaseLawSearchPort.search` (with `RESEARCH_DENSE_ENABLED`, also one semantic search per issue and one for the question through `SimilarCaseLawPort.similar`, court decisions only); fuse the results by rank; rank higher the decisions the decisions found keep citing, and look up those no search found (co-citation); the model chooses the decisions to read among the best 60 and the forum's best 6 (fallback: the best decisions per level, so the memo is not all one court, and up to 2 of the forum's courts, which the model's choice keeps); practice at most a quarter of them. |
| `reading`   | 55–80   | For each kept decision (bounded concurrency), LLM reads the excerpts below and extracts: holding, relevance to the issue, pinpoint (consid.), a verbatim quote, and any amounts awarded (at most 24 kept, the awards first, then the claims, the other sums and the costs, in the reader's order; a warning says when the cap cuts, and `ReadDecision.amounts_found` keeps the reader's count). Then up to 4 decisions the reads cite (citation chaining) and up to 2 leading decisions with the evidence of an authority are read ("Citation chaining and authority reads" below). Last, when an issue still has no decision read as its source, one search after reading: one model call writes new queries for those issues from what the reads taught, and up to 4 more decisions are read ("Searching again after reading" below). Then the articles at least 2 decisions read (and 15 % of them) cite near what the reader kept, and the plan missed, are added as statutes ("Statutes cited by the case law read" below). |
| `writing`   | 80–95   | LLM writes the memo JSON (schema below), citing only the provided statutes (`L1`, `L2`, …) and decisions (`S1`, `S2`, …).                                                                                   |
| `verifying` | 95–100  | One model call grounds the sentences the checks leave without a source, then the checks run again ("Grounding the sentences without a source"). Deterministic checks: every citation id exists; every quote is found in the decision text (fuzzy match); statements citing nothing are listed; numbers in the memo that appear in no source are flagged; a citation's marker naming another retrieved source is corrected, unless the group of markers after it names the citation's own (« art. 318 et 429 al. 2 CPP [L22] [L6] » stays). A cantonal ruling cited with the wrong chamber prefix (« AARP/434/2014 » when the ACPR/434/2014 was given, « ZK 2026 12 » for BK 2026 12: chambers number their rulings per year) gets the prefix of the one given ruling with that number and year, in any canton (cantonal dockets are read in every court's shape: « ACPR/434/2014 », « FI.2026.0250 », « BK 2026 423 », « 7H 24 318 », « 17.2022.295 », Zurich « PS260330 ») (« Référence corrigée »), unless its sentence's decision markers name only other decisions; otherwise an unretrieved decision is removed. A time limit must cite the statute stating it, except in what the reader wrote about a decision (its facts, holding, relevance), which tells the case's time limits, not the client's.    |

### Case-law searches

The planner may name a `forum_canton`: the two-letter code of the canton whose
courts would hear the matter (`GE` for « … à Genève »), empty when the question
does not say; an unknown canton becomes empty. When the planner names none, the
engine takes the one canton the question names, if any; the seat of a federal
court standing for the court (« Tribunal fédéral à Lausanne », « recourir à
Lausanne », « Bundesstrafgericht in Bellinzona ») names no forum. Nor does a
canton's name used as a common word: « Zug » and « Jura » name the canton only
after a word placing something there (« in Zug », « Kanton Zug », « canton du
Jura ») or a court or authority (« Obergericht Zug », « Stadt Zug »), never in «
im Zug » (on the train) or « studiert Jura » (studies law); and « Freiburg im
Breisgau » is no Fribourg. Its legal bases are read as federal references unless
they name a Geneva act: the prompt asks it to write the canton after a cantonal
act (`art. 12 LPers/VD`), which never resolves to the federal act of the same
abbreviation. A Geneva act (`art. 4 LREC/GE`, `art. 62 LPA/GE`, or the rsGE
number) resolves to the Geneva statute index; with the forum canton `GE`, so
does a bare abbreviation that names no federal act there (`art. 9 LaCP`,
`art. 4 LREC`, [Geneva statute index](#geneva-statute-index-rsge_articles)).
Other cantons' acts have no statute index yet: their references stay unresolved.
A decision's own text is read by its court, federal only when its canton is `CH`
(a federal court or authority), a Geneva court's in Geneva law: the legal basis
the reader gives an amount, and a memo citation of an article that no search
retrieved but the reader's decision cites, count only when the decision cites
the same act. `art. 12 LPers` in a Vaud decision is the canton's staff act and
backs neither the federal LPers nor a citation of it.

The case-law stage builds its searches in this order:

1. per issue, its first `FORUM_QUERIES` (2) keyword queries in a language of
   the forum's courts, restricted to the forum canton's cantonal courts
   (`CaseLawSearchPort.search(..., cantons=["GE"])`). The planner writes
   the second as the client's own situation, without any article, in the
   words judges use to tell such facts (the illness, the event, the timing,
   the conduct): the decisions on comparable facts rarely share the claim's
   abstract terms. On the burn-out question of research 220, « 336 CO congé
   abusif maladie personnalité protection employeur » brought up Geneva
   decisions of 2004 to 2015 (3 of its first 20 after 2015), a query of the
   facts (burn-out, dismissal after the protection period, harassment) 14 of
   20 after 2015, most on comparable facts;
2. per issue, its first `LEADING_QUERIES` (1) keyword query in the question's
   language (for an English question, in the first query language, where the
   planner writes its queries), restricted to the leading decisions
   (`LEADING_SOURCES`: `atf`; kind `leading`, never cut by the budget, none when
   the research leaves the ATF out): run on every court, the query of research
   218 on art. 336b CO ranked ATF 149 III 304, the leading case on the objection
   it requires, below dozens of cantonal decisions, and the memo never read it;
3. the keyword queries: each issue's first query in every language before any
   second query, rule queries before adverse ones, then the ECHR queries.

Queries with the same significant words in any order (the stems the budget
compares, below, numbers kept) are one search, whose issues are those of
each. Numbers of one or two digits used to be left out of that comparison,
so « art. 29 Cst arbitraire » merged into « art. 9 Cst arbitraire » and was
never run (`case_law.QUERY_KEY_STEMS`; `False` restores that key, for the
replay).

The forum searches are never cut. The keyword searches go through a budget
(`lr_research.search_budget.budget_searches`):

- **near duplicates are merged**: two searches of the same kind, language and
  scope whose significant words (numbers, and words longer than two letters,
  folded, a final « s » and then the final « e »s dropped from the longer
  ones) overlap by `NEAR_DUPLICATE` (80 %) or more (Jaccard) find nearly the
  same decisions, so the later one is left out and its issues join the
  earlier one's. No other stemming: « Untersuchungshaft » and
  « Untersuchungsrichter » stay apart;
- **each language keeps its share** of `MAX_SEARCHES` (96): the Swiss searches
  of each query language form one queue and the ECHR searches another; the
  queues give one search each in turn (the question's language first, the
  ECHR last, at most `MAX_ECHR_SEARCHES`, 12), so a French question keeps its
  German and Italian searches, which alone find the federal decisions written
  in those languages (a search only finds decisions in its own language or
  untagged). A language with fewer searches leaves its share to the others.
  Within a queue the order above holds, so the searches left out are each
  language's last (third and fourth queries, second adverse ones).

A cap of 60 as a single queue left 12 to 89 of a plan's searches out, the
fact-specific angles and the other languages first. Shared by language, 60
still left 430 of the gold set's searches out, among them the searches ranking
three gold decisions first to eighth; 96 leaves 174 out, finds 35 gold
decisions against 32 and puts 23 in the chooser's pool against 22, for about
twice the search time (about a minute per question). The searches left out are counted in the log
and in `verification.warnings` and listed in `search_trace.dropped` (the merged
near duplicates are in neither). Neither the log nor the warnings ever carry a
query: the queries restate the client's facts, so they appear only in
`search_trace`; a failed search is reported as a count too.
The cross-encoder (`RERANK_ENABLED`) scores each search's hits against its
keyword query. The Swiss keyword searches (rule, adverse and forum) ask for
decisions containing most of their terms
(`CaseLawSearchPort.search(..., require_most_terms=True)`; the Elasticsearch
adapter sets `minimum_should_match` 75 %), which read more relevant decisions
on every plan measured (`docs/rag-evaluation.md`); the ECHR queries, not
measured, match on any term. A query of more than `LONG_QUERY_TERMS` (5) words
that opens with an article and an act (« 429 CPP », `query_anchor`: an act
abbreviation with two capitals at least) also lets in decisions holding
`LONG_QUERY_MINIMUM_SHOULD_MATCH` (60 %) of its words and both the article and
the act; those holding 75 % are found without them, as for a shorter query.
The two matches are summed: the 75 % match weighs `STRICT_BOOST` (2) times its
score S and the 60 % match S, so a decision holding 75 % of the words scores 3S
with the article and act and 2S without them (about 1.5 times more), and one
holding 60 % with them S. This is a weighting, not an order: a short decision
holding 60 % can outscore a long one holding 75 %. A long query that does not
open with an article and act is matched as a shorter one (75 %): the article is
what keeps 60 % precise, and stop words count among the words (60 % of six
words is three, which « de », « la » and one term would reach). `None` turns
the looser match off. On the server 4 of 41 gold decisions held only 4 of 7 or
5 of 8 words of every query meant for them. A first form, which required the
article and act of every decision found, those holding 75 % included, read 17
of 41 there against 16 without it, within the 1 or 2 decisions of noise
between runs, and lowered the MRR of the local G1 plan (0.21 to 0.12): the
present form is to be measured again, over repeated runs, before it is kept.

The Elasticsearch adapter finds only decisions with a text to read: a filter
(no score) requires `document_text` or the `document` markup the reading falls
back to (`case_law.TEXT_FILTER`, `REQUIRE_TEXT`). 5,502 Geneva decisions
(5,199 of the `chambre_administrative`, 303 of the `chambre_civile`) have
neither, and one chosen took a reading slot for nothing;
`--set literev.libs.research.case_law:REQUIRE_TEXT=false` finds them again.

Each search asks for `SEARCH_SIZE` (40) hits, shared round-robin by court
level (20 per level for the federal and cantonal courts; a forum search,
cantonal only, keeps 40). The Swiss keyword searches (rule and adverse) leave
the ECtHR out (`CaseLawSearchPort.search(..., levels=SWISS_SEARCH_LEVELS)`),
which the ECHR searches cover: searched with them, it took a third of a French
search's places, leaving the federal and cantonal courts about 13 each against
20 in German or Italian (`SWISS_SEARCHES_WITHOUT_ECHR`;
`--set lr_research.case_law:SWISS_SEARCHES_WITHOUT_ECHR=false` restores it). On the
server's nine plans, 40 against 20 read one more gold decision, put three more
in the chooser's pool and found three more, for about 10 % more time. Every
sub-search of a query carries the same `preference` (a hash of the query), so it
is served by the same shard copies on every run: copies of a shard can score a
decision slightly differently, and two runs of one plan would otherwise rank
close decisions differently.

The international sub-search ranks by authority as well as by text: the
Elasticsearch adapter wraps its query in a `function_score` that multiplies the
score by the largest of 2 for a case against Switzerland
(`respondents.keyword` = `CHE`), 1.5 for a Grand Chamber case (`grand_chamber`)
or a key case (`importance` 1), 1.25 for a level 1 case (`importance` 2), and 1
otherwise (`case_law.AUTHORITY_FACTORS`, `score_mode` max, `boost_mode`
multiply). For the same text match a Swiss case ranks first, then the Grand
Chamber and key cases, then level 1 cases, then an ordinary judgment against
another State, which needs a text score more than twice a Swiss case's to
outrank it; the order of the Swiss cases among themselves is unchanged. It is a
signal, not a filter. Reranked scores (`RERANK_ENABLED`) are multiplied by the
same factors. The adapter passes the case's `respondents` and whether it is a
key case (`CaseLawHit.key_case`, `importance` 1) to the engine, which treats a
Grand Chamber case as a leading decision (its `LEADING_BONUS` and the leading
quota) only against Switzerland (by its respondents, else « c. Suisse » / « v.
Switzerland » in its title) or as a key case (`GRAND_CHAMBER_SWISS_OR_KEY`;
`--set lr_research.case_law:GRAND_CHAMBER_SWISS_OR_KEY=false` restores every
Grand Chamber case): in the G1 plan, *Demirtaş c. Turquie [GC]* was the
pool's second, ahead of ATF 143 IV 339. The federal and cantonal sub-searches, the forum searches (which
only touch cantonal courts) and the per-level interleaving are unchanged.

Results are fused by rank within each court level: a search contributes
`(RANK_K + 1) / (RANK_K + 1 + rank)` (`RANK_K` 5) to each decision it returns,
and a decision's score is `BEST_SHARE` (0.25) of its best contribution plus the
rest of the mean of its `FUSION_DEPTH` (3) best. In a keyword search, the
contributions of the ECtHR and of the practice levels
(`SCORE_WEIGHTED_LEVELS`) are weighted by their level's best score over the
best score of the Swiss courts (federal or cantonal) in that search, at most 1
(`case_law.level_weights`; none in a search that found no Swiss court
decision, such as an ECHR search, or whose scores are not positive): ranks
alone gave the first hit of the small ECtHR level the score of the first ATF
however poorly it matched, and the ECtHR took 27 % of the chooser's pools
(177 of 660 places, 39 of the 110 top ten) for 0.7 % of the decisions read.
The replay compares without it with
`--set lr_research.case_law:SCORE_WEIGHTED_LEVELS=[]`. Being returned by many searches
cannot outweigh ranking high in a few, and a decision one precise search puts
first is not drowned by those many searches put mid-list (on the server, 9 of
41 gold decisions were ranked high by one search and fused low). An ATF and the
decision it was published from (`CaseLawHit.aliases`) are one candidate under the ATF. The
ATF is only the published extract: the full judgment also holds the facts, the
considérants not published and the operative part, with amounts the extract
leaves out. When a search returned the judgment too (`Candidate.twin`), the
reader reads both whole. When the two together exceed the model's context, the
judgment takes what the ATF leaves, at least a third (`TWIN_SHARE`): its
search passages not in the ATF, its facts and its operative part (up to half
of what is left, read as in the excerpts below), or its last characters when
`split_decision` finds no operative part.
Quotes, amounts and bases are accepted from either version, and the verifier
checks the memo against both texts. A quote found in the ATF is pinpointed in
it (`consid. 3.1`); one found only in the judgment carries its docket
(`consid. 4.1 (6B_478/2016, non publié)`), and so does every pinpoint of the
memo's texts to a considérant the ATF leaves out ("Pinpoints" below).

One decision held by two sources is one candidate too. The Geneva ATAS are in
`chambre_administrative` (the court's export) and in `ge_cj_014`
(entscheidsuche.ch), with different record keys. Before fusing,
`case_law.merge_hits` calls `duplicates.merge_duplicates`, which matches hits
of one court level by `lr_legal.identity_keys` over their `citation`: the
decision number (`ATAS/1030/2014`). A case number counts only within the
series of the court that decided, which a hit gives only through a decision
number, so a copy cited by its case number is not merged (shown twice rather
than merged with another instance's decision in the same case); two different
decision numbers never match, nor two hits of one source. Every copy becomes
the richer hit (one with its whole text before one whose text is cut,
`CaseLawHit.truncated`; then most of summary, title, URL, language and date,
those it lacks filled from the other); a decision found twice in one search
keeps its first place, the better score and the passages of both. A source
whose copy was merged into another's still counts as having results
(`sources_without_results`). The indexes are not changed. See
[Duplicates across sources](federal-court-integration.md#duplicates-across-sources).

The forum-scoped search does not raise a decision's rank among all decisions:
it only counts in a separate `forum_score`, the decision's best contribution in
any search (the first hit of a forum search scores 1, as the first hit of a
keyword search does). The forum's courts have a share of the reading set of
their own (`case_law.forum_reads`): `FORUM_SHARE` (a third) of
`max_decisions`, rounded (4 of 12), never more than the forum's decisions whose
`forum_score` reaches `SCORE_FLOOR` of the best decision's raw score (without
the leading and issue bonuses), so a forum with little on the point leaves its
slots to the other courts. The quota selection fills them with the forum's best
decisions by `forum_score`, and the rest of the budget by the quotas below
among the other decisions (`select_general`). They are the practice the judge
will follow: how the forum's courts apply the rule, the amounts they award,
their procedure. Research 219 and 220 read 7 and 2 of the forum's decisions
with the former fixed minimum of 2, the model choosing the rest among a pool
where the forum had 12 places of 66: the forum's share depended on the
model's draw. Measured and left out on the stored G1 and G7 runs: ranking the
forum's decisions by the fusion of their ranks among the forum's, breaking the
ties of the best contribution by that fusion, and four forum queries per issue
with an adverse one; each ranked the forum's gold decisions lower among the
forum's (ACJC/1388/2025 9th to 13th instead of 2nd).

When the planner reports that the law governing an issue changed
(`regime_changes`: an act and the date from which it applies), a decision
dated before that date keeps `FORMER_LAW_FACTOR` (0.5) of its score, its
`forum_score` and its co-citation bonus (`case_law.apply_regime_changes`). A
change applies only to the decisions on its act, at its own date
(`REGIME_CHANGES_BY_ACT`): a decision is demoted when every issue it was found
for (every issue for an authority found for none) names the change's act in
its legal bases or its queries, with an article (« 243 ZPO », « art. 429 al. 1
let. c CPP »; for a replayed plan, the queries of its searches), and a change
whose act the catalogue does not know (« AIG: Einführung der migra… », a
description cut at 40 characters) is ignored. A decision is demoted once,
whatever the number of changes. Before, the latest date of all changes
demoted every older decision: the ZPO revision of 2025 halved the four leading
cases on art. 337 CO of G2 (1 of 4 read, against 2 of 4 without the change),
and the unknown « acts » of G5 its three gold decisions (0 of 3 read, against
2 of 3). The replay restores that with
`--set lr_research.case_law:REGIME_CHANGES_BY_ACT=false`.

#### Semantic searches (the dense leg)

A keyword search only finds decisions sharing the plan's words: a decision on
the same facts in other words (« incarcérée cent trente jours » for « 4,5 mois
de détention provisoire ») escapes it. With `RESEARCH_DENSE_ENABLED` (default
off) the stage adds semantic searches of kind `similar`
(`lr_research.case_law.similar_searches`), in the question's language:

1. per issue, its statement followed by the facts as stated (at most
   `SIMILAR_FACTS_CHARS`, 800 characters, of them; the whole text at most
   `SIMILAR_TEXT_CHARS`, 2,000; both cut at a word), counted for that issue;
   issues with the same text share one search;
2. the whole question, which serves no issue.

At most five texts (four issues and the question) go to
`SimilarCaseLawPort.similar(texts, languages=..., sources=..., size=20)` in
one call, started first and run alongside the keyword searches; it is one
progress step. The `languages` are the query languages, and English with the
ECHR. The cap `MAX_SEARCHES` does not apply to them. The Django adapter
(`literev/libs/research/similar.py`, `ElasticsearchSimilarCaseLaw`):

- searches the courts only (`COURT_LEVELS`): the practice levels
  (administrative authorities, private tribunals) have no section index, and
  a decision whose metadata names one is left out;
- counts the chunks of the selected sources' `<source>_sections` indexes (an
  alias works; a source without one is skipped) and, when there are none,
  stops: nothing is embedded;
- embeds every text in one request with `HYBRID_EMBED_ENGINE`, the engine the
  section indexes were built with (`embed_section_queries`, 20 s timeout);
- runs one `knn` sub-search per text and court level in one `msearch`
  (`k` = `RESEARCH_DENSE_K`, 50 chunks; `num_candidates` =
  `RESEARCH_DENSE_NUM_CANDIDATES`, 200), so a large federal index cannot crowd
  the cantonal courts out;
- groups the chunks per decision (its best chunk's cosine score, up to three
  closest chunks of at most 1,200 characters as its passages), reads the
  decisions' metadata from their case-law indexes in one `mget` (a decision
  missing there is left out), drops those tagged with a known language not
  searched, and interleaves the court levels by rank, up to `size` per text.

Elasticsearch's basic licence has no `rrf` retriever, so the engine fuses the
hits itself, as it fuses a keyword search's: a hit contributes
`(RANK_K + 1) / (RANK_K + 1 + rank)` within its court level, times
`SIMILAR_WEIGHT` (1.0, to tune with the replay), to the decision's score (see
the fusion above) and to its issue. A decision
found only by meaning ranks like a keyword search's hit at the same rank; one
found both ways has one more contribution. The similar text adds no term to
`Candidate.queries`, so the reader's excerpts still centre on the keyword
terms; the decision's closest chunks are its passages for the model's choice
and the reading.

The dense leg never fails a research. When it fails (Elasticsearch
unreachable, every sub-search failed, the embedding refused, timed out or
short of a text), the failure is logged with its type only and the research
goes on with the keyword searches; `SearchUnavailable` is still raised only
when every keyword search failed. With `USE_HACTAR_LLM` on and
`HYBRID_EMBED_ENGINE` not `hactar`, the leg stays off (a warning says so), so
the question does not reach OpenAI's embeddings when the research runs on
Hactar. Its searches are traced apart, in `search_trace.similar`.

A sub-search Elasticsearch rejects for load (HTTP 429,
`es_rejected_execution_exception` or `circuit_breaking_exception`), whether
whole or on some of its shards, or that times out, is retried up to
`MSEARCH_RETRIES` (3) times after 1, 2 and 4 seconds
(`case_law.msearch_with_retries`, for the keyword, dense and gold-probe
searches); the last answer is kept, and a partial one adds the warning that
decisions of that level may be missing. These warnings go to
`verification.warnings` in the memo's language
(`ElasticsearchCaseLawSearch.warnings_in`, messages
`warn.level_search_failed` and `warn.level_search_partial` of
`lr_research.i18n`: « Certaines recherches portant sur les tribunaux
cantonaux n'ont donné que des résultats partiels : des décisions peuvent
manquer. »); a French memo carried them in English before. The retries and
the failed shards of each keyword search are recorded in
`search_trace.search_outcomes`. In owner research 53 a force merge
and parallel replays made the cluster reject 902 searches within two
minutes, and one cantonal search lost 90 of its 93 shards; partial shard
answers were not retried then.

Each research then costs one embedding request and three more Elasticsearch
requests (`count`, `msearch`, `mget`), run in parallel with the keyword
searches.

#### Co-citation authority

A lawyer recognises the leading decision on a point because every judgment on
that point cites it. A keyword search does not: the leading decision is short,
often in another language than the question, and ranks below the many
judgments applying it, when its words match at all. Citation chaining finds
such decisions only after the reading, among the few the reader lists. After
the fusion, `lr_research.authority.add_authorities` reads the decisions cited
(`lr_research.citations`) in the matched passages of the best `AUTHORITY_POOL`
(200) candidates and of the forum's best `FORUM_CITING` (10, by
`forum_score`): passages are where a search's terms are, so a decision cited
there is cited for the point searched, not for the admissibility of an appeal. Every ATF of a list counts, also after the page or the
references of the one before it (« ATF 143 IV 469 consid. 4.1 p. 472; 142
IV 129 … », « S. 246 f.; », « pag. 284; », « mit Hinweisen; », « et les
références citées; », « ss; », « … et 142 IV 129 »). A decision's `Candidate.cited_by` is the number of
those candidates citing it, under any of its citations (an ATF and its docket
are one decision); a candidate never counts for itself. A decision cited by at
least `COCITED_MIN` (2) of them is an authority:

- its `Candidate.authority` is `AUTHORITY_BONUS` (0.75) ×
  `(RANK_K + 1) / (RANK_K + 1 + r)`, `r` being the number of authorities cited
  more often, added to its fused score before the language and practice factors
  apply (`case_law.final_score`); the regime changes, applied after this step,
  keep `FORMER_LAW_FACTOR` of it for a decision under the former law, as of its
  score. So an authority found low by the searches enters the chooser's pool
  and the quota selection. The quotas' floors are measured on the best score
  without the co-citation bonus, which would otherwise raise them above the
  decisions the searches rank first (three gold decisions read before were
  lost so on the server);
- the `AUTHORITY_LOOKUPS` (10) most cited authorities no search found are
  looked up by their citation (one search each, `LOOKUP_SIZE` hits, in
  parallel; a hit is accepted only when it is that decision, as in citation
  chaining) and join the candidates without passages (a lookup's highlights
  only repeat the citation), with the issues the candidates citing them rank
  high for (their `strong_issues`: none when no citing candidate ranks high for
  one, and the reader then reads it against every issue) and up to
  `AUTHORITY_QUERIES` (6) of their queries for the reader's excerpts. A failed
  lookup is skipped. The Elasticsearch adapter looks an ATF or a federal docket
  number up in the federal courts only, and never reranks a lookup
  (`reference_key`): the cross-encoder reads a citation as text. A decision
  found under another of its citations (the judgment an ATF was published
  from) takes the citations and is not added twice;
- an authority added by a lookup answers no issue in the quota selection (it
  has no `strong_issues`): cited for every issue whose searches found a
  decision citing it, it would otherwise stand in for all of them in a single
  place. Nor does it answer one through the selection's fallback (an issue no
  decision ranks high for, such as one found by the forum's searches alone,
  takes the best decision found for it): its issues are only those its citing
  candidates rank high for, which such an issue is not.

The step reads no text and costs at most ten searches; it is model-free, so
`scripts/replay_retrieval.py` measures it. Setting `AUTHORITY_POOL` to 0 turns
it off. The bonus scale is a first guess, to tune with the replay
(`--set lr_research.authority:AUTHORITY_BONUS=…`). The pool and the minimum
were measured (December 2026, 55 stored runs replayed: 27 of G1, 28 of G2 to
G8, each run's recorded searches on the same indexes): 200 and 2 against 100
and 3 put 0.26 more gold decisions of G1 in the chooser's pool and 0.29 more
of G2 to G8 (paired, standard error 0.13 and 0.10), with no more lookups. The
leading decisions the planner's wording reaches only in some runs are found
more often: ATF 142 IV 237 in 22 G1 runs of 27 against 12, ATF 144 IV 202 in
14 against 10. Since `choosing.AUTHORITY_READS` reads the pool's authorities
cited by `COCITED_MIN` decisions, a decision cited by two is now one of them.

#### Choosing the reading set

The fused ranking orders decisions by their keyword scores, which cannot tell
a decision on the same legal issue from one that only shares its words. So
the model then chooses the reading set (`lr_research.choosing`): it is shown
the best `CHOOSING_POOL` (54) candidates — citation, court level (with the
canton of a cantonal court), date, what the searches say of it (« leading »,
« cited by N » for an authority, « #N in a search » for its best rank in its
level in any search, the issues it ranks high for), title and
two matched passages each — of which the decisions in another language than
the question's (`language_factor` below 1, so leading ones excepted) take at
most `CHOOSING_OTHER_LANGUAGE_SHARE` (0.15) unless nothing else is left, the
forum's courts left out (they are chosen apart, below), then up to
`CHOOSING_TOP_EXTRA` (12) decisions not shown yet that a search ranked within
the first `CHOOSING_TOP_RANK + 1` (5) of their court level, best place first
(the fusion ranks a decision many searches return mid-list above one a single
precise search puts first: in research 32 and 33, 8 of 22 gold cases were
ranked 1st to 8th by a search and 68th to 2,175th after fusion; both
constants are to be swept on the server's replay), with the question, the
issues and the forum canton, and returns the ids of the
`max_decisions` worth reading, best first (`{"pick": ["c3", "c0", …]}`),
favouring decisions on the same issue, the leading and most cited decisions
on it, when the question asks for an amount those awarding one for facts
like the client's (a similar duration, salary or harm: in the A/B measure of
December, only one G1 run of three read an award for a duration within half
to twice the client's, and the range stayed a single figure) beside the
leading decisions on the issue, never in their place (G2, candidate F: BGE
135 III 405, fourth of the pool, gave way to award decisions), at least one
per issue and the adverse ones. A short pick is completed from the quota
selection above. The forum's slots are chosen by a call of their own, run
beside that one (`CHOOSING_FORUM_SYSTEM`): the model is shown the forum's best
`CHOOSING_FORUM_POOL` (30) decisions by `forum_score`, then up to
`CHOOSING_FORUM_OWN` (10) more, the best by `forum_own` (what the searches of
the forum's courts alone gave them: a decision ranked first among the cantonal
decisions of a search of every court has the best `forum_score`, and those are
often older decisions found by abstract terms; the forum's own searches, its
fact query among them, rank the comparable cases). Replayed on nine stored
plans, the ten more slots kept every forum gold decision in the pool and added
a comparable Geneva decision of 2016 on burn-out (research 220), the recent
decisions of that pool going from 5 to 9 of the forum's (Vaud's, G3: 8 to
13); weighting the searches of every court lower in `forum_score` instead
(0.5, 0.25, 0) lost three of G1's Geneva awards from the pool. The model is
shown them in the same form and picks the ones showing the practice the forum's judge will follow (the same
issue in a comparable situation, the amounts awarded or refused for facts like
the client's, as many issues as the candidates allow, a claim refused or
reduced, the more recent of two decisions of equal use); a short pick is
completed by `forum_score`, and a failed call keeps the quota selection's
forum decisions (`search_trace.forum_chooser`: `model`, `ranking` when there
are no more candidates than slots, or `fallback:<error type>`, which the
warning reports too). Then the `AUTHORITY_READS` (2) most cited authorities of the pool (an
authority bonus: cited by at least `COCITED_MIN` decisions found; no practice
decision) are read whatever the model picked (`choosing.keep_authorities`): in
research 32 the model left out ATF 143 IV 339, cited by five decisions found.
Each missing one fills a free slot, else takes the place of the last pick that
is neither the forum's nor an authority and whose issues the other decisions
still cover; with no such pick it stays out. Then the Federal Court's leading
decisions (the ATF series) among the first `TOP_LEADING_RANK` (10) of the pool
that the reading set lacks are read beside the picks, best ranked first, at
most `TOP_LEADING_READS` (3) (`choosing.keep_top_leading`): in G1 run 1 of
candidate H the model left out ATF 146 IV 332, 143 IV 339 and 137 IV 352,
ranked 3rd, 12th and 13th of its pool, while the five other runs of candidates
G and H missed at most one gold decision of their pool each. The cap on
decisions read does not count them. The ECtHR's Grand Chamber cases are left
out: Naït-Liman v. Switzerland ranked among the first 20 of the pool in 12 of
the 21 runs of G2 to G8 (employment, tenancy, debt collection, data
protection), never read by the model. Simulated on the 33 stored runs of
production, G and H, this read 6 more gold decisions on G1 and 2 decisions
more per run on G2 to G8. After them, the ATF of the whole pool that a single
search ranked first in its court level (`best_rank` 0) and the reading set
still lacks are read too, pool order, at most `FIRST_LEADING_READS` (2): ATF
146 IV 332, first of a search but fused far down the pool, was left out in four
of 18 stored G1 runs. Simulated on 32 stored runs: 6 gold decisions more on the
18 G1 runs, none on the 14 runs of G2 to G8, 2 reads more per run (reading every
such ATF: 4.9 reads more on G1 for the same gain, 11.4 on G2 to G8).
Last, when at least `LOW_AWARD_MIN` (2) decisions of the pool, or of the forum
canton's decisions found beyond it (`choosing.low_award_pool`, best forum score
first; `LOW_AWARD_FORUM`), state a daily rate in their
passages (`content_rules.per_day_rates`: not a sum claimed, a day-fine or
another head of damage such as the loss of earnings; no practice decision),
the `LOW_AWARD_READS` (1) one stating the lowest is read beside the picks
when it is lower than every rate the passages of the decisions read state
(`choosing.keep_low_award`; the pool's order, then the forum's, between equal
rates). The forum's decisions count because its awards rarely reach the pool:
in 4 of 12 stored G1 runs ACPR/434/2014, a gold award at CHF 100 a day ranked
124th to 2,360th, was the one whose passages stated the lowest rate, and on
G2 to G8 no decision of the forum stated a rate in its passages. A rate
below `LOW_RATE_FLOOR` (half) of the highest rate stated counts for neither,
as the range never starts below it (in G1 research 43, CHF 75 a day came
before CHF 100). It is
read in addition, the cap on decisions read does not count it: the range's
low end is the lowest rate the decisions read award for a comparable
duration (`content_rules.comparable_low_rate`), and in the measure of
candidate F the decisions awarding CHF 100 a day (AARP/605/2013,
6B_909/2015) were in the pool in two G1 runs of three and never picked,
while the model read those at CHF 152 and 160. An unusable reply is retried
once; if the model still fails, the quota selection is kept, with the pool's
most cited authorities, its leading decisions ranked on top and its lowest
daily rate put back as above,
`search_trace.chooser` records
`fallback:<error type>` and a warning says so. When there are no more
candidates than slots, the quota selection is kept unchanged (`chooser`
`ranking`). Setting `CHOOSING_POOL` to 0 turns the step off.
`CHOOSING_TOP_EXTRA` and `CHOOSING_TOP_RANK` are module constants that the
replay sets without a code change
(`scripts/replay_retrieval.py --set lr_research.choosing:CHOOSING_TOP_EXTRA=6`).

The pool's shape was measured in December 2026 by replaying 55 stored runs
(27 of G1, 28 of G2 to G8: each run's recorded searches, on the same indexes,
no model) and counting the gold decisions in the pool. Every Italian query
returns the same few Italian decisions, which gather many contributions: they
took 17 of the first 60 places of G1, a French question. Capping the other
languages at 0.15 of the pool put 0.33 more gold decisions of G1 in it (0.07
on G2 to G8); twelve forum slots taken from the ranking put 0.41 more of G1 in
it (Geneva's awards, first of a forum search, ranked 100th to 600th by the
fusion; one fewer in one run of G2 to G8). With the co-citation pool and
minimum above, the pool holds 8.00 gold decisions of G1 against 6.81 (paired
difference +1.19, standard error 0.15) and 2.18 of G2 to G8 against 1.89
(+0.29, 0.10); its spread from run to run is unchanged (standard deviation
1.25 against 1.22 on G1): about half the misses are decisions no search
finds, depending on the planner's wording (HANDOFF item 68). Measured and left
out: one place per issue (no change), fusing on one or two contributions,
other fusion shares, a lower `OTHER_LANGUAGE_FACTOR`, and searches built from
the plan's legal bases (each article and its act in every language, or two
bases of an issue together: « 429 StPO 42 OR » finds ATF 142 IV 237 first, yet
the 34 to 72 searches more drowned other gold decisions in the fusion, -0.4 to
-1.9 on G1; given places of their own beside the ranking, they added none).

Replayed on the eight gold questions (their recorded searches, 12 slots), the
quota selection read 6 of the 30 gold decisions; the model's choice read 13
with `gpt-4.1-mini` and with `gpt-6.1-terra`, and 9 to 10 when its order was
fed back into the quotas. A pool of 100 read 12. Raising the slots to 20 with
the quotas read 11. The other levers measured did not help: no ECHR searches
(6), a larger share of decisions in another language (6), fusing on one or
five contributions (4, 6), and no leading bonus (3). Nine gold decisions are
found by no search at all, although all but one are indexed: the planner's
queries are the next lever.

`scripts/replay_retrieval.py` replays this stage without the model and scores
the gold set's expected decisions: per decision its fused rank and rank per
level, its best rank in its level in any single search (`1-search`), whether
the chooser sees it (`pool`), whether the quotas read it (`read`) and how many
decisions found cite it (`cited`); then the leading decisions
`keep_top_leading` reads beside the quotas' set (`read as a leading decision
ranked on top`, with their pool rank; `top_leading` in the JSON) and the
decision `keep_low_award` reads beside them, from the pool or the forum's
decisions found, for the lowest daily rate its passages state (`read for the lowest daily rate`, `gold` when it is a gold
decision; `low_awards` in the JSON). A stored research runs again the searches
its `search_trace` records, exactly as they ran
(`lr_research.case_law.run_searches`); with `--rebuild` its recorded searches,
run and dropped, become a plan again and are built anew (budget and forum
searches included), so a change to how the searches are built is measured on
it; a hand-written plan (`scripts/retrieval_plans/`) is always searched as a
planner's would be. Measure retrieval changes with it. Being model-free, it
scores the quota selection, not the model's choice; `pool` says what the model
could choose. `--dense` adds the dense leg (a stored research's recorded
`similar` searches, else, for one run without it, searches built from its
memo's issues and facts and its detail's `question`; a hand-written plan's
from its `question`, `facts` and issues) and `--no-dense` leaves it out; with
several plans a last line totals the gold decisions read, in the pool and
found, the MRR and the seconds, so two runs compare directly. A plan with a
partial or failed search (the port's `warnings`, or failed searches) is marked
`INVALID` and left out of the total:

```bash
python scripts/replay_retrieval.py scripts/retrieval_plans/*.json research-*.json --no-dense --json keyword.json
python scripts/replay_retrieval.py scripts/retrieval_plans/*.json research-*.json --dense --json dense.json
python scripts/replay_retrieval.py research-*.json --rebuild --set lr_research.authority:AUTHORITY_POOL=0
```

`--dense` embeds the plans' texts with `HYBRID_EMBED_ENGINE`, the only model
call the replay makes.

`scripts/diagnose_gold.py` says why each gold decision is missed or ranked
low. It replays the plans the same way (keyword searches only), looks each
gold decision up in every case-law index by citation, docket or record key
(source, level, language, date) and probes every search the plan ran or the
cap dropped with the exact Elasticsearch sub-search the adapter sends for the
decision's court level (`ElasticsearchCaseLawSearch.level_searches`),
restricted to the decision by an `ids` filter: whether it matches, its rank
among the level's hits (BM25, before any reranking), and when it does not
match, whether it would without the language filter, without requiring most
terms, or without both, and which of the query's words it lacks
(`literev/libs/research/gold_probe.py`). It prints one line per decision with
the first cause that applies — `missing` (in no index), `read`, `pool`,
`fused-low` (found, out of the pool), `dropped` (a dropped search would have
returned it), `depth` (matched below the hits a search keeps per level),
`language`, `terms`, `language+terms`, `no-match`, `scope` — and the causes
counted over every decision. It only reads.

```bash
python scripts/diagnose_gold.py scripts/retrieval_plans/*.json research-*.json --rebuild --json diagnosis.json
```

The engine must never invent a source: anything the LLM cites that was not
retrieved is dropped and reported in `verification.warnings`. When the corpus
has nothing relevant for an issue, the memo says so instead of answering from
the model's memory.

#### Citation chaining and authority reads

After the first reading round, `lr_research.chaining` reads up to
`MAX_CHAINED` (4) decisions the decisions read list in `cited` and that are
not read yet: leading decisions (ATF / BGE / DTF) first, those of the part
of the official collection most of the leading decisions read belong to
(`chaining.read_part`: IV for a criminal-procedure question; none on a tie)
before the other parts, then the most cited, then the most recent volume,
then in the order first cited; a decision the searches found is taken from
them, any other is looked up by its citation (`MAX_CHAIN_LOOKUPS`, 12). In
the production G1 runs the four places went to older decisions of other
parts cited two or three times (ATF 125 II 554 on victim support, 113 Ib
155, 123 III 10), while ATF 142 IV 237 (proof of lost earnings), cited by
one to four decisions read in each run, was read in one run of three.

Then up to `AUTHORITY_CHAINED` (2) more leading decisions still unread are
read on the evidence that they are the authorities on the point
(`chaining.authority_targets`): each decision read (not irrelevant) whose
`cited` names it counts `READ_CITATION_WEIGHT` (2), each decision found whose
search passages cite it counts 1 (its `Candidate.cited_by`, "Co-citation
authority" above), and `AUTHORITY_EVIDENCE` (3) is needed: cited by two
decisions read, by one read and one found, or by three found. The strongest
evidence is read first, then the best ranked among those found, then the
first cited; an ATF the reads cite and no search found is looked up by its
citation. Practice decisions never qualify. A decision read whose search
passages cite the decision is also in its `cited_by`: it counts once, as a
read (2), not 3. Setting `AUTHORITY_CHAINED` to 0 turns it off.

The authority reads are a round of their own, after the chained reads: the
evidence counts the chained decisions' `cited` lists, and their full text
gives the docket an ATF was published from (`chaining.read_keys`), which
keeps the same judgment from being read twice; neither is known before the
chained decisions are read. Reading both in one round would drop that
evidence, a change the simulation below did not measure, and with the
default four workers the four chained and two authority reads would still
take two waves.

Why: on the 23 saved G1 memos (one question, versions b3 to b11), the gold
decisions read ranged from 2 to 7 of 11 (mean 4.65). Five gold decisions are
almost never read (the searches rank them out of the pool or miss them); the
spread comes from the six leading ones, read 106 times out of 138. Of the 32
misses, 15 were cited by a decision read, and replays of the same engine put
most of them among the authorities of the search (cited by 3 to 11 decisions
found): the model choosing the reading set left them out, and chaining,
taking the first listed among decisions cited once, took others. Simulated
on the saved memos with the four G1 replay pools, the two authority reads
raise the gold read from 4.65 to 5.11 (spread 2–7 to 3–7, standard deviation
1.20 to 0.89) and add 6 gold decisions on 14 memos of the other questions
(G4, G5, G8), for about 1.9 more reads per research. The two leading gold
decisions no decision cites (ATF 149 IV 289 and 146 IV 332, recent) still
depend on the model's choice.

#### Searching again after reading

The case-law searches are written by the planner before any decision is
read. Once the reading is done (the chained and authority reads included),
`lr_research.after_reading` searches once more for the issues still without
a source, with what the reading taught.

**Issues without a source.** An issue has a source when a decision read
successfully (`ok`) and judged `high` or `medium` lists it among its
`issues` (the reader's ids, else those of the searches that found it), the
two readings of one judgment (its ATF and its docket) counted as the memo
keeps them (`chaining.dedupe_reads`). A decision only tangential to the
issue (`low`), judged irrelevant (`none`) or whose reading failed is no
source (`after_reading.issues_without_source`).

**When the round runs.** Once per research, never twice, and not at all
(`after_reading.round_outcome`) when `ResearchOptions.after_reading_reads`
is 0 (`off`; the runner sets it from `RESEARCH_AFTER_READING_READS`, default
4), when every issue has a source (`not_needed`), or when less than
`AFTER_READING_RESERVE_S` (900 s: the round and the writing call) of the
run's `ResearchOptions.time_limit_s` would be left (`time`; the runner
passes `RESEARCH_TIME_LIMIT_S`; `None` or 0 for no limit).

**The queries.** One model call (`prompts.AFTER_READING_SYSTEM`, at most
`AFTER_READING_MAX_TOKENS`, 1,500, of output) gets the question, the forum
canton and, per issue without a source, its question, legal bases, the
provisions found for it and the queries already run for it; then up to 12
decisions read (not irrelevant, or found for these issues; those found for
these issues first, then by relevance), each with its holding, up to three
rules of practice, its quote, the provisions its amounts apply and the
decisions it cites. It writes at most `AFTER_READING_QUERIES` (2) keyword
queries per issue and query language, in the courts' words (the article and
act first, then terms of art), none for a pure question of fact; the
queries are cleaned as the planner's are, and any other issue or language
is left out (`after_reading.parse_after_reading`).

**The searches** are of kind `after_reading` and run as the planner's rule
queries do: every selected source, the Swiss courts and practice (the ECtHR
has its own searches), most terms required. Each issue's first query in
every language comes before any second one; a query whose significant words
overlap a query already run in its language by `NEAR_DUPLICATE` (0.8) or
more is not run; near duplicates are merged and at most
`AFTER_READING_MAX_SEARCHES` (12) run, each language its share
(`search_budget.budget_searches`; the others go to `search_trace.dropped`).
They run concurrently; a failed search fails open.

**The decisions read.** The hits are fused by rank (`case_law.merge_hits`:
two sources' copies merged, an ATF and its docket one candidate), regime
changes applied, and the decisions already read are left out: by record (a
read decision's twin included) and by any citation of it (its ATF or
docket, another source's copy by its number). `case_law.select_decisions`
then keeps `AFTER_READING_PER_ISSUE` (2) decisions per issue without a
source in all (two for one issue, four for two or more), at most
`after_reading_reads` (4): each issue's best decision first (a court
decision before practice), then the best of the others, with the forum's
courts and the practice cap as in the case-law stage and no minimum per
level. No model chooses them, and the
round adds no co-citation lookup and no semantic search. They are read with
the same excerpts and checks as every other decision, in one wave, beside
the decisions already read (on top of `max_decisions`), and the writing
brief receives them like the others.

**Trace.** The round's searches are in `search_trace.queries` (kind
`after_reading`, after the planned ones, their outcomes at the same place in
`search_outcomes`) and those the cap left out in `dropped`; the decisions it
found that no earlier search found count in `decisions_considered` and
`levels.found`, those it read in `levels.read`. `search_trace.after_reading`
records the round: its `outcome`, the `issues` without a source when the
reading was done, and how many decisions it gave to `read`;
`search_trace.llm_calls.after_reading` its model call, when it was made.
`scripts/replay_retrieval.py` replays the case-law stage only: it leaves
the searches after reading out, the reads having written them.

**The forum's daily rate.** Then `lr_research.forum_rates` checks the daily
rates read on a basis of `SAME_RATE_BASES` (the moral damages for a
detention, through `content_rules._same_rate`: never an excess detention,
art. 431 al. 2 CPP, alone or beside art. 429 al. 1 let. c). When the reads award one, the question states a duration and no
decision of the forum canton's courts read gives a base rate for a
comparable duration at least half the reference and below it (the low end
of the range, `forum_rates.forum_rate_missing`), it runs one keyword search
per language of the forum on its courts (`FORUM_RATE_QUERIES`, kind
`after_reading`, most terms required; in French « 429 CPP tort moral
détention injustifiée montant généralement admis Chambre », which ranks
AARP/605/2013 and ACPR/434/2014 first and second of the Geneva decisions)
and reads up to `FORUM_RATE_READS` (2) of the forum's decisions not read
yet: those the search ranks first, then those the case-law stage found for
the forum whose passages write a rate per day. No model call besides the
reads; it fails open and is skipped when less than
`AFTER_READING_RESERVE_S` of the time limit is left. Its search joins
`search_trace.queries` as the round's do; `search_trace.forum_rates`
records its `outcome` (`ran`, `off`, `time`, `no_forum`, `no_rate`,
`no_duration`, `covered`, `nothing_found` or `failed:<error type>`), its
`queries` and the citations it gave to `read`.

The round works on any basis (`forum_rates.line_basis`): the detention's
line (`DETENTION_BASIS`) when a read awards a sum of its family, with the
queries above, else the basis on which the reads award a daily rate (per
day, or a total over its days) most often. Its searches are then the
article and the act's abbreviation in each forum language followed by
`RATE_WORDS` (« 259d CO montant par jour indemnité journalière », « 259d OR
Betrag pro Tag Tagessatz »; unmeasured), and a comparable award needs a
duration of half to twice the client's in one sentence, about a detention
only for the detention's line (`comparable_award(..., detention=False)`).

**The forum's comparable awards.** The round also runs when the reads give
the forum's base rate, and reads the forum's own awards for a detention of
about the client's length: a lawyer pleading a daily rate shows the chamber
its awards, and the model's choice read them by chance (production G1 runs
93 to 95: 3, 2 and 1 of the 5 gold Geneva awards, while the forum search
ranks three of them among its first eight). Each language of the forum has a
second query (in French « 429 CPP réparation tort moral jours de détention
indemnité journalière »). The forum's decisions the two queries return, best
first, then the stage's forum decisions whose passages write a rate, are
checked on their full text (`port.fetch_text`, at most `COMPARABLE_CHECKS`
(20) fetched; a text read already is not fetched again; one that cannot be
fetched is skipped): a comparable award writes a sum per day and states, in
a sentence about a detention, a duration from half to twice the question's
(`forum_rates.comparable_award`, `COMPARABLE_SPAN` 2). The first
`COMPARABLE_AWARDS` (4) of them are read when they are not yet, at most
`FORUM_RATE_READS` (4). When the reads lack the base rate and no comparable
award is found, the round reads up to `BASE_RATE_READS` (2) of the forum's
decisions as before. `covered` now means the reads hold the base rate and
every comparable award the round finds first. Measured read-only on the
Geneva chambers (2026-12-16), the round reads AARP/605/2013, AARP/145/2016,
ACPR/434/2014 and AARP/328/2015 for G1 (182, 168, 123 and 95 days). Cost:
up to four reads more than before (two when the base rate was missing), no
model call besides them.

**Progress.** The first reads report 55 to 70 %, the chained reads 70 to
73 %, the authority reads 73 to 75 %, the round's searches 75 % and its
reads 76 to 79 %; percents never go back.

**Cost.** When it runs: one call (a prompt of about 3,000 to 6,000 tokens)
and up to four reads of about 15,500 tokens each, beside the up to 18 reads
before it: about 15 % more tokens than the same memo without it (reading
takes about 70 % of a memo's tokens, "Model" below), some USD 0.05 at the
December 2026 cost per memo, and one to three minutes (the searches in
three waves, the reads in one with the default four workers). Nothing when
every issue has a source. With four more decisions, a brief of 22 decisions
may drop to a lower detail level ("Model context" below): unmeasured.

Why: an issue whose searches found only decisions on another point, or
decisions that merely touch it, stays without a source, and the memo says
the corpus has nothing on it; the reads show the words the courts use and
the provisions they apply, which the planner did not know. The default (on,
4 reads) is not measured yet: three G1 runs with it against three with
`RESEARCH_AFTER_READING_READS=0` decide it (HANDOFF.md).

#### Statutes cited by the case law read

The statutes stage resolves the planner's legal bases before any decision
is read: a memo could miss an article the decisions read all rely on (G1:
the 5 % interest, art. 73 CO, and the right to compensation, art. 5 par. 5
CEDH, which the courts cite beside art. 429 CPP and a plan may not list).
Once every reading round is done (chaining, authority reads, the search
after reading, the forum's daily rate) and before writing,
`lr_research.cited_statutes.statutes_from_case_law` counts the articles the
decisions read cite (lr_fedlex's citation parser, through
`references.find_references`) and resolves, with `StatutePort.get`, those
the statutes stage did not retrieve that enough decisions cite. No model
call. What counts, against the obvious biases:

- **Decisions, not mentions**: an article counts once per decision (the
  reads of one judgment merged, `chaining.dedupe_reads`).
- **Decisions that are a source**: court decisions only (no practice), read
  successfully, judged `high` or `medium` and tied to an issue, not marked
  by the reader as applying the former law.
- **The governing law**: federal law and treaties, and the forum canton's
  law only (a Geneva act with a Geneva forum; an act a cantonal decision
  leaves unresolved, read as the forum's act `<act>/<canton>`, only in a
  decision of the forum's courts). A decision dated before a regime change
  the plan records for the act cited (or without a date) does not count for
  that act.
- **The reasoning, near what the reader kept**: only the court's reasoning
  is read (`lr_legal.split_decision`; without it the text less the facts
  and the operative part found, else the whole text): not the headers, the
  parties' pleadings or the costs. And at least one counting decision must
  cite the article within `KEPT_PASSAGE_CHARS` (1,600) of a passage the
  reader kept (its verified quote, a rule's quote): an article cited in
  every appeal (arbitrariness, the right to be heard) but never where the
  rule is stated stays out. The acts of the federal courts' own procedure
  (`EXCLUDED_ACTS`: LTF, LTAF, LOAP), cited by every judgment of these
  courts for admissibility, review and costs, never count.
- **Thresholds**: at least `MIN_DECISIONS` (2) distinct decisions and
  `MIN_SHARE` (15 %) of the counting decisions; at most `MAX_ADDED` (5)
  articles added, the most cited first. The paragraph more than half of
  the citing decisions name is kept (when the article has it).
- **The text in force**: an article the port does not hold (`not_found`),
  whose version expired (`not_in_force`) or that the port failed to return
  (`unavailable`) is skipped and recorded.

The articles added are ordinary statute entries numbered after the others
(`L29`…, `from_plan` false, the issues of the decisions citing them), with a
relevance naming the decisions; they are on top of `MAX_STATUTES`, and an
article the memo does not cite is dropped as any other. The step fails
open: when nothing qualifies nothing changes, and an error is logged and
recorded (`search_trace.statutes_from_case_law`).

### Reading a decision

The model reads each decision whole (`Full text`), whatever its length: the
only bound is the model's context window (`pipeline.reading_room`: the context
less the answer, the thinking and the rest of the prompt, some 310,000
characters for 128,000 tokens). Of 307 decisions read in real runs the median
has 20,000 characters, 18 more than 60,000 and the longest 172,000. Until
December 2026 the reader had 12,000 characters (24,000 for a leading
decision), and the memo printed what
the excerpts left out as if the decision were silent: of research 226 (a
dismissal in Geneva), CAPH/260/2005 (42,800 characters) settles the labour
court's jurisdiction and awards CHF 15'000 of moral damages, CAPH/161/2014
(29,700) an indemnity of two months of salary, all said « non précisé ». A
decision beyond the context is read by the excerpts below, and a warning says
so (`warn.read_in_part`). `lr_legal.split_decision` first locates the decision's facts,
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
| decision fits the context          | `Full text`                                                                                                                                                                                                                   |
| operative part or reasoning found  | `Operative part` (up to 40% of the budget: a longer one is read from its first half of that, to a line end, and the lines where the query terms are densest, else its end), the search passages not already in it, `Reasoning` windows where the query terms are densest (numbered windows of the text before the operative part when the reasoning has no heading), `End of the decision` (its last 1,500 characters, when no operative part was found: the ruling may stand inline at the end of the reasoning), `Facts (beginning)` (its first 6,000 characters) |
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

### Model

On the OpenAI route the engine calls `RESEARCH_LLM_MODEL` (default
`gpt-6.1-terra`, independent of `CHAT_MODEL`) at
`RESEARCH_LLM_REASONING_EFFORT` (empty by default: the model's own effort).
Each request gets the options that model accepts from
`literev.libs.openai_chat.chat_request_options`: the output cap as
`max_completion_tokens`, `temperature` only for the models named by
`OPENAI_TEMPERATURE_MODEL_PREFIXES` (gpt-4.1-mini and older), and
`reasoning_effort` only for the others, which are treated as reasoning
models. A reasoning model's reasoning tokens count against
`max_completion_tokens`, so it gets a reasoning headroom on top of the
visible output a stage asks for (16,384 tokens at its default effort, see
[configuration.md](services/configuration.md#openai-chat-models)); the
stages' own output budgets and `RESEARCH_LLM_MAX_OUTPUT_TOKENS` cap the
visible part only. The memo's `WRITE_MAX_TOKENS` (14,000) is below that cap
(16,384 by default), so the port sends it whole; its repair retry asks for
half as much again, which the cap brings back to 16,384. A reply that stops
at the limit raises `ReplyTruncated` (a `ValueError`): the stage retries once
and `search_trace.llm_calls` records it.

The default comes from the whole gold set (8 cases), run on the production
corpus in December 2026 after the model started choosing the decisions it
reads (`choosing.py`), one run per model and case, scored by
`scripts/eval_research.py` (scorer v1, which `--legacy` reproduces;
[rag-evaluation.md](rag-evaluation.md), "Scorer v2"):

| Model                       | Statutes | Decisions read | Mentioned | Pinpoints | Key points | Cost per memo |
| --------------------------- | -------- | -------------- | --------- | --------- | ---------- | ------------- |
| `gpt-6.1-terra`, model pick | 89 %     | 63 %           | 75 %      | 83 %      | 86 %       | USD 0.31      |
| `gpt-6.1-terra`, quotas     | 94 %     | 38 %           | 56 %      | 75 %      | 89 %       | USD 0.31      |
| `gpt-6.2-astra`, quotas     | 87 %     | 51 %           | 69 %      | 71 %      | 94 %       | USD 2.16      |

Every citation and quote was verified in all three runs. With the model
choosing what it reads, `gpt-6.1-terra` finds more of the gold decisions than
`gpt-6.2-astra` did, at a seventh of the cost; a memo takes 8 to 11 minutes.

An earlier benchmark of December 2026 compared five models: gold cases G1 (fr), G2
(de) and G4 (it) of `scripts/research_gold_set.json`, one run per model and
case, on a local corpus of every ATF, the federal and cantonal decisions
citing art. 429-431 CPP since 2011 and the ECtHR decisions against
Switzerland, scored by `scripts/eval_research.py` (averages over the three
cases; cost at OpenAI's list prices, time per memo):

| Model           | Statutes | Decisions | Mentioned | Key points | Cost per memo | Time    |
| --------------- | -------- | --------- | --------- | ---------- | ------------- | ------- |
| `gpt-4.1-mini`  | 61 %     | 6 %       | 31 %      | 72 %       | USD 0.07      | 2 min   |
| `gpt-6-luna`    | 83 %     | 42 %      | 79 %      | 82 %       | USD 0.04      | 3.7 min |
| `gpt-6.1-terra` | 76 %     | 45 %      | 76 %      | 86 %       | USD 0.31      | 6.4 min |
| `gpt-6.2-sol`   | 69 %     | 31 %      | 57 %      | 76 %       | USD 0.64      | 6.4 min |
| `gpt-6.2-astra` | 74 %     | 20 %      | 82 %      | 86 %       | USD 2.16      | 7.0 min |

Every newer model beats `gpt-4.1-mini` clearly; between them the scores are
within the noise of one run per case. Read side by side, the G1 memos settle
it: `gpt-4.1-mini` sends the art. 429 CPP claim to the civil court within a
year (the criminal authority decides it), while `gpt-6.2-astra` branches on
the outcome, separates art. 429 from art. 431 al. 2 CPP (ATF 149 IV 289) and
labels the 135 days × CHF 200 estimate as a check, not a forecast. All
models missed the same leading decisions although they are indexed (ATF 147
IV 73, ATF 142 IV 237, ATF 144 IV 202): a search gap, not a model one. No
call timed out or was cut at its cap with the reasoning headroom. Reading
takes about 70 % of a memo's tokens, so a cheaper reading model is the next
lever if the cost matters.

### Model context

The writing brief (`ResearchOptions.context_tokens`) is sized from the model
that writes the memo: `RESEARCH_HACTAR_MAX_CONTEXT` (default 131,072) when
`USE_HACTAR_LLM` is on, else `RESEARCH_LLM_MAX_CONTEXT` (default 128,000).
The writing stage keeps a third of the context (at most `WRITE_MAX_TOKENS`,
14,000 tokens; at 10,000 the gold set's memos filled 94 to 99 % of it) for the
answer and fits the brief in the rest, dropping detail
level by level (`prompts.DETAIL_LEVELS`) only when it does not fit; with
128,000 tokens a brief of 28 statutes, the articles the engine requests
on top of them (16 for G1) and 18 decisions (12 read, 4 chained and 2
authority reads) keeps every detail (level 0); the up to 4 decisions of the
search after reading come on top, whose effect on the level is unmeasured. A reading call
holds the whole decision, up to about 12,000 characters of instructions,
question, issues and database summary, 4,000 tokens of answer (room for the
24 amounts it keeps at about 100 tokens each beside the holding, quote, points
and facts) and 16,384 of thinking: `pipeline.reading_room` gives the decision
what these leave of the context, at three characters a token.

Each request's timeout is sized to its prompt and its output: 30 s plus the
requested output tokens (with a reasoning model's headroom) at 40 tokens a
second, capped by `RESEARCH_LLM_TIMEOUT_S`, plus the prompt's tokens at 500 a
second, all within the call's `RESEARCH_LLM_DEADLINE_S`. A writing brief that fills Hactar's
131,072-token context gets about four minutes to be read on top of the time to
write. Hactar's latency and memory use at that context size are unmeasured:
the 500 tokens a second is an assumption, and a smaller
`RESEARCH_HACTAR_MAX_CONTEXT` keeps the brief (and the GPU memory Ollama
reserves for `num_ctx`) smaller until they are measured. The 240 s and 420 s
defaults were set for `gpt-4.1-mini`, which does not reason; the time a
reasoning model takes is unmeasured here too.

### Partial results (`on_snapshot`)

`run_research(..., on_snapshot=callback)` also publishes what the run has
established so far, so the lawyer can start reading long before the memo is
written. The callback receives the whole preview each time (a JSON-ready dict;
later snapshots only add to earlier ones), from the calling thread, and its
exceptions propagate unchanged like those of `on_progress`. Snapshots are
published after planning (the plan), after the statutes stage (the provisions
found), after the case-law search (the decisions selected for reading), when
citation chaining, the authority reads or the search after reading add
decisions, and as each decision's reading completes. No LLM call is added and the memo's text is never streamed:
the writer's output is only shown once the verifier has checked it.

What the preview shows of a decision has gone through the memo's checks:
its `quote`, `points[].quote`, `pinpoint`, `amounts` and `cited` are the ones
the reading stage verified against the decision's text, and what the reader
wrote about it (`holding`, `relevance`, `points[].rule`) goes through the
verifier's own checks before it is published
(`verifying.check_reader_fields`): citation markers and links removed;
sentences citing a decision or an article that is neither in the decision's
own text nor among the provisions found removed; sentences with a quotation
not found in the decision removed; issue ids replaced by the issue's
question. These checks see only that decision and the provisions, so the
preview can remove more than the memo, never less.
A judgment read under two citations (its ATF reference and its docket) is
shown once, as in the memo, and a decision the reader judged irrelevant
disappears. Of the planner's analysis, which no source checks, only the
research plan is shown: the `issues` (id and question) and the
`missing_facts`. The preview is provisional: statutes found by keyword search
may be dropped from the memo if it never cites them, and decision ids (`S1`…)
are only assigned when the memo is written.

```json
{
  "language": "fr",
  "missing_facts": ["Fact the lawyer must establish"],
  "issues": [{ "id": "I1", "question": "Droit à une indemnité" }],
  "statutes": [
    {
      "id": "L1",
      "label": "Art. 429 al. 1 let. c CPP",
      "act": "CPP",
      "article": "429",
      "heading": "Prétentions",
      "url": "https://www.fedlex.admin.ch/...#art_429",
      "from_plan": true
    }
  ],
  "decisions_found": 87,
  "decisions": [
    {
      "source": "bundesgericht",
      "record_key": "...",
      "court": "Tribunal fédéral",
      "level": "federal",
      "canton": "CH",
      "citation": "6B_1234/2020",
      "decision_date": "2021-03-01",
      "language": "fr",
      "url": "https://...",
      "leading": false,
      "status": "pending | read | failed"
    }
  ],
  "found": [
    {
      "citation": "6B_1234/2020",
      "source": "bundesgericht",
      "record_key": "...",
      "court": "Tribunal fédéral",
      "level": "federal",
      "canton": "CH",
      "decision_date": "2021-03-01",
      "language": "fr",
      "title": "...",
      "rank": 1,
      "issues": ["I1"],
      "read": true
    }
  ]
}
```

`statutes` appears once the statutes stage has finished, `decisions` and
`decisions_found` (decisions the searches found) once the case-law search has,
and `found` right after: every decision found, best first, as the memo's
`search_trace.found` lists them (`memo.found_records`, the `read` flag as the
decisions selected for reading stand then), so the lawyer can go through them
in « Décisions » while the decisions are read.
`from_plan` is false for a provision found by keyword search (provisional). A
decision with `status` `read` also carries the memo's case-law fields (below,
without `id`): `holding`, `relevance`, `facts`, `relevance_level`, `stance`,
`issues`, `former_law`, `former_law_note`, `pinpoint`, `quote`,
`quote_verified`, `points`, `cited`, `outcome`, `amounts` (with their
`kind`); `failed` means the reading failed (the memo will list the decision
from its database summary).

### Waiting for the memo

Measured on production (G1, 20 December 2026, one research at a time,
`RESEARCH_MAX_WORKERS` 4): planning and statutes 80 s, case-law search 35 s,
reading 250 s (12 decisions, then the chained ones, the search after reading
and the forum's daily rates, one round after the other), writing 140 s (one
model call), verifying 10 s: about 8.5 minutes; two research at once take 11
to 12 minutes each (the model calls slow down). With 8 reads in parallel
(the default since): reading 180 s, about 7 minutes in all, and two research at
once 7.5 to 8 minutes each, with the same G1 scores (9 to 10 of the 16 gold
decisions). The dossier page says what is left from these figures
(`lib/research-eta.ts`: the seconds of the stages still to come and the share
of the current one left, not scaled by the pace so far, which overstated what
was left: research 214 spent 173 s before reading, 58 s more than usual, yet
read and wrote in the usual 322 s), offers a browser notification at the end (`lib/notify.ts`: asked
for on the progress card, shown only while the page is in the background) and
opens « Décisions » on `preview.found` as soon as there is one.

## REST API

All endpoints require authentication; a research belongs to its creator and only
its creator can read or delete it.

| Method | Path                                                 | Body / query                                                                | Response                                         |
| ------ | ---------------------------------------------------- | --------------------------------------------------------------------------- | ------------------------------------------------ |
| POST   | `/api/project/research/`                             | `{"question": str, "sources"?: [str], "languages"?: [str], "parent"?: int, "facts"?: [fact]}` | `201` research object (status `pending`)         |
| POST   | `/api/project/research/intake/`                      | `{"question": str}`                                                         | `200` `{"questions": [{"question": str, "why": str}]}` |
| GET    | `/api/project/research/`                             | `?before=<id>&page_size=20&q=text`                                          | page of research summaries, newest first         |
| GET    | `/api/project/research/<id>/`                        | —                                                                           | research object                                  |
| DELETE | `/api/project/research/<id>/`                        | —                                                                           | `204`                                            |
| POST   | `/api/project/research/<id>/rerun/`                  | —                                                                           | `201` new research object (status `pending`)     |
| GET    | `/api/project/research/<id>/analysis/`               | —                                                                           | `{"analysis": analysis object or null}`          |
| POST   | `/api/project/research/<id>/analysis/`               | optional `{"keywords": {query, selected_indices, range_begin_date, range_end_date, natural_language_query?}, "replace": bool}` | `201` (started) or `200` (the one there is) `{"analysis": analysis object}`; `400` invalid keywords; `403` when a viewer of a shared dossier asks `replace` over an analysis there is (replacing deletes it: the owner's alone); `409` when not completed, under 2 decisions, or no decision or more than `PROJECT_MAX_DOCUMENTS` match the query. The analysis object: `project_id`, `mode` (`found` or `keywords`), `query`, `is_finish`, `is_running`, `step`, `total_documents`, `collected_documents` |
| GET    | `/api/project/research/<id>/feedback/`               | —                                                                           | feedback object (empty when none was given)      |
| PUT    | `/api/project/research/<id>/feedback/`               | feedback object                                                             | `200` feedback object                            |
| GET    | `/api/project/research/<id>/report.docx/`            | `?mode=note` (default) or `?mode=full`                                      | Word memo: the note or the full dossier          |
| GET    | `/api/project/research/<id>/report.pdf/`             | `?mode=note` (default) or `?mode=full`                                      | the same memo as PDF                             |
| GET    | `/api/project/decisions/<source>/<path:record_key>/` | —                                                                           | decision object                                  |
| GET    | `/api/project/decisions/lookup/`                              | `?q=<reference>`                                                           | `{"results": [{source, record_key, citation, court, decision_date, title}]}` |
| GET    | `/api/project/decisions/<source>/<path:record_key>/cited-by/` | `?page=1` (1–50)                                                            | cited-by object                          |
| GET    | `/api/project/decisions/<source>/<path:record_key>/history/`  | —                                                                           | history object                           |
| GET    | `/api/project/statutes/<act>/<article>/`             | `?lang=fr`                                                                  | `StatuteArticle` as JSON, with `commentaries`    |
| GET    | `/api/project/statutes/<act>/<article>/cited-by/`    | `?lang=fr&page=1` (1–50), or `?lang=fr&count=1`                             | statute cited-by object                          |
| GET    | `/api/project/statutes/coverage/`                    | —                                                                           | `{"statutes": …, "geneva_statutes": …}` (statute coverage objects, or `null`), `"commentaries"` (commentary coverage object, or `null`) |

`<act>` of the statute endpoints is an abbreviation (any language), an SR
number, or a Geneva designation: the rsGE number (`E%205%2010`) or the
abbreviation with the canton (`LPA/GE`, `LPA-GE`); another canton's act
(`LPA/VD`) answers `404`. A Geneva article answers with `canton` `GE` (its
`lang` is always `fr`) and no `commentaries` (Onlinekommentar.ch comments
federal acts).

`analysis` starts the corpus analysis of a completed research
([ADR 0008](adr/0008-corpus-analysis-of-a-research.md)): a project linked to
the research collects the decisions found (`search_trace.found`, else
`candidates.ranked`, then the decisions read, each once, best first) by
`record_key` and runs the project pipeline (preprocessing, cluster map); its
questions are the project's RAG runs. One analysis per research: asking
again returns it, unless its pipeline failed (neither running nor finished,
`step` `failed`), when it starts again as it was (its own decisions or
keyword query). A keyword query matching more than `PROJECT_MAX_DOCUMENTS`
decisions (10,000) answers `409`. The analysis object, also the research
object's `analysis` (`null` until one is started): `{"project_id": int,
"is_finish": bool, "is_running": bool, "step": str, "total_documents": int,
"collected_documents": int}`. Starting one is logged (`analyse`). Deleting
the research deletes its analysis. The analysis starts on its own when the
memo is stored; reading a completed research without one, or whose
analysis failed (`GET <id>/`, a research of before or one whose start or
pipeline failed), starts it, at most once an hour per research
(`analysis.ensure_themes`).

`parent` makes the new research a follow-up: the engine receives the parent's
question and memo summary as context.

`rerun` starts a new research with the same question, sources, languages,
parent and facts as a completed or failed one (to update a memo with the
latest case law, or to retry a failure); the original stays as it is. The
decisions its memo judged highly relevant (`relevance_level` `high`), but
those set aside or marked not relevant, are read again beside the new choice,
at most 8 it lacks (`service.known_decisions`, `ResearchOptions.known_reads`,
`lr_research.lawyer.keep_known`): the model writes other queries at each run,
and an update must not lose what the memo relied on.

Its body may carry the lawyer's selection (« Mettre à jour avec ma
sélection », step « Décisions »): `read`, the decisions to read first, and
`exclude`, those set aside, each a list of at most 50
`{ "source", "record_key", "citation" }` (`source` a case-law index of the
registry, else `400`). Without a body the new research keeps the original's
selection. The selection is stored in the research's `options` and reaches
the engine as `ResearchOptions.lawyer_reads` and `lawyer_excluded`
(`lr_research.lawyer`): every case-law and dense search of the run is
wrapped so an excluded decision never comes back (nor through co-citation or
citation chaining), and after the chooser the decisions to read put the
lawyer's first (at most `MAX_LAWYER_READS`, 20; one not found again is
looked up by its citation), the engine's choice filling the rest up to
`max_decisions`. `search_trace.lawyer` records it: `read` (the citations
read), `not_found` and `excluded` (a count).

### Key questions before the research (`intake`)

One sentence is enough to start a research. A lawyer who wants a sharper memo
first asks for the key facts (« Préciser les faits »): `intake` sends the
question to the research model once (`lr_research.key_questions`) and returns
three to five questions, in the question's language, whose answers change the
analysis (the outcome of a procedure, dates, amounts, status, steps already
taken), each with `why` it matters. When the question asks for an amount
(`lr_research.intake.asks_for_amount`: « indemnités », « combien »,
« Genugtuung », « wie viel », « risarcimento », « how much »…), the model is
told to ask for every fact the calculation needs that the question does not
give: the base amount it is computed on (the salary, the rent, the income,
the value) and the durations, dates and rates it multiplies (research 220 had
no salary, and no figure could be given). Nothing is stored. The call is synchronous
with tight limits (`INTAKE_LIMITS` in `libs/research/intake.py`: 60 s per
output, 90 s in all, one retry) and each user may ask `INTAKE_PER_HOUR` (30)
times an hour.

The lawyer answers the questions they can and leaves the others blank; the
create request then carries `facts`, the answered ones only:

```json
{
  "question": "Indemnisation après 4,5 mois de détention provisoire à Genève ?",
  "facts": [
    {
      "question": "La procédure pénale a-t-elle abouti à un classement ?",
      "answer": "Oui, classement en mars 2026"
    }
  ]
}
```

A fact is an object with a text `answer` and the text `question` it answers;
each is cleaned of control characters, its whitespace collapsed and cut (300
characters for the question, 1,000 for the answer), a fact without an answer
is dropped and at most eight are kept. The research stores them
(`LegalResearch.facts`) and the engine reads them after the question, under a
heading in the question's language (`lr_research.question_with_facts`: « Faits
précisés par l'avocat : » then one `- question — answer` line each), so the
planner, the established facts and the number checks treat them as stated
facts. The Word and PDF exports list them under the question (« Faits
précisés »), and the research page under the question in its disclosure.

The list comes in pages, newest first (by id, which grows with creation):
`page_size` (default 20, at most 100) summaries with an id below `before`
(none for the first page). `next` is the `before` of the next page, `null` on
the last, so research created or deleted meanwhile never repeats or skips a
row. `count` counts the research the filter keeps. `q` keeps the research
whose title or question contains the text, ignoring case, diacritics (any
letter that decomposes to the same base letter: `dvorak` finds « Dvořák ») and
the apostrophe used (`'`, `’`); control characters in it are ignored. `active`
counts the user's pending and running research whatever the filter, so a
client polls only while it is not zero (the first page is enough: a research
that runs is among the newest):

```json
{
  "count": 42,
  "next": 1187,
  "active": 1,
  "results": [
    /* research summaries */
  ]
}
```

Validation and status codes:

- `400` for invalid input: the question must be 10–2,000 characters; `sources`
  must be registered source keys; `languages` must be among `fr`, `de`, `it`;
  `parent` must be one of the user's own completed research; `facts` must be a
  list of at most eight objects whose `question` and `answer` are text. For
  `intake`, the question must be 10–2,000 characters. For the list,
  `before` and `page_size` must be positive integers (`page_size` at most 100)
  and `q` must not contain a NUL character. The cited-by `page` (of a
  decision or of an article) must be an integer from 1 to 50, the statute
  `lang` one of `fr`, `de`, `it`.
- `400` for invalid feedback: `rating` must be `1`, `-1` or `null`, `comment`
  at most 2,000 characters, `not_relevant` ids of the memo's `case_law`.
- `404` for another user's research (unless shared with the user; deleting
  one answers `404` to anyone but its owner), an unknown source or a missing decision or
  article.
- `400` for a `mode` other than `note` or `full`.
- `409` for `report.docx`, `report.pdf` and `feedback` before the research is
  completed, and for `rerun` while it is still pending or running.
- `429` when the user already has `RESEARCH_MAX_RUNNING_PER_USER` research
  pending or running (at most `RESEARCH_MAX_RUNNING_GLOBAL` minus one when
  the global cap is 2 or more, so one user never holds every slot), or the app
  `RESEARCH_MAX_RUNNING_GLOBAL` (also for `rerun`); for `intake`, after
  `INTAKE_PER_HOUR` requests in the hour.
- `502` from `intake` when the model gives no usable questions (unreachable,
  too slow, fewer than three): the lawyer can still start the research from
  the question alone.
- `503` from the decisions, cited-by and history endpoints when
  Elasticsearch is unreachable, from the statute endpoints when the
  statute index or the case-law search is, and from `report.pdf` when the
  PDF converter is missing, fails or takes longer than 60 seconds; from
  `report.pdf` with `Retry-After: 10` and « The PDF export is busy; try
  again in a moment, or use the Word export. » when a conversion already
  runs (`report_pdf.MAX_CONVERSIONS`, one per app container): the request
  is refused at once instead of holding a second gunicorn worker.

While a research is pending, `stage` is `planning`; `title` is derived from the
question until the memo provides one.

Research summary (list items):

```json
{
  "id": 12,
  "question": "...",
  "title": "Indemnisation pour 4,5 mois de détention provisoire",
  "status": "completed",
  "stage": "done",
  "progress": 100,
  "created_at": "2026-11-30T10:00:00Z",
  "parent": null,
  "shared_by": null
}
```

`stage` and `progress` are the research object's: the list shows a pending or
running research's progress without opening it, and is polled while `active`
is not zero.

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
  "options": { "sources": [], "languages": [], "read": [], "exclude": [] },
  "facts": [],
  "created_at": "...",
  "updated_at": "...",
  "preview": null,
  "result": null,
  "shared_by": null
}
```

`shared_by` is the owner's username when the research is another user's,
shared with the signed-in user (`DossierShare`, ADR 0011), and `null` on the
user's own. The list holds both; the user sees, exports, re-runs, analyses,
gives feedback on and follows up a shared research like their own (a re-run or
follow-up is theirs), and only the owner deletes it.

`preview` is the engine's latest snapshot while the research is `running`
(see "Partial results"), and `null` otherwise: before the first snapshot,
once the memo is stored (`result` replaces it) and after a failure. The
elapsed time is measured from `created_at`.

Feedback object (one per research and user; only the owner of a completed
research can read or give it):

```json
{
  "rating": 1,
  "comment": "Il manque l'ATF 146 IV 231.",
  "not_relevant": ["S3"],
  "updated_at": "2026-12-04T10:00:00Z"
}
```

`rating` is `1` (useful), `-1` (not useful) or `null`; `not_relevant` lists
the memo's decisions the lawyer flagged as not relevant to the question. `PUT`
replaces the whole object; `GET` before any feedback answers
`{"rating": null, "comment": "", "not_relevant": [], "updated_at": null}`.
`manage.py export_research_feedback` writes the feedback as JSON lines for
reviewers growing `scripts/research_gold_set.json`.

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
    "facts": [640, 3790],
    "reasoning": [3790, 13267],
    "operative": [13267, 13749]
  },
  "links": [
    {
      "start": 812,
      "end": 826,
      "kind": "decision",
      "source": "atf",
      "record_key": "CH_BGE_006_BGE-143-IV-339_2017"
    },
    {
      "start": 1040,
      "end": 1065,
      "kind": "statute",
      "act": "CPP",
      "sr": "312.0",
      "article": "429"
    },
    {
      "start": 1210,
      "end": 1229,
      "kind": "statute",
      "act": "LPA",
      "sr": "E 5 10",
      "article": "62",
      "canton": "GE"
    }
  ],
  "outcome": {
    "value": "admitted",
    "basis": "operative",
    "passage": "1. Le recours est admis."
  }
}
```

`outcome` is what the decision did with the appeal or claim before it:
`admitted`, `partly_admitted`, `dismissed`, `inadmissible` or `moot` (the
viewer labels them in the decision's language: « admis / partiellement admis /
rejeté / irrecevable / sans objet », « gutgeheissen / teilweise gutgeheissen /
abgewiesen / nicht eingetreten / gegenstandslos », « accolto / parzialmente
accolto / respinto / inammissibile / privo d'oggetto »). It is read at request
time from the operative part `lr_legal.split_decision` finds
(`lr_legal.decision_outcome`, `basis` `"operative"`, `passage` the clauses it
was read from). Only when there is no operative part, or none of its clauses
rules on an appeal, is the court's own `result` label read, when it publishes
one (the Geneva chambers: `basis` `"court"`, empty `passage`). It is `null`
when neither says it, and never guessed: the reader fails closed, no badge
being better than a wrong one. Published ATF/BGE extracts (no operative part),
first-instance convictions and acquittals, ECtHR judgments on the merits give
none; so do operative parts whose rulings give no single outcome, and the
label is not read then (Geneva ATA/337/2023 is labelled `REJETE` after one of
its two appeals): several appeals ruled differently (« Le recours de A est
admis. Le recours de B est rejeté. », « Die Berufung wird abgewiesen. Die
Anschlussberufung wird gutgeheissen. »), a clause naming the appeal that the
rules cannot read, « admis » beside a judgment « confirmé pour le surplus »
(admitted in full or in part is not said), « Annule le chiffre 5 » alone, a
dismissal beside a judgment amended, and an operative part longer than the
window read (20,000 characters) whose closing (instructions on appeal,
communication) is not reached. Accents and mojibake (« rejetÃ© ») are undone
first. « Admis en la forme », « accolto in ordine », « Auf die Berufung wird
eingetreten » rule on admissibility only: « 1. Le recours est admis en la
forme. 2. Au fond, il est rejeté. » is `dismissed`. Once the appeal is named,
a clause ruling without naming anything else counts (« Il est rejeté pour le
surplus », « Per il resto è respinto », « rejette celui de B »). The restated
dispositif of the lower court (« comme suit », « en ce sens que », « wie
folgt », « come segue », « statuant à nouveau », « Di conseguenza ») is not
read, except a later « Confirme le jugement pour le surplus » (« Annule le
chiffre 5 … Confirme le jugement pour le surplus » is `partly_admitted`). Of
the ordinary appeal and the subsidiary constitutional appeal of the same party,
one inadmissible, the other decides (of two parties, they are two appeals ruled
differently). « Rejeté dans la mesure où il est recevable » is `dismissed`;
admitted and dismissed for the rest, « admis en partie », « zum Teil
gutgeheissen », « accolto limitatamente » and « admis dans une faible mesure »
are `partly_admitted`; « in quanto » is partial only before what the ruling
covers (« in quanto ammissibile »), not as a cause (« irricevibile in quanto
tardivo »), and an appeal moot « en tant qu'il émane de B » gives none. A
clause on the claim (« Klage », « petizione ») does not give the outcome of an
appeal decision (it restates or replaces the first instance's ruling) nor of a
criminal judgment (the civil claim joined to the case). Past the closing, only a
second set of rulings opened by a decree (the Zurich « Beschluss » followed by
its « Urteil »: « mit nachfolgendem Urteil … Es wird erkannt: », « und erkennt
sodann: ») is read, like the first; a ruling there without one, or a judgment
announced and not read, gives none, while instructions and notes (deadlines,
the Federal Court, a dissent) are not rulings. On 188 Geneva decisions labelled
by the court, the reading agrees with the label 180 times, gives none 7 times
and differs once (ATA/1133/2022, labelled `REJETE`, whose operative part
declares the appeal inadmissible).

`credit` is the attribution the viewer must display with the text
(`© ECHR-CEDH` for ECHR documents, or the translator's credit of an unofficial
translation), empty when the source requires none; `ocr` is true when the text
comes from OCR of a scanned document; `unofficial_translation` is true for ECHR
texts translated outside the Court.

**Offsets.** Every offset in the decision, cited-by and history objects
(`links`, `sections`, passage `highlights`) is a Unicode code point index into
the string it belongs to: Python's string unit. The frontend converts them to
UTF-16 once, where it draws them (`codePointToUtf16` in
`src/frontend/src/lib/decision-text.ts`); the two differ only after a character
outside the Basic Multilingual Plane. A decision with an empty `text` has no
`links` and `sections` is `null`.

`sections`, when the decision's structure is known, gives the `[start, end)`
range of its parts in `text`: `{"facts": [s, e], "reasoning": [s, e],
"operative": [s, e]}`, each part optional; `null` when none is known. The viewer
turns them into jump links. The parts are those `lr_legal.split_decision`
finds from their headings (none in a published extract or an OCR text without
them); each starts at its heading, and the text before the first part (court,
parties) and after the operative part (signatures, appeal instructions,
appendices) belongs to none.

`links` are the references in `text` the viewer makes clickable, sorted and
never overlapping, with `start` and `end` offsets as above. A `decision` link is
a citation of an ATF (`ATF 143 IV 339`, `BGE`, `DTF`, with or without the
collection prefix) or of a Federal Court docket (`6B_1234/2020`) that resolves,
in one search over `atf`, `atf_avant_1954` and `bundesgericht`, to an indexed
decision other than this one; a citation that does not resolve stays plain
text. A `statute` link is a federal article of the Fedlex catalogue
(`art. 429 al. 1 let. c CPP`); `sr` is what the statute endpoint is asked for.
In a decision of a source that is not federal (a cantonal court or authority, a
sports tribunal, the ECtHR), an act generated from Fedlex links only when the text also gives
its SR number or title (`art. 12 LPers` in a Vaud decision is the canton's
staff act); the curated acts (CPP, CO, Cst., …) link in every decision. A
Geneva article (`canton` `GE`, `sr` its rsGE number) links in a Geneva
decision (`art. 62 LPA`, `art. 9 LaCP`) and wherever the text names the canton
(`art. 62 LPA/GE`, `art. 4 LREC-GE`), when the act is in the Geneva catalogue
([Geneva statute index](#geneva-statute-index-rsge_articles)). At most 300
citations are resolved per decision.

Cited-by object (`GET .../cited-by/?page=`), the decisions citing this one, the
most recent first, 20 per page:

```json
{
  "source": "atf",
  "record_key": "CH_BGE_006_BGE-143-IV-339_2017",
  "citation": "ATF 143 IV 339",
  "phrases": ["143 IV 339", "6B_478/2016"],
  "page": 1,
  "page_size": 20,
  "total": 254,
  "has_more": true,
  "results": [
    {
      "source": "vd_tc",
      "record_key": "...",
      "court": "...",
      "level": "cantonal",
      "canton": "VD",
      "citation": "CAPE 30 juillet 2019/315",
      "decision_date": "2019-07-30",
      "language": "fr",
      "title": "...",
      "url": "...",
      "treatment": "cited",
      "passages": [
        {
          "text": "Selon la jurisprudence, ... (ATF 143 IV 339 consid. 3.2).",
          "highlights": [[62, 72]],
          "treatment": "cited"
        }
      ],
      "appeal": null,
      "outcome": {
        "value": "dismissed",
        "basis": "operative",
        "passage": "L'appel est rejeté."
      }
    }
  ],
  "signals": [],
  "published_as": null
}
```

- `phrases` are the forms searched for, as phrases, in the text of every
  case-law index: an ATF's number without its collection prefix (it matches
  `ATF`, `BGE`, `DTF` and lists of references) and every docket of the
  judgment(s) it publishes (its `dockets` field, else the header line naming
  them, read by the importer's `lr_research.citations.published_from`); a
  Federal Court judgment's docket; a distinctive cantonal case number; an ECHR
  application number (`29553/08`). A number too generic to search (`2020/12`)
  gives no phrase and no result. Sources are searched through their aliases, so
  versioned indexes (`<source>-<digits>`) are found and named by their source.
- The decision's own versions are never listed: itself, the other language
  versions of an ATF, and for a Federal Court judgment the ATF that publishes it
  (same docket and date), which is returned as `published_as`
  (`{source, record_key, citation, decision_date}`).
- `passages` are up to three highlighted fragments around the citation;
  `highlights` are `[start, end)` code-point offsets in `text`. `treatment` is
  classified by `lr_legal.classify_treatment` from the citation's sentence:
  `overruled`, `criticized` or `distinguished` when a rule ties a cue to that
  citation, else `cited`. A label is sent only while a corpus probe finds at
  least 90% of its instances right (docs/adverse-authority.md); there is no
  `followed`. A decision's `treatment` is the most severe of its passages.
- `signals` (at most 10) are citing decisions, on any page, whose text
  classifies a citation of this decision `overruled` or `criticized`. A search
  in the same `msearch` finds up to 30 candidates (an `intervals` query: a cue
  of those labels within 60 positions of a phrase, in either order); each
  candidate's full text is then classified around every citation, and only
  confirmed ones are kept, with the citation's sentence and the next one as the
  passage. `distinguished` is not searched for: it shows on the page where the
  decision is listed. A listed decision that is also a signal takes the
  signal's treatment and passage. Signals are hints for the lawyer to read, not
  verdicts.
- `appeal` is set when the citing decision rules on an appeal against this
  one: `{"outcome": "set_aside" | "partly_set_aside" | "dismissed",
  "passage": "..."}` (see the history object).
- `outcome` is the citing decision's own outcome, as in the decision object
  (read from the text the search already returns, so no extra request), and
  in `signals` too.
- `total` counts every citing decision; pages stop after the first 1,000
  (`has_more` is false on page 50). The page, the signals, the appeal rulings
  and the published version come from one `msearch`.

History object (`GET .../history/`), cheap enough for every opening of the
viewer (one count and one search, in one `msearch`):

```json
{
  "source": "vd_tc",
  "record_key": "...",
  "citation": "CAPE 12 mars 2020/101",
  "subsequent_history": [
    {
      "source": "bundesgericht",
      "record_key": "...",
      "court": "Tribunal fédéral",
      "level": "federal",
      "canton": "CH",
      "citation": "6B_500/2020",
      "decision_date": "2020-11-05",
      "language": "fr",
      "title": "...",
      "url": "...",
      "outcome": "partly_set_aside",
      "passage": "Le recours est partiellement admis. Le jugement attaqué est annulé ..."
    }
  ],
  "cited_by_total": 1
}
```

- `subsequent_history` lists, oldest first (at most 5), the later decisions
  that rule on an appeal against this one: their header names it after
  « recours contre » / « Beschwerde gegen » / « ricorso contro » by one of its
  `phrases` **and** its date, and their operative part says what the appeal did
  (`lr_legal.appeal_ruling`). `passage` is the operative clauses that decide
  it. A ruling whose operative part has no recognised formula is left out, not
  guessed. Empty for ECHR judgments and leading decisions (no appeal lies).
- `cited_by_total` is the cited-by object's `total`, from a count query.

The statute article (`GET /api/project/statutes/<act>/<article>/`) carries
`commentaries`: the commentaries of Onlinekommentar.ch on the article, one
entry per commentary, in `lang` when the platform translated it (else the
original), empty when there is none or the commentary index is unavailable:

```json
{
  "source": "onlinekommentar",
  "title": "Art. 14 LIFD",
  "kind": "article",
  "subdivision": "",
  "language": "fr",
  "original_language": "de",
  "translated": true,
  "authors": ["Jeremias Bentele", "Peter Hongler"],
  "editors": ["Peter Hongler", "Fabian Sutter"],
  "citation": "OK-Bentele/Hongler, Art. 14 LIFD",
  "citation_long": "Jeremias Bentele/Peter Hongler, Commentaire de l’art. Art. 14 LIFD, in: …",
  "date": "2026-12-08",
  "paragraphs": 48,
  "url": "https://onlinekommentar.ch/fr/kommentare/dbg14",
  "pdf_url": "https://onlinekommentar.ch/fr/kommentare/dbg14/print",
  "licence": "CC BY 4.0",
  "licence_url": "https://creativecommons.org/licenses/by/4.0/"
}
```

`kind` is `article`, `preliminary` (remarks on a group of articles),
`introduction` or `other`; `citation` is the suggested short citation without
a margin number. Whatever shows an entry shows its authors, title or citation,
the link, the licence linked and, when `translated`, that it is the
platform's machine translation (CC BY 4.0 attribution, see
[doctrine.md](doctrine.md#licence-and-attribution)).

Statute cited-by object (`GET /api/project/statutes/<act>/<article>/cited-by/
?lang=fr&page=1`), « Décisions qui appliquent cet article »: the decisions
citing a federal article, the most recent first, 20 per page (a Geneva
article has none yet: `404`). `act` and
`article` are as for the article endpoint (an abbreviation in any language or
the SR number); `lang` picks the language of `citation`:

```json
{
  "sr": "312.0",
  "act": "CPP",
  "article": "429",
  "lang": "fr",
  "citation": "art. 429 CPP",
  "phrases": ["art. 429 CPP", "art. 429 StPO"],
  "since": "2011-01-01",
  "page": 1,
  "page_size": 20,
  "total": 12878,
  "timed_out": false,
  "unconfirmed": 0,
  "has_more": true,
  "results": [
    {
      "source": "vd_tc",
      "record_key": "...",
      "court": "...",
      "level": "cantonal",
      "canton": "VD",
      "citation": "CAPE 10 novembre 2026/725",
      "decision_date": "2026-11-10",
      "language": "fr",
      "title": "...",
      "url": "...",
      "outcome": {
        "value": "partly_admitted",
        "basis": "operative",
        "passage": "..."
      },
      "passages": [
        {
          "text": "... l'indemnité selon l'art. 429 al. 1 let. a CPP ...",
          "highlights": [[18, 43]]
        }
      ]
    }
  ]
}
```

- The forms come from the Fedlex catalogue (`lr_fedlex.article_citation_forms`):
  « art. / article / Art. / Artikel / articolo » and the number (`bis`, `1er`
  too), optionally one of the article's own paragraphs (« al. / alinéa /
  Abs. / cpv. / ch. / Ziff. », « par. / § / n. » for treaties) and letters
  (« let. / lit. / Bst. / lett. »), or « ss / ff. / segg. », then any
  abbreviation of the act in fr, de or it (withheld ones left out), whatever
  the decision's language. They are searched as phrases with no gap in one
  `intervals` query, so « art. 42 CPP » never matches art. 429. `phrases`
  gives the simplest form with each abbreviation.
- A cantonal homonym never counts: a form followed by a canton code that is
  no common word or a cantonal adjective (« art. 27 Cst./VD », « art. 36
  Cst-GE », « Cst. genevoise »: `lr_fedlex.CANTONAL_SUFFIXES`) is excluded
  in the query, each form of the act on itself followed by a canton (one
  filter over every form excluded nothing once a form had several words,
  « Cst. féd. »); an act generated from Fedlex (not one of the curated acts)
  only counts in a decision of a source that is not federal (a cantonal court
  or authority, a sports tribunal) when its text also gives the act's SR
  number or title, as for `links`; for an act that is no treaty, the ECtHR's
  decisions are not searched (« Article 6 or Article 13 » would match « art.
  6 OR »); and every passage is confirmed by the citation parser
  (`lr_fedlex.extract_references`, which reads a two-capital abbreviation
  such as `OR` or `CO` only in capitals) on the highlighted fragment: a
  decision without a confirmed passage is left out of the page and counted in
  `unconfirmed` (« art. 9 Cst./NE », where `ne` is a French word the search
  cannot exclude). `highlights` are the confirmed citations.
- `since` (when set) is the date from which the citation means this article:
  the act came into force replacing an earlier one (CPP: 2011-01-01, Cst.:
  2000-01-01), or a revision gave the number to this provision
  (`lr_fedlex.article_citations.RENUMBERED`: art. 1–110 and 333–392 CP on
  2007-01-01, 137–172 CP on 1995-01-01, 187–200 CP on 1992-10-01, art.
  111–134 CC on 2000-01-01, 159–251 CC on 1988-01-01, 360–456 CC on
  2013-01-01, art. 727–731a and 772–827 CO on 2008-01-01, 927–943 CO on
  2021-01-01, 957–964 CO on 2013-01-01). Older decisions cite the old
  provision and are not searched.
- `outcome` is each decision's own outcome, as in the decision object.
- `total` counts every decision the search matched, before the parser's
  confirmation: an upper bound of the decisions citing the article (the page
  says « up to », and the link « ≤ N »). A page may list fewer than 20, even
  none, while later pages still list some: `has_more` follows the search,
  and `unconfirmed` says how many of the page were left out. Pages stop after
  the first 1,000. `?count=1` returns the object with `total` only (empty
  `results`), for a link's count. A count and each page are cached an hour
  (the case law changes once a week; the page of a much-cited article such
  as art. 429 CPP takes seconds to search). Each request not cached reads
  the article in the statute index, then runs one search in one `msearch`,
  which
  Elasticsearch stops after 10 seconds (`timeout`) and the client does not
  retry. `404` when the article is not in the statute index.
- `timed_out` is true when Elasticsearch stopped the search at that limit:
  `total` then counts only what its shards reached (a bound of nothing) and
  `results` may miss decisions. Such an answer is still `200`, but it is never
  cached; the link shows « (—) » instead of a number, and the list says the
  search stopped early, lists what it reached without « up to » or page
  numbers, and offers to search again.
- Not found by the search: an article cited only inside a list or a range of
  another article (« art. 426 et 429 CPP », « art. 429-431 CPP », « art. 429
  al. 1 let. a et c CPP »), which an `intervals` phrase cannot match without
  a wildcard on the numbers; such a decision is listed when it also cites the
  article on its own, and the parser confirms the list or range then.

Statute coverage object (`GET /api/project/statutes/coverage/`, cached a day
and counted again by `import_fedlex` as each import ends, so no visitor waits
the seconds the count takes; `{"statutes": null}` when the index is missing or
unreachable), with the commentary coverage object (cached a day, counted again
by `import_commentaries`, `null` likewise):

```json
{
  "statutes": {
    "acts": 30,
    "articles": 7053,
    "built_on": "2026-12-01",
    "latest_version_date": "2026-11-01",
    "catalogue_in_force_on": null
  },
  "geneva_statutes": {
    "acts": 30,
    "articles": 4210,
    "built_on": "2026-12-08",
    "latest_version_date": "2026-11-21"
  },
  "commentaries": {
    "commentaries": 403,
    "mapped": 380,
    "acts": 21,
    "paragraphs": 15027,
    "latest_date": "2026-12-08",
    "built_on": "2026-12-12"
  }
}
```

`commentaries` counts each commentary once whatever its languages, `mapped`
those on an act of the statute index, `acts` those acts, `paragraphs` the
margin paragraphs of the originals and `latest_date` the most recent
commentary (see [doctrine.md](doctrine.md)).

`acts` counts the acts of the index in use (the alias), `articles` each
article once (the largest count across its languages and versions),
`built_on` is the creation date of the index the alias points to,
`latest_version_date` the newest version of a text in it, and
`catalogue_in_force_on` the reference date of the catalogue file of acts in
force (`null` with the packaged catalogue of curated acts). `geneva_statutes`
counts the Geneva statute index the same way (`null` when it is missing or
unreachable; `import_silgeneve` counts it again as each import ends). The
coverage page
`/coverage/` shows them with `GET /api/project/search/sources/`: per source,
`documents`, `earliest_decision_date` and `latest_decision_date` (dates from
1848 to today only). `documents` is `null` when the search cluster did not
answer in time (the failure is cached a minute): the page then shows « — »,
never « 0 », totals only the known counts (« ≥ N ») and says which are
missing, with a retry.

## Memo (`result`)

Text fields are Markdown. Inline citations use `[L1]` for statutes and `[S1]`
for decisions; the frontend turns them into links to the corresponding item.

```json
{
  "language": "fr",
  "title": "Indemnisation pour 4,5 mois de détention provisoire",
  "short_answer": "Markdown, 3–6 sentences, with [L1]/[S1] citations.",
  "assessment": {
    "scenarios": [
      {
        "id": "A",
        "condition": "Condamnation à une peine plus courte que la détention",
        "outcome": "Markdown with citations",
        "rating": "good | uncertain | poor",
        "amount_range": "CHF 13'700 – 20'550",
        "citations": ["L1", "S1"]
      }
    ],
    "chances": { "rating": "good | uncertain | poor", "reason": "Markdown" },
    "confidence": {
      "level": "high | medium | low",
      "reason": "Markdown: how far the sources answer the question"
    },
    "next_action": {
      "action": "Chiffrer et justifier les prétentions",
      "deadline": "Markdown, tied to the statute that sets it",
      "citations": ["L3"]
    }
  },
  "next_steps": [
    {
      "action": "Chiffrer et documenter les prétentions",
      "deadline": "dans le délai fixé par le Ministère public",
      "deadline_short": "délai fixé par le Ministère public",
      "trigger": "invitation du Ministère public (art. 429 al. 2 CPP)",
      "authority": "Ministère public du canton de Genève",
      "forfeiture": true,
      "citations": ["L2", "S4"]
    }
  ],
  "facts": {
    "established": [
      "La cliente a fait 4,5 mois de détention préventive à Genève."
    ],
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
      "canton": "",
      "relevance": "Why it matters here"
    }
  ],
  "case_law": [
    {
      "id": "S1",
      "source": "bundesgericht",
      "record_key": "...",
      "court": "Tribunal fédéral",
      "level": "federal | cantonal | international | administrative | arbitration",
      "canton": "CH",
      "citation": "6B_1234/2020",
      "decision_date": "2021-03-01",
      "language": "fr",
      "url": "https://...",
      "holding": "What the court decided, in one or two sentences",
      "relevance": "Why it matters for this question",
      "facts": "The facts that make it comparable: 22 jours de détention, acquittement",
      "relevance_level": "high | medium | low",
      "stance": "favourable | adverse | mixed | neutral",
      "issues": ["I1"],
      "leading": true,
      "former_law": false,
      "former_law_note": "",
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
      "outcome": "recours partiellement admis",
      "cited_in_body": true,
      "amounts": [
        {
          "amount": 200,
          "currency": "CHF",
          "unit": "per_day | per_month | total | percent",
          "kind": "awarded | claimed | costs | other",
          "context": "tort moral pour détention injustifiée",
          "days": 22,
          "months": null,
          "basis": "art. 429 al. 1 let. c CPP"
        }
      ]
    }
  ],
  "amounts": {
    "summary": "Markdown: the ranges courts award and how they are computed",
    "calculation": {
      "text": "137 jours × CHF 200 (ATF 143 IV 339 consid. 3.1) [S3] …",
      "basis": "art. 429 al. 1 let. c CPP",
      "components": [
        {
          "label": "Tort moral",
          "basis": "art. 429 al. 1 let. c CPP",
          "quantity": 137,
          "quantity_high": null,
          "unit": "day | month",
          "rate": {
            "amount": 200,
            "currency": "CHF",
            "unit": "per_day | per_month",
            "citations": ["S3"]
          },
          "low_rate": {
            "amount": 100,
            "currency": "CHF",
            "unit": "per_day",
            "citations": ["S5"],
            "awarded": [{ "amount": 35, "citations": ["S5"] }]
          },
          "base": "",
          "practice": null,
          "low": 13700,
          "high": 27400,
          "citations": ["L1", "S3"]
        }
      ],
      "days": 137,
      "rate": {
        "amount": 200,
        "currency": "CHF",
        "unit": "per_day",
        "citations": ["S3"]
      },
      "low_rate": { "amount": 100, "currency": "CHF", "citations": ["S5"] },
      "low": 13700,
      "high": 27400,
      "currency": "CHF",
      "interest": "5 % dès la date moyenne de la détention",
      "citations": ["L1", "S3", "S5"],
      "determined": true,
      "reason": "",
      "missing_bases": []
    },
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
        "canton": "CH",
        "kind": "awarded | claimed | costs | other",
        "year": 2017,
        "amount": 200,
        "currency": "CHF",
        "unit": "per_day",
        "days": 22,
        "months": null,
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
      "deadline_short": "10 jours",
      "trigger": "notification de l'ordonnance de classement",
      "authority": "Chambre pénale de recours",
      "citations": ["L1"]
    }
  ],
  "court_preparation": {
    "evidence": ["Documents to gather, and what to do before the hearing"],
    "pleading_outline": ["Outline of the oral argument"]
  },
  "to_complete": [
    {
      "theme": "Détention",
      "stakes": "tort moral et imputation",
      "questions": ["Dates exactes de l'arrestation et de la libération ?"],
      "documents": ["Ordres de détention, prolongations, décision de libération"]
    }
  ],
  "risks": ["Markdown"],
  "conclusions": [
    "Allouer à la requérante CHF 27'400 à titre de tort moral, avec intérêts à 5 % dès le … [L1]"
  ],
  "gaps": [
    "What could not be found or checked, in plain words: court names, never source keys or issue ids"
  ],
  "follow_up_questions": ["Suggested next questions"],
  "verification": {
    "citations_total": 14,
    "citations_verified": 14,
    "quotes_total": 6,
    "quotes_verified": 5,
    "reader_total": 31,
    "reader_verified": 28,
    "removed": 3,
    "unverified": 1,
    "unsupported_statements": ["Sentence that cites no source"],
    "warnings": ["Dropped citation S9: not among the retrieved decisions"]
  },
  "search_trace": {
    "forum_canton": "GE",
    "regime_changes": [{ "act": "CPP", "since": "2011-01-01" }],
    "queries": [
      {
        "language": "fr",
        "query": "indemnité détention provisoire injustifiée tort moral",
        "kind": "rule",
        "issues": ["I1"]
      }
    ],
    "dropped": [],
    "similar": [
      {
        "language": "fr",
        "query": "Indemnité pour la détention provisoire subie ? Une …",
        "kind": "similar",
        "issues": ["I1"]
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
    "statutes_considered": 12,
    "plan": {
      "issues": [
        {
          "id": "I1",
          "question": "Tort moral pour la détention subie ?",
          "bases": [
            {
              "reference": "art. 429 al. 1 let. c CPP",
              "queried": true,
              "added": false,
              "procedural": false,
              "requested": true
            }
          ],
          "queries": { "fr": ["429 CPP tort moral détention"] },
          "adverse_queries": { "fr": [] },
          "echr_queries": {}
        }
      ],
      "dropped": [
        {
          "kind": "basis",
          "value": "art. 321 al. 2 CPC",
          "reason": "cap",
          "issue": "I3"
        }
      ]
    },
    "statutes_cut": ["Art. 431 al. 2 CPP"],
    "search_outcomes": [
      {
        "hits": 40,
        "failed": false,
        "failed_shards": 0,
        "total_shards": 12,
        "retried": 0,
        "failed_levels": []
      }
    ],
    "chooser": "model",
    "forum_chooser": "model",
    "after_reading": { "outcome": "ran", "issues": ["I3"], "read": 2 },
    "forum_rates": {
      "outcome": "ran",
      "queries": [
        "429 CPP tort moral détention injustifiée montant généralement admis Chambre",
        "429 CPP réparation tort moral jours de détention indemnité journalière"
      ],
      "read": ["AARP/605/2013", "AARP/145/2016", "ACPR/434/2014", "AARP/328/2015"]
    },
    "statutes_from_case_law": {
      "outcome": "ran",
      "decisions": 9,
      "articles": [
        {
          "article": "Art. 73 al. 1 CO",
          "cited_by": 4,
          "near_kept": 3,
          "outcome": "added"
        },
        {
          "article": "Art. 5 par. 5 CEDH",
          "cited_by": 3,
          "near_kept": 2,
          "outcome": "added"
        }
      ]
    },
    "grounding": {
      "outcome": "ran",
      "sentences": 4,
      "cited": 1,
      "dropped": 2,
      "kept": 1
    },
    "candidates": {
      "ranked": [
        {
          "citation": "ATF 143 IV 339",
          "source": "atf",
          "record_key": "143-IV-339",
          "level": "federal",
          "rank": 1,
          "read": true
        }
      ],
      "forum": [
        {
          "citation": "AARP/605/2013",
          "source": "ge_cjp",
          "record_key": "AARP-605-2013",
          "level": "cantonal",
          "rank": 412,
          "read": false,
          "forum_rank": 1
        }
      ]
    },
    "llm_calls": {
      "planning": {
        "max_tokens": 12000,
        "retry_max_tokens": 0,
        "retries": 0,
        "truncated": 0,
        "error": "",
        "reply_chars": 6100
      },
      "after_reading": {
        "max_tokens": 1500,
        "retry_max_tokens": 0,
        "retries": 0,
        "truncated": 0,
        "error": "",
        "reply_chars": 640
      },
      "writing": {
        "max_tokens": 14000,
        "retry_max_tokens": 21000,
        "retries": 1,
        "truncated": 1,
        "error": "ReplyTruncated",
        "reply_chars": 38500
      }
    },
    "reader_amounts": [
      { "decision": "S1", "citation": "ATF 143 IV 339", "found": 3, "kept": 3 }
    ]
  },
  "disclaimer": "Short professional-use disclaimer in the memo language"
}
```

Ids are stable but may have gaps (`L1`, `L2`, `L5`): statute articles the
memo never cites are dropped after verification, whether the planner or a
keyword search found them, and markers are not renumbered. A cited article
that only a keyword search found gets as `relevance` the issue that cites it
instead of « pertinence à confirmer ». Amounts and day counts in memo text
that no retrieved source supports are kept without any label in the text:
each is a warning, and `verification.unverified` counts them (with the
deadlines no statute supports, the daily rates attributed to a decision
that did not award them and an undetermined calculation). A deadline no
cited statute supports still ends with « (à vérifier) » in the memo's
language. A duration in the client's facts (`facts.summary`, assumptions,
missing and established facts) is told, not a deadline to support: research
217 flagged « délai sans base légale » on the facts' own period. Every
duration of a deadline sentence must be written in a statute it cites, one
at least; another may be a number of the question or a duration of a decision
it cites (« après 14 ans de séjour, dans les 30 jours »). « Dans les » and
"within" open a time limit only before a number (not « Dans les affaires
comparables, 137 jours … »). A sum in a foreign currency (EUR, USD, GBP…) is
grounded by a sum the sources write in that currency, or a number of the
question. Durations are read in words up to 999 in the four languages, by one
grammar (`numerals`: « vingt-cinq », « quatre-vingt-dix »,
« fünfundzwanzig », « ventotto », « twenty-five »), and as an adjective or a
compound (« die 30-tägige Frist », « zehntägig », « 30-Tage-Frist », "a
30-day time limit"; an adjective in years only before a time limit, a
detention or a period: « ein vierjähriges Kind » is an age). A statute's
durations include the German declined number words
and one-word time limits: « während dreier Monate » (art. 209 al. 3 CPC),
« zweier Jahre », « einer Woche », « binnen Monatsfrist », « Jahresfrist »,
« Dreimonatsfrist », so a deadline « innert drei Monaten » citing art. 209
CPC is the statute's own. `verification.removed` counts what the checks deleted: citations,
pinpoints, unsupported sentences, unfound quotations, and the quotes, points
and amounts the reading stage could not find in the decision. It counts each
removal, while `warnings` lists each message once: a sentence removed twice
for the same unknown decision, or one unknown marker dropped from two texts,
is one warning and two removals (memos verified before December 2026 counted
the distinct warnings). Renderers show both counts in the verification
banner.

**Sentences.** The checks work sentence by sentence (`text.sentence_spans`).
A period before a capital ends none after an abbreviation (« Art. »,
« gem. », « i.V.m. », « z.B. »), a German ordinal before its noun (« die
2. Kammer ») or its month (« 15. Mai »); after an abbreviation that also
ends sentences (« fr. », « etc. », « usw. », « ss »), the next word tells:
« 200 fr. Le juge … » is two sentences, « 200 Fr. Genugtuung » one.

**Decisions named in prose.** A docket is recognised with an underscore, a
point or a space (`6B_1234/2020`, `6B 1234/2020`), and so are the Federal
Administrative Court's (`A-1234/2019`). A pinpoint written after the
judgment's date (« 2C_1/2020 vom 3. März 2021 E. 2.1 ») is checked like one
right after the reference; one not found goes and the date stays.

**Quotations and the source they are attributed to.** A quotation in the
memo's texts is checked against the sources its sentence cites: its markers
and the decisions it names in prose (« Dans l'ATF 143 IV 339, le Tribunal
fédéral a jugé que « … » »), with the statutes it names when it cites a
decision either way. Only a sentence that cites no source, or names a statute
alone, has its quotation checked against every retrieved source. A quotation
attributed by name to one decision and found only in another is removed
(`warn.quotation_removed`).

**Decisions not read.** A decision the reading stage could not read (the
model call failed, or no text was available) keeps its record and its `S#`
id, but backs no claim: only its database summary was available, and a
summary is no evidence. An issue whose only decisions were not read is
`not_read`, not `retained` (the same count as the search after reading), so
its sentences saying what the courts hold without a decision read are removed
and the statement « aucune n'a pu être analysée » is added. In every other
text, a sentence saying what the courts hold that cites only decisions not read
is removed (`warn.case_law_from_memory`). The writer is told never to cite such
a decision for what the courts hold.

**Daily rates written for a decision** (`verifying.rate_mismatches`,
`warn.rate_mismatch`). In each sentence of the writer's texts (every memo
field but `case_law`, `statutes`, `doctrine`, `verification`,
`search_trace`, `comparables`, `citations` and `intake`), and of what the
reader wrote of a decision (`holding`, `relevance`, `facts`,
`points[].rule`), a sum written per day (`content_rules.per_day_values`,
both ends of a range: « de CHF 100 à CHF 200 par jour ») is attributed to a
decision when the sentence names exactly one, by its marker or its
citation (the reader's text names its own). When that decision awarded a
daily rate (`verifying.awarded_daily_rates`: an `awarded` sum per day, or a
total over its days, its computation steps left out,
`quantum.without_calculation_steps`) and no rate written in the sentence is
one it awarded nor the base rate it states it starts from (an `other` sum
per day, `content_rules.is_base_rate`: AARP/605/2013's CHF 100 a day
« généralement admis », before CHF 35; `verifying._stated_base_rates`)
(within `RATE_TOLERANCE`), each written rate is a warning,
in the memo's language: « Taux journalier à vérifier : CHF 120 par jour est
attribué à AARP/167/2024 [S3], qui a alloué CHF 60 par jour (« … »). ». A
sentence telling a step of the court's computation (« de base », « réduit »,
« ramené », « moitié », « dégressif », « Grundbetrag », « herabgesetzt »,
« ridotto », « base rate », « lowered »…), a rule or a reference rate
(« en principe », « tarif », « barème », « montant de référence »,
« grundsätzlich », « Referenzbetrag », « di regola », « di riferimento »,
« as a rule »), a denial (« les 200 fr. par jour ne constituent pas un tarif
acquis »), quoting the decision (its quotations are left out) or naming two
decisions is not checked: it says no award, or whose rate it is cannot be
told. A sum written as a point of comparison (« inférieure à 200 fr. par
jour », « unter », « meno di », « below »: `verifying._RATE_COMPARISON_RE`)
is not a rate given: in the G1 dossier of 20 December 2026, the reader wrote
that ATF 149 IV 289 shows an award « nettement inférieure à 200 fr. par
jour », and the check took the CHF 200 for the decision's rate. The G1 dossier of 12 December 2026 read CHF 120 a day
for AARP/167/2024 in its table, where the decision lowered CHF 200 to 120
for a long excess detention, halved it to 60 for the claimant's standard of
living and awarded « CHF 25'500.- (425 x CHF 60.-) ». The engine adds the
warnings at verification, counted in `verification.unverified`; memos
stored before are checked when served by the detail endpoint and when
exported (`verifying.memo_with_rate_check`, which adds a missing warning
once and counts it, and drops a stored one the check no longer finds,
without changing what is stored), and the exports list
them under « À vérifier » after the amounts (`report.normalize_memo`'s
`rate_checks`). The verification line counts them as « taux attribué à une
décision » (`toVerifyKinds.rate`).

`verification.reader_total` counts the quotes, points and amounts the reading
stage extracted from the decisions it read, and `reader_verified` those it
found in the decision's text and kept; the difference is what it dropped (each
dropped one is also a warning and counts in `removed`). `quotes_total` and
`quotes_verified` count the decisions' quotes after that, so they are equal
unless a quote lost its check later; `reader_verified / reader_total` is the
reading stage's real hit rate. Memos verified before these two fields have
neither.

`verification.unsupported_statements` lists the memo's legal assertions that
cite no source, for the lawyer to check: the sentences of the short answer,
the issue analyses, the amounts summary and the risks, an issue's conclusion
when the issue cites nothing, and arguments, amount items, procedure steps and
scenario outcomes without citations. Short sentences, questions, the engine's
own statements (an undetermined amount's « Montant non déterminé : … »
included), advice to the lawyer and sentences about the sources are left out.
Advice is a sentence opening as advice (« Il faut obtenir le détail des
frais », « Il est prudent de… », « Relever immédiatement… », « Les examiner
avec la cliente », « Es empfiehlt sich… », « Occorre… », « Esaminarli… »,
« It is advisable… »), or one saying what someone should gather or what
remains to be checked (« La cliente devrait reconstituer ses recettes… »,
« Une compensation doit être examinée poste par poste », « … ist im
Einzelfall zu prüfen », « … vanno verificate »; not « La cliente devrait
obtenir une indemnité » nor « Le dommage doit être établi », which state the
law); a sentence about the sources is one whose subject they are (« Les
sources ne tranchent pas le cumul des réparations »). Also left out: a
pointer to another part of the memo (« Les délais et leurs points de départ
sont détaillés ci-dessous »), a fact still unknown (« La part éventuellement
excessive n'est pas encore connue », « Aucun montant de perte de gain ne
peut actuellement être chiffré », « … reste à déterminer », « … reste
inconnue »; « n'est pas déterminé » or « précisé » only when the file or the
sources lack it, « à ce stade », « dans la question », « par la cliente »,
never what the law, the case law or a fault settles: « Le taux journalier
n'est pas précisé par la loi » and « La responsabilité de l'État n'est pas
déterminée par la faute de ses agents » stay listed), data the file does not
give, said by a clause whose subject they are, and what it therefore leaves
open (« Les dates de fin et de notification ne sont pas fournies : l'état de
ces délais est inconnu », « L'année manquant, il est impossible de dire si
ce délai est encore ouvert », « … Zustellungsdatum sind nicht mitgeteilt »;
not « Les faits manquent de gravité », lacking a quality, nor « Le délai
court dès la réception, même si les pièces manquent »: on twelve stored
memos this left out 7 of 24 listed sentences, all of this kind). What
follows from the lack is judged on its own (« …, de sorte que le montant ne
peut être chiffré » is left out, « …, weshalb die Kündigung nichtig ist »
listed), so is the main clause after a condition (« Lorsque le dommage ne
peut être chiffré, le juge le fixe en équité » is listed), and a clause that
states a legal effect (« nul », « exclu », « nichtig », « void »…) is always
listed. Also left out: what the memo
does not do (« Ces bases et postes ne sont pas additionnés ici »), a point
left to its own examination (« Les conséquences concrètes exigent un examen
séparé »), a check to make (« La voie et l'autorité exactes doivent être
contrôlées sur la décision reçue », « Die Kosten sind zu prüfen »), what
the client or the reader may gather (« La cliente peut réunir relevés,
quittances… », « Vous pouvez rassembler… », « Sie können die Belege
sammeln »; with another subject it is a right the law gives: « La partie
plaignante peut documenter son dommage par tout moyen de preuve » and « Le
lésé peut réunir ses prétentions civiles et pénales dans une seule
demande » stay listed), and a
sentence whose every number is a figure of the verified calculation (« Les
quelque 137 jours donnent ainsi un repère brut de CHF 27'400, non une
estimation ferme »: the calculation cites its sources). What an authority
does of its own motion states the law (« Les prétentions doivent être
examinées d'office » stays listed; « défense d'office » is a lawyer). Each
clause of a sentence (split at « ; » and « : ») must be such a sentence for
the sentence to be left out, after a label before a colon: a heading of at
most three words (« Risque : », « À vérifier : », « Hinweis: », « Nota: »,
« Note: », « Estimation : », « Mitigation: »), a purpose or a topic (« Pour
y parer : », « Quant aux frais : ») or, as written, the question of one of
the memo's issues or the label of one of its amounts (« Perte de gain : »).
« Les intérêts doivent être expressément demandés ; leur départ reste à
déterminer » stays listed, and so does a first clause stating something
before a colon, which is no label: « L'indemnité est exclue : les revenus
perdus doivent être documentés », « Die Klage verjährt: die Belege sind
noch zu prüfen », « Indemnité due : son montant reste à déterminer ».
Either is left out only
when it holds no figure, time limit, duration given with its number (« dans
les dix jours », not « les jours indemnisables »), reference, court,
authority or case-law word: « Il faut agir dans le délai de recours »,
« Déposer la demande auprès du Ministère public » and « Les sources ne fixent
pas de délai pour déposer la demande » stay listed, and so does a condition
(« il faut que la détention soit illicite »). A time limit the authority
sets, of no length (« répondre dans le délai fixé », « innert der
angesetzten Frist »), is no time limit a source could ground. A sentence
about the decisions the one before it cites (« Ces affaires concernaient
des dépenses de défense ») is backed by that citation. In the G1 runs 47,
48 and 53, about half the listed sentences were advice or remarks on the
sources; in run 61, 6 of 14 were still advice put as what should be done.
Over the 21 saved G1 memos (runs 34 to 71), the clauses, labels, pointers,
unknown facts and checks take the sentences listed from 105 to 78 (B runs
64, 66 and 68: from 12 to 5); the sentences they bring back are clauses
stating the law after advice (« … ; une majoration ou une réduction
dépendra de leur appréciation »).

The writer is asked to keep each part to what it is for, so that open points
and advice do not sit among the assertions as if they were law: a fact still
to establish or a point to confirm (« La phase et l'autorité compétente
restent à identifier ») is written once, as a question in `to_complete` or a
gap in `gaps`, not in an issue's analysis; what the lawyer must still do,
obtain or check (« … sind zu belegen », « … ist zu klären ») is a next step
or a document, not a sentence of the analysis nor a risk, while a rule on
who must prove what stays in the analysis with its marker; a risk and its mitigation
carry the marker of the source they rest on; every procedure step cites the
statute that governs it, and a step no listed statute governs (an
application whose conditions the brief does not give) goes to `gaps` or
`follow_up_questions`; a next step cites the article that sets its time
limit, governs the filing or grants the right it exercises. In candidate G's
G1 run 51, 10 sentences were listed: 4 such open points in the analyses,
2 advice sentences among the risks, one procedure step and 2 next steps
without a source; on G2–G8, 18 of G5's 28 were German advice in the
analyses.

Before an amount counts as unsupported, the Swiss ways of writing it are all
read as the same number: `69'795`, `69 795`, `69’795.–`, `CHF 69'795.00`,
`Fr. 5'000.–`, `CHF 5'000.-`, `5000 francs`, `5 000 fr.`, « 27 mille
francs », and the centimes after the currency (`699 euros 95`, « dès le 1er
juin 2000 et 117'652 fr. 50 », `12'021 fr. 40` and
`12'021 fr.40` are 12'021.40; two digits followed by a group of thousands or
a month are the next sum or a date: « 5'000 fr. 10 000 fr. » is two sums,
« 1'000 fr. 12 décembre » one); a product of a supported amount and a factor
written in the same sentence (« zwei Monatslöhne » of CHF 5'600 = CHF
11'200, « 5'600 × 2 ») is supported too, and so is the zero end of a range;
the numbers of a citation (« art. 337c al. 3 CO », « consid. 2 », « Ziff. 4 »,
« Rz. 3 », « N 3 ») are never factors. A pinpoint is kept when the decision has
that heading: old-style letter subdivisions (« E. 2b », « consid. 3c », when the
letter opens a line under considérant 2 or follows its number, « 2.- a) », but
not a list: inside a sentence, « conditions : a) …; b) … », line by line under a
line ending « : », « ; » or « , », or going on in lower case, « a) une détention
injustifiée ; » and « b) une atteinte grave » on the lines under « sont
remplies : »; nor under a considérant divided the modern way, 2.1, 2.2),
« Erw. 4.2 », « cons. 2.3 », and ranges in any language (« consid. 3.1 et
3.2 », « E. 6.3.1-6.3.2 »); a number that is no heading of the decision (a page or line
number, « consid. 70 ») is dropped. A considérant whose own number is not
written but whose parts are (« consid. 4.6 » over « 4.6.1 » and « 4.6.2 ») is
found, and so is a letter followed by a sub-letter (« c) aa) Pour clarifier »,
no list going on in lower case). A heading is a number closed by `.`, `)` or,
in older decisions, `.-` (« 9.- ») that opens a line or a sentence (blanks
include the no-break spaces Ticino indents its considérants with), or that
follows its own parent heading on the parent's line (Geneva: « 3.   3.1. À
teneur … », « 2. 2.1.1. »), and not: one
followed by a month (a date wrapped onto a new line, « 15. Mai 2024 » under
« kündigte am »); one going on in lower case under a line without final
punctuation (« 3. del contratto » under « la cifra »); one after a sentence on
the same line (« … 70 jours. 10. Le tribunal ») unless it is the expected next
heading (« 4 » or « 3.3 » after « 3.2 »); within a divided considérant
(« 4.1 »), a whole number that is not the next one (« 12. » of a contract quoted
under 4.1), unless it stands alone on its line, closes with `.-` or a « 12.1 »
follows (an extract that skips considérants, « 4.1 » then « 11. »). A quote's
pinpoint is the nearest heading before it, never an earlier one (a quote in
« 11.2 » is not pinned to « 4 »). A quote found only in the full
judgment an ATF was published from keeps the ATF reference; its pinpoint is
the ATF's considérant when the ATF has it, else « consid. 4 (6B_1234/2020,
non publié) ».

**Pinpoints.** Every pinpoint of 8 memos was checked against its decision
(29 December 2026); what the errors taught is in `lr_research.text` and
`lr_research.pinpoints`:

- A number that opens a line under a line ending on « consid. », « Erw. »,
  « art. », « n. » … is the end of a citation wrapped there, no heading
  (« consid.\n2.1 con rinvii » had pinned the quotes after it to « 2.1 »);
  under « E. » or « S. », also a party's initial, when the line goes on in
  lower case or with a punctuation mark.
- A quote that opens with its own heading (« 3.1.5 Conformément à … ») is under
  it, not under the one before.
- In a considérant with lettered sub-headings and no `2.1`, the pinpoint has
  the letter (« consid. 2b », « consid. 8d »; Graubünden's « 4a. », « b/bb. »
  give « 4b »). The letters must follow each other from a) or from the one
  opening the considérant; otherwise the considérant alone is given.
- A quote from the operative part or the appeal instructions under it (« Le
  recours doit être formé dans les trente jours … ») has no pinpoint.
- The whole list is the pinpoint (« consid. 4.7.6, 4.7.9 e 4.9.4 », « E. 2.2.1
  und 3.1–3.2 », « consid. 3b/aa und 5b », « 3.1 à 3.4 »). Each number is
  checked and only the wrong one goes.
- A considérant that is only in the full judgment is written with its docket,
  after the published ones: « ATF 139 IV 243 consid. 3.2 (6B_53/2013, non
  publié) », « (consid. 4.3, 2C_468/2019, nicht publiziert) » between
  parentheses. The rules (`points[].rule`) are left as they are: their
  `pinpoint` beside them says it.
- The pinpoints the reader writes without a reference (« (consid. 3.2) », « Au
  consid. 3.2, … ») and those after a marker (« [S1], consid. 3.2 ») are checked
  too. One the decision does not have goes, unless the next considérant is
  headed: the text may leave it out (« (...) ») or have lost its heading (a
  scan).
- When what the memo says right after the citation (to the next citation, « ; »
  or the end of the sentence) has a sum, the considérant cited has none of its
  figures (sums, durations), and exactly one other considérant has all of its
  sums, one of them there only, the pinpoint is corrected to it
  (`warn.pinpoint_moved`). A sum stated only in the facts or as the value in
  dispute moves nothing: the considérant cited may be why it was confirmed.

### Grounding the sentences without a source

After the verification, `lr_research.grounding` shows the model, in one call
(`GROUNDING_MAX_TOKENS` 2000), the unsupported statements that are sentences
of a text (the short answer, the analyses, an issue's conclusion, the amounts
summary, the risks) and the assessment's reasons' assertions without a
marker (`verifying.assessment_statements`), at most
`GROUNDING_MAX_SENTENCES` (12; 0 turns the pass off), with the memo's sources:
each statute's id, label and text (500 characters), each decision's id,
citation, holding (400) and first four rules. Per sentence it answers `cite`
with the ids (at most three) of the sources that state it, `drop` (a
transition, a restatement, a general caveat, or law no source states) or
`keep` (the application of the sources to the client's facts). Only ids of
the memo's sources are accepted; the sentence's words never change: a cited
sentence gets its markers before its final punctuation, a dropped one is
removed (a text it would leave empty keeps it), and the written memo is
assembled and verified again, so a marker the verifier refuses is removed
like any other and the counts are those of the final memo. An argument, an
amount item, a procedure step or a scenario without citations is listed as
a whole and left as it is. The pass fails open: a failed or unusable reply
leaves the memo as first verified. Why: the production G1 runs 93 to 95 had
5, 1 and 6 unsupported statements (scorer v2), most of them glue between
sourced sentences (« Ces montants ne sont pas interchangeables entre
fondements. ») and some a correct rule whose statute the memo lists; the
writing prompt already asks for a marker after every statement. Cost: one
call of a few thousand prompt tokens and a short reply, about 1 % of a memo.

### Memo v2 fields

Memos written since the v2 engine carry the fields below; all are optional,
and a memo stored before has none of them (see "Older memos" below).

- `assessment.chances` and `assessment.scenarios[].rating`: the client's
  chances, of the case and once each scenario's condition is met (`""` in
  older memos). The writer rates `uncertain` only when the decisions are
  divided on the decisive point or one open fact decides, never for a missing
  document, date or sum; the engine takes the scenarios' rating for the case
  when they all agree. Until December 2026 13 memos out of 13 said
  « uncertain ».
  The planner takes the ordinary reading of the facts as an assumption
  instead of a scenario (research on the dismissal of a bank's employee
  opened a public-law branch that diluted the answer).
- `assessment.confidence`: how far the research answers the question
  (`high`, `medium`, `low`) and why, as opposed to `chances`, which rates the
  client's case. The engine counts it from the sources
  (`content_rules.settle_confidence`), whatever the writer says (it said
  `medium` 13 times out of 13). An issue is `high` when it cites a decision
  the reading found directly relevant (`relevance_level` `high`), `medium`
  with another source, `low` with none or when a check lowered it. The memo is
  `high` when two thirds of the issues are (`RELIABLE_SHARE`), a decision of
  the forum's courts was read (when the question names a forum) and a decision
  cited is less than ten years old (`PRACTICE_YEARS`); `low` without any
  decision or below a third (`WEAK_SHARE`); else `medium`. `reason` starts
  with these counts and names the issues to consolidate; the writer's one
  sentence on what the sources leave open follows.
- `next_steps`: what to do now, at most five, written by the model and
  ordered by the engine: what the client can do at the stage the facts state
  before what a later act must first open (the writer's `open_now`, false for
  the appeal against a decision only announced; not kept in the memo), and
  within each the steps whose `forfeiture` is true (missing the
  deadline can lose a right, e.g. art. 429 al. 2 CPP, ATF 146 IV 332;
  the writer says in `action` on which conditions, and renderers flag the
  step « droit pouvant être perdu si le délai est manqué », not « droit
  perdu »: a waiver after an invitation to quantify is not retained in
  every case) first,
  then those with a deadline, then the rest. Each step has `action`,
  `deadline`, `trigger` (the event the deadline runs from), `authority`
  (court or authority, named in full), `forfeiture` and `citations`. A
  deadline is checked like a procedure step's (its duration must be in the
  text of the statute it cites, else « (à vérifier) »); a deadline without a
  trigger gets « point de départ à confirmer ». A step that no time limit
  binds has an empty `deadline`: a « deadline » without a figure that only
  says to act at once or that none applies (« sans attendre », « umgehend
  handeln », « keine konkrete Frist ») joins the `action` instead.
  `assessment.next_action` is
  filled from the first step when the writer left it empty, so renderers
  that only know `next_action` still show it.
- `amounts.items`: one row per head of claim or hypothesis the
  calculation does not quantify (lost income, defence costs, a reduced
  rate for several months, unlawful conditions), its `value` a figure or
  « à déterminer » and what it depends on; never another case's award,
  which the comparables list. The writer is told that a decision's rate is
  either what it awarded in its own case, for which duration, or the rate
  it states as the rule, and to say which (the lawyer's review of the G1
  dossier: ATF 143 IV 339 awarded a sum for a few hours of detention, the
  memo read it as the daily rate of a long one). The amounts are thus
  hypotheses: the raw reference, its reduction, the excessive detention,
  the unlawful conditions.
- `amounts.calculation`: the client's figure, proposed by the model and
  checked by the engine (`content_rules.check_calculation`). It has one
  `components` entry per head of claim (at most `MAX_COMPONENTS`, 12;
  a longer calculation is never summed in part: it stays undetermined, and
  so does one with a sum given without its quantity and rate): a `quantity` in
  `unit` `day` or `month` (137 days of detention; 2.9 months of wages until
  the end of the notice period), an optional `quantity_high`, a `rate` (per
  day or per month) with the sources it comes from, an optional lower rate
  `low_rate`, and the component's `low` and `high`. Each component is
  checked on its own:
  - a rate must be in the calculation's currency and written, exactly, in a
    verified quote or point of a decision it cites (the rate's own
    citations, else the component's and the calculation's), among the sums
    the reading verified as awarded by it, in the text of a statute it
    cites, or as a sum of the question in that currency (a salary: a number
    of 100 or more next to « salaire », « Lohn », « Monatslohn »,
    « stipendio »… counts even without its currency, when the question
    names no other). A sum of the question may be written in words
    (« trente mille francs », « dreissigtausend Franken », « trentamila
    franchi », « thirty thousand francs »), with « .- », « .– » or « .— »
    after it and no currency (« 30 000.- »), or in thousands (« 30k »,
    « CHF 30k »); « art. 30k » is an article and « 1.- » a numbered point,
    no sum. A rate its own citations do not write, but another source the
    component or the calculation cites does, is cited to those sources
    instead (`warn.calculation_rate_recited`: research 45 cited « 200 fr.
    par jour » to a judgment that quashed such awards, while ATF 143 IV 339
    and 149 IV 289, cited by the calculation, write it). A `low_rate` no
    cited source writes (research 45's CHF 150, worked out from a cantonal
    total over 502 days) is left out and the component keeps its rate
    alone (`warn.calculation_low_rate_dropped`), so its range becomes one
    sum and the prose's range is rewritten as that sum. A rate per day may
    also be a cited decision's daily rate as the brief's comparables give
    it: a sum it awarded per day, or a total it awarded over its days
    divided by them, to the franc (`content_rules.DailyRate`); a daily rate
    that only a decision read but not cited gives is cited to it. A daily
    `rate` no decision read gives (research 47's CHF 233.33, cited to a
    decision that does not write it) is replaced by the reference rate
    (`content_rules.reference_rate`): the daily rate the most decisions
    read award on the component's legal basis (`quantum.basis_key`), else
    under the same article (« art. 429 CPP » for « art. 429 al. 1 let. c
    CPP »; ties go to the rate more of them award per day, then to the
    first decision), or, without such an award, the one rate their
    verified quotes and points write per day (« 200 fr. par jour »,
    « Fr. 200.-- pro Tag », « CHF 200 al giorno »), when they all give the
    same. The rate takes those decisions as its citations, the component
    cites them too, the rate the model wrote is rewritten as the reference
    where the prose gives it, the calculation's `text` is written by the
    engine (« Tort moral : 137 jours × CHF 200 [S3] [S7] = CHF 27'400. »)
    and `warn.calculation_rate_replaced` says so. Only a `rate` with no
    such reference (another basis only, or rates written per day that
    disagree), or a monthly rate no cited source writes, leaves the
    calculation undetermined. A daily `rate` that only a total awarded for
    a much shorter duration gives (fewer than half the client's days) is
    replaced by the highest rate the decisions read state per day for a
    short duration on a basis of its rate, not specific (below), when there
    is one and it is at least half the line's
    (`content_rules.shorter_award_rate`, `warn.calculation_rate_shorter`):
    research 47 took CHF 233.33 a day, CHF 5'600 for 24 days, for 137 days,
    while the decisions read state CHF 200 for a short detention. A daily
    line written with one rate and one quantity becomes a range when the
    decisions read award less for a comparable duration
    (`content_rules.comparable_low_rate`): the awards whose days the
    reading found, within a factor `COMPARABLE_DAYS_FACTOR` (2) of the
    client's (68 to 274 days for 137), a total over its days counting as
    its daily rate, on a basis of the line's rate (`SAME_RATE_BASES`:
    art. 429 al. 1 let. c and art. 431 al. 1 CPP give one rate, the moral
    damages for an unjustified deprivation of liberty, which the case law
    read sets and reduces alike; a less precise form, « art. 429 CPP », and
    no stated basis count too, and a line on a less precise basis (« art.
    429 CPP », « art. 429 al. 1 CPP ») takes the bases of the rate it
    shortens; never another basis, « art. 429 al. 1 let. b CPP », the loss
    of earnings), so an award on the basis for 24 days does not hide one of
    no stated basis for 171 days (research 61). An excess detention, art.
    431 al. 2 CPP, is its own basis: a line on it may rest on the rates of
    an unjustified detention (`BORROWED_RATE_BASES`), never the reverse, so
    the case law on an excess detention neither sets nor reduces the rate
    of an unjustified one (review of the G1 dossier, 12 December 2026). A
    basis naming several provisions (« art. 429 al. 1 let. c et 431 al. 2
    CPP ») is keyed by every one (`quantum.basis_key`: « CPP 429 1 c + CPP
    431 2 », `quantum.basis_members`), is its own group of rates
    (`quantum.rate_groups`) and counts for a line only when each of its
    provisions does: AARP/167/2024 awards CHF 60 a day on both and sets no
    rate of art. 429 al. 1 let. c CPP alone. An award is specific
    (`DailyRate.specific`, `content_rules.specific_rate`) when its context
    sets it for the claimant's own circumstances (the cost or standard of
    living, ties to Switzerland, « attaches avec », a home abroad,
    « Ausland », prior convictions or fault, « faute de sa part », not
    « faute de », for lack of, unless denied), for another harm (the
    conditions of detention however worded: « conditions carcérales »,
    « conditions de sa détention », « surpopulation », « traitement
    dégradant », « art. 3 CEDH », « cellule forte », « isolement »,
    « Überbelegung », « Haftbedingungen », « Art. 3 EMRK »,
    « Isolationshaft », « condizioni detentive », « sovraffollamento »,
    « isolamento », « overcrowding », « prison conditions », « degrading
    treatment », « solitary confinement »; substitute measures, the length
    or publicity of the proceedings; never « illicite » alone, a detention
    beyond the sentence, art. 431 al. 2 CPP, being the duration's), or when
    it is a day-fine (« jour-amende », « peine pécuniaire », « Geldstrafe »,
    « 30 Tagessätze zu », « pena pecuniaria », « monetary penalty »;
    « Tagessatz » alone is also the daily rate of the compensation). A
    rate a verified quote or point writes is read in its clause, the
    sentence cut at « ; », « alors que », « tandis que », « mais »,
    « whereas », « but », « wohingegen », « mentre » and, after a comma,
    « while », « während », « jedoch », « invece », « ma »: it is specific
    when its clause says so, when it is claimed (a claim word, « réclame »,
    « conclut à », « a demandé », « verlangt », « beantragt », « chiede »,
    « claimed »…, stands before it with no award word, « alloue »,
    « fixe », « retient », « zugesprochen », « riconosce », « awarded »…,
    in between: in « Le recourant conclut à 300 fr. par jour, alors que la
    Cour lui alloue 200 fr. par jour » only CHF 300 is claimed, and « la
    Cour conclut que », « au demandeur », « the claimant », « wie er
    verlangt » after the sum claim nothing), or when it is for another head
    of damage, written before it or just after it (the loss of earnings, a
    salary or income, costs: « La perte de gain s'élève à 450 fr. par
    jour »; a quote's rate carries no basis, and would otherwise raise the
    reference below). A reduction still to be weighed (« sous réserve
    d'une éventuelle réduction », « avant adaptation »; « détention avant
    jugement » is the pre-trial detention) makes none: 6B_909/2015's « base
    de 100 fr. par jour … sous réserve de majorations pour les périodes de
    cellule forte et d'isolement » is a base rate. A specific award never
    counts, nor does a decision's total over its days that comes to one of
    its specific rates, which holds the reduction (research 62:
    ACPR/434/2014 set CHF 100 a day for 123 days and allowed 30, the
    claimant having no ties to Switzerland, CHF 3'690 in all; the range
    read CHF 4'110 – 27'400); a total coming to another rate counts (CHF
    14'000 for 140 days beside CHF 50 a day for that detention's
    conditions is a base rate of CHF 100). Each decision counts for its
    highest comparable rate, the base rate it starts from. A decision whose
    comparable award is specific, or below the floor below, counts for the
    base rate it states it started from (`content_rules._stated_base`), for
    that award's days: the highest of its base rates (a sum per day the
    reading gave as `other` on a basis of `SAME_RATE_BASES`, its context
    not specific: `content_rules.is_base_rate`, « taux journalier
    généralement admis par la Chambre ») and of the rates its verified
    quote and points write per day, at least half the reference and below
    it. G1: AARP/605/2013 allowed CHF 35 a day for 182 days and
    ACPR/434/2014 CHF 30 for 123 days to claimants living abroad, both from
    the chamber's CHF 100: each counts for CHF 100, and the range reads CHF
    13'700 – 27'400. A base rate
    below `LOW_RATE_FLOOR` (half) of the reference
    (`content_rules.reference_top`: the highest rate the decisions read
    state per day on a basis of the line's rate, not specific, or the
    line's rate when higher; CHF 200 in G1) never counts either: the case
    law read reduces the rate for several months down to half of it, and a
    lower one is the decision's own case, whatever the reading wrote of its
    context (research 64: CHF 61 a day for 197 days of a convicted
    person's excessive detention, beside CHF 100 a day for 263 days, gives
    CHF 13'700 – 27'400, not 8'345 – 27'400; research 50: CHF 75.50 a day
    awarded in 1987, against a line of CHF 150). The lowest remaining rate
    below the line's, not their median (the range spans what the courts
    awarded for a comparable duration), becomes the line's `low_rate`,
    cited to the decisions awarding it, the model's rate the top of the
    range; the calculation's `text` is written by the engine (« Tort moral :
    137 jours × CHF 100 – 200 [S3] [S5] [S9] = CHF 13'700 – 27'400. »), a
    sentence after the short answer's sentence giving the top says so
    (« Pour des durées comparables, la jurisprudence lue retient CHF 100
    par jour [S5] [S9] : le montant se situe ainsi dans une fourchette de
    CHF 13'700 – 27'400. ») and `warn.calculation_range_comparable` too;
    a scenario whose `amount_range` gives the top alone gives the range
    instead (« CHF 27'400 à titre indicatif » becomes « CHF 13'700 –
    27'400 à titre indicatif »; the figure with its « environ » and its
    « .-- »; a range of the model's own and a figure in another currency
    stay), so page 1 never shows CHF 13'700 – 27'400 beside a
    « Fourchette » of CHF 27'400 alone (G1 research 13, 22, 24 and 27;
    `content_rules._note_scenarios`). When the low end is a base rate the
    decisions state they start from, not a rate they awarded (they awarded
    their own claimant less for a comparable duration:
    `content_rules.awarded_below`), the `low_rate` carries `awarded`, what
    each of them awarded, and the memo says so instead of « la
    jurisprudence lue retient »: the calculation's `text` marks the rate
    (« 137 jours × CHF 100 [S6] [S7] (taux de base) – 200 [S2] »), the
    note after the short answer's sentence gives what was awarded (« Des
    décisions lues partent de CHF 100 par jour [S6]
    [S7], puis adaptent ce taux de base aux circonstances du cas (CHF 35
    [S6], CHF 30 [S7]) : pris comme hypothèse basse, il donne une
    fourchette de CHF 13'700 – 27'400. Les deux bornes sont des hypothèses
    de calcul, non une prévision de l'indemnité. ») and `warn.calculation_range_base`
    replaces `warn.calculation_range_comparable` (a lawyer's review of G1
    research 192 read the former note as a rate no decision awarded). A
    lower rate the model wrote itself is kept, unless it is below half the
    reference or the decisions read give it as a daily rate only specific
    to their case (`content_rules.low_rate_specific`): it is then left out
    (`warn.calculation_low_rate_specific`) and the comparable awards give
    the low end, if any (research 62's CHF 30 a day becomes CHF 100). It
    gives way, too, to a lower comparable award, so the low end does not
    hang on the rate the model happened to write: G1, research 70, took
    CHF 150 – 200 a day while 6B_909/2015, read, awards CHF 100 for 180
    days; the line, the calculation's `text`, the short answer and the
    scenarios then give CHF 13'700 – 27'400
    (`warn.calculation_range_lowered`), and the note after the short
    answer's sentence, which gives the range already, gives the rate alone
    (« Pour des durées comparables, la jurisprudence lue retient CHF 100
    par jour [S9]. »). A lower rate the engine replaced or left out is
    corrected in the prose too, in every text the totals are
    (`content_rules._rewrite_rates`): « soit CHF 180 à 200 par jour » becomes
    « soit CHF 100 à 200 par jour ». Only a sum per day changes; one a
    decision marked in the sentence holds is its own award (« la pratique
    descend à CHF 180 par jour [S4] ») and stays, unless the sentence gives
    the client's range. When a decision read, later than every one the lower
    rate rests on, says such a rate was held contrary to the law
    (`content_rules.rejected_rates`, on the decision's whole text, a denial
    or a party's argument aside: « déroger au montant de base de CHF 100.-
    issu de sa pratique, avait donc violé le droit fédéral »), the low end
    stays but carries `reserved` (those decisions), and the short answer and
    the calculation's `text` say so (« Réserve : la jurisprudence lue plus
    récente [S9] rapporte qu'un taux de CHF 100 par jour ainsi fixé a été
    jugé contraire au droit… », `warn.calculation_base_reserved`). A
    line's lower rate is always below its rate: one above it (CHF 250 once
    a rate of CHF 300 from a 10-day award gave way to the CHF 200 stated
    for a short detention) is left out too
    (`warn.calculation_low_rate_above`). An award above the model's rate
    adds nothing. A daily line left with no low end is a ceiling
    (`content_rules.ceiling_sources`) when the client's duration reaches
    `LONG_DURATION_DAYS` (60 days, several months), the line's rate is the
    reference (a decision read states it per day,
    `content_rules.stating_sources`, and none states a higher one: a rate
    only a total over its days gives, research 47's CHF 233.33, is none,
    and the note would name a rate its sources do not write), no award for
    as many days or more gives that rate or a base rate for a comparable
    duration, and a decision read says, in its verified quote or points,
    that the rate is reduced for a long duration, on a basis of the line's
    rate as above (one of its award bases is; a decision with no award
    basis counts; `content_rules._reduces_for`)
    (`content_rules.states_length_reduction`: « lorsque la durée de
    détention est de plusieurs mois, convient-il en règle générale de
    réduire le montant journalier », « dégressif », « degressiv »,
    « ridurre »…; `CalculationSources.length_reduction`); a reduction
    negated in its clause (« il n'y a pas lieu de réduire le montant
    journalier », « rechtfertigt sich nicht »; a negation in its reason,
    « dès lors que le caractère pénible de la détention ne s'accroît
    pas… », does not count) or bearing on the sentence, not on the rate or
    the compensation (« sa peine a été réduite »), is none: a decision
    saying the opposite is never cited for a ceiling, and a reduction
    missed only leaves the ceiling out. The note cites those decisions (at
    most two, the cited ones first), after a decision stating the rate when
    none of them does: its `text` ends with « CHF 27'400 avant réduction :
    lorsque la durée atteint plusieurs mois, la jurisprudence lue réduit en
    règle générale le taux de CHF 200 par jour [S3] [S9]. », the same sentence
    follows the short answer's sentence giving the figure (else ends the
    short answer), and `warn.calculation_ceiling` says so; a scenario
    whose `amount_range` gives the line's figure alone says so
    (`calculation.unreduced`: « CHF 27'400 » becomes « CHF 27'400 avant
    réduction »). The note never says « au plus »: the CHF 200 of a short
    detention is an order of magnitude the case law adjusts to the
    circumstances, down as a rule for several months, not a cap (a lawyer's
    review of the G1 dossier: « une extrapolation arithmétique d'un taux de
    référence, pas un plafond juridique démontré »); `ceiling` is the
    field's name only. With
    one line the calculation has `ceiling` `true` (absent otherwise; `low`
    and `high` stay one sum); with several, the bound is the line's, not
    the total's: the note names the line (« CHF 27'400 avant réduction pour
    « Tort moral » : … ») and the calculation has no `ceiling`. G1 research 65, 66
    and 68 gave CHF 27'400, 137 days at the CHF 200 of a short detention,
    with no award read for a comparable duration. In G1 research 48, 49 and
    53 the model took CHF 160, 150 and 200 a day from three different
    decisions while the decisions read awarded CHF 100 a day for 76 and for
    180 days. Where the model wrote no total or line figure, what its own
    quantities and rates make is the figure its prose is checked against;
  - a quantity must be a duration, never a bare number (a year, a salary, a
    sum of money, the day of a date). A single quantity (no
    `quantity_high`) comes from the client's case: a duration of the
    question, in figures or in words, singular included (« einem Monat »,
    « un mois », « un mese »; « einen Monatslohn von CHF 5'600 » is a
    salary, « auf das Ende eines Monats », « pour la fin d'un mois » a point
    in time, no duration), a half included (« 4,5 mois », « 4.5 Monate »,
    « quatre mois et demi », « 4 mois ½ », « 4½ Monate », « viereinhalb
    Monate », « 4 1/2 Monate », « quattro mesi e mezzo », « four and a half
    months » are 4.5 months; « un an et demi », « anderthalb Jahre », « ein
    halbes Jahr », « zweieinhalb Wochen » likewise), the span between two
    of its dates (`dates.question_dates`: « 15. März 2024 », « March 15,
    2024 », « 15.3.2024 », « 15.3.24 », « 15/3/2024 », « 2024-03-15 »; the
    start of a period takes from its end the month and year it leaves out,
    « du 1er au 30 avril 2024 », « vom 3.3. bis 17.3.2024 »; with their years when written, « du 15 novembre 2023 au
    30 mars 2024 » is 136 days, 137 counting both; without a year, the
    shortest span in a common or a leap year; a month is 28 to 31 days),
    months of the question read as days at 28 to 31 days a month, a half
    month counted the same way (4 months are 112 to 124 days, 4.5 months
    126 to 140: G1's 137 days are grounded, 120 days for « quatre mois et
    demi » are not), months followed by days or weeks added to them (« 4
    mois et 15 jours » is 127 to 139 days), a year as 365 days or 12 months
    (« un an et deux mois » is 421 to 428 days, 14 months), the parts of one
    duration never standing alone (neither 60 days nor two months); the
    forum's daily-rate round reads a duration in years only when the
    question gives no other (an age, « 30 ans », is no detention),
    and for months the rest of a
    month a date of the question leaves (« 28/31 » of March), alone or
    added to one of those durations (2 months + 28/31); or a duration that
    a statute the component itself cites sets for the client. That is the
    only duration of the unit the provision sets (« die Kündigungsfrist
    beträgt zwei Monate »), or, when it sets one per tier of years of
    service (art. 335c CO: one month in the first year, two from the second
    to the ninth, three after; art. 336c CO: 30, 90 or 180 days), the
    duration of the tier the question's years of service fall in, its tiers
    and durations paired in order (« im ersten Dienstjahr »,
    « de la deuxième à la neuvième année de service », « dal secondo al
    nono anno di servizio », « ab sechstem Dienstjahr », « nachher »,
    « ultérieurement », « in seguito »). The question gives the year with
    an ordinal (« im ersten Dienstjahr », « dans sa troisième année de
    service »: that year) or a number of years (« 8 Dienstjahre », « huit
    ans de service », « seit 8 Jahren angestellt », « employée depuis 8
    ans »: the year completed or the one begun, 8 or 9); « depuis » and
    « seit » count only next to a word of employment. Years on a tier's
    boundary (9: the ninth or the tenth), or none, pin no tier, and the
    line is not determined. Each end of a range (`quantity` with
    `quantity_high`) is grounded like a single quantity; the lower end may
    also be 0, and the upper end a maximum a statute the component cites
    writes (« höchstens sechs Monatslöhne », « jusqu'à », « fino a »…)
    only when the component's `label` or `basis` says it is a ceiling
    (« au plus », « höchstens », « al massimo », « max. »): 0 to 6 months
    under art. 337c al. 3 OR labelled « höchstens sechs Monatslöhne » is
    determined, the same range as an estimate is not. A range whose two
    ends are the same (274 to 274 days) is thus a single quantity. A line
    giving only its maximum (`quantity_high` with `quantity` null:
    « höchstens [Betrag zu beziffern] ») is a ceiling from 0: its
    `quantity` becomes 0 and its upper end is grounded as a ceiling, so
    « höchstens sechs Monatslöhne » at CHF 5'600 gives 0 to CHF 33'600;
    the writer is told to give 0, never null, for such a line.
    A decision's durations (its 274 days of detention, « zwei bis drei
    Monatslöhne ») are another person's: never the client's quantity nor
    an end of the client's range (137 to 274 days citing it is not
    determined), and only the line's own citations count: a source the
    calculation or another line cites grounds nothing in it. No
    duration is added to itself (274 days is not twice 137). The tolerance
    is absolute: one day, or 0.02 month. The facts the writer states
    (`facts.summary`) never ground a quantity, a rate or a protected
    figure: only the question and the verified sources do;
  - `low` and `high` are recomputed for every component.
  - a component counted in a base the question does not give (the salary,
    the rent, the income a head is a multiple of) names it in
    `base` (« salaire », « Lohn », « stipendio », « salary », as it follows the unit)
    and has `rate` `null`: the writer is told never to invent the base nor
    to leave the head out (research 220: a dismissal without the salary, the
    calculation left without lines and its reason saying « la durée et le
    taux »). `quantity` and `quantity_high` are then its multiples, in
    `unit` (`month`: months of salary), checked by
    `content_rules._check_multiples` on the component's own citations: each
    is a duration of the question or one a cited statute sets for the client
    (as a quantity above), or a multiple a cited decision gives
    (`CalculationSources.multiples`: the months of wages of the sums the
    reading verified as awarded, `months`, and the days or months its
    verified quote and points write next to a salary, income or rent word,
    « quatre mois de salaire », « sechs Monatslöhne », « due mensilità di
    stipendio », `content_rules.base_multiples`; « un délai de trois mois »
    is none); the lower end of a range may be 0 and its upper end a maximum
    a cited statute writes. The upper end is never above the highest maximum
    the cited statutes write (« ne peut dépasser le montant correspondant à
    six mois de salaire »): above it, it is lowered to it
    (`warn.calculation_multiple_capped`), and a range wholly above it is
    dropped. Not the lowest: an article often caps a special case lower than
    the rule (art. 336a CO: six months, two for one ground of dismissal), and
    which case is the client's the engine cannot tell (research 222 lowered a
    six-month line to two). A line giving only its maximum runs from 0 (« au plus 6 mois de
    salaire »). A multiple no source gives drops both ends (`quantity` and
    `quantity_high` `null`) and the reason is `calculation.no_multiple`; a
    decision the component does not cite grounds nothing. Such a line has
    no sum (`low` and `high` `null`). When every line with a sum is
    determined, those are the calculation's figures (`determined` true, its
    totals theirs) and the engine writes its `text`: their arithmetic, then
    `calculation.missing_base_more` (« S'y ajoutent, à chiffrer une fois
    connu le montant de base (salaire) : ») and one sentence per base line
    (research 222: a loss of income in months of an unknown income had made
    moral damages of CHF 13'700 - 27'400 undetermined). When there is no
    line with a sum, the calculation is undetermined with the reason
    `calculation.missing_base` (« la question ne donne pas le montant de base
    (salaire) sur lequel il se calcule »), unless an earlier line gives
    another reason; the calculation's `text` is that statement followed by
    one sentence per line with its multiples (`calculation.multiple_line`:
    « Indemnité pour congé abusif : 2 à 4 mois de salaire [S3] [L1]. »). Its
    determined lines keep their figures. A
    component with a `rate` has `base` `""`. `missing_bases` lists the bases
    of those lines, then those the writer names without any line (it gives
    `missing_bases` when it can give no component: the reason is then
    `calculation.missing_base` naming them, not `calculation.incomplete`,
    which stays for a calculation with neither). Each base no question of
    `to_complete` or `facts.missing_facts` asks for yet (a word of four
    letters or more of the base, by its first five letters) is asked for:
    `calculation.base_question` (« Montant de base du calcul : salaire ? »)
    in a new theme `calculation.base_theme` (« Chiffrage », its `stakes` the
    lines' labels), or among the last theme's questions when there are six
    themes, and in `facts.missing_facts`. Renderers write such a line « 2 –
    4 mois de salaire » (`baseMultiple` in `memo-labels.json`). Such a line
    also carries `practice`, what the decisions read awarded on its legal
    basis (`content_rules.practice_range`): the amounts the reading kept as
    awarded with a number of months and a stated basis whose articles are
    all among the line's (an award on art. 337c CO is no practice for a line
    on art. 336a CO; one with no basis never counts), each decision once at
    its highest award, at least two decisions (`PRACTICE_MIN`). It holds
    `low`, `high`, `median` (three decisions or more, else `null`),
    `decisions`, `citations` (lowest award first) and `forum`, the same for
    the forum canton's courts alone with their `canton`, or `null`. It is
    what courts gave other claimants, never the line's own multiples. The
    engine adds a sentence after the line (`calculation.practice`: « Les
    décisions lues sur la même base ont alloué 1 à 6 mois de salaire,
    médiane 4 (3 décisions : [S2] [S7] [S3]) ; devant les tribunaux du
    canton (GE) : 6 mois [S3]. ») and its decisions to the calculation's
    `citations`; renderers add it to the line's cell (« 2 – 4 mois de
    salaire (pratique des décisions lues : 1 – 6 mois, médiane 4 ; GE : 6
    mois) », `basePractice`, `practiceMedian`, `practiceForum`) and its
    decisions to the line's sources. Absent (or `null`) when fewer than two
    decisions qualify. `[]` and no
    `base` in older memos.

  When every component is determined, they are summed. Where the model's
  totals or a line's figures differ, the recomputed ones replace them, a
  warning says so, and a figure the model got wrong is written as
  recomputed where it stands, only where it is exactly the model's figure
  (no rounding, no window): a single sum equal to a wrong figure, or a
  range whose two ends are the wrong pair (« entre CHF 20'000 et 30'000 »,
  « CHF 20'000 – 30'000 », « de … à », « zwischen … und », « X bis Y »,
  « tra … e », « da … a »), both ends then rewritten and the words around
  them kept; a range recomputed to a single sum loses its second end,
  a currency written between the ends staying, and its opening reads as
  one sum's, by the verb before it: « se situe / estimé / s'élève entre »
  → « à », « est compris entre », a noun or « est » before « entre » →
  « de », « va de » / « vont de » → « s'élève à » / « s'élèvent à », a
  transitive verb (« obtenir », « atteindre », « représenter »,
  « compter », « espérer », « allouera vraisemblablement entre ») or the
  start of a clause drops it, a verb of obtaining before « de X à Y »
  (« obtenir de », « recevoir de ») and « De X à Y » at the start of a
  clause drop « de », « une indemnité de X à Y » keeps « de »; « liegt
  zwischen » and « zwischen … liegen » → « bei », « zwischen …
  geschätzt » → « auf », « sich zwischen … bewegen » → « sich um »,
  « beträgt zwischen », « dürfte zwischen … betragen », « kann zwischen
  … verlangt werden », « mit zwischen », « zwischen … fordern » and
  « Von X bis Y » at the start of a clause drop it, a noun before
  « zwischen » → « von », « von X bis Y » keeps « von », « reicht von »
  → « beträgt »; « è tra » and a noun before « tra » → « di », « stimata
  tra » → « in », « si aggira tra » → « si aggira intorno a », « si
  situa tra » and « va(nno) da » → « ammonta(no) a », « raggiungere
  tra », « ottenere da » and « Da X a Y » at the start of a clause drop
  it, « da X a Y » after a noun → « di »; a sum then opening a sentence
  takes a capital (« Fr. 27'400 possono … »); « lies between », « ranges
  from » → « amounts to », « is between » → « is », a noun before
  « between » → « of ». A
  range with one wrong end, a figure that would map to two values, or a
  wrong figure equal to a right one elsewhere or to a rate is left as
  written and reported.

  When a component fails, `determined` is false, `reason` says why,
  `low`/`high` are `null`, and `text` becomes « Montant non déterminé : »
  with the reason. A determined component keeps its figure, and a figure
  the model got wrong for it (« Lohnersatz CHF 11'000 » for 2 × 5'600) is
  written as recomputed and reported, as above; the figures left without
  ground are the model's totals (as written and as its lines' products
  make them) and each failing component's `low`, `high` and quantity ×
  rate, rates and determined figures excepted. Each of them is replaced by
  « [montant à chiffrer] » (« [Betrag zu beziffern] », « [importo da
  quantificare] ») only where it is written exactly, or rounded after an
  approximation word (« environ », « rund », « circa », « about »…), the
  rounding being to the figure's last non-zero place (« environ CHF
  27'000 » rounds 27'400, « environ CHF 30'000 » does not); the
  approximation word goes with it (the elided « d' » of « d'environ »
  stays). A threshold is no approximation (« plus de », « über », « mehr
  als », « oltre », « over »): « Streitwert über CHF 30'000 » is left, and
  « Klage über CHF 28'000 » becomes « Klage über [Betrag zu beziffern] ».
  A range goes as a whole, its opening word included, and a « .-- », « .– »
  or « .- » after a figure goes with it. The short answer then ends with
  the statement.

  Both rewrites cover these fields and no other: `short_answer`; in
  `assessment`, each scenario's `outcome` and `amount_range`,
  `chances.reason`, `confidence.reason`, and `next_action`'s `action` and
  `deadline`; each of `next_steps`' `action`, `deadline`, `trigger` and
  `authority`; each of `risks` and of `conclusions`; each issue's
  `analysis` and `conclusion`; the `text` of each of `arguments`; each
  entry of every `court_preparation` list and of each `to_complete`
  theme's `questions` and `documents`; `draft.outline`;
  `amounts.summary`; the `value` of each of `amounts.items`
  whose label is not a claim, costs or another kind (read like a
  comparable's `kind`, below); and, for a recomputed figure, the
  calculation's `text`. A figure is never rewritten nor blanked when it is
  protected:
  - it stands in a quotation (« … », „…“, “…”, "…"): a source's own words,
    not reported;
  - it equals a sum of the question (a salary included): the client's own
    figures;
  - its clause tells a past award whose subject is not the client (« la
    Chambre pénale de recours a alloué CHF 14'000 », « das Obergericht hat
    … zugesprochen », « il Tribunale ha riconosciuto … », « the court
    awarded … »; « vous avez été alloué », « your client was awarded » and
    a future or a modal, « devrait allouer », « may be awarded », are the
    client's);
  - it equals a sum a source its sentence speaks of holds: a decision's
    verified quote and points and the sums the reading found it awarded
    or claimed, never any other number of its text; a statute's text only
    when the statute's marker stands in the figure's sentence (art. 243
    CPC's « 30 000 francs » protects nowhere else). A sentence speaks of
    the decisions it cites (the markers of the figure's clause, between
    the semicolons or colons around it, else of its sentence, else the
    decisions the item cites) when it names a retrieved decision, with or
    without its marker (« Dans l'ACPR/9001/2099 … »), or points at one
    (« cet arrêt », « cette décision », « dieser Entscheid », « questa
    sentenza », « that judgment »); a sum given for another duration than
    the client's (« CHF 14'000 pour 70 jours », « für 70 Tage », « per 70
    giorni », not a year) speaks of those and of any decision holding it;
    a clause, or the label a colon puts before it, telling what a case held
    without naming it, its clause not naming the client, speaks of the
    decisions it cites: a comparable (« Comparable : », « Cas de référence
    : », « dans un cas proche », « Vergleichsfall: », « Caso analogo: »,
    « in a similar case »; « comparable » and « précédent » as nouns only),
    case law as the subject (« la jurisprudence genevoise retient »), or an
    award in the passive or inverted (« a été jugée adéquate », « a été
    retenu », « Zugesprochen wurden », « wurde als angemessen erachtet »,
    « è stata ritenuta »); a bare place (« Genève : CHF 14'000 [S1] ») is
    not one, since the client's estimate for the forum reads the same;
    any other sentence speaks of its statutes only: « l'indemnité se situe
    entre CHF 15'000 et CHF 27'400 [S4] » is the client's estimate even
    when S4 awarded CHF 15'000;
  - when the calculation is determined, every source it cites (as above) is
    a decision the calculation does not rest on, unless it is a range one
    end of which the calculation gives (the client's estimate, which then
    follows the calculation);
  - when the calculation is determined, its clause states a claim with a
    finite verb (« la cliente réclame CHF 30'000 », « verlangt »,
    « chiede »); the infinitive of an action (« Réclamer CHF 27'400 », « …
    geltend zu machen ») and the noun (« Déposer une demande en paiement
    de … », « la demande est fondée ») are the memo's own figure. A
    passive claim (« peut être réclamée », « können … verlangt werden »,
    « si chiede », « can be claimed ») is the client's only when its
    clause names the client (« par la cliente », « von Ihrer
    Mandantin »); otherwise it is the memo's own figure;
  - it is in another currency (an EUR sum in a CHF calculation).

  An undetermined calculation's figure is protected by a quotation, a sum
  of the question, a past award or a source its sentence speaks of, never
  by a marker alone: a decision's own award that the model took for the
  client's (CHF 54'800 for its 274 days) leaves page 1 even in a sentence
  citing that decision. A wrong figure equal to a sum a decision awarded
  or claimed, corrected or blanked where it is the client's and kept where
  its sentence speaks of the decision, gives the warning « CHF 14'000 est
  à la fois le chiffre écrit pour le client et une somme allouée ou
  réclamée dans une décision citée … » (`warn.calculation_figure_is_award`)
  so the lawyer checks each mention.

  A range with a protected end stays whole. A figure the calculation does
  not confirm and that stays for one of these reasons gives the warning
  « Montant … laissé tel qu'écrit, non confirmé par le calcul. »
  (`warn.calculation_figure_kept`), counted in `verification.unverified`,
  and so does a wrong figure that could not be rewritten safely. Page 1 and
  the conclusions never state an undetermined figure of the calculation
  other than a sum of the question, nor a determined line's figure the
  model got wrong unless it is protected (and then reported), in an
  undetermined calculation too. A determined calculation's figures, and a
  determined line's figures in an undetermined one, count as grounded
  wherever the memo repeats them. For a calculation whose first component
  is in days, `days`, `rate` and `low_rate` repeat it at the top level for
  renderers that only know a single line. `ceiling` (`true`, else absent)
  says the calculation's one sum is an upper bound, the rate being reduced
  for a long duration (above), set only when the calculation has one line;
  the note saying so is in its `text`. The engine's own `ceiling` on a
  component is never kept, in an undetermined calculation either.
  `interest` states, head of claim by head of claim (« ; » between them:
  moral damages, economic loss, default interest), the rate and the date
  it runs from, and that it must be requested: the lawyer's review of the
  G1 draft found one interest for every head. When the question is not about money there is no
  `calculation`.
- `amounts.comparables[].basis` and `case_law[].amounts[].basis`: the one
  provision under which the court awarded the sum, as the excerpts cite
  it; when the decision discusses several (art. 429 al. 1 let. c and
  art. 431 al. 2 CPP), the reader gives the one applied to that sum,
  never two joined (the lawyer's review of the G1 dossier of 12 December
  2026: a decision's CHF 60 a day for excessive detention, art. 431 al. 2
  CPP, showed both provisions in the comparables table). A sum whose
  context compensates a detention beyond the sentence (« détention
  excessive », « surdétention », « Überhaft », « detenzione eccessiva »,
  not negated) read on art. 429 CPP (al. 1, let. c) alone becomes art. 431
  al. 2 CPP when the decision cites art. 431
  (`reading.excess_detention_basis`): its rate then never sets an
  unjustified detention's line. Memos stored with both provisions keep
  them, keyed together (`quantum.basis_key`: « CPP 429 1 c + CPP 431 2 »).
- `amounts.comparables[].kind` and `case_law[].amounts[].kind`: what the sum
  is, as the reading stage classified it — `awarded` (allowed, fixed or
  confirmed by the court; a sum a lower authority awarded and the court
  upheld, the appeal dismissed, even when a party asked for its
  confirmation), `claimed` (asked by a party and not awarded),
  `costs` (court costs, party costs, fees, VAT) or `other` (penalties and
  restitutions: day-fines and their daily rate, fines, restitution or
  confiscation, sums in another head of claim; and the base daily rate a
  court says it starts from before adapting it to the case, « montant
  généralement admis », when it awarded another rate: the range reads it
  as that decision's base rate, `content_rules.is_base_rate`). The first term of the
  sum's context decides, whatever the reader said: the costs of a
  proceeding (« frais de procédure », « dépens », « Gerichtskosten »,
  « Verfahrenskosten », « Parteikosten », « Anwaltskosten », « Kosten des
  Verfahrens », « Kosten » alone, « Parteientschädigung », « Gebühr »,
  « spese processuali », « ripetibili », « TVA », « MWST »…) make it
  `costs`, but not a head of damage (« frais médicaux »,
  « Medikamentenkosten », « Heilungskosten », « Umschulungskosten »,
  « Kosten der Heilbehandlung », « Kosten für die Ersatzwohnung »,
  « Lebenshaltungskosten »), and costs in a context citing art. 429 CPP
  (an acquitted person's defence costs, « Verteidigungskosten (Art. 429
  Abs. 1 lit. a StPO) », « frais de défense (art. 429 al. 1 let. a CPP) »)
  keep the reader's kind; a penalty or a restitution (« jours-amende »,
  « peine pécuniaire », « Tagessatz », « Geldstrafe », « Busse »,
  « Rückerstattung », « Einziehung », « multa »…) make it `other`; an
  award head first (« indemnité pour frais de défense », « Entschädigung »,
  « Genugtuung », « salaire »…) keeps the reader's kind, unless it names
  the costs of a proceeding (« indemnité de procédure », « indemnité à
  titre de dépens », « Entschädigung für das bundesgerichtliche
  Verfahren », « indennità per ripetibili »: `costs`; « Entschädigung für
  das eingestellte Strafverfahren » is an award; « dépens » counts as a
  whole word only, so « Indemnité pour les dépenses de défense » stays an
  award). A context citing art. 429 CPP keeps the reader's kind (`awarded`
  when it gave none) before any qualifier is weighed (« indemnité à titre
  de dépens (art. 429 al. 1 let. a CPP) » is the acquitted person's
  award, not costs). A negated term does not
  count, nor does a clause saying who bears the costs before the sum's own
  clause (« die Kosten des Verfahrens trägt der Staat; Genugtuung … »). So
  « Genugtuung …, reduziert wegen tieferer Lebenshaltungskosten »,
  « Entschädigung …; Busse nicht ausgesprochen » and « fine del periodo di
  disdetta » stay `awarded`. An amount the decision
  does not write is dropped; a reader that split a number grouped with a
  space (`795` out of « 69 795 fr. ») gets the whole number back only when
  the text writes that number with that last group, never for a daily rate.
  A court often reaches its award in steps, and a daily rate it lowered
  before awarding a total is no award (`quantum.calculation_steps`):
  AARP/167/2024 lowers CHF 200 a day to 120 for a long detention, halves it
  to 60 and awards « CHF 25'500.- (425 x CHF 60.-) ». When a decision
  awards a total for a number of days, the rate that total implies is the
  award; a daily rate the reader gave as `awarded` that no such total
  implies (within CHF 0.50) becomes `other` when a total stating a basis
  covers it: its articles are among the total's (or it states none) and
  its days are the total's (or it states none). Rates for parts of the
  period (200 fr. for 30 days, 100 fr. for 60 days, 12'000 fr. for the 90)
  keep their kind. The reading stage classifies so, and memos stored
  before are served so by the detail endpoint
  (`quantum.memo_without_calculation_steps`) and exported so by the Word
  and PDF files, without changing what is stored. Only
  `awarded` rows feed the daily-rate statistics of the writing brief and the
  calculation's rates; the others stay in the table with their kind.
  Comparables also carry the decision's `canton` and are ordered awarded
  first, the forum canton's first among them. In the writing brief an
  award of another canton than the forum (not « CH ») says « ANOTHER
  CANTON than the forum (GE): never present it as the forum's practice »,
  one whose decision applied a former law (`former_law`) « FORMER LAW: say
  so wherever you rely on it », and, with more than one group of rates,
  the brief says that each basis is its own (an excess detention, art. 431
  al. 2 CPP, is no unjustified detention, art. 429 al. 1 let. c CPP). An
  amount may be `per_month`
  (a monthly salary), and `months` gives the months of wages a sum amounts
  to when the decision writes it (« indemnité de deux mois de salaire »,
  « vier Monatslöhne »; the reader is asked for it, and the number must be
  in the decision's text), so an indemnity under art. 337c al. 3 CO is
  compared in months of salary, not in francs. `days` (the days a sum
  compensates) is kept when the decision writes that number of days,
  « one » included (« pour un jour », « für einen Tag », « un giorno »;
  not « eines Tages »), or a period as two dates giving it, both ends
  counted or not (« du 10 au 20 août 2012 »: 10 or 11, « vom 3. März bis
  2. April 2021 », « dal 1° al 5 giugno 2020 », « du 10.08.2012 au
  20.08.2012 »; a date without a year is read in a common and a leap
  year); other days are dropped with a warning (« Nombre de jours (5)
  indiqué pour le montant CHF 200 … introuvable »).
- A decision's text is read with its thousands separators written as
  apostrophes (`text.plain_separators`): « Fr. 12‘000.-- », with an opening
  quotation mark, is 12 000. In a sample of 150 decisions per source, 60
  sources of 119 hold such sums (72 decisions of 150 in the Solothurn
  insurance court, 70 in the Schwyz cantonal court); they were taken for
  invented and dropped (SK.2017.35: nine correct sums). A sum of 1 000 or more
  counts without a currency when the text writes the number with its
  separators (« 2'100 + 1'207 »), and a currency goes with the number it
  precedes: « da marzo 2018 di fr. 5558.05 » is not a sum of 2018.
- The marks of a decision's pages are written as spaces before it is read
  (`lr_research.page_breaks`, same length, so positions hold): the running
  header of a published decision (« BGE 122 II 433 S. 436 »), « - 11 - »,
  « Seite 2 von 8 » with the docket repeated above, « 2/9 », bare numbers that
  count the pages. Quotations and sums across two pages were dropped as
  invented. Every published decision of a sample of 40 held such marks, as did
  those of the Federal Administrative Court and the Zurich court of appeal; no
  heading was lost in 18 sources.
- `case_law[].facts`: the facts of the decision that make it comparable or
  not (the length of the detention, the outcome of the proceedings, the
  salary and seniority, the misconduct alleged), written by the reader in the
  memo's language; `""` when it could not tell.
- `case_law[].former_law_note`: when `former_law` is true, the provision
  that changed and when (« art. 429 CPP, modifié le 1.1.2024 »). The reader
  must name the provision, in any notation of a former version (« aArt.
  429 StPO », « Art. 429 aStPO », « art. 429 aCPP », « vCPP »: read as the
  current act and article). When the planner found changes of the law,
  the reader's provision must be one of them, compared as parsed
  references (same act and same article: « art. 431 al. 1 CPP » is not
  « art. 429 al. 1 CPP », « art. 429 CP » is not the CPP): one of the
  provisions a change lists, with the planner's date, or any article of
  the act of a change that lists none (a change of the CPP listing no
  article flags no CO provision). Otherwise the provision did not change
  and the flag is cleared (`former_law` false, note `""`): the decision is
  not marked former law because it is old. Without any change found, the
  reader's flag stands with its own date. The decision's date never clears
  the flag: under transitional law (art. 453 CPP) a court may apply the
  former version after the change.
- `procedure[].trigger`, `procedure[].authority`: as for `next_steps`.
- `next_steps[].deadline_short`, `procedure[].deadline_short`: the time
  limit alone, in at most six words (« 10 jours », « 30 jours dès la
  notification », « délai fixé par l'autorité »), for the note's tables;
  `""` when the step has none. The engine keeps it only when every number
  and duration it writes is in the step's `deadline` once that is checked,
  else sets it to `""`; a renderer then shows `deadline`.
- `facts.established`: the facts the question itself states, at most
  five, in its words, without computation or legal qualification (« La
  cliente a fait 4,5 mois de détention préventive à Genève. »). A
  lawyer's review of the G1 dossier asked to keep what is legally
  possible, what the file establishes and what remains to be proven
  apart. The verifier (`verifying.check_established`) keeps a fact only
  when every number it writes is in the question (« 4,5 » and « 4.5 »
  alike, « 4'500 » one number) and at least a third of its words of four
  letters or more are, accents and case aside, in any form: two words
  sharing their first six letters are one (« prostitution » for «
  prostituée »), and the words naming the client (« la cliente ») do not
  count. It drops the others with
  `warn.established_dropped` (« 137 jours », computed from « 4,5 mois »,
  is an assumption). That warning is no removal: the fact may stand
  elsewhere, only its label goes, so page 1's verification line does not
  count it. `[]` in older memos.
- `to_complete`: what the lawyer must still obtain, by theme, at most six:
  `[{"theme", "stakes", "questions": [...], "documents": [...]}]`
  (« Détention », for « tort moral et imputation » : the exact dates; the
  detention orders and release decisions), each question asked and each
  document listed once; `stakes` is the claim or point the theme decides
  (`""` in older memos). When the writer gives it,
  `facts.missing_facts` is every question and `court_preparation.evidence`
  every document, in its order, so the full dossier and older renderers
  show the same lists; the figure rewrites cover its texts like those
  lists'. `[]` in older memos: renderers then show `facts.missing_facts`
  and `court_preparation.evidence`.
- `conclusions`: the prayers for relief to file, at most five, without list
  numbers: one per head of claim, its figure reserved (« chiffrage
  réservé », the calculation being a working basis and never the main
  prayer), each with its interest and the date it runs from; when different
  legal bases govern different periods, one prayer per basis and period,
  never two for the same harm over the same period. They replace `draft` (title and outline),
  which v2 memos no longer have; a stored `draft` stays readable.

The writer's optional v2 fields are read tolerantly: one next step given as an
object or a sentence instead of a list is kept as a one-step list, conclusions
given as an object (`{"1": "…"}`) or a sentence become a list, one
`assessment.scenarios` entry given as an object is kept as a one-scenario
list and scenarios given as anything else that is not a list (`"A"`) give
none, and anything else is dropped; a malformed optional field never fails
the memo.
- `case_law[].outcome`: the decision's outcome in the memo's language, from
  its operative part (« recours partiellement admis », « Beschwerde
  abgewiesen »), `""` when the reader could not tell.
- `case_law[].cited_in_body`: computed by the engine — the decision is cited
  in the memo's text (short answer, assessment, next steps, issues, amounts,
  arguments, procedure, risks, conclusions), so a renderer can show the
  cited decisions first and the others in a compact table.

The engine also enforces these content rules deterministically:

- at most three `assessment.scenarios` (open facts that decide the answer
  only: a fact the question states is not branched on) and at most four
  `issues`: the planner's extra issues are folded into the fourth (their
  provisions and searches are kept);
- one stance per decision: a decision the reader found `favourable` or
  `adverse` and cited both in `arguments.for` and in `arguments.against`
  gives a warning (« … est cité à la fois pour et contre le client :
  vérifier les deux arguments. »). Nothing is deleted: a decision may
  support one point and defeat another, a sentence citing it often cites
  other decisions too, and a `mixed` or `neutral` decision may stand on
  both sides;
- `facts.missing_facts` absorbs the writer's
  `court_preparation.client_questions` (deduplicated), and
  `court_preparation.evidence` its `checklist`;
- `gaps` are in lawyer language, never a source key or an issue id: an
  issue without decisions is named by its question; the courts whose search
  found nothing are not listed (`search_trace.sources_without_results` keeps
  them); the engine's gap on cantonal law is left out when the writer
  already stated one; when the question names a forum canton and no
  decision of its courts was read, a gap says so;
- a `risks` entry's English label for its remedy (« Mitigation: ») is
  written in the memo's language (« Pour y parer : », « Gegenmassnahme: »,
  « Per ovviare: »): research 63 ended every risk of a French memo with it;
- an issue id (« I3 ») in the writer's texts or in the reader's texts about
  a decision is replaced by the issue's question;
- a deadline without its `trigger` gets « point de départ à confirmer »
  (in the memo language), unless it sets no time limit: without a figure,
  « sans attendre », « umgehend handeln » or « keine konkrete Frist » joins
  the step's action (its details for a procedure step) and the deadline is
  left empty;
- where no decision backs it (an issue without decisions, a memo without
  any), a sentence that says what the courts hold is removed unless it
  carries a decision's marker (`[S#]`; a statute's `[L#]` alone does not
  keep it): « jurisprudence » or « ATF »; a court, a judge or the courts
  in general (« le Tribunal fédéral », « les tribunaux », « les
  juridictions », « die Gerichte », « die kantonalen Instanzen », « der
  Richter », « i giudici ») as the subject of a holding verb (« alloue »,
  « accorde », « admet », « réduit », « fixe », « spricht … zu »,
  « gewährt », « reduziert », « setzen … fest », « gehen … aus »,
  « billigen … zu », « erachten », « riconosce », « riduce »,
  « dimezzano », « stabiliscono », « assegnano », « calcolano »…) that holds
  something: as a habit (« en règle générale », « habituellement »,
  « régulièrement », « in der Regel », « praxisgemäss », « di regola »), a
  standard or a sum (a daily rate, a share, a percentage, a sum of money
  none of the memo's statutes writes), or with the Federal Court, the
  European Court or the courts in general as its subject; a rule ascribed
  to a court (« selon le Tribunal fédéral », « selon les tribunaux »,
  « comme le fait régulièrement le Tribunal fédéral », « wie das
  Bundesgericht festhält »). A sentence saying what a statute provides is
  a rule, not a holding: a judge or a court doing what the statute lets it
  do (« le juge fixe librement le montant de l'indemnité (art. 337c al. 3
  CO) [L2] », « le tribunal fixe les dépens selon le tarif cantonal », « la
  Cour accorde … une satisfaction équitable (art. 41 CEDH) »), a court
  applying the law (« examine librement l'application du droit fédéral
  (art. 95 LTF) », « applica d'ufficio il diritto »), a court in
  a condition (« si le Tribunal fédéral admet le recours, il statue … »)
  or with a modal (« le juge peut l'estimer équitablement », « est tenu
  d'allouer »; a modal with a habit, « peut allouer …, comme le fait
  régulièrement le Tribunal fédéral », is a holding), and a court granting
  a time limit. A ruling in the client's own case is a fact (« le Tribunal
  de police vous a alloué CHF 5'000 », « das Arbeitsgericht hat Ihrem
  Mandanten CHF 11'200 zugesprochen », « il Pretore ha riconosciuto al
  cliente … », « la Chambre pénale d'appel a confirmé … l'indemnité …
  allouée à votre mandante »: a past ruling naming the client before the
  next semicolon or colon), and so is a ruling told in the past by a court
  below the case-law courts (« le Tribunal des prud'hommes a retenu un
  salaire mensuel de CHF 5'600 »). A sentence kept for these reasons does
  not lower the issue's confidence. Any other sentence naming a court or
  case law is removed too, except when it carries a citation marker, when
  it names the client (« Das Obergericht reduzierte die Genugtuung Ihres
  Klienten »), when it cites an article of an act of procedure (CPP, CPC,
  LTF, PA, LTAF, a cantonal LPA, LOJ, VRG or GOG…: « le Tribunal cantonal
  est compétent (art. 429 al. 2 CPP) »), or when a statute backs it (cited
  in the sentence or by its unit) and it speaks of procedure, competence
  or time limits (« recours », « délai », « compétent », « recevable »,
  « Frist », « Klagefrist », « zuständig », « innert », « entro »…).
  Citing an article does not make a holding procedural;
- `assessment.confidence` is counted as described above;
- every statute article the memo does not cite is dropped, whoever found
  it, but for the forum's procedural articles (below);
- the procedure steps the listed articles govern are stated
  (`lr_research.memo.state_required_steps`, below).

The planning stage also requests the forum's procedural provisions,
whatever the planner listed (`lr_research.procedure.add_procedural_bases`):
when the plan cites the compensation articles of the CPP (art. 429-436),
art. 318, 393, 396, 399, 89 (no court holidays) and 429-431 CPP and art. 100
and 46 LTF (court holidays) are added, art. 426 and 442 CPP (costs charged
to the accused, which in principle exclude compensation, and their set-off
against it: research 53 named neither), and art. 220 CPP (when detention
begins and ends) when the plan speaks of detention; when it cites the employment contract
(art. 319-362 CO) and the facts of the plan (as stated in the question) or
its issues raise an employment claim
(a dismissal, unpaid wages, overtime, a work certificate, a bonus:
« licenciement », « congé abusif », « salaires impayés », « Kündigung »,
« fristlos entlassen », « Lohnforderung », « Überstunden », « licenziamento »,
« disdetta », « salari arretrati », « dismissal », « unpaid wages »…), or
the planner itself lists two articles of it other than art. 324a and 328b
CO (which a liability case cites for a victim's lost wages), art. 113, 114,
209, 243 and 145 CPC, art. 128, 339 and 341 CO and art. 74 and 46 LTF are
added, and art. 336b CO (the objection to a dismissal) only when those
facts or issues speak of a dismissal (G8, a fall on icy stairs
whose planner listed art. 324a CO for the victim's wages, got art. 336b
CO and « Einsprache gegen die Kündigung »; « congé maternité », « dismissal
of the appeal » and « Haftentlassung » are no dismissal); each article
the plan does not list already, named in the memo's language (« Art. 243
ZPO ») with a reason in that language as its relevance. They go to the
issue about procedure (or the last one), are retrieved like the planner's
own and are kept first, on top of the cap of 28 (added after the planner's
references of that issue, they lost every turn: research 33 gave no time
limit for the appeal). Every article the engine requests
(`PlannedBasis.requested`) takes no place of the planner's: the cap grows by
their number whoever listed them, the engine or the planner, so the
planner's other references always share 28 places, as before any article
was requested. Research 64 lost art. 430 and 431 CPP when the planner's
own art. 393, 426 and 442 CPP, requested, were moved ahead into its places;
growing the cap by the added articles only still lost art. 430 CPP, and
art. 431 CPP, in about 4 % of 2,000 simulated G1 plans each. A requested
article that is not in the statute index gives no warning and takes no
place. A G1 brief then carries about 44 statutes instead of 28: 16 more
articles of 2,000 characters add some 36,000 characters, and with the 18
decisions a research can read (12, 4 chained and 2 authority reads) the
brief keeps its first detail level with 128,000 tokens (162,000 of 352,500
characters, `test_writing_budget`); the memo lists only the articles it
cites and the procedural ones.

Every plan also gets the procedure of its branch of law
(`procedure.FAMILIES`, `procedure.plan_families`): the RS number of each
federal act the planner cites names its branch (2xx civil, 281 debt
enforcement, 31x/32x criminal, 83x social insurance, any other
administrative; the Constitution, the LTF and the conventions name none),
the branch most of them belong to wins, and debt enforcement is added
beside it when the planner cites the LP. Private law relied on by public
staff (« LPers », « fonctionnaire ») is administrative. Civil: art. 62
(lis pendens), 197, 209, 308, 311, 319, 321 and 145 CPC, art. 72, 74, 100
and 46 LTF; debt enforcement: art. 17, 56, 74, 80 and 82 LP, art. 251, 319
and 321 CPC, art. 72 and 100 LTF; criminal: art. 382, 393, 396, 398, 399
and 89 CPP, art. 78, 100 and 46 LTF; social insurance: art. 52, 56, 60 and
38 LPGA, art. 82, 100 and 46 LTF; administrative: art. 44, 48, 50 and 22a
PA, art. 82, 86, 89, 100 and 46 LTF, or only the LTF when the forum is a
canton (its own law governs the appeal: the time limit, the authority and the
suspensive effect are then searched in the canton's general act of
administrative procedure, `procedure.forum_act_queries`,
`statutes._forum_act_articles`: up to 2 articles for each, of the act whose
title says so in every canton, « Verwaltungsrechtspflegegesetz », « Loi sur la
procédure administrative »; before, a Zurich permit case got only § 53 VRG,
« für die Beschwerdefrist gilt § 22 sinngemäss », and the memo left the time
limit open). They are requested like the
area supplements' articles, after them, and each family's competent court
is searched in the forum canton's law. Before, a lease, a debt, a social
insurance or a permit got no remedy at all.

The same employment claims also get their remedies: art. 308, 311, 319 and
321 CPC (appeal or objection, and their time limits) and art. 100 LTF
(research 217, a dismissal after a burn-out, gave neither the cantonal
remedy nor its time limit). And whatever the area, the forum canton's
competent court is searched (`procedure.forum_court_queries`,
`statutes._forum_court_articles`): each matching supplement names its
courts in words (« compétence tribunal des prud'hommes litiges découlant du
contrat de travail appels », « Zuständigkeit Arbeitsgericht … »), otherwise the query is the
procedure issue's question; each query is searched in the canton's law
(`canton` set) in every language of the forum, and up to 3 articles whose
heading or opening speaks of competence (« compétence », « connaît »,
« zuständig », « beurteilt »), that name a court (`_COURT_RE`: « autorité
compétente » is also the Conseil d'Etat) and the query's area are kept for
the procedure issue, requested like the procedural articles (on top of the
cap). The area is what is left of the query without the court words
(`statutes._COURT_WORDS`: « compétence », « tribunal », « litiges »,
« recours » …); an article is kept when it holds at least a third of those
words (`FORUM_COURT_AREA_SHARE`, by their first five letters), the act's title
included (« Loi sur la juridiction en matière de bail »): for a claim
under an employment contract, the tenancy court's competence (« litiges
relatifs au contrat de bail ») shares only « contrat » and is left out,
the appeals chamber naming « prud'hommes » is kept. Research 217 wrote
« autorité compétente à déterminer »: the planner had listed no Geneva act
and the searches kept only the acts it listed.

The bases an issue's own queries name come first under both caps
(`planning.KEEP_QUERIED_BASES`, `lr_research.mentions`): the plan keeps at
most `MAX_BASES_PER_ISSUE` (12) bases per issue, the queried ones first and
the others in the model's order, each kept in its place; at the statutes
stage each issue's queried references take the turns before its others
(each group's acts taking turns). The G4 plans listed art. 321 al. 2 CPC,
the appeal's deadline, thirteenth and searched « 321 CPC délai recours »:
the cap cut it, and it was missing from all four memos. Both warnings name
what they left out, at most eight (`MAX_NAMED_CUTS`) then the count of the
rest: « Dispositions proposées limitées à 12 par question ; non retenues :
art. 13 CO, art. 14 CO. », « Dispositions légales limitées aux 28 plus
pertinentes sur 31 trouvées ; non retenues : … ». `KEEP_QUERIED_BASES =
False` keeps the model's order and the acts' turns, for comparison.

When a question asks about sums (« montant », « indemnité », « frais »,
« pertes de gain », « postes », « Betrag », « Erwerbsausfall »,
« Kosten », « importo », « spese », « amount », « costs »…) and their
interest as money (« intérêts moratoires », « intérêts à 5 % », « intérêts
sur l'indemnité », « Quel intérêt réclamer sur l'indemnité ? », « montants
et intérêts », an interest listed with money items, « Quels postes,
montants, intérêts et réductions… » (G1, research 14 and 15), « frais,
pertes de gain et intérêts », « importi, interessi », « amounts, interest »,
« taux d'intérêt », « Zinsen », « Verzugszins », « interessi di mora »,
« interest rate », « interest on the sum », « default interest »…; not
« montants, intérêts publics et privés », not damages,
« dommages-intérêts » or « dommages et intérêts », nor « pesée des
intérêts », « intérêts publics », « intérêts protégés », « conflit
d'intérêts » with either apostrophe, « öffentliche Interessen », « conflict
of interest »), the engine requests the rate that applies when none is
fixed, art. 73 CO, for that issue (`procedure._request_interest_rate`): 12
of the 25 saved G1 memos named the 5 % without it, citing comparable
decisions instead (« ce taux a été alloué dans des affaires comparables »
[S2] [S15], research 70). When the question asks about default interest
(« intérêts moratoires », « de retard », « Verzugszins », « di mora »,
« default interest »), art. 104 CO (default interest: when it runs, at
5 % at least) is requested as well; it is looked up like art. 73 CO, the
whole Code of obligations being in the statute index. When an issue's
ECtHR queries name an article of the Convention (« art. 5 § 5 CEDH »,
« Art. 5 Abs. 5 EMRK »; articles 2 to 18), it requests that article with
the paragraphs named (`procedure._request_convention_articles`): the three
G1 memos without art. 5 al. 5 CEDH had searched the Court's case law on it
all the same. At most two articles are requested, two paragraphs of one
article counting once (« Article 5 § 1 », « Article 5 § 5 » and « Article
3 » request all three: the paragraphs are merged into art. 5 when the
statutes are resolved). The two kept are those the most ECtHR searches
name, the first named breaking a tie: keeping the first two named would
leave out the article most searches are on when the first ones name two
others (art. 3 and art. 13 before a series on art. 8).
An article of a Protocol, named right after it
(« Article 1 of Protocol No. 1 », « article 4 du Protocole n° 7 ») or
right before it (« Protocol No. 7 Article 4 »), is no Convention article,
and a Protocol named further on does not cancel another article
(« Article 6 § 1 and Article 1 of Protocol No. 1 » requests art. 6 § 1);
nor is an article of another act (« article 8 CEDH art. 13 Cst. » requests
art. 8 only). When the run's sources leave out the ECtHR, the planner
writes no ECtHR search (`pipeline`: `include_international` only when the
sources hold `echr`), so no Convention article is requested. An article
the planner listed already is marked requested, not added again. These articles are procedural (`PlannedBasis.procedural`,
`StatuteEntry.procedural`) whether the engine added them or the planner
listed them itself (research 47 lost the planner's own art. 399 and 89
CPP), but for the rules of substance among them (art. 429-431 CPP, 339 and
341 CO), listed when cited like the planner's other articles: a procedural
article the memo does not cite stays listed, with its reason as relevance
(research 45 dropped art. 399 and 89 CPP, uncited), and keeps its place
under the cap. The writer states once, in the
procedure, whether court holidays suspend the time limits, with the marker
of the article that says so (art. 89 CPP, 145 CPC, 46 LTF), and never
writes that the sources leave it open when such an article is listed.
Research 34, 45, 46 and 47 wrote it all the same, or gave no time limit
for a remedy whose article was listed, so after verification each article
of `procedure.REQUIRED_STEPS` (by SR number: the claim, art. 429 al. 2 CPP;
the objection, art. 396 al. 1 CPP; the appeal, art. 399 al. 1 and 3 CPP;
the Federal Supreme Court, art. 100 al. 1 LTF; the objection to a
dismissal, art. 336b al. 1 and 2 CO, only when the lawyer's question speaks
of a dismissal (`RequiredStep.only_if`); leave to sue, art. 209 al. 3 CPC; the
lis pendens, art. 62 al. 1 CPC (the act that meets a time limit to sue,
such as the 180 days of art. 336b CO: the conciliation request); the civil
appeal and objection, art. 311 al. 1 and 321 al. 1 and 2 CPC; the complaint
and the objection of debt enforcement, art. 17 al. 2 and 74 al. 1 LP; the
insurer's objection and the appeal, art. 52 al. 1 and 60 al. 1 LPGA; the
appeal against a federal decision, art. 50 al. 1 PA; the court holidays,
art. 89 CPP, 145 CPC, 46 LTF, 56 LP, 38 LPGA, 22a PA) that the memo lists and no
procedure step cites is stated: the writer's step on it, found by its
title (« Recours contre l'ordonnance de classement », « Berufung »,
« Recours au Tribunal fédéral », « Féries judiciaires »…), gets the quoted
paragraphs and the article's marker after its details, loses its
sentences saying the sources leave the point open (« le délai ne figure
pas dans les sources fournies », « die Frist steht nicht in den
Quellen ») and a deadline left to confirm without a figure; without such a
step, a step quoting them is added (« Art. 89 al. 2 CPP : « … » [L23] »),
the claim before the writer's steps, the others after. The memo's
sentences saying the sources leave court holidays open (« les sources
fournies ne permettent pas de déterminer si les féries… », « die Quellen
regeln nicht… », « i testi non precisano… ») are removed when such an
article is listed; without one they stay, as the honest answer. The
issue about procedure is the first asking about procedure, remedies or time
limits to act (« procédure », « recours », « délais », « Rechtsmittel »,
« Frist(en) », « Wo ist zu klagen ? », « Klagefrist », « Zuständigkeit »,
« welches Gericht ist zuständig », « ricorso », « termini di ricorso »), not
about a notice period (« délai de congé », « termini di disdetta »), the
end of a contract (« termine »), a summary dismissal (« fristlose
Entlassung »), a claim on the merits (« Ist die Klage auf Lohnersatz
begründet ? »), a liability (« wer ist für den Schaden zuständig ») or a
phone call (« appel téléphonique »).
The employment provisions are not added when the plan names public staff
law (« LPers », « LPAC », « Personalgesetz », « § 18 PG », « Art. 12 lit. a
PG », « nach dem PG », « fonctionnaire », « Beamte », « impiegato
pubblico »…; « PG » written in capitals, but not a company « PG AG »):
public-law employment is not heard under the CPC.

In `case_law`, `decision_date` is an empty string when the decision is undated,
and `canton` follows `CaseLawHit.canton`; `level` is a court level, or
`administrative` / `arbitration` for practice (see "Practice" above). In
`search_trace`, `levels` counts the decisions per level that the searches
found, that were read in depth and that the memo retained (a practice level
only when the searches found decisions of it); `sources_without_results` lists the searched sources
that returned nothing, so the UI can show coverage gaps honestly. `queries`
lists the searches run and `dropped` those the cap left out, each with its
`kind` (`forum`, `rule`, `adverse`, `echr`, or `after_reading` for a query
written after the reading, "Searching again after reading" above) and the
`issues` it serves; with `forum_canton` (the canton a `forum` search is
scoped to, `""` for none) and `regime_changes` they let
`scripts/replay_retrieval.py` run the same searches again without the model
(the `after_reading` ones excepted). `similar` lists the semantic searches of the dense
leg (kind `similar`, the question's one with no issue), empty when it was off;
they are not in `queries`, so a client reading `queries` sees the keyword
searches only. Memos stored before these fields existed lack them.

The rest of `search_trace` records what failed open, so a memo's weak spots
can be told from its sources alone:

- `lawyer` (only when the research ran with the lawyer's selection): `read`,
  the citations of the decisions the lawyer chose that were read; `not_found`,
  those found neither again nor by citation; `excluded`, how many decisions
  were set aside.
- `known` (only for an update): the citations of the earlier memo's highly
  relevant decisions, `again` chosen in this run too, `added` beside the
  choice, `not_found`.
- `plan`: the validated plan. Per issue (`id`, `question`), its `bases`, each
  with whether one of the issue's own queries names the provision (`queried`,
  `lr_research.mentions`: « 429 CPP tort moral », « Art. 321 Abs. 2 ZPO
  Frist »), whether the engine `added` it, and whether it is `procedural` or
  `requested`; and its `queries`, `adverse_queries` and `echr_queries` per
  language. `plan.dropped` lists every part of the model's plan that the
  validation left out, each with its `kind`, `value`, `reason` and `issue`:
  a `basis` (the queried ones kept first), `query`, `adverse_query` or
  `echr_query` beyond its cap (`cap`, with the query's `language`) or written under a key that is no
  language (`unknown_language`: « german »), an `issue` folded into the last
  one kept (`folded`, with `into`), a `scenario` beyond the cap, a
  `regime_change` without an act or an ISO date (`invalid`: « 01.01.2011 »)
  or beyond the four kept, and a `forum_canton` that is no canton code
  (`not_a_canton`: « Genève »).
- `statutes_cut`: the labels of the articles found that `MAX_STATUTES` left
  out.
- `search_outcomes`: one per entry of `queries`, then of `similar`: its
  `hits`, whether it `failed`, and the port's report on it
  (`CaseLawHits.report`, a `SearchReport`): `failed_shards` of the
  `total_shards` searched (the hits are partial when it is not 0), the
  `retried` rounds after the cluster rejected it for load, and the
  `failed_levels` that could not be searched at all. A port that returns a
  plain list reports zeros.
- `chooser`: who chose the decisions read, `model`, `ranking` (no more
  candidates than slots) or `fallback:<error type>` (the model failed; a
  warning says so in `verification.warnings`).
- `forum_chooser`: the same for the forum canton's slots, empty when the
  question names no forum or none of its decisions reaches the floor.
- `after_reading`: the search after reading. Its `outcome`: `ran`, `off`
  (turned off), `not_needed` (every issue had a source), `time` (too close
  to the time limit), `no_queries` (the model wrote no query not run
  already) or `failed:<error type>` (the call or the round failed; the
  research went on without it); the `issues` without a source once the
  reading was done; and the number of decisions it gave to `read`.
- `llm_calls`: for `planning`, `after_reading` (when its call was made),
  `writing` and `grounding` (when its call was made), the output caps asked
  (`max_tokens`, `retry_max_tokens`), the repair `retries` (0 or 1), the
  replies cut off at the output limit (`truncated`: the LLM port raises
  `ReplyTruncated` when the model stopped at the limit), the first reply's
  `error` type and the length of the JSON kept (`reply_chars`).
- `reader_amounts`: per decision read with amounts, how many the reader gave
  (`found`, before the reading stage's cap; read from
  `ReadDecision.amounts_found` when the reading stage records it) and how many
  the memo `kept`.
- `forum_rates`: the reading of the forum's practice on a daily rate and of
  its comparable awards (see « The forum's daily rate »): `outcome`,
  `queries`, `read` (citations).
- `statutes_from_case_law`: the statutes added from the case law read (see
  « Statutes cited by the case law read »): `outcome` (`ran`: articles
  qualified, `none`: none did, or `failed:<error type>`: the step failed and
  the research went on without it), the number of `decisions` that counted,
  and for each article that qualified, most cited first, its `article`
  label, `cited_by` (distinct decisions), `near_kept` (of those, the
  decisions citing it near a passage the reader kept) and `outcome`
  (`added`, `not_found`, `not_in_force`, `unavailable` or `cap`).
- `grounding`: the pass on the sentences without a source (see « Grounding
  the sentences without a source »): `outcome` (`ran`, `none`: nothing to
  ground, `off`, or `failed:<error type>`), the `sentences` shown to the
  model and how many it `cited`, `dropped` and `kept`. No sentence text.
- `candidates`: where the decisions found stood, to tell why one was or was
  not read: `ranked`, the first 60 decisions found, best first, and
  `forum`, the forum canton's first 20 by forum score, each with its
  `citation`, `source`, `record_key`, `level`, `rank` (its place among all
  decisions found, from 1) and whether it was `read`; a forum decision also
  with its `forum_rank`. `memo.candidate_records`.
- `found`: every decision the searches found, for the dossier's
  « Jurisprudence » tab and its analysis: the first 300 (`TRACE_FOUND`) by
  fused rank, each with its `citation`, `source`, `record_key`, `court`,
  `level`, `canton`, `decision_date` (`""` when undated), `language`,
  `title` (at most 200 characters), `rank` (from 1), the `issues` it was found
  for and whether it was `read`. Decisions read that no search ranked
  (chained, authorities, read after reading) are not in it; consumers add
  them from `case_law`. `memo.found_records`; memos stored before it lack it.

`assessment`, `case_law[].points`, `case_law[].cited`, the `days`/`basis` keys
of amounts, `amounts.comparables`, `draft`, `gaps`, the per-decision
assessment (`relevance_level`, `stance`, `issues`, `leading`, `former_law`)
and every v2 field above are optional: consumers must render a memo without
them.

### Doctrine (`[D#]`)

**Status: designed, not implemented.** The index, the `DoctrinePort`
(`lr_contracts.research`) and its Elasticsearch adapter
(`lr_commentary.ElasticsearchCommentaryStore`, wired as
`literev.libs.commentaries.commentary_store`) exist; the engine, the memo
view and the exports do not use them yet. What follows is the contract for
that work.

The commentaries of Onlinekommentar.ch ([doctrine.md](doctrine.md)) are a
third kind of source beside statutes (`[L#]`) and decisions (`[S#]`): margin
paragraphs (« N. 12 ») the memo cites with the commentary's suggested short
citation and the margin number, as `[D#]`.

**Port.** `ResearchPorts` gains an optional `doctrine: DoctrinePort | None`
(default `None`: no doctrine, and no `doctrine` key in the memo).
`DoctrinePort.passages(sr, article, query, *, lang, size=3)` returns
`DoctrinePassage`s: the margin paragraphs of the commentaries on that article
that match `query` best (BM25 on the version in `lang`, preliminary remarks
weighed down), each as the original's paragraph of the same number with its
citation (`OK-Bentele/Hongler, Art. 14 DBG N. 10`), authors, editors, link,
licence and `translated` (true only when no original is indexed).

**Retrieval, no LLM call.** At the end of the `statutes` stage (progress
28–29): for the first 8 statute entries the writer is given (the order the
stage keeps: the claim's articles first), `passages(entry.sr,
entry.article, query, lang=memo language, size=2)` with `query` the question
of the entry's issue and that issue's keyword queries in the memo language.
At most 2 passages per article and 6 in all, best score first within an
article, articles in entry order; a passage already taken (same `key`) is
skipped. They are numbered `D1`…`Dn`. A failing port adds the warning
`warn.doctrine_unavailable` and the research goes on without doctrine. Cost:
at most 8 searches and 8 `mget`s, and about 1,500 tokens more in the writing
brief (each passage cut at 1,200 characters at a sentence end); when the brief
must shrink to fit the context, doctrine is cut before the decisions'
excerpts.

**Writing brief.** A `DOCTRINE` section after the statutes, one block per
passage: `[D1] OK-Bentele/Hongler, Art. 14 DBG N. 10 (on [L3])`, the
headings above the paragraph, its text. The system prompt adds: doctrine is
an authority of the second rank, cited for the reading of a provision, never
for what a court decided; a statement citing it names the citation with its
margin number before the marker (« OK-Bentele/Hongler, Art. 14 DBG N. 10
[D1] »); a quotation from it uses only the passage's words.

**Memo.** A top-level list `doctrine`, after `case_law`, one entry per passage
the body cites (the others are dropped, like uncited statutes):

```json
"doctrine": [
  {
    "id": "D1",
    "citation": "OK-Bentele/Hongler, Art. 14 DBG N. 10",
    "citation_long": "Jeremias Bentele/Peter Hongler, Kommentierung zu Art. 14 DBG, in: Peter Hongler/Fabian Sutter (Hrsg.), Onlinekommentar zum Bundesgesetz über die direkte Bundessteuer",
    "number": "10",
    "text": "Nach Art. 14 Abs. 1 lit. a DBG steht die Aufwandbesteuerung nur Personen offen, die nicht das Schweizer Bürgerrecht besitzen. …",
    "headings": ["IV. Subjektive Tatbestandselemente (Abs. 1 und 2)"],
    "language": "de",
    "translated": false,
    "authors": ["Jeremias Bentele", "Peter Hongler"],
    "editors": ["Peter Hongler", "Fabian Sutter"],
    "title": "Art. 14 DBG",
    "act": "DBG",
    "sr": "642.11",
    "article": "14",
    "statute_id": "L3",
    "issues": ["I1"],
    "url": "https://onlinekommentar.ch/de/kommentare/dbg14#p10",
    "date": "2026-12-08",
    "source": "onlinekommentar",
    "licence": "CC BY 4.0",
    "licence_url": "https://creativecommons.org/licenses/by/4.0/",
    "cited_in_body": true
  }
]
```

`statute_id` is the legal basis the passage comments (`legal_bases[].id`),
`issues` the issues of that basis.

**Markers.** `[D#]` is accepted wherever `[L#]` and `[S#]` are: the engine's
marker parsing (`markers.MARKER_RE`, `_ID_RE`, `_RANGE_RE`), the verifier
(`verifying._VALID_ID_RE`, `_ADJACENT_MARKER_RE`), the brief's marker filter
(`prompts._MARKERS_RE`), the exports (`report._MARKER`, `_MARKER_ID`), the
runner's citation scrubbing (`runner._CITATION_ID`, `_CITATION_BRACKET`) and
the frontend (`research-memo.ts`, `markdown.ts`): `[LS]` becomes `[LSD]`.
A `[D#]` chip opens the doctrine entry.

**Verification** (deterministic, as for decisions):

- a `D#` the brief did not give is removed (`verification.removed`);
- a quotation in a sentence that carries `[D#]` must be found in that
  passage's `text` (`quotation_found`, the decisions' threshold), else it is
  handled as an unverified decision quote;
- the margin number: in a sentence carrying `[D#]`, a « N. x » (also « n. »,
  « Rz. », « nota ») that differs from the passage's `number` is corrected to
  it (warning `warn.doctrine_number_corrected`); a missing one is added after
  the citation;
- doctrine never stands for the statute a time limit must cite.

`SourceIndex` gains the doctrine sources (`id`, `text`, `number`) so that
`known` and `text(id)` cover `D#`.

**Renderers.** The memo page, the Word and the PDF exports (note and full
dossier) show a « Doctrine » section after the case law: per entry the
citation, authors (and editors), the paragraph as an extract, the link, and
the attribution « Onlinekommentar.ch · CC BY 4.0 · extract, footnotes
omitted », with « machine translation by Onlinekommentar.ch » when
`translated`. Their labels go in `memo-labels.json` (fr, de, it, en):
`doctrine` (« Doctrine », « Lehre », « Dottrina », « Doctrine »),
`doctrineExtract` (« Extrait, notes de bas de page omises », « Auszug, ohne
Fussnoten », « Estratto, senza note a piè di pagina », « Extract, footnotes
omitted »), `doctrineTranslated` (« Traduction automatique
d’Onlinekommentar.ch », « Maschinelle Übersetzung von Onlinekommentar.ch »,
« Traduzione automatica di Onlinekommentar.ch », « Machine translation by
Onlinekommentar.ch ») and `doctrineOn` (« sur {statute} », « zu {statute} »,
« su {statute} », « on {statute} »). Older memos have no `doctrine`: nothing
is shown.

**Preview.** `on_snapshot` adds the number of doctrine passages found after
the statutes stage.

### What the renderers must show

The web page (`/dossiers/<id>/`) and the Word memo render what the engine
checked; a field they leave out hides a checked result from the lawyer. When
a memo has them, both renderers must show: `next_steps` (each step's action,
deadline, trigger, authority and whether missing it forfeits a right),
`assessment.confidence` (level and reason, apart from `chances`),
`amounts.calculation` (each component with its quantity, rate and sources;
the totals when `determined`, otherwise « Montant non déterminé » and its
`reason`; `interest`), `conclusions` (in place of `draft`),
`procedure[].trigger` and `authority`, each decision's `outcome`, `facts`
and `former_law_note`, `cited_in_body` (the decisions the memo cites first,
the others in a compact table), and `verification.removed` and
`verification.unverified` in the verification banner. In
`amounts.comparables` and a decision's amounts, every row whose `kind` is
not `awarded` must say so (« réclamé », « frais », « autre » in the memo's
language, « non précisé » for a row without `kind`) and never be shown as
an award. A placeholder of an undetermined
figure (« [montant à chiffrer] ») is shown as written.

### The note and the full dossier

The memo is exported in two forms, in Word and in PDF (`report.docx` and
`report.pdf`, `?mode=`): the **note** (`note`, the default), which says
each thing once, and the **full dossier** (`full`), the file the lawyer
keeps: every body section in the order of `fullSections` of
`memo-labels.json`, then appendix **A** the decisions the body cites,
**B** the articles it cites and **C** the comparable amounts, each
provision's text quoted once, in appendix B (its issues name the
provisions, they no longer quote them: the G1 dossier gave the same
thirteen articles twice, some 1,300 words in its issue on procedure
alone). What the lawyer only consults stays in the app, on the page: the
method and verification (coverage, searches, the verifier's remarks and
the sentences without a source), the decisions and articles found and not
cited, and the table of every amount. A lawyer found the G1 exports
« beaucoup, beaucoup, beaucoup trop longs »: the full dossier had 99 pages
(16 of body; appendix A 24 pages, B 12, C 39 for 147 amounts, D « Méthode
et vérification » 7) and the note 21 (« Procédure et délais » 4, the
analysis 4, « L'essentiel » 3). And the method appendix misled the review:
it listed a reference the verifier had removed (a wrong chamber prefix),
which read as a contradiction of the same reference rightly cited in the
body. Neither export prints a sentence or a reference the verifier
removed, nor `verification.warnings` and `unsupported_statements`: page
1's verification line counts them and ends with `verificationElsewhere`
(« détails dans l'application »). « Length of the exports » below gives
the caps. The PDF is the Word file of the same
mode converted by LibreOffice (`soffice --headless --convert-to pdf`, a
fresh profile per conversion, 60 seconds at most). The conversion runs in
the request, in one thread of a gunicorn worker (`gthread`): one at a time
per app container (`report_pdf.MAX_CONVERSIONS`, an exclusive lock on a slot
file, released even when the worker dies), a second one answered `503` with
`Retry-After` at once, so a double click never holds the server while
progress polling waits. The image installs
`libreoffice-writer-nogui` and the Carlito, Caladea and DejaVu fonts
(`containers/literev/Dockerfile`). In both modes and both formats each
decision's citation links to its page in the app,
`/decision/<source>/<record_key>/` (`report.decision_path`, encoded as the
page's `decisionPath`), absolute at the host of the export request: the
appendix A line or card, the comparables and appendix C; a decision
without a record key has no link. The note's file name is
the memo's; the full dossier's adds the slug of `exportFull` in the memo's
language (`…-dossier-complet.docx`); the document's subtitle is
`exportNote` or `exportFull`, beside the app's name. The web page follows
the note's order (`sections`) and shows everything: what the exports leave
out is collapsed, printed and copied in full.

Rules both renderers (`report.py` and `research-memo.ts`) apply the same
way, in the note and on the page:

- **Page 1 reads in one go** (the note, the full dossier and the page): the
  answer, then « Montant », then the scenarios, « À faire », the main
  risk, the chances, the reliability and the verification line. Lawyers
  read the figure first: page 1 used to give CHF 27'400 in the answer, in
  the scenarios and in « Montant » after them, and the range nowhere in
  sight. « Montant » leads with the figure on its own line, larger and in
  bold (`amountHeadline`): the range when the calculation has two ends
  (« CHF 13'700 – 27'400 »), `amountUnreduced` when it is a `ceiling`
  (« CHF 27'400 avant réduction »: the rate of a short detention before
  the reduction the case law makes for several months, an arithmetic
  reference and no ceiling the case law sets, so never « au plus »), else
  the figure; the calculation's `text` follows
  on the next line, opened by `amountNote` (« Hypothèse conditionnelle,
  non un montant prévisible : », on the page a line of its own under the
  figure) and with its sources, then the interest. The sources the
  interest line marks stay on it and are not repeated after the
  calculation's text, where they would seem to support its last sentence.
  The lawyer's review of the G1 dossier of 12 December 2026: the range is
  a conditional working figure, not a predictable award, and « Art. 73
  CO » (the interest) followed a sentence on reductions. The scenarios
  table and « À faire » on page 1 show no sources (no markers, no
  « Base » column, `bareText`): the answer above them and the body below
  cite them, and page 1 stays a summary. In the note they are lists, one
  paragraph per scenario (« **A. condition** — outcome (range) ») and per
  action: narrow table columns wrapped every cell, and the G1 note's
  « L'essentiel » took three pages. The full dossier's page 1 keeps its
  scenarios table and its full « À faire » table.
- **The verification line** opens with `verificationLead` (« Contrôle
  automatique, non une validation juridique : »): a quote found verbatim
  and a reference that names a source retrieved say nothing of how the
  memo reads them (a lawyer's review of the G1 dossier).
- **« Chiffrage »** gives each line's amount in one column (`amount`):
  its range when it has two ends, else its figure. The « Bas » and
  « Haut » columns of the G1 dossier both said CHF 27'400 and read as a
  range where there was one figure.
- **An issue opens with its conclusion** (the note, the full dossier and
  the page): « Conclusion » first, then the analysis, the cited provisions
  and the sources, so each issue reads as its answer and then its reasons.
  The exports give the issue's confidence beside its conclusion
  (« Conclusion (degré de confiance : moyen) : … », `conclusionWithConfidence`),
  not on a line of its own.

- **Sources** of an item: its `citations` and the `[L…]`/`[S…]` markers of
  its text, without repeats; of an issue: its `citations` and the markers
  of its `analysis` and `conclusion`.
- **Arguments and risks under their issue**: each of `arguments.for`,
  `arguments.against` and `risks` from the second on (the first is page 1's
  main risk) goes under the issue that shares the most sources with it, the
  first in memo order on a tie, none when it shares no source with any
  issue. Under each issue, after its conclusion: « Pour » (its arguments
  for), then « Contre » (its arguments against, then its risks, without
  repeats as in « Risques et arguments adverses »). What goes under no
  issue stays where it was: the arguments for after the issues, the rest
  in « Risques et arguments adverses », left out when nothing remains.
- **Cited provisions**: each issue lists the statutes it cites
  (`citedProvisions`: « art. 429 CPP · art. 430 CPP »), never their text:
  on the page each is a marker whose hover shows the article; in the full
  dossier, followed by `provisionsInAnnex` (« texte en annexe B »); the
  note's appendix gives no text, so no pointer.
- **Every issue keeps its analysis**, an issue on the procedure too: the
  note and the page show it in full before the conclusion. An earlier rule
  replaced the analysis of an issue whose sources « Procédure et délais »
  cites with a pointer to it; 74 % of those sentences (342 of 462, in 31
  of 42 memos) were nowhere else, and substantive issues were caught too
  (art. 26 LPD in G7).
- **Page 1 « À faire »**: the first three rows of today's list (forfeiture
  first), each with its action, its deadline (`deadline_short`, else
  `deadline`) and whether missing it forfeits a right, without sources;
  then `allDeadlinesIn` when « Procédure et délais » exists. In the note
  each row is one line of a list.
- **« Procédure et délais »** exists when the memo has procedure steps or
  next steps: the steps, then under `otherActions` every next step (page
  1's included, with trigger and authority) but those whose action is a
  procedure step's (same key as `dedupe`, list numbers removed) and but
  those a step already covers (`coveredByStep`: at least half, and three
  or more, of the words of four letters or more of the next step's action
  and deadline,
  markers left out, are among those of the step, its details and its
  deadline; G1 research 13 listed « Obtenir
  les décisions et leurs notifications » under the step « Contrôler le
  stade et les notifications », both on art. 396 and 399 CPP), so every
  time limit, authority and starting point is in it once.
  Each step shows its deadline, trigger, authority and basis: on the page
  `deadline_short` in bold, the `deadline` in full on the line under it
  when it differs (its starting point and caveats: « 30 jours dès la
  notification de l'expédition complète, sous réserve des règles de
  suspension »), `deadline` alone without a short one; page 1 shows the
  short one alone (`report.step_deadline`). The note gives the section as
  a numbered list on one page, not a table (the G1 note's eleven steps
  took four pages in five narrow columns): one paragraph per step, the
  step in bold, `deadline_short` in bold followed by the `deadline` in
  full when it differs, `columnTrigger`, the authority and the basis; the
  step's `details` are left to the page and the full dossier, whose table
  keeps them. « Autres actions » is a list in the same form, with the
  forfeiture flag.
- **« Faits : établi et à démontrer »** (`toComplete`), second after
  « L'essentiel », takes the place of « À demander au client » and
  « Pièces à réunir »: first `established` and the facts the question
  establishes (`facts.established`), then `toProve` when there are both;
  with `to_complete`, one entry per theme, the theme, `stakes` and the
  claim it decides, its questions, then `documentsLabel` and its
  documents; without, `questionsLabel` and the questions of « À demander
  au client », then `documentsLabel` and the documents of « Pièces à
  réunir ». Then the assumptions, and the facts summary when it adds to
  the question. It comes before the analysis (it was « À compléter »,
  after the procedure): the lawyer's review asked to see what is
  established and what remains to be proven before the law. In the full
  dossier, « À demander au client » opens with the established facts.

- **« Projet d'acte » is a working basis** (the note and the full
  dossier): it opens with `draftWorkingBasis` (« Base de travail, à
  adapter : chaque poste est conclu séparément et son chiffrage est
  réservé jusqu'à réception des pièces ; le calcul de « Chiffrage » n'en
  donne qu'un ordre de grandeur »); in each conclusion a figure of the determined calculation
  (its total or a line's low or high end, « CHF 27'400 », « 27'400 fr. »,
  a range of them) becomes `figureReserved` with the range of its line as
  working basis (« [chiffrage réservé ; base de travail : CHF 13'700 –
  27'400] », `report.reserve_figures`), so the calculated amount is never
  the main prayer. A conclusion with two different figures of one line (a
  main prayer on the high end, a subsidiary one on the low end) keeps each
  its own figure as its working basis, and the same figure or range
  written again becomes `figureReservedAgain` (« [chiffrage réservé] »):
  the lawyer's review found the same range twice, as the main and as the
  subsidiary prayer; the writer is told a subsidiary prayer never repeats
  the main one's figure. Then `interestByHead` (« Intérêts par poste »), one
  line per clause of `amounts.calculation.interest` (split at « ; »), a
  clause that names no head of claim under the label of the calculation's
  line when it has one. The lawyer's review of the G1 draft: it concluded
  to CHF 27'400 as if the figure were settled, with one interest for every
  head of claim.
- **Economic damage** (the note and the full dossier): when a head of the
  calculation or of `amounts.items` is economic (its basis art. 429 al. 1
  let. b CPP, or its label naming a lost income or an economic loss:
  « perte de gain », « dommage économique », « Erwerbsausfall »,
  « perdita di guadagno », « lost income »…), or the question names one,
  « Chiffrage » adds `economicInfo` (« Dommage économique : informations à
  réunir »): a table of what to gather — prior income, expenses, net
  income, period (with the calculation's days when it counts days),
  causation, documents — under the heads it concerns
  (`report.economic_heads`). Its rows are labels, not model output: the
  memo's heads decide whether it shows.

The note's appendices list the sources in one line each, their details
left to the page (« sans liste interminable » : a G1 note gave 5,800
words to its decisions and 2,300 to its statutes, out of 14,100). **A**
the decisions the body cites, one line each, grouped as in the full
dossier: the decision (citation linked to its page, court, date,
outcome) and the issues it addresses as « question N »; no holding,
facts, quotes nor other passages; the decisions consulted and not cited
are counted in one line (`otherDecisionsCount`, « détail dans
l'application »), never listed. **B** the cited articles, one line each:
the article (linked to Fedlex) and its SR number, no text; the provisions
found and not cited are counted in one line (`uncitedStatutesCount`).
Neither export has a method appendix, and neither has the table of every
amount: « Chiffrage » ends with `amountsInApp` (« 179 montants relevés
dans les décisions : tableau complet dans l'application »). The letters
follow the appendices present (A, B in the note).

The full dossier's appendices give the cited sources in full, each at
most a third of a page:

- **A** the decisions the body cites (`cited_in_body`, else the markers),
  in three groups (`caseLawGroups`, `report.case_law_groups`):
  « Directement comparables » (the reader found the same question on
  comparable facts, `relevance_level` `high`, or an amount it awarded is
  comparable as in C), « Utiles pour un principe » (the others) and
  « Défavorables ou limites » (`stance` `adverse`, comparable or not, and
  `mixed` when not comparable); courts only, practice after them under its
  own headings. Each card: the citation linked to its page, with the
  court, date, outcome and issues; « Ce qui a été jugé » (`holding`); the
  verified quote with its considérant; « Montant » (at most two amounts it
  awarded, with their days); « Apport pour le client » (`relevance`, the
  reader's sentence on how the decision bears on the matter; for an
  adverse decision it opens the limits instead); « Limites de
  transposition », derived from what the reading recorded, without a model
  call: the former-law note, a duration outside half to twice the
  client's (« durée différente : 30 jours contre 137 dans le dossier »),
  another canton than the forum, another legal basis than the
  calculation's, a low relevance, a decision known from its summary only
  (`report.transposition_limits`). These two lines replace the stance
  labels (« favorable », « défavorable », « mitigée »), which read as an
  opinion rather than as what the decision brings and where it stops. No
  facts, other passages, cited decisions or source URL: the page has them.
  The decisions consulted and not cited are counted in one line.
- **B** the articles the body cites: the label linked to Fedlex, the SR
  number and heading, the cited paragraph (and letter) only when the
  citation names one (`report.statute_excerpt`), else the article, and its
  relevance; never the whole article a second time. The provisions found
  and not cited are counted in one line.
- **C** the comparable amounts only (`report.annex_comparables`): awarded,
  not a percentage, on the legal basis of a line of the calculation
  (`basis_match` below 2: the same provision, a less precise form of it,
  or none stated) and for a duration within `COMPARABLE_FACTOR` of that
  line's (half its low quantity to twice its high one), ranked like the
  body's comparables, at most `ANNEX_COMPARABLES` rows, on two pages;
  under the table `comparableAmountsRule` says the rule and `amountsInApp`
  counts every amount. Without a calculation, the client's heads are the
  bases of `amounts.items` (`report.client_heads`, `clientHeads`): an amount
  is comparable when its stated basis is one of them, whatever its duration;
  an amount of unknown basis never is (research 218, a dismissal without a
  calculation, showed ATF 131 III 535's CHF 584,016.70 of unknown basis
  beside its CHF 29,750 for an abusive dismissal); the body's comparables
  follow the same rule. There is no appendix C without such amounts (no
  calculation or item with a basis, or an older memo whose amounts have no
  `kind`).
- **D** (full dossier only) the traceability register (`report.register_rows`):
  for each issue and each decision its analysis cites, the first sentence
  citing it (markers removed), the decision with its pinpoint, its quote and
  whether the quote was found in the full text (« Extrait retrouvé dans le
  texte intégral », « non retrouvé », « Aucun extrait : décision citée pour
  sa règle »), and the issue; at most `REGISTER_ROWS` (30) rows, cells cut at
  `REGISTER_TEXT` (240) characters. The external review of research 218
  asked to see, statement by statement, the passage behind it and its
  check. The web page has no such appendix: its « Sources » panel shows
  each source.

### Length of the exports

On a memo the size of G1's (`src/backend/literev/tests/data/research/
g1-reference-memo.json`, fictitious decisions: 30 decisions read and 20
cited, 22 articles, 179 amounts, 11 procedure steps, four issues), the
note has at most 10 pages, its answer on page 1, and the full dossier at
most 30. The pages are A4 with 2 cm side margins and 1.5 cm at the top and
the bottom, Calibri 11 single-spaced with 3 pt after a paragraph, a 16 pt
title, page 1's figure in 14 pt and the remarks (pointers, counts, the
verification line) in 10 pt italics (the Word template's letter format,
its 3.2 cm side margins, its 1.15 line spacing and its 10 pt after a
paragraph gave the G1 dossier a fifth more pages). A label over its
content (« Réponse », « Scénarios ») keeps no space after it, a table
cell none either, and each part opens its page with its own heading
(`page_break_before`): an empty paragraph holding the break made an empty
page whenever the page before it was full. In the note, « L'essentiel »
fits page 1 (the lawyer's answers, « Faits précisés », are listed after
what is established in « Faits : établi et à démontrer » rather than in
the header, which keeps them in the full dossier), « Procédure et délais »
one page and the analysis three; in the full dossier appendix C takes at
most two. LibreOffice counts on that memo, before → after: the note
18 → 9 pages, the full dossier 99 → 17.

`test_research_report.py` checks the caps twice. An estimate from the
Word file always runs: each paragraph's lines from its characters (0.45
em a glyph, 1.2 em a line, at its font size, less a list item's indent),
each table row's from its tallest cell at its column's width, the spacing
before and after, laid out on the page's height with its page breaks; it
counts as many pages as LibreOffice for the note and one more for the
full dossier. When `soffice` is installed, the PDF's pages are counted
too, with the whole of « L'essentiel » on the note's page 1; CI has no
LibreOffice and runs the estimate.

On the page the appendices are collapsed (`Disclosure`, labelled
`showAll` with their count, or `showSection` for the method appendix,
which has none; `showLess` once open; printed in full): the case law, the
statutes, the amounts and the method. A citation in the body, a table of
contents entry or the verification line's link opens the appendix it
points to before scrolling to it, and a citation's hover card still shows
the decision or the article without opening anything.

The page writes numbers the way the Word memo does, whatever the browser's
locale: groups of thousands with `'` in French, German and Italian (`,` in
English), from 1'000 (10'000 in Italian), and at most two decimals
(`34,63`).

### Older memos

Memos stored before v2 keep their shape and must still render: `draft`
(title and outline) where v2 has `conclusions`;
`court_preparation.checklist` and `client_questions` where v2 merges them
into `evidence` and `facts.missing_facts`; up to six scenarios and eight
issues; gaps that may name source keys and issue ids; statutes found by
search with « pertinence à confirmer »; comparables without `kind`, `canton` or
`months` (a comparable without `kind` is shown only in the page's appendix C,
the table of every amount, labelled « non précisé », never as an award: nobody
checked what the sum is; the exports leave it out); amounts and durations marked in the text « (montant non vérifié) »,
« (durée non vérifiée) »; a calculation with a single line (`days`, `rate`,
`low_rate`) and no `components`; no `next_steps`, `confidence`, `outcome`,
`facts` or `former_law_note` of a decision, `cited_in_body` (a renderer computes
it from the markers when it needs it), or `verification.removed` / `unverified`.

The per-decision assessment is what the reading stage recorded, never written
for the memo: `stance` is the reader's view of whether the decision helps the
client (`favourable`), will be invoked by the other side (`adverse`), both
(`mixed`) or neither (`neutral`) — the assistant's appreciation, to be shown as
such; `relevance_level` how closely it fits the question; `issues` the ids of
the memo's issues it addresses; `leading` that it is a leading decision (ATF /
BGE / DTF series, an ECtHR Grand Chamber case against Switzerland or listed by
the Court as a key case); `former_law` that the court applied a
version of a provision that has changed since, named with the date of the
change in `former_law_note`. `stance`, `relevance_level`, `former_law` and
`former_law_note` are absent for a decision the model could not read (its record
then comes from the database summary); its `issues` are those whose searches
found it. `assessment.scenarios` branches the answer on
facts the question leaves open (for example how the proceedings ended) instead
of assuming them. `amounts.comparables` is built by the engine from the amounts
extracted from the decisions it read — never by the model — with the implied
daily rate when both an amount and a number of days are known. `cited` lists
decisions a retrieved decision relies on; the memo may mention them only as
"cited in [S1]".

The memo is written in the language of the question. Sources in other languages
are cited as they are; quotes stay in their original language.

## Confidentiality

Lawyers type client facts into the question, which falls under professional
secrecy (art. 321 CP). What leaves the server, and what stays in it:

- **The LLM provider gets the question.** Every stage sends the model the
  question, the plan derived from it, and the retrieved statute and decision
  texts; a follow-up also sends the earlier question and its short answer, and
  the key facts the lawyer answered go with the question (so does `intake`,
  which sends the question alone). The
  provider is OpenAI (`RESEARCH_LLM_MODEL`) or, with `USE_HACTAR_LLM`, the
  UNIGE-hosted Hactar gateway. Whether OpenAI keeps API data (retention, zero
  data retention, region) depends on the firm's agreement with it; check that
  agreement before using real client facts.
- **The reranker gets the search queries.** With `RERANK_ENABLED`, the keyword
  queries built from the question and the candidate passages go to the
  reranker; with `RERANKER_PROVIDER=cohere` that is Cohere's API. The default
  `local` provider keeps them on the server.
- **The embedding provider gets the issues, facts and question.** With
  `RESEARCH_DENSE_ENABLED`, the dense leg's texts (each issue with the facts as
  stated, and the question) are embedded with `HYBRID_EMBED_ENGINE`: OpenAI by
  default, or Hactar. When `USE_HACTAR_LLM` keeps the research on Hactar, the
  leg stays off unless that engine is Hactar too.
- **Elasticsearch gets the search queries.** It runs inside the deployment;
  keep its slow-query log off or treat it as holding client data.
- **Nothing goes to Sentry; log lines carry no content.** Sentry gets errors
  only, without request bodies, cookies, query strings, local variables, log
  arguments, log messages formatted before the call (f-strings; Sentry gets
  `[Filtered log message]` and the code location) or the messages of library
  exceptions (`src/backend/config/sentry.py`). Log lines in the research and
  RAG code record ids, sizes, statuses, stages and model names, never the
  question, facts, prompts or model replies. The research engine's own
  exceptions carry fixed messages, chained to the library error. Tracebacks
  written to the local logs (container stdout) do include the library error
  text, which for Elasticsearch can quote the query: they stay on the server,
  but treat those logs as holding client data. Code that logs or raises must
  keep it that way: user content goes neither in a log format string nor in
  the message of an application exception. Vendor usage telemetry (ragas) is
  off. Page URLs can hold the question (`/dossiers/new/?q=…` prefills
  the composer for an edit or after a login, the login page's `next=` after
  the session ran out): the app does not log request paths, but a reverse
  proxy's access log (nginx's default) records them, so treat it as holding
  client data too.
- **Who accessed what.** Every create, list, view (the memo or the
  feedback), Word or PDF export, feedback save and re-run (logged as
  `rerun` on the original and `create` on the new research) is written to
  `ResearchAccessLog`: who acted, whose research, research id, action and
  time, never the question. Opening a research in the
  Django admin is logged as a view too. Every deletion is logged, whatever its
  path: the API, the admin, deleting the owner's account, the retention purge
  or a shell. The log is readable in the Django admin only.
  `LegalResearch.__str__` holds no question either, so the admin's own change
  history does not copy it. Direct database access is not logged.
- **How long it is kept.** `RESEARCH_RETENTION_DAYS` (unset: forever) and
  `RESEARCH_ACCESS_LOG_RETENTION_DAYS` (default two years), applied by
  `manage.py purge_research` from cron (see
  [services/django.md](services/django.md#research-retention)). Database
  backups keep deleted research until they rotate out.
- **Sign-in.** Sessions expire `SESSION_COOKIE_AGE` (8 hours by default)
  after their last save (sign-in, or a request that changes the session);
  two-factor authentication (TOTP and recovery codes) is available to every
  user on the account page `/accounts/` and also guards the Django admin.

Staff with access to the Django admin can read `LegalResearch` rows, questions
included (read-only, each opening logged); keep that group small.

## Frontend

- `/research` — composer with example questions, source and language filters,
  and the list of previous research (paginated, filtered on the server, polled
  only while one is pending or running; a pending or running row shows a thin
  progress bar, its percentage and, once running, its stage). « Lancer la
  recherche » starts from
  the question alone; « Préciser les faits » first shows the key questions
  (`intake`) with an answer field each (Enter goes to the next answer,
  Ctrl/⌘ + Enter starts) and « Lancer la recherche avec ces faits » sends the
  answered ones; « Retirer les questions » goes back to the one sentence.
- `/research/:id` — while running: the stages above with the elapsed time and
  the percentage in the browser tab title, and under them the preview as it
  grows: the research plan (issues and facts to establish, marked as not
  checked against the sources), the provisions with their Fedlex links and the
  decisions as each is read (holding checked like the memo's, verified quote).
  Then the memo, in the order of the note (« The note and the full
  dossier » above says what the note and the page group or collapse; the
  full dossier keeps the order below, its « À demander au client » before
  « Chiffrage »):
  - **Page 1, « L'essentiel »**: the header (forum canton, date of the
    research, « droit en vigueur au … » from the `version=` of the cited
    Fedlex URLs), the answer, at most three scenarios (their range with its
    references), the amount (the checked `amounts.calculation` as a range only
    when `determined` is `true`, the boolean; otherwise « Montant non
    déterminé » with its `reason`, or alone, and neither a figure nor the
    calculation's text; an older memo without a calculation shows its first
    `amounts.items`), what to do (`next_steps` in the memo's order, the
    `forfeiture` steps marked « droit perdu si le délai est manqué », with or without a
    deadline; an older memo shows its next action and the procedure steps that
    carry a deadline: action, deadline, trigger, authority, basis), the main
    risk, the chances (`assessment.confidence`: level and reason) and one
    discreet verification line in plain words: the quotes found verbatim, what
    the verifier removed (amounts, pinpoints, quotes, rules, sentences: named
    from `verification.warnings`, the rest of `verification.removed` counted
    as other items) and what is left to check (`verification.unverified`:
    figures, daily rates attributed to a decision that did not award them
    and deadlines without a source; in an older memo, the distinct
    figures marked unverified in its text, each counted once however often it
    is repeated; then unsupported sentences). It is green only when nothing
    was removed or left to check.
  - **Body**: to ask the client (the established facts, missing facts
    merged with the client questions, the assumptions, the facts summary
    only when it adds to the question), quantum (one row per head of claim: each calculation component
    as quantity × rate, `low_rate` giving the low end, months for `per_month`
    amounts; a calculation without components is one row, its formula when
    `determined`, else « Montant non déterminé » and its reason; then the
    other `amounts.items`; comparables are awarded amounts only, one row
    per decision (its first award; the others stay in appendix C), at most
    five, the closest to the client first: an award on the calculation's
    basis (the same article, paragraph and letter; the act's name does not
    count, a basis naming less is unknown, not another) before one of
    unknown basis before another basis, then a duration within the engine's
    window (half the calculation's low quantity to twice its high one,
    `COMPARABLE_FACTOR`) before one outside it or unknown, then the forum
    canton, then the nearest duration, the memo's order last
    (`report.body_comparables`, `bodyComparables`); the court cell, here and
    in appendix C, ends with « — autre canton » for a cantonal court of
    another canton than the forum and with the former-law flag and its note
    (« ancien droit : art. 429 CPP, modifié le 1.1.2024 ») for a decision
    that applied a former law (`report.comparable_court`,
    `comparableCourt`): CPEN.2011.24, a Neuchâtel award of CHF 200 a day
    under the former law, is no Geneva tariff; in G1 research 1 the
    rows were four awards of one decision (art. 429 al. 1 let. a, b and c
    and art. 434) beside a 137-day client; an older memo's comparables,
    whose `kind` is unknown, stay in the appendix), the analysis by issue
    (confidence, analysis, the cited statute paragraph, conclusion, arguments
    for), risks and opposing arguments, procedure and deadlines, documents to
    gather, limits of the research (the gaps a lawyer acts on; the list of
    courts without results goes to the method appendix), « Projet d'acte »:
    the draft prayers for relief (`conclusions`, or an older memo's `draft`
    outline) and beside them, under its own label, the pleading outline
    (`court_preparation.pleading_outline`); headed « Projet de conclusions »
    when there are conclusions and no outline.
  - **Appendix**: A case law (the decisions the body cites as cards by level,
    `cited_in_body` when the memo has it, practice last under its own
    headings, with the outcome, the facts, the holding, the verified quote,
    every other point (rule, pinpoint, quote and whether it was found; the
    rule of a point quoting the main passage stays) and the assistant's
    assessment; the others in a table: decision, court, date, outcome, the
    whole holding with the facts under it, and the assessment, i.e. the stance
    and the former-law note), B statutory texts (the SR number, the cited
    paragraph or letter, the whole article collapsed on screen, printed and
    exported, and on screen « Décisions qui appliquent cet article »; then the
    provisions found and not cited, so an older memo's
    uncited `legal_bases` are not lost), C all amounts with their kind
    (awarded, claimed, costs, other) and months, D method and verification
    (coverage per level, sources searched and without results, what the checks
    prove and do not, unsupported sentences, the verifier's remarks, then
    every search, one line each with its language, kind and issue: the
    queries, the semantic searches and the queries dropped at the cap,
    collapsed on screen, printed and exported). `search_trace.similar` holds
    the semantic searches' texts, not decisions, so they sit in D with the
    other searches; the decisions they found are in A like any other.
  - Then the follow-up questions and the disclaimer.

  The page, its print and the copied text carry the same content: what the
  screen collapses is printed and copied in full. The note and the full
  dossier leave out what « The note and the full dossier » says.

  The order and every label (fr/de/it/en) come from one table,
  `src/frontend/src/lib/memo-labels.json`, which the page imports and
  `literev/libs/research/report.py` reads at run time; tests on both sides
  fail when a language misses a key or a placeholder, and the backend tests
  check the verifier's messages and unverified markers against
  `lr_research.i18n`. Source keys (`chambre_penale`) and issue ids (`I3`)
  become court names and « question 3 »; a former-law flag shows its note
  (`former_law_note`), never a bare badge on page 1 or in the body (the
  comparables' court cell included). Long lists
  collapse behind their count on screen and print in full; on a phone a table
  row becomes a block whose cells carry their column name (the table keeps its
  table roles for screen readers). A list item that is not a string reads as
  its values; a link that is not `http(s)`, `mailto` or an app path stays text.
  Each
  `[L…]`/`[S…]` marker links to its item and, on hover or
  keyboard focus, previews the holding and verified quote (or the article
  text) with a link to the passage; decisions open in the decision viewer at
  the quote, and each point's quote has its own link. Actions: copy,
  export (note or full dossier, Word or PDF), update (`rerun`), follow-up
  question, open the searches as a project, feedback (useful / not useful with a comment, "not relevant" per
  decision).
- `/decision/:source/*` — full-text viewer for any case-law index document:
  find in text (`?q=`), cited decisions and federal statute articles clickable
  (`links`; an article opens its text in a popover, with « Décisions qui
  appliquent cet article (≤ N) »: N from `?count=1`, an upper bound, « (—) »
  and a note when the search was cut short, the decisions listed with their
  outcome badge and citing passage once it is opened, « Page X of Y », and a
  note when the parser left decisions of the page out), the decision's outcome badge in the header (labelled in its
  language; the badge takes the focus and is described by the operative words
  it was read from, or as the court's own classification, also shown in a
  tooltip; none when `outcome` is `null`), jump links to the facts,
  reasoning and operative part when the decision carries its sections (the
  focus moves to the section), the subsequent history at the top ("Set aside
  on appeal", "Partly set aside on appeal", "Appeal dismissed", with the
  operative words and a link), a « Cited by (N) » tab (`?view=cited-by&page=`;
  N from the history object, the citing decisions fetched only once the tab is
  open) with the citing passages, treatment badges whose explanation is
  visible text, each citing decision's outcome badge (an appeal ruling
  against the decision shows its appeal badge instead), appeal rulings marked,
  and the negative signals as things to
  check, and "Research from this decision" (the composer prefilled with its
  reference and title). A decision of an administrative authority or an
  arbitral tribunal is badged « not a court » and carries a note to cite it as
  practice, not case law.
- The source picker (search page and research composer) shows each source's
  number of decisions and latest decision date from
  `GET /api/project/search/sources/`, and lists the bodies that are not courts
  apart, after the courts: « Pratique administrative » and « Arbitrage ».
- A Geneva article (`canton` `GE`) is labelled with its rsGE number and links
  to silgeneve (« SILGENEVE » where a federal article says « Fedlex »); it has
  no « Décisions qui appliquent cet article » yet.
- The memo's appendix B: each cited article carries « Décisions qui
  appliquent cet article », the label in the memo's language. A memo cites
  many articles, so nothing is asked before the reader opens it: its first page
  then gives the count (« (≤ N) ») and the decisions with their outcome.
- `/coverage/` — « Couverture des sources », linked from the navigation and
  the research page's footer: per court or authority, grouped like the source
  picker (federal, cantonal by canton, international, administrative practice,
  arbitration), the number of decisions and the dates of the oldest and newest
  (`search/sources/`), and the statute indexes' acts, articles and build date,
  federal and Geneva (`statutes/coverage/`). Lawyers check there whether a recent decision can
  be in the results yet. A count the cluster did not give shows « — » and an
  alert; a failed request shows « — » and an alert with a retry, never « … »
  once loading has ended.
