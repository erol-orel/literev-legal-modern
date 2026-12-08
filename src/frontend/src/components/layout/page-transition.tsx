import { ViewTransition, type ReactNode } from "react";

/**
 * Wrap a page so that arriving on it, or leaving it, animates: the content
 * cross-fades and rises slightly (`route-enter` / `route-exit` in
 * index.css; nothing when the user prefers reduced motion).
 *
 * React runs a View Transition for updates made in a transition, and the
 * router's `BrowserRouter` applies every navigation in one. React Router's
 * own `viewTransition` link option needs a data router, which this app does
 * not use. Updates inside the page (a polled status, a `?q=` change) do not
 * animate.
 */
export function PageTransition({ children }: { children: ReactNode }) {
  return (
    <ViewTransition default="none" enter="route-enter" exit="route-exit">
      <div>{children}</div>
    </ViewTransition>
  );
}
