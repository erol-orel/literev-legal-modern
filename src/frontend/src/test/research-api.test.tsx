import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  createResearch,
  fetchKeyQuestions,
  decisionCredit,
  decisionPath,
  deleteResearch,
  fetchDecision,
  fetchFeedback,
  fetchResearch,
  fetchResearchList,
  fetchStatute,
  normalizeDecision,
  normalizeFeedback,
  normalizeMemo,
  normalizePreview,
  normalizeResearch,
  parseDecisionPath,
  RESEARCH_LIST_POLL_INTERVAL_MS,
  RESEARCH_POLL_INTERVAL_MS,
  researchKeys,
  researchReportUrl,
  rerunResearch,
  saveFeedback,
  stageIndex,
  stageStates,
  useCreateResearch,
  useResearch,
  useResearchList,
  useSaveFeedback,
  withFreshHead,
  type ResearchFeedback,
  type ResearchListPage,
  type ResearchSummary,
} from "@/api/research";
import { __setAppContextForTests, getAppContext } from "@/lib/context";
import { retryDelay, TRANSIENT_RETRIES } from "@/lib/errors";
import { assignLocation } from "@/lib/navigation";
import { fetchBody, fetchCalls, mockFetch } from "@/test/mock-fetch";
import {
  researchFixture,
  researchMemoFixture,
  researchPreviewFixture,
  researchSummariesFixture,
} from "@/test/fixtures/research-memo";

vi.mock("@/lib/navigation", () => ({
  assignLocation: vi.fn(),
  currentPath: () => "/research/12/",
}));

const apiUrls = () => getAppContext().api;

