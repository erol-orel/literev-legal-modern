# Documentation Index

Technical documentation for `literev-legal`, a French legal document analysis
platform for judicial corpora.

## Source Layout

The codebase now has split application roots plus standalone per-library source
roots:

- `src/backend/`: Django application code, ORM models, views, DRF endpoints,
  Celery tasks, app-local helpers under `literev/libs/`, static files, and
  configuration.
- `src/frontend/`: the React single-page app. Its pages
  (`src/frontend/src/lib/routes.ts`: the landing page `/`, the dossiers under
  `/dossiers/` (research and corpus analyses in one list), `/decision/` and
  `/coverage/`, and the corpus workflow `/search/`, `/project/<id>/` with its
  `selection/<refinement_id>/` and `ask/` pages, and `/document/<id>/`) render
  through a minimal Django generic template that serves the same paths. The
  shared navbar and shell live in React, and so do the account pages (sign-in,
  sign-up, password reset, two-factor), on django-allauth's headless API.
- `libs/<name>/src/`: framework-free `lr_*` packages for reusable query, search,
  preprocessing, clustering, refinement, RAG, and legal logic.

Use `src/backend/` for anything that touches Django, settings, persistence, or
HTTP. Use `src/frontend/` for React-rendered routes and client UI. Keep the
shared algorithms in `libs/` free of Django imports.

## Start Here

| Document                                                     | Description                                                                                                          |
| ------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------- |
| [architecture.md](architecture.md)                           | Current system layout, dependency boundaries, and end-to-end data flow                                               |
| [adr/](adr/README.md)                                        | Architecture Decision Records — expensive-to-reverse decisions and the alternatives that were rejected               |
| [frontend-question-first.md](frontend-question-first.md)     | The answer-first research surface: general considerations lead, evidence follows — the IA and what's shipped         |
| [contributing.md](contributing.md)                           | Local setup, coding workflow, source-root conventions, and contribution checklist                                    |
| [federal-court-integration.md](federal-court-integration.md) | Adding Swiss Federal Court decisions (DE/FR/IT): sources, ES schema, multilingual steps, and prerequisites           |
| [echr-integration.md](echr-integration.md)                   | European Court of Human Rights case law from HUDOC: endpoints, terms of use, schema, citations, import               |
| [adverse-authority.md](adverse-authority.md)                 | Case-law citation graph: surfacing adverse/distinguishing authority and "is this still good law?" signals            |
| [reranking.md](reranking.md)                                 | Cross-encoder reranking of the BM25 candidate set: where to run it (VM vs Hactar) and how to enable it               |
| [hybrid-retrieval.md](hybrid-retrieval.md)                   | BM25 vs hybrid (BM25+dense, RRF) → rerank: speed/recall trade-offs, Hactar-vs-VM, rollout, and a benchmark           |
| [statutes.md](statutes.md)                                   | Federal statutes from Fedlex: article-level index `fedlex_articles`, citation parser, import command and statute API; Geneva statutes from silgeneve.ch (`rsge_articles`); the other cantons' from their official collections (`cantonal_articles`) |
| [billing.md](billing.md)                                     | Paid access: codes, credits, Stripe, settings, opening it                                                         |
| [doctrine.md](doctrine.md)                                   | Legal doctrine from Onlinekommentar.ch (CC BY 4.0): licence and attribution, API, margin-paragraph index, import   |
| [rag-evaluation.md](rag-evaluation.md)                       | Offline RAG quality scoring: verdict accuracy, citation precision/recall, faithfulness, and the change loop          |
| [services/configuration.md](services/configuration.md)       | Environment variables, settings modules, and dependency-based library installation                                   |
| [services/django.md](services/django.md)                     | Django service responsibilities, app-layer conventions, and test commands                                            |

## Services & Operations

| Document                                               | Description                                                                                             |
| ------------------------------------------------------ | ------------------------------------------------------------------------------------------------------- |
| [services/containers.md](services/containers.md)       | Docker Compose, Sugar, and container lifecycle                                                          |
| [services/celery.md](services/celery.md)               | Celery workers, async task execution, and Redis wiring                                                  |
| [services/deployment.md](services/deployment.md)       | Production deployment and operational concerns                                                          |
| [performance.md](performance.md)                       | Speed & cost levers: opt-in document response caching (shipped), streaming answers, off-ingestion embed |
| [services/elasticsearch.md](services/elasticsearch.md) | Elasticsearch indexing and search infrastructure                                                        |
| [infrastructure.md](infrastructure.md)                 | Where the current deployment runs (hosts, topology) and a read-only inspection checklist                |
| [deployment-hetzner.md](deployment-hetzner.md)         | Stand up a standalone instance on a Hetzner VM: own ES seeded from prod (read-only) + Tribunal fédéral  |
| [geneva-corpus.md](geneva-corpus.md)                   | Where the Geneva chambers come from; rebuild from the export, keep current from entscheidsuche, recover from the old VM image |

## Test Commands

```bash
makim tests.lint
makim tests.import-boundaries
makim tests.lib --lib lr-query
makim tests.libs-all
makim tests.app
makim tests.reactjs
# frontend coverage is written to src/frontend/coverage/
```

## Quick Reference

```bash
sugar compose-ext restart -- -d
makim django.migrate
makim reactjs.install
makim reactjs.build
makim tests.reactjs
makim django.collectstatic
makim tests.app
makim tests.lib --lib lr-rag
makim tests.import-boundaries
```
