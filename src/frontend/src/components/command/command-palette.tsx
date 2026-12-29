import {
  CornerDownLeft,
  CornerDownRight,
  FileText,
  Gavel,
  Languages,
  Moon,
  Scale,
  Search,
  ShieldCheck,
  Sparkles,
  Sun,
  type LucideIcon,
} from "lucide-react";
import { Dialog as DialogPrimitive } from "radix-ui";
import {
  useEffect,
  useId,
  useState,
  type KeyboardEvent,
  type ReactNode,
} from "react";
import { useNavigate } from "react-router";

import { useDecisionLookup } from "@/api/decisions";
import {
  DECISION_LINK_STATE,
  decisionPath,
  useResearchList,
  type ResearchSummary,
} from "@/api/research";
import { MAIN_NAV } from "@/components/layout/nav-items";
import { ResearchStatusBadge } from "@/components/research/research-status-badge";
import { Spinner } from "@/components/ui/spinner";
import { useDebounced } from "@/hooks/use-debounced";
import { useTheme } from "@/hooks/use-theme";
import { rich } from "@/i18n/catalog";
import {
  LOCALE_NAMES,
  LOCALES,
  setLocale,
} from "@/i18n/locale";
import { paletteMessages } from "@/i18n/messages/palette";
import { useLocale, useT, type Translator } from "@/i18n/use-t";
import { decisionCitation, statuteReference } from "@/lib/legal-reference";
import { QUESTION_MAX_LENGTH } from "@/lib/question";
import { formatRelativeTime } from "@/lib/relative-time";
import { routes } from "@/lib/routes";
import { cn, formatDate } from "@/lib/utils";

/** Recent research rows shown at most. */
const RESEARCH_LIMIT = 6;

/** Typing pauses this long before the server is asked to filter research. */
const SEARCH_DEBOUNCE_MS = 250;

/** Decisions named by a typed citation shown at most. */
const DECISION_LIMIT = 5;

type GroupKey = "open" | "pages" | "ask" | "research" | "actions";

const GROUP_LABELS = {
  open: "paletteGroupOpen",
  pages: "paletteGroupPages",
  ask: "paletteGroupAsk",
  research: "paletteGroupResearch",
  actions: "paletteGroupActions",
} as const satisfies Record<GroupKey, string>;

type PaletteTranslate = Translator<typeof paletteMessages>;

/**
 * The decision or article a typed citation names comes before all. Then
 * commands that match what is typed come first, then "Ask" (the typed text as
 * a new question, or as a keyword search), then recent research. Text that
 * reads like a question puts "Ask" first.
 */
const GROUP_ORDER: GroupKey[] = ["open", "pages", "actions", "ask", "research"];
const QUESTION_ORDER: GroupKey[] = [
  "open",
  "ask",
  "research",
  "pages",
  "actions",
];

/** Four words or more, or a question mark: a question, not a page name. */
function looksLikeQuestion(text: string): boolean {
  return /[?？]\s*$/.test(text) || text.split(/\s+/).filter(Boolean).length >= 4;
}

interface Command {
  id: string;
  group: GroupKey;
  label: string;
  hint?: string;
  icon: LucideIcon;
  /** Words matched by the filter, besides the label and hint. */
  keywords?: string[];
  trailing?: ReactNode;
  run: () => void;
}

/** Lower case, without accents, for matching "deci" against "Décision". */
function fold(text: string): string {
  return text.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
}

/** Whether every word of `query` appears in the command's text. */
function matches(command: Command, query: string): boolean {
  const words = fold(query).split(/\s+/).filter(Boolean);
  const haystack = fold(
    [command.label, command.hint ?? "", ...(command.keywords ?? [])].join(" "),
  );
  return words.every((word) => haystack.includes(word));
}

function researchCommand(
  entry: ResearchSummary,
  go: (to: string) => void,
  t: PaletteTranslate,
): Command {
  return {
    id: `research-${entry.id}`,
    group: "research",
    label: entry.title || entry.question,
    hint: [
      formatRelativeTime(entry.created_at),
      entry.parent != null ? t("paletteFollowUp") : "",
    ]
      .filter(Boolean)
      .join(" · "),
    icon: entry.parent != null ? CornerDownRight : FileText,
    keywords: [entry.question],
    trailing: <ResearchStatusBadge status={entry.status} />,
    run: () => go(routes.dossier(entry.id)),
  };
}

function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="inline-flex h-5 min-w-5 items-center justify-center rounded border bg-muted px-1 font-sans text-[0.68rem] font-medium text-muted-foreground">
      {children}
    </kbd>
  );
}

/**
 * The palette's content, mounted only while it is open: the search box (a
 * combobox), the grouped results (a listbox) and the keyboard hints. The
 * focus stays in the box; arrows move the active option, Enter runs it.
 */
