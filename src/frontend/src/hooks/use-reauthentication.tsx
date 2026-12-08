import { useCallback, useRef, useState, type ReactNode } from "react";

import { AuthError, ReauthenticationCancelled } from "@/api/auth";
import { ReauthenticationDialog } from "@/components/account/reauthentication-dialog";

interface Waiting {
  resolve: () => void;
  reject: (error: unknown) => void;
}

/**
 * Sensitive changes (two-factor authentication, recovery codes) need the
 * password typed again within the last few minutes; allauth answers 401
 * otherwise. `guard(action)` runs the action and, on that answer, asks for
 * the password, then runs it once more. Closing the prompt rejects with
 * `ReauthenticationCancelled`. Render `dialog` once in the page.
 */
export function useReauthentication(): {
  guard: <T>(action: () => Promise<T>) => Promise<T>;
  dialog: ReactNode;
} {
  const [open, setOpen] = useState(false);
  const waiting = useRef<Waiting | null>(null);

  const guard = useCallback(async <T,>(action: () => Promise<T>): Promise<T> => {
    try {
      return await action();
    } catch (error) {
      if (!(error instanceof AuthError) || !error.needsReauthentication) {
        throw error;
      }
    }
    await new Promise<void>((resolve, reject) => {
      waiting.current = { resolve, reject };
      setOpen(true);
    });
    return action();
  }, []);

  const finish = (confirmed: boolean) => {
    const pending = waiting.current;
    waiting.current = null;
    setOpen(false);
    if (confirmed) pending?.resolve();
    else pending?.reject(new ReauthenticationCancelled());
  };

  return {
    guard,
    dialog: (
      <ReauthenticationDialog
        open={open}
        onConfirmed={() => finish(true)}
        onCancel={() => finish(false)}
      />
    ),
  };
}
