# Session handoff

This file lets a fresh Claude Code session (or any developer) pick up work on
LiteRev Legal without the earlier chat history. Read [AGENTS.md](AGENTS.md) for
conventions and the code map; this file covers **where the work stands** and
**what is open**.

Last updated: 2026-12-09, on branch `feat/geneva-current` (the Geneva chambers
kept current from entscheidsuche.ch, one decision per source: see
[below](#geneva-chambers-kept-current-one-decision-per-source)). The legal
research assistant came with branch `claude/dazzling-fermi-uufc5a`; before it,
the last code change on `main` was `f0136ca` (PR #79, 2026-09-02).

## What the product is now

A research tool for **Swiss law**:

- **Case law**: the three Geneva chambers plus every court published on
  entscheidsuche.ch — the federal courts (Bundesgericht, ATF incl. 1875–1953,
  administrative, criminal, patent, military cassation) and about 90 cantonal
  courts in 25 cantons (Obwalden publishes no decision texts) — and the European
  Court of Human Rights (HUDOC, French and English): every case against
  Switzerland, plus its leading case law against every State once
  `import_echr --scope leading` has run (deploy step 4). Beside them, as
  practice and never as case law: the Federal Council, the JAAC/VPB, the data
  protection commissioner, the competition commission, cantonal governments and
  departments (AG, AR, BE, LU, SG) and the Swiss sports tribunals (levels
  `administrative` and `arbitration`,
  [docs/federal-court-integration.md](docs/federal-court-integration.md)).
- **Statutes**: every federal act in force from Fedlex (the internal Classified
  Compilation: acts, ordinances, departmental ordinances; the 30 curated core
  acts CPP, CP, CC, CO, Cst., CPC, LP, LTF, … rank first) plus the ECHR and the
  UN Covenant II, one document per article and language (fr/de/it). The list of
  acts is built on the server by `manage.py build_fedlex_catalogue` into
  `FEDLEX_CATALOGUE_PATH` (the cache volume, not Git; see "Deploying this
  branch"); until it is built the catalogue is the 30 curated acts (the packaged
  placeholder).
- **Doctrine**: the article-by-article commentaries of Onlinekommentar.ch (CC BY
  4.0: 403 commentaries, mostly on the DSG, BPR, BV, GwG, OR and IRSG, each in
  its original and three machine translations, 15,027 margin paragraphs in the
  originals), one document per margin paragraph and language in
  `commentary_paragraphs` (`manage.py import_commentaries`, weekly). The statute
  article views list the commentaries on the article with their authors,
  suggested citation, link and licence; [docs/doctrine.md](docs/doctrine.md),
  ADR 0005. The research engine does not read them yet (open item 59).

Two ways to work, both listed as **dossiers** (`/dossiers/`, the landing page
for signed-in users; [ADR 0007](docs/adr/0007-dossier-single-object.md)):

1. **Research assistant** (« Nouveau dossier », `/dossiers/new/`): a question in
   plain language → a verified memo: page 1 (answer, scenarios, amount, what to
   do with its deadline, main risk, chances, what the checks found), the body
   (client questions, quantum, analysis by issue, risks, procedure, documents,
   limits, draft prayers for relief) and the appendix (case law with pinpoint
   quotes, statutes with their text, all amounts, method and verification). Word
   export in the same order and follow-up questions. Contract:
   [docs/legal-research.md](docs/legal-research.md).
2. **Projects** (a dossier's analysis, of the decisions found or a keyword
   query, ADR 0008/0009; older expert-search projects): boolean query →
   Elasticsearch BM25 → optional rerank → clustering → refinement →
   section-based RAG over a selected set. Listed among the dossiers as « Analyse
   de corpus »; they still open their project page.

## What the research-assistant branch delivers

Built by a team of agents, each piece challenged by an independent reviewer and
fixed before integration:

- `libs/lr-research`: the engine. Plans scenarios and issues, resolves statutes,
  searches every court level in fr/de/it (+ en for the ECtHR), reads decisions,
  follows the leading decisions they cite, writes the memo, then verifies it
  deterministically: invented citations, quotes, figures and deadlines without a
  statutory basis are removed or flagged.
- Django: `LegalResearch` model (migration 0028), Celery task
  `run_legal_research`, REST API (`/api/project/research/…`, decision viewer
  `/api/project/decisions/<source>/<record_key>/`, statutes
  `/api/project/statutes/<act>/<article>/`), Word memo export.
- `libs/lr-fedlex` + `import_fedlex` / `fedlex_status`: the statute index.
- `libs/lr-echr` + `import_echr`: the ECtHR source.
- entscheidsuche importer rewritten: every court, HTTPS + `search_after`, full
  texts of decisions truncated upstream, dates read from the decision, safe
  rebuilds through aliases, non-zero exit on failures.
- Frontend: research composer, progress, memo, decision viewer, grouped source
  picker (only deployed sources are offered; all of them when Elasticsearch
  cannot be reached).
- `scripts/eval_research.py` + `scripts/research_gold_set.json`: 8 practitioner
  questions (fr/de/it, 8 fields of law) with verified citations, to measure
  prompt and model changes where an LLM key exists.
- The memo while it runs and once done (migration 0031): the engine publishes
  checked partial results (`on_snapshot` → `LegalResearch.preview`, shown under
  the progress stepper with the elapsed time); each decision carries the
  reader's assessment (stance, leading case, former law, issues) as badges, an
  overview table and a line in the Word export; `[L#]`/`[S#]` markers preview
  their source on hover and keyboard focus; feedback (`ResearchFeedback`: useful
  / not useful, comment, "not relevant" per decision) with
  `manage.py export_research_feedback`; "Update" reruns a memo
  (`POST /research/<id>/rerun/`); the history is paginated and filtered on the
  server.
- `scripts/replay_retrieval.py`: replays the case-law stage alone (no LLM) from
  a stored research's plan or a hand-written one and scores the gold set's
  decisions (rank per court level, best rank in a single search, in the
  chooser's pool, read or not, cited by how many), to measure retrieval changes;
  `--rebuild` builds a stored research's searches anew.
- `scripts/diagnose_gold.py`: for each gold decision, whether it is indexed and
  why the searches miss it or rank it low (dropped by the budget, matched below
  the hits a search keeps, language filter, missing words), from the exact
  Elasticsearch sub-searches restricted to it (`libs/research/gold_probe.py`).
  Read-only, no LLM.

### Taken from the old app (December 2026 audit)

The earlier FastAPI version (`erol-orel/literev-legal`: Qwen3 embeddings, hybrid
BM25 + kNN, vLLM) and the sprint-1 rewrite (`erol-orel/LiteRev-Legal-Prod`) were
audited for answer quality. Ideas were ported, not code, each measured on the
local corpus and challenged by an independent reviewer:

- **Trilingual concept-group Boolean queries** (projects): AND between concepts,
  OR within each concept's fr/de/it terms for the languages of the selected
  sources (`lr_query.concepts`). On the test question: 544 → 1,024 decisions.
- **Elision analyzer** for the case-law indexes (no stemming; ADR 0002,
  `reindex_case_law`): `autorité AND expulsion` 95 → 347 decisions.
- **Structure-aware reading** (`lr_legal.split_decision`): facts, reasoning and
  operative part found; the operative part is read first. Indemnity lines of the
  operative part read: 58% → 96% (held-out 70% → 99%).
- **Research search**: keyword queries must match 75% of their terms, the forum
  canton's decisions are kept, an ATF is read with its docket judgment, and
  every search and dropped query is in the trace (`scripts/replay_retrieval.py`
  replays them).
- **Answer layout** of the old prompt (assessment per decision, overview table)
  and **live partial results**, checked by the verifier before they are shown.
- **Cluster labels** in the decisions' language; « Cité par », appeal outcome
  and clickable references in the decision viewer.
- **Confidentiality** (art. 321 CP): Sentry and logs without client text, a
  research access log, retention purge, optional two-factor sign-in.

Measured and **not** taken: HyDE (fewer relevant decisions on all four replayed
plans, +75% Elasticsearch time), phrase signals (worse on the replayed plans)
and the "followed" treatment label (wrong in every probed instance). Also left
out: stemming (ADR 0002) and the old client-side RRF fusion (its unused builder
was removed; the research dense leg added since, item 45, fuses by rank in the
engine's own merge). The original `thegraphnetwork-literev/literev-legal`
repository was audited separately (next section). Audit and review reports were
kept outside the repository.

### Taken from the original repository (December 2026, second audit)

`thegraphnetwork-literev/literev-legal` (the original production repository)
turned out to be the direct ancestor of this one: its `main` at the split (#523,
2026-05-17) is in this history, so only unmerged branches, PRs and issue
discussions were new. The organisation's other repositories (`es-journals`,
`literev-legal-deps`, `literev-k8s`, `reports`, `document-processor`) hold
nothing to port: none of them builds the Geneva corpus. Ported, with tests:

- **RAG run admission** (unmerged PR #525):
  `POST /api/project-rags-by-project/<id>/` accepted any document id, so a run
  could read another project's documents. Ids must now belong to the project
  (400), one run per project at a time (409 with `active_rag_id`, opened by the
  frontend), an identical completed run is reused (issue #341), and deleting a
  run revokes its Celery task and stops a running one at its next write, which
  no longer re-creates the deleted run (`literev/libs/rag_runs.py`). Checking
  this found a wider hole: `/api/project/project-rags/` and
  `/api/project/project-documents-rag/` let any signed-in user list, change or
  delete every user's runs and answers; they are now read-only and scoped to the
  user's own and shared projects.
- **Long provision lists** (issue #504): `Document.standards` is a text column
  (migration 0032); a Geneva `normes` list over 512 characters failed the
  project.
- **Bounded concurrency** (PR #525, issues #524 and #396): about 900 threads for
  about 130 queued RAG jobs, then an OpenMP fork crash. Prefetch 1, native
  thread caps in the worker, `RAG_MAX_WORKERS` (default 6, was a hard-coded 10)
  ([celery.md](docs/services/celery.md#bounding-concurrency)).
- **Geneva rebuild** (issue #408): `manage.py import_geneva_export` rebuilds the
  three chambers from the court's export, with the collection→chamber mapping
  and the previous export's counts as a baseline; the runbook for the Hetzner
  image of the previous Elasticsearch VM is
  [docs/geneva-corpus.md](docs/geneva-corpus.md). Writing the tests found a bug
  in `etl.DataTranslator`: a record with `datedecision` but no `dt_decision`
  lost its decision date.
- **Elasticsearch**: machine learning and transforms switched off (PR #486); the
  app uses neither, and the ML process took memory in each 2 GB node.
- **Sentence splitter**: `s.` (« art. 8 s. CC ») and `av.` no longer end a
  sentence.

Not taken: the closed-question answer prompt (PR #354; no measured gain, and the
research assistant supersedes the project RAG prompt), the BERT sentence
classifier of `document-processor` (trained on LLM paraphrases: 6% of its
labelled sentences appear verbatim in the decisions), the student benchmark
harnesses and the Kubernetes scaffold (never deployed; security off).

**For the owner:** an Elasticsearch password is in a public comment of issue
#408, and `literev-k8s` (now public) commits a Django secret key and Postgres
credentials. Rotate them where they are still used. A server image of the
previous Elasticsearch VM (66.78 GB) was taken on 2026-12-07; it holds the
chambers and old `.env` files.

**Not yet run against a real LLM** (no key in the build environment): every
LLM-facing piece is tested with fake ports and scripted replies, and the whole
stack (Django, Celery, Elasticsearch with real decisions and statutes, the built
SPA in Chromium) was run end to end with an OpenAI-compatible stand-in model. On
the benchmark question (« éventuelle indemnisation d'une prostituée qui a fait
4,5 mois de détention préventive ») over a local sample of ~2,600 decisions, the
memo cited ATF 149 IV 289, ATF 143 IV 339, BGE 146 IV 231, BGE 142 IV 237, BGE
146 IV 332, ATF 145 IV 94, ATF 142 IV 245, Danija c. Suisse and Porchet c.
Suisse; `eval_research.py` scored it 52/52 citations and 16/16 quotes verified,
7/9 key points. Recall of the gold set's statutes and decisions depends on the
planner, i.e. on the real model — measure it on the server (step 7 below).

The end-to-end run also found that **every React page was blank on `main`**
since the route code-splitting (#53): `generic.html` loaded the Vite entry as a
classic script. This branch loads it as a module; if production runs a `main`
build from after 2026-08-11, its React pages are likely blank today.

## Production

The app runs on a Hetzner VM at https://app.literev.com (see
[docs/infrastructure.md](docs/infrastructure.md)). On 2026-12-07 the VM runs the
branch `claude/old-app-ports`, which still has the open RAG viewsets: any
signed-in user can list, change or delete every user's RAG runs and answers.
Move the VM to `main` once erol-orel/literev-legal-modern#98 is merged, then
follow "Deploying this branch" below (migration 0032, image rebuild).

The VM's corpus holds the Geneva chambers and five federal courts: no Fedlex
statutes, no ECtHR, no cantonal courts, so research memos are incomplete. Next:
import the statutes (`makim django.import-fedlex`), the ECtHR
(`makim echr.import`) and the missing federal and cantonal courts
(`makim federal.import`), run `reindex_case_law`, then score the assistant with
the real model (`scripts/eval_research.py`).

Left to settle on the VM:

- The Django `Site` is still `example.com`, the name in password-reset e-mails:
  set its domain to `app.literev.com` in the admin (Sites).
- No e-mail address receives certificate notices: add Caddy's global `email`
  option to `~/deploy/Caddyfile`.
- HSTS is 60 seconds (`SECURE_HSTS_SECONDS` in `config/settings/prod.py`, with
  `includeSubDomains` and `preload` on): raise it only once every `literev.com`
  subdomain serves HTTPS.
- `~/deploy/` exists only on the VM: add it to the repository, without secrets,
  so the VM can be rebuilt.
- Each start took 20 to 60 seconds because the entrypoint re-downloaded the
  spaCy models; `scripts/install-prod.sh` now skips installed models, once the
  image is rebuilt.

## Deploying this branch

On the server, after the normal deploy:

1. `manage.py migrate` (adds `LegalResearch`, then its `preview` and
   `ResearchFeedback` in 0031; 0032 turns `Document.standards` into a text
   column). The Celery worker must be running: research jobs use the default
   queue. Recreate the worker so it picks up
   `CELERY_WORKER_PREFETCH_MULTIPLIER = 1`, and the `es-legal-*` nodes one at a
   time (wait for green between them) so machine learning is turned off.
2. Set `OPENAI_API_KEY` (or the Hactar settings) and review the `RESEARCH_*`
   settings (see AGENTS.md section 5). `LOGIN_REDIRECT_URL` and `/` now land
   signed-in users on `/research/`. The chat models changed: `CHAT_MODEL` now
   defaults to `gpt-6.1-terra` at `CHAT_REASONING_EFFORT=low` (it was
   `gpt-4.1-mini`) and `RESEARCH_LLM_MODEL` to `gpt-6.1-terra` (it followed
   `CHAT_MODEL`); `RESEARCH_LLM_NO_TEMPERATURE_PREFIXES` is gone, replaced by
   `OPENAI_TEMPERATURE_MODEL_PREFIXES`. Set `CHAT_MODEL=gpt-4.1-mini` to keep
   the old cost and latency of the project workflow.
3. Statutes, in the app container (where the web and Celery processes read
   `LITEREV_CACHE_DIR`; `makim` runs there when `.env` sets
   `USE_CONTAINER=true`, see
   [docs/statutes.md](docs/statutes.md#building-the-catalogue)):
   1. `manage.py build_fedlex_catalogue` (`makim django.build-fedlex-catalogue`;
      add `--fine` if Fedlex times out). It writes
      `$LITEREV_CACHE_DIR/fedlex/catalogue_acts.json` atomically and prints the
      acts per kind and the file's SHA-256. Nothing is written when a query
      fails, fewer than 1000 acts are listed, or the list looks partial (an SR
      prefix without rows, a curated act missing, 10% fewer acts than the file
      it replaces): it prints the problems; rerun with `--force`
      (`--force true`) only once they are checked. First check that the web and
      Celery services mount the same volume at `LITEREV_CACHE_DIR` (the
      repository's compose files do; check `~/deploy/compose.vm.yaml`).
   2. The web and Celery processes switch to the new file within 30 seconds
      (they compare its modification time); restarting them is not needed.
   3. `manage.py import_fedlex --recreate`
      (`makim django.import-fedlex --recreate true`; mapping version 3, and the
      first run turns a concrete `fedlex_articles` into an alias). It refuses to
      start without the catalogue file. With thousands of acts it takes hours:
      run it in `tmux`, and continue a run that stopped with
      `--recreate --resume` (a second rebuild is refused while one runs: a lock
      with a 15-minute heartbeat in the new index). The alias swaps when the
      failures stay within `--max-failures` (5%, no curated act), the mapping is
      current and the new index holds at least 90% of the served acts and
      articles (`--allow-shrink` once a drop is checked).
   4. `manage.py fedlex_status` (`makim django.fedlex-status`): its first line
      names the catalogue file, its act count, reference date and SHA-256.
   5. Cron: the daily `--stale true` import (it also imports the acts Fedlex has
      a newer version of, one query per SR digit), the weekly full run and the
      monthly catalogue rebuild
      ([docs/statutes.md](docs/statutes.md#keeping-the-index-current)). The
      import runs exit non-zero only beyond `--max-failures` or when a curated
      act fails, more than 25 acts would be pruned (`--max-pruned N` once
      checked) or a rebuild is refused; within the threshold they list the
      failures in `~/fedlex-import.log`. **9 acts get a new version on
      2027-01-01** (CC, CPP, PA, LEI, LAsi, LTAF, LAI, LAVS, LRCF) and the CO on
      2027-07-01.
4. ECtHR: `import_echr --scope leading --count-only` (check the counts, see
   [docs/echr-integration.md](docs/echr-integration.md#scope)), then
   `import_echr --scope leading --skip-existing` (Swiss cases plus the Court's
   leading case law against every State: an estimated 16,000 documents, five to
   seven hours; re-run the same command to resume), then a weekly
   `import_echr --scope leading --skip-existing` without `--since` (translations
   carry the judgment's date). The research search ranks Swiss, Grand Chamber
   and key cases first at the international level.
5. Courts: `import_entscheidsuche --all --recreate-index` (large: about 800,000
   decisions; needs disk for two copies of an index during each rebuild, and a
   polite crawl). At minimum rebuild Valais (`--canton VS --recreate-index`):
   earlier imports put Valais decisions in the wrong source. The first
   `--recreate-index` on a source still stored as a concrete index (every index
   imported before this branch) needs `--migrate-concrete-index`; without it the
   rebuild is refused before anything is fetched. Each `--recreate-index` also
   creates the new version with the case-law text analyzer (elision of French
   and Italian articles, so `autorité` finds « l'autorité »). The authorities'
   practice and the sports tribunals come with `--all`, or on their own with
   `import_entscheidsuche --level administrative` (about 8,500 records) and
   `--level arbitration` (118); `--canton CH`, `AG`, `AR`, `BE`, `LU` and `SG`
   now import that canton's authorities too. `AG_JL` (one entry) moved into
   `ag_og`, and Appenzell Ausserrhoden's government decisions (581) into
   `ar_vb`: re-import `--source ag_og` if that entry matters.
6. Case-law analyzer for the indexes step 5 does not rebuild, in a maintenance
   window (pause imports and the weekly `import_echr`): run
   `manage.py reindex_case_law --all --dry-run` (lists the plan and the sources
   that need `--migrate-concrete-index`), then
   `manage.py reindex_case_law --all --migrate-concrete-index` (or
   `makim django.reindex-case-law --all --migrate-concrete-index`). It copies
   each index inside Elasticsearch, so nothing is downloaded again;
   `--migrate-concrete-index` is needed for the Geneva chambers and `echr`,
   which are concrete indexes and become aliases over `<source>-<timestamp>`
   ([ADR 0002](docs/adr/0002-case-law-elision-analyzer-and-aliases.md)); sources
   already rebuilt are skipped. It needs disk for a second copy of the index
   being rebuilt. Writes into a source during its copy are not carried over, and
   a project scrolling a source at its swap fails. Afterwards rerun
   `es-legal-setup` (its write block on the Geneva chambers goes through the
   alias to the new version, which starts without it) and take a new snapshot:
   `containers/elasticsearch_restore/restore_if_missing.py` now restores an
   alias from its versions, but a snapshot taken before brings the old mapping
   back. French and Italian hit counts rise (e.g. `autorité AND expulsion` 95 →
   347; see
   [docs/services/elasticsearch.md](docs/services/elasticsearch.md#case-law-text-analyzer)).
7. Behind a reverse proxy, let encoded slashes (`%2F`) through to Django:
   decision links encode slashes in record keys (nginx `proxy_pass` without a
   URI does; Apache needs `AllowEncodedSlashes`).
8. Run `scripts/eval_research.py` on the gold set with the production model and
   keep the scores as the baseline.
9. Sign-up: set `SIGNUP_SECRET_CODE` in `.env` to a new code. It no longer has a
   default, and the old default was committed to the repository, so it must be
   treated as known; while the variable is unset, the sign-up page says sign-up
   is closed. The account pages are React pages now (ADR 0003): build the
   frontend and run `collectstatic` as usual (Bootstrap, Font Awesome and
   `static/css/main.css` are gone).
10. Account pages on allauth's headless API: no migration is needed
    (`allauth.headless` has no tables). The reverse proxy must pass `/_allauth/`
    to Django like `/api/` (the nginx config proxies every path but `/static/`,
    so nothing changes there). Sessions now end when the browser closes, so
    everyone signs in again after the deployment. Users whose e-mail address was
    never confirmed must confirm it (account page, « Send link again ») before
    they can set up two-factor authentication; users who already have it keep
    it. Users created with `createsuperuser` or the admin get their address
    recorded, unconfirmed, at their next sign-in.
11. Doctrine (Onlinekommentar.ch), after step 3 (the SR numbers come from the
    catalogue of acts in force):
    `makim django.import-commentaries --dry-run --limit 3`, then
    `makim django.import-commentaries` (about 1,650 requests, 45 minutes the
    first time). Read the unmapped acts its log lists, then add the two cron
    lines of [docs/doctrine.md](docs/doctrine.md#cadence) (weekly, and monthly
    without reuse).

## Confidentiality hardening

Client facts typed into the research assistant must not leak to third parties or
logs (art. 321 CP), and the firm must see who opened what. What is in place
([docs/legal-research.md](docs/legal-research.md#confidentiality) is the summary
for users):

- **Sentry** (`src/backend/config/sentry.py`): errors only, no request bodies,
  cookies, query strings, local variables, log arguments, pre-formatted
  (f-string) log messages or library exception messages; traces sampled at
  `SENTRY_TRACES_SAMPLE_RATE` (0.1), no profiling. Research/RAG log lines record
  ids, sizes, statuses and models only; local tracebacks still hold library
  error text.
- **Access log**: `ResearchAccessLog` (migration `0030`), written by
  `record_access()` from `api/research.py` (create, list, view, export) and the
  read-only `LegalResearch` admin (view), and by a `pre_delete` signal for every
  deletion (API, admin, account deletion, purge, shell), with the actor from
  `AccessLogActorMiddleware` or `deleting_as()` and the owner kept. Read-only in
  the Django admin.
- **Retention**: `RESEARCH_RETENTION_DAYS` (unset = forever) and
  `RESEARCH_ACCESS_LOG_RETENTION_DAYS` (730), applied by `purge_research`.
- **Sign-in**: sessions expire 8 hours after their last save
  (`SESSION_COOKIE_AGE`) and when the browser closes, optional TOTP 2FA with
  recovery codes on the React account page `/accounts/` (account menu), admin
  login through the same sign-in page (signed-in non-staff are sent to
  `/research/`), DRF session auth only.
- **Project access** (December 2026 audit): a project is shared with every user
  only when it is a corpus project, the `PROCESS_ALL_CORPUS_QUERY` query started
  by a staff member (`libs/utils.is_corpus_project`); the search API answers 400
  to that query from anyone else. Before, any user could type it and share a
  project (and its RAG questions) with everyone, and collect whole sources into
  Postgres. Table-selection requests only update iterations of the user's own
  refinement in the project; before, an `iteration_id` from another user's
  project overwrote that user's checked documents.

To deploy: install the new extra (`django-allauth[mfa]`, which pulls `qrcode`
and `fido2`), `migrate` (our `0029` to `0031` plus allauth's `mfa` tables), and
add a daily cron line running `manage.py purge_research` (or
`makim django.purge-research`) once the firm has chosen its retention periods.

## Decisions for the owner

1. **HUDOC licence.** Reproduction is free for private, information and
   education use with « © ECHR-CEDH » (shown in the app and the Word export);
   **commercial use needs the Court's written permission.** Decide before
   offering the ECtHR source commercially.
2. **Geneva Cour de justice.** Chambers 001–013 are the export's collections and
   stay out of the entscheidsuche import: `update_geneva_chambers` adds their
   new decisions to the `chambre_*` sources instead (section below). `ge_cj_014`
   (ATAS) and `ge_cj_015` (ACST) duplicate `chambre_administrative` until
   October 2025 and stay registered (they continue, and some ATAS exist only in
   the export); the copies are merged in research and projects, never deleted. A
   new Geneva export is loaded with `import_geneva_export`
   ([docs/geneva-corpus.md](docs/geneva-corpus.md)); who produces
   `decis_internet.json`, and how often, is not recorded.
3. **Date filter semantics** changed for project searches: a date-bounded search
   now also returns decisions without a known date (otherwise whole courts, e.g.
   Appenzell Ausserrhoden, were invisible).
4. **ECtHR translations.** German/Italian HUDOC translations and summaries
   (third-party, flagged `unofficial_translation`) can be imported with
   `--languages ger,ita`; they are not loaded by default because their
   publishers' terms are unknown.
5. **Look of the app.** The React shell no longer loads Bootstrap (it overrode
   Tailwind with `!important`); the gold brand now comes from the theme tokens.
   Pages are slightly more compact, gold replaces the leftover navy accents, and
   the sidebar accent stays blue (a one-token change if you want it gold). The
   account pages (sign-in, sign-up, password reset, two-factor) are React pages
   on django-allauth's headless API
   ([ADR 0003](docs/adr/0003-account-pages-in-react.md)), with the same look and
   light/dark setting; no page loads Bootstrap, Font Awesome or Google Fonts any
   more (Inter and Lora are self-hosted).

## Deployment state the repo cannot tell you

1. **Which sources have a section index?** Section RAG reads Elasticsearch
   `<source>_sections` only (ChromaDB was removed in December 2026, ADR 0001);
   `manage.py rag_section_status` lists each section source's index, its chunk
   count and the pipeline it gets. A source without one uses the generic
   pipeline. To resume a build, run
   `python manage.py embed_sections_to_es --skip-existing` directly
   (`makim django.embed-sections` does not pass that flag).
2. **The old Chroma store**: a duplicate of the Geneva section indexes, removed
   from the VM on 31 December 2026 (same counts, 1,200 passages compared). No
   Elasticsearch snapshot exists: the indexes can be rebuilt from the decisions
   (`embed_sections_to_es`), with another cutting and at the cost of the
   embeddings. `HYBRID_RETRIEVAL_ENABLED` and `FEDERAL_EMBED_ENGINE` are no
   longer read: remove them from `.env`.
3. **Is `RERANK_ENABLED` on, and with which provider?** The research assistant
   uses it too when enabled.
4. **Have the section indexes been compacted?** On 2026-12-08 the four
   production `<source>_sections` (202 GB of the 294 GB disk) still held their
   vectors in `_source`. `manage.py reindex_sections` brings them to about 74
   GB, smallest first, before `bundesgericht` is embedded; follow the runbook in
   `docs/hybrid-retrieval.md` (Compact section indexes). Merge every section
   index once its build is complete (`reindex_sections --source <source>`).

## Decision viewer, corpus freshness, importer cleanup

- **« Cited by »**: `GET /api/project/decisions/<source>/<record_key>/cited-by/`
  finds the decisions citing one by phrase search of its citation forms over
  every case-law index (one `msearch`; median 24 ms, p95 65 ms over all 3,831
  local decisions), with the citing passages, a treatment per citation
  (`lr_legal.classify_treatment`: overruled, criticized, distinguished, else
  cited) and the negative treatments of any page as signals. The viewer shows it
  as a « Cited by (N) » tab, fetched once the tab is open; inferred treatments
  are shown as things to check, with their explanation as visible text.
- **Treatment labels follow the 90% rule**: a label ships only while a probe of
  the corpus (at least 30 instances, or all of them, checked by eye) finds 90%
  of them right. December 2026, local index: overruled 14/14, criticized 12/12,
  distinguished 30/30; « followed » failed (none of 30 sampled was more than a
  stock-phrase mention) and was removed. The probe set was also the development
  set: re-probe after a large import
  ([adverse-authority.md](docs/adverse-authority.md)).
- **Subsequent history**: `GET …/history/` returns the later decisions ruling on
  an appeal against a decision (header names its case number **and** date;
  outcome read from the operative part) and the cited-by count. The viewer shows
  "Set aside on appeal" / "Partly set aside on appeal" / "Appeal dismissed" at
  the top, with the operative words. Probe: 21/21 pairs right; 30/30 per outcome
  on a sample of all 430 appeal headers.
- **Clickable references**: the decision object carries `links` (ATF and Federal
  Court dockets that resolve to an indexed decision, federal statute articles of
  the Fedlex catalogue); statute articles open in a popover. Cantonal case
  numbers are not resolved yet.
- **Sections**: the viewer renders « Faits / Considérants / Dispositif » jump
  links from an optional `sections` field of the decision object; detecting the
  sections is another piece of work (nothing shows until the API sends them).
- **"Research from this decision"** prefills the composer with the decision's
  reference and title.
- **Corpus freshness**: `GET /api/project/search/sources/` gives each source's
  decision count and latest decision date (cached an hour), shown in the source
  picker.
- **Importer**: the Zurich digest and the statute appendix of the Neuchâtel
  Tribunal cantonal (`ne_tc` only, never a tail with operative or appeal words)
  are cut, `standards` lists the federal articles the text cites, `scraped_at`
  keeps the scrape date. **These apply on (re-)import only**: re-import the
  cantonal courts of Zurich and Neuchâtel to clean their texts, and every
  entscheidsuche court to fill `standards` and `scraped_at`
  ([federal-court-integration.md](docs/federal-court-integration.md)).
- **`build_citation_graph`** reads `document_text` (the entscheidsuche indexes)
  or, in older indexes, `raw_document_text`; it used to read only the latter and
  found no decision in the entscheidsuche indexes.
- Open: a decision cited only under another form (a cantonal number written
  differently, a generic number such as `2020/12`) shows no citing decision.
- **Outcome badge** (from the old app): the decision object, « Cited by » and
  the decisions applying an article carry `outcome` (admitted, partly admitted,
  dismissed, inadmissible, moot), read at request time from the operative part
  (`lr_legal.decision_outcome`), else, only when the operative part has no
  ruling, from the Geneva chambers' own `result` label. It fails closed: `null`
  rather than a guess (published ATF extracts, first-instance judgments, ECtHR
  merits, appeals ruled differently, a clause naming the appeal the rules cannot
  read, « admis » beside « confirmé pour le surplus », an operative part cut
  before its closing), and the label never overrides rulings that disagree
  (ATA/337/2023). After the review of PR #121 (adversarial probes in
  `libs/lr-legal/tests/fixtures/outcome_formulas.json`): on the 188 labelled
  Geneva decisions of `json_sample_data_200.json` the reading agrees with the
  court's label 180 times, gives none 7 times and differs once (ATA/1133/2022,
  `REJETE`, whose operative part declares the appeal inadmissible); on 200
  random local decisions per source (16 sources, 3,046 decisions) it gives an
  outcome for 2,159, against 2,193 before the review (`vd_tc` 184 → 175,
  `ti_carp` 168 → 163, `ne_tc` 176 → 170, `fr_tc` 177 → 171, `zh_og` 61 → 57,
  `bundesgericht` 186 → 189, `ge_cj_014` 178 → 178). The second review added the
  Zurich « Beschluss » + « Urteil » (a second set of rulings after a decree
  formula, read like the first; a ruling after the closing without one, or a
  judgment announced and not read, gives none), the same-party check of the
  ordinary and subsidiary appeals, the causal « in quanto », the claim of an
  appeal or criminal judgment (not the outcome) and party-scoped moot appeals:
  107 more probes (258 in all), the 188 Geneva decisions unchanged, and on 200
  random local decisions of 35 sources (5,081 decisions) 3,187 → 3,188 outcomes
  without any changed to another (Zurich: `zh_og` 57 → 54 and `zh_hg` 30 → 28,
  each loss a « Mehrbetrag » residual, a claim in an appeal, a counterclaim, a
  request moot in part or a Beschluss whose Urteil is not read; `bl_kg` 101 →
  103, `sz_vg` 111 → 113). The viewer labels it in the decision's language; the
  badge takes the focus and is described by its operative words.
- **« Décisions qui appliquent cet article »** (from the old app):
  `GET /api/project/statutes/<act>/<article>/cited-by/` lists the decisions
  citing a federal article (one `intervals` query of the catalogue's citation
  forms, cantonal homonyms excluded, the ECtHR left out for Swiss acts,
  decisions before a renumbering left out, each passage confirmed by the
  citation parser; `total` an upper bound, `unconfirmed` the hits a page left
  out; counts cached ten minutes, a 10 s search without retries, a search cut
  short flagged `timed_out`, never cached and shown as « — »), shown in the
  statute popover of the viewer and under each article of the memo's appendix B
  (counted there once opened). Local ES (one node, ~55k decisions): art. 429
  CPP, 12,878 decisions, count 63–161 ms warm (about 1.1 s cold), page with
  outcomes 445–465 ms end to end warm (1.2 s cold); Cst. 29, 6,885 decisions,
  count ~30 ms, page ~350 ms.
- **Coverage page** `/coverage/`: each source's decisions and oldest and newest
  decision dates (`search/sources/` now gives the oldest too) and the statute
  index's acts, articles and build date (`statutes/coverage/`).

## Geneva chambers kept current, one decision per source

Branch `feat/geneva-current`. The export of the three Geneva chambers stops in
October 2025; entscheidsuche.ch publishes the same court chamber by chamber.

- **`manage.py update_geneva_chambers`** (`makim django.update-geneva`) adds the
  decisions the chambers do not hold yet: nine entscheidsuche chambers mapped to
  the export's collections (`libs/geneva_update.GENEVA_FEEDS`), a decision
  skipped when its chamber holds its decision number, else its case number on
  its date in the same court's series, in the export's document shape (decision
  number in `decision_type`, case number in `procedure_type`). Incremental by
  scrape date (default: the newest scrape date of the records it wrote, before
  the first run the newest decision, less 14 days), so undated and
  late-published decisions are read too; a record it wrote with a cut text or
  another decision number is written again. Resumable, safe weekly; it lifts the
  chambers' write block for the writing only
  ([docs/geneva-corpus.md](docs/geneva-corpus.md#keeping-the-chambers-current-from-entscheidsuchech)).
- **Section RAG on the added decisions**: they are not in the chambers'
  `<source>_sections`; a single-chamber project answers them from their own text
  cut into sections (`lr_legal.question_section_chunks`, in
  `rag_pdf.get_answer_document_worker`).
- **One decision per source**: research (`lr_research.duplicates`, one call in
  `merge_hits`) and project collections (`libs/project_documents.py`) merge the
  copies of one decision two sources hold, by `lr_legal.decision_identity`
  (decision number, else case number and date within one court's series, so the
  TAPI's judgment and the ATA in one case stay two), keeping the richer record
  (in research, the whole text before a cut one); nothing is deleted from an
  index
  ([federal-court-integration.md](docs/federal-court-integration.md#duplicates-across-sources)).
- **Geneva citations**: `ge_cj_014`, `ge_cj_015`, `ge_tapi` and `ge_capj` cite a
  decision by the number of its header (`citation_style="geneva"`:
  `ATAS/1030/2014`), on (re-)import only.

On the server, after the deploy (no migration), from `src/backend` in the app
container:

1. `python manage.py update_geneva_chambers --since 2025-01-01 --dry-run`: per
   entscheidsuche chamber, the decisions read, those present with the collection
   holding them, and those it would add. Check the mapping: the present
   decisions of `GE_CJ_001` should be in `acjc`, `002` in `sommaires`, `003` in
   `caph` (or `acjc` since 2025), `004` in `cabl`, `006` in `das`, `007` in
   `dcso`, `009` in `parp`, `011` in `pcpr`, `013` in `ata`. Many decisions
   "without decision number" in a chamber, or present decisions in an unexpected
   collection, mean stop and look. It refuses a chamber whose alias names
   several indexes or which maps `record_key` as a number. `--since` is a scrape
   date: the run reads every record scraped since, which can be most of a
   chamber (entscheidsuche re-scrapes old records), so it takes a while.
2. `python manage.py update_geneva_chambers --since 2025-01-01`: expect about
   2,800 decisions added to `chambre_civile`, 1,650 to `chambre_penale` and
   1,080 to `chambre_administrative` (entscheidsuche's counts since October
   2025, December 2026), fewer by those without text.
3. `python manage.py import_entscheidsuche --source ge_cj_014,ge_cj_015,ge_tapi,ge_capj`
   (about 31,000 records, hours at the default delay): re-imports them in place
   so their `citation` carries the decision number, which research and projects
   need to merge them with `chambre_administrative`.
4. Check each chamber, then the source list:

   ```text
   GET chambre_civile/_search
   {"size": 0, "track_total_hits": true,
    "aggs": {"newest": {"max": {"field": "decision_date", "format": "yyyy-MM-dd"}},
             "added": {"filter": {"exists": {"field": "canton"}},
                       "aggs": {"collections": {"terms": {"field": "collector_name.keyword"}}}}}}
   ```

   (the same for `chambre_penale` and `chambre_administrative`;
   `hits.total.value` is the count, `newest` the newest decision, which should
   now be in November or December 2026, `added` the records from entscheidsuche,
   which alone carry `canton`). `GET /api/project/search/sources/` shows the new
   dates within an hour. `GET chambre_administrative/_count` with
   `{"query": {"prefix": {"decision_type.keyword": "JTAPI/"}}}` tells whether
   the export holds TAPI judgments (reported, not confirmed).

5. Take a new Elasticsearch snapshot of the chambers.
6. Add the weekly cron line of
   [docs/geneva-corpus.md](docs/geneva-corpus.md#keeping-the-chambers-current-from-entscheidsuchech)
   (`update_geneva_chambers`, Monday 03:37); the other Geneva sources are in the
   courts' weekly `update_entscheidsuche --all` line (item 57).
7. After any `import_geneva_export` rebuild (it drops what the updates wrote),
   run `update_geneva_chambers --since <a date before the new export's end>`
   once.

Open: a case number decided twice by one court on one day, where one record has
no decision number, is taken for one decision (rare; the dry run counts records
without a number). The chamber of `GE_CJ_005` (legal aid, DAAJ) is in no source.
Section indexes are not built for the added decisions (the section RAG cuts
their text at question time): `embed_sections_to_es --skip-existing` over a
chamber would cut the export's decisions again too, and add chunks beside those
migrated from ChromaDB wherever the two cuttings differ.

## Geneva statutes (silgeneve)

Branch `claude/geneva-law-17970834083749`. Geneva cantonal law, article by
article, beside the federal statutes
([docs/statutes.md](docs/statutes.md#geneva-statutes-silgeneve)):

- **Source**: silgeneve.ch publishes no structured format (no XML, API or
  export); each act is one Word-exported HTML page, parsed by
  `lr_fedlex.silgeneve`. The Geneva catalogue (`lr_fedlex.GENEVA_ACTS`) holds
  the 33 acts the decisions and memos cite most (Cst-GE, LPA, LOJ, LaCP, LaCC,
  LREC, LPAC, LCI, LIPP, the cost tariffs, …), about 3,000 articles.
- **Index**: `RSGE_INDEX` (alias, default `rsge_articles`), the mapping of
  `fedlex_articles` in an index of its own, filled by
  `manage.py import_silgeneve` (`makim django.import-silgeneve`); the statute
  API serves Geneva articles by rsGE number or `LPA/GE`, the coverage page
  counts them.
- **Citations**: an rsGE number or an abbreviation with the canton (`LPA/GE`,
  `Cst./GE`) is Geneva's anywhere; a bare abbreviation only in a Geneva text (a
  Geneva decision, the memo and the plan of a research with forum `GE`), never
  over a curated federal act. The research engine resolves and searches Geneva
  articles for a Geneva forum, the memo labels them `LPA/GE` and the checks keep
  Geneva and federal articles apart.

On the server, after the deploy: `makim django.import-silgeneve` (creates the
index; about two minutes), then the weekly cron line of
[docs/statutes.md](docs/statutes.md#geneva-statutes-silgeneve).

Open: the citation parser knows the 33 acts only (the 860 of silgeneve's table
of contents could be generated); no « Décisions qui appliquent cet article » for
Geneva articles; no Geneva procedural articles requested by `procedure.py`; no
other canton.

## Daily rates by legal basis (review of the G1 dossier, 12 December 2026)

A lawyer's review of the G1 dossier found AARP/167/2024 read at CHF 120 a day in
its table (the court awarded CHF 60), a Neuchâtel award of 2011 under the former
law shown beside the Geneva ones without a word, and excess-detention case law
setting the reduction of an unjustified detention. Since then
([docs/legal-research.md](docs/legal-research.md)):

- a daily rate the memo attributes to a decision that did not award it is a
  warning (`warn.rate_mismatch`), counted as to check; memos stored before get
  it when served and exported, without a new run;
- the comparables' court cell says « autre canton » and « ancien droit : … »,
  and the writing brief tells the model so;
- art. 431 al. 2 CPP is its own basis: its awards and reductions no longer set
  or bound an unjustified detention's line (art. 429 al. 1 let. c CPP), and a
  basis naming two provisions counts only where both do.

No paid run was needed; the effect on a new G1 run is not measured yet.

## Open items

1. **Concept search over statutes** is lexical: « droit d'être entendu » does
   not bring up Cst. 29, nor « responsabilité délictuelle » CO 41 (the engine
   looks up the bases it names directly, so memos are not affected). Needs a
   prior signal such as citation frequency from the citation graph.
2. **Statute versions**: only the version in force today is indexed; old-law
   citations (e.g. the LPD before 2023-09-01) are flagged, not resolved.
3. **English ECtHR documents in projects**: the project pipeline cannot process
   English, so such projects warn and cluster only the French documents.
4. **RRF is not usable on the current ES license.** The unused RRF builder
   (`build_hybrid_search_body`) was removed from `lr_search.hybrid`; hybrid
   candidate generation would need client-side fusion or a licence decision.
5. **The sentence-classification pipeline**: removed (item 105).
6. **Native cluster map**: done (item 68, the React theme map).
7. **`MIN_CONFIDENCE` has no effect** (`rag_pdf.py` reads `RAG_MIN_CONFIDENCE`,
   which is never defined). Decide which name wins; turning it on hides
   low-confidence answers users see today.
8. **Dependencies held back on purpose** (the December 2026 update took every
   other Dependabot bump, frontend toolchain included):
   - `langchain < 0.4`: ragas imports its 0.3 modules (our own code imports
     `langchain_core` and `langchain_text_splitters` only).
   - `postgres:14` (`containers/postgresql/`): a major version needs a dump and
     restore of the data directory; plan it with a maintenance window.
9. **Comments still describing RRF on Hactar embeddings** in `rag_pdf.py` and
   the `HYBRID_*` settings block (comment-only fix; `lr_search.hybrid` and
   `embed_sections_to_es.py` are done).
10. **Doc gaps**: done (#210: every `makim` task the docs name is checked
    against `.makim.yaml` by `scripts/check_docs_consistency.py`).
11. **Accessibility**: in dark mode the destructive text colour is about 3.5:1
    (below WCAG AA); fixing it needs a separate text token.
12. **37 scanned ECtHR/Commission decisions have no text layer** and need OCR;
    they are reported by `import_echr`, never indexed.
13. **Celery prefork + OpenMP**: in the build environment the clustering task
    killed a prefork worker ("fork() called from a process already using GNU
    OpenMP"); the thread pool worked. Check the production worker pool if
    clustering jobs die.
14. **Account pages are in English only**, like the rest of the interface;
    allauth's e-mails (password reset, e-mail confirmation) keep allauth's own
    text templates, in English too. A French or German interface would cover
    both.
15. **Section RAG for multi-source projects**: a project over several sources
    now uses the generic RAG pipeline for all its decisions (before, decisions
    from all but one source silently got answers without context). Running the
    section pipeline per source needs a `Document.source` field (migration and
    backfill: `chamber` holds the importer's collector name, e.g. `ata`, not the
    source key) and a merged answer/summary format in the RAG workspace.
16. **Research capacity defaults**: `RESEARCH_MAX_RUNNING_GLOBAL=6` of the
    worker's 8 slots (2 and 4 before 30 December 2026), so two stay free for
    project jobs, and `RESEARCH_MAX_RUNNING_PER_USER=3`. Beyond, route research
    to a dedicated queue (`docs/services/celery.md`).
17. **Cluster labels** (migration 0029, `Cluster.label`): new projects get a 3–6
    word label with each cluster summary, in the language of the cluster's
    decisions (see `docs/services/django.md`, "Project Clusters"). Clusters
    created before keep their keywords as title until someone generates a
    summary again, which the page only offers while the summary is empty; there
    is no backfill command (it would cost one LLM call per cluster). Existing
    cluster-map plots keep the keyword hover until they are redrawn. Each
    cluster still costs two sequential LLM calls plus embeddings of up to ten
    decisions inside the clustering task. On Hactar both calls now use
    `/ollama/api/chat` (options `temperature`/`num_predict`/`num_ctx`, and
    `format: "json"` for the description), like the research assistant; this
    route has not been tried from the clustering task against the live gateway.
18. **Section RAG answers in French for German/Italian decisions.** The section
    pipeline (single-source projects on a source with section embeddings,
    federal courts included) tells the model to answer in French:
    `section_rag.STRICT_GUARD` and the `PROMPTS` user template, and
    `CustomRagAnswersGenerator.get_prompt_summary` in `rag_pdf.py` (« Toutes les
    réponses doivent être rédigées en français »). The generic pipeline already
    answers in the decision's language. The JSON keys (« Examen des faits »…)
    must stay as they are: the parsers and the Word export read them. The answer
    date in both prompts is computed at import time and its month name depends
    on the server locale.
19. **Geneva-only project filters.** The Chamber filter is offered only when
    `selected_indices == ["civil_court"]` (`project_overview.py`), a legacy
    index name, so it never shows; a court filter for multi-source projects
    needs `Document.source` (item 15). The Result filter offers the Geneva
    feed's French outcomes (`RESULT_OPTIONS`), and other sources leave `result`
    empty.
20. **French chrome in project outputs**: the RAG Word export headings
    (`report_docx.py`) are French whatever the decisions' or the question's
    language, and RAG law-article links resolve Fedlex pages with `lang="fr"`
    (`rag_workspace._enrich_law_articles`). Settle with the UI language work.
21. **Wildcards match nothing in project searches**: `licenc*` or `arr?t` in a
    Boolean query becomes a `multi_match` on the literal text and returns no
    decision (`licenciement` alone: 29). The generated queries avoid them (the
    NL → Boolean prompt forbids them and `lr_query.concepts` drops a term with
    `*` or `?`), but users may still type them. Either support them in
    `lr_query.parsing` (a `query_string`/`wildcard` clause) or reject them in
    the search validation (`SearchRequestSerializer` in `api/search.py`, used by
    the preview and project creation).
22. **Retention and provider terms need the firm's decision**: how long to keep
    research (`RESEARCH_RETENTION_DAYS`, unset today) and access logs (two years
    by default; counsel should confirm against art. 4 para. 5 OPDo), and whether
    the OpenAI agreement (retention, zero data retention, region) allows client
    facts. Database backups keep purged research until they rotate out. Ask
    counsel too whether art. 4 para. 5 OPDo requires keeping the access log
    separately from the system that processes the data: today it sits in the
    same PostgreSQL database as the research.
23. **2FA is optional.** Forcing it needs a small middleware that sends
    signed-in users without an authenticator to the account page `/accounts/`
    (allauth has no setting for it), switched on by a new env flag such as
    `MFA_REQUIRED`.
24. **Resolved: the default cache is Redis**, shared by every gunicorn worker
    and the Celery workers (key prefix `literev-cache`, apart from Celery's keys
    in the same database), so allauth's login rate limits and its "TOTP code
    already used" marker hold globally. Tests keep a per-process `LocMemCache`.
    The coverage page's statute count is cached a day and counted again by
    `import_fedlex`; an article's citing decisions are cached an hour per page.
25. **Admin staff can read research questions.** The `LegalResearch` admin is
    read-only and logs each opening as a `view`, but staff still see the
    question and memo. Unregister it or restrict it to superusers if the firm
    wants questions visible to their author only. Reads through the database or
    a Django shell are not logged; deletions are, except in raw SQL.
26. **The project workflow has no access log or retention**: RAG questions on
    projects are typed by lawyers too, and `ProjectRAG` rows are kept forever.
27. **Adopt ruff `G004` (no f-strings in logging calls) repo-wide** in one
    mechanical commit once the parallel branches are merged (about 190 calls
    today), so that log messages are templates and their values stay in the
    arguments. Until then the Sentry hook replaces a message logged without
    arguments by `[Filtered log message]` and its code location, so those calls
    lose their text in Sentry; the local logs still get it in full.
28. **Research feedback into the gold set**: `export_research_feedback` writes
    the lawyers' ratings, comments and "not relevant" flags as JSON lines; they
    name no account but copy the question and the comment verbatim (client
    facts), so the export is confidential. Turning them into
    `scripts/research_gold_set.json` entries is a manual review step. The
    feedback panel says that comments are read by the LiteRev team to improve
    the assistant; decide whether the privacy notice should say so too. The
    decision `stance` shown on cards is the model's reading ("Appréciation de
    l'assistant"); check on real memos that lawyers read it as such.
29. **Research retrieval is measured on one gold case only.**
    `scripts/replay_retrieval.py` replays the case-law stage (the searches a
    research's `search_trace` records, or a plan in
    `scripts/retrieval_plans/*.json`) and scores the gold set. Locally only G1
    has gold decisions in the index (7 of 11; AARP/318/2021 is in
    `chambre_penale`, which the local sample lacks, so the forum reserve reading
    it is shown on a fake port); three more plans were scored on lexical silver
    sets (`docs/rag-evaluation.md`). Keyword `minimum_should_match` 75 % read
    more relevant decisions on all four (shipped); phrase signals did worse (not
    shipped) and HyDE read fewer on all four (removed). Re-measure on the server
    with plans the real planner writes for every gold case, and measure the
    reranker (`--rerank`) there.
30. **`dockets` of ATF documents** (the Federal Court decision an ATF was
    published from) is only filled by a re-import (`makim federal.import`);
    until then ATF/docket twins are still merged after reading, from the ATF
    header, but may both take a reading slot. « Cited by » reads the same header
    line (`lr_research.citations.published_from`) when the field is empty, so
    its exclusions and `published_as` already work.
31. **Hactar `mxbai-embed-large` is queried without its query prompt**
    ("Represent this sentence for searching relevant passages: "). Adding it
    needs query and document embedding told apart in `embeddings` /
    `es_section_retrieval`; not done since no deployed source uses Hactar
    embeddings (`HYBRID_EMBED_ENGINE` defaults to OpenAI).
32. **Project RAG still splits decisions the old way.**
    `lr_legal.split_decision` (used by the research reading stage and the
    decision API's `sections`) finds the reasoning of most federal, cantonal and
    ECtHR decisions in fr/de/it/en; project RAG still uses
    `lr_query.parsing.extract_after_endroit` (French « en droit » only) and the
    Geneva-only headings of `management/commands/utils/split_document.py`, which
    feed the stored section collections (`lr_rag` `prepare_chunks`, via
    `rag_pdf.py` and `nlp.py`). Switching means rebuilding those collections.
33. **`RESEARCH_LLM_MAX_CONTEXT` must match the model**: the 128,000 default was
    set for `gpt-4.1-mini`; a `RESEARCH_LLM_MODEL` with a smaller window needs a
    smaller value, or writing calls fail on context length. The new default,
    `gpt-6.2-astra`, reads 1,050,000 tokens (OpenAI model page, December 2026),
    and the benchmark in docs/legal-research.md ran it at 128,000 without a
    context error.
34. **What `split_decision` still gets wrong.** A cantonal judgment quoted in an
    ECtHR judgment's facts starts the reasoning at its own « En droit » or "The
    law" (Perinçek, 001-158216 and 001-158235). The appeal instructions and the
    defence counsel's fee table that follow the signature of Geneva police court
    judgments are not in the operative part, so their indemnity lines are not
    read (2 of the sample's 17). A cantonal text hard-wrapped at a fixed width
    can still look like an untitled table of contents; no such case changed a
    split in the 3,831 documents measured, but the rule (`_toc_spans`: 8
    entries, 80 % of the lines, later occurrences spread ten times wider) was
    tuned on those documents only.
35. **Hactar's prompt reading speed is unmeasured.** Each request's timeout
    gives the prompt 500 tokens a second (`SLOWEST_PROMPT_TOKENS_PER_S` in
    `research/llm.py`), about four minutes for a brief that fills
    `RESEARCH_HACTAR_MAX_CONTEXT` (131,072). Measure a full-context writing call
    on the gateway, its latency and the GPU memory Ollama reserves for
    `num_ctx`, then set the speed and the context from it.
36. **Re-probe the treatment labels and the subsequent history** after a large
    import, on a fresh sample (the December 2026 probe set was also the
    development set; [adverse-authority.md](docs/adverse-authority.md)). Drop a
    label that falls under 90%.
37. **Subsequent-history recall**: Bern and Zurich operative parts without « Es
    wird erkannt » / « Demnach erkennt » give no outcome (101 of 430 appeal
    headers), Vaud « CAPE » references are not matched by Federal Court headers,
    and a reasoned judgment dated after its operative ruling is missed. Each
    needs its own probe before it ships.
38. **A failed question stops the project**: done (#208). A failed question is
    marked failed and the project still gets its themes; « Relancer » rebuilds
    the project.
39. **Reasoning models: what is measured and what is not.** Every OpenAI chat
    call takes its model from the settings and sends what that model accepts
    (`libs/openai_chat.py`). Measured with a real key in December 2026: the
    research engine on gpt-4.1-mini, gpt-6-luna, gpt-6.1-terra, gpt-6.2-sol and
    gpt-6.2-astra over three gold cases (docs/legal-research.md, « Model »): no
    timeout and no reply cut at its cap with the default headroom; the project
    calls (structured RAG answers through `rag_classes.OpenAIChatGen`, cluster
    labels, NL→Boolean conversion) answered and parsed on terra, luna, sol and
    gpt-4.1-mini on a sample decision. Not measured: RAG quality with the new
    `CHAT_MODEL` (`scripts/eval_rag.py`) and the share of structured answers
    that fail to parse over a whole project; the `xhigh`/`max` efforts below
    gpt-6.2; the RAG answer cache is not keyed by model, so clear
    `LITEREV_CACHE_DIR` after changing `CHAT_MODEL`. `top_p` and the penalties
    are no longer sent on the OpenAI route (reasoning models reject them).
40. **`NUMBER_TRIALS` below `NUMBER_OPTUNA_JOBS`**: gone with Optuna (item 68).
41. **Small UI defects**: a few statute links point to articles that do not
    exist (« Art. 429 Abs. 1 StGB » in `SG_KG_001_AK-2012-372`, 404 in the
    console); a sentence whose citation the verifier removed can end in « …
    Voir. ».
42. **Remedies and their deadlines: the cap now keeps them; check on a run.** On
    the benchmark question the plan named 53 provisions for 28 places, and the
    remedies issue ranked art. 81, 83 and 84 CPP before art. 396 and 399 CPP and
    art. 100 LTF; in the G1 run of 9 December the procedure issue listed a dozen
    CPP articles before art. 100 LTF, which the cap cut, so the memo gave no
    Federal Court deadline. Each issue's acts now take turns under the cap
    (`statutes._act_turns`), so an issue's first LTF article comes before its
    tenth CPP one. Measured in research 33 (owner account, 9 December): the
    code's own remedy articles (396, 399 CPP), added after the procedure issue's
    dozen CPP articles, still lost every turn (« 28 plus pertinentes sur 39 »),
    and with no court-holiday article in the brief the memo said it could not
    tell whether court holidays apply. The articles `procedure.py` adds are now
    kept first under the cap, and the supplements add the court holidays (art.
    89 CPP and 46 LTF; art. 145 CPC and 46 LTF for employment). Measured on 9
    December (eval research 34, 40, 44; owner research 45): 22–23 statutes of 26
    against 18–19, but the writer still left art. 89 or 399 CPP uncited in some
    runs (so they were dropped) and research 34 and 45 wrote that the sources
    did not say whether court holidays apply. The engine's procedural articles
    now stay listed uncited, and each court-holidays article listed gets a
    procedure step quoting it, the « left open » sentences removed
    (`memo.state_court_holidays`). Research 45 also lost its whole amount: CHF
    200 per day cited to the wrong judgment and a CHF 150 lower rate worked out
    from another case; the rate is now cited to the calculation's source that
    writes it and an ungrounded lower rate is left out
    (`content_rules.check_component`). Measured on 10 December (eval research 46
    and 47): research 46 computed CHF 27'400 (137 × 200), research 47 again had
    no amount (a rate of CHF 233.33 no source writes, four « [montant à
    chiffrer] »), neither had a court-holidays step, and art. 89, 396 or 399 CPP
    was missing from one or the other: the planner had listed them itself, so
    they were not marked procedural and were dropped uncited. Now the planner's
    own procedural articles are marked too (`procedure.py`, but the rules of
    substance, art. 429-431 CPP); a daily rate no decision read gives is
    replaced by the rate most read decisions award on the component's basis
    (`content_rules.reference_rate`), and a cited decision's implied daily rate
    (a total over its days) counts as written; every article of
    `procedure.REQUIRED_STEPS` listed and uncited in the procedure (the claim,
    the objection, the appeal, the Federal Court, the court holidays) gets its
    paragraph quoted in the writer's step on it, or a step of its own
    (`memo.state_required_steps`). Measured on 10 December (eval research 48 and
    49, the first commit of #133): both computed the amount (137 × CHF 160 = CHF
    21'920 from 6B_111/2012; 137 × CHF 150 = CHF 20'550 from 6B_385/2017),
    listed art. 89, 396, 399 and 220 CPP and art. 46 and 100 LTF, and gave every
    procedure step its time limit; research 49 listed all 26 statutes. Research
    48 listed 14 sentences without a source, 13 of them advice (« Il faut… », «
    Relever immédiatement… »): the list now leaves out advice holding no figure,
    time limit, reference, court or authority, and the engine's own « Montant
    non déterminé » (docs/legal-research.md). A claim-level check of the
    remaining legal claims (the risks' « peut absorber toute la détention », «
    peut être refusée ») is still open. Owner research 53 (10 December, main
    00ea118): 23/26 statutes, 6/11 gold read, 9/10 key points, 150/150 citations
    and 16/16 quotes verified, 137 × CHF 200 = CHF 27'400, the six procedural
    articles, but a cantonal search lost 90 of 93 shards to
    `es_rejected_execution_exception` (a force merge and replays ran), the rate
    was the third single figure in three runs (160, 150, 200), and 8 of its 10
    unsupported sentences were advice or remarks on the sources. Now rejected
    shards and timeouts are retried (`case_law.MSEARCH_RETRIES` 3, 1–4 s), a
    daily rate becomes a range down to the lowest award for a comparable
    duration (`content_rules.comparable_low_rate`), and the advice rule covers «
    Établir… », « Les examiner… », durations without their number, remarks on
    the sources and on the decisions just cited.
43. **Premises the search cannot reach: one query without the article.** A
    client's activity whose legal status matters (prostitution and the lost
    earnings it yields) is decided in judgments that never cite the provision at
    issue: ATF 147 IV 73 consid. 7.2 (fraud, art. 146 CP: a sex worker's claim
    to her fee has economic value) is indexed but found by no query of the plan
    (« 429 CPP gain manqué prostitution revenu net »). The planner now writes,
    for such a side point, one query per language without the claim's article
    (prompt examples deliberately not from G1). Measured in research 33: the
    planner wrote such queries in three languages (« travail du sexe perte de
    gain preuve revenu non déclaré », « Sexarbeit Erwerbsausfall Beweis… »), and
    ATF 147 IV 73 was still not read: the judgment speaks of fraud and a fee's
    economic value, not of lost earnings.
44. **Run-to-run variance of the memo.** Two runs of the same question on the
    same corpus and model scored 8 and 6 of the 9 gold key points, each finding
    leading decisions the other missed (ATF 146 IV 332 and 142 IV 237 against
    ATF 143 IV 339 and 149 IV 289). Score models and prompt changes on several
    runs per case, not one, and consider keeping the decisions both of two query
    sets find.
45. **The research dense leg is built but off and not measured.**
    `RESEARCH_DENSE_ENABLED` adds one semantic (kNN) search per issue and one
    for the question over the selected sources' `<source>_sections` indexes,
    fused with the keyword searches by rank (`SIMILAR_WEIGHT` 1.0, not tuned;
    docs/legal-research.md, « Semantic searches (the dense leg) »). Only the
    sources with a section index take part: the Geneva chambers today,
    `bundesgericht` once its index is built. Before switching it on: check that
    the Geneva section chunks' `record_key`s match the case-law indexes' `_id`s
    (the chunks were migrated from ChromaDB; a decision missing there is left
    out and counted in the log), replay the gold plans and stored research with
    `--no-dense` and `--dense` on the server
    (`python scripts/replay_retrieval.py … --json`), tune `SIMILAR_WEIGHT` and
    `RESEARCH_DENSE_K` on the totals, and confirm the embedding provider is
    acceptable for client facts (it gets the issues, facts and question; with
    `USE_HACTAR_LLM` the leg stays off unless `HYBRID_EMBED_ENGINE` is
    `hactar`). Premises the keyword queries miss (item 43) are what it should
    catch. Measured on 26 December 2026 (12 stored plans replayed on the server,
    `--dense` against none): 11 gold decisions read of 41 against 10, pooled 28
    against 29 on the same plans, but each plan took 50 to 120 s of searching
    instead of 17 s and two plans had kNN searches time out on the production
    cluster (void). On the burn-out question (research 220) it found none of the
    recent Geneva decisions on comparable facts; a keyword query of the client's
    facts without the article found most of them (see the situation query,
    docs/legal-research.md). Kept off.
46. **Generated statute catalogue**: the server builds it
    (`manage.py build_fedlex_catalogue`, deploy step 3); the packaged
    `catalogue_acts.json` stays an empty placeholder for tests and development
    (the build was written and tested on hand-made SPARQL answers; Fedlex is
    unreachable from the build environment). Check on the first real build: the
    number of acts per kind, that no curated act is reported missing (it refuses
    the build), the abbreviations it reports as shared, and how long one SPARQL
    query per SR digit takes (`--fine` splits them further if Fedlex times out).
    An act leaves the list on its repeal date, not before (an act whose repeal
    is still ahead stays listed), like the import's own query and the `--stale`
    latest-versions query; these filters were only checked on hand-made answers,
    so check that a totally revised act (SR 235.1, the 2020 LPD) lists the act
    in force.
47. **Cantonal acts named like federal ones**: a generated abbreviation resolves
    when one federal act uses it. Cantonal collisions are withheld by name only
    where the corpus showed one (`LPA`, `StG`, `LT`, `PG`, and the Geneva `LCI`,
    `LIPP`, `LOJ`, `LIP`, `LPol`). Other cantons' acts cited without their
    canton (Vaud, Fribourg, Valais decisions) were not surveyed. In the text of
    a source that is not federal (cantonal courts and authorities, sports
    tribunals, the ECtHR) a generated abbreviation resolves only with its SR
    number or title in the same text (`art. 12 LPers` in a Vaud decision stays
    unresolved), and the research engine reads a decision it checks the same way
    (the reader's basis, a memo citation backed by the reader's decision).
    Federal decisions and the memo's own prose still read them as federal, and
    the planner is asked to write the canton after a cantonal act. After the
    first build, compare the abbreviations of the catalogue file with the
    unresolved acts of those decisions and extend
    `lr_fedlex.WITHHELD_ABBREVIATIONS` where federal texts cite cantonal acts
    without their canton.
48. **Memo v2 is tested on fake ports only; score it with the real model on the
    server.** The engine now writes `next_steps`, `assessment.confidence`, a
    checked `amounts.calculation` (one line per head of claim), `conclusions`
    instead of `draft`, deadlines with `trigger` and `authority`, and per
    decision `outcome`, `facts`, `former_law_note` and `cited_in_body`; it adds
    the forum's procedural articles to the plan (`procedure.py`, which also
    answers item 42 for compensation and employment claims), keeps unverified
    figures without inline labels and counts them in `verification.unverified` /
    `removed` (docs/legal-research.md, « Memo v2 fields »). Each line of the
    calculation is checked on its own; a figure is rewritten or blanked only
    where it is exactly the model's (a range as a whole), never when it is
    quoted, a sum the question states (in words too, « trente mille francs », «
    30 000.- », « 30k »), a past award whose subject is not the client (« la
    Chambre a alloué CHF 14'000 »), an amount a decision the sentence speaks of
    awarded or claimed (a sentence naming a decision, with or without its
    marker, or pointing at one, « cet arrêt »; a sum for another duration than
    the client's, « pour 70 jours »; a clause telling what a comparable held, «
    Comparable : », « a été jugée adéquate », « Zugesprochen wurden », the
    client not named), a sum of a statute the sentence cites, a figure cited
    only to decisions the calculation does not use (but not a range with one end
    the calculation gives: the client's estimate), a claim the sentence makes («
    X demande », « verlangt », « chiede »; not the noun « demande » nor «
    geltend zu machen »; a passive claim only when it names the client), or in
    another currency: such a figure stays and is counted in
    `verification.unverified` (`warn.calculation_figure_kept`); a wrong figure
    equal to a decision's award also gives `warn.calculation_figure_is_award`.
    The question's halves count (« 4,5 mois », « quatre mois et demi », « 4½
    Monate », « viereinhalb Monate », « quattro mesi e mezzo »: 4.5 months, read
    as 126 to 140 days at 28 to 31 days a month, so G1's 137 days hold). Only
    the question and the verified sources ground a figure: facts the writer adds
    do not, a range with equal ends is one quantity, a decision's duration is
    never an end of the client's range, a statute's maximum ends it only when
    the line says it is a ceiling, and a statute duration counts only when the
    provision sets one or the question's years of service pick its tier (art.
    335c OR, art. 336c OR). A range recomputed to one sum is rewritten to read
    as one (« se situe à », « liegt bei », « è di »). An undetermined total or
    line becomes « [montant à chiffrer] » wherever the memo states it (page 1,
    risks, conclusions, issues, arguments, court preparation, the draft's
    outline and `amounts`), a determined line keeps its figure, a wrong figure
    is rewritten with the recomputed one (in an undetermined calculation too),
    and a decision argued on both sides gives a warning (nothing is deleted). In
    an issue without decisions, a sentence stating what a statute provides or
    about the client's own case stays and does not lower its confidence, while a
    court's holding or practice (« Die Gerichte gewähren in der Regel … ») goes.
    Still to watch on real runs: how often a figure is kept and reported rather
    than rewritten (the warning count), and whether the model cites a statute
    for a duration it took from the client's facts. The web page and the Word
    memo must show these fields (« What the renderers must show »). What the
    code checks is tested; what depends on the model is not: whether the short
    answer states the computed figure and the decisive levers and agrees with
    the issues, whether the planner stops branching on facts the question gives,
    whether issues stay within 250 words, whether a statute that does not apply
    (art. 337d OR for a dismissed employee) still produces a deadline, and
    whether the reader fills `facts`, `outcome`, the amount kinds and
    `former_law` with the provision. Run on the server, with a ports factory
    that calls `django.setup()` and builds the Django adapters:
    `python scripts/eval_research.py --ports my_ports:build --memos memos/ --only G1-crim-detention-compensation --only G2-employment-summary-dismissal`,
    then the whole gold set
    (`python scripts/eval_research.py --ports my_ports:build --memos memos/`)
    and `python scripts/eval_research.py --memos memos/ --json scores.json`.
    Compare the « practice » shares and the key points with the stored G1 and G2
    memos (page 1 should give about 137 days × CHF 200 = CHF 27'400 with 5 %
    interest for G1, and March remainder + April + May wages with the indemnity
    as at most six months of salary, art. 337c al. 3 OR, for G2), on several
    runs per case (item 44). Not covered by this work: the retrieval misses of
    the lawyers' critique (4A_353/2024 on time recording, Geneva CPAR practice,
    ATF 140 I 125) and court labels from the importer metadata (AN240008-L shown
    as Obergericht, an Arbeitsgericht Zürich judgment).
49. **The memo layout needs a lawyer's read.** The page and the Word export
    render the v2 memo fields (calculation components, `next_steps` with
    `forfeiture`, `conclusions`, amount kinds, `facts` and `former_law_note` of
    a decision, `verification.removed`/`unverified`) and still render older
    memos; the order and labels are shared through
    `src/frontend/src/lib/memo-labels.json`. An older memo's comparables carry
    no `kind`, so they are shown only in the appendix, not as awarded amounts.
    On the two real eval memos (older engine) page 1 is still 937 and 1,275
    words in Word: their short answers run to 10–11 sentences and they have six
    scenarios, where the v2 engine asks for 3–6 sentences and at most three
    scenarios. Check page 1 on new memos.
50. **Acts Fedlex does not publish in Akoma Ntoso**: the first production
    `import_fedlex --recreate` (2,641 acts) indexed 2,136 acts and counted 1,515
    of 7,923 act/language pairs as failures ("no Akoma Ntoso version"), so it
    needed `--max-failures 20`, which also hides real failures. Such a pair is
    now "not published": confirmed by a second SPARQL query
    (`FedlexClient.published_formats`, every file format of the act in force per
    language) that must answer, list the act and no `xml` file in that language;
    a failed query, an act Fedlex no longer lists in force or two answers that
    disagree stay failures
    ([docs/statutes.md](docs/statutes.md#acts-not-published-in-akoma-ntoso)).
    Not published pairs count neither as failures nor in the total, are listed
    apart in the summary, recorded in the index's `_meta.lr_fedlex_unpublished`
    (shown as `not published` by `fedlex_status`) and skipped by `--stale` until
    Fedlex has a newer version of the act. The formats query was run on the
    server against the real endpoint (10 calls, 1.6 to 8.3 s, no error): the CC,
    CPP, LPD and CO list `xml` in fr, de and it; of six acts the rebuild logged
    without Akoma Ntoso, five have a version in force and no file in any format
    (`no file in fr`), one PDF only (`only pdf-a`). The tests use answers shaped
    like those (`sparql_formats_no_file.json`). On the next full run (the weekly
    cron run, or `manage.py import_fedlex` by hand) with the default
    `--max-failures 5`: check that about 1,500 pairs are reported
    `not published` and almost none fail; failures reading
    `checking what Fedlex publishes failed` are Fedlex outages and count as
    such. Then `fedlex_status` should show them as `not published` and no longer
    as `missing`, and drop `--max-failures 20` from any cron entry or script
    that carries it.
51. **Article cited-by on the production indexes**: measured on the local
    single-node index only (about 55k decisions, the 30 curated acts). On the
    server, time one count and one page of a busy article and check a generated
    act (only the curated acts are indexed locally):
    `manage.py shell -c "import time; from literev.libs.research.statute_cited_by import statute_cited_by as f; t=time.monotonic(); r=f('CPP','429'); print(r['total'], len(r['results']), time.monotonic()-t)"`,
    then `curl …/api/project/statutes/CPP/429/cited-by/?lang=fr&count=1` and the
    same for an act of the generated catalogue (e.g. `LPers` SR 172.220.1) in a
    federal and a cantonal decision. The first query of an article is slower
    (about 1 s locally) until Elasticsearch caches the `intervals` terms. Canton
    codes that are common words (`NE`, `SO`, `AI`, `LU`, `FR`, `BE`, `UR`) are
    left to the parser, which drops such a hit from the page (`unconfirmed`) but
    not from `total`, labelled an upper bound; if lawyers see totals well above
    the listed decisions, sample the `unconfirmed` ones. An article cited only
    in a list or a range (« art. 426 et 429 CPP ») is not found, and
    `RENUMBERED` holds the revisions of whole parts of the CP (1992, 1995,
    2007), CC (1988, 2000, 2013) and CO (2008, 2013, 2021) only: an article an
    amendment moved on its own is still counted before its revision. If
    `timed_out` answers show up in the logs of a busy article, raise
    `SEARCH_TIMEOUT_S` or cache the count longer. Like « Cited by », the list
    does not merge a decision two sources hold (`ge_cj_014` and `ge_cj_015`
    duplicate `chambre_administrative` until October 2025): it can show it
    twice, and `total` counts both; research and projects merge them, these
    lists do not.
52. **Outcome badge coverage**: the operative-part rules were tuned on Geneva,
    federal, Vaud and Ticino texts and fail closed; check a sample of other
    cantons (Zurich, Bern, Basel German operative parts) on the server and widen
    the rules only where a probe finds them right, adding the probe to
    `outcome_formulas.json`. Deliberate choices: the ordinary and the subsidiary
    constitutional appeal of the same party, one inadmissible, take the other's
    outcome; « Le recours est admis. Le jugement est confirmé pour le surplus »
    gives none; a Zurich « Beschluss » whose « Urteil » is not read gives none,
    and so does a partial award « im Mehrbetrag » (the claim's other part is
    admitted). ECtHR judgments (violation / no violation) have no outcome by
    design.
53. **Coverage page on production**: the oldest dates come from the same
    `msearch` as the source picker's (cached an hour); a source with misdated
    decisions before 1848 or in the future no longer sets them. Check
    `curl …/api/project/search/sources/` and `…/api/project/statutes/coverage/`
    once deployed (`built_on` is the creation date of the index the
    `FEDLEX_INDEX` alias points to; `manage.py fedlex_status` lists the
    versions).
54. **Compact the large section indexes into 10 segments, merge into one
    later.** On the 15 GB VM the merge of `chambre_penale_sections` (542,594
    chunks) into one segment ran for over 7 hours, reading the disk and writing
    nothing; Elasticsearch cannot cancel a force merge (only a restart of the
    node stops it). `reindex_sections` now takes `--max-segments N` (default 1)
    and `--no-merge`. For indexes above about 500,000 chunks on a 15 GB host
    (`chambre_civile`, `chambre_administrative`, and `chambre_penale` once its
    merge ends or a restart stops it) run it with `--max-segments 10`: the
    copy's own merges drop most of the recovery source, and a merge into 10
    rewrites the recent, smallest segments that hold most of the rest. The
    segments it leaves keep theirs: the command prints what a merge into one
    segment would leave. That merge, which also speeds up kNN, can run later,
    off-hours, one source at a time:
    `python manage.py reindex_sections --source <source>` (`--dry-run` first
    shows what it rewrites). Measured only on a scaled local model: right after
    a 6-minute copy, recovery source still took a fifth of the old index's size,
    and an eighth after a merge into 10. How much a production copy keeps, and
    the kNN latency with 10 segments, are to be read on the VM. See
    `docs/hybrid-retrieval.md` (Choosing the merge).
55. **Interface languages: the backend still speaks English (or French).** The
    React interface is in French by default, German, Italian or English
    ([ADR 0004](docs/adr/0004-interface-languages.md)), but the strings the
    backend writes are shown as sent: API `detail` and error messages ("The
    case-law search service is unavailable.", the table-selection toasts such as
    "Iteration loaded."), project `step_label`, `progress.message` and
    `status_display`, iteration names, the refinement filter types and
    placeholders (`project_overview.py`: "Keyword Search", "Decision Year",
    "Chamber" …), the selection page's sort options and criteria labels, a
    research's `error` and `message`, allauth's form errors and e-mails, and
    Django `messages` toasts. Translating them needs the backend to know the
    language: send it as `Accept-Language` from the API client and enable
    `LocaleMiddleware` with Django translation catalogs, or store the choice on
    the user (a profile field, so e-mails follow it too). The choice is per
    browser until then. Item 20 (French RAG Word export headings and Fedlex
    links) belongs with that work. The German and Italian wording of the
    catalogs needs a native reader's pass.
56. **Recall levers: what the model's choice reads is not measured.** Replayed
    on the server (9 plans, 41 gold decisions, the quota selection: the replay
    runs no model), main read 8 gold decisions (MRR 0.11) and this branch at
    4d2c1c9 16 (MRR 0.25): co-citation authority, the search budget by language,
    two forum searches per issue, `SEARCH_SIZE` 40, fusion on a quarter of the
    best contribution (`BEST_SHARE`), the quotas' floors without the co-citation
    bonus, and the chooser shown each decision's best rank in a search, the
    forum and the issues; without co-citation it read 7. After two reviews: the
    seats of the 3 most cited decisions are gone (under a tight budget they took
    the places of the forum's and of recent leading decisions), an authority
    added by a lookup takes only the issues its citers rank high for, the
    co-citation bonus takes the language, practice and former-law factors,
    lookups of an ATF or a federal docket search the federal courts only and are
    never reranked, practice sub-searches ask for the quarter kept, every
    sub-search of a query has a stable `preference` (repeated replays now give
    the same decisions), and a long query (`LONG_QUERY_TERMS` 5) matches 75 % of
    its words, or 60 % with its article and act, the two scores summed. The
    third round (`docs/rag-evaluation.md`) showed that `MAX_SEARCHES` 60 dropped
    430 searches and read 11: at 96 the branch finds 35 gold decisions, pools 23
    (MRR 0.24) and reads 12, for about a minute of searches per question against
    35 s; the long-query match pays only with 96 and stays on. To do: what the
    model's choice reads from the pool (`scripts/eval_research.py` on the gold
    set), and the 6 gold decisions no search finds (the diagnosis lists them as
    `depth` and `terms`). An ATF and its docket are still counted as two
    citations when neither is found and the ATF's index entry has no `aliases`.

57. **Scheduled updates of the courts and the ECtHR: installed on the server on
    9 December** (baseline run done for the 116 sources; Wednesday 05:13, Friday
    05:31 and the 2nd of the month 06:19). The steps, for a new server:
    `update_entscheidsuche` (`makim federal.update`) keeps every imported
    entscheidsuche source current by scrape date, from a high-water mark kept in
    each index (`scraped_through` in the mapping's `_meta`: seeded once from the
    newest real `scraped_at`, then moved only by runs from the default start,
    never by a later `--since`, `--limit` or an import) less 14 days, plus the
    records decided since the newest decision held (placeholder scrape dates). A
    listing, or a read by id, that ends before entscheidsuche's count leaves the
    mark and fails the source (no failed run is counted against the records of a
    short read). Records it could not write (rejected, or listed but not
    returned, which count toward `--max-failures`) are kept by id with their
    scrape date and read again by id by the next three runs, then given up
    (named with the `--since` that lists them again, kept in `_meta`, no longer
    counted nor read unless scraped again since or indexed whole meanwhile;
    `--forget-retries` clears them); more than 100 in one run fail it, and the
    others hold the listing back by date (a floor in `_meta`, lifted once a run
    from it reads them all). `reindex_case_law` and
    `import_entscheidsuche --recreate-index` carry the state into the new index,
    and an import keeps the documents it had rejected there. Every run that
    writes takes an exclusive, non-blocking `flock` on
    `$LITEREV_CACHE_DIR/locks/update_entscheidsuche.lock`: a second run (a
    manual one beside the cron) exits non-zero at once, naming the lock file and
    the holder's pid; a dry run reads without it. Each save also re-reads
    `_meta` and keeps what the run did not touch, for runs from a host that does
    not share the cache volume. A text still cut is downloaded again at most
    every 28 days, three times in all, and never written over a full one;
    documents go through the alias with `require_alias`. It lists ids first and
    downloads only what an index lacks or holds truncated, at one request per
    0.5 s, and never creates an index
    ([docs/federal-court-integration.md](docs/federal-court-integration.md#keeping-the-sources-current-managepy-update_entscheidsuche)).
    `import_echr --since-days 45 --skip-existing true` reads the recent Swiss
    cases weekly, `--scope leading --skip-existing true` the translations and
    leading cases monthly
    ([docs/echr-integration.md](docs/echr-integration.md#keeping-the-index-current)).
    Tested on fakes and a disposable Elasticsearch only; on the server:

    1. Remove the former Monday `federal.import --canton GE --from-date …` line
       if the crontab still has it (docs/geneva-corpus.md, « Migration »), so no
       import moves the scrape dates the update starts from.
    2. The baseline run, once:
       `dc.sh exec -T literev python manage.py update_entscheidsuche --all --dry-run --since 2023-01-01`
       shows what each source would read (sources listed as « skipped, no index
       » are not imported), then the same without `--dry-run`: about 900 listing
       requests plus one more try of the originals the imports left cut (about
       10,000 downloads) and the records the indexes lack, so about 1.5 hours at
       0.5 s, longer if many records are missing; run it in `tmux` or with
       `nohup`. It lists every record and records a sound mark for every source;
       without it, a source an import touched recently starts from that import's
       scrape date and misses what was published late before it. Each source
       records `baseline_completed` in its `_meta` only when its own run
       finished: after an interruption the summary ends with « N source(s)
       without a completed baseline run … » naming them, and the same command
       resumes (what was written is skipped). Check the summary (requests, new,
       failed, not returned), that no source is named as without a baseline, and
       that it exits 0.
    3. Add the Wednesday 05:13 line of docs/federal-court-integration.md.
    4. Add the two ECtHR lines (Friday 05:31, the 2nd of the month 06:19). A
       `/home/deploy/logs/` directory must exist; the locks are in `/tmp`. Not
       refreshed by any of them: section embeddings (`<source>_sections`, for
       the dense leg, `RESEARCH_DENSE_ENABLED`, off, and the project section
       RAG); new decisions are cut at question time. Building their sections
       means `embed_sections_to_es --source <key> --skip-existing` per source,
       paid embedding calls: decide per source before scheduling it. A decision
       published late whose record also carries the placeholder scrape date
       `2023-01-01` and an old decision date is outside both windows; the
       baseline run, repeated now and then, catches it.

    The Geneva chambers' `update_geneva_chambers` still starts from their newest
    `scraped_at` (no `_meta` mark): a run with a later `--since` there can move
    its start past decisions not yet read. Use `--since` on the chambers only
    with a date before their newest scrape date. Nor do the chambers keep
    records to read again: a record rejected or not returned there is read again
    only while it is in the scrape window, and a record held cut is tried again
    each time it is listed (never written over a whole text).

58. **The note, the full dossier and the PDF export: check on the server before
    merging #138.** The memo exports as a note (default, at most 10 pages,
    item 61) or as the full dossier (at most 30), in Word or PDF
    (`report.docx/?mode=`, `report.pdf/?mode=`;
    [docs/legal-research.md](docs/legal-research.md#the-note-and-the-full-dossier)).
    The PDF is the Word file converted by LibreOffice Writer
    (`libs/research/report_pdf.py`), which the Dockerfile now installs
    (`libreoffice-writer-nogui` and the Carlito, Caladea and DejaVu fonts) on
    the `condaforge/mambaforge` base: build the image once on the server to
    confirm the packages exist there and to see what they add to its size. A
    conversion takes a few seconds and gunicorn runs one sync worker (120 s
    timeout): a PDF export blocks other requests meanwhile; raise the workers if
    lawyers export often. One conversion runs at a time per container
    (`report_pdf.MAX_CONVERSIONS`), a second answers 503 with `Retry-After` at
    once, so with two workers or more a double click no longer holds them all.
    The engine's part (`to_complete`, `deadline_short`) changes the writing
    prompt, so it is measured like any engine change: 3 G1 runs against
    production, every quality measure at least equal, before it is deployed.
59. **Doctrine in the research memo: designed, not built.** The commentaries are
    imported and shown with the statute articles, but the engine does not read
    them. The design is in
    [docs/legal-research.md](docs/legal-research.md#doctrine-d): a
    `DoctrinePort` (already in `lr_contracts`, implemented by
    `lr_commentary.ElasticsearchCommentaryStore`) gives the margin paragraphs on
    the articles the statutes stage kept (BM25, no LLM call), the writing brief
    carries them as `[D#]`, the verifier checks quotes and N. numbers against
    the indexed text, and the memo, the Word/PDF exports and the React memo list
    them with the suggested citation and the licence (labels in
    `memo-labels.json`). What remains: the marker in `lr_research` (markers,
    prompts, verifying, report) and in the frontend (`research-memo.ts`,
    `markdown.ts`), the brief, the renderers and the labels, then 3 G1 runs
    against production like any engine change. Also: the acts the import log
    lists as unmapped (treaties such as the Lugano and Cybercrime conventions
    are not in the statute index), and a margin paragraph's link lands on the
    commentary page, not on the paragraph, where the platform's paragraph has no
    id.

60. **The search after reading is on (4 reads) and not measured.** After the
    reading, each issue no decision read is a source for (none read `high` or
    `medium` lists it) gets one more search round: one model call writes new
    queries from what the reads taught, at most 12 searches run (kind
    `after_reading` in `search_trace.queries`) and up to
    `RESEARCH_AFTER_READING_READS` (4) unread decisions are read, each issue's
    best first and two per issue in all
    ([docs/legal-research.md](docs/legal-research.md#searching-again-after-reading)).
    `search_trace.after_reading` records whether it ran (`ran`, `not_needed`,
    `off`, `time`, `no_queries`, `failed:…`) and how many it read. Deployed on
    12 December without a measure; to do: 3 G1 runs with the default against 3
    with `RESEARCH_AFTER_READING_READS=0`, comparing the gold decisions read,
    the key points, the issues the memo leaves without a source, the time and
    the cost (`llm_calls.after_reading`); keep it on only if no quality measure
    drops. G1's issues may all have a source already (`not_needed`): then the
    stored research whose memos list an issue without a decision show the case
    better. Also check that 22 decisions still keep the writing brief at detail
    level 0 on the OpenAI route.

61. **Shorter exports: check them on real memos.** A lawyer found the exports
    far too long (G1 on main: a 21-page note, a 99-page full dossier). On a
    fictitious memo of G1's size
    (`src/backend/literev/tests/data/research/g1-reference-memo.json`) the note
    now takes 9 pages, its answer on page 1, and the full dossier 17
    (LibreOffice; 18 and 99 before), checked by `TestLength` in
    `test_research_report.py`
    ([docs/legal-research.md](docs/legal-research.md#length-of-the-exports)).
    Neither export has the method appendix or the verifier's remarks; appendix A
    lists the cited decisions in three groups with « Apport pour le client » and
    « Limites de transposition », derived from the reading's fields without a
    model call; B the cited articles, the cited paragraph only; C the comparable
    amounts only. « Projet d'acte » reserves the calculated figure and gives the
    interest per head. Open: the writing prompt now asks for one conclusion per
    head with its interest and start date and the figure reserved, an engine
    change deployed on 12 December without a measure (3 G1 runs still to do);
    memos written before it get the interest under the calculation's single line
    only. Check the page counts on real memos, whose texts run longer than the
    fixture's. On production (research 154): a 10-page note (19 before) and a
    21-page full dossier (82 before).
62. **The low end of a daily-rate range: the forum's base rate.** G1 runs 76 and
    77 (production, December 2026) gave CHF 27'400 alone where earlier runs gave
    CHF 13'700 – 27'400. The low end comes from a decision read that awards a
    base rate for a comparable duration, and the Geneva chambers' decisions that
    do (AARP/605/2013, ACPR/434/2014: CHF 100 a day for several months) were
    found but not read, or read with their CHF 35 / 30 awards (claimants abroad)
    below the floor and the chamber's CHF 100 read as a sum of kind `other`.
    Four changes ([docs/legal-research.md](docs/legal-research.md)): such a
    decision now counts for the base rate it states
    (`content_rules._stated_base`, `is_base_rate`); when no forum decision read
    gives the reduced rate, `lr_research.forum_rates` runs one forum search and
    reads up to two forum decisions; the reader is told that an upheld award is
    `awarded` and the chamber's base rate `other` with its basis;
    `search_trace.candidates` places the first 60 decisions found and the
    forum's first 20, and `search_trace.forum_rates` records the new round.
    Measure on G1 (low end, gold decisions read) before relying on it; the forum
    queries for German and Italian are untested.

63. **The lawyer's review of the G1 dossier of 12 December 2026.** Four
    corrections, each now in the engine or the renderers
    ([docs/legal-research.md](docs/legal-research.md)): an amount's `basis` is
    one provision (a decision's CHF 60 a day for excessive detention showed art.
    429 and 431 al. 2 CPP); a conclusion with a main and a subsidiary prayer on
    two figures of one line keeps each its own figure, and the same range
    written again becomes « [chiffrage réservé] » (`report.reserve_figures`); a
    step that can forfeit a right reads « droit pouvant être perdu si le délai
    est manqué », its conditions in `action`; page 1 opens the calculation with
    « Hypothèse conditionnelle, non un montant prévisible » and leaves the
    interest's sources (art. 73 CO) on the interest line instead of after the
    calculation's last sentence. Measure on G1 that the comparables' bases are
    single provisions. Merged with the daily rates by legal basis (#163): a sum
    the reading finds for an excess detention on art. 429 CPP alone becomes art.
    431 al. 2 CPP when the decision cites it (`reading.excess_detention_basis`),
    the forum's daily rate leaves art. 431 al. 2 out of the line
    (`forum_rates._family`), and a rate written for a decision may be the base
    rate it states it starts from (`verifying.rate_mismatches`).
64. **Dossier, steps 1 to 3 done.** One object for research and corpus analysis
    (ADR 0007): navigation Dossiers / Nouveau dossier / Couverture, the merged
    list `/dossiers/`, the dossier `/dossiers/<id>/` with the tabs « Réponse »,
    « Sources », « Jurisprudence » (every decision found, `search_trace.found`,
    and the cluster map) and « Analyse » (a question to each selected decision).
    Step 2 ([ADR 0008](docs/adr/0008-corpus-analysis-of-a-research.md),
    migration 0035): a research's corpus analysis is a project linked to it
    (`Project.research`, `seed_decisions`), started by the lawyer
    (`POST /api/project/research/<id>/analysis/`); a keyword-search project is a
    corpus dossier `/dossiers/corpus/<id>/` (`/project/<id>/` redirects). Not
    yet measured on the server: an analysis over a G1 run (about 300 decisions,
    several sources) end to end, and the cluster quality on a set the research
    ranked rather than a Boolean query. Step 3
    ([ADR 0009](docs/adr/0009-keyword-search-inside-the-dossier.md)): no expert
    page; « Jurisprudence » analyses the decisions found or a keyword query
    (`keywords`, `replace` on the analysis endpoint), `/search/` redirects to
    `/dossiers/new/` and `POST /api/project/search/projects/` is gone. The «
    Tout supprimer » of the finished projects is gone with the projects page;
    its endpoint (`/api/project/historical/delete-all/`) stays for the older
    projects.

65. **G1 levers: comparable awards, chaining by part, grounding pass.** Three
    engine changes measured on G1 only
    ([docs/legal-research.md](docs/legal-research.md)): the forum round of item
    62 also runs when the base rate is read, with a second query per language,
    and reads the first four forum decisions that award a daily rate for a
    detention of half to twice the question's duration
    (`forum_rates.comparable_award`, full texts fetched); citation chaining
    follows first the ATF of the part of the collection the reads belong to,
    then the most cited, then the most recent (`chaining.read_part`); after the
    verification one model call cites (existing ids only), drops or keeps the
    sentences left without a source, and the memo is verified again
    (`lr_research.grounding`, `search_trace.grounding`). Measured on three G1
    runs (evalb reps listed in the PR) against production reps 93 to 95. Not
    measured on G2 to G8: the forum round there needs a daily rate on art. 429
    CPP and does not run; the chaining order and the grounding pass run on every
    question (watch the cases whose reads mix parts of the collection, and the
    sentences the pass drops). The German and Italian second queries are
    untested. Up to four more reads per detention question: watch the writing
    brief's detail level (item 60).

66. **Corpus map by theme, not by language; one more leading-decision rule.** A
    corpus analysis whose documents mix languages (each of two languages at
    least a tenth of them) builds its map from language-centred embeddings
    (`libs/document_vectors.py`: `HYBRID_EMBED_ENGINE`, each language's mean
    vector subtracted) instead of TF-IDF, which split project 6 (287 decisions,
    fr/de/it) into one cluster per language; with the embeddings, seven clusters
    mixing the three languages. TF-IDF still gives the cluster keywords; an
    embedding failure falls back to TF-IDF. The research reads up to two more
    ATF a single search ranked first (`FIRST_LEADING_READS`,
    [docs/legal-research.md](docs/legal-research.md)): simulated gain on G1
    only, 2 reads more on every question; watch the reading time and the writing
    brief (item 60).

67. **A lawyer's review of G1 research 192 (16 December 2026).** Fixed by rules,
    not by text for G1: a range whose low end is a base rate the decisions state
    (they awarded less) says so, with what they awarded (`low_rate.awarded`,
    [docs/legal-research.md](docs/legal-research.md)); the writing prompt asks a
    time limit to name the decision it runs against and a forfeiture to name the
    omission and the decision triggering it; the reading prompt keeps a
    consideration out of a holding that states more than that consideration
    (6B_319/2025: « Au considérant 6.4.2 » before the lawfulness of the income,
    from consid. 4.2). Not reproduced on 192: the review's AARP/167/2024 under
    two bases (192 does not cite it; the one-basis rule of item 63 stands). The
    prompt rules are not measured beyond the next G1 runs.

68. **Themes by meaning, automatic, drawn in React (17 December 2026,
    [ADR 0010](docs/adr/0010-dossier-in-steps.md) step 1).** The corpus analysis
    grouped the decisions by words (TF-IDF, Optuna, a Bokeh map), so the Italian
    and German decisions formed their own clusters, it took minutes and the map
    was a Bokeh embed. Now one task, `back_building_themes` (`libs/themes.py`):
    one embedding per decision (`HYBRID_EMBED_ENGINE`, cached 90 days), each
    language's mean taken out, PaCMAP (2D for the map, 8D for HDBSCAN, theme
    size from 5 % of the corpus), the noise attached to the nearest theme, class
    TF-IDF keywords, the titles and summaries written in parallel in the memo's
    language, each beside the other themes' keywords so two themes do not get
    the same title (research 197 had four « Indemnisation … » titles of seven).
    A research starts it on its own once its memo is stored
    (`runner.start_themes`; a failure never touches the memo). The map is an SVG
    in React (`theme-map.tsx`). Removed: Optuna, Bokeh(JS), the spaCy
    preprocessing and early-results tasks of the chain, `NUMBER_TRIALS`,
    `NUMBER_OPTUNA_JOBS`, `fetch_documents`. Next steps of the ADR (the stepper,
    « Interroger » over a selection, a theme or a decision and its neighbours)
    are open.
69. **Case-law retrieval: what reaches the chooser's pool, and its variance (17
    December 2026).** Replayed offline on 55 stored runs (27 of G1, 28 of G2 to
    G8, each run's recorded searches, no model), the pool now holds 8.00 gold
    decisions of G1 against 6.81 and 2.18 of G2 to G8 against 1.89: the
    co-citation step reads the best 200 candidates and needs two citing
    decisions (`authority.AUTHORITY_POOL`, `COCITED_MIN`), decisions in another
    language than the question's take at most 0.15 of the pool, and the forum
    then got 12 of its places (since 21 December 2026 the forum's courts have a
    third of the reading slots and a pool and model call of their own:
    `case_law.FORUM_SHARE`, `choosing.CHOOSING_FORUM_POOL`)
    (`choosing.CHOOSING_OTHER_LANGUAGE_SHARE`, `CHOOSING_POOL`; numbers in
    [docs/legal-research.md](docs/legal-research.md)). Open: the run-to-run
    spread is unchanged (standard deviation about 1.2 gold decisions of G1).
    About half the gold misses are decisions no search returns, and whether one
    does follows the planner's wording in the decision's own language (ATF 147
    IV 73 only by a German « 20 OR Prostitution … » query, ATF 144 IV 202 only
    by a French « 426 CPP … présomption innocence » one); the plan's legal bases
    are steadier than its queries (art. 426 CPP is a basis in all 27 G1 plans,
    queried in about half), but searches built from them (the article and its
    act, two bases of an issue together) drowned other gold decisions in the
    fusion. A lane of their own needs a better order than their rank (two thirds
    of their first hits tie). Not yet measured: what the model reads from the
    new pool (a run of `scripts/eval_research.py`), and `AUTHORITY_READS`, which
    now also reads a decision cited by two.

70. **The dossier in steps (17 December 2026,
    [ADR 0010](docs/adr/0010-dossier-in-steps.md) step 2).** The four tabs of
    `/dossiers/<id>/` are a stepper (`components/dossier/dossier-stepper.tsx`):
    « Question » (question, facts given, scope, edit, update), « Décisions »
    (the list found, with its filters), « Thèmes » (the corpus analysis, « en
    préparation » while it runs; started by hand only for a research of before),
    « Interroger » and « Réponse » (the memo, « Sources » as a toggle,
    `?view=sources`). Each step says its state with an icon and words (count,
    running, not yet with its reason); a hint under a step opens the next.
    `?tab=` takes `question`, `decisions`, `themes`, `ask` (the answer when
    absent); the old `sources`, `caselaw`, `analysis` are rewritten to their
    step. The corpus dossier uses the same stepper (« Thèmes », « Interroger »).
    Frontend only. Left of the ADR: « décisions voisines » (semantic neighbours
    of a decision) in « Décisions »; « Interroger » over a theme, or a decision
    and its neighbours (today: the selection or the best N); « Mettre à jour
    avec ma sélection » in « Réponse »; the scope's decision count in « Question
    ».

71. **« Interroger » a theme, or a decision and its neighbours (17 December
    2026, ADR 0010).**
    `GET /api/project/projects/<id>/neighbours/<document_id>/`
    (`libs/themes.neighbours`): the eight decisions of the dossier closest in
    meaning, any language (cosine of the cached embeddings, each language's mean
    taken out; the map's coordinates when the engine fails). On the theme map a
    click picks a decision: its theme, « Ouvrir la décision », its neighbours
    (highlighted on the map, listed with links) and « Interroger avec ses
    voisines ». Each theme card has « Interroger ce thème ». « Interroger »
    takes a scope (`?scope=theme:<id>` or `near:<document id>`,
    `lib/ask-scope.ts`) besides the selection, chosen in a select above the
    question; the run is asked to those decisions (`documents_ids`, no backend
    change). The theme cards lost their colour dot (the map has neutral dots).
    Neighbours outside the dossier: item 73.
72. **« Mettre à jour avec ma sélection » (17 December 2026, ADR 0010).** In «
    Décisions » each decision has « À lire » and « Écarter »; the bar « Mettre à
    jour avec ma sélection » reruns the research with `read` / `exclude`
    (`POST …/rerun/`, stored in `options`, kept by a later rerun). The engine
    (`lr_research.lawyer`) wraps the case-law and dense ports so an excluded
    decision never comes back, reads the lawyer's picks first (20 at most; one
    not found again is looked up by citation) and records `search_trace.lawyer`.
    Item 73 shows it in « Question » and on the theme map.
73. **The selection from the theme map, and decisions outside the dossier (17
    December 2026, ADR 0010).** « Question » lists the decisions « Lues en
    premier » and « Écartées ». On the map of a research's dossier the decision
    picked has « À lire » / « Écarter », each neighbour « À lire », and «
    Proches, hors du dossier » lists the eight decisions the research did not
    find closest to it (`GET …/neighbours/<id>/outside/`,
    `libs/themes.outside_neighbours`: the decision's cached embedding as the kNN
    query over the courts' `<source>_sections`, no new embedding; only the
    sources with a section index, today `atf` and the three Geneva chambers).
    Marked « À lire », they are added by « Mettre à jour avec ma sélection »
    (shown under the map too); the choices are shared with « Décisions ».
74. **Finer themes, a cleaner map, themes for every dossier (17 December
    2026).** On the production dossiers (about 300 decisions on one question)
    HDBSCAN's « eom » selection gave 2 themes, one of 280 decisions;
    `lr_clustering.semantic_themes` now takes the leaves of the cluster tree
    when « eom » gives fewer than `wanted_themes(n)` (one per 50 decisions, 2 to
    6): 7 to 9 themes of 16 to 85 decisions, languages mixed. Keywords leave out
    the function words of fr/de/it/en (spaCy's lists) and « consid. ». The map
    frames the 2nd to 98th percentile (far-off decisions on its edge) and draws
    each theme as a soft area, titles never overlapping. Opening a completed
    research without themes starts them (`libs/research/analysis.ensure_themes`,
    once an hour per research): 168 research of before had none and asked the
    lawyer to wait.
75. **Long decisions no longer leave a theme untitled (17 December 2026).** A
    theme's title read the best passage of its decisions by embedding all the
    chunks of each: a competition-authority decision of 630,000 tokens broke the
    embedding API's 300,000-token limit. Only the first `PASSAGE_SOURCE_CHARS`
    (120,000) of a decision are searched, and a decision whose search fails is
    skipped (`libs/nlp.build_cluster_prompt`). Seen when the 10 research
    dossiers of production were grouped again with item 74: 6 to 9 themes each.
    Those themes also show that research « found » lists hold off-topic practice
    (Sanitas, Troesch: competition decisions in a detention-compensation
    dossier).
76. **A simpler dossier, themes in colour (18 December 2026).** Four steps
    instead of five: the question to the decisions left its step « Interroger »
    for « Poser une question » under the memo, beside the follow-up (« Au
    dossier » / « Aux décisions », `?ask=decisions`); the old `?tab=ask` and
    `analysis` links open it. After the memo, « Et maintenant ? » guides: check
    the sources, explore the themes, choose and update, ask. Each theme has a
    colour (eight validated against colour blindness, light and dark) on the
    map, in a legend, on its card and in the theme filter of « Décisions »; «
    Voir ses décisions » opens that filter. In a research dossier, a theme's
    keywords, the figures and the refinements sit behind « Outils avancés ».
    Open: the off-topic practice in « found » lists (item 75) and the measure of
    the dense leg on the four indexed sources.
77. **A far-off theme is drawn near the others (20 December 2026).** On the map
    of research 206, the 16 decisions of « Indemnisation après abandon pénal »
    shared one point (0.01 wide) far above the others (y 14 against −8 to 5):
    the frame of item 74 kept them, the other themes were squeezed into the
    lower half, and the title covered the 16 dots stacked on one. The map now
    closes the empty bands of each axis (`lib/theme-areas.closeGaps`), spreads
    near-identical decisions on a small sunflower and titles a low area above
    it.

78. **A shorter, better-told wait (20 December 2026).** Measured on G1: about
    8.5 minutes for one research (planning and statutes 80 s, case law 35 s,
    reading 250 s, writing 140 s, verifying 10 s), 11 to 12 when two run at
    once. `RESEARCH_MAX_WORKERS` now defaults to 8: 7 minutes alone, 7.5 to 8
    for two at once, the same G1 scores (decisions 9, 10, 10 of 16; statutes 25
    to 26 of 26; key points 9 to 10 of 10). While it runs, the dossier says
    about how long is left, offers a browser notification at the end, and opens
    « Décisions » on every decision found (`preview.found`) as soon as the
    courts are searched, to mark decisions to read or set aside. No e-mail:
    production sends none (`EMAIL_BACKEND` is the console backend). The time
    left counts only the usual seconds of the stages to come: scaled by the pace
    of planning and search, it said 9 minutes where 5.4 were left.
79. **Dossiers shared with a user (20 December 2026, ADR 0011).**
    `DossierShare(owner, viewer)`, set in the admin: `literev` sees and works on
    every dossier of `sebastien` and `nicolas`, the later ones too, marked « De
    sebastien » in the list; only the owner deletes.
80. **An outside review of G1 research 215 (20 December 2026).** Checked against
    the decisions: ACPR/604/2022 sets CHF 29'409 of economic damage beside CHF
    8'100 of moral damages, of which CHF 5'600 for 24 days of detention;
    ACPR/532/2018's CHF 26'100 is moral damages (dispositif ch. 3), not the lost
    earnings, which were refused. Fixed: the « taux à vérifier » warning on ATF
    149 IV 289 (a sum « inférieure à 200 fr. » is a point of comparison, and a
    stored warning the check no longer finds is dropped when served), and the
    range note says that both ends are working assumptions, not a forecast.
    Open: the 429/431 CPP conclusions of the draft by period, and the forum's
    competent court (the Geneva labour case, research 217).
81. **General methods from the reviews of research 215 and 217 (20 December
    2026).** Every fix applies to all research: the forum canton's competent
    court is searched in its law for the claim's area (articles on competence,
    on top of the cap); employment claims get their remedies (art. 308, 311,
    319, 321 CPC, art. 100 LTF); a duration in the client's facts is no deadline
    to support; the conclusions give one prayer per legal basis and period,
    never two for the same harm.
82. **The whole rsGE in the Geneva statute index (20 December 2026).**
    `import_silgeneve` now imports by default every act of silgeneve's table of
    contents (about 820), not the 33 of the catalogue: the LTPH (E 3 10) and the
    other courts' acts were missing, so a Geneva memo could not name the
    competent court. Its 27 acts without articles (treaties, the Act of Union)
    are skipped, not failed, so the weekly run exits cleanly; « Article unique »
    acts are indexed as article `unique`.
83. **Generality, step 1 (20 December 2026).** An audit found the engine tuned
    to G1 and employment; a plan of six steps is under way. Step 1: the forum is
    read for all 26 cantons (`planning.canton_in`, 14 before); cantonal dockets
    of every shape are keyed and a wrong chamber prefix is repaired in any
    canton; the Geneva catalogue holds the 820 acts of the rsGE table
    (`rsge_acts.json`); decisions' statute links use the whole Fedlex and rsGE
    catalogues (8 federal codes before); a decision's court comes from its
    collection's official name (CAPH/50/2006 was « Chambre Civile »). Next:
    procedure for every area, reasoning on comparable cases, daily rates for any
    basis, other cantons' statutes.
84. **Generality, step 2 (20 December 2026).** Every plan gets the procedure of
    its branch of law, read from the RS numbers of the acts it cites
    (`procedure.FAMILIES`: civil, debt enforcement, criminal, social insurance,
    administrative); each remedy's article gives its step and time limit
    (`REQUIRED_STEPS`), art. 62 CPC included: the writer ties a time limit to
    sue to the act that meets it (the conciliation request).
85. **Generality, step 3 (20 December 2026)**, from the external review of
    research 218. Comparable amounts follow the client's heads of claim: without
    a calculation, only awards on an amount item's basis (`client_heads`). The
    full dossier gets appendix D, a traceability register (statement, decision
    and pinpoint, quote, checked in the full text). Each issue's first query
    also runs on the ATF alone (`leading` searches: ATF 149 III 304 was missed).
    The writer compares a decision's decisive facts before calling it
    comparable, writes « Montant non chiffrable en l'absence de … » with the
    statute's ceiling, computes each time limit and protection period from the
    question's dates, rests each head on its own paragraph and court; the
    planner orders the missing facts by impact.
86. **Generality, step 4 (20 December 2026).** The forum-rate round reads the
    line's basis from the reads (`forum_rates.line_basis`): the detention's
    measured queries for its family, else the article and act in each forum
    language with `RATE_WORDS`, and comparable awards for any duration. The
    other rate rules (`content_rules`) already took any basis.
87. **Generality, step 5 (20 December 2026): the other cantons' statutes.** 19
    cantons publish on LexWork (JSON listing and act tree, no key):
    `lr_fedlex.lexwork` reads them and `manage.py import_lexwork` fills
    `CANTONAL_INDEX` (`cantonal_articles`, `sr` « BE 161.1 », every language of
    the act). The store reads « LOJM/BE » / « BE 161.1 », searches the forum
    canton's law, and the research reads a bare unresolved abbreviation as the
    forum's act first. First import 21 December 2026: 9,747 acts, 280,098
    articles; about 1,300 LexWork acts are PDF only or have an empty structured
    text (skipped).
88. **The other cantons beyond LexWork (21 December 2026).** One reader per
    platform behind `lr_fedlex.CantonalSource` (`lr_fedlex.cantonal`,
    `cantonal_sources`): Vaud (BLV JSON + Akoma Ntoso XHTML), Neuchâtel (RSN
    Word HTML), Ticino (RL Word HTML), Zurich (LS JSON + PDF) and Jura (RSJU
    PDF), read by `manage.py import_cantonal_statutes` (was `import_lexwork`;
    weekly cron `cron-cantonal.log`). Schwyz is not read: `sz.ch`'s robots.txt
    refuses AI agents. Open: LexWork's PDF-only acts; cantonal articles have no
    « Décisions qui appliquent cet article » and are not linked in decision
    texts. The forum's competent-court articles must now name the query's area
    (`statutes._covers_area`): the tenancy court's competence no longer comes
    for an employment claim.
89. **Full audit of the repository and the application (21 December 2026).** Ten
    read-only auditors, every finding checked by two skeptics: 67 findings held.
    Fixed in #204 (147 Zurich acts whose PDF name holds parentheses), #205
    (research: no claim from unread decisions, quotes checked against the source
    named, no forum canton from « Zug »/« Jura » as words, leading searches for
    English questions), #206 (Fedlex: the act enacted last per SR, so SR 700 is
    the LAT again; abbreviations resolved as written, OASA, KLV, OPers;
    apostrophes kept in boolean queries; ATF lists joined by et/und/e; body-less
    versions not published), #207 (frontend), #208 (project pipelines always end
    finished or failed, `PROJECT_MAX_DOCUMENTS`, RAG caches keyed on the
    decision's text and the model, failures never cached, « Relancer » rebuilds
    the project), #209 (a viewer of a shared dossier deletes nothing of the
    owner's; selections, CSV export and the access log per user; « Itérer » is a
    Celery task) and #210 (one-year HSTS, a Content-Security-Policy, threaded
    gunicorn, bounded model calls in requests, blocking vulture and complexity
    checks, CI on a disposable Elasticsearch without real credentials, docs
    checked against the code). On the VM: 52 GB of build cache freed, a 4 GB
    swap file, memory caps and OOM priorities (Elasticsearch last),
    `~/deploy/deploy.sh` (migrate before start, health check, rollback), and the
    night compaction of `chambre_administrative_sections` into 10 segments (item
    54). **Open, for the move to the CMU (UNIGE) VM:** scheduled database
    backups and Elasticsearch snapshots copied off the host; e-mail
    (`smtp.unige.ch` does not resolve from Hetzner, so password reset and 2FA
    set-up mails stay in the logs); error reporting (no `SENTRY_DSN`);
    Elasticsearch security; the page cache is too small for the HNSW vectors on
    15 GB, so kNN stays slow. **Owner:** delete the unused `ES_PASSWORD` and
    `OPENAI_API_KEY` repository secrets, consider rotating the `elastic`
    password once committed in the notebooks. **Code:** five `libs/` functions
    are at or above complexity 25 and outside the complexity hook until they are
    split; 5 Neuchâtel acts are not RSN act pages. Done since: a project whose
    worker died is marked failed after `PROJECT_STALE_AFTER_S` without progress;
    the neighbours of a decision load no text and embed no whole project.
90. **Backend audit (29 December 2026).** Fixed: refinement filters (a criterion
    nothing meets keeps nothing, keywords searched in the text, plain texts
    instead of patterns, projects whose themes failed), the source of Geneva
    decisions on the map, selections tied to their iteration with every verdict
    kept, pages by date, counts that fail (503), sign-in limits per visitor
    behind Caddy, list and map queries (docs/services/django.md, « Selections
    »). The word « None » the collector stored for a missing value is blanked by
    migration 0043. Deleting an account now deletes its keyword projects,
    questions and answers too, and the files of every deleted project (the
    owner's decision, `libs/project_cleanup.py`). What stays: the research
    access log (username and ids, no question) and the model-answer cache in
    `LITEREV_CACHE_DIR/rago`, whose hashed names tie nothing to an account.

91. **Audit of answers, engine, server and interface (29 December 2026).** Four
    strands: four real memos checked against their sources, the engine, the
    Django app, the React app; each defect shown by a failing test before its
    fix, then the merged build driven in a browser (desktop and phone, axe).
    What weighed most on the answers: decisions were read by excerpts of 12,000
    characters and the memo said « non précisé » of what they left out (now
    whole, bounded by the model's context only); no date of the day was given to
    the model, so an expired time limit was advised as open; the canton's own
    procedure act was not searched; a fifth head of claim was dropped from the
    total; years, German and Italian number words and « § 22 VRG/ZH » were not
    read. The detail is in docs/legal-research.md and the pull request. Not
    covered: most pinpoints of the memos, the importers, the two-factor and
    password-reset flows in a browser, a native reading of the German and
    Italian interface, the theme map's quality. Open: « SJ », « JdT » and « ZR »
    references are not recognised as citations; « art. 12 OLT 1 » parses as «
    OLT »; a rate that is a share of a salary (80 %) ends undetermined; the
    memo's chances and confidence are nearly always « uncertain » and « medium
    », so they tell little; selection toasts and sort options still come from
    the server in English; one run per question, so gold differences within two
    decisions are noise (item 44).

92. **After the audit (29 December 2026).** Decisions are read whole, bounded by
    the model's context only. Pinpoints measured on 8 memos: 844 claims checked
    mechanically, 150 read (seed 20261229): 94 % right in the memo, 97 % in the
    reader's texts, none invented; the wrong ones named a neighbouring
    considérant, and the engine now computes the considérant of each quote and
    sum (`lr_research.pinpoints`). Reliability is counted from the sources,
    chances are rated per scenario. Account messages and e-mails are in the
    interface's language, a two-factor code is accepted 30 seconds early or
    late; password reset and the whole two-factor flow were driven in a browser.
    German and Italian texts proofread by a model against the statutes' terms,
    not by a native lawyer. Where gold decisions are lost (13 runs, 74 gold
    decisions): 49 read (48 cited), 13 found but not chosen, 12 not in the first
    300 found: the next gains are in the search and the choice, not the writing.

93. **More queries, more reads: measured, not adopted (29 December 2026).** A
    second model call writing other queries for each issue: 17 stored runs, 86
    gold decisions, 76 found against 73, 61 in the pools either way.
    `RESEARCH_MAX_DECISIONS` 20 against 12, on the same searches: the model
    picks 54 gold decisions against 47 (16: 52). In whole memos the gain did not
    show: six runs at 20 read and cited 28 gold decisions of 43, six at 12 also
    28, key points no better, for 15 to 32 % more input tokens on the three
    paired runs (three of the runs at 12 date from the days before). The default
    stays 12. Choosing in three passes merged by vote (11 plans, three draws
    each): 34.7 gold decisions a draw against 35.0, the draws overlapping by
    0.888 against 0.886: not adopted. The runs found a real defect: sums written
    « 12‘000 » were dropped as invented in half the sources, now read
    (`text.plain_separators`).

94. **What the checks remove, compared with the decisions (30 December 2026).**
    189 stored memos and 43 test runs, 80 distinct sums removed as absent from
    their decision: 37 were read by the code of the day before already, 12 more
    were real (a sum in a list without its currency, « 200 fr » without a full
    stop, a year or list number taken with the next « fr. »), and 24, in six
    decisions, had been written with a point between their thousands (« 72.000 »
    is 72 in JSON; restored when the decision writes 72'000 exactly); 7 stay
    removed. 43 of 50 pinpoints removed in the past would now be kept. Treaties
    were missing from the statute index (19 added, `docs/statutes.md`). Open:
    annexes of treaties (ALCP, annex I), the New York Convention (no article in
    Fedlex's file) and the Schengen agreement (not listed).

95. **How stable a research is (30 December 2026).** Four plans for each of the
    8 gold questions: the legal bases overlap by 46 to 69 %, the queries by 0 to
    4 %, the decisions shown to the choosing model by 29 % on average. The memos
    of one question reach the same chances and figure and share 21 to 69 % of
    the decisions read. Two plans merged (their queries in turn, 192 searches at
    most): 34 % overlap, 96 gold decisions in the pools against 92 (32 pools
    each), for a second planning call and twice the searches: not adopted. An
    update now reads again what the earlier memo judged highly relevant
    (`lr_research.lawyer.keep_known`), so its sources add up instead of being
    drawn anew. Open: the first run's own spread.

96. **Looking a decision up by its reference (30 December 2026).** A lookup
    (citation chaining, co-cited authorities, the forum's rates, an update's
    known decisions) searched the words of the reference: of the 457 decisions
    read by 43 stored runs, 71 were not found by their own, 55 of them of the
    Geneva chambers, whose reference is only their `decision_type` («
    AARP/296/2013 » ranked below « E-296/2013 »). An exact match now comes first
    (`case_law.exact_reference`): all 443 references of a known form find their
    decision, and an update finds all 457 (its own source, by record key).

97. **The forum read in the lawyer's question (30 December 2026).** When the
    planner names no canton, `planning.canton_in` reads it in the question; a
    reused variable name had it read the last issue instead, so « à Lausanne »
    or « a Bellinzona » alone gave no forum: no cantonal search, act or rate
    (none of the 189 stored memos was affected). Fixed (`validate_plan`'s
    `matter`). Found with the sixteen candidate gold questions
    (`scripts/research_gold_candidates.json`), which wait for a lawyer's
    validation.

98. **Annex I of the ALCP, durations told of a decision (30 December 2026).**
    The 34 articles of annex I are indexed (`docs/statutes.md`): « art. 5 annexe
    I ALCP », the limit every expulsion of an EU citizen is tested against, had
    no text. A sentence that reports a duration a cited decision states no
    longer warns « Délai sans base légale »; a step of the procedure still needs
    its statute.

99. **Page breaks inside sentences (30 December 2026).** The first memos on the
    sixteen candidate questions refused exact quotations of published decisions,
    cut by « BGE 122 II 433 S. 436 », and sums cut by « - 11 - »: the text is
    now read without its page marks (`lr_research.page_breaks`).

100. **Full memos on the sixteen candidate questions (30 December 2026).** One
     run each, 414 s and 357,000 input tokens on average: 70 of 73 articles, 33
     of 35 decisions read, 61 of 63 key points, 2251 citations of 2251 verified.
     The questions are not validated by a lawyer and their decisions are leading
     cases: a floor against regressions, not a measure of quality. Fixed from
     these runs: page marks, annex I, unnumbered paragraphs of treaties, « 600
     (six cents) francs » (every operative part in Vaud), ranges of rates,
     elided quotations.

101. **Paid access, built and off (30 December 2026).** Codes, credits, Stripe
     pages and webhook ([docs/billing.md](docs/billing.md), ADR 0012). Tested
     with stripe-mock and simulated events, never yet with a Stripe account. To
     open it: the owner's Stripe keys (test, then live), outgoing e-mail (the
     free researches wait for a confirmed address; Microsoft 365 refuses the
     login stored for the sender), the seller's name and address (`LEGAL_*`), a
     backup off the server, and the European Court's permission before its texts
     are sold.

102. **Terms of sale and privacy notice (30 December 2026).** Public pages
     `/legal/terms/` and `/legal/privacy/`, and a confirmation e-mail for every
     order, as the LCD, the OIP and the LPD ask
     ([docs/billing.md](docs/billing.md)). Not reviewed by a lawyer, by the
     owner's choice. The notice describes the deployment as it is: change it
     with any provider or retention period.

103. **Six researches at once, measured (30 December 2026).** Six real questions
     started together on production: 329 to 430 s each, as alone; the worker
     peaked at 2.1 GB of 6, the site kept answering in 40 ms. The run showed
     that rago's default FAISS index is one object for the whole process: a
     parallel job could make a theme title or an answer of the generic RAG read
     the wrong passages of its own decision. Each search now has its own index.

104. **rago removed (31 December 2026).** It only ranked a decision's passages
     and kept results in files: `libs/passages.py` and `libs/file_cache.py` do
     it, and read the files it wrote. Same passages, same order, on 120 searches
     over real decisions. Theme titles now read each decision's closest passage
     (they read the fifth). `cache_embeddings` went with it: it filled the
     answers' vector cache with another model's vectors.

105. **Unused code, libraries and data removed (31 December 2026).** The TF-IDF
     preprocessing (`literev_core`, most of `lr-preprocessing`), the sentence
     classifier (four commands and its model), the project-update process, old
     notebooks and scripts, two text columns of `Document` (migration 0047).
     Dependencies out: torch, torchvision, transformers, spacy and its models,
     tbb, ollama, scipy and others nothing imports. Theme keywords read spaCy's
     stop words from `libs/stop_words.txt`. The image no longer keeps the
     installers' caches, and the VM builds it with `ENV=prod` (`.env` said
     `dev`: Jupyter and the test tools were in production).

106. **Themes by UMAP and k-means (31 December 2026).** They replace PaCMAP and
     HDBSCAN for new maps
     ([ADR 0013](docs/adr/0013-themes-by-umap-and-k-means.md)): decisions of one
     theme cite the same articles more, themes are steadier, none is left out.
     `hdbscan_score` in the selection table is the decision's centrality in its
     theme; the name is the API's.

## Frontend contract (still applies)

`src/frontend/` is a Vite + React + TypeScript SPA that Django serves through
`literev/templates/generic.html`. `vite.config.ts` has a `craAssetManifest()`
plugin that writes a Create-React-App-style `build/asset-manifest.json`, so the
`literev.templatetags.frontend.frontend_static` tag works unchanged. Keep that
plugin, the `build/static/` output layout and the slash-terminated client routes
intact when changing the build. Every page path is in
`src/frontend/src/lib/routes.ts`, and `literev/urls.py` serves the same ones:
change both together. The bootstrap context sends no page paths; the account
pages are among them and call allauth's headless API (`api.authBase`,
`src/api/auth.ts`). A user-visible string goes in a catalog under
`src/i18n/messages/` in all four languages (`tsc` refuses one missing), read
with `useT`; the tests run in French. Commands, from `src/frontend/`:
`npm run dev`, `npm run build`, `npm run typecheck`, `npm run lint` (zero
warnings), `npm test`.

## Working in a fresh cloud session

- The container does not come with `makim`, `pre-commit`, `sugar` or Python
  3.11. Create the env from `conda/base.yaml`, then run `scripts/install-dev.sh`
  (or a `uv` venv with Python 3.11).
- No secrets are set (`OPENAI_API_KEY`, `ES_*`, Postgres). Code changes, lib
  tests and frontend tests work without them; the app suite needs Postgres and
  Redis (see the "App Tests" job in `.github/workflows/main.yaml`). Tests that
  need a real Elasticsearch run only when `TEST_ES_URL` (disposable cluster) or
  `LR_FEDLEX_ES_URL` (cluster with the imported statutes) is set.
- CI rejects a PR whose branch is not up to date with `main`, so rebase before
  pushing. PRs are squash-merged with Conventional Commit titles, which drive
  semantic-release.
