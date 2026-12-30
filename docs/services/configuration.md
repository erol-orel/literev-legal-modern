# Configuration & Environment

All runtime configuration is driven through environment variables and Django
settings modules. The repository also uses standalone libraries under `libs/`
and now splits application code between `src/backend/` and `src/frontend/`, so
part of the configuration story is making sure the Django app and each `lr-*`
package are installed together in the active environment.

## Installed Packages

The project uses standalone library folders under `libs/` in addition to the
split application roots under `src/`.

- `./scripts/install-prod.sh` and `./scripts/install-dev.sh` install the root
  package in editable mode.
- The root `pyproject.toml` lists every `lr-*` package and resolves it from the
  local `libs/` workspace.
- `setuptools` packages the Django app from `src/backend/`.
- Each library keeps its own `pyproject.toml` and `src/<package>/` layout, so
  the app environment installs them as real packages instead of bundling them
  into the root wheel.
- `src/frontend/` is a React scaffold and is managed separately with npm-based
  tasks.
- Tooling is configured to understand the Django app root and every library root
  through `pyproject.toml`.

That means the following imports are all valid in the configured environment:

```python
from lr_query import process_search_query_elasticsearch
from lr_search import ElasticSearchCollector
from literev.libs.collectors import ElasticSearchCollector
```

## Settings Modules

Select the active settings module with `DJANGO_SETTINGS_MODULE`:

| Module | Value                  | Use case                                      |
| ------ | ---------------------- | --------------------------------------------- |
| base   | `config.settings.base` | shared settings inherited by all environments |
| dev    | `config.settings.dev`  | local development                             |
| test   | `config.settings.test` | pytest and CI                                 |
| prod   | `config.settings.prod` | production deployment                         |

Typical local value:

```bash
DJANGO_SETTINGS_MODULE=config.settings.dev
```

## High-Value Environment Variables

### Core Django

| Variable                 | Description                         |
| ------------------------ | ----------------------------------- |
| `DJANGO_SECRET_KEY`      | Django secret key                   |
| `DEBUG`                  | enable or disable Django debug mode |
| `ALLOWED_HOSTS`          | comma-separated allowed hosts       |
| `DJANGO_SETTINGS_MODULE` | active settings module              |

### PostgreSQL and Redis

