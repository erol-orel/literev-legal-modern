import { defineMessages } from "@/i18n/catalog";
import { shellMessages } from "@/i18n/messages/shell";

/**
 * The command palette, loaded on first use: the shell's page names and theme
 * labels, and its own messages, which stay out of the main bundle.
 */
export const paletteMessages = defineMessages({
  ...shellMessages,
  navAccountHint: {
    fr: "E-mail, mot de passe, authentification à deux facteurs",
    de: "E-Mail, Passwort, Zwei-Faktor-Authentifizierung",
    it: "E-mail, password, autenticazione a due fattori",
    en: "E-mail, password, two-factor authentication",
  },
  paletteTitle: {
    fr: "Palette de commandes",
    de: "Befehlspalette",
    it: "Palette dei comandi",
    en: "Command palette",
  },
  paletteDescription: {
    fr: "Accédez à une page ou à un dossier récent, posez une nouvelle question ou changez de thème.",
    de: "Zu einer Seite oder einem kürzlich erstellten Dossier springen, eine neue Frage stellen oder das Design wechseln.",
    it: "Vada a una pagina o a un dossier recente, ponga una nuova domanda o cambi tema.",
    en: "Jump to a page or to a recent matter, ask a new question, or change the theme.",
  },
  paletteGroupPages: { fr: "Aller à", de: "Gehe zu", it: "Vai a", en: "Go to" },
  paletteGroupAsk: {
    fr: "Demander à l’assistant",
    de: "Den Assistenten fragen",
    it: "Chiedi all’assistente",
    en: "Ask the assistant",
  },
  paletteGroupResearch: {
    fr: "Dossiers récents",
    de: "Letzte Dossiers",
    it: "Dossier recenti",
    en: "Recent matters",
  },
  navKeywordSearch: {
    fr: "Recherche par mots-clés (expert)",
    de: "Stichwortsuche (Experten)",
    it: "Ricerca per parole chiave (esperti)",
    en: "Keyword search (expert)",
  },
  navKeywordSearchHint: {
    fr: "Requête booléenne, carte des décisions, question à chaque décision",
    de: "Boolesche Abfrage, Karte der Entscheide, Frage an jeden Entscheid",
    it: "Query booleana, mappa delle decisioni, domanda a ogni decisione",
    en: "Boolean query, map of the decisions, a question to each decision",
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
  paletteKeywords: {
    fr: "Chercher « {question} » par mots-clés",
    de: "«{question}» per Stichwortsuche suchen",
    it: "Cerca «{question}» per parole chiave",
    en: "Search “{question}” by keywords",
  },
  paletteKeywordsHint: {
    fr: "Recherche experte : requête booléenne, carte des décisions",
    de: "Expertensuche: boolesche Abfrage, Karte der Entscheide",
    it: "Ricerca esperta: query booleana, mappa delle decisioni",
    en: "Expert search: Boolean query, map of the decisions",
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
    de: "Letzte Recherchen werden geladen…",
    it: "Caricamento delle ricerche recenti…",
    en: "Loading recent research…",
  },
  paletteNothing: {
    fr: "Aucun résultat. Tapez une question pour interroger l’assistant.",
    de: "Keine Treffer. Geben Sie eine Frage ein, um den Assistenten zu fragen.",
    it: "Nessun risultato. Digiti una domanda per interrogare l’assistente.",
    en: "Nothing matches. Type a question to ask the assistant.",
  },
  paletteMove: { fr: "{keys} pour naviguer", de: "{keys} zum Navigieren", it: "{keys} per spostarsi", en: "{keys} to move" },
  paletteOpen: { fr: "{key} pour ouvrir", de: "{key} zum Öffnen", it: "{key} per aprire", en: "{key} to open" },
  paletteClose: { fr: "{key} pour fermer", de: "{key} zum Schliessen", it: "{key} per chiudere", en: "{key} to close" },
});
