import type { Source } from "@/lib/context";

/** French names of the 26 cantons, keyed by their two-letter code. */
export const CANTON_NAMES: Readonly<Record<string, string>> = {
  AG: "Argovie",
  AI: "Appenzell Rhodes-Intérieures",
  AR: "Appenzell Rhodes-Extérieures",
  BE: "Berne",
  BL: "Bâle-Campagne",
  BS: "Bâle-Ville",
  FR: "Fribourg",
  GE: "Genève",
  GL: "Glaris",
  GR: "Grisons",
  JU: "Jura",
  LU: "Lucerne",
  NE: "Neuchâtel",
  NW: "Nidwald",
  OW: "Obwald",
  SG: "Saint-Gall",
  SH: "Schaffhouse",
  SO: "Soleure",
  SZ: "Schwytz",
  TG: "Thurgovie",
  TI: "Tessin",
  UR: "Uri",
  VD: "Vaud",
  VS: "Valais",
  ZG: "Zoug",
  ZH: "Zurich",
};

/**
 * The cantons' names in German, Italian, Romansh and English, so the filter
 * finds "Basel", "Luzern", "Genf", "Wallis", "Graubünden" or "Ticino".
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

/** French name of a canton, or the code itself when unknown. */
export function cantonName(code: string): string {
  return CANTON_NAMES[code] ?? code;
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
      cantonName(source.canton),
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
 * Split sources into federal, per-canton (sorted by French canton name),
 * international, administrative and arbitral groups, keeping the server
 * order inside each group.
 */
export function groupSources(sources: Source[]): SourceGroups {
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
      name: cantonName(canton),
      sources: list,
    }))
    .sort((a, b) => a.name.localeCompare(b.name, "fr"));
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
  return `${labels.slice(0, max).join(", ")} +${labels.length - max} more`;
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
