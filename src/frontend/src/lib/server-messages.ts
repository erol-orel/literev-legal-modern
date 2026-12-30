/*
 * The server writes its messages in English (HANDOFF.md, item 55), the
 * research engine in the language of the question. Those it is known to
 * send are recognised here, whole, by their template, and said in the
 * interface language; the caller decides what an unknown one becomes.
 */

import {
  translate,
  type Catalog,
  type TextEntry,
  type Vars,
} from "@/i18n/catalog";
import { LOCALES } from "@/i18n/locale";
import { progressMessages } from "@/i18n/messages/research-progress";
import { serverMessages } from "@/i18n/messages/server";

export type ServerMessageKey = keyof typeof serverMessages;

/** The server's templates; `{name}` stands for a value. */
const TEMPLATES: ReadonlyArray<readonly [ServerMessageKey, string]> = [
  // literev/libs/billing
  [
    "noResearchLeft",
    "You have no research left. Buy some to start a new one.",
  ],
  [
    "noQuestionLeft",
    "You have no question to decisions left. Buy research to ask more.",
  ],
  [
    "tooManyDecisions",
    "A question can read at most {count} decisions. Select fewer.",
  ],
  ["sourcesNotIncluded", "These sources are not part of your access."],
  ["sourcesNotIncluded", "This source is not part of your access."],
  ["sourcesNotIncluded", "A selected source is not part of your access."],
  ["alreadySubscribed", "You already have a subscription."],
  ["paymentUnavailable", "Payments are not available yet."],
  [
    "paymentUnavailable",
    "The payment page cannot be opened. Try again in a moment.",
  ],
  [
    "paymentUnavailable",
    "Your invoices cannot be opened. Try again in a moment.",
  ],
  // literev/libs/research/llm.py
  [
    "assistantNotSetUp",
    "The language model is not configured: OPENAI_API_KEY is empty.",
  ],
  [
    "assistantNotSetUp",
    "The language model is not configured: USE_HACTAR_LLM is on but HACTAR_API_KEY is empty.",
  ],
  [
    "assistantNotSetUp",
    "The language model rejected the configured API key.",
  ],
  [
    "assistantNotSetUp",
    "The language model rejected the request; the administrator should check the model settings.",
  ],
  ["assistantNoCredit", "The language model account has no quota left."],
  [
    "assistantOverloaded",
    "The language model is overloaded (rate limit); try again in a few minutes.",
  ],
  [
    "assistantUnavailable",
    "The language model could not be reached; try again later.",
  ],
  [
    "assistantUnavailable",
    "The language model is temporarily unavailable; try again later.",
  ],
  [
    "assistantUnavailable",
    "The language model did not answer in time; try again later.",
  ],
  [
    "assistantUnreadable",
    "The language model returned an unreadable reply.",
  ],
  [
    "researchTooLarge",
    "The research needs more text than the language model can read at once; try a narrower question or fewer sources.",
  ],
  // literev/libs/research/runner.py
  [
    "memoNotProduced",
    "The research failed because of an unexpected error. Try again; if it keeps failing, contact the administrator.",
  ],
  [
    "searchUnavailable",
    "The case-law search service (Elasticsearch) is unavailable. Try again later.",
  ],
  [
    "assistantNotSetUp",
    "The research engine (lr_research) is not installed on the worker.",
  ],
  ["memoNotProduced", "The research engine returned no memo."],
  [
    "memoNotProduced",
    "The memo could not be saved. Run the research again; if it keeps failing, contact the administrator.",
  ],
  [
    "researchTooLong",
    "The research took longer than {minutes} minute and was stopped. The language model or the search service may be slow right now; please try again later.",
  ],
  [
    "researchTooLong",
    "The research took longer than {minutes} minutes and was stopped. The language model or the search service may be slow right now; please try again later.",
  ],
  // literev/libs/research/service.py
  [
    "researchNotStarted",
    "The research never started: no worker picked it up in time. Please run it again.",
  ],
  [
    "researchInterrupted",
    "The research stopped unexpectedly (the worker restarted or the job timed out). Please run it again.",
  ],
  [
    "researchNotStarted",
    "The research could not be started: the task queue is unavailable. Please try again later.",
  ],
  [
    "everyoneLimit",
    "The research assistant is at capacity ({limit} research job running). Please try again in a few minutes.",
  ],
  [
    "everyoneLimit",
    "The research assistant is at capacity ({limit} research jobs running). Please try again in a few minutes.",
  ],
  [
    "ownLimit",
    "You already have {count} research job in progress. Wait for one to finish before starting another.",
  ],
  [
    "ownLimit",
    "You already have {count} research jobs in progress. Wait for one to finish before starting another.",
  ],
  [
    "questionTooShortMin",
    "The question must have at least {min} characters.",
  ],
  ["questionTooLongMax", "The question must have at most {max} characters."],
  ["unknownSource", "Unknown sources: {sources}."],
  ["parentMissing", "The research to follow up on does not exist."],
  [
    "parentMissing",
    "A follow-up question needs a completed research to build on.",
  ],
  ["stillRunning", "This research is still running."],
  // literev/libs/research/intake.py, analysis.py
  [
    "keyQuestionsLimit",
    "You asked for key questions too often. Start the research from your question, or try again later.",
  ],
  ["nothingMatches", "No documents were found for this query."],
  [
    "tooManyMatches",
    "The query matches {total} decisions, more than the {max} an analysis can collect: narrow the query, the courts or the dates.",
  ],
  ["tooFewDecisions", "The research found too few decisions."],
  ["notCompleted", "The research is not completed."],
  // literev/api/research.py, decisions.py, statutes.py
  ["notFoundAnymore", "Research not found."],
  ["notCompleted", "The research has no memo yet."],
  ["pdfUnavailable", "The PDF export is unavailable; try the Word export."],
  [
    "pdfBusy",
    "The PDF export is busy; try again in a moment, or use the Word export.",
  ],
  ["ownerOnly", "Only the dossier's owner may replace its analysis."],
  ["unknownSource", "Unknown source."],
  ["searchUnavailable", "The case-law search service is unavailable."],
  ["searchUnavailable", "The similar decisions cannot be searched now."],
  ["statutesUnavailable", "The statute index is unavailable."],
  ["notFoundAnymore", "Decision not found."],
  ["notFoundAnymore", "Statute article not found."],
  // literev/libs/rate_limits.py, api/search.py, libs/search.py
  ["hourlyLimit", "Too many requests this hour. Try again later."],
  [
    "draftFailed",
    "Could not generate a Boolean query. {cause} Try again, or write the query yourself.",
  ],
  [
    "draftFailed",
    "The language model could not be reached. Try again, or write the Boolean query yourself.",
  ],
  [
    "chooseSources",
    "The 'Select Source' field is required and cannot be empty. Please ensure a valid selection is made.",
  ],
  ["unknownSource", "Invalid search source selection."],
  [
    "datesReversed",
    "Please provide an ending date equal to or more recent than the beginning date.",
  ],
  ["fieldEmpty", "This field may not be blank."],
  ["fieldEmpty", "This field is required."],
  ["queryReserved", "This query is reserved."],
  // lr_query/parsing.py
  ["fieldEmpty", "Empty query provided."],
  [
    "queryQuotes",
    "Unmatched quotes found. Please, make sure all quotes are matched.",
  ],
  ["queryParentheses", "Empty parenthesis '()' not allowed."],
  ["queryParentheses", "Unmatched closing parenthesis found."],
  [
    "queryParentheses",
    "Unmatched opening parenthesis found. Please, make sure all parenthesis are matched.",
  ],
  ["queryConnector", "Connector '{operator}' can't {rest}"],
  [
    "queryConnector",
    "Invalid operator sequence: '{operator}' can't {rest}",
  ],
  [
    "queryConnector",
    "Invalid operator sequence: search subject '{operator}' precede {rest}",
  ],
  ["queryTwoSubjects", "Subject can't precede another subject"],
  // literev/api/views.py (questions to a project's decisions)
  [
    "questionIncomplete",
    "A question and a non-empty list of document ids are required.",
  ],
  ["questionTooLongMax", "The question is too long (at most {max} characters)."],
  ["decisionsElsewhere", "Some documents do not belong to this project."],
  [
    "questionAlreadyRunning",
    "A question is already running on this project. Wait for it to finish or delete it.",
  ],
  // Projects and their tables
  ["refinementsLimit", "You have reached the limit of refinements."],
  ["iterationsLimit", "You have reached the limit of iterations."],
  ["iterationNeeded", "An active iteration is required to iterate."],
  ["notAllowed", "You do not have permission to {action}"],
  // Django REST framework
  ["formExpired", "CSRF Failed: {reason}"],
  ["notFoundAnymore", "Not found."],
];

