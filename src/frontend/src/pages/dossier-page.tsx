import { useQueryClient } from "@tanstack/react-query";
import {
  ArrowLeft,
  CornerDownRight,
  Pencil,
  RefreshCw,
  RotateCcw,
  SearchX,
} from "lucide-react";
import { Fragment, useEffect, useRef, useState, type ReactNode } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";

import {
  cachedResearchSummary,
  DECISION_LINK_STATE,
  decisionPath,
  isResearchActive,
  researchKeys,
  useCreateResearch,
  useRerunResearch,
  useResearch,
  type LawyerDecision,
  type Research,
  type ResearchFact,
  type ResearchMemo,
} from "@/api/research";
import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { isOverviewRedirect } from "@/api/project-overview";
import { DossierAsk } from "@/components/dossier/dossier-ask";
import { DossierGuide } from "@/components/dossier/dossier-guide";
import {
  DossierDecisions,
  DossierThemes,
} from "@/components/dossier/dossier-case-law";
import { SelectionNotFound } from "@/components/dossier/lawyer-selection";
import { DossierSources } from "@/components/dossier/dossier-sources";
import {
  DossierStepper,
  NextStepHint,
  type DossierStepItem,
} from "@/components/dossier/dossier-stepper";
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
import { StartError } from "@/components/research/start-error";
import { ResearchStatusBadge } from "@/components/research/research-status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/ui/empty-state";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useAppContext } from "@/hooks/use-app-context";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { useProjectOverview } from "@/hooks/use-project-overview";
import { toast } from "@/hooks/use-toast";
import { notifyInBackground } from "@/lib/notify";
import { dossierMessages } from "@/i18n/messages/dossier";
import { researchMessages } from "@/i18n/messages/research";
import { formatList, languageName } from "@/i18n/format";
import { useT } from "@/i18n/use-t";
import { MemoFeedbackProvider } from "@/hooks/use-memo-feedback";
import { useScrollReset } from "@/hooks/use-scroll-reset";
import { ApiError } from "@/lib/api-client";
import { editDraftState } from "@/lib/composer-draft";
import { errorMessage, isSessionError } from "@/lib/errors";
import { caseLawRows } from "@/lib/found-decisions";
import { memoLabels } from "@/lib/research-labels";
import { headerFacts } from "@/lib/research-memo";
import {
  currentDossierQuery,
  dossierStep,
  routes,
  type DossierStep,
} from "@/lib/routes";
import { projectFailed } from "@/lib/project-steps";
import { localizeServerMessage } from "@/lib/server-messages";
import { formatRelativeTime } from "@/lib/relative-time";
import { clampPercent, cn, formatDate } from "@/lib/utils";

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
                <StartError error={rerun.error} fallback={t("rerunFailed")} />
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
        <p>{localizeServerMessage(research.error) ?? t("failedBody")}</p>
        {retry.error != null && (
          <p className="font-medium text-destructive-text">
            <StartError error={retry.error} fallback={t("retryFailed")} />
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
            <Link
              to={routes.newDossier(research.question)}
              state={editDraftState(research)}
            >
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
        <DossierGuide />
        <MemoFeedbackPanel />
        <DossierAsk
          research={research}
          followUp={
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
      <StepperSkeleton />
      <MemoSkeleton />
    </div>
  );
}

/** The stepper's shape (four steps) while the dossier loads. */
function StepperSkeleton() {
  return (
    <div
      className="mb-6 flex gap-3 overflow-hidden"
      data-testid="stepper-skeleton"
      aria-hidden="true"
    >
      {[0, 1, 2, 3].map((index) => (
        <Skeleton key={index} className="h-12 w-32 shrink-0 rounded-xl" />
      ))}
    </div>
  );
}

/**
 * `/dossiers/:id` — a dossier: its question and the memo's actions, then
 * its steps (ADR 0010). « Question »: the question, the facts given and
 * the scope. « Décisions »: every decision found. « Thèmes »: the corpus
 * analysis of those decisions (prepared on its own once the memo is
 * stored). « Réponse »: progress while the research runs (polled every
 * ~2 s), then the memo, answer first, or its sources (`?view=sources`);
 * under the memo, « Et maintenant ? » and « Poser une question », to the
 * dossier or to the decisions (`?ask=decisions`, the question asked in
 * `?rag=`). The open step is in `?tab=` (the answer when absent), so a
 * reload or a shared link opens the same one; the tabs of before
 * (`sources`, `caselaw`, `analysis`, `ask`) open their step.
 */
export function DossierPage() {
  return (
    <PageTransition>
      <Dossier />
    </PageTransition>
  );
}

/** The steps of a research dossier and where each stands. */
function useResearchSteps(research: Research): DossierStepItem<DossierStep>[] {
  const t = useT(dossierMessages);
  const memo = research.result;
  const analysis = research.analysis;
  const overview = useProjectOverview(analysis ? analysis.project_id : null);
  const themes =
    overview.data && !isOverviewRedirect(overview.data) ? overview.data : null;
  const themesReady = themes
    ? themes.project.is_finish
    : analysis?.is_finish ?? false;
  const failed = research.status === "failed";
  const themesFailed = themes
    ? projectFailed(themes.project)
    : analysis != null && (projectFailed(analysis) || overview.isError);

  const notYet = (reason: string) =>
    ({ state: "unavailable", note: t("stateNotYet"), reason }) as const;
  const afterResearch = notYet(
    t(failed ? "reasonResearchFailed" : "reasonResearchRunning"),
  );
  const themeCount =
    themes && !themes.no_clusters ? themes.cluster_summaries.length : 0;

  return [
    {
      id: "question",
      label: t("stepQuestion"),
      state: "done",
      note: t("stateAsked"),
    },
    {
      id: "decisions",
      label: t("stepDecisions"),
      ...(memo
        ? {
            state: "done",
            note: t("stateDecisions", { count: foundCount(memo) }),
          }
        : research.preview?.found.length && !failed
          ? {
              // Found while the decisions are read: provisional.
              state: "ready",
              note: t("stateDecisions", {
                count: research.preview.found.length,
              }),
            }
          : afterResearch),
    },
    {
      id: "themes",
      label: t("stepThemes"),
      ...(!memo
        ? afterResearch
        : !analysis
        ? { state: "ready", note: t("stateToStart") }
        : themesFailed
        ? { state: "failed", note: t("stateFailed") }
        : !themesReady
        ? { state: "running", note: t("statePreparing") }
        : {
            state: "done",
            note: themes
              ? t("stateThemes", { count: themeCount })
              : t("stateAvailable"),
          }),
    },
    {
      id: "answer",
      label: t("stepAnswer"),
      ...(isResearchActive(research.status)
        ? {
            state: "running",
            note: t("stateRunning", {
              percent: Math.round(clampPercent(research.progress)),
            }),
          }
        : memo && !failed
        ? { state: "done", note: t("stateVerified") }
        : { state: "failed", note: t("stateFailed") }),
    },
  ];
}

/** Every decision « Décisions » lists: those found, then the others read. */
function foundCount(memo: ResearchMemo): number {
  return caseLawRows(memo).length;
}

/** The step after each, named by the hint under it. */
const NEXT_STEP: Partial<
  Record<DossierStep, { step: DossierStep; label: NextLabel }>
> = {
  question: { step: "decisions", label: "nextDecisions" },
  decisions: { step: "themes", label: "nextThemes" },
  themes: { step: "answer", label: "nextAnswer" },
};
type NextLabel = "nextDecisions" | "nextThemes" | "nextAnswer";

/**
 * The stepper and the open step, kept in `?tab=` without new history. The
 * answer stays mounted when another step is open, so the memo's ticks,
 * drafts and scroll survive a switch.
 */
function DossierSteps({ research }: { research: Research }) {
  const t = useT(dossierMessages);
  const [searchParams, setSearchParams] = useSearchParams();
  const step = dossierStep(searchParams.get("tab"));
  const steps = useResearchSteps(research);
  const select = (value: DossierStep) => {
    const next = new URLSearchParams(searchParams);
    if (value === "answer") next.delete("tab");
    else next.set("tab", value);
    // The view and the question asked belong to « Réponse », the theme
    // filter to « Décisions ».
    if (value !== "answer") {
      for (const key of ["view", "ask", "scope", "rag"]) next.delete(key);
    }
    if (value !== "decisions") next.delete("theme");
    setSearchParams(next, { replace: true });
  };
  const next = NEXT_STEP[step];
  const nextOpen =
    next != null &&
    steps.find((item) => item.id === next.step)?.state !== "unavailable";

  return (
    <>
      <DossierStepper
        label={t("dossierSteps")}
        steps={steps}
        current={step}
        onSelect={select}
      />
      <div hidden={step !== "answer"}>
        <AnswerStep research={research} />
      </div>
      {step === "question" && <QuestionStep research={research} />}
      {step === "decisions" && <DossierDecisions research={research} />}
      {step === "themes" && <DossierThemes research={research} />}
      {next && nextOpen && (
        <NextStepHint
          label={t(next.label)}
          onClick={() => {
            select(next.step);
            window.scrollTo({ top: 0, left: 0 });
          }}
        />
      )}
    </>
  );
}

/**
 * « Question »: what was asked, the facts the lawyer gave, the courts and
 * languages searched; edit the question (a new dossier) or run it again.
 */
function QuestionStep({ research }: { research: Research }) {
  const t = useT(dossierMessages);
  const { search } = useAppContext();
  const labels = new Map(
    search.sources.map((source) => [source.value, source.label]),
  );
  const { sources, languages, read, exclude } = research.options;
  const chosen = (decisions: LawyerDecision[]) => (
    <ul className="flex flex-wrap gap-1.5">
      {decisions.map((decision) => (
        <li key={`${decision.source}|${decision.record_key}`}>
          <Link
            to={decisionPath(decision.source, decision.record_key)}
            state={DECISION_LINK_STATE}
            className="rounded-full bg-muted px-2 py-0.5 text-xs text-foreground underline-offset-2 hover:underline"
          >
            {decision.citation || decision.record_key}
          </Link>
        </li>
      ))}
    </ul>
  );
  return (
    <section className="max-w-3xl space-y-6">
      <SelectionNotFound research={research} />
      <div className="space-y-2">
        <h2 className="text-[0.7rem] font-semibold uppercase tracking-wide text-muted-foreground">
          {t("question")}
        </h2>
        <p className="whitespace-pre-line font-serif text-lg leading-relaxed text-foreground">
          {research.question}
        </p>
      </div>
      {research.facts.length > 0 && (
        <FactsGiven label={t("factsGiven")} facts={research.facts} />
      )}
      <div className="space-y-3">
        <h2 className="text-[0.7rem] font-semibold uppercase tracking-wide text-muted-foreground">
          {t("scopeHeading")}
        </h2>
        <dl className="grid gap-x-6 gap-y-3 text-sm sm:grid-cols-[auto_1fr]">
          <dt className="font-medium text-foreground">{t("scopeSources")}</dt>
          <dd>
            {sources.length === 0 ? (
              <span className="text-muted-foreground">
                {t("scopeAllSources")}
              </span>
            ) : (
              <ul className="flex flex-wrap gap-1.5">
                {sources.map((source) => (
                  <li
                    key={source}
                    className="rounded-full bg-muted px-2 py-0.5 text-xs text-foreground"
                  >
                    {labels.get(source) ?? source}
                  </li>
                ))}
              </ul>
            )}
          </dd>
          <dt className="font-medium text-foreground">{t("scopeLanguages")}</dt>
          <dd className="text-muted-foreground">
            {languages.length === 0
              ? t("scopeAllLanguages")
              : formatList(
                  languages.map((code) =>
                    languageName(code, { capitalized: true }),
                  ),
                )}
          </dd>
          {read.length > 0 && (
            <>
              <dt className="font-medium text-foreground">{t("scopeRead")}</dt>
              <dd>{chosen(read)}</dd>
            </>
          )}
          {exclude.length > 0 && (
            <>
              <dt className="font-medium text-foreground">
                {t("scopeExcluded")}
              </dt>
              <dd>{chosen(exclude)}</dd>
            </>
          )}
        </dl>
      </div>
      <div className="flex flex-wrap gap-2 print:hidden">
        <Button asChild variant="outline" size="sm">
          <Link
              to={routes.newDossier(research.question)}
              state={editDraftState(research)}
            >
            <Pencil aria-hidden /> {t("editQuestion")}
          </Link>
        </Button>
        {research.status === "completed" && <RerunButton research={research} />}
      </div>
    </section>
  );
}

/**
 * « Réponse »: the progress, the failure or the memo; once there is a
 * memo, a toggle between it and its sources (`?view=sources`). The memo
 * stays mounted under the sources.
 */
function AnswerStep({ research }: { research: Research }) {
  const t = useT(dossierMessages);
  const [searchParams, setSearchParams] = useSearchParams();
  const memo = research.result;
  if (!memo || isResearchActive(research.status)) {
    return <AnswerTab research={research} />;
  }
  const view = searchParams.get("view") === "sources" ? "sources" : "memo";
  const setView = (value: "memo" | "sources") => {
    const next = new URLSearchParams(searchParams);
    if (value === "sources") next.set("view", "sources");
    else next.delete("view");
    setSearchParams(next, { replace: true });
  };
  const sourceCount = memo.legal_bases.length + memo.case_law.length;
  const option = (value: "memo" | "sources", label: ReactNode) => (
    <button
      type="button"
      aria-pressed={view === value}
      onClick={() => setView(value)}
      className={cn(
        "inline-flex items-center gap-1.5 rounded-md px-3 py-1 text-sm font-medium transition-all hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2",
        view === value && "bg-card text-foreground shadow-soft",
      )}
    >
      {label}
    </button>
  );
  return (
    <>
      <div
        role="group"
        aria-label={t("answerViews")}
        className="mb-6 inline-flex h-9 items-center rounded-lg border bg-muted/70 p-0.5 text-muted-foreground print:hidden"
      >
        {option("memo", t("viewMemo"))}
        {option(
          "sources",
          <>
            {t("viewSources")}
            {sourceCount > 0 && (
              <span className="tabular-nums text-muted-foreground">
                {sourceCount}
              </span>
            )}
          </>,
        )}
      </div>
      <div hidden={view !== "memo"}>
        <AnswerTab research={research} />
      </div>
      {view === "sources" && <DossierSources memo={memo} />}
    </>
  );
}

/** « Réponse »: the research's progress, its failure or its memo. */
function AnswerTab({ research }: { research: Research }) {
  const [searchParams, setSearchParams] = useSearchParams();
  if (isResearchActive(research.status)) {
    const browseFound = () => {
      const next = new URLSearchParams(searchParams);
      next.set("tab", "decisions");
      next.delete("view");
      setSearchParams(next, { replace: true });
      window.scrollTo({ top: 0, left: 0 });
    };
    return (
      <MemoLayout>
        <ResearchProgress research={research} />
        {research.preview ? (
          <ResearchPreview
            preview={research.preview}
            onBrowseFound={browseFound}
          />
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
  // A link of before the steps (`?tab=sources`, `caselaw`, `analysis`, `ask`) is
  // written again with them.
  const [searchParams, setSearchParams] = useSearchParams();
  useEffect(() => {
    const current = currentDossierQuery(searchParams);
    if (current) setSearchParams(current, { replace: true });
  }, [searchParams, setSearchParams]);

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
    const subject = data.result?.title || data.title || data.question;
    if (data.status === "failed") {
      toast({ variant: "destructive", title: t("failedTitle") });
      notifyInBackground(t("failedTitle"), subject);
    } else if (data.status === "completed") {
      notifyInBackground(t("memoReadyToast"), subject);
      toast({
        variant: "success",
        title: t("memoReadyToast"),
        description: subject,
      });
    }
  }, [data, queryClient, t]);

  if (id == null) {
    return (
      <>
        <BackLink />
        <EmptyState
          heading="h1"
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
          heading="h1"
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
          <h1 className="mb-1 font-medium leading-none tracking-tight">
            {t("loadFailedTitle")}
          </h1>
          <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
            <span>{errorMessage(error, t("loadFailed"))}</span>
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
      <DossierSteps research={data} />
    </Fragment>
  );
}
