import { Flag, MessageSquare, ThumbsDown, ThumbsUp } from "lucide-react";
import { useId, useState } from "react";

import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Textarea } from "@/components/ui/textarea";
import { useMemoFeedback } from "@/hooks/use-memo-feedback";
import { researchMessages } from "@/i18n/messages/research";
import { useT } from "@/i18n/use-t";
import type { MemoLabels } from "@/lib/research-labels";

/** Must match the server's limit (docs/legal-research.md, feedback). */
export const FEEDBACK_COMMENT_MAX_LENGTH = 2000;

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
  const t = useT(researchMessages);
  const context = useMemoFeedback();
  if (!context || !decisionId) return null;
  const { feedback, save } = context;
  const flagged = feedback.not_relevant.includes(decisionId);
  const name = labels?.notRelevant ?? t("notRelevant");
  return (
    <Button
      variant="ghost"
      size="sm"
      aria-pressed={flagged}
      aria-label={
        citation ? `${name}${labels?.colon ?? ": "}${citation}` : name
      }
      title={labels?.notRelevantHint ?? t("notRelevantHint")}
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
  const t = useT(researchMessages);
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
            {t("feedbackQuestion")}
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
              <ThumbsUp aria-hidden /> {t("useful")}
            </Button>
            <Button
              variant={feedback.rating === -1 ? "secondary" : "ghost"}
              size="sm"
              aria-pressed={feedback.rating === -1}
              onClick={() => rate(-1)}
            >
              <ThumbsDown aria-hidden /> {t("notUseful")}
            </Button>
            {draft === null && (
              <Button
                variant="ghost"
                size="sm"
                onClick={() => setDraft(feedback.comment)}
              >
                <MessageSquare aria-hidden />
                {t(feedback.comment ? "editComment" : "addComment")}
              </Button>
            )}
          </div>
        </div>
        <p id={disclosureId} className="text-xs text-muted-foreground">
          {t("feedbackDisclosure")}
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
              {t("commentLabel")}
            </label>
            <Textarea
              id={commentId}
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              maxLength={FEEDBACK_COMMENT_MAX_LENGTH}
              placeholder={t("commentPlaceholder")}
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
                {t("cancel")}
              </Button>
              <Button type="submit" size="sm" disabled={savingComment}>
                {t(savingComment ? "saving" : "saveComment")}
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
            {flagged > 0 && `${t("flaggedCount", { count: flagged })} `}
            {feedback.updated_at && t("feedbackSaved")}
          </p>
        )}
      </CardContent>
    </Card>
  );
}
