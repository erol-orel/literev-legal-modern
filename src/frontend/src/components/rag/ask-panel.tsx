import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Loader2,
  MessagesSquare,
  Pencil,
  RotateCcw,
  Send,
  Trash2,
} from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { Link } from "react-router";

import { ConfirmDialog } from "@/components/common/confirm-dialog";
import { FollowUpSuggestions } from "@/components/rag/follow-up-suggestions";
import { RagResult } from "@/components/rag/rag-result";
import { Button } from "@/components/ui/button";
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Label } from "@/components/ui/label";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useAppContext } from "@/hooks/use-app-context";
import { useToast } from "@/hooks/use-toast";
import {
  activeRagId,
  createRagEntry,
  deleteRagEntry,
  fetchRagContext,
  fetchRagDocuments,
  fetchRagStatus,
  isProcessing,
  type RagContext,
  type RagHistoryEntry,
} from "@/api/rag";
import { LoadError } from "@/components/common/load-error";
import { corpusMessages } from "@/i18n/messages/corpus";
import { useT } from "@/i18n/use-t";
import { ApiError } from "@/lib/api-client";
import { errorMessage } from "@/lib/errors";
import { cn, formatDate } from "@/lib/utils";

/** A set of decisions a question can be asked to, besides the selection. */
export interface AskScopeOption {
  key: string;
  label: string;
  documentIds: number[];
}

const SELECTION = "selection";

/**
 * Questions over a project's selected decisions: the composer, the run's
 * progress, its summary and per-decision answers, and the earlier questions.
 * `ragId` is the question shown; `ragHref` links one, `onOpenRag` opens one
 * (none: the composer). `header` renders above it once the workspace is
 * loaded; `noSelection` replaces the composer's hint when no decision is
 * selected (how to select some). `scopes` are other sets the question can
 * be asked to (a theme, a decision and its neighbours); `scope` is the key
 * chosen (none: the selection) and `onScope` changes it.
 */
