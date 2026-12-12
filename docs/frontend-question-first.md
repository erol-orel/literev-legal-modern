# Question-first frontend: the answer is the page

The design principle for the research surface: **a jurist types a question and
the answer is the page.** The general considerations (*considérations
générales*), the verdict, and the extractable tables are the first thing on
screen — not something reached by drilling into a document. Everything else
(the cited decisions, the per-decision reasoning, the export) is arranged
beneath that answer in the order a lawyer actually reads.

This is the frontend the demo feedback asked for ("show the *considérations
générales* immediately", "reinvent the frontend"). The structure below is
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

Five clicks to reach the thing they came for. The *content* tested well — the
lawyers liked the *considérations générales*, the *tableau des éléments clés*,
and the *tableau des articles de loi* — but the **information architecture put
those behind the evidence instead of in front of it.** The fix is not more
features; it is inverting the reading order.

## The flow: three states, zero drilling

The questions page (`src/frontend/src/pages/ask-page.tsx`, at
`/project/<id>/ask/` and `/project/<id>/ask/<rag_id>/`) has exactly three
states, and the answer is never more than the current one:

1. **Fresh (no question yet).** The composer leads: a single question box with
   a legal-domain placeholder. Nothing else competes for attention.
2. **Analyzing.** The composer collapses to a compact one-line question bar; an
   "Analyzing N documents…" card plus skeletons *foreshadow the shape of the
   answer to come* (a summary block, then decision cards), so the layout does
   not jump when results land.
3. **Answered.** The compact question bar stays at the top (with a "New
   question" affordance and follow-up suggestions, phrased in the language most
   of the answered decisions are written in — French, German or Italian — and
   not shown when that language is unknown), and directly beneath it the
   **answer is rendered top-down** — no tab to select, no decision to open.

The inversion is in state 3: the composer is demoted to a bar, and the answer
occupies the page.

## Reading order (what renders, top to bottom)

`RagResult` (`components/rag/rag-result.tsx`) composes the answer in the jurist's
reading order:

| Order | Component        | Shows                                                                          |
| ----- | ---------------- | ------------------------------------------------------------------------------ |
| 1     | `AnswerVerdict`  | **General considerations** (summary) as the hero, the closed-question verdict distribution (yes/no/maybe/mixed), aggregate answer confidence, the **key considerations** each traceable to the decision types that raised them, and the **rule of law**. |
| 2     | `ReportPanel`    | The extractable **Key elements** and **Statutes** tables, plus the **Word (.docx)** memo of the run (its question, summary, rule of law and every cited decision). |
| 3     | `SourceList`     | The cited decisions as an evidence rail — each `SourceCard` with its facts / subsumption / conclusion reasoning, verbatim citation (linking to `/document/<id>/?answer=<answer_id>`, where the cited sentences are highlighted), and confidence. |

The three things the lawyers named — *considérations générales*, *éléments
clés*, *articles de loi* — are items 1 and 2. **They are on screen the moment a
result loads: zero extra clicks.** The evidence they liked as *support* (the
per-decision detail) is item 3, beneath the answer, where support belongs.

## Why this shape

- **Answer-first matches the task.** A lawyer asks a question to get an
  answer, not to browse a corpus. The page mirrors that: conclusion first,
  evidence under it, source detail one level down.
- **Traceable, not just fast.** Surfacing the answer up front does not hide the
  work: each key consideration carries the procedure types that raised it, and
  the pinpoint verifiability (claim → source) links the summary back to the
  cited passages. Fast to read, still auditable — the property a
  professional-stakes tool needs.
- **The layout never lurches.** The analyzing-state skeletons occupy the same
  boxes the answer will, so the reading position is stable from skeleton to
  result.
- **Export is where the reading ends.** By the time a jurist has read the
  answer and skimmed the tables, the Word export is right there in
  `ReportPanel` — the memo drops straight out of the surface they just read.

## Terminology

The interface speaks French by default, or German, Italian or English as the
user chooses ([ADR 0004](adr/0004-interface-languages.md)): the lawyers'
*éléments clés* and *articles de loi* are the « Éléments clés » and
« Dispositions légales » tables (**Key elements** and **Statutes** in English),
and the *considérations générales* map to the `AnswerVerdict` hero (general
summary + key considerations). The *answer content* speaks the language of the
decisions (French, German or Italian), as do the follow-up suggestions, the
labels of its reasoning (Faits, Subsomption, Conclusion) and the copied
citation (labels, date, quotation marks); the chrome around it follows the
interface.

## Status

**Shipped** (in `components/rag/`): `RagResult`, `AnswerVerdict`,
`ReportPanel`, `SourceList` / `SourceCard`, `ConfidenceMeter`, the facts
tables, follow-up suggestions and the Word memo export. The three-state page
flow is `pages/ask-page.tsx`. All of it is covered
by the frontend test suite and validated locally (typecheck / lint / test /
build).

**Remaining wiring (data, not layout):**

- A "still good law?" signal on each cited decision needs the citation graph
  built on the VM and the answer serializer to send it by `record_key` (see
  [adverse-authority](adverse-authority.md), Phase 3); the decision viewer's
  « Cited by » tab already shows the treatments.
- The aggregate confidence and per-decision faithfulness surface whatever the
  backend provides; richer confidence depends on the evaluation work in
  [rag-evaluation](rag-evaluation.md).

The IA itself is done: the answer is the page.

## The research assistant applies the same shape

The legal research assistant ([legal-research](legal-research.md)) needs no
project: it is the first item of the sidebar, and both `/` and the login
redirect land on it. It follows the same three states.

| Route                       | Page                             | Shows                                                                                                                                                                                                        |
| --------------------------- | -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| `/research/`                | `pages/research-page.tsx`        | The composer (question box, Ctrl/⌘ + Enter, « Préciser les faits »: three to five key questions to answer before starting, example questions, language and source filters grouped by court level) and the previous research with status, relative date, a progress bar with percentage and stage while one is pending or running, and delete, paginated and filtered on the server, polled only while one is running. |
| `/research/<id>/`           | `pages/research-detail-page.tsx` | While running, a six-step stepper (planning → verifying) with the elapsed time and the percentage in the tab title, then what it has found so far, polled every ~2 s: the research plan (issues and facts to establish, labelled as not checked against the sources), the provisions found and each decision once read, its holding checked like the memo's (citations, quotes, amounts) with the relevance badge and verified passage; when done, the memo with "Update" (a new run of the same question) and feedback; when failed, the error with retry and "edit the question". |
| `/decision/<source>/<key>/` | `pages/decision-page.tsx`        | The full text of any case-law decision: court, level, citation, date, language, link to the original, copy citation, an accent-insensitive find-in-text (`?q=` highlights a memo quote and jumps to it), clickable cited decisions and statute articles, section jump links when known (the focus moves to the section), the subsequent history at the top (set aside, partly set aside or dismissed on appeal, with the operative words), a « Cited by (N) » tab (`?view=cited-by`, loaded once opened) and "Research from this decision". |

The memo (`components/research/memo-view.tsx`) has three parts, in the order of
the note exported in Word and PDF (`literev/libs/research/report.py`), and shows
everything: what the note leaves out is collapsed, printed and copied in full;
the contract is in [legal-research.md](legal-research.md), `/research/:id` and «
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
as one-click chips) and "open as project", which opens `/search/?q=<question>`.

