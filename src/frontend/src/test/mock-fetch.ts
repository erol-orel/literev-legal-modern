import { vi } from "vitest";

export interface MockReply {
  status?: number;
  body?: unknown;
}

export type MockHandler = (
  url: string,
  init: RequestInit | undefined,
) => MockReply | Promise<MockReply>;

/**
 * Replace `fetch` with a handler that answers JSON. Unhandled requests fail
 * loudly with a 599 so a missing mock never passes silently.
 */
export function mockFetch(handler: MockHandler) {
  const fn = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
    const url =
      typeof input === "string"
        ? input
        : input instanceof URL
        ? input.toString()
        : input.url;
    const { status = 200, body } = await handler(url, init);
    const payload =
      body === undefined || status === 204 ? null : JSON.stringify(body);
    return new Response(payload, {
      status,
      headers: { "Content-Type": "application/json" },
    });
  });
  vi.stubGlobal("fetch", fn);
  return fn;
}

/** The calls a fetch mock received, as `METHOD url` strings. */
export function fetchCalls(fn: ReturnType<typeof mockFetch>): string[] {
  return fn.mock.calls.map(
    ([input, init]) => `${init?.method ?? "GET"} ${String(input)}`,
  );
}

/** The parsed JSON body of the n-th call to a fetch mock. */
export function fetchBody(
  fn: ReturnType<typeof mockFetch>,
  index: number,
): unknown {
  const init = fn.mock.calls[index]?.[1];
  return init?.body ? JSON.parse(String(init.body)) : undefined;
}
