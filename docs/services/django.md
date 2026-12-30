# Django Service

The Django service is the application-facing layer of `literev-legal`. It owns
HTTP handling, persistence, Celery integration, and all settings-backed wiring.

## Responsibilities

Keep these concerns in `src/backend/`:

- Django models, ORM queries, migrations, and admin integration.
- Thin template views, the generic frontend entry view, and Django REST
  Framework endpoints.
- Celery tasks and workflow orchestration.
- Settings access and environment-backed configuration.
- App-only adapters that translate between Django models and framework-free
  contracts.

The `src/frontend/` folder powers every page, through a minimal Django
generic template (`generic.html`) and React Router: the public landing page
`/`, the account pages (below), the authenticated `/dossiers/` (every
dossier: research and corpus analyses), `/dossiers/new/` (a new dossier),
`/dossiers/<id>/` (a dossier, `?tab=` its open tab),
`/decision/<source>/<record_key>/` (research assistant and case-law viewer, see
[legal-research](../legal-research.md) and
[frontend-question-first](../frontend-question-first.md)),
`/statute/<act>/<article>/` (a statute article, its commentaries and the
decisions applying it; `<path:act>`, since a Geneva act may hold a slash),
`/coverage/` (each
court's decisions and dates, and the statute index), and the corpus workflow:
`/search/` (the expert keyword search, which starts a project), `/project/<id>/`,
`/project/<id>/selection/<refinement_id>/` (iteration, page and sort order in
the query string: `?iteration=<id>&page=<n>&sort=<order>`), `/project/<id>/ask/`
and `/project/<id>/ask/<rag_id>/` (questions over the selection), and
`/document/<id>/` (`?answer=<project_document_rag_id>` highlights the passages
one answer cited). `src/frontend/src/lib/routes.ts` lists these paths and
`literev/urls.py` serves the same ones (URL names `home`, `login-page`,
`signup-page`, `password-reset-page`, `password-reset-key-page`,
`confirm-email-page`, `account-page`, `dossiers-page`, `new-dossier-page`,
`dossier-page`, `decision-page`, `coverage-page`, `new-project-page`,
`project-page`, `selection-page`, `ask-page`, `ask-detail-page`,
`document-page`); the URLs the API returns (`build_selection_url`,
`reverse(...)`; project creation's `urls.dossiers` and the overview's
`redirect_url` while a project collects documents point at `/dossiers/`) use
them. Signed-in users land on `/dossiers/`: `LOGIN_REDIRECT_URL` points there
and the home route redirects authenticated visitors to it. The pages of before
the dossiers redirect (302, `views_public.py`, query string kept):
`/research/` to `/dossiers/`, or to `/dossiers/new/` when it carries `?q=`;
`/research/<id>/` to `/dossiers/<id>/`; `/running/` and `/projects/` to
`/dossiers/` (URL names `legacy-research`, `legacy-research-detail`,
`legacy-running`, `legacy-projects`). Shared layout chrome and navbar behavior live in React.
`head.html` sets the favicon and applies the saved `literev-theme` choice (else
the system preference) before the first paint. No Bootstrap, Font Awesome or
`static/css/main.css` is left: `generic.html` styles its missing-bundle notice
inline. The fonts (Inter and Lora, self-hosted through `@fontsource-variable`)
and the favicon (`src/frontend/public/static/favicon.svg`) are part of the Vite
build and served at `/static/`. The LiteRev gold lives on as the Tailwind
`primary` tokens in `src/frontend/src/index.css`. `generic.html` and
`head.html` are the only Django templates left.

### Account pages

The account pages are React pages on django-allauth's headless API
(`allauth.headless`, `HEADLESS_ONLY = True`, mounted at `/_allauth/`; the
browser client lives at `/_allauth/browser/v1/`, `api.authBase` in the
bootstrap context). allauth serves no HTML page. The API runs on the session
cookie and the CSRF token of the React shell, like the rest of the API, and
`src/frontend/src/api/auth.ts` is its client. See
[ADR 0003](../adr/0003-account-pages-in-react.md).

| Page                                   | Who                | What                                                                                                                                                  |
| -------------------------------------- | ------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| `/accounts/login/?next=`               | anyone             | e-mail or username and password, then the authenticator code (or a recovery code) when the account has one; opens `next` (a path of this site) after |
| `/accounts/signup/`                    | anyone             | sign-up with the `SIGNUP_SECRET_CODE` (`literev/signup_forms.py`); says sign-up is closed while it is unset                                                                       |
| `/legal/terms/`, `/legal/privacy/`     | public             | terms of sale and privacy notice ([billing.md](../billing.md#terms-and-privacy-notice))                       |
| `/billing/`                            | signed in          | researches left, offers and invoices of a paying user ([billing.md](../billing.md))                                                                                             |
| `/accounts/password/reset/`            | anyone             | asks for a reset link by e-mail (same answer whether or not the address has an account)                                                               |
| `/accounts/password/reset/key/<key>/`  | anyone             | the e-mailed reset link: checks the key, sets the new password                                                                                        |
| `/accounts/confirm-email/<key>/`       | anyone             | the e-mailed confirmation link: confirms the address on a click (not on opening the link)                                                             |
| `/accounts/`                           | signed in          | e-mail addresses (add, confirm, make primary, remove), password, two-factor authentication (QR code, recovery codes, turn off)                       |

`LOGIN_URL` is `/accounts/login/`, so `AuthenticatedFrontendView` and the
Django admin (`secure_admin_login`) send signed-out visitors there with
`?next=`. `HEADLESS_FRONTEND_URLS` makes the links allauth e-mails point at the
React pages. Setting up or turning off two-factor authentication, and showing or
renewing recovery codes, needs the password typed again within the last five
minutes (allauth answers 401 with a `reauthenticate` flow; the account page asks
for the password and retries). Two-factor authentication cannot be set up
while an e-mail address of the account is unconfirmed (409). Users created
outside allauth (`createsuperuser`, the admin) have `User.email` only; their
address is recorded as an `EmailAddress` at sign-in, unconfirmed
(`literev/libs/account_emails.py`). Signing out is
`DELETE /_allauth/browser/v1/auth/session` from the account menu.

## App-Layer Structure

```text
src/backend/literev/
  libs/          app-local Django-aware helper modules (for example `libs/search.py`, `libs/project_listing.py`, `libs/project_overview.py`, `libs/table_selection.py`, `libs/research/`)
  api/           DRF endpoints and serializers (for example `api/search.py`, `api/project_lists.py`, `api/project_overview.py`, `api/table_selection.py`, `api/research.py`)
  templatetags/  Django template tags for frontend asset resolution
  views_public.py generic frontend shell entry views
  tasks.py       Celery tasks
```

The reusable logic lives in standalone folders under repo-root `libs/`, while
Django-specific helper modules stay under `src/backend/literev/libs/`. Every
OpenAI chat call of the app takes its model from the settings (`CHAT_MODEL`, or
`RESEARCH_LLM_MODEL` for the research assistant) and the options that model
accepts from `libs/openai_chat.py` (`max_completion_tokens` with reasoning
headroom, `temperature` or `reasoning_effort`); the framework-free libraries
that call a model (`lr_query.convert_nl_to_boolean`, `lr_legal.openai_llm_call`)
take those options from their caller as `request_options`, and
`libs/rag_classes.OpenAIChatGen` replaces rago's `OpenAIGen`, which sends
`max_tokens` and `temperature` to every model. An unknown
`CHAT_REASONING_EFFORT` or `RESEARCH_LLM_REASONING_EFFORT` stops the app at
start-up (`LiterevConfig.ready`). Django entrypoints rely on the installed
environment to resolve those libraries, rather than mutating `sys.path` at
startup. Frontend asset resolution now happens through
`literev.templatetags.frontend`, `views_public.py` only provides minimal
bootstrap context for the React app (`build_frontend_context`: `appVersion`,
`messages` — the pending Django messages as `{level, text}`, shown once as
toasts —, `user`, `auth.signupOpen`, the `api` endpoint map with allauth's
`authBase`, and `search.sources`), and
Django still enforces the primary login boundary through
`AuthenticatedFrontendView` while the React router mirrors that boundary for
in-app navigation. The search workflow exposes dedicated DRF endpoints under
`/api/project/search/` (including `search/sources/`: the source options with
each source's `documents`, `earliest_decision_date` and `latest_decision_date`
(dates from 1848 to today only, so a misdated decision does not set them; the
coverage page shows them), from one `msearch` cached
an hour in the default cache (Redis, shared by every process); the `msearch` times out after 1 s and a failure is remembered for a
minute, with `null` values; the source picker loads it lazily so no page render
waits on it), the running/historical workflow exposes dedicated DRF endpoints
under `/api/project/running/` (`running/<id>/restart/` starts an owned
unfinished project again from the start: a new project with the same search
replaces it, its id in the answer's `project_id`, `tasks.restart_pipeline`),
`/api/project/historical/`, and `/api/project/projects/<id>/`, the project overview/refinement workflow exposes
dedicated DRF endpoints under `/api/project/projects/<id>/overview/`,
`/filters/preview/`, `/refinements/`, `/clusters/<cluster_id>/summary/`,
`/ask-top-docs/` and `/neighbours/<document_id>/` (the eight decisions of the
project closest in meaning to one of them, `libs/themes.neighbours`) and
`/neighbours/<document_id>/outside/` (the eight decisions outside the project
closest to it: its cached embedding as the kNN query over the courts'
`<source>_sections`, `libs/themes.outside_neighbours`; `503` when it cannot
search), the
table-selection workspace exposes dedicated DRF endpoints
under `/api/project/tableselect/<project_id>/<refinement_id>/...` for state
loading, iteration changes, selection persistence, bulk actions, export, and RAG
hand-off (see « Selections » below), and the
RAG workspace uses `/api/project/rag/<project_id>/context/`,
`/api/project-rags-by-project/<project_id>/`, and
`/api/project/project-documents-rag/?project_rag=<id>` for status and answers.
The document page consumes `/api/project/documents/<id>/`, or, for one answer,
`/api/project/documents/rag/<answer_id>/highlighted/`, whose `highlighted_text`
is the escaped raw text with the sentences the answer cited (the section
pipeline's facts and subsumption context, else the generic pipeline's verbatim
citation) in `<mark>`. The table-selection state describes the refinement's
criteria as `filters: {groups: [[{label, value, hint?}]], excluded: [...]}` (any
group matches, all criteria within one; the excluded criteria are removed).

**Selections.** A refinement and its iterations are their user's own: another
user of a shared project gets `404`. A user has one open selection per project,
the rows of `TableChoice`: a working copy of one iteration
(`TableChoice.iteration`, unique per user, project and decision). The iteration
keeps every verdict (`checked_documents_ids`, `refused_documents_ids`, « non »;
the others are undecided). Each request first opens the iteration it names
(`table_choice.open_selection`; one that no longer exists opens the refinement's
last one), under a lock on the user, then saves its verdicts there: two tabs
never write to each other's selection. The rows' `id`, and the ids sent back as
`selected_documents`, `deselected_documents` and `maybe_documents`, are decision
ids (`Document`). Pages sorted by date break ties by decision and put undated
decisions last. « Interroger les meilleures décisions » opens rows without an
iteration. The CSV export (UTF-8 with a byte order mark, for Excel) holds the
caller's ticked decisions only. « Itérer » runs as the Celery task
`task_iterate_selection`; it answers `409`, the verdicts sent being saved, when
the project is not finished or prepares another iteration (`can_iterate` in the
state), and a project whose task was lost stops showing "being prepared" once
its cache marker expires, 30 minutes.

**Refinement filters** (`libs/select_functions.py`): `filter-union-<n>` groups
(a decision meets every criterion of one group; a criterion nothing meets keeps
nothing) and `filter-exclude`. Values are plain texts found anywhere in the
decision's field, never patterns; `Keyword` searches the decision's text. A year
is `YYYY` or `YYYY-YYYY`, spaces allowed; anything else, like filters of another
shape, answers `400` under `filters`. The decisions are those on the map, or all
of them when the project has none (its themes failed).

**Source of a project's decision.** `Document.chamber` holds the importer's
collection (`acjc`, `ata` in the three Geneva chambers, the source key
elsewhere); the map and the neighbours answer the source key
(`sources.collection_source`, from `lr_search`'s `GENEVA_COLLECTIONS`), which
the search results and the decision page use.

RAG runs follow these rules, kept in `libs/rag_runs.py`:

- `POST /api/project-rags-by-project/<project_id>/` takes `query` and
  `documents_ids`. It answers 400 unless the question is non-empty and at most
  4,096 characters long and every id is a document of that project
  (duplicates are dropped), so a run never reads another project's documents.
- A completed run that asked the same question (case, spacing and trailing
  punctuation ignored) of the same documents is returned with 200 instead of
  running again, unless one of its model calls failed: a document answered
  `Error generating response`, or a summary marked `"incomplete": true`
  (`rag_runs.run_is_incomplete`). A failed call is never cached
  (`rag_pdf`): the next run asks the model again. A document's cached answer
  is keyed on the question, the document and the answering model
  (`CHAT_MODEL`, or the Hactar model), its cached classification on a digest
  of its text and `CHAT_MODEL` (never on the ES `id`, which decisions of two
  sources can share).
- A project runs one question at a time: while a run is neither `completed` nor
  `failed`, a new question answers 409 with `active_rag_id` and the page opens
  that run. A run still in progress `RAG_ACTIVE_RUN_MAX_AGE_S` (6 hours) after
  it was created is taken to have lost its worker and is marked `failed` on the
  next status read or question.
- The run's Celery task is queued under the id `project-rag-<id>` once the row
  is committed; when the broker refuses it, the run is marked `failed` at
  once, so it does not block the project's next question. Deleting a run
  (`DELETE /api/project/rag/<project_id>/<rag_id>/`) revokes that task, so a
  queued run never starts; a running one stops at its next database write (the
  pipeline saves the run with `force_update`, so a deleted run is never
  re-created) and the task ends quietly.
- A run records who asked it (`ProjectRAG.user`). Only that user or the
  project's owner may delete it (`libs/rag_workspace.can_delete_rag`; anyone
  else gets 404): a viewer of a shared dossier (ADR 0011) or a user of a corpus
  project deletes their own questions, never another user's. Each `history`
  entry of the RAG context carries `can_delete`, and the « Interroger » panel
  offers deletion only on those.

`/api/project/project-rags/` and `/api/project/project-documents-rag/` are
read-only and list only the runs and answers of the user's own projects and of
the shared corpus projects.

The endpoints that call a language model inside the request are limited per
user and hour (`libs/rate_limits.py`, a cache counter; `429` past it):
`research/intake/` (30), `search/convert-query/` (60, `CONVERT_PER_HOUR`) and
`projects/<id>/clusters/<cluster_id>/summary/` (120,
`CLUSTER_SUMMARY_PER_HOUR`; a theme that has a summary already is returned
without a model call and is not counted).

`POST /api/project/search/convert-query/` turns a question in plain language
into a Boolean query for the search page. It takes `natural_language_query` and
`selected_indices` (the selected source keys, required and validated like the
search itself) and answers `{"query": ..., "languages": [...]}`. The languages
are those of the selected sources (`SourceInfo.languages` in `libs/sources.py`:
French for the Geneva chambers and the Romandie cantons, German and/or Italian
per canton, all three for federal courts, French for `echr`); the search page
lists them under the query and warns when sources added later need another one.
The model (`CHAT_MODEL` in OpenAI JSON mode, or `HACTAR_BOOLEAN_QUERY_MODEL`
with `USE_HACTAR_LLM_FOR_BOOLEAN_QUERY`) returns 2 to 4 concept groups with
terms per language (`lr_query.concepts`), and `lr_query.build_boolean_query`
writes the query deterministically: AND between concepts, OR within one,
multi-word terms and references quoted, several terms written as one (« divorce,
séparation », « prison OR geôle ») split, wildcard terms (which the search
cannot run) and duplicates dropped, a concept left without a term dropped, the
result checked by the parser. A reply that yields no usable query answers `502`
with the reason; an unreachable model answers `502` too. The user can still edit
the query before searching.

A project collects at most `PROJECT_MAX_DOCUMENTS` decisions (10,000; a staff
corpus project of a whole source has no limit): the search preview answers
`can_continue: false` with `max_documents` above it, the analysis API refuses
the query (409), both answer `503` naming the source when Elasticsearch cannot
count one (never an empty or partial count), and `tasks.back_get_documents` stops collecting there. The
decisions are read one scroll page at a time
(`ElasticSearchCollector.iter_document_pages`) and each page is saved in one
insert before the next is read.

A project keeps one document per decision. The collection tasks
(`tasks.back_get_documents` and `tasks.back_get_update_documents`) save each
index's documents through `libs/project_documents.ProjectDocuments`, which
remembers each document's identity (`lr_legal.identity_keys` over
`decision_type` and `procedure_type`, with the source's canton and level); once
every index is saved, `finish()` deletes from the project the poorer copies of
a decision two sources hold (the Geneva ATAS in `chambre_administrative` and
`ge_cj_014`), keeping the document with most of HTML, summary, descriptors,
provisions, outcome, language and date, and writes the Elasticsearch scores of
the rest. The indexes are not changed. See
[Duplicates across sources](../federal-court-integration.md#duplicates-across-sources).

## Project Clusters

The clustering task (`task_clustering.back_clustering_documents`) stores each
cluster's 30 TF-IDF keywords in `Cluster.topic`, then describes the cluster with
`libs.nlp.nlp_topic_description`: one LLM call writes a short `label` (3–6
words) and a 4–6 sentence `summary`, returned as JSON (OpenAI JSON mode, or
Ollama's `format: "json"` on Hactar). A second, earlier call turns the keywords
into the search query that picks one passage from each of the cluster's ten most
representative decisions. The prompts and the lenient reply parser live in
`lr_clustering.description`: it accepts keys translated into the description's
language (`titre`/`résumé`, `Titel`/`Zusammenfassung`…), drops a label cut off
by the token limit, and keeps a reply that is not JSON whole as the summary with
no label. A failed description leaves both empty without stopping the task.

- **Hactar**: the calls go to `{HACTAR_BASE_URL}/ollama/api/chat`, like the
  research assistant, with `temperature`, `num_predict` and a `num_ctx` sized
  from the prompt under `options` (Open WebUI's `/api/chat/completions` drops
  top-level sampling parameters for Ollama models), and time out after
  `RESEARCH_LLM_TIMEOUT_S`.

- **Language**: the label and summary are written in the dominant language of
  the cluster's representative decisions (`Document.language` from the source
  feed, else detected from the text; French when unknown). The documents'
  language is the one the code knows reliably: the keywords shown next to the
  label come from the same texts, project RAG answers follow the decision's
  language, and the UI has no per-user language yet.
- **Courts**: the prompts name the project's sources from the registry
  (`libs/sources.py`), e.g. "Chambre Penale (canton of GE)" or "Tribunal fédéral
  (Bundesgericht) (Swiss federal court)", instead of assuming Geneva.
- **API**: each overview `cluster_summaries` item carries `label` (empty for
  clusters described before labels existed), `keywords` (the first ten),
  `topic_label` (`label`, else `keywords`: what the card shows as its title) and
  `topic` (all keywords: the colour and filter key).
  `POST .../clusters/<cluster_id>/summary/` writes both summary and label (a
  reply without a label keeps the existing one) and answers 503 when the LLM
  gives no summary; a cluster that has a summary is returned as it is.
- **Where labels show**: the project page cards (keywords as secondary text),
  the Topic filter options and chips (the option value keeps the keywords, which
  the filter matches on and saved refinements store), the table-selection topic
  badge (keywords as secondary text under it), the cluster-map hover (plots
  drawn after this change) and the CSV export (`topic_label`, the last column,
  so the older columns keep their positions).

## Legal Research Assistant

The research assistant ([legal-research.md](../legal-research.md)) is wired into
Django by:

- `models.LegalResearch`: one research job per row (`user`, `question`, `title`,
  `parent` for follow-ups, `status` pending/running/completed/failed, `stage`,
  `progress`, `message`, `error`, `options` with the requested `sources` and
  `languages`, `preview` with the engine's latest partial results while it runs,
  `result` with the memo JSON, `created_at`, `updated_at`), newest first,
  indexed on `(user, created_at)`.
- `models.ResearchFeedback`: the owner's feedback on a memo (`rating` 1/-1 or
  null, `comment`, `not_relevant` memo decision ids), one per research and user.
- `api/research.py`: the REST endpoints (thin views); `api/decisions.py`: the
  decision viewer's « Cited by » and history endpoints.
- `libs/research/`: everything else. `case_law.py` implements
  `CaseLawSearchPort` over the per-source indexes and the decision lookup
  (`level_searches` gives the sub-searches one query sends),
  `gold_probe.py` probes those sub-searches for one decision, read-only, for
  `scripts/diagnose_gold.py` (is the decision indexed, which searches match it
  and at what rank, which clause excludes it: language filter, most terms),
  `similar.py` implements `SimilarCaseLawPort` (the dense leg, behind
  `RESEARCH_DENSE_ENABLED`) with kNN over the `<source>_sections` indexes,
  `decision_links.py` finds the decisions and statute articles a decision's text
  cites (the `links` of the decision object), `cited_by.py` finds the decisions
  citing one (citation forms, passages, treatment, signals) with the query
  bodies of `lr_search.citing`, `llm.py` implements `LLMPort` (OpenAI JSON mode
  or Hactar), `statutes.py` builds the `StatutePort` over `FEDLEX_INDEX` and
  `RSGE_INDEX` (`literev/libs/commentaries.py` the `DoctrinePort` over
  `COMMENTARY_INDEX`, not used by the engine yet),
  `runner.py` is the body of the `run_legal_research` Celery task (progress and
  preview writes), `service.py` validates, creates, lists (filtered,
  accent-insensitive), reruns and deletes research, `feedback.py` reads, saves
  and exports feedback, `report.py` renders the Word memo (the note or the full
  dossier), `report_pdf.py` converts it to PDF with LibreOffice (`soffice`
  headless, a fresh profile and directory per call, stopped after 60 seconds,
  one at a time per container: `MAX_CONVERSIONS` slot files locked with
  `flock`, a further request refused at once), and `access_log.py` records who accessed which research and purges what is
  past retention.
- `models.ResearchAccessLog`: one row per access, never the question: who acted
  (`user`, empty for the system, and `username`, kept when the account is
  deleted), whose research it was (`owner_user_id`, `owner_username`, plain
  values that outlive the account), `research_id` (kept when the research is
  deleted; empty for `list`), `action` and `created_at`. Read-only in the Django
  admin (Literev > Research access log: filter by action and date, search by
  user name, owner or research id); no API serves it.
- The Django admin's Legal research pages are read-only. The list shows id,
  user, status, stage and date, never the question; opening a research there is
  logged as a `view` by the staff user (with the owner), like a read through the
  API. Deleting one, or a user account with its research, is logged by the
  deletion signal below.

| Method | Path                                                                | Behaviour                                                                                                                                                                          |
| ------ | ------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| POST   | `/api/project/research/`                                            | `201` with the research object (`pending`) and queues the job; `400` on validation errors; `429` above the per-user limit                                                          |
| POST   | `/api/project/research/intake/`                                     | `{"questions": [{"question", "why"}]}`: three to five key facts to ask before the research (one synchronous model call, `libs/research/intake.py`, nothing stored); `400` on an invalid question, `429` after 30 an hour, `502` when the model gives no usable questions |
| GET    | `/api/project/research/`                                            | a page (`?before=<id>`, `?page_size=` ≤ 100, `?q=`) of the user's research summaries, newest first, with `next` and `active`; `400` on bad parameters                              |
| GET    | `/api/project/research/<id>/`                                       | the research object (`preview` only while running)                                                                                                                                 |
| DELETE | `/api/project/research/<id>/`                                       | `204`; a running job stops at its next progress update                                                                                                                             |
| POST   | `/api/project/research/<id>/rerun/`                                 | `201` with a new research (same question, options, parent and facts; a body `read` / `exclude` sets the lawyer's selection); `409` while the original is active; `429` like creation                                                             |
| GET    | `/api/project/research/<id>/analysis/`                              | `{"analysis": …}`: the research's corpus analysis (`libs/research/analysis.py`, ADR 0008), `null` until one is started                                                               |
| POST   | `/api/project/research/<id>/analysis/`                              | starts it (`201`) or returns the one there is (`200`): a project linked to the research collects the decisions found by `record_key`, or with `keywords` (the keyword search payload, ADR 0009) runs that Boolean query, then the project pipeline; `replace: true` deletes the analysis there is first; `409` when the research is not completed, found under 2 decisions, or the query matches none or more than `PROJECT_MAX_DOCUMENTS` |
| GET    | `/api/project/research/<id>/feedback/`                              | the user's feedback object (empty when none); `409` until the research is completed                                                                                                |
| PUT    | `/api/project/research/<id>/feedback/`                              | replaces the feedback; `400` for an unknown rating, a comment over 2,000 characters or ids not in the memo's case law                                                              |
| GET    | `/api/project/research/<id>/report.docx/?mode=`                     | the memo as a Word file: `?mode=note` (the default, the note) or `?mode=full` (the full dossier, file name ending `-dossier-complet`); `400` for another mode, `409` until the research is completed |
| GET    | `/api/project/research/<id>/report.pdf/?mode=`                      | the same memo as PDF (the Word file converted by LibreOffice); `400` and `409` as above, `503` when the converter is missing, fails or takes over 60 seconds, and `503` with `Retry-After: 10` when a conversion already runs |
| GET    | `/api/project/decisions/<source>/<path:record_key>/`                | the decision object (metadata, full text, the `sections` offsets of its parts and its `links`); `404` for unregistered sources and missing decisions, `503` when ES is unreachable |
| GET    | `/api/project/decisions/lookup/?q=`                                 | the decisions a typed reference names (« ATF 143 IV 339 », « 6b 1160/2022 », « CAPH/38/2022 »), at most 5, for the search box: `{"results": [{source, record_key, citation, court, decision_date, title}]}`, empty when nothing matches; `503` when ES is unreachable |
| GET    | `/api/project/decisions/<source>/<path:record_key>/cited-by/?page=` | the decisions citing it, 20 per page (one `msearch`); `400` for a page outside 1–50, `404` as above, `503` when ES is unreachable                                                  |
| GET    | `/api/project/decisions/<source>/<path:record_key>/history/`        | its subsequent history (appeal rulings) and how many decisions cite it (one `msearch`); `404` as above, `503` when ES is unreachable                                               |
| GET    | `/api/project/statutes/<act>/<article>/cited-by/?lang=&page=`       | « Décisions qui appliquent cet article »: the decisions citing the article, 20 per page, with their outcome (one `msearch`); `?count=1` counts only; counts and pages cached an hour; `400` for a `lang` other than fr/de/it or a page outside 1–50, `404` for an article not in the statute index or a Geneva article, `503` when ES is unreachable |
| GET    | `/api/project/statutes/coverage/`                                   | the statute indexes' acts, articles and build date, federal (`statutes`), Geneva (`geneva_statutes`) and per canton (`cantonal_statutes`), and the commentaries indexed (`commentaries`), for the coverage page, each `null` when its index is missing, cached a day and counted again when `import_fedlex`, `import_silgeneve`, `import_cantonal_statutes` or `import_commentaries` ends |

Rules the endpoints enforce:

- A research is visible to its creator only; another user's research answers
  `404`, like a missing one. The decision and statute endpoints only need a
  login.
- The decision object and each citing decision carry an `outcome` (admitted,
  partly admitted, dismissed, inadmissible, moot) read at request time from
  the decision's operative part (`lr_legal.decision_outcome`), else from the
  court's own `result` label; `null` when neither says it.
- `question` is 10 to 2,000 characters (control characters removed, whitespace
  collapsed; DRF rejects NUL); `sources` must be registered keys from
  `libs/sources.py` (at most 200) and `languages` a subset of `fr`, `de`, `it`
  (at most 10 entries); both are optional, empty meaning all, and an error names
  at most five unknown values; `parent` must be one of the user's completed
  research.
- At most `RESEARCH_MAX_RUNNING_PER_USER` pending or running jobs per user and
  `RESEARCH_MAX_RUNNING_GLOBAL` across all users (`429` with a message saying
  which); the user's limit is kept below the global one when that one is 2 or
  more (`service.user_research_limit`: with the defaults, 3), so one user
  never holds every slot; creation is serialised by a PostgreSQL advisory lock
  while counting, so concurrent requests cannot exceed either limit.
- Every read first marks the user's pending or running rows failed when they
  have not been updated for `RESEARCH_TIME_LIMIT_S` plus 10 minutes, with one
  message for a job no worker picked up and another for a job whose worker died
  (see [celery.md](celery.md#legal-research-task)). When nothing is stale this
  costs one `SELECT`; nothing is written.
- Each access is logged with one `record_access(user, research_id, action)` call
  in the view, after the action succeeded: `create` (POST), `list` (GET list,
  which returns the titles and questions), `view` (GET detail), `export` (each
  `report.docx` or `report.pdf` download, either mode) and, from the memo stream, `feedback` and `rerun`.
  Repeated `list` or `view` reads by the same user (and research) within 10
  minutes count once, because the page polls while a job runs and refetches on
  focus. Requests answered `404` (another user's research) are not logged.
- Every deletion of a research is logged by a `pre_delete` signal on
  `LegalResearch` (`access_log.log_research_deletion`, connected in
  `LiterevConfig.ready`), whatever deletes it: the API, the admin, deleting the
  owner's account (cascade), the retention purge or a shell. The entry is
  written in the deletion's transaction, so a failed deletion leaves none. The
  actor is the request's user, set by `access_log.AccessLogActorMiddleware`
  (after `AuthenticationMiddleware`), or the one given to
  `access_log.deleting_as()`; the API delete view names its user explicitly, and
  the purge runs as `deleting_as(None, "purge")`. Outside a request (shell,
  cron) the actor is empty. Deletions load only the primary key and owner, never
  the question and memo. `record_access` refuses `delete` and `purge`, so no
  path logs a deletion twice.
- Everything the app writes to a research row or to the Word file goes through
  `libs/text_cleaning.py`, which removes the characters PostgreSQL or XML reject
  (NUL, other C0 controls, lone surrogates, U+FFFE/U+FFFF; `NaN` and infinities
  become `null`).

Case-law search runs one sub-search per court level (federal, cantonal,
international) in a single `msearch` and interleaves the results by rank, so
every level is represented; a missing index is skipped. Each sub-search runs as
`dfs_query_then_fetch`, so BM25 uses term statistics gathered across all the
indexes of the level: otherwise the small `atf` index, where the words of a
query on its subject are common, scores its leading decisions below those of the
larger `bundesgericht` index. Every sub-search of a query carries the same
`preference` (`lr-` and a hash of the query, `search_preference`), so a query is
served by the same shard copies on every run and ranks its decisions the same
way each time. Sub-searches the cluster rejects for load
(HTTP 429) are retried; when every sub-search fails, the search raises, so an
outage is never reported as "no case law". A partial failure (one level failing,
or failed shards) keeps the healthy results and is added to the memo's
`verification.warnings`. Languages are a preference: decisions in a requested
language are boosted, and only decisions tagged with another known language
(`de`, `fr`, `it`, `en`) are excluded, because upstream language tags are
unreliable or missing. A hit's `passages` are the highlighted matches in the
full text, or nothing (never the opening of the decision). With
`RERANK_ENABLED`, each level is reranked by the cross-encoder (failing open to
the BM25 order). The practice levels (`administrative`: governments and
administrative authorities; `arbitration`: the sports tribunals) have their own
sub-searches; their decisions come after the `size` court decisions, at most a
quarter of `size` more, so they never take a court decision's place.

## Management Commands

Management commands still live in `src/backend/literev/management/commands/`.
Use them through Django directly or through `makim` when a task already exists.
`makim django.collectstatic` now uses the same approach as the main `literev`
repository and runs `reactjs.install` plus `reactjs.build` before Django
collects static files.

```bash
python src/backend/manage.py <command>
makim django.migrate
makim django.makemigrations --check
```

`import_entscheidsuche` imports court decisions from entscheidsuche.ch into the
index of each registered court or authority (`--source`, `--canton`, `--level`
`federal` / `cantonal` / `administrative` / `arbitration`, `--all`, with
`--language`, `--query`, `--from-date`, `--to-date`, `--limit`,
`--max-failures`, `--delay`, `--recreate-index`, `--migrate-concrete-index`,
`--dry-run`); its makim wrapper is `makim federal.import`. See
[federal-court-integration.md](../federal-court-integration.md).

`update_entscheidsuche` (`makim federal.update`, weekly) keeps the imported
sources current (same selection as `import_entscheidsuche`, one of `--source`,
`--canton`, `--level`, `--all` required; the Geneva chambers are refused). Per
source it reads by scrape date from `--since`, by default the source's
high-water mark less `--overlap-days` (14). The mark (`scraped_through` in the
index mapping's `_meta`, `lr_entscheidsuche_update`) is seeded once from the
index's newest real `scraped_at` and then moved only by runs from the default
start or earlier, never back, so neither a later `--since`, nor `--limit`, nor
an import moves it, nor a listing that ends before the count entscheidsuche
gave (which fails the source). Records a run could not write (rejected, or
listed but not returned) are kept by id with their scrape date (`retries`) and
read again by id by the next runs, never by widening the window; after three
more failing runs they are given up (named with the `--since` that lists them
again, kept in `given_up`, no longer counted nor read, unless scraped again
since or indexed whole meanwhile); beyond 100 in one run the others hold the
listing back by date (a floor, `dropped_since` / `dropped_decided_since`) until
a run from it reads them all; a read by id that ends short fails the source
without counting a failed run against its records; `--forget-retries` (with
`--dry-run`) clears the retries, the given-up list and the floor. Every run that
writes takes an exclusive, non-blocking `flock` on
`$LITEREV_CACHE_DIR/locks/update_entscheidsuche.lock` and exits non-zero,
naming the lock file and its holder, while another run holds it (a dry run
reads without it); each save also re-reads `_meta` and keeps the entries the
run did not touch. The first run on a
deployment is `update_entscheidsuche --all --since 2023-01-01`, a baseline
(about 1.5 hours, mostly the originals of the texts the imports left cut); a
source records `baseline_completed` only when its baseline run finished, and
the summary names the sources without one. `reindex_case_law` and
`import_entscheidsuche --recreate-index` carry this state into the new index (a
partial rebuild starts without it), a whole-court import that wrote every
record records the baseline, and an import into a source's index keeps the
documents it had rejected in `retries`. Records decided
since the newest decision held (less the overlap) are listed too, for the
placeholder scrape date `2023-01-01`, which never counts as a scrape date. It
lists ids, scrape and decision dates only (1,000 per request), looks them up in
the index (a partial answer fails the source), and fetches by id
(`--batch-size`, 100) only the new records, those indexed `truncated` whose
original is due (every 28 days, three tries in all: `full_text_attempts`,
`full_text_attempted`) and, with `--refresh-rescraped`, those scraped again,
never writing a cut text over a full one; it writes them with `map_hit` under
`record_key` through the alias with `require_alias` (lifting a write block), so
a rebuild during the run fails the source instead of creating an index, oldest
scraped first, and moves the mark only at the end, so an interrupted run
resumes. A source without an index is skipped, never created. One pace
(`--delay`, 0.5 s) spaces every request of the run; three sources failing
upstream in a row stop it. It prints a line per source (new, updated, skipped
without text, full texts, failed, not returned) and a summary with the number
of requests, and exits non-zero when failed sources, short listings or reads,
rejected documents and records not returned exceed `--max-failures` (0; given-up
records are not counted). `--limit` and `--dry-run`
(per-source counts of what would be read) preview it; the machinery is in
`libs/entscheidsuche_update.py`, shared with `update_geneva_chambers`. See
[federal-court-integration.md](../federal-court-integration.md#keeping-the-sources-current-managepy-update_entscheidsuche).

`import_fedlex` imports the current consolidated text of the federal acts of the
`lr_fedlex` catalogue (the curated acts and every act in force listed in the
catalogue file `settings.FEDLEX_CATALOGUE_PATH`) into the statute index (the alias
`settings.FEDLEX_INDEX`), one document per article and language; `--acts`,
`--languages`, `--index` and `--dry-run` narrow or preview it. A run skips the
versions already indexed whole (`--force` re-imports them), so an interrupted
run resumes when started again; a failed act never stops it, and a run over the
whole catalogue prunes the acts that left it (at most `--max-pruned`, default
25). `--stale` imports only what is missing, incomplete or expired, and the
acts Fedlex has a newer version of. `--recreate` rebuilds the whole catalogue
into a new index and swaps the alias when every curated act imported, at most
`--max-failures` percent of the imports failed, the mapping is current and the
new index holds at least 90% of the served acts and articles
(`--allow-shrink` overrides that); `--recreate --resume` continues a rebuild
that stopped, and a lock in the new index's `_meta` keeps two rebuilds from
running at once (`makim django.import-fedlex`). An act and language Fedlex
publishes no Akoma Ntoso version of (confirmed by a second SPARQL query that
answered; a failed query is a failure) is "not published", not a failure: the
summary counts it apart with a few examples, the index's mapping records it
(`_meta.lr_fedlex_unpublished`) and `--stale` does not ask again until Fedlex
has a newer version of the act; a curated act must be published. A
whole-catalogue run exits non-zero only when more than `--max-failures` percent
of the act/language pairs it considered failed (with `--stale`, those up to
date included; the pairs not published left out) or a curated act failed, and
lists
the failures either way; an `--acts` run fails on any failure. `fedlex_status` lists
the indexed versions that expired or expire within `--days` and exits non-zero
when one expired, an act is missing or incomplete, or the index holds acts that
left the catalogue (`makim django.fedlex-status`), for a scheduled re-import;
the pairs recorded as not published are counted as such, not as missing.
`build_fedlex_catalogue` (`makim django.build-fedlex-catalogue`, run in the app
container) lists the acts in force from Fedlex (`--on`, `--fine`, `--min-acts`,
`--output`) and replaces the catalogue file atomically; nothing is written when
a query fails, fewer than `--min-acts` acts are listed, or the list looks
partial (an SR prefix without rows, a curated act missing, 10% fewer acts than
the file it replaces) unless `--force`. Running processes read the new file
within 30 seconds, and keep the catalogue they read when it becomes unusable.
`fedlex_status` and `import_fedlex` first print the catalogue in use (file, act
count, reference date, SHA-256), and fail when the file is unusable (a
whole-catalogue import also refuses to start while it is missing). The statute
API `GET /api/project/statutes/<act>/<article>/?lang=fr` serves one article
from that index, `…/cited-by/?lang=fr&page=1` the decisions applying it
(`libs/research/statute_cited_by.py`), and `GET /api/project/statutes/coverage/`
the size of the index (`libs/coverage.py`). See [statutes.md](../statutes.md).

`import_silgeneve` imports the Geneva acts in force from silgeneve.ch (one HTML
page per act, the official rsGE: no structured format exists) into the Geneva
statute index (the alias `settings.RSGE_INDEX`, default `rsge_articles`, same
mapping as the federal one), one document per article: the acts of the Geneva
catalogue (`lr_fedlex.GENEVA_ACTS`) and every act the index already holds, or
the acts given with `--acts` (rsGE numbers or abbreviations). Pages are asked
one at a time, `--delay` seconds apart (default 2). Articles no longer in an act
are deleted unless the page is older than the indexed version or would remove
more than a few percent of the act; `--recreate` fills a new index and swaps the
alias only when every act imported; `--remove` deletes acts; `--dry-run` parses
only. A failed act never stops the run and makes it exit non-zero; the coverage
page's Geneva count is computed again as it ends. Run weekly
(`makim django.import-silgeneve`). The statute API serves a Geneva article by
its rsGE number or its abbreviation with the canton (`E 5 10`, `LPA/GE`), with
`canton` `GE`; its `cited-by/` answers 404. See
[statutes.md](../statutes.md#geneva-statutes-silgeneve).

`import_cantonal_statutes` imports the acts in force of the cantons other than
Geneva (`lr_fedlex.CANTONAL_SOURCES`: the 19 on LexWork, Vaud's BLV,
Neuchâtel's RSN, Ticino's RL, Zurich's LS and Jura's RSJU, the last two as PDF)
into the cantonal statute index (the alias `settings.CANTONAL_INDEX`, default
`cantonal_articles`, same mapping as the federal one), one document per article
and language: every canton, or those of `--cantons`, every act in force with a
text, or the numbers of `--acts` (one canton). Requests are made one
at a time, `--delay` seconds apart (default 1). Acts a canton no longer lists in
force are deleted; `--recreate`, `--remove` (`BE 161.1`) and `--dry-run` work as
for `import_silgeneve`. Run weekly (`makim django.import-cantonal-statutes`, about five
hours). The statute API serves such an article by its number or its
abbreviation with the canton (`BE 161.1`, `LOJM/BE`), with its `canton`. See
[statutes.md](../statutes.md#statutes-of-the-other-cantons).

`export_research_feedback` writes the lawyers' feedback on research memos as
JSON lines (question, memo provisions and decisions with the ones flagged as not
relevant, rating, comment) to standard output or `--output`, optionally
`--since YYYY-MM-DD`, for reviewers growing `scripts/research_gold_set.json`. No
account is named, but the question and the comment are copied verbatim and may
hold client facts: treat the export as confidential.

`import_commentaries` (`makim django.import-commentaries`) imports the
commentaries of Onlinekommentar.ch (legal doctrine, CC BY 4.0) into
`settings.COMMENTARY_INDEX` (`libs/commentaries.py` over `libs/lr-commentary`):
every run lists the commentaries in German, French, Italian and English, copies
from the served index the versions it holds with the same date
(`--no-reuse` fetches everything again), fetches the others one request every
1.5 s (`--min-interval`), maps each work to the SR number of the statute
catalogue, fills a new index and swaps the alias, unless Elasticsearch refused
a paragraph, more than `--max-failed` (0.02) of the versions failed or the new
index holds fewer paragraphs than `--min-ratio` (0.9) of the served one.
`--dry-run` (with `--limit N`) fetches and parses without writing. The log lists
the unmapped acts. The statute article API adds the commentaries on the article
(`commentaries`, empty when the index is unavailable); see
[../doctrine.md](../doctrine.md).

`import_echr` (`makim echr.import`) imports European Court of Human Rights
judgments, decisions and Commission reports from HUDOC into the `echr` index:
by default every Swiss case; with `--scope leading` also the Court's leading
case law against every State (`--count-only` prints HUDOC's counts first,
`--skip-existing` resumes, also written `--skip-existing true`; `--since-days N`
reads the documents dated in the last N days, for the weekly cron
`--since-days 45 --skip-existing true`, beside a monthly
`--scope leading --skip-existing true`). A failing document or search does not stop the
run; the command exits with an error at the end when a document or a search
failed, when documents HUDOC lists were not read, or as soon as HUDOC keeps
refusing requests. The search preview reports
`unsupported_language_documents` (English matches the project pipeline
discards); see [../echr-integration.md](../echr-integration.md).

`build_citation_graph` (`--index`, `--output`, `--limit`) scans case-law indexes
and writes the citation graph as JSON: edges with their treatment, in-degrees
and the `treated_negatively` set. It reads `document_text`, or
`raw_document_text` in older indexes; see
[../adverse-authority.md](../adverse-authority.md).

`reindex_case_law` (`makim django.reindex-case-law`) rebuilds case-law indexes
created before the case-law text analyzer (`--source a,b` or `--all`,
`--migrate-concrete-index` for the Geneva chambers and `echr`, `--force`,
`--dry-run`, which also lists the sources that need the flag): it copies each
index inside Elasticsearch into a new version with
`lr_search.case_law_index_body` (its `_meta` carrying over the state of
`update_entscheidsuche`), checks that the alias is unchanged and the
document count, and swaps the alias; on a failure or Ctrl-C it cancels the copy
task before deleting the new index. See
[elasticsearch.md](elasticsearch.md#case-law-text-analyzer).

`embed_sections_to_es` (`makim django.embed-sections`) writes a source's section
chunks and their vectors through the alias `<source>_sections`, creating a
version `<source>_sections-<timestamp>` behind it with the compact section
mapping (the vector indexed, not in `_source`). `--recreate` deletes the
index(es) behind the alias by name and starts a new version; it refuses an alias
that names an index which is not one of its versions. `reindex_sections`
(`makim django.reindex-sections`) compacts the section indexes built before
that mapping: same options as `reindex_case_law`, the same copy, checks and swap,
plus a vector check before the swap and a force merge after it, into one segment
per shard by default. `--max-segments N` merges into at most N per shard (only
the smallest segments are rewritten: cheaper, but the others keep their recovery
source; 10 for the indexes above about 500,000 chunks on a 15 GB host) and
`--no-merge` skips the merge; running the command again later (off-hours)
merges what is left. A compact index with more segments per shard than the merge
leaves is only merged. Its `--dry-run` prints each index's size, the merge and
its cost (for a compact index, the chunks and bytes it rewrites), the disk used
during and after, and the watermarks. See
[../hybrid-retrieval.md](../hybrid-retrieval.md#choosing-the-merge).

`import_geneva_export <export> [--chamber a,b] [--min-ratio 0.95] [--migrate-concrete-index] [--dry-run]`
(`makim django.import-geneva-export`) rebuilds the Geneva chamber sources from
the court's JSON-lines export: it routes each record to its chamber by
collection, bulk-loads new versions with the case-law mapping and swaps the
aliases only when every chamber loaded completely and kept at least
`--min-ratio` of its decisions. See
[elasticsearch.md](elasticsearch.md#rebuilding-the-geneva-chambers) and
[../geneva-corpus.md](../geneva-corpus.md).

`update_geneva_chambers [--chamber a,b] [--since YYYY-MM-DD] [--overlap-days 14] [--limit N] [--dry-run]`
(`makim django.update-geneva`, weekly) adds to the Geneva chambers the Cour de
justice decisions published on entscheidsuche.ch since the export
(`libs/geneva_update.GENEVA_FEEDS`: nine entscheidsuche chambers, each with the
export's collection). It reads each chamber by scrape date from `--since`
(default: the newest `scraped_at` of the records it wrote, before the first run
the chamber's newest decision, less `--overlap-days`), oldest scraped first, so
undated and late-published decisions are read too; skips a decision the chamber
holds already (same decision number, else same case number on the same date in
the same court's series, else the same entscheidsuche record), writes again a
record it wrote with a cut text or another decision number, fetches the full
text of truncated records, and writes the rest in the chamber's document shape
through its alias, lifting the write block for the writing only. `--dry-run`
prints, per entscheidsuche chamber, what is present (and in which collection),
what would be added or refreshed and how many lack a decision number. `--batch-size`, `--delay`,
`--max-failures` and `--source-url` work as in `import_entscheidsuche`. Its
scrape-date query, start date and writing are the helpers of
`libs/entscheidsuche_update.py`, shared with `update_entscheidsuche`. See
[../geneva-corpus.md](../geneva-corpus.md#keeping-the-chambers-current-from-entscheidsuchech).

### Research retention

`purge_research` (`makim django.purge-research`) deletes the research created
more than `RESEARCH_RETENTION_DAYS` days ago (follow-ups are deleted on their
own age; a newer follow-up of a deleted research keeps its memo and loses its
`parent`) and the access-log entries older than
`RESEARCH_ACCESS_LOG_RETENTION_DAYS` (default 730). Unset or `0` keeps
everything. Each purged research leaves a `purge` entry (user empty, owner kept)
in the access log, written by the deletion signal. Research are deleted in
batches of 500, loading only their id and owner, each batch in its own
transaction that skips rows another process has locked, and expired log entries
in one statement; the command is idempotent, so it is safe to run daily from
cron or to interrupt. `--dry-run` only counts. A running job whose row is purged
stops at its next progress update, as after a delete.

### Other commands

The corpus, clustering and evaluation helpers below predate the research
assistant; most are run through a `makim django.*` task.

- `rag_section_status`: which sources have a usable `<source>_sections` index
  (section RAG) and which fall back to the generic RAG pipeline (see
  [hybrid-retrieval.md](../hybrid-retrieval.md)).
- `ensure_language_models`: downloads the optional German and Italian spaCy
  models used by the multilingual preprocessing.
- `process_corpus`: starts the processing of every decision of an index over a
  date range (a corpus project; `makim elasticsearch.process-documents`).
- `fill_order_cluster`: fills the display order of existing clusters
  (`makim django.fill-order-clusters`).
- `count_tokens`: token statistics of a project's decisions
  (`makim django.count-tokens`).
- `cache_embeddings`: builds and caches the FAISS index of the decision
  embeddings (`makim django.cache-embeddings`, see [celery.md](celery.md)).
- `faithfulness_metrics`: benchmarks the faithfulness scores of stored RAG
  answers with one or more models, with the time per decision
  (`makim django.faithfulness-benchmark`).
- `count_documents_chambre`: counts the decisions of an index per chamber
  (`makim django.get-count-chambers`).
- `extract_mineur_majeur`, `prepare_input`, `classify_document_sentences` and
  `prepare_classified_documents`: the minor/major classification of a chamber's
  decisions into JSON files and the documents prepared for embedding from them
  (`makim django.extract-chunks`, `django.prepare-input`,
  `django.classify-documents`, `django.prepare-structured-documents`).

The pre-commit hook `docs-consistency` (`scripts/check_docs_consistency.py`)
fails when a command of `management/commands/` is not named on this page, when
a variable the settings read is missing from
[configuration.md](configuration.md) or `.env.tpl`, or when a doc names a
`makim` task `.makim.yaml` does not define.

## Test Commands

Use the split test suites that match the new architecture:

```bash
makim tests.app
makim tests.reactjs
makim tests.lib --lib lr-query
makim tests.libs-all
makim tests.import-boundaries
```

Guidance:

- Use `tests.app` when the change touches Django models, app-local helpers under
  `src/backend/literev/libs/`, views, serializers, permissions, or Celery tasks.
- Use `tests.reactjs` when the change touches browser-side code under
  `src/frontend/`; it now pre-runs `reactjs.install` plus `reactjs.build`, then
  generates frontend coverage output under `src/frontend/coverage/` while
  executing the unit suite.
- Use `tests.lib --lib <name>` with the kebab-case library directory name (for
  example `lr-query`) for framework-free package changes under `libs/lr-*/src`
  and `libs/lr-*/tests`; the task now records per-library coverage for the PR
  summary comment.
- Run `tests.import-boundaries` whenever moving logic between `src/backend/` and
  `libs/`.

## CI Layout

The main GitHub Actions workflow now mirrors the architecture:

- `linter`: repo-wide formatting, linting, and static analysis.
- `import_boundaries`: ensures `libs/` stays free of Django imports.
- `lib_tests`: matrix job over changed `lr-*` libraries on pull requests.
- `app_tests`: Django regression suite when app-side code or shared tooling
  changes.

`lib_tests` and `app_tests` start a disposable single-node Elasticsearch
(service `elasticsearch`, security off) and point `TEST_ES_URL` and
`ES_HOST_URL` at it, so the tests that need a real cluster run; the workflow
holds no credential of a real cluster and no real OpenAI key (no test calls a
model). Both suites fail under 35% coverage (`--cov-fail-under`), and the app
suite lists its skipped tests (`-rs`).
- `coverage_report`: sticky pull-request comment that aggregates the app and
  per-library coverage summaries, even when one of the test jobs fails, and
  includes run metadata so reruns visibly refresh the same comment.

On pushes to `main`, the workflow runs the full regression set across all
libraries plus the app suite.