## The shell around the answer

The look and feel serves the same principle: nothing between the lawyer and
the question.

- **Navigation** (`components/layout/`). One list of pages
  (`components/layout/nav-items.ts`, built on `lib/routes.ts`) feeds the
  sidebar, the mobile drawer, the top bar's location trail and the command
  palette. Research comes first, as a featured entry; "New project",
  "Running" and "Projects" follow under a "Corpus review" group. On desktop
  the sidebar collapses to an icon rail (tooltips carry the labels; the
  choice is kept in `localStorage`, read and written defensively); on small
  screens it is a modal drawer that closes on navigation and when the window
  grows wide enough for the rail. The top bar is sticky and translucent:
  where the page sits ("Research › Memo"), the palette button, the language
  menu, the theme switch and the account menu. A "Skip to content" link leads
  to `<main>`. (Labels are quoted here in English; the interface shows them in
  the chosen language.)
- **Account menu.** "Account" opens `/accounts/` (e-mail addresses, password,
  two-factor authentication with its QR code and recovery codes); "Sign out"
  ends the session through allauth's headless API
  (`DELETE /_allauth/browser/v1/auth/session`) and reloads the landing page.
  The sign-in, sign-up and password-reset pages are React pages too (no app
  shell: a brand panel beside the form), see
  [ADR 0003](adr/0003-account-pages-in-react.md).
