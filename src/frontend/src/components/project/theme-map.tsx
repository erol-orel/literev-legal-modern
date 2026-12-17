import { useMemo, useState } from "react";

import type { ClusterSummaryItem, MapPoint } from "@/api/project-overview";
import { corpusMessages } from "@/i18n/messages/corpus";
import { useT } from "@/i18n/use-t";
import { cn } from "@/lib/utils";

const WIDTH = 720;
const HEIGHT = 420;
const PAD = 28;
/** Themes titled on the map; the others are named on hover and in the list. */
const LABELLED_THEMES = 8;
const LABEL_CHARS = 32;

interface Placed extends MapPoint {
  px: number;
  py: number;
}

function shorten(text: string): string {
  return text.length > LABEL_CHARS
    ? `${text.slice(0, LABEL_CHARS - 1).trimEnd()}…`
    : text;
}

/**
 * The map of a dossier's themes: one dot per decision, placed by meaning
 * (decisions on the same question sit together, whatever their language).
 * Identity is never colour alone: every large theme is titled where its
 * decisions sit, the dots stay neutral, and the theme hovered or chosen in
 * the list is drawn in the accent colour. Hovering a dot names its decision
 * and theme; clicking it picks it (`onPick`). `picked` (a decision, then its
 * neighbours) is drawn in the accent colour, the decision with a ring.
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

  const placed = useMemo<Placed[]>(() => {
    if (points.length === 0) return [];
    const xs = points.map((p) => p.x);
    const ys = points.map((p) => p.y);
    const [minX, maxX] = [Math.min(...xs), Math.max(...xs)];
    const [minY, maxY] = [Math.min(...ys), Math.max(...ys)];
    const spanX = maxX - minX || 1;
    const spanY = maxY - minY || 1;
    return points.map((p) => ({
      ...p,
      px: PAD + ((p.x - minX) / spanX) * (WIDTH - 2 * PAD),
      py: PAD + ((maxY - p.y) / spanY) * (HEIGHT - 2 * PAD),
    }));
  }, [points]);

  const byTheme = useMemo(() => {
    const titles = new Map<number, string>();
    for (const theme of themes) titles.set(theme.cluster_id, theme.topic_label);
    return titles;
  }, [themes]);

  const centres = useMemo(() => {
    const sums = new Map<number, { x: number; y: number; n: number }>();
    for (const p of placed) {
      const s = sums.get(p.cluster_id) ?? { x: 0, y: 0, n: 0 };
      sums.set(p.cluster_id, { x: s.x + p.px, y: s.y + p.py, n: s.n + 1 });
    }
    return themes.slice(0, LABELLED_THEMES).flatMap((theme) => {
      const s = sums.get(theme.cluster_id);
      return s
        ? [
            {
              id: theme.cluster_id,
              x: s.x / s.n,
              y: s.y / s.n,
              title: shorten(theme.topic_label),
            },
          ]
        : [];
    });
  }, [placed, themes]);

  const focus = hovered?.cluster_id ?? activeTheme;
  const pickedSet = useMemo(() => new Set(picked), [picked]);
  const dimmed = focus != null || pickedSet.size > 0;

  if (placed.length === 0) return null;
  return (
    <div className="relative">
      <svg
        viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
        className="h-auto w-full select-none"
        role="img"
        aria-label={t("themeMapLabel", {
          decisions: placed.length,
          themes: themes.length,
        })}
        onMouseLeave={() => setHovered(null)}
      >
        {placed.map((p) => {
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
              className={cn(
                "cursor-pointer transition-[fill,opacity]",
                first ? "stroke-foreground" : "stroke-background",
                active
                  ? "fill-primary"
                  : dimmed
                  ? "fill-muted-foreground opacity-25"
                  : "fill-muted-foreground opacity-55",
              )}
              strokeWidth={first ? 2.5 : active ? 2 : 1}
              onMouseEnter={() => setHovered(p)}
              onClick={() => onPick?.(p)}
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
