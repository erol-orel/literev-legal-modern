/*
 * Full-page navigation, kept in one module so tests can replace it (jsdom
 * cannot navigate).
 */

/** Leave the single-page app for a server-rendered URL (e.g. the login page). */
export function assignLocation(url: string): void {
  window.location.assign(url);
}

/** The current path and query string, for `?next=` after logging in. */
export function currentPath(): string {
  return `${window.location.pathname}${window.location.search}`;
}
