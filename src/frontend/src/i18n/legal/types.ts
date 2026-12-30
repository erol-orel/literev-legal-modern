import type { Locale } from "@/i18n/locale";

/** A paragraph, or a list. `{seller}`, `{email}`… are filled by the page. */
export type LegalBlock = string | string[];

export interface LegalSection {
  title: string;
  body: LegalBlock[];
}

export interface LegalText {
  title: string;
  sections: LegalSection[];
}

/** A legal page in every language; the French text prevails. */
export interface LegalDocument {
  /** Date of the version (ISO); change it with the text. */
  version: string;
  texts: Record<Locale, LegalText>;
}
