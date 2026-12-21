import { fireEvent, render, screen, within } from "@testing-library/react";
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
        onPick={open}
      />,
    );
    expect(
      screen.getByRole("group", { name: /4 décisions en 2 thèmes/ }),
    ).toBeInTheDocument();
    // Titled on the map and in the legend.
    expect(screen.getAllByText("Tort moral")).toHaveLength(2);
    expect(screen.getAllByText("Frais de défense")).toHaveLength(2);

    const dots = container.querySelectorAll("circle");
    expect(dots).toHaveLength(4);
    fireEvent.mouseEnter(dots[2]);
    expect(screen.getByText("ATF 146 IV 3 · 2020")).toBeInTheDocument();
    fireEvent.click(dots[2]);
    expect(open).toHaveBeenCalledWith(expect.objectContaining(points[2]));
  });

  it("colours each theme, keeps the others faint and lists them in a legend", () => {
    const onActive = vi.fn();
    const { container } = render(
      <ThemeMap
        points={points}
        themes={themes}
        activeTheme={20}
        onActiveTheme={onActive}
      />,
    );
    const dots = [...container.querySelectorAll("circle")];
    expect(dots.map((dot) => dot.style.fill)).toEqual([
      "var(--theme-1)",
      "var(--theme-1)",
      "var(--theme-2)",
      "var(--theme-2)",
    ]);
    expect(container.querySelectorAll("circle.opacity-100")).toHaveLength(2);
    expect(container.querySelectorAll("circle.opacity-20")).toHaveLength(2);

    const legend = screen.getByRole("list", { name: "Légende des thèmes" });
    const entry = within(legend).getByRole("button", { name: /Tort moral/ });
    fireEvent.mouseEnter(entry);
    expect(onActive).toHaveBeenCalledWith(10);
  });

  it("lets the keyboard go through the decisions and pick one", async () => {
    const open = vi.fn();
    render(
      <ThemeMap
        points={points}
        themes={themes}
        activeTheme={null}
        onActiveTheme={() => {}}
        onPick={open}
      />,
    );
    const dots = screen.getAllByRole("button", { name: /ATF 146 IV/ });
    expect(dots).toHaveLength(4);
    // One tab stop on the map.
    expect(
      dots.filter((dot) => dot.getAttribute("tabindex") === "0"),
    ).toHaveLength(1);
    expect(
      screen.getByRole("button", { name: "ATF 146 IV 1 · 2020, Tort moral" }),
    ).toHaveAttribute("tabindex", "0");

    // The legend entry of a theme moves to its first decision.
    const legend = screen.getByRole("list", { name: "Légende des thèmes" });
    fireEvent.click(
      within(legend).getByRole("button", { name: /Frais de défense/ }),
    );
    const third = screen.getByRole("button", {
      name: "ATF 146 IV 3 · 2020, Frais de défense",
    });
    expect(third).toHaveFocus();
    expect(screen.getByText("ATF 146 IV 3 · 2020")).toBeInTheDocument();

    fireEvent.keyDown(third, { key: "ArrowRight" });
    const fourth = screen.getByRole("button", {
      name: "ATF 146 IV 4 · 2020, Frais de défense",
    });
    expect(fourth).toHaveFocus();
    expect(fourth).toHaveAttribute("tabindex", "0");
    fireEvent.keyDown(fourth, { key: "Enter" });
    expect(open).toHaveBeenCalledWith(expect.objectContaining(points[3]));

    // The legend's buttons are actions, not toggles that change nothing.
    for (const entry of within(legend).getAllByRole("button")) {
      expect(entry).not.toHaveAttribute("aria-pressed");
    }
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
