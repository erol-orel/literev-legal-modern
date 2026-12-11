function prefersReducedMotion(): boolean {
  return (
    typeof window.matchMedia === "function" &&
    window.matchMedia("(prefers-reduced-motion: reduce)").matches
  );
}

/** Scroll an element into view, smoothly unless the user prefers reduced motion. */
export function scrollToElement(
  element: Element | null,
  block: ScrollLogicalPosition = "start",
): void {
  element?.scrollIntoView({
    behavior: prefersReducedMotion() ? "auto" : "smooth",
    block,
  });
}

/** The event that opens a collapsed `Disclosure` (memo-section.tsx). */
export const OPEN_DISCLOSURE_EVENT = "memo-disclosure-open";

/**
 * Open every collapsed disclosure holding `element` (the appendix, then a
 * card's own disclosure), outermost first, so it can be scrolled to: a
 * citation in the body opens the appendix holding its source.
 */
export function revealElement(element: Element): void {
  const closed: Element[] = [];
  let region = element.closest("[data-disclosure]");
  while (region) {
    if (region.getAttribute("data-state") === "closed") closed.push(region);
    region = region.parentElement?.closest("[data-disclosure]") ?? null;
  }
  for (const node of closed.reverse()) {
    node.dispatchEvent(new Event(OPEN_DISCLOSURE_EVENT));
  }
}

/** Open the collapsed body of an appendix section, if it has one. */
export function revealSection(section: Element | null): void {
  const body = section?.querySelector("[data-annex-body]");
  if (body?.getAttribute("data-state") === "closed") {
    body.dispatchEvent(new Event(OPEN_DISCLOSURE_EVENT));
  }
}

/**
 * Scroll to the element with this id (a memo section, an appendix opened)
 * and move the keyboard focus along with the scroll position.
 */
export function focusSection(id: string): void {
  const element = document.getElementById(id);
  revealSection(element);
  scrollToElement(element);
  element?.focus({ preventScroll: true });
}
