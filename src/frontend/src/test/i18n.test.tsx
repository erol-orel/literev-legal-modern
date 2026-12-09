import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { DocumentTopic } from "@/components/project/document-topic";
import { TooltipProvider } from "@/components/ui/tooltip";
import { ThemeProvider } from "@/hooks/use-theme";
import { rich, translate, type Catalog } from "@/i18n/catalog";
import { formatList, languageName } from "@/i18n/format";
import {
  detectLocale,
  getLocale,
  LOCALE_STORAGE_KEY,
  LOCALES,
  setLocale,
  subscribeLocale,
  type Locale,
} from "@/i18n/locale";
import { common } from "@/i18n/messages/common";
import { corpusMessages } from "@/i18n/messages/corpus";
import { __setAppContextForTests } from "@/lib/context";
import { formatDate, formatNumber, formatPercent } from "@/lib/utils";
import { LandingPage } from "@/pages/landing-page";

/** Every catalog of `src/i18n/messages/`, by `file:exportName`. */
const CATALOGS: [string, Catalog][] = Object.entries(
  import.meta.glob<Record<string, unknown>>("../i18n/messages/*.ts", {
    eager: true,
  }),
).flatMap(([file, module]) =>
  Object.entries(module)
    .filter(([, value]) => typeof value === "object" && value !== null)
    .map(([name, value]): [string, Catalog] => [
      `${file.replace("../i18n/messages/", "")}:${name}`,
      value as Catalog,
    ]),
);

/** The texts of one entry in one language: one, or a plural's two forms. */
function texts(entry: Catalog[string], locale: Locale): string[] {
  const value = entry[locale];
  return typeof value === "string" ? [value] : [value.one, value.other];
}

function placeholders(values: string[]): string[] {
  return [
    ...new Set(values.flatMap((value) => value.match(/\{\w+\}/g) ?? [])),
  ].sort();
}

afterEach(() => {
  vi.restoreAllMocks();
  __setAppContextForTests(null);
});

describe("detectLocale", () => {
  it("prefers the stored choice, then the browser's languages, then French", () => {
    expect(detectLocale("it", ["de-CH", "de"])).toBe("it");
    expect(detectLocale("xx", ["de-CH", "de"])).toBe("de");
    expect(detectLocale(null, ["es-ES", "it-CH"])).toBe("it");
    expect(detectLocale(null, ["en-US"])).toBe("en");
    expect(detectLocale(null, ["es-ES", "pt"])).toBe("fr");
    expect(detectLocale(undefined, [])).toBe("fr");
  });

  it("starts in the browser's language, or in the stored one", async () => {
    vi.spyOn(navigator, "languages", "get").mockReturnValue(["de-CH", "de"]);
    window.localStorage.removeItem(LOCALE_STORAGE_KEY);
    vi.resetModules();
    const fresh = await import("@/i18n/locale");
    expect(fresh.getLocale()).toBe("de");
    expect(document.documentElement.lang).toBe("de");

    window.localStorage.setItem(LOCALE_STORAGE_KEY, "it");
    vi.resetModules();
    const stored = await import("@/i18n/locale");
    expect(stored.getLocale()).toBe("it");
    expect(document.documentElement.lang).toBe("it");
  });
});

describe("setLocale", () => {
  it("switches the language, remembers it and sets <html lang>", () => {
    const listener = vi.fn();
    const unsubscribe = subscribeLocale(listener);
    setLocale("de");
    expect(getLocale()).toBe("de");
    expect(window.localStorage.getItem(LOCALE_STORAGE_KEY)).toBe("de");
    expect(document.documentElement.lang).toBe("de");
    expect(listener).toHaveBeenCalledTimes(1);

    setLocale("de");
    expect(listener).toHaveBeenCalledTimes(1);
    unsubscribe();
    setLocale("en");
    expect(listener).toHaveBeenCalledTimes(1);
    expect(document.documentElement.lang).toBe("en");
  });

  it("still switches when the browser refuses storage", () => {
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("blocked", "SecurityError");
    });
    expect(() => setLocale("it")).not.toThrow();
    expect(getLocale()).toBe("it");
    expect(document.documentElement.lang).toBe("it");
  });
});

describe("catalogs", () => {
  it("are all found", () => {
    expect(CATALOGS.map(([name]) => name)).toEqual(
      expect.arrayContaining(["common.ts:common", "corpus.ts:corpusMessages"]),
    );
    expect(CATALOGS.length).toBeGreaterThanOrEqual(10);
  });

  it.each(CATALOGS)(
    "%s gives every message in the four languages with the same placeholders",
    (_name, catalog) => {
      for (const [key, entry] of Object.entries(catalog)) {
        const expected = placeholders(texts(entry, "en"));
        for (const locale of LOCALES) {
          const values = texts(entry, locale);
          for (const value of values) {
            expect(value.trim(), `${key} (${locale})`).not.toBe("");
          }
          expect(placeholders(values), `${key} (${locale})`).toEqual(expected);
        }
        // Swiss German writes « ss », never « ß ».
        for (const value of texts(entry, "de")) {
          expect(value, key).not.toMatch(/ß/);
        }
      }
    },
  );

  it("never reuse a common key: a domain message would hide it", () => {
    const shared = new Set(Object.keys(common));
    for (const [name, catalog] of CATALOGS) {
      if (catalog === common) continue;
      const clashes = Object.keys(catalog).filter((key) => shared.has(key));
      expect(clashes, name).toEqual([]);
    }
  });
});

