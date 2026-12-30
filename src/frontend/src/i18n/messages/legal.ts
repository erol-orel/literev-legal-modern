import { defineMessages } from "@/i18n/catalog";

/** The links to `/legal/…` and what frames these pages. */
export const legalMessages = defineMessages({
  terms: {
    fr: "Conditions générales",
    de: "AGB",
    it: "Condizioni generali",
    en: "Terms",
  },
  privacy: {
    fr: "Protection des données",
    de: "Datenschutz",
    it: "Protezione dei dati",
    en: "Privacy",
  },
  legalNav: {
    fr: "Informations légales",
    de: "Rechtliche Hinweise",
    it: "Informazioni legali",
    en: "Legal information",
  },
  version: {
    fr: "Version du {date}",
    de: "Fassung vom {date}",
    it: "Versione del {date}",
    en: "Version of {date}",
  },
  // Inside the texts and the sentences below.
  theTerms: {
    fr: "conditions générales",
    de: "Allgemeinen Geschäftsbedingungen",
    it: "condizioni generali",
    en: "terms and conditions",
  },
  thePrivacy: {
    fr: "déclaration de protection des données",
    de: "Datenschutzerklärung",
    it: "informativa sulla protezione dei dati",
    en: "privacy notice",
  },
  openaiList: {
    fr: "liste de sous-traitants",
    de: "Liste der Unterauftragsbearbeiter",
    it: "lista dei subfornitori",
    en: "list of sub-processors",
  },
  fdpic: {
    fr: "Préposé fédéral à la protection des données et à la transparence (PFPDT)",
    de: "Eidgenössischen Datenschutz- und Öffentlichkeitsbeauftragten (EDÖB)",
    it: "Incaricato federale della protezione dei dati e della trasparenza (IFPDT)",
    en: "Federal Data Protection and Information Commissioner (FDPIC)",
  },
  acceptSignup: {
    fr: "En créant un compte, vous acceptez les {terms}. La {privacy} explique ce que deviennent vos données.",
    de: "Mit der Eröffnung eines Kontos nehmen Sie die {terms} an. Die {privacy} erläutert, was mit Ihren Daten geschieht.",
    it: "Creando un conto accetta le {terms}. L’{privacy} spiega che cosa succede ai Suoi dati.",
    en: "By creating an account you accept the {terms}. The {privacy} explains what happens to your data.",
  },
  acceptOrder: {
    fr: "En payant, vous acceptez les {terms}. Prix définitifs en francs suisses.",
    de: "Mit der Zahlung nehmen Sie die {terms} an. Endpreise in Schweizer Franken.",
    it: "Pagando accetta le {terms}. Prezzi definitivi in franchi svizzeri.",
    en: "By paying you accept the {terms}. Final prices in Swiss francs.",
  },
});
