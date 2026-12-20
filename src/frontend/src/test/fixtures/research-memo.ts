/*
 * TEST FIXTURE — not legal advice and not real case law.
 *
 * A French research memo shaped exactly like the contract in
 * docs/legal-research.md, for the question « éventuelle indemnisation d'une
 * prostituée qui a fait 4,5 mois de détention préventive ». The statute texts
 * follow the CPP, the CP, the CO and the ECHR, and the reasoning follows the
 * gold set (scripts/research_gold_set.json, G1): 200 fr. per day as the
 * benchmark for short detention, a lower daily rate for several months,
 * interest at 5 % (art. 73 CO), lawful income from prostitution, the duty to
 * quantify the claims, 10 days to appeal a classement order. The decisions,
 * their docket numbers and their quotes are FICTITIOUS (record keys start with
 * FIXTURE_) and must never be cited.
 */
import {
  normalizeMemo,
  type Decision,
  type Research,
  type ResearchMemo,
  type ResearchPreview,
  type ResearchSummary,
} from "@/api/research";

export const FIXTURE_QUESTION =
  "Éventuelle indemnisation d'une prostituée qui a fait 4,5 mois de détention préventive";

/**
 * A memo as stored before the v2 layout (no next steps, calculation,
 * conclusions, confidence or amount kinds), read the way the page reads
 * every stored memo: through `normalizeMemo`.
 */
