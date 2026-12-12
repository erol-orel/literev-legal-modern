import {
  ArrowUp,
  ChevronDown,
  CornerDownLeft,
  Lightbulb,
  ListChecks,
  SlidersHorizontal,
} from "lucide-react";
import {
  useId,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";

import {
  useKeyQuestions,
  type KeyQuestion,
  type ResearchFact,
} from "@/api/research";
import { ResearchFilters } from "@/components/research/research-filters";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Spinner } from "@/components/ui/spinner";
import { Textarea } from "@/components/ui/textarea";
import { useAppContext } from "@/hooks/use-app-context";
import { researchMessages } from "@/i18n/messages/research";
import { useT } from "@/i18n/use-t";
import { errorMessage } from "@/lib/errors";
import {
  normalizeQuestion,
  QUESTION_MAX_LENGTH,
  questionLength,
  validateQuestion,
} from "@/lib/question";
import { QUERY_LANGUAGES } from "@/lib/research-labels";
import { isAvailable } from "@/lib/sources";
import { cn } from "@/lib/utils";

const EXAMPLES: Array<{ language: string; question: string }> = [
  {
    language: "fr",
    question:
      "Éventuelle indemnisation d'une prostituée qui a fait 4,5 mois de détention préventive",
  },
  {
    language: "fr",
    question:
      "Dans quel délai un locataire genevois peut-il contester la résiliation de son bail, et devant quelle autorité ?",
  },
  {
    language: "de",
    question:
      "Ist eine fristlose Kündigung wegen wiederholter Arbeitsverweigerung ohne vorgängige Verwarnung gerechtfertigt?",
  },
  {
    language: "it",
    question:
      "Quando può essere revocato un permesso di dimora dopo una condanna penale?",
  },
];

export interface ComposerSubmission {
  question: string;
  /** Empty when every source is selected (no restriction). */
  sources: string[];
  /** Empty when every language is selected (no restriction). */
  languages: string[];
  /** The answered key questions; empty when the lawyer asked in one go. */
  facts: ResearchFact[];
}

/**
 * The research composer: one large question box (Ctrl/⌘ + Enter submits),
 * example questions to start from, and optional language and source
 * filters. Validation matches the backend's and stays next to the field.
 *
 * One sentence is enough; « Préciser les faits » first asks the model for
 * the three to five facts whose answers change the analysis, and the
 * research starts with the answers the lawyer gave (blank ones are left
 * out).
 */
