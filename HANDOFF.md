# Session handoff

This file lets a fresh Claude Code session (or any developer) pick up work on
LiteRev Legal without the earlier chat history. Read [AGENTS.md](AGENTS.md) for
conventions and the code map; this file covers **where the work stands** and
**what is open**.

Last updated: 2026-12-01, on branch `claude/dazzling-fermi-uufc5a` (the legal
research assistant). Before that branch, the last code change on `main` was
`f0136ca` (PR #79, 2026-09-02).

## What the product is now

A research tool for **Swiss law**:

- **Case law**: the three Geneva chambers plus every court published on
  entscheidsuche.ch — the federal courts (Bundesgericht, ATF incl. 1875–1953,
  administrative, criminal, patent, military cassation) and about 90 cantonal
  courts in 25 cantons (Obwalden publishes no decision texts) — and the European
  Court of Human Rights for Switzerland (HUDOC, French and English).
- **Statutes**: about 30 core federal acts from Fedlex (CPP, CP, CC, CO, Cst.,
  CPC, LP, LTF, CEDH, …), one document per article and language (fr/de/it).

Two ways to work:

1. **Research assistant** (`/research/`, the landing page for signed-in users):
   a question in plain language → a verified memo (bottom line, chances, next
   step and deadline, scenarios, calculation with comparable awards, analysis,
   arguments, procedure, court preparation, draft outline, statutes with their
   text, case law with pinpoint quotes, gaps, verification). Word export and
   follow-up questions. Contract:
   [docs/legal-research.md](docs/legal-research.md).
2. **Projects** (`/search/` …): boolean query → Elasticsearch BM25 → optional
   rerank → clustering → refinement → section-based RAG over a selected set.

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
  picker (only deployed sources are offered).
- `scripts/eval_research.py` + `scripts/research_gold_set.json`: 8 practitioner
  questions (fr/de/it, 8 fields of law) with verified citations, to measure
  prompt and model changes where an LLM key exists.

**Not yet run against a real LLM** (no key in the build environment): every
LLM-facing piece is tested with fake ports and scripted replies.

## Deploying this branch

On the server, after the normal deploy:

1. `manage.py migrate` (adds `LegalResearch`). The Celery worker must be
   running: research jobs use the default queue.
2. Set `OPENAI_API_KEY` (or the Hactar settings) and review the `RESEARCH_*`
   settings (see AGENTS.md section 5). `LOGIN_REDIRECT_URL` and `/` now land
   signed-in users on `/research/`.
3. Statutes: `makim django.import-fedlex --recreate true` (first run turns
   `fedlex_articles` into an alias). Then schedule `fedlex_status` + a re-import
   (cron line in [docs/statutes.md](docs/statutes.md)): **9 acts get a new
   version on 2027-01-01** (CC, CPP, PA, LEI, LAsi, LTAF, LAI, LAVS, LRCF) and
   the CO on 2027-07-01.
4. ECtHR: `makim echr.import` (about 30 minutes for Switzerland).
5. Courts: `import_entscheidsuche --all --recreate-index` (large: about 800,000
   decisions; needs disk for two copies of an index during each rebuild, and a
   polite crawl). At minimum rebuild Valais (`--canton VS --recreate-index`):
   earlier imports put Valais decisions in the wrong source. The first
   `--recreate-index` on a source replaces its concrete index with an alias.
6. Behind a reverse proxy, let encoded slashes (`%2F`) through to Django:
   decision links encode slashes in record keys (nginx `proxy_pass` without a
   URI does; Apache needs `AllowEncodedSlashes`).
7. Run `scripts/eval_research.py` on the gold set with the production model and
   keep the scores as the baseline.

## Decisions for the owner

1. **HUDOC licence.** Reproduction is free for private, information and
   education use with « © ECHR-CEDH » (shown in the app and the Word export);
   **commercial use needs the Court's written permission.** Decide before
   offering the ECtHR source commercially.
2. **Geneva Cour de justice chambers 001–013** stay excluded from the
   entscheidsuche import because they may duplicate the `chambre_*` sources;
   [docs/federal-court-integration.md](docs/federal-court-integration.md) gives
   the query that settles each one against production.
3. **Date filter semantics** changed for project searches: a date-bounded search
   now also returns decisions without a known date (otherwise whole courts, e.g.
   Appenzell Ausserrhoden, were invisible).

## Deployment state the repo cannot tell you

1. **Has the Chroma → ES section migration finished?** To resume, run
   `python manage.py embed_sections_to_es --skip-existing` directly
   (`makim django.embed-sections` does not pass that flag).
   `manage.py rag_section_status` shows which sources have a usable Chroma
   section collection.
2. **Is `HYBRID_RETRIEVAL_ENABLED=true` on the VM**, and was parity with the
   Chroma path checked? See `docs/hybrid-retrieval.md`.
3. **Is `RERANK_ENABLED` on, and with which provider?** The research assistant
   uses it too when enabled.

## Open items

1. **Concept search over statutes** is lexical: « droit d'être entendu » does
   not bring up Cst. 29, nor « responsabilité délictuelle » CO 41 (the engine
   looks up the bases it names directly, so memos are not affected). Needs a
   prior signal such as citation frequency from the citation graph.
2. **Statute versions**: only the version in force today is indexed; old-law
   citations (e.g. the LPD before 2023-09-01) are flagged, not resolved.
3. **English ECtHR documents in projects**: the project pipeline cannot process
   English, so such projects warn and cluster only the French documents.
4. **RRF is not usable on the current ES license.** `lr_search.hybrid`
   `build_hybrid_search_body` still builds an RRF retriever; candidate
   generation would need client-side fusion or a licence decision.
5. **Retire ChromaDB** once the ES path has parity.
6. **Native cluster map** instead of the Bokeh embed on `/project/:id`.
7. **`MIN_CONFIDENCE` has no effect** (`rag_pdf.py` reads `RAG_MIN_CONFIDENCE`,
   which is never defined). Decide which name wins; turning it on hides
   low-confidence answers users see today. (`LITEREV_CACHE_ACTIVE` is read and
   never used.)
8. **Dependabot backlog** (about 26 PRs, several major bumps). Do **not** merge
   the rago bump (#32): `rago < 0.14.5` is pinned on purpose.
9. **Comments still describing RRF on Hactar embeddings** in
   `embed_sections_to_es.py`, `rag_pdf.py`, the `HYBRID_*` settings block and
   `lr_search.hybrid` (comment-only fix).
10. **Doc gaps**: `docs/services/celery.md` and `docs/contributing.md` still use
    `makim containers.start(-celery)`, which do not exist.
11. **Accessibility**: in dark mode the destructive text colour is about 3.5:1
    (below WCAG AA); fixing it needs a separate text token.

## Frontend contract (still applies)

`src/frontend/` is a Vite + React + TypeScript SPA that Django serves through
`literev/templates/generic.html`. `vite.config.ts` has a `craAssetManifest()`
plugin that writes a Create-React-App-style `build/asset-manifest.json`, so the
`literev.templatetags.frontend.frontend_static` tag works unchanged. Keep that
plugin, the `build/static/` output layout and the slash-terminated client routes
intact when changing the build. Commands, from `src/frontend/`: `npm run dev`,
`npm run build`, `npm run typecheck`, `npm run lint` (zero warnings),
`npm test`.

## Working in a fresh cloud session

- The container does not come with `makim`, `pre-commit`, `sugar` or Python
  3.11. Create the env from `conda/base.yaml`, then run `scripts/install-dev.sh`
  (or a `uv` venv with Python 3.11).
- No secrets are set (`OPENAI_API_KEY`, `ES_*`, Postgres). Code changes, lib
  tests and frontend tests work without them; the app suite needs Postgres and
  Redis (see the "App Tests" job in `.github/workflows/main.yaml`). Tests that
  need a real Elasticsearch run only when `TEST_ES_URL` is set.
- CI rejects a PR whose branch is not up to date with `main`, so rebase before
  pushing. PRs are squash-merged with Conventional Commit titles, which drive
  semantic-release.
