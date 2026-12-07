import {
  CornerDownLeft,
  CornerDownRight,
  FileText,
  Moon,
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

import { useResearchList, type ResearchSummary } from "@/api/research";
import {
  CORPUS_GROUP_LABEL,
  CORPUS_NAV,
  RESEARCH_NAV,
} from "@/components/layout/nav-items";
import { ResearchStatusBadge } from "@/components/research/research-status-badge";
import { Spinner } from "@/components/ui/spinner";
import { useAppContext } from "@/hooks/use-app-context";
import { useDebounced } from "@/hooks/use-debounced";
import { useTheme } from "@/hooks/use-theme";
import { assignLocation } from "@/lib/navigation";
import { QUESTION_MAX_LENGTH } from "@/lib/question";
import { formatRelativeTime } from "@/lib/relative-time";
import { routes } from "@/lib/routes";
import { cn } from "@/lib/utils";

/** Recent research rows shown at most. */
const RESEARCH_LIMIT = 6;

/** Typing pauses this long before the server is asked to filter research. */
const SEARCH_DEBOUNCE_MS = 250;

type GroupKey = "pages" | "ask" | "research" | "actions";

const GROUP_LABELS: Record<GroupKey, string> = {
  pages: "Go to",
  ask: "Ask the assistant",
  research: "Recent research",
  actions: "Actions",
};

/**
 * Commands that match what is typed come first, then "Ask" (the typed text as
 * a new question), then recent research.
 */
const GROUP_ORDER: GroupKey[] = ["pages", "actions", "ask", "research"];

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
): Command {
  return {
    id: `research-${entry.id}`,
    group: "research",
    label: entry.title || entry.question,
    hint: [
      formatRelativeTime(entry.created_at),
      entry.parent != null ? "Follow-up" : "",
    ]
      .filter(Boolean)
      .join(" · "),
    icon: entry.parent != null ? CornerDownRight : FileText,
    keywords: [entry.question],
    trailing: <ResearchStatusBadge status={entry.status} />,
    run: () => go(routes.researchDetail(entry.id)),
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
  const { urls } = useAppContext();
  const { theme, toggleTheme } = useTheme();
  const ids = useId();
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const trimmed = query.trim();
  const research = useResearchList(useDebounced(trimmed, SEARCH_DEBOUNCE_MS));

  const go = (to: string) => {
    onClose();
    navigate(to);
  };

  const pages: Command[] = [
    ...[RESEARCH_NAV, ...CORPUS_NAV].map(
      (item): Command => ({
        id: `page-${item.to}`,
        group: "pages",
        label: item.label,
        hint:
          item === RESEARCH_NAV
            ? item.description
            : `${CORPUS_GROUP_LABEL} · ${item.description}`,
        icon: item.icon,
        keywords: item.keywords,
        run: () => go(item.to),
      }),
    ),
    {
      id: "page-account-security",
      group: "pages",
      label: "Account security",
      hint: "Two-factor authentication",
      icon: ShieldCheck,
      keywords: ["2fa", "mfa", "password", "account"],
      run: () => {
        onClose();
        assignLocation(urls.accountSecurity);
      },
    },
  ];

  const actions: Command[] = [
    {
      id: "action-theme",
      group: "actions",
      label: theme === "dark" ? "Switch to light theme" : "Switch to dark theme",
      icon: theme === "dark" ? Sun : Moon,
      keywords: ["theme", "dark", "light", "mode", "appearance"],
      run: () => {
        toggleTheme();
        onClose();
      },
    },
  ];

  const ask: Command[] = trimmed
    ? [
        {
          id: "ask",
          group: "ask",
          label: `Ask: “${trimmed}”`,
          hint: "Opens the composer with this question",
          icon: Sparkles,
          run: () =>
            go(
              `${routes.research}?${new URLSearchParams({
                q: trimmed.slice(0, QUESTION_MAX_LENGTH),
              }).toString()}`,
            ),
        },
      ]
    : [];

  // Rows of the previous filter stay on screen while the server filters:
  // keep only those that still match what is typed.
  const recent = (research.data?.pages[0]?.results ?? [])
    .map((entry) => researchCommand(entry, go))
    .filter((command) => !trimmed || matches(command, trimmed))
    .slice(0, RESEARCH_LIMIT);

  const filter = (commands: Command[]) =>
    trimmed ? commands.filter((command) => matches(command, trimmed)) : commands;
  const byGroup: Record<GroupKey, Command[]> = {
    pages: filter(pages),
    ask,
    research: recent,
    actions: filter(actions),
  };
  const shown = GROUP_ORDER.filter((key) => byGroup[key].length > 0);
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
          aria-label="Search pages and research, or ask a question"
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setActive(0);
          }}
          onKeyDown={onKeyDown}
          placeholder="Jump to a page or research, or type a question…"
          autoComplete="off"
          spellCheck={false}
          className="h-14 min-w-0 flex-1 bg-transparent text-[0.95rem] text-foreground outline-hidden placeholder:text-muted-foreground focus-visible:ring-0 focus-visible:ring-offset-0"
        />
        {research.isFetching && <Spinner className="size-4" />}
      </div>

      <div
        role="listbox"
        id={`${ids}-listbox`}
        aria-label="Results"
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
              {GROUP_LABELS[group.key]}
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
              <Spinner className="size-3.5" /> Loading recent research…
            </>
          ) : (
            "Nothing matches. Type a question to ask the assistant."
          )}
        </p>
      )}

      <div className="flex items-center gap-4 border-t bg-muted/40 px-4 py-2.5 text-xs text-muted-foreground">
        <span className="flex items-center gap-1.5">
          <Kbd>↑</Kbd>
          <Kbd>↓</Kbd> to move
        </span>
        <span className="flex items-center gap-1.5">
          <Kbd>↵</Kbd> to open
        </span>
        <span className="ml-auto flex items-center gap-1.5">
          <Kbd>Esc</Kbd> to close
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
  return (
    <DialogPrimitive.Root open={open} onOpenChange={onOpenChange}>
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/30 backdrop-blur-[2px] data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0" />
        <DialogPrimitive.Content className="fixed left-1/2 top-[10vh] z-50 w-[calc(100%-2rem)] max-w-xl -translate-x-1/2 overflow-hidden rounded-2xl border bg-popover text-popover-foreground shadow-elevated duration-150 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95 sm:top-[14vh]">
          <DialogPrimitive.Title className="sr-only">
            Command palette
          </DialogPrimitive.Title>
          <DialogPrimitive.Description className="sr-only">
            Jump to a page or a recent research, ask a new question, or change
            the theme.
          </DialogPrimitive.Description>
          <PaletteBody onClose={() => onOpenChange(false)} />
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
