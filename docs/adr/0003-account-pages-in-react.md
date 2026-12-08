# ADR 0003 — Account pages in React, on django-allauth's headless API

- **Status:** Accepted
- **Date:** 2026-12-08
- **Deciders:** LiteRev maintainers
- **Supersedes:** —

## Context

Every page of the app was a React page except the account pages: sign-in (with
its two-factor step), sign-up, password reset, sign-out and the two-factor
settings. Those were django-allauth's server-rendered templates, overridden
under `literev/templates/account/`, `allauth/` and `mfa/` and styled with the
React app's Tailwind classes (`@source` on the templates, an `auth_forms`
template filter for the widgets). They looked like the app but were not part
of it: a second layout, form errors rendered by Django, no theme toggle, a
two-factor settings page split over several allauth screens, and every change
to the design had to be made twice.

django-allauth 65 has a headless mode: the same flows (rate limits,
two-factor stage, reauthentication, e-mail verification, sign-up adapter and
form) behind a JSON API for browser clients, running on the session cookie and
CSRF token.

## Decision

1. **allauth serves no HTML.** `allauth.headless` with `HEADLESS_ONLY = True`
   and the `browser` client only, mounted at `/_allauth/`. The React app calls
   `/_allauth/browser/v1/` (`api.authBase` in the bootstrap context) through
   `src/frontend/src/api/auth.ts`, with the session cookie and the
   `X-CSRFToken` of the React shell, like the rest of the API.
2. **The account pages are React pages** at the paths allauth used:
   `/accounts/login/`, `/accounts/signup/`, `/accounts/password/reset/`,
   `/accounts/password/reset/key/<key>/`, `/accounts/confirm-email/<key>/` and
   `/accounts/` (e-mail addresses, password and two-factor authentication on
   one page). Django serves the shell there (`literev/urls.py`); `LOGIN_URL`
   is `/accounts/login/`, so signed-out visitors and the Django admin
   (`secure_admin_login`) land on the React sign-in with `?next=`.
   `HEADLESS_FRONTEND_URLS` makes the e-mailed links open these pages.
3. **Signing in ends with a full page load** of `next` (a path of this site,
   checked by `safeNext`) or `/research/`: Django rotates the CSRF token at
   sign-in, and the app restarts with the new session and token.
4. **Sensitive changes ask for the password again.** allauth answers 401 with a
   `reauthenticate` flow when the last password check is older than five
   minutes; the account page asks for the password, posts it to
   `auth/reauthenticate` and retries once.
5. **The QR code of the authenticator app is drawn in the browser** with `uqr`
   (MIT, no dependencies), as SVG squares, dark on white in both themes.
6. **No "Remember me".** Headless sign-in ignores `ACCOUNT_SESSION_REMEMBER`,
   so `SESSION_EXPIRE_AT_BROWSER_CLOSE = True` keeps the old default (the box
   was unticked): a session ends with the browser, and at the latest
   `SESSION_COOKIE_AGE` after its last save.

## Consequences

- `generic.html` and `head.html` are the only Django templates left; the
  allauth templates, `logo.html`, the `auth_forms` filter and the Tailwind
  `@source` on the templates are gone.
- allauth's URL names (`account_login`, `account_logout`, `mfa_index`, …) no
  longer exist, and `/accounts/logout/`, `/accounts/2fa/` and
  `/accounts/email/` answer 404. The bootstrap context has no `urls` map any
  more; it says whether sign-up is open (`auth.signupOpen`).
- Signing out is `DELETE /_allauth/browser/v1/auth/session` from the account
  menu.
- Two-factor authentication cannot be set up while an address of the account
  is unconfirmed (allauth answers 409). Users whose address was never
  confirmed confirm it from the account page first.
- allauth's e-mail page created the `EmailAddress` row of `User.email` when it
  was opened; the headless API does not. Users created outside allauth
  (`createsuperuser`, the admin) get that row at sign-in instead
  (`literev/libs/account_emails.py`), unconfirmed and primary unless another
  address is, so the account page lists their address and can confirm it.
- The e-mails allauth sends keep allauth's text templates; only their links
  change.
- Upgrading django-allauth now means checking the headless API's responses
  (`src/frontend/src/api/auth.ts` reads `status`, `data`, `errors`, `meta` and
  `data.flows`). `literev/tests/test_auth_pages.py` exercises the flows through
  the API as a browser would (CSRF enforced, token from the shell).

## Alternatives considered

- **Keep the server-rendered templates.** Two layouts, two form systems and
  every account change in Django templates; the two-factor settings stay a
  sequence of allauth screens.
- **A custom DRF auth API.** It would re-implement what allauth already does
  and tests (rate limits, the two-factor stage, reauthentication, e-mail
  verification, password-reset tokens), and get security details wrong.
- **Token authentication (`app` client of headless).** Not needed: the app is
  served by Django on the same origin, and session cookies plus CSRF are what
  the rest of the API uses. Tokens would also have to be stored in the browser.
- **A server-rendered QR code** (an extra endpoint using `qrcode`). The secret
  would cross the network a second time, for no gain over drawing it locally.
