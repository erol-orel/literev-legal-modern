# Question-first frontend: the answer is the page

The design principle for the research surface: **a jurist types a question and
the answer is the page.** The general considerations (_considérations
générales_), the verdict, and the extractable tables are the first thing on
screen — not something reached by drilling into a document. Everything else (the
cited decisions, the per-decision reasoning, the export) is arranged beneath
that answer in the order a lawyer actually reads.

This is the frontend the demo feedback asked for ("show the _considérations
générales_ immediately", "reinvent the frontend"). The structure below is
**shipped** — the answer-first components in `src/frontend/src/components/rag/`
— and this doc is the map: what the flow is, why, and what is left to wire.

## The problem it replaces

The pre-rebuild surface buried the answer. A lawyer who wanted the general
considerations had to walk a path roughly like:

1. Open the RAG workspace for the project.
2. Open a result.
3. Scroll past the query/composer chrome to the per-document list.
4. Open an individual decision.
5. Find, inside that decision, the section that carried the general reasoning.

Five clicks to reach the thing they came for. The _content_ tested well — the
lawyers liked the _considérations générales_, the _tableau des éléments clés_,
and the _tableau des articles de loi_ — but the **information architecture put
those behind the evidence instead of in front of it.** The fix is not more
features; it is inverting the reading order.

## The flow: three states, zero drilling

The questions page (`src/frontend/src/pages/ask-page.tsx`, at
`/project/<id>/ask/` and `/project/<id>/ask/<rag_id>/`) has exactly three
states, and the answer is never more than the current one:

1. **Fresh (no question yet).** The composer leads: a single question box with a
   legal-domain placeholder. Nothing else competes for attention.
2. **Analyzing.** The composer collapses to a compact one-line question bar; an
   "Analyzing N documents…" card plus skeletons _foreshadow the shape of the
   answer to come_ (a summary block, then decision cards), so the layout does
   not jump when results land.
3. **Answered.** The compact question bar stays at the top (with a "New
   question" affordance and follow-up suggestions, phrased in the language most
   of the answered decisions are written in — French, German or Italian — and
   not shown when that language is unknown), and directly beneath it the
   **answer is rendered top-down** — no tab to select, no decision to open.

The inversion is in state 3: the composer is demoted to a bar, and the answer
occupies the page.

## Reading order (what renders, top to bottom)

`RagResult` (`components/rag/rag-result.tsx`) composes the answer in the
jurist's reading order:

| Order | Component       | Shows                                                                                                                                                                                                                                                    |
| ----- | --------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| 1     | `AnswerVerdict` | **General considerations** (summary) as the hero, the closed-question verdict distribution (yes/no/maybe/mixed), aggregate answer confidence, the **key considerations** each traceable to the decision types that raised them, and the **rule of law**. |
| 2     | `ReportPanel`   | The extractable **Key elements** and **Statutes** tables, plus the **Word (.docx)** memo of the run (its question, summary, rule of law and every cited decision).                                                                                       |
| 3     | `SourceList`    | The cited decisions as an evidence rail — each `SourceCard` with its facts / subsumption / conclusion reasoning, verbatim citation (linking to `/document/<id>/?answer=<answer_id>`, where the cited sentences are highlighted), and confidence.         |

The three things the lawyers named — _considérations générales_, _éléments
clés_, _articles de loi_ — are items 1 and 2. **They are on screen the moment a
result loads: zero extra clicks.** The evidence they liked as _support_ (the
per-decision detail) is item 3, beneath the answer, where support belongs.

## Why this shape

- **Answer-first matches the task.** A lawyer asks a question to get an answer,
  not to browse a corpus. The page mirrors that: conclusion first, evidence
  under it, source detail one level down.
- **Traceable, not just fast.** Surfacing the answer up front does not hide the
  work: each key consideration carries the procedure types that raised it, and
  the pinpoint verifiability (claim → source) links the summary back to the
  cited passages. Fast to read, still auditable — the property a
  professional-stakes tool needs.
- **The layout never lurches.** The analyzing-state skeletons occupy the same
  boxes the answer will, so the reading position is stable from skeleton to
  result.
- **Export is where the reading ends.** By the time a jurist has read the answer
  and skimmed the tables, the Word export is right there in `ReportPanel` — the
  memo drops straight out of the surface they just read.

## Terminology

The interface speaks French by default, or German, Italian or English as the
user chooses ([ADR 0004](adr/0004-interface-languages.md)): the lawyers'
_éléments clés_ and _articles de loi_ are the « Éléments clés » and «
Dispositions légales » tables (**Key elements** and **Statutes** in English),
and the _considérations générales_ map to the `AnswerVerdict` hero (general
summary + key considerations). The _answer content_ speaks the language of the
decisions (French, German or Italian), as do the follow-up suggestions, the
labels of its reasoning (Faits, Subsomption, Conclusion) and the copied citation
(labels, date, quotation marks); the chrome around it follows the interface. The
corpus workflow avoids jargon: « Élargir aux décisions proches » (not « Itérer
»), a selection's « Étape 2 · 40 décisions » (worded in the interface language
from the step and document count the API sends), German « Themengruppe » (not «
Cluster ») and « Ancrage dans le texte » for the faithfulness score.

