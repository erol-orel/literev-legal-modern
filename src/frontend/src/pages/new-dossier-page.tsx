import { Link, useNavigate, useSearchParams } from "react-router";

import { useCreateResearch } from "@/api/research";
import { PageTransition } from "@/components/layout/page-transition";
import { QuestionComposer } from "@/components/research/question-composer";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { rich } from "@/i18n/catalog";
import { dossierMessages } from "@/i18n/messages/dossier";
import { useT } from "@/i18n/use-t";
import { routes } from "@/lib/routes";

/**
 * `/dossiers/new/` — open a dossier: a question in plain language, the key
 * facts to make precise, the sources and languages. The dossier opens on its
 * answer while the research runs. `?q=` pre-fills the question (« Edit the
 * question » on a failed run, the command palette, a decision's « Ask about
 * this decision »); a new `?q=` starts a fresh composer.
 */
export function NewDossierPage() {
  const t = useT(dossierMessages);
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const create = useCreateResearch();
  const initialQuestion = searchParams.get("q") ?? "";
  useDocumentTitle(t("navNewDossier"));

  const footerLink = "font-medium text-primary-text hover:underline";
  return (
    <PageTransition>
      <div className="mx-auto max-w-3xl space-y-10 pb-8">
        <header className="space-y-2.5 pt-2 sm:pt-4">
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-primary-text">
            {t("eyebrow")}
          </p>
          <h1 className="text-3xl font-semibold tracking-tight text-foreground sm:text-[2.1rem]">
            {t("navNewDossier")}
          </h1>
          <p className="max-w-2xl text-pretty text-muted-foreground">
            {t("pageLead")}
          </p>
        </header>
        <QuestionComposer
          key={initialQuestion}
          initialQuestion={initialQuestion}
          submitting={create.isPending}
          error={create.error}
          onEdit={create.reset}
          onSubmit={(submission) =>
            create.start(submission, (research) =>
              navigate(routes.dossier(research.id)),
            )
          }
        />
        <footer className="space-y-1.5 border-t pt-4 text-xs text-muted-foreground">
          <p>
            {rich(t("coverageFooter"), {
              link: (
                <Link to={routes.coverage} className={footerLink}>
                  {t("coverageLink")}
                </Link>
              ),
            })}
          </p>
          <p>
            {rich(t("keywordSearchFooter"), {
              link: (
                <Link to={routes.newProject} className={footerLink}>
                  {t("keywordSearch")}
                </Link>
              ),
            })}
          </p>
        </footer>
      </div>
    </PageTransition>
  );
}
