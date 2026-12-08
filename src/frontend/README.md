# LiteRev Legal — Frontend

The lawyer-facing single-page application of LiteRev Legal. Django serves it
through the `generic.html` shell and keeps authentication and access control.

## Stack

| Concern         | Choice                                             |
| --------------- | -------------------------------------------------- |
| Build tool      | Vite 8 (Rolldown); Node ≥22.22                     |
| Language        | TypeScript 6 (strict)                              |
| UI runtime      | React 19 + React Router 7                          |
| Styling         | Tailwind CSS 4 (CSS-first `@theme`, `src/index.css`) |
| Components      | shadcn/ui-style primitives on Radix UI (`radix-ui`) |
| Data fetching   | TanStack Query 5                                   |
| Icons           | lucide-react                                       |
| Lint            | ESLint 10 flat config, React Compiler hook rules   |
| Tests           | Vitest 5 + Testing Library                         |

## How it integrates with Django

The build reproduces the layout the Django template tag
(`literev.templatetags.frontend.frontend_static`) reads:

- Output goes to `src/frontend/build/`.
- Assets are emitted under `build/static/js/` and `build/static/css/` with
  hashed filenames.
- `build/asset-manifest.json`, written by a small Vite plugin (see
  `vite.config.ts`), maps `main.js` / `main.css` to `/static/...` paths.
- `collectstatic` flattens `build/static/*` into Django's static root.
- `public/static/` (the favicon) is copied to `build/static/` as is, so it is
  served at `/static/` by Django and by `npm run dev`. The fonts (Inter and Lora,
  `@fontsource-variable/*`) are imported at the top of `src/index.css` and
  bundled under `build/static/media/`; no font is fetched from a CDN.

Django injects the bootstrap context into `#context-data` and the CSRF token
into `<meta name="csrf-token">`; `src/lib/context.ts` and `src/lib/api-client.ts`
read them. The context holds the API endpoints (django-allauth's headless API
among them, `api.authBase`), the user, whether sign-up is open
(`auth.signupOpen`), the case-law sources and the Django messages to show
once; the app's own page paths are in `src/lib/routes.ts`, the account pages
included, and `literev/urls.py` serves the same paths so a reload or a shared
link works. The account pages (sign-in with the two-factor step, sign-up,
password reset, e-mail confirmation, and `/accounts/` for e-mail addresses,
password and two-factor authentication) call allauth's headless API through
`src/api/auth.ts`.

## Commands

```bash
npm install        # install dependencies
npm run dev        # Vite dev server (proxies /api and /_allauth to :8000)
npm run build      # typecheck + production build into build/
npm run lint       # ESLint
npm test           # Vitest
npm run test:coverage
```

`makim reactjs.install`, `makim reactjs.build` and `makim django.collectstatic`
call `npm install` / `npm run build` here.

## Structure

```
src/
  app/            App root, router, and global providers
  api/            Typed API modules (one per backend domain)
  components/
    ui/           Design-system primitives (button, card, dialog, ...)
    layout/       App shell: sidebar, topbar, theme toggle, user menu
    auth/         Client-side auth guard mirroring Django login
    common/       Shared building blocks (page header, ...)
  hooks/          Theme, toast, and app-context hooks
  lib/            api-client, context, routes, query client, utils
  pages/          Route pages
  test/           Vitest setup and tests
```

## Development against a running backend

Run Django on `:8000`, then `npm run dev`. The Vite dev server proxies `/api`,
`/_allauth` (sign-in and account requests) and `/status` to the backend. When no Django-injected context is
present, `getAppContext()` falls back to sensible defaults so the app still
renders.
