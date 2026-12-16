import { defineMessages } from "@/i18n/catalog";
import { researchMessages } from "@/i18n/messages/research";
import { shellMessages } from "@/i18n/messages/shell";

/**
 * Dossiers: the list (research and corpus analyses together), the new
 * dossier page and the dossier's tabs. A dossier is « Dossier » in French,
 * German and Italian, as Swiss lawyers say it, and « matter » in English.
 */
export const dossierMessages = defineMessages({
  ...researchMessages,
  navDossiers: shellMessages.navDossiers,
  navNewDossier: shellMessages.navNewDossier,
  corpusAnalysis: shellMessages.trailCorpusAnalysis,

  // The list
  listLead: {
    fr: "Vos recherches et analyses de corpus, les plus récentes en premier.",
    de: "Ihre Recherchen und Korpusanalysen, die neuesten zuerst.",
    it: "Le sue ricerche e analisi di corpus, le più recenti per prime.",
    en: "Your research and corpus reviews, newest first.",
  },
  filterDossiers: {
    fr: "Filtrer par question ou titre",
    de: "Nach Frage oder Titel filtern",
    it: "Filtra per domanda o titolo",
    en: "Filter by question or title",
  },
  filterDossiersLabel: {
    fr: "Filtrer les dossiers",
    de: "Dossiers filtern",
    it: "Filtra i dossier",
    en: "Filter matters",
  },
  dossierCount: {
    fr: { one: "{count} dossier", other: "{count} dossiers" },
    de: { one: "{count} Dossier", other: "{count} Dossiers" },
    it: { one: "{count} dossier", other: "{count} dossier" },
    en: { one: "{count} matter", other: "{count} matters" },
  },
  loadingDossiers: {
    fr: "Chargement des dossiers",
    de: "Dossiers werden geladen",
    it: "Caricamento dei dossier",
    en: "Loading matters",
  },
  dossiersUnavailable: {
    fr: "Dossiers indisponibles",
    de: "Dossiers nicht verfügbar",
    it: "Dossier non disponibili",
    en: "Matters unavailable",
  },
  dossiersFailed: {
    fr: "Vos dossiers n’ont pas pu être chargés.",
    de: "Ihre Dossiers konnten nicht geladen werden.",
    it: "Non è stato possibile caricare i suoi dossier.",
    en: "Your matters could not be loaded.",
  },
  projectsFailed: {
    fr: "Les analyses de corpus n’ont pas pu être chargées.",
    de: "Die Korpusanalysen konnten nicht geladen werden.",
    it: "Non è stato possibile caricare le analisi di corpus.",
    en: "The corpus reviews could not be loaded.",
  },
  noDossierMatch: {
    fr: "Aucun dossier ne correspond à « {query} ».",
    de: "Kein Dossier passt zu «{query}».",
    it: "Nessun dossier corrisponde a «{query}».",
    en: "No matter matches “{query}”.",
  },
  noDossiers: {
    fr: "Aucun dossier pour l’instant",
    de: "Noch kein Dossier",
    it: "Ancora nessun dossier",
    en: "No matters yet",
  },
  noDossiersHint: {
    fr: "Ouvrez un dossier en posant une question juridique : il s’ouvre sur son mémo vérifié.",
    de: "Eröffnen Sie ein Dossier mit einer Rechtsfrage: Es öffnet sich mit seinem geprüften Memo.",
    it: "Apra un dossier ponendo una domanda giuridica: si apre con il suo memo verificato.",
    en: "Open a matter by asking a legal question: it opens on its verified memo.",
  },
  olderDossiersFailed: {
    fr: "Les dossiers plus anciens n’ont pas pu être chargés.",
    de: "Ältere Dossiers konnten nicht geladen werden.",
    it: "Non è stato possibile caricare i dossier meno recenti.",
    en: "Older matters could not be loaded.",
  },
  olderDossiers: {
    fr: { one: " ({count} plus ancien)", other: " ({count} plus anciens)" },
    de: { one: " ({count} älteres)", other: " ({count} ältere)" },
    it: { one: " ({count} meno recente)", other: " ({count} meno recenti)" },
    en: { one: " ({count} older)", other: " ({count} older)" },
  },
  decisionCount: {
    fr: { one: "{count} décision", other: "{count} décisions" },
    de: { one: "{count} Entscheid", other: "{count} Entscheide" },
    it: { one: "{count} decisione", other: "{count} decisioni" },
    en: { one: "{count} decision", other: "{count} decisions" },
  },
  shared: { fr: "Partagé", de: "Geteilt", it: "Condiviso", en: "Shared" },
  restart: { fr: "Redémarrer", de: "Neu starten", it: "Riavvia", en: "Restart" },
  restartNamed: {
    fr: "Redémarrer « {title} »",
    de: "«{title}» neu starten",
    it: "Riavvia «{title}»",
    en: "Restart “{title}”",
  },
  restartRequested: {
    fr: "Redémarrage demandé",
    de: "Neustart angefordert",
    it: "Riavvio richiesto",
    en: "Restart requested",
  },
  restartFailed: {
    fr: "Le redémarrage a échoué",
    de: "Neustart fehlgeschlagen",
    it: "Riavvio non riuscito",
    en: "Restart failed",
  },
  deleteDossierNamed: {
    fr: "Supprimer « {title} »",
    de: "«{title}» löschen",
    it: "Elimina «{title}»",
    en: "Delete “{title}”",
  },
  deleteDossierTitle: {
    fr: "Supprimer ce dossier ?",
    de: "Dieses Dossier löschen?",
    it: "Eliminare questo dossier?",
    en: "Delete this matter?",
  },
  deleteDossierBody: {
    fr: "« {title} » et son mémo seront supprimés. Cette action est irréversible.",
    de: "«{title}» und das zugehörige Memo werden gelöscht. Dies kann nicht rückgängig gemacht werden.",
    it: "«{title}» e il suo memo saranno eliminati. L’operazione è irreversibile.",
    en: "“{title}” and its memo will be deleted. This cannot be undone.",
  },
  deleteAnalysisBody: {
    fr: "« {title} » et toutes ses données seront définitivement supprimés.",
    de: "«{title}» und alle zugehörigen Daten werden endgültig gelöscht.",
    it: "«{title}» e tutti i suoi dati saranno eliminati definitivamente.",
    en: "“{title}” and all its data will be permanently removed.",
  },
  dossierDeleted: {
    fr: "Dossier supprimé",
    de: "Dossier gelöscht",
    it: "Dossier eliminato",
    en: "Matter deleted",
  },
  keywordSearch: {
    fr: "Recherche par mots-clés (expert)",
    de: "Stichwortsuche (Experten)",
    it: "Ricerca per parole chiave (esperti)",
    en: "Keyword search (expert)",
  },
  keywordSearchFooter: {
    fr: "{link} : une requête booléenne sur la jurisprudence, la carte des décisions trouvées et une question posée à chacune.",
    de: "{link}: eine boolesche Abfrage der Rechtsprechung, die Karte der gefundenen Entscheide und eine Frage an jeden.",
    it: "{link}: una query booleana sulla giurisprudenza, la mappa delle decisioni trovate e una domanda posta a ciascuna.",
    en: "{link}: a Boolean query over the case law, a map of the decisions found and a question put to each.",
  },

  // The dossier's tabs
  dossierTabs: {
    fr: "Volets du dossier",
    de: "Teile des Dossiers",
    it: "Sezioni del dossier",
    en: "Parts of the matter",
  },
  tabAnswer: { fr: "Réponse", de: "Antwort", it: "Risposta", en: "Answer" },
  tabSources: { fr: "Sources", de: "Quellen", it: "Fonti", en: "Sources" },

  // The Sources tab
  sourcesWaiting: {
    fr: "Les sources apparaîtront ici dès que le mémo sera rédigé et vérifié.",
    de: "Die Quellen erscheinen hier, sobald das Memo verfasst und geprüft ist.",
    it: "Le fonti appariranno qui non appena il memo sarà redatto e verificato.",
    en: "The sources will show here once the memo is written and checked.",
  },
  sourcesNone: {
    fr: "Ce mémo ne cite aucune disposition ni décision.",
    de: "Dieses Memo zitiert keine Bestimmung und keinen Entscheid.",
    it: "Questo memo non cita alcuna disposizione né decisione.",
    en: "This memo cites no provision and no decision.",
  },
  sourcesLead: {
    fr: "Les dispositions et les décisions sur lesquelles repose le mémo, puis les décisions lues sans y être citées. Chaque citation a été vérifiée dans le texte source.",
    de: "Die Bestimmungen und Entscheide, auf die sich das Memo stützt, dann die gelesenen, aber nicht zitierten Entscheide. Jedes Zitat wurde im Quelltext geprüft.",
    it: "Le disposizioni e le decisioni su cui si fonda il memo, poi le decisioni lette ma non citate. Ogni citazione è stata verificata nel testo di origine.",
    en: "The provisions and decisions the memo rests on, then the decisions read but not cited. Every quote was checked against the source text.",
  },
  statutesHeading: {
    fr: "Dispositions légales",
    de: "Gesetzesbestimmungen",
    it: "Disposizioni di legge",
    en: "Statutes",
  },
  statutesUncited: {
    fr: "Trouvées, non citées dans le mémo",
    de: "Gefunden, im Memo nicht zitiert",
    it: "Trovate, non citate nel memo",
    en: "Found, not cited in the memo",
  },
  caseLawHeading: {
    fr: "Jurisprudence citée",
    de: "Zitierte Rechtsprechung",
    it: "Giurisprudenza citata",
    en: "Case law cited",
  },
  decisionsReadHeading: {
    fr: "Décisions lues, non citées",
    de: "Gelesene, nicht zitierte Entscheide",
    it: "Decisioni lette, non citate",
    en: "Decisions read, not cited",
  },
  openOn: {
    fr: "Ouvrir sur {site}",
    de: "Auf {site} öffnen",
    it: "Apri su {site}",
    en: "Open on {site}",
  },
  citedBy: { fr: "Cité par", de: "Zitiert von", it: "Citata da", en: "Cited by" },
  citedByNamed: {
    fr: "Décisions qui citent {title}",
    de: "Entscheide, die {title} zitieren",
    it: "Decisioni che citano {title}",
    en: "Decisions citing {title}",
  },
});