/** The engine's own failures, in the four languages (`error.*` of its i18n). */
const ENGINE_ERRORS: ReadonlyArray<readonly [ServerMessageKey, string]> = [
  [
    "fieldEmpty",
    "La question est vide.",
  ],
  [
    "fieldEmpty",
    "Die Frage ist leer.",
  ],
  [
    "fieldEmpty",
    "La domanda è vuota.",
  ],
  [
    "fieldEmpty",
    "The question is empty.",
  ],
  [
    "assistantUnavailable",
    "Le modèle de langage n'a pas répondu à l'étape « {stage} ». Réessayez dans quelques minutes.",
  ],
  [
    "assistantUnavailable",
    "Das Sprachmodell hat im Schritt «{stage}» nicht geantwortet. Bitte in einigen Minuten erneut versuchen.",
  ],
  [
    "assistantUnavailable",
    "Il modello linguistico non ha risposto nella fase «{stage}». Riprovare tra qualche minuto.",
  ],
  [
    "assistantUnavailable",
    "The language model did not respond at the {stage} stage. Try again in a few minutes.",
  ],
  [
    "assistantUnreadable",
    "Le modèle de langage a rendu une réponse inexploitable à l'étape « {stage} », même après une nouvelle tentative.",
  ],
  [
    "assistantUnreadable",
    "Das Sprachmodell hat im Schritt «{stage}» auch nach einem zweiten Versuch eine unbrauchbare Antwort geliefert.",
  ],
  [
    "assistantUnreadable",
    "Il modello linguistico ha fornito una risposta inutilizzabile nella fase «{stage}», anche dopo un secondo tentativo.",
  ],
  [
    "assistantUnreadable",
    "The language model gave an unusable reply at the {stage} stage, even after a retry.",
  ],
  [
    "searchUnavailable",
    "La recherche de jurisprudence est indisponible : aucune requête n'a abouti.",
  ],
  [
    "searchUnavailable",
    "Die Rechtsprechungssuche ist nicht verfügbar: Keine Abfrage war erfolgreich.",
  ],
  [
    "searchUnavailable",
    "La ricerca giurisprudenziale non è disponibile: nessuna interrogazione è riuscita.",
  ],
  [
    "searchUnavailable",
    "The case-law search is unavailable: no query succeeded.",
  ],
  [
    "memoNotProduced",
    "Erreur inattendue à l'étape « {stage} ».",
  ],
  [
    "memoNotProduced",
    "Unerwarteter Fehler im Schritt «{stage}».",
  ],
  [
    "memoNotProduced",
    "Errore imprevisto nella fase «{stage}».",
  ],
  [
    "memoNotProduced",
    "Unexpected error at the {stage} stage.",
  ],
];

