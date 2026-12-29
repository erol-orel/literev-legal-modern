/**
 * Client of django-allauth's headless API for browsers
 * (`/_allauth/browser/v1/`, `api.authBase` in the bootstrap context). It
 * signs in and out, creates accounts, resets passwords, confirms e-mail
 * addresses and manages the signed-in user's e-mails, password and second
 * factor. Like the rest of the API it runs on the session cookie with the
 * `X-CSRFToken` header.
 *
 * allauth answers `{status, data?, errors?, meta?}`. A 401 is not always a
 * failure: it also says that a step remains (a two-factor code, a
 * confirmed e-mail address, the password again before a sensitive change),
 * listed in `data.flows`.
 */

import { getLocale } from "@/i18n/locale";
import { translator } from "@/i18n/use-t";
import { getCsrfToken } from "@/lib/api-client";
import { getAppContext } from "@/lib/context";
import { routes } from "@/lib/routes";

type Method = "GET" | "POST" | "PUT" | "PATCH" | "DELETE";

/** One error of a rejected request; `param` names the field it is about. */
export interface AuthFieldError {
  message: string;
  code: string;
  param?: string;
}

/** A step of an authentication flow allauth reports. */
export interface AuthFlow {
  id: string;
  /** The step the current sign-in is waiting for. */
  isPending: boolean;
}

/** The signed-in user, as allauth describes them. */
export interface AuthUser {
  display: string;
  email: string;
  username: string;
  /** False for an account without a password (none can be checked). */
  hasUsablePassword: boolean;
}

interface Reply {
  status: number;
  body: Record<string, unknown>;
}

// Common messages only: this module is in the main bundle (signing out).
const t = translator();

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function str(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function readErrors(body: Record<string, unknown>): AuthFieldError[] {
  if (!Array.isArray(body.errors)) return [];
  return body.errors.filter(isRecord).map((error) => ({
    message: str(error.message) || t("errorGeneric"),
    code: str(error.code),
    ...(typeof error.param === "string" ? { param: error.param } : {}),
  }));
}

function readFlows(body: Record<string, unknown>): AuthFlow[] {
  const data = isRecord(body.data) ? body.data : {};
  if (!Array.isArray(data.flows)) return [];
  return data.flows.filter(isRecord).map((flow) => ({
    id: str(flow.id),
    isPending: flow.is_pending === true,
  }));
}

function readIsAuthenticated(body: Record<string, unknown>): boolean | null {
  const meta = isRecord(body.meta) ? body.meta : {};
  return typeof meta.is_authenticated === "boolean"
    ? meta.is_authenticated
    : null;
}

/** A request allauth refused. */
export class AuthError extends Error {
  readonly status: number;
  readonly errors: AuthFieldError[];
  readonly flows: AuthFlow[];
  /** Whether the session is signed in, when allauth says. */
  readonly isAuthenticated: boolean | null;

  constructor(reply: Reply) {
    const errors = readErrors(reply.body);
    super(errors.map((error) => error.message).join(" ") || t("errorGeneric"));
    this.name = "AuthError";
    this.status = reply.status;
    this.errors = errors;
    this.flows = readFlows(reply.body);
    this.isAuthenticated = readIsAuthenticated(reply.body);
  }

  /** The user must type their password again before this change. */
  get needsReauthentication(): boolean {
    return (
      this.status === 401 &&
      this.isAuthenticated === true &&
      this.flows.some((flow) => flow.id === "reauthenticate")
    );
  }

  /** The session ended: the user must sign in again. */
  get signedOut(): boolean {
    return this.status === 401 && this.isAuthenticated === false;
  }

  /** The messages about one field. */
  messagesFor(param: string): string[] {
    return this.errors
      .filter((error) => error.param === param)
      .map((error) => error.message);
  }

  /** The messages about no field of `fields` (shown above the form). */
  otherMessages(fields: readonly string[]): string[] {
    const messages = this.errors
      .filter((error) => !error.param || !fields.includes(error.param))
      .map((error) => error.message);
    if (messages.length === 0 && this.errors.length === 0) {
      return [statusMessage(this.status)];
    }
    return messages;
  }
}

/** The user closed the password prompt a sensitive change asked for. */
export class ReauthenticationCancelled extends Error {
  constructor() {
    super("Cancelled.");
    this.name = "ReauthenticationCancelled";
  }
}

function statusMessage(status: number): string {
  if (status === 429) return t("tooManyAttempts");
  if (status === 403) return t("pageExpired");
  return t("errorGeneric");
}

async function call(
  method: Method,
  path: string,
  options: { body?: unknown; headers?: Record<string, string> } = {},
): Promise<Reply> {
  const headers: Record<string, string> = {
    // allauth's errors and e-mails come in the interface's language.
    "Accept-Language": getLocale(),
    Accept: "application/json",
    ...options.headers,
  };
  if (method !== "GET") headers["X-CSRFToken"] = getCsrfToken();
  const init: RequestInit = { method, credentials: "same-origin", headers };
  if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    init.body = JSON.stringify(options.body);
  }
  const response = await fetch(getAppContext().api.authBase + path, init);
  let body: unknown = null;
  try {
    body = await response.json();
  } catch {
    // An HTML error page (e.g. a CSRF failure): no JSON to read.
  }
  return { status: response.status, body: isRecord(body) ? body : {} };
}

