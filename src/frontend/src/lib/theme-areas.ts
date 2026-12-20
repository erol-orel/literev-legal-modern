import type { MapPoint } from "@/api/project-overview";

/**
 * The geometry of the theme map (`components/project/theme-map.tsx`): the
 * frame the decisions are drawn in and each theme's area.
 */

/** The widest empty band kept between two decisions on an axis, as a
 * share of the spread of the middle 80 % of them: a far-off group of
 * decisions is brought near the others instead of shrinking every theme. */
export const GAP_SHARE = 0.06;
/** Decisions this close (px) are spread around their centre, so a group of
 * near-identical decisions shows how many it holds. */
export const STACK_PX = 3;
/** Distance (px) between the decisions of such a group. */
export const SPREAD_PX = 5;
/** Share of a theme's decisions, closest to its centre, its area covers. */
export const AREA_SHARE = 0.8;

export interface Placed extends MapPoint {
  px: number;
  py: number;
}

export interface Area {
  id: number;
  /** The convex hull of the theme's central decisions. */
  hull: [number, number][];
  /** Where its title sits: the centre of its central decisions. */
  x: number;
  y: number;
}

export function quantile(sorted: number[], q: number): number {
  if (sorted.length === 0) return 0;
  const at = (sorted.length - 1) * q;
  const low = Math.floor(at);
  const high = Math.ceil(at);
  return sorted[low] + (sorted[high] - sorted[low]) * (at - low);
}

function median(values: number[]): number {
  return quantile(
    [...values].sort((a, b) => a - b),
    0.5,
  );
}

/** The convex hull of `points` (Andrew's monotone chain). */
function convexHull(points: [number, number][]): [number, number][] {
  const sorted = [...points].sort((a, b) => a[0] - b[0] || a[1] - b[1]);
  if (sorted.length < 3) return sorted;
  const cross = (
    o: [number, number],
    a: [number, number],
    b: [number, number],
  ) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
  const half = (list: [number, number][]) => {
    const out: [number, number][] = [];
    for (const point of list) {
      while (
        out.length >= 2 &&
        cross(out[out.length - 2], out[out.length - 1], point) <= 0
      )
        out.pop();
      out.push(point);
    }
    out.pop();
    return out;
  };
  return [...half(sorted), ...half([...sorted].reverse())];
}

/** Each theme's area: the hull of its decisions closest to its centre. */
export function themeAreas(placed: Placed[], ids: number[]): Area[] {
  return ids.flatMap((id) => {
    const members = placed.filter((p) => p.cluster_id === id);
    if (members.length === 0) return [];
    const cx = median(members.map((p) => p.px));
    const cy = median(members.map((p) => p.py));
    const distance = (p: Placed) => Math.hypot(p.px - cx, p.py - cy);
    const limit = quantile(members.map(distance).sort((a, b) => a - b), AREA_SHARE);
    const core = members.filter((p) => distance(p) <= limit);
    return [
      {
        id,
        hull: convexHull(core.map((p) => [p.px, p.py])),
        x: cx,
        y: cy,
      },
    ];
  });
}


/**
 * Each value of an axis moved so that no empty band between two decisions
 * is wider than `GAP_SHARE` of the middle 80 % of their spread (and never
 * narrower than four times the typical band, so that a small map keeps its
 * shape). The order of the decisions on the axis is kept.
 */
export function closeGaps(values: number[]): number[] {
  const sorted = [...values].sort((a, b) => a - b);
  const gaps = sorted
    .slice(1)
    .map((value, index) => value - sorted[index])
    .filter((gap) => gap > 0)
    .sort((a, b) => a - b);
  const widest = Math.max(
    GAP_SHARE * (quantile(sorted, 0.9) - quantile(sorted, 0.1)),
    4 * quantile(gaps, 0.5),
  );
  const moved = new Map<number, number>();
  let at = 0;
  sorted.forEach((value, index) => {
    if (index > 0) at += Math.min(value - sorted[index - 1], widest);
    moved.set(value, at);
  });
  return values.map((value) => moved.get(value) ?? 0);
}

/** The golden angle, for spreading a group of decisions on a sunflower. */
const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));

/** Groups of decisions closer than `STACK_PX` spread around their centre. */
function spreadStacks(placed: Placed[]): Placed[] {
  const cells = new Map<string, number[]>();
  placed.forEach((p, index) => {
    const key = `${Math.round(p.px / STACK_PX)}|${Math.round(p.py / STACK_PX)}`;
    cells.set(key, [...(cells.get(key) ?? []), index]);
  });
  const out = [...placed];
  for (const members of cells.values()) {
    if (members.length < 2) continue;
    const cx = members.reduce((sum, i) => sum + placed[i].px, 0) / members.length;
    const cy = members.reduce((sum, i) => sum + placed[i].py, 0) / members.length;
    members.forEach((i, k) => {
      const radius = SPREAD_PX * Math.sqrt(k);
      out[i] = {
        ...placed[i],
        px: cx + radius * Math.cos(k * GOLDEN_ANGLE),
        py: cy + radius * Math.sin(k * GOLDEN_ANGLE),
      };
    });
  }
  return out;
}

/**
 * The decisions placed in a `width` x `height` frame with `pad` around it:
 * the empty bands closed (`closeGaps`), the frame fitted to them, and the
 * near-identical decisions spread (`spreadStacks`).
 */
export function placePoints(
  points: MapPoint[],
  width: number,
  height: number,
  pad: number,
): Placed[] {
  const xs = closeGaps(points.map((p) => p.x));
  const ys = closeGaps(points.map((p) => p.y));
  const spanX = Math.max(...xs) || 1;
  const spanY = Math.max(...ys) || 1;
  return spreadStacks(
    points.map((p, index) => ({
      ...p,
      px: pad + (xs[index] / spanX) * (width - 2 * pad),
      py: pad + ((spanY - ys[index]) / spanY) * (height - 2 * pad),
    })),
  );
}

/**
 * Where a theme's title sits: in the middle of its area, or, for an area
 * too low to hold it beside its decisions (`labelHeight` high, the area
 * drawn `areaPad` wide around its hull), just above it (below it at the
 * top of the map), so that the title never hides them.
 */
export function titleY(
  hull: [number, number][],
  centre: number,
  labelHeight: number,
  areaPad: number,
): number {
  if (hull.length === 0) return centre;
  const top = Math.min(...hull.map(([, y]) => y));
  const bottom = Math.max(...hull.map(([, y]) => y));
  if (bottom - top >= 3 * labelHeight) return centre;
  const above = top - areaPad / 2 - labelHeight / 2;
  return above >= labelHeight / 2
    ? above
    : bottom + areaPad / 2 + labelHeight / 2;
}
