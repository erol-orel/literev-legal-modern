import {
  AlertTriangle,
  ArrowLeft,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  ExternalLink,
  FileText,
  Gavel,
  Landmark,
  Languages,
  MessageSquarePlus,
  ScanText,
  Search,
  SearchX,
  X,
} from "lucide-react";
import {
  useCallback,
  useDeferredValue,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type KeyboardEvent,
} from "react";
import {
  Link,
  useLocation,
  useNavigate,
  useSearchParams,
} from "react-router";

import {
  CITED_BY_MAX_PAGE,
  useCitedBy,
  useDecisionHistory,
  type AppealOutcome,
  type SectionKey,
  type SubsequentDecision,
} from "@/api/decisions";
import {
  DECISION_LINK_STATE,
  decisionCredit,
  decisionPath,
  ECHR_SOURCE,
  HUDOC_URL,
  openedFromApp,
  parseDecisionPath,
  useDecision,
  type Decision,
} from "@/api/research";
import { CitedByPanel } from "@/components/decision/cited-by-panel";
import { OutcomeBadge } from "@/components/decision/outcome-badge";
import { PageTransition } from "@/components/layout/page-transition";
import { DecisionTextBody } from "@/components/decision/decision-text-body";
import { SectionNav } from "@/components/decision/section-nav";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { useDocumentTitle } from "@/hooks/use-document-title";
import { useScrollReset } from "@/hooks/use-scroll-reset";
import { useToast } from "@/hooks/use-toast";
import { ApiError } from "@/lib/api-client";
import { errorMessage, isSessionError } from "@/lib/errors";
import {
  COURT_LEVEL_NAMES,
  formatMemoDate,
  LANGUAGE_NAMES,
  memoLabels,
} from "@/lib/research-labels";
import { textMarkers } from "@/lib/decision-text";
import { QUESTION_MAX_LENGTH } from "@/lib/question";
import { routes } from "@/lib/routes";
import { decisionReference, practiceLevel } from "@/lib/research-memo";
import { scrollToElement } from "@/lib/scroll";
import { bestQuoteQuery, findMatches, foldText } from "@/lib/text-search";
import { cn, formatDate, formatNumber } from "@/lib/utils";

const STRINGS = {
  research: "Research from this decision",
  textTab: "Text",
  citedByTab: "Cited by",
  toCheck: ", with passages to check",
  historyNote:
    "Read from the ruling's operative part. Open it before relying on this decision.",
  historyRuling: (court: string, citation: string, date: string | null) =>
    [court, citation, date ? formatDate(date) : ""].filter(Boolean).join(", "),
};

/** Subsequent history: what a ruling on an appeal did to this decision. */
const APPEAL_HISTORY: Record<
  AppealOutcome,
  { title: string; variant: "destructive" | "warning" | "info" }
> = {
  set_aside: { title: "Set aside on appeal", variant: "destructive" },
  partly_set_aside: {
    title: "Partly set aside on appeal",
    variant: "warning",
  },
  dismissed: { title: "Appeal dismissed", variant: "info" },
};

/** Longest title carried into the research composer. */
const PREFILL_TITLE_CHARS = 300;

/**
 * The research composer, prefilled with the decision's reference and title
 * and an empty line for the question.
 */
function researchFromDecision(decision: Decision): string {
  const reference = decisionReference(decision, memoLabels(decision.language));
  const title =
    decision.title && decision.title !== decision.citation
      ? decision.title.slice(0, PREFILL_TITLE_CHARS)
      : "";
  const question = `${[reference, title].filter(Boolean).join(" — ")}\n\n`;
  return `${routes.research}?${new URLSearchParams({
    q: question.slice(0, QUESTION_MAX_LENGTH),
  }).toString()}`;
}

/** The `?page=` of the « Cited by » tab, 1 when missing or out of range. */
function citedByPage(value: string | null): number {
  const page = Number(value);
  return Number.isInteger(page) && page >= 1 && page <= CITED_BY_MAX_PAGE
    ? page
    : 1;
}

