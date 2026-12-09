import { Link, useNavigate, useSearchParams } from "react-router";

import { useCreateResearch } from "@/api/research";
import { PageTransition } from "@/components/layout/page-transition";
import { QuestionComposer } from "@/components/research/question-composer";
import { ResearchHistory } from "@/components/research/research-history";
import { rich } from "@/i18n/catalog";
import { researchMessages } from "@/i18n/messages/research";
import { useT } from "@/i18n/use-t";
import { routes } from "@/lib/routes";

/**
 * `/research` — the starting point of a signed-in lawyer's day: ask a
 * question in plain language, and find previous research below.
 * `?q=` pre-fills the question (used by "Edit question" on a failed run and
 * by the command palette); a new `?q=` starts a fresh composer.
 */
export function ResearchPage() {
  const t = useT(researchMessages);
  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const create = useCreateResearch();
  const initialQuestion = searchParams.get("q") ?? "";

  return (
    <PageTransition>
      <div className="mx-auto max-w-3xl space-y-10 pb-8">
        <header className="space-y-2.5 pt-2 sm:pt-4">
          <p className="text-xs font-semibold uppercase tracking-[0.14em] text-primary-text">
            {t("eyebrow")}
          </p>
          <h1 className="text-3xl font-semibold tracking-tight text-foreground sm:text-[2.1rem]">
            {t("pageTitle")}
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
              navigate(routes.researchDetail(research.id)),
            )
          }
        />
        <ResearchHistory />
        <footer className="border-t pt-4 text-xs text-muted-foreground">
          {rich(t("coverageFooter"), {
            link: (
              <Link
                to={routes.coverage}
                className="font-medium text-primary-text hover:underline"
              >
                {t("coverageLink")}
              </Link>
            ),
          })}
        </footer>
      </div>
    </PageTransition>
  );
}
