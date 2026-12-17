import { describe, expect, it } from "vitest";

import type { MapPoint } from "@/api/project-overview";
import { placePoints, themeAreas } from "@/lib/theme-areas";

function point(id: number, x: number, y: number, cluster = 1): MapPoint {
  return {
    document_id: id,
    x,
    y,
    cluster_id: cluster,
    source: "atf",
    record_key: `k${id}`,
    citation: `ATF ${id}`,
    language: "fr",
    year: 2020,
  };
}

describe("theme map geometry", () => {
  it("keeps a far-off decision from shrinking the others", () => {
    const points = Array.from({ length: 99 }, (_, i) =>
      point(i, i % 10, Math.floor(i / 10)),
    );
    points.push(point(99, 1000, 1000));
    const placed = placePoints(points, 720, 420, 28);
    const xs = placed.slice(0, 99).map((p) => p.px);
    // The 99 close decisions still span most of the width.
    expect(Math.max(...xs) - Math.min(...xs)).toBeGreaterThan(500);
    // The far-off one sits on the edge of the frame.
    expect(placed[99].px).toBe(720 - 28);
    expect(placed[99].py).toBe(28);
  });

  it("frames a few decisions by their whole spread", () => {
    const placed = placePoints([point(1, 0, 0), point(2, 10, 5)], 100, 60, 10);
    expect(placed.map((p) => [p.px, p.py])).toEqual([
      [10, 50],
      [90, 10],
    ]);
  });

  it("draws each theme around its central decisions", () => {
    const square = [
      point(1, 0, 0),
      point(2, 10, 0),
      point(3, 10, 10),
      point(4, 0, 10),
      point(5, 5, 5),
      point(6, 100, 100, 2),
    ];
    const placed = placePoints(square, 200, 200, 0);
    const [first, second] = themeAreas(placed, [1, 2, 3]);
    expect(first.id).toBe(1);
    // The centre point is inside the hull, not one of its corners.
    expect(first.hull).toHaveLength(4);
    expect(second.hull).toHaveLength(1);
    expect(themeAreas(placed, [3])).toEqual([]);
  });
});
