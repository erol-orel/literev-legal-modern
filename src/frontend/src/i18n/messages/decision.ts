import { defineMessages } from "@/i18n/catalog";

/**
 * The decision viewer (`/decision/…`): its header, find-in-text, « Cited
 * by », the statute popovers and the statute page. Labels drawn from the decision itself
 * (outcome, section names) follow the decision's language instead.
 */
export const decisionMessages = defineMessages({
  // Header
  backToDossiers: {
    fr: "Dossiers",
    de: "Dossiers",
    it: "Dossier",
    en: "Matters",
  },
  levelFederal: { fr: "Fédéral", de: "Bund", it: "Federale", en: "Federal" },
  levelCantonal: {
    fr: "Cantonal",
    de: "Kantonal",
    it: "Cantonale",
    en: "Cantonal",
  },
  historyFailedTitle: {
    fr: "Suites de cette décision non vérifiées",
    de: "Weiterzug dieses Entscheids nicht geprüft",
    it: "Seguito di questa decisione non verificato",
    en: "Later history of this decision not checked",
  },
  historyFailedBody: {
    fr: "La recherche d’un recours n’a pas abouti : cette décision a pu être annulée ou modifiée. Vérifiez avant de la citer.",
    de: "Die Suche nach einem Rechtsmittelentscheid ist fehlgeschlagen: Dieser Entscheid kann aufgehoben oder geändert worden sein. Prüfen Sie dies, bevor Sie ihn zitieren.",
    it: "La ricerca di un ricorso non è riuscita: questa decisione può essere stata annullata o modificata. Verifichi prima di citarla.",
    en: "The search for an appeal did not go through: this decision may have been set aside or amended. Check before citing it.",
  },
  levelInternational: {
    fr: "International",
    de: "International",
    it: "Internazionale",
    en: "International",
  },
  levelAdministrative: {
    fr: "Pratique administrative · pas un tribunal",
    de: "Verwaltungspraxis · kein Gericht",
    it: "Prassi amministrativa · non un tribunale",
    en: "Administrative practice · not a court",
  },
  levelArbitration: {
    fr: "Arbitrage · pas un tribunal étatique",
    de: "Schiedsgerichtsbarkeit · kein staatliches Gericht",
    it: "Arbitrato · non un tribunale statale",
    en: "Arbitration · not a state court",
  },
  decisionActions: {
    fr: "Actions sur la décision",
    de: "Aktionen zum Entscheid",
    it: "Azioni sulla decisione",
    en: "Decision actions",
  },
  copyCitation: {
    fr: "Copier la référence",
    de: "Zitierung kopieren",
    it: "Copia il riferimento",
    en: "Copy citation",
  },
  citationCopied: {
    fr: "Référence copiée",
    de: "Zitierung kopiert",
    it: "Riferimento copiato",
    en: "Citation copied",
  },
  researchFromDecision: {
    fr: "Rechercher à partir de cette décision",
    de: "Recherche zu diesem Entscheid",
    it: "Ricerca a partire da questa decisione",
    en: "Research from this decision",
  },
  original: {
    fr: "Original",
    de: "Original",
    it: "Originale",
    en: "Original",
  },

  // Subsequent history and provenance
  setAsideOnAppeal: {
    fr: "Annulée sur recours",
    de: "Im Rechtsmittelverfahren aufgehoben",
    it: "Annullata su ricorso",
    en: "Set aside on appeal",
  },
  partlySetAsideOnAppeal: {
    fr: "Partiellement annulée sur recours",
    de: "Im Rechtsmittelverfahren teilweise aufgehoben",
    it: "Parzialmente annullata su ricorso",
    en: "Partly set aside on appeal",
  },
  appealDismissed: {
    fr: "Recours rejeté",
    de: "Rechtsmittel abgewiesen",
    it: "Ricorso respinto",
    en: "Appeal dismissed",
  },
  historyNote: {
    fr: "Tiré du dispositif de la décision sur recours. Consultez-la avant de vous fonder sur cette décision.",
    de: "Dem Dispositiv des Rechtsmittelentscheids entnommen. Lesen Sie ihn, bevor Sie sich auf den vorliegenden Entscheid stützen.",
    it: "Tratto dal dispositivo della decisione su ricorso. La consulti prima di fondarsi su questa decisione.",
    en: "Read from the ruling's operative part. Open it before relying on this decision.",
  },
  administrativeTitle: {
    fr: "Pratique administrative, pas de la jurisprudence",
    de: "Verwaltungspraxis, keine Rechtsprechung",
    it: "Prassi amministrativa, non giurisprudenza",
    en: "Administrative practice, not case law",
  },
  administrativeText: {
    fr: "Rendue par un gouvernement ou une autorité administrative, non par un tribunal. Citez-la comme pratique administrative, non comme jurisprudence.",
    de: "Von einer Regierung oder einer Verwaltungsbehörde entschieden, nicht von einem Gericht. Zitieren Sie ihn als Verwaltungspraxis, nicht als Rechtsprechung.",
    it: "Emanata da un governo o da un’autorità amministrativa, non da un tribunale. La citi come prassi amministrativa, non come giurisprudenza.",
    en: "Decided by a government or an administrative authority, not by a court. Cite it as administrative practice, not as case law.",
  },
  arbitrationTitle: {
    fr: "Sentence arbitrale, pas un tribunal étatique",
    de: "Schiedsspruch, kein staatliches Gericht",
    it: "Lodo arbitrale, non un tribunale statale",
    en: "Arbitral award, not a state court",
  },
  arbitrationText: {
    fr: "Rendue par un tribunal arbitral privé, non par un tribunal étatique. Citez-la comme sentence arbitrale, non comme jurisprudence.",
    de: "Von einem privaten Schiedsgericht entschieden, nicht von einem staatlichen Gericht. Zitieren Sie ihn als Schiedsspruch, nicht als Rechtsprechung.",
    it: "Pronunciata da un tribunale arbitrale privato, non da un tribunale statale. La citi come lodo arbitrale, non come giurisprudenza.",
    en: "Decided by a private arbitral tribunal, not by a state court. Cite it as an award, not as case law.",
  },
  ocrTitle: {
    fr: "Texte issu d’un document numérisé",
    de: "Text aus einem gescannten Dokument",
    it: "Testo da un documento scansionato",
    en: "Text from a scanned document",
  },
  ocrText: {
    fr: "Ce texte a été produit par OCR (reconnaissance optique de caractères) d’un document numérisé et peut contenir des erreurs. Vérifiez les citations dans l’original avant de vous y fonder.",
    de: "Dieser Text wurde mittels OCR (optischer Zeichenerkennung) aus einem gescannten Dokument gewonnen und kann Fehler enthalten. Prüfen Sie Zitate am Original, bevor Sie sich darauf stützen.",
    it: "Questo testo è stato prodotto tramite OCR (riconoscimento ottico dei caratteri) di un documento scansionato e può contenere errori. Verifichi le citazioni sull’originale prima di fondarsi su di esse.",
    en: "This text was produced by OCR (optical character recognition) of a scanned document and may contain errors. Check quotes against the original before relying on them.",
  },
  unofficialTitle: {
    fr: "Traduction non officielle",
    de: "Nichtamtliche Übersetzung",
    it: "Traduzione non ufficiale",
    en: "Unofficial translation",
  },
  unofficialText: {
    fr: "Cette traduction n’émane pas de la Cour ; seules les versions dans les langues officielles font foi.",
    de: "Diese Übersetzung stammt nicht vom Gerichtshof; massgebend sind nur die Fassungen in den Amtssprachen.",
    it: "Questa traduzione non è stata fatta dalla Corte; fanno fede solo le versioni nelle lingue ufficiali.",
    en: "This translation was not made by the Court; only the official language versions are authentic.",
  },

  // Find in text
  findInText: {
    fr: "Rechercher dans le texte",
    de: "Im Text suchen",
    it: "Cerca nel testo",
    en: "Find in text",
  },
  findPlaceholder: {
    fr: "Rechercher dans le texte (accents et majuscules ignorés)",
    de: "Im Text suchen (ohne Akzente und Gross-/Kleinschreibung)",
    it: "Cerca nel testo (accenti e maiuscole ignorati)",
    en: "Find in text (accents and case ignored)",
  },
  findTooShort: {
    fr: "Saisissez au moins deux caractères",
    de: "Geben Sie mindestens zwei Zeichen ein",
    it: "Digiti almeno due caratteri",
    en: "Type at least two characters",
  },
  noMatches: {
    fr: "Aucun résultat",
    de: "Keine Treffer",
    it: "Nessun risultato",
    en: "No matches",
  },
  matchPosition: {
    fr: "{current} sur {total}",
    de: "{current} von {total}",
    it: "{current} di {total}",
    en: "{current} of {total}",
  },
  clearSearch: {
    fr: "Effacer la recherche",
    de: "Suche löschen",
    it: "Cancella la ricerca",
    en: "Clear search",
  },
  previousMatch: {
    fr: "Résultat précédent",
    de: "Vorheriger Treffer",
    it: "Risultato precedente",
    en: "Previous match",
  },
  nextMatch: {
    fr: "Résultat suivant",
    de: "Nächster Treffer",
    it: "Risultato successivo",
    en: "Next match",
  },
  sectionsNav: {
    fr: "Parties de la décision",
    de: "Abschnitte des Entscheids",
    it: "Sezioni della decisione",
    en: "Sections of the decision",
  },
  jumpTo: { fr: "Aller à", de: "Springen zu", it: "Vai a", en: "Jump to" },

  // Page states
  textTab: { fr: "Texte", de: "Text", it: "Testo", en: "Text" },
  citedByTab: {
    fr: "Citée par",
    de: "Zitiert in",
    it: "Citata da",
    en: "Cited by",
  },
  withPassagesToCheck: {
    fr: ", avec des passages à vérifier",
    de: ", mit zu prüfenden Stellen",
    it: ", con passaggi da verificare",
    en: ", with passages to check",
  },
  invalidLink: {
    fr: "Lien invalide",
    de: "Ungültiger Link",
    it: "Link non valido",
    en: "Invalid link",
  },
  invalidLinkBody: {
    fr: "Un lien vers une décision doit contenir une source et un identifiant.",
    de: "Ein Link zu einem Entscheid muss eine Quelle und eine Kennung enthalten.",
    it: "Un link a una decisione deve contenere una fonte e un identificativo.",
    en: "A decision link needs a source and a record key.",
  },
  loadingDecision: {
    fr: "Chargement de la décision",
    de: "Entscheid wird geladen",
    it: "Caricamento della decisione",
    en: "Loading decision",
  },
  notFound: {
    fr: "Décision introuvable",
    de: "Entscheid nicht gefunden",
    it: "Decisione non trovata",
    en: "Decision not found",
  },
  notFoundBody: {
    fr: "Cette décision ne figure pas dans l’index de jurisprudence (elle n’a peut-être pas encore été importée).",
    de: "Dieser Entscheid ist nicht im Rechtsprechungsindex enthalten (er wurde möglicherweise noch nicht importiert).",
    it: "Questa decisione non figura nell’indice della giurisprudenza (forse non è ancora stata importata).",
    en: "This decision is not in the case-law index (it may not have been imported yet).",
  },
  loadFailedTitle: {
    fr: "Impossible de charger la décision",
    de: "Entscheid konnte nicht geladen werden",
    it: "Impossibile caricare la decisione",
    en: "Could not load the decision",
  },
  loadFailed: {
    fr: "La décision n’a pas pu être chargée.",
    de: "Der Entscheid konnte nicht geladen werden.",
    it: "Non è stato possibile caricare la decisione.",
    en: "The decision could not be loaded.",
  },
  noText: {
    fr: "Aucun texte disponible",
    de: "Kein Text verfügbar",
    it: "Nessun testo disponibile",
    en: "No text available",
  },
  noTextBody: {
    fr: "Le texte intégral de cette décision n’est pas indexé.",
    de: "Der Volltext dieses Entscheids ist nicht indexiert.",
    it: "Il testo integrale di questa decisione non è indicizzato.",
    en: "The full text of this decision is not indexed.",
  },
  noTextOpenOriginal: {
    fr: "Le texte intégral de cette décision n’est pas indexé. Consultez plutôt l’original.",
    de: "Der Volltext dieses Entscheids ist nicht indexiert. Öffnen Sie stattdessen das Original.",
    it: "Il testo integrale di questa decisione non è indicizzato. Apra invece l’originale.",
    en: "The full text of this decision is not indexed. Open the original instead.",
  },

  // Outcome
  outcomePrefix: {
    fr: "Issue : ",
    de: "Ausgang: ",
    it: "Esito: ",
    en: "Outcome: ",
  },
  outcomeByCourt: {
    fr: "Classification de la décision par le tribunal lui-même.",
    de: "Eigene Einordnung des Entscheids durch das Gericht.",
    it: "Classificazione della decisione data dal tribunale stesso.",
    en: "The court's own classification of the decision.",
  },
  outcomeFromPassage: {
    fr: "Tiré du dispositif : {passage}",
    de: "Dem Dispositiv entnommen: {passage}",
    it: "Tratto dal dispositivo: {passage}",
    en: "Read from the operative part: {passage}",
  },
  outcomeFromOperative: {
    fr: "Tiré du dispositif.",
    de: "Dem Dispositiv entnommen.",
    it: "Tratto dal dispositivo.",
    en: "Read from the operative part.",
  },

  // « Cited by »
  treatmentCited: { fr: "Citée", de: "Zitiert", it: "Citata", en: "Cited" },
  treatmentDistinguished: {
    fr: "Distinction ?",
    de: "Abgegrenzt?",
    it: "Distinzione?",
    en: "Distinguished?",
  },
  treatmentDistinguishedHint: {
    fr: "La formulation suggère que ce cas se distingue de la décision citée. Lisez le passage.",
    de: "Der Wortlaut deutet darauf hin, dass dieser Fall vom zitierten Entscheid abgegrenzt wurde. Lesen Sie die Stelle.",
    it: "La formulazione suggerisce che questo caso si distingue dalla decisione citata. Legga il passaggio.",
    en: "The wording suggests this case was distinguished from the cited one. Read the passage.",
  },
  treatmentCriticized: {
    fr: "Critiquée ?",
    de: "Kritisiert?",
    it: "Criticata?",
    en: "Criticised?",
  },
  treatmentCriticizedHint: {
    fr: "La formulation suggère une critique de la décision citée. Lisez le passage.",
    de: "Der Wortlaut deutet auf Kritik am zitierten Entscheid hin. Lesen Sie die Stelle.",
    it: "La formulazione suggerisce una critica della decisione citata. Legga il passaggio.",
    en: "The wording suggests criticism of the cited decision. Read the passage.",
  },
  treatmentOverruled: {
    fr: "Revirement ?",
    de: "Praxisänderung?",
    it: "Cambiamento di giurisprudenza?",
    en: "Overruled?",
  },
  treatmentOverruledHint: {
    fr: "La formulation suggère un changement de jurisprudence. Lisez le passage avant de vous fonder sur la décision citée.",
    de: "Der Wortlaut deutet auf eine Praxisänderung hin. Lesen Sie die Stelle, bevor Sie sich auf den zitierten Entscheid stützen.",
    it: "La formulazione suggerisce un cambiamento di giurisprudenza. Legga il passaggio prima di fondarsi sulla decisione citata.",
    en: "The wording suggests a change of case law. Read the passage before relying on the cited decision.",
  },
  appealAllowed: {
    fr: "Recours admis",
    de: "Rechtsmittel gutgeheissen",
    it: "Ricorso accolto",
    en: "Appeal allowed",
  },
  appealPartlyAllowed: {
    fr: "Recours partiellement admis",
    de: "Rechtsmittel teilweise gutgeheissen",
    it: "Ricorso parzialmente accolto",
    en: "Appeal partly allowed",
  },
  citedByLoading: {
    fr: "Chargement des décisions qui citent celle-ci",
    de: "Die Entscheide, die diesen zitieren, werden geladen",
    it: "Caricamento delle decisioni che citano questa",
    en: "Loading the decisions that cite this one",
  },
  citedByFailedTitle: {
    fr: "Impossible de rechercher les décisions citantes",
    de: "Die zitierenden Entscheide konnten nicht gesucht werden",
    it: "Impossibile cercare le decisioni citanti",
    en: "Could not search the citing decisions",
  },
  citedByFailed: {
    fr: "Les décisions citantes n’ont pas pu être chargées.",
    de: "Die zitierenden Entscheide konnten nicht geladen werden.",
    it: "Non è stato possibile caricare le decisioni citanti.",
    en: "The citing decisions could not be loaded.",
  },
  citedByEmptyTitle: {
    fr: "Aucune décision citante trouvée",
    de: "Kein zitierender Entscheid gefunden",
    it: "Nessuna decisione citante trovata",
    en: "No citing decision found",
  },
  noCitingDecision: {
    fr: "Aucune décision de la jurisprudence disponible ici ne cite {cited}.",
    de: "Kein Entscheid der hier verfügbaren Rechtsprechung zitiert {cited}.",
    it: "Nessuna decisione della giurisprudenza disponibile qui cita {cited}.",
    en: "No decision in this deployment's case law cites {cited}.",
  },
  noPhrase: {
    fr: "Le numéro de cette décision est trop générique pour être recherché dans d’autres décisions.",
    de: "Die Nummer dieses Entscheids ist zu allgemein, um in anderen Entscheiden danach zu suchen.",
    it: "Il numero di questa decisione è troppo generico per cercarlo in altre decisioni.",
    en: "This decision's number is too generic to search for in other decisions.",
  },
  citedBySummary: {
    fr: {
      one: "{count} décision cite {cited}, la plus récente d’abord.",
      other: "{count} décisions citent {cited}, les plus récentes d’abord.",
    },
    de: {
      one: "{count} Entscheid zitiert {cited}, der neueste zuerst.",
      other: "{count} Entscheide zitieren {cited}, die neuesten zuerst.",
    },
    it: {
      one: "{count} decisione cita {cited}, la più recente per prima.",
      other: "{count} decisioni citano {cited}, le più recenti per prime.",
    },
    en: {
      one: "{count} decision cites {cited}, the most recent first.",
      other: "{count} decisions cite {cited}, the most recent first.",
    },
  },
  citedByMethod: {
    fr: "« Distinction ? », « Critiquée ? » et « Revirement ? » sont déduits de la formulation autour de la citation, selon des règles vérifiées à la main sur cette jurisprudence ; tout le reste demeure « Citée ». Ce sont des indices, pas des verdicts.",
    de: "«Abgegrenzt?», «Kritisiert?» und «Praxisänderung?» werden aus dem Wortlaut rund um das Zitat abgeleitet, nach Regeln, die von Hand an dieser Rechtsprechung geprüft wurden; alles andere bleibt «Zitiert». Es sind Hinweise, keine Bewertungen.",
    it: "«Distinzione?», «Criticata?» e «Cambiamento di giurisprudenza?» sono dedotti dalla formulazione intorno alla citazione, secondo regole verificate a mano su questa giurisprudenza; tutto il resto rimane «Citata». Sono indizi, non verdetti.",
    en: "“Distinguished?”, “Criticised?” and “Overruled?” are read from the wording around the citation, with rules checked by hand on this case law; anything else stays “Cited”. They are hints, not verdicts.",
  },
  appealRuling: {
    fr: "Décision sur recours contre cette décision :",
    de: "Entscheid über ein Rechtsmittel gegen diesen Entscheid:",
    it: "Decisione su ricorso contro questa decisione:",
    en: "Ruling on an appeal against this decision:",
  },
  citedByWindow: {
    fr: "Seules les {max} plus récentes sont listées.",
    de: "Nur die {max} neuesten werden aufgeführt.",
    it: "Sono elencate solo le {max} più recenti.",
    en: "Only the {max} most recent are listed.",
  },
  publishedTitle: {
    fr: "Publiée sous {citation}",
    de: "Publiziert als {citation}",
    it: "Pubblicata come {citation}",
    en: "Published as {citation}",
  },
  publishedBody: {
    fr: "La plupart des décisions citent la version publiée : voir les décisions qui la citent.",
    de: "Die meisten Entscheide zitieren die publizierte Fassung: siehe die Entscheide, die sie zitieren.",
    it: "La maggior parte delle decisioni cita la versione pubblicata: vedi le decisioni che la citano.",
    en: "Most decisions cite the published version: see the decisions that cite it.",
  },
  publishedLink: {
    fr: "Décisions citant {citation}",
    de: "Entscheide, die {citation} zitieren",
    it: "Decisioni che citano {citation}",
    en: "Decisions citing {citation}",
  },
  signalsTitle: {
    fr: "À vérifier : formulations susceptibles de remettre en cause cette décision",
    de: "Zu prüfen: Formulierungen, die diesen Entscheid in Frage stellen könnten",
    it: "Da verificare: formulazioni che potrebbero mettere in discussione questa decisione",
    en: "To check: wording that may question this decision",
  },
  signalsBody: {
    fr: "Ces passages citent cette décision à proximité de termes de critique ou de changement de jurisprudence. C’est un signal tiré du texte, pas un verdict : lisez-les.",
    de: "Diese Stellen zitieren den Entscheid in der Nähe von Formulierungen, die auf Kritik oder eine Praxisänderung hindeuten. Das ist ein Hinweis aus dem Text, keine Bewertung: Lesen Sie die Stellen.",
    it: "Questi passaggi citano questa decisione vicino a parole di critica o di cambiamento di giurisprudenza. È un segnale tratto dal testo, non un verdetto: li legga.",
    en: "These passages cite this decision near words of criticism or of a change of case law. It is a signal from the text, not a verdict: read them.",
  },
  citedByRange: {
    fr: "{from}–{to} sur {total}",
    de: "{from}–{to} von {total}",
    it: "{from}–{to} di {total}",
    en: "{from}–{to} of {total}",
  },
  citedByPages: {
    fr: "Pages des décisions citantes",
    de: "Seiten der zitierenden Entscheide",
    it: "Pagine delle decisioni citanti",
    en: "Pages of citing decisions",
  },

  // Statute articles
  thisArticle: {
    fr: "cet article",
    de: "diesen Artikel",
    it: "questo articolo",
    en: "this article",
  },
  statuteLoading: {
    fr: "Chargement des décisions qui citent cet article",
    de: "Die Entscheide, die diesen Artikel zitieren, werden geladen",
    it: "Caricamento delle decisioni che citano questo articolo",
    en: "Loading the decisions that cite this article",
  },
  statuteFailed: {
    fr: "Les décisions citant cet article n’ont pas pu être chargées.",
    de: "Die Entscheide, die diesen Artikel zitieren, konnten nicht geladen werden.",
    it: "Non è stato possibile caricare le decisioni che citano questo articolo.",
    en: "The decisions citing this article could not be loaded.",
  },
  statuteSummary: {
    fr: {
      one: "Jusqu’à {count} décision cite {cited}, la plus récente d’abord : la recherche les trouve, puis chaque passage est contrôlé par l’analyseur de citations, de sorte qu’une page peut en lister moins. Le badge indique l’issue de chaque décision, tirée de son dispositif ou, à défaut, du résultat indiqué par le tribunal.",
      other:
        "Jusqu’à {count} décisions citent {cited}, les plus récentes d’abord : la recherche les trouve, puis chaque passage est contrôlé par l’analyseur de citations, de sorte qu’une page peut en lister moins. Le badge indique l’issue de chaque décision, tirée de son dispositif ou, à défaut, du résultat indiqué par le tribunal.",
    },
    de: {
      one: "Bis zu {count} Entscheid zitiert {cited}, der neueste zuerst: Die Suche findet sie, dann prüft die Zitaterkennung jede Stelle, sodass eine Seite weniger aufführen kann. Die Markierung zeigt den Ausgang jedes Entscheids, der seinem Dispositiv oder, wenn dieses fehlt, dem vom Gericht angegebenen Ergebnis entnommen ist.",
      other:
        "Bis zu {count} Entscheide zitieren {cited}, die neuesten zuerst: Die Suche findet sie, dann prüft die Zitaterkennung jede Stelle, sodass eine Seite weniger aufführen kann. Die Markierung zeigt den Ausgang jedes Entscheids, der seinem Dispositiv oder, wenn dieses fehlt, dem vom Gericht angegebenen Ergebnis entnommen ist.",
    },
    it: {
      one: "Fino a {count} decisione cita {cited}, la più recente per prima: la ricerca le trova, poi ogni passaggio è verificato dall’analizzatore di citazioni, per cui una pagina può elencarne meno. Il badge indica l’esito di ogni decisione, tratto dal dispositivo o, in mancanza, dal risultato indicato dal tribunale.",
      other:
        "Fino a {count} decisioni citano {cited}, le più recenti per prime: la ricerca le trova, poi ogni passaggio è verificato dall’analizzatore di citazioni, per cui una pagina può elencarne meno. Il badge indica l’esito di ogni decisione, tratto dal dispositivo o, in mancanza, dal risultato indicato dal tribunale.",
    },
    en: {
      one: "Up to {count} decision cites {cited}, the most recent first: the search finds them, then each passage is checked by the citation parser, so a page may list fewer. The badge is each decision's outcome, read from its operative part or, without one, the court's own result.",
      other:
        "Up to {count} decisions cite {cited}, the most recent first: the search finds them, then each passage is checked by the citation parser, so a page may list fewer. The badge is each decision's outcome, read from its operative part or, without one, the court's own result.",
    },
  },
  statuteSince: {
    fr: "Décisions à partir du {date} : auparavant, ce numéro désignait une autre disposition (l’acte remplacé, ou l’article avant une révision).",
    de: "Entscheide ab dem {date}: Vorher bezeichnete diese Nummer eine andere Bestimmung (den abgelösten Erlass oder den Artikel vor einer Revision).",
    it: "Decisioni dal {date}: prima, questo numero designava un’altra disposizione (l’atto sostituito, o l’articolo prima di una revisione).",
    en: "Decisions from {date} on: before, this number named another provision (the act it replaced, or the article before a revision).",
  },
  statuteWindow: {
    fr: "Seules les {max} plus récentes sont recherchées.",
    de: "Nur die {max} neuesten werden durchsucht.",
    it: "Sono cercate solo le {max} più recenti.",
    en: "Only the {max} most recent are searched.",
  },
  countCutShort: {
    fr: "Non compté : la recherche a pris trop de temps. Ouvrez la liste pour relancer la recherche.",
    de: "Nicht gezählt: Die Suche dauerte zu lange. Öffnen Sie die Liste, um erneut zu suchen.",
    it: "Non contato: la ricerca ha richiesto troppo tempo. Apra l’elenco per cercare di nuovo.",
    en: "Not counted: the search took too long. Open the list to search again.",
  },
  cutShort: {
    fr: "La recherche des décisions citant {cited} a pris trop de temps et s’est arrêtée avant la fin : le nombre de décisions est inconnu, et la liste ci-dessous ne contient que celles qu’elle a atteintes, les plus récentes d’abord.",
    de: "Die Suche nach den Entscheiden, die {cited} zitieren, dauerte zu lange und wurde vorzeitig abgebrochen: Die Zahl der Entscheide ist unbekannt, und die Liste unten enthält nur die bis dahin gefundenen, die neuesten zuerst.",
    it: "La ricerca delle decisioni che citano {cited} ha richiesto troppo tempo e si è interrotta prima della fine: il numero di decisioni è sconosciuto e l’elenco qui sotto contiene solo quelle raggiunte, le più recenti per prime.",
    en: "The search for the decisions citing {cited} took too long and stopped early: the number of decisions is unknown, and the list below holds only those it reached, the most recent first.",
  },
  unconfirmed: {
    fr: {
      one: "{count} décision de cette page correspondait à la recherche mais cite une autre disposition (un acte cantonal du même nom, un autre article) ; elle n’est pas listée.",
      other:
        "{count} décisions de cette page correspondaient à la recherche mais citent une autre disposition (un acte cantonal du même nom, un autre article) ; elles ne sont pas listées.",
    },
    de: {
      one: "{count} Entscheid auf dieser Seite entsprach der Suche, zitiert aber eine andere Bestimmung (einen gleichnamigen kantonalen Erlass, einen anderen Artikel) und wird nicht aufgeführt.",
      other:
        "{count} Entscheide auf dieser Seite entsprachen der Suche, zitieren aber eine andere Bestimmung (einen gleichnamigen kantonalen Erlass, einen anderen Artikel) und werden nicht aufgeführt.",
    },
    it: {
      one: "{count} decisione di questa pagina corrispondeva alla ricerca ma cita un’altra disposizione (un atto cantonale con lo stesso nome, un altro articolo) e non è elencata.",
      other:
        "{count} decisioni di questa pagina corrispondevano alla ricerca ma citano un’altra disposizione (un atto cantonale con lo stesso nome, un altro articolo) e non sono elencate.",
    },
    en: {
      one: "{count} decision on this page matched the search but cites another provision (a cantonal act of the same name, another article), and is not listed.",
      other:
        "{count} decisions on this page matched the search but cite another provision (a cantonal act of the same name, another article), and are not listed.",
    },
  },
  statutePages: {
    fr: "Pages des décisions citant l’article",
    de: "Seiten der Entscheide, die den Artikel zitieren",
    it: "Pagine delle decisioni che citano l’articolo",
    en: "Pages of decisions citing the article",
  },
  articleNotIndexed: {
    fr: "Cet article ne figure pas encore dans l’index des lois.",
    de: "Dieser Artikel ist noch nicht im Gesetzesindex enthalten.",
    it: "Questo articolo non figura ancora nell’indice delle leggi.",
    en: "This article is not in the statute index yet.",
  },
  articleFailed: {
    fr: "L’article n’a pas pu être chargé.",
    de: "Der Artikel konnte nicht geladen werden.",
    it: "Non è stato possibile caricare l’articolo.",
    en: "The article could not be loaded.",
  },
  articleVersion: {
    fr: "Version du {date}",
    de: "Fassung vom {date}",
    it: "Versione del {date}",
    en: "Version of {date}",
  },
  articleDialog: {
    fr: "Texte de l’art. {article} {act}",
    de: "Text von Art. {article} {act}",
    it: "Testo dell’art. {article} {act}",
    en: "Text of art. {article} {act}",
  },
  srNumber: { fr: "RS {sr}", de: "SR {sr}", it: "RS {sr}", en: "SR {sr}" },
  // The statute page (`/statute/<act>/<article>/`)
  openArticlePage: {
    fr: "Ouvrir la page de l’article",
    de: "Seite des Artikels öffnen",
    it: "Apri la pagina dell’articolo",
    en: "Open the article’s page",
  },
  invalidStatuteLinkBody: {
    fr: "Un lien vers un article doit contenir une loi et un numéro d’article.",
    de: "Ein Link zu einem Artikel muss einen Erlass und eine Artikelnummer enthalten.",
    it: "Un link a un articolo deve contenere una legge e un numero di articolo.",
    en: "An article link needs a statute and an article number.",
  },
  loadingArticle: {
    fr: "Chargement de l’article",
    de: "Der Artikel wird geladen",
    it: "Caricamento dell’articolo",
    en: "Loading the article",
  },
  articleText: {
    fr: "Texte de l’article",
    de: "Text des Artikels",
    it: "Testo dell’articolo",
    en: "Text of the article",
  },
  articleLanguage: {
    fr: "Langue de l’article",
    de: "Sprache des Artikels",
    it: "Lingua dell’articolo",
    en: "Language of the article",
  },
  statuteCitedByTitle: {
    fr: "Décisions qui appliquent cet article",
    de: "Entscheide, die diesen Artikel anwenden",
    it: "Decisioni che applicano questo articolo",
    en: "Decisions applying this article",
  },
  noCitedByForCanton: {
    fr: "La liste des décisions qui appliquent un article n’existe pas encore pour les lois cantonales.",
    de: "Die Liste der Entscheide, die einen Artikel anwenden, gibt es für kantonale Erlasse noch nicht.",
    it: "L’elenco delle decisioni che applicano un articolo non esiste ancora per le leggi cantonali.",
    en: "The list of decisions applying an article does not exist yet for cantonal statutes.",
  },
  // Commentaries on an article (onlinekommentar.ch, CC BY 4.0)
  commentariesTitle: {
    fr: "Commentaires (doctrine)",
    de: "Kommentierungen (Lehre)",
    it: "Commenti (dottrina)",
    en: "Commentaries (doctrine)",
  },
  commentaryEditors: {
    fr: "éd. {editors}",
    de: "Hrsg. {editors}",
    it: "a cura di {editors}",
    en: "eds. {editors}",
  },
  commentaryCitation: {
    fr: "Citation suggérée : {citation}",
    de: "Zitiervorschlag: {citation}",
    it: "Citazione suggerita: {citation}",
    en: "Suggested citation: {citation}",
  },
  commentaryLicence: {
    fr: "Licence",
    de: "Lizenz",
    it: "Licenza",
    en: "Licence",
  },
  commentaryTranslated: {
    fr: "Traduction automatique d’Onlinekommentar.ch ; l’original fait foi.",
    de: "Maschinelle Übersetzung von Onlinekommentar.ch; massgebend ist das Original.",
    it: "Traduzione automatica di Onlinekommentar.ch; fa stato l’originale.",
    en: "Machine translation by Onlinekommentar.ch; the original prevails.",
  },
});