function BackButton() {
  const location = useLocation();
  const navigate = useNavigate();
  // Opened from a link in the app: go back to where the lawyer was (the memo,
  // scrolled where they left it). The flag travels in the router state,
  // which survives the `?q=` updates of find-in-text. Opened directly (a
  // bookmark, a new tab): go to the research page instead of leaving the app.
  if (openedFromApp(location.state)) {
    return (
      <Button
        variant="ghost"
        size="sm"
        className="-ml-2.5 h-7 text-muted-foreground hover:text-foreground print:hidden"
        onClick={() => navigate(-1)}
      >
        <ArrowLeft className="size-4" aria-hidden /> Back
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
      <Link to={routes.research}>
        <ArrowLeft className="size-4" aria-hidden /> Research
      </Link>
    </Button>
  );
}

function CopyCitationButton({ decision }: { decision: Decision }) {
  const { toast } = useToast();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(
        decisionReference(decision, memoLabels(decision.language)),
      );
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
      toast({ variant: "success", title: "Citation copied" });
    } catch {
      toast({
        variant: "destructive",
        title: "Copy failed",
        description: "The clipboard is unavailable in this browser.",
      });
    }
  };
  return (
    <Button
      variant="ghost"
      size="sm"
      className="text-muted-foreground hover:text-foreground"
      onClick={copy}
    >
      {copied ? (
        <Check className="text-success" aria-hidden />
      ) : (
        <Copy aria-hidden />
      )}
      Copy citation
    </Button>
  );
}

function DecisionHeader({
  decision,
  rulings,
}: {
  decision: Decision;
  rulings: SubsequentDecision[];
}) {
  const labels = memoLabels(decision.language);
  const levelName =
    COURT_LEVEL_NAMES[decision.level as keyof typeof COURT_LEVEL_NAMES];
  const heading = decision.citation || decision.title || decision.record_key;
  const meta = [decision.court, formatMemoDate(decision.decision_date, labels)]
    .filter(Boolean)
    .join(" · ");
  return (
    <header className="mb-6 space-y-5">
      <BackButton />
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          {levelName && (
            <Badge
              variant={practiceLevel(decision.level) ? "secondary" : "default"}
            >
              {levelName}
            </Badge>
          )}
          {decision.canton && decision.canton !== "CH" && (
            <Badge variant="outline" className="font-mono">
              {decision.canton}
            </Badge>
          )}
          {decision.language && (
            <Badge
              variant="secondary"
              title={LANGUAGE_NAMES[decision.language]}
            >
              {decision.language.toUpperCase()}
            </Badge>
          )}
          <OutcomeBadge
            outcome={decision.outcome}
            language={decision.language}
          />
          {meta && (
            <span className="text-sm text-muted-foreground">{meta}</span>
          )}
        </div>
        <h1 className="font-serif text-[1.65rem] font-semibold leading-tight tracking-tight text-balance text-foreground sm:text-[2rem]">
          {heading}
        </h1>
        {decision.title && decision.title !== heading && (
          <p
            className="max-w-3xl text-pretty text-foreground/85"
            lang={decision.language || undefined}
          >
            {decision.title}
          </p>
        )}
        <DecisionCredit decision={decision} />
      </div>
      <SubsequentHistory rulings={rulings} />
      <ProvenanceNotes decision={decision} />
      <div
        className="flex flex-wrap items-center gap-0.5 rounded-xl border bg-card/70 p-1.5 shadow-xs backdrop-blur print:hidden"
        role="toolbar"
        aria-label="Decision actions"
      >
        <CopyCitationButton decision={decision} />
        <Button
          asChild
          variant="ghost"
          size="sm"
          className="text-muted-foreground hover:text-foreground"
        >
          <Link to={researchFromDecision(decision)}>
            <MessageSquarePlus aria-hidden /> {STRINGS.research}
          </Link>
        </Button>
        {decision.url && (
          <Button
            asChild
            variant="ghost"
            size="sm"
            className="text-muted-foreground hover:text-foreground"
          >
            <a href={decision.url} target="_blank" rel="noopener noreferrer">
              <ExternalLink aria-hidden /> Original
              <span className="sr-only"> (opens in a new tab)</span>
            </a>
          </Button>
        )}
      </div>
    </header>
  );
}