export const researchMemoFixture: ResearchMemo = normalizeMemo({
  language: "fr",
  title: "Indemnisation pour 4,5 mois de détention provisoire",
  short_answer:
    "Si la procédure se termine par un **acquittement** ou un **classement**, la cliente a droit à une réparation du tort moral pour les quelque 137 jours de détention et à l'indemnisation de la perte de gain prouvée [L1]. La base de **CHF 200 par jour** vaut pour une courte détention et se réduit pour plusieurs mois [S1] ; à Genève, CHF 100 par jour ont été alloués pour 152 jours [S2]. L'indemnité porte intérêt à 5 % l'an [L6]. Elle peut être réduite si la cliente a provoqué la procédure de manière illicite et fautive [L3].",
  assessment: {
    scenarios: [
      {
        id: "A",
        condition: "Acquittement ou classement",
        outcome:
          "Réparation du tort moral et indemnisation de la perte de gain prouvée [L1], avec intérêt à 5 % dès le milieu de la détention [L6].",
        amount_range: "CHF 13'700 – 27'400 (137 jours à CHF 100–200)",
        citations: ["L1", "S1", "S2"],
      },
      {
        id: "B",
        condition: "Condamnation à une peine qui absorbe la détention",
        outcome:
          "La détention est imputée sur la peine [L8] : pas d'indemnité pour les jours imputés.",
        amount_range: "CHF 0 (jours imputés)",
        citations: ["L8"],
      },
      {
        id: "C",
        condition: "Détention plus longue que la peine prononcée",
        outcome:
          "Indemnité pour la seule durée excédentaire (surdétention) [L4].",
        amount_range: "Selon le nombre de jours excédentaires",
        citations: ["L4"],
      },
    ],
    chances: {
      rating: "good",
      reason:
        "En cas d'acquittement ou de classement, le principe de l'indemnité est acquis [L1] ; l'incertitude porte sur le taux journalier [S1] et sur la preuve des revenus [S4].",
    },
    next_action: {
      action: "Chiffrer et justifier les prétentions",
      deadline:
        "Dans le délai que fixe l'autorité pénale ; à défaut, la prétention risque d'être perdue [L2].",
      citations: ["L2"],
    },
  },
  facts: {
    summary:
      "La cliente, qui exerce la prostitution, a été placée en détention provisoire pendant environ 4,5 mois (quelque 137 jours).",
    assumptions: [
      "La détention n'a pas été imputée sur une autre peine.",
      "La cliente vit en Suisse (pas de réduction pour coût de la vie à l'étranger).",
    ],
    missing_facts: [
      "L'issue de la procédure (acquittement, classement, condamnation partielle).",
      "Les dates exactes d'arrestation et de libération.",
      "Les revenus déclarés avant la détention (attestations fiscales, AVS).",
    ],
  },
  issues: [
    {
      id: "I1",
      question: "Droit à une indemnité pour la détention subie",
      analysis:
        "L'art. 429 al. 1 let. c CPP accorde au prévenu acquitté ou au bénéfice d'un classement une réparation du tort moral en cas d'atteinte particulièrement grave à sa personnalité, *notamment* en cas de privation de liberté [L1]. Une détention de plusieurs mois constitue une telle atteinte [S1].\n\nSi la détention a excédé la peine prononcée, l'art. 431 al. 2 CPP fonde un droit distinct [L4].",
      conclusion:
        "Le principe d'une indemnisation est acquis en cas d'acquittement ou de classement [L1].",
      confidence: "high",
      citations: ["L1", "S1", "L4"],
    },
    {
      id: "I2",
      question: "Indemnisation de la perte de gain liée à la prostitution",
      analysis:
        "Le dommage économique résultant de la participation obligatoire à la procédure est indemnisé selon l'art. 429 al. 1 let. b CPP [L1]. Les revenus de la prostitution, activité licite, peuvent être pris en compte s'ils sont prouvés ; le juge n'estime le dommage qu'avec retenue [S4].",
      conclusion:
        "La perte de gain est indemnisable, mais la preuve des revenus sera déterminante [S4].",
      confidence: "medium",
      citations: ["L1", "S4"],
    },
  ],
  legal_bases: [
    {
      id: "L1",
      label: "Art. 429 al. 1 CPP",
      sr: "312.0",
      act: "CPP",
      article: "429",
      paragraph: "1",
      letter: "",
      heading: "Prétentions",
      text: "1 Si le prévenu est acquitté totalement ou en partie ou s'il bénéficie d'une ordonnance de classement, il a droit à:\na. une indemnité pour les dépenses occasionnées par l'exercice raisonnable de ses droits de procédure;\nb. une indemnité pour le dommage économique résultant de sa participation obligatoire à la procédure pénale;\nc. une réparation du tort moral subi en raison d'une atteinte particulièrement grave à sa personnalité, notamment en cas de privation de liberté.",
      url: "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429",
      relevance:
        "Fonde la réparation du tort moral (let. c) et l'indemnisation de la perte de gain (let. b).",
    },
    {
      id: "L2",
      label: "Art. 429 al. 2 CPP",
      sr: "312.0",
      act: "CPP",
      article: "429",
      paragraph: "2",
      letter: "",
      heading: "Prétentions",
      text: "2 L'autorité pénale examine d'office les prétentions du prévenu. Elle peut enjoindre à celui-ci de les chiffrer et de les justifier.",
      url: "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429",
      relevance:
        "Impose de chiffrer et de justifier les prétentions sur requête.",
    },
    {
      id: "L3",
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
      id: "L4",
      label: "Art. 431 al. 2 CPP",
      sr: "312.0",
      act: "CPP",
      article: "431",
      paragraph: "2",
      letter: "",
      heading: "Mesures de contrainte illicites",
      text: "",
      url: "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_431",
      relevance: "Applicable si la détention a excédé la peine prononcée.",
    },
    {
      id: "L5",
      label: "Art. 396 al. 1 CPP",
      sr: "312.0",
      act: "CPP",
      article: "396",
      paragraph: "1",
      letter: "",
      heading: "Forme et délai",
      text: "1 Le recours contre les décisions notifiées par écrit ou oralement est motivé et adressé par écrit, dans le délai de 10 jours, à l'autorité de recours.",
      url: "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_396",
      relevance: "Délai de recours contre une ordonnance de classement.",
    },
    {
      id: "L6",
      label: "Art. 73 al. 1 CO",
      sr: "220",
      act: "CO",
      article: "73",
      paragraph: "1",
      letter: "",
      heading: "Intérêts",
      text: "1 Lorsque l'obligation a pour objet le paiement d'une somme d'argent et que le taux de l'intérêt n'est fixé ni par la convention des parties, ni par la loi ou l'usage, l'intérêt est dû au taux de 5 % l'an.",
      url: "https://www.fedlex.admin.ch/eli/cc/27/317_321_377/fr#art_73",
      relevance: "Intérêt à 5 % sur l'indemnité.",
    },
    {
      id: "L7",
      label: "Art. 5 par. 5 CEDH",
      sr: "0.101",
      act: "CEDH",
      article: "5",
      paragraph: "5",
      letter: "",
      heading: "Droit à la liberté et à la sûreté",
      text: "5 Toute personne victime d'une arrestation ou d'une détention dans des conditions contraires aux dispositions de cet article a droit à réparation.",
      url: "https://www.fedlex.admin.ch/eli/cc/1974/2151_2151_2151/fr#art_5",
      relevance:
        "Droit conventionnel, seulement en cas de violation de l'art. 5 §§ 1–4.",
    },
    {
      id: "L8",
      label: "Art. 51 CP",
      sr: "311.0",
      act: "CP",
      article: "51",
      paragraph: "",
      letter: "",
      heading: "Imputation de la détention avant jugement",
      text: "Le juge impute sur la peine la détention avant jugement subie par l'auteur dans le cadre de l'affaire qui vient d'être jugée ou d'une autre procédure. Un jour de détention correspond à un jour-amende.",
      url: "https://www.fedlex.admin.ch/eli/cc/54/757_781_799/fr#art_51",
      relevance:
        "En cas de condamnation, la détention est imputée plutôt qu'indemnisée.",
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
        "CHF 200 par jour constituent la base pour une détention injustifiée de courte durée ; le taux journalier diminue pour une détention de plusieurs mois.",
      relevance: "Fixe l'ordre de grandeur du tort moral et sa dégressivité.",
      pinpoint: "consid. 2.3",
      quote:
        "un montant de 200 francs par jour en cas de détention injustifiée de courte durée",
      quote_verified: true,
      points: [
        {
          rule: "CHF 200 par jour pour une courte détention injustifiée",
          quote:
            "un montant de 200 francs par jour en cas de détention injustifiée de courte durée",
          pinpoint: "consid. 2.3",
          quote_verified: true,
        },
        {
          rule: "Taux journalier réduit pour une détention de plusieurs mois",
          quote:
            "Pour une détention plus longue, le montant journalier est réduit",
          pinpoint: "consid. 2.3",
          quote_verified: true,
        },
      ],
      cited: ["ATF 143 IV 339"],
      amounts: [
        {
          amount: 200,
          currency: "CHF",
          unit: "per_day",
          context: "tort moral pour détention injustifiée",
          days: 22,
          basis: "art. 429 al. 1 let. c CPP",
        },
      ],
      stance: "favourable",
      relevance_level: "high",
      issues: ["I2", "I1"],
      leading: true,
      former_law: false,
    },
    {
      id: "S2",
      source: "chambre_penale",
      record_key: "FIXTURE_AARP_567_2021",
      court: "Chambre pénale d'appel et de révision (GE)",
      level: "cantonal",
      canton: "GE",
      citation: "AARP/567/2021",
      decision_date: "2021-08-17",
      language: "fr",
      url: "https://example.test/fixture/aarp-567-2021",
      holding:
        "Pour 152 jours de détention, CHF 100 par jour, soit CHF 15'200, avec intérêt à 5 % dès le milieu de la détention.",
      relevance: "Pratique genevoise pour une durée comparable.",
      pinpoint: "consid. 3.2",
      quote: "une indemnité de 100 francs par jour de détention",
      quote_verified: true,
      points: [],
      cited: ["ATF 143 IV 339", "6B_1234/2020"],
      amounts: [
        {
          amount: 15200,
          currency: "CHF",
          unit: "total",
          context: "tort moral, 152 jours de détention",
          days: 152,
          basis: "art. 429 al. 1 let. c CPP",
        },
      ],
      stance: "adverse",
      relevance_level: "medium",
      issues: ["I2"],
      leading: false,
      former_law: true,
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
      holding:
        "L'art. 5 § 5 CEDH suppose une violation de l'art. 5 §§ 1–4 ; un acquittement ne suffit pas à lui seul.",
      relevance: "Limite le recours au droit conventionnel.",
      pinpoint: "§ 52",
      quote:
        "le droit à réparation suppose une détention contraire à l'article 5",
      quote_verified: false,
      points: [],
      cited: [],
      amounts: [
        {
          amount: 5000,
          currency: "EUR",
          unit: "total",
          context: "dommage moral",
          days: null,
          basis: "art. 41 CEDH",
        },
      ],
      stance: null,
      relevance_level: null,
      issues: [],
      leading: false,
      former_law: false,
    },
    {
      id: "S4",
      source: "bundesgericht",
      record_key: "FIXTURE_CH_BGer_6B-5678-2021",
      court: "Tribunal fédéral",
      level: "federal",
      canton: "CH",
      citation: "6B_5678/2021",
      decision_date: "",
      language: "fr",
      url: "",
      holding:
        "La perte de gain doit être prouvée par le prévenu ; l'estimation selon l'art. 42 al. 2 CO reste exceptionnelle.",
      relevance: "Charge de la preuve des revenus.",
      pinpoint: "consid. 1.3",
      quote: "",
      quote_verified: false,
      points: [],
      cited: [],
      amounts: [],
      stance: null,
      relevance_level: null,
      issues: [],
      leading: false,
      former_law: false,
    },
  ],
  amounts: {
    summary:
      "Pour 137 jours, la fourchette va de **CHF 13'700** (CHF 100 par jour, pratique genevoise [S2]) à **CHF 27'400** (base de CHF 200 par jour [S1]), plus intérêt à 5 % l'an [L6].",
    items: [
      {
        label: "Tort moral",
        value: "CHF 13'700 – 27'400",
        citations: ["S1", "S2"],
        days: 137,
        basis: "art. 429 al. 1 let. c CPP",
      },
      {
        label: "Perte de gain",
        value: "Selon les revenus prouvés",
        citations: ["L1", "S4"],
        days: null,
        basis: "art. 429 al. 1 let. b CPP",
      },
      {
        label: "Intérêts",
        value: "5 % l'an dès le milieu de la détention",
        citations: ["L6", "S2"],
        days: null,
        basis: "art. 73 al. 1 CO",
      },
    ],
    comparables: [
      {
        source_id: "S1",
        court: "Tribunal fédéral",
        year: 2021,
        amount: 200,
        currency: "CHF",
        unit: "per_day",
        days: 22,
        daily_rate: 200,
        basis: "art. 429 al. 1 let. c CPP",
        context: "tort moral pour détention injustifiée",
      },
      {
        source_id: "S2",
        court: "Chambre pénale d'appel et de révision (GE)",
        year: 2021,
        amount: 15200,
        currency: "CHF",
        unit: "total",
        days: 152,
        daily_rate: 100,
        basis: "art. 429 al. 1 let. c CPP",
        context: "tort moral, 152 jours",
      },
      {
        source_id: "S3",
        court: "Cour européenne des droits de l'homme",
        year: 2021,
        amount: 5000,
        currency: "EUR",
        unit: "total",
        days: null,
        daily_rate: null,
        basis: "art. 41 CEDH",
        context: "dommage moral",
      },
    ],
  },
  arguments: {
    for: [
      {
        text: "Détention de 4,5 mois : atteinte grave à la personnalité.",
        citations: ["L1", "S1"],
      },
      {
        text: "Revenus licites de la prostitution, indemnisables s'ils sont prouvés.",
        citations: ["S4"],
      },
    ],
    against: [
      {
        text: "Le Ministère public pourrait soutenir que la prévenue a provoqué la procédure.",
        citations: ["L3"],
      },
      {
        text: "Pour plusieurs mois, le taux journalier est réduit.",
        citations: ["S1"],
      },
    ],
  },
  procedure: [
    {
      step: "Chiffrer et justifier les prétentions",
      details:
        "Déposer les prétentions chiffrées, pièces à l'appui, devant l'autorité qui statue sur le fond [L2].",
      deadline: "Délai fixé par l'autorité pénale",
      citations: ["L2"],
    },
    {
      step: "Recours contre une indemnisation insuffisante",
      details:
        "Recours écrit et motivé contre l'ordonnance de classement auprès de l'autorité de recours [L5].",
      deadline: "10 jours dès la notification",
      citations: ["L5"],
    },
  ],
  court_preparation: {
    checklist: [
      "Obtenir l'ordonnance de classement ou le jugement d'acquittement",
      "Calculer la durée exacte de la détention",
      "Réunir les preuves de revenus [S4]",
    ],
    evidence: [
      "Décisions de mise en détention et de libération",
      "Déclarations fiscales et attestations AVS",
    ],
    client_questions: [
      "Quels revenus déclariez-vous avant la détention ?",
      "Où vivez-vous aujourd'hui ?",
    ],
    pleading_outline: [
      "Principe de l'indemnisation",
      "Montant du tort moral",
      "Perte de gain",
      "Intérêts",
    ],
  },
  risks: [
    "Réduction ou refus si un comportement illicite et fautif a provoqué la procédure [L3].",
    "Prétention perdue si elle n'est pas chiffrée dans le délai fixé [L2].",
  ],
  draft: {
    title: "Requête en indemnisation (art. 429 CPP)",
    outline: [
      "Faits : arrestation, durée de la détention, issue de la procédure",
      "Tort moral : CHF 200 par jour, subsidiairement CHF 100 par jour [S1] [S2]",
      "Perte de gain : revenus prouvés par pièces [L1]",
      "Intérêts à 5 % dès le milieu de la détention [L6]",
      "Conclusions chiffrées",
    ],
  },
  gaps: [
    "Aucune décision vaudoise pertinente n'a été trouvée.",
    "Les revenus de la cliente n'ont pas pu être chiffrés faute de pièces.",
  ],
  follow_up_questions: [
    "Quels intérêts courent sur l'indemnité pour tort moral ?",
    "Comment prouver des revenus non déclarés ?",
  ],
  verification: {
    citations_total: 21,
    citations_verified: 21,
    quotes_total: 5,
    quotes_verified: 4,
    unsupported_statements: [
      "La pratique genevoise tend vers le bas de la fourchette.",
    ],
    warnings: ["Dropped citation S9: not among the retrieved decisions"],
  },
  search_trace: {
    queries: [
      {
        language: "fr",
        query: "indemnité détention provisoire injustifiée tort moral",
        kind: "forum",
        issues: ["I1"],
      },
      {
        language: "fr",
        query: "indemnité détention provisoire injustifiée tort moral",
        kind: "rule",
        issues: ["I1"],
      },
      {
        language: "de",
        query: "Genugtuung Untersuchungshaft ungerechtfertigt",
        kind: "rule",
        issues: ["I1", "I2"],
      },
    ],
    dropped: [
      {
        language: "it",
        query: "riparazione torto morale carcerazione",
        kind: "adverse",
        issues: ["I1"],
      },
    ],
    forum_canton: "GE",
    regime_changes: [{ act: "CPP", since: "2011-01-01" }],
    sources_searched: ["bundesgericht", "chambre_penale", "vd_tc", "echr"],
    sources_without_results: ["vd_tc"],
    levels: {
      federal: { found: 40, read: 6, retained: 2 },
      cantonal: { found: 45, read: 4, retained: 1 },
      international: { found: 2, read: 2, retained: 1 },
    },
    decisions_considered: 87,
    statutes_considered: 12,
    found: [],
  },
  disclaimer:
    "Données de démonstration pour les tests : ce mémo n'est pas un avis juridique.",
});

