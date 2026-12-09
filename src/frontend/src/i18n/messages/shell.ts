import { defineMessages } from "@/i18n/catalog";

/** The application shell: navigation, top bar, account menu, palette. */
export const shellMessages = defineMessages({
  // Pages, as the sidebar, the top bar and the palette name them
  navResearch: { fr: "Recherche", de: "Recherche", it: "Ricerca", en: "Research" },
  navResearchHint: {
    fr: "Posez une question juridique, obtenez un mémo vérifié",
    de: "Rechtsfrage stellen, geprüftes Memo erhalten",
    it: "Ponete una domanda giuridica, ottenete un memo verificato",
    en: "Ask a legal question, get a verified memo",
  },
  navNewProject: { fr: "Nouveau projet", de: "Neues Projekt", it: "Nuovo progetto", en: "New project" },
  navNewProjectHint: {
    fr: "Recherche booléenne dans la jurisprudence",
    de: "Boolesche Suche in der Rechtsprechung",
    it: "Ricerca booleana nella giurisprudenza",
    en: "Boolean search over the case law",
  },
  navRunning: { fr: "En cours", de: "Laufend", it: "In corso", en: "Running" },
  navRunningHint: {
    fr: "Projets en cours de traitement",
    de: "Projekte in Bearbeitung",
    it: "Progetti in elaborazione",
    en: "Projects being processed",
  },
  navProjects: { fr: "Projets", de: "Projekte", it: "Progetti", en: "Projects" },
  navProjectsHint: {
    fr: "Vos analyses de corpus",
    de: "Ihre Korpusanalysen",
    it: "Le vostre analisi di corpus",
    en: "Your corpus reviews",
  },
  navCorpusGroup: {
    fr: "Analyse de corpus",
    de: "Korpusanalyse",
    it: "Analisi di corpus",
    en: "Corpus review",
  },
  navCoverage: {
    fr: "Couverture des sources",
    de: "Abdeckung der Quellen",
    it: "Copertura delle fonti",
    en: "Source coverage",
  },
  navCoverageHint: {
    fr: "Tribunaux, dates des décisions et lois indexés",
    de: "Erfasste Gerichte, Entscheiddaten und Erlasse",
    it: "Tribunali, date delle decisioni e leggi indicizzati",
    en: "Courts, decision dates and statutes indexed",
  },
  navAccount: { fr: "Compte", de: "Konto", it: "Account", en: "Account" },
  navAccountHint: {
    fr: "E-mail, mot de passe, authentification à deux facteurs",
    de: "E-Mail, Passwort, Zwei-Faktor-Authentifizierung",
    it: "E-mail, password, autenticazione a due fattori",
    en: "E-mail, password, two-factor authentication",
  },
  trailDecision: { fr: "Décision", de: "Entscheid", it: "Decisione", en: "Decision" },
  trailMemo: { fr: "Mémo", de: "Memo", it: "Memo", en: "Memo" },
  trailDocument: { fr: "Document", de: "Dokument", it: "Documento", en: "Document" },
  trailProject: { fr: "Projet", de: "Projekt", it: "Progetto", en: "Project" },

  // Shell
  skipToContent: {
    fr: "Aller au contenu",
    de: "Zum Inhalt springen",
    it: "Vai al contenuto",
    en: "Skip to content",
  },
  mainNavigation: {
    fr: "Navigation principale",
    de: "Hauptnavigation",
    it: "Navigazione principale",
    en: "Main",
  },
  navigation: { fr: "Navigation", de: "Navigation", it: "Navigazione", en: "Navigation" },
  openNavigation: {
    fr: "Ouvrir la navigation",
    de: "Navigation öffnen",
    it: "Apri la navigazione",
    en: "Open navigation",
  },
  closeNavigation: {
    fr: "Fermer la navigation",
    de: "Navigation schliessen",
    it: "Chiudi la navigazione",
    en: "Close navigation",
  },
  expandNavigation: {
    fr: "Déployer la navigation",
    de: "Navigation ausklappen",
    it: "Espandi la navigazione",
    en: "Expand navigation",
  },
  collapseNavigation: {
    fr: "Réduire la navigation",
    de: "Navigation einklappen",
    it: "Comprimi la navigazione",
    en: "Collapse navigation",
  },
  homeLink: {
    fr: "LiteRev Legal – recherche",
    de: "LiteRev Legal – Recherche",
    it: "LiteRev Legal – ricerca",
    en: "LiteRev Legal research",
  },
  openPalette: {
    fr: "Ouvrir la palette de commandes",
    de: "Befehlspalette öffnen",
    it: "Apri la palette dei comandi",
    en: "Open the command palette",
  },
  searchOrJump: {
    fr: "Rechercher ou aller à…",
    de: "Suchen oder springen zu…",
    it: "Cerca o vai a…",
    en: "Search or jump to…",
  },

  // A page that crashed
  crashTitle: {
    fr: "Une erreur s’est produite sur cette page",
    de: "Auf dieser Seite ist ein Fehler aufgetreten",
    it: "Si è verificato un errore in questa pagina",
    en: "Something went wrong on this page",
  },
  crashBody: {
    fr: "Vos données ne sont pas touchées. Réessayez, ou rechargez la page si le problème persiste.",
    de: "Ihre Daten sind sicher. Versuchen Sie es erneut oder laden Sie die Seite neu, wenn das Problem bestehen bleibt.",
    it: "I vostri dati sono al sicuro. Riprovate, o ricaricate la pagina se il problema persiste.",
    en: "Your data is safe. Try again, or reload the page if the problem persists.",
  },
  reloadPage: {
    fr: "Recharger la page",
    de: "Seite neu laden",
    it: "Ricarica la pagina",
    en: "Reload the page",
  },

  // Theme
  switchToLight: {
    fr: "Passer au thème clair",
    de: "Zum hellen Design wechseln",
    it: "Passa al tema chiaro",
    en: "Switch to light theme",
  },
  switchToDark: {
    fr: "Passer au thème sombre",
    de: "Zum dunklen Design wechseln",
    it: "Passa al tema scuro",
    en: "Switch to dark theme",
  },

  // Account menu
  accountMenu: { fr: "Menu du compte", de: "Kontomenü", it: "Menu dell’account", en: "Account menu" },
  signedInAs: { fr: "Connecté en tant que", de: "Angemeldet als", it: "Accesso effettuato come", en: "Signed in as" },
  accountHint: {
    fr: "E-mail, mot de passe, deux facteurs",
    de: "E-Mail, Passwort, Zwei-Faktor",
    it: "E-mail, password, due fattori",
    en: "E-mail, password, two-factor",
  },
  signOut: { fr: "Se déconnecter", de: "Abmelden", it: "Esci", en: "Sign out" },
  signOutFailed: {
    fr: "La déconnexion a échoué. Réessayez.",
    de: "Abmelden fehlgeschlagen. Versuchen Sie es erneut.",
    it: "Disconnessione non riuscita. Riprovate.",
    en: "Could not sign out. Try again.",
  },

  // Command palette
  paletteTitle: {
    fr: "Palette de commandes",
    de: "Befehlspalette",
    it: "Palette dei comandi",
    en: "Command palette",
  },
  paletteDescription: {
    fr: "Accédez à une page ou à une recherche récente, posez une nouvelle question ou changez de thème.",
    de: "Zu einer Seite oder einer neueren Recherche springen, eine neue Frage stellen oder das Design wechseln.",
    it: "Andate a una pagina o a una ricerca recente, ponete una nuova domanda o cambiate tema.",
    en: "Jump to a page or a recent research, ask a new question, or change the theme.",
  },
  paletteGroupPages: { fr: "Aller à", de: "Gehe zu", it: "Vai a", en: "Go to" },
  paletteGroupAsk: {
    fr: "Demander à l’assistant",
    de: "Den Assistenten fragen",
    it: "Chiedi all’assistente",
    en: "Ask the assistant",
  },
  paletteGroupResearch: {
    fr: "Recherches récentes",
    de: "Neuere Recherchen",
    it: "Ricerche recenti",
    en: "Recent research",
  },
  paletteGroupActions: { fr: "Actions", de: "Aktionen", it: "Azioni", en: "Actions" },
  paletteFollowUp: { fr: "Question complémentaire", de: "Folgefrage", it: "Domanda complementare", en: "Follow-up" },
  paletteAsk: { fr: "Demander : « {question} »", de: "Fragen: «{question}»", it: "Chiedi: «{question}»", en: "Ask: “{question}”" },
  paletteAskHint: {
    fr: "Ouvre le formulaire avec cette question",
    de: "Öffnet das Eingabefeld mit dieser Frage",
    it: "Apre il modulo con questa domanda",
    en: "Opens the composer with this question",
  },
  paletteInput: {
    fr: "Rechercher des pages et des recherches, ou poser une question",
    de: "Seiten und Recherchen suchen oder eine Frage stellen",
    it: "Cerca pagine e ricerche, o poni una domanda",
    en: "Search pages and research, or ask a question",
  },
  palettePlaceholder: {
    fr: "Aller à une page ou une recherche, ou taper une question…",
    de: "Zu einer Seite oder Recherche springen oder eine Frage eingeben…",
    it: "Vai a una pagina o a una ricerca, o digita una domanda…",
    en: "Jump to a page or research, or type a question…",
  },
  paletteResults: { fr: "Résultats", de: "Ergebnisse", it: "Risultati", en: "Results" },
  paletteLoadingResearch: {
    fr: "Chargement des recherches récentes…",
    de: "Neuere Recherchen werden geladen…",
    it: "Caricamento delle ricerche recenti…",
    en: "Loading recent research…",
  },
  paletteNothing: {
    fr: "Aucun résultat. Tapez une question pour interroger l’assistant.",
    de: "Keine Treffer. Geben Sie eine Frage ein, um den Assistenten zu fragen.",
    it: "Nessun risultato. Digitate una domanda per interrogare l’assistente.",
    en: "Nothing matches. Type a question to ask the assistant.",
  },
  paletteMove: { fr: "{keys} pour naviguer", de: "{keys} zum Navigieren", it: "{keys} per spostarsi", en: "{keys} to move" },
  paletteOpen: { fr: "{key} pour ouvrir", de: "{key} zum Öffnen", it: "{key} per aprire", en: "{key} to open" },
  paletteClose: { fr: "{key} pour fermer", de: "{key} zum Schliessen", it: "{key} per chiudere", en: "{key} to close" },
});