export function AskPanel({
  projectId,
  ragId,
  ragHref,
  onOpenRag,
  header,
  noSelection,
  scopes = [],
  scope = null,
  onScope,
}: {
  projectId: string;
  ragId: string | undefined;
  ragHref: (id: number) => string;
  onOpenRag: (id: number | undefined) => void;
  header?: (context: RagContext) => ReactNode;
  noSelection?: ReactNode;
  scopes?: AskScopeOption[];
  scope?: string | null;
  onScope?: (key: string | null) => void;
}) {
  const t = useT(corpusMessages);
  const { api: apiUrls } = useAppContext();
  const { toast } = useToast();
  const queryClient = useQueryClient();

  const [query, setQuery] = useState("");
  const [composerOpen, setComposerOpen] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<RagHistoryEntry | null>(
    null,
  );

  const context = useQuery({
    queryKey: ["rag-context", projectId, ragId ?? null],
    queryFn: () => fetchRagContext(apiUrls, projectId, ragId),
  });

  // Seed the question box from the project's natural-language query, once
  // per query (a refetch must not overwrite what the user is typing).
  const seed = ragId ? undefined : context.data?.project.natural_language_query;
  const [seededWith, setSeededWith] = useState<string | undefined>();
  if (seed && seed !== seededWith) {
    setSeededWith(seed);
    setQuery(seed);
  }

  const status = useQuery({
    queryKey: ["rag-status", projectId, ragId],
    queryFn: () => fetchRagStatus(apiUrls, projectId, ragId!),
    enabled: Boolean(ragId),
    // Poll while it runs; a failed read (question deleted, session ended)
    // stops the polling and is shown instead of the last status read.
    refetchInterval: (query) =>
      query.state.status !== "error" && isProcessing(query.state.data?.status)
        ? 1200
        : false,
  });

  // The context was read while the question ran: once it ends, its summary,
  // tables and the history are read again.
  const ended = status.data != null && !isProcessing(status.data.status);
  const contextEnded = !isProcessing(context.data?.current?.status);
  useEffect(() => {
    if (!ended) return;
    void queryClient.invalidateQueries({ queryKey: ["rag-context", projectId] });
  }, [ended, projectId, queryClient, ragId]);

  const answersEnabled = status.data?.status === "completed";
  const answers = useQuery({
    queryKey: ["rag-answers", ragId],
    queryFn: () => fetchRagDocuments(apiUrls, ragId!),
    enabled: Boolean(ragId) && answersEnabled,
  });

  const notifyError = (error: unknown) =>
    toast({
      variant: "destructive",
      title: t("requestFailed"),
      description: errorMessage(error, t("unexpectedError")),
    });

  const ask = useMutation({
    mutationFn: (documentsIds: number[]) =>
      createRagEntry(apiUrls, projectId, {
        query: query.trim(),
        documents_ids: documentsIds,
      }),
    onSuccess: (rag) => {
      void queryClient.invalidateQueries({
        queryKey: ["rag-context", projectId],
      });
      setComposerOpen(false);
      onOpenRag(rag.id);
    },
    onError: (error) => {
      const activeId = activeRagId(error);
      if (activeId === null) {
        notifyError(error);
        return;
      }
      // One question at a time per project: open the one being answered.
      setComposerOpen(false);
      toast({
        title: t("alreadyAnswering"),
        description: t("alreadyAnsweringBody"),
      });
      onOpenRag(activeId);
    },
  });

  const remove = useMutation({
    mutationFn: (id: number) => deleteRagEntry(apiUrls, projectId, id),
    onSuccess: (_data, id) => {
      toast({ variant: "success", title: t("questionRemoved") });
      setPendingDelete(null);
      queryClient.invalidateQueries({ queryKey: ["rag-context", projectId] });
      if (String(id) === ragId) onOpenRag(undefined);
    },
    onError: notifyError,
  });

  if (context.isLoading) return <AskSkeleton />;

  const contextError = context.isError && (
    <LoadError
      title={t("workspaceFailed")}
      error={context.error}
      retrying={context.isFetching}
      onRetry={() => void context.refetch()}
    />
  );
  if (!context.data) return contextError || null;

  const data = context.data;
  const statusError = status.isError ? status.error : null;
  const current = (statusError ? null : status.data) ?? data.current;
  const processing = !statusError && isProcessing(current?.status);
  const failed = !statusError && current?.status === "failed";
  const completed = !statusError && current?.status === "completed";
  const viewingResult = Boolean(ragId && current);

  const chosen = scopes.find((option) => option.key === scope) ?? null;
  const targetIds = chosen ? chosen.documentIds : data.documents_ids;
  const canAsk =
    !ask.isPending && Boolean(query.trim()) && targetIds.length > 0;
  const submit = () => canAsk && ask.mutate(targetIds);

  const scopePicker = scopes.length > 0 && (
    <div className="space-y-1.5">
      <Label htmlFor="ask-scope">{t("askScope")}</Label>
      <Select
        value={chosen?.key ?? SELECTION}
        onValueChange={(key) => onScope?.(key === SELECTION ? null : key)}
      >
        <SelectTrigger id="ask-scope">
          <SelectValue />
        </SelectTrigger>
        <SelectContent>
          <SelectItem value={SELECTION} disabled={data.number_documents === 0}>
            {t("scopeSelection", { count: data.number_documents })}
          </SelectItem>
          {scopes.map((option) => (
            <SelectItem key={option.key} value={option.key}>
              {option.label}
            </SelectItem>
          ))}
        </SelectContent>
      </Select>
    </div>
  );

  const composer = (
    <div className="space-y-3">
      {scopePicker}
      <Textarea
        rows={viewingResult ? 2 : 3}
        value={query}
        onChange={(e) => setQuery(e.target.value)}
        onKeyDown={(e) => {
          if ((e.metaKey || e.ctrlKey) && e.key === "Enter") submit();
        }}
        placeholder={t("askPlaceholder")}
        aria-label={t("yourQuestion")}
        autoFocus={viewingResult}
      />
      <div className="flex items-center justify-between gap-3">
        <p className="text-xs text-muted-foreground">
          {targetIds.length === 0
            ? t("noDocumentsSelected")
            : t("runsAcross", { count: targetIds.length })}
        </p>
        <Button onClick={submit} disabled={!canAsk}>
          {ask.isPending ? (
            <Spinner className="size-4" />
          ) : (
            <Send className="size-4" />
          )}
          {t("ask")}
        </Button>
      </div>
    </div>
  );

  return (
    <>
      {header?.(data)}
      <div className="grid gap-6 lg:grid-cols-[1fr_18rem]">
        <div className="space-y-6">
          {/*
            Results-first layout: once a question exists we collapse the
            composer into a compact bar showing the current question, so the
            summary and per-document answers are the focal point. The full
            composer only leads on the fresh (no-question) view.
          */}
          {data.number_documents === 0 && !chosen && noSelection}
          {viewingResult ? (
            <Card>
              <CardContent className="py-4">
                {composerOpen ? (
                  <div className="space-y-3">
                    <div className="flex items-center justify-between">
                      <p className="text-sm font-medium text-foreground">
                        {t("askNewQuestion")}
                      </p>
                      <Button
                        variant="ghost"
                        size="sm"
                        className="h-7"
                        onClick={() => setComposerOpen(false)}
                      >
                        {t("cancel")}
                      </Button>
                    </div>
                    {composer}
                  </div>
                ) : (
                  <div>
                    <div className="flex items-start justify-between gap-3">
                      <div className="min-w-0">
                        <p className="text-xs font-medium uppercase tracking-wide text-muted-foreground">
                          {t("question")}
                        </p>
                        <p className="mt-0.5 text-sm font-medium text-foreground">
                          {current?.query || "—"}
                        </p>
                      </div>
                      <Button
                        variant="outline"
                        size="sm"
                        className="shrink-0"
                        onClick={() => {
                          setQuery("");
                          setComposerOpen(true);
                        }}
                      >
                        <Pencil className="size-3.5" /> {t("newQuestion")}
                      </Button>
                    </div>
                    {completed && data.current && (
                      <FollowUpSuggestions
                        current={data.current}
                        answers={answers.data ?? []}
                        onPick={(question) => {
                          setQuery(question);
                          setComposerOpen(true);
                        }}
                      />
                    )}
                  </div>
                )}
              </CardContent>
            </Card>
          ) : (
            <Card>
              <CardHeader className="pb-3">
                <CardTitle className="text-base">{t("yourQuestion")}</CardTitle>
                <CardDescription>{t("yourQuestionHint")}</CardDescription>
              </CardHeader>
              <CardContent>{composer}</CardContent>
            </Card>
          )}

          {ragId && statusError && (
            <StatusErrorState
              error={statusError}
              onRetry={() => void status.refetch()}
              onBack={() => {
                queryClient.invalidateQueries({
                  queryKey: ["rag-context", projectId],
                });
                onOpenRag(undefined);
              }}
            />
          )}

          {viewingResult && processing && (
            <AnalyzingState
              statusDisplay={current!.status_display}
              numDocuments={
                status.data?.num_documents || current!.num_documents || null
              }
            />
          )}

          {viewingResult && failed && (
            <FailedState
              onRetry={() => {
                setQuery(current!.query);
                setComposerOpen(true);
              }}
            />
          )}

          {data && contextError}

          {answers.isError && (
            <LoadError
              title={t("answersFailed")}
              error={answers.error}
              retrying={answers.isFetching}
              onRetry={() => void answers.refetch()}
            />
          )}

          {viewingResult &&
            completed &&
            !answers.isError &&
            (contextEnded ? (
              <RagResult
                context={data}
                answers={answers.data ?? []}
                answersLoading={answers.isLoading}
              />
            ) : (
              !contextError && <Skeleton className="h-64 w-full" />
            ))}

          {!ragId && (
            <EmptyState
              icon={MessagesSquare}
              title={t("askFirstQuestion")}
              description={t("askFirstQuestionBody")}
            />
          )}
        </div>

        <aside>
          <HistoryList
            currentRagId={ragId}
            history={data.history}
            ragHref={ragHref}
            onDelete={setPendingDelete}
          />
        </aside>
      </div>

      <ConfirmDialog
        open={pendingDelete !== null}
        title={t("removeQuestionTitle")}
        description={
          pendingDelete
            ? t("questionWillBeRemoved", { query: pendingDelete.query })
            : ""
        }
        confirmLabel={t("remove")}
        destructive
        loading={remove.isPending}
        onCancel={() => setPendingDelete(null)}
        onConfirm={() => pendingDelete && remove.mutate(pendingDelete.id)}
      />
    </>
  );
}