/** The reply, if it succeeded; an `AuthError` otherwise. */
function ok(reply: Reply): Reply {
  if (reply.status >= 200 && reply.status < 300) return reply;
  throw new AuthError(reply);
}

function pendingFlow(reply: Reply): string | null {
  return readFlows(reply.body).find((flow) => flow.isPending)?.id ?? null;
}

function readUser(value: unknown): AuthUser {
  const user = isRecord(value) ? value : {};
  return {
    display: str(user.display),
    email: str(user.email),
    username: str(user.username),
    hasUsablePassword: user.has_usable_password !== false,
  };
}

// ---------------------------------------------------------------------------
// Signing in and out
// ---------------------------------------------------------------------------

/**
 * Where a sign-in sends the user: `next` when it is a page of this site,
 * else the dossier list. A link to another site (`https://…`, `//host`,
 * or a path a browser would read as one) falls back too, so a crafted
 * sign-in link cannot send the user away.
 */
export function safeNext(next: string | null | undefined): string {
  if (!next?.startsWith("/")) return routes.dossiers;
  let url: URL;
  try {
    url = new URL(next, window.location.origin);
  } catch {
    return routes.dossiers;
  }
  if (url.origin !== window.location.origin) return routes.dossiers;
  // Back to the sign-in or sign-up page would loop.
  if (url.pathname === "/accounts/login/" || url.pathname === "/accounts/signup/") {
    return routes.dossiers;
  }
  return url.pathname + url.search + url.hash;
}

/**
 * What a sign-in still needs: nothing (`signedIn`), the code of the
 * user's authenticator app (`mfa`), or a confirmed e-mail address
 * (`verifyEmail`, when the deployment requires one).
 */
export type SignInStep = "signedIn" | "mfa" | "verifyEmail";

function signInStep(reply: Reply): SignInStep {
  if (reply.status === 200) return "signedIn";
  if (reply.status === 401) {
    const pending = pendingFlow(reply);
    if (pending === "mfa_authenticate") return "mfa";
    if (pending === "verify_email") return "verifyEmail";
  }
  throw new AuthError(reply);
}

/**
 * Sign in with an e-mail address or a username (an identifier with an `@`
 * is an e-mail address, as in allauth's own form) and a password.
 */
export async function signIn(
  identifier: string,
  password: string,
): Promise<SignInStep> {
  const login = identifier.trim();
  const body = login.includes("@")
    ? { email: login, password }
    : { username: login, password };
  return signInStep(await call("POST", "auth/login", { body }));
}

/** Second step of a sign-in: a code of the authenticator app or a recovery code. */
export async function authenticateWithCode(code: string): Promise<void> {
  ok(
    await call("POST", "auth/2fa/authenticate", {
      body: { code: code.replace(/\s+/g, "") },
    }),
  );
}