| Variable                                                                              | Description                                                                                                                                    |
| ------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------- |
| `POSTGRES_HOST`, `POSTGRES_PORT`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD` | primary database connection (`POSTGRES_DB` / `USER` / `PASSWORD`: the admin account)                                                           |
| `POSTGRES_DB_LITEREV`, `POSTGRES_USER_LITEREV`, `POSTGRES_PASSWORD_LITEREV`           | the app's own database, user and password (default `literev`)                                                                                  |
| `REDIS_HOST`, `REDIS_PORT`, `REDIS_DB`, `REDIS_USERNAME`, `REDIS_PASSWORD`            | Celery broker and the default Django cache (allauth rate limits, the coverage page, an article's citing decisions; key prefix `literev-cache`) |
| `CELERY_BROKER_URL`, `CELERY_RESULT_BACKEND`                                          | override the broker and result backend built from `REDIS_*` (the test settings use in-memory ones); not in `.env.tpl`                          |
| `REDIS_URL`                                                                           | Redis URL of `config.celery.get_redis_client` (the test fixtures), else built from `REDIS_*`; not in `.env.tpl`                                |

### Elasticsearch

| Variable       | Description                                                                                             |
| -------------- | ------------------------------------------------------------------------------------------------------- |
| `ES_HOST_URL`  | Elasticsearch base URL                                                                                  |
| `ES_USERNAME`  | Elasticsearch username                                                                                  |
| `ES_PASSWORD`  | Elasticsearch password                                                                                  |
| `ES_SSL_CERTS` | verify the cluster's TLS certificate (an `https` URL): `true` or `false` (default), parsed as a boolean |

| Variable                     | Default | Description                                                                                                         |
| ---------------------------- | ------- | ------------------------------------------------------------------------------------------------------------------- |
| `ENTSCHEIDSUCHE_CONTACT_URL` | empty   | contact URL added to the `import_entscheidsuche` User-Agent (`literev-legal-importer/1.0 (+<url>)`) for long crawls |

### LLM and RAG

| Variable                           | Description                                                                                            |
| ---------------------------------- | ------------------------------------------------------------------------------------------------------ |
| `OPENAI_API_KEY`                   | OpenAI access key                                                                                      |
| `USE_HACTAR_LLM`                   | switch to the Hactar-compatible backend                                                                |
| `USE_HACTAR_LLM_FOR_BOOLEAN_QUERY` | natural-language → boolean conversion on Hactar (`HACTAR_BOOLEAN_QUERY_MODEL`) instead of `CHAT_MODEL` |
| `HACTAR_API_KEY`                   | Hactar authentication key                                                                              |
| `HACTAR_BASE_URL`                  | Hactar service base URL                                                                                |
| `HACTAR_VERIFY_SSL`                | verify Hactar's TLS certificate (default `false`)                                                      |
| `HACTAR_BOOLEAN_QUERY_MODEL`       | Hactar model of the boolean conversion (default `mistral-small3.1:24b`)                                |
| `HACTAR_EMBED_MODEL`               | Hactar embedding model (default `mxbai-embed-large:latest`), see `HYBRID_EMBED_ENGINE`                 |
| `LITEREV_CACHE_DIR`                | cache directory for retrieval/generation artifacts                                                     |

### OpenAI Chat Models

Every OpenAI chat call takes its model from these settings and its
model-dependent options from `literev.libs.openai_chat`; empty values fall back
to the defaults.

| Variable                            | Default                    | Description                                                                                                                                                                                                                                |
| ----------------------------------- | -------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `CHAT_MODEL`                        | `gpt-6.1-terra`            | chat model of the project workflow: RAG answers and summaries, cluster labels, natural-language → boolean conversion, minor/major extraction, faithfulness scoring (the research assistant has `RESEARCH_LLM_MODEL`)                       |
| `CHAT_REASONING_EFFORT`             | `low`                      | reasoning effort of `CHAT_MODEL`: `none`, `low`, `medium`, `high`, `xhigh` or `max`; sent only to reasoning models, `none` only to those that accept it (otherwise the model's default effort); an unknown value stops the app at start-up |
| `OPENAI_TEMPERATURE_MODEL_PREFIXES` | `gpt-4,gpt-3.5,chatgpt-4o` | comma-separated name prefixes of the models that take `temperature` and no `reasoning_effort`; every other model, a newer one included, is treated as a reasoning model and gets no `temperature`                                          |

Each request caps its output with `max_completion_tokens` (never `max_tokens`,
which the gpt-5 and later models reject). That cap also counts a reasoning
model's reasoning tokens, so a reasoning model gets a reasoning headroom on top
of the visible output the call needs: 8,192 tokens at `low`, 16,384 at `medium`
or the model's default effort, 32,768 at `high`, 65,536 at `xhigh` and `max`,
none at `none`, within the 128,000-token output limit. The research port also
sizes each request's timeout to that headroom.

### Reranking

Cross-encoder reranking of the BM25 candidates; see
[reranking.md](../reranking.md). If the reranker fails, the BM25 order is kept.

| Variable             | Default                      | Description                                                                                                        |
| -------------------- | ---------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `RERANK_ENABLED`     | off                          | turn on cross-encoder reranking of the BM25 candidates                                                             |
| `RERANKER_PROVIDER`  | `local`                      | `cohere` calls the Cohere Rerank API; any other value calls the TEI-style `POST /rerank` service at `RERANKER_URL` |
| `RERANKER_URL`       | `http://literev-reranker:80` | base URL of the TEI-style reranker, local or remote                                                                |
| `RERANKER_MODEL`     | `rerank-multilingual-v3.0`   | Cohere rerank model (Cohere provider only)                                                                         |
| `COHERE_API_KEY`     | empty                        | Cohere API key (Cohere provider only)                                                                              |
| `RERANK_TOP_K`       | `50`                         | how many BM25 candidates are reranked                                                                              |
| `RERANK_MAX_CHARS`   | `2000`                       | characters of each decision sent to the cross-encoder                                                              |
| `RERANKER_TIMEOUT_S` | `20`                         | reranker request timeout, in seconds                                                                               |

