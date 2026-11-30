import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import {
  createResearch,
  decisionPath,
  fetchDecision,
  fetchResearchList,
  fetchStatute,
  normalizeMemo,
  normalizeResearch,
  RESEARCH_POLL_INTERVAL_MS,
  researchReportUrl,
  stageStates,
  useResearch,
} from "@/api/research";
import { __setAppContextForTests, getAppContext } from "@/lib/context";
import { fetchBody, fetchCalls, mockFetch } from "@/test/mock-fetch";
import {
  researchFixture,
  researchMemoFixture,
  researchSummariesFixture,
} from "@/test/fixtures/research-memo";

const apiUrls = () => getAppContext().api;

beforeEach(() => {
  __setAppContextForTests(null);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("research API types", () => {
  it("keeps a complete memo unchanged", () => {
    expect(normalizeMemo(researchMemoFixture)).toEqual(researchMemoFixture);
  });

  it("fills every missing memo field with a safe default", () => {
    const memo = normalizeMemo({
      title: "Partiel",
      issues: [{ id: "I1", question: "Q", confidence: "certain" }],
      case_law: [{ id: "S1", level: "supreme", quote_verified: "yes" }],
      verification: { citations_total: "3" },
    });
    expect(memo.language).toBe("fr");
    expect(memo.facts).toEqual({
      summary: "",
      assumptions: [],
      missing_facts: [],
    });
    expect(memo.issues[0].confidence).toBe("medium");
    expect(memo.issues[0].citations).toEqual([]);
    expect(memo.case_law[0].level).toBe("cantonal");
    expect(memo.case_law[0].quote_verified).toBe(false);
    expect(memo.case_law[0].decision_date).toBeNull();
    expect(memo.verification.citations_total).toBe(3);
    expect(memo.arguments).toEqual({ for: [], against: [] });
    expect(memo.court_preparation.checklist).toEqual([]);
    expect(memo.search_trace.queries).toEqual([]);
  });

  it("normalizes a research object and its memo", () => {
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
      result: null,
    });
  });

  it("derives the state of each stage", () => {
    expect(stageStates("pending", "planning")).toEqual(
      Array(6).fill("upcoming"),
    );
    expect(stageStates("running", "case_law")).toEqual([
      "done",
      "done",
      "current",
      "upcoming",
      "upcoming",
      "upcoming",
    ]);
    expect(stageStates("completed", "done")).toEqual(Array(6).fill("done"));
  });
});

describe("research API requests", () => {
  it("creates a research with only the options that restrict it", async () => {
    const fetch = mockFetch(() => ({
      status: 201,
      body: researchFixture({ status: "pending" }),
    }));
    await createResearch(apiUrls(), {
      question: "  Une question  ",
      sources: [],
      languages: ["fr"],
      parent: 7,
    });
    expect(fetchCalls(fetch)).toEqual(["POST /api/project/research/"]);
    expect(fetchBody(fetch, 0)).toEqual({
      question: "Une question",
      languages: ["fr"],
      parent: 7,
    });
    const headers = fetch.mock.calls[0][1]?.headers as Record<string, string>;
    expect(headers).toHaveProperty("X-CSRFToken");
  });

  it("lists research from a bare list or a paginated envelope", async () => {
    mockFetch(() => ({ body: researchSummariesFixture }));
    expect(await fetchResearchList(apiUrls())).toHaveLength(2);
    mockFetch(() => ({
      body: { count: 2, results: researchSummariesFixture },
    }));
    expect(await fetchResearchList(apiUrls())).toHaveLength(2);
  });

  it("builds decision, statute and report URLs", async () => {
    const fetch = mockFetch(() => ({ body: {} }));
    await fetchDecision(apiUrls(), "echr", "001-12345/fr");
    await fetchStatute(apiUrls(), "CPP", "429", "fr");
    expect(fetchCalls(fetch)).toEqual([
      "GET /api/project/decisions/echr/001-12345/fr/",
      "GET /api/project/statutes/CPP/429/?lang=fr",
    ]);
    expect(researchReportUrl(apiUrls(), 12)).toBe(
      "/api/project/research/12/report.docx/",
    );
    expect(decisionPath("bundesgericht", "CH_BGer 6B/1", "un extrait")).toBe(
      "/decision/bundesgericht/CH_BGer%206B/1/?q=un%20extrait",
    );
  });
});

describe("useResearch polling", () => {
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

  it("does not fetch without a valid id", () => {
    const fetch = mockFetch(() => ({ body: {} }));
    renderHook(() => useResearch(null), { wrapper });
    expect(fetch).not.toHaveBeenCalled();
  });
});