## Status

**Shipped** (in `components/rag/`): `RagResult`, `AnswerVerdict`, `ReportPanel`,
`SourceList` / `SourceCard`, `ConfidenceMeter`, the facts tables, follow-up
suggestions and the Word memo export. The three-state page flow is
`pages/ask-page.tsx`. All of it is covered by the frontend test suite and
validated locally (typecheck / lint / test / build).

**Remaining wiring (data, not layout):**

- A "still good law?" signal on each cited decision needs the citation graph
  built on the VM and the answer serializer to send it by `record_key` (see
  [adverse-authority](adverse-authority.md), Phase 3); the decision viewer's «
  Cited by » tab already shows the treatments.
- The aggregate confidence and per-decision faithfulness surface whatever the
  backend provides; richer confidence depends on the evaluation work in
  [rag-evaluation](rag-evaluation.md).

The IA itself is done: the answer is the page.

## One object: the dossier

A lawyer works on a **dossier** (« Dossier » in French, German and Italian, «
matter » in English), not on two products. Before, the app offered a « Recherche
» (a question in plain language → a verified memo) beside a « Projet » (a
Boolean query → a clustering map → selections → a question to each decision);
now both are dossiers, in one list, under one navigation
([ADR 0007](adr/0007-dossier-single-object.md)). Its four tabs became five steps
([ADR 0010](adr/0010-dossier-in-steps.md)), shown as a stepper on top of the
dossier, each with its state (done with a count, running, not yet with the
reason):

| Step           | Shows                                                                                                                                                              |
| -------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| **Question**   | The question, the key facts the lawyer answered, the courts and languages searched; edit the question, update                                                      |
| **Décisions**  | Every decision the searches found, with filters                                                                                                                    |
| **Thèmes**     | The decisions grouped by meaning: figures, theme map, themes and refinements, prepared on their own once the memo is stored                                        |
| **Interroger** | One question asked to each selected decision                                                                                                                       |
| **Réponse**    | The verified memo, its follow-ups, update, feedback and exports; « Sources » beside it: the statutes and decisions it cites, then those it read, with « Cité par » |

Step 3 is done ([ADR 0009](adr/0009-keyword-search-inside-the-dossier.md)): the
keyword (Boolean) search has no page of its own. « Thèmes » starts the analysis
of the decisions found or of a keyword query (sources, period, a query typed or
drafted from the question, the count of matching decisions), and « Nouvelle
analyse » replaces it. `/search/` redirects to `/dossiers/new/`.

**Information architecture (step 1).** The navigation has three entries:
**Dossiers** (the list, the landing page after sign-in), **Nouveau dossier** and
**Couverture** (the courts, dates and statutes indexed), plus the account menu.
« Projets », « En cours » and « Nouvelle recherche / Nouveau projet » are gone
as entries: the running items show their progress in the list, and the keyword
search is part of the dossier (step 3). A dossier is, for now, a presentation
over the existing models: a research (`LegalResearch`) is a dossier; a corpus
project (`Project`) is listed as a dossier with the badge « Analyse de corpus »
and opens as a corpus dossier (step 2, below). Step 1 changed no model or API.

