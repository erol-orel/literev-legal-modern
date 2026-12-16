import { Plus } from "lucide-react";
import { Link } from "react-router";

import { DossierList } from "@/components/dossier/dossier-list";
import { PageTransition } from "@/components/layout/page-transition";
import { Button } from "@/components/ui/button";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { rich } from "@/i18n/catalog";
import { dossierMessages } from "@/i18n/messages/dossier";
import { useT } from "@/i18n/use-t";
import { routes } from "@/lib/routes";

/**
 * `/dossiers/` — the signed-in lawyer's landing page: every dossier, research
 * and corpus analysis together, newest first, with the progress of those
 * still running. The expert keyword search stays one link away.
 */
export function DossiersPage() {
  const t = useT(dossierMessages);
  useDocumentTitle(t("navDossiers"));

  return (
    <PageTransition>
      <div className="mx-auto max-w-4xl space-y-8 pb-8">
        <header className="flex flex-col gap-4 pt-2 sm:flex-row sm:items-end sm:justify-between sm:pt-4">
          <div className="space-y-2">
            <h1 className="text-3xl font-semibold tracking-tight text-foreground sm:text-[2.1rem]">
              {t("navDossiers")}
            </h1>
            <p className="max-w-2xl text-pretty text-muted-foreground">
              {t("listLead")}
            </p>
          </div>
          <Button asChild className="shrink-0 self-start sm:self-auto">
            <Link to={routes.newDossier()}>
              <Plus aria-hidden /> {t("navNewDossier")}
            </Link>
          </Button>
        </header>
        <DossierList />
        <footer className="border-t pt-4 text-xs text-muted-foreground">
          {rich(t("keywordSearchFooter"), {
            link: (
              <Link
                to={routes.newProject}
                className="font-medium text-primary-text hover:underline"
              >
                {t("keywordSearch")}
              </Link>
            ),
          })}
        </footer>
      </div>
    </PageTransition>
  );
}
