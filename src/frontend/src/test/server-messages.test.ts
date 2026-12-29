import { existsSync, readFileSync } from "node:fs";
import { resolve } from "node:path";

import { describe, expect, it } from "vitest";

import { setLocale } from "@/i18n/locale";
import { progressMessages } from "@/i18n/messages/research-progress";
import { ApiError } from "@/lib/api-client";
import { errorMessage } from "@/lib/errors";
import {
  localizeProgress,
  localizeServerMessage,
  serverMessageKey,
} from "@/lib/server-messages";

const ROOT = resolve(process.cwd(), "../..");
const RESEARCH = `${ROOT}/src/backend/literev/libs/research`;

/** The string constants `NAME = "…"` or `NAME = ("…" "…")` of a module. */
function constants(file: string): Array<[string, string]> {
  const source = readFileSync(file, "utf8");
  return [
    ...source.matchAll(
      /^([A-Z_]+_ERROR|NOT_CONFIGURED_[A-Z]+) = (?:\(\n((?:\s+"[^\n]*"\n)+)\)|("[^\n]*"))/gm,
    ),
  ].map((match) => [
    match[1],
    [...(match[2] ?? match[3]).matchAll(/"([^"\n]*)"/g)]
      .map((part) => part[1])
      .join(""),
  ]);
}

describe("the server's messages", () => {
  it.runIf(existsSync(RESEARCH))(
    "knows every failure the research code can store",
    () => {
      const all = ["llm", "runner", "service", "intake"].flatMap((name) =>
        constants(`${RESEARCH}/${name}.py`),
      );
      expect(all.length).toBeGreaterThan(18);
      const unknown = all.filter(
        ([name, text]) =>
          serverMessageKey(text) === null &&
          // The composer says it itself (`keyQuestionsFailed`).
          name !== "UNAVAILABLE_ERROR",
      );
      expect(unknown).toEqual([]);
    },
  );

  it.runIf(existsSync(`${ROOT}/libs/lr-research`))(
    "has the engine's progress messages word for word",
    () => {
      const source = readFileSync(
        `${ROOT}/libs/lr-research/src/lr_research/i18n.py`,
        "utf8",
      )
        // Adjacent literals are one string.
        .replace(/"\n\s+"/g, "");
      for (const [key, entry] of Object.entries(progressMessages)) {
        const block = source.slice(source.indexOf(`"${key}": {`));
        for (const [locale, text] of Object.entries(entry)) {
          expect(block.slice(0, 900), key).toContain(`"${locale}": "${text}"`);
        }
      }
      expect(source.match(/^ {4}"progress\./gm)).toHaveLength(
        Object.keys(progressMessages).length,
      );
    },
  );

  it("are said in the interface language, with their values", () => {
    const limit =
      "The research took longer than 30 minutes and was stopped. The language model or the search service may be slow right now; please try again later.";
    expect(localizeServerMessage(limit)).toBe(
      "La recherche a dépassé la durée maximale (30 min) et a été arrêtée. Relancez-la plus tard.",
    );
    setLocale("de");
    expect(localizeServerMessage(limit)).toContain("(30 Min.)");
    expect(localizeServerMessage("Something new.")).toBeNull();
  });

  it("follow the interface even for the engine's progress", () => {
    setLocale("de");
    expect(localizeProgress("Lecture des décisions (3/12)…")).toBe(
      "Lektüre der Entscheide (3/12)…",
    );
    expect(localizeProgress("Autre étape")).toBe("Autre étape");
  });

  it("never show in English in another interface when unknown", () => {
    const error = (status: number) =>
      new ApiError(status, ["Raw words."], { detail: "Raw words." });
    expect(errorMessage(error(409))).toContain("Rechargez la page");
    expect(errorMessage(error(429))).toContain("Trop de demandes");
    expect(errorMessage(error(503))).toContain("momentanément indisponible");
    expect(errorMessage(error(400), "Refusé.")).toBe("Refusé. (erreur 400)");
    setLocale("en");
    expect(errorMessage(error(400))).toBe("Raw words.");
  });
});