/** Sign out (or drop a half-finished sign-in). allauth answers 401: signed out. */
export async function signOut(): Promise<void> {
  const reply = await call("DELETE", "auth/session");
  if (reply.status !== 401 && reply.status !== 200) throw new AuthError(reply);
}

/** The signed-in user; an `AuthError` with `signedOut` when nobody is. */
export async function getSessionUser(): Promise<AuthUser> {
  const reply = ok(await call("GET", "auth/session"));
  const data = isRecord(reply.body.data) ? reply.body.data : {};
  return readUser(data.user);
}

/** Type the password again before a sensitive change. */
export async function reauthenticate(password: string): Promise<void> {
  ok(await call("POST", "auth/reauthenticate", { body: { password } }));
}

// ---------------------------------------------------------------------------
// Sign-up, password reset, e-mail confirmation
// ---------------------------------------------------------------------------

export interface SignUpInput {
  email: string;
  username: string;
  password: string;
  /** The code the administrator gave out (`SIGNUP_SECRET_CODE`). */
  secretCode: string;
}

/** Create an account; the user is signed in unless an e-mail must be confirmed first. */
export async function signUp(input: SignUpInput): Promise<SignInStep> {
  return signInStep(
    await call("POST", "auth/signup", {
      body: {
        email: input.email.trim(),
        username: input.username.trim(),
        password: input.password,
        secret_code: input.secretCode.trim(),
      },
    }),
  );
}

/**
 * E-mail a password-reset link. allauth answers the same whether or not
 * the address has an account, so the page cannot be used to find accounts.
 */
export async function requestPasswordReset(email: string): Promise<void> {
  ok(await call("POST", "auth/password/request", { body: { email: email.trim() } }));
}

/** Check a password-reset link; an `AuthError` when it is invalid or used. */
export async function checkPasswordResetKey(key: string): Promise<AuthUser> {
  const reply = ok(
    await call("GET", "auth/password/reset", {
      headers: { "X-Password-Reset-Key": key },
    }),
  );
  const data = isRecord(reply.body.data) ? reply.body.data : {};
  return readUser(data.user);
}

/** Set a new password from a reset link. The user signs in afterwards. */
export async function resetPassword(key: string, password: string): Promise<void> {
  const reply = await call("POST", "auth/password/reset", {
    body: { key, password },
  });
  // 401: the password changed and nobody is signed in yet.
  if (reply.status !== 401) ok(reply);
}

/** The address an e-mail confirmation link confirms; an `AuthError` when invalid. */
export async function checkEmailVerificationKey(key: string): Promise<string> {
  const reply = ok(
    await call("GET", "auth/email/verify", {
      headers: { "X-Email-Verification-Key": key },
    }),
  );
  const data = isRecord(reply.body.data) ? reply.body.data : {};
  return str(data.email);
}

/** Confirm an e-mail address from its link. */
export async function verifyEmail(key: string): Promise<void> {
  const reply = await call("POST", "auth/email/verify", { body: { key } });
  // 401: confirmed, and nobody is signed in in this browser.
  if (reply.status !== 401) ok(reply);
}

// ---------------------------------------------------------------------------
// The signed-in user's account
// ---------------------------------------------------------------------------

export interface EmailAddress {
  email: string;
  verified: boolean;
  primary: boolean;
}

function readEmails(reply: Reply): EmailAddress[] {
  const data = Array.isArray(reply.body.data) ? reply.body.data : [];
  return data.filter(isRecord).map((entry) => ({
    email: str(entry.email),
    verified: entry.verified === true,
    primary: entry.primary === true,
  }));
}

export async function listEmailAddresses(): Promise<EmailAddress[]> {
  return readEmails(ok(await call("GET", "account/email")));
}

/** Add an address; allauth e-mails it a confirmation link. */
export async function addEmailAddress(email: string): Promise<EmailAddress[]> {
  return readEmails(
    ok(await call("POST", "account/email", { body: { email: email.trim() } })),
  );
}