### Hybrid Section Retrieval

Section RAG retrieval from the Elasticsearch `<source>_sections` indexes; see
[hybrid-retrieval.md](../hybrid-retrieval.md).

| Variable                   | Default  | Description                                                                                                                                         |
| -------------------------- | -------- | --------------------------------------------------------------------------------------------------------------------------------------------------- |
| `HYBRID_EMBED_ENGINE`      | `openai` | embedding engine (`openai` or `hactar`) used both to build the section indexes and to embed queries; must match the engine the index was built with |
| `HYBRID_TOP_K_PER_SECTION` | `8`      | chunks kept per section for each decision                                                                                                           |
| `HYBRID_SEARCH_SIZE`       | `40`     | kNN hits retrieved per decision before grouping them by section                                                                                     |

### Federal Statutes

Statute index built by `manage.py import_fedlex`, over the catalogue of acts
`manage.py build_fedlex_catalogue` lists from Fedlex, and the Geneva statute
index built by `manage.py import_silgeneve`; see [statutes.md](../statutes.md).

| Variable                | Default                                         | Description                                                                                                                                                                                                                                                                                                  |
| ----------------------- | ----------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `FEDLEX_INDEX`          | `fedlex_articles`                               | Elasticsearch alias of the index with one document per federal statute article and language (the documents live in `<alias>-<timestamp>`)                                                                                                                                                                    |
| `FEDLEX_CATALOGUE_PATH` | `$LITEREV_CACHE_DIR/fedlex/catalogue_acts.json` | Catalogue of the federal acts in force: written by `build_fedlex_catalogue`, read by every process (again within 30 s of a change); the packaged placeholder (curated acts) is used while it does not exist. The cache volume is shared by web and Celery, so no `.env` change is needed                     |
| `RSGE_INDEX`            | `rsge_articles`                                 | Elasticsearch alias of the Geneva statute index, one document per article of the Geneva acts imported from silgeneve.ch by `manage.py import_silgeneve` (same mapping as `FEDLEX_INDEX`, documents in `<alias>-<timestamp>`); read beside it by the statute API and, for a Geneva forum, by the research job |
| `CANTONAL_INDEX`        | `cantonal_articles`                             | Elasticsearch alias of the cantonal statute index: the acts in force of the cantons other than Geneva (LexWork, VD, NE, TI, ZH, JU), imported by `manage.py import_cantonal_statutes`, one document per article and language, `sr` the canton and the act's number (`BE 161.1`; same mapping as `FEDLEX_INDEX`); read beside it by the statute API and, for a forum in one of these cantons, by the research job |

### Legal Doctrine

Commentary index built by `manage.py import_commentaries` from
Onlinekommentar.ch; see [doctrine.md](../doctrine.md).

| Variable           | Default                 | Description                                                                                                                                                                |
| ------------------ | ----------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `COMMENTARY_INDEX` | `commentary_paragraphs` | Elasticsearch alias of the index with one document per margin paragraph and language version of the commentaries (the documents live in `<alias>-<timestamp>`); empty-safe |

### Response Cache

Opt-in per-user cache for document-content payloads; see
[performance.md](../performance.md).

| Variable                 | Default | Description                                                                                                                   |
| ------------------------ | ------- | ----------------------------------------------------------------------------------------------------------------------------- |
| `RESPONSE_CACHE_ENABLED` | off     | cache document-content payloads per user in Redis (the `documents` cache alias); when off, that alias is a no-op `DummyCache` |
| `RESPONSE_CACHE_TTL`     | `300`   | cache entry lifetime, in seconds                                                                                              |

