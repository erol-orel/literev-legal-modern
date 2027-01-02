# Federal statutes (Fedlex)

The research assistant cites Swiss federal legislation article by article. The
statute index `fedlex_articles` holds the current consolidated text of the
federal acts in force (every act of the internal Classified Compilation, plus
the ECHR and the UN Covenant II), one Elasticsearch document per article and
language (fr, de, it), imported from [Fedlex](https://www.fedlex.admin.ch), the
official publication platform of the Confederation. The index schema is part of
the team contract in
[legal-research.md](legal-research.md#statute-index-fedlex_articles). Geneva
cantonal law has an index of its own, `rsge_articles`, imported from silgeneve.ch:
see [Geneva statutes (silgeneve)](#geneva-statutes-silgeneve).

| Piece                     | Location                                                                   |
| ------------------------- | -------------------------------------------------------------------------- |
| Catalogue, client, parser | `libs/lr-fedlex/src/lr_fedlex/` (framework-free)                           |
| Catalogue file            | `FEDLEX_CATALOGUE_PATH`, written by `manage.py build_fedlex_catalogue`     |
| Citation parser           | `lr_fedlex.parse_reference` / `extract_references`                         |
| `StatutePort` store       | `lr_fedlex.ElasticsearchStatuteStore`                                      |
| Django adapters           | `src/backend/literev/libs/statutes.py`                                     |
| Catalogue build           | `manage.py build_fedlex_catalogue` (`makim django.build-fedlex-catalogue`) |
| Import command            | `manage.py import_fedlex` (`makim django.import-fedlex`)                   |
| Staleness check           | `manage.py fedlex_status` (`makim django.fedlex-status`)                   |
| API                       | `GET /api/project/statutes/<act>/<article>/?lang=fr`                       |
| Decisions citing an article | `lr_fedlex.article_citation_forms`, `lr_search.article_citing_query`, `literev/libs/research/statute_cited_by.py` |
| Coverage                  | `GET /api/project/statutes/coverage/` (`literev/libs/coverage.py`)          |
| Commentaries on an article | `commentaries` of the article API, from Onlinekommentar.ch ([doctrine.md](doctrine.md)) |
| Settings                  | `FEDLEX_INDEX` (alias, default `fedlex_articles`), `FEDLEX_CATALOGUE_PATH` |
| Geneva statutes           | `lr_fedlex.geneva`, `lr_fedlex.silgeneve`, `manage.py import_silgeneve`, `RSGE_INDEX` |

## Catalogue

The catalogue (`lr_fedlex.default_catalogue()`) has two parts:

- the **curated acts** of `lr_fedlex.CATALOGUE`, about 30 acts lawyers use most,
  with hand-checked abbreviations, aliases and total-revision dates. They are
  authoritative: an SR number or an abbreviation of a curated act always means
  that act, and their articles rank first in search (`act_kind` `core`);
- the **generated acts**: every other act of the internal Classified
  Compilation in force, listed from Fedlex by `manage.py build_fedlex_catalogue`
  into the catalogue file (see [Generated catalogue](#generated-catalogue)).

`find_act()`, the citation parser, the statute store, `import_fedlex` and
`fedlex_status` all read this one catalogue; the citation parser and `find_act`
need no network at run time.

### Curated acts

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

Nineteen more **treaties** are curated with the kind `treaty` (30 December
2026: the memos had dropped 28 citations of the Convention on the Rights of the
Child, absent from the index): 0.107 CDE/KRK, 0.142.112.681 ALCP/FZA, 0.275.12
CL/LugÜ, 0.221.211.1 CVIM/CISG, 0.142.30 (refugees) FK, 0.211.230.02 CLaH80/HKÜ,
0.211.231.011 CLaH96/HKsÜ, 0.211.221.311 CLaH93/HAÜ, 0.274.131 CLaH65/HZÜ,
0.274.132 CLaH70/HBÜ, 0.103.1 Pacte ONU I, 0.105 FoK, 0.108 CEDEF/CEDAW, 0.109
CDPH/BRK, 0.311.35 (Istanbul), 0.351.1 CEEJ/EUeR, 0.353.1 CEExtr/EAUe,
0.232.142.2 CBE/EPÜ and 0.831.109.268.1 (Regulation 883/2004). Their
abbreviations resolve in every text like the core acts' (`FedlexAct.is_curated`)
and they rank after the acts. After a deployment that adds one:
`import_fedlex --acts 0.107,…`.

An act's `annexes` (`FedlexAct.annexes`) are indexed too: annex I of the ALCP,
34 articles designated `5 annexe I` in every language, apart from the
agreement's own (`5`). « art. 5 par. 1 annexe I ALCP », « Art. 5 Abs. 1 Anhang I
FZA » and « art. 5 allegato I ALC » resolve to it; an annexed article of an act
without that annex in the index is not found, never taken for the act's own.
The paragraphs of some treaties bear no number (CLaH80): « art. 12 al. 2 » is
kept when the article has as many sentences. After adding an annex: `import_fedlex --acts <sr> --force`. German labels a
treaty's paragraph « Abs. », « Ziff. » for the ECHR alone.

Fedlex has no official abbreviation for the UN Covenant on Civil and Political
Rights (SR 0.103.2); the forms above are the ones the Federal Supreme Court
uses. `find_act()` ignores case, dots, spaces and hyphens (`cst`, `Cst.` and
`CST` are the same) and accepts SR numbers (`312.0`, `RS 312.0`). Former names
map to the current act of the same SR number, so a reference to the old LEtr
resolves to the current LEI text. Every act in force is already in the generated
catalogue; promote one to `CATALOGUE` (verify its SR number and abbreviations on
Fedlex) when its abbreviation must resolve although another act or a cantonal
act shares it, or when it needs aliases, `replaced_on` or the core ranking.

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

### Generated catalogue

The generated acts live in the catalogue file `settings.FEDLEX_CATALOGUE_PATH`
(default `LITEREV_CACHE_DIR/fedlex/catalogue_acts.json`), which production
builds itself: `manage.py build_fedlex_catalogue` runs in the app container,
where Fedlex is reachable, and the cache directory is the `llm_cache` volume the
web and Celery containers share (`containers/compose.base.yaml`). The file is
not in Git. The build (`lr_fedlex.inventory`) sends one SPARQL query per first
digit of the SR number (1 to 9, `build_inventory_query`) with the rules of the
import's own query: a `jolux:ConsolidationAbstract` classified under the SR
number, not repealed on the reference date (default today: no
`jolux:dateNoLongerInForce` on or before it), whose latest consolidated version
applicable on that date gives the titles (`jolux:title`) and short titles
(`jolux:titleShort`) in fr, de and it. Each query is read in pages of 2,000 rows
(`LIMIT`/`OFFSET`, `INVENTORY_PAGE`), so no endpoint row limit truncates it.

Scope, decided on what the corpus cites:

- **in**: the whole internal Compilation (SR `1` to `9`): the Constitution,
  federal acts, ordinances of the Federal Assembly and of the Federal Council,
  and the ordinances of departments, offices, FINMA and the federal courts. The
  last ones are cited often (the OPAS / KLV of the DFI is the reference for
  health insurance benefits, FINMA ordinances, the court fee regulations), so
  they are indexed and ranked lower rather than left out;
- **out**: treaties (SR `0.*`; those of [the catalogue](#catalogue) are curated),
  the cantonal constitutions the Confederation guarantees (SR `131.2*`, cantonal
  law), and acts repealed on or before the reference date. An act whose repeal
  is still ahead stays listed until that date, since it is the law until then.
  A total revision keeps the SR number: the old act leaves on its repeal date,
  the day the new act's first version applies. When Fedlex lists both on a date
  (no repeal date on the old one), the act whose applicable version is the
  latest is kept, and on the same date the act enacted last
  (`acts_from_rows`, `lr_fedlex.eli_order`: `eli/cc/1979/1573_1573_1573`, the
  Spatial Planning Act, before the urgent decree `eli/cc/1972/644_652_576`
  Fedlex also lists under SR 700), the act the import reads
  (`select_current` breaks the same tie the same way). Choosing the smaller URI
  instead kept the older act for 37 SR numbers (LAT/RPG, LRS/ZWG, …): their
  articles were indexed under the old act's title, without abbreviations.

One line per act, sorted by SR number, so a regenerated file diffs act by act:

```json
{"sr": "241", "eli": "eli/cc/1988/223_223_223", "kind": "act", "abbreviations": {"fr": "LCD", "de": "UWG", "it": "LCSl"}, "titles": {"fr": "Loi fédérale contre la concurrence déloyale", ...}}
```

- `titles`: the official title without the enactment date and the trailing
  parenthesis that repeats the short title (`Loi fédérale du 19 décembre 1986
  contre la concurrence déloyale (LCD)` → `Loi fédérale contre la concurrence
  déloyale`);
- `abbreviations`: `jolux:titleShort` when it is an abbreviation (`LCD`,
  `OLT 1`, `CO2-Gesetz`), else the abbreviation that ends the title's
  parenthesis (`(Loi sur le contrat d'assurance, LCA)`); many ordinances have
  none and are designated by their SR number (`RS 832.102`, `SR 832.102`);
- `kind`, read from the German title (else French, else Italian): `act`
  (`Bundesgesetz`, `…gesetz`, `Loi`, `Code`), `ordinance` (Federal Council and
  Federal Assembly ordinances), `departmental` (`Verordnung des EDI`,
  `Ordonnance de la FINMA`, …), `other` (regulations, federal decrees). Curated
  acts are `core`.

An SR number of the curated catalogue keeps its curated entry, and a generated
act loses the abbreviations a curated act uses.

How the processes read it (`lr_fedlex.use_catalogue_file`, called with the
setting when the Django app starts):

- the file is read on the first catalogue lookup of each process (web worker,
  Celery worker, management command), then again when it changes on disk: every
  lookup more than 30 s (`CATALOGUE_RECHECK_S`) after the last check compares
  the file's modification time, size and inode. A rebuilt catalogue therefore
  reaches the running web and Celery processes within about 30 s, without a
  restart (restarting them works too);
- while the file does not exist, the packaged `lr_fedlex/catalogue_acts.json`
  is read: a committed placeholder without acts, so tests and development
  machines have the 30 curated acts only;
- a file that cannot be read or is not a valid catalogue (bad JSON, an invalid
  record, a duplicate SR number) logs one warning, and a lookup never fails
  because of it: a process that already read a good version of the file keeps
  that catalogue (the warning names its act count and SHA-256), otherwise it
  reads the packaged acts. `fedlex_status` then fails and names the problem;
- a whole-catalogue `import_fedlex` run (with or without `--recreate`) refuses
  to start while the file is missing or unusable: the curated acts alone would
  shrink the index. `--acts` runs still work;
- `fedlex_status` and `import_fedlex` print the catalogue in use first: the
  file, its act count, its reference date (`in_force_on`), when it was written
  and its SHA-256, or the packaged one.

The lib suite checks the packaged file (`test_the_packaged_catalogue_file_is_valid`)
and the loading rules on files (`test_catalogue_file.py`).

### Abbreviations and collisions

Curated abbreviations match in any case (`cst`, `Cst.`). A generated
abbreviation resolves only when:

- exactly one act in force writes it that way (`LCD`, `UWG`, `LCart`, `KG`,
  `OLT 1`, `LAMal`), case, hyphens and spaces kept (dots dropped): `OASA` (SR
  142.201) and `OAS-A` (SR 814.812.34), `KLV` (SR 832.112.31) and `KlV` (SR
  814.310.1) are four acts. A form written by one act only without its hyphens
  resolves too (`ABCD` for an act written only `AB-CD`). One that several acts
  write the same way keeps `sr=None`, as does a form that is none of the
  written ones but that several acts share once case and hyphens are dropped
  (`oasa`, `klv`); `ActCatalogue.ambiguous()` says so;
- it is not withheld (`lr_fedlex.WITHHELD_ABBREVIATIONS`): abbreviations the
  corpus uses for a cantonal act without naming the canton (`LPA`, the Animal
  Protection Act's French abbreviation, is mostly the Geneva administrative
  procedure act in Geneva decisions; `StG`, `LT`, `PG`; the Geneva `LCI`,
  `LIPP`, `LOJ`, `LIP`, `LPol`) and the commentaries cited next to articles
  (`BSK`, `CR`, …), plus case-law collections and publications (`NOT_ACTS`:
  `ATF`, `RO`, `FF`, …), canton codes, single characters and numbers;
- it is written with its own case (`LA` is the Aviation Act, `la` an article;
  `LPAc`, the Water Protection Act in Italian, is not the Geneva `LPAC`).
  `find_act`, `--acts`, the statute store's `get` and the statute API look
  generated abbreviations up the same way (`LAMal`, not `LAMAL`;
  `get("LPAC", "20")` finds nothing rather than the Water Protection Act); an SR
  number always works;
- it is cited in a federal text. Many generated abbreviations also name a
  cantonal act (`LPers`, the federal staff act and several cantonal ones; `LMP`,
  public procurement), so in the text of a source that is not federal (a
  cantonal court or authority, a sports tribunal, the ECtHR: `SourceInfo.canton`
  other than `CH`)
  a generated abbreviation resolves only when the same text designates the
  federal act, by its SR number (`RS 172.220.1`, `SR 172.220.1`) or one of its
  titles, compared without case and without the enactment date (`loi fédérale
  du 18 mars 1994 sur l'assurance-maladie`, `Bundesgesetz vom 18. März 1994
  über die Krankenversicherung`). `extract_references(text, federal=False)` and
  `parse_reference(text, federal=False)` apply this rule; the decision viewer's
  statute links and the `standards` of imported decisions pass the source's
  level. The research engine reads its plan's legal bases and its memo as
  federal text; the planning prompt asks for the canton after a cantonal act
  (`art. 12 LPers/VD`), a form that never resolves to a federal act. It reads
  a decision's own text by its court (federal when its canton is `CH`): an act
  withheld there is never the federal act of that abbreviation, so the legal
  basis the reader gives an amount, or a memo citation backed only by the
  decision that cites the article, needs the decision to cite the same act.

Curated abbreviations resolve in every text. Cantonal forms (`LCD/GE`,
`LCD-GE`, `LCD cant.`) never resolve, as for the curated acts. Withheld and
ambiguous abbreviations still name the act through its SR number (`RS 455`). `build_fedlex_catalogue` prints the abbreviations
that resolve to none of their acts (written the same way by several acts, or
withheld) after each run. The grammar is compiled once
per catalogue: with 4,000 generated acts it compiles in about 0.2 s and extracts
references from 18 MB of decisions as fast as with the curated acts alone.

### Building the catalogue

The build needs `fedlex.data.admin.ch` (no Elasticsearch). In production it runs
in the app container:

```bash
makim django.build-fedlex-catalogue                 # sugar compose run ... manage.py build_fedlex_catalogue
makim django.build-fedlex-catalogue --fine true     # 90 smaller queries (SR 10* to 99*)
python manage.py build_fedlex_catalogue --on 2027-01-01 --output /tmp/acts.json
python manage.py build_fedlex_catalogue --force    # a partial-looking list, once checked
```

It sends one SPARQL query per first digit of the SR number; `--fine` sends one
per first two digits instead, when Fedlex times out on the larger ones (the
client tries each query three times and waits up to 90 s for an answer). Nothing
is written, and the file in use stays as it was, when a query fails, fewer than
`--min-acts` acts (default 1000) are listed, or the list looks partial
(`lr_fedlex.catalogue_problems`, each problem printed):

- an SR prefix returned no row: every first digit holds acts, and with `--fine`
  a two-digit prefix under which the file in use has acts;
- a curated act other than a treaty is not listed (Fedlex lists it as repealed,
  or the query is wrong);
- the generated acts dropped by more than 10% against the file in use, in total
  or under a first digit of the SR number that held at least 20 acts.

`--force` writes such a list once it is checked (a group of acts really
repealed) and prints each problem it overrode. Otherwise the file is replaced
atomically (a temporary file in the same directory, then `os.replace`): a
process reading it sees the old catalogue or the new one, never a part.

It prints the rows per query, the acts per kind, the abbreviations per language,
the abbreviations that resolve to none of their acts and the SHA-256 of the file. Then run `import_fedlex` (the first time with `--recreate`,
see [Import](#import)). Rebuild the catalogue when acts come into force or are
repealed (monthly, see [Keeping the index current](#keeping-the-index-current));
a full `import_fedlex` run then imports the new acts, rewrites the acts whose
entry changed (a new abbreviation, title or kind) and prunes the repealed ones.

`scripts/build_fedlex_catalogue.py` does the same build outside Django, for a
machine without the app (by default into the packaged
`lr_fedlex/catalogue_acts.json`; `--output` elsewhere).

## Finding the current version

`FedlexClient.current_files(sr)` sends one SPARQL query per act to
`https://fedlex.data.admin.ch/sparqlendpoint` (JOLux ontology):

- the act is the `jolux:ConsolidationAbstract` classified under the SR number
  (`jolux:classifiedByTaxonomyEntry/skos:notation`) not repealed on the
  reference date (no `jolux:dateNoLongerInForce` on or before it). This
  matters: SR 312.0 is both the repealed 1934 PPF and the current CPP;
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

When two acts in force under the SR number have a version of the same date, the
act enacted last is kept (`lr_fedlex.eli_order`), as in the catalogue. When the
act found is not the catalogue entry's (another ELI), the language fails
(`Fedlex's act under SR … is …, the catalogue lists …: rebuild the catalogue`)
and nothing is downloaded: the entry's title and abbreviations would label
another act's articles. Only an act enacted after the entry's, a total revision
since the catalogue was built, is imported, with a warning, its links using
Fedlex's ELI.

If the latest version is not yet published in a language, that language falls
back to its most recent version and the import prints a warning; the
`version_date` field always says which version an article comes from. Downloads
only accept the public filestore host, and every request has a timeout and
retries with exponential backoff on network errors, 429 and 5xx.

### Acts not published in Akoma Ntoso

Fedlex has no Akoma Ntoso file for every act and language: some acts in force
have a consolidated version but no public file at all, others PDF (or HTML)
files only, in some or all languages (1,515 of the 7,923 act and language pairs
of the first production rebuild, 2,641 acts; of six such acts checked on the
server, five had no file in any format and one PDF only). Such an act and
language is **not published**, not a failure: there is nothing to import. When
the query above lists no `xml` file in a language, the import asks a second
query, `FedlexClient.published_formats(sr)` (`build_formats_query`): for the
same act in force, every format of a public file of every version applicable
on the date, per language, plus the latest applicability date (a version
without any file still gives a row, so an act in force always has one). The
language is not published only when that query **answered**, lists a version of
the act in force, and no `xml` file in that language
(`ActImport.unpublished`, with the formats it has: `no file in fr` when the
version has no file in that language, `only pdf-a`). Every other outcome is an
error that counts as a failure:

- the versions query failed (HTTP error, timeout, retries exhausted, an answer
  that is not JSON): every language fails, the second query is not sent;
- the second query failed the same way: "checking what Fedlex publishes
  failed";
- it lists no version of an act in force (repealed since the catalogue was
  built, or an empty answer);
- it lists an `xml` file the versions query did not return (two answers that
  disagree).

So a Fedlex outage, a truncated or empty answer is never taken for an act that
is not published: that needs a successful answer that names the act and its
other files. An Akoma Ntoso file without any article (usually one with no
`<body>`, nor the `<mainBody>` of another document type: about 140 act and
language pairs, the staff regulations of FINMA, Swissmedic, PUBLICA, … and a
few ordinances published as their preface only) is not published either (`no
article in the Akoma Ntoso file of version …`), rather than a failure repeated
every night. A curated act must be published: one that is not fails like an
error (`curated act(s) failed`).

The catalogue does not record which acts have an Akoma Ntoso version. The
catalogue build would need a per-language check over every version's files in
its already heavy inventory queries (the ones `--fine` splits when Fedlex times
out), and it is rebuilt monthly, so the flag would be stale for weeks when
Fedlex adds a version with Akoma Ntoso. Instead the import records what it
found in the index (below) and the daily `--stale` run skips those pairs until
Fedlex lists a newer version of the act.

## Parsing

`lr_fedlex.parse_act(xml)` reads the Akoma Ntoso file. It was checked on all
curated acts in the three languages against the official HTML rendering
(token-identical text apart from the repealed paragraphs and items the parser
drops on purpose). Article counts are the same in the three languages except
where the files differ: the Italian LDIP has 242 articles instead of 244 (arts.
180b and 185a are nested inside 180a and 185a in that file and are skipped), and
the French LBA has 62 instead of 63 (art. 43 is only "…" with a footnote in
French, "Betrifft nur den französischen Text" in German).

- The articles are read from the act's `<body>`, or the `<mainBody>` of a
  document of another Akoma Ntoso type; a file with neither has no articles
  (see [Acts not published](#acts-not-published-in-akoma-ntoso)).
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
wording). `act_kind` (keyword) is the act's kind (`core` for the curated acts,
see [Generated catalogue](#generated-catalogue)) and weighs search ranking.
`version_articles` (integer) is the number of articles of the indexed version
in that language, stored on each of them: an act and language whose documents
are fewer is incomplete (an import that stopped half-way), which lets the import
resume and `fedlex_status` report it. `act_entry` (keyword) fingerprints the
catalogue entry the documents copy (`lr_fedlex.act_entry`: ELI path,
abbreviations, titles, aliases, kind), so the import rewrites an act a new
catalogue renamed although its version did not change. The mapping carries
`_meta.lr_fedlex_mapping` (`MAPPING_VERSION`, 3 since `act_kind`,
`version_articles` and `act_entry`); an index of an older mapping must be
rebuilt with `--recreate`. `_meta.lr_fedlex_unpublished` records the act and
language pairs the import found [not published](#acts-not-published-in-akoma-ntoso)
(`{"172.010.1": {"fr": "2006-01-01", ...}}`: the act's latest version on Fedlex
then), written by `literev.libs.statutes.write_unpublished_versions` at the end
of each import that wrote to the index (a rebuild writes it into its new index)
and read by `fedlex_status` and `import_fedlex --stale`. A run updates the pairs
it asked Fedlex about: a pair found with an Akoma Ntoso version leaves the
record, a pair that failed keeps its entry, and a run over the whole catalogue
drops the acts that left it. Elasticsearch replaces `_meta` as a whole, so the
writers of the rebuild lock and of this record read it, change their entry and
write it back. A record that cannot be written only warns: `fedlex_status` then
reports those pairs as missing and the next run asks Fedlex again.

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
  swaps the alias in one atomic `_aliases` call at the end; the same call
  deletes the previous index (`remove_index`). With thousands of acts some
  ordinance will fail in some language (a file that does not parse, a download
  that keeps failing), and refusing the whole rebuild for it would keep the
  expired versions of the served index in service, so the swap happens when
  every curated act imported in every language and at most `--max-failures`
  percent (default 5) of the act/language imports failed
  (`lr_fedlex.rebuild_refusal`). The pairs
  [not published](#acts-not-published-in-akoma-ntoso) on Fedlex are not imports:
  they count neither as failures nor in the total. Before the
  swap the new index must also have the current mapping version
  (`check_mapping`), still be this run's rebuild (its lock, below), and hold at
  least 90% of the acts and of the articles of the served index
  (`lr_fedlex.shrink_refusal`): a rebuild from an outdated or partial catalogue
  never replaces a full index. `--allow-shrink` swaps anyway once the drop is
  checked (`--recreate --resume --allow-shrink` swaps a rebuild refused for
  that). A rebuild that is refused or stops (error, interruption) keeps its new
  index and the alias keeps serving the previous one: `import_fedlex --recreate
  --resume` continues filling the newest unfinished rebuild (acts already
  complete in it are not downloaded again), while a new `--recreate` deletes the
  unfinished rebuilds (`lr_search.detached_versions`) first. An index created
  before aliases were used (a concrete index named `fedlex_articles`) is
  replaced the same way. The swap is `lr_search.swap_alias`, shared with the
  court importer: it only deletes versions of the alias (`<alias>-<digits>`) or
  that legacy index, so a rebuild of an alias that also points to another index
  is refused before anything is imported. `--recreate` cannot be combined with
  `--acts`;
- a rebuild locks its new index: `_meta.lr_fedlex_rebuild` holds its owner
  (`host:pid:id`) and a heartbeat (`literev.libs.statutes.write_rebuild_lock`),
  renewed at most once a minute, before each act and before each request to
  Fedlex (`import_act(..., before_request=...)`): one act can take many minutes
  when Fedlex needs retries. A heartbeat that cannot be read or written (the
  cluster briefly unavailable) prints a warning and is retried at the next
  request; it never stops the rebuild. While the heartbeat is under 15 minutes
  old (`REBUILD_LOCK_TTL`), another `--recreate` or `--resume` is refused
  instead of deleting or filling that index; when two rebuilds start at the
  same time, the later one deletes its index and stops. A run whose lock
  another run took over (its own was older than 15 minutes) stops at its next
  heartbeat, without writing the act it was importing, and the swap checks
  that the lock is still its own. A killed run's lock expires after 15
  minutes: `--recreate --resume` then takes the index over, `--recreate`
  deletes it.

After each act and language of an incremental import, documents of that act and
language that are no longer in the current version are deleted, only when the
bulk write had no error and the change is plausible
(`lr_fedlex.stale_delete_refusal`): the act is left untouched and counted as
a failure when Fedlex returned a version older than the indexed one, or when the
new version would remove at least 3 articles and more than 5% of the indexed
ones, or half of them when it is a later version (a revision can repeal or
renumber many; a larger loss is what a partial parse looks like: rebuild with
`--recreate` when it is real). The search leaves out an act whose version ended
more than 60 days ago (`LAPSED_AFTER_DAYS`): Fedlex keeps ordinances limited in
time on its list of acts in force.

## Store (`StatutePort`)

`ElasticsearchStatuteStore(client, index="fedlex_articles")`:

- `get(act, article, lang=...)` accepts any catalogue abbreviation in any
  language or an SR number, and any article form (`429`, `Art. 429`, `335 bis`).
  It fetches the three language versions in one `mget` and returns the requested
  language, otherwise French, then German, then Italian. An abbreviation that
  several acts share or that is withheld (`LPA`, see
  [Abbreviations and collisions](#abbreviations-and-collisions)) returns `None`
  without a request rather than the wrong act; the SR number works. Other
  abbreviations outside the catalogue are looked up in `act_abbrs`, and only
  when the matching documents belong to one act: a curated act, or a generated
  act that stores the abbreviation as written (`get("LPAC", "20")` does not
  return the Water Protection Act's `LPAc`). The returned `StatuteArticle`
  carries `section_path` and `valid_until`.
- `search(query, lang=..., size=...)` (`lr_fedlex.search_body`) is a BM25
  `combined_fields` query in `lang` over `heading_full` (boost 2),
  `section_path` and `text`, scored as one field, with an `act_title` match
  (boost 0.5) and a phrase bonus on `text`; it only returns articles in `lang`.
  The best 100 hits are rescored by the kind of act
  (`lr_fedlex.ACT_KIND_WEIGHTS`): the BM25 score is multiplied by 1.0 for core
  acts (and documents without `act_kind`), 0.9 for federal acts, 0.75 for the
  curated treaties (`treaty`), Federal Council and Federal Assembly ordinances and 0.6 for departmental
  ordinances and other texts. Equal matches therefore come core act first, then
  act, ordinance, departmental ordinance, while an ordinance article that
  matches much better still outranks a core article
  (`libs/lr-fedlex/tests/test_kind_ranking.py` checks both on a disposable
  cluster, `TEST_ES_URL`).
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
- Abbreviations of generated acts resolve as described in
  [Abbreviations and collisions](#abbreviations-and-collisions): only as
  written, only when one act uses them and they are not withheld
  (`art. 3 al. 1 let. a LCD`, `Art. 2 UWG`, `art. 9 OLT 1` resolve;
  `art. 61 LPA` keeps `sr=None`). When a curated and a generated abbreviation
  both match at the same place, the longer one wins, the curated one on a tie.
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
python manage.py import_fedlex --stale                  # only what is missing, incomplete, expired or newer on Fedlex
python manage.py import_fedlex --recreate               # rebuild, then swap the alias
python manage.py import_fedlex --recreate --resume      # continue a rebuild that stopped
python manage.py import_fedlex --max-pruned 60          # prune more acts that left the catalogue
makim django.import-fedlex --acts CPP,CEDH
makim django.import-fedlex --recreate true
makim django.import-fedlex --recreate true --resume true
```

`--acts` takes abbreviations in any language and SR numbers; an abbreviation
several acts share, or a withheld one (`LPA`), is refused with a request for the
SR number. Without `--acts` the command imports the whole catalogue, curated
acts first, then the generated acts by SR number.

The command prints one line per act and language, prefixed with its position
(`[i/n] OAMal (SR 832.102) fr: indexed ...`: articles indexed,
version date and end date, repealed articles left out, words repaired from the
HTML, stale documents removed; `... fr: not published: no Akoma Ntoso version in
fr on Fedlex (only pdf-a)` for a pair
[not published](#acts-not-published-in-akoma-ntoso)), then a summary
(`N act versions imported, M up to date, U not published, K failed.`), when
there are any a line on the pairs not published (their count, the number of
acts, the first five acts with their languages, and how many `--stale` did not
ask again), and the failures (the first 50). The exit status:

- an `--acts` run fails when any act or language could not be imported or was
  refused (a pair not published is neither);
- a whole-catalogue run (incremental, `--stale` or `--recreate`) fails only
  when a curated act failed in some language or more than `--max-failures`
  percent (default 5) of the act/language pairs it considered failed
  (`lr_fedlex.rebuild_refusal`); the pairs not published on Fedlex count
  neither as failures nor in the pairs considered. With `--stale` the pairs
  found up to date count too: an ordinance that never imports is due every day,
  and would otherwise be the whole daily run. Within that threshold it succeeds
  and prints the failures on stderr as a warning (`N import(s) failed: ...
  (within --max-failures 5%: the run succeeds)`): with thousands of acts some
  ordinance does not parse in some language, and a cron run that fails every
  day would hide the failures that matter;
- a refused rebuild swap (above) and acts not pruned (below) fail the run.

`--dry-run` downloads and parses without connecting to Elasticsearch and prints
one document.

A run is incremental and resumable:

- **settled versions are skipped**: an act and language whose indexed documents
  are one version, with the version date and end date Fedlex gives as current,
  as many documents as that version has articles (`version_articles`) and the
  act's current catalogue entry (`act_entry`, the fingerprint of the entry the
  importer writes, ELI included), is not downloaded again (one
  SPARQL query per act still checks it; `-v 2` prints `version ... is up to
  date`). A run that stopped (error, interruption, reboot) therefore resumes
  where it stopped when it is started again, and an act left half-written is
  imported again. `--force` downloads everything again;
- **a failed act never stops the run**: a SPARQL or download error, a file that
  does not parse, a refused update or a bulk error is recorded and the run goes
  on; only 10 acts in a row failing with an exception (the cluster or Fedlex is
  down) stop it, with a message to run it again;
- **acts that left the catalogue are pruned**: a run over the whole catalogue
  (no `--acts`) deletes the documents of the SR numbers the catalogue no longer
  lists (repealed since the last catalogue build), at most `--max-pruned` acts
  (default 25, `lr_fedlex.MAX_PRUNED_ACTS`): more is what an outdated catalogue
  file looks like, so it is reported (`Not pruned: ...`, naming the count and
  asking for `--max-pruned N` once checked; the command fails) instead of
  emptying the index. A whole-catalogue run refuses to start when the catalogue
  file is missing or unusable;
- `--stale` imports only the acts and languages that are missing, incomplete,
  built from another catalogue entry (a new catalogue changed their title,
  abbreviations or ELI: `act_entry`) or whose indexed version has expired, plus
  the acts Fedlex has a newer version of
  than the indexed one: an act without an end date gets its next version only
  once it applies, so one cheap query per first digit of the SR number
  (`lr_fedlex.latest_versions`, the latest applicable version date of every act
  in force) finds them without asking Fedlex about each act. When that query
  fails the run warns and imports the missing, incomplete and expired versions
  only. A missing pair the index records as not published is not asked again
  until that query gives the act a version newer than the one recorded (when the
  query fails, it is not asked); the weekly full run checks every such pair
  again. This is the daily cron run.

`--recreate` is needed whenever the mapping version changes (an index built
before `act_kind` and `version_articles` has version 2); see
[Alias and versioned indexes](#alias-and-versioned-indexes).
A first full rebuild sends about one SPARQL query (two for an act missing a
language) and up to six downloads (XML
and HTML in three languages) per act, one after the other: with several thousand
acts it takes hours (the 30 curated acts take a few minutes), so run it in
`tmux` or with `nohup`, and continue it with `--recreate --resume` if it stops.
Later full runs only download the versions that changed.

### Keeping the index current

Fedlex publishes the next consolidated version of an act before it applies and
sets the end date of the current one (`valid_until`). `fedlex_status` lists, for
every catalogue act and language, the indexed version and its end date, warns
about versions ending within `--days` (default 30) and exits non-zero when a
version has expired, an act is missing or incomplete, or the index holds acts
that left the catalogue (problems listed, the first 50 in the error). An act
and language that is not indexed because the last import found it
[not published](#acts-not-published-in-akoma-ntoso) (the index's
`_meta.lr_fedlex_unpublished`) is counted as `not published`, not `missing`,
and is no error (`-v 2` lists each with the act's latest version on Fedlex); the
summary reads
`N current, N expiring, N expired, N incomplete, N missing, N not published, N obsolete.`:

```bash
python manage.py fedlex_status              # or: makim django.fedlex-status --days 60
```

Re-import from the existing tooling, without new services: on the VM of
[deployment-hetzner.md](deployment-hetzner.md), entries in the deploy user's
crontab import every day what is missing, incomplete or expired (on the morning
a new version applies: the end date is the day before), and once a week the
whole catalogue (new versions published early, acts that left the catalogue),
and once a month the catalogue is rebuilt first
([Building the catalogue](#building-the-catalogue)), so the weekly run imports
the acts that came into force and prunes the repealed ones:

```cron
# m h dom mon dow
17 4 * * * cd ~/literev-legal-modern && flock -n ~/fedlex-import.lock micromamba run -n literev-legal makim django.import-fedlex --stale true >> ~/fedlex-import.log 2>&1
43 2 * * 0 cd ~/literev-legal-modern && flock -n ~/fedlex-import.lock micromamba run -n literev-legal makim django.import-fedlex >> ~/fedlex-import.log 2>&1
11 1 1 * * cd ~/literev-legal-modern && flock -n ~/fedlex-import.lock micromamba run -n literev-legal makim django.build-fedlex-catalogue >> ~/fedlex-import.log 2>&1
```

`flock -n` skips a run while the previous one is still going. The makim tasks
run in the app container when `.env` sets `USE_CONTAINER=true`; the catalogue
build must run there (or wherever the web and Celery processes see
`FEDLEX_CATALOGUE_PATH`), not on the host. A failed or refused catalogue build
(a list that looks partial) leaves the previous catalogue in use, prints why
and fails the cron run; check it and run
`makim django.build-fedlex-catalogue --force true` when the drop is real. An
import run succeeds while its failures, refused updates included (an older
version, a large drop in articles: the act stays as it was), stay within
`--max-failures` and no curated act failed; the log lists them. More failures,
or more than 25 acts to prune, fail the cron run; check the log and rebuild
with `makim django.import-fedlex --recreate true`, or prune with
`--max-pruned N`, when the change is expected.

## API

`GET /api/project/statutes/<act>/<article>/?lang=fr` (authenticated) returns the
`StatuteArticle` fields as JSON, with `paragraphs[].letters` as `[label, text]`
pairs and `section_path` as a list. `act` is any abbreviation or an SR number
and may contain a slash; `lang` defaults to `fr` and must be `fr`, `de` or `it`
(400 otherwise); the `lang` of the response says which language was found. 404
(JSON) when the article is not indexed (unknown or cantonal act such as
`LPA/GE`, repealed article, act not imported); 503 when the statute index is
missing or failing. The view uses one cached Elasticsearch client.

`GET /api/project/statutes/<act>/<article>/cited-by/?lang=fr&page=1`
(authenticated) lists « Décisions qui appliquent cet article »: the case-law
decisions citing the article, newest first, 20 per page (pages 1–50), each with
its outcome and the passages citing the article; `count=1` only counts them.
`lr_fedlex.article_citation_forms` gives the words of those citations from the
catalogue and the indexed article (its own paragraphs and letters, every
abbreviation of the act in fr/de/it, withheld ones left out, and the date from
which the citation means the article, before which decisions are not
searched: the date the act replaced an earlier one, or the date a revision
gave the number to this provision, from the `RENUMBERED` table of
`lr_fedlex.article_citations`);
`lr_search.article_citing_query` turns them into one `intervals` query of
phrases with no gap (`art. 42 CPP` never matches art. 429), excluding a form
followed by a canton (`CANTONAL_SUFFIXES`: `Cst./VD`, `Cst-GE`, `Cst.
genevoise`; each form of the act is filtered on itself, so a form of several
words such as `Cst. féd.` does not lift the filter of the others), the ECtHR's
decisions for an act that is no treaty, and, for a generated act outside the
federal sources, a decision whose text does not give the act's SR number or
title. Every highlighted passage is then confirmed by
`extract_references` (`lr_fedlex.article_references`); a decision without a
confirmed passage is not shown and counted in `unconfirmed`. The canton codes
that are common words (`NE`, `SO`, `AI`, `LU`, `FR` for francs, `BE` and `UR`
in hyphenated words) are left to the parser: the search engine sees neither
case nor punctuation, so `total` is an upper bound. Counts are cached ten
minutes; a search stops after 10 seconds, without retries, and one Elasticsearch
stopped there says so (`timed_out`): it is not cached and the page shows no
number for it. The shapes are in [legal-research.md](legal-research.md#rest-api).

| Act (SR)                 | Articles       | Meaning from | Before                                                    | Source       |
| ------------------------ | -------------- | ------------ | --------------------------------------------------------- | ------------ |
| CP / StGB (311.0)        | 1–110, 333–392 | 2007-01-01   | the general part and third book before their revision     | RO 2006 3459 |
| CP / StGB (311.0)        | 137–172        | 1995-01-01   | the property offences before their revision               | RO 1994 2290 |
| CP / StGB (311.0)        | 187–200        | 1992-10-01   | the offences against morals, replaced by sexual integrity | RO 1992 1670 |
| CC / ZGB (210)           | 111–134        | 2000-01-01   | the celebration and nullity of marriage, now divorce      | RO 1999 1118 |
| CC / ZGB (210)           | 159–251        | 1988-01-01   | the effects of marriage and matrimonial property of 1907  | RO 1986 122  |
| CC / ZGB (210)           | 360–456        | 2013-01-01   | guardianship, replaced by adult protection                | RO 2011 725  |
| CO / OR (220)            | 727–731a       | 2008-01-01   | the audit before its revision                             | RO 2007 4791 |
| CO / OR (220)            | 772–827        | 2008-01-01   | the limited liability company before its revision         | RO 2007 4791 |
| CO / OR (220)            | 927–943        | 2021-01-01   | the commercial register before its revision               | RO 2020 957  |
| CO / OR (220)            | 957–964        | 2013-01-01   | the bookkeeping before the accounting law                 | RO 2012 6679 |
| CPP, CPC, LTF, Cst., LEI | all            | in force     | the act the abbreviation named before                     | catalogue    |

Each date is the revision's entry into force, read from its RO/AS reference;
where a part was revised more than once, the date is the revision that gave the
numbers their present meaning, the later one when in doubt (a decision left out
is better than one citing another provision).

`GET /api/project/statutes/coverage/` gives the coverage page the number of
acts and articles of the index in use, its build date (the creation date of
the index the alias points to), its newest version date and the catalogue's
reference date, cached a day (`{"statutes": null}` when the index is missing).
`import_fedlex` counts the index again as it ends (into the alias of
`FEDLEX_INDEX`, not with `--dry-run`), so the page never waits the seconds the
count takes; a count that fails keeps the previous one and does not fail the
import.

## Limitations

- One version per act: the version in force at import time. `version_date` and
  `valid_until` are stored on every article so other versions can be added later
  (for example with `{sr}:{lang}:{article}@{version_date}` ids).
- Separately numbered transitional blocks other than the Civil Code's final
  title are not indexed.
- An act Fedlex publishes without Akoma Ntoso (no file, or PDF only, in some or
  all languages) is not indexed in those languages: the parser reads Akoma
  Ntoso only. The import reports it as
  [not published](#acts-not-published-in-akoma-ntoso).
- Search is lexical (BM25 with language stemming and a few synonyms); see
  [Store](#store-statuteport) for what it does not find.
- The parser was checked against the HTML rendering on the curated acts only;
  a generated act whose file does not parse is reported by the import and
  stays out of the index until the parser handles it.
- The generated catalogue is as current as its last build: an act that came
  into force since is unknown to the citation parser and not imported, and an
  act repealed since is still listed (the weekly run imports it until the
  monthly build drops it).
- The kind of a generated act is read from its title; titles that start
  otherwise (a federal decree, an agreement, a regulation) are `other`, ranked
  like departmental ordinances.
- « Décisions qui appliquent cet article » misses an article cited only in a
  list or a range (« art. 426 et 429 CPP », « art. 429-431 CPP »); `RENUMBERED`
  lists the revisions that renumbered or rewrote whole parts of the CP, CC and
  CO, not every article an amendment moved.
- Curated abbreviations of two capitals (`OR`, `CO`, `CC`, `CP`, `PA`) are read
  only in capitals: a decision writing « art. 41 co » is missed.
- Cantonal acts are withheld by name (`WITHHELD_ABBREVIATIONS`) only where the
  corpus showed a collision (a Geneva act of the Geneva catalogue resolves to
  the Geneva index where the canton is known, see
  [Geneva statutes](#citations)). Outside federal sources a generated abbreviation
  needs its SR number or title in the same text (the research engine reads a
  decision it checks the same way), but a federal decision (or the research
  memo) citing a cantonal act by an abbreviation it shares with a federal one,
  without naming the canton, still resolves to the federal act.

## Geneva statutes (silgeneve)

The Geneva chambers' decisions, and the memos of a research whose forum is
Geneva, cite Geneva law as much as federal law: « art. 62 al. 1 let. a LPA »,
« art. 4 LREC », « art. 9 LaCP ». The Geneva statute index (`RSGE_INDEX`, an
alias, default `rsge_articles`) holds the text in force of the Geneva acts
they cite most, one document per article, imported from
[silgeneve.ch](https://silgeneve.ch/legis/), the Recueil systématique
genevois (rsGE) the Chancellerie d'État publishes. Official acts are not
protected by copyright (art. 5 LDA). The index schema and the designation
rules are part of the contract in
[legal-research.md](legal-research.md#geneva-statute-index-rsge_articles).

| Piece                  | Location                                                                                 |
| ---------------------- | ---------------------------------------------------------------------------------------- |
| Catalogue              | `lr_fedlex.geneva` (`GENEVA_ACTS`, `geneva_catalogue()`, `split_canton`)                 |
| Client, parser, import | `lr_fedlex.silgeneve` (`SilgeneveClient`, `parse_silgeneve_act`, `import_geneva_act`)    |
| `StatutePort` store    | `lr_fedlex.GenevaStatuteStore`, beside the federal one in `lr_fedlex.CombinedStatuteStore` |
| Citation parser        | `lr_fedlex.extract_references(text, canton="GE")`                                        |
| Import command         | `manage.py import_silgeneve` (`makim django.import-silgeneve`)                           |
| Coverage               | `geneva_statutes` of `GET /api/project/statutes/coverage/`                               |
| Setting                | `RSGE_INDEX` (alias, default `rsge_articles`)                                            |

### Source format

silgeneve publishes no structured format: no XML (Akoma Ntoso or other), no
API and no open-data export of the rsGE (checked December 2026: the
`legis/data/rsg_e4_10.xml`, `.pdf` and `.docx` addresses answer 404 and the
`legis/data/` listing is forbidden). Each act is one HTML page exported from
Word, in windows-1252, holding the text in force with its footnotes and its
history: `https://silgeneve.ch/legis/data/rsg_e4_10.htm` for rsGE E 4 10.
The page name is the rsGE number in lower case without its first space, the
second space an underscore and a dot `p` (`E 4 10` → `rsg_e4_10`,
`E 2 05.04` → `rsg_e2_05p04`). The table of contents
(`legis/program/books/rsg/toc.htm`) lists the 860 acts in force, each with a
unique abbreviation. The import reads the act pages, one at a time, two
seconds apart, with a User-Agent that names the application only.

A single-article act (« Article unique », rsGE L 5 15) is indexed with the
article `unique`. A page holding no article at all (`SilgeneveNoArticle`:
the Act of Union of 1814, treaties and agreements written as running text,
27 of the 820 acts of the table on 20 December 2026) is skipped and listed,
not failed; more than `MAX_SKIPPED_SHARE` (10 %) of a run of at least
`SKIPPED_SHARE_MIN_ACTS` (20) acts skipped fails it, as a parser that no
longer reads the pages would.

### Index

The Geneva documents have the fields and the mapping of `fedlex_articles`
([Index](#index)): `sr` is the rsGE number, `lang` always `fr`, `url` the
act's page (silgeneve has no article anchors), `version_date` the « Dernières
modifications au … » date of the page (else the latest entry into force it
gives) and `valid_until` empty. They live in an index of their own, over
versioned indexes with the same alias swap (`lr_search.swap_alias`), rather
than in `fedlex_articles`:

- a whole-catalogue Fedlex run removes the acts that are not in the federal
  catalogue, and `import_fedlex --recreate` rebuilds the federal index only:
  Geneva acts there would be pruned or lost;
- `fedlex_status` would report every Geneva act as obsolete, and the shrink
  checks of a rebuild would count them;
- a federal search must never return a Geneva article, nor a Geneva search a
  federal one, without a filter in every query;
- the two sources change at their own pace (Fedlex daily, silgeneve when the
  Grand Council's amendments come into force) and are imported apart.

The Geneva store (`GenevaStatuteStore`) reads it with the federal store's
code: lookups by stable id (`E 5 10:fr:62`), BM25 search in French. Its
articles carry `StatuteArticle.canton` `GE`, which the index does not store.

### Acts

The import covers by default every act of silgeneve's table of contents
(`lr_fedlex.rsge_table_numbers`, about 820 acts in force: laws and
regulations), with the Geneva catalogue and every act the index holds. The
LTPH (E 3 10, the labour court) was in no catalogue: a Geneva employment
memo could not name its court. The 40 table entries numbered « .0 »
(`rsg_e4_55p0`, the laws authorising the accession to an intercantonal
concordat) have no rsGE number of their own and are left out; when the
table cannot be read, the run imports the catalogue and the acts held and
says so. The Geneva catalogue (`lr_fedlex.GENEVA_ACTS`) lists the acts the
citation parser knows, with their aliases: the constitution, procedure
and courts, costs and legal aid, State liability, police and prison, staff
and communes, schools, tax, social aid, housing, construction and planning.
Their abbreviations are the official ones of silgeneve's table of contents.
About 3,000 articles in force (December 2026).

| rsGE      | Abbreviation | Act                                                                                     |
| --------- | ------------ | --------------------------------------------------------------------------------------- |
| A 2 00    | Cst-GE       | Constitution de la République et canton de Genève                                       |
| A 2 08    | LIPAD        | Loi sur l'information du public, l'accès aux documents et la protection des données     |
| A 2 40    | LREC         | Loi sur la responsabilité de l'Etat et des communes                                     |
| B 1 01    | LRGC         | Loi portant règlement du Grand Conseil                                                  |
| B 5 05    | LPAC         | Loi générale relative au personnel de l'administration cantonale (…)                    |
| B 5 05.01 | RPAC         | Règlement d'application de la LPAC                                                      |
| B 6 05    | LAC          | Loi sur l'administration des communes                                                   |
| C 1 10    | LIP          | Loi sur l'instruction publique                                                          |
| D 3 05    | LCP          | Loi générale sur les contributions publiques                                            |
| D 3 08    | LIPP         | Loi sur l'imposition des personnes physiques                                            |
| D 3 17    | LPFisc       | Loi de procédure fiscale                                                                |
| E 1 05    | LaCC         | Loi d'application du code civil suisse (…)                                              |
| E 1 05.10 | RTFMC        | Règlement fixant le tarif des frais en matière civile                                   |
| E 2 05    | LOJ          | Loi sur l'organisation judiciaire                                                       |
| E 2 05.04 | RAJ          | Règlement sur l'assistance juridique (…)                                                |
| E 3 60    | LaLP         | Loi d'application de la loi fédérale sur la poursuite pour dettes et la faillite        |
| E 4 05    | LPG          | Loi pénale genevoise                                                                    |
| E 4 10    | LaCP         | Loi d'application du code pénal suisse (…)                                              |
| E 4 10.03 | RTFMP        | Règlement fixant le tarif des frais en matière pénale                                   |
| E 5 10    | LPA          | Loi sur la procédure administrative                                                     |
| E 5 10.03 | RFPA         | Règlement sur les frais, émoluments et indemnités en procédure administrative           |
| E 6 10    | LPAv         | Loi sur la profession d'avocat                                                          |
| F 1 05    | LPol         | Loi sur la police                                                                       |
| F 1 50.04 | RRIP         | Règlement sur le régime intérieur de la prison (…)                                      |
| F 2 10    | LaLEtr       | Loi d'application de la loi fédérale sur les étrangers (also cited `LaLEI`)             |
| H 1 05    | LaLCR        | Loi d'application de la législation fédérale sur la circulation routière                |
| I 4 05    | LGL          | Loi générale sur le logement et la protection des locataires                            |
| J 4 04    | LASLP        | Loi sur l'aide sociale et la lutte contre la précarité                                  |
| J 4 10    | LaLAVI       | Loi d'application de la loi fédérale sur l'aide aux victimes d'infractions              |
| J 4 25    | LPCC         | Loi sur les prestations complémentaires cantonales                                      |
| L 1 30    | LaLAT        | Loi d'application de la loi fédérale sur l'aménagement du territoire                    |
| L 5 05    | LCI          | Loi sur les constructions et les installations diverses                                 |
| L 5 20    | LDTR         | Loi sur les démolitions, transformations et rénovations de maisons d'habitation (…)     |

One act is imported by its rsGE number (`import_silgeneve --acts "F 3
20"`). The statute API finds any act by its rsGE number or its abbreviation
with the canton, and the research's searches find its articles; the
citation parser knows every act of the table: the packaged
`lr_fedlex/rsge_acts.json` (rsGE number, abbreviation and title of the 820
acts, written by `scripts/build_rsge_catalogue.py` from the table; run it when
acts are added or repealed) completes `GENEVA_ACTS`, whose entries keep their
aliases. In a Geneva text, an abbreviation no Geneva act bears is read as the
federal act's, curated or not; in another canton's text a non-curated federal
act still needs its SR number or title.

### Parsing

`lr_fedlex.parse_silgeneve_act` reads the Word styles of the page:

- the header table: the title and the abbreviation (`TitreLoi`), the rsGE
  number (`NoLoi`), the dates of adoption and entry into force, and « Dernières
  modifications au … » (or « Refonte » for a recast act);
- the headings (`partie`, `titre`, `chapitre`, `section`, and the headings
  written in the text between articles) as `section_path`;
- the article headers `Art. 10A Heading`: the number is canonical like a
  federal one (`10a`), the heading kept; a footnote call `(19)` is dropped,
  and a header Word gave another style (after a page break, `Art. 63` in bold
  in a text paragraph) is still read as one;
- the paragraphs numbered `<sup>1</sup>`, their lists (`a)`, `1°`, `1.`, `-`)
  with nested lists folded into their item, and tables (fees, tax brackets)
  row by row;
- repealed articles (`Art. 19(19)` without text, `[Art. 36A, 36B]`) are
  listed as repealed and not indexed; the history table at the end, and an
  amending act's text printed after the act's final line, are not articles.

Every act of the catalogue was checked: the articles found are the article
headers of the page. The parser is tested on trimmed pages saved from
silgeneve (`libs/lr-fedlex/tests/fixtures/silgeneve_*_html.txt`).

### Citations

The citation parser (`extract_references`, `parse_reference`) reads a Geneva
act where the text says so, and only there:

- an rsGE number, or an abbreviation of the Geneva catalogue followed by the
  canton (`LPA/GE`, `LPA-GE`, `LPA GE`, `LPA (GE)`, `LPA genevoise`, `Cst./GE`
  for the constitution) is the Geneva act in any text;
- a bare abbreviation is a Geneva act only with `canton="GE"`: the text of a
  Geneva decision, and in the research engine the memo and the planner's bases
  when the forum canton is Geneva. A curated federal act still wins (`CPP`,
  `Cst.`), a federal act generated from Fedlex with the abbreviation of a
  Geneva act wins only when the text gives its SR number or title, and the
  withheld abbreviations (`LPA`, `LOJ`, `LPol`, `LCI`, `LIPP`, `LIP`) are
  Geneva's;
- another canton's marker (`LPA/VD`, `KV ZH`) names no indexed act.

A Geneva reference sets `StatuteReference.canton` (`GE`) and `cantonal_sr`
(the rsGE number); `sr`, the federal SR number, stays empty. The decision
viewer links it to the article (`canton` `GE` on the link), the research
engine asks the store for it by its rsGE number, and the memo labels it with
the canton (`Art. 62 al. 1 LPA/GE`). The checks never match a Geneva citation
with a federal article, nor the reverse.

### Import

```bash
python manage.py import_silgeneve --acts "LaCP,E 5 10" --dry-run   # parse only
python manage.py import_silgeneve                    # the catalogue and the acts indexed
python manage.py import_silgeneve --acts "F 3 20"    # add an act
python manage.py import_silgeneve --remove "F 3 20"  # delete an act (repealed)
python manage.py import_silgeneve --recreate         # rebuild into a new index
```

or `makim django.import-silgeneve` with the same options (`--acts`,
`--remove`, `--recreate true`, `--delay`, `--dry-run true`). The first run
creates the index and the alias and serves it as it fills. A run writes into
the index behind the alias: documents are upserted by their stable id and the
articles no longer in the act are deleted, unless the page is older than the
indexed version or would remove more than a few percent of the act's articles
(`lr_fedlex.stale_delete_refusal`): the act then keeps its text and counts as
failed. `--recreate` fills a new index and moves the alias only when every act
imported; otherwise the new index is deleted and the previous one stays in
use. A failed act never stops the run; the run exits non-zero when one
failed, and lists them. The coverage page counts the index again as the run
ends. The catalogue's 33 acts take about two minutes.

On the server, once the code is deployed:

1. `makim django.import-silgeneve --dry-run true` parses every act and prints
   its articles (optional);
2. `makim django.import-silgeneve` creates `rsge_articles` and imports the
   acts;
3. the crontab gets a weekly run, beside the Fedlex ones:

```cron
# m h dom mon dow
29 3 * * 1 cd ~/literev-legal-modern && flock -n ~/silgeneve-import.lock micromamba run -n literev-legal makim django.import-silgeneve >> ~/silgeneve-import.log 2>&1
```

silgeneve publishes an amendment when it comes into force, so a weekly run
keeps the index at most a week behind; a page whose date did not change is
written again unchanged (silgeneve gives no list of the acts changed).

### Limitations

- The citation parser knows the catalogue's 33 acts; the 860 acts of the
  table of contents could be generated from it like the federal catalogue.
- Geneva articles have no « Décisions qui appliquent cet article » yet (their
  citation forms are not built), and the research engine does not request
  Geneva procedural articles (LPA time limits) the way it requests the
  federal ones (`procedure.py`).
- One version: the text in force. silgeneve keeps no consolidated earlier
  versions in this format.
- The link opens the act's page, not the article: silgeneve has no anchors.
- Search is in French only (Geneva law exists in French only): the research's
  German and Italian queries do not search it.
- The other cantons' acts are in their own index (see below).

## Statutes of the other cantons

The acts in force of every canton but Geneva and Schwyz are indexed article by
article in `CANTONAL_INDEX` (default `cantonal_articles`), with the mapping of
`fedlex_articles`, by `manage.py import_cantonal_statutes`. Each canton is read
from its official systematic collection; `lr_fedlex.CANTONAL_SOURCES` names the
platform of each (December 2026), and each platform has its reader, a
`CantonalSource` (`fetch_index(canton)`: the acts in force; `fetch_act(canton,
entry)`: one act as articles per language), sharing the shapes and the polite
client of `lr_fedlex.cantonal`:

| Platform                        | Cantons                                                                    | Reader              | Format                                       |
| ------------------------------- | -------------------------------------------------------------------------- | ------------------- | -------------------------------------------- |
| LexWork                         | AG, AI, AR, BE, BL, BS, FR, GL, GR, LU, NW, OW, SG, SH, SO, TG, UR, VS, ZG | `lr_fedlex.lexwork` | JSON listing and act tree                    |
| BLV (`prestations.vd.ch`)       | VD                                                                         | `lr_fedlex.blv`     | JSON listing and versions, Akoma Ntoso XHTML |
| RSN (`rsn.ne.ch/DATA/`)         | NE                                                                         | `lr_fedlex.rsn`     | Word-exported HTML (cp1252)                  |
| RL (`www3.ti.ch`)               | TI                                                                         | `lr_fedlex.rl_ti`   | Word-exported HTML (Aspose)                  |
| LS (`www.zh.ch`, `notes.zh.ch`) | ZH                                                                         | `lr_fedlex.zhlex`   | JSON listing, act page, PDF                  |
| RSJU (`rsju.jura.ch`)           | JU                                                                         | `lr_fedlex.rsju`    | HTML listing, PDF                            |

Geneva has its own index (above). Schwyz publishes PDFs on `sz.ch`, whose
`robots.txt` refuses AI agents: it is not read.

### LexWork

Each host answers two JSON requests, no key needed:

- `GET /api/de/texts_of_law/lightweight_index?show_abrogated=false`: every act
  in force, by systematic category, with its number, title and
  `structured_document_id` (`null`: the act is published as a PDF only, and
  skipped). Bern lists 712 acts, Basel-Stadt 1067, Appenzell Ausserrhoden 332
  (66 of them PDF only).
- `GET /api/de/texts_of_law/<number>/show_as_json` (the number URL-encoded:
  Glarus numbers such as `IV G/1/7` contain slashes): the act in force,
  `selected_version.json_content.document`, with a header (title and
  abbreviation per language) and a tree of nodes
  `{type: title|article|paragraph|enumeration, number{lang}, text{lang}, html_content{lang}, children}`,
  every language the canton publishes the act in (German and French in Bern,
  Fribourg and Valais; German, Italian and Romansh in Graubünden, of which
  German and Italian are read).

`version_dates_str` (« Aktuelle Version in Kraft seit: 01.05.2026 bis:
31.12.2026 ») gives `version_date` and `valid_until`. A repealed article or
paragraph is « … »: the article is left out (and counted), the paragraph
dropped. LexWork's change marks (`*`) and zero-width spaces are removed. Article
numbers are read with or without `§` (Aargau numbers its paragraphs `§ 1`).

### Vaud (BLV)

`https://prestations.vd.ch/pub/blv-publication/api/`:
`recueil-systematique` gives the volumes, `recueil-systematique?code=<volume>`
the tree whose `ACTE` leaves are the acts (number, « CODE du 12.01.2010 de
droit privé judiciaire vaudois (CDPJ; BLV 211.02) », act id);
`actes/CONSOLIDE?id=<act id>&cote=<number>` the versions (the `ACTUELLE` one,
its start and the next version's date); `actes/<html id>/html` the text, an
Akoma Ntoso rendering (`akn-article-container`, `akn-alinea`, `akn-point`) whose
footnote calls and amendment history are dropped. About 900 acts, three
requests each.

### Neuchâtel (RSN)

`https://rsn.ne.ch/DATA/program/books/rsne/toc.htm` lists the 824 acts in force;
`htm/<number>.htm` is the act, Word-exported HTML in cp1252: articles in bold
(`Article premier`, `Art. 16a`), the marginal note before the article
(`xMarginale`), titles, chapters and sections (`xTitre`, `xChapitre`,
`xSection`), items `xRetrait*`, footnote calls dropped, « État au 1er janvier
2026 » the version. Repealed ranges (« Art. 42 à Art. 48 ») are listed as
repealed. The site's `robots.txt` allows `/DATA/` only, the only path read.

### Ticino (RL)

`https://www3.ti.ch/CAN/RLeggi/public/index.php/raccolta-leggi/elenco-atti`
lists the 623 acts in force; `legge-piatta/num/<id>` is the act, Word HTML
(Aspose) read by its styles: the bold « Art. 2 », the bold heading line before
it, capoversi in a small raised span, letters by their indent, « Capitolo … »
lines for the path, « … » for what is repealed; « (stato 18 dicembre 2026) » is
the version. Italian only.

### Zurich (LS)

The search of `zh.ch`'s collection answers JSON (`…zhweb-zhlex-ls.zhweb-cache.json?fileNumber=<1..14>&page=<n>`,
15 acts a page, about 945 acts); the act's page gives the consolidation's date
and the PDF on `www.notes.zh.ch`. The PDF is read by font size and position
(`pypdf`): `§ 12.` or `Art. 12` in body size, the marginal note in a smaller
size beside it, paragraph numbers raised at a line's start, footnote calls
raised elsewhere (dropped), the endnotes and page headers dropped. German only.

### Jura (RSJU)

`https://rsju.jura.ch/Scripts/Modules/Sitemap/Sitemap.aspx?idn=9574` lists the
categories (those named `Obsolete` hold repealed texts, skipped), each
category's `List.aspx?idn=<n>&name=SubCategories` its acts; the act's
`viewdocument.html?…&download=1` is the PDF in force, the file name giving the
version (`913.1_01.07.2026.pdf`). The PDF is read by font size and position:
`Article premier`, `Art. 12`, the note in the left margin, paragraph numbers,
items, `TITRE` / `CHAPITRE` / `SECTION` lines, footnote calls (« 21) » glued to a
number) dropped. A PDF without an article (« non publié dans le Recueil
systématique ») is skipped. French only.

### Index

The fields of `fedlex_articles`, per article and language:

| Field          | Cantonal value                                                                                         |
| -------------- | ------------------------------------------------------------------------------------------------------ |
| `sr`           | the canton and the act's number: `BE 161.1` (never a federal SR number, unique across cantons)         |
| `act_abbr`     | the abbreviation in the document's language: `GSOG` (de), `LOJM` (fr); empty when the act has none     |
| `act_abbrs`    | every abbreviation, bare and with the canton: `GSOG`, `LOJM`, `GSOG/BE`, `LOJM/BE`                     |
| `lang`         | each language the canton publishes the act in (fr, de, it)                                             |
| `url`          | the act's page on the canton's site, `https://www.belex.sites.be.ch/app/fr/texts_of_law/161.1`         |
| `version_date` | the date the version in force took effect                                                              |
| `valid_until`  | the end of that version when the platform gives one, else empty                                        |
| `act_kind`     | `core` (the constitution), `act` (laws), `ordinance` (ordinances, regulations), `other`, by the title  |

Document id: `{sr}:{lang}:{article}` (`BE 161.1:fr:2`). The canton is not a
field: the store filters on the prefix of `sr` and sets `StatuteArticle.canton`
from it.

### Designations

`lr_fedlex.cantonal_designation` reads the act of a canton of the index:

- by its number: `BE 161.1`, `161.1/BE`;
- by its abbreviation with the canton: `GSOG/BE`, `LOJM BE`, `VRPG (BE)` (the
  markers of `split_canton`, as for Geneva).

`CantonalStatuteStore.get` reads the article in the requested language, else in
the act's other languages; an abbreviation that several acts of the canton bear
finds nothing. `CantonalStatuteStore.search(query, lang=..., canton=...)`
searches one canton's articles in `lang`, and when the canton has none in that
language (Aargau in French) in its other languages, the first with a match.
`CombinedStatuteStore` routes a Geneva designation to the Geneva store, a
index's cantons' to the cantonal store and the rest to the federal one, and with
a `canton` whose law is indexed adds its best articles after the federal results
(at most half of `size`).

In a research whose forum canton is a canton of the index, the planner's « art. 12
LPers/VD » form is read as above; an abbreviation written without the canton
that lr_fedlex left unresolved (not an act of the catalogue, or one a cantonal
act may bear) is looked up first as the forum canton's act (`LOJM/BE`), then as
written (`lr_research.references.act_variants`). The forum's competent court is
searched in its law like Geneva's. The memo and the statute page show such an
article's number as is (`BE 161.1`), and its source by the canton's site
(`belex.sites.be.ch`).

### Import

```bash
python manage.py import_cantonal_statutes --cantons BE --acts "161.1,155.21" --dry-run
python manage.py import_cantonal_statutes                # every canton (weekly)
python manage.py import_cantonal_statutes --cantons VD,NE,TI
python manage.py import_cantonal_statutes --remove "BE 161.1"
python manage.py import_cantonal_statutes --recreate     # new index, alias swapped when every act imported
```

For each canton the listing is read, then each act with a text, one request at a
time over every platform, `--delay` seconds apart (1 by default), with the
User-Agent `literev-statutes/<version> (statute index)`. Every language of an act is written
with `index_documents`, like the federal and Geneva acts: in place by stable id,
the articles no longer in the act deleted, unless the answer is older than the
indexed version or would remove more than a few percent of the act's articles.
The acts of a canton the index holds but the canton no longer lists in force
(repealed) are deleted, once its listing was read (a listing that fails removes
nothing). An act without articles is skipped and listed; a failed act never
stops the run, which exits non-zero and lists the failures. The coverage page
lists the index canton by canton, counted again as the run ends.

The LexWork cantons hold about 11,500 acts in force (9,747 with articles at the
first import, December 2026: 280,098 articles), the other five about 4,200; a
full run is about five hours at one request a second. On the server, once
deployed:

1. `makim django.import-cantonal-statutes --cantons VD --dry-run true`
   (optional);
2. `makim django.import-cantonal-statutes` creates `cantonal_articles` if
   needed and imports every canton;
3. the crontab gets a weekly run:

```cron
# m h dom mon dow
37 1 * * 3 flock -n /home/deploy/cantonal-import.lock /home/deploy/deploy/dc.sh run --rm --no-deps -T literev python manage.py import_cantonal_statutes >> /home/deploy/logs/cron-cantonal.log 2>&1
```

### Limitations

- Schwyz is not read (its site refuses AI agents); Geneva has its own index.
- Acts LexWork publishes as PDF only, or whose structured text is empty
  (intercantonal agreements, older acts: about 1,300 of the 19 cantons' acts,
  among them 122 in Obwalden and 151 in Solothurn), are skipped and listed.
- The PDF readers (Zurich, Jura) rebuild the text from the PDF's layout: a
  table, a hyphenated word or a marginal note beside a paragraph may come out
  rough, and a scanned PDF without text is skipped.
- Text after the last article (promulgation, annexes, unnumbered transitional
  provisions) is not read.
- One version: the text in force (future versions are not read).
- The link opens the act's page, not the article.
- Cantonal articles have no « Décisions qui appliquent cet article », and their
  citations in decisions are not linked (Geneva's are).
- The citation parser has no catalogue of these acts: a bare abbreviation is
  read as the forum canton's only in a research (above), not in the text of a
  decision.