- **Command palette** (`components/command/command-palette.tsx`, ⌘K / Ctrl+K
  or the top bar's button, loaded on first use). One box to jump to any page,
  open a recent research (the list API, filtered on the server and accent-
  and case-insensitively on screen), ask the typed text as a new question
  (`/research/?q=…`, which opens the composer pre-filled even when already on
  the page) or switch the theme. It is a Radix dialog with a WAI-ARIA
  combobox and listbox: the focus stays in the box, the arrow keys move the
  active option (`aria-activedescendant`), Enter runs it, Escape closes.
- **Landing page** (`pages/landing-page.tsx`, signed-out visitors): the
  research assistant first — "Ask a legal question. Get a verified research
  memo." — with an HTML/CSS illustration of a memo (a decorative mock, hidden
  from assistive technology, quoting the real art. 273 al. 1 CO), how a
  research runs, what is verified, what the memo contains for practice, and
  corpus review as a secondary tool. No team, partners, testimonials or
  figures that the product cannot back.
- **Research pages.** The composer is one box: the question, then a toolbar
  with the filters and "Start research"; the box lights up while the question
  has the focus. The question can be asked in French, German, Italian or
  English, and the memo answers in its language. The history is a single
  list with empty states for "no research yet" and "nothing matches". The memo
  and decision pages open with a status line, a serif title, the question as
  a quote, and one toolbar for their actions; the decision's find-in-text bar
  floats under the top bar, and its text is set at a reading width.
- **Languages** (`src/i18n/`, [ADR 0004](adr/0004-interface-languages.md)).
  Every string of the interface (pages, toasts, empty states, errors,
  `aria-label`s, page titles, form validation) comes from a typed catalog in
  `src/i18n/messages/`, in French, German, Italian and English; an entry
  missing a language fails `tsc`. Components call `useT(catalog)`, helpers
  `translator(catalog)`; dates, numbers, percentages and lists follow `fr-CH`,
  `de-CH`, `it-CH` or `en-GB`. The language menu sits in the top bar, on the
  landing page and on the sign-in pages (the command palette lists the
  languages too); the choice is kept in `localStorage` and set on
  `<html lang>`, and a first visit starts from the browser's language among the
  four, else French. Memos, their labels and their Word export keep the memo's
  language; messages written by the backend are shown as sent.
- **Design tokens** (`src/index.css`, Tailwind 4 `@theme`). The gold brand
  primary stays `42 91% 61%`, with `text-primary-text` for gold text. Red
  text uses `text-destructive-text` (the red fill stays `destructive`), which
  reads at AA contrast in light, dark and print; `src/test/theme-css.test.ts`
  checks it with the other text tokens. Surfaces use soft, layered shadows
  (`shadow-soft`, `shadow-elevated`), larger radii and a cool neutral palette.
- **Motion.** A page that uses `components/layout/page-transition.tsx`
  cross-fades in and out through React's `<ViewTransition>` (navigation runs
  in a transition, so the browser's View Transitions apply where supported).
  React Router's own `viewTransition` option needs a data router, which the
  app does not use. Everything that moves — route transitions, the drawer,
  the palette, the skeletons' shimmer — stops when the user prefers reduced
  motion.
