# Architecture Overview

## What The System Does

`literev-legal` helps users search, normalize, cluster, refine, and question
Swiss legal decisions (federal, cantonal and European Court of Human Rights) and
federal statutes. The repository now has a split application layout:
`src/backend/` contains the Django application, while `src/frontend/` contains
the React single-page app. Every page is a React route: the public landing page
`/`, the account pages under `/accounts/` (on django-allauth's headless API, see
[ADR 0003](adr/0003-account-pages-in-react.md)), the dossiers (`/dossiers/`,
`/dossiers/new/`, `/dossiers/<id>/`, see
[ADR 0007](adr/0007-dossier-single-object.md)), the case-law viewer
(`/decision/<source>/<record_key>/`), the statute page
(`/statute/<act>/<article>/`), `/coverage/` and the corpus review workflow
(`/dossiers/corpus/<id>/`, `/project/<id>/`,
`/project/<id>/selection/<refinement_id>/`, `/project/<id>/ask/[<rag_id>/]`,
`/document/<id>/`). `src/frontend/src/lib/routes.ts` lists these paths and
`src/backend/literev/urls.py` serves the same ones through a minimal Django
generic template, so a reload or a shared link opens the page. The pages share a
React-owned navbar, shell, and client-side auth guard that mirrors Django login
boundaries. The interface is in French by default, or German, Italian or
English, chosen in the browser (`src/frontend/src/i18n/`, see
[ADR 0004](adr/0004-interface-languages.md)). Django renders only that shell,
and the core reusable algorithms live in standalone libraries under repo-root
`libs/` so they can be tested without importing Django.

## Source Roots

```text
src/
  backend/
    config/                  Django bootstrapping, settings, ASGI/WSGI/Celery
    literev/                 Django app: models, views, API, tasks
      libs/                  app-local Django-aware helper modules
    literev_core/            compatibility wrappers during the extraction cutover
    static/                  Django static assets plus shared styling/images for the frontend app
  frontend/
    package.json             React application metadata and scripts
    public/                  React build-time public assets
    src/                     React routes, pages, components, and browser-side libs

libs/
  lr-contracts/
    pyproject.toml        standalone library metadata
    src/lr_contracts/     shared dataclasses and protocols
    tests/                package-local unit tests
  lr-query/
    pyproject.toml        standalone library metadata
    src/lr_query/         Boolean query parsing and Elasticsearch DSL generation
    tests/                package-local unit tests
  lr-search/
    pyproject.toml        standalone library metadata
    src/lr_search/        Elasticsearch collection and metadata extraction
    tests/                package-local unit tests
  lr-preprocessing/
    pyproject.toml        standalone library metadata
    src/lr_preprocessing/ preprocessing helpers and package data
    tests/                package-local unit tests
  lr-clustering/
    pyproject.toml        standalone library metadata
    src/lr_clustering/    semantic themes (language centring, PaCMAP, HDBSCAN);
                          theme title/summary prompts and reply parsing
    tests/                package-local unit tests
  lr-refinement/
    pyproject.toml        standalone library metadata
    src/lr_refinement/    sorting, highlighting, and topic shaping helpers
    tests/                package-local unit tests
  lr-rag/
    pyproject.toml        standalone library metadata
    src/lr_rag/           framework-free RAG payload and chunking helpers
    tests/                package-local unit tests
  lr-legal/
    pyproject.toml        standalone library metadata
    src/lr_legal/         legal sentence splitting and extraction, decision structure (facts/reasoning/operative)
    tests/                package-local unit tests
  lr-research/
    pyproject.toml        standalone library metadata
    src/lr_research/      legal research engine: plan, retrieve, read, write, verify
    tests/                package-local unit tests (fake ports, no network)
  lr-fedlex/
    pyproject.toml        standalone library metadata
    src/lr_fedlex/        Fedlex statutes: catalogue (curated + a catalogue file), client, act
                          inventory, parser, citations, statute store; Geneva statutes
                          (rsGE catalogue, silgeneve.ch client and parser, Geneva store)
    tests/                package-local unit tests on trimmed real Fedlex files
  lr-commentary/
    pyproject.toml        standalone library metadata
    src/lr_commentary/    Onlinekommentar.ch doctrine: polite API client, title and margin-
                          paragraph parsers, language versions, SR mapping, index, store
    tests/                package-local unit tests on trimmed real API responses
```

