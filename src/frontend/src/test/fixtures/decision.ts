import type { CitedBy, DecisionHistory } from "@/api/decisions";
import type { Decision, StatuteArticle } from "@/api/research";
import type { StatuteCitedBy } from "@/api/statutes";
import type { MockHandler } from "@/test/mock-fetch";

import { decisionFixture } from "./research-memo";

/** `[start, end)` of `phrase` in `text`, in code points (as the server counts). */
export function codePointSpan(text: string, phrase: string): [number, number] {
  const index = text.indexOf(phrase);
  if (index < 0) throw new Error(`"${phrase}" is not in the text`);
  const start = Array.from(text.slice(0, index)).length;
  return [start, start + Array.from(phrase).length];
}

/** The offset where `phrase` starts, in code points. */
function codePointAt(text: string, phrase: string): number {
  return codePointSpan(text, phrase)[0];
}

// A character outside the BMP before the links: code-point and UTF-16
// offsets differ from there on.
const LINKED_TEXT =
  "Faits\n\nA. Le recourant (\u{1D417}.) a été placé en détention provisoire.\n\n" +
  "Considérant en droit\n\n2. Selon l'ATF 143 IV 339 consid. 3.1, l'indemnité " +
  "de l'art. 429 CPP couvre la détention injustifiée.\n\n" +
  "Par ces motifs, le Tribunal fédéral prononce :\n\n1. Le recours est admis.";

/** A decision with links to a leading decision and a statute, and sections. */
export const linkedDecisionFixture: Decision = {
  ...decisionFixture,
  text: LINKED_TEXT,
  links: [
    {
      start: codePointSpan(LINKED_TEXT, "ATF 143 IV 339")[0],
      end: codePointSpan(LINKED_TEXT, "ATF 143 IV 339")[1],
      kind: "decision",
      source: "atf",
      record_key: "CH_BGE_006_BGE-143-IV-339_2017",
    },
    {
      start: codePointSpan(LINKED_TEXT, "art. 429 CPP")[0],
      end: codePointSpan(LINKED_TEXT, "art. 429 CPP")[1],
      kind: "statute",
      act: "CPP",
      sr: "312.0",
      article: "429",
      canton: "",
    },
  ],
  sections: {
    facts: [0, codePointAt(LINKED_TEXT, "Considérant en droit")],
    reasoning: [
      codePointAt(LINKED_TEXT, "Considérant en droit"),
      codePointAt(LINKED_TEXT, "Par ces motifs"),
    ],
  },
  outcome: {
    value: "admitted",
    basis: "operative",
    passage: "Le recours est admis.",
  },
};

export const statuteFixture: StatuteArticle = {
  sr: "312.0",
  act_abbr: "CPP",
  act_title: "Code de procédure pénale suisse",
  lang: "fr",
  article: "429",
  heading: "Prétentions",
  text: "1 Si le prévenu est acquitté totalement ou en partie, il a droit à une indemnité.",
  url: "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429",
  version_date: "2024-01-01",
  paragraphs: [],
  commentaries: [],
};

/** A commentary on art. 429 CPP, in French (machine translated). */
export const statuteCommentaryFixture: StatuteArticle["commentaries"][number] =
  {
    source: "onlinekommentar",
    title: "Art. 429 CPP",
    kind: "article",
    subdivision: "",
    language: "fr",
    original_language: "de",
    translated: true,
    authors: ["Anna Muster", "Ben Beispiel"],
    editors: ["Clara Exemple"],
    citation: "OK-Muster/Beispiel, Art. 429 CPP",
    citation_long:
      "Anna Muster/Ben Beispiel, Commentaire de l’art. 429 CPP, in : Clara Exemple (édit.), Commentaire du Code de procédure pénale",
    date: "2025-03-01",
    paragraphs: 24,
    url: "https://onlinekommentar.ch/fr/kommentare/stpo429",
    pdf_url: "https://onlinekommentar.ch/fr/kommentare/stpo429/print",
    licence: "CC BY 4.0",
    licence_url: "https://creativecommons.org/licenses/by/4.0/",
  };

const APPLIES =
  "L'indemnité au sens de l'art. 429 al. 1 let. c CPP est due dès le premier jour de détention.";

