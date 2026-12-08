import { ChevronRight, Search, X } from "lucide-react";
import {
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";

import { useSourceStatus, type SourceStatus } from "@/api/search";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { Source } from "@/lib/context";
import { groupSources, isAvailable, matchesSource } from "@/lib/sources";
import { cn, formatDate, formatNumber } from "@/lib/utils";

/** How many selected sources are listed as removable chips. */
const MAX_CHIPS = 8;

/** Size and freshness of a source, next to its name. */
const FRESHNESS = {
  short: (status: SourceStatus) =>
    status.latest_decision_date
      ? `${formatNumber(status.documents)} · ${formatDate(status.latest_decision_date)}`
      : formatNumber(status.documents),
  long: (status: SourceStatus) =>
    `${formatNumber(status.documents)} ${status.documents === 1 ? "decision" : "decisions"} indexed` +
    (status.latest_decision_date
      ? `, the latest of ${formatDate(status.latest_decision_date)}`
      : ""),
};

interface SourcePickerProps {
  /** Every selectable source, in server order. */
  sources: Source[];
  /** Selected source keys. */
  value: string[];
  onChange: (next: string[]) => void;
}

/**
 * Searchable, grouped multi-select over the sources: federal courts, cantonal
 * courts by canton, international courts, then the bodies that are not
 * courts: « Pratique administrative » (governments and administrative
 * authorities) and « Arbitrage » (private tribunals). Every group has a
 * tri-state "select all" box; while a filter is active the group boxes and
 * "Select all" only act on the matching sources. Sources whose index does not
 * exist in this deployment (`available: false`) are not offered.
 */
export function SourcePicker({ sources, value, onChange }: SourcePickerProps) {
  const status = useSourceStatus();
  const [query, setQuery] = useState("");
  const [expanded, setExpanded] = useState<Set<string>>(
    () =>
      new Set(
        sources
          .filter((s) => s.level === "cantonal" && value.includes(s.value))
          .map((s) => s.canton),
      ),
  );

  const selected = useMemo(() => new Set(value), [value]);
  const offered = useMemo(() => sources.filter(isAvailable), [sources]);
  const hidden = sources.length - offered.length;
  const visible = useMemo(
    () => offered.filter((source) => matchesSource(source, query)),
    [offered, query],
  );
  const groups = useMemo(() => groupSources(visible), [visible]);
  const searching = query.trim().length > 0;
  const cantonal = groups.cantons.flatMap((group) => group.sources);

  /** Select or unselect `values`, keeping the server order of the sources. */
  const setMany = (values: string[], on: boolean) => {
    const next = new Set(selected);
    for (const item of values) {
      if (on) {
        next.add(item);
      } else {
        next.delete(item);
      }
    }
    onChange(sources.map((s) => s.value).filter((item) => next.has(item)));
  };

  const toggleCanton = (canton: string) =>
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(canton)) {
        next.delete(canton);
      } else {
        next.add(canton);
      }
      return next;
    });

  const chips = sources.filter((source) => selected.has(source.value));

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-48 flex-1">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input
            type="search"
            aria-label="Filter sources"
            placeholder="Filter by court or canton…"
            className="pl-8"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </div>
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() =>
            setMany(
              visible.map((s) => s.value),
              true,
            )
          }
          disabled={!visible.length}
        >
          {searching ? "Select matching" : "Select all"}
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          onClick={() => onChange([])}
          disabled={!value.length}
        >
          Clear
        </Button>
      </div>

      <p className="text-xs text-muted-foreground" aria-live="polite">
        {formatNumber(value.length)} of {formatNumber(offered.length)} sources
        selected
        {searching &&
          ` · ${formatNumber(visible.length)} matching “${query.trim()}”`}
      </p>
      {hidden > 0 && (
        <p className="text-xs text-muted-foreground">
          {formatNumber(hidden)} registered{" "}
          {hidden === 1 ? "source is" : "sources are"} not imported in this
          deployment and not shown.
        </p>
      )}

      {chips.length > 0 && (
        <ul className="flex flex-wrap gap-1.5" aria-label="Selected sources">
          {chips.slice(0, MAX_CHIPS).map((source) => (
            <li
              key={source.value}
              className="inline-flex max-w-full items-center gap-1 rounded-full bg-primary/10 py-0.5 pl-2.5 pr-1 text-xs font-medium text-primary-text"
            >
              <span className="truncate">{source.label}</span>
              <button
                type="button"
                className="rounded-full p-0.5 hover:bg-primary/15"
                aria-label={`Remove ${source.label}`}
                onClick={() => setMany([source.value], false)}
              >
                <X className="size-3" />
              </button>
            </li>
          ))}
          {chips.length > MAX_CHIPS && (
            <li className="px-1 py-0.5 text-xs text-muted-foreground">
              +{chips.length - MAX_CHIPS} more
            </li>
          )}
        </ul>
      )}

      <div className="max-h-104 divide-y overflow-y-auto rounded-lg border">
        {!offered.length && (
          <p className="p-3 text-sm text-muted-foreground">
            No sources are available.
          </p>
        )}
        {offered.length > 0 && !visible.length && (
          <p className="p-3 text-sm text-muted-foreground">
            No source matches “{query.trim()}”.
          </p>
        )}
        {groups.federal.length > 0 && (
          <SourceGroup
            title="Federal"
            sources={groups.federal}
            selected={selected}
            onSetMany={setMany}
          >
            <SourceList
              sources={groups.federal}
              selected={selected}
              status={status}
              onSetMany={setMany}
            />
          </SourceGroup>
        )}
        {cantonal.length > 0 && (
          <SourceGroup
            title="Cantonal"
            sources={cantonal}
            selected={selected}
            onSetMany={setMany}
          >
            <div className="space-y-0.5">
              {groups.cantons.map((group) => {
                const open = searching || expanded.has(group.canton);
                const count = group.sources.filter((s) =>
                  selected.has(s.value),
                ).length;
                const listId = `source-canton-${group.canton}`;
                return (
                  <div key={group.canton}>
                    <div className="flex items-center gap-2 rounded-md px-2 py-1 hover:bg-accent/60">
                      <GroupCheckbox
                        label={`Select all courts of ${group.name}`}
                        total={group.sources.length}
                        count={count}
                        onChange={(on) =>
                          setMany(
                            group.sources.map((s) => s.value),
                            on,
                          )
                        }
                      />
                      <button
                        type="button"
                        className="flex flex-1 items-center gap-1.5 text-left text-sm"
                        aria-label={`${group.name} (${group.canton}), ${count} of ${group.sources.length} selected`}
                        aria-expanded={open}
                        aria-controls={listId}
                        onClick={() => toggleCanton(group.canton)}
                        disabled={searching}
                      >
                        <ChevronRight
                          className={cn(
                            "size-3.5 shrink-0 text-muted-foreground transition-transform",
                            open && "rotate-90",
                          )}
                        />
                        <span className="font-medium">{group.name}</span>
                        <span className="text-xs text-muted-foreground">
                          {group.canton}
                        </span>
                        <span className="ml-auto text-xs tabular-nums text-muted-foreground">
                          {count}/{group.sources.length}
                        </span>
                      </button>
                    </div>
                    <div id={listId} className="pl-6" hidden={!open}>
                      <SourceList
                        sources={group.sources}
                        selected={selected}
                        status={status}
                        onSetMany={setMany}
                      />
                    </div>
                  </div>
                );
              })}
            </div>
          </SourceGroup>
        )}
        {groups.international.length > 0 && (
          <SourceGroup
            title="International"
            sources={groups.international}
            selected={selected}
            onSetMany={setMany}
          >
            <SourceList
              sources={groups.international}
              selected={selected}
              status={status}
              onSetMany={setMany}
            />
          </SourceGroup>
        )}
        {groups.administrative.length > 0 && (
          <SourceGroup
            title="Pratique administrative"
            label="Administrative practice"
            selectAllLabel="Select all administrative authorities"
            note="Governments and administrative authorities, not courts: their decisions are practice, not case law."
            sources={groups.administrative}
            selected={selected}
            onSetMany={setMany}
          >
            <SourceList
              sources={groups.administrative}
              selected={selected}
              status={status}
              onSetMany={setMany}
            />
          </SourceGroup>
        )}
        {groups.arbitration.length > 0 && (
          <SourceGroup
            title="Arbitrage"
            label="Arbitral tribunals"
            selectAllLabel="Select all arbitral tribunals"
            note="Private sports tribunals, not state courts."
            sources={groups.arbitration}
            selected={selected}
            onSetMany={setMany}
          >
            <SourceList
              sources={groups.arbitration}
              selected={selected}
              status={status}
              onSetMany={setMany}
            />
          </SourceGroup>
        )}
      </div>
    </div>
  );
}