The on/off flags in these three tables are on when set to `1`, `true`, `yes` or
`on` (case-insensitive) and off otherwise. The numeric settings fall back to
their defaults when unset, empty or not a number, because the deployment renders
`.env` from `.env.tpl` and an unset variable arrives as an empty string.

### Legal Research Assistant

The research job (`run_legal_research`, see
[legal-research.md](../legal-research.md)). Like the settings above, the numeric
values fall back to their defaults when unset, empty or not a number.

| Variable                             | Default                | Description                                                                                                                                                                                                                                                |
| ------------------------------------ | ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `RESEARCH_LLM_MODEL`                 | `gpt-6.1-terra`        | OpenAI chat model of the research engine (called in JSON mode); independent of `CHAT_MODEL`                                                                                                                                                                |
| `RESEARCH_LLM_REASONING_EFFORT`      | empty (model default)  | reasoning effort of `RESEARCH_LLM_MODEL`, with the values and rules of `CHAT_REASONING_EFFORT`                                                                                                                                                             |
| `RESEARCH_HACTAR_MODEL`              | `mistral-small3.1:24b` | model used instead when `USE_HACTAR_LLM` routes generation to Hactar                                                                                                                                                                                       |
| `RESEARCH_HACTAR_MAX_CONTEXT`        | `131072`               | context window of that Hactar model, in tokens; each request asks for prompt plus output and fails clearly above it                                                                                                                                        |
| `RESEARCH_LLM_MAX_CONTEXT`           | `128000`               | context the engine may fill on the OpenAI route, in tokens; the writing brief is trimmed to fit it with the memo                                                                                                                                           |
| `RESEARCH_LLM_TIMEOUT_S`             | `240`                  | longest wait for one request's output, in seconds; reading the prompt adds its time, within the deadline; also the timeout of each Hactar cluster-description call                                                                                         |
| `RESEARCH_LLM_DEADLINE_S`            | `420`                  | budget of one LLM call including retries and backoff, kept to at most a third of `RESEARCH_TIME_LIMIT_S`                                                                                                                                                   |
| `RESEARCH_LLM_MAX_OUTPUT_TOKENS`     | `16384`                | cap on the visible output tokens the engine may request per call; a reasoning model gets its reasoning headroom on top                                                                                                                                     |
| `RESEARCH_MAX_DECISIONS`             | `12`                   | decisions read in depth per research                                                                                                                                                                                                                       |
| `RESEARCH_MAX_WORKERS`               | `8`                    | decisions read in parallel                                                                                                                                                                                                                                 |
| `RESEARCH_AFTER_READING_READS`       | `4`                    | decisions the search after reading reads at most, on top of `RESEARCH_MAX_DECISIONS`, for the issues no decision read is a source for (one more model call); `0` turns it off. It is skipped when less than 900 s of `RESEARCH_TIME_LIMIT_S` would be left |
| `RESEARCH_DENSE_ENABLED`             | `false`                | adds the dense leg: semantic searches over the selected sources' `<source>_sections` indexes, fused with the keyword searches by rank; its texts are embedded with `HYBRID_EMBED_ENGINE` (off with `USE_HACTAR_LLM` unless that engine is `hactar`)        |
| `RESEARCH_DENSE_K`                   | `50`                   | section chunks returned per semantic text and court level                                                                                                                                                                                                  |
| `RESEARCH_DENSE_NUM_CANDIDATES`      | `200`                  | kNN candidates per shard of each semantic search (at least `RESEARCH_DENSE_K`)                                                                                                                                                                             |
| `RESEARCH_MAX_RUNNING_PER_USER`      | `3`                    | pending or running research jobs per user, kept below `RESEARCH_MAX_RUNNING_GLOBAL` when that is 2 or more; `POST /api/project/research/` answers 429 above it                                                                                             |
| `RESEARCH_MAX_RUNNING_GLOBAL`        | `6`                    | pending or running research jobs across all users (429 above it); keep it below `CELERY_WORKER_CONCURRENCY`                                                                                                                                                |
| `RESEARCH_TIME_LIMIT_S`              | `1800`                 | wall-clock limit of one job, in seconds, enforced by the job at each progress report (any Celery pool)                                                                                                                                                     |
| `RESEARCH_RETENTION_DAYS`            | unset (keep forever)   | research created over this many days ago are deleted by `manage.py purge_research`; follow-ups by their own age                                                                                                                                            |
| `RESEARCH_ACCESS_LOG_RETENTION_DAYS` | `730`                  | research access-log entries older than this are deleted by `purge_research`; `0` keeps them forever                                                                                                                                                        |

