import { defineMessages } from "@/i18n/catalog";

/** The application shell: navigation, top bar, account menu. */
export const shellMessages = defineMessages({
  // Pages, as the sidebar, the top bar and the palette name them
  navDossiers: { fr: "Dossiers", de: "Dossiers", it: "Dossier", en: "Matters" },
  navDossiersHint: {
    fr: "Vos recherches et analyses, avec leur avancement",
    de: "Ihre Recherchen und Analysen, mit ihrem Stand",
    it: "Le sue ricerche e analisi, con il loro avanzamento",
    en: "Your research and reviews, with their progress",
  },
  navNewDossier: {
    fr: "Nouveau dossier",
    de: "Neues Dossier",
    it: "Nuovo dossier",
    en: "New matter",
  },
  navNewDossierHint: {
    fr: "Posez une question juridique, obtenez un mémo vérifié",
    de: "Rechtsfrage stellen, geprüftes Memo erhalten",
    it: "Ponga una domanda giuridica, ottenga un memo verificato",
    en: "Ask a legal question, get a verified memo",
  },
  recentDossiers: {
    fr: "Récents",
    de: "Neueste",
    it: "Recenti",
    en: "Recent",
  },
  navCoverage: {
    fr: "Couverture des sources",
    de: "Abgedeckte Quellen",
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
  trailStatute: { fr: "Article", de: "Artikel", it: "Articolo", en: "Article" },
  trailDossier: { fr: "Dossier", de: "Dossier", it: "Dossier", en: "Matter" },
  trailDocument: { fr: "Document", de: "Dokument", it: "Documento", en: "Document" },
  trailCorpusAnalysis: {
    fr: "Analyse de corpus",
    de: "Korpusanalyse",
    it: "Analisi di corpus",
    en: "Corpus review",
  },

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
    fr: "LiteRev Legal – dossiers",
    de: "LiteRev Legal – Dossiers",
    it: "LiteRev Legal – dossier",
    en: "LiteRev Legal matters",
  },
  searchPlaceholder: {
    fr: "Rechercher un dossier, une décision, une question…",
    de: "Dossier, Entscheid oder Frage suchen…",
    it: "Cerca un dossier, una decisione, una domanda…",
    en: "Search matters, decisions, questions…",
  },
  shortcutCtrlK: { fr: "Ctrl K", de: "Strg K", it: "Ctrl K", en: "Ctrl K" },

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
  navBilling: {
    fr: "Abonnement",
    de: "Abonnement",
    it: "Abbonamento",
    en: "Subscription",
  },
  billingHint: {
    fr: "Recherches restantes, achats, factures",
    de: "Verbleibende Recherchen, Käufe, Rechnungen",
    it: "Ricerche rimanenti, acquisti, fatture",
    en: "Research left, purchases, invoices",
  },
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
