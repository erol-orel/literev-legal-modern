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
import type { TextKey } from "@/i18n/catalog";
import { languageName } from "@/i18n/format";
import { decisionMessages } from "@/i18n/messages/decision";
import { useT } from "@/i18n/use-t";
import { ApiError } from "@/lib/api-client";
import { errorMessage, isSessionError } from "@/lib/errors";
import { formatMemoDate, memoLabels } from "@/lib/research-labels";
import { textMarkers } from "@/lib/decision-text";
import { QUESTION_MAX_LENGTH } from "@/lib/question";
import { routes } from "@/lib/routes";
import { decisionReference, practiceLevel } from "@/lib/research-memo";
import { scrollToElement } from "@/lib/scroll";
import { bestQuoteQuery, findMatches, foldText } from "@/lib/text-search";
import { cn, formatDate, formatNumber } from "@/lib/utils";

type DecisionKey = TextKey<typeof decisionMessages>;

function historyRuling(
  court: string,
  citation: string,
  date: string | null,
): string {
  return [court, citation, date ? formatDate(date) : ""]
    .filter(Boolean)
    .join(", ");
}

/** The court level of a decision, as its badge names it. */
const LEVEL_NAMES: Partial<Record<string, DecisionKey>> = {
  federal: "levelFederal",
  cantonal: "levelCantonal",
  international: "levelInternational",
  administrative: "levelAdministrative",
  arbitration: "levelArbitration",
};

/** Subsequent history: what a ruling on an appeal did to this decision. */
const APPEAL_HISTORY: Record<
  AppealOutcome,
  { title: DecisionKey; variant: "destructive" | "warning" | "info" }
> = {
  set_aside: { title: "setAsideOnAppeal", variant: "destructive" },
  partly_set_aside: {
    title: "partlySetAsideOnAppeal",
    variant: "warning",
  },
  dismissed: { title: "appealDismissed", variant: "info" },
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
  return routes.newDossier(question.slice(0, QUESTION_MAX_LENGTH));
}

/** The `?page=` of the « Cited by » tab, 1 when missing or out of range. */
function citedByPage(value: string | null): number {
  const page = Number(value);
  return Number.isInteger(page) && page >= 1 && page <= CITED_BY_MAX_PAGE
    ? page
    : 1;
}

