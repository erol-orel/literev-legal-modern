import type {
  AmountUnit,
  ChancesRating,
  CourtLevel,
  DecisionStance,
  IssueConfidence,
  PracticeLevel,
  RelevanceLevel,
  ResearchPipelineStage,
  SearchKind,
} from "@/api/research";

/*
 * Memo section headings and field labels follow the memo's own language
 * (fr/de/it, English as the fallback), so a French question yields a memo a
 * Geneva lawyer can hand over as is. The surrounding app chrome (buttons,
 * navigation, progress) stays in the app's language.
 */

export type MemoLanguage = "fr" | "de" | "it" | "en";

export interface MemoLabels {
  locale: string;
  /** Label/value separator: French typography puts a space before the colon. */
  colon: string;
  question: string;
  shortAnswer: string;
  facts: string;
  assumptions: string;
  missingFacts: string;
  issues: string;
  analysis: string;
  conclusion: string;
  confidence: string;
  confidenceLevels: Record<IssueConfidence, string>;
  legalBases: string;
  noLegalBases: string;
  relevance: string;
  caseLaw: string;
  /** Heading of the case-law section when it lists practice too. */
  caseLawAndPractice: string;
  noCaseLaw: string;
  levels: Record<CourtLevel, string>;
  /** Short name of a practice level, beside a decision of that level. */
  practice: Record<PracticeLevel, string>;
  holding: string;
  quoteVerified: string;
  quoteUnverified: string;
  amountsAwarded: string;
  amounts: string;
  amountUnits: Record<AmountUnit, string>;
  arguments: string;
  argumentsFor: string;
  argumentsAgainst: string;
  procedure: string;
  deadline: string;
  courtPreparation: string;
  checklist: string;
  evidence: string;
  clientQuestions: string;
  pleadingOutline: string;
  risks: string;
  verification: string;
  citationsVerified: string;
  quotesVerified: string;
  unsupportedStatements: string;
  warnings: string;
  allVerified: string;
  verificationUnavailable: string;
  verificationUnavailableDetail: string;
  noCitationsVerified: string;
  coverage: string;
  coverageFound: string;
  coverageRead: string;
  coverageRetained: string;
  noResultsFrom: string;
  chances: string;
  chancesRatings: Record<ChancesRating, string>;
  chancesNote: string;
  nextAction: string;
  scenarios: string;
  scenarioIf: string;
  scenarioThen: string;
  amountRange: string;
  calculation: string;
  comparables: string;
  columnDecision: string;
  columnYear: string;
  columnAmount: string;
  columnDays: string;
  columnDailyRate: string;
  columnBasis: string;
  daysUnit: string;
  draft: string;
  gaps: string;
  risksAndGaps: string;
  points: string;
  cited: string;
  searchTrace: string;
  queries: string;
  /** Searches the cap left out. */
  droppedQueries: string;
  forumCanton: string;
  searchKinds: Record<SearchKind, string>;
  sourcesSearched: string;
  decisionsConsidered: string;
  statutesConsidered: string;
  followUpQuestions: string;
  sources: string;
  /** The reading stage's view of a decision: say it is the model's. */
  assessment: string;
  stances: Record<DecisionStance, string>;
  relevanceLevels: Record<RelevanceLevel, string>;
  leading: string;
  formerLaw: string;
  /** "Question 1" / "Questions 1, 3" next to a decision. */
  issueRef: { one: string; other: string };
  caseLawOverview: string;
  columnCourt: string;
  columnDate: string;
}

