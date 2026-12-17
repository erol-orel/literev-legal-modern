import type { MapPoint } from "@/api/project-overview";

/**
 * The geometry of the theme map (`components/project/theme-map.tsx`): the
 * frame the decisions are drawn in and each theme's area.
 */

/** Share of the decisions whose spread sets the frame: a few far-off
 * decisions are drawn at its edge instead of shrinking every theme. */
export const FRAME_QUANTILE = 0.02;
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
 * The decisions placed in a `width` x `height` frame with `pad` around it.
 * From 50 decisions on, the frame spans the 2nd to the 98th percentile of
 * each axis and the decisions beyond sit on its edge.
 */
export function placePoints(
  points: MapPoint[],
  width: number,
  height: number,
  pad: number,
): Placed[] {
  const xs = points.map((p) => p.x).sort((a, b) => a - b);
  const ys = points.map((p) => p.y).sort((a, b) => a - b);
  const q = points.length >= 50 ? FRAME_QUANTILE : 0;
  const [minX, maxX] = [quantile(xs, q), quantile(xs, 1 - q)];
  const [minY, maxY] = [quantile(ys, q), quantile(ys, 1 - q)];
  const spanX = maxX - minX || 1;
  const spanY = maxY - minY || 1;
  const clamp = (v: number) => Math.min(1, Math.max(0, v));
  return points.map((p) => ({
    ...p,
    px: pad + clamp((p.x - minX) / spanX) * (width - 2 * pad),
    py: pad + clamp((maxY - p.y) / spanY) * (height - 2 * pad),
  }));
}
