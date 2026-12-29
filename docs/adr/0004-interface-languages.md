# ADR 0004 — Interface in French, German, Italian and English, from typed catalogs

- **Status:** Accepted
- **Date:** 2026-12-09
- **Deciders:** LiteRev maintainers
- **Supersedes:** —

## Context

The users are Swiss lawyers. The decisions they read are in French, German or
Italian, research memos answer in the language of the question, and the
project RAG answers in the decision's language, but the React interface around
all of it was English only. Its strings were literals spread over pages,
components, toasts, `aria-label`s, page titles and form validation, with dates
in `en-GB` and numbers in `en-US`.

The app has about 800 interface messages, four languages, and a strict
TypeScript build. Nothing in it needs message extraction, translation
platforms, lazy-loaded locale bundles or ICU message syntax beyond plurals.

## Decision

1. **Four languages, French by default.** `fr`, `de`, `it`, `en`; their
   `Intl` locales are `fr-CH`, `de-CH`, `it-CH` and `en-GB`
   (`src/frontend/src/i18n/locale.ts`).
2. **Typed catalogs, no library.** Messages live in
   `src/frontend/src/i18n/messages/*.ts`, one catalog per area (`common`,
   `shell`, `palette`, `auth`, `account`, `landing`, `research`, `decision`,
   `search`, `coverage`, `corpus`). An area catalog is imported only by the
   code of its area, so a lazily loaded page or the command palette brings its
   messages with it; `common` and `shell` are the only ones in the main bundle.
   Each is declared with `defineMessages`, whose
   constraint makes every entry carry all four languages: an entry missing one
   fails `tsc`. A counted entry carries `{ one, other }` forms per language,
   chosen by `Intl.PluralRules`, and its key only accepts a call with
   `{ count }`. A key that does not exist in the catalog fails `tsc` too.
3. **`useT(catalog)` in components, `translator(catalog)` elsewhere.** Both
   return `t(key, vars?, locale?)` over the catalog and the shared `common`
   messages. `{name}` placeholders are filled from `vars`, numbers formatted
   per locale; `rich(template, nodes)` puts React elements where placeholders
   were left (a bold count, a `<kbd>`). `formatDate`, `formatNumber`,
   `formatPercent`, `formatDecimal` (`lib/utils.ts`), `formatList` and
   `languageName` (`i18n/format.ts`) read the current language.
4. **The language is a small store outside React** (`getLocale`, `setLocale`,
   `subscribeLocale`; `useLocale` reads it through `useSyncExternalStore`), so
   plain functions such as `errorMessage` and the API client translate too,
   and every component re-renders when it changes, with no reload. It starts
   from the stored choice, else the first browser language among the four,
   else French; it is kept in `localStorage` (`literev-language`, every access
   in `try`/`catch`) and mirrored on `<html lang>`.
5. **The choice is made in the browser.** A language menu sits in the top bar,
   on the landing page and on the sign-in pages; the command palette lists the
   four languages too. The server does not know it.
6. **Content keeps its own language.** A research memo, its section labels
   (`lib/research-labels.ts`, `memo-labels.json`) and its Word export follow
   the memo's language; a RAG answer, its follow-up suggestions, its
   Faits/Subsomption/Conclusion labels and its copied citation (labels, date,
   quotation marks) follow the decision's; a decision's outcome, section names
   and the headings that come
   from the decision or article language stay in that language. Only the
   chrome around them follows the interface. Messages written by the backend
   (API errors, Django `messages`) are shown as sent; a corpus project's step
   comes as its code (`Project.step`) and is worded by the interface
   (`lib/project-steps.ts`).

## Consequences

- Adding a string means adding an entry in four languages; `tsc` refuses the
  build until all four are there. `src/test/i18n.test.tsx` checks what types
  cannot: every language of an entry has the same placeholders and is not
  empty, German uses « ss » (never « ß »), and no area catalog redefines a
  `common` key.
- The reader is addressed formally in every language: « vous », « Sie » and,
  in Italian, « Lei » (Verifichi, Riprovi, la sua domanda). Italian headings
  are nouns (« Reimpostazione della password »), short button and menu labels
  imperatives (« Seleziona », « Riprova »). English uses British spelling
  (analysed, criticised), and « research » is uncountable.
- The Vitest suite runs in French (`test/setup.ts` resets the language before
  each test), so tests assert the strings users see by default.
- German and Italian wording needs a native reader's check before it is
  relied on in front of clients.
- Backend messages stay in English or French until the backend reads the
  language (`Accept-Language` or a user preference); the language choice
  stays per browser until then. Since 29 December 2026 the account API
  (`/_allauth/`) does: its errors and e-mails follow the interface's
  `Accept-Language` (`literev/account_language.py`).

## Alternatives considered

- **react-i18next / FormatJS (react-intl) / Lingui.** Mature, but they bring a
  runtime dependency (and for Lingui a compile step), JSON resources outside
  the type system unless typed separately, and features the app does not use
  (namespaces loaded over the network, ICU select, extraction). A missing
  German message would be a runtime fallback, not a build error.
- **One JSON file per language.** Keeps translators out of TypeScript, but a
  key missing in one file is only caught by a test, and the four versions of a
  message are in four files instead of side by side.
- **Server-side language (Django `LocaleMiddleware`, a user profile field).**
  Would let e-mails and API messages follow the user, but needs a migration and
  backend translation work; left for later (see `HANDOFF.md`).
- **Translate memo labels with the interface.** A memo is a document written
  in the question's language and exported to Word; mixing an English interface
  language into its headings would make the page and the export disagree.
