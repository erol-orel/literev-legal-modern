import { defineMessages } from "@/i18n/catalog";
import { authMessages } from "@/i18n/messages/auth";
import { shellMessages } from "@/i18n/messages/shell";

/**
 * The public product page. Its memo illustration stays a French memo (a
 * memo is written in the language of its question); only the window
 * around it follows the interface language.
 */
export const landingMessages = defineMessages({
  signIn: authMessages.signIn,
  corpusReview: shellMessages.trailCorpusAnalysis,

  topOfPage: {
    fr: "LiteRev Legal, haut de la page",
    de: "LiteRev Legal, Seitenanfang",
    it: "LiteRev Legal, inizio pagina",
    en: "LiteRev Legal, top of the page",
  },
  sectionsNav: {
    fr: "Sections",
    de: "Abschnitte",
    it: "Sezioni",
    en: "Sections",
  },
  howItWorks: {
    fr: "Fonctionnement",
    de: "So funktioniert es",
    it: "Come funziona",
    en: "How it works",
  },
  verification: {
    fr: "Vérification",
    de: "Prüfung",
    it: "Verifica",
    en: "Verification",
  },
  forPractice: {
    fr: "Pour la pratique",
    de: "Für die Praxis",
    it: "Per la pratica",
    en: "For practice",
  },

  // Hero
  heroEyebrow: {
    fr: "Recherche juridique suisse",
    de: "Schweizer Rechtsrecherche",
    it: "Ricerca giuridica svizzera",
    en: "Swiss legal research",
  },
  heroTitle: {
    fr: "Posez une question juridique.",
    de: "Stellen Sie eine Rechtsfrage.",
    it: "Ponga una domanda giuridica.",
    en: "Ask a legal question.",
  },
  heroTitleAccent: {
    fr: "Recevez un mémo de recherche vérifié.",
    de: "Erhalten Sie ein geprüftes Recherche-Memo.",
    it: "Riceva un memo di ricerca verificato.",
    en: "Get a verified research memo.",
  },
  heroLead: {
    fr: "Les lois fédérales de Fedlex, la jurisprudence fédérale et cantonale en français, en allemand et en italien, et les arrêts de la CourEDH — chaque référence, citation et chiffre vérifié à la source.",
    de: "Bundesrecht aus Fedlex, Rechtsprechung des Bundes und der Kantone auf Französisch, Deutsch und Italienisch sowie Urteile des EGMR – jeder Verweis, jedes Zitat und jede Zahl an der Quelle geprüft.",
    it: "Le leggi federali di Fedlex, la giurisprudenza federale e cantonale in francese, tedesco e italiano, e le sentenze della Corte EDU — ogni riferimento, citazione e cifra verificato alla fonte.",
    en: "Federal statutes from Fedlex, federal and cantonal case law in French, German and Italian, and ECtHR judgments — every citation, quote and figure checked against the source.",
  },
  heroLanguageNote: {
    fr: "Le mémo est rédigé dans la langue de votre question.",
    de: "Das Memo wird in der Sprache Ihrer Frage verfasst.",
    it: "Il memo è redatto nella lingua della sua domanda.",
    en: "The memo is written in the language of your question.",
  },
  researchMemo: {
    fr: "Mémo de recherche",
    de: "Recherche-Memo",
    it: "Memo di ricerca",
    en: "Research memo",
  },

  // Sources
  sources: { fr: "Sources", de: "Quellen", it: "Fonti", en: "Sources" },
  fedlexDetail: {
    fr: "Lois fédérales, article par article",
    de: "Bundesrecht, Artikel für Artikel",
    it: "Leggi federali, articolo per articolo",
    en: "Federal statutes, article by article",
  },
  swissCourts: {
    fr: "Tribunaux suisses",
    de: "Schweizer Gerichte",
    it: "Tribunali svizzeri",
    en: "Swiss courts",
  },
  swissCourtsDetail: {
    fr: "Décisions fédérales et cantonales, via entscheidsuche.ch",
    de: "Entscheide des Bundes und der Kantone, über entscheidsuche.ch",
    it: "Decisioni federali e cantonali, tramite entscheidsuche.ch",
    en: "Federal and cantonal decisions, via entscheidsuche.ch",
  },
  hudocDetail: {
    fr: "Cour européenne des droits de l’homme",
    de: "Europäischer Gerichtshof für Menschenrechte",
    it: "Corte europea dei diritti dell’uomo",
    en: "European Court of Human Rights",
  },

  // How it works
  howTitle: {
    fr: "Lois et jurisprudence, réunies",
    de: "Gesetze und Rechtsprechung, vereint",
    it: "Leggi e giurisprudenza, insieme",
    en: "Statutes and case law, together",
  },
  howLead: {
    fr: "Une seule question lance une recherche complète : les bases légales et leur texte, puis les décisions qui les appliquent — fédérales, cantonales et internationales — lues et vérifiées comme le ferait un confrère.",
    de: "Eine einzige Frage löst eine vollständige Recherche aus: die Rechtsgrundlagen und ihr Wortlaut, dann die Entscheide, die sie anwenden – eidgenössische, kantonale und internationale –, gelesen und geprüft, wie es eine Kollegin oder ein Kollege täte.",
    it: "Una sola domanda avvia una ricerca completa: le basi legali e il loro testo, poi le decisioni che le applicano — federali, cantonali e internazionali — lette e verificate come farebbe un collega.",
    en: "One question runs the whole research: the legal bases and their text, then the decisions that apply them — federal, cantonal and international — read and checked like a colleague would.",
  },
  stepAsk: { fr: "Question", de: "Frage", it: "Domanda", en: "Ask" },
  stepAskBody: {
    fr: "Décrivez la situation et la question en langage courant — en français, en allemand, en italien ou en anglais.",
    de: "Beschreiben Sie den Sachverhalt und die Frage in Alltagssprache – auf Französisch, Deutsch, Italienisch oder Englisch.",
    it: "Descriva la situazione e la domanda in linguaggio corrente — in francese, tedesco, italiano o inglese.",
    en: "Describe the situation and the question in plain language — in French, German, Italian or English.",
  },
  stepSearch: { fr: "Recherche", de: "Suche", it: "Ricerca", en: "Search" },
  stepSearchBody: {
    fr: "L’assistant dégage les questions juridiques, puis recherche dans les lois fédérales et la jurisprudence de tous les degrés de juridiction, dans chaque langue.",
    de: "Der Assistent arbeitet die Rechtsfragen heraus und durchsucht dann das Bundesrecht und die Rechtsprechung aller Instanzen, in jeder Sprache.",
    it: "L’assistente individua le questioni giuridiche, poi cerca nelle leggi federali e nella giurisprudenza di ogni grado di giudizio, in ciascuna lingua.",
    en: "The assistant sets out the issues, then searches the federal statutes and the case law of every court level, in each language.",
  },
  stepRead: { fr: "Lecture", de: "Auswertung", it: "Lettura", en: "Read" },
  stepReadBody: {
    fr: "Il lit intégralement les décisions pertinentes et en extrait les principes, les citations précises et les montants.",
    de: "Er liest die einschlägigen Entscheide vollständig und zieht ihre Kernaussagen, genauen Zitate und Beträge heraus.",
    it: "Legge integralmente le decisioni pertinenti e ne estrae i principi, le citazioni puntuali e gli importi.",
    en: "It reads the relevant decisions in full and draws out their holdings, pinpoint quotes and amounts.",
  },
  stepVerify: {
    fr: "Vérification",
    de: "Prüfung",
    it: "Verifica",
    en: "Verify",
  },
  stepVerifyBody: {
    fr: "Chaque référence, citation et chiffre est vérifié dans les sources avant que le mémo ne vous soit présenté.",
    de: "Jeder Verweis, jedes Zitat und jede Zahl wird an den Quellen geprüft, bevor Ihnen das Memo angezeigt wird.",
    it: "Ogni riferimento, citazione e cifra è verificato sulle fonti prima che il memo Le sia mostrato.",
    en: "Each citation, quote and figure is checked against the sources before the memo is shown to you.",
  },
  tileStatutes: {
    fr: "Les lois fédérales avec leur texte",
    de: "Bundesrecht mit Wortlaut",
    it: "Le leggi federali con il loro testo",
    en: "Federal statutes with their text",
  },
  tileStatutesBody: {
    fr: "Les dispositions proviennent de Fedlex, article par article : le mémo cite le texte sur lequel il s’appuie et renvoie à la version officielle.",
    de: "Die Bestimmungen stammen aus Fedlex, Artikel für Artikel: Das Memo zitiert den Wortlaut, auf den es sich stützt, und verlinkt die amtliche Fassung.",
    it: "Le disposizioni provengono da Fedlex, articolo per articolo: il memo cita il testo su cui si basa e rinvia alla versione ufficiale.",
    en: "Provisions come from Fedlex, article by article: the memo quotes the text it relies on and links to the official version.",
  },
  tileLevels: {
    fr: "Tous les degrés de juridiction",
    de: "Alle Instanzen",
    it: "Tutti i gradi di giudizio",
    en: "Every court level",
  },
  tileLevelsBody: {
    fr: "Le Tribunal fédéral et les autres tribunaux fédéraux, les tribunaux cantonaux et la Cour européenne des droits de l’homme, regroupés par degré dans le mémo.",
    de: "Das Bundesgericht und die anderen eidgenössischen Gerichte, die kantonalen Gerichte und der Europäische Gerichtshof für Menschenrechte, im Memo nach Instanz gruppiert.",
    it: "Il Tribunale federale e gli altri tribunali federali, i tribunali cantonali e la Corte europea dei diritti dell’uomo, raggruppati per grado nel memo.",
    en: "The Federal Supreme Court and the other federal courts, cantonal courts and the European Court of Human Rights, grouped by level in the memo.",
  },
  tileOpen: {
    fr: "Ouvrir chaque décision",
    de: "Jeden Entscheid öffnen",
    it: "Aprire ogni decisione",
    en: "Open any decision",
  },
  tileOpenBody: {
    fr: "Le texte intégral s’ouvre au passage cité, avec les décisions qu’il cite, celles qui le citent et son historique de recours.",
    de: "Der Volltext öffnet sich an der zitierten Stelle, mit den darin zitierten Entscheiden, den Entscheiden, die ihn zitieren, und seinem Rechtsmittelverlauf.",
    it: "Il testo integrale si apre al passaggio citato, con le decisioni che cita, quelle che lo citano e la cronologia dei ricorsi.",
    en: "The full text opens at the quoted passage, with the decisions it cites, the decisions citing it and its appeal history.",
  },

  // Verification
  verificationTitle: {
    fr: "Chaque référence vérifiée",
    de: "Jeder Verweis geprüft",
    it: "Ogni riferimento verificato",
    en: "Every citation verified",
  },
  verificationLead: {
    fr: "Un mémo de recherche n’est utile que si l’on peut s’y fier. Avant que vous ne voyiez le mémo, l’assistant vérifie ce qu’il affirme dans les sources trouvées, et le mémo indique ce qui a été vérifié.",
    de: "Ein Recherche-Memo nützt nur, wenn man sich darauf verlassen kann. Bevor Sie das Memo sehen, prüft der Assistent seine Aussagen an den gefundenen Quellen, und das Memo weist aus, was geprüft wurde.",
    it: "Un memo di ricerca è utile solo se ci si può fidare. Prima che Lei veda il memo, l’assistente verifica ciò che afferma sulle fonti trovate, e il memo indica ciò che è stato verificato.",
    en: "A research memo is only useful if you can rely on it. Before you see the memo, the assistant checks what it says against the sources it retrieved, and the memo reports what was checked.",
  },
  verificationPoint1: {
    fr: "Le mémo ne cite que les lois et décisions trouvées par la recherche.",
    de: "Das Memo zitiert nur die Erlasse und Entscheide, die die Recherche gefunden hat.",
    it: "Il memo cita solo le leggi e le decisioni trovate dalla ricerca.",
    en: "The memo cites only the statutes and decisions the research retrieved.",
  },
  verificationPoint2: {
    fr: "Les citations sont comparées au texte intégral de la décision, avec leur référence précise.",
    de: "Zitate werden mit dem Volltext des Entscheids abgeglichen, samt genauer Fundstelle.",
    it: "Le citazioni sono confrontate con il testo integrale della decisione, con il loro riferimento puntuale.",
    en: "Quotes are matched against the full text of the decision, with their pinpoint.",
  },
  verificationPoint3: {
    fr: "Les montants et chiffres sont comparés à la source ; ceux qu’elle ne confirme pas sont retirés.",
    de: "Beträge und Zahlen werden mit der Quelle verglichen; nicht belegte werden entfernt.",
    it: "Importi e cifre sono confrontati con la fonte; quelli non confermati sono rimossi.",
    en: "Amounts and figures are compared with the source; unsupported ones are removed.",
  },
  verificationPoint4: {
    fr: "Les délais sont signalés pour que vous les confirmiez avant de vous y fier.",
    de: "Fristen werden markiert, damit Sie sie bestätigen, bevor Sie sich darauf verlassen.",
    it: "I termini sono segnalati affinché Lei li confermi prima di farvi affidamento.",
    en: "Deadlines are flagged for you to confirm before you rely on them.",
  },
  checkCitations: {
    fr: "Références",
    de: "Verweise",
    it: "Riferimenti",
    en: "Citations",
  },
  checkCitationsDetail: {
    fr: "Chacune renvoie à une loi ou à une décision trouvée",
    de: "Jeder führt zu einem gefundenen Erlass oder Entscheid",
    it: "Ognuno rinvia a una legge o a una decisione trovata",
    en: "Each one resolves to a retrieved statute or decision",
  },
  checkQuotes: {
    fr: "Citations",
    de: "Zitate",
    it: "Citazioni",
    en: "Quotes",
  },
  checkQuotesDetail: {
    fr: "Retrouvées mot pour mot dans la décision, au passage indiqué",
    de: "Wörtlich im Entscheid gefunden, an der angegebenen Stelle",
    it: "Trovate parola per parola nella decisione, nel passaggio indicato",
    en: "Found word for word in the decision, at the pinpoint",
  },
  checkAmounts: {
    fr: "Montants",
    de: "Beträge",
    it: "Importi",
    en: "Amounts",
  },
  checkAmountsDetail: {
    fr: "Présents dans la source à laquelle ils sont attribués",
    de: "In der Quelle enthalten, der sie zugeschrieben werden",
    it: "Presenti nella fonte a cui sono attribuiti",
    en: "Present in the source they are attributed to",
  },
  checkDeadlines: {
    fr: "Délais",
    de: "Fristen",
    it: "Termini",
    en: "Deadlines",
  },
  checkDeadlinesDetail: {
    fr: "Signalés pour que vous les confirmiez",
    de: "Zur Bestätigung markiert",
    it: "Segnalati perché Lei li confermi",
    en: "Flagged for you to confirm",
  },

  // For practice
  practiceTitle: {
    fr: "Conçu pour la pratique",
    de: "Für die Praxis gemacht",
    it: "Pensato per la pratica",
    en: "Built for practice",
  },
  practiceLead: {
    fr: "La réponse d’abord, puis ce qu’il faut pour agir : le mémo suit l’ordre dans lequel travaille un avocat.",
    de: "Zuerst die Antwort, dann was Sie zum Handeln brauchen: Das Memo folgt der Reihenfolge, in der Anwältinnen und Anwälte arbeiten.",
    it: "Prima la risposta, poi ciò che serve per agire: il memo segue l’ordine in cui lavora un avvocato.",
    en: "The answer comes first, then what you need to act on it: the memo reads in the order a lawyer works.",
  },
  scenarios: {
    fr: "Scénarios",
    de: "Szenarien",
    it: "Scenari",
    en: "Scenarios",
  },
  scenariosBody: {
    fr: "Chaque fait que la question laisse ouvert devient un scénario « si … alors … », avec son issue et sa fourchette de montants.",
    de: "Jede Tatsache, die die Frage offenlässt, wird zu einem Szenario «wenn … dann …» mit seinem Ergebnis und seiner Betragsspanne.",
    it: "Ogni fatto che la domanda lascia aperto diventa uno scenario «se … allora …», con il suo esito e l’intervallo degli importi.",
    en: "Each fact the question leaves open becomes an “if … then …” scenario, with its outcome and amount range.",
  },
  procedure: {
    fr: "Procédure et délais",
    de: "Verfahren und Fristen",
    it: "Procedura e termini",
    en: "Procedure and deadlines",
  },
  procedureBody: {
    fr: "Les étapes de la procédure et leurs délais, avec les dispositions sur lesquelles ils reposent.",
    de: "Die Verfahrensschritte und ihre Fristen, mit den Bestimmungen, auf denen sie beruhen.",
    it: "Le fasi della procedura e i relativi termini, con le disposizioni su cui si fondano.",
    en: "The procedural steps and their deadlines, with the provisions they rest on.",
  },
  comparableAwards: {
    fr: "Montants comparables",
    de: "Vergleichbare Beträge",
    it: "Importi comparabili",
    en: "Comparable awards",
  },
  comparableAwardsBody: {
    fr: "Les montants alloués dans des décisions comparables, triables par année, montant, jours ou taux journalier.",
    de: "In vergleichbaren Entscheiden zugesprochene Beträge, sortierbar nach Jahr, Betrag, Tagen oder Tagesansatz.",
    it: "Gli importi riconosciuti in decisioni comparabili, ordinabili per anno, importo, giorni o importo giornaliero.",
    en: "Amounts awarded in comparable decisions, sortable by year, amount, days or daily rate.",
  },
  courtPreparation: {
    fr: "Préparation de l’audience",
    de: "Vorbereitung der Verhandlung",
    it: "Preparazione dell’udienza",
    en: "Court preparation",
  },
  courtPreparationBody: {
    fr: "Un plan de plaidoirie, les preuves à réunir, des questions pour le client et une liste de contrôle.",
    de: "Eine Gliederung des Plädoyers, die zu beschaffenden Beweise, Fragen an die Klientschaft und eine Checkliste.",
    it: "Uno schema dell’arringa, le prove da raccogliere, domande per il cliente e una lista di controllo.",
    en: "A pleading outline, the evidence to gather, questions for the client and a checklist.",
  },
  draftOutline: {
    fr: "Plan de l’écriture",
    de: "Gliederung der Rechtsschrift",
    it: "Schema dell’atto",
    en: "Draft outline",
  },
  draftOutlineBody: {
    fr: "Un plan numéroté de l’écriture, prêt à copier dans votre projet.",
    de: "Eine nummerierte Gliederung der Rechtsschrift, bereit zum Kopieren in Ihren Entwurf.",
    it: "Uno schema numerato dell’atto, pronto da copiare nella sua bozza.",
    en: "A numbered outline of the filing, ready to copy into your draft.",
  },
  wordExport: {
    fr: "Export Word",
    de: "Word-Export",
    it: "Esportazione Word",
    en: "Word export",
  },
  wordExportBody: {
    fr: "Exportez le mémo dans Word, copiez-le en texte ou imprimez-le, avec les références en toutes lettres.",
    de: "Exportieren Sie das Memo nach Word, kopieren Sie es als Text oder drucken Sie es, mit ausgeschriebenen Verweisen.",
    it: "Esporti il memo in Word, lo copi come testo o lo stampi, con i riferimenti per esteso.",
    en: "Export the memo to Word, copy it as text or print it, with the citations spelled out.",
  },

  // Corpus review
  alsoIncluded: {
    fr: "Également inclus",
    de: "Ebenfalls enthalten",
    it: "Include anche",
    en: "Also included",
  },
  corpusLead: {
    fr: "Quand une question appelle tout un ensemble de jurisprudence plutôt qu’un mémo, passez-le en revue décision par décision.",
    de: "Wenn eine Frage nicht nach einem Memo, sondern nach einem ganzen Bestand an Rechtsprechung verlangt, sichten Sie diesen Entscheid für Entscheid.",
    it: "Quando una domanda richiede un intero insieme di giurisprudenza anziché un memo, lo esamini decisione per decisione.",
    en: "When a question calls for a whole body of case law rather than a memo, review it decision by decision.",
  },
  booleanSearch: {
    fr: "Recherche booléenne",
    de: "Boolesche Suche",
    it: "Ricerca booleana",
    en: "Boolean search",
  },
  booleanSearchBody: {
    fr: "Construisez une requête précise sur les décisions des tribunaux que vous choisissez.",
    de: "Erstellen Sie eine präzise Abfrage über die Entscheide der von Ihnen gewählten Gerichte.",
    it: "Costruisca una query precisa sulle decisioni dei tribunali che sceglie.",
    en: "Build a precise query over the decisions of the courts you choose.",
  },
  clustering: {
    fr: "Regroupement",
    de: "Themengruppen",
    it: "Raggruppamento",
    en: "Clustering",
  },
  clusteringBody: {
    fr: "Les résultats sont regroupés par thème sur une carte, chaque groupe étant nommé et résumé.",
    de: "Die Ergebnisse werden auf einer Karte nach Themen gruppiert, jede Gruppe benannt und zusammengefasst.",
    it: "I risultati sono raggruppati per tema su una mappa, ogni gruppo con un titolo e un riassunto.",
    en: "The results are grouped by topic on a map, each group labelled and summarised.",
  },
  selectionQuestions: {
    fr: "Questions sur une sélection",
    de: "Fragen zu einer Auswahl",
    it: "Domande su una selezione",
    en: "Questions over a selection",
  },
  selectionQuestionsBody: {
    fr: "Conservez les décisions pertinentes et posez une question : une réponse sourcée par décision.",
    de: "Behalten Sie die relevanten Entscheide und stellen Sie eine Frage: eine belegte Antwort pro Entscheid.",
    it: "Tenga le decisioni rilevanti e ponga una domanda: una risposta con citazioni per decisione.",
    en: "Keep the decisions that matter and ask a question: one cited answer per decision.",
  },

  // Call to action and footer
  ctaTitle: {
    fr: "Commencez par une question.",
    de: "Beginnen Sie mit einer Frage.",
    it: "Inizi con una domanda.",
    en: "Start with a question.",
  },
  ctaBody: {
    fr: "Connectez-vous et posez-la comme vous la poseriez à un confrère.",
    de: "Melden Sie sich an und stellen Sie sie so, wie Sie eine Kollegin oder einen Kollegen fragen würden.",
    it: "Acceda e la ponga come la porrebbe a un collega.",
    en: "Sign in and ask it the way you would ask a colleague.",
  },
  footer: {
    fr: "Un outil de recherche pour les professionnels du droit. Il ne remplace pas un conseil juridique : vérifiez les sources avant de vous y fier.",
    de: "Ein Recherchewerkzeug für Juristinnen und Juristen. Es ersetzt keine Rechtsberatung: Prüfen Sie die Quellen, bevor Sie sich darauf verlassen.",
    it: "Uno strumento di ricerca per i professionisti del diritto. Non sostituisce una consulenza legale: verifichi le fonti prima di farvi affidamento.",
    en: "A research tool for legal professionals. It does not replace legal advice: check the sources before relying on them.",
  },
});