export function researchFixture(overrides: Partial<Research> = {}): Research {
  return {
    id: 12,
    question: FIXTURE_QUESTION,
    facts: [],
    title: researchMemoFixture.title,
    status: "completed",
    stage: "done",
    progress: 100,
    message: "",
    error: "",
    parent: null,
    options: { sources: [], languages: [], read: [], exclude: [] },
    created_at: "2026-11-30T10:00:00Z",
    updated_at: "2026-11-30T10:03:00Z",
    preview: null,
    result: researchMemoFixture,
    analysis: null,
    ...overrides,
  };
}

/** Partial results of a running research, as the server sends them. */
export const researchPreviewFixture: ResearchPreview = {
  language: "fr",
  missing_facts: ["Issue de la procédure pénale"],
  issues: [
    { id: "I1", question: "Droit à une indemnité pour la détention subie" },
    { id: "I2", question: "Montant du tort moral" },
  ],
  statutes: [
    {
      id: "L1",
      label: "Art. 429 al. 1 CPP",
      act: "CPP",
      article: "429",
      heading: "Prétentions",
      url: "https://www.fedlex.admin.ch/eli/cc/2010/267/fr#art_429",
      from_plan: true,
    },
    {
      id: "L2",
      label: "Art. 431 CPP",
      act: "CPP",
      article: "431",
      heading: "Mesures de contrainte illicites",
      url: "",
      from_plan: false,
    },
  ],
  decisions_found: 87,
  found: [
    {
      citation: "6B_1234/2020",
      source: "bundesgericht",
      record_key: "FIXTURE_CH_BGer_6B-1234-2020",
      court: "Tribunal fédéral",
      level: "federal",
      canton: "CH",
      decision_date: "2021-03-01",
      language: "fr",
      title: "Indemnité pour détention injustifiée",
      rank: 1,
      issues: ["I1"],
      read: true,
    },
    {
      citation: "ACPR/7/2022",
      source: "chambre_penale",
      record_key: "ACPR_7_2022",
      court: "Chambre pénale de recours",
      level: "cantonal",
      canton: "GE",
      decision_date: "2022-06-01",
      language: "fr",
      title: "Frais de défense",
      rank: 2,
      issues: ["I2"],
      read: false,
    },
  ],
  decisions: [
    {
      ...researchMemoFixture.case_law[0],
      id: "",
      status: "read",
    },
    {
      ...researchMemoFixture.case_law[1],
      id: "",
      holding: "",
      quote: "",
      quote_verified: false,
      stance: null,
      relevance_level: null,
      status: "pending",
    },
    {
      ...researchMemoFixture.case_law[3],
      id: "",
      status: "failed",
    },
  ],
};

