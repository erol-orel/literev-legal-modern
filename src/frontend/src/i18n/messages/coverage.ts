import { defineMessages } from "@/i18n/catalog";

/** `/coverage/`: what the search covers, source by source. */
export const coverageMessages = defineMessages({
  title: {
    fr: "Couverture des sources",
    de: "Abgedeckte Quellen",
    it: "Copertura delle fonti",
    en: "Source coverage",
  },
  description: {
    fr: "Les tribunaux et autorités consultés par la recherche, avec le nombre de décisions indexées et les dates de la plus ancienne et de la plus récente, ainsi que les lois fédérales et cantonales. Une décision postérieure à la date la plus récente de sa source ne peut pas encore figurer dans les résultats.",
    de: "Die von der Suche erfassten Gerichte und Behörden mit der Zahl der indexierten Entscheide und dem Datum des ältesten und des neuesten Entscheids sowie die Bundeserlasse und die kantonalen Erlasse. Ein Entscheid, der jünger ist als das neueste Datum seiner Quelle, kann noch nicht in den Ergebnissen erscheinen.",
    it: "I tribunali e le autorità consultati dalla ricerca, con il numero di decisioni indicizzate e le date della meno recente e della più recente, nonché le leggi federali e cantonali. Una decisione più recente dell’ultima data della sua fonte non può ancora figurare nei risultati.",
    en: "The courts and authorities the search reads, with the number of decisions indexed and the dates of the oldest and the newest, and the federal and cantonal statutes. A decision newer than its source's newest date cannot be in the results yet.",
  },
  decisions: {
    fr: "Décisions",
    de: "Entscheide",
    it: "Decisioni",
    en: "Decisions",
  },
  decisionCount: {
    fr: { one: "{count} décision", other: "{count} décisions" },
    de: { one: "{count} Entscheid", other: "{count} Entscheide" },
    it: { one: "{count} decisione", other: "{count} decisioni" },
    en: { one: "{count} decision", other: "{count} decisions" },
  },
  sources: {
    fr: "Tribunaux et autorités",
    de: "Gerichte und Behörden",
    it: "Tribunali e autorità",
    en: "Courts and authorities",
  },
  articles: {
    fr: "Articles de loi",
    de: "Gesetzesartikel",
    it: "Articoli di legge",
    en: "Statute articles",
  },
  sourceColumn: {
    fr: "Tribunal ou autorité",
    de: "Gericht oder Behörde",
    it: "Tribunale o autorità",
    en: "Court or authority",
  },
  oldestColumn: {
    fr: "Plus ancienne",
    de: "Ältester",
    it: "Meno recente",
    en: "Oldest",
  },
  newestColumn: {
    fr: "Plus récente",
    de: "Neuester",
    it: "Più recente",
    en: "Newest",
  },
  notImported: {
    fr: "Non importé",
    de: "Nicht importiert",
    it: "Non importato",
    en: "Not imported",
  },
  statusFailed: {
    fr: "Le nombre de décisions par source n’a pas pu être chargé.",
    de: "Die Zahl der Entscheide pro Quelle konnte nicht geladen werden.",
    it: "Non è stato possibile caricare il numero di decisioni per fonte.",
    en: "The number of decisions per source could not be loaded.",
  },
  countsMissing: {
    fr: {
      one: "Le cluster de recherche n’a pas donné à temps le nombre de décisions de {count} source : elle affiche « — », et les totaux ne comptent que les autres.",
      other:
        "Le cluster de recherche n’a pas donné à temps le nombre de décisions de {count} sources : elles affichent « — », et les totaux ne comptent que les autres.",
    },
    de: {
      one: "Der Suchcluster hat die Zahl der Entscheide von {count} Quelle nicht rechtzeitig geliefert: Sie zeigt «—», und die Summen zählen nur die übrigen.",
      other:
        "Der Suchcluster hat die Zahl der Entscheide von {count} Quellen nicht rechtzeitig geliefert: Sie zeigen «—», und die Summen zählen nur die übrigen.",
    },
    it: {
      one: "Il cluster di ricerca non ha fornito in tempo il numero di decisioni di {count} fonte: mostra «—» e i totali contano solo le altre.",
      other:
        "Il cluster di ricerca non ha fornito in tempo il numero di decisioni di {count} fonti: mostrano «—» e i totali contano solo le altre.",
    },
    en: {
      one: "The search cluster did not give the number of decisions of {count} source in time: it shows “—”, and the totals count only the others.",
      other:
        "The search cluster did not give the number of decisions of {count} sources in time: they show “—”, and the totals count only the others.",
    },
  },
  refreshed: {
    fr: "Les nombres et les dates sont actualisés toutes les heures. Les dates sont celles des décisions telles que les tribunaux les publient.",
    de: "Zahlen und Daten werden stündlich aktualisiert. Massgebend sind die Entscheiddaten, wie die Gerichte sie publizieren.",
    it: "I numeri e le date sono aggiornati ogni ora. Le date sono quelle delle decisioni, così come pubblicate dai tribunali.",
    en: "Counts and dates are refreshed every hour. Dates are the decision dates the courts publish.",
  },
  federalCourts: {
    fr: "Tribunaux fédéraux",
    de: "Eidgenössische Gerichte",
    it: "Tribunali federali",
    en: "Federal courts",
  },
  cantonalCourts: {
    fr: "Tribunaux cantonaux",
    de: "Kantonale Gerichte",
    it: "Tribunali cantonali",
    en: "Cantonal courts",
  },
  internationalCourts: {
    fr: "Tribunaux internationaux",
    de: "Internationale Gerichte",
    it: "Tribunali internazionali",
    en: "International courts",
  },
  administrativePractice: {
    fr: "Pratique administrative",
    de: "Verwaltungspraxis",
    it: "Prassi amministrativa",
    en: "Administrative practice",
  },
  administrativeNote: {
    fr: "Gouvernements et autorités administratives : pratique, non jurisprudence.",
    de: "Regierungen und Verwaltungsbehörden: Praxis, keine Rechtsprechung.",
    it: "Governi e autorità amministrative: prassi, non giurisprudenza.",
    en: "Governments and administrative authorities: practice, not case law.",
  },
  arbitralTribunals: {
    fr: "Tribunaux arbitraux",
    de: "Schiedsgerichte",
    it: "Tribunali arbitrali",
    en: "Arbitral tribunals",
  },
  arbitrationNote: {
    fr: "Tribunaux arbitraux privés : sentences, non jurisprudence de tribunaux étatiques.",
    de: "Private Schiedsgerichte: Schiedssprüche, keine Rechtsprechung staatlicher Gerichte.",
    it: "Tribunali arbitrali privati: lodi, non giurisprudenza di tribunali statali.",
    en: "Private arbitral tribunals: awards, not state-court case law.",
  },
  statutesTitle: {
    fr: "Lois fédérales (Fedlex)",
    de: "Bundesrecht (Fedlex)",
    it: "Leggi federali (Fedlex)",
    en: "Federal statutes (Fedlex)",
  },
  statutesDescription: {
    fr: "Les actes fédéraux en vigueur (RS), article par article, en français, en allemand et en italien.",
    de: "Die geltenden Bundeserlasse (SR), Artikel für Artikel, auf Französisch, Deutsch und Italienisch.",
    it: "Gli atti federali in vigore (RS), articolo per articolo, in francese, tedesco e italiano.",
    en: "The federal acts in force (RS/SR), article by article, in French, German and Italian.",
  },
  genevaStatutesTitle: {
    fr: "Lois genevoises (SILGENEVE)",
    de: "Genfer Recht (SILGENEVE)",
    it: "Leggi ginevrine (SILGENEVE)",
    en: "Geneva statutes (SILGENEVE)",
  },
  genevaStatutesDescription: {
    fr: "Les lois et règlements genevois en vigueur (rsGE), article par article, en français.",
    de: "Die geltenden Genfer Gesetze und Reglemente (rsGE), Artikel für Artikel, auf Französisch.",
    it: "Le leggi e i regolamenti ginevrini in vigore (rsGE), articolo per articolo, in francese.",
    en: "The Geneva acts and regulations in force (rsGE), article by article, in French.",
  },
  cantonalStatutesTitle: {
    fr: "Lois des autres cantons",
    de: "Recht der übrigen Kantone",
    it: "Leggi degli altri Cantoni",
    en: "Statutes of the other cantons",
  },
  cantonalStatutesDescription: {
    fr: "Les actes en vigueur des autres cantons, lus dans leur recueil systématique officiel (LexWork, BLV vaudoise, RSN neuchâtelois, RL tessinoise, LS zurichoise, RSJU jurassien), article par article, dans chaque langue où le canton les publie.",
    de: "Die geltenden Erlasse der übrigen Kantone aus deren amtlicher systematischer Sammlung (LexWork, BLV Waadt, RSN Neuenburg, RL Tessin, LS Zürich, RSJU Jura), Artikel für Artikel, in jeder Sprache, in der der Kanton sie veröffentlicht.",
    it: "Gli atti in vigore degli altri Cantoni, letti nella loro raccolta sistematica ufficiale (LexWork, BLV vodese, RSN neocastellana, RL ticinese, LS zurighese, RSJU giurassiana), articolo per articolo, in ogni lingua in cui il Cantone li pubblica.",
    en: "The acts in force of the other cantons, read in their official systematic collection (LexWork, Vaud's BLV, Neuchâtel's RSN, Ticino's RL, Zurich's LS, Jura's RSJU), article by article, in each language the canton publishes them in.",
  },
  cantonColumn: { fr: "Canton", de: "Kanton", it: "Cantone", en: "Canton" },
  acts: { fr: "Actes", de: "Erlasse", it: "Atti", en: "Acts" },
  statuteArticles: {
    fr: "Articles",
    de: "Artikel",
    it: "Articoli",
    en: "Articles",
  },
  builtOn: {
    fr: "Index construit le",
    de: "Index erstellt am",
    it: "Indice creato il",
    en: "Index built on",
  },
  latestVersion: {
    fr: "Version la plus récente indexée",
    de: "Neueste indexierte Fassung",
    it: "Versione più recente indicizzata",
    en: "Newest version indexed",
  },
  catalogue: {
    fr: "Actes en vigueur au",
    de: "Erlasse in Kraft am",
    it: "Atti in vigore al",
    en: "Acts in force on",
  },
  statutesMissing: {
    fr: "L’index des lois n’est pas disponible sur cette installation.",
    de: "Der Gesetzesindex ist in dieser Installation nicht verfügbar.",
    it: "L’indice delle leggi non è disponibile in questa installazione.",
    en: "The statute index is not available in this deployment.",
  },
  statutesFailed: {
    fr: "L’index des lois n’a pas pu être lu.",
    de: "Der Gesetzesindex konnte nicht gelesen werden.",
    it: "Non è stato possibile leggere l’indice delle leggi.",
    en: "The statute index could not be read.",
  },
  commentariesTitle: {
    fr: "Doctrine (Onlinekommentar.ch)",
    de: "Lehre (Onlinekommentar.ch)",
    it: "Dottrina (Onlinekommentar.ch)",
    en: "Doctrine (Onlinekommentar.ch)",
  },
  commentariesDescription: {
    fr: "Les commentaires en libre accès du droit fédéral, article par article, sous licence CC BY 4.0 ; chacun dans sa langue originale et en traduction automatique.",
    de: "Die frei zugänglichen Kommentierungen des Bundesrechts, Artikel für Artikel, unter der Lizenz CC BY 4.0; jede in ihrer Originalsprache und maschinell übersetzt.",
    it: "I commenti ad accesso aperto del diritto federale, articolo per articolo, con licenza CC BY 4.0; ciascuno nella lingua originale e in traduzione automatica.",
    en: "The open-access commentaries on federal law, article by article, under CC BY 4.0; each in its original language and machine translated.",
  },
  commentaries: {
    fr: "Commentaires",
    de: "Kommentierungen",
    it: "Commenti",
    en: "Commentaries",
  },
  commentedActs: {
    fr: "Actes commentés",
    de: "Kommentierte Erlasse",
    it: "Atti commentati",
    en: "Acts commented",
  },
  marginParagraphs: {
    fr: "Numéros marginaux",
    de: "Randziffern",
    it: "Numeri marginali",
    en: "Margin paragraphs",
  },
  latestCommentary: {
    fr: "Commentaire le plus récent",
    de: "Neueste Kommentierung",
    it: "Commento più recente",
    en: "Newest commentary",
  },
  commentariesMissing: {
    fr: "L’index de la doctrine n’est pas disponible sur cette installation.",
    de: "Der Index der Lehre ist in dieser Installation nicht verfügbar.",
    it: "L’indice della dottrina non è disponibile in questa installazione.",
    en: "The doctrine index is not available in this deployment.",
  },
  commentariesFailed: {
    fr: "L’index de la doctrine n’a pas pu être lu.",
    de: "Der Index der Lehre konnte nicht gelesen werden.",
    it: "Non è stato possibile leggere l’indice della dottrina.",
    en: "The doctrine index could not be read.",
  },
});
