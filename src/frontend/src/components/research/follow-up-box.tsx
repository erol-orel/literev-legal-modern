import { CornerDownRight, MessageSquarePlus } from "lucide-react";
import { useId, useRef, useState, type FormEvent } from "react";

import { StartError } from "@/components/research/start-error";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { Label } from "@/components/ui/label";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { researchMessages } from "@/i18n/messages/research";
import { useT } from "@/i18n/use-t";
import { validateQuestion } from "@/lib/question";

/**
 * Ask a follow-up: the new research is linked to this one (`parent`), so the
 * engine starts from this memo. The memo's suggested follow-up questions are
 * one click away.
 */
export function FollowUpBox({
  suggestions,
  suggestionsTitle,
  language,
  onSubmit,
  onEdit,
  submitting,
  error,
}: {
  suggestions: string[];
  suggestionsTitle: string;
  language: string;
  onSubmit: (question: string) => void;
  /** Called when the draft changes, e.g. to clear a stale server error. */
  onEdit?: () => void;
  submitting: boolean;
  error: unknown;
}) {
  const t = useT(researchMessages);
  const ids = useId();
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const [question, setQuestion] = useState("");
  const [problem, setProblem] = useState<string | null>(null);

  const submit = (value: string) => {
    if (submitting) return;
    const issue = validateQuestion(value);
    setProblem(issue);
    if (issue) {
      textareaRef.current?.focus();
      return;
    }
    onSubmit(value);
  };

  const onFormSubmit = (event: FormEvent) => {
    event.preventDefault();
    submit(question);
  };

  return (
    <Card className="print:hidden">
      <CardContent className="space-y-4 p-5 sm:p-6">
        <form onSubmit={onFormSubmit} noValidate className="space-y-3">
          <Label
            htmlFor={`${ids}-follow-up`}
            className="flex items-center gap-2 text-base font-semibold"
          >
            <MessageSquarePlus className="size-4 text-primary-text" aria-hidden />
            {t("askFollowUp")}
          </Label>

          {suggestions.length > 0 && (
            <div className="space-y-1.5" lang={language}>
              <p className="flex items-center gap-1 text-xs font-medium uppercase tracking-wide text-muted-foreground">
                <CornerDownRight className="size-3" aria-hidden />{" "}
                {suggestionsTitle}
              </p>
              <ul className="flex flex-wrap gap-1.5">
                {suggestions.map((suggestion) => (
                  <li key={suggestion}>
                    <button
                      type="button"
                      onClick={() => submit(suggestion)}
                      disabled={submitting}
                      className="rounded-full border px-3 py-1 text-left text-xs text-foreground/90 transition-colors hover:border-primary hover:bg-primary/5 hover:text-foreground disabled:opacity-50"
                    >
                      {suggestion}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          )}

          <Textarea
            id={`${ids}-follow-up`}
            ref={textareaRef}
            rows={2}
            value={question}
            onChange={(event) => {
              setQuestion(event.target.value);
              if (problem && !validateQuestion(event.target.value))
                setProblem(null);
              if (error) onEdit?.();
            }}
            onKeyDown={(event) => {
              if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
                event.preventDefault();
                submit(question);
              }
            }}
            placeholder={t("followUpPlaceholder")}
            aria-invalid={problem ? true : undefined}
            aria-describedby={problem ? `${ids}-problem` : undefined}
          />
          {problem && (
            <p
              id={`${ids}-problem`}
              role="alert"
              className="text-sm font-medium text-destructive-text"
            >
              {problem}
            </p>
          )}
          {error != null && (
            <Alert variant="destructive">
              <AlertDescription>
                <StartError error={error} fallback={t("followUpFailed")} />
              </AlertDescription>
            </Alert>
          )}
          <div className="flex items-center justify-between gap-3">
            <p className="text-xs text-muted-foreground">
              {t("followUpNote")}
            </p>
            <Button type="submit" disabled={submitting}>
              {submitting && (
                <Spinner className="size-4 text-primary-foreground" />
              )}
              {t("askFollowUpButton")}
            </Button>
          </div>
        </form>
      </CardContent>
    </Card>
  );
}
