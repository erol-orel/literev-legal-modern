import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  CornerDownRight,
  Pencil,
  Plus,
  RotateCcw,
  SearchX,
} from "lucide-react";
import { Fragment, useEffect, useRef } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";

import {
  isResearchActive,
  researchKeys,
  useCreateResearch,
  useResearch,
  type Research,
  type ResearchSummary,
} from "@/api/research";
import { FollowUpBox } from "@/components/research/follow-up-box";
import { MemoActions } from "@/components/research/memo-actions";
import { MemoLayout, MemoView } from "@/components/research/memo-view";
import {
  MemoSkeleton,
  ResearchProgress,
} from "@/components/research/research-progress";
import { ResearchStatusBadge } from "@/components/research/research-status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { useScrollReset } from "@/hooks/use-scroll-reset";
import { ApiError } from "@/lib/api-client";
import { errorMessage, isSessionError } from "@/lib/errors";
import { memoLabels } from "@/lib/research-labels";
import { formatRelativeTime } from "@/lib/relative-time";
import { formatDate } from "@/lib/utils";

function parseId(raw: string | undefined): number | null {
  return raw && /^\d+$/.test(raw) && Number(raw) > 0 ? Number(raw) : null;
}

function BackLink() {
  return (
    <Button
      asChild
      variant="ghost"
      size="sm"
      className="-ml-2 h-7 print:hidden"
    >
      <Link to="/research/">
        <ArrowLeft className="size-4" aria-hidden /> All research
      </Link>
    </Button>
  );
}

/** The question, its status and context, plus the actions for the memo. */
function QuestionHeader({ research }: { research: Research }) {
  const queryClient = useQueryClient();
  const memo = research.result;
  const title = memo?.title || research.title || research.question;
  const parentTitle =
    research.parent != null
      ? queryClient
          .getQueryData<ResearchSummary[]>(researchKeys.list())
          ?.find((entry) => entry.id === research.parent)
      : undefined;

  return (
    <header className="mb-6 space-y-3">
      <BackLink />
      <h1 className="font-serif text-2xl font-semibold leading-snug tracking-tight text-foreground sm:text-[1.7rem]">
        {title}
      </h1>
      <Card className="print:border-0 print:shadow-none">
        <CardContent className="space-y-3 p-4 sm:px-5 print:px-0">
          {/* Until the engine has written a title, the question is the h1. */}
          {title !== research.question && (
            <div>
              <p className="text-[0.7rem] font-semibold uppercase tracking-wide text-muted-foreground">
                {memo ? memoLabels(memo.language).question : "Question"}
              </p>
              <p className="mt-0.5 whitespace-pre-line text-sm text-foreground">
                {research.question}
              </p>
            </div>
          )}
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-xs text-muted-foreground">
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
                  to={`/research/${research.parent}/`}
                  className="inline-flex items-center gap-1 text-primary hover:underline print:hidden"
                >
                  <CornerDownRight className="size-3" aria-hidden />
                  Follow-up to{" "}
                  {parentTitle
                    ? `“${parentTitle.title || parentTitle.question}”`
                    : "an earlier research"}
                </Link>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {memo && <MemoActions research={research} memo={memo} />}
              <Button asChild size="sm" className="print:hidden">
                <Link to="/research/">
                  <Plus aria-hidden /> New research
                </Link>
              </Button>
            </div>
          </div>
        </CardContent>
      </Card>
    </header>
  );
}

function FailedState({ research }: { research: Research }) {
  const navigate = useNavigate();
  const retry = useCreateResearch();
  const editParams = new URLSearchParams({ q: research.question });

  return (
    <Alert variant="destructive" className="space-y-3">
      <AlertTitle>The research failed</AlertTitle>
      <AlertDescription className="space-y-3">
        <p>
          {research.error ||
            "The memo could not be produced. Running the same question again usually works."}
        </p>
        {retry.error != null && (
          <p className="font-medium text-destructive">
            {errorMessage(retry.error, "The retry could not be started.")}
          </p>
        )}
        <div className="flex flex-wrap gap-2">
          <Button
            size="sm"
            disabled={retry.isPending}
            onClick={() =>
              retry.start(
                {
                  question: research.question,
                  sources: research.options.sources,
                  languages: research.options.languages,
                  parent: research.parent ?? undefined,
                },
                (next) => navigate(`/research/${next.id}/`),
              )
            }
          >
            {retry.isPending ? (
              <Spinner className="size-4 text-primary-foreground" />
            ) : (
              <RotateCcw aria-hidden />
            )}
            Retry
          </Button>
          <Button asChild variant="outline" size="sm">
            <Link to={`/research/?${editParams.toString()}`}>
              <Pencil aria-hidden /> Edit the question
            </Link>
          </Button>
        </div>
      </AlertDescription>
    </Alert>
  );
}

function CompletedState({ research }: { research: Research }) {
  const navigate = useNavigate();
  const followUp = useCreateResearch();
  const memo = research.result;

  if (!memo) {
    return (
      <Alert variant="warning">
        <AlertTitle>No memo was produced</AlertTitle>
        <AlertDescription>
          The research finished without a memo. Try asking the question again.
        </AlertDescription>
      </Alert>
    );
  }

  return (
    <MemoView memo={memo}>
      <FollowUpBox
        suggestions={memo.follow_up_questions}
        suggestionsTitle={memoLabels(memo.language).followUpQuestions}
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
            (next) => navigate(`/research/${next.id}/`),
          )
        }
      />
    </MemoView>
  );
}

function PageSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading research">
      <div className="mb-6 space-y-3">
        <Skeleton className="h-7 w-28" />
        <Skeleton className="h-8 w-3/4" />
        <Skeleton className="h-28 w-full" />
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
  const { researchId } = useParams();
  const id = parseId(researchId);
  const research = useResearch(id);
  const queryClient = useQueryClient();
  const data = research.data;

  useScrollReset(id);
  useDocumentTitle(
    data ? data.result?.title || data.title || data.question : null,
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
      void queryClient.invalidateQueries({ queryKey: researchKeys.list() });
    }
  }, [data, queryClient]);

  if (id == null) {
    return (
      <>
        <BackLink />
        <EmptyState
          icon={SearchX}
          title="Invalid link"
          description="This research link is malformed. Open your research from the list instead."
          action={
            <Button asChild>
              <Link to="/research/">Go to research</Link>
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
        Your session has expired. Redirecting to the login page…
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
          title="Research not found"
          description="It may have been deleted, or it belongs to another account."
          action={
            <Button asChild>
              <Link to="/research/">Go to research</Link>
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
      Try again
    </Button>
  );

  if (!data) {
    return (
      <>
        <BackLink />
        <Alert variant="destructive" className="mt-4">
          <AlertTitle>Could not load the research</AlertTitle>
          <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
            <span>
              {errorMessage(error, "The research could not be loaded.")}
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
          <AlertTitle>Connection problem</AlertTitle>
          <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
            <span>
              {errorMessage(error, "The status could not be refreshed.")}{" "}
              {isResearchActive(data.status) &&
                "The progress below may be out of date."}
            </span>
            {retryButton}
          </AlertDescription>
        </Alert>
      )}
      {isResearchActive(data.status) ? (
        <MemoLayout>
          <ResearchProgress research={data} />
          <MemoSkeleton />
        </MemoLayout>
      ) : data.status === "failed" ? (
        <FailedState research={data} />
      ) : (
        <CompletedState research={data} />
      )}
    </Fragment>
  );
}
