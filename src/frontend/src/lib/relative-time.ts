import { getLocale, INTL_LOCALES, type Locale } from "@/i18n/locale";
import { translator } from "@/i18n/use-t";

const t = translator();

const UNITS: Array<[Intl.RelativeTimeFormatUnit, number]> = [
  ["year", 365 * 24 * 3600],
  ["month", 30 * 24 * 3600],
  ["week", 7 * 24 * 3600],
  ["day", 24 * 3600],
  ["hour", 3600],
  ["minute", 60],
];

const formatters = new Map<Locale, Intl.RelativeTimeFormat>();

function formatter(locale: Locale): Intl.RelativeTimeFormat {
  let format = formatters.get(locale);
  if (!format) {
    format = new Intl.RelativeTimeFormat(INTL_LOCALES[locale], {
      numeric: "auto",
    });
    formatters.set(locale, format);
  }
  return format;
}

/**
 * "just now", "5 minutes ago", "yesterday", "3 weeks ago", in the interface
 * language (« il y a 5 minutes », « vor 5 Minuten »). Empty or unparseable
 * timestamps render as an em dash.
 */
export function formatRelativeTime(
  value: string | null | undefined,
  now: number = Date.now(),
  locale: Locale = getLocale(),
): string {
  if (!value) return "—";
  const time = new Date(value).getTime();
  if (Number.isNaN(time)) return "—";
  const seconds = Math.round((time - now) / 1000);
  if (Math.abs(seconds) < 45) return t("justNow", undefined, locale);
  for (const [unit, size] of UNITS) {
    if (Math.abs(seconds) >= size || unit === "minute") {
      return formatter(locale).format(Math.round(seconds / size), unit);
    }
  }
  return t("justNow", undefined, locale);
}
