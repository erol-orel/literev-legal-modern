/*
 * TEST FIXTURE — not legal advice and not real case law.
 *
 * A French research memo shaped exactly like the contract in
 * docs/legal-research.md, for the question « éventuelle indemnisation d'une
 * prostituée qui a fait 4,5 mois de détention préventive ». The statute
 * texts follow the CPP; the decisions, docket numbers and quotes are
 * fictitious (they reuse the contract's placeholder references) and must
 * never be cited.
 */
import type {
  Decision,
  Research,
  ResearchMemo,
  ResearchSummary,
} from "@/api/research";

export const FIXTURE_QUESTION =
  "Éventuelle indemnisation d'une prostituée qui a fait 4,5 mois de détention préventive";

export const researchMemoFixture: ResearchMemo = {
  language: "fr",
  title: "Indemnisation pour 4,5 mois de détention provisoire",
  short_answer:
    "Oui, si la procédure se termine par un **acquittement** ou un **classement**, la cliente peut prétendre à une réparation du tort moral pour la privation de liberté [L1] et à une indemnité pour la perte de gain subie pendant la détention [L1].\n\nLa jurisprudence retient en principe un montant de l'ordre de **CHF 200 par jour** de détention injustifiée, adapté aux circonstances [S1]. L'exercice de la prostitution, activité licite, ne fait pas obstacle à l'indemnisation du manque à gagner, pour autant qu'il soit établi [S2]. L'indemnité peut toutefois être réduite ou refusée si la prévenue a provoqué l'ouverture de la procédure de manière illicite et fautive [L2].",
  facts: {
    summary:
      "La cliente, qui exerce la prostitution, a été placée en détention provisoire pendant environ 4,5 mois (soit quelque 137 jours).",
    assumptions: [
      "La procédure pénale s'est terminée ou se terminera par un acquittement ou un classement.",
      "La détention n'a pas été imputée sur une autre peine.",
    ],
    missing_facts: [
      "L'issue exacte de la procédure (acquittement, classement, condamnation partielle).",
      "Les revenus déclarés avant la détention (attestations fiscales, AVS).",
      "Les conditions de détention et les éventuelles conséquences sur la santé.",
    ],
  },
  issues: [
    {
      id: "I1",
      question: "Droit à une indemnité pour la détention subie",
      analysis:
        "L'art. 429 al. 1 let. c CPP accorde au prévenu acquitté ou au bénéfice d'un classement une réparation du tort moral en cas d'atteinte particulièrement grave à sa personnalité, *notamment* en cas de privation de liberté [L1]. Une détention de plusieurs mois constitue en règle générale une telle atteinte [S1].\n\nLorsque la détention a excédé la durée autorisée, l'art. 431 al. 2 CPP fonde un droit distinct [L3].",
      conclusion:
        "Le principe d'une indemnisation est acquis en cas d'acquittement ou de classement [L1].",
      confidence: "high",
      citations: ["L1", "S1", "L3"],
    },
    {
      id: "I2",
      question: "Indemnisation de la perte de gain liée à la prostitution",
      analysis:
        "Le dommage économique résultant de la participation obligatoire à la procédure est indemnisé selon l'art. 429 al. 1 let. b CPP [L1]. La perte de revenus d'une activité licite, y compris la prostitution, peut être indemnisée si elle est prouvée [S2]; à défaut de pièces, le juge peut estimer le dommage [S3].",
      conclusion:
        "La perte de gain est indemnisable, mais la preuve des revenus sera déterminante.",
      confidence: "medium",
      citations: ["L1", "S2", "S3"],
    },
  ],
  legal_bases: [
    {
      id: "L1",
      label: "Art. 429 al. 1 let. c CPP",
      sr: "312.0",
      act: "CPP",
      article: "429",
      paragraph: "1",
      letter: "c",
      heading: "Prétentions",
      text: "1 Si le prévenu est acquitté totalement ou en partie ou s'il bénéficie d'une ordonnance de classement, il a droit à:\na. une indemnité pour les dépenses occasionnées par l'exercice raisonnable de ses droits de procédure;\nb. une indemnité pour le dommage économique résultant de sa participation obligatoire à la procédure pénale;\nc. une réparation du tort moral subi en raison d'une atteinte particulièrement grave à sa personnalité, notamment en cas de privation de liberté.\n2 L'autorité pénale examine d'office les prétentions du prévenu. Elle peut enjoindre à celui-ci de les chiffrer et de les justifier.",
      url: "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429",
      relevance:
        "Fonde le droit à la réparation du tort moral et à l'indemnisation du dommage économique.",
    },
    {
      id: "L2",
      label: "Art. 430 al. 1 let. a CPP",
      sr: "312.0",
      act: "CPP",
      article: "430",
      paragraph: "1",
      letter: "a",
      heading:
        "Réduction ou refus de l'indemnité ou de la réparation du tort moral",
      text: "1 L'autorité pénale peut réduire ou refuser l'indemnité ou la réparation du tort moral dans les cas suivants:\na. le prévenu a provoqué illicitement et fautivement l'ouverture de la procédure ou a rendu plus difficile la conduite de celle-ci;",
      url: "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_430",
      relevance:
        "Principal motif de réduction que le Ministère public pourrait invoquer.",
    },
    {
      id: "L3",
      label: "Art. 431 al. 2 CPP",
      sr: "312.0",
      act: "CPP",
      article: "431",
      paragraph: "2",
      letter: "",
      heading: "Mesures de contrainte illicites",
      text: "",
      url: "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_431",
      relevance: "Applicable si la détention a excédé la durée autorisée.",
    },
  ],
  case_law: [
    {
      id: "S1",
      source: "bundesgericht",
      record_key: "FIXTURE_CH_BGer_6B-1234-2020",
      court: "Tribunal fédéral",
      level: "federal",
      canton: "CH",
      citation: "6B_1234/2020",
      decision_date: "2021-03-01",
      language: "fr",
      url: "https://example.test/fixture/6B_1234_2020",
      holding:
        "Un montant de CHF 200 par jour constitue une base de calcul pour une détention injustifiée de courte durée.",
      relevance: "Fixe l'ordre de grandeur du tort moral.",
      pinpoint: "consid. 2.3",
      quote:
        "un montant de 200 francs par jour en cas de détention injustifiée de courte durée",
      quote_verified: true,
      amounts: [
        {
          amount: 200,
          currency: "CHF",
          unit: "per_day",
          context: "tort moral pour détention injustifiée",
        },
      ],
    },
    {
      id: "S2",
      source: "chambre_penale",
      record_key: "FIXTURE_ACPR_567_2021",
      court: "Chambre pénale de recours (GE)",
      level: "cantonal",
      canton: "GE",
      citation: "ACPR/567/2021",
      decision_date: "2021-08-17",
      language: "fr",
      url: "",
      holding:
        "La perte de gain d'une travailleuse du sexe est indemnisable lorsque les revenus sont établis.",
      relevance: "Situation comparable à celle de la cliente.",
      pinpoint: "consid. 4.1",
      quote: "l'exercice de la prostitution constitue une activité licite",
      quote_verified: false,
      amounts: [],
    },
    {
      id: "S3",
      source: "echr",
      record_key: "FIXTURE_ECHR_12345-19",
      court: "Cour européenne des droits de l'homme",
      level: "international",
      canton: "",
      citation: "CEDH, X c. Suisse, n° 12345/19, 12.1.2021",
      decision_date: "2021-01-12",
      language: "fr",
      url: "https://example.test/fixture/echr-12345-19",
      holding: "Le droit à réparation de l'art. 5 § 5 CEDH doit être effectif.",
      relevance: "Rappelle l'exigence d'une réparation effective.",
      pinpoint: "§ 52",
      quote: "",
      quote_verified: false,
      amounts: [],
    },
  ],
  amounts: {
    summary:
      "Pour environ 137 jours, la base de **CHF 200 par jour** conduit à quelque CHF 27 400 de tort moral, montant que les tribunaux réduisent pour les longues détentions [S1].",
    items: [
      { label: "Tort moral", value: "CHF 200 / jour", citations: ["S1"] },
      {
        label: "Perte de gain",
        value: "Selon revenus établis",
        citations: ["S2"],
      },
    ],
  },
  arguments: {
    for: [
      {
        text: "Détention de 4,5 mois, atteinte grave à la personnalité.",
        citations: ["L1", "S1"],
      },
    ],
    against: [
      {
        text: "Le Ministère public pourrait soutenir que la prévenue a provoqué la procédure.",
        citations: ["L2"],
      },
    ],
  },
  procedure: [
    {
      step: "Chiffrer et justifier les prétentions",
      details:
        "Déposer les prétentions devant l'autorité qui statue sur le fond [L1].",
      deadline: "Avant la clôture de la procédure",
      citations: ["L1"],
    },
    {
      step: "Recours contre une indemnisation insuffisante",
      details:
        "Recours contre l'ordonnance de classement ou appel contre le jugement.",
      deadline: "10 jours dès la notification",
      citations: [],
    },
  ],
  court_preparation: {
    checklist: [
      "Obtenir l'ordonnance de classement ou le jugement d'acquittement",
      "Calculer la durée exacte de la détention",
      "Réunir les preuves de revenus",
    ],
    evidence: [
      "Décisions de mise en détention et de libération",
      "Déclarations fiscales",
    ],
    client_questions: ["Quels revenus déclariez-vous avant la détention ?"],
    pleading_outline: [
      "Principe de l'indemnisation",
      "Montant du tort moral",
      "Perte de gain",
    ],
  },
  risks: [
    "Réduction au sens de l'art. 430 CPP si un comportement fautif est retenu [L2].",
  ],
  follow_up_questions: [
    "Quels intérêts courent sur l'indemnité pour tort moral ?",
    "Comment prouver des revenus non déclarés ?",
  ],
  verification: {
    citations_total: 14,
    citations_verified: 14,
    quotes_total: 2,
    quotes_verified: 1,
    unsupported_statements: [
      "Les tribunaux genevois accordent souvent davantage que la base fédérale.",
    ],
    warnings: ["Dropped citation S9: not among the retrieved decisions"],
  },
  search_trace: {
    queries: [
      {
        language: "fr",
        query: "indemnité détention provisoire injustifiée tort moral",
      },
      {
        language: "de",
        query: "Genugtuung Untersuchungshaft ungerechtfertigt",
      },
    ],
    sources_searched: ["bundesgericht", "chambre_penale", "vd_tc", "echr"],
    sources_without_results: ["vd_tc"],
    levels: {
      federal: { found: 40, read: 6, retained: 1 },
      cantonal: { found: 45, read: 4, retained: 1 },
      international: { found: 2, read: 2, retained: 1 },
    },
    decisions_considered: 87,
    statutes_considered: 12,
  },
  disclaimer:
    "Données de démonstration pour les tests : ce mémo n'est pas un avis juridique.",
};