beforeEach(() => {
  __setAppContextForTests(null);
  vi.mocked(assignLocation).mockClear();
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("research API types", () => {
  it("keeps a complete memo unchanged (undated decisions become null)", () => {
    expect(normalizeMemo(researchMemoFixture)).toEqual({
      ...researchMemoFixture,
      case_law: researchMemoFixture.case_law.map((decision) => ({
        ...decision,
        decision_date: decision.decision_date || null,
      })),
    });
  });

  it("treats the optional memo keys as absent when missing or unusable", () => {
    const memo = normalizeMemo({ title: "Sans extras" });
    expect(memo.assessment).toBeNull();
    expect(memo.draft).toBeNull();
    expect(memo.gaps).toEqual([]);
    expect(memo.amounts.comparables).toEqual([]);

    const partial = normalizeMemo({
      assessment: {
        scenarios: [{ id: "A" }, { id: "B", condition: "Classement" }],
        chances: { rating: "certain", reason: "Garanti" },
        next_action: { deadline: "10 jours" },
      },
      draft: { title: "Requête", outline: [] },
      case_law: [
        { id: "S1", points: [{}, { rule: "Règle" }], cited: ["ATF 1"] },
      ],
      amounts: {
        comparables: [
          { source_id: "S1", amount: "abc" },
          { source_id: "S1", amount: 200, days: "22", daily_rate: 200 },
        ],
        items: [{ label: "Tort moral", days: "x" }],
      },
    });
    // A rating outside good/uncertain/poor is never shown as a verdict.
    expect(partial.assessment).toEqual({
      scenarios: [
        {
          id: "B",
          condition: "Classement",
          outcome: "",
          rating: "",
          amount_range: "",
          citations: [],
        },
      ],
      chances: null,
      confidence: null,
      next_action: null,
    });
    expect(partial.draft).toBeNull();
    expect(partial.case_law[0].points).toEqual([
      { rule: "Règle", quote: "", pinpoint: "", quote_verified: false },
    ]);
    expect(partial.case_law[0].cited).toEqual(["ATF 1"]);
    expect(partial.amounts.comparables).toHaveLength(1);
    expect(partial.amounts.comparables[0]).toMatchObject({
      amount: 200,
      days: 22,
      daily_rate: 200,
      year: null,
    });
    expect(partial.amounts.items[0].days).toBeNull();
  });

  it("keeps the reader's assessment only when the memo records it", () => {
    const memo = normalizeMemo({
      case_law: [
        { id: "S1" },
        {
          id: "S2",
          stance: "hostile",
          relevance_level: "none",
          issues: "I1",
          leading: "true",
          former_law: 1,
        },
        {
          id: "S3",
          stance: "adverse",
          relevance_level: "low",
          issues: ["I2", ""],
          leading: true,
          former_law: true,
        },
      ],
    });
    // Older memos and unusable values: no claim about the decision.
    for (const decision of memo.case_law.slice(0, 2)) {
      expect(decision).toMatchObject({
        stance: null,
        relevance_level: null,
        issues: [],
        leading: false,
        former_law: false,
      });
    }
    expect(memo.case_law[2]).toMatchObject({
      stance: "adverse",
      relevance_level: "low",
      issues: ["I2"],
      leading: true,
      former_law: true,
    });
  });

  it("normalizes the partial results of a running research", () => {
    expect(normalizePreview(null)).toBeNull();
    expect(normalizePreview([])).toBeNull();
    expect(normalizePreview(researchPreviewFixture)).toEqual({
      ...researchPreviewFixture,
      decisions: researchPreviewFixture.decisions.map((decision) => ({
        ...decision,
        decision_date: decision.decision_date || null,
      })),
    });

    const early = normalizePreview({
      language: "fr",
      issues: [{ id: "I1", question: "Droit à une indemnité" }, {}],
      statutes: [{ label: "Art. 429 CPP", url: "javascript:alert(1)" }],
      decisions: [{ id: "S9", status: "reading", url: "https://x.test/d" }],
    });
    expect(early).toMatchObject({
      issues: [{ id: "I1", question: "Droit à une indemnité" }],
      missing_facts: [],
      statutes: [{ label: "Art. 429 CPP", url: "", from_plan: true }],
      // Not yet searched: the count stays unknown, never 0.
      decisions_found: null,
      found: [],
    });
    // Preview decisions carry no memo id and only known statuses.
    expect(early?.decisions[0]).toMatchObject({
      id: "",
      status: "pending",
      url: "https://x.test/d",
    });
    expect(
      normalizeResearch({ status: "running", preview: researchPreviewFixture })
        .preview?.decisions_found,
    ).toBe(87);
    expect(normalizeResearch({ status: "completed" }).preview).toBeNull();
  });

  it("normalizes feedback, keeping only valid ratings", () => {
    expect(normalizeFeedback(null)).toEqual({
      rating: null,
      comment: "",
      not_relevant: [],
      updated_at: null,
    });
    expect(
      normalizeFeedback({
        rating: 2,
        comment: "Il manque l'ATF 146 IV 231.",
        not_relevant: ["S3", "S3", ""],
        updated_at: "2026-12-04T10:00:00Z",
      }),
    ).toEqual({
      rating: null,
      comment: "Il manque l'ATF 146 IV 231.",
      not_relevant: ["S3"],
      updated_at: "2026-12-04T10:00:00Z",
    });
    expect(normalizeFeedback({ rating: -1 }).rating).toBe(-1);
  });

  it("fills every missing memo field with a safe default", () => {
    const memo = normalizeMemo({
      title: "Partiel",
      issues: [{ id: "I1", question: "Q", confidence: "certain" }, null, "x"],
      case_law: [{ id: "S1", level: "supreme", quote_verified: "yes" }],
    });
    expect(memo.language).toBe("fr");
    expect(memo.facts).toEqual({
      established: [],
      summary: "",
      assumptions: [],
      missing_facts: [],
    });
    expect(memo.issues).toHaveLength(1);
    expect(memo.issues[0].confidence).toBe("medium");
    expect(memo.issues[0].citations).toEqual([]);
    expect(memo.case_law[0].level).toBe("cantonal");
    expect(memo.case_law[0].quote_verified).toBe(false);
    expect(memo.case_law[0].decision_date).toBeNull();
    expect(memo.arguments).toEqual({ for: [], against: [] });
    expect(memo.court_preparation.checklist).toEqual([]);
    expect(memo.search_trace).toEqual({
      queries: [],
      dropped: [],
      similar: [],
      forum_canton: "",
      regime_changes: [],
      lawyer: null,
      sources_searched: [],
      sources_without_results: [],
      levels: {},
      decisions_considered: null,
      statutes_considered: null,
      found: [],
    });
  });

  it("keeps the practice levels of bodies that are not courts", () => {
    const memo = normalizeMemo({
      case_law: [
        { id: "S1", level: "administrative" },
        { id: "S2", level: "arbitration" },
      ],
      search_trace: {
        levels: {
          administrative: { found: 3, read: 1, retained: 1 },
          arbitration: { found: 1, read: 1, retained: 1 },
        },
      },
    });
    // Never mistaken for a cantonal court.
    expect(memo.case_law.map((decision) => decision.level)).toEqual([
      "administrative",
      "arbitration",
    ]);
    expect(Object.keys(memo.search_trace?.levels ?? {})).toEqual([
      "administrative",
      "arbitration",
    ]);
  });

  it("reads each search's kind and issues, and the searches left out", () => {
    const trace = normalizeMemo({
      search_trace: {
        queries: [
          { language: "fr", query: "429 CPP", kind: "forum", issues: ["I1"] },
          // Stored before searches recorded their kind.
          { language: "de", query: "429 StPO" },
          { language: "fr", query: "", kind: "rule" },
        ],
        dropped: [{ language: "it", query: "429 CPP", kind: "other" }],
        forum_canton: "GE",
        regime_changes: [{ act: "CPP", since: "2011-01-01" }, { act: "x" }],
      },
    }).search_trace;
    expect(trace.queries).toEqual([
      { language: "fr", query: "429 CPP", kind: "forum", issues: ["I1"] },
      { language: "de", query: "429 StPO", kind: null, issues: [] },
    ]);
    expect(trace.dropped).toEqual([
      { language: "it", query: "429 CPP", kind: null, issues: [] },
    ]);
    expect(trace.forum_canton).toBe("GE");
    expect(trace.regime_changes).toEqual([{ act: "CPP", since: "2011-01-01" }]);
  });

  it("never turns a missing or unreadable verification into zeros", () => {
    expect(normalizeMemo({}).verification).toBeNull();
    expect(normalizeMemo({ verification: null }).verification).toBeNull();
    expect(normalizeMemo({ verification: {} }).verification).toBeNull();
    expect(
      normalizeMemo({ verification: { citations_total: "abc" } }).verification,
    ).toBeNull();
    expect(
      normalizeMemo({
        verification: {
          citations_total: 3,
          citations_verified: 5,
          quotes_total: 0,
          quotes_verified: 0,
        },
      }).verification,
    ).toEqual({
      citations_total: 3,
      citations_verified: 3,
      quotes_total: 0,
      quotes_verified: 0,
      // Older memos have no counts: unknown, not zero.
      removed: null,
      unverified: null,
      unsupported_statements: [],
      warnings: [],
    });
  });

  it("drops amounts that are not numbers instead of showing 0", () => {
    const memo = normalizeMemo({
      case_law: [
        {
          id: "S1",
          amounts: [
            { amount: "abc", currency: "CHF", unit: "total" },
            { amount: "CHF 200", currency: "CHF", unit: "per_day" },
            { amount: null },
            { amount: "250", currency: "CHF", unit: "per_day" },
            { amount: 1500.5, currency: "CHF", unit: "total" },
          ],
        },
      ],
    });
    expect(memo.case_law[0].amounts.map((a) => a.amount)).toEqual([
      250, 1500.5,
    ]);
  });

  it("keeps only http(s) links from the memo and decisions", () => {
    const memo = normalizeMemo({
      legal_bases: [
        { id: "L1", url: "javascript:alert('basis-url')" },
        { id: "L2", url: "https://www.fedlex.admin.ch/eli/cc/2010/267/fr" },
      ],
      case_law: [
        { id: "S1", url: "JAVAscript:alert(1)" },
        { id: "S2", url: "data:text/html,<script>alert(1)</script>" },
        { id: "S3", url: " http://example.test/x " },
        { id: "S4", url: "/\\evil.example/phish" },
      ],
    });
    expect(memo.legal_bases.map((b) => b.url)).toEqual([
      "",
      "https://www.fedlex.admin.ch/eli/cc/2010/267/fr",
    ]);
    expect(memo.case_law.map((d) => d.url)).toEqual([
      "",
      "",
      "http://example.test/x",
      "",
    ]);
    expect(normalizeDecision({ url: "javascript:alert(1)" }).url).toBe("");
  });

  it("normalizes the decision's attribution and provenance", () => {
    expect(
      normalizeDecision({
        source: "echr",
        credit: " \u00a9 ECHR-CEDH ",
        ocr: "true",
        unofficial_translation: 1,
      }),
    ).toMatchObject({
      credit: "\u00a9 ECHR-CEDH",
      ocr: true,
      unofficial_translation: true,
    });
    expect(normalizeDecision({ source: "atf" })).toMatchObject({
      credit: "",
      ocr: false,
      unofficial_translation: false,
    });
    // ECHR text always carries the Court's credit, even without the field.
    expect(decisionCredit({ source: "echr", credit: "" })).toBe(
      "\u00a9 ECHR-CEDH",
    );
    expect(decisionCredit({ source: "echr", credit: "Traduction : X" })).toBe(
      "Traduction : X",
    );
    expect(decisionCredit({ source: "atf", credit: "" })).toBe("");
  });

  it("reads the progress of each research in the list", async () => {
    mockFetch(() => ({
      body: {
        count: 2,
        next: null,
        active: 2,
        results: [
          { id: 3, status: "running", stage: "writing", progress: 85 },
          { id: 2, status: "running", stage: "indexing", progress: "x" },
        ],
      },
    }));
    const page = await fetchResearchList(apiUrls());
    expect(
      page.results.map(({ id, stage, progress }) => ({ id, stage, progress })),
    ).toEqual([
      { id: 3, stage: "writing", progress: 85 },
      { id: 2, stage: null, progress: 0 },
    ]);
  });

  it("normalizes a research object; an unknown stage becomes null", () => {
    const research = normalizeResearch({
      id: 5,
      question: "Q",
      status: "running",
      stage: "case_law",
      progress: 42,
      parent: null,
      result: null,
    });
    expect(research).toMatchObject({
      id: 5,
      status: "running",
      stage: "case_law",
      progress: 42,
      parent: null,
      options: { sources: [], languages: [] },
      facts: [],
      result: null,
    });
    expect(
      normalizeResearch({
        facts: [
          { question: "Classement ?", answer: "Oui" },
          { question: "Revenu ?", answer: "" },
          "bruit",
        ],
      }).facts,
    ).toEqual([{ question: "Classement ?", answer: "Oui" }]);
    expect(
      normalizeResearch({ status: "running", stage: "indexing" }).stage,
    ).toBeNull();
  });

  it("derives the state of each stage, falling back to the progress", () => {
    expect(stageStates("pending", 0)).toEqual(Array(6).fill("upcoming"));
    expect(stageStates("running", stageIndex("case_law", 10))).toEqual([
      "done",
      "done",
      "current",
      "upcoming",
      "upcoming",
      "upcoming",
    ]);
    expect(stageStates("completed", stageIndex("done", 100))).toEqual(
      Array(6).fill("done"),
    );
    // Unknown stage: the progress ranges of the contract decide.
    expect(stageIndex(null, 0)).toBe(0);
    expect(stageIndex(null, 40)).toBe(2);
    expect(stageIndex(null, 85)).toBe(4);
    expect(stageIndex(null, 100)).toBe(5);
  });
});

describe("decision paths", () => {
  it.each([
    ["CH_BGer_006_6B-1234-2020_2021-03-01"],
    ["001-12345/fr"],
    ["ACPR/12/2021 #5?a=b%2Fc"],
    ["../../research/1/?x="],
    ["100%"],
  ])("round-trips the record key %s through the viewer path", (key) => {
    const path = decisionPath("chambre_penale", key);
    // ".." never survives as a path segment, so the URL cannot escape.
    expect(new URL(path, "https://app.test").pathname).toBe(path);
    expect(parseDecisionPath(path)).toEqual({
      source: "chambre_penale",
      recordKey: key,
    });
  });

  it("accepts hand-typed paths with plain slashes", () => {
    expect(parseDecisionPath("/decision/echr/001-12345/fr/")).toEqual({
      source: "echr",
      recordKey: "001-12345/fr",
    });
    expect(parseDecisionPath("/decision/echr/")).toBeNull();
    expect(parseDecisionPath("/decision/echr/%E0%A4%A/")).toBeNull();
  });

  it("adds the quote to highlight as ?q=", () => {
    expect(decisionPath("bundesgericht", "CH_BGer 6B/1", "un extrait")).toBe(
      "/decision/bundesgericht/CH_BGer%206B%2F1/?q=un%20extrait",
    );
  });
});

describe("research API requests", () => {
  it("creates a research with only the options that restrict it", async () => {
    const fetch = mockFetch(() => ({
      status: 201,
      body: researchFixture({ status: "pending" }),
    }));
    await createResearch(apiUrls(), {
      question: "  Une   question\n posée  ",
      sources: [],
      languages: ["fr"],
      parent: 7,
    });
    expect(fetchCalls(fetch)).toEqual(["POST /api/project/research/"]);
    expect(fetchBody(fetch, 0)).toEqual({
      question: "Une question posée",
      languages: ["fr"],
      parent: 7,
    });
    const headers = fetch.mock.calls[0][1]?.headers as Record<string, string>;
    expect(headers).toHaveProperty("X-CSRFToken");
  });

  it("sends only the key facts the lawyer answered", async () => {
    const fetch = mockFetch(() => ({
      status: 201,
      body: researchFixture({ status: "pending" }),
    }));
    await createResearch(apiUrls(), {
      question: "Indemnité pour détention ?",
      facts: [
        { question: "Classement ?", answer: "  Oui  " },
        { question: "Revenu ?", answer: "   " },
      ],
    });
    expect(fetchBody(fetch, 0)).toEqual({
      question: "Indemnité pour détention ?",
      facts: [{ question: "Classement ?", answer: "Oui" }],
    });

    await createResearch(apiUrls(), {
      question: "Indemnité pour détention ?",
      facts: [{ question: "Revenu ?", answer: "" }],
    });
    expect(fetchBody(fetch, 1)).toEqual({
      question: "Indemnité pour détention ?",
    });
  });

  it("asks the server for the key questions of a question", async () => {
    const fetch = mockFetch(() => ({
      body: {
        questions: [
          { question: "Classement ?", why: "Condition de l’indemnité." },
          { question: "", why: "vide" },
          "pas un objet",
        ],
      },
    }));
    expect(
      await fetchKeyQuestions(apiUrls(), "  Indemnité   pour détention ? "),
    ).toEqual([{ question: "Classement ?", why: "Condition de l’indemnité." }]);
    expect(fetchCalls(fetch)).toEqual(["POST /api/project/research/intake/"]);
    expect(fetchBody(fetch, 0)).toEqual({
      question: "Indemnité pour détention ?",
    });
  });

  it("lists research one server page at a time, filtered on the server", async () => {
    const fetch = mockFetch(() => ({
      body: {
        count: 42,
        next: 11,
        active: 1,
        results: researchSummariesFixture,
      },
    }));
    const page = await fetchResearchList(apiUrls(), {
      before: 13,
      q: "détention",
    });
    expect(fetchCalls(fetch)).toEqual([
      "GET /api/project/research/?page_size=20&before=13&q=d%C3%A9tention",
    ]);
    expect(page).toEqual({
      count: 42,
      next: 11,
      active: 1,
      results: researchSummariesFixture,
    });

    mockFetch(() => ({ body: { results: [], next: "x" } }));
    expect(await fetchResearchList(apiUrls())).toEqual({
      count: 0,
      next: null,
      active: 0,
      results: [],
    });
  });

  it("merges a fresh first page into the loaded history", () => {
    const row = (id: number, status = "completed"): ResearchSummary => ({
      ...researchSummariesFixture[0],
      id,
      status: status as ResearchSummary["status"],
    });
    const page = (ids: number[], next: number | null): ResearchListPage => ({
      count: 9,
      next,
      active: 1,
      results: ids.map((id) => row(id)),
    });
    const data = {
      pages: [page([9, 8, 7], 7), page([6, 5, 4], 4)],
      pageParams: [null, 7],
    };
    const ids = (merged: typeof data) =>
      merged.pages.map((p) => p.results.map((r) => r.id));

    // A new research on top, another finished: older rows stay loaded.
    const created = withFreshHead(data, {
      count: 10,
      next: 8,
      active: 0,
      results: [row(10), row(9, "failed"), row(8)],
    });
    expect(ids(created)).toEqual([
      [10, 9, 8, 7],
      [6, 5, 4],
    ]);
    expect(created.pages[0]).toMatchObject({ count: 10, active: 0, next: 7 });
    expect(created.pages[0].results[1].status).toBe("failed");

    // A research deleted elsewhere disappears, without a duplicate row.
    const deleted = withFreshHead(data, {
      count: 8,
      next: 6,
      active: 1,
      results: [row(9), row(7), row(6)],
    });
    expect(ids(deleted)).toEqual([
      [9, 7, 6],
      [5, 4],
    ]);

    // A first page that is the whole list replaces it.
    expect(
      ids(
        withFreshHead(data, {
          count: 2,
          next: null,
          active: 0,
          results: [row(9), row(8)],
        }),
      ),
    ).toEqual([[9, 8]]);
  });

  it("runs a research again and reads and replaces its feedback", async () => {
    const feedback: ResearchFeedback = {
      rating: 1,
      comment: "Utile",
      not_relevant: ["S2"],
      updated_at: "2026-12-04T10:00:00Z",
    };
    const fetch = mockFetch((url, init) =>
      url.endsWith("/rerun/")
        ? { status: 201, body: researchFixture({ id: 13, status: "pending" }) }
        : { body: init?.method === "PUT" ? feedback : {} },
    );
    expect((await rerunResearch(apiUrls(), 12)).id).toBe(13);
    expect(await fetchFeedback(apiUrls(), 12)).toMatchObject({
      rating: null,
      not_relevant: [],
    });
    expect(
      await saveFeedback(apiUrls(), 12, {
        rating: 1,
        comment: "Utile",
        not_relevant: ["S2"],
      }),
    ).toEqual(feedback);
    expect(fetchCalls(fetch)).toEqual([
      "POST /api/project/research/12/rerun/",
      "GET /api/project/research/12/feedback/",
      "PUT /api/project/research/12/feedback/",
    ]);
    expect(fetchBody(fetch, 2)).toEqual({
      rating: 1,
      comment: "Utile",
      not_relevant: ["S2"],
    });
  });

  it("builds decision, statute and report URLs, one path segment per key", async () => {
    const fetch = mockFetch(() => ({ body: {} }));
    await fetchDecision(apiUrls(), "echr", "001-12345/fr");
    await fetchDecision(apiUrls(), "chambre_penale", "../../research/1/?x=");
    await fetchStatute(apiUrls(), "CPP", "429", "fr");
    expect(fetchCalls(fetch)).toEqual([
      "GET /api/project/decisions/echr/001-12345%2Ffr/",
      "GET /api/project/decisions/chambre_penale/..%2F..%2Fresearch%2F1%2F%3Fx%3D/",
      "GET /api/project/statutes/CPP/429/?lang=fr",
    ]);
    expect(researchReportUrl(apiUrls(), 12, "docx", "note")).toBe(
      "/api/project/research/12/report.docx/?mode=note",
    );
    expect(researchReportUrl(apiUrls(), 12, "pdf", "full")).toBe(
      "/api/project/research/12/report.pdf/?mode=full",
    );
  });

  it.each([401, 403])(
    "sends the user to log in again on %i",
    async (status) => {
      mockFetch(() => ({
        status,
        body: { detail: "Authentication credentials were not provided." },
      }));
      await expect(fetchResearch(apiUrls(), 12)).rejects.toThrow();
      expect(assignLocation).toHaveBeenCalledWith(
        "/accounts/login/?next=%2Fresearch%2F12%2F",
      );

      vi.mocked(assignLocation).mockClear();
      await expect(deleteResearch(apiUrls(), 12)).rejects.toThrow();
      expect(assignLocation).toHaveBeenCalledTimes(1);

      // After logging in, the composer comes back with the question.
      vi.mocked(assignLocation).mockClear();
      await expect(
        createResearch(apiUrls(), { question: "Délai de recours ?" }),
      ).rejects.toThrow();
      expect(assignLocation).toHaveBeenCalledWith(
        `/accounts/login/?next=${encodeURIComponent(
          "/dossiers/new/?q=D%C3%A9lai+de+recours+%3F",
        )}`,
      );
    },
  );

  it("does not log the user out on other errors", async () => {
    mockFetch(() => ({ status: 404, body: { detail: "Not found." } }));
    await expect(fetchResearch(apiUrls(), 12)).rejects.toThrow();
    expect(assignLocation).not.toHaveBeenCalled();
  });
});

describe("research hooks", () => {
  let client: QueryClient;
  beforeEach(() => {
    client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  });
  afterEach(() => client.clear());

  function wrapper({ children }: { children: ReactNode }) {
    return (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    );
  }

  it("polls every ~2 s while running and stops once completed", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const replies = [
      researchFixture({
        status: "pending",
        stage: "planning",
        progress: 0,
        result: null,
      }),
      researchFixture({
        status: "running",
        stage: "reading",
        progress: 60,
        result: null,
      }),
      researchFixture(),
    ];
    let call = 0;
    const fetch = mockFetch(() => ({
      body: replies[Math.min(call++, replies.length - 1)],
    }));

    const { result } = renderHook(() => useResearch(12), { wrapper });
    await waitFor(() => expect(result.current.data?.status).toBe("pending"));

    await act(() => vi.advanceTimersByTimeAsync(RESEARCH_POLL_INTERVAL_MS));
    await waitFor(() => expect(result.current.data?.status).toBe("running"));

    await act(() => vi.advanceTimersByTimeAsync(RESEARCH_POLL_INTERVAL_MS));
    await waitFor(() => expect(result.current.data?.status).toBe("completed"));
    expect(fetch).toHaveBeenCalledTimes(3);

    await act(() => vi.advanceTimersByTimeAsync(RESEARCH_POLL_INTERVAL_MS * 5));
    expect(fetch).toHaveBeenCalledTimes(3);
    expect(result.current.data?.result?.title).toBe(researchMemoFixture.title);
  });

  it("goes on polling in a hidden tab, for the notification at the end", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const visibility = vi
      .spyOn(document, "visibilityState", "get")
      .mockReturnValue("hidden");
    let calls = 0;
    mockFetch(() => {
      calls += 1;
      return {
        body:
          calls > 1
            ? researchFixture()
            : researchFixture({ status: "running", result: null }),
      };
    });
    const { result } = renderHook(() => useResearch(12), { wrapper });
    await waitFor(() => expect(result.current.data?.status).toBe("running"));
    await act(() => vi.advanceTimersByTimeAsync(RESEARCH_POLL_INTERVAL_MS + 10));
    await waitFor(() => expect(result.current.data?.status).toBe("completed"));
    visibility.mockRestore();
  });

  it("stops polling when the research no longer exists", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetch = mockFetch(() => ({
      status: 404,
      body: { detail: "Not found." },
    }));
    const { result } = renderHook(() => useResearch(99), { wrapper });
    await waitFor(() => expect(result.current.isError).toBe(true));
    await act(() => vi.advanceTimersByTimeAsync(RESEARCH_POLL_INTERVAL_MS * 3));
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("backs off on server errors and then stops", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const fetch = mockFetch(() => ({
      status: 502,
      body: "<html><body><h1>502 Bad Gateway</h1></body></html>",
    }));
    const { result } = renderHook(() => useResearch(12), { wrapper });
    // 1 attempt + TRANSIENT_RETRIES retries, spaced 2, 4, 8, 16, 30 s.
    for (let attempt = 0; attempt < TRANSIENT_RETRIES; attempt += 1) {
      await act(() => vi.advanceTimersByTimeAsync(retryDelay(attempt) + 10));
    }
    await waitFor(() => expect(result.current.isError).toBe(true));
    expect(fetch).toHaveBeenCalledTimes(TRANSIENT_RETRIES + 1);
    await act(() => vi.advanceTimersByTimeAsync(120_000));
    expect(fetch).toHaveBeenCalledTimes(TRANSIENT_RETRIES + 1);
  });

  it("starts at most one research per click burst", async () => {
    const fetch = mockFetch(async () => {
      await new Promise((resolve) => setTimeout(resolve, 20));
      return { status: 201, body: researchFixture({ status: "pending" }) };
    });
    const onSuccess = vi.fn();
    const { result } = renderHook(() => useCreateResearch(), { wrapper });
    act(() => {
      result.current.start({ question: "Question assez longue" }, onSuccess);
      result.current.start({ question: "Question assez longue" }, onSuccess);
      result.current.start({ question: "Une autre question" }, onSuccess);
    });
    await waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(1));
    expect(fetch).toHaveBeenCalledTimes(1);

    // Once settled, the next start goes through.
    act(() => {
      result.current.start({ question: "Une troisième question" }, onSuccess);
    });
    await waitFor(() => expect(onSuccess).toHaveBeenCalledTimes(2));
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("polls the history only while the server reports an active research", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let active = 1;
    const fetch = mockFetch(() => ({
      body: { count: 2, next: null, active, results: researchSummariesFixture },
    }));
    const { result } = renderHook(() => useResearchList(" bail "), {
      wrapper,
    });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    expect(fetchCalls(fetch)[0]).toBe(
      "GET /api/project/research/?page_size=20&q=bail",
    );
    expect(result.current.hasNextPage).toBe(false);

    active = 0;
    await act(() =>
      vi.advanceTimersByTimeAsync(RESEARCH_LIST_POLL_INTERVAL_MS + 10),
    );
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(2));
    await act(() =>
      vi.advanceTimersByTimeAsync(RESEARCH_LIST_POLL_INTERVAL_MS * 3),
    );
    expect(fetch).toHaveBeenCalledTimes(2);
  });

  it("polls only the first page of a longer history", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const row = (id: number): ResearchSummary => ({
      ...researchSummariesFixture[1],
      id,
    });
    const fetch = mockFetch((url) => ({
      body: url.includes("before=")
        ? { count: 4, next: null, active: 1, results: [row(2), row(1)] }
        : { count: 4, next: 3, active: 1, results: [row(4), row(3)] },
    }));
    const { result } = renderHook(() => useResearchList(), { wrapper });
    await waitFor(() => expect(result.current.isSuccess).toBe(true));
    await act(() => result.current.fetchNextPage());
    expect(fetchCalls(fetch)).toEqual([
      "GET /api/project/research/?page_size=20",
      "GET /api/project/research/?page_size=20&before=3",
    ]);

    await act(() =>
      vi.advanceTimersByTimeAsync(RESEARCH_LIST_POLL_INTERVAL_MS + 10),
    );
    await waitFor(() => expect(fetch).toHaveBeenCalledTimes(3));
    expect(fetchCalls(fetch)[2]).toBe(
      "GET /api/project/research/?page_size=20",
    );
    // Both pages are still shown, each row once.
    expect(
      result.current.data?.pages.flatMap((p) => p.results.map((r) => r.id)),
    ).toEqual([4, 3, 2, 1]);
  });

  it("shows a feedback change at once and keeps the server's answer", async () => {
    let resolveSave: (() => void) | undefined;
    mockFetch(async (_url, init) => {
      const body = JSON.parse(String(init?.body));
      await new Promise<void>((resolve) => {
        resolveSave = resolve;
      });
      return { body: { ...body, updated_at: "2026-12-04T10:00:00Z" } };
    });
    client.setQueryData(researchKeys.feedback(12), {
      rating: null,
      comment: "",
      not_relevant: [],
      updated_at: null,
    });
    const { result } = renderHook(() => useSaveFeedback(12), { wrapper });
    act(() => {
      result.current.mutate({ rating: -1, comment: "", not_relevant: ["S2"] });
    });
    await waitFor(() =>
      expect(client.getQueryData(researchKeys.feedback(12))).toMatchObject({
        rating: -1,
        not_relevant: ["S2"],
        updated_at: null,
      }),
    );
    await waitFor(() => expect(resolveSave).toBeDefined());
    act(() => resolveSave?.());
    await waitFor(() =>
      expect(client.getQueryData(researchKeys.feedback(12))).toMatchObject({
        rating: -1,
        updated_at: "2026-12-04T10:00:00Z",
      }),
    );
  });

  it("does not fetch without a valid id", () => {
    const fetch = mockFetch(() => ({ body: {} }));
    renderHook(() => useResearch(null), { wrapper });
    expect(fetch).not.toHaveBeenCalled();
  });
});
