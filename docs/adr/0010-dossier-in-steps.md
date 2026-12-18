# ADR 0010 — The dossier in steps: question, decisions, themes, questions, answer

- **Status:** Proposed
- **Date:** 2026-12-17
- **Deciders:** LiteRev maintainers
- **Supersedes:** the tabs of [ADR 0007](0007-dossier-single-object.md), the
  started-by-hand analysis of [ADR 0008](0008-corpus-analysis-of-a-research.md)
  and [ADR 0009](0009-keyword-search-inside-the-dossier.md)

## Context

A dossier today is a memo with four tabs. The decisions the research found sit
in « Jurisprudence »; their map is an analysis the lawyer starts by hand, which
collects the decisions again, lemmatises them with spaCy, tunes TF-IDF, PaCMAP
and HDBSCAN over Optuna trials and draws a Bokeh plot: some minutes for 300
decisions, a map split by language until #178, and a plot that matches nothing
else in the interface. « Analyse » asks one question to each selected decision,
on screens inherited from the keyword projects. The lawyer liked the former
step-by-step search (sources, query, preview, refinement); the dossier replaced
it with tabs that do not say what to do next.

## Decision

A dossier is one guided path, its steps shown on top (a stepper), each step
reachable once its data exists:

1. **Question.** The question in plain words, then the three to five key facts
   to make precise (intake), then the scope: courts and authorities, period,
   languages (all by default), with the count of decisions the scope holds. «
   Lancer la recherche ».
2. **Décisions.** Every decision the research found, ranked, filterable (court,
   year, language, outcome, read or not), as it arrives. The refinement of the
   keyword projects stays here: select, exclude, add by keywords or by «
   décisions voisines » (semantic neighbours of a decision), each change an
   iteration the lawyer can go back to.
3. **Thèmes.** Computed in the background as soon as the case-law stage ends,
   never started by hand: one vector per decision (language-centred embeddings,
   cached per decision), a 2-D layout and density clusters with fixed,
   size-dependent parameters (no Optuna; the leaves of the cluster tree when the
   usual selection leaves fewer than one theme per 50 decisions, up to six), one
   model call per theme for its title and summary, in the question's language.
   Drawn in React from the stored coordinates (no Bokeh): themes as coloured
   regions with their titles, points sized by rank, the decisions read marked; a
   theme lists its decisions, courts, years and languages, and selects or
   excludes them in one click.
4. **Réponse.** The verified memo, as today. « Mettre à jour avec ma sélection »
   (step 2: each decision « À lire » or « Écarter ») runs the research again
   with the decisions to read first and those set aside, which no search of the
   run brings back. Under the memo, « Et maintenant ? » (check the sources,
   explore the themes, choose and update, ask) and one place to ask, « Poser une
   question »: to the dossier (a follow-up research) or to the decisions — the
   selection, a theme, the best N, or one decision and its neighbours, each
   answered from its own sections (section RAG, with citations), the answers
   kept in the dossier.

The memo is the default view of a finished dossier; the stepper says what is
ready and what runs.

**Amended (18 December 2026).** « Interroger » was a fifth step at first. Two
places to ask (the follow-up under the memo, « Interroger » beside it) made the
lawyer choose before knowing the difference, so the question to the decisions
moved under the memo, beside the follow-up, and the dossier has four steps. A
theme opens « Décisions » filtered by it (« Voir ses décisions »), the themes
have one colour each on the map, in its legend, on their cards and in the
filter, and the figures, keywords and refinements of a research dossier's themes
sit behind « Outils avancés ».

## Alternatives rejected

- **Keep the tabs and fix the map.** The tabs stay four unrelated screens; the
  lawyer still starts the analysis and still does not see how the decisions, the
  themes and the answer connect.
- **Keep TF-IDF with language-specific stop words.** Words do not cross
  languages; embeddings do, and the dossier already pays for them.
- **Optuna-tuned clustering.** Minutes for a DBCV gain no lawyer sees; a
  size-dependent minimum cluster size gives stable themes in seconds.

## Consequences

- `Project` stays the store of a dossier's decisions, themes and answers,
  created with the research (no more « start the analysis »).
- The Bokeh plot, the spaCy preprocessing for the map and the Optuna study go;
  TF-IDF stays only for a theme's keywords if the label call fails.
- The keyword projects of before keep opening, on the same steps.
