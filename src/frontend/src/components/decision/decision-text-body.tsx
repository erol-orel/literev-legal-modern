import { Fragment, memo } from "react";
import { Link } from "react-router";

import type { DecisionLink, SectionKey } from "@/api/decisions";
import { DECISION_LINK_STATE, decisionPath } from "@/api/research";
import { StatuteLink } from "@/components/decision/statute-link";
import {
  groupByLink,
  textPieces,
  type TextAnchor,
  type TextLink,
  type TextPiece,
} from "@/lib/decision-text";
import type { TextMatch } from "@/lib/text-search";
import { cn } from "@/lib/utils";

/** How a reference in the text shows that it opens something. */
const LINK_CLASS =
  "rounded-sm text-primary-text underline decoration-primary/40 decoration-dotted underline-offset-2 hover:decoration-solid focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring";

function PieceContent({
  piece,
  current,
}: {
  piece: TextPiece<DecisionLink, SectionKey>;
  current: number;
}) {
  if (piece.match === null) return <>{piece.value}</>;
  // `.legal-prose mark` gives every match its highlight colour; the current
  // one is set apart with the primary colour and a ring.
  return (
    <mark
      data-match={piece.match}
      aria-current={piece.match === current ? "true" : undefined}
      className={cn(
        "rounded-sm px-0.5",
        piece.match === current && "bg-primary/25! ring-2 ring-primary/60",
      )}
    >
      {piece.value}
    </mark>
  );
}

/**
 * The nodes of a decision's text: find-in-text matches as `<mark>`, cited
 * decisions as links to the viewer, statute articles as popovers, and an
 * empty anchor (`id={anchorId(key)}`) where each known section starts.
 * Long decisions render thousands of nodes: memoized, so they are rebuilt
 * only when the matches, the current match or the markers change.
 */
export const DecisionTextBody = memo(function DecisionTextBody({
  text,
  matches,
  current,
  links,
  anchors,
  language,
  anchorId,
}: {
  text: string;
  /** Find-in-text matches (UTF-16 offsets, sorted, not overlapping). */
  matches: TextMatch[];
  current: number;
  /** Links (UTF-16 offsets, sorted, not overlapping). */
  links: TextLink<DecisionLink>[];
  anchors: TextAnchor<SectionKey>[];
  language: string;
  anchorId: (key: SectionKey) => string;
}) {
  const groups = groupByLink(textPieces(text, matches, links, anchors));
  const nodes = groups.map((group, index) => {
    const content = group.pieces.map((piece) => (
      <Fragment key={piece.start}>
        {piece.anchors.map((key) => (
          <span
            key={key}
            id={anchorId(key)}
            data-section={key}
            // Focus target of the section links.
            tabIndex={-1}
            className="scroll-mt-40 outline-hidden"
          />
        ))}
        <PieceContent piece={piece} current={current} />
      </Fragment>
    ));
    const target = group.target;
    if (target?.kind === "decision") {
      return (
        <Link
          key={index}
          to={decisionPath(target.source, target.record_key)}
          state={DECISION_LINK_STATE}
          className={LINK_CLASS}
          data-link="decision"
        >
          {content}
        </Link>
      );
    }
    if (target?.kind === "statute") {
      return (
        <StatuteLink
          key={index}
          link={target}
          language={language}
          className={LINK_CLASS}
        >
          {content}
        </StatuteLink>
      );
    }
    return <Fragment key={index}>{content}</Fragment>;
  });
  return <>{nodes}</>;
});
