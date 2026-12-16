import { ArrowLeft } from "lucide-react";
import { Link, useLocation, useNavigate } from "react-router";

import { openedFromApp } from "@/api/research";
import { Button } from "@/components/ui/button";
import { decisionMessages } from "@/i18n/messages/decision";
import { useT } from "@/i18n/use-t";
import { routes } from "@/lib/routes";

/**
 * Back from a page opened by a link (a decision, a statute article). Opened
 * from a link in the app: go back to where the lawyer was (the memo,
 * scrolled where they left it). The flag travels in the router state, which
 * survives the query-string updates of the page. Opened directly (a
 * bookmark, a new tab): go to the dossier list instead of leaving the app.
 */
export function BackButton() {
  const t = useT(decisionMessages);
  const location = useLocation();
  const navigate = useNavigate();
  if (openedFromApp(location.state)) {
    return (
      <Button
        variant="ghost"
        size="sm"
        className="-ml-2.5 h-7 text-muted-foreground hover:text-foreground print:hidden"
        onClick={() => navigate(-1)}
      >
        <ArrowLeft className="size-4" aria-hidden /> {t("back")}
      </Button>
    );
  }
  return (
    <Button
      asChild
      variant="ghost"
      size="sm"
      className="-ml-2.5 h-7 text-muted-foreground hover:text-foreground print:hidden"
    >
      <Link to={routes.dossiers}>
        <ArrowLeft className="size-4" aria-hidden /> {t("backToDossiers")}
      </Link>
    </Button>
  );
}
