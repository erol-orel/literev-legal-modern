import { Link } from "react-router";

import { useResearchList } from "@/api/research";
import { serverMessages } from "@/i18n/messages/server";
import { useT } from "@/i18n/use-t";
import { ApiError } from "@/lib/api-client";
import { errorMessage } from "@/lib/errors";
import { routes } from "@/lib/routes";
import { serverMessageKey } from "@/lib/server-messages";

/** A link to the user's own research that is pending or running. */
function RunningLink() {
  const t = useT(serverMessages);
  const list = useResearchList();
  const running = list.data?.pages
    .flatMap((page) => page.results)
    .find(
      (entry) =>
        !entry.shared_by &&
        (entry.status === "pending" || entry.status === "running"),
    );
  if (!running) return null;
  return (
    <>
      {" "}
      <Link
        to={routes.dossier(running.id)}
        className="font-medium text-primary-text underline underline-offset-2"
      >
        {t("openRunning")}
      </Link>
    </>
  );
}

/** A link to the offers, for a user with nothing left (HTTP 402). */
export function BuyLink() {
  const t = useT(serverMessages);
  return (
    <>
      {" "}
      <Link
        to={routes.billing}
        className="font-medium text-primary-text underline underline-offset-2"
      >
        {t("buyResearch")}
      </Link>
    </>
  );
}

/**
 * Why a research was not started, in plain words; when the user's own
 * running research is the cause, with a link to it.
 */
export function StartError({
  error,
  fallback,
}: {
  error: unknown;
  fallback?: string;
}) {
  const ownLimit =
    error instanceof ApiError &&
    error.messages.some((text) => serverMessageKey(text) === "ownLimit");
  return (
    <>
      {errorMessage(error, fallback)}
      {ownLimit && <RunningLink />}
      {error instanceof ApiError && error.status === 402 && <BuyLink />}
    </>
  );
}
