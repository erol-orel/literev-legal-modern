import { translator } from "@/i18n/use-t";
import { ApiError } from "@/lib/api-client";

const t = translator();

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

function looksLikeHtml(text: string): boolean {
  return /<\s*(!doctype|html|head|body|h1|p|div|title)\b/i.test(text);
}

/**
 * A message a lawyer can read for any failed request: the API's own message
 * for client errors (validation, "too many research jobs", …), a plain
 * sentence for server and network failures — never an HTML error page.
 */
export function errorMessage(error: unknown, fallback?: string): string {
  const otherwise = fallback ?? t("errorGeneric");
  if (error instanceof ApiError) {
    const text = error.messages.join(" ").trim();
    const readable =
      text.length > 0 &&
      text.length <= 600 &&
      !looksLikeHtml(text) &&
      typeof error.data === "object" &&
      error.data !== null;
    if (error.status >= 500) {
      return readable
        ? text
        : t("errorServer", { status: String(error.status) });
    }
    return readable
      ? text
      : t("errorWithStatus", {
          message: otherwise,
          status: String(error.status),
        });
  }
  if (error instanceof TypeError) return t("errorNetwork");
  return otherwise;
}
