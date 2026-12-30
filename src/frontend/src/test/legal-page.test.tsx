import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { privacy } from "@/i18n/legal/privacy";
import { terms } from "@/i18n/legal/terms";
import type { LegalText } from "@/i18n/legal/types";
import { LOCALES } from "@/i18n/locale";
import { ThemeProvider } from "@/hooks/use-theme";
import { __setAppContextForTests } from "@/lib/context";
import { LegalPage } from "@/pages/legal-page";
import { TestProviders } from "@/test/research-test-utils";

/** What must match between languages: sections, blocks, placeholders. */
function shape(text: LegalText) {
  return text.sections.map((section) =>
    section.body.map((block) => [
      Array.isArray(block) ? block.length : 0,
      (JSON.stringify(block).match(/\{\w+\}/g) ?? []).sort(),
    ]),
  );
}

afterEach(() => __setAppContextForTests(null));

describe("legal pages", () => {
  it.each(LOCALES)("say the same in %s as in French", (locale) => {
    for (const { texts } of [terms, privacy]) {
      expect(shape(texts[locale])).toEqual(shape(texts.fr));
    }
  });

  it.each(["terms", "privacy"] as const)(
    "%s names the seller and leaves no placeholder",
    (document) => {
      __setAppContextForTests({
        legal: {
          name: "Exemple Droit",
          address: "Rue du Test 1, 1200 Genève",
          uid: "",
          email: "contact@example.test",
        },
      });
      const { container } = render(
        <TestProviders initialEntry="/">
          <ThemeProvider>
            <LegalPage document={document} />
          </ThemeProvider>
        </TestProviders>,
      );
      expect(screen.getByText("Exemple Droit")).toBeInTheDocument();
      expect(screen.getByText("Rue du Test 1, 1200 Genève")).toBeInTheDocument();
      expect(
        screen.getAllByRole("link", { name: "contact@example.test" })[0],
      ).toHaveAttribute("href", "mailto:contact@example.test");
      expect(container.textContent).not.toMatch(/\{\w+\}/);
    },
  );
});
