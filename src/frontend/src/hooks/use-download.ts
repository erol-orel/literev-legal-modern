import { useMutation } from "@tanstack/react-query";

import { useToast } from "@/hooks/use-toast";
import { useT } from "@/i18n/use-t";
import { api, ApiError, type DownloadResult } from "@/lib/api-client";
import { errorMessage } from "@/lib/errors";

/** How often a busy export is asked for again before saying so. */
const BUSY_RETRIES = 2;
/** The longest `Retry-After` waited for. */
const MAX_RETRY_AFTER_S = 30;

/** Fetch a file; a busy server (503) is asked again after its `Retry-After`. */
async function fetchFile(url: string): Promise<DownloadResult> {
  for (let attempt = 0; ; attempt += 1) {
    try {
      return await api.file(url);
    } catch (error) {
      const wait =
        error instanceof ApiError && error.status === 503
          ? error.retryAfter
          : null;
      if (wait === null || wait > MAX_RETRY_AFTER_S || attempt >= BUSY_RETRIES)
        throw error;
      await new Promise((resolve) => window.setTimeout(resolve, wait * 1000));
    }
  }
}

/** The filename of a `Content-Disposition` header, or `fallback`. */
export function filenameFrom(
  disposition: string | null,
  fallback: string,
): string {
  const encoded = /filename\*=(?:UTF-8|utf-8)''([^;]+)/.exec(disposition ?? "");
  if (encoded) {
    try {
      return decodeURIComponent(encoded[1].trim());
    } catch {
      // Badly encoded: the plain name below.
    }
  }
  const plain = /filename=([^;]+)/i.exec(disposition ?? "");
  return plain?.[1].replaceAll('"', "").trim() || fallback;
}

/** Hand a fetched file to the browser's downloads. */
export function saveFile({ blob, filename }: DownloadResult, fallback: string) {
  const objectUrl = window.URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = objectUrl;
  link.download = filenameFrom(filename, fallback);
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.URL.revokeObjectURL(objectUrl);
}

/**
 * Download a file of the API: a failure is said in a toast (a plain link
 * would save the error as a file, or fail without a word), an ended session
 * leads to the sign-in page like any other request.
 */
export function useDownload() {
  const t = useT();
  const { toast } = useToast();
  return useMutation({
    mutationFn: ({ url }: { url: string; fallback: string }) => fetchFile(url),
    onSuccess: (file, { fallback }) => saveFile(file, fallback),
    onError: (error) =>
      toast({
        variant: "destructive",
        title: t("downloadFailed"),
        description: errorMessage(error),
      }),
  });
}