The dossier pages follow the same three states as the questions page.

| Route                       | Page                            | Shows                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                           |
| --------------------------- | ------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `/dossiers/`                | `pages/dossiers-page.tsx`       | Every dossier, newest first (`components/dossier/dossier-list.tsx`, merged by `lib/dossiers.ts`): the research (paginated and filtered on the server, `?q=`) and the corpus analyses (the running and historical project lists, filtered on screen by name or query), each with its status, relative date and delete (on a pointer device, shown when the row is hovered or holds the focus; always on a touch screen); a follow-up research sits indented under its dossier when that dossier is listed, the group placed by its newest member; a running research shows a progress bar with percentage and stage, a running analysis its progress and a restart. While older research remains to load, only the analyses at least as recent as the oldest research shown are listed, so « Afficher plus » never inserts a row above one already shown.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                        |
| `/dossiers/new/`            | `pages/new-dossier-page.tsx`    | The composer (question box, Ctrl/⌘ + Enter, « Préciser les faits »: three to five key questions to answer before starting, example questions, language and source filters grouped by court level); `?q=` pre-fills it. Its footer links the coverage and the expert keyword search.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                             |
| `/dossiers/<id>/`           | `pages/dossier-page.tsx`        | The question, status and the memo's actions, then the steps of [ADR 0010](adr/0010-dossier-in-steps.md) (`components/dossier/dossier-stepper.tsx`: a `nav` of numbered buttons, the open one `aria-current="step"`, each with an icon and its state in words: done with a count (decisions found, themes, questions asked), running (the research's percentage, themes « En préparation »), not yet (focusable, `aria-disabled`, the reason as its description and `title`); scrolls sideways on a narrow screen). The step is in `?tab=` (`question`, `decisions`, `themes`, `ask`; the answer when absent), so a reload or a shared link opens it; the tabs of before are written again with the steps (`sources` → the answer with `?view=sources`, `caselaw` → `decisions`, `analysis` → `ask`, `?rag=` kept). Under a step, a hint opens the next one (« Voir les thèmes → »). While it loads, skeletons of the header, the stepper and the memo. Long titles (here, on the corpus dossier and on the decision page) stop after three lines, whole in their `title`. « Question »: the question, the facts given, the scope (courts and authorities, languages: « Tous » / « Toutes » when the research had no filter), « Modifier la question » and « Mettre à jour ». « Décisions » (`DossierDecisions`, `components/dossier/dossier-case-law.tsx`): every decision found (`search_trace.found` merged with the decisions read by `lib/found-decisions.ts`), best first, 50 at a time: reference, « Citée » / « Lue », court, date, title, outcome and holding when read, « Ouvrir », « À lire » and « Écarter » (`aria-pressed`; kept in this browser per dossier by `hooks/use-decision-choices.ts`, seeded from the research's own selection); once one is marked, a sticky bar sums the selection up with « Effacer » and « Mettre à jour avec ma sélection » (a confirmation, then `rerun` with `read` / `exclude` and the new dossier opens); filtered by words (accent-insensitive), what the memo did with it (cited, read, found not read), level and issue, sorted by relevance or date. « Thèmes » (`DossierThemes`): the corpus analysis ([ADR 0008](adr/0008-corpus-analysis-of-a-research.md)), started on its own when the memo is stored (the page keeps polling the research for up to a minute after its memo, until the analysis shows); while it runs, that the themes are being prepared, with its progress; then its figures, theme map (`components/project/theme-map.tsx`: SVG, neutral dots, the eight largest themes titled where they sit, the hovered theme in the accent colour, a tooltip per decision; a click picks it: its theme, « Ouvrir la décision », its neighbours in meaning highlighted and listed, « Interroger avec ses voisines »), themes (each with « Interroger ce thème ») and refinements (`components/project/project-overview-panel.tsx`, polled every 8 s until it ends); « Lancer » (the decisions found or a keyword query) only for a completed research without one (a research of before). « Interroger » (`components/dossier/dossier-analysis.tsx`; the question goes to the selection, a theme or a decision and its neighbours, chosen above it and kept in `?scope=`): before the themes, where to prepare them; while they are prepared, that it waits for them; then the questions (`components/rag/ask-panel.tsx`, the panel of the ask page) with, while no decision is selected, « Interroger les meilleurs documents » or « Voir tous les documents » (the selection page); the question shown is in `?rag=`. « Réponse »: while running, a six-step progress (planning → verifying) with the elapsed time and a line saying the lawyer can leave (the research goes on, the dossier waits in « Dossiers »), then what it has found so far, polled every ~2 s: the research plan (issues and facts to establish, labelled as not checked against the sources), the provisions found and each decision once read, its holding checked like the memo's (citations, quotes, amounts) with the relevance badge and verified passage; when done, a toggle « Mémo \| Sources (n) » (`?view=sources`), the memo with "Update" (a new run of the same question) and feedback; when failed, the error with retry and "edit the question". When the research watched finishes, a toast says so once (memo ready, or failed). The answer stays mounted when another step or « Sources » is open, so ticks and drafts survive a switch. « Sources » (`components/dossier/dossier-sources.tsx`, from the memo JSON, no request): the cited articles (heading, why they matter, link to Fedlex or SILGENEVE), the cited decisions, the decisions read but not cited (court, date, outcome, holding, the verified quote with its pinpoint, « Ouvrir la décision » at the passage and « Cité par », `?view=cited-by` of the decision viewer), then the articles found but not cited. |
| `/dossiers/corpus/<id>/`    | `pages/corpus-dossier-page.tsx` | A keyword-search project as a dossier: name, query, status, « Voir tous les documents » and « Interroger les meilleurs documents » (which opens « Interroger »), then the same stepper with the two steps it has: « Thèmes » (figures, theme map, themes, refinements; « En préparation » while the project runs) and « Interroger » (as above, not yet while the project runs). The step is in `?tab=` (`ask`; the themes when absent); `?tab=analysis` of before opens « Interroger » and `?tab=caselaw` the themes. `/project/<id>/` redirects here; a project analysing a research opens that research's dossier, at the same step.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                         |
| `/decision/<source>/<key>/` | `pages/decision-page.tsx`       | The full text of any case-law decision: court, level, citation, date, language, link to the original, copy citation, an accent-insensitive find-in-text (`?q=` highlights a memo quote and jumps to it), clickable cited decisions and statute articles, section jump links when known (the focus moves to the section), the subsequent history at the top (set aside, partly set aside or dismissed on appeal, with the operative words), a « Cited by (N) » tab (`?view=cited-by`, loaded once opened) and "Research from this decision" (the new dossier page, pre-filled). A statute article's popover links its page.                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                      |
| `/statute/<act>/<article>/` | `pages/statute-page.tsx`        | A statute article (`?lang=` fr, de or it, a switch for the federal ones; `act` an abbreviation, an SR number or a Geneva rsGE number): SR number and version, the text by paragraph and letter, the link to Fedlex or SILGENEVE, the Onlinekommentar.ch commentaries with their attribution (authors, editors, suggested citation, link, CC BY 4.0, machine translation noted) and « Décisions qui appliquent cet article », 20 a page with their outcome and the citing passage (not yet for Geneva articles). Opened from the article popover of a decision and from each article of the memo (« Ouvrir la page de l'article »).                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                              |

The pages of before the dossiers redirect, in Django (302, for bookmarks and
e-mailed links) and in the router: `/research/` to `/dossiers/` (with `?q=`, to
`/dossiers/new/?q=…`), `/research/<id>/` to `/dossiers/<id>/` (query string
kept), `/running/` and `/projects/` to `/dossiers/`.

The memo (`components/research/memo-view.tsx`) has three parts, in the order of
the note exported in Word and PDF (`literev/libs/research/report.py`), and shows
everything: what the note leaves out is collapsed, printed and copied in full;
the contract is in [legal-research.md](legal-research.md), `/dossiers/:id` and «
The note and the full dossier ». Page 1, « L'essentiel », is what a lawyer reads
before a call: the answer, at most three scenarios, the amount (a range, or why
it cannot be determined), what to do with its deadline: at most three steps,
forfeiture first and marked, each with its short deadline and its basis, then a
pointer to « Procédure et délais », which has them in full; the main risk, the
chances (a neutral three-step gauge with its reason and a note that it is an
estimate, never a guarantee) and one line in plain words on what the checks
found, removed and left to verify. The body follows the note: the analysis by
issue (its analysis, the provisions it cites as markers whose hover shows the
article, its conclusion, then « Pour » and « Contre »: the arguments and risks
sharing the most sources with it, `lib/research-memo.ts`; an issue three
quarters of whose sources, two at least, the procedure or the next steps cite
collapses its analysis under its conclusion and points to « Procédure et délais
»), the arguments for that fit no issue, the quantum (one row per head of claim,
awarded comparables only), the risks and opposing arguments that fit no issue,
procedure and deadlines (every time limit: the steps, short deadline in bold
then the full one, and under « Autres actions » every next step that is not a
step, page 1's included, with trigger and authority), « À compléter » (questions
and documents by theme, the documents a checklist to tick), the limits of the
research and « Projet d'acte » (the draft prayers for relief and the pleading
outline beside them). The appendix holds the evidence: A the decisions (the
cited ones as cards with outcome, facts, holding, verified quote opening the
viewer at its passage, every other point with its rule and pinpoint, and the
assistant's assessment; the others in a table with their outcome, holding,
facts, stance and former-law note; "not relevant" feedback), B the statutory
texts (cited paragraph, Fedlex link, the whole article collapsed, then the
provisions found but not cited), C every amount with its kind, D method and
verification (coverage per court level, sources without results, unsupported
sentences, the verifier's remarks, then every query, semantic search and dropped
query, one line each, collapsed). Long lists collapse behind their count on
screen and print in full: the print, the full dossier and the copied text leave
nothing out. On a phone each table row becomes a block whose cells carry their
column name, so nothing scrolls sideways. Every label comes from one table,
`lib/memo-labels.json`, in the memo's language (fr/de/it/en), shared with the
Word and PDF exports; the app chrome stays English. `[L1]` / `[S1]` markers
become chips that scroll to and highlight the cited item, and offer a "back to
the text" button; on hover or keyboard focus they open a preview card (holding
and verified quote, or the article text) with links to the passage, the memo
item or Fedlex — Tab enters the card, Tab past its last link moves on in the
text, Escape closes it. The Markdown fields are parsed by `lib/markdown.ts` into
a small, bounded syntax tree rendered as React elements — never as HTML — so
model output cannot inject markup, and only http(s), mailto and app paths reach
a link (any other bracketed text stays as written). Actions: copy as text (same
order), « Exporter » (the note or the full dossier, in Word or PDF), print
(chrome hidden, collapsed parts expanded, citations and dates spelled out), a
follow-up question (linked through `parent`, with the memo's suggested questions
as one-click chips).

