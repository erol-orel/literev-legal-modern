/*
 * Session expiry, for every page. DRF answers 403 both to a signed-out
 * browser (session authentication) and to a signed-in user an action is
 * refused to, so a 401/403 alone does not say the session ended: allauth's
 * session endpoint is asked, and only a signed-out answer leaves for the
 * sign-in page.
 */

import { getAppContext } from "@/lib/context";
import { isSessionError } from "@/lib/errors";
import { assignLocation, currentPath } from "@/lib/navigation";
import { routes } from "@/lib/routes";

let leaving = false;
let checking: Promise<void> | null = null;

/** Send the user to the login page, coming back to `next` afterwards. */
export function redirectToLogin(next: string = currentPath()): void {
  leaving = true;
  assignLocation(routes.login(next));
}

/** Whether allauth says nobody is signed in (401); false when unsure. */
async function signedOut(): Promise<boolean> {
  try {
    const response = await fetch(
      `${getAppContext().api.authBase}auth/session`,
      {
        credentials: "same-origin",
        headers: { Accept: "application/json" },
      },
    );
    return response.status === 401;
  } catch {
    return false;
  }
}

/**
 * After a failed request: when it was refused for lack of a session (401 or
 * 403) and the session has indeed ended, send the user to log in again and
 * back to this page afterwards. One check at a time, none once leaving.
 */
export function redirectIfSignedOut(error: unknown): Promise<void> {
  if (leaving || !isSessionError(error)) return Promise.resolve();
  checking ??= signedOut()
    .then((out) => {
      if (out && !leaving) redirectToLogin();
    })
    .finally(() => {
      checking = null;
    });
  return checking;
}
