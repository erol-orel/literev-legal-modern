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

/**
 * Scroll to the element with this id (a memo section) and move the keyboard
 * focus along with the scroll position.
 */
export function focusSection(id: string): void {
  const element = document.getElementById(id);
  scrollToElement(element);
  element?.focus({ preventScroll: true });
}
