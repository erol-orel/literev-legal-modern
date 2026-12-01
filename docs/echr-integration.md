# European Court of Human Rights (HUDOC)

The `echr` source brings the case law of the European Court of Human Rights
(ECtHR) against Switzerland into the app: judgments and decisions of the Court
and the decisions of the former European Commission of Human Rights, in French
and in English, imported from [HUDOC](https://hudoc.echr.coe.int). The research
assistant (see [legal-research.md](legal-research.md)) searches it next to the
federal and cantonal indexes; the project workflow can select it like any other
source.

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

Every imported document carries the credit in its `credit` field
(`© ECHR-CEDH`) and links to the original on HUDOC (`url`). Whether the
deployment's use is covered, or whether the Court's permission must be
requested, is the owner's decision.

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
`itemid` tie-break makes the paging complete (newest first); the client also
de-duplicates by `itemid` and logs a warning when it reads fewer distinct
documents than HUDOC reported.

Filters used by `lr_echr.query.build_query`:

| Filter                                                                                | Meaning                                                                                                                                            |
| ------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| `contentsitename:ECHR AND (NOT (doctype=PR OR doctype=HFCOMOLD OR doctype=HECOMOLD))` | case law only (no press releases, no old Commission reports), as the HUDOC web interface does                                                      |
| `respondent="CHE"`                                                                    | respondent state, ISO alpha-3                                                                                                                      |
| `documentcollectionid2="JUDGMENTS"`                                                   | collection: `JUDGMENTS`, `DECISIONS`, or a formation: `GRANDCHAMBER`, `CHAMBER`, `COMMITTEE`, `ADMISSIBILITY`, `ADMISSIBILITYCOM`, `DECCOMMISSION` |
| `languageisocode="FRE"`                                                               | document language (`FRE`, `ENG`)                                                                                                                   |
| `kpdate>="2000-01-01T00:00:00.0Z"`                                                    | judgment/decision date, bounds inclusive                                                                                                           |
| `article="5"`                                                                         | Convention article; `5` also matches `5-1`, `5-1-c`, …; `5-5` is Article 5 § 5; `P1-1` is Article 1 of Protocol No. 1                              |

Columns read (`lr_echr.query.SELECT_COLUMNS`): `itemid`, `docname`, `appno`,
`doctype`, `doctypebranch`, `documentcollectionid2`, `kpdate`, `judgementdate`,
`decisiondate`, `languageisocode`, `respondent`, `importance`, `conclusion`,
`article`, `ecli`, `separateopinion`, `isplaceholder`.

**Full text**:
`GET https://hudoc.echr.coe.int/app/conversion/docx/html/body?library=ECHR&id=<itemid>`
returns the body of the Word original as an HTML fragment (obfuscated CSS
classes, a `<style>` block and a Cloudflare `<script>`). It answers **204** when
HUDOC has no text for the item.

**Scans**: many decisions of the 1980s and 1990s (mostly Commission decisions)
exist on HUDOC only as scanned pages. Their HTML body holds page images and no
text (`pdfOutput_` classes, `<img>` tags), but the PDF rendition
`GET https://hudoc.echr.coe.int/app/conversion/pdf/?library=ECHR&id=<itemid>&filename=<itemid>.pdf`
carries the OCR text layer. When the HTML yields no text, the client reads that
layer with `pypdf` and the document is flagged `ocr: true`. The OCR text keeps
its recognition errors (`requeranl`, `I'article`), but it is searchable and
holds the reasoning and the amounts. For Switzerland, 191 of the 1,269
non-placeholder documents are scans: 185 have an OCR layer and are imported
(among them K.W. c. Suisse, 1997, on compensation under Article 5 § 5), 6 are
page images without any text layer and are reported as "without text".

### Placeholders and languages

The French and English versions of a case are separate HUDOC documents with
their own `itemid`, and both are imported. A judgment is often delivered in one
official language only; HUDOC then lists the other language as a **placeholder**
(`isplaceholder="True"`, `application="NULL"`) whose text answers 204 until a
translation is published. The importer skips placeholders without downloading
anything and reports them; a later run picks them up once HUDOC publishes the
text. For Switzerland, 157 of the 1,426 French and English documents were
placeholders in November 2026.

### Politeness

`lr_echr.HudocClient` spaces requests by at least one second (`--min-interval`),
sends a descriptive `User-Agent`, uses a 10 s connect / 120 s read timeout, and
retries connection errors, timeouts and HTTP 429/5xx (and Cloudflare 52x) up to
four times with exponential backoff (2, 4, 8, 16 s), honouring `Retry-After`.
Other errors fail that document only.

## Document schema

Documents follow the case-law schema of
[legal-research.md](legal-research.md#case-law-indexes); `_id` and `record_key`
are the HUDOC `itemid`.

| Field                 | Example (fr)                                                                                                                                       | Source                                                                                                                                                                                                                |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `record_key`          | `001-231077`                                                                                                                                       | `itemid`                                                                                                                                                                                                              |
| `document_text`       | full text, paragraphs separated by a blank line                                                                                                    | HTML body, see below                                                                                                                                                                                                  |
| `document`            | `""`                                                                                                                                               | the viewer renders the plain text                                                                                                                                                                                     |
| `collector_name`      | `echr`                                                                                                                                             | index name                                                                                                                                                                                                            |
| `decision_date`       | `2024-02-20`                                                                                                                                       | `kpdate`, else `judgementdate` / `decisiondate`                                                                                                                                                                       |
| `decision_type`       | `36609/16` (several: `38204/19, 30379/21, 30786/21`)                                                                                               | `appno`                                                                                                                                                                                                               |
| `procedure_type`      | `Arrêt (Chambre)`, `Judgment (Grand Chamber)`, `Décision (Comité)`, `Décision de la Commission`                                                    | collection, `doctypebranch`, date                                                                                                                                                                                     |
| `descriptors`         | `Droit à la liberté et à la sûreté; Aliéné; Contrôle à bref délai`                                                                                 | Convention rights and keywords named in `conclusion`                                                                                                                                                                  |
| `standards`           | `art. 3 CEDH; art. 5 § 1 let. e CEDH; art. 5 § 4 CEDH`                                                                                             | `article`, most specific codes only                                                                                                                                                                                   |
| `result`              | `Violation de l'article 5 - Droit à la liberté et à la sûreté`                                                                                     | `conclusion` without its bracketed details                                                                                                                                                                            |
| `summary`             | the full `conclusion`                                                                                                                              | `conclusion`                                                                                                                                                                                                          |
| `language`            | `fr` / `en`                                                                                                                                        | `languageisocode`                                                                                                                                                                                                     |
| `court`               | `Cour européenne des droits de l'homme` / `European Court of Human Rights`; `Commission européenne des droits de l'homme` for Commission decisions |                                                                                                                                                                                                                       |
| `canton`              | `""`                                                                                                                                               |                                                                                                                                                                                                                       |
| `citation`            | `I.L. c. Suisse (n° 2), n° 36609/16, 20 février 2024`                                                                                              | see below                                                                                                                                                                                                             |
| `url`                 | `https://hudoc.echr.coe.int/fre?i=001-231077` (`eng?i=` in English)                                                                                |                                                                                                                                                                                                                       |
| `title`               | `L'affaire concerne la régularité de la détention du requérant …`                                                                                  | first sentence of the case summary (`SUBJECT MATTER OF THE CASE`, `INTRODUCTION`, `OBJET DE L'AFFAIRE`), else of the complaints (`GRIEFS`, `COMPLAINTS`) or the 1990s summary page, else `result`, else the case name |
| `ecli`                | `ECLI:CE:ECHR:2024:0220JUD003660916`                                                                                                               | `ecli`                                                                                                                                                                                                                |
| `importance`          | `1` (key case) … `4`                                                                                                                               | `importance`                                                                                                                                                                                                          |
| `articles`            | `["3", "5", "5-1", "5-1-e", "5-4"]`                                                                                                                | `article` (HUDOC notation, for exact filters)                                                                                                                                                                         |
| `application_numbers` | `["36609/16"]`                                                                                                                                     | `appno`                                                                                                                                                                                                               |
| `respondents`         | `["CHE"]`                                                                                                                                          | `respondent`                                                                                                                                                                                                          |
| `ocr`                 | `false`; `true` when the text is the OCR layer of a scan (may contain recognition errors)                                                          | text source                                                                                                                                                                                                           |
| `credit`              | `© ECHR-CEDH`                                                                                                                                     | required credit                                                                                                                                                                                                       |

`decision_type`, `procedure_type` and `result` stay within 256 characters and
`standards` within 512, the sizes of the `Document` columns the project workflow
copies them into (longer values end with `…`).

The index uses dynamic mapping like the other case-law indexes (`decision_date`
becomes a `date`, text fields `text` with a `keyword` sub-field).

### Citations

Citations follow the Court's own style, in the document's language:

| Case                | French                                                                   | English                                                                   |
| ------------------- | ------------------------------------------------------------------------ | ------------------------------------------------------------------------- |
| Judgment            | `Roux c. Suisse, n° 45008/22, 12 novembre 2026`                          | `Roux v. Switzerland, no. 45008/22, 12 November 2026`                     |
| Two applications    | `… nos 1/19 et 2/20, …`                                                  | `… nos. 1/19 and 2/20, …`                                                 |
| Three or more       | `Alonso Radesca et autres c. Suisse, nos 38204/19 et 2 autres, …`        | `Alonso Radesca and Others v. Switzerland, nos. 38204/19 and 2 others, …` |
| Grand Chamber       | `Neulinger et Shuruk c. Suisse [GC], n° 41615/07, 6 juillet 2010`        | `Neulinger and Shuruk v. Switzerland [GC], no. 41615/07, 6 July 2010`     |
| Court decision      | `Clavien c. Suisse (déc.), n° 16730/15, 12 septembre 2017`               | `… (dec.), no. …`                                                         |
| Commission decision | `P.S. c. Suisse, n° 12425/86, décision de la Commission du 2 avril 1990` | `…, Commission decision of 2 April 1990`                                  |
| Numbered case       | `I.L. c. Suisse (n° 2), …`                                               | `I.L. v. Switzerland (no. 2), …`                                          |

The first day of a month is written `1er` in French. Decisions taken before 1
November 1998 (when the permanent Court started) are Commission decisions,
whatever HUDOC's formation code says, except those of the Protocol No. 9
screening panel.

HUDOC stores case titles in capitals
(`AFFAIRE ALONSO RADESCA ET AUTRES c. SUISSE`). The applicant's name is taken as
spelled in the judgment's opening line
(`En l'affaire Mouvement raëlien suisse c. Suisse,`) when it matches the title;
otherwise the title is title-cased with care for initials
(`E.L., R.L. and J.O.-L.`), joining words (`et`, `and`, `von`, `gegen`),
bracketed acronyms (`(VgT)`, `(SSR)`), company forms (`AG`, `SA`, `GmbH`,
`Inc.`) and `Others` (capitalised in English case names). Annotations such as
`[Extracts]` or `– [Traduction française] …` are dropped; joined cases
(`A v. X ; B v. X`) are cited by the first one. The respondent comes from the
ISO codes (`Suisse et Italie`, `the United Kingdom`); more than two states read
`<first> et autres` / `<first> and Others`.

### Text

`lr_echr.text.html_to_text` keeps one paragraph per HTML block, separated by a
blank line, and line breaks inside a paragraph (judge lists) as single newlines.
It drops the stylesheet and scripts, turns non-breaking and Word spacing into
plain spaces, removes soft hyphens and zero-width characters, restores the
numbering Word keeps in list markup (`1. Declares …`,
`(a) that the respondent State …`) and writes annex table rows as
`cell | cell | cell`. Older documents (Commission decisions, early judgments)
were typed with a hard line break on every line; when at least 30% of the lines
look wrapped, the lines are joined back into paragraphs (a line continues when
it is at least 45 characters long, does not end a sentence — a `;` followed by a
lower-case line does not — and the next line is neither a numbered paragraph of
up to three digits nor an all-capitals heading).

`lr_echr.text.pdf_to_text` reads the OCR layer of scans line by line, drops page
numbers and running headers (`23`, `- 2 -`, `23565/94 - 2 -`) and joins the
lines into paragraphs with the same rules.

## Importing

```bash
cd src/backend
python manage.py import_echr                          # every Swiss case, FR + EN
python manage.py import_echr --article 5 --limit 5 --dry-run
python manage.py import_echr --since 2026-01-01 --skip-existing
makim echr.import --article 5-5
```

| Option            | Default               | Meaning                                                                     |
| ----------------- | --------------------- | --------------------------------------------------------------------------- |
| `--respondent`    | `CHE`                 | respondent state(s), ISO alpha-3, comma-separated                           |
| `--languages`     | `fre,eng`             | HUDOC languages                                                             |
| `--collections`   | `judgments,decisions` | collections or formations (`grandchamber`, `chamber`, `committee`, …)       |
| `--since/--until` | none                  | inclusive date bounds (ISO dates)                                           |
| `--article`       | all                   | Convention articles in HUDOC notation (`5`, `5-5`, `P1-1`), comma-separated |
| `--limit`         | `0` (no limit)        | stop after N imported documents                                             |
| `--index`         | `echr`                | target index                                                                |
| `--skip-existing` | off                   | do not download documents already in the index                              |
| `--bulk-size`     | `100`                 | documents per `_bulk` request                                               |
| `--min-interval`  | `1.0`                 | seconds between HUDOC requests                                              |
| `--dry-run`       | off                   | fetch and map, print three documents, write nothing                         |

Documents are written with `elasticsearch.helpers.streaming_bulk` under their
`itemid`, so re-running overwrites instead of duplicating. A document that fails
(download error, mapping error, rejected by Elasticsearch) is skipped and
listed; the run ends with a summary. The full Swiss import of 1 December 2026
ended with
`Imported 1263 documents into 'echr' (185 of them OCR text of scans; 1426 read from HUDOC, 0 already indexed, 157 untranslated placeholders, 6 without text, 0 failed).`
and took about 30 minutes at one request per second (HUDOC answered a few 429s
during the earlier test runs; the client's backoff absorbed them). To stay
current, re-run with `--since` set a few months back and `--skip-existing`;
translations published since the last run are picked up because placeholders are
never indexed.

| Swiss documents (1 December 2026)    | Count                  |
| ------------------------------------ | ---------------------- |
| HUDOC rows, French and English       | 1,426                  |
| untranslated placeholders            | 157                    |
| imported                             | 1,263 (727 fr, 536 en) |
| of which Commission decisions        | 614                    |
| of which OCR text of scans           | 185                    |
| concerning Article 5 / Article 5 § 5 | 230 / 21               |
| dated 2000 or later                  | 550                    |
| image-only scans (no text)           | 6                      |

## Search and RAG behaviour

- `echr` is registered with `level="international"`, `canton=""` and
  `section_rag=False`: it appears in the source options, passes
  `validate_selected_indices`, and RAG over an `echr` project uses the generic
  pipeline (`tasks._section_source_for` never looks for a Chroma collection).
  `embed_sections_to_es` skips it unless named explicitly, and
  `rag_section_status` lists it as "generic pipeline by design".
- The project workflow's preprocessing (TF-IDF, clustering) only handles French,
  German and Italian and discards English texts, as it does for any source; an
  `echr` project therefore clusters the French documents. The research assistant
  searches both languages.
- Boolean queries and date filters work unchanged (`document_text`,
  `decision_date`).

## Library

`lr_echr` has no Django dependency (`requests`, and `pypdf` for scans, which the
app already installs through `rago`):

| Module     | Contents                                                                                                                       |
| ---------- | ------------------------------------------------------------------------------------------------------------------------------ |
| `query`    | `HudocQuery` (validated filters), `build_query`, `build_params`, endpoint URLs                                                 |
| `client`   | `HudocClient` (`count`, `search_page`, `iter_records`, `fetch_html`, `fetch_pdf`, `fetch_text` → `DocumentText`), `HudocError` |
| `records`  | `HudocRecord.from_columns` (typed row: kind, formation, dates, placeholder, Commission)                                        |
| `text`     | `html_to_text`, `pdf_to_text`, `reflow`, `is_hard_wrapped`                                                                     |
| `citation` | `case_name`, `format_citation`, `format_date`, `article_label`, `title_case_name`, …                                           |
| `mapping`  | `map_record` and the conclusion, title and length helpers                                                                      |

The tests use small fixtures trimmed from real HUDOC answers
(`libs/lr-echr/tests/fixtures/`: the search rows of eight Swiss documents, six
document bodies and one PDF: the Article 5 judgment I.L. c. Suisse (n° 2), a
Grand Chamber judgment, a committee judgment with an annex table, a Court
decision, a typewritten Commission decision, and the scanned Article 5 § 5
decision K.W. c. Suisse with its OCR layer) and never touch the network.

```bash
pytest libs/lr-echr/tests                                   # makim tests.lib --lib lr-echr
pytest src/backend/literev/tests/test_import_echr.py
```
