# Celery & Async Tasks

All long-running NLP and ML operations run as Celery tasks, decoupled from the
HTTP request cycle. The application uses Redis as both the message broker and
the result backend.

Source files:

- Celery app: [src/backend/config/celery.py](../../src/backend/config/celery.py)
- Tasks: [src/backend/literev/tasks.py](../../src/backend/literev/tasks.py)
- Research task body:
  [src/backend/literev/libs/research/runner.py](../../src/backend/literev/libs/research/runner.py)

---

## Configuration

```python
# src/backend/config/celery.py
app = Celery("literev-celery")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks(["literev.tasks"])
```

Settings are read from Django settings with the `CELERY_` prefix (defined in
`config/settings/base.py`):

```python
CELERY_BROKER_URL = f"redis://{REDIS_HOST}:{REDIS_PORT}/0"
CELERY_RESULT_BACKEND = f"redis://{REDIS_HOST}:{REDIS_PORT}/0"
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
```

---

## Redis Connection

```python
def get_redis_client() -> redis.Redis:
    """
    Creates a Redis client from environment variables.

    Supports:
    - REDIS_URL (full URL string, takes precedence)
    - REDIS_HOST + REDIS_PORT + REDIS_DB + REDIS_USERNAME + REDIS_PASSWORD
    """
```

Redis ACL configuration restricts access to broker data only. See the
contributing guide for Redis ACL setup details.

---

## Task Overview

Tasks are defined in `src/backend/literev/tasks.py` and decorated with
`@app.task`. They are triggered either:

- By API views (e.g. RAG task after POST to `/api/project/{id}/rag/`)
- By Django views (e.g. pipeline task after project creation)
- By management commands (e.g. embedding generation)

### Pipeline tasks

Project creation starts one chain (`tasks.launch_process`):
`back_get_documents` → `get_nl_rag_ans` → `back_building_themes`; a project
update runs `back_get_update_documents` → `back_building_themes`. A research
whose memo is stored starts the corpus analysis of the decisions it found on
its own (`runner.start_themes`), which runs the same chain.

`launch_process` marks the project running with a filtered `UPDATE` in the
caller's transaction and queues the chain once it commits (a broker that
refuses it marks the project failed). The chain ends finished or failed, never
running for good:

- `fail_project_pipeline`, the chain's error callback, marks a project whose
  step raised failed (`is_running` false, `step` `failed`). Such a project can
  be started again: « Relancer » (`tasks.restart_pipeline`) or, for a
  research's analysis, the next analysis request or the opening of the
  dossier (`analysis.ensure_themes`).
- a pipeline whose worker died (a deploy, an out-of-memory kill) calls no
  callback: each step, collected page and embedding batch records
  `Project.progress_at`, and a running project without progress for
  `PROJECT_STALE_AFTER_S` (2 hours by default) is marked failed the next time
  projects are read (`project_listing.expire_stalled_projects`).
- `back_get_documents` raises `CollectionFailed` when a source could not be
  read, instead of finishing a project without its decisions.
- `get_nl_rag_ans` is optional: a failure marks its run `failed` and the
  themes still run. It asks the question of the project's best decisions by
  Elasticsearch score only (5 candidates per answer, 10 answers).
- The worker's threads pool cannot kill a running task, so a deleted project
  is noticed by its steps: `back_get_documents` checks before saving each
  page, `build_themes` before each batch of embeddings, and both stop; no step
  saves the whole row (`save()` would insert a deleted project again).
  `running_delete` deletes the project (`libs/project_cleanup.py` then revokes
  its queued step and removes its files, whatever deletes a project),
  its Elasticsearch scores included.

| Task                    | Triggered by     | What it does                                                                                                                                                                                                                                                              |
| ----------------------- | ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `back_get_documents`    | Project creation | ES collection into `Document` rows, one scroll page at a time, at most `PROJECT_MAX_DOCUMENTS`                                                                                                                                                                            |
| `get_nl_rag_ans`        | Pipeline chain   | Asks the project's natural-language question of its best decisions (a RAG run); a failure fails the run, not the pipeline                                                                                                                                                 |
| `fail_project_pipeline` | Chain error      | Marks the project failed, so it can be started again                                                                                                                                                                                                                      |
| `back_building_themes`  | Pipeline chain   | Themes by meaning (`libs/themes.build_themes`): embeds each decision (cached), centres each language, PaCMAP + HDBSCAN, stores `Cluster` and `ClusterElement` rows, then one LLM call per theme, in parallel, for its title and summary (a failed call leaves them empty) |