describe("translate", () => {
  it("fills placeholders and formats numbers per language", () => {
    expect(
      translate(corpusMessages, "processedOf", { processed: 1234, total: 5000 }, "en"),
    ).toBe("1,234 / 5,000 documents");
    expect(
      translate(corpusMessages, "processedOf", { processed: 1234, total: 5000 }, "de"),
    ).toBe(`${formatNumber(1234, "de")} / ${formatNumber(5000, "de")} Dokumente`);
    // A placeholder without a value stays, for `rich` to fill.
    expect(translate(common, "quoted", {}, "fr")).toBe("« {text} »");
  });

  it("picks the plural form by each language's rules", () => {
    const count = (n: number, locale: Locale) =>
      translate(corpusMessages, "documentCount", { count: n }, locale);
    expect(count(1, "fr")).toBe("1 document");
    expect(count(2, "fr")).toBe("2 documents");
    // French counts zero as singular, English as plural.
    expect(count(0, "fr")).toBe("0 document");
    expect(count(0, "en")).toBe("0 documents");
    expect(count(1, "de")).toBe("1 Dokument");
    expect(count(3, "de")).toBe("3 Dokumente");
    expect(count(1, "it")).toBe("1 documento");
    expect(count(3, "it")).toBe("3 documenti");
  });

  it("places elements in a message with rich()", () => {
    render(
      <p data-testid="rich">
        {rich("Matches: {number} documents", { number: <strong>12</strong> })}
      </p>,
    );
    expect(screen.getByTestId("rich")).toHaveTextContent(
      "Matches: 12 documents",
    );
    expect(screen.getByText("12").tagName).toBe("STRONG");
  });
});

describe("formats", () => {
  it("writes dates, lists and language names in the interface language", () => {
    const months: Record<Locale, RegExp> = {
      fr: /déc/,
      de: /Dez/,
      it: /dic/,
      en: /Dec/,
    };
    for (const locale of LOCALES) {
      expect(formatDate("2026-12-01", locale)).toMatch(months[locale]);
    }
    expect(formatList(["a", "b", "c"], "fr")).toBe("a, b et c");
    expect(formatList(["a", "b", "c"], "de")).toBe("a, b und c");
    expect(formatList(["a", "b", "c"], "it")).toBe("a, b e c");
    expect(formatList(["a", "b", "c"], "en")).toBe("a, b and c");
    expect(formatList(["a", "b"], "fr", "disjunction")).toBe("a ou b");
    expect(languageName("de", { capitalized: true, locale: "fr" })).toBe(
      "Allemand",
    );
    expect(languageName("fr", { locale: "de" })).toBe("Französisch");
    expect(languageName("de", { locale: "it" })).toBe("tedesco");
    expect(languageName("it", { locale: "en" })).toBe("Italian");
  });
});

describe("switching the interface language", () => {
  const HEADINGS: Record<Locale, RegExp> = {
    fr: /^Posez une question juridique\./,
    de: /^Stellen Sie eine Rechtsfrage\./,
    it: /^Ponete una domanda giuridica\./,
    en: /^Ask a legal question\./,
  };

  beforeEach(() => {
    __setAppContextForTests({ user: { isAuthenticated: false, email: "" } });
  });

  it("translates the page from the language menu and remembers the choice", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter>
        <ThemeProvider>
          <TooltipProvider>
            <LandingPage />
          </TooltipProvider>
        </ThemeProvider>
      </MemoryRouter>,
    );
    expect(
      screen.getByRole("heading", { level: 1, name: HEADINGS.fr }),
    ).toBeInTheDocument();
    expect(document.documentElement.lang).toBe("fr");

    const choices: [Locale, string, string][] = [
      ["de", "Deutsch", "Anmelden"],
      ["it", "Italiano", "Accedi"],
      ["en", "English", "Sign in"],
      ["fr", "Français", "Se connecter"],
    ];
    for (const [locale, name, signIn] of choices) {
      await user.click(
        screen.getByRole("button", {
          name: /Langue de l’interface|Sprache der Oberfläche|Lingua dell’interfaccia|Interface language/,
        }),
      );
      await user.click(await screen.findByRole("menuitemradio", { name }));
      expect(
        await screen.findByRole("heading", { level: 1, name: HEADINGS[locale] }),
      ).toBeInTheDocument();
      expect(
        screen.getAllByRole("link", { name: new RegExp(`^${signIn}`) }).length,
      ).toBeGreaterThan(0);
      expect(document.documentElement.lang).toBe(locale);
      expect(window.localStorage.getItem(LOCALE_STORAGE_KEY)).toBe(locale);
    }
  });

  it("renders a component again in the new language, numbers included", () => {
    render(<DocumentTopic topic="Bail" keywords="congé, loyer" score={87.25} />);
    for (const locale of LOCALES) {
      act(() => setLocale(locale));
      expect(
        screen.getByText(
          translate(
            corpusMessages,
            "topicScore",
            { score: formatPercent(87.25, 1, locale) },
            locale,
          ),
        ),
      ).toBeInTheDocument();
      expect(
        screen.getByText(translate(corpusMessages, "keywordsLabel", {}, locale)),
      ).toBeInTheDocument();
    }
    expect(screen.getByText("Topic score 87.3%")).toBeInTheDocument();
  });
});
