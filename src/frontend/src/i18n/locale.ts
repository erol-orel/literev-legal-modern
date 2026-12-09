/*
 * The interface language: French by default, or German, Italian or English.
 *
 * The choice lives in a small store outside React (read with `getLocale`,
 * changed with `setLocale`, followed by `useLocale` through
 * `useSyncExternalStore`), so plain functions such as `formatDate` or
 * `errorMessage` can read it too. It is kept in `localStorage` and mirrored
 * on `<html lang>`. Memo content does not follow it: a memo keeps the
 * language of its question (`lib/research-labels.ts`).
 */

export const LOCALES = ["fr", "de", "it", "en"] as const;

export type Locale = (typeof LOCALES)[number];

export const DEFAULT_LOCALE: Locale = "fr";

/** The `Intl` locale of each language: Swiss conventions, British English. */
export const INTL_LOCALES: Record<Locale, string> = {
  fr: "fr-CH",
  de: "de-CH",
  it: "it-CH",
  en: "en-GB",
};

/** Each language in its own words, as the language menu lists them. */
export const LOCALE_NAMES: Record<Locale, string> = {
  fr: "Français",
  de: "Deutsch",
  it: "Italiano",
  en: "English",
};

export const LOCALE_STORAGE_KEY = "literev-language";

export function isLocale(value: unknown): value is Locale {
  return (
    typeof value === "string" && (LOCALES as readonly string[]).includes(value)
  );
}

/**
 * The language to start in: the stored choice, else the first of the
 * browser's languages the app speaks (`de-CH` → `de`), else French.
 */
export function detectLocale(
  stored: string | null | undefined,
  browserLanguages: readonly string[] = [],
): Locale {
  if (isLocale(stored)) return stored;
  for (const language of browserLanguages) {
    const code = language.slice(0, 2).toLowerCase();
    if (isLocale(code)) return code;
  }
  return DEFAULT_LOCALE;
}

/** The stored choice; storage can be missing or throw (private browsing). */
function readStoredLocale(): string | null {
  try {
    return window.localStorage?.getItem(LOCALE_STORAGE_KEY) ?? null;
  } catch {
    return null;
  }
}

function storeLocale(locale: Locale): void {
  try {
    window.localStorage?.setItem(LOCALE_STORAGE_KEY, locale);
  } catch {
    // Storage unavailable: the choice lasts until the next page load.
  }
}

function browserLanguages(): readonly string[] {
  try {
    if (typeof navigator === "undefined") return [];
    return navigator.languages?.length
      ? navigator.languages
      : [navigator.language].filter(Boolean);
  } catch {
    return [];
  }
}

function applyDocumentLanguage(locale: Locale): void {
  if (typeof document !== "undefined") {
    document.documentElement.lang = locale;
  }
}

let current: Locale = detectLocale(readStoredLocale(), browserLanguages());
applyDocumentLanguage(current);

const listeners = new Set<() => void>();

/** The interface language now. */
export function getLocale(): Locale {
  return current;
}

/** Switch the interface language, remember it and set `<html lang>`. */
export function setLocale(locale: Locale): void {
  storeLocale(locale);
  applyDocumentLanguage(locale);
  if (locale === current) return;
  current = locale;
  listeners.forEach((listener) => listener());
}

/** Be told when the language changes; returns the unsubscribe function. */
export function subscribeLocale(listener: () => void): () => void {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}