/**
 * The attribution the source requires wherever its text is reproduced
 * (« © ECHR-CEDH » for the European Court, with a link to HUDOC).
 */
function DecisionCredit({ decision }: { decision: Decision }) {
  const credit = decisionCredit(decision);
  if (!credit) return null;
  return (
    <p className="text-xs text-muted-foreground" data-testid="decision-credit">
      {credit}
      {decision.source === ECHR_SOURCE && (
        <>
          {" · "}
          <a
            href={HUDOC_URL}
            target="_blank"
            rel="noopener noreferrer"
            className="underline underline-offset-2 hover:text-foreground"
          >
            HUDOC
            <span className="sr-only"> (opens in a new tab)</span>
          </a>
        </>
      )}
    </p>
  );
}

/**
 * The rulings on appeals against this decision, oldest first: each says
 * what it did to the decision, with its operative words and a link to it.
 */
function SubsequentHistory({ rulings }: { rulings: SubsequentDecision[] }) {
  if (!rulings.length) return null;
  return (
    <div className="space-y-2" data-testid="subsequent-history">
      {rulings.map((ruling) => {
        const { title, variant } = APPEAL_HISTORY[ruling.outcome];
        return (
          <Alert key={`${ruling.source}/${ruling.record_key}`} variant={variant}>
            <Gavel aria-hidden />
            <AlertTitle>{title}</AlertTitle>
            <AlertDescription className="space-y-1">
              <p>
                <Link
                  to={decisionPath(ruling.source, ruling.record_key)}
                  state={DECISION_LINK_STATE}
                  className="font-medium text-primary-text hover:underline"
                >
                  {STRINGS.historyRuling(
                    ruling.court,
                    ruling.citation,
                    ruling.decision_date,
                  )}
                </Link>
              </p>
              {ruling.passage && (
                <p>
                  <q lang={ruling.language || undefined} className="font-serif">
                    {ruling.passage}
                  </q>
                </p>
              )}
              <p className="text-xs text-muted-foreground">
                {STRINGS.historyNote}
              </p>
            </AlertDescription>
          </Alert>
        );
      })}
    </div>
  );
}

/** Warnings about the text itself: OCR of a scan, unofficial translation. */
/** What a decision of a body that is not a court is, and how to cite it. */
const PRACTICE_NOTES = {
  administrative: {
    title: "Administrative practice, not case law",
    text: "Decided by a government or an administrative authority, not by a court. Cite it as administrative practice, not as case law.",
  },
  arbitration: {
    title: "Arbitral award, not a state court",
    text: "Decided by a private arbitral tribunal, not by a state court. Cite it as an award, not as case law.",
  },
};

function ProvenanceNotes({ decision }: { decision: Decision }) {
  const practice = practiceLevel(decision.level);
  if (!decision.ocr && !decision.unofficial_translation && !practice) {
    return null;
  }
  return (
    <div className="space-y-2">
      {practice && (
        <Alert variant="info" data-testid="decision-practice">
          <Landmark aria-hidden />
          <AlertTitle>{PRACTICE_NOTES[practice].title}</AlertTitle>
          <AlertDescription>{PRACTICE_NOTES[practice].text}</AlertDescription>
        </Alert>
      )}
      {decision.ocr && (
        <Alert variant="warning">
          <ScanText aria-hidden />
          <AlertTitle>Text from a scanned document</AlertTitle>
          <AlertDescription>
            This text was produced by OCR (optical character recognition) of a
            scanned document and may contain errors. Check quotes against the
            original before relying on them.
          </AlertDescription>
        </Alert>
      )}
      {decision.unofficial_translation && (
        <Alert variant="info">
          <Languages aria-hidden />
          <AlertTitle>Unofficial translation</AlertTitle>
          <AlertDescription>
            This translation was not made by the Court; only the official
            language versions are authentic.
          </AlertDescription>
        </Alert>
      )}
    </div>
  );
}

