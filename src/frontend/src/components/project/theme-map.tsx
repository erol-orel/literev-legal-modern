import { useMemo, useRef, useState, type KeyboardEvent } from "react";

import type { ClusterSummaryItem, MapPoint } from "@/api/project-overview";
import { corpusMessages } from "@/i18n/messages/corpus";
import { useT } from "@/i18n/use-t";
import {
  placePoints,
  themeAreas,
  titleY,
  type Placed,
} from "@/lib/theme-areas";
import { themeColours } from "@/lib/theme-colours";
import { cn } from "@/lib/utils";

const WIDTH = 720;
const HEIGHT = 420;
const PAD = 28;
/** Themes titled on the map; the others are named on hover and in the list. */
const LABELLED_THEMES = 8;
const LABEL_CHARS = 32;
/** Padding of a theme's area around its decisions, in map units. */
const AREA_PAD = 22;
const LABEL_HEIGHT = 18;
const LABEL_CHAR_WIDTH = 7;

function shorten(text: string): string {
  return text.length > LABEL_CHARS
    ? `${text.slice(0, LABEL_CHARS - 1).trimEnd()}…`
    : text;
}

/**
 * The map of a dossier's themes: one dot per decision, placed by meaning
 * (decisions on the same question sit together, whatever their language).
 * Each theme has its colour (`lib/theme-colours.ts`: the eight largest)
 * and a soft area around its central decisions, titled where they sit (the
 * largest first, a title that would cover another left to the legend):
 * past three themes colour alone cannot tell every pair apart, so the
 * titles and the legend under the map name them (a small area's title
 * above it, not on its decisions). Hovering a theme (on the map or in the
 * legend) dims the others. Far-off decisions are brought near the others
 * rather than shrinking every theme, and near-identical ones are spread so
 * that each shows (`lib/theme-areas.ts`). Hovering a dot
 * names its decision and theme; clicking it picks it (`onPick`). `picked`
 * (a decision, then its neighbours) stays bright, the others dim, the
 * decision with a ring. With `onPick` the dots are buttons for the keyboard
 * too: one tab stop on the map, the arrow keys going from decision to
 * decision theme by theme (Home, End: the first, the last), Enter or Space
 * picking one; a legend entry moves the focus to its theme's first decision.
 */