function PaletteBody({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const t = useT(paletteMessages);
  const locale = useLocale();
  const { theme, toggleTheme } = useTheme();
  const ids = useId();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const trimmed = query.trim();
  const research = useResearchList(useDebounced(trimmed, SEARCH_DEBOUNCE_MS));

  // A citation is looked up once typing pauses; a statute article is not: its
  // page says when the act or the article is unknown.
  const citation = decisionCitation(trimmed);
  const settled = useDebounced(citation, SEARCH_DEBOUNCE_MS);
  const lookup = useDecisionLookup(settled);
  const statute = statuteReference(trimmed);

  const go = (to: string) => {
    onClose();
    navigate(to);
  };

  const pages: Command[] = [
    ...MAIN_NAV.map(
      (item): Command => ({
        id: `page-${item.to}`,
        group: "pages",
        label: t(item.label),
        hint: t(item.description),
        icon: item.icon,
        keywords: item.keywords,
        run: () => go(item.to),
      }),
    ),
    {
      id: "page-account",
      group: "pages",
      label: t("navAccount"),
      hint: t("navAccountHint"),
      icon: ShieldCheck,
      keywords: [
        "2fa",
        "mfa",
        "password",
        "account",
        "email",
        "security",
        "compte",
        "mot de passe",
        "sécurité",
        "konto",
        "passwort",
        "sicherheit",
        "sicurezza",
      ],
      run: () => go(routes.account),
    },
  ];

  const actions: Command[] = [
    {
      id: "action-theme",
      group: "actions",
      label: t(theme === "dark" ? "switchToLight" : "switchToDark"),
      icon: theme === "dark" ? Sun : Moon,
      keywords: [
        "theme",
        "dark",
        "light",
        "mode",
        "appearance",
        "thème",
        "sombre",
        "clair",
        "design",
        "dunkel",
        "hell",
        "tema",
        "scuro",
        "chiaro",
      ],
      run: () => {
        toggleTheme();
        onClose();
      },
    },
    ...LOCALES.filter((code) => code !== locale).map(
      (code): Command => ({
        id: `action-language-${code}`,
        group: "actions",
        label: LOCALE_NAMES[code],
        hint: t("interfaceLanguage"),
        icon: Languages,
        keywords: ["language", "langue", "sprache", "lingua", code],
        run: () => {
          setLocale(code);
          onClose();
        },
      }),
    ),
  ];

  // Never the decisions of the citation typed before.
  const found = citation !== null && citation === settled ? lookup.data : null;
  const open: Command[] = (found ?? []).slice(0, DECISION_LIMIT).map((match) => ({
    id: `decision-${match.source}-${match.record_key}`,
    group: "open",
    label: t("paletteOpenDecision", {
      citation: match.citation || match.record_key,
      details: [
        match.court,
        match.decision_date ? formatDate(match.decision_date) : "",
      ]
        .filter(Boolean)
        .join(", "),
    }),
    hint: match.title,
    icon: Gavel,
    run: () => {
      onClose();
      navigate(decisionPath(match.source, match.record_key), {
        state: DECISION_LINK_STATE,
      });
    },
  }));
  if (statute) {
    open.push({
      id: "statute",
      group: "open",
      label: t("paletteOpenStatute", {
        article: statute.article,
        act: statute.act,
      }),
      hint: t("paletteOpenStatuteHint"),
      icon: Scale,
      run: () => go(routes.statute(statute.act, statute.article)),
    });
  }

  const ask: Command[] = trimmed
    ? [
        {
          id: "ask",
          group: "ask",
          label: t("paletteAsk", { question: trimmed }),
          hint: t("paletteAskHint"),
          icon: Sparkles,
          run: () =>
            go(routes.newDossier(trimmed.slice(0, QUESTION_MAX_LENGTH))),
        },
      ]
    : [];

  // Rows of the previous filter stay on screen while the server filters:
  // keep only those that still match what is typed.
  const recent = (research.data?.pages[0]?.results ?? [])
    .map((entry) => researchCommand(entry, go, t))
    .filter((command) => !trimmed || matches(command, trimmed))
    .slice(0, RESEARCH_LIMIT);

  const filter = (commands: Command[]) =>
    trimmed ? commands.filter((command) => matches(command, trimmed)) : commands;
  const byGroup: Record<GroupKey, Command[]> = {
    open,
    pages: filter(pages),
    ask,
    research: recent,
    actions: filter(actions),
  };
  const order = looksLikeQuestion(trimmed) ? QUESTION_ORDER : GROUP_ORDER;
  const shown = order.filter((key) => byGroup[key].length > 0);
  // Each group's first position in the flat list the arrows move through.
  const groups = shown.map((key, order) => ({
    key,
    items: byGroup[key],
    start: shown
      .slice(0, order)
      .reduce((total, previous) => total + byGroup[previous].length, 0),
  }));
  const flat = groups.flatMap((group) => group.items);
  const current = Math.min(active, Math.max(flat.length - 1, 0));
  const optionId = (index: number) => `${ids}-option-${index}`;
  const activeId = flat.length > 0 ? optionId(current) : undefined;

  useEffect(() => {
    if (activeId) {
      document.getElementById(activeId)?.scrollIntoView({ block: "nearest" });
    }
  }, [activeId]);

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing || flat.length === 0) return;
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setActive((current + 1) % flat.length);
    } else if (event.key === "ArrowUp") {
      event.preventDefault();
      setActive((current - 1 + flat.length) % flat.length);
    } else if (event.key === "Enter") {
      event.preventDefault();
      flat[current]?.run();
    }
  };

  return (
    <>
      <div className="flex items-center gap-3 border-b px-4">
        <Search className="size-4.5 shrink-0 text-muted-foreground" aria-hidden />
        <input
          type="text"
          role="combobox"
          aria-expanded="true"
          aria-controls={`${ids}-listbox`}
          aria-autocomplete="list"
          aria-activedescendant={activeId}
          aria-label={t("paletteInput")}
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setActive(0);
          }}
          onKeyDown={onKeyDown}
          placeholder={t("palettePlaceholder")}
          autoComplete="off"
          spellCheck={false}
          className="h-14 min-w-0 flex-1 bg-transparent text-[0.95rem] text-foreground outline-hidden placeholder:text-muted-foreground focus-visible:ring-0 focus-visible:ring-offset-0"
        />
        {(research.isFetching || lookup.isFetching) && <Spinner className="size-4" />}
      </div>

      <div
        role="listbox"
        id={`${ids}-listbox`}
        aria-label={t("paletteResults")}
        className="max-h-[min(60vh,26rem)] overflow-y-auto overscroll-contain p-2"
      >
        {groups.map((group) => (
          <div
            key={group.key}
            role="group"
            aria-labelledby={`${ids}-${group.key}`}
            className="pb-1"
          >
            <div
              id={`${ids}-${group.key}`}
              role="presentation"
              className="px-2.5 pb-1 pt-2 text-[0.68rem] font-semibold uppercase tracking-[0.12em] text-muted-foreground"
            >
              {t(GROUP_LABELS[group.key])}
            </div>
            {group.items.map((command, item) => {
              const position = group.start + item;
              const selected = position === current;
              const Icon = command.icon;
              return (
                <div
                  key={command.id}
                  id={optionId(position)}
                  role="option"
                  aria-selected={selected}
                  onMouseMove={() => {
                    if (!selected) setActive(position);
                  }}
                  onClick={command.run}
                  className={cn(
                    "flex cursor-pointer items-center gap-3 rounded-lg px-2.5 py-2 text-sm transition-colors",
                    selected
                      ? "bg-accent text-accent-foreground"
                      : "text-foreground",
                  )}
                >
                  <span
                    aria-hidden
                    className={cn(
                      "flex size-8 shrink-0 items-center justify-center rounded-md border bg-card",
                      command.group === "ask"
                        ? "border-primary/40 bg-primary/10 text-primary-text"
                        : "text-muted-foreground",
                    )}
                  >
                    <Icon className="size-4" />
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-medium">
                      {command.label}
                    </span>
                    {command.hint && (
                      <span className="block truncate text-xs text-muted-foreground">
                        {command.hint}
                      </span>
                    )}
                  </span>
                  {command.trailing}
                  <CornerDownLeft
                    aria-hidden
                    className={cn(
                      "size-3.5 shrink-0 text-muted-foreground",
                      !selected && "invisible",
                    )}
                  />
                </div>
              );
            })}
          </div>
        ))}
      </div>

      {(research.isLoading || flat.length === 0) && (
        <p
          role="status"
          className="flex items-center justify-center gap-2 px-4 pb-4 text-sm text-muted-foreground"
        >
          {research.isLoading ? (
            <>
              <Spinner className="size-3.5" /> {t("paletteLoadingResearch")}
            </>
          ) : (
            t("paletteNothing")
          )}
        </p>
      )}

      <div className="flex items-center gap-4 border-t bg-muted/40 px-4 py-2.5 text-xs text-muted-foreground">
        <span className="flex items-center gap-1.5">
          {rich(t("paletteMove"), {
            keys: (
              <>
                <Kbd>↑</Kbd> <Kbd>↓</Kbd>
              </>
            ),
          })}
        </span>
        <span className="flex items-center gap-1.5">
          {rich(t("paletteOpen"), { key: <Kbd>↵</Kbd> })}
        </span>
        <span className="ml-auto flex items-center gap-1.5">
          {rich(t("paletteClose"), { key: <Kbd>Esc</Kbd> })}
        </span>
      </div>
    </>
  );
}

/**
 * The command palette (⌘K / Ctrl+K, or the search button of the top bar):
 * jump to any page or to a recent research, start a new research question
 * with the typed text, or switch the theme.
 */
export function CommandPalette({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const t = useT(paletteMessages);
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/30 backdrop-blur-[2px] data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0" />
        <DialogPrimitive.Content className="fixed left-1/2 top-[10vh] z-50 w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 overflow-hidden rounded-2xl border bg-popover text-popover-foreground shadow-elevated duration-150 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95 sm:top-[14vh]">
          <DialogPrimitive.Title className="sr-only">
            {t("paletteTitle")}
          </DialogPrimitive.Title>
          <DialogPrimitive.Description className="sr-only">
            {t("paletteDescription")}
          </DialogPrimitive.Description>
          <PaletteBody onClose={() => onOpenChange(false)} />
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