/**
 * The full text with find-in-text: accent- and case-insensitive, all matches
 * highlighted, Enter / Shift+Enter to step through them. `initialQuery` (a
 * quote from the memo) is highlighted and scrolled to on arrival.
 */
function DecisionText({
  decision,
  initialQuery,
  onQueryChange,
}: {
  decision: Decision;
  initialQuery: string;
  onQueryChange: (query: string) => void;
}) {
  const inputId = useId();
  const statusId = useId();
  const articleRef = useRef<HTMLElement>(null);
  const folded = useMemo(() => foldText(decision.text), [decision.text]);
  const [query, setQuery] = useState(() =>
    bestQuoteQuery(folded, initialQuery),
  );
  const deferredQuery = useDeferredValue(query);
  const matches = useMemo(
    () => findMatches(folded, deferredQuery),
    [folded, deferredQuery],
  );
  // Links to the cited decisions and statutes, and the section anchors.
  const markers = useMemo(
    () => textMarkers(decision.text, decision.links, decision.sections),
    [decision.text, decision.links, decision.sections],
  );
  const anchorPrefix = useId();
  const anchorId = useCallback(
    (key: SectionKey) => `${anchorPrefix}section-${key}`,
    [anchorPrefix],
  );
  // The current match is tied to the match list it indexes, so a new search
  // starts at its first match without an extra render.
  const [cursor, setCursor] = useState({ matches, index: 0 });
  const current = cursor.matches === matches ? cursor.index : 0;

  useEffect(() => {
    if (matches.length === 0) return;
    const mark = articleRef.current?.querySelector(`[data-match="${current}"]`);
    scrollToElement(mark ?? null, "center");
  }, [current, matches]);

  const step = (delta: number) => {
    if (matches.length === 0) return;
    setCursor({
      matches,
      index: (current + delta + matches.length) % matches.length,
    });
  };

  const update = (value: string) => {
    setQuery(value);
    onQueryChange(value);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === "Enter") {
      event.preventDefault();
      step(event.shiftKey ? -1 : 1);
    } else if (event.key === "Escape" && query) {
      event.preventDefault();
      update("");
    }
  };

  const searching = deferredQuery.trim().length >= 2;
  const status = !searching
    ? "Type at least two characters"
    : matches.length === 0
    ? "No matches"
    : `${current + 1} of ${matches.length}${matches.length >= 1000 ? "+" : ""}`;

  return (
    <>
      <div className="sticky top-[4.25rem] z-20 mb-4 rounded-xl border bg-background/85 p-2 shadow-soft backdrop-blur-xl backdrop-saturate-150 sm:p-2.5 print:hidden">
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor={inputId} className="sr-only">
            Find in text
          </label>
          <div className="relative min-w-0 flex-1">
            <Search
              className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground"
              aria-hidden
            />
            <Input
              id={inputId}
              type="text"
              value={query}
              onChange={(event) => update(event.target.value)}
              onKeyDown={onKeyDown}
              placeholder="Find in text (accents and case ignored)"
              aria-describedby={statusId}
              className="pl-8 pr-8"
              autoComplete="off"
              spellCheck={false}
            />
            {query && (
              <button
                type="button"
                onClick={() => update("")}
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-muted-foreground hover:text-foreground"
                aria-label="Clear search"
              >
                <X className="size-4" />
              </button>
            )}
          </div>
          <span
            id={statusId}
            className={cn(
              "text-xs tabular-nums empty:hidden sm:min-w-26",
              searching && matches.length === 0
                ? "text-destructive-text"
                : "text-muted-foreground",
            )}
            aria-live="polite"
          >
            {query ? status : ""}
          </span>
          <div className="flex items-center gap-1">
            <Button
              variant="outline"
              size="icon"
              className="size-9"
              onClick={() => step(-1)}
              disabled={matches.length === 0}
              aria-label="Previous match"
            >
              <ChevronUp className="size-4" />
            </Button>
            <Button
              variant="outline"
              size="icon"
              className="size-9"
              onClick={() => step(1)}
              disabled={matches.length === 0}
              aria-label="Next match"
            >
              <ChevronDown className="size-4" />
            </Button>
          </div>
        </div>
        {decision.sections && (
          <div className="mt-2 px-1">
            <SectionNav
              sections={decision.sections}
              language={decision.language}
              onJump={(key) => {
                const anchor = document.getElementById(anchorId(key));
                scrollToElement(anchor);
                anchor?.focus({ preventScroll: true });
              }}
            />
          </div>
        )}
      </div>

      <Card className="print:border-0 print:shadow-none">
        <CardContent className="p-5 sm:px-10 sm:py-9 print:p-0">
          <article
            ref={articleRef}
            lang={decision.language || undefined}
            className="legal-prose whitespace-pre-wrap wrap-break-word"
          >
            <DecisionTextBody
              text={decision.text}
              matches={matches}
              current={current}
              links={markers.links}
              anchors={markers.anchors}
              language={decision.language}
              anchorId={anchorId}
            />
          </article>
        </CardContent>
      </Card>
    </>
  );
}