The repository relies on the installed Python environment to expose both the
Django app package and the extracted libraries (directory/distribution names
like `lr-legal`, import packages like `lr_legal`); the entrypoints do not mutate
`sys.path` at runtime.

## Dependency Direction

The intended dependency graph is one-way:

```text
src/frontend (React Router pages)
        |
        v
   REST / browser calls
        |
        v
src/backend/config + src/backend/literev
        |
        v
     libs/lr-*
```

Rules:

- Code under `libs/` must not import Django, DRF, Celery,
  `django.conf.settings`, or modules from `src/backend/literev/`.
- Django-aware, app-local helper logic belongs in `src/backend/literev/libs/`.
- Reusable framework-free code belongs in repo-root `libs/lr-*`.
- A lib may depend on another lib, never the other way round: `lr-research` uses
  `lr-fedlex` for statute citations (`lr_fedlex.references` is the only citation
  grammar; the engine adds a thin layer for English forms and full act names),
  and `lr-commentary` uses `lr-fedlex` to map a commentary's act abbreviations
  to SR numbers.
- Compatibility wrappers may still exist in legacy modules during the cutover,
  but they should delegate into repo-root `libs/` rather than hosting new shared
  logic.

The import-boundary check in `tests/import_boundaries/` enforces this rule in
CI.

## Runtime Architecture

```text
Browser / API client
        |
        +--> generic Django template mounting React for the paths of `routes.ts`: `/`, `/dossiers/`, `/dossiers/new/`, `/dossiers/<id>/`, `/decision/<source>/<record_key>/`, `/statute/<act>/<article>/`, `/coverage/`, `/search/`, `/project/<id>/`, `/project/<id>/selection/<refinement_id>/`, `/project/<id>/ask/[<rag_id>/]` and `/document/<id>/`
        +--> bootstrap context (`views_public.build_frontend_context`): app version, pending Django messages (shown once as toasts), user, sign-in/sign-out/account-security links, API endpoint map, case-law sources
        +--> React-owned shared shell handles migrated-route navigation collapse, layout chrome, and client-side login redirects for authenticated route groups
        |
        v
Django views + DRF endpoints
        |
        v
App-local helpers under `literev/libs`
        |
        v
Pure libraries under libs/lr-*
        |
        +--> Elasticsearch
        +--> PostgreSQL via Django ORM and app helpers
        +--> Redis / Celery workers
        +--> OpenAI / Hactar / Ollama backends
        +--> RAG file caches (LITEREV_CACHE_DIR)
```

## End-to-End Data Flow

### 1. Query and Collection

```text
User query
  -> the dossier's « Jurisprudence » keyword analysis (ADR 0009) calls `/api/project/search/convert-query/` and `/preview/`, then `/api/project/research/<id>/analysis/`
  -> `literev.libs.search` parses/validates Boolean syntax and counts Elasticsearch hits
  -> lr_search builds Elasticsearch requests and extracts metadata
  -> Django app helpers persist Document rows, one per decision held by two sources (`literev.libs.project_documents`, `lr_legal.decision_identity`)

Project monitoring
  -> React `/running/` and `/projects/` pages call `/api/project/running/`, `/api/project/historical/`, and project lifecycle action endpoints
  -> `literev.libs.project_listing` shapes progress, filtering, sorting, and lifecycle actions for project lists

Project overview and refinement
  -> React `/project/<id>/` calls `/api/project/projects/<id>/overview/`, `/filters/preview/`, `/refinements/`, `/clusters/<cluster_id>/summary/`, and `/ask-top-docs/`
  -> `literev.libs.project_overview` shapes project details, filter configuration, refinement lifecycle actions, and cluster summary generation

Table selection workspace
  -> React `/project/<id>/selection/<refinement_id>/?iteration=&page=&sort=` calls `/api/project/tableselect/<project_id>/<refinement_id>/state/`, `/selection/`, `/iterations/<iteration_id>/activate/`, `/iterate/`, `/reset/`, `/check-all/`, `/export/`, and `/ask-selected/`
  -> React `/document/<id>/` calls `/api/project/documents/<id>/`; with `?answer=<project_document_rag_id>` it calls `/api/project/documents/rag/<answer_id>/highlighted/` and shows the sentences that answer cited in `<mark>`
  -> `literev.libs.table_selection` shapes iteration resolution, pagination, sorting, the refinement criteria (as label/value pairs), and the page URLs (`build_selection_url`) while `literev.libs.table_choice` keeps the low-level refinement state transitions
```

