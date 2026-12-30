import type { LegalDocument } from "./types";

/**
 * `/legal/privacy/`: what LPD art. 19 asks (who, why, recipients, countries
 * and guarantees). It must stay true: change it when a provider, a retention
 * period or a stored datum changes.
 */
export const privacy: LegalDocument = {
  version: "2026-12-30",
  texts: {
    fr: {
      title: "Déclaration de protection des données",
      sections: [
        {
          title: "1. Responsable du traitement",
          body: [
            "{seller}",
            "Pour toute question sur vos données, écrivez à {email}.",
          ],
        },
        {
          title: "2. Données traitées",
          body: [
            [
              "Compte : adresse e-mail, nom d’utilisateur, mot de passe (sous forme chiffrée, illisible pour nous) et, si vous l’activez, authentification à deux facteurs.",
              "Contenu : vos questions, les faits que vous indiquez, vos sélections de décisions, les réponses et les mémos, vos évaluations.",
              "Achats : offre, date, recherches restantes, état de l’abonnement et identifiants de Stripe. Votre numéro de carte ne nous parvient jamais.",
              "Technique : adresse IP, pages demandées, heure, navigateur ; un journal de qui a ouvert, exporté ou supprimé quelle recherche.",
              "Messages que vous nous envoyez.",
            ],
          ],
        },
        {
          title: "3. Finalités",
          body: [
            "Nous utilisons ces données pour fournir le service et exécuter le contrat, encaisser les paiements, tenir la comptabilité, vous répondre, et assurer la sécurité et le bon fonctionnement du site. Nous ne les vendons pas et n’en faisons pas de publicité.",
          ],
        },
        {
          title: "4. Destinataires et pays",
          body: [
            "Nous faisons appel à ces prestataires :",
            [
              "Hetzner Online GmbH : hébergement du site et de la base de données, en Allemagne.",
              "OpenAI Ireland Ltd : l’intelligence artificielle qui lit vos questions et rédige les réponses ; Irlande et États-Unis, et les autres pays de sa {openai}.",
              "Stripe : paiement, factures et abonnement ; Irlande, Royaume-Uni et États-Unis. Stripe reçoit votre adresse e-mail et l’offre choisie, jamais vos questions.",
              "Microsoft : messagerie de l’adresse de contact ; Union européenne et États-Unis.",
            ],
            "L’Allemagne, l’Irlande, les autres pays de l’Union européenne et le Royaume-Uni assurent selon le Conseil fédéral une protection adéquate. Pour les États-Unis et les autres pays, la protection repose sur les clauses contractuelles types de ces prestataires ou, s’ils y sont certifiés, sur le cadre de protection des données entre la Suisse et les États-Unis ; la communication est en outre nécessaire à l’exécution du contrat avec vous (art. 17 al. 1 let. b LPD).",
            "Nous ne transmettons des données à une autorité que si la loi nous y oblige.",
          ],
        },
        {
          title: "5. Intelligence artificielle",
          body: [
            "Pour répondre, nous envoyons à OpenAI le texte de vos questions et des faits indiqués, avec des extraits de décisions et de lois ; ni votre nom, ni votre adresse e-mail. Selon ses conditions, OpenAI n’utilise pas ces données pour entraîner ses modèles et les garde au plus 30 jours pour détecter les abus, sauf obligation légale.",
            "N’écrivez pas de nom ni de détail permettant d’identifier un client ou un tiers.",
            "Aucune décision ayant des effets juridiques pour vous n’est prise de façon automatisée.",
          ],
        },
        {
          title: "6. Qui voit vos recherches",
          body: [
            "Vous seul, et les personnes avec qui vos dossiers sont partagés à votre demande. L’administrateur du site peut y accéder si c’est nécessaire pour la maintenance, la sécurité ou pour répondre à votre demande.",
          ],
        },
        {
          title: "7. Durée de conservation",
          body: [
            [
              "Compte et recherches : jusqu’à ce que vous supprimiez la recherche ou demandiez la suppression du compte.",
              "Journal des accès aux recherches : deux ans.",
              "Sauvegardes : 90 jours au plus après leur création.",
              "Journaux techniques : le temps nécessaire à la sécurité et au dépannage.",
              "Factures et pièces comptables : dix ans, comme la loi l’exige.",
            ],
          ],
        },
        {
          title: "8. Cookies et stockage local",
          body: [
            "Le site n’utilise que des cookies indispensables : l’un vous garde connecté, un autre protège les formulaires. Votre navigateur garde aussi vos préférences (langue, thème, affichage), vos choix de décisions et un brouillon de question. Il n’y a ni mesure d’audience, ni publicité, ni traceur de tiers. La page de paiement de Stripe utilise ses propres cookies.",
          ],
        },
        {
          title: "9. Personnes citées dans les décisions",
          body: [
            "Les décisions sont reprises telles que les tribunaux et les autorités les ont publiées, le plus souvent anonymisées, à partir de sources publiques comme entscheidsuche.ch et HUDOC. Elles servent à la recherche juridique. Si une décision contient des données qui vous concernent et ne devraient pas y figurer, écrivez à {email} : nous l’examinerons et la corrigerons ou la retirerons s’il y a lieu.",
          ],
        },
        {
          title: "10. Sécurité",
          body: [
            "Les échanges avec le site sont chiffrés, les accès au serveur sont limités et l’authentification à deux facteurs est proposée à chaque utilisateur.",
          ],
        },
        {
          title: "11. Vos droits",
          body: [
            "Vous pouvez demander gratuitement l’accès à vos données, leur rectification, leur effacement, leur remise dans un format courant, ou vous opposer à un traitement, en écrivant à {email}. Nous répondons en principe dans les 30 jours et pouvons vous demander de prouver votre identité.",
            "Vous pouvez aussi vous adresser au {fdpic}.",
          ],
        },
        {
          title: "12. Modifications",
          body: [
            "La version publiée ici fait foi. En cas de différence entre les langues, le texte français prévaut.",
          ],
        },
      ],
    },
    de: {
      title: "Datenschutzerklärung",
      sections: [
        {
          title: "1. Verantwortlicher",
          body: [
            "{seller}",
            "Bei Fragen zu Ihren Daten schreiben Sie an {email}.",
          ],
        },
        {
          title: "2. Bearbeitete Daten",
          body: [
            [
              "Konto: E-Mail-Adresse, Benutzername, Passwort (verschlüsselt, für uns nicht lesbar) und, falls Sie sie aktivieren, Zwei-Faktor-Authentifizierung.",
              "Inhalte: Ihre Fragen, die von Ihnen angegebenen Tatsachen, Ihre Auswahl von Entscheiden, die Antworten und Memos, Ihre Bewertungen.",
              "Käufe: Angebot, Datum, verbleibende Recherchen, Stand des Abonnements und Kennungen von Stripe. Ihre Kartennummer erhalten wir nie.",
              "Technik: IP-Adresse, aufgerufene Seiten, Uhrzeit, Browser; ein Protokoll, wer welche Recherche geöffnet, exportiert oder gelöscht hat.",
              "Nachrichten, die Sie uns senden.",
            ],
          ],
        },
        {
          title: "3. Zwecke",
          body: [
            "Wir verwenden diese Daten, um den Dienst zu erbringen und den Vertrag zu erfüllen, Zahlungen einzuziehen, die Buchhaltung zu führen, Ihnen zu antworten und die Sicherheit und den guten Betrieb der Website zu gewährleisten. Wir verkaufen sie nicht und nutzen sie nicht für Werbung.",
          ],
        },
        {
          title: "4. Empfänger und Staaten",
          body: [
            "Wir ziehen folgende Dienstleister bei:",
            [
              "Hetzner Online GmbH: Hosting der Website und der Datenbank, in Deutschland.",
              "OpenAI Ireland Ltd: die künstliche Intelligenz, die Ihre Fragen liest und die Antworten verfasst; Irland und Vereinigte Staaten sowie die weiteren Staaten in ihrer {openai}.",
              "Stripe: Zahlung, Rechnungen und Abonnement; Irland, Vereinigtes Königreich und Vereinigte Staaten. Stripe erhält Ihre E-Mail-Adresse und das gewählte Angebot, nie Ihre Fragen.",
              "Microsoft: Postfach der Kontaktadresse; Europäische Union und Vereinigte Staaten.",
            ],
            "Deutschland, Irland, die übrigen Staaten der Europäischen Union und das Vereinigte Königreich gewährleisten nach Feststellung des Bundesrates einen angemessenen Schutz. Für die Vereinigten Staaten und die übrigen Staaten beruht der Schutz auf den Standardvertragsklauseln dieser Dienstleister oder, sofern sie zertifiziert sind, auf dem Datenschutzrahmen zwischen der Schweiz und den Vereinigten Staaten; die Bekanntgabe ist zudem für die Erfüllung des Vertrags mit Ihnen nötig (Art. 17 Abs. 1 Bst. b DSG).",
            "An Behörden geben wir Daten nur weiter, wenn uns das Gesetz dazu verpflichtet.",
          ],
        },
        {
          title: "5. Künstliche Intelligenz",
          body: [
            "Für die Antwort senden wir OpenAI den Text Ihrer Fragen und der angegebenen Tatsachen mit Auszügen aus Entscheiden und Gesetzen, aber weder Ihren Namen noch Ihre E-Mail-Adresse. Nach seinen Bedingungen verwendet OpenAI diese Daten nicht zum Training seiner Modelle und bewahrt sie höchstens 30 Tage auf, um Missbrauch zu erkennen, unter Vorbehalt gesetzlicher Pflichten.",
            "Schreiben Sie keine Namen oder Einzelheiten, die eine Mandantin, einen Mandanten oder Dritte erkennbar machen.",
            "Es werden keine automatisierten Entscheidungen mit rechtlichen Folgen für Sie getroffen.",
          ],
        },
        {
          title: "6. Wer Ihre Recherchen sieht",
          body: [
            "Nur Sie und die Personen, mit denen Ihre Dossiers auf Ihren Wunsch geteilt werden. Der Administrator der Website kann darauf zugreifen, wenn es für die Wartung, die Sicherheit oder die Beantwortung Ihrer Anfrage nötig ist.",
          ],
        },
        {
          title: "7. Aufbewahrungsdauer",
          body: [
            [
              "Konto und Recherchen: bis Sie die Recherche löschen oder die Löschung des Kontos verlangen.",
              "Protokoll der Zugriffe auf Recherchen: zwei Jahre.",
              "Sicherungskopien: höchstens 90 Tage nach ihrer Erstellung.",
              "Technische Protokolle: solange es für die Sicherheit und die Fehlerbehebung nötig ist.",
              "Rechnungen und Buchungsbelege: zehn Jahre, wie es das Gesetz verlangt.",
            ],
          ],
        },
        {
          title: "8. Cookies und lokaler Speicher",
          body: [
            "Die Website verwendet nur notwendige Cookies: Eines hält Sie angemeldet, ein anderes schützt die Formulare. Ihr Browser speichert zudem Ihre Einstellungen (Sprache, Farbschema, Anzeige), Ihre Auswahl von Entscheiden und einen Fragenentwurf. Es gibt weder Reichweitenmessung noch Werbung noch Tracker Dritter. Die Zahlungsseite von Stripe verwendet eigene Cookies.",
          ],
        },
        {
          title: "9. In Entscheiden genannte Personen",
          body: [
            "Die Entscheide werden so übernommen, wie Gerichte und Behörden sie veröffentlicht haben, meist anonymisiert, aus öffentlichen Quellen wie entscheidsuche.ch und HUDOC. Sie dienen der juristischen Recherche. Enthält ein Entscheid Daten über Sie, die nicht darin stehen sollten, so schreiben Sie an {email}: Wir prüfen ihn und berichtigen oder entfernen ihn gegebenenfalls.",
          ],
        },
        {
          title: "10. Sicherheit",
          body: [
            "Die Verbindung zur Website ist verschlüsselt, der Zugang zum Server ist beschränkt, und allen Nutzerinnen und Nutzern steht die Zwei-Faktor-Authentifizierung offen.",
          ],
        },
        {
          title: "11. Ihre Rechte",
          body: [
            "Sie können kostenlos Auskunft über Ihre Daten, deren Berichtigung, Löschung oder Herausgabe in einem gängigen Format verlangen oder einer Bearbeitung widersprechen; schreiben Sie an {email}. Wir antworten in der Regel innert 30 Tagen und können einen Identitätsnachweis verlangen.",
            "Sie können sich auch an den {fdpic} wenden.",
          ],
        },
        {
          title: "12. Änderungen",
          body: [
            "Es gilt die hier veröffentlichte Fassung. Weichen die Sprachfassungen voneinander ab, so ist der französische Text massgebend.",
          ],
        },
      ],
    },
    it: {
      title: "Informativa sulla protezione dei dati",
      sections: [
        {
          title: "1. Titolare del trattamento",
          body: [
            "{seller}",
            "Per ogni domanda sui Suoi dati scriva a {email}.",
          ],
        },
        {
          title: "2. Dati trattati",
          body: [
            [
              "Conto: indirizzo e-mail, nome utente, password (cifrata, per noi illeggibile) e, se la attiva, autenticazione a due fattori.",
              "Contenuti: le Sue domande, i fatti che indica, le Sue selezioni di decisioni, le risposte e i promemoria, le Sue valutazioni.",
              "Acquisti: offerta, data, ricerche rimanenti, stato dell’abbonamento e identificativi di Stripe. Il numero della Sua carta non ci perviene mai.",
              "Dati tecnici: indirizzo IP, pagine richieste, ora, browser; un registro di chi ha aperto, esportato o cancellato quale ricerca.",
              "Messaggi che ci invia.",
            ],
          ],
        },
        {
          title: "3. Finalità",
          body: [
            "Usiamo questi dati per fornire il servizio ed eseguire il contratto, incassare i pagamenti, tenere la contabilità, risponderle e garantire la sicurezza e il buon funzionamento del sito. Non li vendiamo e non li usiamo per la pubblicità.",
          ],
        },
        {
          title: "4. Destinatari e Stati",
          body: [
            "Ricorriamo a questi fornitori:",
            [
              "Hetzner Online GmbH: hosting del sito e della banca dati, in Germania.",
              "OpenAI Ireland Ltd: l’intelligenza artificiale che legge le Sue domande e redige le risposte; Irlanda e Stati Uniti, e gli altri Stati della sua {openai}.",
              "Stripe: pagamento, fatture e abbonamento; Irlanda, Regno Unito e Stati Uniti. Stripe riceve il Suo indirizzo e-mail e l’offerta scelta, mai le Sue domande.",
              "Microsoft: posta dell’indirizzo di contatto; Unione europea e Stati Uniti.",
            ],
            "La Germania, l’Irlanda, gli altri Stati dell’Unione europea e il Regno Unito garantiscono secondo il Consiglio federale una protezione adeguata. Per gli Stati Uniti e gli altri Stati la protezione si fonda sulle clausole contrattuali tipo di questi fornitori o, se sono certificati, sul quadro per la protezione dei dati tra la Svizzera e gli Stati Uniti; la comunicazione è inoltre necessaria per eseguire il contratto con Lei (art. 17 cpv. 1 lett. b LPD).",
            "Trasmettiamo dati a un’autorità solo se la legge ci obbliga.",
          ],
        },
        {
          title: "5. Intelligenza artificiale",
          body: [
            "Per rispondere inviamo a OpenAI il testo delle Sue domande e dei fatti indicati, con estratti di decisioni e leggi; né il Suo nome né il Suo indirizzo e-mail. Secondo le sue condizioni, OpenAI non usa questi dati per addestrare i suoi modelli e li conserva al massimo 30 giorni per individuare gli abusi, salvo obblighi di legge.",
            "Non scriva nomi né dettagli che permettano di identificare un cliente o un terzo.",
            "Nessuna decisione con effetti giuridici per Lei è presa in modo automatizzato.",
          ],
        },
        {
          title: "6. Chi vede le Sue ricerche",
          body: [
            "Solo Lei e le persone con cui i Suoi dossier sono condivisi su Sua richiesta. L’amministratore del sito può accedervi se necessario per la manutenzione, la sicurezza o per rispondere a una Sua richiesta.",
          ],
        },
        {
          title: "7. Durata di conservazione",
          body: [
            [
              "Conto e ricerche: finché cancella la ricerca o chiede la soppressione del conto.",
              "Registro degli accessi alle ricerche: due anni.",
              "Copie di sicurezza: al massimo 90 giorni dalla loro creazione.",
              "Registri tecnici: il tempo necessario alla sicurezza e alla risoluzione dei guasti.",
              "Fatture e documenti contabili: dieci anni, come richiede la legge.",
            ],
          ],
        },
        {
          title: "8. Cookie e memoria locale",
          body: [
            "Il sito usa solo cookie indispensabili: uno mantiene la Sua sessione, un altro protegge i moduli. Il Suo browser conserva anche le Sue preferenze (lingua, tema, visualizzazione), le Sue scelte di decisioni e una bozza di domanda. Non ci sono misurazioni del pubblico, pubblicità né traccianti di terzi. La pagina di pagamento di Stripe usa cookie propri.",
          ],
        },
        {
          title: "9. Persone citate nelle decisioni",
          body: [
            "Le decisioni sono riprese come i tribunali e le autorità le hanno pubblicate, per lo più anonimizzate, da fonti pubbliche come entscheidsuche.ch e HUDOC. Servono alla ricerca giuridica. Se una decisione contiene dati che La riguardano e non dovrebbero figurarvi, scriva a {email}: la esamineremo e, se del caso, la correggeremo o la ritireremo.",
          ],
        },
        {
          title: "10. Sicurezza",
          body: [
            "Le comunicazioni con il sito sono cifrate, gli accessi al server sono limitati e l’autenticazione a due fattori è offerta a ogni utente.",
          ],
        },
        {
          title: "11. I Suoi diritti",
          body: [
            "Può chiedere gratuitamente l’accesso ai Suoi dati, la loro rettifica, cancellazione o consegna in un formato corrente, oppure opporsi a un trattamento, scrivendo a {email}. Rispondiamo di regola entro 30 giorni e possiamo chiederle di dimostrare la Sua identità.",
            "Può anche rivolgersi all’{fdpic}.",
          ],
        },
        {
          title: "12. Modifiche",
          body: [
            "Vale la versione pubblicata qui. In caso di divergenza tra le lingue fa fede il testo francese.",
          ],
        },
      ],
    },
    en: {
      title: "Privacy notice",
      sections: [
        {
          title: "1. Controller",
          body: [
            "{seller}",
            "For any question about your data, write to {email}.",
          ],
        },
        {
          title: "2. Data processed",
          body: [
            [
              "Account: e-mail address, user name, password (encrypted, unreadable to us) and, if you turn it on, two-factor authentication.",
              "Content: your questions, the facts you give, your selections of decisions, the answers and memos, your ratings.",
              "Purchases: offer, date, research left, state of the subscription and Stripe’s identifiers. Your card number never reaches us.",
              "Technical: IP address, pages requested, time, browser; a log of who opened, exported or deleted which research.",
              "Messages you send us.",
            ],
          ],
        },
        {
          title: "3. Purposes",
          body: [
            "We use this data to provide the service and perform the contract, collect payments, keep the accounts, answer you, and keep the site secure and working. We do not sell it or use it for advertising.",
          ],
        },
        {
          title: "4. Recipients and countries",
          body: [
            "We use these providers:",
            [
              "Hetzner Online GmbH: hosting of the site and the database, in Germany.",
              "OpenAI Ireland Ltd: the artificial intelligence that reads your questions and writes the answers; Ireland and the United States, and the other countries in its {openai}.",
              "Stripe: payment, invoices and subscription; Ireland, the United Kingdom and the United States. Stripe receives your e-mail address and the offer chosen, never your questions.",
              "Microsoft: mailbox of the contact address; European Union and United States.",
            ],
            "According to the Federal Council, Germany, Ireland, the other countries of the European Union and the United Kingdom ensure adequate protection. For the United States and the other countries, protection rests on these providers’ standard contractual clauses or, where they are certified, on the Swiss-U.S. Data Privacy Framework; the disclosure is also necessary to perform the contract with you (art. 17 para. 1 let. b FADP).",
            "We pass data to an authority only when the law obliges us to.",
          ],
        },
        {
          title: "5. Artificial intelligence",
          body: [
            "To answer, we send OpenAI the text of your questions and of the facts given, with extracts of decisions and statutes; neither your name nor your e-mail address. Under its terms, OpenAI does not use this data to train its models and keeps it for at most 30 days to detect abuse, unless the law requires otherwise.",
            "Do not write names or details that identify a client or anyone else.",
            "No decision with legal effects for you is taken automatically.",
          ],
        },
        {
          title: "6. Who sees your research",
          body: [
            "Only you, and the people your dossiers are shared with at your request. The site’s administrator can access them when needed for maintenance, security or to answer a request of yours.",
          ],
        },
        {
          title: "7. How long data is kept",
          body: [
            [
              "Account and research: until you delete the research or ask for the account to be deleted.",
              "Log of access to research: two years.",
              "Backups: at most 90 days after they are made.",
              "Technical logs: as long as security and troubleshooting need.",
              "Invoices and accounting records: ten years, as the law requires.",
            ],
          ],
        },
        {
          title: "8. Cookies and local storage",
          body: [
            "The site uses only necessary cookies: one keeps you signed in, another protects the forms. Your browser also keeps your preferences (language, theme, layout), your choices of decisions and a draft question. There is no audience measurement, advertising or third-party tracker. Stripe’s payment page uses its own cookies.",
          ],
        },
        {
          title: "9. People named in decisions",
          body: [
            "Decisions are reproduced as courts and authorities published them, mostly anonymised, from public sources such as entscheidsuche.ch and HUDOC. They serve legal research. If a decision contains data about you that should not be there, write to {email}: we will look into it and correct or remove it where appropriate.",
          ],
        },
        {
          title: "10. Security",
          body: [
            "Traffic with the site is encrypted, access to the server is restricted, and two-factor authentication is offered to every user.",
          ],
        },
        {
          title: "11. Your rights",
          body: [
            "You can ask, free of charge, for access to your data, its correction, its erasure or its delivery in a common format, or object to a processing, by writing to {email}. We normally answer within 30 days and may ask you to prove your identity.",
            "You can also turn to the {fdpic}.",
          ],
        },
        {
          title: "12. Changes",
          body: [
            "The version published here applies. If the languages differ, the French text prevails.",
          ],
        },
      ],
    },
  },
};