/** Send the confirmation link of an unconfirmed address again. */
export async function resendEmailVerification(email: string): Promise<void> {
  ok(await call("PUT", "account/email", { body: { email } }));
}

/** Make a confirmed address the one the account uses. */
export async function makePrimaryEmail(email: string): Promise<EmailAddress[]> {
  return readEmails(
    ok(await call("PATCH", "account/email", { body: { email, primary: true } })),
  );
}

export async function removeEmailAddress(email: string): Promise<EmailAddress[]> {
  return readEmails(ok(await call("DELETE", "account/email", { body: { email } })));
}

/** Change the password; `current` is left out for an account without one. */
export async function changePassword(
  current: string | null,
  next: string,
): Promise<void> {
  ok(
    await call("POST", "account/password/change", {
      body:
        current === null
          ? { new_password: next }
          : { current_password: current, new_password: next },
    }),
  );
}

/** The second factors of the account. */
export interface Authenticators {
  /** When the authenticator app was set up (seconds since the epoch), or null. */
  totp: { createdAt: number; lastUsedAt: number | null } | null;
  /** Recovery codes, when they exist. */
  recoveryCodes: { total: number; unused: number } | null;
}

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

export async function listAuthenticators(): Promise<Authenticators> {
  const reply = ok(await call("GET", "account/authenticators"));
  const list = Array.isArray(reply.body.data) ? reply.body.data.filter(isRecord) : [];
  const totp = list.find((entry) => entry.type === "totp");
  const codes = list.find((entry) => entry.type === "recovery_codes");
  return {
    totp: totp
      ? { createdAt: num(totp.created_at) ?? 0, lastUsedAt: num(totp.last_used_at) }
      : null,
    recoveryCodes: codes
      ? {
          total: num(codes.total_code_count) ?? 0,
          unused: num(codes.unused_code_count) ?? 0,
        }
      : null,
  };
}

/** What an authenticator app needs: the secret, and the same as an `otpauth://` URL. */
export interface TotpSetup {
  secret: string;
  url: string;
}

/**
 * A new secret for the authenticator app. An `AuthError` with status 409
 * when the account's e-mail address is not confirmed yet.
 */
export async function getTotpSetup(): Promise<TotpSetup> {
  const reply = await call("GET", "account/authenticators/totp");
  // 404: no authenticator yet, and here is a secret to set one up.
  if (reply.status !== 404) throw new AuthError(reply);
  const meta = isRecord(reply.body.meta) ? reply.body.meta : {};
  return { secret: str(meta.secret), url: str(meta.totp_url) };
}

/** Turn two-factor authentication on with a first code of the app. */
export async function activateTotp(code: string): Promise<void> {
  ok(
    await call("POST", "account/authenticators/totp", {
      body: { code: code.replace(/\s+/g, "") },
    }),
  );
}

/** Turn two-factor authentication off (recovery codes go with it). */
export async function deactivateTotp(): Promise<void> {
  ok(await call("DELETE", "account/authenticators/totp"));
}

export interface RecoveryCodes {
  total: number;
  /** The codes not used yet, each good for one sign-in. */
  unusedCodes: string[];
}

function readRecoveryCodes(reply: Reply): RecoveryCodes {
  const data = isRecord(reply.body.data) ? reply.body.data : {};
  const codes = Array.isArray(data.unused_codes) ? data.unused_codes : [];
  return {
    total: num(data.total_code_count) ?? 0,
    unusedCodes: codes.filter((code): code is string => typeof code === "string"),
  };
}

export async function getRecoveryCodes(): Promise<RecoveryCodes> {
  return readRecoveryCodes(
    ok(await call("GET", "account/authenticators/recovery-codes")),
  );
}

/** Replace the recovery codes with new ones (the old ones stop working). */
export async function regenerateRecoveryCodes(): Promise<RecoveryCodes> {
  return readRecoveryCodes(
    ok(await call("POST", "account/authenticators/recovery-codes")),
  );
}
