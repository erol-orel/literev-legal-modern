import type { LegalDocument } from "./types";

/**
 * `/legal/terms/`. What Swiss law asks of an online seller (LCD art. 3 al. 1
 * let. s: identity, steps of the order, correction, confirmation; OIP: price
 * to pay), and what the app does (docs/billing.md): change them together.
 */
export const terms: LegalDocument = {
  version: "2026-12-30",
  texts: {
    fr: {
      title: "Conditions générales",
      sections: [
        {
          title: "1. Vendeur et champ d’application",
          body: [
            "LiteRev Legal est exploité et vendu par :",
            "{seller}",
            "Ces conditions s’appliquent à l’utilisation du site et à tout achat. En créant un compte ou en passant commande, vous les acceptez.",
          ],
        },
        {
          title: "2. Service",
          body: [
            "LiteRev Legal est un outil de recherche en droit suisse. Il cherche dans des décisions, des lois et des commentaires publiés, et rédige à l’aide de l’intelligence artificielle des mémos qui citent leurs sources.",
            "Il ne fournit ni conseil juridique ni représentation. Un mémo peut être incomplet ou contenir des erreurs : vérifiez les sources, leur actualité et les délais avant de vous y fier.",
          ],
        },
        {
          title: "3. Compte",
          body: [
            "Le compte est personnel. Vous donnez une adresse e-mail exacte, gardez votre mot de passe secret et répondez de l’usage fait de votre compte. Prévenez-nous sans tarder si vous soupçonnez un accès par un tiers.",
          ],
        },
        {
          title: "4. Prix",
          body: [
            "Les prix sont ceux affichés sur la page « Abonnement et recherches » au moment de la commande. Ils sont en francs suisses et définitifs : aucun frais ni taxe ne s’y ajoute.",
          ],
        },
        {
          title: "5. Commande et paiement",
          body: [
            "Vous commandez en trois étapes :",
            [
              "vous choisissez une offre ;",
              "la page de paiement de Stripe vous montre l’offre et le prix : vous pouvez corriger vos données, ou revenir en arrière sans rien commander ;",
              "vous confirmez le paiement, par carte, TWINT ou un autre moyen proposé. Le contrat est alors conclu.",
            ],
            "Nous confirmons la commande sans délai par e-mail. Vos factures sont disponibles depuis la page « Abonnement et recherches ».",
          ],
        },
        {
          title: "6. Recherches achetées à l’unité ou par lot",
          body: [
            "Les recherches sont disponibles dès que le paiement est confirmé, en général en quelques secondes. Elles n’expirent pas.",
            "Une nouvelle recherche, une question de suivi ou une mise à jour compte pour une recherche. Une recherche qui échoue pour une raison technique n’est pas décomptée. Chaque recherche donne aussi droit au nombre de questions aux décisions affiché sur la même page.",
          ],
        },
        {
          title: "7. Abonnement mensuel",
          body: [
            "L’abonnement se renouvelle chaque mois et le prix est débité au début de chaque période, jusqu’à sa résiliation.",
            "Vous pouvez le résilier à tout moment, sans frais, depuis « Factures et abonnement ». Il s’arrête à la fin de la période payée, et vos recherches restent utilisables jusque-là.",
            "Les recherches non utilisées à la fin d’une période ne sont pas reportées. Le prix d’un abonnement en cours ne change pas sans votre accord.",
          ],
        },
        {
          title: "8. Pas de droit de révocation, remboursement",
          body: [
            "Le droit suisse ne prévoit pas de droit de révocation pour les achats en ligne. Une commande payée n’est en principe pas remboursée.",
            "Si nous cessons définitivement le service, nous remboursons les recherches achetées à l’unité ou par lot qui n’ont pas été utilisées, ainsi que la part non écoulée du mois d’abonnement. Vos droits légaux en cas de mauvaise exécution restent réservés.",
          ],
        },
        {
          title: "9. Usage permis",
          body: [
            "Vous pouvez utiliser librement les mémos et les exports dans votre travail. Il est interdit :",
            [
              "de revendre l’accès ou de partager un compte ;",
              "d’extraire le contenu en masse ou par des moyens automatisés ;",
              "de perturber le service, de contourner ses limites ou de l’utiliser à des fins illicites.",
            ],
            "Les commentaires de doctrine restent soumis à la licence indiquée avec eux.",
          ],
        },
        {
          title: "10. Secret professionnel et données de tiers",
          body: [
            "Vous décidez de ce que vous écrivez. Vos questions sont traitées par des prestataires situés à l’étranger, comme l’explique la {privacy}. Si vous êtes tenu au secret professionnel, n’indiquez ni nom ni détail permettant d’identifier une personne : la recherche n’en a pas besoin.",
          ],
        },
        {
          title: "11. Disponibilité",
          body: [
            "Nous veillons au bon fonctionnement du service, sans garantir qu’il soit disponible sans interruption ni que les collections soient complètes. Le service peut évoluer.",
          ],
        },
        {
          title: "12. Responsabilité",
          body: [
            "Nous répondons sans limite du dommage causé intentionnellement ou par négligence grave, et de tout dommage pour lequel la loi interdit d’exclure la responsabilité. Pour le reste, notre responsabilité est exclue dans la mesure permise par la loi, notamment pour les décisions prises sur la base d’un mémo et pour les délais manqués.",
          ],
        },
        {
          title: "13. Durée, suspension et suppression du compte",
          body: [
            "Vous pouvez demander à tout moment la suppression de votre compte à {email}. Elle met fin à l’abonnement et efface vos recherches, y compris celles qui restent à utiliser.",
            "Nous pouvons suspendre ou fermer un compte qui viole gravement ces conditions. Nous vous en donnons la raison par e-mail.",
          ],
        },
        {
          title: "14. Modification des conditions",
          body: [
            "Nous pouvons modifier ces conditions. La version publiée au moment d’une commande s’applique à cette commande. Nous annonçons par e-mail toute modification importante à nos abonnés, au moins 30 jours à l’avance ; ils peuvent résilier jusque-là.",
          ],
        },
        {
          title: "15. Droit applicable et for",
          body: [
            "Le droit suisse s’applique. Le for est au domicile du vendeur. Les fors impératifs sont réservés, en particulier celui du domicile du consommateur.",
            "En cas de différence entre les langues, le texte français fait foi.",
          ],
        },
      ],
    },
    de: {
      title: "Allgemeine Geschäftsbedingungen",
      sections: [
        {
          title: "1. Anbieter und Geltungsbereich",
          body: [
            "LiteRev Legal wird betrieben und verkauft von:",
            "{seller}",
            "Diese Bedingungen gelten für die Nutzung der Website und für jeden Kauf. Mit der Eröffnung eines Kontos oder einer Bestellung nehmen Sie sie an.",
          ],
        },
        {
          title: "2. Dienst",
          body: [
            "LiteRev Legal ist ein Recherchewerkzeug für das Schweizer Recht. Es sucht in veröffentlichten Entscheiden, Gesetzen und Kommentaren und verfasst mithilfe künstlicher Intelligenz Memos, die ihre Quellen nennen.",
            "Es bietet weder Rechtsberatung noch Vertretung. Ein Memo kann unvollständig sein oder Fehler enthalten: Prüfen Sie die Quellen, ihre Aktualität und die Fristen, bevor Sie sich darauf verlassen.",
          ],
        },
        {
          title: "3. Konto",
          body: [
            "Das Konto ist persönlich. Sie geben eine richtige E-Mail-Adresse an, halten Ihr Passwort geheim und sind für die Nutzung Ihres Kontos verantwortlich. Melden Sie uns umgehend, wenn Sie einen Zugriff durch Dritte vermuten.",
          ],
        },
        {
          title: "4. Preise",
          body: [
            "Es gelten die Preise, die bei der Bestellung auf der Seite «Abonnement und Recherchen» angezeigt werden. Sie verstehen sich in Schweizer Franken und sind endgültig: Es kommen weder Gebühren noch Steuern hinzu.",
          ],
        },
        {
          title: "5. Bestellung und Zahlung",
          body: [
            "Sie bestellen in drei Schritten:",
            [
              "Sie wählen ein Angebot;",
              "die Zahlungsseite von Stripe zeigt Ihnen das Angebot und den Preis: Sie können Ihre Angaben korrigieren oder zurückgehen, ohne etwas zu bestellen;",
              "Sie bestätigen die Zahlung mit Karte, TWINT oder einem anderen angebotenen Zahlungsmittel. Damit ist der Vertrag geschlossen.",
            ],
            "Wir bestätigen die Bestellung unverzüglich per E-Mail. Ihre Rechnungen finden Sie über die Seite «Abonnement und Recherchen».",
          ],
        },
        {
          title: "6. Einzeln oder im Paket gekaufte Recherchen",
          body: [
            "Die Recherchen stehen bereit, sobald die Zahlung bestätigt ist, in der Regel nach wenigen Sekunden. Sie verfallen nicht.",
            "Eine neue Recherche, eine Anschlussfrage oder eine Aktualisierung zählt als eine Recherche. Eine Recherche, die aus technischen Gründen fehlschlägt, wird nicht angerechnet. Jede Recherche berechtigt zudem zu der auf derselben Seite angezeigten Zahl von Fragen an die Entscheide.",
          ],
        },
        {
          title: "7. Monatsabonnement",
          body: [
            "Das Abonnement verlängert sich jeden Monat, und der Preis wird zu Beginn jedes Zeitraums belastet, bis es gekündigt wird.",
            "Sie können es jederzeit kostenlos unter «Rechnungen und Abonnement» kündigen. Es endet mit dem bezahlten Zeitraum; bis dahin bleiben Ihre Recherchen nutzbar.",
            "Am Ende eines Zeitraums nicht genutzte Recherchen werden nicht übertragen. Der Preis eines laufenden Abonnements ändert sich nicht ohne Ihre Zustimmung.",
          ],
        },
        {
          title: "8. Kein Widerrufsrecht, Rückerstattung",
          body: [
            "Das Schweizer Recht kennt für Online-Käufe kein Widerrufsrecht. Eine bezahlte Bestellung wird grundsätzlich nicht zurückerstattet.",
            "Stellen wir den Dienst endgültig ein, so erstatten wir die einzeln oder im Paket gekauften und nicht genutzten Recherchen sowie den nicht abgelaufenen Teil des Abonnementsmonats. Ihre gesetzlichen Rechte bei mangelhafter Erfüllung bleiben vorbehalten.",
          ],
        },
        {
          title: "9. Erlaubte Nutzung",
          body: [
            "Sie dürfen die Memos und Exporte in Ihrer Arbeit frei verwenden. Verboten ist es,",
            [
              "den Zugang weiterzuverkaufen oder ein Konto zu teilen;",
              "Inhalte massenhaft oder automatisiert auszulesen;",
              "den Dienst zu stören, seine Grenzen zu umgehen oder ihn zu rechtswidrigen Zwecken zu nutzen.",
            ],
            "Für die Kommentare der Lehre gilt die jeweils angegebene Lizenz.",
          ],
        },
        {
          title: "10. Berufsgeheimnis und Daten Dritter",
          body: [
            "Sie entscheiden, was Sie schreiben. Ihre Fragen werden von Dienstleistern im Ausland bearbeitet, wie die {privacy} erläutert. Unterstehen Sie dem Berufsgeheimnis, so geben Sie weder Namen noch Einzelheiten an, die eine Person erkennbar machen: Die Recherche braucht sie nicht.",
          ],
        },
        {
          title: "11. Verfügbarkeit",
          body: [
            "Wir sorgen für den guten Betrieb des Dienstes, garantieren aber weder eine ununterbrochene Verfügbarkeit noch die Vollständigkeit der Sammlungen. Der Dienst kann sich weiterentwickeln.",
          ],
        },
        {
          title: "12. Haftung",
          body: [
            "Wir haften unbeschränkt für absichtlich oder grobfahrlässig verursachte Schäden sowie für jeden Schaden, für den das Gesetz einen Haftungsausschluss verbietet. Im Übrigen ist unsere Haftung ausgeschlossen, soweit das Gesetz es zulässt, insbesondere für Entscheidungen aufgrund eines Memos und für verpasste Fristen.",
          ],
        },
        {
          title: "13. Dauer, Sperrung und Löschung des Kontos",
          body: [
            "Sie können die Löschung Ihres Kontos jederzeit unter {email} verlangen. Sie beendet das Abonnement und löscht Ihre Recherchen, auch die noch nicht genutzten.",
            "Wir können ein Konto sperren oder schliessen, das diese Bedingungen schwer verletzt. Den Grund teilen wir Ihnen per E-Mail mit.",
          ],
        },
        {
          title: "14. Änderung der Bedingungen",
          body: [
            "Wir können diese Bedingungen ändern. Für eine Bestellung gilt die bei der Bestellung veröffentlichte Fassung. Wichtige Änderungen kündigen wir unseren Abonnentinnen und Abonnenten mindestens 30 Tage im Voraus per E-Mail an; bis dahin können sie kündigen.",
          ],
        },
        {
          title: "15. Anwendbares Recht und Gerichtsstand",
          body: [
            "Es gilt Schweizer Recht. Gerichtsstand ist der Wohnsitz des Anbieters. Zwingende Gerichtsstände bleiben vorbehalten, insbesondere jener am Wohnsitz der Konsumentin oder des Konsumenten.",
            "Weichen die Sprachfassungen voneinander ab, so ist der französische Text massgebend.",
          ],
        },
      ],
    },
    it: {
      title: "Condizioni generali",
      sections: [
        {
          title: "1. Venditore e campo d’applicazione",
          body: [
            "LiteRev Legal è gestito e venduto da:",
            "{seller}",
            "Queste condizioni si applicano all’uso del sito e a ogni acquisto. Creando un conto o effettuando un ordine, Lei le accetta.",
          ],
        },
        {
          title: "2. Servizio",
          body: [
            "LiteRev Legal è uno strumento di ricerca nel diritto svizzero. Cerca in decisioni, leggi e commentari pubblicati e redige, con l’aiuto dell’intelligenza artificiale, promemoria che citano le loro fonti.",
            "Non fornisce consulenza legale né rappresentanza. Un promemoria può essere incompleto o contenere errori: verifichi le fonti, la loro attualità e i termini prima di farvi affidamento.",
          ],
        },
        {
          title: "3. Conto",
          body: [
            "Il conto è personale. Lei fornisce un indirizzo e-mail corretto, tiene segreta la password e risponde dell’uso del Suo conto. Ci avvisi senza indugio se sospetta un accesso da parte di terzi.",
          ],
        },
        {
          title: "4. Prezzi",
          body: [
            "I prezzi sono quelli indicati nella pagina «Abbonamento e ricerche» al momento dell’ordine. Sono in franchi svizzeri e definitivi: non si aggiungono né spese né imposte.",
          ],
        },
        {
          title: "5. Ordine e pagamento",
          body: [
            "L’ordine avviene in tre passi:",
            [
              "Lei sceglie un’offerta;",
              "la pagina di pagamento di Stripe Le mostra l’offerta e il prezzo: può correggere i Suoi dati o tornare indietro senza ordinare nulla;",
              "Lei conferma il pagamento con carta, TWINT o un altro mezzo proposto. Il contratto è così concluso.",
            ],
            "Confermiamo l’ordine senza indugio per e-mail. Le Sue fatture sono disponibili dalla pagina «Abbonamento e ricerche».",
          ],
        },
        {
          title: "6. Ricerche acquistate singolarmente o a pacchetto",
          body: [
            "Le ricerche sono disponibili non appena il pagamento è confermato, di solito in pochi secondi. Non scadono.",
            "Una nuova ricerca, una domanda successiva o un aggiornamento conta come una ricerca. Una ricerca che non riesce per motivi tecnici non viene conteggiata. Ogni ricerca dà inoltre diritto al numero di domande alle decisioni indicato nella stessa pagina.",
          ],
        },
        {
          title: "7. Abbonamento mensile",
          body: [
            "L’abbonamento si rinnova ogni mese e il prezzo è addebitato all’inizio di ogni periodo, fino alla disdetta.",
            "Può disdirlo in qualsiasi momento, senza spese, da «Fatture e abbonamento». Termina alla fine del periodo pagato; fino ad allora le Sue ricerche restano utilizzabili.",
            "Le ricerche non utilizzate alla fine di un periodo non vengono riportate. Il prezzo di un abbonamento in corso non cambia senza il Suo consenso.",
          ],
        },
        {
          title: "8. Nessun diritto di revoca, rimborso",
          body: [
            "Il diritto svizzero non prevede un diritto di revoca per gli acquisti online. Un ordine pagato non viene di norma rimborsato.",
            "Se cessiamo definitivamente il servizio, rimborsiamo le ricerche acquistate singolarmente o a pacchetto e non utilizzate, nonché la parte non trascorsa del mese di abbonamento. Restano riservati i Suoi diritti legali in caso di cattiva esecuzione.",
          ],
        },
        {
          title: "9. Uso consentito",
          body: [
            "Può usare liberamente i promemoria e le esportazioni nel Suo lavoro. È vietato:",
            [
              "rivendere l’accesso o condividere un conto;",
              "estrarre i contenuti in massa o con mezzi automatizzati;",
              "perturbare il servizio, aggirarne i limiti o usarlo a fini illeciti.",
            ],
            "I commentari di dottrina restano soggetti alla licenza indicata con essi.",
          ],
        },
        {
          title: "10. Segreto professionale e dati di terzi",
          body: [
            "È Lei a decidere che cosa scrivere. Le Sue domande sono trattate da fornitori situati all’estero, come spiega l’{privacy}. Se è tenuto al segreto professionale, non indichi nomi né dettagli che permettano di identificare una persona: la ricerca non ne ha bisogno.",
          ],
        },
        {
          title: "11. Disponibilità",
          body: [
            "Curiamo il buon funzionamento del servizio, senza garantire che sia disponibile senza interruzioni né che le raccolte siano complete. Il servizio può evolvere.",
          ],
        },
        {
          title: "12. Responsabilità",
          body: [
            "Rispondiamo senza limiti del danno causato intenzionalmente o per negligenza grave e di ogni danno per il quale la legge vieta di escludere la responsabilità. Per il resto la nostra responsabilità è esclusa nella misura consentita dalla legge, in particolare per le decisioni prese sulla base di un promemoria e per i termini non rispettati.",
          ],
        },
        {
          title: "13. Durata, sospensione e soppressione del conto",
          body: [
            "Può chiedere in qualsiasi momento la soppressione del Suo conto a {email}. Essa pone fine all’abbonamento e cancella le Sue ricerche, comprese quelle ancora da utilizzare.",
            "Possiamo sospendere o chiudere un conto che viola gravemente queste condizioni. Gliene comunichiamo il motivo per e-mail.",
          ],
        },
        {
          title: "14. Modifica delle condizioni",
          body: [
            "Possiamo modificare queste condizioni. A un ordine si applica la versione pubblicata al momento dell’ordine. Annunciamo per e-mail ogni modifica importante ai nostri abbonati, almeno 30 giorni prima; fino ad allora possono disdire.",
          ],
        },
        {
          title: "15. Diritto applicabile e foro",
          body: [
            "Si applica il diritto svizzero. Il foro è al domicilio del venditore. Sono riservati i fori imperativi, in particolare quello del domicilio del consumatore.",
            "In caso di divergenza tra le lingue fa fede il testo francese.",
          ],
        },
      ],
    },
    en: {
      title: "Terms and conditions",
      sections: [
        {
          title: "1. Seller and scope",
          body: [
            "LiteRev Legal is run and sold by:",
            "{seller}",
            "These terms apply to the use of the site and to every purchase. You accept them by creating an account or placing an order.",
          ],
        },
        {
          title: "2. Service",
          body: [
            "LiteRev Legal is a research tool for Swiss law. It searches published decisions, statutes and commentaries and uses artificial intelligence to write memos that cite their sources.",
            "It provides neither legal advice nor representation. A memo may be incomplete or contain errors: check the sources, whether they are current, and the deadlines before relying on it.",
          ],
        },
        {
          title: "3. Account",
          body: [
            "The account is personal. You give a correct e-mail address, keep your password secret and answer for the use made of your account. Tell us promptly if you suspect access by someone else.",
          ],
        },
        {
          title: "4. Prices",
          body: [
            "Prices are those shown on the “Subscription and research” page when you order. They are in Swiss francs and final: no fee or tax is added.",
          ],
        },
        {
          title: "5. Order and payment",
          body: [
            "You order in three steps:",
            [
              "you choose an offer;",
              "Stripe’s payment page shows you the offer and the price: you can correct your details, or go back without ordering anything;",
              "you confirm the payment by card, TWINT or another method offered. The contract is then concluded.",
            ],
            "We confirm the order by e-mail without delay. Your invoices are available from the “Subscription and research” page.",
          ],
        },
        {
          title: "6. Research bought singly or as a pack",
          body: [
            "Your research is available as soon as the payment is confirmed, usually within seconds. It does not expire.",
            "A new research, a follow-up question or an update counts as one research. A research that fails for a technical reason is not counted. Each research also entitles you to the number of questions to decisions shown on the same page.",
          ],
        },
        {
          title: "7. Monthly subscription",
          body: [
            "The subscription renews every month and the price is charged at the start of each period, until it is cancelled.",
            "You can cancel at any time, free of charge, from “Invoices and subscription”. It stops at the end of the paid period, and your research remains usable until then.",
            "Research unused at the end of a period does not carry over. The price of a running subscription does not change without your agreement.",
          ],
        },
        {
          title: "8. No right of withdrawal, refunds",
          body: [
            "Swiss law gives no right of withdrawal for online purchases. A paid order is in principle not refunded.",
            "If we end the service for good, we refund unused research bought singly or as a pack, and the remaining part of the subscription month. Your statutory rights in case of defective performance are reserved.",
          ],
        },
        {
          title: "9. Permitted use",
          body: [
            "You may use the memos and exports freely in your work. You may not:",
            [
              "resell access or share an account;",
              "extract content in bulk or by automated means;",
              "disrupt the service, bypass its limits or use it for unlawful purposes.",
            ],
            "Doctrinal commentaries remain subject to the licence shown with them.",
          ],
        },
        {
          title: "10. Professional secrecy and other people’s data",
          body: [
            "You decide what you write. Your questions are processed by providers located abroad, as the {privacy} explains. If you are bound by professional secrecy, give no name or detail that identifies a person: the research does not need it.",
          ],
        },
        {
          title: "11. Availability",
          body: [
            "We take care that the service works well, but do not guarantee that it is available without interruption or that the collections are complete. The service may evolve.",
          ],
        },
        {
          title: "12. Liability",
          body: [
            "We are liable without limit for damage caused intentionally or by gross negligence, and for any damage for which the law forbids excluding liability. Otherwise our liability is excluded as far as the law allows, in particular for decisions taken on the basis of a memo and for missed deadlines.",
          ],
        },
        {
          title: "13. Duration, suspension and deletion of the account",
          body: [
            "You can ask for your account to be deleted at any time at {email}. This ends the subscription and erases your research, including any left to use.",
            "We may suspend or close an account that seriously breaches these terms. We tell you why by e-mail.",
          ],
        },
        {
          title: "14. Changes to these terms",
          body: [
            "We may change these terms. The version published when you order applies to that order. We announce any important change to our subscribers by e-mail at least 30 days ahead; they can cancel until then.",
          ],
        },
        {
          title: "15. Applicable law and jurisdiction",
          body: [
            "Swiss law applies. The place of jurisdiction is the seller’s domicile. Mandatory places of jurisdiction are reserved, in particular the consumer’s domicile.",
            "If the languages differ, the French text prevails.",
          ],
        },
      ],
    },
  },
};