/** Page 1 of the decisions applying art. 429 CPP. */
export const statuteCitedByFixture: StatuteCitedBy = {
  sr: "312.0",
  act: "CPP",
  article: "429",
  lang: "fr",
  citation: "art. 429 CPP",
  phrases: ["art. 429 CPP", "art. 429 al. 1 CPP"],
  since: "2011-01-01",
  page: 1,
  page_size: 20,
  total: 12878,
  timed_out: false,
  unconfirmed: 0,
  has_more: true,
  results: [
    {
      source: "vd_tc",
      record_key: "VD_TC_FIXTURE_429",
      court: "Tribunal cantonal (VD)",
      level: "cantonal",
      canton: "VD",
      citation: "CAPE 10 novembre 2026/725",
      decision_date: "2026-11-10",
      language: "fr",
      title: "",
      url: "",
      treatment: "cited",
      passages: [
        {
          text: APPLIES,
          highlights: [codePointSpan(APPLIES, "art. 429 al. 1 let. c CPP")],
          treatment: "cited",
        },
      ],
      appeal: null,
      outcome: {
        value: "partly_admitted",
        basis: "operative",
        passage: "L'appel est partiellement admis.",
      },
    },
  ],
};

const MENTION =
  "Selon la jurisprudence (arrêt 6B_1234/2020 du 1er mars 2021 consid. 2.3), le montant est de 200 francs par jour.";
const CITED =
  "Le recourant invoque l'arrêt 6B_1234/2020, qui concerne une autre période de détention.";
const CRITICIZED =
  "La solution retenue dans l'arrêt 6B_1234/2020 est critiquable à plusieurs égards.";

/** Page 1 of the decisions citing `decisionFixture`. */
export const citedByFixture: CitedBy = {
  source: decisionFixture.source,
  record_key: decisionFixture.record_key,
  citation: decisionFixture.citation,
  phrases: ["6B_1234/2020"],
  page: 1,
  page_size: 20,
  total: 45,
  has_more: true,
  results: [
    {
      source: "vd_tc",
      record_key: "VD_TC_FIXTURE_1",
      court: "Tribunal cantonal (VD)",
      level: "cantonal",
      canton: "VD",
      citation: "CAPE 30 juillet 2021/315",
      decision_date: "2021-07-30",
      language: "fr",
      title: "",
      url: "",
      treatment: "cited",
      passages: [
        {
          text: MENTION,
          highlights: [codePointSpan(MENTION, "6B_1234/2020")],
          treatment: "cited",
        },
      ],
      appeal: null,
      outcome: {
        value: "dismissed",
        basis: "operative",
        passage: "L'appel est rejeté.",
      },
    },
    {
      source: "ju_tpi",
      record_key: "JU_TPI_FIXTURE_1",
      court: "Tribunal de première instance (JU)",
      level: "cantonal",
      canton: "JU",
      citation: "TPI 2026 66",
      decision_date: "2026-09-23",
      language: "fr",
      title: "",
      url: "",
      treatment: "cited",
      passages: [
        {
          text: CITED,
          highlights: [codePointSpan(CITED, "6B_1234/2020")],
          treatment: "cited",
        },
      ],
      appeal: null,
      outcome: null,
    },
  ],
  signals: [
    {
      source: "bundesgericht",
      record_key: "BGER_FIXTURE_2",
      court: "Tribunal fédéral",
      level: "federal",
      canton: "CH",
      citation: "6B_99/2024",
      decision_date: "2024-05-02",
      language: "fr",
      title: "",
      url: "",
      treatment: "criticized",
      passages: [
        {
          text: CRITICIZED,
          highlights: [codePointSpan(CRITICIZED, "6B_1234/2020")],
          treatment: "criticized",
        },
      ],
      appeal: null,
      outcome: null,
    },
  ],
  published_as: {
    source: "atf",
    record_key: "CH_BGE_006_BGE-147-IV-1_2021",
    citation: "ATF 147 IV 1",
    decision_date: "2021-03-01",
  },
};

/** A cantonal judgment the Federal Court partly set aside on appeal. */
export const appealedDecisionFixture: Decision = {
  ...decisionFixture,
  source: "vd_tc",
  record_key: "VD_TC_FIXTURE_APPEALED",
  court: "Tribunal cantonal (VD)",
  level: "cantonal",
  canton: "VD",
  citation: "CAPE 12 mars 2020/101",
  decision_date: "2020-03-12",
  title: "Indemnisation pour détention injustifiée (fixture cantonale)",
};

