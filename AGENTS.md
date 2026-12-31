# AGENTS.md — literev-legal

This file provides a comprehensive reference for AI agents (and humans) working
in this repository. Read it before making changes.

---

## 1. Project Overview

**literev-legal** is a legal research platform for Swiss case law: the three
Geneva chambers, the federal courts (Bundesgericht, ATF, administrative,
criminal and patent courts) and the Romandie/bilingual cantonal courts, imported
from entscheidsuche.ch, with the published practice of federal and cantonal
authorities and the sports tribunals beside them (levels `administrative` and
`arbitration`: practice, never case law). Decisions are in French, German or
Italian. Its core workflow:

1. Query Elasticsearch (boolean queries, BM25) to retrieve relevant decisions,
   optionally reranked by a cross-encoder
2. Preprocess and normalize the text per language (encoding fixes,
   abbreviations, mojibake)
3. Group the decisions into themes by meaning: embeddings centred per language →
   reduce dimensions (PaCMAP) → cluster (HDBSCAN), titled by the LLM
4. Optionally run section-based RAG (Retrieval-Augmented Generation) for Q&A
   with citations, answered in the decision's language

Users iteratively refine document sets, ask open-ended or closed-ended questions
against their corpus, and can export the analysis as a Word memo.

The **legal research assistant** (« Nouveau dossier », `/dossiers/new/`) needs
no project: a lawyer asks a question in plain language and gets a verified
research memo — scenarios, statutes with their text (Fedlex), federal, cantonal
and ECtHR case law with pinpoint quotes, comparable awards, procedure and
deadlines, court preparation and a draft outline. Every citation, quote and
figure is checked against the retrieved sources. The contract is
[docs/legal-research.md](docs/legal-research.md).

Both workflows meet in one object, the **dossier**
([ADR 0007](docs/adr/0007-dossier-single-object.md)): the list `/dossiers/` (the
landing page for signed-in users) holds the research and the corpus projects,
and a dossier `/dossiers/<id>/` has the steps
([ADR 0010](docs/adr/0010-dossier-in-steps.md)) « Question », « Décisions »
(every decision found), « Thèmes » (the theme map of its corpus analysis) and «
Réponse » (the memo, with « Sources » beside it: what it cites and read, and «
Poser une question » under it: to the dossier or to each selected decision); a
keyword-search project is a corpus dossier `/dossiers/corpus/<id>/` with «
Thèmes » and « Interroger »
([ADR 0008](docs/adr/0008-corpus-analysis-of-a-research.md)). The navigation has
three entries: Dossiers, Nouveau dossier, Couverture.

For the current state of the work and open items, read [HANDOFF.md](HANDOFF.md).

---

## 2. Technology Stack

| Layer            | Technology                                                                                                                                |
| ---------------- | ----------------------------------------------------------------------------------------------------------------------------------------- |
| Web framework    | Django ≥5.0.3 + Django REST Framework; WhiteNoise serves `/static`                                                                        |
| Frontend         | Vite 8 + React 19 + TypeScript 6 (strict), React Router 7, Tailwind CSS 4, Radix UI (`radix-ui`), TanStack Query 5; Node ≥22.22           |
| Fonts            | Inter and Lora, self-hosted (`@fontsource-variable/inter`, `@fontsource-variable/lora`)                                                   |
| Language         | Python 3.11 (strict — do not target 3.10 or 3.12)                                                                                         |
| Async tasks      | Celery ≥5.3.6 + Redis (broker + result backend)                                                                                           |
| Primary DB       | PostgreSQL (psycopg2-binary)                                                                                                              |
| Search           | Elasticsearch 8.x (Python client ≥8.12.1,<9; server version from `ES_STACK_VERSION`), basic license — no RRF                              |
| Vector store     | Elasticsearch `<source>_sections` dense-vector indexes (section chunks, dense `knn`)                                                      |
| Research engine  | `lr-research` (framework-free): plan → statutes → case law → read → write → verify, over ports in `lr_contracts.research`                 |
| Statutes         | `lr-fedlex`: federal acts in force (Fedlex SPARQL + Akoma Ntoso) in `fedlex_articles`, Geneva acts (silgeneve) in `rsge_articles`         |
| Cantonal law     | `lr-fedlex`: the acts in force of the other cantons (LexWork, VD, NE, TI, ZH, JU readers; PDFs by pypdf) in `cantonal_articles`           |
| ECtHR case law   | `lr-echr`: HUDOC client and mapper into the `echr` index (judgments and decisions, fr/en)                                                 |
| Doctrine         | `lr-commentary`: Onlinekommentar.ch commentaries (CC BY 4.0), one ES document per margin paragraph and language (`commentary_paragraphs`) |
| PDF text         | pypdf ≥5 (full text of long entscheidsuche originals, OCR layer of scanned HUDOC decisions)                                               |
| Reranking        | Cross-encoder over the BM25 top-K (local, remote URL, or Cohere), behind `RERANK_ENABLED`                                                 |
| NLP              | spacy 3.8 (FR/DE/IT models), scikit-learn ≥1.5, lingua-language-detector 2                                                                |
| Clustering       | HDBSCAN ≥0.8.33, PaCMAP ≥0.7.2 over decision embeddings (themes by meaning)                                                               |
| LLM / RAG        | OpenAI API ≥1.20 (`CHAT_MODEL`, text-embedding-3-large), langchain ≥0.3.6,<0.4 (ragas imports its 0.3 modules)                            |
| Hactar LLM       | UNIGE-hosted Ollama gateway (ollama ≥0.4.7) for generation, boolean-query conversion and embeddings                                       |
| RAG evaluation   | ragas ≥0.2.14, plus the offline harness `scripts/eval_rag.py`                                                                             |
| Fuzzy matching   | rapidfuzz ≥3.14.3                                                                                                                         |
| Report export    | python-docx (Word memo, imported lazily)                                                                                                  |
| PDF export       | LibreOffice Writer headless (`soffice`, in the app image): converts the research memo's Word file to PDF                                  |
| Deep learning    | PyTorch ≥2.5.1                                                                                                                            |
| Visualization    | Theme map drawn in React (SVG); distinctipy (+ matplotlib) for theme colours                                                              |
| Authentication   | django-allauth headless API under the React account pages, MFA (TOTP + recovery codes; QR code drawn by `uqr`), session login only        |
| Payments         | Stripe (`stripe` ≥17.2,<18): hosted payment page and customer portal, signed webhook; off by default (docs/billing.md)                    |
| Error tracking   | Sentry SDK (production, errors only, no request bodies or log arguments, see `config/sentry.py`)                                          |
| Task automation  | makim 1.29.0 (replaces Make); sugar for Docker Compose profiles                                                                           |
| Linter/formatter | ruff (Python), ESLint with zero warnings + prettier (frontend)                                                                            |
| Type checker     | mypy + django-stubs; `tsc` for the frontend                                                                                               |
| Security scan    | bandit, gitleaks                                                                                                                          |
| Dead code        | vulture                                                                                                                                   |
| Template lint    | djlint                                                                                                                                    |
| Git hooks        | pre-commit                                                                                                                                |
| Testing          | pytest + pytest-django + pytest-cov; Vitest + Testing Library (frontend)                                                                  |

---

## 3. Repository Layout

