import { getLocale, INTL_LOCALES, type Locale } from "@/i18n/locale";
import { searchMessages } from "@/i18n/messages/search";
import { translator } from "@/i18n/use-t";
import type { Source } from "@/lib/context";
import { cantons } from "@/lib/memo-labels.json";

const t = translator(searchMessages);

/**
 * The 26 cantons' names in French, German, Italian and English, keyed by
 * their two-letter code: the table the memo uses (`memo-labels.json`).
 */
const CANTON_NAMES: Readonly<Record<string, Record<Locale, string>>> = cantons;

/**
 * More names of the cantons (German, Italian, Romansh and English forms), so
 * the filter finds "Basel", "Luzern", "Genf", "Wallis", "Graubünden" or
 * "Ticino" whatever the interface language.
 */
export const CANTON_OTHER_NAMES: Readonly<Record<string, readonly string[]>> = {
  AG: ["Aargau", "Argovia"],
  AI: ["Appenzell Innerrhoden", "Appenzello Interno", "Appenzell Inner Rhodes"],
  AR: [
    "Appenzell Ausserrhoden",
    "Appenzello Esterno",
    "Appenzell Outer Rhodes",
  ],
  BE: ["Bern", "Berna"],
  BL: ["Basel-Landschaft", "Basel-Land", "Basilea Campagna", "Basel"],
  BS: ["Basel-Stadt", "Basilea Città", "Basel"],
  FR: ["Freiburg", "Friburgo"],
  GE: ["Genf", "Ginevra", "Geneva"],
  GL: ["Glarus", "Glarona"],
  GR: ["Graubünden", "Grigioni", "Grischun"],
  JU: ["Giura"],
  LU: ["Luzern", "Lucerna"],
  NE: ["Neuenburg"],
  NW: ["Nidwalden", "Nidvaldo"],
  OW: ["Obwalden", "Obvaldo"],
  SG: ["St. Gallen", "Sankt Gallen", "San Gallo"],
  SH: ["Schaffhausen", "Sciaffusa"],
  SO: ["Solothurn", "Soletta"],
  SZ: ["Schwyz", "Svitto"],
  TG: ["Thurgau", "Turgovia"],
  TI: ["Ticino"],
  UR: [],
  VD: ["Waadt"],
  VS: ["Wallis", "Vallese"],
  ZG: ["Zug", "Zugo"],
  ZH: ["Zürich", "Zurigo"],
};

/** A canton's name in the interface language, or the code when unknown. */
export function cantonName(
  code: string,
  locale: Locale = getLocale(),
): string {
  return CANTON_NAMES[code]?.[locale] ?? code;
}

/** Lower-case and strip accents so "geneve" finds "Genève". */
export function normalizeText(value: string): string {
  return value.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
}

/**
 * Whether `source` matches a free-text filter: every word of the query must
 * appear in the label, the key, the canton code or one of the canton's names
 * (French, German, Italian, Romansh, English).
 */
export function matchesSource(source: Source, query: string): boolean {
  const words = normalizeText(query).split(/\s+/).filter(Boolean);
  if (!words.length) {
    return true;
  }
  const haystack = normalizeText(
    [
      source.label,
      source.value,
      source.canton,
      ...Object.values(CANTON_NAMES[source.canton] ?? {}),
      ...(CANTON_OTHER_NAMES[source.canton] ?? []),
    ].join(" "),
  );
  return words.every((word) => haystack.includes(word));
}

/** Whether a source can be searched in this deployment. */
export function isAvailable(source: Source): boolean {
  return source.available;
}

export interface CantonGroup {
  canton: string;
  name: string;
  sources: Source[];
}

export interface SourceGroups {
  federal: Source[];
  cantons: CantonGroup[];
  international: Source[];
  /** Governments and administrative authorities: not courts. */
  administrative: Source[];
  /** Private arbitral tribunals: not state courts. */
  arbitration: Source[];
}

/**
 * Split sources into federal, per-canton (sorted by the canton's name in the
 * interface language), international, administrative and arbitral groups,
 * keeping the server order inside each group.
 */
export function groupSources(
  sources: Source[],
  locale: Locale = getLocale(),
): SourceGroups {
  const federal: Source[] = [];
  const international: Source[] = [];
  const administrative: Source[] = [];
  const arbitration: Source[] = [];
  const byCanton = new Map<string, Source[]>();
  for (const source of sources) {
    if (source.level === "federal") {
      federal.push(source);
    } else if (source.level === "international") {
      international.push(source);
    } else if (source.level === "administrative") {
      administrative.push(source);
    } else if (source.level === "arbitration") {
      arbitration.push(source);
    } else {
      const list = byCanton.get(source.canton) ?? [];
      list.push(source);
      byCanton.set(source.canton, list);
    }
  }
  const cantons = [...byCanton.entries()]
    .map(([canton, list]) => ({
      canton,
      name: cantonName(canton, locale),
      sources: list,
    }))
    .sort((a, b) => a.name.localeCompare(b.name, INTL_LOCALES[locale]));
  return { federal, cantons, international, administrative, arbitration };
}

/** Short human summary of selected source keys, e.g. "A, B +3 more". */
export function describeSources(
  values: string[],
  sources: Source[],
  max = 3,
): string {
  const labels = values.map(
    (value) => sources.find((source) => source.value === value)?.label ?? value,
  );
  if (labels.length <= max) {
    return labels.join(", ");
  }
  const more = t("moreCount", { count: labels.length - max });
  return `${labels.slice(0, max).join(", ")} ${more}`;
}

/** Languages of Swiss decisions, in the order a Boolean query lists them. */
const DECISION_LANGUAGES = ["fr", "de", "it"] as const;

/** The languages the decisions of the selected sources are written in. */
export function selectionLanguages(
  values: string[],
  sources: Source[],
): string[] {
  const found = new Set(
    sources
      .filter((source) => values.includes(source.value))
      .flatMap((source) => source.languages),
  );
  return DECISION_LANGUAGES.filter((language) => found.has(language));
}