## The shell around the answer

The look and feel serves the same principle: nothing between the lawyer and the
question.

- **Navigation** (`components/layout/`). One list of pages
  (`components/layout/nav-items.ts`, built on `lib/routes.ts`) feeds the
  sidebar, the mobile drawer, the top bar's location trail and the command
  palette. Three entries: "Matters" (« Dossiers »), "New matter" (« Nouveau
  dossier ») and "Source coverage"; a decision, a statute article, a corpus
  project and its documents keep "Matters" current. Under the navigation, the
  expanded desktop rail lists the five latest dossiers (« Récents », from the
  research list the dossier page and the palette share; hidden when collapsed).
  On desktop the sidebar collapses to an icon rail (tooltips carry the labels;
  the choice is kept in `localStorage`, read and written defensively); on small
  screens it is a modal drawer that closes on navigation and when the window
  grows wide enough for the rail. The top bar is sticky and translucent: where
  the page sits ("Matters › Matter", from `xl` only), a wide search button in
  the middle that opens the palette ("Search a matter, a decision, a question…",
  with its shortcut ⌘K or Ctrl K) and the account menu, which holds the
  interface language and the theme switch; signed-out visitors see the language
  menu and the theme switch instead. A "Skip to content" link leads to `<main>`.
  (Labels are quoted here in English; the interface shows them in the chosen
  language.)