function BackButton() {
  const t = useT(decisionMessages);
  const location = useLocation();
  const navigate = useNavigate();
  // Opened from a link in the app: go back to where the lawyer was (the memo,
  // scrolled where they left it). The flag travels in the router state,
  // which survives the `?q=` updates of find-in-text. Opened directly (a
  // bookmark, a new tab): go to the dossier list instead of leaving the app.
  if (openedFromApp(location.state)) {
    return (
      <Button
        variant="ghost"
        size="sm"
        className="-ml-2.5 h-7 text-muted-foreground hover:text-foreground print:hidden"
        onClick={() => navigate(-1)}
      >
        <ArrowLeft className="size-4" aria-hidden /> {t("back")}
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
      <Link to={routes.dossiers}>
        <ArrowLeft className="size-4" aria-hidden /> {t("backToDossiers")}
      </Link>
    </Button>
  );
}

function CopyCitationButton({ decision }: { decision: Decision }) {
  const t = useT(decisionMessages);
  const { toast } = useToast();
  const [copied, setCopied] = useState(false);
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(
        decisionReference(decision, memoLabels(decision.language)),
      );
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
      toast({ variant: "success", title: t("citationCopied") });
    } catch {
      toast({
        variant: "destructive",
        title: t("copyFailed"),
        description: t("clipboardUnavailable"),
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
      {t("copyCitation")}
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
  const t = useT(decisionMessages);
  const labels = memoLabels(decision.language);
  const levelKey = LEVEL_NAMES[decision.level];
  const levelName = levelKey ? t(levelKey) : "";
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
              title={languageName(decision.language, { capitalized: true })}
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
        <h1
          title={heading}
          className="line-clamp-3 font-serif text-[1.65rem] font-semibold leading-tight tracking-tight text-balance text-foreground sm:text-[2rem] print:line-clamp-none"
        >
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
        aria-label={t("decisionActions")}
      >
        <CopyCitationButton decision={decision} />
        <Button
          asChild
          variant="ghost"
          size="sm"
          className="text-muted-foreground hover:text-foreground"
        >
          <Link to={researchFromDecision(decision)}>
            <MessageSquarePlus aria-hidden /> {t("researchFromDecision")}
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
              <ExternalLink aria-hidden /> {t("original")}
              <span className="sr-only">{t("newTab")}</span>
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
  const t = useT(decisionMessages);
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
            <span className="sr-only">{t("newTab")}</span>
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
  const t = useT(decisionMessages);
  if (!rulings.length) return null;
  return (
    <div className="space-y-2" data-testid="subsequent-history">
      {rulings.map((ruling) => {
        const { title, variant } = APPEAL_HISTORY[ruling.outcome];
        return (
          <Alert key={`${ruling.source}/${ruling.record_key}`} variant={variant}>
            <Gavel aria-hidden />
            <AlertTitle>{t(title)}</AlertTitle>
            <AlertDescription className="space-y-1">
              <p>
                <Link
                  to={decisionPath(ruling.source, ruling.record_key)}
                  state={DECISION_LINK_STATE}
                  className="font-medium text-primary-text hover:underline"
                >
                  {historyRuling(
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
                {t("historyNote")}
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
const PRACTICE_NOTES: Record<
  "administrative" | "arbitration",
  { title: DecisionKey; text: DecisionKey }
> = {
  administrative: {
    title: "administrativeTitle",
    text: "administrativeText",
  },
  arbitration: { title: "arbitrationTitle", text: "arbitrationText" },
};

function ProvenanceNotes({ decision }: { decision: Decision }) {
  const t = useT(decisionMessages);
  const practice = practiceLevel(decision.level);
  if (!decision.ocr && !decision.unofficial_translation && !practice) {
    return null;
  }
  return (
    <div className="space-y-2">
      {practice && (
        <Alert variant="info" data-testid="decision-practice">
          <Landmark aria-hidden />
          <AlertTitle>{t(PRACTICE_NOTES[practice].title)}</AlertTitle>
          <AlertDescription>{t(PRACTICE_NOTES[practice].text)}</AlertDescription>
        </Alert>
      )}
      {decision.ocr && (
        <Alert variant="warning">
          <ScanText aria-hidden />
          <AlertTitle>{t("ocrTitle")}</AlertTitle>
          <AlertDescription>{t("ocrText")}</AlertDescription>
        </Alert>
      )}
      {decision.unofficial_translation && (
        <Alert variant="info">
          <Languages aria-hidden />
          <AlertTitle>{t("unofficialTitle")}</AlertTitle>
          <AlertDescription>{t("unofficialText")}</AlertDescription>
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
  const t = useT(decisionMessages);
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
    ? t("findTooShort")
    : matches.length === 0
      ? t("noMatches")
      : t("matchPosition", {
          current: current + 1,
          total: `${formatNumber(matches.length)}${matches.length >= 1000 ? "+" : ""}`,
        });

  return (
    <>
      <div className="sticky top-[4.25rem] z-20 mb-4 rounded-xl border bg-background/85 p-2 shadow-soft backdrop-blur-xl backdrop-saturate-150 sm:p-2.5 print:hidden">
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor={inputId} className="sr-only">
            {t("findInText")}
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
              placeholder={t("findPlaceholder")}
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
                aria-label={t("clearSearch")}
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
              aria-label={t("previousMatch")}
            >
              <ChevronUp className="size-4" />
            </Button>
            <Button
              variant="outline"
              size="icon"
              className="size-9"
              onClick={() => step(1)}
              disabled={matches.length === 0}
              aria-label={t("nextMatch")}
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
  const t = useT(decisionMessages);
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
          title={t("invalidLink")}
          description={t("invalidLinkBody")}
          className="mt-4"
        />
      </>
    );
  }

  if (decision.isLoading) {
    return (
      <div aria-busy="true" aria-label={t("loadingDecision")}>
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
          {t("sessionExpired")}
        </p>
      );
    }
    return (
      <>
        <BackButton />
        {notFound ? (
          <EmptyState
            icon={SearchX}
            title={t("notFound")}
            description={t("notFoundBody")}
            className="mt-4"
          />
        ) : (
          <Alert variant="destructive" className="mt-4">
            <AlertTitle>{t("loadFailedTitle")}</AlertTitle>
            <AlertDescription className="flex flex-wrap items-center justify-between gap-2">
              <span>
                {errorMessage(decision.error, t("loadFailed"))}
              </span>
              <Button
                variant="outline"
                size="sm"
                onClick={() => decision.refetch()}
              >
                {t("retry")}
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
          <TabsTrigger value="text">{t("textTab")}</TabsTrigger>
          <TabsTrigger value="cited-by">
            {t("citedByTab")}
            {citedTotal !== undefined && ` (${formatNumber(citedTotal)})`}
            {signals > 0 && (
              <>
                <span className="sr-only">{t("withPassagesToCheck")}</span>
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
              title={t("noText")}
              description={t(data.url ? "noTextOpenOriginal" : "noTextBody")}
              action={
                data.url ? (
                  <Button asChild variant="outline">
                    <a
                      href={data.url}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      <ExternalLink aria-hidden /> {t("original")}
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
