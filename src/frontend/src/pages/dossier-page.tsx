import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  CornerDownRight,
  Pencil,
  RefreshCw,
  RotateCcw,
  SearchX,
} from "lucide-react";
import { Fragment, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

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
import { DossierAnalysis } from "@/components/dossier/dossier-analysis";
import { DossierCaseLaw } from "@/components/dossier/dossier-case-law";
import { DossierSources } from "@/components/dossier/dossier-sources";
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
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { toast } from "@/hooks/use-toast";
import { dossierMessages } from "@/i18n/messages/dossier";
import { researchMessages } from "@/i18n/messages/research";
import { useT } from "@/i18n/use-t";
import { MemoFeedbackProvider } from "@/hooks/use-memo-feedback";
import { useScrollReset } from "@/hooks/use-scroll-reset";
import { ApiError } from "@/lib/api-client";
import { errorMessage, isSessionError } from "@/lib/errors";
import { memoLabels } from "@/lib/research-labels";
import { headerFacts } from "@/lib/research-memo";
import { dossierTab, routes, type DossierTab } from "@/lib/routes";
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
      <Link to={routes.dossiers}>
        <ArrowLeft className="size-4" aria-hidden /> {t("allDossiers")}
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
            navigate(routes.dossier(next.id));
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
              to={routes.dossier(research.parent)}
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
        <h1
          title={title}
          className="max-w-4xl line-clamp-3 font-serif text-[1.65rem] font-semibold leading-tight tracking-tight text-balance text-foreground sm:text-[2rem] print:line-clamp-none"
        >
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
        <div className="sticky top-[3.75rem] z-20 flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-card/90 p-1.5 shadow-xs backdrop-blur print:hidden">
          <MemoActions research={research} memo={memo} />
          {research.status === "completed" && (
            <div className="ml-auto flex items-center">
              <RerunButton research={research} />
            </div>
          )}
        </div>
      )}
    </header>
  );
}

function FailedState({ research }: { research: Research }) {
  const t = useT(researchMessages);
  const navigate = useNavigate();
  const retry = useRerunResearch();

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
                navigate(routes.dossier(next.id)),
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
            <Link to={routes.newDossier(research.question)}>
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
              (next) => navigate(routes.dossier(next.id)),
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
      <TabsSkeleton />
      <MemoSkeleton />
    </div>
  );
}

/** The tab bar's shape (four tabs) while the dossier loads. */
function TabsSkeleton() {
  return (
    <div
      className="mb-6 inline-flex h-9 items-center gap-1 rounded-lg border bg-muted/70 p-0.5"
      data-testid="tabs-skeleton"
      aria-hidden="true"
    >
      {["w-20", "w-20", "w-28", "w-20"].map((width, index) => (
        <Skeleton key={index} className={`h-7 rounded-md ${width}`} />
      ))}
    </div>
  );
}

/**
 * `/dossiers/:id` — a dossier: its question and the memo's actions, then
 * its tabs. « Réponse »: progress while the research runs (polled every
 * ~2 s), then the memo, answer first. « Sources »: the statutes and
 * decisions the memo cites and the decisions it read. « Jurisprudence »:
 * every decision found, and the corpus analysis (cluster map). « Analyse »:
 * a question to each selected decision of that analysis. The open tab is in
 * `?tab=` (the analysis's question in `?rag=`), so a reload or a shared
 * link opens the same one.
 */
export function DossierPage() {
  return (
    <PageTransition>
      <Dossier />
    </PageTransition>
  );
}

/** The tab bar and the open tab, kept in `?tab=` without new history. */
function DossierTabs({ research }: { research: Research }) {
  const t = useT(dossierMessages);
  const [searchParams, setSearchParams] = useSearchParams();
  const tab = dossierTab(searchParams.get("tab"));
  const setTab = (value: string) => {
    const next = new URLSearchParams(searchParams);
    if (value === "answer") next.delete("tab");
    else next.set("tab", value as DossierTab);
    // The question shown belongs to « Analyse » only.
    if (value !== "analysis") next.delete("rag");
    setSearchParams(next, { replace: true });
  };
  const memo = research.result;
  const sourceCount = memo
    ? memo.legal_bases.length + memo.case_law.length
    : null;
  const foundCount = memo
    ? Math.max(memo.search_trace.found.length, memo.case_law.length)
    : null;

  return (
    <Tabs value={tab} onValueChange={setTab}>
      <TabsList aria-label={t("dossierTabs")} className="mb-2 print:hidden">
        <TabsTrigger value="answer">{t("tabAnswer")}</TabsTrigger>
        <TabsTrigger value="sources">
          {t("tabSources")}
          {sourceCount !== null && sourceCount > 0 && (
            <span className="tabular-nums text-muted-foreground">
              {sourceCount}
            </span>
          )}
        </TabsTrigger>
        <TabsTrigger value="caselaw">
          {t("tabCaseLaw")}
          {foundCount !== null && foundCount > 0 && (
            <span className="tabular-nums text-muted-foreground">
              {foundCount}
            </span>
          )}
        </TabsTrigger>
        <TabsTrigger value="analysis">{t("tabAnalysis")}</TabsTrigger>
      </TabsList>
      {/* Kept mounted: the memo's ticks, drafts and scroll survive a switch. */}
      <TabsContent
        value="answer"
        forceMount
        className="data-[state=inactive]:hidden"
      >
        <AnswerTab research={research} />
      </TabsContent>
      <TabsContent value="sources">
        <DossierSources research={research} />
      </TabsContent>
      <TabsContent value="caselaw">
        <DossierCaseLaw research={research} />
      </TabsContent>
      <TabsContent value="analysis">
        <DossierAnalysis
          research={research}
          onOpenCaseLaw={() => setTab("caselaw")}
        />
      </TabsContent>
    </Tabs>
  );
}

/** « Réponse »: the research's progress, its failure or its memo. */
function AnswerTab({ research }: { research: Research }) {
  if (isResearchActive(research.status)) {
    return (
      <MemoLayout>
        <ResearchProgress research={research} />
        {research.preview ? (
          <ResearchPreview preview={research.preview} />
        ) : (
          <MemoSkeleton />
        )}
      </MemoLayout>
    );
  }
  return research.status === "failed" ? (
    <FailedState research={research} />
  ) : (
    <CompletedState research={research} />
  );
}

function Dossier() {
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

  // Once the research watched here finishes: refresh the history list, so
  // its status there is current without waiting for the list's own polling,
  // and say so in a toast (the lawyer may be reading another tab). Only a
  // change of the same research counts, seen once: opening another dossier,
  // or a finished one, says nothing.
  const previous = useRef<{ id: number; status: Research["status"] } | null>(
    null,
  );
  useEffect(() => {
    if (!data) return;
    const before = previous.current;
    previous.current = { id: data.id, status: data.status };
    if (
      before?.id !== data.id ||
      !isResearchActive(before.status) ||
      isResearchActive(data.status)
    ) {
      return;
    }
    void queryClient.invalidateQueries({ queryKey: researchKeys.lists() });
    if (data.status === "failed") {
      toast({ variant: "destructive", title: t("failedTitle") });
    } else if (data.status === "completed") {
      toast({
        variant: "success",
        title: t("memoReadyToast"),
        description: data.result?.title || data.title || data.question,
      });
    }
  }, [data, queryClient, t]);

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
              <Link to={routes.dossiers}>{t("goToDossiers")}</Link>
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
              <Link to={routes.dossiers}>{t("goToDossiers")}</Link>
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
      <DossierTabs research={data} />
    </Fragment>
  );
}
