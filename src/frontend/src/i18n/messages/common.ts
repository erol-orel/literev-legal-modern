import { defineMessages } from "@/i18n/catalog";

/**
 * Words every part of the interface uses. `useT(catalog)` falls back on
 * these, so a domain catalog must not reuse their keys (a test checks it).
 */
export const common = defineMessages({
  cancel: { fr: "Annuler", de: "Abbrechen", it: "Annulla", en: "Cancel" },
  confirm: { fr: "Confirmer", de: "Bestätigen", it: "Conferma", en: "Confirm" },
  close: { fr: "Fermer", de: "Schliessen", it: "Chiudi", en: "Close" },
  delete: { fr: "Supprimer", de: "Löschen", it: "Elimina", en: "Delete" },
  retry: { fr: "Réessayer", de: "Erneut versuchen", it: "Riprova", en: "Try again" },
  downloadFailed: {
    fr: "Le fichier n’a pas pu être téléchargé",
    de: "Die Datei konnte nicht heruntergeladen werden",
    it: "Non è stato possibile scaricare il file",
    en: "The file could not be downloaded",
  },
  pageNotFound: {
    fr: "Page introuvable",
    de: "Seite nicht gefunden",
    it: "Pagina non trovata",
    en: "Page not found",
  },
  pageNotFoundHint: {
    fr: "Cette adresse ne mène à aucune page. Vérifiez le lien, ou repartez de vos dossiers.",
    de: "Unter dieser Adresse gibt es keine Seite. Prüfen Sie den Link oder gehen Sie zu Ihren Dossiers.",
    it: "Questo indirizzo non porta ad alcuna pagina. Verifichi il link o torni ai suoi dossier.",
    en: "This address leads to no page. Check the link, or go back to your matters.",
  },
  goToStart: {
    fr: "Aller à l’accueil",
    de: "Zur Startseite",
    it: "Vai alla pagina iniziale",
    en: "Go to the start page",
  },
  loading: { fr: "Chargement…", de: "Wird geladen…", it: "Caricamento…", en: "Loading…" },
  back: { fr: "Retour", de: "Zurück", it: "Indietro", en: "Back" },
  copy: { fr: "Copier", de: "Kopieren", it: "Copia", en: "Copy" },
  copied: { fr: "Copié", de: "Kopiert", it: "Copiato", en: "Copied" },
  previous: { fr: "Précédent", de: "Zurück", it: "Precedente", en: "Previous" },
  next: { fr: "Suivant", de: "Weiter", it: "Successivo", en: "Next" },
  justNow: { fr: "à l’instant", de: "gerade eben", it: "poco fa", en: "just now" },
  language: { fr: "Langue", de: "Sprache", it: "Lingua", en: "Language" },
  interfaceLanguage: {
    fr: "Langue de l’interface",
    de: "Sprache der Oberfläche",
    it: "Lingua dell’interfaccia",
    en: "Interface language",
  },
  errorGeneric: {
    fr: "Une erreur s’est produite. Veuillez réessayer.",
    de: "Es ist ein Fehler aufgetreten. Bitte versuchen Sie es erneut.",
    it: "Si è verificato un errore. Riprovi.",
    en: "Something went wrong. Please try again.",
  },
  errorWithStatus: {
    fr: "{message} (erreur {status})",
    de: "{message} (Fehler {status})",
    it: "{message} (errore {status})",
    en: "{message} (error {status})",
  },
  errorServer: {
    fr: "Le serveur ne répond pas pour le moment (erreur {status}). Veuillez réessayer dans un instant.",
    de: "Der Server antwortet im Moment nicht (Fehler {status}). Bitte versuchen Sie es gleich noch einmal.",
    it: "Il server non risponde al momento (errore {status}). Riprovi tra un istante.",
    en: "The server is not responding right now (error {status}). Please try again in a moment.",
  },
  errorNetwork: {
    fr: "Le serveur est injoignable. Vérifiez votre connexion et réessayez.",
    de: "Der Server ist nicht erreichbar. Prüfen Sie Ihre Verbindung und versuchen Sie es erneut.",
    it: "Il server non è raggiungibile. Verifichi la connessione e riprovi.",
    en: "The server could not be reached. Check your connection and try again.",
  },
  // Errors of the account API (`api/auth.ts`, loaded with every page).
  tooManyAttempts: {
    fr: "Trop de tentatives. Patientez quelques minutes, puis réessayez.",
    de: "Zu viele Versuche. Warten Sie einige Minuten und versuchen Sie es dann erneut.",
    it: "Troppi tentativi. Attenda qualche minuto, poi riprovi.",
    en: "Too many attempts. Wait a few minutes, then try again.",
  },
  pageExpired: {
    fr: "Cette page a expiré. Rechargez-la, puis réessayez.",
    de: "Diese Seite ist abgelaufen. Laden Sie sie neu und versuchen Sie es dann erneut.",
    it: "Questa pagina è scaduta. La ricarichi, poi riprovi.",
    en: "This page has expired. Reload it, then try again.",
  },
  requestFailed: {
    fr: "La requête a échoué",
    de: "Anfrage fehlgeschlagen",
    it: "Richiesta non riuscita",
    en: "Request failed",
  },
  requestFailedStatus: {
    fr: "La requête a échoué (erreur {status}).",
    de: "Anfrage fehlgeschlagen (Fehler {status}).",
    it: "Richiesta non riuscita (errore {status}).",
    en: "Request failed (error {status}).",
  },
  copyFailed: { fr: "La copie a échoué", de: "Kopieren fehlgeschlagen", it: "Copia non riuscita", en: "Copy failed" },
  clipboardUnavailable: {
    fr: "Le presse-papiers n’est pas disponible dans ce navigateur.",
    de: "Die Zwischenablage ist in diesem Browser nicht verfügbar.",
    it: "Gli appunti non sono disponibili in questo browser.",
    en: "The clipboard is unavailable in this browser.",
  },
  newTab: {
    fr: " (s’ouvre dans un nouvel onglet)",
    de: " (öffnet sich in einem neuen Tab)",
    it: " (si apre in una nuova scheda)",
    en: " (opens in a new tab)",
  },
  labelled: {
    fr: "{label} : {text}",
    de: "{label}: {text}",
    it: "{label}: {text}",
    en: "{label}: {text}",
  },
  quoted: {
    fr: "« {text} »",
    de: "«{text}»",
    it: "«{text}»",
    en: "“{text}”",
  },
  pageOf: {
    fr: "Page {page} sur {pages}",
    de: "Seite {page} von {pages}",
    it: "Pagina {page} di {pages}",
    en: "Page {page} of {pages}",
  },
  sessionExpired: {
    fr: "Votre session a expiré. Redirection vers la page de connexion…",
    de: "Ihre Sitzung ist abgelaufen. Weiterleitung zur Anmeldeseite…",
    it: "La sua sessione è scaduta. Reindirizzamento alla pagina di accesso…",
    en: "Your session has expired. Redirecting to the sign-in page…",
  },
});

export type CommonCatalog = typeof common;
