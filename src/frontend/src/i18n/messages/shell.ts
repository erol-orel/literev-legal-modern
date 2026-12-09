import { defineMessages } from "@/i18n/catalog";

/** The application shell: navigation, top bar, account menu. */
export const shellMessages = defineMessages({
  // Pages, as the sidebar, the top bar and the palette name them
  navResearch: { fr: "Recherche", de: "Recherche", it: "Ricerca", en: "Research" },
  navResearchHint: {
    fr: "Posez une question juridique, obtenez un mémo vérifié",
    de: "Rechtsfrage stellen, geprüftes Memo erhalten",
    it: "Ponga una domanda giuridica, ottenga un memo verificato",
    en: "Ask a legal question, get a verified memo",
  },
  navNewProject: { fr: "Nouveau projet", de: "Neues Projekt", it: "Nuovo progetto", en: "New project" },
  navNewProjectHint: {
    fr: "Recherche booléenne dans la jurisprudence",
    de: "Boolesche Suche in der Rechtsprechung",
    it: "Ricerca booleana nella giurisprudenza",
    en: "Boolean search over the case law",
  },
  navRunning: { fr: "En cours", de: "In Bearbeitung", it: "In corso", en: "Running" },
  navRunningHint: {
    fr: "Projets en cours de traitement",
    de: "Projekte, die gerade verarbeitet werden",
    it: "Progetti in elaborazione",
    en: "Projects being processed",
  },
  navProjects: { fr: "Projets", de: "Projekte", it: "Progetti", en: "Projects" },
  navProjectsHint: {
    fr: "Vos analyses de corpus",
    de: "Ihre Korpusanalysen",
    it: "Le sue analisi di corpus",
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
    it: "I suoi dati sono al sicuro. Riprovi, o ricarichi la pagina se il problema persiste.",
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
    it: "Disconnessione non riuscita. Riprovi.",
    en: "Could not sign out. Try again.",
  },
});