- **Account menu.** "Account" opens `/accounts/` (e-mail addresses, password,
  two-factor authentication with its QR code and recovery codes); "Sign out"
  ends the session through allauth's headless API
  (`DELETE /_allauth/browser/v1/auth/session`) and reloads the landing page. The
  sign-in, sign-up and password-reset pages are React pages too (no app shell: a
  brand panel beside the form), see
  [ADR 0003](adr/0003-account-pages-in-react.md).
- **Command palette** (`components/command/command-palette.tsx`, ⌘K / Ctrl+K or
  the top bar's button, loaded on first use). One box to jump to any page open a
  recent dossier (the research list API, filtered on the server and accent- and
  case-insensitively on screen), ask the typed text as a new question
  (`/dossiers/new/?q=…`, which opens the composer pre-filled even when already
  on the page) or switch the theme. Typed text that reads as a question (a
  question mark, or several words) puts "Ask" first. It is a Radix dialog with a
  WAI-ARIA combobox and listbox: the focus stays in the box, the arrow keys move
  the active option (`aria-activedescendant`), Enter runs it, Escape closes.
- **Landing page** (`pages/landing-page.tsx`, signed-out visitors): the research
  assistant first — "Ask a legal question. Get a verified research memo." — with
  an HTML/CSS illustration of a memo (a decorative mock, hidden from assistive
  technology, quoting the real art. 273 al. 1 CO), how a research runs, what is
  verified, what the memo contains for practice, and corpus review as a
  secondary tool. No team, partners, testimonials or figures that the product
  cannot back.
- **Dossier pages.** The composer is one box: the question, then a toolbar with
  the filters and "Start research"; the box lights up while the question has the
  focus. The question can be asked in French, German, Italian or English, and
  the memo answers in its language. The dossier list is a single list with empty
  states for "no dossier yet" and "nothing matches". The memo and decision pages
  open with a status line, a serif title, the question as a quote, and one
  toolbar for their actions (sticky under the top bar on the dossier, the
  Word/PDF export as its main button); below `xl`, where the memo's table of
  contents has no column, a "Contents" menu replaces it; the decision's
  find-in-text bar floats under the top bar, and its text is set at a reading
  width. On a phone, the coverage page shows each source as a card (its name,
  then its figures as a definition list) instead of a table.
- **Languages** (`src/i18n/`, [ADR 0004](adr/0004-interface-languages.md)).
  Every string of the interface (pages, toasts, empty states, errors,
  `aria-label`s, page titles, form validation) comes from a typed catalog in
  `src/i18n/messages/`, in French, German, Italian and English; an entry missing
  a language fails `tsc`. Components call `useT(catalog)`, helpers
  `translator(catalog)`; dates, numbers, percentages and lists follow `fr-CH`,
  `de-CH`, `it-CH` or `en-GB`. The language menu sits in the top bar, on the
  landing page and on the sign-in pages (the command palette lists the languages
  too); the choice is kept in `localStorage` and set on `<html lang>`, and a
  first visit starts from the browser's language among the four, else French.
  Memos, their labels and their Word export keep the memo's language; messages
  written by the backend are shown as sent.
- **Design tokens** (`src/index.css`, Tailwind 4 `@theme`). The gold brand
  primary stays `42 91% 61%`, with `text-primary-text` for gold text. Red text
  uses `text-destructive-text` (the red fill stays `destructive`), which reads
  at AA contrast in light, dark and print; `src/test/theme-css.test.ts` checks
  it with the other text tokens. Surfaces use soft, layered shadows
  (`shadow-soft`, `shadow-elevated`), larger radii and a cool neutral palette.
- **Motion.** A page that uses `components/layout/page-transition.tsx`
  cross-fades in and out through React's `<ViewTransition>` (navigation runs in
  a transition, so the browser's View Transitions apply where supported). React
  Router's own `viewTransition` option needs a data router, which the app does
  not use. Everything that moves — route transitions, the drawer, the palette,
  the skeletons' shimmer — stops when the user prefers reduced motion.
