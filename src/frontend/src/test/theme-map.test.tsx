import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

import type { ClusterSummaryItem, MapPoint } from "@/api/project-overview";
import { ThemeMap } from "@/components/project/theme-map";

function theme(id: number, label: string): ClusterSummaryItem {
  return {
    cluster_id: id,
    cluster_order: id,
    topic: label,
    label,
    keywords: "",
    topic_label: label,
    topic_color: "",
    summary_text: "",
    total_documents: 2,
    representative_document: null,
  };
}

function point(id: number, cluster: number, x: number, y: number): MapPoint {
  return {
    document_id: id,
    x,
    y,
    cluster_id: cluster,
    source: "atf",
    record_key: `k${id}`,
    citation: `ATF 146 IV ${id}`,
    language: id % 2 ? "fr" : "de",
    year: 2020,
  };
}

const points = [
  point(1, 10, 0, 0),
  point(2, 10, 0.1, 0.1),
  point(3, 20, 5, 5),
  point(4, 20, 5.1, 5.2),
];
const themes = [theme(10, "Tort moral"), theme(20, "Frais de défense")];

describe("ThemeMap", () => {
  it("titles each theme where its decisions sit and names a dot on hover", () => {
    const open = vi.fn();
    const { container } = render(
      <ThemeMap
        points={points}
        themes={themes}
        activeTheme={null}
        onActiveTheme={() => {}}
        onOpenDecision={open}
      />,
    );
    expect(
      screen.getByRole("img", { name: /4 décisions en 2 thèmes/ }),
    ).toBeInTheDocument();
    expect(screen.getByText("Tort moral")).toBeInTheDocument();
    expect(screen.getByText("Frais de défense")).toBeInTheDocument();

    const dots = container.querySelectorAll("circle");
    expect(dots).toHaveLength(4);
    fireEvent.mouseEnter(dots[2]);
    expect(screen.getByText("ATF 146 IV 3 · 2020")).toBeInTheDocument();
    fireEvent.click(dots[2]);
    expect(open).toHaveBeenCalledWith(expect.objectContaining(points[2]));
  });

  it("draws the active theme in the accent colour", () => {
    const { container } = render(
      <ThemeMap
        points={points}
        themes={themes}
        activeTheme={20}
        onActiveTheme={() => {}}
      />,
    );
    const accented = container.querySelectorAll("circle.fill-primary");
    expect(accented).toHaveLength(2);
  });

  it("draws nothing without decisions", () => {
    const { container } = render(
      <ThemeMap
        points={[]}
        themes={[]}
        activeTheme={null}
        onActiveTheme={() => {}}
      />,
    );
    expect(container.querySelector("svg")).toBeNull();
  });
});
