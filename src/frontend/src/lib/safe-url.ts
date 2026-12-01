/*
 * URL guards for text that comes from the research engine (an LLM) or the
 * case-law indexes. Only these URLs ever reach an `href`.
 */

// Control characters and backslashes have no business in a link; browsers
// treat "\" like "/", which turns "/\evil.example" into another origin.
// eslint-disable-next-line no-control-regex
const SUSPICIOUS = /[\u0000-\u001f\u007f\\]/;

/** `raw` when it is an absolute http(s) URL, otherwise an empty string. */
export function httpUrl(raw: unknown): string {
  if (typeof raw !== "string") return "";
  const value = raw.trim();
  if (!value || SUSPICIOUS.test(value)) return "";
  try {
    const url = new URL(value);
    return url.protocol === "http:" || url.protocol === "https:" ? value : "";
  } catch {
    return "";
  }
}

/**
 * `raw` when it is a link inside this site (`/path` or `#anchor`) that
 * resolves to the current origin, otherwise null.
 */
export function sameSiteHref(raw: string): string | null {
  const value = raw.trim();
  if (!value || SUSPICIOUS.test(value)) return null;
  if (value.startsWith("#")) return value;
  if (!value.startsWith("/") || value.startsWith("//")) return null;
  try {
    const origin = window.location.origin;
    return new URL(value, origin).origin === origin ? value : null;
  } catch {
    return null;
  }
}