### 2. Preprocessing

```text
Document.raw_document_text
  -> lr_preprocessing language detection and cleanup
  -> Django app helpers update prepared/preprocessed fields
```

### 3. Clustering

```text
Decisions of a project (a keyword search, or the decisions a research found:
started on its own when the memo is stored)
  -> libs/themes.py embeds each decision (HYBRID_EMBED_ENGINE; one vector per
     decision cached 90 days in the Django cache; TF-IDF + SVD if embedding fails)
  -> lr_clustering.semantic_themes: each language's mean vector taken out, so a
     theme is a meaning and not a language; PaCMAP 2D for the map and 8D for
     HDBSCAN; noise attached to the nearest theme, themes largest first
  -> Django app stores Cluster (class TF-IDF keywords) and ClusterElement rows
  -> one LLM call per theme (in parallel) writes its title and summary, in the
     memo's language, else its decisions', told the other themes' keywords so
     its title sets it apart (lr_clustering.description prompts,
     libs/nlp.py calls)
  -> the React theme map draws the points (libs/themes.theme_map)
```

### 4. Refinement

```text
Selected documents
  -> lr_refinement highlights keywords, sorts by scores, shapes topic metadata
  -> Django app manages iterations, table-choice state, and persistence
```

### 5. RAG and Legal Extraction

```text
Question + selected corpus
  -> React `/project/<id>/ask/[<rag_id>/]` calls `/api/project-rags-by-project/<id>/` (create/status), `/api/project/rag/<id>/context/`, `/api/project/project-documents-rag/?project_rag=<rag_id>` and the Word export `/api/project/rag/<id>/<rag_id>/report.docx/`
  -> lr_rag prepares framework-free chunks, payload shaping, and cache keys
  -> lr_legal handles legal-domain sentence splitting and major/minor logic
  -> Django app coordinates model calls, persistence, and result presentation
```

### 6. Legal Research Assistant

```text
Lawyer's question (one sentence, or with the answers to the key questions
  lr_research.key_questions asked first: POST research/intake/)
  -> lr_research plans issues, legal bases and searches (LLM port)
  -> lr_research resolves statutes (federal, and Geneva for a Geneva forum) and
     searches case law (statute / case-law ports)
  -> lr_research reads the best decisions, writes the memo, verifies every citation
     (partial results of checked material published along the way: on_snapshot)
  -> Django app adapts the ports, runs the Celery task, stores the preview and
     the memo (LegalResearch), serves them and the owner's feedback (ResearchFeedback);
     a user the owner shares their dossiers with (DossierShare) sees them too
  -> every create / list / view / export / feedback / rerun is recorded in
     ResearchAccessLog, and every deletion (API, admin, account deletion, purge)
     by a signal
  -> purge_research (cron) deletes research (with its feedback) and access logs
     past retention
```

See [legal-research.md](legal-research.md) and `libs/lr-research/README.md`.
What leaves the server (the LLM provider, an optional reranker) and what never
does (Sentry, logs) is listed in
[legal-research.md](legal-research.md#confidentiality).

Doctrine: `import_commentaries` (weekly) rebuilds the commentary index from
Onlinekommentar.ch (`lr_commentary`: list, fetch new or changed versions, split
into margin paragraphs, map to SR numbers, alias swap); the statute article API
adds the commentaries on the article and the coverage page counts them (see
[doctrine.md](doctrine.md)). The engine's use of doctrine (`[D#]`) is designed
in [legal-research.md](legal-research.md#doctrine-d).

The decision viewer reads one document and, at request time, the links of its
text (`lr_legal` citation spans resolved in one search, `lr_fedlex` statute
references, Geneva acts in a Geneva decision) and the decisions citing it («
Cited by »: the query bodies of `lr_search.citing` in one `msearch` over every
case-law index, passages classified by `lr_legal.classify_treatment`). Nothing
is precomputed: a re-import is immediately visible.

## Testing and CI

The test split now mirrors the architecture:

- `libs/lr-*/tests/`: framework-free unit suites colocated with each extracted
  library.
- `src/backend/literev/tests/`: Django integration tests for views, tasks,
  models, and adapters.
- `tests/import_boundaries/`: enforcement that `libs/` stays Django-free.

The main GitHub Actions workflow now detects which `lr-*` library directories
changed, runs only the affected lib suites plus the boundary checks on pull
requests, and runs the full app suite when Django-side code or shared tooling
changes.