/** `/decision/:source/*` — the full text of any case-law decision. */
export function DecisionPage() {
  return (
    <PageTransition>
      <div className="mx-auto max-w-4xl">
        <DecisionView />
      </div>
    </PageTransition>
  );
}

function DecisionView() {
  const location = useLocation();
  // Read from the raw path and decode each segment exactly once: the router's
  // own splat decoding would turn a literal "%2F" in a record key into "/".
  const parsed = parseDecisionPath(location.pathname);
  const source = parsed?.source ?? "";
  const recordKey = parsed?.recordKey ?? "";
  const [searchParams, setSearchParams] = useSearchParams();
  const decision = useDecision(source, recordKey);
  const view = searchParams.get("view") === "cited-by" ? "cited-by" : "text";
  const citedPage = citedByPage(searchParams.get("page"));
  // A count and the appeal rulings, with the decision; the citing
  // decisions themselves only once their tab is open.
  const history = useDecisionHistory(source, recordKey, Boolean(decision.data));
  const citedBy = useCitedBy(
    source,
    recordKey,
    citedPage,
    Boolean(decision.data) && view === "cited-by",
  );

  useScrollReset(`${source}/${recordKey}`);
  useDocumentTitle(
    decision.data ? decision.data.citation || decision.data.title : null,
  );

  // Keep `?q=` (find in text), `?view=` and `?page=` (« Cited by ») in sync,
  // without new history entries, so a reload, a shared link or coming back
  // from a citing decision shows the same thing.
  const updateParams = (update: (next: URLSearchParams) => void) => {
    const next = new URLSearchParams(searchParams);
    update(next);
    setSearchParams(next, { replace: true, state: location.state });
  };
  const syncQuery = (value: string) =>
    updateParams((next) => {
      if (value.trim()) next.set("q", value);
      else next.delete("q");
    });
  const setView = (value: string) =>
    updateParams((next) => {
      if (value === "cited-by") next.set("view", value);
      else next.delete("view");
    });
  const setCitedPage = (page: number) =>
    updateParams((next) => {
      if (page > 1) next.set("page", String(page));
      else next.delete("page");
    });

  if (!source || !recordKey) {
    return (
      <>
        <BackButton />
        <EmptyState
          icon={SearchX}
          title="Invalid link"
          description="A decision link needs a source and a record key."
          className="mt-4"
        />
      </>
    );
  }

  if (decision.isLoading) {
    return (
      <div aria-busy="true" aria-label="Loading decision">
        <div className="mb-4 space-y-3">
          <Skeleton className="h-7 w-20" />
          <Skeleton className="h-5 w-40" />
          <Skeleton className="h-8 w-2/3" />
          <Skeleton className="h-4 w-1/3" />
        </div>
        <Skeleton className="mb-4 h-10 w-full" />
        <Card>
          <CardContent className="space-y-3 p-5 sm:p-8">
            {Array.from({ length: 12 }, (_, row) => (
              <Skeleton
                key={row}
                className={cn("h-4", row % 4 === 3 ? "w-2/3" : "w-full")}
              />
            ))}
          </CardContent>
        </Card>
      </div>
    );
  }

  if (decision.isError || !decision.data) {
    const notFound =
      decision.error instanceof ApiError && decision.error.status === 404;
    if (isSessionError(decision.error)) {
      return (
        <p className="py-10 text-center text-sm text-muted-foreground">
          Your session has expired. Redirecting to the login page…
        </p>
      );
    }
    return (
      <>
        <BackButton />
        {notFound ? (
          <EmptyState
            icon={SearchX}
            title="Decision not found"
            description="This decision is not in the case-law index (it may not have been imported yet)."
            className="mt-4"
          />
        ) : (
          <Alert variant="destructive" className="mt-4">
            <AlertTitle>Could not load the decision</AlertTitle>
            <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
              <span>
                {errorMessage(
                  decision.error,
                  "The decision could not be loaded.",
                )}
              </span>
              <Button
                variant="outline"
                size="sm"
                onClick={() => decision.refetch()}
              >
                Retry
              </Button>
            </AlertDescription>
          </Alert>
        )}
      </>
    );
  }

  const data = decision.data;
  const signals = citedBy.data?.signals.length ?? 0;
  const citedTotal = citedBy.data?.total ?? history.data?.cited_by_total;

  return (
    <>
      <DecisionHeader
        decision={data}
        rulings={history.data?.subsequent_history ?? []}
      />
      <Tabs value={view} onValueChange={setView}>
        <TabsList className="print:hidden">
          <TabsTrigger value="text">{STRINGS.textTab}</TabsTrigger>
          <TabsTrigger value="cited-by">
            {STRINGS.citedByTab}
            {citedTotal !== undefined && ` (${formatNumber(citedTotal)})`}
            {signals > 0 && (
              <>
                <span className="sr-only">{STRINGS.toCheck}</span>
                <AlertTriangle className="size-3.5 text-warning" aria-hidden />
              </>
            )}
          </TabsTrigger>
        </TabsList>
        {/* Kept mounted so the search and the scroll survive a tab switch. */}
        <TabsContent
          value="text"
          forceMount
          className="data-[state=inactive]:hidden"
        >
          {data.text.trim() ? (
            <DecisionText
              key={`${source}/${recordKey}`}
              decision={data}
              initialQuery={searchParams.get("q") ?? ""}
              onQueryChange={syncQuery}
            />
          ) : (
            <EmptyState
              icon={FileText}
              title="No text available"
              description={
                data.url
                  ? "The full text of this decision is not indexed. Open the original instead."
                  : "The full text of this decision is not indexed."
              }
              action={
                data.url ? (
                  <Button asChild variant="outline">
                    <a
                      href={data.url}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      <ExternalLink aria-hidden /> Original
                    </a>
                  </Button>
                ) : undefined
              }
            />
          )}
        </TabsContent>
        <TabsContent value="cited-by">
          <CitedByPanel query={citedBy} onPageChange={setCitedPage} />
        </TabsContent>
      </Tabs>
    </>
  );
}