export const researchSummariesFixture: ResearchSummary[] = [
  {
    id: 12,
    question: FIXTURE_QUESTION,
    title: researchMemoFixture.title,
    status: "completed",
    stage: "done",
    progress: 100,
    created_at: "2026-11-30T10:00:00Z",
    parent: null,
    shared_by: null,
  },
  {
    id: 11,
    question: "Délai pour contester un congé de bail à Genève",
    title: "",
    status: "running",
    stage: "reading",
    progress: 62,
    created_at: "2026-11-30T09:00:00Z",
    parent: null,
    shared_by: null,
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
  credit: "",
  ocr: false,
  unofficial_translation: false,
  text: "Faits\n\nA. Le recourant a été placé en détention provisoire.\n\nConsidérant en droit\n\n2.3 Selon la jurisprudence, le Tribunal fédéral retient un montant de 200 francs par jour en cas de détention injustifiée de courte durée. Pour une détention plus longue, le montant journalier est réduit.\n\n3. La détention a duré 137 jours.",
  links: [],
  sections: null,
  outcome: null,
};

/** An ECHR judgment as the decisions endpoint returns it (fixture). */
export const echrDecisionFixture: Decision = {
  source: "echr",
  record_key: "FIXTURE_ECHR_001-12345",
  court: "Cour européenne des droits de l'homme",
  level: "international",
  canton: "",
  citation: "X c. Suisse, n° 12345/19, 12 janvier 2021",
  decision_date: "2021-01-12",
  language: "fr",
  title: "Droit à réparation (art. 5 § 5)",
  url: "https://hudoc.echr.coe.int/fre?i=001-000000",
  credit: "\u00a9 ECHR-CEDH",
  ocr: true,
  unofficial_translation: true,
  text: "PROCÉDURE\n\n1. À l'origine de l'affaire se trouve une requête.",
  links: [],
  sections: null,
  outcome: null,
};