```
src/
  backend/
    config/                Django project config
      settings/
        base.py            Shared settings
        dev.py             Dev overrides (debug toolbar)
        test.py            Test overrides
        prod.py            Production (Sentry, HSTS, SMTP, SSL)
      celery.py            Celery app configuration
      urls.py              Root URL routing
      wsgi.py / asgi.py
    literev/               Main Django application
      models.py            All 18 Django models
      views_public.py      React shell views and the bootstrap context (no page paths: see routes.ts)
      templates/generic.html The only page template: the React shell (with head.html); allauth serves no page
      api/
        views.py           DRF ViewSets for ProjectRAG / ProjectDocumentRAG, plus RAG create/status per project
        search.py          DRF endpoints for search validation, preview, and project creation
        project_lists.py   DRF endpoints for running/historical project lists and lifecycle actions
        project_overview.py DRF endpoints for project overview, refinements, and cluster summary actions
        table_selection.py DRF endpoints for table-selection state, iteration actions, export, and RAG hand-off
        rag_workspace.py   DRF endpoints for RAG context, RAG deletion, and the .docx report export
        document_content.py DRF endpoints for raw and RAG-highlighted document text
        research.py        DRF endpoints for the legal research assistant and the case-law decision viewer
        decisions.py       DRF endpoint for « Cited by »: the decisions citing a decision
        statutes.py        DRF endpoints for one statute article, the decisions applying it, and the
                           statute index's coverage
        serializers.py     DRF serializers
        permissions.py     Custom permission classes
      libs/                App-local helper modules and core business logic
        billing/           Paid access: offers, credits and charges, Stripe payments and webhook events
        collectors.py      Elasticsearch integration
        entscheidsuche.py  Court and authority importer (entscheidsuche.ch): registry, mapping, dates, citations
        entscheidsuche_text.py Full text of decisions truncated upstream (HTML/PDF originals)
        entscheidsuche_update.py Incremental updates by scrape date: high-water mark, listing, writing
        geneva_update.py   Geneva chambers kept current from entscheidsuche: feeds, chamber shape, presence check
        sources.py         Source registry: one SourceInfo (label, level, canton) per case-law index
        statutes.py        Statute store wiring: federal (Fedlex), Geneva (silgeneve) and cantonal indexes, one ES
                           client, versioned index, document writes
        commentaries.py    Commentary index wiring: the commentaries on an article, the import (reuse, alias swap)
        coverage.py        Statute and commentary index sizes and build dates for the coverage page (cached a
                           day, counted again when import_fedlex, import_silgeneve, import_cantonal_statutes or import_commentaries ends)
        text_cleaning.py   Sanitising text for Postgres JSON and Word (control characters, NaN)
        account_emails.py  Records User.email as an allauth address at sign-in (users made outside allauth)
        research/          Legal research assistant: ES case-law port, similar-decision (dense) port,
                           LLM port (OpenAI/Hactar), statute port, Celery runner, service layer,
                           feedback, Word memo (note or full dossier) and its PDF (LibreOffice), gold-decision probe (scripts/diagnose_gold.py)
        etl.py             Loading documents into Elasticsearch
        extract_minor_major.py  Legal section classification
                               (Majeure / Mineure-Faits / Mineure-Subsommation / Conclusion)
        document_content.py  Text highlighting helpers
        search.py          Search sources, validation, preview, and project-launch helpers
        project_documents.py Saves a project's documents, one per decision held by two sources
        project_listing.py Project list serialization, progress, sorting, and lifecycle helpers
        project_overview.py Project overview, refinements, filters, and cluster summary helpers
        project_workflows.py Shared project helpers: access checks, plot data, cluster grouping, RAG history removal
        table_selection.py Table-selection state shaping, iteration actions, pagination, and rendered filter metadata
        themes.py          Themes by meaning: decision embeddings (cached), themes, map points, titles
        nlp.py             Cluster label + summary (one LLM call, in the decisions' language)
        rag_pdf.py         RAG answer generation (~1,960 lines)
        rag_classes.py     RAG wrapper classes (OpenAIChatGen, any chat model) and the Hactar (Ollama) client
        openai_chat.py     Model-dependent options of every OpenAI chat request (tokens, temperature, effort)
        rag_workspace.py   RAG workspace context shaping
        rag_runs.py        RAG runs: document checks, reuse, one run per project, task id, revoke on delete
        section_rag.py     Section-RAG answer prompt and model call (one per decision)
        passages.py        The passages of a decision closest to a question (no section index)
        file_cache.py      Results kept in files (vectors, cut texts, answers, scores)
        embeddings.py      Embedding engines (OpenAI, Hactar) for the section indexes and their queries
        openai_client.py   The shared OpenAI client, built on first use
        es_section_retrieval.py Section-chunk retrieval from ES (dense kNN)
        reranking.py       Cross-encoder reranking of the BM25 candidates
        response_cache.py  Opt-in per-user document response cache
        report_docx.py     Word memo export
        parsing.py         Re-export of lr_query.parsing (boolean query parser)
        pipeline.py        End-to-end data pipeline
        table_choice.py    Interactive selection refinement
        scoring.py         Document scoring and ranking
        utils.py           Utility functions
      tasks.py / task_clustering.py  Celery tasks
      templatetags/        Django template tags, including frontend asset lookup
      management/commands/ Django CLI commands
      migrations/          Database migrations (never edit manually)
      tests/
        api/               API endpoint and serializer tests
        etl/               Data processing tests
        test_*.py          Feature-specific tests
    literev_core/          Shared NLP/clustering utilities
      boolean_query.py     Re-export of lr_query's natural-language → boolean query conversion
      preprocessing.py     Text normalization pipeline
    static/                Django-served static assets (images); the Vite build (bundle, fonts, favicon)
                           is served at /static/ beside them
    manage.py              Django entrypoint
    conftest.py            Shared pytest fixtures (user, project, document, API client, Celery worker)
  frontend/                Vite + React + TypeScript SPA
    package.json           Scripts: dev, build, typecheck, lint, test, test:coverage
    vite.config.ts         Build config, incl. the CRA-compatible asset-manifest plugin Django relies on
    index.html
    src/
      app/                 App root, router, and providers
      api/                 Typed API modules, one per backend domain (auth.ts: allauth's headless API)
      components/          ui/, layout/, auth/ (sign-in page layout, form fields), account/
                           (account page sections), common/, project/, rag/, research/, search/,
                           dossier/ (dossier list, Sources tab),
                           decision/ (decision viewer: text links, « Cited by », sections)
      hooks/               Theme, toast, and app-context hooks
      i18n/                Interface languages (French default, German, Italian, English): locale
                           store (localStorage, <html lang>), typed catalogs in messages/ (tsc checks
                           all four languages), useT/translator, list and language-name formats
      lib/                 api-client, context, routes (every page path), query client,
                           markdown renderer, utils
      pages/               Route pages (login, signup, password-reset, password-reset-key,
                           confirm-email and account pages the account; dossiers-page,
                           new-dossier-page, dossier-page (tabs Réponse, Sources),
                           decision-page and statute-page the dossiers; coverage-page the courts, dates
                           and statutes indexed;
                           project, selection, ask and document pages the corpus workflow)
      test/                Vitest setup and tests

libs/                      Framework-free packages (no Django imports), installed as a uv workspace
  lr-contracts/            Shared dataclasses and protocols
  lr-query/                Boolean query parsing and ES query construction; NL → Boolean concept groups
                           (one term list per language of the selected sources)
  lr-search/               ES collection, metadata extraction, case-law index mapping (elision analyzer),
                           section index mapping, hybrid query builder, versioned-index + atomic alias-swap helpers
  lr-preprocessing/        Language-aware preprocessing and n-grams
  lr-clustering/           Semantic themes (language centring, PaCMAP, HDBSCAN), theme title/summary prompts
  lr-rag/                  RAG payload, chunking, and cache-key helpers
  lr-refinement/           Refinement, highlighting, and score shaping
  lr-legal/                Legal text splitting, decision structure (facts/reasoning/operative), a decision's
                           outcome from its operative part, minor/major extraction, legal references and
                           Fedlex links, decision identity (duplicates)
  lr-research/             Legal research engine (framework-free, testable with fake ports)
  lr-fedlex/               Fedlex act catalogue (curated acts + every act in force, read from a catalogue
                           file), SPARQL client and act inventory, parser, citation parser (and the forms an
                           article is cited in), statute store; Geneva acts (rsGE catalogue, silgeneve.ch
                           client and parser, Geneva store); the other cantons' acts (one reader per
                           platform: LexWork, BLV, RSN, RL, LS and RSJU PDFs; cantonal store)
  lr-echr/                 HUDOC (ECtHR) client, text extraction, citations, mapping
  lr-commentary/           Onlinekommentar.ch doctrine: polite API client, title and margin-paragraph parsers,
                           language versions and original, SR mapping (lr_fedlex catalogue), index, store
tests/import_boundaries/   Checks that libs/ and src/backend/ import only in the allowed direction

containers/                Docker configuration
  literev/                 App Dockerfile (mambaforge-based)
  postgresql/ redis/ nginx/ elasticsearch_restore/  Service configs
  compose.*.yaml           Compose files (base, dev, prod, elasticsearch, jupyter)

conda/                     Conda environment specs (base.yaml for dev and CI)
docs/
  index.md                 Documentation index (start here)
  architecture.md          Source roots, dependency direction, data flow
  adr/                     Architecture Decision Records
  contributing.md          Developer setup guide
  services/                django, celery, configuration, containers, deployment, elasticsearch
  legal-research.md        Research assistant contract: indexes, pipeline, REST API, memo JSON
  statutes.md              Fedlex statute index, importer, versions, citation parser
  echr-integration.md      HUDOC import, citations, licence
  doctrine.md              Onlinekommentar.ch doctrine: licence and attribution, API, index, import
  hybrid-retrieval.md      ES section retrieval and hybrid search plan
  reranking.md             Cross-encoder reranking
  rag-evaluation.md        Offline RAG quality harness
  federal-court-integration.md  Federal court import (DE/FR/IT)
  geneva-corpus.md         Geneva chambers: rebuild from the court export, recovery
  adverse-authority.md     Citation graph and "still good law?" signals
  frontend-question-first.md  Answer-first research UI, the dossier and its tabs
  performance.md           Response cache and other speed/cost levers
  infrastructure.md        Hosts and topology
  deployment-hetzner.md    Standalone Hetzner deployment runbook
  changelog.md             Release history
  notebooks/               Proof-of-concept Jupyter notebooks

scripts/                   Install, deploy, benchmark, evaluation, import, and CI helper scripts
                           (eval_research.py + research_gold_set.json score research memos;
                           replay_retrieval.py + retrieval_plans/ score the case-law search;
                           diagnose_gold.py says why a gold decision is missed;
                           build_fedlex_catalogue.py: the catalogue build outside Django;
                           build_rsge_catalogue.py: every Geneva act, from silgeneve's table)
.github/workflows/         GitHub Actions: main (CI), release, secret-scan
pyproject.toml             Package config + all tool settings
.makim.yaml                Task automation
.sugar.yaml                Docker Compose profiles (dev, prod)
.pre-commit-config.yaml    Git hook configuration
.releaserc.json            semantic-release configuration
.env.tpl                   Template for the untracked .env file
HANDOFF.md                 Current state of the work and open items
```