const APPEAL_HEADER =
  "Recours contre le jugement de la Cour d'appel pénale du Tribunal cantonal du canton de Vaud du 12 mars 2020 (CAPE 12 mars 2020/101).";
const APPEAL_RULING =
  "Le recours est partiellement admis. Le jugement attaqué est annulé et la cause est renvoyée à l'autorité cantonale pour nouvelle décision.";

/** Its history: the appeal ruling, and how often it is cited. */
export const appealHistoryFixture: DecisionHistory = {
  source: appealedDecisionFixture.source,
  record_key: appealedDecisionFixture.record_key,
  citation: appealedDecisionFixture.citation,
  subsequent_history: [
    {
      source: "bundesgericht",
      record_key: "FIXTURE_CH_BGer_6B-500-2020",
      court: "Tribunal fédéral",
      citation: "6B_500/2020",
      decision_date: "2020-11-05",
      language: "fr",
      outcome: "partly_set_aside",
      passage: APPEAL_RULING,
    },
  ],
  cited_by_total: 1,
};

/** Its « Cited by » page: the appeal ruling, marked as such. */
export const appealCitedByFixture: CitedBy = {
  source: appealedDecisionFixture.source,
  record_key: appealedDecisionFixture.record_key,
  citation: appealedDecisionFixture.citation,
  phrases: ["CAPE 12 mars 2020/101"],
  page: 1,
  page_size: 20,
  total: 1,
  has_more: false,
  results: [
    {
      source: "bundesgericht",
      record_key: "FIXTURE_CH_BGer_6B-500-2020",
      court: "Tribunal fédéral",
      level: "federal",
      canton: "CH",
      citation: "6B_500/2020",
      decision_date: "2020-11-05",
      language: "fr",
      title: "",
      url: "",
      treatment: "cited",
      passages: [
        {
          text: APPEAL_HEADER,
          highlights: [codePointSpan(APPEAL_HEADER, "CAPE 12 mars 2020/101")],
          treatment: "cited",
        },
      ],
      appeal: { outcome: "partly_set_aside", passage: APPEAL_RULING },
      outcome: {
        value: "partly_admitted",
        basis: "operative",
        passage: "Le recours est partiellement admis.",
      },
    },
  ],
  signals: [],
  published_as: null,
};

/** No decision cites it. */
export function emptyCitedBy(decision: Decision): CitedBy {
  return {
    source: decision.source,
    record_key: decision.record_key,
    citation: decision.citation,
    phrases: [decision.citation],
    page: 1,
    page_size: 20,
    total: 0,
    has_more: false,
    results: [],
    signals: [],
    published_as: null,
  };
}

/**
 * The decision viewer's backend: the decision, its history, its « Cited
 * by » pages (or an error status) and the statute articles, by URL.
 */
export function decisionBackend(
  decision: Decision,
  options: {
    citedBy?: (page: number) => CitedBy;
    citedByStatus?: number;
    history?: DecisionHistory;
    /** Statute endpoint bodies (articles, their « cited by »), by URL. */
    statutes?: Record<string, StatuteArticle | StatuteCitedBy>;
  } = {},
): MockHandler {
  return (url) => {
    if (url.endsWith("/history/")) {
      return {
        body: options.history ?? {
          source: decision.source,
          record_key: decision.record_key,
          citation: decision.citation,
          subsequent_history: [],
          cited_by_total: options.citedBy?.(1).total ?? 0,
        },
      };
    }
    const citedBy = url.match(/\/cited-by\/\?page=(\d+)$/);
    if (citedBy) {
      if (options.citedByStatus) {
        return {
          status: options.citedByStatus,
          body: { detail: "The case-law search service is unavailable." },
        };
      }
      const page = Number(citedBy[1]);
      return {
        body: options.citedBy?.(page) ?? emptyCitedBy(decision),
      };
    }
    if (url.startsWith("/api/project/statutes/")) {
      const statute = options.statutes?.[url];
      return statute
        ? { body: statute }
        : { status: 404, body: { detail: "Not found." } };
    }
    if (url.startsWith("/api/project/decisions/")) return { body: decision };
    return { status: 599, body: { detail: `Unexpected ${url}` } };
  };
}