interface Recogniser {
  key: string;
  names: string[];
  pattern: RegExp;
}

/** A pattern matching a whole message of `template`. */
function recogniser(key: string, template: string): Recogniser {
  const names: string[] = [];
  const pattern = template
    .split(/(\{\w+\})/)
    .map((part) => {
      const name = /^\{(\w+)\}$/.exec(part)?.[1];
      if (!name) return part.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
      names.push(name);
      return "([\\s\\S]+?)";
    })
    .join("");
  return { key, names, pattern: new RegExp(`^${pattern}$`) };
}

/** The first template `text` is written from, with its values. */
function recognise(
  text: string,
  recognisers: Recogniser[],
): { key: string; vars: Vars } | null {
  for (const { key, names, pattern } of recognisers) {
    const match = pattern.exec(text);
    if (!match) continue;
    const vars: Vars = {};
    names.forEach((name, index) => {
      const value = match[index + 1];
      vars[name] = /^\d{1,9}$/.test(value) ? Number(value) : value;
    });
    return { key, vars };
  }
  return null;
}

const MESSAGES = [...TEMPLATES, ...ENGINE_ERRORS].map(([key, template]) =>
  recogniser(key, template),
);
const PROGRESS = Object.entries(progressMessages).flatMap(([key, entry]) =>
  LOCALES.map((locale) => recogniser(key, (entry as TextEntry)[locale])),
);

/** Which known message `text` is, or null. */
export function serverMessageKey(text: string): ServerMessageKey | null {
  return (recognise(text.trim(), MESSAGES)?.key ??
    null) as ServerMessageKey | null;
}

/** A known message of the server in the interface language, or null. */
export function localizeServerMessage(text: string): string | null {
  const known = recognise(text.trim(), MESSAGES);
  return known && translate(serverMessages as Catalog, known.key, known.vars);
}

/** An engine's progress message in the interface language; itself if unknown. */
export function localizeProgress(text: string): string {
  const known = recognise(text.trim(), PROGRESS);
  return known
    ? translate(progressMessages as Catalog, known.key, known.vars)
    : text;
}