function AnalyzingState({
  statusDisplay,
  numDocuments,
}: {
  statusDisplay: string;
  /** How many decisions it is asked to; null until the run has counted them. */
  numDocuments: number | null;
}) {
  const t = useT(corpusMessages);
  return (
    <div className="space-y-3">
      <Card className="border-primary/30 bg-primary/5">
        <CardContent className="flex items-center gap-3 py-4">
          <Loader2 className="size-5 shrink-0 animate-spin text-primary-text" />
          <div>
            <p className="text-sm font-medium text-foreground">
              {numDocuments === null
                ? t("analyzingStarted")
                : t("analyzing", { count: numDocuments })}
            </p>
            <p className="text-xs text-muted-foreground">
              {t("analyzingHint", { status: statusDisplay })}
            </p>
          </div>
        </CardContent>
      </Card>
      {/* Placeholders that foreshadow the summary + answers to come. */}
      <Skeleton className="h-40 w-full" />
      {[0, 1, 2].map((i) => (
        <Skeleton key={i} className="h-32 w-full" />
      ))}
    </div>
  );
}

/**
 * The question's status could not be read: deleted (404), offering the way
 * back to the questions, or another failure, with its message and a retry.
 */
function StatusErrorState({
  error,
  onRetry,
  onBack,
}: {
  error: Error;
  onRetry: () => void;
  onBack: () => void;
}) {
  const t = useT(corpusMessages);
  const gone = error instanceof ApiError && error.status === 404;
  return (
    <Card className="border-destructive/40" role="alert">
      <CardContent className="flex items-center justify-between gap-3 py-4">
        <div className="flex items-center gap-3">
          <span className="size-2.5 shrink-0 rounded-full bg-destructive" />
          <div>
            <p className="text-sm font-medium text-foreground">
              {t(gone ? "questionGone" : "statusFailed")}
            </p>
            <p className="text-xs text-destructive-text">
              {gone
                ? t("questionGoneBody")
                : errorMessage(error, t("unexpectedError"))}
            </p>
          </div>
        </div>
        {gone ? (
          <Button variant="outline" size="sm" onClick={onBack}>
            {t("backToQuestions")}
          </Button>
        ) : (
          <Button variant="outline" size="sm" onClick={onRetry}>
            <RotateCcw className="size-3.5" /> {t("retry")}
          </Button>
        )}
      </CardContent>
    </Card>
  );
}

