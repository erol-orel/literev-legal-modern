import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState, type ReactElement } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { SourcePicker } from "@/components/search/source-picker";
import type { Source } from "@/lib/context";
import { formatDate, formatNumber } from "@/lib/utils";
import {
  describeSources,
  groupSources,
  matchesSource,
  normalizeText,
} from "@/lib/sources";

import { SOURCES } from "./fixtures/sources";
import { mockFetch } from "./mock-fetch";

/** Render with a query client of its own (the picker fetches freshness). */
function renderPicker(ui: ReactElement) {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>{ui}</QueryClientProvider>,
  );
}

function Harness({
  initial = [],
  onChange,
}: {
  initial?: string[];
  onChange?: (next: string[]) => void;
}) {
  const [value, setValue] = useState(initial);
  return (
    <SourcePicker
      sources={SOURCES}
      value={value}
      onChange={(next) => {
        setValue(next);
        onChange?.(next);
      }}
    />
  );
}

function summary(): string {
  return screen.getByText(/sources sélectionnées/).textContent ?? "";
}

/** Bodies that are not courts, as Django sends them after the courts. */
const PRACTICE: Source[] = [
  {
    value: "ch_br",
    label: "Confédération — Conseil fédéral, décisions sur recours (Bundesrat)",
    level: "administrative",
    canton: "CH",
    languages: ["fr", "de", "it"],
    available: true,
  },
  {
    value: "lu_rr",
    label: "Lucerne — Conseil d'État (Regierungsrat)",
    level: "administrative",
    canton: "LU",
    languages: ["de"],
    available: true,
  },
  {
    value: "ta_sst",
    label: "Arbitrage — Tribunal du sport suisse (Schweizer Sportgericht)",
    level: "arbitration",
    canton: "",
    languages: ["fr", "de", "it"],
    available: true,
  },
];

describe("source helpers", () => {
  it("groups by level and sorts cantons by French name", () => {
    const groups = groupSources(SOURCES);
    expect(groups.federal.map((s) => s.value)).toEqual([
      "bundesgericht",
      "atf",
    ]);
    expect(groups.cantons.map((g) => `${g.name} (${g.canton})`)).toEqual([
      "Genève (GE)",
      "Vaud (VD)",
      "Zurich (ZH)",
    ]);
    // Server order is kept inside a canton.
    expect(groups.cantons[0].sources.map((s) => s.value)).toEqual([
      "chambre_administrative",
      "chambre_penale",
      "ge_tp",
    ]);
    expect(groups.international.map((s) => s.value)).toEqual(["echr"]);
  });

  it("keeps the bodies that are not courts out of the court groups", () => {
    const groups = groupSources([...SOURCES, ...PRACTICE]);
    expect(groups.administrative.map((s) => s.value)).toEqual([
      "ch_br",
      "lu_rr",
    ]);
    expect(groups.arbitration.map((s) => s.value)).toEqual(["ta_sst"]);
    expect(groups.federal.map((s) => s.value)).toEqual([
      "bundesgericht",
      "atf",
    ]);
    expect(groups.cantons.map((g) => g.canton)).toEqual(["GE", "VD", "ZH"]);
  });

  it("matches labels, keys and canton names without accents", () => {
    expect(normalizeText("Genève")).toBe("geneve");
    const chamber = SOURCES[1];
    expect(matchesSource(chamber, "geneve")).toBe(true);
    expect(matchesSource(chamber, "GE penale")).toBe(true);
    expect(matchesSource(chamber, "vaud")).toBe(false);
    expect(matchesSource(SOURCES[4], "zh_og")).toBe(true);
    expect(matchesSource(SOURCES[4], "  ")).toBe(true);
  });

  it("matches German, Italian and Romansh canton names", () => {
    const geneva = SOURCES[1];
    const zurich = SOURCES[4];
    expect(matchesSource(geneva, "Genf")).toBe(true);
    expect(matchesSource(geneva, "ginevra")).toBe(true);
    expect(matchesSource(zurich, "Zürich")).toBe(true);
    expect(matchesSource(zurich, "zurigo obergericht")).toBe(true);
    const basel = { ...zurich, canton: "BS", label: "Bâle-Ville — Cour" };
    expect(matchesSource(basel, "basel")).toBe(true);
    const grisons = { ...zurich, canton: "GR", label: "Grisons — Tribunal" };
    expect(matchesSource(grisons, "graubunden")).toBe(true);
    expect(matchesSource(grisons, "Grigioni")).toBe(true);
    const valais = { ...zurich, canton: "VS", label: "Valais — Tribunal" };
    expect(matchesSource(valais, "wallis")).toBe(true);
    expect(matchesSource(valais, "luzern")).toBe(false);
  });

  it("describes a selection briefly", () => {
    expect(describeSources(["atf", "unknown"], SOURCES)).toBe(
      "Tribunal fédéral — arrêts principaux (ATF), unknown",
    );
    expect(
      describeSources(["atf", "zh_og", "zh_vg", "vd_tc", "ge_tp"], SOURCES, 2),
    ).toBe(
      "Tribunal fédéral — arrêts principaux (ATF), Zurich — Tribunal supérieur (Obergericht) +3 autres",
    );
  });
});

