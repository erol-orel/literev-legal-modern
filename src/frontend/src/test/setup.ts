import "@testing-library/jest-dom/vitest";

import { afterEach, beforeEach, vi } from "vitest";
import { cleanup, configure } from "@testing-library/react";

import { setLocale } from "@/i18n/locale";

// The first test of a file that opens a page waits for its lazy chunk to be
// compiled, more than the default second on a busy machine.
configure({ asyncUtilTimeout: 5000 });

// Every test starts in French, the default language, whatever jsdom's
// navigator says (`en-US`) and whatever an earlier test switched to.
beforeEach(() => {
  setLocale("fr");
});

afterEach(() => {
  cleanup();
});

// jsdom does not implement matchMedia (used by the theme provider).
Object.defineProperty(window, "matchMedia", {
  writable: true,
  value: (query: string) => ({
    matches: false,
    media: query,
    onchange: null,
    addEventListener: vi.fn(),
    removeEventListener: vi.fn(),
    addListener: vi.fn(),
    removeListener: vi.fn(),
    dispatchEvent: vi.fn(),
  }),
});

// Radix primitives rely on these APIs that jsdom lacks.
class ResizeObserverStub {
  observe() {}
  unobserve() {}
  disconnect() {}
}
window.ResizeObserver = ResizeObserverStub as unknown as typeof ResizeObserver;

if (!Element.prototype.scrollIntoView) {
  Element.prototype.scrollIntoView = vi.fn();
}
window.HTMLElement.prototype.hasPointerCapture = vi.fn();
window.HTMLElement.prototype.releasePointerCapture = vi.fn();

// jsdom logs "not implemented" for window.scrollTo (used on page changes).
window.scrollTo = vi.fn() as unknown as typeof window.scrollTo;
