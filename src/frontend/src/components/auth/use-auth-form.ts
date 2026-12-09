import { useCallback, useState } from "react";

import { AuthError, ReauthenticationCancelled } from "@/api/auth";
import { authMessages } from "@/i18n/messages/auth";
import { translator } from "@/i18n/use-t";
import { assignLocation } from "@/lib/navigation";

const t = translator(authMessages);

/**
 * Submission state of an account form: whether a request is under way, and
 * the error of the last one, split into field and form messages.
 */
export function useAuthForm<Field extends string>(fields: readonly Field[]) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<unknown>(null);

  /**
   * Run the form's request. When it resolves to a path, that page opens (a
   * full page load, so the app starts again with the new session) and the
   * form stays busy until it does.
   */
  const run = useCallback(
    async (action: () => Promise<string | void>): Promise<boolean> => {
      setPending(true);
      setError(null);
      let then: string | void;
      try {
        then = await action();
      } catch (caught) {
        // Closing the password prompt is not an error.
        if (!(caught instanceof ReauthenticationCancelled)) setError(caught);
        setPending(false);
        return false;
      }
      if (then) {
        assignLocation(then);
      } else {
        setPending(false);
      }
      return true;
    },
    [],
  );

  /** Forget the last error (the user changed the form). */
  const reset = useCallback(() => setError(null), []);

  const fieldErrors = (field: Field): string[] =>
    error instanceof AuthError ? error.messagesFor(field) : [];

  const formErrors: string[] =
    error === null
      ? []
      : error instanceof AuthError
        ? error.otherMessages(fields)
        : [t("errorNetwork")];

  return { pending, error, reset, run, fieldErrors, formErrors };
}
