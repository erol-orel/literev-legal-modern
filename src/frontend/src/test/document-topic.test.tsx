import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { DocumentTopic } from "@/components/project/document-topic";
import { formatPercent } from "@/lib/utils";

const KEYWORDS = "bail, congé, locataire, bailleur, résiliation";

describe("DocumentTopic", () => {
  it("shows the label with the keywords as visible secondary text", () => {
    render(
      <DocumentTopic
        topic="Topic 1 : Congé abusif du bailleur"
        keywords={KEYWORDS}
        color="#ff00ff"
        score={87.25}
      />,
    );

    expect(
      screen.getByText("Topic 1 : Congé abusif du bailleur"),
    ).toBeInTheDocument();
    expect(
      screen.getByText(`Score thématique ${formatPercent(87.3, 1)}`),
    ).toBeInTheDocument();
    // Plain text, not a hover-only title: reachable without a pointer.
    const keywords = screen.getByText(KEYWORDS, { exact: false });
    expect(keywords).toHaveTextContent(`Mots-clés : ${KEYWORDS}`);
    expect(keywords).toBeVisible();
    expect(document.querySelector("[title]")).toBeNull();
  });

  it("does not repeat the keywords when the badge already shows them", () => {
    render(<DocumentTopic topic={`Topic 2 : ${KEYWORDS}`} keywords="" />);

    expect(screen.getByText(`Topic 2 : ${KEYWORDS}`)).toBeInTheDocument();
    expect(screen.queryByText("Mots-clés :")).not.toBeInTheDocument();
    expect(
      screen.getByText(`Score thématique ${formatPercent(0)}`),
    ).toBeInTheDocument();
  });
});
