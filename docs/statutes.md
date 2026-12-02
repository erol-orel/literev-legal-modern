# Federal statutes (Fedlex)

The research assistant cites Swiss federal legislation article by article. The
statute index `fedlex_articles` holds the current consolidated text of the
federal acts lawyers use most, one Elasticsearch document per article and
language (fr, de, it), imported from [Fedlex](https://www.fedlex.admin.ch), the
official publication platform of the Confederation. The index schema is part of
the team contract in
[legal-research.md](legal-research.md#statute-index-fedlex_articles).

| Piece                     | Location                                                 |
| ------------------------- | -------------------------------------------------------- |
| Catalogue, client, parser | `libs/lr-fedlex/src/lr_fedlex/` (framework-free)         |
| Citation parser           | `lr_fedlex.parse_reference` / `extract_references`       |
| `StatutePort` store       | `lr_fedlex.ElasticsearchStatuteStore`                    |
| Django adapters           | `src/backend/literev/libs/statutes.py`                   |
| Import command            | `manage.py import_fedlex` (`makim django.import-fedlex`) |
| Staleness check           | `manage.py fedlex_status` (`makim django.fedlex-status`) |
| API                       | `GET /api/project/statutes/<act>/<article>/?lang=fr`     |
| Setting                   | `FEDLEX_INDEX` (alias, default `fedlex_articles`)        |

## Catalogue

`lr_fedlex.CATALOGUE` lists each act with its SR number, ELI path and official
abbreviation and short title in French, German and Italian. SR numbers, ELI
paths and abbreviations were checked against the Fedlex SPARQL endpoint
(`jolux:titleShort` of the act in force).

| SR      | fr           | de          | it           | Other forms accepted            |
| ------- | ------------ | ----------- | ------------ | ------------------------------- |
| 101     | Cst.         | BV          | Cost.        | Cst. féd., Cost. fed.           |
| 210     | CC           | ZGB         | CC           |                                 |
| 220     | CO           | OR          | CO           |                                 |
| 311.0   | CP           | StGB        | CP           |                                 |
| 311.1   | DPMin        | JStG        | DPMin        |                                 |
| 312.0   | CPP          | StPO        | CPP          |                                 |
| 312.1   | PPMin        | JStPO       | PPMin        |                                 |
| 312.5   | LAVI         | OHG         | LAV          |                                 |
| 272     | CPC          | ZPO         | CPC          |                                 |
| 281.1   | LP           | SchKG       | LEF          |                                 |
| 291     | LDIP         | IPRG        | LDIP         |                                 |
| 173.110 | LTF          | BGG         | LTF          |                                 |
| 173.32  | LTAF         | VGG         | LTAF         |                                 |
| 173.71  | LOAP         | StBOG       | LOAP         |                                 |
| 172.021 | PA           | VwVG        | PA           |                                 |
| 142.20  | LEI          | AIG         | LStrI        | LEtr, AuG, LStr (former names)  |
| 142.31  | LAsi         | AsylG       | LAsi         |                                 |
| 741.01  | LCR          | SVG         | LCStr        |                                 |
| 812.121 | LStup        | BetmG       | LStup        |                                 |
| 235.1   | LPD          | DSG         | LPD          | nLPD, nDSG                      |
| 830.1   | LPGA         | ATSG        | LPGA         |                                 |
| 832.20  | LAA          | UVG         | LAINF        |                                 |
| 831.20  | LAI          | IVG         | LAI          |                                 |
| 831.10  | LAVS         | AHVG        | LAVS         |                                 |
| 837.0   | LACI         | AVIG        | LADI         |                                 |
| 822.11  | LTr          | ArG         | LL           |                                 |
| 955.0   | LBA          | GwG         | LRD          |                                 |
| 170.32  | LRCF         | VG          | LResp        |                                 |
| 0.101   | CEDH         | EMRK        | CEDU         | ECHR                            |
| 0.103.2 | Pacte ONU II | UNO-Pakt II | Patto ONU II | Pacte II ONU, Patto II ONU, ... |

Fedlex has no official abbreviation for the UN Covenant on Civil and Political
Rights (SR 0.103.2); the forms above are the ones the Federal Supreme Court
uses. `find_act()` ignores case, dots, spaces and hyphens (`cst`, `Cst.` and
`CST` are the same) and accepts SR numbers (`312.0`, `RS 312.0`). Former names
map to the current act of the same SR number, so a reference to the old LEtr
resolves to the current LEI text. To add an act, append it to `CATALOGUE`
(verify its SR number and abbreviations on Fedlex) and re-run the import.

### Totally revised acts

Some SR numbers were reused by a total revision: the act in force replaced a
repealed act of the same number. `FedlexAct.replaced_on` is the date the current
act came into force and `previous_eli` the repealed act's ELI path;
`act.predates("2021-05-04")` says whether a decision of that date may cite the
old act's numbering, so callers can warn before showing today's article. Only
the current act is indexed.

| SR      | Act          | `replaced_on` | `previous_eli`               |
| ------- | ------------ | ------------- | ---------------------------- |
| 235.1   | LPD / DSG    | 2023-09-01    | `eli/cc/1993/1945_1945_1945` |
| 101     | Cst. / BV    | 2000-01-01    | `eli/cc/1/1_1_1`             |
| 312.0   | CPP / StPO   | 2011-01-01    | `eli/cc/50/685_709_769`      |
| 272     | CPC / ZPO    | 2011-01-01    | `eli/cc/2000/374`            |
| 173.110 | LTF / BGG    | 2007-01-01    | `eli/cc/60/271_269_275`      |
| 173.71  | LOAP / StBOG | 2011-01-01    | `eli/cc/2003/314`            |
| 142.20  | LEI / AIG    | 2008-01-01    | `eli/cc/49/279_279_293`      |
| 142.31  | LAsi / AsylG | 1999-10-01    | `eli/cc/1980/1718_1718_1718` |
| 312.5   | LAVI / OHG   | 2009-01-01    | `eli/cc/1992/2465_2465_2465` |

The CPP and the CPC also replaced the cantonal codes of procedure, so a citation
of "CPP" in a cantonal decision before 2011 usually means the cantonal code.

## Finding the current version

`FedlexClient.current_files(sr)` sends one SPARQL query per act to
`https://fedlex.data.admin.ch/sparqlendpoint` (JOLux ontology):

- the act is the `jolux:ConsolidationAbstract` classified under the SR number
  (`jolux:classifiedByTaxonomyEntry/skos:notation`) without
  `jolux:dateNoLongerInForce`. This matters: SR 312.0 is both the repealed 1934
  PPF and the current CPP;
- its consolidated versions (`jolux:Consolidation`, `jolux:isMemberOf`) are
  published ahead of time (the CPP already has a 2027 version), so the current
  version is the one with the latest `jolux:dateApplicability` on or before
  today. Its `jolux:dateEndApplicability`, set as soon as the next version is
  known, is stored as `valid_until`;
- each version has one expression per language and, per expression, HTML and
  Akoma Ntoso XML manifestations whose file is `jolux:isExemplifiedBy`. File
  names carry a revision suffix (`...-fr-xml-4.xml`), so they are always taken
  from SPARQL. `isExemplifiedByPrivate` points to the intranet and is ignored.
  The result maps each language to its `xml` and `html` file.

If the latest version is not yet published in a language, that language falls
back to its most recent version and the import prints a warning; the
`version_date` field always says which version an article comes from. Downloads
only accept the public filestore host, and every request has a timeout and
retries with exponential backoff on network errors, 429 and 5xx.

## Parsing

`lr_fedlex.parse_act(xml)` reads the Akoma Ntoso file. It was checked on all
catalogue acts in the three languages against the official HTML rendering
(token-identical text apart from the repealed paragraphs and items the parser
drops on purpose). Article counts are the same in the three languages except
where the files differ: the Italian LDIP has 242 articles instead of 244 (arts.
180b and 185a are nested inside 180a and 185a in that file and are skipped), and
the French LBA has 62 instead of 63 (art. 43 is only "…" with a footnote in
French, "Betrifft nur den französischen Text" in German).

- `<article eId="art_429">`: `num`, optional `heading`, `paragraph` children. A
  paragraph has a `num` (absent when the article has a single paragraph) and a
  `content` with `<p>` or a `<blockList>` (`listIntroduction` + `item`s labelled
  `a.`, `a)` or `1.`). Labels are normalised (`1.` → `1`, `a)` → `a`); nested
  lists (CP art. 48 let. a ch. 1–4) are kept inline in the letter's text, with a
  label glued to its text separated again (CPC art. 250 let. c
  `14.réinscription` → `14. réinscription`).
- `StatuteParagraph.text` is the paragraph's own wording (for a list, the
  introductory sentence) and `letters` the list items, in document order: text
  that follows a list (the penalty after the elements of an offence, CEDH art.
  37 al. 1 _Toutefois, la Cour poursuit…_) is an unlabelled trailing entry
  `("", text)`. The article `text` renders one line per paragraph with the items
  inline, in the same order.
- Subdivisions inside an article are flattened into its paragraphs, with their
  own numbers. Only subdivisions whose heading carries a number (the
  Constitution's transitional provisions, art. 196/197, `ch. 1`, `ch. 2`) become
  one paragraph per subdivision; unnumbered group headings (LP art. 219 al. 4
  _Première classe_, _Deuxième classe_) stay as unlabelled entries inside the
  list.
- Footnotes (`<authorialNote>`: amendment history) and editorial marks (the
  Constitution's `*` on provisions with a transitional rule) are removed.
- Marginal notes: an article without its own heading (Civil Code, Criminal Code,
  ...) takes the note of the nearest container that carries one, a `<level>` or
  any element with `fedlex:role="marginal"` (CC art. 861 _Titre de gage_, CO
  art. 784 _Urkunde_). When the container's `<num>` holds the first words of the
  note rather than an enumerator such as `3.` or `IIIa.` (Italian CP art. 126:
  `<num>Vie </num><heading>di fatto</heading>`), they are put back (_Vie di
  fatto_). `notes` keeps the whole chain of container notes and `heading_full`
  joins it with the heading (CP art. 111: `Homicide / Meurtre`), which is what
  search uses. `section_path` lists all containers (`Titre 10 ...`,
  `Chapitre 3 ...`).
- Repealed articles keep only `…`, _Abrogé_ / _Aufgehoben_ / _Abrogato_ or a
  footnote, sometimes for a whole range (`Art. 105 à 107`, `Art. 274 à 274g`).
  They are not indexed (`get` returns nothing); ranges are expanded to count
  them. Repealed paragraphs and list items are dropped, including groups
  (`2bis und 2ter …`, `4 et 5 …`, `2 a …`).
- The Civil Code's final title numbers its articles from 1 again; they are
  indexed as `1 Tit. fin.`, `9a Tit. fin.`, ... and the citation parser maps
  `art. 1 Tit. fin. CC` / `Art. 1 SchlT ZGB` to that designation. Its paragraph
  numbers are encoded as `<sup>` inside the text and are split back into
  paragraphs.
- The other separately numbered blocks of final and transitional provisions
  (`disp_u<n>`: CO transitional provisions of each revision, the Civil Code's
  former marital property law, ...) are not indexed, so `art. 1 disp. trans. CO`
  is never confused with art. 1 CO.
- An article nested inside another article's element (Italian LDIP arts. 180b
  and 185a) is reported in `skipped`; the host keeps its own text and note.

### Words glued in the XML

Fedlex generates the XML and HTML manifestations separately, and the XML
sometimes loses the space between two words (`sil’acte`, `ordonnancespénales`,
`Étatsque`, `beiStraftaten`, `Aktienund`).
`lr_fedlex.repair_articles(articles, html)` compares each parsed article with
the HTML of the same version: a word that occurs nowhere in the HTML document
but is the concatenation of two adjacent words of the same HTML article (or, for
marginal notes and section titles, of the same container heading) is split, with
the HTML's separator (space or hyphen). A one-letter second part is only
accepted before an apostrophe (`si l’acte`) or as a digit (`capoversi 1`), so
`délai(s)` never splits `délais`. The import downloads the HTML next to the XML,
applies the repairs and prints them with `-v 2`; 22 words in the current
catalogue. When the HTML is missing or fails, the XML text is used as is and a
warning is printed.

## Index

Mapping (`lr_fedlex.index_mapping()`, `dynamic: strict`): the fields of the
contract plus `heading_full`. `heading`, `heading_full`, `text`, `act_title` and
`section_path` are analysed by the standard analyzer plus `.fr`, `.de` and `.it`
sub-fields with per-language analyzers (elision for French and Italian, lower
case, stop words, German normalisation, light stemmer). At search time those
sub-fields also expand a small set of legal synonyms (`lr_fedlex.SYNONYMS`:
_détention ↔ privation de liberté_, _Haft ↔ Freiheitsentzug_, _licenciement ↔
résiliation ↔ congé_, _tort moral ↔ réparation morale_, _Genugtuung ↔
Schmerzensgeld_, _licenziamento ↔ disdetta_, ...). Synonyms are applied only at
search time, so changing them needs a rebuild of the analysis settings but not
of the documents. `act_abbrs` is normalised (lower case, without dots, spaces or
hyphens). `paragraphs` is stored but not searched (`text` holds the same
wording). The mapping carries `_meta.lr_fedlex_mapping` (`MAPPING_VERSION`).

Document ids are `{sr}:{lang}:{article}` (`312.0:fr:429`), so an import
overwrites in place.

`url` deep-links to the article in the indexed version on www.fedlex.admin.ch.
Fedlex selects a consolidated version with the `version` query parameter
(`YYYYMMDD`) and uses the article's `eId` as the anchor:
`https://www.fedlex.admin.ch/eli/cc/2010/267/fr?version=20250401#art_429`,
`#art_55_a` for art. 55a, `#art_269_bis` for art. 269bis, `#disp_u1/art_1` for
art. 1 Tit. fin. CC (checked on the rendered pages; the path form
`/eli/cc/2010/267/20250401/fr` is not a page).

### Alias and versioned indexes

`FEDLEX_INDEX` is an alias. The documents live in an index named
`<alias>-<UTC timestamp>`:

- the first import creates such an index and points the alias at it;
- an incremental import (`--acts`, or the whole catalogue without `--recreate`)
  writes into the index behind the alias. It first checks the mapping version
  and fails with a request to rebuild when it differs;
- `import_fedlex --recreate` imports the whole catalogue into a new index and
  swaps the alias in one atomic `_aliases` call only when every act and language
  imported; the same call deletes the previous index (`remove_index`). On any
  failure the new index is deleted and the alias keeps serving the previous
  one. An index created before aliases were used (a concrete index named
  `fedlex_articles`) is replaced the same way. The swap is
  `lr_search.swap_alias`, shared with the court importer: it only deletes
  versions of the alias (`<alias>-<digits>`) or that legacy index, so a rebuild
  of an alias that also points to another index is refused before anything is
  imported. `--recreate` cannot be combined with `--acts`.

After each act and language of an incremental import, documents of that act and
language that are no longer in the current version are deleted, only when the
bulk write had no error and the change is plausible
(`lr_fedlex.stale_delete_refusal`): the act is left untouched and the command
fails when Fedlex returned a version older than the indexed one, or when the new
version would remove at least 3 articles and more than 5% of the indexed ones
(what a partial parse looks like; rebuild with `--recreate` when a large repeal
is real).

## Store (`StatutePort`)

`ElasticsearchStatuteStore(client, index="fedlex_articles")`:

- `get(act, article, lang=...)` accepts any catalogue abbreviation in any
  language or an SR number, and any article form (`429`, `Art. 429`, `335 bis`).
  It fetches the three language versions in one `mget` and returns the requested
  language, otherwise French, then German, then Italian. Abbreviations outside
  the catalogue are looked up in `act_abbrs`. The returned `StatuteArticle`
  carries `section_path` and `valid_until`.
- `search(query, lang=..., size=...)` (`lr_fedlex.search_body`) is a BM25
  `combined_fields` query in `lang` over `heading_full` (boost 2),
  `section_path` and `text`, scored as one field, with an `act_title` match
  (boost 0.5) and a phrase bonus on `text`; it only returns articles in `lang`.
- A missing index, a per-document `mget` error (Elasticsearch answers `mget` on
  a missing index with 200 and an error per document) and failed shards raise
  `StatuteIndexError`; `None` and `[]` always mean that the index is healthy and
  has no such article. The API maps the error to 503.

Search is lexical. It finds the articles whose notes and text use the query's
words or their synonyms, and an article whose marginal note contains the words
outranks the leading provision whose note does not: `droit d'être entendu` ranks
PA 29, LPGA 42, CPP 107 and CPC 53 (all titled _Droit d'être entendu_) before
Cst. 29 (_Garanties générales de procédure_), and
`responsabilité délictuelle dommage` finds CO 50 and 51 before CO 41. The
research engine therefore resolves the legal bases its plan names with `get` and
uses `search` to complete them. `libs/lr-fedlex/tests/test_search_ranking.py`
measures the ranking on a real index (skipped unless `LR_FEDLEX_ES_URL` is set;
the known misses are strict expected failures):

```bash
LR_FEDLEX_ES_URL=http://localhost:9200 pytest libs/lr-fedlex/tests/test_search_ranking.py
```

## Citation parser

`parse_reference(text)` returns the first citation in `text` (or `None`),
`extract_references(text)` all of them with their offsets. Each
`StatuteReference` has `act` (as written), `sr` (when the act is in the
catalogue), `article`, `paragraph`, `letter`, `number` (the first designation of
each kind), `paragraphs`, `letters` and `numbers` (all of them, lists and ranges
expanded), `article_end` (ranges), `following` (`ss`, `ff.`, `segg.`, `s.`) and
`number_first` (`ch. 1 al. 2`, the chiffre before the paragraph).
`format_reference(ref, lang)` writes it back in the usual form of a language
(`Art. 429 Abs. 1 Bst. c StPO`, `art. 140 ch. 1 al. 2 CP`,
`Art. 3 Abs. 2 Bst. b, c und d AIG`), with the final and transitional titles
named per language (`Tit. fin.` / `SchlT` / `Tit. fin.`, `disp. trans.` /
`ÜBest.` / `disp. trans.`).

| Form               | French                        | German                                  | Italian                   |
| ------------------ | ----------------------------- | --------------------------------------- | ------------------------- |
| paragraph / letter | `art. 429 al. 1 let. c`       | `Art. 429 Abs. 1 lit./Bst. c`           | `art. 429 cpv. 1 lett. c` |
| number (chiffre)   | `art. 7 ch. 2`                | `Art. 7 Ziff. 2`                        | `art. 7 n. 2` / `cifra 2` |
| treaty paragraph   | `art. 5 par. 5` / `§ 5`       | `Art. 5 Ziff. 5`                        | `art. 5 par. 5` / `n. 5`  |
| following articles | `art. 41 ss`, `art. 429s.`    | `Art. 41 ff.`                           | `art. 41 (e) segg.`       |
| range              | `art. 429-431`, `429 à 431`   | `Art. 429 bis 431`, `Art. 2 bis Art. 4` | `artt. 429-431`           |
| list               | `art. 429 et 430 CPP`         | `Art. 429 und 430 StPO`                 | `artt. 429 e 430 CPP`     |
| paragraph list     | `art. 41 al. 1 et 2 CO`       | `Art. 5 Abs. 1-3 StPO`                  | `art. 41 cpv. 1 e 2 CO`   |
| first article      | `art. 1er`, `article premier` |                                         |                           |

Rules worth knowing:

- In treaties (SR `0.*`), `ch.` / `Ziff.` / `n.` designate the numbered
  paragraphs, so they are returned as `paragraph`.
- An article listed before the act it belongs to takes that act
  (`art. 429 et 430 CPP`), also across `en relation avec l'art.` / `i.V.m. Art.`
  / `in relazione con l'art.`.
- After a paragraph, `et 2` / `und 2` / `e 2` continues the paragraph list when
  the number is small (≤ 20) and has no designation of its own
  (`art. 5 al. 1 et 6 CPP` is al. 1 and 6); a number followed by its own
  paragraph starts a new article (`art. 5 al. 1 et 6 al. 2 CPP`).
  `let. c et al. 2` adds a paragraph to the same article; ranges of paragraphs
  and letters (`al. 1-3`, `let. b à d`) are expanded (at most 20 items).
- Sentence designations (`1re phrase`, `in fine`, `i.f.`, `zweiter Satz`,
  `Satz 2`, `S. 2`, `secondo periodo`) are skipped without losing the act.
- Cantonal acts are never resolved to the federal act of the same name: an
  abbreviation followed by a canton code (`Cst./GE`, `Cst-GE`, `Cst. GE`,
  `CPP-GE`, `KV ZH`, `Cost./TI`) or by `cant.`, `gen.`, `genevoise`, `vaudoise`,
  `cantonale`, ... keeps `sr=None`.
- Unknown acts are kept with `sr=None` when they look like an abbreviation
  (`art. 20 LPAC`, `art. 5 LPA/GE`, `art. 12 aCP`); `art. 5 de la loi` has no
  act. A sentence-final dot is not part of the act (`art. 111 CP.`), except for
  abbreviations that end with one (`Cst.`).
- Malformed input never raises; long inputs are scanned in linear time (a test
  checks runs of thousands of spaces and list items).

This is the project's only citation grammar. The research engine
(`lr_research.references`) reads planner references and memo prose with it, and
only adds a thin layer for what it does not cover: English forms
(`Article 5(5)(c) ECHR`, `paragraph 5`, `et seq.`, `read with`) and acts written
as full names (`de la Convention européenne des droits de l'homme`) or as
generic names kept as unknown acts (`Convention de Lugano`).
`libs/lr-research/tests/citation_cases.py` is one table of citations checked
against lr_fedlex's own reading and against the engine's parsing, prose search
and verification.

## Import

```bash
python manage.py import_fedlex                          # whole catalogue, fr/de/it
python manage.py import_fedlex --acts CPP,CEDH --languages fr --dry-run
python manage.py import_fedlex --acts 312.0             # update one act in place
python manage.py import_fedlex --recreate               # rebuild, then swap the alias
makim django.import-fedlex --acts CPP,CEDH
makim django.import-fedlex --recreate true
```

The command prints one line per act and language (articles indexed, version date
and end date, repealed articles left out, words repaired from the HTML, stale
documents removed) and fails with a non-zero exit when any act or language could
not be imported or was refused. `--dry-run` downloads and parses without
connecting to Elasticsearch and prints one document. The full catalogue takes a
few minutes.

### Keeping the index current

Fedlex publishes the next consolidated version of an act before it applies and
sets the end date of the current one (`valid_until`). `fedlex_status` lists, for
every catalogue act and language, the indexed version and its end date, warns
about versions ending within `--days` (default 30) and exits non-zero when a
version has expired or an act is missing:

```bash
python manage.py fedlex_status              # or: makim django.fedlex-status --days 60
```

Re-import from the existing tooling, without new services: on the VM of
[deployment-hetzner.md](deployment-hetzner.md), a daily entry in the deploy
user's crontab re-imports when a version has expired, i.e. on the morning the
next version applies (the end date is the day before):

```cron
# m h dom mon dow
17 4 * * * cd ~/literev-legal-modern && micromamba run -n literev-legal sh -c 'makim django.fedlex-status --days 0 || makim django.import-fedlex' >> ~/fedlex-import.log 2>&1
```

An incremental import that is refused (older version, large drop in articles)
fails the cron run and leaves the act as it was; check the log and rebuild with
`makim django.import-fedlex --recreate true` when the change is expected.

## API

`GET /api/project/statutes/<act>/<article>/?lang=fr` (authenticated) returns the
`StatuteArticle` fields as JSON, with `paragraphs[].letters` as `[label, text]`
pairs and `section_path` as a list. `act` is any abbreviation or an SR number
and may contain a slash; `lang` defaults to `fr` and must be `fr`, `de` or `it`
(400 otherwise); the `lang` of the response says which language was found. 404
(JSON) when the article is not indexed (unknown or cantonal act such as
`LPA/GE`, repealed article, act not imported); 503 when the statute index is
missing or failing. The view uses one cached Elasticsearch client.

## Limitations

- One version per act: the version in force at import time. `version_date` and
  `valid_until` are stored on every article so other versions can be added later
  (for example with `{sr}:{lang}:{article}@{version_date}` ids).
- Separately numbered transitional blocks other than the Civil Code's final
  title are not indexed.
- Search is lexical (BM25 with language stemming and a few synonyms); see
  [Store](#store-statuteport) for what it does not find.