const LABELS: Record<MemoLanguage, MemoLabels> = {
  fr: {
    locale: "fr-CH",
    colon: " : ",
    question: "Question",
    shortAnswer: "Réponse courte",
    facts: "Faits",
    assumptions: "Hypothèses retenues",
    missingFacts: "Faits à établir",
    issues: "Questions juridiques",
    analysis: "Analyse",
    conclusion: "Conclusion",
    confidence: "Degré de confiance",
    confidenceLevels: { high: "élevé", medium: "moyen", low: "faible" },
    legalBases: "Bases légales",
    noLegalBases: "Aucune disposition légale pertinente n'a été trouvée.",
    relevance: "Pertinence",
    caseLaw: "Jurisprudence",
    caseLawAndPractice: "Jurisprudence et pratique",
    noCaseLaw:
      "Aucune décision pertinente n'a été trouvée dans les sources consultées.",
    levels: {
      federal: "Jurisprudence fédérale",
      cantonal: "Jurisprudence cantonale",
      international: "Jurisprudence internationale",
      administrative:
        "Pratique administrative (autorités qui ne sont pas des tribunaux)",
      arbitration: "Arbitrage (tribunaux privés, pas des tribunaux étatiques)",
    },
    practice: {
      administrative: "Pratique administrative",
      arbitration: "Arbitrage",
    },
    holding: "Solution",
    quoteVerified: "Extrait vérifié",
    quoteUnverified: "Extrait non vérifié",
    amountsAwarded: "Montants alloués",
    amounts: "Montants",
    amountUnits: { per_day: "par jour", total: "au total", percent: "%" },
    arguments: "Arguments",
    argumentsFor: "Pour",
    argumentsAgainst: "Contre",
    procedure: "Procédure et délais",
    deadline: "Délai",
    courtPreparation: "Préparation de l'audience",
    checklist: "Liste de contrôle",
    evidence: "Pièces à réunir",
    clientQuestions: "Questions au client",
    pleadingOutline: "Plan de plaidoirie",
    risks: "Risques",
    verification: "Vérification",
    citationsVerified: "Références vérifiées",
    quotesVerified: "Extraits vérifiés",
    unsupportedStatements: "Affirmations sans source",
    warnings: "Avertissements",
    allVerified: "Toutes les références et tous les extraits ont été vérifiés.",
    verificationUnavailable: "Vérification indisponible",
    verificationUnavailableDetail:
      "Le rapport de vérification manque : contrôlez chaque référence et chaque extrait avant de vous y fier.",
    noCitationsVerified: "Aucune référence n'a été vérifiée.",
    coverage: "Couverture",
    coverageFound: "trouvées",
    coverageRead: "lues",
    coverageRetained: "retenues",
    noResultsFrom: "Aucune décision trouvée dans",
    chances: "Chances",
    chancesRatings: {
      good: "bonnes",
      uncertain: "incertaines",
      poor: "faibles",
    },
    chancesNote: "Estimation fondée sur les sources citées, pas une garantie.",
    nextAction: "Prochaine étape",
    scenarios: "Scénarios",
    scenarioIf: "Si",
    scenarioThen: "Alors",
    amountRange: "Fourchette",
    calculation: "Calcul",
    comparables: "Décisions comparables",
    columnDecision: "Décision",
    columnYear: "Année",
    columnAmount: "Montant",
    columnDays: "Jours",
    columnDailyRate: "Par jour",
    columnBasis: "Base",
    daysUnit: "jours",
    draft: "Projet d'acte",
    gaps: "Lacunes",
    risksAndGaps: "Risques et lacunes",
    points: "Règles dégagées",
    cited: "Décisions citées",
    searchTrace: "Traçabilité de la recherche",
    queries: "Requêtes",
    droppedQueries: "Requêtes non lancées (plafond)",
    forumCanton: "Tribunaux du for",
    searchKinds: {
      forum: "For",
      rule: "Règle",
      adverse: "Contraire",
      echr: "CEDH",
    },
    sourcesSearched: "Sources consultées",
    decisionsConsidered: "Décisions examinées",
    statutesConsidered: "Dispositions examinées",
    followUpQuestions: "Questions de suivi",
    sources: "Sources",
    assessment: "Appréciation de l'assistant",
    stances: {
      favourable: "Favorable",
      adverse: "Défavorable",
      mixed: "Mitigée",
      neutral: "Neutre",
    },
    relevanceLevels: {
      high: "Pertinence élevée",
      medium: "Pertinence moyenne",
      low: "Pertinence faible",
    },
    leading: "Arrêt de principe",
    formerLaw: "Ancien droit",
    issueRef: { one: "Question", other: "Questions" },
    caseLawOverview: "Vue d'ensemble",
    columnCourt: "Tribunal",
    columnDate: "Date",
  },
  de: {
    locale: "de-CH",
    colon: ": ",
    question: "Frage",
    shortAnswer: "Kurzantwort",
    facts: "Sachverhalt",
    assumptions: "Annahmen",
    missingFacts: "Abzuklärende Tatsachen",
    issues: "Rechtsfragen",
    analysis: "Analyse",
    conclusion: "Ergebnis",
    confidence: "Verlässlichkeit",
    confidenceLevels: { high: "hoch", medium: "mittel", low: "gering" },
    legalBases: "Rechtsgrundlagen",
    noLegalBases: "Es wurden keine einschlägigen Bestimmungen gefunden.",
    relevance: "Bedeutung",
    caseLaw: "Rechtsprechung",
    caseLawAndPractice: "Rechtsprechung und Praxis",
    noCaseLaw:
      "In den durchsuchten Quellen wurden keine einschlägigen Entscheide gefunden.",
    levels: {
      federal: "Bundesrechtsprechung",
      cantonal: "Kantonale Rechtsprechung",
      international: "Internationale Rechtsprechung",
      administrative: "Verwaltungspraxis (Behörden, keine Gerichte)",
      arbitration: "Schiedsgerichte (private, keine staatlichen Gerichte)",
    },
    practice: {
      administrative: "Verwaltungspraxis",
      arbitration: "Schiedsgericht",
    },
    holding: "Ergebnis",
    quoteVerified: "Zitat überprüft",
    quoteUnverified: "Zitat nicht überprüft",
    amountsAwarded: "Zugesprochene Beträge",
    amounts: "Beträge",
    amountUnits: { per_day: "pro Tag", total: "insgesamt", percent: "%" },
    arguments: "Argumente",
    argumentsFor: "Dafür",
    argumentsAgainst: "Dagegen",
    procedure: "Verfahren und Fristen",
    deadline: "Frist",
    courtPreparation: "Vorbereitung der Verhandlung",
    checklist: "Checkliste",
    evidence: "Beweismittel",
    clientQuestions: "Fragen an die Mandantschaft",
    pleadingOutline: "Gliederung des Plädoyers",
    risks: "Risiken",
    verification: "Überprüfung",
    citationsVerified: "Verweise überprüft",
    quotesVerified: "Zitate überprüft",
    unsupportedStatements: "Aussagen ohne Quelle",
    warnings: "Warnungen",
    allVerified: "Alle Verweise und Zitate wurden überprüft.",
    verificationUnavailable: "Überprüfung nicht verfügbar",
    verificationUnavailableDetail:
      "Der Prüfbericht fehlt: Prüfen Sie jeden Verweis und jedes Zitat, bevor Sie sich darauf stützen.",
    noCitationsVerified: "Es wurde kein Verweis überprüft.",
    coverage: "Abdeckung",
    coverageFound: "gefunden",
    coverageRead: "gelesen",
    coverageRetained: "übernommen",
    noResultsFrom: "Keine Entscheide gefunden in",
    chances: "Erfolgsaussichten",
    chancesRatings: { good: "gut", uncertain: "ungewiss", poor: "gering" },
    chancesNote:
      "Einschätzung auf Grundlage der zitierten Quellen, keine Garantie.",
    nextAction: "Nächster Schritt",
    scenarios: "Szenarien",
    scenarioIf: "Wenn",
    scenarioThen: "Dann",
    amountRange: "Bandbreite",
    calculation: "Berechnung",
    comparables: "Vergleichbare Entscheide",
    columnDecision: "Entscheid",
    columnYear: "Jahr",
    columnAmount: "Betrag",
    columnDays: "Tage",
    columnDailyRate: "Pro Tag",
    columnBasis: "Grundlage",
    daysUnit: "Tage",
    draft: "Entwurf der Eingabe",
    gaps: "Lücken",
    risksAndGaps: "Risiken und Lücken",
    points: "Grundsätze",
    cited: "Zitierte Entscheide",
    searchTrace: "Suchprotokoll",
    queries: "Suchanfragen",
    droppedQueries: "Nicht ausgeführte Suchanfragen (Obergrenze)",
    forumCanton: "Gerichte des Gerichtsstands",
    searchKinds: {
      forum: "Gerichtsstand",
      rule: "Regel",
      adverse: "Gegenteilig",
      echr: "EGMR",
    },
    sourcesSearched: "Durchsuchte Quellen",
    decisionsConsidered: "Geprüfte Entscheide",
    statutesConsidered: "Geprüfte Bestimmungen",
    followUpQuestions: "Weiterführende Fragen",
    sources: "Quellen",
    assessment: "Einschätzung des Assistenten",
    stances: {
      favourable: "Günstig",
      adverse: "Ungünstig",
      mixed: "Gemischt",
      neutral: "Neutral",
    },
    relevanceLevels: {
      high: "Hohe Bedeutung",
      medium: "Mittlere Bedeutung",
      low: "Geringe Bedeutung",
    },
    leading: "Leitentscheid",
    formerLaw: "Altes Recht",
    issueRef: { one: "Rechtsfrage", other: "Rechtsfragen" },
    caseLawOverview: "Übersicht",
    columnCourt: "Gericht",
    columnDate: "Datum",
  },
  it: {
    locale: "it-CH",
    colon: ": ",
    question: "Domanda",
    shortAnswer: "Risposta breve",
    facts: "Fatti",
    assumptions: "Ipotesi",
    missingFacts: "Fatti da accertare",
    issues: "Questioni giuridiche",
    analysis: "Analisi",
    conclusion: "Conclusione",
    confidence: "Grado di affidabilità",
    confidenceLevels: { high: "elevato", medium: "medio", low: "basso" },
    legalBases: "Basi legali",
    noLegalBases: "Non è stata trovata alcuna disposizione pertinente.",
    relevance: "Pertinenza",
    caseLaw: "Giurisprudenza",
    caseLawAndPractice: "Giurisprudenza e prassi",
    noCaseLaw:
      "Nelle fonti consultate non è stata trovata alcuna decisione pertinente.",
    levels: {
      federal: "Giurisprudenza federale",
      cantonal: "Giurisprudenza cantonale",
      international: "Giurisprudenza internazionale",
      administrative: "Prassi amministrativa (autorità che non sono tribunali)",
      arbitration: "Arbitrato (tribunali privati, non statali)",
    },
    practice: {
      administrative: "Prassi amministrativa",
      arbitration: "Arbitrato",
    },
    holding: "Decisione",
    quoteVerified: "Estratto verificato",
    quoteUnverified: "Estratto non verificato",
    amountsAwarded: "Importi accordati",
    amounts: "Importi",
    amountUnits: { per_day: "al giorno", total: "in totale", percent: "%" },
    arguments: "Argomenti",
    argumentsFor: "A favore",
    argumentsAgainst: "Contro",
    procedure: "Procedura e termini",
    deadline: "Termine",
    courtPreparation: "Preparazione dell'udienza",
    checklist: "Lista di controllo",
    evidence: "Mezzi di prova",
    clientQuestions: "Domande al cliente",
    pleadingOutline: "Schema dell'arringa",
    risks: "Rischi",
    verification: "Verifica",
    citationsVerified: "Riferimenti verificati",
    quotesVerified: "Estratti verificati",
    unsupportedStatements: "Affermazioni senza fonte",
    warnings: "Avvertenze",
    allVerified: "Tutti i riferimenti e gli estratti sono stati verificati.",
    verificationUnavailable: "Verifica non disponibile",
    verificationUnavailableDetail:
      "Il rapporto di verifica manca: controllate ogni riferimento ed estratto prima di farvi affidamento.",
    noCitationsVerified: "Nessun riferimento è stato verificato.",
    coverage: "Copertura",
    coverageFound: "trovate",
    coverageRead: "lette",
    coverageRetained: "considerate",
    noResultsFrom: "Nessuna decisione trovata in",
    chances: "Probabilità di successo",
    chancesRatings: { good: "buone", uncertain: "incerte", poor: "scarse" },
    chancesNote: "Stima basata sulle fonti citate, non una garanzia.",
    nextAction: "Prossimo passo",
    scenarios: "Scenari",
    scenarioIf: "Se",
    scenarioThen: "Allora",
    amountRange: "Forchetta",
    calculation: "Calcolo",
    comparables: "Decisioni comparabili",
    columnDecision: "Decisione",
    columnYear: "Anno",
    columnAmount: "Importo",
    columnDays: "Giorni",
    columnDailyRate: "Al giorno",
    columnBasis: "Base",
    daysUnit: "giorni",
    draft: "Bozza dell'atto",
    gaps: "Lacune",
    risksAndGaps: "Rischi e lacune",
    points: "Principi",
    cited: "Decisioni citate",
    searchTrace: "Traccia della ricerca",
    queries: "Ricerche",
    droppedQueries: "Ricerche non eseguite (limite)",
    forumCanton: "Tribunali del foro",
    searchKinds: {
      forum: "Foro",
      rule: "Regola",
      adverse: "Contraria",
      echr: "CEDU",
    },
    sourcesSearched: "Fonti consultate",
    decisionsConsidered: "Decisioni esaminate",
    statutesConsidered: "Disposizioni esaminate",
    followUpQuestions: "Domande successive",
    sources: "Fonti",
    assessment: "Valutazione dell'assistente",
    stances: {
      favourable: "Favorevole",
      adverse: "Sfavorevole",
      mixed: "Mista",
      neutral: "Neutra",
    },
    relevanceLevels: {
      high: "Pertinenza elevata",
      medium: "Pertinenza media",
      low: "Pertinenza bassa",
    },
    leading: "Decisione di principio",
    formerLaw: "Diritto previgente",
    issueRef: { one: "Questione", other: "Questioni" },
    caseLawOverview: "Panoramica",
    columnCourt: "Tribunale",
    columnDate: "Data",
  },
  en: {
    locale: "en-GB",
    colon: ": ",
    question: "Question",
    shortAnswer: "Short answer",
    facts: "Facts",
    assumptions: "Assumptions",
    missingFacts: "Facts to establish",
    issues: "Legal issues",
    analysis: "Analysis",
    conclusion: "Conclusion",
    confidence: "Confidence",
    confidenceLevels: { high: "high", medium: "medium", low: "low" },
    legalBases: "Legal bases",
    noLegalBases: "No relevant statutory provision was found.",
    relevance: "Relevance",
    caseLaw: "Case law",
    caseLawAndPractice: "Case law and practice",
    noCaseLaw: "No relevant decision was found in the sources searched.",
    levels: {
      federal: "Federal case law",
      cantonal: "Cantonal case law",
      international: "International case law",
      administrative:
        "Administrative practice (authorities that are not courts)",
      arbitration: "Arbitration (private tribunals, not state courts)",
    },
    practice: {
      administrative: "Administrative practice",
      arbitration: "Arbitration",
    },
    holding: "Holding",
    quoteVerified: "Quote verified",
    quoteUnverified: "Quote not verified",
    amountsAwarded: "Amounts awarded",
    amounts: "Amounts",
    amountUnits: { per_day: "per day", total: "total", percent: "%" },
    arguments: "Arguments",
    argumentsFor: "For",
    argumentsAgainst: "Against",
    procedure: "Procedure and deadlines",
    deadline: "Deadline",
    courtPreparation: "Court preparation",
    checklist: "Checklist",
    evidence: "Evidence to gather",
    clientQuestions: "Questions for the client",
    pleadingOutline: "Pleading outline",
    risks: "Risks",
    verification: "Verification",
    citationsVerified: "Citations verified",
    quotesVerified: "Quotes verified",
    unsupportedStatements: "Unsupported statements",
    warnings: "Warnings",
    allVerified: "Every citation and quote was verified.",
    verificationUnavailable: "Verification unavailable",
    verificationUnavailableDetail:
      "The verification report is missing: check every citation and quote before relying on them.",
    noCitationsVerified: "No citation was verified.",
    coverage: "Coverage",
    coverageFound: "found",
    coverageRead: "read",
    coverageRetained: "retained",
    noResultsFrom: "No decisions found in",
    chances: "Chances",
    chancesRatings: { good: "good", uncertain: "uncertain", poor: "poor" },
    chancesNote: "An estimate based on the cited sources, not a guarantee.",
    nextAction: "Next step",
    scenarios: "Scenarios",
    scenarioIf: "If",
    scenarioThen: "Then",
    amountRange: "Range",
    calculation: "Calculation",
    comparables: "Comparable decisions",
    columnDecision: "Decision",
    columnYear: "Year",
    columnAmount: "Amount",
    columnDays: "Days",
    columnDailyRate: "Per day",
    columnBasis: "Basis",
    daysUnit: "days",
    draft: "Draft outline",
    gaps: "Gaps",
    risksAndGaps: "Risks and gaps",
    points: "Rules stated",
    cited: "Cites",
    searchTrace: "Search trace",
    queries: "Queries",
    droppedQueries: "Queries not run (search cap)",
    forumCanton: "Forum courts",
    searchKinds: {
      forum: "Forum",
      rule: "Rule",
      adverse: "Adverse",
      echr: "ECHR",
    },
    sourcesSearched: "Sources searched",
    decisionsConsidered: "Decisions considered",
    statutesConsidered: "Statutes considered",
    followUpQuestions: "Follow-up questions",
    sources: "Sources",
    assessment: "Assistant's assessment",
    stances: {
      favourable: "Favourable",
      adverse: "Adverse",
      mixed: "Mixed",
      neutral: "Neutral",
    },
    relevanceLevels: {
      high: "High relevance",
      medium: "Medium relevance",
      low: "Low relevance",
    },
    leading: "Leading case",
    formerLaw: "Former law",
    issueRef: { one: "Issue", other: "Issues" },
    caseLawOverview: "Overview",
    columnCourt: "Court",
    columnDate: "Date",
  },
};

