# ADR 0008 — The corpus analysis of a research: a project linked to it

- **Status:** Accepted
- **Date:** 2026-12-16
- **Deciders:** LiteRev maintainers
- **Builds on:** [ADR 0007](0007-dossier-single-object.md) (step 2)

## Context

ADR 0007 planned a dossier with four tabs and left step 2's data shape to a
later decision. « Jurisprudence » needs every decision a research found, not
only the dozen it read; the memo kept the count (`decisions_considered`) and
the first 60 (`search_trace.candidates`). « Analyse » needs the project
pipeline (preprocessing, cluster map, selection, a question to each
decision), which reads `Project` and `Document` rows built from a Boolean
query.

Two shapes were possible:

- **A. A `Dossier` model** owning a research, a project or both, every
  research and project migrated into one, the dossier ids replacing theirs.
- **B. A nullable link `Project.research`**: the research stays the dossier
  (its id is the dossier's), its analysis is a project linked to it, and a
  project of the keyword search with no research is a dossier of its own.

## Decision

**B.**

- The engine lists every decision found in the memo,
  `search_trace.found` (the first 300 by fused rank, each with its court,
  level, date, title, rank, issues and whether it was read); the
  « Jurisprudence » tab reads it from the memo, with no request.
- `Project` gains `research` (nullable, deleted with the research) and
  `seed_decisions` (`[{"source", "record_key", "rank"}]`). A project with seeds
  collects those decisions by `record_key` instead of running `query`; each
  is scored by its place among the seeds, so the project keeps the
  research's order. Then the project pipeline runs unchanged.
- `POST /api/project/research/<id>/analysis/` starts the analysis of a
  completed research (one per research; asking again returns it, unless it
  was left neither running nor finished), `GET` reads it, and the research
  object carries `analysis`. Starting it is logged
  (`ResearchAccessLog.ACTION_ANALYSE`).
- The research dossier has the four tabs: « Jurisprudence » shows the
  analysis (start it, its progress, its cluster map, clusters and
  refinements) above the list of decisions found; « Analyse » is the
  project's questions (`?rag=` is the question shown).
- A project of the keyword search opens as a **corpus dossier**,
  `/dossiers/corpus/<id>/`, with « Jurisprudence » and « Analyse »;
  `/project/<id>/` redirects there (Django 302 and the router), and a
  linked project's corpus dossier sends to its research's dossier. The
  dossier list leaves linked projects out: they live in their research.

## Alternatives rejected

- **A now.** A migration of every research and project and new dossier ids
  (every link e-mailed or bookmarked redirected) for no screen that needs
  it: a dossier is still one research or one keyword search. A becomes
  worth it when a dossier must hold several research or several searches
  (step 3 may ask for it); B's link migrates into it without loss.
- **A new table for the decisions found.** The list is part of what the
  research did, written once with the memo and never edited: the memo JSON
  holds it, with the rest of `search_trace`, at about 60 KB for 300
  decisions.
- **Run the analysis automatically at the end of every research.** Most
  questions do not need a map; the pipeline costs minutes of worker time.
  The lawyer starts it.

## Consequences

- Memos written before `search_trace.found` list their first 60 candidates
  (without court, date or title) and the decisions read; « Mettre à jour »
  gives the full list.
- `natural_language_query` of an analysis is empty, so the pipeline asks no
  question on its own; the questions page asks the lawyer which decisions to
  question (the best-ranked, or a selection).
- Deleting a research stops its analysis's pipeline and removes its files
  (`running_delete`) before the rows go with the research.
