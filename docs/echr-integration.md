# European Court of Human Rights (HUDOC)

The `echr` source brings the case law of the European Court of Human Rights
(ECtHR) into the app: every case against Switzerland (judgments and decisions of
the Court, decisions and reports of the former European Commission of Human
Rights) and the Court's leading case law against every State (Grand Chamber,
key cases, level 1 and level 2 judgments; see [Scope](#scope)), in French and in
English, imported from [HUDOC](https://hudoc.echr.coe.int). German and Italian
third-party translations and summaries can be added on request. The research
assistant (see [legal-research.md](legal-research.md)) searches it next to the
federal and cantonal indexes and ranks the cases against Switzerland and the
leading cases first; the project workflow can select it like any other source.

| Piece          | Location                                                   |
| -------------- | ---------------------------------------------------------- |
| HUDOC client   | `libs/lr-echr/` (package `lr_echr`, framework-free)        |
| Import command | `src/backend/literev/management/commands/import_echr.py`   |
| Source entry   | `src/backend/literev/libs/sources.py` (`echr`)             |
| Makim task     | `makim echr.import`                                        |
| Tests          | `libs/lr-echr/tests/`, `literev/tests/test_import_echr.py` |

## Terms of use

The Court's
[copyright notice](https://www.echr.coe.int/copyright-and-disclaimer) (checked
2026-11-30) allows the texts on its website to be reproduced **free of charge**
for **private use** or for **information and education** in connection with the
Court's activities, provided the source is acknowledged as **« © ECHR-CEDH »**.
Any other use, **in particular commercial use**, needs the Court's prior written
permission (request form on the Court's website). The notice also says that the
electronic version of a judgment remains subject to editorial revision and that
the signed original in the Court's archives is the authentic text.

Every imported document carries a credit in its `credit` field and links to the
original on HUDOC (`url`). The Court's own texts carry `© ECHR-CEDH`. Texts
that are not the Court's are flagged `unofficial_translation: true` and credit
their author instead, as HUDOC's title names them:

| HUDOC title                                                                                              | `credit`                                                                                 |
| -------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- |
| `AFFAIRE BUCHS c. SUISSE - [Traduction française] par O. Bleicker` (001-144588)                          | `Traduction non officielle: O. Bleicker`                                                 |
| `CASE OF BRUN v. SWITZERLAND - [German Translation] summary by the Austrian Institute for Human Rights…` | `Nichtamtliche Übersetzung (Zusammenfassung): Austrian Institute for Human Rights (ÖIM)` |
| an Italian document without a named translator                                                           | `Traduzione non ufficiale`                                                               |

The third parties' own terms are not stated on HUDOC. Whether the deployment's
use is covered, or whether the Court's (or a translator's) permission must be
requested, is the owner's decision.

The cases against other States imported with `--scope leading` are texts of the
Court on the same website, under the same notice: they carry the same
`© ECHR-CEDH` credit, and the same `unofficial_translation` flag and translator
credit when a German or Italian translation is added.

## HUDOC endpoints

The endpoints below were verified against the live service (November and
December 2026).

**Search**: `GET https://hudoc.echr.coe.int/app/query/results` with

| Parameter | Value                                                                                     |
| --------- | ----------------------------------------------------------------------------------------- |
| `query`   | HUDOC query, e.g. `contentsitename:ECHR AND ... AND ((respondent="CHE"))`                 |
| `select`  | comma-separated columns (below)                                                           |
| `sort`    | **mandatory** (the endpoint answers 404 without it); `kpdate Descending,itemid Ascending` |
| `start`   | zero-based offset                                                                         |
| `length`  | page size; 500 is used, 2000 also works                                                   |

The answer is `{"resultcount": N, "results": [{"columns": {...}}, ...]}`; every
value is a string, lists are `;`-separated.

The sort must end on a unique key. With `kpdate Descending` alone, documents of
the same day are ordered differently from one request to the next: paging the
Swiss set by 500 returned one decision twice and never returned another. The
`itemid` tie-break makes the paging stable (newest first). Paging can still miss
a document when one is withdrawn or added during the run (every later document
moves one place), so the importer reads the list of ids again at the end
(`select=itemid`, 1,000 per request, `HudocClient.list_itemids`) and fetches
what paging missed by id (`itemid="…"` queries,
`HudocClient.iter_records_by_ids`).

Filters used by `lr_echr.query.build_query`:

| Filter                                                                                | Meaning                                                                                                                                                       |
| ------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `contentsitename:ECHR AND (NOT (doctype=PR OR doctype=HFCOMOLD OR doctype=HECOMOLD))` | case law only (no press releases, no statements of facts in the legacy format), as the HUDOC web interface does                                               |
| `respondent="CHE"`                                                                    | respondent state, ISO alpha-3; left out for every State (`--respondent all`, the leading-case searches)                                                       |
| `importance="1"`                                                                      | importance: `1` key case, `2` level 1, `3` level 2, `4` level 3 (see [Scope](#scope))                                                                         |
| `documentcollectionid2="JUDGMENTS"`                                                   | collection: `JUDGMENTS`, `DECISIONS`, `REPORTS`, or a formation: `GRANDCHAMBER`, `CHAMBER`, `COMMITTEE`, `ADMISSIBILITY`, `ADMISSIBILITYCOM`, `DECCOMMISSION` |
| `languageisocode="FRE"`                                                               | document language (`FRE`, `ENG`; `GER`, `ITA` for translations)                                                                                               |
| `kpdate>="2000-01-01T00:00:00.0Z"`                                                    | judgment/decision date, bounds inclusive                                                                                                                      |
| `article="5"`                                                                         | Convention article; `5` also matches `5-1`, `5-1-c`, …; `5-5` is Article 5 § 5; `P1-1` is Article 1 of Protocol No. 1                                         |
| `itemid="001-231077"`                                                                 | one document (`--itemid`)                                                                                                                                     |

Columns read (`lr_echr.query.SELECT_COLUMNS`): `itemid`, `docname`, `appno`,
`doctype`, `doctypebranch`, `documentcollectionid2`, `kpdate`, `judgementdate`,
`decisiondate`, `languageisocode`, `respondent`, `importance`, `conclusion`,
`article`, `ecli`, `separateopinion`, `isplaceholder`, `publishedby` (official
report: `A188`, `Reports 1997-V`, `D.R. 46, p. 123`) and `extractedappno`
(application numbers found in the text, the document's own first).

What HUDOC holds for Switzerland on its case-law site (1 December 2026), and
what is imported:

| Collection                                                 | Documents | Imported                                                                      |
| ---------------------------------------------------------- | --------: | ----------------------------------------------------------------------------- |
| `JUDGMENTS`                                                |     1,255 | French and English; German and Italian on request; other languages not at all |
| `DECISIONS` (Court and Commission)                         |       941 | as above                                                                      |
| `REPORTS` (Commission reports on the merits, Article 31)   |        91 | yes (all French or English)                                                   |
| `RESOLUTIONS` (Committee of Ministers, execution)          |       338 | no: not case law of the Court                                                 |
| `COMMUNICATEDCASES` (statements of facts and questions)    |       232 | no: the parties' positions before any decision                                |
| `CLIN` (legal summaries of the Case-Law Information Note)  |       350 | no: editorial summaries of cases already imported                             |
| press releases, legacy statements of facts (`*COMOLD`, PR) |         0 | excluded by the base filter                                                   |

Judgments and decisions also exist in other languages: 146 German and Italian
documents (translations and summaries by governments and institutes, imported on
request) and about 620 in further languages (not imported). Only French and
English texts are the Court's own.

**Full text**:
`GET https://hudoc.echr.coe.int/app/conversion/docx/html/body?library=ECHR&id=<itemid>`
returns the body of the Word original as an HTML fragment (obfuscated CSS
classes, a `<style>` block and a Cloudflare `<script>`). It answers **204** when
HUDOC has no text for the item.

**Scans**: many decisions and reports of the 1980s and 1990s exist on HUDOC only
as scanned pages. Their HTML body holds page images and no text (`pdfOutput_`
classes, `<img>` tags), but the PDF rendition
`GET https://hudoc.echr.coe.int/app/conversion/pdf/?library=ECHR&id=<itemid>&filename=<itemid>.pdf`
usually carries an OCR text layer. When the HTML yields no text, the client
reads that layer with `pypdf` and the document is flagged `ocr: true`. The OCR
text keeps its recognition errors (`requeranl`, `I'article`): it is searchable
and holds the reasoning, but words and figures may be misread — the claim of
`30 000 CHF` in K.W. c. Suisse (001-87911) reads `30 000 CHF` in some places of
the OCR layer and `30 (XX) CHF` in others. Check amounts, dates and quotations
against the scan on HUDOC (`url`) before relying on them. The German and Italian
summaries (`--languages ger,ita`) are published as PDFs only; their text also
comes from the PDF text layer and is flagged `ocr: true`, although that layer is
usually the exact text.

Some scans have no usable text: the page images alone, or a text layer in a font
without a Unicode map, which extracts as runs of `~` (001-82146, 001-82109,
001-82132, 001-82163, 001-82168). A text layer counts as readable when at least
half of its visible characters are letters and at least half of its tokens hold
a two-letter word; real OCR text, even poor, is above 90% letters, `~` layers
are at 0%. Unreadable scans are reported as "scans without a text layer (need
OCR, never imported)": re-running does not help, only running OCR on the page
images would. For Switzerland, 37 documents are unreadable scans: 26 Commission
reports and 6 decisions that are page images only, and the 5 `~` decisions
above.

### Placeholders, languages and twins

The French and English versions of a case are separate HUDOC documents with
their own `itemid`, and both are imported. A judgment is often delivered in one
official language only; HUDOC then lists the other language as a **placeholder**
(`isplaceholder="True"`, `application="NULL"`) whose text answers 204 until a
translation is published. The importer skips placeholders without downloading
anything and reports them; a later run picks them up once HUDOC publishes the
text.

Old Commission decisions were printed in the bilingual _Decisions and Reports_
(DR). HUDOC often files one scan of such a page under both languages: the French
and the English entry hold the same OCR text, so one of them is mislabelled.
Other pairs hold the clean text under one entry and a scan of the same decision,
in the same language, under the other. The importer handles both
(`lr_echr.twins.resolve_twins`, per decision date):

- documents concerning the same application(s), date and kind of document are
  **twins** when their texts are identical or in the same language;
- the language of a scan is detected from its function words (`le`, `de`, `the`,
  `of`, …: at least 20 hits and 1.5 times the runner-up); when it clearly
  differs from HUDOC's label, the detected language is used for the document,
  its court name and its citation;
- of a set of twins one document is kept: complete rather than truncated, HTML
  rather than OCR, labelled by HUDOC in the language of its text, the longest;
  the others are not indexed (and are deleted if an earlier run indexed them).
  The kept document lists them in `duplicate_itemids`, so `--skip-existing` does
  not bring them back.

A scan is flagged `truncated: true` when its text stops in the middle of a
sentence: the last real paragraph (page numbers and smudges ignored) is prose —
at least 120 characters, mostly lower case, without an operative formula — and
ends without final punctuation. 001-76799 (Schenk, French entry) holds the
French decision and the first pages of the English one, cut mid-sentence.
Endings that often lack a full stop in complete documents are not judged:
operative parts (`DECLARE LA REQUETE IRRECEVABLE`, `- declares admissible …`),
lists of Commission members, and the procedure tables that close Commission
reports; judging every last paragraph flagged 28 scans, 25 of them complete. The
check favours precision: a scan cut inside such a list or table is not flagged.
Requiring the operative part instead (`DÉCLARE LA REQUÊTE IRRECEVABLE`,
`For these reasons`) was tried and dropped: 38 complete OCR Commission decisions
do not contain it in a recognisable form (DR prints, OCR errors).

For Switzerland, 74 entries are duplicates of another entry (identical bilingual
scans, and scans of decisions HUDOC also has as clean text); 3 imported scans
are flagged `truncated` (001-76799 Schenk, 001-86747 Martin, 001-74162 Peyer).

### Politeness and failures

`lr_echr.HudocClient` spaces requests by at least one second (`--min-interval`),
sends a descriptive `User-Agent`, uses a 10 s connect / 120 s read timeout, and
retries connection errors, timeouts and HTTP 429/5xx (and Cloudflare 52x) up to
four times with exponential backoff (2, 4, 8, 16 s), honouring `Retry-After` up
to 600 s. HTTP 403 (Cloudflare challenge) is not retried.

When HUDOC keeps refusing — five requests in a row ending in 403 or in a
retryable error after all retries, or a `Retry-After` above 600 s — the client
raises `HudocUnavailable` and sends no further request. The import then stops,
indexes what it fetched until then and exits with an error
(`Import stopped: …; re-run with --skip-existing to resume`) instead of trying
every remaining document.

## Scope

A Swiss lawyer needs every case against Switzerland and the Court's statements
of principle, which mostly come from cases against other States (Salduz v.
Turkey, Ibrahim and Others v. the United Kingdom). HUDOC grades every judgment
and decision by importance:

| Code | HUDOC level | Meaning                                                                                                   |
| ---: | ----------- | --------------------------------------------------------------------------------------------------------- |
|  `1` | key case    | selected by the Court as a key case (published in its Reports, or a key case since)                       |
|  `2` | level 1     | a significant contribution to the case law, generally or for one State                                    |
|  `3` | level 2     | goes beyond applying existing case law                                                                    |
|  `4` | level 3     | of little legal interest: applies existing case law; friendly settlements and strike-outs (most of them) |

`import_echr --scope leading` runs these searches of
`lr_echr.scope.leading_scope`, one after the other, each in French and English
and each checked against its own list of ids:

| Part              | HUDOC query                                            | Why                                                                  |
| ----------------- | ------------------------------------------------------ | -------------------------------------------------------------------- |
| `switzerland`     | `respondent=CHE`, judgments, decisions, reports        | every Swiss case, as before (committee, Commission and level 3 too) |
| `grand-chamber`   | `GRANDCHAMBER` (judgments and decisions), every State  | the Court's leading formation, whatever HUDOC graded it (the collection also holds the former plenary Court's judgments) |
| `key-judgments`   | `JUDGMENTS`, importance `1` or `2`, every State        | key cases and level 1 judgments of every formation                   |
| `key-decisions`   | `DECISIONS`, importance `1`, every State               | the few decisions selected as key cases                              |
| `chamber-level-2` | `CHAMBER` (Chamber judgments), importance `3`, every State | judgments that go beyond applying existing case law              |

A document found by several searches (a Grand Chamber key case, a Swiss key
case) is downloaded and counted once; the summary reports how many such repeats
were skipped. `--languages`, `--since`, `--until` and `--article` apply to every
part; `--respondent`, `--collections` and `--importance` cannot be combined with
a scope.

Left out against other States: Chamber judgments of level 3 (applications of
settled case law, friendly settlements, strike-outs), committee judgments
(repetitive cases on well-established case law, almost all level 3),
inadmissibility and strike-out decisions that are not key cases, and, as for
Switzerland, communicated cases, resolutions and the Case-Law Information Note.
They would more than double the import for little legal interest and add noise
to the research candidates and to the project workflow's clusters. They can be
added later without changing anything else, for example the level 3 Chamber
judgments:

```bash
python manage.py import_echr --respondent all --collections chamber --importance 4 --skip-existing
```

**Size and duration (estimates).** HUDOC's own counts were not available from
the development container, so the figures below are estimates from the Court's
published totals and the ratios of the Swiss documents (documents per case,
untranslated placeholders), within about ±30 %:

| Part                                                    | Documents (fr + en, placeholders included) |
| ------------------------------------------------------- | -----------------------------------------: |
| `switzerland` (counted on 1 December 2026, imported)    |                                      1,517 |
| `grand-chamber`, `key-judgments`, `key-decisions`       |                                     ~8,200 |
| `chamber-level-2`                                       |                                     ~7,900 |
| left out: Chamber judgments of level 3                  |                                     ~9,200 |

That is about 16,000 documents and at most one text request each (a placeholder
or a document already indexed costs none, an old scan two), plus three requests
per 1,000 documents for paging and the id check, and retries: about 16,500
requests, five
hours at the 1.13 s per request measured on the Swiss import, five to seven
hours with HUDOC's slower moments. The level 3 Chamber judgments would add three
to four hours.

`--count-only` prints HUDOC's count for each part (one request each) and stops;
run it first. It also checks the `importance` filter, whose syntax follows the
other filters but was not tried against the live service: if `key-judgments`
reports as many documents as the whole `JUDGMENTS` collection (tens of
thousands), HUDOC ignored the filter, and the import must not be started.

## Document schema

Documents follow the case-law schema of
[legal-research.md](legal-research.md#case-law-indexes); `_id` and `record_key`
are the HUDOC `itemid`.

| Field                    | Example (fr)                                                                                                                                       | Source                                                                                                                                                                                                                |
| ------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `record_key`             | `001-231077`                                                                                                                                       | `itemid`                                                                                                                                                                                                              |
| `document_text`          | full text, paragraphs separated by a blank line                                                                                                    | HTML body or OCR layer, see below                                                                                                                                                                                     |
| `document`               | `""`                                                                                                                                               | the viewer renders the plain text                                                                                                                                                                                     |
| `collector_name`         | `echr`                                                                                                                                             | index name                                                                                                                                                                                                            |
| `decision_date`          | `2024-02-20`                                                                                                                                       | `kpdate`, else `judgementdate` / `decisiondate`                                                                                                                                                                       |
| `decision_type`          | `36609/16` (several: `38204/19, 30379/21, 30786/21`)                                                                                               | `application_numbers`                                                                                                                                                                                                 |
| `procedure_type`         | `Arrêt (Chambre)`, `Judgment (Grand Chamber)`, `Décision (Comité)`, `Décision de la Commission`, `Rapport de la Commission`                        | collection, `doctypebranch`, date                                                                                                                                                                                     |
| `descriptors`            | `Droit à la liberté et à la sûreté; Aliéné; Contrôle à bref délai`                                                                                 | Convention rights and keywords named in `conclusion`                                                                                                                                                                  |
| `standards`              | `art. 3 CEDH; art. 5 § 1 let. e CEDH; art. 5 § 4 CEDH`                                                                                             | `article`, most specific codes only                                                                                                                                                                                   |
| `result`                 | `Violation de l'article 5 - Droit à la liberté et à la sûreté`                                                                                     | `conclusion` without its bracketed details                                                                                                                                                                            |
| `summary`                | the full `conclusion`                                                                                                                              | `conclusion`                                                                                                                                                                                                          |
| `language`               | `fr` / `en` (`de` / `it` for translations)                                                                                                         | `languageisocode`, corrected for mislabelled scans                                                                                                                                                                    |
| `court`                  | `Cour européenne des droits de l'homme` / `European Court of Human Rights`; `Commission européenne des droits de l'homme` for Commission documents |                                                                                                                                                                                                                       |
| `canton`                 | `""`                                                                                                                                               |                                                                                                                                                                                                                       |
| `citation`               | `I.L. c. Suisse (n° 2), n° 36609/16, 20 février 2024`                                                                                              | see below                                                                                                                                                                                                             |
| `url`                    | `https://hudoc.echr.coe.int/fre?i=001-231077` (`eng?i=` in English)                                                                                |                                                                                                                                                                                                                       |
| `title`                  | `L'affaire concerne la régularité de la détention du requérant …`                                                                                  | first sentence of the case summary (`SUBJECT MATTER OF THE CASE`, `INTRODUCTION`, `OBJET DE L'AFFAIRE`), else of the complaints (`GRIEFS`, `COMPLAINTS`) or the 1990s summary page, else `result`, else the case name |
| `ecli`                   | `ECLI:CE:ECHR:2024:0220JUD003660916`                                                                                                               | `ecli`                                                                                                                                                                                                                |
| `importance`             | `1` (key case), `2` (level 1) … `4` (level 3)                                                                                                      | `importance`                                                                                                                                                                                                          |
| `grand_chamber`          | `true` for a judgment or decision of the Grand Chamber (`doctypebranch` `GRANDCHAMBER`; the former plenary Court's judgments, filed as Chamber, are `false`) | `doctypebranch`                                                                                                                                                                                                       |
| `articles`               | `["3", "5", "5-1", "5-1-e", "5-4"]`                                                                                                                | `article` (HUDOC notation, for exact filters)                                                                                                                                                                         |
| `application_numbers`    | `["36609/16"]`                                                                                                                                     | `appno`; when empty, the number in the header (`sur la requête N° 23549/94`), else the first of `extractedappno`                                                                                                      |
| `respondents`            | `["CHE"]`                                                                                                                                          | `respondent`                                                                                                                                                                                                          |
| `ocr`                    | `false`; `true` when the text is the OCR layer of a scan (may contain recognition errors)                                                          | text source                                                                                                                                                                                                           |
| `truncated`              | `false`; `true` for a scan whose text stops mid-sentence                                                                                           | text                                                                                                                                                                                                                  |
| `extracts`               | `false`; `true` when only extracts were published in the official reports                                                                          | `publishedby`, title                                                                                                                                                                                                  |
| `unofficial_translation` | `false`; `true` for German/Italian documents and titles marked `[… Translation]` / `[Traduction …]`                                                | language, title                                                                                                                                                                                                       |
| `credit`                 | `© ECHR-CEDH`, or the translator's credit (see [Terms of use](#terms-of-use))                                                                     | required credit                                                                                                                                                                                                       |
| `duplicate_itemids`      | `[]`; the ids of twin entries this document replaces                                                                                               | see [twins](#placeholders-languages-and-twins)                                                                                                                                                                        |

`respondents`, `importance` and `grand_chamber` are what the research search
ranks by (see [Search and RAG behaviour](#search-and-rag-behaviour)). Documents
imported before `grand_chamber` existed (the Swiss import of 1 December 2026)
lack it until they are downloaded again; the ranking does not need it for them,
since a case against Switzerland already gets the largest factor.

`decision_type`, `procedure_type` and `result` stay within 256 characters, the
size of the `Document` columns the project workflow copies them into, and
`standards` within 512 so the list of provisions stays readable (longer values
end with `…`).

The importer creates the index, when it is missing, with the case-law body of
the other case-law indexes (`lr_search.case_law_index_body()`): `title`,
`descriptors`, `summary` and `document_text` use the `case_law_text` analyzer
(elision of French and Italian articles, lowercase; English text is tokenised
as before). Every other field is mapped dynamically: `decision_date` becomes a
`date`, booleans `boolean`, `importance` a `long`, and strings `text` with a
`keyword` sub-field. Exact filters on the list fields therefore use the
sub-field: `{"term": {"articles.keyword": "5-5"}}`,
`{"term": {"application_numbers.keyword": "26382/95"}}`,
`{"term": {"respondents.keyword": "CHE"}}`. A `term` query on `articles` itself
searches the analysed text, where `5-5` is two tokens `5`.

### Citations

Citations follow the Court's own style, in the document's language:

| Case                        | French                                                                   | English                                                                     |
| --------------------------- | ------------------------------------------------------------------------ | --------------------------------------------------------------------------- |
| Judgment                    | `Roux c. Suisse, n° 45008/22, 12 novembre 2026`                          | `Roux v. Switzerland, no. 45008/22, 12 November 2026`                       |
| Two applications            | `… nos 1/19 et 2/20, …`                                                  | `… nos. 1/19 and 2/20, …`                                                   |
| Three or more               | `Alonso Radesca et autres c. Suisse, nos 38204/19 et 2 autres, …`        | `Alonso Radesca and Others v. Switzerland, nos. 38204/19 and 2 others, …`   |
| Grand Chamber               | `Neulinger et Shuruk c. Suisse [GC], n° 41615/07, 6 juillet 2010`        | `Neulinger and Shuruk v. Switzerland [GC], no. 41615/07, 6 July 2010`       |
| Court decision              | `Clavien c. Suisse (déc.), n° 16730/15, 12 septembre 2017`               | `… (dec.), no. …`                                                           |
| Commission decision         | `P.S. c. Suisse, n° 12425/86, décision de la Commission du 2 avril 1990` | `…, Commission decision of 2 April 1990`                                    |
| … published in DR           | `…, décision de la Commission du 2 avril 1990, DR 65, p. 123`            | `…, Commission decision of 2 April 1990, DR 65, p. 123`                     |
| Commission report           | `…, rapport de la Commission du 2 avril 1990`                            | `…, Commission's report of 2 April 1990`                                    |
| Judgment before 1 Nov. 1998 | `Schenk c. Suisse, 12 juillet 1988, série A n° 140`                      | `X v. Switzerland, 24 June 1997, Reports of Judgments and Decisions 1997-V` |
| Published judgment, later   | `…, n° 16730/15, 24 juin 2010, CEDH 2010 (extraits)`                     | `…, no. 16730/15, 24 June 2010, ECHR 2010 (extracts)`                       |
| Numbered case               | `I.L. c. Suisse (n° 2), …`                                               | `I.L. v. Switzerland (no. 2), …`                                            |
| No applicant in the title   | `Requête n° 16730/15 c. Suisse (déc.), 12 septembre 2017`                | `Application no. 16730/15 v. Switzerland (dec.), …`                         |

German and Italian translations are cited in their language
(`Brun gegen Schweiz (Entsch.), Nr. 16730/15, 12. September 2017`,
`Brun c. Svizzera (dec.), n. 16730/15, 12 settembre 2017`). The first day of a
month is written `1er` in French. Decisions taken before 1 November 1998 (when
the permanent Court started) are Commission decisions, whatever HUDOC's
formation code says, except those of the Protocol No. 9 screening panel.

Judgments of the former Court are cited, as the Court does, by date and official
report without the application number: Series A (`A188` → `série A n° 188` /
`Series A no. 188`) until 1995, then _Reports of Judgments and Decisions_
(`Reports 1997-V`). From 1999 the reports are cited `ECHR 2010-V` /
`CEDH 2010-V`; a judgment published only in extracts gets `(extracts)` /
`(extraits)` (from `publishedby` or the title's `[Extracts]`) and
`extracts: true`. Commission decisions published in _Decisions and Reports_ add
`DR <volume>, p. <page>`.

HUDOC stores case titles in capitals
(`AFFAIRE ALONSO RADESCA ET AUTRES c. SUISSE`). The applicant's name is taken as
spelled in the judgment's opening line
(`En l'affaire Mouvement raëlien suisse c. Suisse,`) when it matches the title;
otherwise the title is title-cased with care for initials, spaced or not
(`K. W.` → `K.W.`, `M. Z. ET N. Z.` → `M.Z. et N.Z.`, `E.L., R.L. and J.O.-L.`),
acronyms (`NML Capital Ltd et EM Limited`), `Mc` (`McDonald`), joining words
(`et`, `and`, `von`, `gegen`), bracketed acronyms (`(VgT)`, `(SSR)`), company
forms (`AG`, `SA`, `GmbH`, `Inc.`), `et al.` and `and others` (`et autres` /
`and Others`). `Mac` is left as title case (`Macalin`, `Machado` and `Mack` are
not `MacX` names). Annotations such as `[Extracts]` or
`– [Traduction française] …` are dropped; joined cases (`A v. X ; B v. X`) are
cited by the first one.

The respondent is taken from the title, in its order and with the name used at
the time: `Küçük c. Turquie et Suisse`,
`E.T. and N.T. v. Switzerland and Italy`, `Altieri c. France, Chypre et Suisse`,
`Boivin v. 34 member States of the Council of Europe`, `X. v. Turkey`; a title
in the other language (mislabelled scans) is translated (`P.S. c. SUISSE` →
`P.S. v. Switzerland`). German and Italian citations, and titles that only hold
an ISO code (`c. CHE`), use the ISO codes (`Schweiz`, `Svizzera`).

Some Commission decisions have no applicant in their title (`c. CHE`, 001-82028,
001-84096; `v. SWITZERLAND`, 001-81520). The applicant is then read from the
document header (`K . c/SUISSE`, `by H. M. against Switzerland`,
`présentée par P.S. contre la Suisse`); when there is none, the application
stands for the name (`Requête n° 16730/15 c. Suisse`). HUDOC has no `appno` for
001-5657, 001-24916 and 001-25894; their number comes from the header or from
`extractedappno`.

### Text

`lr_echr.text.html_to_text` keeps one paragraph per HTML block, separated by a
blank line, and line breaks inside a paragraph (judge lists) as single newlines.
It drops the stylesheet and scripts, applies the stylesheet's
`text-transform: uppercase` classes (HUDOC renders small capitals that way;
without it the text read `the COURt`, `qualitÉ`), turns non-breaking and Word
spacing into plain spaces, removes soft hyphens and zero-width characters,
restores the numbering Word keeps in list markup (`1. Declares …`,
`(a) that the respondent State …`) and writes annex table rows as
`cell | cell | cell`. Older documents (Commission decisions, early judgments)
were typed with a hard line break on every line; when at least 30% of the lines
look wrapped, the lines are joined back into paragraphs (a line continues when
it is at least 45 characters long, does not end a sentence — a `;` followed by a
lower-case line does not — and the next line is neither a numbered paragraph of
up to three digits nor an all-capitals heading).

`lr_echr.text.pdf_to_text` reads the OCR layer of scans line by line, drops page
numbers and running headers (`23`, `- 2 -`, `23565/94 - 2 -`), joins the lines
into paragraphs with the same rules, and returns nothing for an unreadable
layer.

## Importing

```bash
cd src/backend
python manage.py import_echr --scope leading --count-only     # HUDOC's count per part
python manage.py import_echr --scope leading --skip-existing  # Swiss cases + leading case law
python manage.py import_echr                          # every Swiss case, FR + EN
python manage.py import_echr --article 5 --limit 5 --dry-run
python manage.py import_echr --skip-existing          # what is new since the last run
python manage.py import_echr --since-days 45 --skip-existing true  # weekly cron: recent Swiss cases
python manage.py import_echr --itemid 001-231077      # re-download one document
python manage.py import_echr --languages ger,ita      # add the translations
makim echr.import --scope leading --skip-existing true
makim echr.import --since-days 45 --skip-existing true
makim echr.import --article 5-5
```

| Option            | Default                       | Meaning                                                                                                                         |
| ----------------- | ----------------------------- | ------------------------------------------------------------------------------------------------------------------------------- |
| `--scope`         | none                          | `leading`: the searches of [Scope](#scope) one after the other; not with `--respondent`, `--collections`, `--importance`        |
| `--respondent`    | `CHE`                         | respondent state(s), ISO alpha-3, comma-separated; `all` for every State                                                        |
| `--languages`     | `fre,eng`                     | HUDOC languages; `ger`, `ita` add the unofficial translations                                                                   |
| `--collections`   | `judgments,decisions,reports` | collections or formations (`grandchamber`, `chamber`, `committee`, …)                                                           |
| `--importance`    | any                           | HUDOC importance codes, comma-separated (`1` key case, `2` to `4` levels 1 to 3)                                                |
| `--since/--until` | none                          | inclusive date bounds (ISO dates)                                                                                               |
| `--since-days`    | none                          | documents dated in the last N days: `--since` today less N, computed at each run (for a cron line); not with `--since`          |
| `--article`       | all                           | Convention articles in HUDOC notation (`5`, `5-5`, `P1-1`), comma-separated                                                     |
| `--itemid`        | none                          | only these documents (comma-separated ids), e.g. to refresh corrected texts                                                     |
| `--limit`         | `0` (no limit)                | stop after N imported documents                                                                                                 |
| `--index`         | `echr`                        | target index                                                                                                                    |
| `--skip-existing` | off                           | do not download documents already in the index (or replaced by a twin); resumes an interrupted run; also `--skip-existing true` |
| `--bulk-size`     | `100`                         | documents per `_bulk` request                                                                                                   |
| `--min-interval`  | `1.0`                         | seconds between HUDOC requests                                                                                                  |
| `--dry-run`       | off                           | fetch and map, print three documents, write nothing                                                                             |
| `--count-only`    | off                           | print HUDOC's count for each search (one request each) and stop; neither downloads nor touches Elasticsearch                    |

Documents are written with `elasticsearch.helpers.streaming_bulk` under their
`itemid`, so re-running overwrites instead of duplicating; documents that no
longer have text, and twins, are deleted. The run ends with a summary and the
lists of documents without text, unreadable scans, documents HUDOC no longer
lists, failures and missing documents.

The command **exits with an error** (non-zero status) when:

- a document failed (download error, mapping error, rejected by Elasticsearch);
- documents HUDOC lists were never read, even after fetching them by id
  (`missing: …`), or the list of ids could not be read to check;
- HUDOC keeps refusing requests (`Import stopped: …`, see
  [Politeness and failures](#politeness-and-failures)).

A search page that keeps failing is not an error by itself: the run goes on with
the list of ids and fetches the rest by id (`Search stopped early: …`,
`N documents missed by paging; fetching them.`); it fails only if that does not
recover every document. Documents without text yet ("re-run later") and
unreadable scans are reported but do not fail the run.

With `--scope leading`, a failing document or a failing search does not stop the
run either: the failure is reported (`failed: HUDOC search failed, documents may
be missing (key-decisions): …`) and the next part runs; the command exits with
an error at the end, and re-running the same command with `--skip-existing`
downloads only what is still missing. Only HUDOC refusing requests stops the
run early. An interrupted run (container restart, `Ctrl-C`) is resumed the same
way: what was indexed until then is not downloaded again.

The full Swiss import of 1 December 2026 ended with
`Imported 1249 documents into 'echr' (118 of them OCR text of scans, 3 truncated; 1517 read from HUDOC, 0 already indexed, 157 untranslated placeholders, 74 duplicate language twins, 0 without text, 37 unreadable scans, 0 failed).`
and took about 30 minutes at one request per second (exit status 0).

### Keeping the index current

Two scheduled runs keep the index current, both with `--skip-existing`, so they
download only what the index lacks:

- **Weekly, the new Swiss cases**: `import_echr --since-days 45 --skip-existing
  true` asks HUDOC for the Swiss judgments and decisions dated in the last 45
  days (`--since` set to today less 45 days at each run). HUDOC dates a document
  with the day of the judgment or decision, and a decision often appears there
  weeks after that day; 45 days covers that delay and a week the run missed.
  The list and its id check cost about three requests, plus one per new
  document, at one request per second: under a minute most weeks.
- **Monthly, new translations and the leading case law**:
  `import_echr --scope leading --skip-existing true` (no `--since`) reads the
  full lists of every part of [Scope](#scope), the Swiss cases included (two
  requests per 1,000 documents, and one for the id check: about 50 requests),
  and downloads only what is not indexed: new leading judgments and decisions
  against every State, cases graded into the scope after delivery, and
  translations published since (placeholders are never indexed, so they are
  picked up as soon as HUDOC serves their text). The weekly window alone is not
  enough: HUDOC dates a translation or a correction with the judgment's date,
  so a translation of a 2019 judgment published this year is outside any
  `--since` window. While the index holds only the Swiss cases, use
  `import_echr --skip-existing true` instead.

On the VM of [deployment-hetzner.md](deployment-hetzner.md) (deploy user's
crontab): the weekly run on Friday morning, after the Court's Tuesday and
Thursday deliveries, and the monthly one on the 2nd, away from the Fedlex
catalogue build of the 1st, the Geneva chambers' update (Monday 03:37) and the
courts' update (Wednesday 05:13). Both take the same lock, so they never run
together:

```cron
# m h dom mon dow
31 5 * * 5 flock -n /tmp/literev-echr-import.lock /home/deploy/deploy/dc.sh exec -T literev python manage.py import_echr --since-days 45 --skip-existing true >> /home/deploy/logs/echr-import.log 2>&1
19 6 2 * * flock -n /tmp/literev-echr-import.lock /home/deploy/deploy/dc.sh exec -T literev python manage.py import_echr --scope leading --skip-existing true >> /home/deploy/logs/echr-import.log 2>&1
```

A run that fails (HUDOC refusing requests, a failed document) exits non-zero and
is resumed by the next one: `--skip-existing` downloads only what is still
missing. Neither run builds section embeddings or Chroma collections: `echr`
uses the generic RAG pipeline ([Search and RAG behaviour](#search-and-rag-behaviour)),
and `embed_sections_to_es` skips it unless named.

What the scheduled runs leave as it is:

- **Importance changes**: the Court grades some judgments, or selects them as
  key cases, after their delivery. `--skip-existing` keeps the indexed
  `importance`; a judgment graded into the scope later is found by the next run.
  A full run without `--skip-existing` (five to seven hours) refreshes every
  document's metadata.
- **Corrected texts**: HUDOC occasionally corrects a published text (rectified
  judgments, better scans) without any visible signal in the metadata.
  `--skip-existing` keeps the indexed version; a plain full run (without
  `--skip-existing`, about 30 minutes) re-downloads everything, and
  `--itemid 001-…,001-…` refreshes known documents.
- **Withdrawn documents** are listed as "no longer listed by HUDOC" and left in
  the index for review.

| Swiss documents (1 December 2026)                                | Count                  |
| ---------------------------------------------------------------- | ---------------------- |
| HUDOC rows in French and English (judgments, decisions, reports) | 1,517                  |
| untranslated placeholders                                        | 157                    |
| duplicate entries of bilingual scans (twins)                     | 74                     |
| scans without a usable text layer                                | 37                     |
| imported                                                         | 1,249 (709 fr, 540 en) |
| of which Commission decisions and reports                        | 601 (65 reports)       |
| of which OCR text of scans                                       | 118 (3 truncated)      |
| concerning Article 5 / Article 5 § 5                             | 224 / 21               |
| dated 2000 or later                                              | 549                    |
| published in extracts                                            | 12                     |

## Search and RAG behaviour

- `echr` is registered with `level="international"`, `canton=""` and
  `section_rag=False`: it appears in the source options, passes
  `validate_selected_indices`, and RAG over an `echr` project uses the generic
  pipeline (`tasks._section_source_for` never looks for a Chroma collection).
  `embed_sections_to_es` skips it unless named explicitly, and
  `rag_section_status` lists it as "generic pipeline by design".
- The project workflow's preprocessing (TF-IDF, clustering) only handles French,
  German and Italian and discards English texts, as it does for any source. The
  search preview (`/api/project/search/preview/`) therefore counts the English
  matches of international sources separately (`unsupported_language_documents`,
  a `language: en` count) and bases `can_cluster` on the documents the pipeline
  can process; the search page says how many matches are in English and will be
  left out. The research assistant searches both languages.
- The research assistant's search of the international level
  (`literev.libs.research.case_law`, `AUTHORITY_FACTORS`) multiplies a
  document's score by the largest of: 2 for a case against Switzerland
  (`respondents.keyword` = `CHE`), 1.5 for a Grand Chamber judgment or decision
  (`grand_chamber`) and for a key case (`importance` 1), 1.25 for a level 1 case
  (`importance` 2); 1 otherwise. For the same text match a Swiss case comes
  first, then the Grand Chamber and key cases, then level 1 cases, then an
  ordinary judgment against another State, which outranks a Swiss case only when
  its text matches more than twice as well. It is a ranking signal, not a
  filter; the federal and cantonal sub-searches are not changed, and the
  cross-encoder (when `RERANK_ENABLED`) gets the same factors. The research
  engine treats a Grand Chamber case as a leading decision when it is against
  Switzerland or a key case (`respondents` and `importance` are passed on with
  each hit), and weights the international level's ranks by its best text
  score against the Swiss courts' (see
  [legal-research.md](legal-research.md#case-law-searches)).
- A project over `echr` now also finds the leading cases against other States;
  their citation names the State (`Salduz c. Turquie [GC]`).
- Boolean queries and date filters work unchanged (`document_text`,
  `decision_date`).
- The document viewer lists `standards` as written (`art. 5 § 1 let. e CEDH`)
  instead of splitting them like the compact cantonal tokens (`CO.336c.al1`).

## Library

`lr_echr` has no Django dependency (`requests`, and `pypdf` for scans, which the
app already installs through `rago`):

| Module     | Contents                                                                                                                                                                                  |
| ---------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `query`    | `HudocQuery` (validated filters, `importance` included), `IMPORTANCE_LEVELS`, `build_query`, `build_itemid_query`, `build_params`, endpoint URLs                                          |
| `scope`    | `ScopePart`, `leading_scope` (the searches of `--scope leading`)                                                                                                                          |
| `client`   | `HudocClient` (`count`, `search_page`, `iter_records`, `list_itemids`, `iter_records_by_ids`, `fetch_html`, `fetch_pdf`, `fetch_text` → `DocumentText`), `HudocError`, `HudocUnavailable` |
| `records`  | `HudocRecord.from_columns` (typed row: kind, formation, dates, placeholder, Commission, publication, translation)                                                                         |
| `text`     | `html_to_text`, `pdf_to_text`, `is_readable`, `detect_language`, `ends_mid_sentence`, `reflow`                                                                                            |
| `citation` | `case_name`, `format_citation`, `publication_reference`, `format_date`, `article_label`, `title_case_name`, …                                                                             |
| `mapping`  | `map_record`, `credit`, `application_numbers` and the conclusion, title and length helpers                                                                                                |
| `twins`    | `Candidate`, `resolve_twins`                                                                                                                                                              |

The tests use small fixtures trimmed from real HUDOC answers
(`libs/lr-echr/tests/fixtures/`: the search rows of eight Swiss documents, six
document bodies and two PDFs: the Article 5 judgment I.L. c. Suisse (n° 2), a
Grand Chamber judgment, a committee judgment with an annex table, a Court
decision, a typewritten Commission decision, the scanned Article 5 § 5 decision
K.W. c. Suisse with its OCR layer, and one page of the `~` scan 001-82146), plus
synthetic rows for the cases the fixtures do not cover (several respondents,
titles without applicant, bilingual twins, translations, official reports, HUDOC
refusing requests, documents lost in paging). `other_states_page.json` is
hand-made in the same shape: ten rows against other States (Salduz and Ibrahim
and Others with their real names, numbers and dates; the others invented) that
the scope tests sort into the parts of `--scope leading` and the rows it leaves
out. They never touch the network.

```bash
pytest libs/lr-echr/tests                                   # makim tests.lib --lib lr-echr
pytest src/backend/literev/tests/test_import_echr.py
```