---

## 4. Architecture

### Data Processing Pipeline

```
User query
    │
    ▼
Elasticsearch BM25 (boolean queries) ──► Document collection
    │
    ▼
Optional: cross-encoder rerank of the top-K (RERANK_ENABLED)
    │
    ▼
Decision embeddings (cached), each language's mean taken out (libs/themes.py)
    │
    ▼
PaCMAP (2D map, 8D for clustering) → HDBSCAN → themes titled by the LLM
    │
    ▼
Cluster + ClusterElement records → React theme map
    │
    ▼
Optional: section-based RAG pipeline
    ├── Section chunks: ES `<source>_sections` dense kNN
    │   (text-embedding-3-large)
    ├── LLM generation (CHAT_MODEL, default gpt-6.1-terra, or Hactar)
    ├── Citation extraction (rapidfuzz)
    └── Confidence scoring (ragas faithfulness)
```

Sources without section embeddings fall back to a generic (non-section) RAG
pipeline; `manage.py rag_section_status` shows which sources do. A project over
several sources always uses the generic pipeline (the section pipeline reads one
source's collection).

### Legal Research Assistant Pipeline

```
Question (fr/de/it/en) ── POST /api/project/research/ ──► LegalResearch row + Celery task run_legal_research
    │
    ▼
lr_research.run_research(question, ports, options, on_progress, on_snapshot)
    ├── planning   LLM: facts, missing facts, scenarios, issues, legal bases, queries per language
    ├── statutes   StatutePort.get/search  → fedlex_articles, and rsge_articles or cantonal_articles for the forum
    │              (lr_fedlex CombinedStatuteStore)
    ├── case_law   CaseLawSearchPort.search → every case-law index, per court level (+ echr in fr/en);
    │              searches budgeted per language (MAX_SEARCHES), the forum's never cut;
    │              practice (authorities, sports tribunals) after the courts, at most a quarter;
    │              with RESEARCH_DENSE_ENABLED, SimilarCaseLawPort.similar → kNN over the courts'
    │              <source>_sections, fused by rank;
    │              co-citation: decisions the found ones cite rank higher, unfound ones looked up;
    │              a third of the reading slots for the forum's courts (FORUM_SHARE);
    │              LLM chooses the decisions to read among the best 54 others, and in a call
    │              of its own the forum's among its best 30 and the 10 best of its own searches
    │              (fallback: quotas)
    ├── reading    LLM per decision, quotes/pinpoints/amounts verified against the full text;
    │              citation chaining to leading decisions the read decisions cite;
    │              search after reading: for the issues still without a source, one LLM call
    │              writes new queries, up to RESEARCH_AFTER_READING_READS more decisions read;
    │              forum's daily rate: when no forum decision read gives the reduced rate for the
    │              duration, one forum search, up to 2 more forum decisions read (no LLM call)
    │              statutes cited by the case law read: articles ≥2 decisions read cite near what the
    │              reader kept, missing from the plan, resolved via StatutePort (no LLM call)
    ├── writing    LLM writes the memo citing only [L#]/[S#] it was given
    └── verifying  deterministic: drops invented citations, quotes, figures; flags deadlines
    │              (on_snapshot: checked partial results → LegalResearch.preview while running)
    ▼
Memo JSON (docs/legal-research.md) → /research/<id>/ page, Word export, follow-ups,
                                     update (rerun), feedback (ResearchFeedback)
```

### Django Models

| Model                 | Purpose                                                                                                               |
| --------------------- | --------------------------------------------------------------------------------------------------------------------- |
| `Project`             | User's analysis session — query, date range, status, progress; or a research's corpus analysis (`research`, seeds)    |
| `Document`            | One decision: source/chamber, record key, decision type and date, procedure type, language, raw and preprocessed text |
| `Cluster`             | Document grouping: TF-IDF keywords (`topic`), LLM-written short `label` and `summary`                                 |
| `ClusterElement`      | 2D PaCMAP coordinates per document, per cluster                                                                       |
| `TableChoice`         | A user's open selection in a project: one row per decision, a working copy of its `iteration`                         |
| `ProjectRefinement`   | Iterative filter chain on a Project                                                                                   |
| `RefinementIteration` | One iteration: the decisions listed, kept, refused and excluded                                                       |
| `ProjectRAG`          | A RAG query execution: its asker (`user`) and status (`in_progress` / `completed` / `failed`)                         |
| `ProjectDocumentRAG`  | LLM answer for one document — includes citations and confidence score                                                 |
| `ProjectRAGStats`     | Classification statistics for closed-ended questions                                                                  |
| `LegalResearch`       | One research question: owner, answered key facts, status/stage/progress, options, preview, memo JSON, parent          |
| `ResearchAccessLog`   | Who listed, viewed, exported, rated, re-ran or deleted whose research, and when (no question text); admin only        |
| `ResearchFeedback`    | Feedback on a memo: rating, comment, decisions marked not relevant (one per research and user)                        |
| `DossierShare`        | Its viewer sees and works on every dossier of its owner (research, corpus projects); set in the admin                 |
| `AccessCode`          | A sign-up code of the admin: free access, or a number of researches (docs/billing.md)                                 |
| `BillingAccount`      | How a user pays: never (`unlimited`), or by credits; Stripe customer and subscription                                 |
| `ResearchCredit`      | Researches given or bought: remaining, expiry, the Stripe object that paid for them (unique)                          |
| `ResearchCharge`      | One research taken from a credit, given back when it failed                                                           |

All models live in
[src/backend/literev/models.py](src/backend/literev/models.py).

### API Design

- RESTful endpoints via Django REST Framework
- ViewSets (`ModelViewSet`) and class-based `APIView`
- Every React page is served by Django as a thin shell adapter at the paths
  [src/frontend/src/lib/routes.ts](src/frontend/src/lib/routes.ts) lists
  (`literev/urls.py` serves the same: `/`, the account pages `/accounts/login/`,
  `/accounts/signup/`, `/accounts/password/reset/[key/<key>/]`,
  `/accounts/confirm-email/<key>/` and `/accounts/`, `/legal/terms/` and
  `/legal/privacy/`, `/dossiers/`, `/dossiers/new/[?q=]`,
  `/dossiers/<id>/[?tab=question|decisions[&theme=]|themes][?view=sources][?ask=decisions&scope=&rag=]`
  (the old `?tab=sources|caselaw|analysis|ask` open their step),
  `/dossiers/corpus/<id>/[?tab=ask&rag=]`, `/decision/<source>/<record_key>/`,
  `/statute/<act>/<article>/[?lang=]`, `/coverage/`, `/search/`,
  `/project/<id>/selection/<refinement_id>/?iteration=&page=&sort=`,
  `/project/<id>/ask/[<rag_id>/]`, `/document/<id>/[?answer=<id>]`); keep page
  data/build wiring outside the view functions. The pages of before the dossiers
  redirect (302): `/research/` to `/dossiers/` (with `?q=`, to
  `/dossiers/new/`), `/research/<id>/` to `/dossiers/<id>/`, `/running/` and
  `/projects/` to `/dossiers/`, `/project/<id>/` to `/dossiers/corpus/<id>/`.
  The bootstrap context (`views_public.build_frontend_context`) carries
  `appVersion`, `messages` (shown once as toasts), `user`, `auth.signupOpen`,
  the `api` endpoint map (with `authBase`, allauth's headless API) and
  `search.sources`
- React pages share a React-owned layout and navbar; keep route-specific
  navigation behavior in React components/hooks instead of inline template JS
- All endpoints require `IsAuthenticated`
- Custom permissions: `IsProjectRAGOwner`, `IsProjectRAGDocumentOwner` — see
  [src/backend/literev/api/permissions.py](src/backend/literev/api/permissions.py).
  A project is shared with every user only when it is a corpus project (the
  `PROCESS_ALL_CORPUS_QUERY` query, started by a staff member; the search API
  refuses that query from anyone else)
- Endpoints namespaced under `/api/project/`
- Search workflow endpoints live under `/api/project/search/` for preview,
  NL→boolean conversion, project creation, and `sources/` (each source's
  decision count and oldest and latest decision dates, cached an hour; the
  `/coverage/` page lists them with the statute index)
- Running/historical workflow endpoints live under `/api/project/running/`,
  `/api/project/historical/`, and `/api/project/projects/<id>/`
- Project overview/refinement endpoints live under
  `/api/project/projects/<id>/overview/`, `/filters/preview/`, `/refinements/`,
  `/clusters/<cluster_id>/summary/`, `/ask-top-docs/` and
  `/neighbours/<document_id>/` (the project's decisions closest in meaning to
  one of them: cosine of the cached embeddings, each language's mean taken out;
  the map's coordinates when the engine fails), and
  `/neighbours/<document_id>/outside/` (the decisions outside the project
  closest to it: its cached embedding as the kNN query over the courts'
  `<source>_sections`; 503 when Elasticsearch or the embedding fails)
- Table-selection workspace endpoints live under
  `/api/project/tableselect/<project_id>/<refinement_id>/` for state loading,
  selection persistence, iteration activation/removal, iterate/reset actions,
  bulk selection, export, and RAG hand-off
- Document content endpoints live under `/api/project/documents/<id>/` and
  `/api/project/documents/rag/<answer_id>/highlighted/` for raw and highlighted
  document rendering (the cited sentences in `<mark>`)
- RAG workspace endpoints live under `/api/project/rag/<project_id>/context/`
  (optionally `/context/<rag_id>/`), `/api/project/rag/<project_id>/<rag_id>/`
  (delete a RAG run), and `/api/project/rag/<project_id>/<rag_id>/report.docx/`
  (Word memo export), plus `/api/project-rags-by-project/<project_id>/`
  (create/status) and `/api/project/project-documents-rag/?project_rag=<id>` for
  answer lists. A run reads only documents of its project (else 400), an
  identical completed run is reused (200) unless one of its model calls failed,
  a project runs one question at a time (409 with `active_rag_id`), and deleting
  a run revokes its Celery task (`project-rag-<id>`); see
  [libs/rag_runs.py](src/backend/literev/libs/rag_runs.py)
- Research assistant endpoints live under `/api/project/research/` (paginated
  list with `?q=` / create, with the lawyer's answered key `facts`; `intake/`:
  the three to five key questions to ask first, one synchronous model call, 30
  an hour per user; `<id>/` detail/delete, `<id>/rerun/` (with the lawyer's
  selection: `read` and `exclude`), `<id>/analysis/` (the corpus analysis of the
  decisions found, or of a keyword query: a project linked to the research, ADR
  0008 and 0009), `<id>/feedback/`, `<id>/report.docx/` and `<id>/report.pdf/`,
  each with `?mode=note` (the default) or `?mode=full`: the note or the full
  dossier; `report.pdf` answers 503 when LibreOffice cannot convert, with
  `Retry-After` when a conversion already runs), plus
  `/api/project/decisions/<source>/<record_key>/` (any case-law document, with
  the sections and links of its text), `/api/project/decisions/lookup/?q=` (the
  decision a typed reference names, for the search box),
  `/api/project/decisions/<source>/<record_key>/cited-by/` (« Cited by »: the
  decisions citing it, paginated),
  `/api/project/decisions/<source>/<record_key>/history/` (its appeal rulings
  and cited-by count), `/api/project/statutes/<act>/<article>/?lang=` (one
  Fedlex article, or a Geneva one by its rsGE number or `LPA/GE`, with the
  Onlinekommentar.ch `commentaries` on a federal article),
  `/api/project/statutes/<act>/<article>/cited-by/?lang=&page=` (« Décisions qui
  appliquent cet article »: the decisions citing a federal article, paginated,
  `count=1` for the count) and `/api/project/statutes/coverage/` (acts, articles
  and build date of the federal and Geneva statute indexes; commentaries, acts
  and paragraphs of the commentary index). Decisions, citing decisions and the
  decisions applying an article carry their `outcome` (admitted … moot), read at
  request time from the operative part (`lr_legal.decision_outcome`). Research
  is owner-only (another user's id answers 404), unless the owner shares their
  dossiers with the user (`DossierShare`,
  [ADR 0011](docs/adr/0011-dossiers-shared-with-a-user.md)), and capped per user
  (429); see [docs/legal-research.md](docs/legal-research.md) for shapes and
  status codes. Each create, list, view, export, feedback and re-run is written
  to `ResearchAccessLog` by a `record_access(user, research_id, action)` call,
  and every deletion (API, admin, account deletion, purge) by a `pre_delete`
  signal
  ([libs/research/access_log.py](src/backend/literev/libs/research/access_log.py))
- Paid access lives under `/api/project/billing/`: the user's credits and the
  offers, `checkout/` and `portal/` (a Stripe page's address), and `stripe/`,
  the signed webhook that alone gives credits. A billed user without credit gets
  `402`. Off unless `BILLING_ENABLED`; see [docs/billing.md](docs/billing.md)
- Serializers: `ProjectRAGSerializer`, `ProjectDocumentRAGSerializer` — see
  [src/backend/literev/api/serializers.py](src/backend/literev/api/serializers.py)

### Authentication

- Django built-in `User` + `django-allauth` in headless mode (`HEADLESS_ONLY`):
  the account pages are React pages
  ([src/frontend/src/api/auth.ts](src/frontend/src/api/auth.ts)) calling
  allauth's JSON API at `/_allauth/browser/v1/`; allauth serves no HTML page,
  and the links it e-mails (password reset, e-mail confirmation) open the React
  pages (`HEADLESS_FRONTEND_URLS`); see
  [docs/adr/0003-account-pages-in-react.md](docs/adr/0003-account-pages-in-react.md)
- Optional two-factor authentication per user (`allauth.mfa`: TOTP + recovery
  codes) on the account page `/accounts/`, linked from the React account menu;
  setting it up needs every e-mail address of the account confirmed and the
  password typed again (allauth's reauthentication); users created outside
  allauth get their `User.email` recorded as an address at sign-in
  (`libs/account_emails.py`); the Django admin signs in through the same sign-in
  page (`LOGIN_URL`, `secure_admin_login`)
- Session-based authentication with CSRF protection (the token of the React
  shell, for allauth's API too); DRF accepts sessions only (no HTTP Basic, which
  would skip the second factor); sessions expire `SESSION_COOKIE_AGE` (8 hours
  by default) after their last save, and when the browser closes
- The React router mirrors login redirects for authenticated routes, but Django
  remains the source of truth for access control
- Per-object ownership enforced at permission layer (not just queryset)

### Celery Tasks

- `@app.task` decorates all async operations: document fetching, preprocessing,
  clustering, embedding generation, RAG generation
- Task chains and chords orchestrate multi-step workflows
- Redis as both broker and result backend
- Workers run in separate container (`literev-celery`)
- `run_legal_research(research_id)` runs one research job: only a `pending` row
  is started, progress writes are filtered `UPDATE`s that never go backwards,
  failures end `failed` with a fixed user-facing message, the job enforces its
  own wall-clock limit (`RESEARCH_TIME_LIMIT_S`; the production threads pool
  ignores Celery time limits), a global cap keeps research from taking every
  worker slot, and a stale-job sweep on API reads fails jobs whose worker died

### RAG Architecture

- **Embeddings**: `text-embedding-3-large` (3072-dim) section chunks in
  Elasticsearch `<source>_sections` indexes, read with a dense `knn` query
  filtered to the decision. Native RRF fusion is a paid ES feature and is not
  used. The indexes are built with `manage.py embed_sections_to_es` (cuts a
  case-law index's decisions into their parts; `--skip-existing` resumes an
  interrupted run). The Hactar embedding engine is optional
  (`HYBRID_EMBED_ENGINE`, the same for the build and the queries)
- **Generation**: `CHAT_MODEL` (default `gpt-6.1-terra`) or Hactar, the
  UNIGE-hosted Ollama gateway (`USE_HACTAR_LLM`). Every OpenAI chat call takes
  its model from the settings and its model-dependent options
  (`max_completion_tokens` with reasoning headroom, `temperature` or
  `reasoning_effort`) from
  [libs/openai_chat.py](src/backend/literev/libs/openai_chat.py)
- **Language**: answers are written in the decision's language (de/fr/it)
- **Passages without a section index**: `libs/passages.py` embeds a decision's
  passages when asked and keeps the closest to the question (generic pipeline,
  theme titles)
- **Caching**: `libs/file_cache.FileCache`, one folder each for cut texts,
  vectors, answers and scores (in `LITEREV_CACHE_DIR/rago`, named after the
  library that first wrote it)
- **Citations**: fuzzy-matched via `rapidfuzz`; Swiss case-law citations are
  extracted into a citation graph (`manage.py build_citation_graph`)
- **Confidence**: `ragas` faithfulness metric per answer, scored in parallel
- **Evaluation**: offline harness `scripts/eval_rag.py`, see
  [docs/rag-evaluation.md](docs/rag-evaluation.md)
- Core logic:
  [src/backend/literev/libs/rag_pdf.py](src/backend/literev/libs/rag_pdf.py),
  [src/backend/literev/libs/rag_classes.py](src/backend/literev/libs/rag_classes.py),
  [src/backend/literev/libs/es_section_retrieval.py](src/backend/literev/libs/es_section_retrieval.py),
  [src/backend/literev/libs/section_rag.py](src/backend/literev/libs/section_rag.py)

---

## 5. Configuration & Environment

### Settings Modules

Select via `DJANGO_SETTINGS_MODULE`:

| Module                 | Use                          |
| ---------------------- | ---------------------------- |
| `config.settings.base` | Shared (never used directly) |
| `config.settings.dev`  | Local development            |
| `config.settings.test` | pytest runs                  |
| `config.settings.prod` | Production deployment        |

### Key Environment Variables

| Variable                                                                      | Purpose                                                                                       |
| ----------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------- |
| `DJANGO_SETTINGS_MODULE`                                                      | Settings module selector                                                                      |
| `DJANGO_SECRET_KEY`                                                           | Django secret key                                                                             |
| `DEBUG`                                                                       | `True` / `False`                                                                              |
| `ALLOWED_HOSTS`                                                               | Comma-separated hostnames                                                                     |
| `SIGNUP_SECRET_CODE`                                                          | Code required to sign up; sign-up is closed while it is unset (no default)                    |
| `BILLING_ENABLED` / `BILLING_TEST_USERS`                                      | Paid access (default off) / user names shown the payment pages before the launch              |
| `BILLING_*_PRICE_CHF` / `BILLING_*_RESEARCHES`                                | Offers: single 9, pack 70 for 10, monthly 79 for 30; trial 2 (docs/billing.md)                |
| `BILLING_QUESTIONS_PER_RESEARCH` / `BILLING_QUESTION_MAX_DECISIONS`           | Questions to decisions a credit allows / decisions one may read (defaults 5 / 20)             |
| `BILLING_EXCLUDED_SOURCES`                                                    | Sources paying users cannot read (default `echr`; `none` for no exclusion)                    |
| `LEGAL_NAME` / `LEGAL_ADDRESS` / `LEGAL_EMAIL` / `LEGAL_UID`                  | The seller on `/legal/terms/` and `/legal/privacy/`; no real payment without name and address |
| `STRIPE_SECRET_KEY` / `STRIPE_WEBHOOK_SECRET` / `STRIPE_LIVE_MODE`            | Stripe API key, webhook secret; a live key is refused unless live mode is on                  |
| `POSTGRES_HOST` / `PORT` / `DB_LITEREV` / `USER_LITEREV` / `PASSWORD_LITEREV` | App DB credentials (`POSTGRES_DB` / `USER` / `PASSWORD` are the admin account)                |
| `REDIS_HOST` / `PORT` / `DB` / `USERNAME` / `PASSWORD`                        | Celery broker and result backend                                                              |
| `ES_HOST_URL` / `ES_USERNAME` / `ES_PASSWORD` / `ES_SSL_CERTS`                | Elasticsearch                                                                                 |
| `ES_STACK_VERSION`                                                            | Elasticsearch server image version for the compose stack                                      |
| `LITEREV_CHAMBER_NAMES`                                                       | Extra sources (comma-separated) added to the Geneva chambers for corpus commands              |
| `OPENAI_API_KEY`                                                              | OpenAI API access                                                                             |
| `CHAT_MODEL`                                                                  | Project-workflow chat model (default `gpt-6.1-terra`)                                         |
| `CHAT_REASONING_EFFORT`                                                       | Its reasoning effort, reasoning models only (default `low`)                                   |
| `OPENAI_TEMPERATURE_MODEL_PREFIXES`                                           | Models that take `temperature` (default `gpt-4,gpt-3.5,chatgpt-4o`)                           |
| `HACTAR_API_KEY` / `HACTAR_BASE_URL` / `HACTAR_VERIFY_SSL`                    | Hactar (UNIGE Ollama gateway) access                                                          |
| `USE_HACTAR_LLM` / `USE_HACTAR_LLM_FOR_BOOLEAN_QUERY`                         | Route generation / NL→boolean conversion to Hactar                                            |
| `HACTAR_EMBED_MODEL` / `HACTAR_BOOLEAN_QUERY_MODEL`                           | Hactar model names                                                                            |
| `RERANK_ENABLED`                                                              | Turn on cross-encoder reranking (default off)                                                 |
| `RERANKER_PROVIDER` / `RERANKER_URL` / `RERANKER_MODEL` / `COHERE_API_KEY`    | Reranker backend (`local` default, remote URL, or Cohere)                                     |
| `RERANK_TOP_K` / `RERANK_MAX_CHARS` / `RERANKER_TIMEOUT_S`                    | Reranker tuning (defaults 50 / 2000 / 20)                                                     |
| `HYBRID_EMBED_ENGINE`                                                         | Embedding engine for the ES section index and its queries (default `openai`)                  |
| `HYBRID_TOP_K_PER_SECTION` / `HYBRID_SEARCH_SIZE`                             | ES section retrieval tuning (defaults 8 / 40)                                                 |
| `RESPONSE_CACHE_ENABLED` / `RESPONSE_CACHE_TTL`                               | Opt-in per-user document response cache (TTL default 300 s)                                   |
| `RESEARCH_LLM_MODEL` / `RESEARCH_HACTAR_MODEL`                                | Research-assistant chat model (default `gpt-6.1-terra`), Hactar model when `USE_HACTAR_LLM`   |
| `RESEARCH_LLM_REASONING_EFFORT`                                               | Research model's reasoning effort (default empty: the model's own)                            |
| `RESEARCH_HACTAR_MAX_CONTEXT` / `RESEARCH_LLM_MAX_CONTEXT`                    | Context in tokens the writing brief fits, Hactar / OpenAI (defaults 131072 / 128000)          |
| `RESEARCH_LLM_TIMEOUT_S` / `RESEARCH_LLM_DEADLINE_S`                          | Wait for one output, plus prompt reading / budget of one call incl. retries (240 / 420)       |
| `RESEARCH_LLM_MAX_OUTPUT_TOKENS`                                              | Cap on visible output tokens per call, plus reasoning headroom (default 16384)                |
| `CELERY_WORKER_CONCURRENCY` / `CELERY_WORKER_PREFETCH_MULTIPLIER`             | Celery slots per worker / tasks reserved per slot (defaults 8 / 1)                            |
| `RAG_MAX_WORKERS` / `RAG_ACTIVE_RUN_MAX_AGE_S`                                | Parallel documents per RAG run / age a run stops blocking (6 / 21600)                         |
| `PROJECT_MAX_DOCUMENTS`                                                       | Decisions a keyword project or analysis may collect; more are refused (default 10000)         |
| `PROJECT_STALE_AFTER_S`                                                       | A running project pipeline without progress this long is marked failed (default 7200)         |
| `RESEARCH_MAX_DECISIONS` / `RESEARCH_MAX_WORKERS`                             | Decisions read in depth / parallel reads per research (defaults 12 / 8)                       |
| `RESEARCH_AFTER_READING_READS`                                                | Decisions read after a search for the issues without a source (default 4; 0 turns it off)     |
| `RESEARCH_DENSE_ENABLED`                                                      | Add the research dense leg: kNN over `<source>_sections`, fused by rank (default off)         |
| `RESEARCH_DENSE_K` / `RESEARCH_DENSE_NUM_CANDIDATES`                          | Chunks per semantic text and court level / kNN candidates per shard (defaults 50 / 200)       |
| `RESEARCH_MAX_RUNNING_PER_USER`                                               | Pending or running research per user before HTTP 429 (default 3, at most global cap - 1)      |
| `RESEARCH_MAX_RUNNING_GLOBAL`                                                 | Pending or running research across all users before HTTP 429 (default 6)                      |
| `RESEARCH_TIME_LIMIT_S`                                                       | Wall-clock limit of one research job, enforced by the job itself (default 1800)               |
| `RESEARCH_RETENTION_DAYS`                                                     | Days `manage.py purge_research` keeps research (unset = forever)                              |
| `RESEARCH_ACCESS_LOG_RETENTION_DAYS`                                          | Days `purge_research` keeps research access-log entries (default 730; 0 = forever)            |
| `EMAIL_HOST` / `PORT` / `HOST_USER` / `HOST_PASSWORD` / `USE_TLS`             | Production SMTP relay for account e-mails (default `smtp.unige.ch:25`, no TLS)                |
| `EMAIL_BACKEND` / `EMAIL_TIMEOUT` / `DEFAULT_FROM_EMAIL`                      | Production e-mail backend (SMTP default; console logs instead of sending), timeout 10 s       |
| `ALLAUTH_TRUSTED_PROXY_COUNT`                                                 | Reverse proxies in front of gunicorn, for the sign-in limits per visitor (prod, default 1)    |
| `SESSION_COOKIE_AGE`                                                          | Session lifetime in seconds after its last save (default 28800, 8 hours)                      |
| `FEDLEX_INDEX`                                                                | Statute index **alias** over versioned indexes (default `fedlex_articles`)                    |
| `RSGE_INDEX`                                                                  | Geneva statute index **alias** (silgeneve.ch, default `rsge_articles`)                        |
| `CANTONAL_INDEX`                                                              | Cantonal statute index **alias** (other cantons, default `cantonal_articles`)                 |
| `FEDLEX_CATALOGUE_PATH`                                                       | Catalogue of acts in force (default `$LITEREV_CACHE_DIR/fedlex/catalogue_acts.json`)          |
| `ENTSCHEIDSUCHE_CONTACT_URL`                                                  | Contact URL in the entscheidsuche importer's User-Agent (default empty)                       |
| `COMMENTARY_INDEX`                                                            | Commentary (doctrine) index **alias** (default `commentary_paragraphs`)                       |
| `LITEREV_CACHE_DIR`                                                           | RAG file cache directory                                                                      |
| `MIN_CONFIDENCE`                                                              | Meant as the minimum faithfulness score; currently ignored (see HANDOFF.md)                   |
| `CLUSTERING_MIN_DOCUMENTS`                                                    | Minimum corpus size before clustering runs (default 20)                                       |
| `NUMBER_THREADS_ALLOWED`                                                      | Parallelism for NLP/clustering                                                                |
| `NUMBA_CACHE_DIR`                                                             | Writable Numba/PacMAP cache dir                                                               |
| `SENTRY_DSN`                                                                  | Sentry error tracking (prod only)                                                             |
| `SENTRY_TRACES_SAMPLE_RATE` / `SENTRY_PROFILES_SAMPLE_RATE`                   | Sentry trace / profile sampling (defaults 0.1 / 0)                                            |
| `CERTBOT_DOMAIN` / `CERTBOT_EMAIL`                                            | SSL certificate (prod only)                                                                   |
| `HOST_UID` / `HOST_GID`                                                       | Docker user mapping                                                                           |

The log level is not an environment variable: `LOGGING_LEVEL` is set per
settings module (`WARNING` in `base.py`, `INFO` in `dev.py`).

All variables are loaded from a `.env` file, which is not committed. Create it
from [.env.tpl](.env.tpl) (CI renders it with `envsubst < .env.tpl > .env`).

---

## 6. Development Workflow & Best Practices

### Task Automation

All routine tasks use **makim** (`makim <group>.<task>`). Never write ad-hoc
shell scripts for tasks that already exist.

```bash
makim --help                    # list all tasks
makim tests.lint                # run all linters (pre-commit)
makim tests.app                 # Django app suite
makim tests.lib --lib lr-query  # one framework-free lib suite
makim tests.libs-all            # all lib suites
makim tests.import-boundaries   # libs/ ↔ src/backend/ import rules
makim tests.reactjs             # frontend Vitest suite with coverage
makim django.migrate            # apply migrations
makim django.makemigrations     # create new migrations
makim reactjs.install           # install frontend dependencies
makim reactjs.build             # build frontend assets
makim django.collectstatic      # build frontend then collect Django static files
makim django.embed-sections     # build the ES <source>_sections indexes
makim django.reindex-sections   # compact them: vector out of _source, then merge
makim federal.import            # import court decisions (federal and cantonal) from entscheidsuche
makim federal.update --all      # add what entscheidsuche scraped since the last update (weekly; never creates an index)
makim django.import-fedlex      # import the federal statutes (Fedlex) into FEDLEX_INDEX (resumable; --stale true daily)
makim django.import-silgeneve   # import the Geneva statutes (silgeneve.ch) into RSGE_INDEX (weekly)
makim django.import-cantonal-statutes  # import the other cantons' acts into CANTONAL_INDEX (weekly)
makim django.build-fedlex-catalogue  # list the acts in force from Fedlex into FEDLEX_CATALOGUE_PATH (app container)
makim django.fedlex-status      # list statute versions that expired, expire soon, are incomplete or missing
makim django.purge-research    # delete research and access logs past retention (cron-safe)
makim echr.import               # import ECtHR judgments and decisions (HUDOC; --scope leading adds every State's leading cases)
makim django.import-commentaries  # rebuild the doctrine index from Onlinekommentar.ch (weekly; --no-reuse monthly)
makim echr.import --since-days 45 --skip-existing true  # weekly: recent Swiss cases (monthly: --scope leading --skip-existing true)
makim django.reindex-case-law   # rebuild case-law indexes with the elision analyzer (alias swap)
makim django.import-geneva-export --export F  # rebuild the Geneva chambers from the court export
makim django.update-geneva      # add the Geneva decisions published since (entscheidsuche, weekly)
makim elasticsearch.index-json  # index documents
python scripts/eval_research.py # score research memos against scripts/research_gold_set.json
python scripts/replay_retrieval.py scripts/retrieval_plans/*.json  # replay and score the case-law search
python scripts/replay_retrieval.py scripts/retrieval_plans/*.json --dense  # the same with the dense leg
python scripts/diagnose_gold.py scripts/retrieval_plans/*.json  # why each gold decision is missed (read-only)
```

Task groups: `clean`, `tests`, `reactjs`, `django`, `federal`, `echr`,
`containers`, `nginx`, `elasticsearch`, `deploy-production`, `release`.

Docker Compose services are managed with **sugar** (`.sugar.yaml`, profiles
`dev` and `prod`), for example `sugar compose-ext restart -- -d`;
`makim containers.*` covers helpers such as `host-setup` and `redis-setup`.
Production redeploys use `scripts/deploy_now.sh` (see
[docs/deployment-hetzner.md](docs/deployment-hetzner.md)).

Frontend checks run from `src/frontend/`: `npm run typecheck`, `npm run lint`
(zero warnings allowed) and `npm test`.

### Code Quality Gates

All of the following run automatically via `pre-commit` on every commit:

| Tool               | What it checks                                                            |
| ------------------ | ------------------------------------------------------------------------- |
| `ruff format`      | Code formatting                                                           |
| `ruff check`       | Linting (PEP 8, imports, etc.)                                            |
| `mypy`             | Static types (with django-stubs)                                          |
| `bandit`           | Security vulnerabilities                                                  |
| `vulture`          | Dead code                                                                 |
| `djlint`           | HTML template formatting                                                  |
| `mccabe`           | Cyclomatic complexity (min 25)                                            |
| `prettier`         | JS/CSS/Markdown formatting                                                |
| `gitleaks`         | Committed secrets                                                         |
| `docs-consistency` | Settings variables, management commands and makim tasks named in the docs |

Run manually: `pre-commit run --all-files`

### Coding Conventions

- **Type hints** are required on all functions and methods (Python 3.11+ syntax)
- **Docstrings** use NumPy format (Parameters / Returns / Raises sections)
- **Split `src` layout**: Django code lives under `src/backend/`, React code
  lives under `src/frontend/`, framework-free logic lives in `libs/lr-*`, and
  application code should never be imported from the repo root. `libs/` must not
  import Django or `src/backend/` (enforced by `tests/import_boundaries`)
- **Thin views only**: Django views should do request parsing, auth, shell
  selection, and response rendering only; business logic belongs in app-local
  helper modules under `src/backend/literev/libs/` or in repo-root `libs/lr-*`
  packages when it is framework-free
- **Library naming**: under `libs/`, library directories and Python distribution
  names use kebab-case (for example `libs/lr-legal/` and `name = "lr-legal"`),
  while Python package directories inside each library's `src/` folder and all
  import paths use snake_case (for example `libs/lr-legal/src/lr_legal/` and
  `from lr_legal import ...`)
- **Migrations**: always run `makim django.makemigrations` after model changes;
  never hand-edit migration files
- **Secrets**: never hardcode credentials — always read from environment or
  `.env`
- **Git-ignored files are off-limits**: never create, modify, delete, or rename
  files ignored by Git. Before editing a file, verify that it is not ignored
  (for example with `git check-ignore` or by confirming it is tracked with
  `git ls-files`). Skip ignored files entirely, even if they appear relevant to
  the task.
- **No backwards-compat shims**: if removing code, remove it completely
- **No speculative abstractions**: only abstract when you have 3+ concrete uses
- **No heredocs inside YAML automation files**: do not embed blocks such as
  `<<'PY'` inside `.github/workflows/*.yaml` or `.makim.yaml`; move non-trivial
  shell or Python logic into dedicated files under `scripts/` and call those
  from YAML

### Commit Message Convention

This project uses **Conventional Commits** for automated semantic versioning:

```
feat: add citation confidence threshold config
fix: handle empty cluster in PaCMAP reduction
perf: batch section-index writes for large corpora
```

Types `feat` / `fix` / `perf` trigger version bumps. Other types (`docs`,
`chore`, `refactor`, `test`) do not.

A pull request title needs a scope: `feat(accounts): add the account page`, not
`feat: add the account page`. CI's « Semantic Release PR Title Check » rejects a
title without `(scope)`, a subject starting with a capital letter, or one ending
with a full stop. It reads the title of the event that started the run: after
renaming a pull request, a re-run still sees the old title, and only the next
push checks the new one.

---

## 7. Testing

### Running Tests

```bash
makim tests.app                 # Django app suite (needs Postgres + Redis)
makim tests.lib --lib lr-rag    # one lib suite (kebab-case lib name)
makim tests.libs-all            # every lib suite
makim tests.import-boundaries   # libs/ must not import Django or literev
makim tests.reactjs             # frontend Vitest suite with coverage
makim tests.unit                # start the compose stack, then pytest with --cov-fail-under=35
```

Pick the suite that matches what you changed: `tests.app` for anything under
`src/backend/`, `tests.lib` for `libs/lr-*`, `tests.import-boundaries` when
moving code between `libs/` and `src/backend/`, and `tests.reactjs` for
`src/frontend/`.

### Test Structure

```
src/backend/conftest.py   Shared fixtures (user, project, document, API clients, Celery worker)
src/backend/literev/tests/
  api/                    DRF endpoint and serializer tests
  etl/                    Data processing tests
  test_*.py               Feature-specific tests

libs/lr-*/tests/          Per-library tests (no Django)
tests/import_boundaries/  Import rule checks for libs/

src/frontend/src/test/
  *.test.ts(x)            Vitest + Testing Library tests
```

### Test Conventions

- Use **`APITestCase`** + **`APIClient`** for REST API tests — not plain
  `TestCase`
- Use fixtures from `conftest.py` — do not create duplicate setup logic
- Celery tasks run eagerly in the test process (`CELERY_TASK_ALWAYS_EAGER`,
  in-memory broker): no worker is started; Redis is flushed once per session
- Flaky tests can be annotated with `pytest-rerunfailures`
- Tests that need a real Elasticsearch skip unless pointed at one, never at
  `ES_HOST_URL` (shared or production clusters): `TEST_ES_URL` is a disposable
  cluster where tests create and delete their own indexes (CI starts one for the
  app and lib jobs, so these tests run there); `LR_FEDLEX_ES_URL` is a cluster
  holding an imported `fedlex_articles` index, read by the statute-ranking tests
- The research engine, importers and statute parser are tested on trimmed real
  fixtures and fake ports — no test may call an LLM, HUDOC, Fedlex or
  entscheidsuche. The few live OpenAI tests of the project RAG (`test_rag.py`,
  `test_views.py`) run only when `LITEREV_LIVE_LLM_TESTS=1` is set beside a key
- Coverage minimum: **35%**, enforced by `makim tests.app`, `makim tests.lib`
  (each lib) and `makim tests.unit`, so CI fails below it. CI posts app, per-lib
  and frontend coverage as a PR comment

### What to Test

- React frontend smoke tests for rendered headings, key text, and simple
  interactions
- API permissions: unauthenticated, non-owner, owner, shared-project member
- Boolean query generation edge cases (Elasticsearch query builder)
- Pipeline stages in isolation (normalization, vectorization, clustering)
- RAG answer structure (citations present, confidence in range)

---

## 8. Infrastructure

### Docker Services

| Service                           | Description                                    |
| --------------------------------- | ---------------------------------------------- |
| `literev`                         | Django app (gunicorn / runserver)              |
| `literev-postgres`                | PostgreSQL database                            |
| `literev-redis`                   | Redis broker + cache                           |
| `literev-celery`                  | Celery worker                                  |
| `literev-nginx` / `certbot`       | Reverse proxy and TLS certificates (prod)      |
| `es-legal-1..3`, `es-legal-setup` | Elasticsearch cluster and its setup job (prod) |
| `es-restore`                      | Restores an ES snapshot (prod)                 |
| `literev-elasticsearch`           | Single-node Elasticsearch (dev)                |
| `literev-jupyter`                 | Optional Jupyter notebook server (dev)         |

Image: mambaforge-based with conda environment. User isolation:
`literev:literev`.

Compose files live in `containers/` and are driven by `sugar` profiles from
`.sugar.yaml` — use `sugar` and the `makim containers.*` helpers, not raw
`docker compose` commands. Where the current deployment runs is described in
[docs/infrastructure.md](docs/infrastructure.md).

### CI/CD Pipeline

`.github/workflows/main.yaml` runs on every push and PR to `main`:

1. **Branch check**: a PR fails unless its branch contains the latest `main`
2. **Linter**: `makim tests.lint` (pre-commit: ruff, mypy, bandit, djlint,
   prettier, gitleaks, …)
3. **Import boundaries**: `makim tests.import-boundaries` (on PRs, only when
   `libs/` or related config changed)
4. **Lib tests**: `makim tests.lib` for each `lr-*` library (matrix)
5. **App tests**: frontend Vitest suite (`makim tests.reactjs`), migrations plus
   a `makemigrations --check`, then `makim tests.app` against Postgres and Redis
6. **Coverage PR comment**: collects the lib, app and frontend summaries; the
   frontend block is rendered by `scripts/render_frontend_coverage_summary.py`

Keep workflow and makim YAML files free of embedded heredocs such as `<<'PY'`;
use repo scripts for non-trivial logic instead.

`.github/workflows/secret-scan.yaml` runs gitleaks over the tree.
`.github/workflows/release.yaml` runs `semantic-release` on merge to `main`,
creating a version tag, GitHub release, and changelog entry.

### Release Process

1. Merge PR with conventional commit messages
2. `semantic-release` reads commits since last tag
3. Bumps version in `pyproject.toml` and `src/backend/config/__init__.py`
4. Creates GitHub release with generated changelog

---

## 9. Documentation

The `docs/` directory contains rich technical documentation for every key
component. **When you change code, update the corresponding doc file.**

Start at [docs/index.md](docs/index.md).

| Doc file                                                               | Covers                                                                 | Update when you change                                           |
| ---------------------------------------------------------------------- | ---------------------------------------------------------------------- | ---------------------------------------------------------------- |
| [docs/architecture.md](docs/architecture.md)                           | Source roots, dependency direction, runtime architecture, data flow    | Overall architecture, new services, new major components, models |
| [docs/adr/](docs/adr/README.md)                                        | Architecture Decision Records                                          | Any expensive-to-reverse decision (add a new ADR)                |
| [docs/services/django.md](docs/services/django.md)                     | App-layer structure, API surface, management commands, test commands   | Endpoints, app helpers, management commands, test suites         |
| [docs/services/configuration.md](docs/services/configuration.md)       | Environment variables, settings modules, library installation          | New env variables or settings modules                            |
| [docs/services/celery.md](docs/services/celery.md)                     | Celery workers, async tasks, Redis wiring                              | New tasks, task chains, Redis configuration                      |
| [docs/services/containers.md](docs/services/containers.md)             | Docker Compose, sugar, container lifecycle                             | Compose files, services, sugar profiles                          |
| [docs/services/elasticsearch.md](docs/services/elasticsearch.md)       | Elasticsearch indexing and search infrastructure                       | Index mappings, ES queries, indexing jobs                        |
| [docs/services/deployment.md](docs/services/deployment.md)             | Production deployment and operational concerns                         | Deployment process                                               |
| [docs/legal-research.md](docs/legal-research.md)                       | Research assistant contract: indexes, pipeline, REST API, memo JSON    | Anything in the research assistant (change the contract first)   |
| [docs/statutes.md](docs/statutes.md)                                   | Fedlex statute index, import, versions, citation parser                | Statute parsing, catalogue, statute index or API                 |
| [docs/echr-integration.md](docs/echr-integration.md)                   | HUDOC import, ECtHR citations, licence                                 | ECHR importer, mapping, citations                                |
| [docs/billing.md](docs/billing.md)                                     | Paid access: codes, credits, Stripe, opening it                        | Offers, credits, payments, sign-up codes                         |
| [docs/doctrine.md](docs/doctrine.md)                                   | Onlinekommentar.ch doctrine: licence, attribution, index, import       | Commentary importer, mapping, index, statute API commentaries    |
| [docs/hybrid-retrieval.md](docs/hybrid-retrieval.md)                   | ES section retrieval, hybrid search plan, rollout, benchmark           | Section retrieval, ES section indexes, embedding engines         |
| [docs/reranking.md](docs/reranking.md)                                 | Cross-encoder reranking: providers and enabling it                     | Reranking logic or settings                                      |
| [docs/rag-evaluation.md](docs/rag-evaluation.md)                       | Offline RAG quality harness and metrics                                | RAG prompts, scoring, evaluation scripts                         |
| [docs/federal-court-integration.md](docs/federal-court-integration.md) | Federal court sources, ES schema, multilingual steps                   | Sources, importer, language handling                             |
| [docs/geneva-corpus.md](docs/geneva-corpus.md)                         | Geneva chambers: origin, rebuild from the export, image recovery       | Geneva import, chamber series                                    |
| [docs/adverse-authority.md](docs/adverse-authority.md)                 | Citation graph and "still good law?" signals                           | Citation extraction or treatment                                 |
| [docs/frontend-question-first.md](docs/frontend-question-first.md)     | Answer-first UI, dossiers: information architecture and what's shipped | RAG result UI, research flow, dossier pages and navigation       |
| [docs/performance.md](docs/performance.md)                             | Response cache and other speed/cost levers                             | Caching, performance flags                                       |
| [docs/infrastructure.md](docs/infrastructure.md)                       | Where the deployment runs, read-only inspection checklist              | Hosts, topology                                                  |
| [docs/deployment-hetzner.md](docs/deployment-hetzner.md)               | Standalone Hetzner VM runbook                                          | `scripts/deploy_now.sh`, VM setup                                |
| [docs/contributing.md](docs/contributing.md)                           | Local setup, workflow, contribution checklist                          | Developer setup steps                                            |
| [HANDOFF.md](HANDOFF.md)                                               | Current state of the work, deployment unknowns, open items             | Finishing or starting a body of work; resolving an open item     |

### Documentation update rules

- **Model changes** → update `docs/architecture.md` and the Django Models table
  in `AGENTS.md` section 4
- **New API endpoint** → update `docs/services/django.md` and the API Design
  list in `AGENTS.md` section 4
- **New env variable** → update `docs/services/configuration.md`, `.env.tpl` and
  the variable table in `AGENTS.md` section 5
- **New management command or makim task** → update `docs/services/django.md`
  (and section 6 of this file for commonly used tasks)
- **New Celery task** → update `docs/services/celery.md`
- **Retrieval, RAG or algorithm change** → update the matching topic doc
  (`hybrid-retrieval.md`, `reranking.md`, `rag-evaluation.md`, …) and
  `docs/architecture.md` if the data flow changes
- **New dependency** → update `AGENTS.md` section 2 (technology stack table)
- **Research assistant change** → update `docs/legal-research.md` first (it is
  the contract between the engine, Django and the frontend)
- **New source of truth or design decision** → add an ADR under `docs/adr/`

---

## 10. Key File Reference

| File                                                                                                                               | Purpose                                                           |
| ---------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------- |
| [src/backend/literev/models.py](src/backend/literev/models.py)                                                                     | All Django models                                                 |
| [src/backend/literev/urls.py](src/backend/literev/urls.py)                                                                         | All app and `/api/project/` routes                                |
| [src/backend/literev/api/views.py](src/backend/literev/api/views.py)                                                               | ProjectRAG / ProjectDocumentRAG ViewSets and per-project RAG API  |
| [src/backend/literev/api/search.py](src/backend/literev/api/search.py)                                                             | Search validation, preview, conversion, and project-creation APIs |
| [src/backend/literev/api/project_lists.py](src/backend/literev/api/project_lists.py)                                               | Running/historical project list and lifecycle APIs                |
| [src/backend/literev/api/project_overview.py](src/backend/literev/api/project_overview.py)                                         | Project overview, refinements, and cluster summary APIs           |
| [src/backend/literev/api/table_selection.py](src/backend/literev/api/table_selection.py)                                           | Table-selection workspace APIs                                    |
| [src/backend/literev/api/rag_workspace.py](src/backend/literev/api/rag_workspace.py)                                               | RAG context, deletion, and `.docx` report APIs                    |
| [src/backend/literev/api/research.py](src/backend/literev/api/research.py)                                                         | Research assistant and decision viewer APIs                       |
| [src/backend/literev/libs/research/](src/backend/literev/libs/research/)                                                           | Research ports (ES, LLM, statutes), Celery runner, Word/PDF memo  |
| [libs/lr-research/src/lr_research/](libs/lr-research/src/lr_research/)                                                             | Research engine: prompts, pipeline stages, verification           |
| [libs/lr-fedlex/src/lr_fedlex/](libs/lr-fedlex/src/lr_fedlex/)                                                                     | Fedlex catalogue, parser, citation parser, statute store          |
| [libs/lr-echr/src/lr_echr/](libs/lr-echr/src/lr_echr/)                                                                             | HUDOC client, citations, mapping                                  |
| [libs/lr-commentary/src/lr_commentary/](libs/lr-commentary/src/lr_commentary/)                                                     | Onlinekommentar.ch client, parsers, index, doctrine store         |
| [src/backend/literev/libs/sources.py](src/backend/literev/libs/sources.py)                                                         | Case-law source registry                                          |
| [src/backend/literev/views_public.py](src/backend/literev/views_public.py)                                                         | Generic frontend entry views and bootstrap context                |
| [src/backend/literev/templatetags/frontend.py](src/backend/literev/templatetags/frontend.py)                                       | Frontend asset lookup template tags                               |
| [src/backend/literev/templates/generic.html](src/backend/literev/templates/generic.html)                                           | Generic Django template that mounts React                         |
| [src/frontend/src/api/auth.ts](src/frontend/src/api/auth.ts)                                                                       | Client of allauth's headless API (sign-in, account pages)         |
| [src/backend/literev/api/serializers.py](src/backend/literev/api/serializers.py)                                                   | DRF serializers                                                   |
| [src/backend/literev/api/permissions.py](src/backend/literev/api/permissions.py)                                                   | Custom permission classes                                         |
| [src/backend/literev/libs/collectors.py](src/backend/literev/libs/collectors.py)                                                   | Elasticsearch query and document collection                       |
| [src/backend/literev/libs/entscheidsuche.py](src/backend/literev/libs/entscheidsuche.py)                                           | Federal and cantonal court importer                               |
| [src/backend/literev/libs/document_content.py](src/backend/literev/libs/document_content.py)                                       | Text highlighting helpers                                         |
| [src/backend/literev/libs/search.py](src/backend/literev/libs/search.py)                                                           | Search sources, validation, preview, and project-launch helpers   |
| [src/backend/literev/libs/project_listing.py](src/backend/literev/libs/project_listing.py)                                         | Running/historical project list and lifecycle helpers             |
| [src/backend/literev/libs/project_overview.py](src/backend/literev/libs/project_overview.py)                                       | Project overview, refinements, filters, and cluster summaries     |
| [src/backend/literev/libs/nlp.py](src/backend/literev/libs/nlp.py)                                                                 | Cluster label and summary generation                              |
| [src/backend/literev/libs/rag_pdf.py](src/backend/literev/libs/rag_pdf.py)                                                         | RAG answer generation (core, ~1,960 lines)                        |
| [src/backend/literev/libs/rag_classes.py](src/backend/literev/libs/rag_classes.py)                                                 | RAG wrapper and config classes, Hactar (Ollama) client            |
| [src/backend/literev/libs/openai_chat.py](src/backend/literev/libs/openai_chat.py)                                                 | Model-dependent options of every OpenAI chat request              |
| [src/backend/literev/libs/section_rag.py](src/backend/literev/libs/section_rag.py)                                                 | Section-RAG answer prompt and model call                          |
| [src/backend/literev/libs/embeddings.py](src/backend/literev/libs/embeddings.py)                                                   | Embedding engines (OpenAI, Hactar)                                |
| [src/backend/literev/libs/es_section_retrieval.py](src/backend/literev/libs/es_section_retrieval.py)                               | ES section-chunk retrieval (dense kNN)                            |
| [src/backend/literev/libs/reranking.py](src/backend/literev/libs/reranking.py)                                                     | Cross-encoder reranking                                           |
| [src/backend/literev/libs/response_cache.py](src/backend/literev/libs/response_cache.py)                                           | Opt-in per-user document response cache                           |
| [src/backend/literev/libs/report_docx.py](src/backend/literev/libs/report_docx.py)                                                 | Word memo export                                                  |
| [libs/lr-query/src/lr_query/](libs/lr-query/src/lr_query/)                                                                         | Boolean parser, ES query construction, NL concept-group builder   |
| [libs/lr-search/src/lr_search/](libs/lr-search/src/lr_search/)                                                                     | ES collection, case-law mapping, alias swap, bulk index, hybrid   |
| [src/backend/literev/libs/pipeline.py](src/backend/literev/libs/pipeline.py)                                                       | End-to-end pipeline orchestration                                 |
| [src/backend/literev/libs/table_choice.py](src/backend/literev/libs/table_choice.py)                                               | Interactive selection/refinement logic                            |
| [src/backend/literev/libs/scoring.py](src/backend/literev/libs/scoring.py)                                                         | Document ranking and scoring                                      |
| [src/backend/literev/libs/extract_minor_major.py](src/backend/literev/libs/extract_minor_major.py)                                 | French legal text section classification                          |
| [src/backend/literev_core/preprocessing.py](src/backend/literev_core/preprocessing.py)                                             | Shared text normalization pipeline                                |
| [src/backend/config/settings/](src/backend/config/settings/)                                                                       | All Django settings modules                                       |
| [src/backend/config/celery.py](src/backend/config/celery.py)                                                                       | Celery app and task configuration                                 |
| [src/backend/literev/management/commands/embed_sections_to_es.py](src/backend/literev/management/commands/embed_sections_to_es.py) | Section index build (from a case-law index)                       |
| [src/frontend/vite.config.ts](src/frontend/vite.config.ts)                                                                         | Frontend build, incl. the asset manifest Django reads             |
| [.makim.yaml](.makim.yaml)                                                                                                         | All development and ops tasks                                     |
| [.sugar.yaml](.sugar.yaml)                                                                                                         | Docker Compose profiles                                           |
| [scripts/deploy_now.sh](scripts/deploy_now.sh)                                                                                     | One-command redeploy on the VM                                    |
| [scripts/check_import_boundaries.py](scripts/check_import_boundaries.py)                                                           | Forbids Django/app imports inside `libs/`                         |
| [scripts/render_frontend_coverage_summary.py](scripts/render_frontend_coverage_summary.py)                                         | Formats frontend Vitest coverage for CI                           |
| [pyproject.toml](pyproject.toml)                                                                                                   | Dependencies and tool configuration                               |
| [docs/contributing.md](docs/contributing.md)                                                                                       | Full developer setup guide                                        |