export function researchFixture(overrides: Partial<Research> = {}): Research {
  return {
    id: 12,
    question: FIXTURE_QUESTION,
    title: researchMemoFixture.title,
    status: "completed",
    stage: "done",
    progress: 100,
    message: "",
    error: "",
    parent: null,
    options: { sources: [], languages: [] },
    created_at: "2026-11-30T10:00:00Z",
    updated_at: "2026-11-30T10:03:00Z",
    result: researchMemoFixture,
    ...overrides,
  };
}

export const researchSummariesFixture: ResearchSummary[] = [
  {
    id: 12,
    question: FIXTURE_QUESTION,
    title: researchMemoFixture.title,
    status: "completed",
    created_at: "2026-11-30T10:00:00Z",
    parent: null,
  },
  {
    id: 11,
    question: "Délai pour contester un congé de bail à Genève",
    title: "",
    status: "running",
    created_at: "2026-11-30T09:00:00Z",
    parent: null,
  },
];

export const decisionFixture: Decision = {
  source: "bundesgericht",
  record_key: "FIXTURE_CH_BGer_6B-1234-2020",
  court: "Tribunal fédéral",
  level: "federal",
  canton: "CH",
  citation: "6B_1234/2020",
  decision_date: "2021-03-01",
  language: "fr",
  title: "Indemnisation pour détention injustifiée (fixture)",
  url: "https://example.test/fixture/6B_1234_2020",
  text: "Faits\n\nA. Le recourant a été placé en détention provisoire.\n\nConsidérant en droit\n\n2.3 Selon la jurisprudence, le Tribunal fédéral retient un montant de 200 francs par jour en cas de détention injustifiée de courte durée. Pour une détention plus longue, le montant journalier est réduit.\n\n3. La détention a duré 137 jours.",
};
