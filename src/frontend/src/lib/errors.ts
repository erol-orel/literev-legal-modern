import { getLocale } from "@/i18n/locale";
import { serverMessages } from "@/i18n/messages/server";
import { translator } from "@/i18n/use-t";
import { ApiError } from "@/lib/api-client";
import { localizeServerMessage } from "@/lib/server-messages";

const t = translator();
const ts = translator(serverMessages);

/** The session expired (or never existed): DRF answers 401 or 403. */
export function isSessionError(error: unknown): boolean {
  return (
    error instanceof ApiError && (error.status === 401 || error.status === 403)
  );
}

/** A failure worth retrying later: server errors and lost connections. */
export function isTransientError(error: unknown): boolean {
  if (error instanceof ApiError) return error.status >= 500;
  // `fetch` rejects with a TypeError when the network is down.
  return error instanceof TypeError;
}

/** Failed requests are retried this many times, with backoff. */
export const TRANSIENT_RETRIES = 5;

/** Backoff between retries: 2 s, 4 s, 8 s, 16 s, then 30 s. */
export function retryDelay(attempt: number): number {
  return Math.min(2000 * 2 ** attempt, 30_000);
}

/** A query's `retry`: transient failures only, a bounded number of times. */
export function retryTransient(failureCount: number, error: unknown): boolean {
  return isTransientError(error) && failureCount < TRANSIENT_RETRIES;
}

function looksLikeHtml(text: string): boolean {
  return /<\s*(!doctype|html|head|body|h1|p|div|title)\b/i.test(text);
}

/** A refusal whose message is unknown, by its status; null without one. */
function statusMessage(status: number): string | null {
  switch (status) {
    case 403:
      return ts("notAllowed");
    case 409:
      return ts("statusConflict");
    case 429:
      return ts("statusBusy");
    case 503:
      return ts("statusUnavailable");
    default:
      return status >= 500 ? t("errorServer", { status: String(status) }) : null;
  }
}

/**
 * A message a lawyer can read for any failed request, in the interface
 * language: the API's own messages when they are known
 * (`lib/server-messages.ts`), else a sentence for the status. The API
 * writes in English, so an unknown message of its own shows in the English
 * interface only; an HTML error page never does.
 */
export function errorMessage(error: unknown, fallback?: string): string {
  const otherwise = fallback ?? t("errorGeneric");
  if (error instanceof ApiError) {
    const known = [
      ...new Set(
        error.messages.flatMap((text) => localizeServerMessage(text) ?? []),
      ),
    ];
    if (known.length > 0) return known.join(" ");
    const text = error.messages.join(" ").trim();
    const readable =
      getLocale() === "en" &&
      text.length > 0 &&
      text.length <= 600 &&
      !looksLikeHtml(text) &&
      typeof error.data === "object" &&
      error.data !== null;
    if (readable) return text;
    return (
      statusMessage(error.status) ??
      t("errorWithStatus", {
        message: otherwise,
        status: String(error.status),
      })
    );
  }
  if (error instanceof TypeError) return t("errorNetwork");
  return otherwise;
}
