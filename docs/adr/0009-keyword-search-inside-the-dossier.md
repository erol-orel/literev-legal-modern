# ADR 0009 — The keyword search lives in the dossier: no expert page

- **Status:** Accepted
- **Date:** 2026-12-16
- **Deciders:** LiteRev maintainers
- **Builds on:** [ADR 0007](0007-dossier-single-object.md) (step 3),
  [ADR 0008](0008-corpus-analysis-of-a-research.md)

## Context

After step 2 a lawyer had two ways in: « Nouveau dossier » (a question, a
verified memo, then the analysis of the decisions it found) and the expert
keyword search `/search/` (a Boolean query over chosen sources and dates,
then the same project pipeline, as a dossier of its own). The two paths
ended on the same screens; the second asked for a project name, a Boolean
query and a confirmation dialog before any answer, and the lawyer had to
know which door to take.

## Decision

One way in: « Nouveau dossier ». The expert page and its project-creation
endpoint (`POST /api/project/search/projects/`) are removed; `/search/`
redirects to `/dossiers/new/` (with its `?q=`).

Everything the expert page did moves into the dossier's « Jurisprudence »
tab, where the analysis starts: « Analyser ces N décisions » (the decisions
the research found, ADR 0008) or « Par mots-clés… », a keyword analysis:

- the sources (those the research searched, else those it found) and the
  period, as before;
- the Boolean query, typed or drafted from the research question
  (`/api/project/search/convert-query/`, with the languages it covers);
- the count of matching decisions with its warnings (below the clustering
  minimum, a very large selection, English decisions left out),
  `/api/project/search/preview/`;
- then `POST /api/project/research/<id>/analysis/` with `keywords` (the
  search page's payload; the project is named after the research). The
  staff-only corpus query keeps its check.

« Nouvelle analyse » over an existing one chooses again and sends
`replace: true`: the analysis there is (map and questions) is deleted and
the new one started. A dossier still holds one analysis.

## Alternatives rejected

- **Keep the expert page as a link.** Two doors to the same screens; the
  lawyer would still choose between them before having an answer.
- **A Boolean mode in the question box.** It would start a project with no
  memo and no list of decisions found, a dossier without its « Réponse ».
- **Several analyses per dossier.** No screen needs to compare two maps
  yet; replacing keeps one analysis per research (ADR 0008) and its URLs.

## Consequences

- The projects created by the expert page before keep opening as corpus
  dossiers (`/dossiers/corpus/<id>/`), listed in « Dossiers ».
- A keyword analysis needs a research first: the question is asked, the
  memo written, then the query analysed.
