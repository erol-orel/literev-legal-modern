import { AuthError } from "@/api/auth";
import { assignLocation, currentPath } from "@/lib/navigation";
import { routes } from "@/lib/routes";

/**
 * Await an account request; when the session has ended, send the user to
 * the sign-in page, which brings them back here.
 */
export async function whileSignedIn<T>(request: Promise<T>): Promise<T> {
  try {
    return await request;
  } catch (error) {
    if (error instanceof AuthError && error.signedOut) {
      assignLocation(routes.login(currentPath()));
    }
    throw error;
  }
}
