/**
 * The browser's notifications, for a research that ends while the lawyer
 * is elsewhere: asked for once on the progress screen (« Me prévenir à la
 * fin »), shown only while the page is in the background (the toast says
 * it otherwise). Nothing is sent outside the browser.
 */
export type NotifyPermission = "granted" | "denied" | "default" | "unsupported";

export function notifyPermission(): NotifyPermission {
  return typeof window !== "undefined" && "Notification" in window
    ? window.Notification.permission
    : "unsupported";
}

export async function askNotify(): Promise<NotifyPermission> {
  if (notifyPermission() === "unsupported") return "unsupported";
  try {
    return await window.Notification.requestPermission();
  } catch {
    return notifyPermission();
  }
}

/** Shows `title` when allowed and the page is not in view. */
export function notifyInBackground(title: string, body: string): void {
  if (notifyPermission() !== "granted" || document.visibilityState === "visible")
    return;
  try {
    const notice = new window.Notification(title, { body, lang: document.documentElement.lang });
    notice.onclick = () => {
      window.focus();
      notice.close();
    };
  } catch {
    // Some browsers (Android Chrome) only notify from a service worker.
  }
}
