import { defineMessages } from "@/i18n/catalog";

/**
 * What the server's own messages (written in English, or in the memo's
 * language) become in the interface language: what happened, then what to
 * do. `lib/server-messages.ts` says which message each one stands for.
 */
export const serverMessages = defineMessages({
  // Paid access
  noResearchLeft: {
    fr: "Vous n’avez plus de recherche disponible.",
    de: "Sie haben keine Recherche mehr verfügbar.",
    it: "Non ha più ricerche disponibili.",
    en: "You have no research left.",
  },
  noQuestionLeft: {
    fr: "Vous n’avez plus de question aux décisions disponible. Chaque recherche achetée en donne de nouvelles.",
    de: "Sie haben keine Frage an die Entscheide mehr verfügbar. Jede gekaufte Recherche gibt Ihnen neue.",
    it: "Non ha più domande alle decisioni disponibili. Ogni ricerca acquistata ne dà di nuove.",
    en: "You have no question to decisions left. Each research you buy gives you more.",
  },
  tooManyDecisions: {
    fr: "Une question peut porter sur {count} décisions au plus. Sélectionnez-en moins.",
    de: "Eine Frage kann höchstens {count} Entscheide umfassen. Wählen Sie weniger aus.",
    it: "Una domanda può riguardare al massimo {count} decisioni. Ne selezioni di meno.",
    en: "A question can cover {count} decisions at most. Select fewer.",
  },
  sourcesNotIncluded: {
    fr: "Cette source ne fait pas partie de votre accès.",
    de: "Diese Quelle gehört nicht zu Ihrem Zugang.",
    it: "Questa fonte non fa parte del Suo accesso.",
    en: "This source is not part of your access.",
  },
  alreadySubscribed: {
    fr: "Vous avez déjà un abonnement.",
    de: "Sie haben bereits ein Abonnement.",
    it: "Ha già un abbonamento.",
    en: "You already have a subscription.",
  },
  paymentUnavailable: {
    fr: "Le paiement est indisponible pour le moment. Réessayez dans un instant.",
    de: "Die Zahlung ist zurzeit nicht verfügbar. Versuchen Sie es gleich noch einmal.",
    it: "Il pagamento non è al momento disponibile. Riprovi tra un istante.",
    en: "Payment is unavailable at the moment. Try again shortly.",
  },
  buyResearch: {
    fr: "Acheter des recherches",
    de: "Recherchen kaufen",
    it: "Acquistare ricerche",
    en: "Buy research",
  },
  // A research that failed
  assistantNotSetUp: {
    fr: "L’assistant n’est pas correctement configuré. Prévenez l’administrateur : relancer la recherche n’y changera rien.",
    de: "Der Assistent ist nicht richtig eingerichtet. Informieren Sie den Administrator: Ein neuer Versuch hilft nicht.",
    it: "L’assistente non è configurato correttamente. Avvisi l’amministratore: riprovare non serve.",
    en: "The assistant is not set up correctly. Tell the administrator: trying again will not help.",
  },
  assistantNoCredit: {
    fr: "L’assistant a épuisé son crédit d’utilisation. Prévenez l’administrateur, puis relancez la recherche une fois le crédit rétabli.",
    de: "Das Nutzungsguthaben des Assistenten ist aufgebraucht. Informieren Sie den Administrator und starten Sie die Recherche neu, sobald es wieder aufgefüllt ist.",
    it: "L’assistente ha esaurito il credito d’uso. Avvisi l’amministratore e riavvii la ricerca quando il credito sarà ripristinato.",
    en: "The assistant has used up its credit. Tell the administrator, then run the research again once it is restored.",
  },
  assistantOverloaded: {
    fr: "L’assistant est très sollicité en ce moment. Relancez la recherche dans quelques minutes.",
    de: "Der Assistent ist zurzeit stark ausgelastet. Starten Sie die Recherche in einigen Minuten neu.",
    it: "L’assistente è sovraccarico in questo momento. Riavvii la ricerca tra qualche minuto.",
    en: "The assistant is very busy at the moment. Run the research again in a few minutes.",
  },
  assistantUnavailable: {
    fr: "L’assistant ne répond pas pour le moment. Réessayez plus tard.",
    de: "Der Assistent antwortet zurzeit nicht. Versuchen Sie es später erneut.",
    it: "L’assistente al momento non risponde. Riprovi più tardi.",
    en: "The assistant is not responding at the moment. Try again later.",
  },
  assistantUnreadable: {
    fr: "L’assistant a rendu une réponse inexploitable. Relancez la recherche ; si l’échec se répète, reformulez la question.",
    de: "Der Assistent hat eine unbrauchbare Antwort geliefert. Starten Sie die Recherche neu; schlägt sie wieder fehl, formulieren Sie die Frage um.",
    it: "L’assistente ha dato una risposta inutilizzabile. Riavvii la ricerca; se l’errore si ripete, riformuli la domanda.",
    en: "The assistant returned an unusable answer. Run the research again; if it keeps failing, rephrase the question.",
  },
  researchTooLarge: {
    fr: "Cette recherche réunit trop de textes à la fois. Posez une question plus précise ou choisissez moins de sources.",
    de: "Diese Recherche umfasst zu viele Texte auf einmal. Stellen Sie eine präzisere Frage oder wählen Sie weniger Quellen.",
    it: "Questa ricerca riunisce troppi testi insieme. Ponga una domanda più precisa o scelga meno fonti.",
    en: "This research brings together too much text at once. Ask a narrower question or choose fewer sources.",
  },
  researchTooLong: {
    fr: "La recherche a dépassé la durée maximale ({minutes} min) et a été arrêtée. Relancez-la plus tard.",
    de: "Die Recherche hat die Höchstdauer ({minutes} Min.) überschritten und wurde abgebrochen. Starten Sie sie später neu.",
    it: "La ricerca ha superato la durata massima ({minutes} min) ed è stata interrotta. La riavvii più tardi.",
    en: "The research went over its maximum duration ({minutes} min) and was stopped. Run it again later.",
  },
  researchInterrupted: {
    fr: "La recherche a été interrompue avant la fin. Relancez-la.",
    de: "Die Recherche wurde vorzeitig unterbrochen. Starten Sie sie neu.",
    it: "La ricerca è stata interrotta prima della fine. La riavvii.",
    en: "The research was interrupted before it ended. Run it again.",
  },
  researchNotStarted: {
    fr: "La recherche n’a pas pu démarrer. Relancez-la dans quelques minutes.",
    de: "Die Recherche konnte nicht gestartet werden. Starten Sie sie in einigen Minuten neu.",
    it: "La ricerca non è potuta partire. La riavvii tra qualche minuto.",
    en: "The research could not start. Run it again in a few minutes.",
  },
  memoNotProduced: {
    fr: "Le mémo n’a pas pu être produit ou enregistré. Relancez la recherche ; si l’échec se répète, prévenez l’administrateur.",
    de: "Das Memo konnte nicht erstellt oder gespeichert werden. Starten Sie die Recherche neu; schlägt sie wieder fehl, informieren Sie den Administrator.",
    it: "Non è stato possibile produrre o salvare il memo. Riavvii la ricerca; se l’errore si ripete, avvisi l’amministratore.",
    en: "The memo could not be produced or saved. Run the research again; if it keeps failing, tell the administrator.",
  },
  searchUnavailable: {
    fr: "La recherche de jurisprudence est momentanément indisponible. Réessayez plus tard.",
    de: "Die Rechtsprechungssuche ist vorübergehend nicht verfügbar. Versuchen Sie es später erneut.",
    it: "La ricerca della giurisprudenza è momentaneamente non disponibile. Riprovi più tardi.",
    en: "The case-law search is temporarily unavailable. Try again later.",
  },
  statutesUnavailable: {
    fr: "Les textes légaux sont momentanément indisponibles. Réessayez plus tard.",
    de: "Die Gesetzestexte sind vorübergehend nicht verfügbar. Versuchen Sie es später erneut.",
    it: "I testi di legge sono momentaneamente non disponibili. Riprovi più tardi.",
    en: "The statutes are temporarily unavailable. Try again later.",
  },

  // A request refused
  ownLimit: {
    fr: {
      one: "Vous avez déjà {count} recherche en cours. Attendez qu’elle se termine avant d’en lancer une autre.",
      other:
        "Vous avez déjà {count} recherches en cours. Attendez que l’une se termine avant d’en lancer une autre.",
    },
    de: {
      one: "Bei Ihnen läuft bereits {count} Recherche. Warten Sie, bis sie abgeschlossen ist, bevor Sie eine weitere starten.",
      other:
        "Bei Ihnen laufen bereits {count} Recherchen. Warten Sie, bis eine abgeschlossen ist, bevor Sie eine weitere starten.",
    },
    it: {
      one: "Ha già {count} ricerca in corso. Attenda che finisca prima di avviarne un’altra.",
      other:
        "Ha già {count} ricerche in corso. Attenda che una finisca prima di avviarne un’altra.",
    },
    en: {
      one: "You already have {count} research in progress. Wait for it to finish before starting another.",
      other:
        "You already have {count} research in progress. Wait for one to finish before starting another.",
    },
  },
  everyoneLimit: {
    fr: "D’autres recherches occupent l’assistant en ce moment. Réessayez dans quelques minutes.",
    de: "Der Assistent ist zurzeit mit anderen Recherchen beschäftigt. Versuchen Sie es in einigen Minuten erneut.",
    it: "L’assistente è occupato con altre ricerche. Riprovi tra qualche minuto.",
    en: "The assistant is busy with other research at the moment. Try again in a few minutes.",
  },
  hourlyLimit: {
    fr: "Vous avez fait trop de demandes en peu de temps. Réessayez dans une heure.",
    de: "Sie haben in kurzer Zeit zu viele Anfragen gestellt. Versuchen Sie es in einer Stunde erneut.",
    it: "Ha fatto troppe richieste in poco tempo. Riprovi tra un’ora.",
    en: "You have made too many requests in a short time. Try again in an hour.",
  },
  keyQuestionsLimit: {
    fr: "Vous avez demandé des questions clés trop souvent. Lancez la recherche depuis votre question, ou réessayez plus tard.",
    de: "Sie haben zu oft Schlüsselfragen angefordert. Starten Sie die Recherche mit Ihrer Frage oder versuchen Sie es später erneut.",
    it: "Ha richiesto le domande chiave troppo spesso. Avvii la ricerca dalla sua domanda o riprovi più tardi.",
    en: "You have asked for key questions too often. Start the research from your question, or try again later.",
  },
  stillRunning: {
    fr: "Cette recherche est encore en cours : attendez qu’elle se termine.",
    de: "Diese Recherche läuft noch: Warten Sie, bis sie abgeschlossen ist.",
    it: "Questa ricerca è ancora in corso: attenda che finisca.",
    en: "This research is still running: wait for it to finish.",
  },
  notCompleted: {
    fr: "Cette recherche n’a pas encore de mémo.",
    de: "Zu dieser Recherche gibt es noch kein Memo.",
    it: "Questa ricerca non ha ancora un memo.",
    en: "This research has no memo yet.",
  },
  parentMissing: {
    fr: "Le dossier auquel cette question fait suite n’existe plus ou n’a pas de mémo. Posez-la dans un nouveau dossier.",
    de: "Das Dossier, an das diese Frage anschliesst, besteht nicht mehr oder hat kein Memo. Stellen Sie sie in einem neuen Dossier.",
    it: "Il dossier a cui questa domanda fa seguito non esiste più o non ha un memo. La ponga in un nuovo dossier.",
    en: "The matter this question follows up on no longer exists or has no memo. Ask it in a new matter.",
  },
  tooFewDecisions: {
    fr: "La recherche a trouvé trop peu de décisions pour en tirer une analyse.",
    de: "Die Recherche hat zu wenige Entscheide für eine Analyse gefunden.",
    it: "La ricerca ha trovato troppo poche decisioni per un’analisi.",
    en: "The research found too few decisions to analyse.",
  },
  nothingMatches: {
    fr: "Aucune décision ne correspond à cette recherche. Élargissez les mots-clés, les sources ou la période.",
    de: "Kein Entscheid entspricht dieser Suche. Erweitern Sie Stichwörter, Quellen oder Zeitraum.",
    it: "Nessuna decisione corrisponde a questa ricerca. Ampli le parole chiave, le fonti o il periodo.",
    en: "No decision matches this search. Broaden the keywords, the sources or the period.",
  },
  tooManyMatches: {
    fr: "{total} décisions correspondent, plus que les {max} qu’une analyse peut réunir. Restreignez les mots-clés, les sources ou la période.",
    de: "{total} Entscheide entsprechen der Suche, mehr als die {max}, die eine Analyse aufnehmen kann. Schränken Sie Stichwörter, Quellen oder Zeitraum ein.",
    it: "Corrispondono {total} decisioni, più delle {max} che un’analisi può riunire. Restringa le parole chiave, le fonti o il periodo.",
    en: "{total} decisions match, more than the {max} an analysis can collect. Narrow the keywords, the sources or the period.",
  },
  ownerOnly: {
    fr: "Seul le propriétaire du dossier peut remplacer cette analyse.",
    de: "Nur der Eigentümer des Dossiers kann diese Analyse ersetzen.",
    it: "Solo il proprietario del dossier può sostituire questa analisi.",
    en: "Only the owner of the matter can replace this analysis.",
  },
  pdfUnavailable: {
    fr: "L’export PDF est indisponible. Utilisez l’export Word.",
    de: "Der PDF-Export ist nicht verfügbar. Verwenden Sie den Word-Export.",
    it: "L’esportazione PDF non è disponibile. Usi l’esportazione Word.",
    en: "The PDF export is unavailable. Use the Word export.",
  },
  pdfBusy: {
    fr: "L’export PDF est occupé. Réessayez dans un instant, ou utilisez l’export Word.",
    de: "Der PDF-Export ist ausgelastet. Versuchen Sie es gleich nochmals oder verwenden Sie den Word-Export.",
    it: "Il servizio di esportazione PDF è occupato. Riprovi tra un momento o usi l’esportazione Word.",
    en: "The PDF export is busy. Try again in a moment, or use the Word export.",
  },

  // Keyword search
  draftFailed: {
    fr: "Les mots-clés n’ont pas pu être proposés à partir de votre question. Réessayez, ou écrivez-les vous-même.",
    de: "Aus Ihrer Frage konnten keine Stichwörter vorgeschlagen werden. Versuchen Sie es erneut oder geben Sie sie selbst ein.",
    it: "Non è stato possibile proporre parole chiave dalla sua domanda. Riprovi o le scriva Lei.",
    en: "Keywords could not be drafted from your question. Try again, or write them yourself.",
  },
  chooseSources: {
    fr: "Choisissez au moins une source.",
    de: "Wählen Sie mindestens eine Quelle.",
    it: "Scelga almeno una fonte.",
    en: "Choose at least one source.",
  },
  unknownSource: {
    fr: "Une des sources choisies n’est plus disponible. Choisissez-les de nouveau.",
    de: "Eine der gewählten Quellen ist nicht mehr verfügbar. Wählen Sie sie erneut.",
    it: "Una delle fonti scelte non è più disponibile. Le scelga di nuovo.",
    en: "One of the chosen sources is no longer available. Choose them again.",
  },
  datesReversed: {
    fr: "La date de fin doit suivre la date de début.",
    de: "Das Enddatum muss nach dem Anfangsdatum liegen.",
    it: "La data finale deve seguire quella iniziale.",
    en: "The end date must follow the start date.",
  },
  fieldEmpty: {
    fr: "Un champ obligatoire est vide.",
    de: "Ein Pflichtfeld ist leer.",
    it: "Un campo obbligatorio è vuoto.",
    en: "A required field is empty.",
  },
  queryReserved: {
    fr: "Cette recherche est réservée. Écrivez d’autres mots-clés.",
    de: "Diese Suche ist reserviert. Geben Sie andere Stichwörter ein.",
    it: "Questa ricerca è riservata. Scriva altre parole chiave.",
    en: "This search is reserved. Write other keywords.",
  },
  queryQuotes: {
    fr: "Il manque un guillemet dans la recherche : ouvrez et fermez les guillemets de chaque expression.",
    de: "In der Suche fehlt ein Anführungszeichen: Setzen Sie vor und nach jedem Ausdruck eines.",
    it: "Nella ricerca manca una virgoletta: apra e chiuda le virgolette per ogni espressione.",
    en: "A quotation mark is missing in the search: open and close every phrase.",
  },
  queryParentheses: {
    fr: "Les parenthèses de la recherche ne sont pas équilibrées, ou sont vides.",
    de: "In der Suche fehlt eine Klammer, oder ein Klammerpaar ist leer.",
    it: "Le parentesi della ricerca non sono bilanciate o sono vuote.",
    en: "The parentheses of the search are unbalanced or empty.",
  },
  queryConnector: {
    fr: "La recherche est mal formée près de « {operator} » : placez AND, OR ou NOT entre deux expressions.",
    de: "Die Suche ist bei «{operator}» fehlerhaft: Setzen Sie AND, OR oder NOT zwischen zwei Ausdrücke.",
    it: "La ricerca non è corretta vicino a «{operator}»: inserisca AND, OR o NOT tra due espressioni.",
    en: "The search is malformed near “{operator}”: put AND, OR or NOT between two phrases.",
  },
  queryTwoSubjects: {
    fr: "Deux expressions se suivent sans lien : ajoutez AND ou OR entre elles.",
    de: "Zwei Ausdrücke folgen ohne Verknüpfung aufeinander: Setzen Sie AND oder OR dazwischen.",
    it: "Due espressioni si seguono senza collegamento: aggiunga AND o OR tra loro.",
    en: "Two phrases follow each other without a connector: add AND or OR between them.",
  },

  // Questions to the decisions, project tables
  questionAlreadyRunning: {
    fr: "Une question est déjà en cours sur ces décisions. Attendez sa réponse ou supprimez-la.",
    de: "Zu diesen Entscheiden läuft bereits eine Frage. Warten Sie die Antwort ab oder löschen Sie sie.",
    it: "Una domanda è già in corso su queste decisioni. Attenda la risposta o la elimini.",
    en: "A question is already running on these decisions. Wait for its answer or delete it.",
  },
  questionIncomplete: {
    fr: "Écrivez une question et sélectionnez au moins une décision.",
    de: "Geben Sie eine Frage ein und wählen Sie mindestens einen Entscheid.",
    it: "Scriva una domanda e selezioni almeno una decisione.",
    en: "Write a question and select at least one decision.",
  },
  questionTooLongMax: {
    fr: "La question est trop longue ({max} caractères au plus).",
    de: "Die Frage ist zu lang (höchstens {max} Zeichen).",
    it: "La domanda è troppo lunga (al massimo {max} caratteri).",
    en: "The question is too long (at most {max} characters).",
  },
  questionTooShortMin: {
    fr: "La question est trop courte ({min} caractères au moins).",
    de: "Die Frage ist zu kurz (mindestens {min} Zeichen).",
    it: "La domanda è troppo corta (almeno {min} caratteri).",
    en: "The question is too short (at least {min} characters).",
  },
  decisionsElsewhere: {
    fr: "La sélection a changé. Rechargez la page et choisissez de nouveau les décisions.",
    de: "Die Auswahl hat sich geändert. Laden Sie die Seite neu und wählen Sie die Entscheide erneut.",
    it: "La selezione è cambiata. Ricarichi la pagina e scelga di nuovo le decisioni.",
    en: "The selection has changed. Reload the page and choose the decisions again.",
  },
  refinementsLimit: {
    fr: "Vous avez atteint le nombre maximal d’affinages. Supprimez-en un d’abord.",
    de: "Sie haben die Höchstzahl an Verfeinerungen erreicht. Löschen Sie zuerst eine.",
    it: "Ha raggiunto il numero massimo di affinamenti. Ne elimini prima uno.",
    en: "You have reached the maximum number of refinements. Delete one first.",
  },
  iterationsLimit: {
    fr: "Vous avez atteint le nombre maximal d’étapes. Supprimez-en une ou réinitialisez.",
    de: "Sie haben die Höchstzahl an Schritten erreicht. Löschen Sie einen oder setzen Sie die Schritte zurück.",
    it: "Ha raggiunto il numero massimo di fasi. Ne elimini una o le reimposti.",
    en: "You have reached the maximum number of steps. Delete one or reset.",
  },
  iterationNeeded: {
    fr: "Ouvrez d’abord une étape de la sélection.",
    de: "Öffnen Sie zuerst einen Schritt der Auswahl.",
    it: "Apra prima una fase della selezione.",
    en: "Open a step of the selection first.",
  },
  notAllowed: {
    fr: "Vous n’avez pas le droit d’effectuer cette action.",
    de: "Sie sind zu dieser Aktion nicht berechtigt.",
    it: "Non è autorizzato a eseguire questa azione.",
    en: "You are not allowed to do this.",
  },
  formExpired: {
    fr: "La page est ouverte depuis trop longtemps. Rechargez-la, puis réessayez.",
    de: "Die Seite ist zu lange geöffnet. Laden Sie sie neu und versuchen Sie es erneut.",
    it: "La pagina è aperta da troppo tempo. La ricarichi e riprovi.",
    en: "The page has been open for too long. Reload it, then try again.",
  },
  notFoundAnymore: {
    fr: "Cet élément n’existe pas ou plus.",
    de: "Dieses Element gibt es nicht oder nicht mehr.",
    it: "Questo elemento non esiste o non esiste più.",
    en: "This item does not exist, or no longer does.",
  },

  // Unknown messages, by status
  statusConflict: {
    fr: "Cette action n’est pas possible dans l’état actuel. Rechargez la page, puis réessayez.",
    de: "Diese Aktion ist im jetzigen Zustand nicht möglich. Laden Sie die Seite neu und versuchen Sie es erneut.",
    it: "Questa azione non è possibile nello stato attuale. Ricarichi la pagina e riprovi.",
    en: "This cannot be done in the current state. Reload the page, then try again.",
  },
  statusBusy: {
    fr: "Trop de demandes en ce moment. Réessayez dans quelques minutes.",
    de: "Zurzeit gibt es zu viele Anfragen. Versuchen Sie es in einigen Minuten erneut.",
    it: "Troppe richieste in questo momento. Riprovi tra qualche minuto.",
    en: "Too many requests at the moment. Try again in a few minutes.",
  },
  statusUnavailable: {
    fr: "Ce service est momentanément indisponible. Réessayez plus tard.",
    de: "Dieser Dienst ist vorübergehend nicht verfügbar. Versuchen Sie es später erneut.",
    it: "Questo servizio è momentaneamente non disponibile. Riprovi più tardi.",
    en: "This service is temporarily unavailable. Try again later.",
  },
  openRunning: {
    fr: "Ouvrir la recherche en cours",
    de: "Laufende Recherche öffnen",
    it: "Apri la ricerca in corso",
    en: "Open the running research",
  },
});
