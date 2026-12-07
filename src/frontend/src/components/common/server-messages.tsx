import { useEffect } from "react";

import { toast, type ToastVariant } from "@/hooks/use-toast";
import { useAppContext } from "@/hooks/use-app-context";
import type { ServerMessage } from "@/lib/context";

const VARIANTS: Record<string, ToastVariant> = {
  error: "destructive",
  success: "success",
};

// The bootstrap context is read once per page load; remember which message
// lists were already shown so a remount (Strict Mode, navigation) does not
// show them again.
const shown = new WeakSet<ServerMessage[]>();

/**
 * Show the messages Django queued for this page load (signed in, signed
 * out, …) as toasts, once.
 */
export function ServerMessages() {
  const { messages } = useAppContext();

  useEffect(() => {
    if (shown.has(messages)) return;
    shown.add(messages);
    // After this commit, once the toaster (mounted after the app) listens.
    setTimeout(() => {
      for (const message of messages) {
        toast({
          description: message.text,
          variant: VARIANTS[message.level] ?? "default",
        });
      }
    }, 0);
  }, [messages]);

  return null;
}
