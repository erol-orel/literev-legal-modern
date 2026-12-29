import { defineMessages } from "@/i18n/catalog";

/**
 * The engine's progress messages (`progress.*` of `lr_research.i18n`, word
 * for word: a test compares them). The engine writes them in the language of
 * the question; the page recognises them and shows the interface language.
 */
export const progressMessages = defineMessages({
  "progress.planning.start": {
    fr: "Analyse de la question…",
    de: "Analyse der Fragestellung…",
    it: "Analisi della domanda…",
    en: "Analysing the question…",
  },
  "progress.planning.done": {
    fr: "Plan de recherche établi — questions juridiques : {issues}",
    de: "Rechercheplan erstellt — Rechtsfragen: {issues}",
    it: "Piano di ricerca stabilito — questioni giuridiche: {issues}",
    en: "Research plan ready — legal issues: {issues}",
  },
  "progress.statutes.start": {
    fr: "Recherche des dispositions légales…",
    de: "Suche nach den einschlägigen Gesetzesbestimmungen…",
    it: "Ricerca delle disposizioni legali…",
    en: "Looking up the statutory provisions…",
  },
  "progress.statutes.step": {
    fr: "Recherche des dispositions légales ({done}/{total})…",
    de: "Suche nach den Gesetzesbestimmungen ({done}/{total})…",
    it: "Ricerca delle disposizioni legali ({done}/{total})…",
    en: "Looking up the statutory provisions ({done}/{total})…",
  },
  "progress.statutes.done": {
    fr: "Dispositions légales retenues : {count}",
    de: "Berücksichtigte Gesetzesbestimmungen: {count}",
    it: "Disposizioni legali considerate: {count}",
    en: "Statutory provisions retained: {count}",
  },
  "progress.case_law.start": {
    fr: "Recherche de jurisprudence ({languages})…",
    de: "Rechtsprechungssuche ({languages})…",
    it: "Ricerca giurisprudenziale ({languages})…",
    en: "Searching case law ({languages})…",
  },
  "progress.case_law.step": {
    fr: "Recherche de jurisprudence ({languages}) : requête {done}/{total}…",
    de: "Rechtsprechungssuche ({languages}): Abfrage {done}/{total}…",
    it: "Ricerca giurisprudenziale ({languages}): interrogazione {done}/{total}…",
    en: "Searching case law ({languages}): query {done}/{total}…",
  },
  "progress.case_law.done": {
    fr: "Décisions trouvées : {considered} ; retenues pour lecture : {kept}",
    de: "Gefundene Entscheide: {considered}; zur Lektüre ausgewählt: {kept}",
    it: "Decisioni trovate: {considered}; selezionate per la lettura: {kept}",
    en: "Decisions found: {considered}; selected for reading: {kept}",
  },
  "progress.reading.step": {
    fr: "Lecture des décisions ({done}/{total})…",
    de: "Lektüre der Entscheide ({done}/{total})…",
    it: "Lettura delle decisioni ({done}/{total})…",
    en: "Reading the decisions ({done}/{total})…",
  },
  "progress.after_reading.start": {
    fr: "Recherche ciblée pour les questions encore sans décision ({count})…",
    de: "Gezielte Suche zu Rechtsfragen, zu denen noch ein Entscheid fehlt ({count})…",
    it: "Ricerca mirata per le questioni ancora senza decisione ({count})…",
    en: "Targeted search for the issues still without a decision ({count})…",
  },
  "progress.after_reading.step": {
    fr: "Recherche ciblée : requête {done}/{total}…",
    de: "Gezielte Suche: Abfrage {done}/{total}…",
    it: "Ricerca mirata: interrogazione {done}/{total}…",
    en: "Targeted search: query {done}/{total}…",
  },
  "progress.writing.start": {
    fr: "Rédaction du mémo de recherche…",
    de: "Das Recherche-Memo wird verfasst…",
    it: "Redazione del memo di ricerca…",
    en: "Writing the research memo…",
  },
  "progress.writing.done": {
    fr: "Mémo rédigé",
    de: "Memo verfasst",
    it: "Memo redatto",
    en: "Memo written",
  },
  "progress.verifying.start": {
    fr: "Vérification des citations, des extraits et des montants…",
    de: "Prüfung der Verweise, Zitate und Beträge…",
    it: "Verifica dei riferimenti, degli estratti e degli importi…",
    en: "Checking citations, quotations and amounts…",
  },
  "progress.verifying.done": {
    fr: "Mémo de recherche terminé",
    de: "Recherche-Memo fertiggestellt",
    it: "Memo di ricerca completato",
    en: "Research memo completed",
  },
});
