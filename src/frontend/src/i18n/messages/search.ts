import { defineMessages } from "@/i18n/catalog";

/** A new corpus project (`/search/`) and the source picker it shares. */
export const searchMessages = defineMessages({
  // Source picker
  filterSources: { fr: "Filtrer les sources", de: "Quellen filtern", it: "Filtra le fonti", en: "Filter sources" },
  filterPlaceholder: {
    fr: "Filtrer par tribunal ou canton…",
    de: "Nach Gericht oder Kanton filtern…",
    it: "Filtra per tribunale o Cantone…",
    en: "Filter by court or canton…",
  },
  selectMatching: {
    fr: "Sélectionner les résultats",
    de: "Treffer auswählen",
    it: "Seleziona i risultati",
    en: "Select matching",
  },
  selectAll: { fr: "Tout sélectionner", de: "Alle auswählen", it: "Seleziona tutto", en: "Select all" },
  clear: { fr: "Effacer", de: "Leeren", it: "Cancella", en: "Clear" },
  selectedCount: {
    fr: "{count} sur {total} sources sélectionnées",
    de: "{count} von {total} Quellen ausgewählt",
    it: "{count} su {total} fonti selezionate",
    en: "{count} of {total} sources selected",
  },
  matchingCount: {
    fr: " · {count} correspondant à « {query} »",
    de: " · {count} passend zu «{query}»",
    it: " · {count} corrispondenti a «{query}»",
    en: " · {count} matching “{query}”",
  },
  hiddenSources: {
    fr: {
      one: "{count} source enregistrée n’est pas importée sur cette installation et n’est pas affichée.",
      other: "{count} sources enregistrées ne sont pas importées sur cette installation et ne sont pas affichées.",
    },
    de: {
      one: "{count} erfasste Quelle ist in dieser Installation nicht importiert und wird nicht angezeigt.",
      other: "{count} erfasste Quellen sind in dieser Installation nicht importiert und werden nicht angezeigt.",
    },
    it: {
      one: "{count} fonte registrata non è importata in questa installazione e non è mostrata.",
      other: "{count} fonti registrate non sono importate in questa installazione e non sono mostrate.",
    },
    en: {
      one: "{count} registered source is not imported in this deployment and not shown.",
      other: "{count} registered sources are not imported in this deployment and not shown.",
    },
  },
  selectedSources: {
    fr: "Sources sélectionnées",
    de: "Ausgewählte Quellen",
    it: "Fonti selezionate",
    en: "Selected sources",
  },
  removeSource: { fr: "Retirer {name}", de: "{name} entfernen", it: "Rimuovi {name}", en: "Remove {name}" },
  moreCount: {
    fr: { one: "+{count} autre", other: "+{count} autres" },
    de: { one: "+{count} weitere", other: "+{count} weitere" },
    it: { one: "+{count} altra", other: "+{count} altre" },
    en: { one: "+{count} more", other: "+{count} more" },
  },
  noSources: {
    fr: "Aucune source n’est disponible.",
    de: "Keine Quelle verfügbar.",
    it: "Nessuna fonte disponibile.",
    en: "No sources are available.",
  },
  noSourceMatches: {
    fr: "Aucune source ne correspond à « {query} ».",
    de: "Keine Quelle passt zu «{query}».",
    it: "Nessuna fonte corrisponde a «{query}».",
    en: "No source matches “{query}”.",
  },
  groupFederal: { fr: "Fédéral", de: "Bund", it: "Federale", en: "Federal" },
  groupFederalLabel: {
    fr: "Tribunaux fédéraux",
    de: "Eidgenössische Gerichte",
    it: "Tribunali federali",
    en: "Federal courts",
  },
  groupFederalSelect: {
    fr: "Sélectionner tous les tribunaux fédéraux",
    de: "Alle eidgenössischen Gerichte auswählen",
    it: "Seleziona tutti i tribunali federali",
    en: "Select all federal courts",
  },
  groupCantonal: { fr: "Cantonal", de: "Kantonal", it: "Cantonale", en: "Cantonal" },
  groupCantonalLabel: {
    fr: "Tribunaux cantonaux",
    de: "Kantonale Gerichte",
    it: "Tribunali cantonali",
    en: "Cantonal courts",
  },
  groupCantonalSelect: {
    fr: "Sélectionner tous les tribunaux cantonaux",
    de: "Alle kantonalen Gerichte auswählen",
    it: "Seleziona tutti i tribunali cantonali",
    en: "Select all cantonal courts",
  },
  groupInternational: { fr: "International", de: "International", it: "Internazionale", en: "International" },
  groupInternationalLabel: {
    fr: "Tribunaux internationaux",
    de: "Internationale Gerichte",
    it: "Tribunali internazionali",
    en: "International courts",
  },
  groupInternationalSelect: {
    fr: "Sélectionner tous les tribunaux internationaux",
    de: "Alle internationalen Gerichte auswählen",
    it: "Seleziona tutti i tribunali internazionali",
    en: "Select all international courts",
  },
  groupAdministrative: {
    fr: "Pratique administrative",
    de: "Verwaltungspraxis",
    it: "Prassi amministrativa",
    en: "Administrative practice",
  },
  groupAdministrativeSelect: {
    fr: "Sélectionner toutes les autorités administratives",
    de: "Alle Verwaltungsbehörden auswählen",
    it: "Seleziona tutte le autorità amministrative",
    en: "Select all administrative authorities",
  },
  groupAdministrativeNote: {
    fr: "Gouvernements et autorités administratives, pas des tribunaux : leurs décisions relèvent de la pratique, non de la jurisprudence.",
    de: "Regierungen und Verwaltungsbehörden, keine Gerichte: Ihre Entscheide sind Praxis, keine Rechtsprechung.",
    it: "Governi e autorità amministrative, non tribunali: le loro decisioni sono prassi, non giurisprudenza.",
    en: "Governments and administrative authorities, not courts: their decisions are practice, not case law.",
  },
  groupArbitration: { fr: "Arbitrage", de: "Schiedsgerichtsbarkeit", it: "Arbitrato", en: "Arbitration" },
  groupArbitrationLabel: {
    fr: "Tribunaux arbitraux",
    de: "Schiedsgerichte",
    it: "Tribunali arbitrali",
    en: "Arbitral tribunals",
  },
  groupArbitrationSelect: {
    fr: "Sélectionner tous les tribunaux arbitraux",
    de: "Alle Schiedsgerichte auswählen",
    it: "Seleziona tutti i tribunali arbitrali",
    en: "Select all arbitral tribunals",
  },
  groupArbitrationNote: {
    fr: "Tribunaux sportifs privés, pas des tribunaux étatiques.",
    de: "Private Sportschiedsgerichte, keine staatlichen Gerichte.",
    it: "Tribunali sportivi privati, non tribunali statali.",
    en: "Private sports tribunals, not state courts.",
  },
  selectCanton: {
    fr: "Sélectionner tous les tribunaux : {name}",
    de: "Alle Gerichte des Kantons {name} auswählen",
    it: "Seleziona tutti i tribunali: {name}",
    en: "Select all courts of {name}",
  },
  cantonSummary: {
    fr: "{name} ({canton}), {count} sur {total} sélectionnées",
    de: "{name} ({canton}), {count} von {total} ausgewählt",
    it: "{name} ({canton}), {count} su {total} selezionate",
    en: "{name} ({canton}), {count} of {total} selected",
  },
  freshnessLong: {
    fr: {
      one: "{count} décision indexée",
      other: "{count} décisions indexées",
    },
    de: {
      one: "{count} Entscheid indexiert",
      other: "{count} Entscheide indexiert",
    },
    it: {
      one: "{count} decisione indicizzata",
      other: "{count} decisioni indicizzate",
    },
    en: {
      one: "{count} decision indexed",
      other: "{count} decisions indexed",
    },
  },
  freshnessLatest: {
    fr: ", la plus récente du {date}",
    de: ", der neueste vom {date}",
    it: ", la più recente del {date}",
    en: ", the latest of {date}",
  },

  // New project page
  sources: { fr: "Sources", de: "Quellen", it: "Fonti", en: "Sources" },
  chooseSourcesFirst: {
    fr: "Choisissez d’abord les sources : la requête booléenne est rédigée dans les langues de leurs décisions.",
    de: "Wählen Sie zuerst die Quellen: Die boolesche Abfrage wird in den Sprachen ihrer Entscheide verfasst.",
    it: "Scelga prima le fonti: la query booleana è redatta nelle lingue delle loro decisioni.",
    en: "Choose the sources first: the Boolean query is written in the languages of their decisions.",
  },
  languagesCovered: {
    fr: "Termes en {languages}, les langues des sources sélectionnées.",
    de: "Begriffe auf {languages}, den Sprachen der ausgewählten Quellen.",
    it: "Termini in {languages}, le lingue delle fonti selezionate.",
    en: "Terms in {languages}, the languages of the selected sources.",
  },
  languagesMissing: {
    fr: "Les sources sélectionnées rendent aussi des décisions en {languages}. Générez à nouveau la requête pour ajouter des termes en {languages}.",
    de: "Die ausgewählten Quellen entscheiden auch auf {languages}. Erstellen Sie die Abfrage erneut, um Begriffe auf {languages} hinzuzufügen.",
    it: "Le fonti selezionate decidono anche in {languages}. Generi di nuovo la query per aggiungere termini in {languages}.",
    en: "The selected sources also decide in {languages}. Generate the query again to add {languages} terms.",
  },
  booleanQuery: { fr: "Requête booléenne", de: "Boolesche Abfrage", it: "Query booleana", en: "Boolean query" },
  dateFrom: {
    fr: "Date de décision, du",
    de: "Entscheiddatum von",
    it: "Data della decisione, dal",
    en: "Decision date from",
  },
  dateTo: {
    fr: "Date de décision, au",
    de: "Entscheiddatum bis",
    it: "Data della decisione, al",
    en: "Decision date to",
  },
  noDocuments: {
    fr: "Aucun document – affinez votre requête",
    de: "Keine Dokumente – verfeinern Sie Ihre Abfrage",
    it: "Nessun documento – affini la query",
    en: "No documents — refine your query",
  },
  belowClusteringMinimum: {
    fr: "Sous le minimum pour le regroupement ({count})",
    de: "Unter dem Minimum für die Gruppierung ({count})",
    it: "Sotto il minimo per il raggruppamento ({count})",
    en: "Below clustering minimum ({count})",
  },
  englishLeftOut: {
    fr: "Dont en anglais, exclues de l’analyse : {count}.",
    de: "Davon auf Englisch und von der Analyse ausgenommen: {count}.",
    it: "Di cui in inglese, escluse dall’analisi: {count}.",
    en: "Of these, in English and left out of the analysis: {count}.",
  },
  tooManyDocuments: {
    fr: "{count} décisions correspondent, plus que les {max} qu’une analyse peut réunir. Resserrez la requête, les tribunaux ou les dates.",
    de: "{count} Entscheide entsprechen der Abfrage, mehr als die {max}, die eine Analyse aufnehmen kann. Grenzen Sie die Abfrage, die Gerichte oder den Zeitraum ein.",
    it: "{count} decisioni corrispondono, più delle {max} che un’analisi può riunire. Restringa la query, i tribunali o le date.",
    en: "{count} decisions match, more than the {max} an analysis can collect. Narrow the query, the courts or the dates.",
  },
  largeSelectionBody: {
    fr: "{count} décisions correspondent. Les collecter et les regrouper prend du temps et donne des groupes très larges ; resserrez d’abord la requête, les tribunaux ou les dates.",
    de: "{count} Entscheide entsprechen der Abfrage. Sie zu sammeln und zu gruppieren dauert lange und ergibt sehr breite Gruppen; grenzen Sie zuerst die Abfrage, die Gerichte oder den Zeitraum ein.",
    it: "{count} decisioni corrispondono. Raccoglierle e raggrupparle richiede tempo e dà gruppi molto ampi; restringa prima la query, i tribunali o le date.",
    en: "{count} decisions match. Collecting and clustering that many takes long and gives broad clusters; narrow the query, the courts or the dates first.",
  },
});