/** Map any language code (`fr`, `fr-CH`, `DE`) onto a supported memo language. */
export function memoLanguage(
  language: string | null | undefined,
): MemoLanguage {
  const code = (language ?? "").slice(0, 2).toLowerCase();
  return code === "fr" || code === "de" || code === "it" ? code : "en";
}

export function memoLabels(language: string | null | undefined): MemoLabels {
  return LABELS[memoLanguage(language)];
}

/** A decision date in the memo's locale (`1 mars 2021`); raw value if unparseable. */
export function formatMemoDate(
  value: string | null | undefined,
  labels: MemoLabels,
): string {
  if (!value) return "";
  const isDateOnly = /^\d{4}-\d{2}-\d{2}$/.test(value);
  const date = new Date(isDateOnly ? `${value}T00:00:00` : value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat(labels.locale, {
    day: "numeric",
    month: "long",
    year: "numeric",
  }).format(date);
}

/** `CHF 200 par jour`, `CHF 25 000 au total`, `15 %`. */
export function formatAmount(
  amount: { amount: number; currency: string; unit: AmountUnit },
  labels: MemoLabels,
): string {
  const value = new Intl.NumberFormat(labels.locale, {
    maximumFractionDigits: 2,
  }).format(amount.amount);
  if (amount.unit === "percent") return `${value} %`;
  const money = amount.currency ? `${amount.currency} ${value}` : value;
  return `${money} ${labels.amountUnits[amount.unit]}`;
}

/**
 * `Question 1` / `Questions 1, 3`: the memo issues a decision addresses, by
 * their number in the memo; ids the memo does not list are left out.
 */
export function issueNumbersLabel(
  issueIds: string[],
  issueNumbers: ReadonlyMap<string, number>,
  labels: MemoLabels,
): string {
  const numbers = [
    ...new Set(
      issueIds
        .map((id) => issueNumbers.get(id))
        .filter((n): n is number => n !== undefined),
    ),
  ].sort((a, b) => a - b);
  if (numbers.length === 0) return "";
  const word =
    numbers.length === 1 ? labels.issueRef.one : labels.issueRef.other;
  return `${word} ${numbers.join(", ")}`;
}

/** The six pipeline stages as shown in the progress stepper (app chrome). */
export const RESEARCH_STAGE_INFO: ReadonlyArray<{
  stage: ResearchPipelineStage;
  label: string;
  description: string;
}> = [
  {
    stage: "planning",
    label: "Planning",
    description: "Reading the question: facts, legal issues and searches",
  },
  {
    stage: "statutes",
    label: "Statutes",
    description: "Resolving the legal bases and their text",
  },
  {
    stage: "case_law",
    label: "Case law",
    description: "Searching federal, cantonal and ECHR decisions",
  },
  {
    stage: "reading",
    label: "Reading",
    description: "Extracting holdings, quotes and amounts",
  },
  {
    stage: "writing",
    label: "Writing",
    description: "Drafting the memo",
  },
  {
    stage: "verifying",
    label: "Verifying",
    description: "Checking every citation and quote",
  },
];

export const LANGUAGE_NAMES: Record<string, string> = {
  fr: "French",
  de: "German",
  it: "Italian",
  en: "English",
};

export const COURT_LEVEL_NAMES: Record<CourtLevel, string> = {
  federal: "Federal",
  cantonal: "Cantonal",
  international: "International",
  administrative: "Administrative practice · not a court",
  arbitration: "Arbitration · not a state court",
};

/** Query languages the research engine searches in. */
export const QUERY_LANGUAGES = ["fr", "de", "it"] as const;