function FailedState({ onRetry }: { onRetry: () => void }) {
  const t = useT(corpusMessages);
  return (
    <Card className="border-destructive/40">
      <CardContent className="flex items-center justify-between gap-3 py-4">
        <div className="flex items-center gap-3">
          <span className="size-2.5 shrink-0 rounded-full bg-destructive" />
          <div>
            <p className="text-sm font-medium text-foreground">
              {t("runFailed")}
            </p>
            <p className="text-xs text-destructive-text">
              {t("runFailedBody")}
            </p>
          </div>
        </div>
        <Button variant="outline" size="sm" onClick={onRetry}>
          <RotateCcw className="size-3.5" /> {t("retry")}
        </Button>
      </CardContent>
    </Card>
  );
}

function HistoryList({
  currentRagId,
  history,
  ragHref,
  onDelete,
}: {
  currentRagId: string | undefined;
  history: RagHistoryEntry[];
  ragHref: (id: number) => string;
  onDelete: (entry: RagHistoryEntry) => void;
}) {
  const t = useT(corpusMessages);
  return (
    <Card>
      <CardHeader className="pb-3">
        <CardTitle className="text-base">{t("previousQuestions")}</CardTitle>
      </CardHeader>
      <CardContent>
        {history.length === 0 ? (
          <p className="py-2 text-sm text-muted-foreground">
            {t("noPreviousQuestions")}
          </p>
        ) : (
          <ul className="space-y-1.5">
            {history.map((entry) => {
              const active = String(entry.id) === currentRagId;
              return (
                <li
                  key={entry.id}
                  className={cn(
                    "group flex items-start gap-1 rounded-lg border p-2 transition-colors",
                    active ? "border-primary bg-primary/5" : "hover:bg-accent",
                  )}
                >
                  <Link to={ragHref(entry.id)} className="min-w-0 flex-1">
                    <p className="truncate text-sm font-medium text-foreground">
                      {entry.query}
                    </p>
                    <p className="text-xs text-muted-foreground">
                      {entry.status_display} · {formatDate(entry.created_at)}
                    </p>
                  </Link>
                  {entry.can_delete && (
                    <button
                      type="button"
                      onClick={() => onDelete(entry)}
                      aria-label={t("removeNamed", { name: entry.query })}
                      className="rounded p-1 text-muted-foreground transition-opacity hover:text-destructive-text focus-visible:opacity-100 group-focus-within:opacity-100 group-hover:opacity-100 [@media(hover:hover)]:opacity-0"
                    >
                      <Trash2 className="size-3.5" />
                    </button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </CardContent>
    </Card>
  );
}

function AskSkeleton() {
  return (
    <>
      <div className="grid gap-6 lg:grid-cols-[1fr_18rem]">
        <div className="space-y-6">
          <Skeleton className="h-40 w-full" />
          <Skeleton className="h-64 w-full" />
        </div>
        <Skeleton className="h-64 w-full" />
      </div>
    </>
  );
}