### RAG tasks

| Task                        | Triggered by                  | What it does                         |
| --------------------------- | ----------------------------- | ------------------------------------ |
| `run_rag_task`              | `POST /api/project/{id}/rag/` | Full RAG pipeline for a ProjectRAG   |
| `score_rag_answers_task`    | After `run_rag_task`          | Faithfulness scoring for all answers |
| `generate_rag_summary_task` | After scoring                 | Overall summary generation           |

### Selection task

| Task                     | Triggered by                                                  | What it does                                                                                                                                                                                                                       |
| ------------------------ | ------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `task_iterate_selection` | `POST /api/project/tableselect/<id>/<refinement_id>/iterate/` | Prepares the next iteration of the user's selection (`libs/table_choice.back_process_iterate`): one transaction, and `Project.step_number` always reset at the end; a cache marker (30 minutes) frees the page if the task is lost |

### Legal research task

| Task                 | Triggered by                  | What it does                                                                                        |
| -------------------- | ----------------------------- | --------------------------------------------------------------------------------------------------- |
| `run_legal_research` | `POST /api/project/research/` | Runs `lr_research.run_research` for one `LegalResearch` row and stores the memo or a readable error |

The view queues the task with `transaction.on_commit`, so the worker never looks
for a row that is not committed yet; if the broker refuses the job, the row is
marked failed right away. The task body lives in
`literev/libs/research/runner.py`:

- It only starts a row that is still `pending` (a deleted row or a duplicate
  delivery is ignored), switching it to `running` in one `UPDATE`.
- It builds the engine's ports (Elasticsearch case law, Fedlex statutes, the
  OpenAI or Hactar LLM) and its options from the stored request. `sources` is
  always the explicit list of keys (every registered source whose index exists
  when the user did not choose; sources without an index are dropped from an
  explicit choice too, unless Elasticsearch cannot be asked), so the engine can
  report the searched sources without results; a follow-up gets the parent's
  question and short answer, without citation markers or links, as
  `parent_context`. The ports touch no Django state, so the engine may call them
  from its worker threads.
- The engine's `on_progress(stage, percent, message)` callback writes `stage` /
  `progress` / `message` at most once a second per stage (always on a stage
  change), never moving progress backwards. Only the contract's stages
  (`planning`, `statutes`, `case_law`, `reading`, `writing`, `verifying`,
  `done`) are stored; anything else keeps the last valid stage. Writes from the
  engine's worker threads close their database connection afterwards.
- The engine's `on_snapshot(preview)` callback stores its partial results in
  `preview` through the same recorder: the same throttle (a snapshot that
  arrives within the second goes out with the next write, or on a timer when the
  second ends if nothing else is written, so the last reading of a stage is not
  held back), the same filtered `UPDATE` on a running row (a deleted row stops
  the job) and the same wall-clock check. `preview` is cleaned like the memo,
  and cleared when the job starts, completes, fails or is expired. The preview
  is best effort: a preview the database rejects is logged and the progress
  written without it; the research goes on.
- Partial case-law search failures reported by the search port are appended to
  the memo's `verification.warnings`. The memo is cleaned before it is stored
  (no NUL or other control characters, lone surrogates or non-finite numbers),
  and a memo the database still rejects fails the research instead of leaving it
  `running`.
- Every write is a filtered `UPDATE`, never `save()`, so a research the user
  deleted mid-run is not re-created: the next progress write finds no running
  row and stops the job.
- Any exception ends with `status="failed"`, the engine's `ResearchError` stage,
  and a readable `error`: a fixed explanation when a known cause (time limit,
  LLM, Elasticsearch, database, configuration) appears anywhere in the exception
  chain, otherwise the engine's own message, otherwise a generic one. Raw
  exception text (hosts, response bodies) goes to the log and Sentry, never to
  the user.

