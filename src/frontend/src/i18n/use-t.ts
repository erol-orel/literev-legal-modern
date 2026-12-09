import { useMemo, useSyncExternalStore } from "react";

import {
  translate,
  type Catalog,
  type Translate,
  type Vars,
} from "@/i18n/catalog";
import {
  getLocale,
  subscribeLocale,
  type Locale,
} from "@/i18n/locale";
import { common, type CommonCatalog } from "@/i18n/messages/common";

/** The `t` of `useT(catalog)`, to hand to helpers outside the component. */
export type Translator<C extends Catalog> = Translate<C & CommonCatalog>;

/** The interface language; the component renders again when it changes. */
export function useLocale(): Locale {
  return useSyncExternalStore(subscribeLocale, getLocale, getLocale);
}

function lookup(
  catalog: Catalog | undefined,
  key: string,
  vars: Vars | undefined,
  locale?: Locale,
): string {
  const source = catalog && key in catalog ? catalog : common;
  return translate(source, key, vars, locale);
}

/**
 * The messages of `catalog` (and the common ones) in the interface
 * language: `const t = useT(researchMessages); t("startResearch")`.
 */
export function useT(): Translate<CommonCatalog>;
export function useT<C extends Catalog>(
  catalog: C,
): Translate<C & CommonCatalog>;
export function useT(catalog?: Catalog): Translate<CommonCatalog> {
  const locale = useLocale();
  return useMemo(
    () =>
      ((key: string, vars?: Vars, other?: Locale) =>
        lookup(catalog, key, vars, other ?? locale)) as Translate<CommonCatalog>,
    [catalog, locale],
  );
}

/**
 * The same outside components (validation, error messages): each call
 * reads the language at that moment.
 */
export function translator(): Translate<CommonCatalog>;
export function translator<C extends Catalog>(
  catalog: C,
): Translate<C & CommonCatalog>;
export function translator(catalog?: Catalog): Translate<CommonCatalog> {
  return ((key: string, vars?: Vars, locale?: Locale) =>
    lookup(catalog, key, vars, locale)) as Translate<CommonCatalog>;
}
