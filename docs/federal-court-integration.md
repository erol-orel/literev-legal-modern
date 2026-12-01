# Swiss federal and cantonal courts (entscheidsuche.ch, DE / FR / IT)

This guide explains how Swiss court decisions — the federal courts and every
cantonal court published on [entscheidsuche.ch](https://entscheidsuche.ch) —
become searchable sources in `literev-legal`: the source registry, the importer,
the document schema and the court list.

> **Language note.** Swiss courts publish in **German, French and Italian** —
> not English. "Native language" here means DE/FR/IT. Optional English
> machine-translation is a separate, additive feature.

---

## 1. How a "source" works

A _source_ is **one Elasticsearch index**, named after the source key. The
single list of sources is the registry
[`src/backend/literev/libs/sources.py`](../src/backend/literev/libs/sources.py)
(`SOURCES`: key, French label, level `federal` / `cantonal` / `international`,
canton). Everything else derives from it:

- `literev.libs.search` — `SEARCH_SOURCE_OPTIONS` / `SEARCH_SOURCE_VALUES` (the
  validation gate) and `get_search_source_options()`, which Django passes to the
  React search page as `search.sources` (`value`, `label`, `level`, `canton`).
  The page groups them in a searchable picker: federal courts, cantonal courts
  by canton, international courts, each group with a "select all" box.
- `literev.libs.entscheidsuche` — `FEDERAL_COURTS` / `CANTONAL_COURTS`: which
  entscheidsuche records make up each source (§4).
- The research assistant (see [legal-research.md](legal-research.md)) reads
  `level` and `canton` to group decisions in the memo.

At search time, `literev.tasks.back_get_documents` loops over
`project.selected_indices` and runs one `ElasticSearchCollector(index_name)` per
index (`src/backend/literev/libs/collectors.py`), mapping each ES hit into a
per-project `Document` row (`src/backend/literev/libs/pipeline.py`
`create_document_db`).

Per-chamber RAG additionally maps the source string to a ChromaDB collection in
`src/backend/literev/libs/chroma_utils.py` (`CHAMBER_COLLECTION_FALLBACKS`).

---

## 2. Prerequisites

| Prerequisite                                                                  | Why                                                                                                                       | Where                                                                             |
| ----------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| Outbound HTTPS to `entscheidsuche.ch`                                         | The importer reads the public search endpoint (§3).                                                                       | —                                                                                 |
| Elasticsearch                                                                 | Destination of the imported decisions.                                                                                    | `ES_HOST_URL`, `ES_USERNAME`, `ES_PASSWORD`, `ES_SSL_CERTS` in `settings/base.py` |
| **`OPENAI_API_KEY`**                                                          | Embeddings (`text-embedding-3-large`) + RAG answers (`gpt-4.1-mini`). The model is already multilingual — no swap needed. | `settings/base.py`; read lazily by `chroma_utils` / `lr_legal`                    |
| **spaCy models** `de_core_news_sm`, `it_core_news_sm` (and `fr_core_news_sm`) | Lemmatisation for clustering preprocessing per language.                                                                  | installed in the conda/pip environment                                            |
| `lingua-language-detector`                                                    | Re-detects the language of records whose recorded language is unusable (§3).                                              | app dependency (`pyproject.toml`)                                                 |

entscheidsuche.ch is a non-profit open-data portal; confirm licensing and
attribution for your deployment before ingesting.

---

## 3. Importing: `manage.py import_entscheidsuche`

### The entscheidsuche endpoint

The importer reads `https://entscheidsuche.ch/_search_KI.php/elasticsearch`
(`--source-url`), the Elasticsearch 8 proxy behind the entscheidsuche.ch search
box. It only accepts `POST /_search`: there is no scroll (the `scroll` parameter
is ignored and no `_scroll_id` comes back), so pages are fetched with
`search_after` on a stable sort (date, then id; best matches first with
`--query`). The same endpoint serves about 5 million embedding chunks besides
the ~800,000 decisions, so every query is limited to the decision indexes with
`{"prefix": {"_index": "entscheidsuche.v2-"}}` (`--index-prefix`). The former
`https://entscheidsuche.pansoft.de:9200` cluster is not reachable on port 443
and is no longer used; `search_after` is the single code path, and it also works
against a plain Elasticsearch given with `--source-url` (pass
`--index-prefix ''` if its index names differ). Transient HTTP errors (429, 5xx)
are retried with back-off.

### Selecting courts

| Option                     | Effect                                                                               |
| -------------------------- | ------------------------------------------------------------------------------------ |
| _(none)_                   | The Federal Supreme Court (`bundesgericht`).                                         |
| `--source KEY[,KEY…]`      | These sources, in this order (repeatable).                                           |
| `--canton XX[,XX…]`        | Every registered court of these cantons (`CH` = the federal courts).                 |
| `--level federal/cantonal` | Every registered court of that level.                                                |
| `--all`                    | Every registered court (narrowed by `--canton` / `--level` when given).              |
| `--index NAME`             | Write into another index than the source key (one court only, e.g. a scratch index). |

Each court is imported into the index named after its source key.

### Filtering

| Option                      | Effect                                                                                                                                                                                                                     |
| --------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `--language de/fr/it`       | Only decisions in that language. Records whose recorded language is not de/fr/it are fetched too, their language is re-detected from the text, and only the requested language is kept.                                    |
| `--query TEXT`              | Full-text filter (Elasticsearch `simple_query_string`, all words required, `"phrase"`, `\|` for OR, `-` to exclude) over the same fields and boosts as the entscheidsuche search box; the best matches are imported first. |
| `--from-date` / `--to-date` | Decision date range (`YYYY-MM-DD`, inclusive). Undated decisions are left out when a range is given.                                                                                                                       |
| `--limit N`                 | At most N documents per court.                                                                                                                                                                                             |

### Writing

Documents are written with the Elasticsearch `_bulk` helper (`--bulk-size`,
default 500) under their `record_key`, so a re-run overwrites rather than
duplicates. A failed bulk action (e.g. a mapping conflict) is logged and
counted; a court whose import fails (endpoint or Elasticsearch error) is
reported and the run continues with the next court, then exits with an error
listing the failed courts. `--recreate-index` deletes each target index first,
which drops documents that no longer belong to the court (needed once for the
Valais fix, §4). `--dry-run` maps and counts without writing and prints the
first three documents. One summary line is printed per court:

```
vd_tc: 566 matching, imported 566 (skipped 0 without text, 0 in another language, 0 outside the dates).
```

### Examples

```bash
cd src/backend
# Preview 5 French Federal Supreme Court decisions
python manage.py import_entscheidsuche --language fr --limit 5 --dry-run
# Targeted French sample from four courts
python manage.py import_entscheidsuche --source bundesgericht,atf,ge_tp,vd_tc \
    --language fr --query "429 CPP détention indemnité tort moral"
# Every court of Vaud and Geneva since 2020
python manage.py import_entscheidsuche --canton VD,GE --from-date 2020-01-01
# Everything (about 800,000 decisions)
python manage.py import_entscheidsuche --all
```

The makim wrapper takes the same options
(`makim federal.import --source atf --language fr --query "429 CPP"`,
`--canton`, `--level`, `--all`, `--from-date`, `--to-date`, `--limit`,
`--dry-run`) and runs the command in the app container when `USE_CONTAINER=true`
([`scripts/import_entscheidsuche.sh`](../scripts/import_entscheidsuche.sh)).

### Data quirks handled by the mapper

All verified against the live data (November 2026):

- **No usable text.** Scanned PDFs without OCR and placeholders
  (`RÉPUBLIQUE ET CANTON DE GENÈVE POUVOIR JUDICIAIRE`, `1102 [...]`) carry a
  near-empty `attachment.content`; records with fewer than 200 letters are
  skipped ("without text" in the summary).
- **Bogus languages.** Those empty records are tagged `lt`, `sl`, `ro`… (6,476
  `lt` and 318 `sl` in GE_CJ alone); Obwalden records carry no language at all.
  A recorded language other than de/fr/it is re-detected from the text with
  lingua (`en` and other languages give an empty `language`).
- **Undated decisions** have an id ending in `_nodate` and the placeholder date
  `2021-01-01` upstream (all of Appenzell Ausserrhoden's, some of Basel-Stadt,
  Thurgau and the ATF); GR_KG has 836 records with no date at all. Their
  `decision_date` is left empty, so date-filtered project searches skip them
  while the research assistant still finds them.
- **Leading decisions** (ATF) only carry the volume year as date (`2017-01-01`);
  the exact date is read from the header (`6B_478/2016 du 8 juin 2017` →
  `2017-06-08`), and an undated ATF gets its volume year (volume N = year N +
  1874).
- **Abstracts** are cleaned of their HTML, of the `Regeste` heading, of "Diese
  Zusammenfassung existiert nur auf Französisch"-style notes and of repeated
  segments.

---

## 4. Registered courts

### One source per court

Each entscheidsuche record is filed under
`hierarchy = [canton, court, chamber]`. The court (`hierarchy[1]`, e.g. `ZH_OG`)
is the natural source: it is what lawyers cite and filter on, it keeps the
existing keys (`vd_tc`, `ge_tp`, …) and it is stable. Chambers would be too fine
(Vaud's Tribunal cantonal alone has 22) and the scraper families (`AG_Gerichte`,
`VD_Omni`) mix courts with governments and departments. So every court is one
source, keyed by its lower-cased `hierarchy[1]` code, labelled
`<canton in French> — <court in French> (<original name>)`, with level
`cantonal` and its canton code. The two exceptions to "one code, one source" are
deliberate:

- **ATF** (`atf`) leaves out chamber `CH_BGE_012`: those are the European Court
  of Human Rights judgments concerning Switzerland, which belong to the
  international `echr` source (HUDOC).
- **Valais.** entscheidsuche files every Valais decision under `VS_BZG` (chamber
  `VS_BZG_999`, "autres"); `VS_TC` is empty. 4,397 of the 4,699 records are
  Kantonsgericht decisions (`meta` starts with `KGVS`, case numbers
  `C1 17 184`…), the other 302 are district court decisions (`meta` `TDSIO`,
  `TDMAR`, `TDENT`…). `vs_tc` therefore reads `VS_TC` plus the `KGVS` records of
  `VS_BZG`, and `vs_bzg` the remaining district court records. Both keys and
  labels are unchanged (they are stored on projects). **Deployment note:** an
  index imported before this fix holds all Valais decisions in `vs_bzg`;
  re-import with `import_entscheidsuche --source vs_tc,vs_bzg --recreate-index`.

The registry tests (`test_cantonal_sources.py`) check every code of the live
hierarchy aggregation (saved in
`src/backend/literev/tests/data/entscheidsuche/hierarchy_counts.json`) is either
registered or listed with a reason in `entscheidsuche.UNREGISTERED_CODES`, and
that every registered court has documents. To refresh it, POST
`{"size":0,"query":{"bool":{"filter":[{"prefix":{"_index":"entscheidsuche.v2-"}}]}},"aggs":{"h":{"terms":{"field":"hierarchy","size":1000}}}}`
to the endpoint.

### Mapped fields

Besides the fields the collector reads (§5), every document carries the optional
fields of the research contract ([legal-research.md](legal-research.md)):

| Field      | Value                                                                                                                                                                                                                                                                                                                                                                                                                   |
| ---------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `court`    | French court name: `Tribunal fédéral`, `Tribunal pénal fédéral`, `Tribunal supérieur (Obergericht)`… (the label without its canton).                                                                                                                                                                                                                                                                                    |
| `canton`   | `CH` for the federal courts, the two-letter canton otherwise.                                                                                                                                                                                                                                                                                                                                                           |
| `citation` | The case number as the court writes it: `6B_1374/2021` (Federal Supreme Court since 2007), `1P.573/1999` (before 2007, recorded `1P-573/1999`), `I 106/95` (former Federal Insurance Court, recorded `I_106/1995`), `UH110338`, `60.2018.3`, `C1 17 184`… Leading decisions in the decision's language: `ATF 143 IV 339` (fr), `BGE 143 IV 339` (de), `DTF 143 IV 339` (it), parts `Ia`/`Ib` normalised from `IA`/`IB`. |
| `url`      | `attachment.content_url`, the original PDF/HTML on entscheidsuche.ch (present on every record with text).                                                                                                                                                                                                                                                                                                               |
| `title`    | Subject line: the first sentence of the abstract (for an ATF, the regeste heading: cited articles and subject), else the `Objet` / `Gegenstand` / `Oggetto` line of the decision (Federal Supreme Court), cut at 200 characters.                                                                                                                                                                                        |

`procedure_type` is the registry label, `decision_type` the first case number,
`summary` the cleaned abstract and `descriptors` entscheidsuche's own title
line.

### Federal courts

| Court (`hierarchy`)         | Source key                  | Label                                                      | Decisions |
| --------------------------- | --------------------------- | ---------------------------------------------------------- | --------- |
| `CH_BGer`                   | `bundesgericht`             | Tribunal fédéral (Bundesgericht)                           | 180,039   |
| `CH_BGE` minus `CH_BGE_012` | `atf`                       | Tribunal fédéral — arrêts principaux (ATF)                 | 20,894    |
| `CH_BGB`                    | `atf_avant_1954`            | Tribunal fédéral — arrêts principaux 1875-1953 (ATF)       | 14,739    |
| `CH_BVGE`                   | `bundesverwaltungsgericht`  | Tribunal administratif fédéral                             | 95,445    |
| `CH_BSTG`                   | `bundesstrafgericht`        | Tribunal pénal fédéral                                     | 11,964    |
| `CH_PATG`                   | `bundespatentgericht`       | Tribunal fédéral des brevets                               | 233       |
| `CH_MKG`                    | `militaerkassationsgericht` | Tribunal militaire de cassation (Militärkassationsgericht) | 104       |

`atf` is the officially published leading-decisions series of the Tribunal
fédéral — a curated subset with its own record keys, registered as a distinct
source so it can be searched on its own; `atf_avant_1954` holds volumes 1-79
(1875-1953), digitised by the University of Bern.

### Cantonal courts

Document counts are those of the live hierarchy aggregation (November 2026); 87
courts in 25 cantons.

| Canton | Court (`hierarchy`)             | Source key | Label                                                                                                                            | Decisions |
| ------ | ------------------------------- | ---------- | -------------------------------------------------------------------------------------------------------------------------------- | --------- |
| AG     | `AG_AK`                         | `ag_ak`    | Argovie — Commission des avocats (Anwaltskommission)                                                                             | 62        |
| AG     | `AG_AUK`                        | `ag_auk`   | Argovie — Commission de surveillance (Aufsichtskommission)                                                                       | 21        |
| AG     | `AG_JG`                         | `ag_jg`    | Argovie — Tribunal de la magistrature (Justizgericht)                                                                            | 6         |
| AG     | `AG_OG`                         | `ag_og`    | Argovie — Tribunal supérieur (Obergericht)                                                                                       | 9,526     |
| AG     | `AG_SVWG`                       | `ag_svwg`  | Argovie — Tribunal administratif spécial (Spezialverwaltungsgericht)                                                             | 1,381     |
| AI     | `AI_BZG`                        | `ai_bzg`   | Appenzell Rhodes-Intérieures — Tribunal de district (Bezirksgericht)                                                             | 32        |
| AI     | `AI_XX`                         | `ai_xx`    | Appenzell Rhodes-Intérieures — Recueil des décisions judiciaires (Gerichtsentscheide)                                            | 32        |
| AR     | `AR_KG`                         | `ar_kg`    | Appenzell Rhodes-Extérieures — Tribunal cantonal (Kantonsgericht)                                                                | 1,187     |
| AR     | `AR_OG`                         | `ar_og`    | Appenzell Rhodes-Extérieures — Tribunal supérieur (Obergericht)                                                                  | 669       |
| BE     | `BE_AK`                         | `be_ak`    | Berne — Autorité de surveillance des avocats (Anwaltsaufsichtsbehörde)                                                           | 70        |
| BE     | `BE_OG`                         | `be_og`    | Berne — Cour suprême (Obergericht)                                                                                               | 6,095     |
| BE     | `BE_SRK`                        | `be_srk`   | Berne — Commission des recours en matière fiscale (Steuerrekurskommission)                                                       | 369       |
| BE     | `BE_VG`                         | `be_vg`    | Berne — Tribunal administratif                                                                                                   | 11,826    |
| BL     | `BL_EG`                         | `bl_eg`    | Bâle-Campagne — Tribunal d'expropriation (Enteignungsgericht)                                                                    | 165       |
| BL     | `BL_KG`                         | `bl_kg`    | Bâle-Campagne — Tribunal cantonal (Kantonsgericht)                                                                               | 8,539     |
| BL     | `BL_SG`                         | `bl_sg`    | Bâle-Campagne — Tribunal fiscal (Steuergericht)                                                                                  | 760       |
| BL     | `BL_ZMG`                        | `bl_zmg`   | Bâle-Campagne — Tribunal des mesures de contrainte (Zwangsmassnahmengericht)                                                     | 78        |
| BS     | `BS_APG`                        | `bs_apg`   | Bâle-Ville — Cour d'appel (Appellationsgericht)                                                                                  | 8,877     |
| BS     | `BS_SVG`                        | `bs_svg`   | Bâle-Ville — Tribunal des assurances sociales (Sozialversicherungsgericht)                                                       | 2,271     |
| FR     | `FR_TC`                         | `fr_tc`    | Fribourg — Tribunal cantonal                                                                                                     | 14,888    |
| GE     | `GE_CAPJ`                       | `ge_capj`  | Genève — Cour d'appel du pouvoir judiciaire                                                                                      | 73        |
| GE     | `GE_TAPI`                       | `ge_tapi`  | Genève — Tribunal administratif de première instance                                                                             | 2,997     |
| GE     | `GE_TP`                         | `ge_tp`    | Genève — Tribunal pénal                                                                                                          | 811       |
| GL     | `GL_KG`                         | `gl_kg`    | Glaris — Tribunal cantonal (Kantonsgericht)                                                                                      | 9         |
| GL     | `GL_OG`                         | `gl_og`    | Glaris — Tribunal supérieur (Obergericht)                                                                                        | 259       |
| GL     | `GL_VG`                         | `gl_vg`    | Glaris — Tribunal administratif (Verwaltungsgericht)                                                                             | 459       |
| GR     | `GR_KG`                         | `gr_kg`    | Grisons — Tribunal cantonal (Kantonsgericht)                                                                                     | 8,218     |
| GR     | `GR_VG`                         | `gr_vg`    | Grisons — Tribunal administratif (Verwaltungsgericht)                                                                            | 6,801     |
| JU     | `JU_TC`                         | `ju_tc`    | Jura — Tribunal cantonal                                                                                                         | 1,180     |
| JU     | `JU_TPI`                        | `ju_tpi`   | Jura — Tribunal de première instance                                                                                             | 33        |
| LU     | `LU_AUK`                        | `lu_auk`   | Lucerne — Autorités de surveillance et commissions (Aufsichtsbehörden und Kommissionen)                                          | 107       |
| LU     | `LU_BZG`                        | `lu_bzg`   | Lucerne — Tribunaux de première instance (Erstinstanzliche Gerichte)                                                             | 9         |
| LU     | `LU_KG`                         | `lu_kg`    | Lucerne — Tribunal cantonal (Kantonsgericht)                                                                                     | 788       |
| LU     | `LU_OG`                         | `lu_og`    | Lucerne — Tribunal supérieur (Obergericht)                                                                                       | 1,204     |
| LU     | `LU_SA`                         | `lu_sa`    | Lucerne — Tribunal arbitral des assurances sociales (Schiedsgericht Sozialversicherungsrecht)                                    | 2         |
| LU     | `LU_VWG`                        | `lu_vwg`   | Lucerne — Tribunal administratif (Verwaltungsgericht)                                                                            | 1,415     |
| NE     | `NE_ARA`                        | `ne_ara`   | Neuchâtel — Autorité de recours des avocates, des avocats et du notariat                                                         | 9         |
| NE     | `NE_ASL`                        | `ne_asl`   | Neuchâtel — Autorité de surveillance LP                                                                                          | 57        |
| NE     | `NE_ASS`                        | `ne_ass`   | Neuchâtel — Autorité supérieure de surveillance LP                                                                               | 56        |
| NE     | `NE_ATS`                        | `ne_ats`   | Neuchâtel — Autorité tutélaire de surveillance                                                                                   | 49        |
| NE     | `NE_CA`                         | `ne_ca`    | Neuchâtel — Autorité de surveillance des avocats                                                                                 | 10        |
| NE     | `NE_CN`                         | `ne_cn`    | Neuchâtel — Autorité de surveillance du notariat                                                                                 | 1         |
| NE     | `NE_TC`                         | `ne_tc`    | Neuchâtel — Tribunal cantonal                                                                                                    | 7,653     |
| NE     | `NE_TR`                         | `ne_tr`    | Neuchâtel — Tribunaux régionaux                                                                                                  | 13        |
| NW     | `NW_OG`                         | `nw_og`    | Nidwald — Tribunaux (Gerichte)                                                                                                   | 578       |
| SG     | `SG_ABSK`                       | `sg_absk`  | Saint-Gall — Autorité de surveillance en matière de poursuite et de faillite (Aufsichtsbehörde für Schuldbetreibung und Konkurs) | 14        |
| SG     | `SG_HG`                         | `sg_hg`    | Saint-Gall — Tribunal de commerce (Handelsgericht)                                                                               | 55        |
| SG     | `SG_KG`                         | `sg_kg`    | Saint-Gall — Tribunal cantonal (Kantonsgericht)                                                                                  | 1,099     |
| SG     | `SG_VG`                         | `sg_vg`    | Saint-Gall — Tribunal administratif (Verwaltungsgericht)                                                                         | 2,864     |
| SG     | `SG_VSG`                        | `sg_vsg`   | Saint-Gall — Tribunal des assurances (Versicherungsgericht)                                                                      | 7,696     |
| SG     | `SG_VWEK`                       | `sg_vwek`  | Saint-Gall — Commission de recours administrative (Verwaltungsrekurskommission)                                                  | 1,182     |
| SH     | `SH_OG`                         | `sh_og`    | Schaffhouse — Tribunal supérieur (Obergericht)                                                                                   | 1,166     |
| SO     | `SO_OG`                         | `so_og`    | Soleure — Tribunal supérieur (Obergericht)                                                                                       | 4,003     |
| SO     | `SO_SK`                         | `so_sk`    | Soleure — Commission d'estimation (Schätzungskommission)                                                                         | 4         |
| SO     | `SO_STG`                        | `so_stg`   | Soleure — Tribunal fiscal (Steuergericht)                                                                                        | 624       |
| SO     | `SO_VG`                         | `so_vg`    | Soleure — Tribunal administratif (Verwaltungsgericht)                                                                            | 2,435     |
| SO     | `SO_VSG`                        | `so_vsg`   | Soleure — Tribunal des assurances (Versicherungsgericht)                                                                         | 2,452     |
| SZ     | `SZ_KG`                         | `sz_kg`    | Schwytz — Tribunal cantonal (Kantonsgericht)                                                                                     | 3,491     |
| SZ     | `SZ_VG`                         | `sz_vg`    | Schwytz — Tribunal administratif (Verwaltungsgericht)                                                                            | 2,260     |
| TG     | `TG_OG`                         | `tg_og`    | Thurgovie — Tribunal supérieur (Obergericht)                                                                                     | 2,261     |
| TI     | `TI_CARP`                       | `ti_carp`  | Tessin — Cour d'appel et de révision pénale (Corte di appello e di revisione penale)                                             | 499       |
| TI     | `TI_CATI`                       | `ti_cati`  | Tessin — Chambre de droit fiscal (Camera di diritto tributario)                                                                  | 4,293     |
| TI     | `TI_CRP`                        | `ti_crp`   | Tessin — Chambre des recours pénale (Camera dei ricorsi penali)                                                                  | 1,431     |
| TI     | `TI_GIAR`                       | `ti_giar`  | Tessin — Juge de l'instruction et de l'arrestation (Giudice dell'istruzione e dell'arresto)                                      | 1,024     |
| TI     | `TI_PP`                         | `ti_pp`    | Tessin — Président de la Pretura penale (Presidente della Pretura penale)                                                        | 5,348     |
| TI     | `TI_TCA`                        | `ti_tca`   | Tessin — Tribunal cantonal administratif (Tribunale cantonale amministrativo)                                                    | 6,894     |
| TI     | `TI_TCAS`                       | `ti_tcas`  | Tessin — Tribunal cantonal des assurances (Tribunale cantonale delle assicurazioni)                                              | 13,284    |
| TI     | `TI_TE`                         | `ti_te`    | Tessin — Tribunal d'expropriation (Tribunale di espropriazione)                                                                  | 575       |
| TI     | `TI_TPC`                        | `ti_tpc`   | Tessin — Tribunal pénal cantonal (Tribunale penale cantonale)                                                                    | 1,548     |
| TI     | `TI_TRAC`                       | `ti_trac`  | Tessin — Tribunal d'appel, droit civil (Tribunale di appello, diritto civile)                                                    | 21,714    |
| TI     | `TI_TRAP`                       | `ti_trap`  | Tessin — Tribunal d'appel, droit pénal (Tribunale di appello, diritto penale)                                                    | 1,308     |
| TI     | `TI_TRPI`                       | `ti_trpi`  | Tessin — Tribunal de la planification (Tribunale della pianificazione)                                                           | 1,262     |
| UR     | `UR_OG`                         | `ur_og`    | Uri — Tribunal supérieur (Obergericht)                                                                                           | 435       |
| VD     | `VD_TC`                         | `vd_tc`    | Vaud — Tribunal cantonal                                                                                                         | 93,328    |
| VD     | `VD_TN`                         | `vd_tn`    | Vaud — Tribunal neutre                                                                                                           | 8         |
| VS     | `VS_BZG` (meta without `KGVS`)  | `vs_bzg`   | Valais — Tribunaux de district                                                                                                   | 302       |
| VS     | `VS_TC`, `VS_BZG` (meta `KGVS`) | `vs_tc`    | Valais — Tribunal cantonal                                                                                                       | 4,397     |
| ZG     | `ZG_OG`                         | `zg_og`    | Zoug — Tribunal supérieur (Obergericht)                                                                                          | 1,390     |
| ZG     | `ZG_VG`                         | `zg_vg`    | Zoug — Tribunal administratif (Verwaltungsgericht)                                                                               | 1,474     |
| ZH     | `ZH_BK`                         | `zh_bk`    | Zurich — Tribunaux de district (Bezirksgerichte)                                                                                 | 197       |
| ZH     | `ZH_BRK`                        | `zh_brk`   | Zurich — Tribunal des recours en matière de construction (Baurekursgericht)                                                      | 1,238     |
| ZH     | `ZH_HG`                         | `zh_hg`    | Zurich — Tribunal de commerce (Handelsgericht)                                                                                   | 4,728     |
| ZH     | `ZH_KSG`                        | `zh_ksg`   | Zurich — Tribunal de cassation (Kassationsgericht)                                                                               | 1,461     |
| ZH     | `ZH_OG`                         | `zh_og`    | Zurich — Tribunal supérieur (Obergericht)                                                                                        | 30,438    |
| ZH     | `ZH_SRK`                        | `zh_srk`   | Zurich — Tribunal des recours en matière fiscale (Steuerrekursgericht)                                                           | 879       |
| ZH     | `ZH_SVG`                        | `zh_svg`   | Zurich — Tribunal des assurances sociales (Sozialversicherungsgericht)                                                           | 34,940    |
| ZH     | `ZH_VG`                         | `zh_vg`    | Zurich — Tribunal administratif (Verwaltungsgericht)                                                                             | 12,161    |

### Not registered

| `hierarchy` | Decisions | Reason                                                                |
| ----------- | --------- | --------------------------------------------------------------------- |
| `AG_BG`     | 242       | building department collection, administrative authority, not a court |
| `AG_BV`     | 139       | administrative authority, not a court                                 |
| `AG_GB`     | 10        | land register supervision, administrative authority, not a court      |
| `AG_JL`     | 1         | judicial administration, not a court                                  |
| `AG_RR`     | 309       | cantonal government, administrative authority, not a court            |
| `AG_UPL`    | 1         | user uploads of mixed origin, without a reliable court                |
| `AG_VB`     | 102       | administrative authority, not a court                                 |
| `AR_UPL`    | 1         | user uploads of mixed origin, without a reliable court                |
| `BE_UPL`    | 20        | user uploads of mixed origin, without a reliable court                |
| `BE_VB`     | 2,766     | administrative authority, not a court                                 |
| `CH_BR`     | 19        | Federal Council, administrative authority, not a court                |
| `CH_EDÖB`   | 619       | data protection commissioner, administrative authority, not a court   |
| `CH_UPL`    | 5         | user uploads of mixed origin, without a reliable court                |
| `CH_VB`     | 2,501     | federal administration, administrative authority, not a court         |
| `CH_WBK`    | 109       | competition commission, administrative authority, not a court         |
| `FR_UPL`    | 1         | user uploads of mixed origin, without a reliable court                |
| `GE_CJ`     | 90,700    | overlaps the chambre\_\* Geneva sources (internal corpus)             |
| `LU_AVW`    | 81        | administrative authority, not a court                                 |
| `LU_BKD`    | 14        | cantonal department, administrative authority, not a court            |
| `LU_GSD`    | 18        | cantonal department, administrative authority, not a court            |
| `LU_JSD`    | 36        | cantonal department, administrative authority, not a court            |
| `LU_RR`     | 291       | cantonal government, administrative authority, not a court            |
| `LU_UPL`    | 1         | user uploads of mixed origin, without a reliable court                |
| `OW_OG`     | 749       | abstracts only: no decision text on entscheidsuche                    |
| `OW_UPL`    | 2         | user uploads of mixed origin, without a reliable court                |
| `OW_VB`     | 226       | abstracts only: no decision text on entscheidsuche                    |
| `OW_VG`     | 1,226     | abstracts only: no decision text on entscheidsuche                    |
| `SG_DEP`    | 840       | cantonal departments, administrative authority, not a court           |
| `SH_UPL`    | 1         | user uploads of mixed origin, without a reliable court                |
| `TA_DZK`    | 48        | private sports arbitration, not a state court                         |
| `TA_SST`    | 70        | private sports arbitration, not a state court                         |
| `TG_UPL`    | 2         | user uploads of mixed origin, without a reliable court                |
| `VD_SR`     | 1         | cantonal government, administrative authority, not a court            |
| `VD_UPL`    | 1         | user uploads of mixed origin, without a reliable court                |
| `VS_UPL`    | 1         | user uploads of mixed origin, without a reliable court                |
| `ZG_UPL`    | 47        | user uploads of mixed origin, without a reliable court                |
| `ZH_SOBE`   | 2         | two unidentified records without a case number                        |
| `ZH_UPL`    | 4         | user uploads of mixed origin, without a reliable court                |

- **`GE_CJ`** (Genève — Cour de justice): its chambers already ship as the
  `chambre_administrative` / `chambre_penale` / `chambre_civile` sources (loaded
  from the internal Geneva corpus), so importing `GE_CJ` would duplicate them
  via a different pipeline. Registering it is a deliberate, separate decision.
- **Obwalden** has no registered court: its three collections (`OW_OG`, `OW_VB`,
  `OW_VG`) only carry a 250-character abstract on entscheidsuche
  (`content_length` 0, empty original HTML), which is not a decision text.

Registration makes a source **searchable** (and section-RAG-eligible with
graceful fallback). Building its section embeddings is a separate, per-source
step (`federal.embed`) whose cost/quality should be weighed per court.

---

## 5. The Elasticsearch document schema

`lr_search.collectors.get_all_documents_from_es_response` reads these `_source`
fields (see `libs/lr-search/src/lr_search/collectors.py`); the importer fills
them, plus the optional fields of §4:

| ES field                                                                                 | Maps to `Document.`  | Notes                                                                              |
| ---------------------------------------------------------------------------------------- | -------------------- | ---------------------------------------------------------------------------------- |
| `document_text`                                                                          | `raw_document_text`  | **Required** — docs without it are skipped. Full plain text used for search + NLP. |
| `document`                                                                               | `document_html_text` | Empty for entscheidsuche: the plain text renders through the raw-text fallback.    |
| `collector_name`                                                                         | `chamber`            | The source key, e.g. `bundesgericht`                                               |
| `record_key`                                                                             | `record_key`         | entscheidsuche id, e.g. `CH_BGer_006_6B-1374-2021_2023-01-18`; also the ES `_id`   |
| `decision_type`, `decision_date`, `procedure_type`, `descriptors`, `standards`, `result` | same names           | `decision_date` drives the date-range filter                                       |
| `language`                                                                               | `language`           | `de` / `fr` / `it`, or empty                                                       |

The indexes use Elasticsearch's dynamic mapping: `decision_date` is a `date`,
every other field `text` with a `.keyword` sub-field, so exact filters use
`canton.keyword`, `language.keyword`, `citation.keyword`.

### `standards` (normes) — keep it structured

Store cited articles in the compact token form the app already understands, e.g.
`CC.8;CO.336c.al1.letb;Cst.29.al2`. These are parsed and **deep-linked to
Fedlex** automatically (see `lr_legal.legal_refs` and §7). Multilingual code
abbreviations are handled (`ZGB`→CC, `OR`→CO, `StGB`→CP, `BV`→Cst, …). The
entscheidsuche feed has no structured norms, so the importer leaves it empty.

---

## 6. Making it multilingual

The embedding model is already multilingual; the remaining work is in the
preprocessing runtime and (optionally) persistence:

- **Preprocessing** (`libs/lr-preprocessing/src/lr_preprocessing/`) — **done.**
  `utils.detect_language` now returns `fr`/`de`/`it` (or `None` for unsupported
  text), and `utils.lemmatize` / `pipeline.clean_corpus` select the per-language
  spaCy model and stopwords. German/Italian decisions are no longer discarded.
  **The only remaining step is installing the optional spaCy models** —
  `de_core_news_sm` and `it_core_news_sm` — in the runtime; without them the
  pipeline still ingests DE/IT text but skips lemmatization (lower cluster
  quality, no data loss).
- **Prompts** — **done for per-document RAG.** `rag_pdf.py` detects the
  decision's language and answers/summarises in DE/FR/IT accordingly. The
  section-based summary prompts in `chroma_utils.py` and the boolean-query
  helper in `nlp.py` remain French-oriented (optional follow-up).
- **`Document.language`** — persisted from the `language` field the importer
  writes on each ES document.

---

## 7. Already in place

- **Legal-article deep-linking** — cited articles in RAG answers and on the
  document page link to the official **Fedlex** text (`lr_legal.legal_refs`),
  covering the core federal codes (CC/ZGB, CO/OR, CP/StGB, Cst/BV/Cost, CPC/ZPO,
  CPP/StPO, LTF/BGG) across all three languages, plus the common **Geneva
  cantonal** codes (Cst-GE, LPA, LOJ, LPAC/RPAC, LIPAD, LaLP …) linking to their
  rsGE act page on silgeneve.ch. Unmapped codes degrade to plain text.
- **Multi-source plumbing** — `selected_indices` is a list; the search page
  selects any number of sources; ingestion loops over them; the query builder
  and collectors are per-index.
- **entscheidsuche.ch importer** — `manage.py import_entscheidsuche` imports any
  registered court, federal or cantonal (§3).
- **Language-aware preprocessing** — DE/FR/IT are detected and preprocessed;
  non-supported languages are discarded, DE/IT are kept (§6).
- **Section-based RAG** — `literev.tasks` (`get_nl_rag_ans`,
  `task_rag_result_table`) dispatches via
  `_section_source_for(selected_indices)` to the section-based
  `CustomRagAnswersGenerator` for any source in `search.SECTION_SOURCES` (every
  registered source by default), but only when that source's section-embedded
  Chroma collection exists (`chroma_utils.has_section_collection`); otherwise it
  falls back to the generic `RagAnswersManager`, so every source always yields
  answers. A collection named after the source key is found directly; add a
  mapping in `chroma_utils.CHAMBER_COLLECTION_FALLBACKS` only for a legacy/alias
  name.

---

## 8. End-to-end checklist

1. Import the decisions — `makim federal.import --source bundesgericht` (or
   `--all`, `--canton …`, §3). The sources are already registered.
2. Install the optional DE/IT spaCy models (`de_core_news_sm`,
   `it_core_news_sm`) for best clustering quality on German/Italian (§6).
   Without them, ingestion still works (lemmatization is skipped).
3. Run RAG/embedding ingestion (`makim federal.embed --index <source>`) with
   `OPENAI_API_KEY` set, per source. Once a source's collection carries
   per-section (`Majeure` / `Mineure-Faits` / `Mineure-Subsommation` /
   `Conclusion`) chunks, it automatically uses the section-based RAG pipeline
   (§7); until then it uses the generic one.
4. Per-document RAG answers are already returned in the decision's language; the
   section-summary/boolean-query prompts remain an optional follow-up (§6).
