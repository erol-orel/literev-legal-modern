import { createElement, Fragment, type ReactNode } from "react";

import { getLocale, INTL_LOCALES, type Locale } from "@/i18n/locale";

/** `{ one, other }` forms of a counted message; `{count}` is the number. */
export type PluralForms = { one: string; other: string };

/** A message in every language. */
export type TextEntry = Record<Locale, string>;

/** A counted message in every language. */
export type PluralEntry = Record<Locale, PluralForms>;

/**
 * A set of messages, keyed by message id. Every entry carries all four
 * languages: one left out fails the type check.
 */
export type Catalog = Record<string, TextEntry | PluralEntry>;

/** Values of the `{name}` placeholders. Numbers are formatted per locale. */
export type Vars = Record<string, string | number>;

/** Declare a catalog; the constraint makes `tsc` check every language. */
export function defineMessages<C extends Catalog>(catalog: C): C {
  return catalog;
}

export type TextKey<C> = {
  [K in keyof C]: C[K] extends TextEntry ? K : never;
}[keyof C] &
  string;

export type PluralKey<C> = {
  [K in keyof C]: C[K] extends PluralEntry ? K : never;
}[keyof C] &
  string;

/**
 * `t(key)`, `t(key, { name })`, and `t(key, { count })` for counted
 * messages; a third argument asks for another language than the current one.
 */
export interface Translate<C> {
  (key: TextKey<C>, vars?: Vars, locale?: Locale): string;
  (key: PluralKey<C>, vars: Vars & { count: number }, locale?: Locale): string;
}

const numberFormats = new Map<Locale, Intl.NumberFormat>();
const pluralRules = new Map<Locale, Intl.PluralRules>();

function numberFormat(locale: Locale): Intl.NumberFormat {
  let format = numberFormats.get(locale);
  if (!format) {
    format = new Intl.NumberFormat(INTL_LOCALES[locale]);
    numberFormats.set(locale, format);
  }
  return format;
}

function pluralRule(locale: Locale): Intl.PluralRules {
  let rule = pluralRules.get(locale);
  if (!rule) {
    rule = new Intl.PluralRules(INTL_LOCALES[locale]);
    pluralRules.set(locale, rule);
  }
  return rule;
}

/**
 * Fill the `{name}` placeholders; numbers get the locale's digit grouping
 * (`1'234` in the Swiss languages, `1,234` in English). A placeholder
 * without a value stays as written, for `rich` to fill with an element.
 */
export function interpolate(
  template: string,
  vars: Vars | undefined,
  locale: Locale,
): string {
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (match, name: string) => {
    if (!(name in vars)) return match;
    const value = vars[name];
    return typeof value === "number"
      ? numberFormat(locale).format(value)
      : value;
  });
}

function isPluralEntry(entry: TextEntry | PluralEntry): entry is PluralEntry {
  return typeof entry.fr !== "string";
}

/** One message of `catalog` in `locale` (the current language by default). */
export function translate(
  catalog: Catalog,
  key: string,
  vars?: Vars,
  locale: Locale = getLocale(),
): string {
  const entry = catalog[key];
  if (!entry) return key;
  if (isPluralEntry(entry)) {
    const count = Number(vars?.count ?? 0);
    const forms = entry[locale];
    const form =
      pluralRule(locale).select(count) === "one" ? forms.one : forms.other;
    return interpolate(form, vars, locale);
  }
  return interpolate(entry[locale], vars, locale);
}

/**
 * A message with elements in it: `rich(t("pressToSend"), { key: <kbd>…</kbd> })`
 * puts each element where its `{name}` placeholder is.
 */
export function rich(
  template: string,
  nodes: Record<string, ReactNode>,
): ReactNode {
  const parts = template.split(/\{(\w+)\}/g);
  return parts.map((part, index) =>
    index % 2 === 1 && part in nodes
      ? createElement(Fragment, { key: index }, nodes[part])
      : index % 2 === 1
        ? `{${part}}`
        : part,
  );
}
