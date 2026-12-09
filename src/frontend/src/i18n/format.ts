import { getLocale, INTL_LOCALES, type Locale } from "@/i18n/locale";

/**
 * A language's name in the interface language: `de` reads « allemand »,
 * « Deutsch », « tedesco » or "German". `capitalized` starts it with a
 * capital, as a label does (« Allemand »).
 */
export function languageName(
  code: string,
  { capitalized = false, locale = getLocale() } = {},
): string {
  let name = code;
  try {
    name =
      new Intl.DisplayNames([INTL_LOCALES[locale]], { type: "language" }).of(
        code,
      ) ?? code;
  } catch {
    // An unknown code keeps its spelling.
  }
  return capitalized ? name.charAt(0).toLocaleUpperCase() + name.slice(1) : name;
}

/**
 * `a, b et c`, `a, b und c`, `a, b e c`, `a, b and c`; with `disjunction`,
 * `a, b ou c` and so on.
 */
export function formatList(
  items: readonly string[],
  locale: Locale = getLocale(),
  type: "conjunction" | "disjunction" = "conjunction",
): string {
  return new Intl.ListFormat(INTL_LOCALES[locale], {
    style: "long",
    type,
  }).format(items);
}