function SourceGroup({
  title,
  label = `${title} courts`,
  selectAllLabel = `Select all ${title.toLowerCase()} courts`,
  note,
  sources,
  selected,
  onSetMany,
  children,
}: {
  title: string;
  /** Accessible name of the group (`<title> courts` by default). */
  label?: string;
  selectAllLabel?: string;
  /** What the group's sources are, under its title. */
  note?: string;
  sources: Source[];
  selected: Set<string>;
  onSetMany: (values: string[], on: boolean) => void;
  children: ReactNode;
}) {
  const count = sources.filter((s) => selected.has(s.value)).length;
  return (
    <section className="space-y-1 p-2" aria-label={label}>
      <div className="flex items-center gap-2 px-2 py-1">
        <GroupCheckbox
          label={selectAllLabel}
          total={sources.length}
          count={count}
          onChange={(on) =>
            onSetMany(
              sources.map((s) => s.value),
              on,
            )
          }
        />
        <h3 className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
          {title}
        </h3>
        <span className="ml-auto text-xs tabular-nums text-muted-foreground">
          {count}/{sources.length}
        </span>
      </div>
      {note && <p className="px-2 text-xs text-muted-foreground">{note}</p>}
      {children}
    </section>
  );
}

function SourceList({
  sources,
  selected,
  status,
  onSetMany,
}: {
  sources: Source[];
  selected: Set<string>;
  /** Size and freshness by source key, when known. */
  status?: Map<string, SourceStatus>;
  onSetMany: (values: string[], on: boolean) => void;
}) {
  // Unique per list: the same source may be listed twice on a page.
  const idPrefix = useId();
  return (
    <ul className="space-y-0.5">
      {sources.map((source) => {
        const known = status?.get(source.value);
        const freshness = known?.documents != null ? known : undefined;
        const freshnessId = `${idPrefix}freshness-${source.value}`;
        return (
          <li
            key={source.value}
            className="flex items-start gap-2 rounded-md px-2 py-1 hover:bg-accent/60"
          >
            <label className="flex flex-1 cursor-pointer items-start gap-2 text-sm">
              <input
                type="checkbox"
                className="mt-0.5 size-4 shrink-0 accent-primary"
                checked={selected.has(source.value)}
                aria-describedby={freshness ? freshnessId : undefined}
                onChange={(event) =>
                  onSetMany([source.value], event.target.checked)
                }
              />
              <span className="leading-tight">{source.label}</span>
            </label>
            {freshness && (
              <span
                id={freshnessId}
                className="shrink-0 pt-px text-[11px] tabular-nums text-muted-foreground"
                title={FRESHNESS.long(freshness)}
              >
                <span aria-hidden="true">{FRESHNESS.short(freshness)}</span>
                <span className="sr-only">{FRESHNESS.long(freshness)}</span>
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** Tri-state checkbox: checked when all are selected, mixed when some are. */
function GroupCheckbox({
  label,
  total,
  count,
  onChange,
}: {
  label: string;
  total: number;
  count: number;
  onChange: (on: boolean) => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  const all = total > 0 && count === total;
  const some = count > 0 && !all;
  useEffect(() => {
    if (ref.current) {
      ref.current.indeterminate = some;
    }
  }, [some]);
  return (
    <input
      ref={ref}
      type="checkbox"
      className="size-4 shrink-0 accent-primary"
      aria-label={label}
      checked={all}
      onChange={() => onChange(!all)}
    />
  );
}