The writing stage sizes the memo brief to `RESEARCH_HACTAR_MAX_CONTEXT` on
Hactar and to `RESEARCH_LLM_MAX_CONTEXT` on OpenAI. The OpenAI models accept
more (`gpt-4.1-mini` about 1M tokens); the 128,000 default already keeps every
detail of a full brief (28 statutes and 14 decisions take 25,000 to 40,000
tokens) and caps the input of one writing call at about 118,000 tokens. Lower it
for a model with a smaller window.

`RESEARCH_LLM_TIMEOUT_S` and `RESEARCH_LLM_DEADLINE_S` were sized for
`gpt-4.1-mini`, which does not reason. A reasoning model writes its reasoning
before the reply, so with `RESEARCH_LLM_MODEL` on a reasoning model watch for
"did not answer in time" failures and raise both (and `RESEARCH_TIME_LIMIT_S`)
if they appear.

The statute index names, `FEDLEX_INDEX` (default `fedlex_articles`) and
`RSGE_INDEX` (default `rsge_articles`), and the cantonal one,
`CANTONAL_INDEX` (default `cantonal_articles`), are read by the research job
too.

The access-log horizon is separate from the research retention on purpose: the
log shows who opened a research, so it outlives the research it refers to (a
deletion is itself logged). Two years covers the one-year minimum that art. 4
para. 5 OPDo sets where logging is required; have counsel confirm the period for
the firm, and whether that article also requires keeping the log separately from
the system that processes the data (today it sits in the same PostgreSQL
database). Nothing is deleted until `purge_research` runs (see
[django.md](django.md#research-retention)). A follow-up is not deleted with its
parent: each research is deleted on its own age, and a newer follow-up of a
deleted research keeps its memo and loses its `parent` link.

### Sign-in, Sessions and Error Reporting

| Variable                      | Default             | Description                                                                                                                            |
| ----------------------------- | ------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| `SIGNUP_SECRET_CODE`          | empty (sign-up off) | code a new user types to create an account; while it is unset or empty the sign-up page says sign-up is closed                         |
| `BILLING_ENABLED`             | empty (off)         | paid access: opens sign-up to everyone and bills users without a free code ([billing.md](../billing.md))                               |
| `BILLING_TEST_USERS`          | empty               | user names shown the payment pages while billing is off                                                                                |
| `BILLING_SINGLE_PRICE_CHF`    | `9`                 | price of one research (0 takes the offer off, like the next two)                                                                       |
| `BILLING_PACK_PRICE_CHF` / `BILLING_PACK_RESEARCHES` | `70` / `10` | price and size of the pack                                                                                               |
| `BILLING_MONTHLY_PRICE_CHF` / `BILLING_MONTHLY_RESEARCHES` | `79` / `30` | price and researches of the monthly subscription                                                                   |
| `BILLING_TRIAL_RESEARCHES`    | `2`                 | free researches of a new user without a code, once their e-mail address is confirmed                                                    |
| `BILLING_QUESTIONS_PER_RESEARCH` / `BILLING_QUESTION_MAX_DECISIONS` | `5` / `20` | questions to decisions each credit allows, and decisions one may read                                      |
| `BILLING_EXCLUDED_SOURCES`    | `echr`              | sources paying users cannot read; `none` for no exclusion                                                                              |
| `LEGAL_NAME` / `LEGAL_ADDRESS` | empty              | the seller named on `/legal/terms/` and `/legal/privacy/` (the address on one line); no real payment while one is missing              |
| `LEGAL_EMAIL` / `LEGAL_UID`   | `info@literev.com` / empty | contact address on these pages; the business number (UID), left out when empty                                                 |
| `STRIPE_SECRET_KEY` / `STRIPE_WEBHOOK_SECRET` | empty | Stripe's API key and webhook signing secret                                                                                            |
| `STRIPE_LIVE_MODE`            | empty (off)         | a live Stripe key (real money) is refused without it                                                                                    |
| `ALLAUTH_TRUSTED_PROXY_COUNT` | `1` (prod), `0`     | reverse proxies in front of gunicorn, so that sign-in limits count each visitor (see below); read by `config.settings.prod` only        |
| `SESSION_COOKIE_AGE`          | `28800` (8 hours)   | seconds a session lasts after its last save (sign-in or a change); it also ends when the browser closes                                |
| `EMAIL_HOST` / `EMAIL_PORT`   | `smtp.unige.ch`, 25 | SMTP relay (prod only); it must resolve from the server, or every sign-up and password reset answers 500                               |
| `EMAIL_HOST_USER`             | empty               | SMTP user, when the relay needs one                                                                                                    |
| `EMAIL_HOST_PASSWORD`         | empty               | SMTP password or app password                                                                                                          |
| `EMAIL_USE_TLS`               | `false`             | STARTTLS (`true` for port 587)                                                                                                         |
| `EMAIL_TIMEOUT`               | `10`                | seconds before an unreachable relay fails the request                                                                                  |
| `EMAIL_BACKEND`               | SMTP                | Django e-mail backend; `django.core.mail.backends.console.EmailBackend` logs e-mails instead of sending them                           |
| `DEFAULT_FROM_EMAIL`          | `noreply@unige.ch`  | sender of the account e-mails                                                                                                          |
| `SENTRY_DSN`                  | empty (Sentry off)  | Sentry project DSN, read by `config.settings.prod` only                                                                                |
| `SENTRY_TRACES_SAMPLE_RATE`   | `0.1`               | share of requests and tasks traced (0 to 1; empty or invalid uses the default)                                                         |
| `SENTRY_PROFILES_SAMPLE_RATE` | `0`                 | share of traced transactions profiled (0 to 1)                                                                                         |
| `ACCOUNT_EMAIL_VERIFICATION`  | `optional`          | django-allauth's e-mail verification (`optional`, `mandatory` or `none`); not in `.env.tpl` (an empty value would replace the default) |

Production sets `SESSION_COOKIE_SECURE` and `CSRF_COOKIE_SECURE`; every settings
module sets `SESSION_COOKIE_HTTPONLY` and `SESSION_EXPIRE_AT_BROWSER_CLOSE`
(there is no "Remember me").

allauth limits sign-ins, sign-ups and password resets per network address (ten
failed sign-ins a minute, for example). `ALLAUTH_TRUSTED_PROXY_COUNT` says which
entry of `X-Forwarded-For`, counted from the end, is the visitor's: it must be
the number of proxies the request goes through. Too low, every visitor shares
the proxy's address and one visitor's failures refuse everyone; too high, a
visitor can make up an address. With the default, one proxy, a made-up header
changes nothing: Caddy replaces what the visitor sent with the address it sees
(unless its `trusted_proxies` is set), and nginx (`$proxy_add_x_forwarded_for`)
appends it last. gunicorn's port must stay reachable from the proxy and the host
only: a visitor reaching it directly could write the header. Add one for a CDN
or load balancer in front, and set Caddy's `trusted_proxies` to it.

`SIGNUP_SECRET_CODE` has no default: a deployment that should accept new
accounts sets it in `.env`, and anyone who knows it can create one, so treat it
like a password and rotate it when it leaks. The code is checked in
`literev/signup_forms.py`; the bootstrap context tells the React pages whether
sign-up is open (`auth.signupOpen`), and the sign-in page links to sign-up only
while it is.

The account pages are React pages on django-allauth's headless API
(`HEADLESS_ONLY`, `HEADLESS_CLIENTS = ("browser",)`, `HEADLESS_FRONTEND_URLS`
for the links allauth e-mails; see [django.md](django.md#account-pages)).
Two-factor authentication is django-allauth's MFA app (`allauth.mfa`, TOTP plus
recovery codes), set up on the account page (`/accounts/`, linked from the
account menu) once the account's e-mail address is confirmed. A code is accepted
30 seconds early or late (`MFA_TOTP_TOLERANCE = 1`). It is optional per user. Nothing forces it yet: allauth has no setting for that, so enforcing it
would take a small middleware that sends signed-in users without an
authenticator to `/accounts/` (see HANDOFF.md). The Django admin signs in
through the same sign-in page (`LOGIN_URL`, `secure_admin_login`), so it asks
for the second factor too, and the REST API accepts session authentication only
(HTTP Basic, DRF's other default, would skip the second factor).

Sentry gets errors only (unhandled exceptions and log records at ERROR); INFO
and WARNING records become breadcrumbs. `config/sentry.py` sends no request
bodies, cookies, query strings, local variables or log arguments: log events and
breadcrumbs keep the format string, not the values. Keep log format strings free
of client data for the same reason.

Vendor usage telemetry is off: the settings set `RAGAS_DO_NOT_TRACK=true` unless
the environment sets it. Do not set `LANGSMITH_TRACING` /
`LANGCHAIN_TRACING_V2`: they send prompts to LangSmith.

### Web Server and Security Headers

| Variable                                | Default                                           | Description                                                                                                                         |
| --------------------------------------- | ------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| `GUNICORN_WORKERS`                      | `2`                                               | gunicorn worker processes of the app container in production (`start.sh`)                                                           |
| `GUNICORN_THREADS`                      | `8`                                               | threads per worker (`gthread`): a request waiting on a model, Elasticsearch or a PDF conversion holds one thread, not a worker      |
| `DJANGO_SECURE_HSTS_SECONDS`            | `31536000` (1 year)                               | `Strict-Transport-Security` max-age (prod only; empty keeps the default)                                                            |
| `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` | `true`                                            | add `includeSubDomains` to the HSTS header                                                                                          |
| `DJANGO_SECURE_HSTS_PRELOAD`            | `false`                                           | add `preload`: only for a registrable domain submitted to the preload list                                                          |
| `DJANGO_CONTENT_SECURITY_POLICY`        | `config.security.DEFAULT_CONTENT_SECURITY_POLICY` | `Content-Security-Policy` of every response (prod only; empty keeps the default): same-origin scripts, no inline script, no framing |
| `DJANGO_CSP_REPORT_ONLY`                | `false`                                           | send the policy as `Content-Security-Policy-Report-Only` (to try a change without blocking)                                         |
| `DJANGO_SECURE_CONTENT_TYPE_NOSNIFF`    | `true`                                            | send `X-Content-Type-Options: nosniff`; not in `.env.tpl`, like `DJANGO_SECURE_HSTS_INCLUDE_SUBDOMAINS` (an empty value is false)   |
| `CERTBOT_DOMAIN`                        | empty                                             | the site's host names (comma-separated): production adds them to `ALLOWED_HOSTS` and to the trusted CSRF origins                    |

The React shell runs no inline script (the theme is picked by
`static/theme-init.js`), so the policy allows same-origin scripts only; styles
keep `'unsafe-inline'` (the UI libraries and the decision texts set inline
styles). A web request's model calls get `WEB_REQUEST_LLM_BUDGET_S` (90 s,
`literev/libs/openai_chat.py`) together, with no retry: gunicorn's threaded
workers do not end a long request, so without it a hung provider would hold a
thread for the SDK's 600 s and its retries. The theme summary and the
natural-language → boolean conversion answer « service unavailable » instead.

### Performance and Clustering

| Variable                     | Description                                                                                                                                                      |
| ---------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `NUMBER_THREADS_ALLOWED`     | multiprocessing and worker parallelism                                                                                                                           |
| `NUMBA_CACHE_DIR`            | writable cache directory for Numba/PacMAP compiled functions; defaults to `/tmp/literev/numba-cache`                                                             |
| `CLUSTERING_MIN_DOCUMENTS`   | minimum corpus size before clustering runs (default 20)                                                                                                          |
| `LIMIT_NUMBER_REFINEMENTS`   | refinements a project may have (default 15); not in `.env.tpl` (an empty value is refused)                                                                       |
| `LIMIT_NUMBER_ITERATIONS`    | iterations a refinement may have (default 15); not in `.env.tpl`                                                                                                 |
| `NUMBER_ARTICLE_BY_PAGE`     | decisions per page of the selection table (default 30)                                                                                                           |
| `MIN_CONFIDENCE`             | meant as the minimum faithfulness score of a RAG answer; currently ignored (default 0)                                                                           |
| `LITEREV_CHAMBER_NAMES`      | extra sources (comma-separated) added to the Geneva chambers for the corpus commands                                                                             |
| `PROCESS_ALL_CORPUS_QUERY`   | the query that makes a staff member's project a corpus project shared with every user; not in `.env.tpl` (an empty value would make the empty query that marker) |
| `CONTAINER_VOLUME_DATA_DIR`  | data directory of the containers (default `/opt/data/literev`)                                                                                                   |
| `STATIC_ROOT` / `MEDIA_ROOT` | where `collectstatic` writes the static files / where uploads go                                                                                                 |

### Celery and RAG Concurrency

| Variable                                                                            | Default | Description                                                                    |
| ----------------------------------------------------------------------------------- | ------- | ------------------------------------------------------------------------------ |
| `CELERY_WORKER_CONCURRENCY`                                                         | `8`     | Celery slots per worker                                                        |
| `CELERY_WORKER_PREFETCH_MULTIPLIER`                                                 | `1`     | tasks each slot reserves; keep 1 for long jobs                                 |
| `RAG_MAX_WORKERS`                                                                   | `6`     | documents answered (and scored) in parallel inside one project RAG run         |
| `RAG_ACTIVE_RUN_MAX_AGE_S`                                                          | `21600` | a RAG run in progress longer than this no longer blocks a new run (HTTP 409)   |
| `PROJECT_MAX_DOCUMENTS`                                                             | `10000` | decisions a keyword analysis may collect; a query matching more is refused     |
| `PROJECT_STALE_AFTER_S`                                                             | `7200`  | a running project pipeline without progress this long is marked failed         |
| `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS`, `NUMEXPR_NUM_THREADS` | `1`     | native thread pools of the Celery worker (compose file and `config/celery.py`) |
| `TOKENIZERS_PARALLELISM`                                                            | `false` | Hugging Face tokenizers thread pool in the Celery worker                       |

See [celery.md](celery.md#bounding-concurrency).

## Tooling Configuration

`pyproject.toml` is configured so the dev tools understand both the Django app
and the standalone libraries:

- `setuptools` packages only the Django application from `src/backend/`.
- The root project depends on every `libs/lr-*` library through local workspace
  dependencies.
- `pytest` sets `pythonpath` to `src/backend/` plus every `libs/*/src` root.
- `ruff`, `mypy`, `coverage`, and `vulture` include both trees.
- The import-boundary suite validates that packages under `libs/` stay
  Django-free.

## Operational Notes

- Keep secrets in `.env` files or CI secrets, never in source code.
- New environment-backed behavior belongs in the relevant settings module and
  this document.
- New shared library code should prefer explicit config objects passed from the
  app layer over direct settings access.
