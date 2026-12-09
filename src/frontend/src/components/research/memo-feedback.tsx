import { Flag, MessageSquare, ThumbsDown, ThumbsUp } from "lucide-react";
import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { useMemoFeedback } from "@/hooks/use-memo-feedback";
import type { MemoLabels } from "@/lib/research-labels";

/** Must match the server's limit (docs/legal-research.md, feedback). */
export const FEEDBACK_COMMENT_MAX_LENGTH = 2000;

const TEXT = {
  question: "Was this memo useful?",
  useful: "Useful",
  notUseful: "Not useful",
  addComment: "Add a comment",
  editComment: "Edit comment",
  commentLabel: "Comment for the LiteRev team",
  commentPlaceholder:
    "What was missing or wrong? A decision, a provision, an amount…",
  disclosure:
    "The LiteRev team reads your rating, comment and decisions marked as not relevant, with the question, to improve the assistant.",
  save: "Save comment",
  saving: "Saving…",
  cancel: "Cancel",
  saved: "Thank you: your feedback helps improve the research.",
  notRelevant: "Not relevant",
  notRelevantHint: "Mark this decision as not relevant to the question",
  flagged: (count: number) =>
    `${count} decision${count === 1 ? "" : "s"} marked as not relevant.`,
};

/**
 * "Not relevant" on a decision card, its accessible name naming the decision
 * (`citation`); renders nothing without feedback.
 */
export function NotRelevantToggle({
  decisionId,
  citation,
  labels,
}: {
  decisionId: string;
  citation: string;
  /** The memo's labels: the toggle sits inside the memo, in its language. */
  labels?: MemoLabels;
}) {
  const context = useMemoFeedback();
  if (!context || !decisionId) return null;
  const { feedback, save } = context;
  const flagged = feedback.not_relevant.includes(decisionId);
  const name = labels?.notRelevant ?? TEXT.notRelevant;
  return (
    <Button
      variant="ghost"
      size="sm"
      aria-pressed={flagged}
      aria-label={
        citation ? `${name}${labels?.colon ?? ": "}${citation}` : name
      }
      title={labels?.notRelevantHint ?? TEXT.notRelevantHint}
      onClick={() =>
        void save({
          not_relevant: flagged
            ? feedback.not_relevant.filter((id) => id !== decisionId)
            : [...feedback.not_relevant, decisionId],
        })
      }
      className={flagged ? "text-warning hover:text-warning" : undefined}
    >
      <Flag className={flagged ? "fill-current" : undefined} aria-hidden />
      {name}
    </Button>
  );
}

/**
 * A small panel at the end of the memo: useful / not useful, an optional
 * comment and how many decisions were marked as not relevant.
 */
export function MemoFeedbackPanel() {
  const context = useMemoFeedback();
  const headingId = useId();
  const commentId = useId();
  const disclosureId = useId();
  const [draft, setDraft] = useState<string | null>(null);
  const [savingComment, setSavingComment] = useState(false);

  if (!context) return null;
  const { feedback, save } = context;
  const rate = (rating: 1 | -1) => {
    const next = feedback.rating === rating ? null : rating;
    void save({ rating: next });
    // "Not useful" invites a word on what was wrong.
    if (next === -1 && !feedback.comment && draft === null) setDraft("");
  };
  const flagged = feedback.not_relevant.length;

  return (
    <Card className="print:hidden">
      <CardContent className="space-y-3 p-4 sm:px-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <p id={headingId} className="text-sm font-medium text-foreground">
            {TEXT.question}
          </p>
          <div
            role="group"
            aria-labelledby={headingId}
            className="flex flex-wrap items-center gap-1.5"
          >
            <Button
              variant={feedback.rating === 1 ? "secondary" : "ghost"}
              size="sm"
              aria-pressed={feedback.rating === 1}
              onClick={() => rate(1)}
            >
              <ThumbsUp aria-hidden /> {TEXT.useful}
            </Button>
            <Button
              variant={feedback.rating === -1 ? "secondary" : "ghost"}
              size="sm"
              aria-pressed={feedback.rating === -1}
              onClick={() => rate(-1)}
            >
              <ThumbsDown aria-hidden /> {TEXT.notUseful}
            </Button>
            {draft === null && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setDraft(feedback.comment)}
              >
                <MessageSquare aria-hidden />
                {feedback.comment ? TEXT.editComment : TEXT.addComment}
              </Button>
            )}
          </div>
        </div>
        <p id={disclosureId} className="text-xs text-muted-foreground">
          {TEXT.disclosure}
        </p>

        {draft !== null ? (
          <form
            className="space-y-2"
            onSubmit={async (event) => {
              event.preventDefault();
              if (savingComment) return;
              setSavingComment(true);
              // The editor stays open until the comment is saved: a failed
              // save must not lose what was typed.
              const saved = await save({ comment: draft.trim() });
              setSavingComment(false);
              if (saved) setDraft(null);
            }}
          >
            <label
              htmlFor={commentId}
              className="text-xs font-medium text-foreground"
            >
              {TEXT.commentLabel}
            </label>
            <Textarea
              id={commentId}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              maxLength={FEEDBACK_COMMENT_MAX_LENGTH}
              placeholder={TEXT.commentPlaceholder}
              aria-describedby={disclosureId}
              rows={3}
            />
            <div className="flex justify-end gap-2">
              <Button
                type="button"
                variant="ghost"
                size="sm"
                onClick={() => setDraft(null)}
              >
                {TEXT.cancel}
              </Button>
              <Button type="submit" size="sm" disabled={savingComment}>
                {savingComment ? TEXT.saving : TEXT.save}
              </Button>
            </div>
          </form>
        ) : (
          feedback.comment && (
            <p className="whitespace-pre-line border-l-2 pl-3 text-sm text-muted-foreground">
              {feedback.comment}
            </p>
          )
        )}

        {(flagged > 0 || feedback.updated_at) && (
          <p className="text-xs text-muted-foreground" role="status">
            {flagged > 0 && `${TEXT.flagged(flagged)} `}
            {feedback.updated_at && TEXT.saved}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