export function ThemeMap({
  points,
  themes,
  activeTheme,
  onActiveTheme,
  onPick,
  picked = [],
}: {
  points: MapPoint[];
  themes: ClusterSummaryItem[];
  activeTheme: number | null;
  onActiveTheme: (clusterId: number | null) => void;
  onPick?: (point: MapPoint) => void;
  picked?: number[];
}) {
  const t = useT(corpusMessages);
  const [hovered, setHovered] = useState<Placed | null>(null);
  const [cursor, setCursor] = useState(0);
  const dots = useRef<(SVGCircleElement | null)[]>([]);

  const colours = useMemo(() => themeColours(themes), [themes]);
  const colourOf = (id: number) =>
    colours.get(id) ?? "hsl(var(--muted-foreground))";
  const placed = useMemo<Placed[]>(() => {
    if (points.length === 0) return [];
    return placePoints(points, WIDTH, HEIGHT, PAD);
  }, [points]);

  const byTheme = useMemo(() => {
    const titles = new Map<number, string>();
    for (const theme of themes) titles.set(theme.cluster_id, theme.topic_label);
    return titles;
  }, [themes]);

  const areas = useMemo(
    () =>
      themeAreas(
        placed,
        themes.map((theme) => theme.cluster_id),
      ),
    [placed, themes],
  );

  // Titles of the largest themes, none covering another.
  const centres = useMemo(() => {
    const taken: { x0: number; x1: number; y0: number; y1: number }[] = [];
    const byId = new Map(areas.map((area) => [area.id, area]));
    return themes.slice(0, LABELLED_THEMES).flatMap((theme) => {
      const area = byId.get(theme.cluster_id);
      if (!area) return [];
      const title = shorten(theme.topic_label);
      const half = (title.length * LABEL_CHAR_WIDTH) / 2;
      const x = Math.min(WIDTH - half - 4, Math.max(half + 4, area.x));
      const y = titleY(area.hull, area.y, LABEL_HEIGHT, AREA_PAD);
      const box = {
        x0: x - half,
        x1: x + half,
        y0: y - LABEL_HEIGHT / 2,
        y1: y + LABEL_HEIGHT / 2,
      };
      if (
        taken.some(
          (o) =>
            box.x0 < o.x1 && o.x0 < box.x1 && box.y0 < o.y1 && o.y0 < box.y1,
        )
      )
        return [];
      taken.push(box);
      return [{ id: theme.cluster_id, x, y, title }];
    });
  }, [areas, themes]);

  // The keyboard's path through the dots: theme by theme (in the legend's
  // order), left to right within a theme.
  const keyOrder = useMemo(() => {
    const rank = new Map(themes.map((theme, i) => [theme.cluster_id, i]));
    const order = (id: number) => rank.get(id) ?? themes.length;
    return placed
      .map((_, index) => index)
      .sort(
        (a, b) =>
          order(placed[a].cluster_id) - order(placed[b].cluster_id) ||
          placed[a].px - placed[b].px,
      );
  }, [placed, themes]);
  const position = Math.min(cursor, Math.max(keyOrder.length - 1, 0));
  const focusDot = (next: number) => {
    const at = Math.min(Math.max(next, 0), keyOrder.length - 1);
    setCursor(at);
    dots.current[keyOrder[at]]?.focus();
  };
  const describe = (p: Placed) =>
    `${p.citation || p.record_key}${p.year ? ` · ${p.year}` : ""}${
      byTheme.get(p.cluster_id) ? `, ${byTheme.get(p.cluster_id)}` : ""
    }`;
  const onDotKey = (event: KeyboardEvent, p: Placed) => {
    const moves: Record<string, number> = {
      ArrowRight: position + 1,
      ArrowDown: position + 1,
      ArrowLeft: position - 1,
      ArrowUp: position - 1,
      Home: 0,
      End: keyOrder.length - 1,
    };
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onPick?.(p);
    } else if (event.key in moves) {
      event.preventDefault();
      focusDot(moves[event.key]);
    }
  };
  const tabStop = keyOrder[position];

  const focus = hovered?.cluster_id ?? activeTheme;
  const pickedSet = useMemo(() => new Set(picked), [picked]);
  const dimmed = focus != null || pickedSet.size > 0;

  if (placed.length === 0) return null;
  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="h-auto w-full select-none"
        role={onPick ? "group" : "img"}
        aria-label={t("themeMapLabel", {
          decisions: placed.length,
          themes: themes.length,
        })}
        onMouseLeave={() => setHovered(null)}
      >
        {areas.map((area) => (
          <polygon
            key={area.id}
            points={area.hull.map(([x, y]) => `${x},${y}`).join(" ")}
            strokeWidth={AREA_PAD}
            strokeLinejoin="round"
            style={{ fill: colourOf(area.id), stroke: colourOf(area.id) }}
            className={cn(
              "transition-opacity",
              focus === area.id
                ? "opacity-25"
                : focus != null
                ? "opacity-[0.04]"
                : "opacity-[0.12]",
            )}
            onMouseEnter={() => onActiveTheme(area.id)}
            onMouseLeave={() => onActiveTheme(null)}
          />
        ))}
        {placed.map((p, index) => {
          const active =
            pickedSet.has(p.document_id) ||
            (focus != null && p.cluster_id === focus);
          const first = picked[0] === p.document_id;
          return (
            <circle
              key={p.document_id}
              cx={p.px}
              cy={p.py}
              r={first ? 7 : active ? 5 : 4}
              style={{ fill: colourOf(p.cluster_id) }}
              className={cn(
                "cursor-pointer transition-opacity outline-hidden focus-visible:stroke-foreground focus-visible:[stroke-width:3px]",
                first ? "stroke-foreground" : "stroke-background",
                active ? "opacity-100" : dimmed ? "opacity-20" : "opacity-85",
              )}
              strokeWidth={first ? 2.5 : 1}
              onMouseEnter={() => setHovered(p)}
              onClick={() => onPick?.(p)}
              {...(onPick && {
                ref: (node: SVGCircleElement | null) => {
                  dots.current[index] = node;
                },
                role: "button",
                tabIndex: index === tabStop ? 0 : -1,
                "aria-label": describe(p),
                onKeyDown: (event: KeyboardEvent) => onDotKey(event, p),
                onFocus: () => {
                  setCursor(keyOrder.indexOf(index));
                  setHovered(p);
                },
                onBlur: () => setHovered(null),
              })}
            />
          );
        })}
        {centres.map((c) => (
          <text
            key={c.id}
            x={c.x}
            y={c.y}
            textAnchor="middle"
            dominantBaseline="middle"
            className={cn(
              "cursor-pointer fill-foreground text-[13px] font-medium [paint-order:stroke] stroke-background",
              focus != null && focus !== c.id && "opacity-40",
            )}
            strokeWidth={4}
            strokeLinejoin="round"
            onMouseEnter={() => onActiveTheme(c.id)}
            onMouseLeave={() => onActiveTheme(null)}
          >
            {c.title}
          </text>
        ))}
      </svg>
      <ul
        className="mt-3 flex flex-wrap gap-x-4 gap-y-1.5 text-xs"
        aria-label={t("themeLegend")}
      >
        {themes.map((theme) => (
          <li key={theme.cluster_id}>
            <button
              type="button"
              className={cn(
                "inline-flex max-w-72 items-center gap-1.5 rounded text-left text-foreground/90 transition-opacity hover:text-foreground focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring",
                focus != null && focus !== theme.cluster_id && "opacity-45",
              )}
              onClick={() => {
                const at = keyOrder.findIndex(
                  (index) => placed[index].cluster_id === theme.cluster_id,
                );
                if (onPick && at >= 0) focusDot(at);
              }}
              onMouseEnter={() => onActiveTheme(theme.cluster_id)}
              onMouseLeave={() => onActiveTheme(null)}
              onFocus={() => onActiveTheme(theme.cluster_id)}
              onBlur={() => onActiveTheme(null)}
            >
              <span
                aria-hidden
                className="size-2.5 shrink-0 rounded-full"
                style={{ background: colourOf(theme.cluster_id) }}
              />
              <span className="truncate">{theme.topic_label}</span>
              <span className="text-muted-foreground">
                {theme.total_documents}
              </span>
            </button>
          </li>
        ))}
      </ul>
      {hovered && (
        <div
          className="pointer-events-none absolute z-10 max-w-64 rounded-md border bg-popover px-2.5 py-1.5 text-xs text-popover-foreground shadow-md"
          style={{
            left: `${(hovered.px / WIDTH) * 100}%`,
            top: `${(hovered.py / HEIGHT) * 100}%`,
            transform: "translate(-50%, calc(-100% - 10px))",
          }}
        >
          <p className="font-medium">
            {hovered.citation || hovered.record_key}
            {hovered.year ? ` · ${hovered.year}` : ""}
          </p>
          <p className="text-muted-foreground">
            {byTheme.get(hovered.cluster_id) ?? ""}
          </p>
        </div>
      )}
    </div>
  );
}
