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
| API                       | `GET /api/project/statutes/<act>/<article>/?lang=fr`     |
| Setting                   | `FEDLEX_INDEX` (default `fedlex_articles`)               |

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

## Finding the current version

`FedlexClient.current_versions(sr)` sends one SPARQL query per act to
`https://fedlex.data.admin.ch/sparqlendpoint` (JOLux ontology):

- the act is the `jolux:ConsolidationAbstract` classified under the SR number
  (`jolux:classifiedByTaxonomyEntry/skos:notation`) without
  `jolux:dateNoLongerInForce`. This matters: SR 312.0 is both the repealed 1934
  PPF and the current CPP;
- its consolidated versions (`jolux:Consolidation`, `jolux:isMemberOf`) are
  published ahead of time (the CPP already has a 2027 version), so the current
  version is the one with the latest `jolux:dateApplicability` on or before
  today;
- each version has one expression per language and, per expression, HTML and
  Akoma Ntoso XML manifestations whose file is `jolux:isExemplifiedBy`. File
  names carry a revision suffix (`...-fr-xml-4.xml`), so they are always taken
  from SPARQL. `isExemplifiedByPrivate` points to the intranet and is ignored.

If the latest version is not yet published in a language, that language falls
back to its most recent version and the import prints a warning; the
`version_date` field always says which version an article comes from. Downloads
only accept the public filestore host, and every request has a timeout and
retries with exponential backoff on network errors, 429 and 5xx.

## Parsing

`lr_fedlex.parse_act(xml)` reads the Akoma Ntoso file. It was checked on all
catalogue acts in the three languages (the article counts per act are identical
across languages):

- `<article eId="art_429">`: `num`, optional `heading`, `paragraph` children. A
  paragraph has a `num` (absent when the article has a single paragraph) and a
  `content` with `<p>` or a `<blockList>` (`listIntroduction` + `item`s labelled
  `a.`, `a)` or `1.`). Labels are normalised (`1.` → `1`, `a)` → `a`); nested
  lists (CP art. 48 let. a ch. 1–4) are kept inline in the letter's text.
- `StatuteParagraph.text` is the paragraph's own wording (for a list, the
  introductory sentence) and `letters` the list items; the article `text`
  renders one line per paragraph with the items inline.
- Footnotes (`<authorialNote>`: amendment history) are removed.
- Articles without their own heading (Civil Code, Criminal Code, ...) take the
  marginal note of the nearest `<level>` container (CP art. 111 → `Meurtre`).
  `section_path` lists all containers (`Titre 10 ...`, `Chapitre 3 ...`).
- Repealed articles keep only `…`, _Abrogé_ / _Aufgehoben_ / _Abrogato_ or a
  footnote, sometimes for a whole range (`Art. 105 à 107`, `Art. 274 à 274g`).
  They are not indexed (`get` returns nothing); ranges are expanded to count
  them. Repealed paragraphs and list items are dropped.
- The Civil Code's final title numbers its articles from 1 again; they are
  indexed as `1 Tit. fin.`, `9a Tit. fin.`, ... and the citation parser maps
  `art. 1 Tit. fin. CC` / `Art. 1 SchlT ZGB` to that designation. Its paragraph
  numbers are encoded as `<sup>` inside the text and are split back into
  paragraphs.
- The other separately numbered blocks of final and transitional provisions
  (`disp_u<n>`: CO transitional provisions of each revision, the Civil Code's
  former marital property law, ...) are not indexed, so `art. 1 disp. trans. CO`
  is never confused with art. 1 CO.
- The Constitution's transitional provisions (art. 196/197) are subdivided in
  numbered chiffres; each chiffre is one paragraph numbered like the chiffre.

## Index

Mapping (`lr_fedlex.index_mapping()`, `dynamic: strict`): the fields of the
contract, with `heading`, `text`, `act_title` and `section_path` analysed by the
standard analyzer plus `.fr`, `.de` and `.it` sub-fields using the `french`,
`german` and `italian` analyzers, and `act_abbrs` normalised (lower case,
without dots, spaces or hyphens). `paragraphs` is stored but not searched
(`text` holds the same wording).

Document ids are `{sr}:{lang}:{article}` (`312.0:fr:429`), so an import
overwrites in place; after each act and language, documents of that act and
language that are no longer in the current version are deleted (only when the
bulk write had no error).

`url` deep-links to the article on www.fedlex.admin.ch with the anchor Fedlex
uses itself, which is the article's `eId`:
`https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429`, `#art_55_a` for art.
55a, `#art_269_bis` for art. 269bis, `#disp_u1/art_1` for art. 1 Tit. fin. CC
(checked on the rendered pages).

## Store (`StatutePort`)

`ElasticsearchStatuteStore(client, index="fedlex_articles")`:

- `get(act, article, lang=...)` accepts any catalogue abbreviation in any
  language or an SR number, and any article form (`429`, `Art. 429`, `335 bis`).
  It fetches the three language versions in one `mget` and returns the requested
  language, otherwise French, then German, then Italian. Abbreviations outside
  the catalogue are looked up in `act_abbrs`.
- `search(query, lang=..., size=...)` is a BM25 `most_fields` query in `lang`
  over `heading` (boost 2), `text`, `section_path` and `act_title` (boost 0.5),
  with a phrase bonus on `text`; it only returns articles in `lang`. It is
  lexical: `indemnité détention injustifiée tort moral` ranks CPP 431, 430 and
  436 first and art. 429 sixth, because art. 429 says _privation de liberté_.
  The research engine therefore resolves the legal bases its plan names with
  `get` and uses `search` to complete them.
- A missing index behaves like an empty one.

## Citation parser

`parse_reference(text)` returns the first citation in `text` (or `None`),
`extract_references(text)` all of them with their offsets. Each
`StatuteReference` has `act` (as written), `sr` (when the act is in the
catalogue), `article`, `paragraph`, `letter`, `number`, `article_end` (ranges)
and `following` (`ss`, `ff.`, `segg.`). `format_reference(ref, lang)` writes it
back in the usual form of a language (`Art. 429 Abs. 1 Bst. c StPO`).

| Form               | French                      | German                        | Italian                   |
| ------------------ | --------------------------- | ----------------------------- | ------------------------- |
| paragraph / letter | `art. 429 al. 1 let. c`     | `Art. 429 Abs. 1 lit./Bst. c` | `art. 429 cpv. 1 lett. c` |
| number (chiffre)   | `art. 7 ch. 2`              | `Art. 7 Ziff. 2`              | `art. 7 n. 2` / `cifra 2` |
| treaty paragraph   | `art. 5 par. 5` / `§ 5`     | `Art. 5 Ziff. 5`              | `art. 5 par. 5` / `n. 5`  |
| following articles | `art. 41 ss`                | `Art. 41 ff.`                 | `art. 41 segg.`           |
| range              | `art. 429-431`, `429 à 431` | `Art. 429 bis 431`            | `artt. 429-431`           |
| list               | `art. 429 et 430 CPP`       | `Art. 429 und 430 StPO`       | `artt. 429 e 430 CPP`     |

Rules worth knowing:

- In treaties (SR `0.*`), `ch.` / `Ziff.` / `n.` designate the numbered
  paragraphs, so they are returned as `paragraph`.
- An article listed before the act it belongs to takes that act
  (`art. 429 et 430 CPP`), also across `en relation avec l'art.` / `i.V.m. Art.`
  / `in relazione con l'art.`.
- `al. 1 et 2` is read as two paragraphs of the same article when the second
  number is small (≤ 20) and not followed by its own designation; otherwise it
  starts a new article (`art. 5 al. 1 et 6 al. 2 CPP`).
- Unknown acts are kept with `sr=None` when they look like an abbreviation
  (`art. 20 LPAC`, `art. 5 LPA/GE`, `art. 12 aCP`); `art. 5 de la loi` has no
  act. A sentence-final dot is not part of the act (`art. 111 CP.`), except for
  abbreviations that end with one (`Cst.`).
- Malformed input never raises; long inputs are scanned in linear time.

## Import

```bash
python manage.py import_fedlex                          # whole catalogue, fr/de/it
python manage.py import_fedlex --acts CPP,CEDH --languages fr --dry-run
python manage.py import_fedlex --acts 312.0 --index fedlex_articles --recreate
makim django.import-fedlex --acts CPP,CEDH
```

The command creates the index with the mapping when it is missing (`--recreate`
drops it first; use it after a mapping change), prints one line per act and
language (articles indexed, version date, repealed articles left out, stale
documents removed) and fails with a non-zero exit when any act or language could
not be imported. `--dry-run` downloads and parses without connecting to
Elasticsearch and prints one document. Re-run it whenever Fedlex publishes new
versions; the full catalogue takes a few minutes.

## API

`GET /api/project/statutes/<act>/<article>/?lang=fr` (authenticated) returns the
`StatuteArticle` fields as JSON, with `paragraphs[].letters` as `[label, text]`
pairs. `act` is any abbreviation or an SR number; `lang` defaults to `fr` and
must be `fr`, `de` or `it` (400 otherwise); the `lang` of the response says
which language was found. 404 when the article is not indexed (unknown act,
repealed article, act not imported).

## Limitations

- One version per act: the version in force at import time. `version_date` is
  stored on every article so older versions can be added later (for example with
  `{sr}:{lang}:{article}@{version_date}` ids).
- Separately numbered transitional blocks other than the Civil Code's final
  title are not indexed.
- Search is lexical (BM25 with language stemming); it finds articles that use
  the query's words, not their synonyms.