Time limit: the job enforces `RESEARCH_TIME_LIMIT_S` (default 30 minutes)
itself. Every progress report first checks the job's wall-clock deadline; past
it, the job stops and ends `failed` with the time-limit message. The task also
sets Celery's `soft_time_limit` / `time_limit`, but only a prefork worker
enforces those: the compose deployment runs `--pool=threads`, which ignores
them. Each LLM call has its own budget, retries included
(`RESEARCH_LLM_DEADLINE_S`, kept to at most a third of the job's limit), so one
slow call cannot use up the job, and a deleted or timed-out job stops within one
call. A job whose worker was killed (deploy, OOM) cannot record anything, so
every read of the research API marks pending or running rows failed once they
have not been updated for `RESEARCH_TIME_LIMIT_S` plus 10 minutes.

Capacity: research jobs share the default queue and the worker slots
(`CELERY_WORKER_CONCURRENCY`, 8 by default) with the project pipeline
(collection, clustering, project RAG). So that research can never take every
slot, `POST /api/project/research/` answers `429` once
`RESEARCH_MAX_RUNNING_GLOBAL` research jobs (default 6) are pending or running
across all users, on top of the per-user limit. Keep it below the worker
concurrency. A long project backlog still delays research jobs, which stay
`pending` until a slot frees up.

Optional dedicated queue (not enabled by default): to give research its own
workers, route the task to a `research` queue and run a second worker for it.
Every queue needs a worker, or its jobs stay `pending` until the stale sweep
fails them.

```python
# config/settings/prod.py
CELERY_TASK_ROUTES = {
    "literev.tasks.run_legal_research": {"queue": "research"},
}
```

```bash
# existing worker: the default queue only
celery -A config worker -l INFO --pool=threads --concurrency=4 -Q celery
# research worker: concurrency = RESEARCH_MAX_RUNNING_GLOBAL
celery -A config worker -l INFO --pool=threads --concurrency=2 -Q research \
  -n research@%h
```

### Embedding tasks

| Task                    | Management commands | What it does             |
| ----------------------- | ------------------- | ------------------------ |
| `cache_embeddings_task` | `cache_embeddings`  | Pre-generate FAISS index |

---

## Task Chaining

Complex workflows use Celery canvas (chain, chord):

```python
from celery import chain, chord

# Pipeline chain (excerpt): preprocessing → clustering and labels → map
pipeline = chain(
    back_preprocess_documents.si(project_id),
    back_get_early_results.si(project_id),
    back_clustering_documents.si(project_id),
    back_plotting_documents.si(project_id),
)
pipeline.apply_async()

# RAG chord: process all documents in parallel, then score
rag_workflow = chord(
    [get_answer_document_worker.s(doc_id) for doc_id in document_ids],
    score_rag_answers_task.s(project_rag_id),
)
rag_workflow.apply_async()
```

**chain**: tasks run sequentially, each passing its result to the next.  
**chord**: a group of parallel tasks whose results are collected and passed to a
callback.

---

## Progress Tracking

Tasks update `Project.step` and `Project.step_number` during execution so the
frontend can show progress:

```python
@app.task
def cluster_documents_task(project_id: int) -> None:
    project = Project.objects.get(pk=project_id)
    project.step = "clustering"
    project.step_number = 3
    project.save()

    # ... do clustering ...

    project.step = "labeling"
    project.step_number = 4
    project.save()
```

The frontend polls `GET /project/{id}/status/` to read these fields.

Task IDs are stored in `Project.actual_task_code` for task revocation:

```python
result = fetch_and_process_documents.apply_async(args=[project_id])
project.actual_task_code = result.id
project.save()
```

---

## Worker Configuration

### Development (local)

```bash
# Start the worker container (from the project root)
sugar compose-ext start --services literev-celery -- -d
# or directly, in the conda env:
celery -A config.celery worker --loglevel=info --pool=prefork --concurrency=4
```

### Production (Docker)

The `literev-celery` service in `containers/compose.base.yaml` runs:

```
celery -A config worker -l INFO \
  --pool=threads \
  --concurrency=${CELERY_WORKER_CONCURRENCY:-8} \
  --prefetch-multiplier=${CELERY_WORKER_PREFETCH_MULTIPLIER:-1}
```

The worker process shares the same Docker image as the Django app but runs a
separate entrypoint.

### Bounding concurrency

Parallelism multiplies: Celery slots × documents answered in parallel inside a
RAG run × the thread pools of the HTTP, BLAS and tokenizer libraries. On the
previous app, unbounded nesting reached about 900 threads for about 130 queued
RAG jobs, and a prefork worker died with
`fork() called from a process already using GNU OpenMP` during clustering. The
limits now are:

| Setting                                                                             | Default | Effect                                                                               |
| ----------------------------------------------------------------------------------- | ------- | ------------------------------------------------------------------------------------ |
| `CELERY_WORKER_CONCURRENCY`                                                         | 8       | Celery slots per worker                                                              |
| `CELERY_WORKER_PREFETCH_MULTIPLIER`                                                 | 1       | tasks a slot reserves; 1 keeps queued long jobs free for the next idle slot          |
| `RAG_MAX_WORKERS`                                                                   | 6       | documents answered (and faithfulness scores computed) in parallel inside one RAG run |
| `RAG_ACTIVE_RUN_MAX_AGE_S`                                                          | 21600   | a RAG run older than this no longer blocks a new run of its project                  |
| `OMP_NUM_THREADS`, `OPENBLAS_NUM_THREADS`, `MKL_NUM_THREADS`, `NUMEXPR_NUM_THREADS` | 1       | native thread pools; set in the compose file and as defaults in `config/celery.py`   |
| `TOKENIZERS_PARALLELISM`                                                            | false   | Hugging Face tokenizers thread pool                                                  |

The API also admits one RAG run per project at a time (HTTP 409 with
`active_rag_id` while one is in progress), reuses a completed run with the same
question over the same documents, and gives each run the Celery task id
`project-rag-<id>`: deleting a run revokes its task (a queued task never starts;
a running thread stops at its next write, since the pipeline saves its run with
`force_update`, which fails instead of re-creating a deleted row).

### Pool selection

| Pool      | Use case                                                             |
| --------- | -------------------------------------------------------------------- |
| `threads` | Default container pool: the RAG, research and LLM tasks wait on I/O  |
| `prefork` | CPU-bound tasks (NLP, clustering); keep the native thread caps above |
| `gevent`  | High-concurrency I/O (not used by default)                           |

---

## Task Monitoring

### Celery Flower (optional)

```bash
celery -A config.celery flower --port=5555
# Access at http://localhost:5555
```

### Django admin task status

`ProjectRAG.status` shows the current state of each RAG task. Failed tasks
appear with `status="failed"` — check Sentry or the Celery worker logs for the
traceback.

### Revoking a stuck task

```python
# In Django shell: makim django.shell
from config.celery import app
app.control.revoke(task_id, terminate=True)

# Then reset the project state:
project.is_running = False
project.save()
```

---

## Testing with Celery

Tests use a real Celery worker (not mocked):

```python
# conftest.py
@pytest.fixture
def celery_worker_parameters() -> dict:
    return {"pool": "prefork", "concurrency": 1}

@pytest.fixture
def setup(celery_worker_parameters):
    """Sets up Redis + Celery test worker."""
    redis_flush()
    # worker is started by pytest-celery
    yield
```

**Do not mock Celery tasks** in integration tests — the project was burned by
mock/real divergence in the past (see feedback memories). Use the real task
runner with `task.apply()` (synchronous) for unit tests of task logic.

```python
# Synchronous execution for unit tests
result = fetch_and_process_documents.apply(args=[project_id])
assert result.successful()
```

`config.settings.test` also sets `CELERY_TASK_ALWAYS_EAGER`, so a task queued by
a view runs in-process. The research tests
(`literev/tests/test_research_task.py`, `tests/api/test_research_api.py`) use
both: `run_legal_research.apply()` for the task paths, and a `POST` inside
`captureOnCommitCallbacks(execute=True)` for the end-to-end run, with a fake
`lr_research` module in `sys.modules` and the port factories patched.

---

## Error Handling in Tasks

```python
@app.task(bind=True, max_retries=3)
def run_rag_task(self, project_rag_id: int) -> None:
    try:
        project_rag = ProjectRAG.objects.get(pk=project_rag_id)
        # ... do work ...
    except SomeTransientError as exc:
        # Exponential backoff retry
        raise self.retry(exc=exc, countdown=2 ** self.request.retries)
    except Exception as exc:
        # Non-retryable failure
        project_rag.status = "failed"
        project_rag.save()
        raise  # re-raise for Sentry capture
```

Sentry SDK is configured in `prod.py` and automatically captures unhandled task
exceptions.

---

## Environment Variables

| Variable                 | Description                                    |
| ------------------------ | ---------------------------------------------- |
| `REDIS_HOST`             | Redis hostname (default: `literev-redis`)      |
| `REDIS_PORT`             | Redis port (default: `6379`)                   |
| `REDIS_DB`               | Redis database index (default: `0`)            |
| `REDIS_URL`              | Full Redis URL (overrides HOST/PORT/DB if set) |
| `REDIS_USERNAME`         | Redis ACL username                             |
| `REDIS_PASSWORD`         | Redis ACL password                             |
| `NUMBER_THREADS_ALLOWED` | Celery worker concurrency                      |