describe("SourcePicker", () => {
  beforeEach(() => {
    // Freshness unknown unless a test says otherwise.
    mockFetch(() => ({ status: 503, body: {} }));
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("shows federal, cantonal and international groups with counts", () => {
    renderPicker(<Harness initial={["chambre_administrative"]} />);
    expect(summary()).toBe("1 sur 9 sources sélectionnées");
    expect(
      screen.getByRole("region", { name: "Tribunaux fédéraux" }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("region", { name: "Tribunaux internationaux" }),
    ).toBeInTheDocument();
    const cantonal = screen.getByRole("region", { name: "Tribunaux cantonaux" });
    // Cantons with a selected court start expanded, the others collapsed.
    expect(
      within(cantonal).getByRole("button", { name: /^Genève \(GE\)/ }),
    ).toHaveAttribute("aria-expanded", "true");
    expect(
      within(cantonal).getByRole("button", { name: /^Zurich \(ZH\)/ }),
    ).toHaveAttribute("aria-expanded", "false");
    expect(screen.getByText(/Obergericht/)).not.toBeVisible();
    expect(
      screen.getByRole("checkbox", { name: "Sélectionner tous les tribunaux du canton Genève" }),
    ).toBePartiallyChecked();
  });

  it("points every canton toggle at its rendered list", () => {
    renderPicker(<Harness />);
    const toggle = screen.getByRole("button", { name: /^Zurich \(ZH\)/ });
    const list = document.getElementById(
      toggle.getAttribute("aria-controls") ?? "",
    );
    expect(list).not.toBeNull();
    expect(list).not.toBeVisible();
  });

  it("lists administrative practice and arbitration apart, as not courts", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderPicker(
      <SourcePicker
        sources={[...SOURCES, ...PRACTICE]}
        value={["atf"]}
        onChange={onChange}
      />,
    );
    const practice = screen.getByRole("region", {
      name: "Pratique administrative",
    });
    expect(
      within(practice).getByText("Pratique administrative"),
    ).toBeInTheDocument();
    expect(within(practice).getByText(/Gouvernements et autorités administratives, pas des tribunaux : leurs décisions relèvent de la pratique, non de la jurisprudence\./)).toBeInTheDocument();
    expect(within(practice).getByText(/Conseil fédéral/)).toBeInTheDocument();
    expect(within(practice).getByText(/Lucerne/)).toBeInTheDocument();
    const arbitration = screen.getByRole("region", {
      name: "Tribunaux arbitraux",
    });
    expect(within(arbitration).getByText("Arbitrage")).toBeInTheDocument();
    expect(
      within(arbitration).getByText(/Tribunal du sport/),
    ).toBeInTheDocument();
    // The Lucerne government is not one of the cantonal courts.
    const cantonal = screen.getByRole("region", { name: "Tribunaux cantonaux" });
    expect(
      within(cantonal).queryByRole("button", { name: /Lucerne/ }),
    ).not.toBeInTheDocument();
    await user.click(
      screen.getByRole("checkbox", {
        name: "Sélectionner toutes les autorités administratives",
      }),
    );
    expect(onChange).toHaveBeenLastCalledWith(["atf", "ch_br", "lu_rr"]);
  });

  it("does not offer sources missing from this deployment", async () => {
    const user = userEvent.setup();
    const sources = SOURCES.map((source) =>
      source.value === "zh_vg" || source.value === "echr"
        ? { ...source, available: false }
        : source,
    );
    const onChange = vi.fn();
    renderPicker(
      <SourcePicker sources={sources} value={[]} onChange={onChange} />,
    );
    expect(summary()).toBe("0 sur 7 sources sélectionnées");
    expect(
      screen.getByText(
        "2 sources enregistrées ne sont pas importées dans ce déploiement et ne sont pas affichées.",
      ),
    ).toBeInTheDocument();
    expect(screen.queryByText(/Verwaltungsgericht/)).not.toBeInTheDocument();
    expect(
      screen.queryByRole("region", { name: "Tribunaux internationaux" }),
    ).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Tout sélectionner" }));
    expect(onChange).toHaveBeenLastCalledWith(
      sources.filter((s) => s.available !== false).map((s) => s.value),
    );
  });

  it("selects a whole group with its checkbox, in server order", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderPicker(<Harness initial={["zh_og"]} onChange={onChange} />);
    await user.click(
      screen.getByRole("checkbox", { name: "Sélectionner tous les tribunaux fédéraux" }),
    );
    expect(onChange).toHaveBeenLastCalledWith([
      "bundesgericht",
      "atf",
      "zh_og",
    ]);
    expect(
      screen.getByRole("checkbox", { name: "Sélectionner tous les tribunaux fédéraux" }),
    ).toBeChecked();
    await user.click(
      screen.getByRole("checkbox", { name: "Sélectionner tous les tribunaux fédéraux" }),
    );
    expect(onChange).toHaveBeenLastCalledWith(["zh_og"]);
  });

  it("selects every court of a canton and expands it", async () => {
    const user = userEvent.setup();
    renderPicker(<Harness />);
    await user.click(
      screen.getByRole("checkbox", { name: "Sélectionner tous les tribunaux du canton Zurich" }),
    );
    expect(summary()).toBe("2 sur 9 sources sélectionnées");
    await user.click(screen.getByRole("button", { name: /^Zurich \(ZH\)/ }));
    const court = screen.getByRole("checkbox", {
      name: "Zurich — Tribunal supérieur (Obergericht)",
    });
    expect(court).toBeChecked();
    await user.click(court);
    expect(
      screen.getByRole("checkbox", { name: "Sélectionner tous les tribunaux du canton Zurich" }),
    ).toBePartiallyChecked();
    expect(
      screen.getByRole("checkbox", { name: "Sélectionner tous les tribunaux cantonaux" }),
    ).toBePartiallyChecked();
  });

  it("filters courts and selects only the matching ones", async () => {
    const user = userEvent.setup();
    const onChange = vi.fn();
    renderPicker(<Harness onChange={onChange} />);
    await user.type(screen.getByLabelText("Filtrer les sources"), "geneve");
    expect(summary()).toBe(
      "0 sur 9 sources sélectionnées · 3 correspondant à « geneve »",
    );
    expect(screen.getByText("Genève — Tribunal pénal")).toBeInTheDocument();
    expect(screen.queryByText(/Bundesgericht/)).not.toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Sélectionner les résultats" }));
    expect(onChange).toHaveBeenLastCalledWith([
      "chambre_administrative",
      "chambre_penale",
      "ge_tp",
    ]);

    await user.clear(screen.getByLabelText("Filtrer les sources"));
    await user.type(screen.getByLabelText("Filtrer les sources"), "xyz");
    expect(screen.getByText("Aucune source ne correspond à « xyz ».")).toBeInTheDocument();
  });

  it("selects everything, removes a chip and clears", async () => {
    const user = userEvent.setup();
    renderPicker(<Harness />);
    await user.click(screen.getByRole("button", { name: "Tout sélectionner" }));
    expect(summary()).toBe("9 sur 9 sources sélectionnées");
    const chips = screen.getByRole("list", { name: "Sources sélectionnées" });
    expect(within(chips).getByText("+1 autre")).toBeInTheDocument();
    await user.click(
      screen.getByRole("button", { name: "Retirer Chambre Penale" }),
    );
    expect(summary()).toBe("8 sur 9 sources sélectionnées");
    await user.click(screen.getByRole("button", { name: "Effacer" }));
    expect(summary()).toBe("0 sur 9 sources sélectionnées");
    expect(
      screen.queryByRole("list", { name: "Sources sélectionnées" }),
    ).not.toBeInTheDocument();
  });

  it("says when no source is available", () => {
    renderPicker(<SourcePicker sources={[]} value={[]} onChange={() => {}} />);
    expect(screen.getByText("Aucune source n’est disponible.")).toBeInTheDocument();
  });

  it("shows the size and latest decision of each source discreetly", async () => {
    const fetch = mockFetch((url) =>
      url === "/api/project/search/sources/"
        ? {
            body: {
              sources: [
                {
                  ...SOURCES[2],
                  documents: 1234,
                  latest_decision_date: "2026-10-02",
                },
                { ...SOURCES[3], documents: 46, latest_decision_date: null },
                { ...SOURCES[6], documents: null, latest_decision_date: null },
              ],
            },
          }
        : { status: 404, body: {} },
    );
    renderPicker(<Harness />);
    const court = screen.getByRole("checkbox", {
      name: "Tribunal fédéral (Bundesgericht)",
    });
    expect(
      await screen.findByText(
        `${formatNumber(1234)} · ${formatDate("2026-10-02")}`,
      ),
    ).toBeInTheDocument();
    // The checkbox keeps its name; the numbers describe it.
    expect(court).toHaveAccessibleDescription(
      `${formatNumber(1234)} décisions indexées, la plus récente du ${formatDate("2026-10-02")}`,
    );
    expect(screen.getByText("46")).toBeInTheDocument();
    expect(
      screen.getByRole("checkbox", { name: SOURCES[6].label, hidden: true }),
    ).not.toHaveAttribute("aria-describedby");
    expect(fetch).toHaveBeenCalledTimes(1);
  });

  it("works without the freshness", () => {
    renderPicker(<Harness />);
    expect(
      screen.getByRole("checkbox", {
        name: "Tribunal fédéral (Bundesgericht)",
      }),
    ).not.toHaveAttribute("aria-describedby");
  });
});
