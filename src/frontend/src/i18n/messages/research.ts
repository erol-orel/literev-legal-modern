import { defineMessages } from "@/i18n/catalog";

/**
 * The research assistant's chrome: composer, history, progress, the
 * actions around a memo. The memo's own headings follow the memo's
 * language (`lib/memo-labels.json`), not these.
 */
export const researchMessages = defineMessages({
  // Research page
  eyebrow: {
    fr: "Assistant de recherche",
    de: "Recherche-Assistent",
    it: "Assistente di ricerca",
    en: "Research assistant",
  },
  pageTitle: {
    fr: "Recherche juridique",
    de: "Rechtsrecherche",
    it: "Ricerca giuridica",
    en: "Legal research",
  },
  pageLead: {
    fr: "Posez une question en langage courant. Vous recevez un mémo avec les dispositions légales, la jurisprudence fédérale, cantonale et de la CourEDH, les montants, la procédure et des références vérifiées.",
    de: "Stellen Sie eine Frage in Alltagssprache. Sie erhalten ein Memo mit den Gesetzesbestimmungen, der Rechtsprechung des Bundes, der Kantone und des EGMR, Beträgen, dem Verfahren und geprüften Verweisen.",
    it: "Ponga una domanda in linguaggio corrente. Riceva un memo con le disposizioni di legge, la giurisprudenza federale, cantonale e della CorteEDU, gli importi, la procedura e riferimenti verificati.",
    en: "Ask a question in plain language. You get a memo with the statutes, federal, cantonal and ECtHR case law, amounts, procedure and verified citations.",
  },
  coverageFooter: {
    fr: "{link} : les tribunaux et autorités consultés, leurs décisions les plus anciennes et les plus récentes, et les lois.",
    de: "{link}: die durchsuchten Gerichte und Behörden, ihre ältesten und neuesten Entscheide sowie die Erlasse.",
    it: "{link}: i tribunali e le autorità consultati, le loro decisioni più vecchie e più recenti, e le leggi.",
    en: "{link}: the courts and authorities searched, their oldest and newest decisions, and the statutes.",
  },
  coverageLink: {
    fr: "Couverture des sources",
    de: "Abdeckung der Quellen",
    it: "Copertura delle fonti",
    en: "Source coverage",
  },

  // Question validation
  questionEmpty: {
    fr: "Saisissez d’abord votre question juridique.",
    de: "Geben Sie zuerst Ihre Rechtsfrage ein.",
    it: "Inserisca prima la sua domanda giuridica.",
    en: "Type your legal question first.",
  },
  questionTooShort: {
    fr: "Décrivez la question en quelques mots de plus (au moins {min} caractères).",
    de: "Beschreiben Sie die Frage mit einigen Worten mehr (mindestens {min} Zeichen).",
    it: "Descriva la domanda con qualche parola in più (almeno {min} caratteri).",
    en: "Describe the question in a few more words (at least {min} characters).",
  },
  questionTooLong: {
    fr: "Limitez la question à {max} caractères (actuellement {length}).",
    de: "Kürzen Sie die Frage auf höchstens {max} Zeichen (derzeit {length}).",
    it: "Limiti la domanda a {max} caratteri (attualmente {length}).",
    en: "Keep the question to {max} characters or fewer (currently {length}).",
  },

  // Composer
  yourQuestion: {
    fr: "Votre question juridique",
    de: "Ihre Rechtsfrage",
    it: "La sua domanda giuridica",
    en: "Your legal question",
  },
  characterCount: {
    fr: "{length} / {max} caractères",
    de: "{length} / {max} Zeichen",
    it: "{length} / {max} caratteri",
    en: "{length} / {max} characters",
  },
  questionPlaceholder: {
    fr: "Décrivez la situation et la question juridique, p. ex. « Le locataire peut-il obtenir une baisse de loyer pour des travaux dans l’immeuble ? »",
    de: "Beschreiben Sie den Sachverhalt und die Rechtsfrage, z. B. «Kann der Mieter wegen Bauarbeiten im Haus eine Mietzinsherabsetzung verlangen?»",
    it: "Descriva la situazione e la questione giuridica, p. es. «Il conduttore può ottenere una riduzione della pigione per lavori nell’immobile?»",
    en: "Describe the situation and the legal question, e.g. “Can the tenant obtain a rent reduction for building works?”",
  },
  filters: { fr: "Filtres", de: "Filter", it: "Filtri", en: "Filters" },
  allSources: { fr: "Toutes les sources", de: "Alle Quellen", it: "Tutte le fonti", en: "All sources" },
  someSources: {
    fr: "{count} sur {total} sources",
    de: "{count} von {total} Quellen",
    it: "{count} su {total} fonti",
    en: "{count} of {total} sources",
  },
  noLanguage: { fr: "Aucune langue", de: "Keine Sprache", it: "Nessuna lingua", en: "No language" },
  chooseLanguage: {
    fr: "Choisissez au moins une langue de recherche.",
    de: "Wählen Sie mindestens eine Suchsprache.",
    it: "Scelga almeno una lingua di ricerca.",
    en: "Choose at least one search language.",
  },
  chooseSource: {
    fr: "Choisissez au moins une source.",
    de: "Wählen Sie mindestens eine Quelle.",
    it: "Scelga almeno una fonte.",
    en: "Choose at least one source.",
  },
  starting: { fr: "Lancement…", de: "Wird gestartet…", it: "Avvio…", en: "Starting…" },
  startResearch: {
    fr: "Lancer la recherche",
    de: "Recherche starten",
    it: "Avvia la ricerca",
    en: "Start research",
  },
  ctrlKey: { fr: "Ctrl", de: "Strg", it: "Ctrl", en: "Ctrl" },
  enterKey: { fr: "Entrée", de: "Enter", it: "Invio", en: "Enter" },
  questionLanguages: {
    fr: "Français, allemand, italien ou anglais. Le mémo est rédigé dans la langue de votre question.",
    de: "Französisch, Deutsch, Italienisch oder Englisch. Das Memo wird in der Sprache Ihrer Frage verfasst.",
    it: "Francese, tedesco, italiano o inglese. Il memo è redatto nella lingua della sua domanda.",
    en: "French, German, Italian or English. The memo is written in the language of your question.",
  },
  startFailed: {
    fr: "La recherche n’a pas pu être lancée",
    de: "Die Recherche konnte nicht gestartet werden",
    it: "Non è stato possibile avviare la ricerca",
    en: "The research could not be started",
  },
  clarifyFacts: {
    fr: "Préciser les faits",
    de: "Sachverhalt präzisieren",
    it: "Precisare i fatti",
    en: "Clarify the facts",
  },
  preparingQuestions: {
    fr: "Préparation des questions…",
    de: "Fragen werden vorbereitet…",
    it: "Preparazione delle domande…",
    en: "Preparing the questions…",
  },
  clarifyHint: {
    fr: "Une phrase suffit. « Préciser les faits » vous pose d’abord 3 à 5 questions clés pour un mémo plus juste.",
    de: "Ein Satz genügt. «Sachverhalt präzisieren» stellt zuerst 3 bis 5 Schlüsselfragen für ein genaueres Memo.",
    it: "Basta una frase. «Precisare i fatti» pone prima da 3 a 5 domande chiave per un memo più preciso.",
    en: "One sentence is enough. “Clarify the facts” first asks 3 to 5 key questions for a sharper memo.",
  },
  keyQuestionsTitle: {
    fr: "Questions clés",
    de: "Schlüsselfragen",
    it: "Domande chiave",
    en: "Key questions",
  },
  keyQuestionsLead: {
    fr: "Répondez à celles que vous connaissez : la recherche les tiendra pour établies. Laissez vide ce que vous ignorez.",
    de: "Beantworten Sie, was Sie wissen: Die Recherche behandelt es als festgestellt. Lassen Sie leer, was Sie nicht wissen.",
    it: "Risponda a quelle che conosce: la ricerca le considererà accertate. Lasci vuoto ciò che non sa.",
    en: "Answer those you know: the research treats them as established. Leave blank what you don’t know.",
  },
  answerPlaceholder: {
    fr: "Votre réponse (facultatif)",
    de: "Ihre Antwort (optional)",
    it: "La sua risposta (facoltativa)",
    en: "Your answer (optional)",
  },
  startWithFacts: {
    fr: "Lancer la recherche avec ces faits",
    de: "Recherche mit diesen Angaben starten",
    it: "Avvia la ricerca con questi fatti",
    en: "Start research with these facts",
  },
  removeQuestions: {
    fr: "Retirer les questions",
    de: "Fragen entfernen",
    it: "Rimuovi le domande",
    en: "Remove the questions",
  },
  keyQuestionsFailed: {
    fr: "Les questions clés n’ont pas pu être préparées. Lancez la recherche depuis votre question, ou réessayez dans un instant.",
    de: "Die Schlüsselfragen konnten nicht vorbereitet werden. Starten Sie die Recherche mit Ihrer Frage oder versuchen Sie es gleich nochmals.",
    it: "Non è stato possibile preparare le domande chiave. Avvii la ricerca dalla sua domanda o riprovi tra un momento.",
    en: "The key questions could not be prepared. Start the research from your question, or try again in a moment.",
  },
  factsGiven: {
    fr: "Faits précisés",
    de: "Präzisierte Tatsachen",
    it: "Fatti precisati",
    en: "Facts given",
  },
  tryExample: { fr: "Essayer un exemple", de: "Beispiel ausprobieren", it: "Provi un esempio", en: "Try an example" },
  searchIn: { fr: "Rechercher en", de: "Suchen auf", it: "Cercare in", en: "Search in" },
  courts: { fr: "Tribunaux", de: "Gerichte", it: "Tribunali", en: "Courts" },

  // Status
  statusPending: { fr: "En attente", de: "In Warteschlange", it: "In attesa", en: "Queued" },
  statusRunning: { fr: "En cours", de: "Läuft", it: "In corso", en: "Running" },
  statusCompleted: { fr: "Terminée", de: "Abgeschlossen", it: "Completata", en: "Completed" },
  statusFailed: { fr: "Échouée", de: "Fehlgeschlagen", it: "Non riuscita", en: "Failed" },

  // Progress
  queued: {
    fr: "En file d’attente – la recherche va démarrer dans un instant…",
    de: "In der Warteschlange – die Recherche beginnt gleich…",
    it: "In coda – la ricerca inizierà tra un istante…",
    en: "Queued — the research will start in a moment…",
  },
  working: { fr: "Traitement en cours…", de: "In Bearbeitung…", it: "Elaborazione in corso…", en: "Working…" },
  elapsed: { fr: "Écoulé {time}", de: "Verstrichene Zeit: {time}", it: "Trascorso {time}", en: "Elapsed {time}" },
  progressLabel: {
    fr: "Avancement de la recherche",
    de: "Fortschritt der Recherche",
    it: "Avanzamento della ricerca",
    en: "Research progress",
  },
  stagesLabel: {
    fr: "Étapes de la recherche",
    de: "Schritte der Recherche",
    it: "Fasi della ricerca",
    en: "Research stages",
  },
  stageDone: { fr: " (terminée)", de: " (erledigt)", it: " (completata)", en: " (done)" },
  stageCurrent: { fr: " (en cours)", de: " (läuft)", it: " (in corso)", en: " (in progress)" },
  stageUpcoming: { fr: " (à venir)", de: " (ausstehend)", it: " (da fare)", en: " (upcoming)" },
  stagePlanning: { fr: "Planification", de: "Planung", it: "Pianificazione", en: "Planning" },
  stagePlanningHint: {
    fr: "Lecture de la question : faits, questions juridiques et recherches",
    de: "Lesen der Frage: Sachverhalt, Rechtsfragen und Suchanfragen",
    it: "Lettura della domanda: fatti, questioni giuridiche e ricerche",
    en: "Reading the question: facts, legal issues and searches",
  },
  stageStatutes: { fr: "Lois", de: "Erlasse", it: "Leggi", en: "Statutes" },
  stageStatutesHint: {
    fr: "Identification des bases légales et de leur texte",
    de: "Ermitteln der Rechtsgrundlagen und ihres Wortlauts",
    it: "Individuazione delle basi legali e del loro testo",
    en: "Resolving the legal bases and their text",
  },
  stageCaseLaw: { fr: "Jurisprudence", de: "Rechtsprechung", it: "Giurisprudenza", en: "Case law" },
  stageCaseLawHint: {
    fr: "Recherche de décisions fédérales, cantonales et de la CourEDH",
    de: "Suche nach Entscheiden von Bund, Kantonen und EGMR",
    it: "Ricerca di decisioni federali, cantonali e della CorteEDU",
    en: "Searching federal, cantonal and ECHR decisions",
  },
  stageReading: { fr: "Lecture", de: "Auswertung", it: "Lettura", en: "Reading" },
  stageReadingHint: {
    fr: "Extraction des considérants clés, des extraits et des montants",
    de: "Herausarbeiten der Kernaussagen, Zitate und Beträge",
    it: "Estrazione dei principi, degli estratti e degli importi",
    en: "Extracting holdings, quotes and amounts",
  },
  stageWriting: { fr: "Rédaction", de: "Abfassung", it: "Redazione", en: "Writing" },
  stageWritingHint: {
    fr: "Rédaction du mémo",
    de: "Verfassen des Memos",
    it: "Redazione del memo",
    en: "Drafting the memo",
  },
  stageVerifying: { fr: "Vérification", de: "Prüfung", it: "Verifica", en: "Verifying" },
  stageVerifyingHint: {
    fr: "Contrôle de chaque référence et de chaque extrait",
    de: "Prüfung jedes Verweises und jedes Zitats",
    it: "Controllo di ogni riferimento e di ogni estratto",
    en: "Checking every citation and quote",
  },

  // Found so far (preview while running)
  previewTitle: { fr: "Trouvé jusqu’ici", de: "Bisher gefunden", it: "Trovato finora", en: "Found so far" },
  previewNote: {
    fr: "Provisoire : le mémo confirmera, complétera ou écartera ces éléments.",
    de: "Vorläufig: Das Memo wird diese Elemente bestätigen, ergänzen oder weglassen.",
    it: "Provvisorio: il memo confermerà, completerà o tralascerà questi elementi.",
    en: "Provisional: the memo will confirm, complete or leave out these items.",
  },
  previewPlan: { fr: "Plan de recherche", de: "Rechercheplan", it: "Piano di ricerca", en: "Research plan" },
  previewPlanNote: {
    fr: "Établi par l’assistant à partir de votre question ; non vérifié dans les sources.",
    de: "Vom Assistenten aus Ihrer Frage erstellt; nicht an den Quellen geprüft.",
    it: "Elaborato dall’assistente a partire dalla sua domanda; non verificato nelle fonti.",
    en: "Planned by the assistant from your question; not checked against the sources.",
  },
  previewDecisionsNote: {
    fr: "Les références, extraits et montants de chaque considérant clé sont contrôlés dans la décision et les dispositions trouvées dès sa lecture, comme dans le mémo.",
    de: "Verweise, Zitate und Beträge jeder Kernaussage werden, sobald der Entscheid gelesen ist, am Entscheid und an den gefundenen Bestimmungen geprüft, wie im Memo.",
    it: "Riferimenti, estratti e importi di ogni principio sono verificati nella decisione e nelle disposizioni trovate non appena è letta, come nel memo.",
    en: "Citations, quotations and amounts in each holding are checked against the decision and the provisions found as soon as it is read, as in the memo.",
  },
  keywordMatch: {
    fr: "correspondance par mots-clés",
    de: "Treffer über Stichwörter",
    it: "corrispondenza per parole chiave",
    en: "keyword match",
  },
  decisionsRead: {
    fr: {
      one: "{count} sur {total} lue",
      other: "{count} sur {total} lues",
    },
    de: {
      one: "{count} von {total} gelesen",
      other: "{count} von {total} gelesen",
    },
    it: {
      one: "{count} su {total} letta",
      other: "{count} su {total} lette",
    },
    en: {
      one: "{count} of {total} read",
      other: "{count} of {total} read",
    },
  },
  decisionsFound: {
    fr: {
      one: "{count} trouvée par les recherches",
      other: "{count} trouvées par les recherches",
    },
    de: {
      one: "{count} durch die Suchen gefunden",
      other: "{count} durch die Suchen gefunden",
    },
    it: {
      one: "{count} trovata dalle ricerche",
      other: "{count} trovate dalle ricerche",
    },
    en: {
      one: "{count} found by the searches",
      other: "{count} found by the searches",
    },
  },
  waitingToBeRead: {
    fr: "En attente de lecture",
    de: "Wartet auf Auswertung",
    it: "In attesa di lettura",
    en: "Waiting to be read",
  },
  couldNotBeRead: {
    fr: "Lecture impossible",
    de: "Konnte nicht gelesen werden",
    it: "Lettura non riuscita",
    en: "Could not be read",
  },
  openAtPassage: { fr: "Ouvrir au passage", de: "An der Stelle öffnen", it: "Apri al passaggio", en: "Open at passage" },
  openDecision: { fr: "Ouvrir la décision", de: "Entscheid öffnen", it: "Apri la decisione", en: "Open decision" },

  // History
  recentResearch: {
    fr: "Recherches récentes",
    de: "Letzte Recherchen",
    it: "Ricerche recenti",
    en: "Recent research",
  },
  followUp: { fr: "Question complémentaire", de: "Folgefrage", it: "Domanda complementare", en: "Follow-up" },
  deleteResearchNamed: {
    fr: "Supprimer « {title} »",
    de: "«{title}» löschen",
    it: "Elimina «{title}»",
    en: "Delete “{title}”",
  },
  filterHistory: {
    fr: "Filtrer par question ou titre",
    de: "Nach Frage oder Titel filtern",
    it: "Filtra per domanda o titolo",
    en: "Filter by question or title",
  },
  filterHistoryLabel: {
    fr: "Filtrer l’historique des recherches",
    de: "Recherche-Verlauf filtern",
    it: "Filtra la cronologia delle ricerche",
    en: "Filter research history",
  },
  loadingHistory: {
    fr: "Chargement de l’historique des recherches",
    de: "Recherche-Verlauf wird geladen",
    it: "Caricamento della cronologia delle ricerche",
    en: "Loading research history",
  },
  historyUnavailable: {
    fr: "Historique indisponible",
    de: "Verlauf nicht verfügbar",
    it: "Cronologia non disponibile",
    en: "History unavailable",
  },
  historyFailed: {
    fr: "Vos recherches précédentes n’ont pas pu être chargées.",
    de: "Ihre bisherigen Recherchen konnten nicht geladen werden.",
    it: "Non è stato possibile caricare le sue ricerche precedenti.",
    en: "Your previous research could not be loaded.",
  },
  noMatch: {
    fr: "Aucune recherche ne correspond à « {query} ».",
    de: "Keine Recherche passt zu «{query}».",
    it: "Nessuna ricerca corrisponde a «{query}».",
    en: "No research matches “{query}”.",
  },
  noMatchHint: {
    fr: "Essayez un autre mot de la question ou de son titre.",
    de: "Versuchen Sie ein anderes Wort aus der Frage oder ihrem Titel.",
    it: "Provi un’altra parola della domanda o del suo titolo.",
    en: "Try another word from the question or its title.",
  },
  noResearch: {
    fr: "Aucune recherche pour l’instant",
    de: "Noch keine Recherche",
    it: "Ancora nessuna ricerca",
    en: "No research yet",
  },
  noResearchHint: {
    fr: "Vos recherches seront listées ici. Posez votre première question ci-dessus.",
    de: "Ihre Recherchen werden hier aufgeführt. Stellen Sie oben Ihre erste Frage.",
    it: "Le sue ricerche saranno elencate qui. Ponga la sua prima domanda qui sopra.",
    en: "Your research will be listed here. Ask your first question above.",
  },
  olderFailed: {
    fr: "Les recherches plus anciennes n’ont pas pu être chargées.",
    de: "Ältere Recherchen konnten nicht geladen werden.",
    it: "Non è stato possibile caricare le ricerche meno recenti.",
    en: "Older research could not be loaded.",
  },
  showMore: { fr: "Afficher plus", de: "Mehr anzeigen", it: "Mostra altro", en: "Show more" },
  olderCount: {
    fr: {
      one: " ({count} plus ancienne)",
      other: " ({count} plus anciennes)",
    },
    de: {
      one: " ({count} ältere)",
      other: " ({count} ältere)",
    },
    it: {
      one: " ({count} meno recente)",
      other: " ({count} meno recenti)",
    },
    en: {
      one: " ({count} older)",
      other: " ({count} older)",
    },
  },
  deleteTitle: {
    fr: "Supprimer cette recherche ?",
    de: "Diese Recherche löschen?",
    it: "Eliminare questa ricerca?",
    en: "Delete this research?",
  },
  deleteBody: {
    fr: "« {title} » et son mémo seront supprimés. Cette action est irréversible.",
    de: "«{title}» und das zugehörige Memo werden gelöscht. Dies kann nicht rückgängig gemacht werden.",
    it: "«{title}» e il suo memo saranno eliminati. L’operazione è irreversibile.",
    en: "“{title}” and its memo will be deleted. This cannot be undone.",
  },
  deleted: { fr: "Recherche supprimée", de: "Recherche gelöscht", it: "Ricerca eliminata", en: "Research deleted" },
  deleteFailed: {
    fr: "La suppression a échoué",
    de: "Löschen fehlgeschlagen",
    it: "Eliminazione non riuscita",
    en: "Delete failed",
  },
  pleaseRetry: {
    fr: "Veuillez réessayer.",
    de: "Bitte versuchen Sie es erneut.",
    it: "Riprovi.",
    en: "Please try again.",
  },

  // Memo page
  allResearch: { fr: "Toutes les recherches", de: "Alle Recherchen", it: "Tutte le ricerche", en: "All research" },
  update: { fr: "Mettre à jour", de: "Aktualisieren", it: "Aggiorna", en: "Update" },
  rerunTitle: {
    fr: "Relancer cette recherche ?",
    de: "Diese Recherche erneut ausführen?",
    it: "Eseguire di nuovo questa ricerca?",
    en: "Run this research again?",
  },
  rerunBody: {
    fr: "Une nouvelle recherche démarre avec la même question, les mêmes sources et les mêmes langues, afin que le mémo intègre la jurisprudence la plus récente. Ce mémo reste tel quel.",
    de: "Eine neue Recherche startet mit derselben Frage, denselben Quellen und Sprachen, damit das Memo die neueste Rechtsprechung berücksichtigt. Dieses Memo bleibt unverändert.",
    it: "Una nuova ricerca parte con la stessa domanda, le stesse fonti e le stesse lingue, così che il memo tenga conto della giurisprudenza più recente. Questo memo resta invariato.",
    en: "A new research run starts with the same question, sources and languages, so the memo takes in the latest case law. This memo stays as it is.",
  },
  rerunFailed: {
    fr: "La recherche n’a pas pu être lancée.",
    de: "Die Recherche konnte nicht gestartet werden.",
    it: "Non è stato possibile avviare la ricerca.",
    en: "The research could not be started.",
  },
  runAgain: { fr: "Relancer", de: "Erneut ausführen", it: "Esegui di nuovo", en: "Run again" },
  followUpTo: {
    fr: "Complément à « {title} »",
    de: "Folgefrage zu «{title}»",
    it: "Domanda complementare a «{title}»",
    en: "Follow-up to “{title}”",
  },
  followUpToEarlier: {
    fr: "Complément à une recherche antérieure",
    de: "Folgefrage zu einer früheren Recherche",
    it: "Domanda complementare a una ricerca precedente",
    en: "Follow-up to earlier research",
  },
  question: { fr: "Question", de: "Frage", it: "Domanda", en: "Question" },
  newResearch: { fr: "Nouvelle recherche", de: "Neue Recherche", it: "Nuova ricerca", en: "New research" },
  failedTitle: {
    fr: "La recherche a échoué",
    de: "Die Recherche ist fehlgeschlagen",
    it: "La ricerca non è riuscita",
    en: "The research failed",
  },
  failedBody: {
    fr: "Le mémo n’a pas pu être produit. Relancer la même question fonctionne généralement.",
    de: "Das Memo konnte nicht erstellt werden. Dieselbe Frage erneut zu stellen, funktioniert in der Regel.",
    it: "Non è stato possibile produrre il memo. Riproporre la stessa domanda di solito funziona.",
    en: "The memo could not be produced. Running the same question again usually works.",
  },
  retryFailed: {
    fr: "La nouvelle tentative n’a pas pu être lancée.",
    de: "Der erneute Versuch konnte nicht gestartet werden.",
    it: "Non è stato possibile avviare il nuovo tentativo.",
    en: "The retry could not be started.",
  },
  editQuestion: { fr: "Modifier la question", de: "Frage bearbeiten", it: "Modifica la domanda", en: "Edit the question" },
  noMemoTitle: {
    fr: "Aucun mémo n’a été produit",
    de: "Es wurde kein Memo erstellt",
    it: "Non è stato prodotto alcun memo",
    en: "No memo was produced",
  },
  noMemoBody: {
    fr: "La recherche s’est terminée sans mémo. Posez à nouveau la question.",
    de: "Die Recherche endete ohne Memo. Stellen Sie die Frage erneut.",
    it: "La ricerca si è conclusa senza memo. Ponga di nuovo la domanda.",
    en: "The research finished without a memo. Try asking the question again.",
  },
  loadingResearch: {
    fr: "Chargement de la recherche",
    de: "Recherche wird geladen",
    it: "Caricamento della ricerca",
    en: "Loading research",
  },
  invalidLink: { fr: "Lien invalide", de: "Ungültiger Link", it: "Link non valido", en: "Invalid link" },
  invalidLinkBody: {
    fr: "Ce lien de recherche est mal formé. Ouvrez plutôt votre recherche depuis la liste.",
    de: "Dieser Recherche-Link ist fehlerhaft. Öffnen Sie Ihre Recherche stattdessen aus der Liste.",
    it: "Questo link di ricerca non è valido. Apra invece la sua ricerca dall’elenco.",
    en: "This research link is malformed. Open your research from the list instead.",
  },
  goToResearch: { fr: "Aller aux recherches", de: "Zu den Recherchen", it: "Vai alle ricerche", en: "Go to research" },
  notFound: {
    fr: "Recherche introuvable",
    de: "Recherche nicht gefunden",
    it: "Ricerca non trovata",
    en: "Research not found",
  },
  notFoundBody: {
    fr: "Elle a peut-être été supprimée, ou elle appartient à un autre compte.",
    de: "Sie wurde möglicherweise gelöscht oder gehört zu einem anderen Konto.",
    it: "Potrebbe essere stata eliminata, o appartiene a un altro account.",
    en: "It may have been deleted, or it belongs to another account.",
  },
  loadFailedTitle: {
    fr: "Impossible de charger la recherche",
    de: "Die Recherche konnte nicht geladen werden",
    it: "Impossibile caricare la ricerca",
    en: "Could not load the research",
  },
  loadFailed: {
    fr: "La recherche n’a pas pu être chargée.",
    de: "Die Recherche konnte nicht geladen werden.",
    it: "Non è stato possibile caricare la ricerca.",
    en: "The research could not be loaded.",
  },
  connectionProblem: {
    fr: "Problème de connexion",
    de: "Verbindungsproblem",
    it: "Problema di connessione",
    en: "Connection problem",
  },
  refreshFailed: {
    fr: "L’état n’a pas pu être actualisé.",
    de: "Der Status konnte nicht aktualisiert werden.",
    it: "Non è stato possibile aggiornare lo stato.",
    en: "The status could not be refreshed.",
  },
  progressStale: {
    fr: "L’avancement ci-dessous n’est peut-être plus à jour.",
    de: "Der Fortschritt unten ist möglicherweise nicht mehr aktuell.",
    it: "L’avanzamento qui sotto potrebbe non essere aggiornato.",
    en: "The progress below may be out of date.",
  },

  // Memo actions
  memoActions: { fr: "Actions sur le mémo", de: "Aktionen zum Memo", it: "Azioni sul memo", en: "Memo actions" },
  copyMemo: { fr: "Copier le mémo", de: "Memo kopieren", it: "Copia il memo", en: "Copy memo" },
  memoCopied: {
    fr: "Mémo copié en texte",
    de: "Memo als Text kopiert",
    it: "Memo copiato come testo",
    en: "Memo copied as text",
  },
  exportMemo: { fr: "Exporter", de: "Exportieren", it: "Esporta", en: "Export" },
  exportNoteWord: {
    fr: "Note (Word)",
    de: "Notiz (Word)",
    it: "Nota (Word)",
    en: "Note (Word)",
  },
  exportNotePdf: {
    fr: "Note (PDF)",
    de: "Notiz (PDF)",
    it: "Nota (PDF)",
    en: "Note (PDF)",
  },
  exportFullWord: {
    fr: "Dossier complet (Word)",
    de: "Vollständiges Dossier (Word)",
    it: "Dossier completo (Word)",
    en: "Full dossier (Word)",
  },
  exportFullPdf: {
    fr: "Dossier complet (PDF)",
    de: "Vollständiges Dossier (PDF)",
    it: "Dossier completo (PDF)",
    en: "Full dossier (PDF)",
  },
  print: { fr: "Imprimer", de: "Drucken", it: "Stampa", en: "Print" },
  openAsProject: {
    fr: "Ouvrir comme projet",
    de: "Als Projekt öffnen",
    it: "Apri come progetto",
    en: "Open as project",
  },

  // Follow-up
  askFollowUp: {
    fr: "Poser une question complémentaire",
    de: "Eine Folgefrage stellen",
    it: "Domanda complementare",
    en: "Ask a follow-up question",
  },
  followUpPlaceholder: {
    fr: "Précisez la question, ajoutez un fait ou explorez un autre angle…",
    de: "Präzisieren Sie die Frage, ergänzen Sie eine Tatsache oder prüfen Sie einen anderen Aspekt…",
    it: "Precisi la domanda, aggiunga un fatto o esplori un altro aspetto…",
    en: "Refine the question, add a fact, or explore another angle…",
  },
  followUpFailed: {
    fr: "La question complémentaire n’a pas pu être lancée. Veuillez réessayer.",
    de: "Die Folgefrage konnte nicht gestartet werden. Bitte versuchen Sie es erneut.",
    it: "Non è stato possibile avviare la domanda complementare. Riprovi.",
    en: "The follow-up could not be started. Please try again.",
  },
  followUpNote: {
    fr: "La question complémentaire s’appuie sur ce mémo.",
    de: "Die Folgefrage baut auf diesem Memo auf.",
    it: "La domanda complementare si basa su questo memo.",
    en: "The follow-up builds on this memo.",
  },
  askFollowUpButton: {
    fr: "Poser la question",
    de: "Folgefrage stellen",
    it: "Poni la domanda",
    en: "Ask follow-up",
  },

  // Feedback
  feedbackQuestion: {
    fr: "Ce mémo vous a-t-il été utile ?",
    de: "War dieses Memo hilfreich?",
    it: "Questo memo Le è stato utile?",
    en: "Was this memo useful?",
  },
  useful: { fr: "Utile", de: "Hilfreich", it: "Utile", en: "Useful" },
  notUseful: { fr: "Pas utile", de: "Nicht hilfreich", it: "Non utile", en: "Not useful" },
  addComment: { fr: "Ajouter un commentaire", de: "Kommentar hinzufügen", it: "Aggiungi un commento", en: "Add a comment" },
  editComment: { fr: "Modifier le commentaire", de: "Kommentar bearbeiten", it: "Modifica il commento", en: "Edit comment" },
  commentLabel: {
    fr: "Commentaire pour l’équipe LiteRev",
    de: "Kommentar für das LiteRev-Team",
    it: "Commento per il team LiteRev",
    en: "Comment for the LiteRev team",
  },
  commentPlaceholder: {
    fr: "Qu’est-ce qui manquait ou était faux ? Une décision, une disposition, un montant…",
    de: "Was fehlte oder war falsch? Ein Entscheid, eine Bestimmung, ein Betrag…",
    it: "Che cosa mancava o era sbagliato? Una decisione, una disposizione, un importo…",
    en: "What was missing or wrong? A decision, a provision, an amount…",
  },
  feedbackDisclosure: {
    fr: "L’équipe LiteRev lit votre appréciation, votre commentaire et les décisions signalées comme non pertinentes, avec la question, pour améliorer l’assistant.",
    de: "Das LiteRev-Team liest Ihre Bewertung, Ihren Kommentar und die als nicht einschlägig markierten Entscheide samt Frage, um den Assistenten zu verbessern.",
    it: "Il team LiteRev legge la sua valutazione, il suo commento e le decisioni segnalate come non pertinenti, con la domanda, per migliorare l’assistente.",
    en: "The LiteRev team reads your rating, comment and decisions marked as not relevant, with the question, to improve the assistant.",
  },
  saveComment: {
    fr: "Enregistrer le commentaire",
    de: "Kommentar speichern",
    it: "Salva il commento",
    en: "Save comment",
  },
  saving: { fr: "Enregistrement…", de: "Wird gespeichert…", it: "Salvataggio…", en: "Saving…" },
  feedbackSaved: {
    fr: "Merci : votre retour aide à améliorer la recherche.",
    de: "Vielen Dank: Ihre Rückmeldung hilft, die Recherche zu verbessern.",
    it: "Grazie: il suo riscontro aiuta a migliorare la ricerca.",
    en: "Thank you: your feedback helps improve the research.",
  },
  notRelevant: { fr: "Non pertinent", de: "Nicht einschlägig", it: "Non pertinente", en: "Not relevant" },
  notRelevantHint: {
    fr: "Signaler cette décision comme non pertinente pour la question",
    de: "Diesen Entscheid als nicht einschlägig für die Frage markieren",
    it: "Segnala questa decisione come non pertinente per la domanda",
    en: "Mark this decision as not relevant to the question",
  },
  flaggedCount: {
    fr: {
      one: "{count} décision signalée comme non pertinente.",
      other: "{count} décisions signalées comme non pertinentes.",
    },
    de: {
      one: "{count} Entscheid als nicht einschlägig markiert.",
      other: "{count} Entscheide als nicht einschlägig markiert.",
    },
    it: {
      one: "{count} decisione segnalata come non pertinente.",
      other: "{count} decisioni segnalate come non pertinenti.",
    },
    en: {
      one: "{count} decision marked as not relevant.",
      other: "{count} decisions marked as not relevant.",
    },
  },
  feedbackNotSaved: {
    fr: "Retour non enregistré",
    de: "Rückmeldung nicht gespeichert",
    it: "Riscontro non salvato",
    en: "Feedback not saved",
  },
});
