import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";

import { getLocale, INTL_LOCALES, type Locale } from "@/i18n/locale";

/**
 * Merge Tailwind class lists so later utilities win over earlier ones. Used by
 * every UI primitive to let callers override styles through a `className` prop.
 */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}

/** One formatter per interface language, made on first use. */
function perLocale<F>(make: (locale: string) => F): (locale: Locale) => F {
  const cache = new Map<Locale, F>();
  return (locale) => {
    let formatter = cache.get(locale);
    if (!formatter) {
      formatter = make(INTL_LOCALES[locale]);
      cache.set(locale, formatter);
    }
    return formatter;
  };
}

const numberFormatter = perLocale((locale) => new Intl.NumberFormat(locale));

/**
 * Thousands-separated number in the interface language (`1'234` in the
 * Swiss languages, `1,234` in English); nullish/NaN render as `0` rather
 * than blank.
 */
export function formatNumber(
  value: number | null | undefined,
  locale: Locale = getLocale(),
): string {
  if (value == null || Number.isNaN(value)) {
    return "0";
  }
  return numberFormatter(locale).format(value);
}

const decimalFormatters = new Map<number, (locale: Locale) => Intl.NumberFormat>();

/**
 * A number with `digits` decimals in the interface language (`12,50` in
 * French, `12.50` in German, Italian and English).
 */
export function formatDecimal(
  value: number,
  digits: number,
  locale: Locale = getLocale(),
): string {
  let formatter = decimalFormatters.get(digits);
  if (!formatter) {
    formatter = perLocale(
      (tag) =>
        new Intl.NumberFormat(tag, {
          minimumFractionDigits: digits,
          maximumFractionDigits: digits,
        }),
    );
    decimalFormatters.set(digits, formatter);
  }
  return formatter(locale).format(value);
}

const percentFormatters = new Map<number, (locale: Locale) => Intl.NumberFormat>();

/**
 * A percentage, `value` out of 100, with up to `digits` decimals: `87,3%`
 * in French, `87.3%` in German, Italian and English.
 */
export function formatPercent(
  value: number,
  digits = 0,
  locale: Locale = getLocale(),
): string {
  let formatter = percentFormatters.get(digits);
  if (!formatter) {
    formatter = perLocale(
      (tag) =>
        new Intl.NumberFormat(tag, {
          style: "percent",
          maximumFractionDigits: digits,
        }),
    );
    percentFormatters.set(digits, formatter);
  }
  return formatter(locale).format(value / 100);
}

/** French writes the first of a month « 1er », which `Intl` does not. */
export function frenchFirst(date: string, locale: string): string {
  return locale.startsWith("fr") ? date.replace(/^0?1(?=\s)/, "1er") : date;
}

const dateFormatter = perLocale(
  (locale) =>
    new Intl.DateTimeFormat(locale, {
      day: "numeric",
      month: "short",
      year: "numeric",
    }),
);

/**
 * Human-readable date in the interface language (`1er mars 2021`,
 * `1. März 2021`). Backend dates arrive either as plain `YYYY-MM-DD` or as
 * full ISO timestamps; date-only strings are pinned to local midnight so they
 * never shift a day across time zones. Empty values render as an em dash and
 * unparseable ones fall back to the raw string.
 */
export function formatDate(
  value: string | null | undefined,
  locale: Locale = getLocale(),
): string {
  if (!value) {
    return "—";
  }
  const isDateOnly = /^\d{4}-\d{2}-\d{2}$/.test(value);
  const date = new Date(isDateOnly ? `${value}T00:00:00` : value);
  if (Number.isNaN(date.getTime())) {
    return value;
  }
  return frenchFirst(dateFormatter(locale).format(date), locale);
}

/** Constrain a percentage to the [0, 100] range a progress bar can render. */
export function clampPercent(value: number): number {
  if (Number.isNaN(value)) {
    return 0;
  }
  return Math.min(100, Math.max(0, value));
}
