import {
  ArrowLeft,
  Check,
  ChevronDown,
  ChevronUp,
  Copy,
  ExternalLink,
  FileText,
  Languages,
  ScanText,
  Search,
  SearchX,
  X,
} from "lucide-react";
import {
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
} from "react-router-dom";

import {
  decisionCredit,
  ECHR_SOURCE,
  HUDOC_URL,
  openedFromApp,
  parseDecisionPath,
  useDecision,
  type Decision,
} from "@/api/research";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { EmptyState } from "@/components/ui/empty-state";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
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
import { decisionReference } from "@/lib/research-memo";
import { scrollToElement } from "@/lib/scroll";
import {
  bestQuoteQuery,
  findMatches,
  foldText,
  segmentText,
} from "@/lib/text-search";
import { cn } from "@/lib/utils";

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
        className="-ml-2 h-7 print:hidden"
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
      className="-ml-2 h-7 print:hidden"
    >
      <Link to="/research/">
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
    <Button variant="outline" size="sm" onClick={copy}>
      {copied ? (
        <Check className="text-success" aria-hidden />
      ) : (
        <Copy aria-hidden />
      )}
      Copy citation
    </Button>
  );
}

function DecisionHeader({ decision }: { decision: Decision }) {
  const labels = memoLabels(decision.language);
  const levelName =
    COURT_LEVEL_NAMES[decision.level as keyof typeof COURT_LEVEL_NAMES];
  const heading = decision.citation || decision.title || decision.record_key;
  return (
    <header className="mb-4 space-y-3">
      <BackButton />
      <div className="flex flex-wrap items-center gap-2">
        {levelName && <Badge variant="default">{levelName}</Badge>}
        {decision.canton && decision.canton !== "CH" && (
          <Badge variant="outline" className="font-mono">
            {decision.canton}
          </Badge>
        )}
        {decision.language && (
          <Badge variant="secondary" title={LANGUAGE_NAMES[decision.language]}>
            {decision.language.toUpperCase()}
          </Badge>
        )}
      </div>
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight text-foreground">
          {heading}
        </h1>
        <p className="text-sm text-muted-foreground">
          {[decision.court, formatMemoDate(decision.decision_date, labels)]
            .filter(Boolean)
            .join(" · ")}
        </p>
        {decision.title && decision.title !== heading && (
          <p
            className="text-sm text-foreground/90"
            lang={decision.language || undefined}
          >
            {decision.title}
          </p>
        )}
        <DecisionCredit decision={decision} />
      </div>
      <ProvenanceNotes decision={decision} />
      <div className="flex flex-wrap items-center gap-2 print:hidden">
        <CopyCitationButton decision={decision} />
        {decision.url && (
          <Button asChild variant="outline" size="sm">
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

/** Warnings about the text itself: OCR of a scan, unofficial translation. */
function ProvenanceNotes({ decision }: { decision: Decision }) {
  if (!decision.ocr && !decision.unofficial_translation) return null;
  return (
    <div className="space-y-2">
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
  const segments = useMemo(
    () => segmentText(decision.text, matches),
    [decision.text, matches],
  );
  // The current match is tied to the match list it indexes, so a new search
  // starts at its first match without an extra render.
  const [cursor, setCursor] = useState({ matches, index: 0 });
  const current = cursor.matches === matches ? cursor.index : 0;

  // Long decisions render thousands of nodes: build them only when the
  // matches or the current match change, not on every keystroke.
  const body = useMemo(
    () =>
      segments.map((segment, index) =>
        segment.type === "text" ? (
          <span key={index}>{segment.value}</span>
        ) : (
          // `.legal-prose mark` gives every match its highlight colour; the
          // current one is set apart with the primary colour and a ring.
          <mark
            key={index}
            data-match={segment.index}
            aria-current={segment.index === current ? "true" : undefined}
            className={cn(
              "rounded-sm px-0.5",
              segment.index === current &&
                "!bg-primary/25 ring-2 ring-primary/60",
            )}
          >
            {segment.value}
          </mark>
        ),
      ),
    [segments, current],
  );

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
      <div className="sticky top-16 z-20 -mx-4 mb-4 border-b bg-background/95 px-4 py-3 backdrop-blur lg:-mx-8 lg:px-8 print:hidden">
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
              "min-w-[6.5rem] text-xs tabular-nums",
              searching && matches.length === 0
                ? "text-destructive"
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
              className="size-8"
              onClick={() => step(-1)}
              disabled={matches.length === 0}
              aria-label="Previous match"
            >
              <ChevronUp className="size-4" />
            </Button>
            <Button
              variant="outline"
              size="icon"
              className="size-8"
              onClick={() => step(1)}
              disabled={matches.length === 0}
              aria-label="Next match"
            >
              <ChevronDown className="size-4" />
            </Button>
          </div>
        </div>
      </div>

      <Card>
        <CardContent className="p-5 sm:p-8">
          <article
            ref={articleRef}
            lang={decision.language || undefined}
            className="legal-prose whitespace-pre-wrap break-words"
          >
            {body}
          </article>
        </CardContent>
      </Card>
    </>
  );
}

/** `/decision/:source/*` — the full text of any case-law decision. */
export function DecisionPage() {
  const location = useLocation();
  // Read from the raw path and decode each segment exactly once: the router's
  // own splat decoding would turn a literal "%2F" in a record key into "/".
  const parsed = parseDecisionPath(location.pathname);
  const source = parsed?.source ?? "";
  const recordKey = parsed?.recordKey ?? "";
  const [searchParams, setSearchParams] = useSearchParams();
  const decision = useDecision(source, recordKey);

  useScrollReset(`${source}/${recordKey}`);
  useDocumentTitle(
    decision.data ? decision.data.citation || decision.data.title : null,
  );

  // Keep `?q=` in sync (without new history entries) so a reload or a shared
  // link shows the same highlights.
  const syncQuery = (value: string) => {
    const next = new URLSearchParams(searchParams);
    if (value.trim()) next.set("q", value);
    else next.delete("q");
    setSearchParams(next, { replace: true, state: location.state });
  };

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

  return (
    <>
      <DecisionHeader decision={data} />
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
                <a href={data.url} target="_blank" rel="noopener noreferrer">
                  <ExternalLink aria-hidden /> Original
                </a>
              </Button>
            ) : undefined
          }
        />
      )}
    </>
  );
}
