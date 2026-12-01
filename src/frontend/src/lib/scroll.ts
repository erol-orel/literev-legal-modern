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
