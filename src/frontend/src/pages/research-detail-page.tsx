import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  CornerDownRight,
  Pencil,
  Plus,
  RefreshCw,
  RotateCcw,
  SearchX,
} from "lucide-react";
import { Fragment, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router";

import {
  cachedResearchSummary,
  isResearchActive,
  researchKeys,
  useCreateResearch,
  useRerunResearch,
  useResearch,
  type Research,
  type ResearchFact,
  type ResearchMemo,
} from "@/api/research";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { PageTransition } from "@/components/layout/page-transition";
import { FollowUpBox } from "@/components/research/follow-up-box";
import { MemoActions } from "@/components/research/memo-actions";
import { MemoFeedbackPanel } from "@/components/research/memo-feedback";
import { Disclosure } from "@/components/research/memo-section";
import { MemoLayout, MemoView } from "@/components/research/memo-view";
import {
  MemoSkeleton,
  ResearchProgress,
} from "@/components/research/research-progress";
import { ResearchPreview } from "@/components/research/research-preview";
import { ResearchStatusBadge } from "@/components/research/research-status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { researchMessages } from "@/i18n/messages/research";
import { useT } from "@/i18n/use-t";
import { MemoFeedbackProvider } from "@/hooks/use-memo-feedback";
import { useScrollReset } from "@/hooks/use-scroll-reset";
import { ApiError } from "@/lib/api-client";
import { errorMessage, isSessionError } from "@/lib/errors";
import { memoLabels } from "@/lib/research-labels";
import { headerFacts } from "@/lib/research-memo";
import { routes } from "@/lib/routes";
import { formatRelativeTime } from "@/lib/relative-time";
import { clampPercent, formatDate } from "@/lib/utils";

function parseId(raw: string | undefined): number | null {
  return raw && /^\d+$/.test(raw) && Number(raw) > 0 ? Number(raw) : null;
}

function BackLink() {
  const t = useT(researchMessages);
  return (
    <Button
      asChild
      variant="ghost"
      size="sm"
      className="-ml-2.5 h-7 text-muted-foreground hover:text-foreground print:hidden"
    >
      <Link to={routes.research}>
        <ArrowLeft className="size-4" aria-hidden /> {t("allResearch")}
      </Link>
    </Button>
  );
}

/**
 * "Update": the same question as a new research, to include the case law
 * published since (the memo shown stays as it is). Each run is a paid job,
 * so it asks first.
 */
function RerunButton({ research }: { research: Research }) {
  const t = useT(researchMessages);
  const navigate = useNavigate();
  const rerun = useRerunResearch();
  const [confirming, setConfirming] = useState(false);
  const cancel = () => {
    setConfirming(false);
    rerun.reset();
  };

  return (
    <>
      <Button
        variant="outline"
        size="sm"
        className="print:hidden"
        onClick={() => setConfirming(true)}
      >
        <RefreshCw aria-hidden /> {t("update")}
      </Button>
      <ConfirmDialog
        open={confirming}
        title={t("rerunTitle")}
        description={
          <>
            {t("rerunBody")}
            {rerun.error != null && (
              <span className="mt-2 block font-medium text-destructive-text">
                {errorMessage(rerun.error, t("rerunFailed"))}
              </span>
            )}
          </>
        }
        confirmLabel={t("runAgain")}
        loading={rerun.isPending}
        onCancel={cancel}
        onConfirm={() =>
          rerun.start(research.id, (next) => {
            setConfirming(false);
            navigate(routes.researchDetail(next.id));
          })
        }
      />
    </>
  );
}

/** The key questions the lawyer answered before the research, with the answers. */
function FactsGiven({
  label,
  facts,
}: {
  label: string;
  facts: ResearchFact[];
}) {
  return (
    <div className="max-w-3xl border-l-2 border-primary/60 pl-3.5">
      <p className="text-[0.7rem] font-semibold uppercase tracking-wide text-muted-foreground">
        {label}
      </p>
      <ul className="mt-1 space-y-1 text-sm leading-relaxed text-foreground/90">
        {facts.map((fact, index) => (
          <li key={index}>
            {fact.question && (
              <span className="text-muted-foreground">{fact.question} — </span>
            )}
            {fact.answer}
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * Under the memo's title, in its language: forum canton, date of the
 * research and the law in force, then the question and the facts the
 * lawyer gave (collapsed on screen, printed in full).
 */
function MemoHeaderFacts({
  research,
  memo,
}: {
  research: Research;
  memo: ResearchMemo;
}) {
  const labels = memoLabels(memo.language);
  const facts = headerFacts(memo, research.created_at);
  return (
    <div lang={memo.language} className="max-w-3xl space-y-2">
      {facts.length > 0 && (
        <p className="text-sm text-muted-foreground">{facts.join(" · ")}</p>
      )}
      {((memo.title || research.title) !== research.question ||
        research.facts.length > 0) && (
        <Disclosure label={labels.showQuestion}>
          <div className="mt-1.5 space-y-3">
            <div className="border-l-2 border-primary/60 pl-3.5">
              <p className="text-[0.7rem] font-semibold uppercase tracking-wide text-muted-foreground">
                {labels.question}
              </p>
              <p className="mt-0.5 whitespace-pre-line text-sm leading-relaxed text-foreground/90">
                {research.question}
              </p>
            </div>
            {research.facts.length > 0 && (
              <FactsGiven label={labels.factsGiven} facts={research.facts} />
            )}
          </div>
        </Disclosure>
      )}
    </div>
  );
}

/** The question, its status and context, plus the actions for the memo. */
function QuestionHeader({ research }: { research: Research }) {
  const t = useT(researchMessages);
  const queryClient = useQueryClient();
  const memo = research.result;
  const title = memo?.title || research.title || research.question;
  const parentTitle =
    research.parent != null
      ? cachedResearchSummary(queryClient, research.parent)
      : undefined;

  return (
    <header className="mb-8 space-y-5">
      <BackLink />
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1.5 text-xs text-muted-foreground">
          <ResearchStatusBadge status={research.status} />
          <time
            dateTime={research.created_at}
            title={formatDate(research.created_at)}
          >
            <span className="print:hidden">
              {formatRelativeTime(research.created_at)}
            </span>
            <span className="hidden print:inline">
              {formatDate(research.created_at)}
            </span>
          </time>
          {research.parent != null && (
            <Link
              to={routes.researchDetail(research.parent)}
              className="inline-flex min-w-0 items-center gap-1 text-primary-text hover:underline print:hidden"
            >
              <CornerDownRight className="size-3 shrink-0" aria-hidden />
              <span className="truncate">
                {parentTitle
                  ? t("followUpTo", {
                      title: parentTitle.title || parentTitle.question,
                    })
                  : t("followUpToEarlier")}
              </span>
            </Link>
          )}
        </div>
        <h1 className="max-w-4xl font-serif text-[1.65rem] font-semibold leading-tight tracking-tight text-balance text-foreground sm:text-[2rem]">
          {title}
        </h1>
        {memo ? (
          <MemoHeaderFacts research={research} memo={memo} />
        ) : (
          <>
            {/* Until the engine has written a title, the question is the h1. */}
            {title !== research.question && (
              <div className="max-w-3xl border-l-2 border-primary/60 pl-3.5">
                <p className="text-[0.7rem] font-semibold uppercase tracking-wide text-muted-foreground">
                  {t("question")}
                </p>
                <p className="mt-0.5 whitespace-pre-line text-sm leading-relaxed text-foreground/90">
                  {research.question}
                </p>
              </div>
            )}
            {research.facts.length > 0 && (
              <FactsGiven label={t("factsGiven")} facts={research.facts} />
            )}
          </>
        )}
      </div>
      {memo && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-card/70 p-1.5 shadow-xs backdrop-blur print:hidden">
          <MemoActions research={research} memo={memo} />
          <div className="ml-auto flex flex-wrap items-center gap-1.5">
            {research.status === "completed" && (
              <RerunButton research={research} />
            )}
            <Button asChild size="sm">
              <Link to={routes.research}>
                <Plus aria-hidden /> {t("newResearch")}
              </Link>
            </Button>
          </div>
        </div>
      )}
    </header>
  );
}

function FailedState({ research }: { research: Research }) {
  const t = useT(researchMessages);
  const navigate = useNavigate();
  const retry = useRerunResearch();
  const editParams = new URLSearchParams({ q: research.question });

  return (
    <Alert variant="destructive" className="space-y-3">
      <AlertTitle>{t("failedTitle")}</AlertTitle>
      <AlertDescription className="space-y-3">
        <p>
          {research.error || t("failedBody")}
        </p>
        {retry.error != null && (
          <p className="font-medium text-destructive-text">
            {errorMessage(retry.error, t("retryFailed"))}
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button
            size="sm"
            disabled={retry.isPending}
            onClick={() =>
              retry.start(research.id, (next) =>
                navigate(routes.researchDetail(next.id)),
              )
            }
          >
            {retry.isPending ? (
              <Spinner className="size-4 text-primary-foreground" />
            ) : (
              <RotateCcw aria-hidden />
            )}
            {t("retry")}
          </Button>
          <Button asChild variant="outline" size="sm">
            <Link to={`${routes.research}?${editParams.toString()}`}>
              <Pencil aria-hidden /> {t("editQuestion")}
            </Link>
          </Button>
        </div>
      </AlertDescription>
    </Alert>
  );
}

function CompletedState({ research }: { research: Research }) {
  const t = useT(researchMessages);
  const navigate = useNavigate();
  const followUp = useCreateResearch();
  const memo = research.result;

  if (!memo) {
    return (
      <Alert variant="warning">
        <AlertTitle>{t("noMemoTitle")}</AlertTitle>
        <AlertDescription>{t("noMemoBody")}</AlertDescription>
      </Alert>
    );
  }

  return (
    <MemoFeedbackProvider researchId={research.id}>
      <MemoView memo={memo} question={research.question}>
        <MemoFeedbackPanel />
        <FollowUpBox
          suggestions={memo.follow_up_questions}
          suggestionsTitle={memoLabels(memo.language).sections.followUp}
          language={memo.language}
          submitting={followUp.isPending}
          error={followUp.error}
          onEdit={followUp.reset}
          onSubmit={(question) =>
            followUp.start(
              {
                question,
                sources: research.options.sources,
                languages: research.options.languages,
                parent: research.id,
              },
              (next) => navigate(routes.researchDetail(next.id)),
            )
          }
        />
      </MemoView>
    </MemoFeedbackProvider>
  );
}

function PageSkeleton() {
  const t = useT(researchMessages);
  return (
    <div aria-busy="true" aria-label={t("loadingResearch")}>
      <div className="mb-8 space-y-5">
        <Skeleton className="h-7 w-28" />
        <div className="space-y-3">
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-9 w-3/4" />
          <Skeleton className="h-10 w-2/3" />
        </div>
        <Skeleton className="h-12 w-full rounded-xl" />
      </div>
      <MemoSkeleton />
    </div>
  );
}

/**
 * `/research/:id` — progress while the research runs (polled every ~2 s),
 * then the memo, answer first.
 */
export function ResearchDetailPage() {
  return (
    <PageTransition>
      <ResearchDetail />
    </PageTransition>
  );
}

function ResearchDetail() {
  const t = useT(researchMessages);
  const { researchId } = useParams();
  const id = parseId(researchId);
  const research = useResearch(id);
  const queryClient = useQueryClient();
  const data = research.data;

  useScrollReset(id);
  const pageTitle = data
    ? data.result?.title || data.title || data.question
    : null;
  // While it runs, the tab shows how far it got (for a lawyer in another tab).
  useDocumentTitle(
    data && pageTitle && isResearchActive(data.status)
      ? `${Math.round(clampPercent(data.progress))}% · ${pageTitle}`
      : pageTitle,
  );

  // Refresh the history list once this research finishes, so its status there
  // is current without waiting for the list's own polling.
  const previousStatus = useRef(data?.status);
  useEffect(() => {
    const before = previousStatus.current;
    previousStatus.current = data?.status;
    if (
      before &&
      isResearchActive(before) &&
      data &&
      !isResearchActive(data.status)
    ) {
      void queryClient.invalidateQueries({ queryKey: researchKeys.lists() });
    }
  }, [data, queryClient]);

  if (id == null) {
    return (
      <>
        <BackLink />
        <EmptyState
          icon={SearchX}
          title={t("invalidLink")}
          description={t("invalidLinkBody")}
          action={
            <Button asChild>
              <Link to={routes.research}>{t("goToResearch")}</Link>
            </Button>
          }
          className="mt-4"
        />
      </>
    );
  }

  if (research.isLoading) return <PageSkeleton />;

  const error = research.error;
  if (isSessionError(error)) {
    // The API layer already sent the browser to the login page.
    return (
      <p className="py-10 text-center text-sm text-muted-foreground">
        {t("sessionExpired")}
      </p>
    );
  }

  // A 404 wins over cached data: the research was deleted (e.g. in another
  // tab), so a stale "running" page must not stay on screen.
  if (error instanceof ApiError && error.status === 404) {
    return (
      <>
        <BackLink />
        <EmptyState
          icon={SearchX}
          title={t("notFound")}
          description={t("notFoundBody")}
          action={
            <Button asChild>
              <Link to={routes.research}>{t("goToResearch")}</Link>
            </Button>
          }
          className="mt-4"
        />
      </>
    );
  }

  const retryButton = (
    <Button
      variant="outline"
      size="sm"
      disabled={research.isFetching}
      onClick={() => research.refetch()}
    >
      {research.isFetching ? (
        <Spinner className="size-3.5" />
      ) : (
        <RotateCcw className="size-3.5" aria-hidden />
      )}
      {t("retry")}
    </Button>
  );

  if (!data) {
    return (
      <>
        <BackLink />
        <Alert variant="destructive" className="mt-4">
          <AlertTitle>{t("loadFailedTitle")}</AlertTitle>
          <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
            <span>
              {errorMessage(error, t("loadFailed"))}
            </span>
            {retryButton}
          </AlertDescription>
        </Alert>
      </>
    );
  }

  // Keyed by id so that nothing (checklist ticks, a follow-up draft, the
  // stepper's progress) carries over from one research to the next.
  return (
    <Fragment key={data.id}>
      <QuestionHeader research={data} />
      {error != null && (
        <Alert variant="warning" className="mb-6">
          <AlertTitle>{t("connectionProblem")}</AlertTitle>
          <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
            <span>
              {errorMessage(error, t("refreshFailed"))}{" "}
              {isResearchActive(data.status) && t("progressStale")}
            </span>
            {retryButton}
          </AlertDescription>
        </Alert>
      )}
      {isResearchActive(data.status) ? (
        <MemoLayout>
          <ResearchProgress research={data} />
          {data.preview ? (
            <ResearchPreview preview={data.preview} />
          ) : (
            <MemoSkeleton />
          )}
        </MemoLayout>
      ) : data.status === "failed" ? (
        <FailedState research={data} />
      ) : (
        <CompletedState research={data} />
      )}
    </Fragment>
  );
}
