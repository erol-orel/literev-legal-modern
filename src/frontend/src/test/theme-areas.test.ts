import { describe, expect, it } from "vitest";

import type { MapPoint } from "@/api/project-overview";
import {
  closeGaps,
  placePoints,
  themeAreas,
  titleY,
} from "@/lib/theme-areas";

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
  it("brings a far-off group near the others instead of shrinking them", () => {
    const points = Array.from({ length: 99 }, (_, i) =>
      point(i, i % 10, Math.floor(i / 10)),
    );
    points.push(point(99, 1000, 1000));
    const placed = placePoints(points, 720, 420, 28);
    const xs = placed.slice(0, 99).map((p) => p.px);
    // The 99 close decisions still span two thirds of the width.
    expect(Math.max(...xs) - Math.min(...xs)).toBeGreaterThan(440);
    // The far-off one stays beyond them, at the corner of the frame.
    expect(placed[99].px).toBeCloseTo(720 - 28);
    expect(placed[99].py).toBeCloseTo(28);
  });

  it("closes the empty bands of an axis and keeps its order", () => {
    const values = [0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 100];
    const moved = closeGaps(values);
    expect(moved.slice(0, 10)).toEqual([0, 1, 2, 3, 4, 5, 6, 7, 8, 9]);
    // The band of 91 shrinks to four typical bands.
    expect(moved[10]).toBe(13);
    expect(closeGaps([3, 3, 3])).toEqual([0, 0, 0]);
  });

  it("spreads near-identical decisions so that each shows", () => {
    const points = Array.from({ length: 60 }, (_, i) =>
      point(i, i % 10, Math.floor(i / 10)),
    );
    for (let i = 60; i < 76; i++) points.push(point(i, 20, 20.001 * (i % 2), 2));
    const placed = placePoints(points, 720, 420, 28).slice(60);
    const distances = placed.flatMap((a, i) =>
      placed.slice(i + 1).map((b) => Math.hypot(a.px - b.px, a.py - b.py)),
    );
    expect(Math.min(...distances)).toBeGreaterThan(3);
  });

  it("titles a low area above it, a tall one in its middle", () => {
    const low: [number, number][] = [
      [100, 200],
      [120, 204],
    ];
    expect(titleY(low, 202, 18, 22)).toBe(200 - 11 - 9);
    // At the top of the map, below it.
    expect(titleY([[100, 10]], 10, 18, 22)).toBe(10 + 11 + 9);
    expect(
      titleY(
        [
          [0, 0],
          [0, 100],
        ],
        50,
        18,
        22,
      ),
    ).toBe(50);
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