export function QuestionComposer({
  initialQuestion = "",
  onSubmit,
  onEdit,
  submitting,
  error,
}: {
  initialQuestion?: string;
  onSubmit: (submission: ComposerSubmission) => void;
  /** Called when the question changes, e.g. to clear a stale server error. */
  onEdit?: () => void;
  submitting: boolean;
  error: unknown;
}) {
  const t = useT(researchMessages);
  const { search } = useAppContext();
  const sources = search.sources;
  // Courts not imported in this deployment are neither offered nor sent.
  const offered = sources.filter(isAvailable);
  const ids = useId();
  const textareaRef = useRef<HTMLTextAreaElement>(null);
  const answerRefs = useRef<(HTMLInputElement | null)[]>([]);
  const keyQuestions = useKeyQuestions();
  const [questions, setQuestions] = useState<KeyQuestion[]>([]);
  const [answers, setAnswers] = useState<string[]>([]);

  const [question, setQuestion] = useState(initialQuestion);
  const [questionError, setQuestionError] = useState<string | null>(null);
  const [filterError, setFilterError] = useState<string | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const [selectedSources, setSelectedSources] = useState<string[]>(() =>
    offered.map((source) => source.value),
  );
  const [selectedLanguages, setSelectedLanguages] = useState<string[]>(() => [
    ...QUERY_LANGUAGES,
  ]);

  const allSources = offered.every((source) =>
    selectedSources.includes(source.value),
  );
  const allLanguages = selectedLanguages.length === QUERY_LANGUAGES.length;
  const filtersSummary = [
    offered.length === 0
      ? null
      : allSources
        ? t("allSources")
        : t("someSources", {
            count: selectedSources.length,
            total: offered.length,
          }),
    allLanguages
      ? "FR · DE · IT"
      : QUERY_LANGUAGES.filter((l) => selectedLanguages.includes(l))
          .map((l) => l.toUpperCase())
          .join(" · ") || t("noLanguage"),
  ]
    .filter(Boolean)
    .join(" — ");

  const filterProblem = (languages: string[], chosen: string[]) =>
    languages.length === 0
      ? t("chooseLanguage")
      : offered.length > 0 && chosen.length === 0
        ? t("chooseSource")
        : null;

  const changeQuestion = (value: string) => {
    setQuestion(value);
    if (questionError && !validateQuestion(value)) setQuestionError(null);
    if (error) onEdit?.();
    if (keyQuestions.isError) keyQuestions.reset();
  };

  const clarify = () => {
    if (keyQuestions.isPending || submitting) return;
    const questionProblem = validateQuestion(question);
    setQuestionError(questionProblem);
    if (questionProblem) {
      textareaRef.current?.focus();
      return;
    }
    keyQuestions.mutate(normalizeQuestion(question), {
      onSuccess: (items) => {
        setQuestions(items);
        setAnswers(items.map(() => ""));
        requestAnimationFrame(() => answerRefs.current[0]?.focus());
      },
    });
  };

  const dismissQuestions = () => {
    setQuestions([]);
    setAnswers([]);
    textareaRef.current?.focus();
  };

  const facts: ResearchFact[] = questions
    .map((item, index) => ({
      question: item.question,
      answer: (answers[index] ?? "").trim(),
    }))
    .filter((fact) => fact.answer);

  const submit = () => {
    if (submitting) return;
    const questionProblem = validateQuestion(question);
    const filtersProblem = filterProblem(selectedLanguages, selectedSources);
    setQuestionError(questionProblem);
    setFilterError(filtersProblem);
    if (questionProblem) {
      textareaRef.current?.focus();
      return;
    }
    if (filtersProblem) {
      setFiltersOpen(true);
      return;
    }
    onSubmit({
      question: normalizeQuestion(question),
      sources: allSources ? [] : selectedSources,
      languages: allLanguages
        ? []
        : QUERY_LANGUAGES.filter((l) => selectedLanguages.includes(l)),
      facts,
    });
  };

  const onFormSubmit = (event: FormEvent) => {
    event.preventDefault();
    submit();
  };

  const onKeyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if ((event.metaKey || event.ctrlKey) && event.key === "Enter") {
      event.preventDefault();
      submit();
    }
  };

  // Enter in an answer goes to the next one rather than starting a paid
  // research; Ctrl/⌘ + Enter starts it, as in the question box.
  const onAnswerKeyDown = (
    event: KeyboardEvent<HTMLInputElement>,
    index: number,
  ) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    if (event.metaKey || event.ctrlKey) submit();
    else answerRefs.current[index + 1]?.focus();
  };

  const pickExample = (example: string) => {
    changeQuestion(example);
    setQuestionError(null);
    const textarea = textareaRef.current;
    if (textarea) {
      textarea.focus();
      // Put the caret at the end so the lawyer can refine the example.
      requestAnimationFrame(() =>
        textarea.setSelectionRange(example.length, example.length),
      );
    }
  };

  const hintId = `${ids}-hint`;
  const counterId = `${ids}-counter`;
  const errorId = `${ids}-error`;
  const length = questionLength(question);
  const tooLong = length > QUESTION_MAX_LENGTH;

  return (
    <form onSubmit={onFormSubmit} noValidate className="space-y-5">
      <div className="space-y-2">
        {/* One box: the question, then a toolbar with the filters and the
            submit button. It lights up while the question has the focus. */}
        <div
          className={cn(
            "rounded-2xl border bg-card shadow-soft transition-[border-color,box-shadow] duration-200",
            "has-[textarea:focus-visible]:border-ring/70 has-[textarea:focus-visible]:shadow-elevated has-[textarea:focus-visible]:ring-4 has-[textarea:focus-visible]:ring-primary/15",
            (questionError || tooLong) &&
              "border-destructive/60 has-[textarea:focus-visible]:border-destructive has-[textarea:focus-visible]:ring-destructive/15",
          )}
        >
          <div className="flex items-baseline justify-between gap-3 px-4 pt-4 sm:px-5">
            <Label
              htmlFor={`${ids}-question`}
              className="text-sm font-semibold text-foreground"
            >
              {t("yourQuestion")}
            </Label>
            {/* Counted like the server counts (spaces collapsed). */}
            <p
              id={counterId}
              className={cn(
                "text-xs tabular-nums text-muted-foreground",
                tooLong && "font-medium text-destructive-text",
              )}
            >
              {t("characterCount", { length, max: QUESTION_MAX_LENGTH })}
            </p>
          </div>
          <Textarea
            id={`${ids}-question`}
            ref={textareaRef}
            rows={5}
            value={question}
            onChange={(event) => changeQuestion(event.target.value)}
            onKeyDown={onKeyDown}
            placeholder={t("questionPlaceholder")}
            aria-invalid={questionError ? true : undefined}
            aria-describedby={[hintId, counterId, questionError && errorId]
              .filter(Boolean)
              .join(" ")}
            className="field-sizing-content max-h-[60vh] min-h-36 resize-y rounded-none border-0 bg-transparent px-4 py-3 text-base leading-relaxed shadow-none hover:border-0 focus-visible:ring-0 focus-visible:ring-offset-0 sm:px-5 sm:text-[1.05rem]"
            autoFocus
          />

          <div className="flex flex-wrap items-center gap-2 border-t px-2.5 py-2.5 sm:px-3">
            <button
              type="button"
              aria-expanded={filtersOpen}
              aria-controls={`${ids}-filters`}
              onClick={() => setFiltersOpen((open) => !open)}
              className={cn(
                "flex min-w-0 max-w-full items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-sm transition-colors hover:bg-accent focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring",
                filtersOpen && "bg-accent",
              )}
            >
              <SlidersHorizontal
                className="size-4 shrink-0 text-muted-foreground"
                aria-hidden
              />
              <span className="font-medium text-foreground">
                {t("filters")}
              </span>
              <span className="hidden min-w-0 truncate text-xs text-muted-foreground sm:inline">
                {filtersSummary}
              </span>
              <ChevronDown
                className={cn(
                  "size-4 shrink-0 text-muted-foreground transition-transform duration-200",
                  filtersOpen && "rotate-180",
                )}
                aria-hidden
              />
            </button>

            <div className="ml-auto flex items-center gap-3">
              <p className="hidden items-center gap-1 text-xs text-muted-foreground md:flex">
                <kbd className="rounded border bg-muted px-1.5 py-0.5 font-sans text-[0.68rem] font-medium">
                  {t("ctrlKey")}
                </kbd>
                /
                <kbd className="rounded border bg-muted px-1.5 py-0.5 font-sans text-[0.68rem] font-medium">
                  ⌘
                </kbd>
                +
                <kbd className="inline-flex items-center rounded border bg-muted px-1.5 py-0.5 font-sans text-[0.68rem] font-medium">
                  {t("enterKey")}
                  <CornerDownLeft className="ml-0.5 size-3" aria-hidden />
                </kbd>
              </p>
              <Button
                type="button"
                variant="outline"
                onClick={clarify}
                disabled={keyQuestions.isPending || submitting}
                className="h-10"
              >
                {keyQuestions.isPending ? (
                  <Spinner className="size-4" />
                ) : (
                  <ListChecks className="size-4" aria-hidden />
                )}
                {t(
                  keyQuestions.isPending
                    ? "preparingQuestions"
                    : "clarifyFacts",
                )}
              </Button>
              <Button type="submit" disabled={submitting} className="h-10 px-5">
                {submitting ? (
                  <Spinner className="size-4 text-primary-foreground" />
                ) : (
                  <ArrowUp className="size-4" aria-hidden />
                )}
                {t(submitting ? "starting" : "startResearch")}
              </Button>
            </div>
          </div>

          <div
            id={`${ids}-filters`}
            hidden={!filtersOpen}
            className="border-t px-4 py-4 sm:px-5"
          >
            <ResearchFilters
              sources={sources}
              selectedSources={selectedSources}
              onSourcesChange={(next) => {
                setSelectedSources(next);
                if (filterError)
                  setFilterError(filterProblem(selectedLanguages, next));
              }}
              selectedLanguages={selectedLanguages}
              onLanguagesChange={(next) => {
                setSelectedLanguages(next);
                if (filterError)
                  setFilterError(filterProblem(next, selectedSources));
              }}
            />
          </div>
          {filterError && (
            <p
              role="alert"
              className="border-t px-4 py-2.5 text-sm font-medium text-destructive-text sm:px-5"
            >
              {filterError}
            </p>
          )}
        </div>

        <p id={hintId} className="px-1 text-xs text-muted-foreground">
          {t("questionLanguages")} {t("clarifyHint")}
        </p>
        {questionError && (
          <p
            id={errorId}
            role="alert"
            className="px-1 text-sm font-medium text-destructive-text"
          >
            {questionError}
          </p>
        )}
      </div>

      {keyQuestions.isError && (
        <Alert variant="destructive">
          <AlertDescription>{t("keyQuestionsFailed")}</AlertDescription>
        </Alert>
      )}

      {questions.length > 0 && (
        <section
          aria-labelledby={`${ids}-key-questions`}
          className="space-y-4 rounded-2xl border bg-card p-4 shadow-soft sm:p-5"
        >
          <div className="space-y-1">
            <h2
              id={`${ids}-key-questions`}
              className="text-sm font-semibold text-foreground"
            >
              {t("keyQuestionsTitle")}
            </h2>
            <p className="text-xs text-muted-foreground">
              {t("keyQuestionsLead")}
            </p>
          </div>
          <ol className="space-y-4">
            {questions.map((item, index) => (
              <li key={`${index}-${item.question}`} className="space-y-1.5">
                <Label
                  htmlFor={`${ids}-answer-${index}`}
                  className="text-sm font-medium leading-snug text-foreground"
                >
                  {index + 1}. {item.question}
                </Label>
                {item.why && (
                  <p
                    id={`${ids}-why-${index}`}
                    className="text-xs text-muted-foreground"
                  >
                    {item.why}
                  </p>
                )}
                <Input
                  id={`${ids}-answer-${index}`}
                  ref={(element) => {
                    answerRefs.current[index] = element;
                  }}
                  value={answers[index] ?? ""}
                  onChange={(event) =>
                    setAnswers((current) =>
                      current.map((answer, at) =>
                        at === index ? event.target.value : answer,
                      ),
                    )
                  }
                  onKeyDown={(event) => onAnswerKeyDown(event, index)}
                  maxLength={1000}
                  placeholder={t("answerPlaceholder")}
                  aria-describedby={
                    item.why ? `${ids}-why-${index}` : undefined
                  }
                />
              </li>
            ))}
          </ol>
          <div className="flex flex-wrap items-center justify-end gap-2">
            <Button type="button" variant="ghost" onClick={dismissQuestions}>
              {t("removeQuestions")}
            </Button>
            <Button type="submit" disabled={submitting}>
              {submitting ? (
                <Spinner className="size-4 text-primary-foreground" />
              ) : (
                <ArrowUp className="size-4" aria-hidden />
              )}
              {t(submitting ? "starting" : "startWithFacts")}
            </Button>
          </div>
        </section>
      )}

      {error != null && (
        <Alert variant="destructive">
          <AlertTitle>{t("startFailed")}</AlertTitle>
          <AlertDescription>{errorMessage(error)}</AlertDescription>
        </Alert>
      )}

      <div className="space-y-2.5">
        <p className="flex items-center gap-1.5 px-1 text-xs font-medium text-muted-foreground">
          <Lightbulb className="size-3.5" aria-hidden /> {t("tryExample")}
        </p>
        <ul className="grid gap-2 sm:grid-cols-2">
          {EXAMPLES.map((example) => (
            <li key={example.question}>
              <button
                type="button"
                onClick={() => pickExample(example.question)}
                lang={example.language}
                className="group flex h-full w-full items-start gap-2.5 rounded-xl border bg-card/60 px-3 py-2.5 text-left text-sm text-foreground/85 transition-[border-color,background-color,color,box-shadow,translate] duration-200 hover:-translate-y-px hover:border-primary/50 hover:bg-card hover:text-foreground hover:shadow-soft focus-visible:outline-hidden focus-visible:ring-2 focus-visible:ring-ring motion-reduce:hover:translate-y-0"
              >
                <Badge
                  variant="outline"
                  className="mt-0.5 shrink-0 uppercase group-hover:border-primary/50 group-hover:text-primary-text"
                >
                  {example.language}
                </Badge>
                <span className="text-pretty">{example.question}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </form>
  );
}
