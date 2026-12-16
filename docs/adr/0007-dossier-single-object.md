# ADR 0007 — One object for research and corpus analysis: the dossier

- **Status:** Accepted (steps 1 and 2 shipped, step 2 as
  [ADR 0008](0008-corpus-analysis-of-a-research.md); step 3 planned)
- **Date:** 2026-12-16
- **Deciders:** LiteRev maintainers, with the lawyers' review of the interface

## Context

A lawyer opening the app chose between two products. « Recherche »
(`/research/`, `LegalResearch`) takes a question in plain language and returns a
verified memo. « Projet » (`/search/`, `Project`) takes a Boolean query,
clusters the decisions found on a map, lets the lawyer refine a selection in
iterations, asks one question to each decision and exports a Word memo. Each had
its own navigation entries (« Recherche », « Nouveau projet », « En cours », «
Projets »), its own list and its own vocabulary.

Lawyers do not think in those two products. They work on a matter — a client's
question — and want, in one place, the answer, the sources it rests on, all the
case law found and, sometimes, a systematic reading of many decisions. The
corpus workflow is the expert path to the last two; the research is the usual
entry. Two lists also meant a running job was in one place (« En cours ») and
its result in another.

## Decision

The app has one object, the **dossier** (« Dossier » in French, German and
Italian, as Swiss lawyers say it; « matter » in English).

- **Navigation**: three entries — **Dossiers** (one list, the landing page after
  sign-in, with the progress of the running ones), **Nouveau dossier** (a
  question in plain language) and **Couverture** — plus the account menu.
- **A dossier has four tabs**: **Réponse** (the verified memo and its exports),
  **Sources** (the statutes and decisions it cites and read, each with pinpoint,
  quote, outcome and « Cité par »), **Jurisprudence** (every decision found,
  filters, the optional cluster map) and **Analyse** (one question asked to each
  selected decision). The open tab is in the URL (`?tab=`).
- **Keyword (Boolean) search** becomes an expert tool reached from the dossier,
  not a product of its own.
- **URLs** live under `/dossiers/`: the list `/dossiers/`, a new dossier
  `/dossiers/new/` (`?q=` pre-fills the question), a dossier `/dossiers/<id>/`.
  The old pages redirect, in Django (302, for bookmarks and e-mailed links) and
  in the router: `/research/` to the list (with `?q=`, to the new dossier page),
  `/research/<id>/` to `/dossiers/<id>/`, `/running/` and `/projects/` to the
  list.

It ships in three steps:

1. **Presentation (done).** The navigation, the merged list, the new dossier
   page and the dossier page with « Réponse » and « Sources ». A dossier is a
   presentation over the existing models: a research is a dossier (its id is the
   dossier's), and a corpus project is listed as a dossier with the badge «
   Analyse de corpus » and still opens its project page. No model and no API
   changed; « Jurisprudence » and « Analyse » are not shown yet.
2. **Corpus analysis inside the dossier.** The tabs « Jurisprudence » and «
   Analyse », fed by the decisions a research found and by the project pipeline
   (clustering, selection, a question to each decision); existing projects
   migrated into dossiers. This needs a model change (a dossier that can hold a
   research, a project or both, and the decisions found, not only those read) —
   a later ADR if it supersedes this presentation-only shape.
3. **Keyword search as an expert tool** of the dossier, replacing the separate
   `/search/` page.

## Alternatives rejected

- **Keep two products and only rename them.** The lawyer would still choose a
  workflow before asking the question, and a running job and its result would
  still live in two lists.
- **A new `Dossier` model in step 1.** It would have forced a migration of every
  research and project before anyone saw the new interface, and decided the
  shape of step 2's data before step 2 is designed. Step 1 needed no data the
  existing APIs do not give.
- **The tab as a path segment** (`/dossiers/<id>/sources/`). A query parameter
  keeps one Django route and one React route per dossier, and an unknown tab
  falls back to the answer instead of a 404.
- **« Affaire » or « Akte »** for the object. « Dossier » is the word Swiss
  lawyers use in the three national languages; « matter » is the English one.

## Consequences

- The research assistant's pages moved: `pages/research-page.tsx` became
  `pages/new-dossier-page.tsx` (without the history),
  `pages/research-detail-page.tsx` became `pages/dossier-page.tsx` (with the
  tabs); `pages/running-page.tsx` and `pages/projects-page.tsx` are gone, their
  lists merged into `components/dossier/dossier-list.tsx`. The « delete all
  finished projects » action went with the projects page; its endpoint stays
  until step 2.
- `LOGIN_REDIRECT_URL` and the home redirect point at `/dossiers/`; project
  creation returns `urls.dossiers` instead of `urls.running`.
- Until step 2, a corpus project's dossier is its project page, and the list
  merges two APIs on the client: the research is paged by the server, the
  projects are fetched whole and filtered on screen.
