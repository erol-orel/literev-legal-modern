"""Language detection and the engine's fixed texts in fr / de / it / en.

Progress messages, warnings, the statements the engine inserts itself and the
disclaimer are written here once per language so that a memo is entirely in
the question's language, whatever the model does.
"""

from __future__ import annotations

import re

SUPPORTED_LANGUAGES: tuple[str, ...] = ("fr", "de", "it", "en")
SWISS_LANGUAGES: tuple[str, ...] = ("fr", "de", "it")
LANGUAGE_NAMES: dict[str, str] = {
    "fr": "French",
    "de": "German",
    "it": "Italian",
    "en": "English",
}

_STOPWORDS: dict[str, frozenset[str]] = {
    "fr": frozenset(
        "le la les de des du un une et est qui que pour dans en au aux par "
        "sur pas été son sa ses il elle peut quelle quel quels après avec "
        "ou ne se ce cette mon ma mes notre nos leur leurs y a d l j s".split()
    ),
    "de": frozenset(
        "der die das und ist nicht ein eine einer eines zu mit für von im "
        "den dem des auf wird wurde bei nach als wie kann hat sich hat ich "
        "sie er es wir welche welcher was wenn oder auch nur über".split()
    ),
    "it": frozenset(
        "il lo la gli le di del della dei delle un una e è che per con non "
        "nel nella al alla da sono ha stato può quale dopo come anche se "
        "ma più suo sua questo questa".split()
    ),
    "en": frozenset(
        "the of and to in is for on with that by an be was has what which "
        "can after who does how a are my our their his her it this there "
        "or if any".split()
    ),
}
_WORD_RE = re.compile(r"[a-zà-öø-ÿß]+")


def guess_language(text: str, default: str = "fr") -> str:
    """Guess the language of a short legal question.

    Parameters
    ----------
    text
        The question.
    default
        Returned when no language stands out.

    Returns
    -------
    str
        ``fr``, ``de``, ``it`` or ``en``.
    """
    words = _WORD_RE.findall((text or "").lower())
    scores = {
        lang: sum(1 for word in words if word in stopwords)
        for lang, stopwords in _STOPWORDS.items()
    }
    lowered = (text or "").lower()
    scores["de"] += 2 * sum(lowered.count(ch) for ch in "äöüß")
    scores["fr"] += sum(lowered.count(ch) for ch in "éêçû")
    best = max(scores.values())
    if best == 0:
        return default
    winners = [lang for lang in SUPPORTED_LANGUAGES if scores[lang] == best]
    return default if default in winners else winners[0]


def normalize_language(value: object, default: str) -> str:
    """Return ``value`` as a supported language code, or ``default``."""
    if isinstance(value, str):
        code = value.strip().lower()[:2]
        if code in SUPPORTED_LANGUAGES:
            return code
    return default


_MESSAGES: dict[str, dict[str, str]] = {
    # Progress -----------------------------------------------------------
    "progress.planning.start": {
        "fr": "Analyse de la question…",
        "de": "Analyse der Fragestellung…",
        "it": "Analisi della domanda…",
        "en": "Analysing the question…",
    },
    "progress.planning.done": {
        "fr": "Plan de recherche établi — questions juridiques : {issues}",
        "de": "Rechercheplan erstellt — Rechtsfragen: {issues}",
        "it": "Piano di ricerca stabilito — questioni giuridiche: {issues}",
        "en": "Research plan ready — legal issues: {issues}",
    },
    "progress.statutes.start": {
        "fr": "Recherche des dispositions légales…",
        "de": "Suche nach den einschlägigen Gesetzesbestimmungen…",
        "it": "Ricerca delle disposizioni legali…",
        "en": "Looking up the statutory provisions…",
    },
    "progress.statutes.step": {
        "fr": "Recherche des dispositions légales ({done}/{total})…",
        "de": "Suche nach den Gesetzesbestimmungen ({done}/{total})…",
        "it": "Ricerca delle disposizioni legali ({done}/{total})…",
        "en": "Looking up the statutory provisions ({done}/{total})…",
    },
    "progress.statutes.done": {
        "fr": "Dispositions légales retenues : {count}",
        "de": "Berücksichtigte Gesetzesbestimmungen: {count}",
        "it": "Disposizioni legali considerate: {count}",
        "en": "Statutory provisions retained: {count}",
    },
    "progress.case_law.start": {
        "fr": "Recherche de jurisprudence ({languages})…",
        "de": "Rechtsprechungssuche ({languages})…",
        "it": "Ricerca giurisprudenziale ({languages})…",
        "en": "Searching case law ({languages})…",
    },
    "progress.case_law.step": {
        "fr": "Recherche de jurisprudence ({languages}) : requête "
        "{done}/{total}…",
        "de": "Rechtsprechungssuche ({languages}): Abfrage {done}/{total}…",
        "it": "Ricerca giurisprudenziale ({languages}): interrogazione "
        "{done}/{total}…",
        "en": "Searching case law ({languages}): query {done}/{total}…",
    },
    "progress.case_law.done": {
        "fr": "Décisions trouvées : {considered} ; retenues pour lecture : "
        "{kept}",
        "de": "Gefundene Entscheide: {considered}; zur Lektüre ausgewählt: "
        "{kept}",
        "it": "Decisioni trovate: {considered}; selezionate per la lettura: "
        "{kept}",
        "en": "Decisions found: {considered}; selected for reading: {kept}",
    },
    "progress.reading.step": {
        "fr": "Lecture des décisions ({done}/{total})…",
        "de": "Lektüre der Entscheide ({done}/{total})…",
        "it": "Lettura delle decisioni ({done}/{total})…",
        "en": "Reading the decisions ({done}/{total})…",
    },
    "progress.after_reading.start": {
        "fr": "Recherche ciblée pour les questions encore sans décision "
        "({count})…",
        "de": "Gezielte Suche zu Rechtsfragen, zu denen noch ein Entscheid "
        "fehlt ({count})…",
        "it": "Ricerca mirata per le questioni ancora senza decisione "
        "({count})…",
        "en": "Targeted search for the issues still without a decision "
        "({count})…",
    },
    "progress.after_reading.step": {
        "fr": "Recherche ciblée : requête {done}/{total}…",
        "de": "Gezielte Suche: Abfrage {done}/{total}…",
        "it": "Ricerca mirata: interrogazione {done}/{total}…",
        "en": "Targeted search: query {done}/{total}…",
    },
    "progress.writing.start": {
        "fr": "Rédaction du mémo de recherche…",
        "de": "Das Recherche-Memo wird verfasst…",
        "it": "Redazione del memo di ricerca…",
        "en": "Writing the research memo…",
    },
    "progress.writing.done": {
        "fr": "Mémo rédigé",
        "de": "Memo verfasst",
        "it": "Memo redatto",
        "en": "Memo written",
    },
    "progress.verifying.start": {
        "fr": "Vérification des citations, des extraits et des montants…",
        "de": "Prüfung der Verweise, Zitate und Beträge…",
        "it": "Verifica dei riferimenti, degli estratti e degli importi…",
        "en": "Checking citations, quotations and amounts…",
    },
    "progress.verifying.done": {
        "fr": "Mémo de recherche terminé",
        "de": "Recherche-Memo fertiggestellt",
        "it": "Memo di ricerca completato",
        "en": "Research memo completed",
    },
    # Stage names (used in error messages) -------------------------------
    "stage.planning": {
        "fr": "analyse de la question",
        "de": "Analyse der Frage",
        "it": "analisi della domanda",
        "en": "planning",
    },
    "stage.statutes": {
        "fr": "dispositions légales",
        "de": "Gesetzesbestimmungen",
        "it": "disposizioni legali",
        "en": "statutes",
    },
    "stage.case_law": {
        "fr": "recherche de jurisprudence",
        "de": "Rechtsprechungssuche",
        "it": "ricerca giurisprudenziale",
        "en": "case-law search",
    },
    "stage.reading": {
        "fr": "lecture des décisions",
        "de": "Lektüre der Entscheide",
        "it": "lettura delle decisioni",
        "en": "reading",
    },
    "stage.writing": {
        "fr": "rédaction",
        "de": "Redaktion",
        "it": "redazione",
        "en": "writing",
    },
    "stage.verifying": {
        "fr": "vérification",
        "de": "Prüfung",
        "it": "verifica",
        "en": "verification",
    },
    # Errors -------------------------------------------------------------
    "error.empty_question": {
        "fr": "La question est vide.",
        "de": "Die Frage ist leer.",
        "it": "La domanda è vuota.",
        "en": "The question is empty.",
    },
    "error.llm": {
        "fr": "Le modèle de langage n'a pas répondu à l'étape « {stage} ». "
        "Réessayez dans quelques minutes.",
        "de": "Das Sprachmodell hat im Schritt «{stage}» nicht geantwortet. "
        "Versuchen Sie es in einigen Minuten erneut.",
        "it": "Il modello linguistico non ha risposto nella fase «{stage}». "
        "Riprovi tra qualche minuto.",
        "en": "The language model did not respond at the {stage} stage. "
        "Try again in a few minutes.",
    },
    "error.invalid_output": {
        "fr": "Le modèle de langage a rendu une réponse inexploitable à "
        "l'étape « {stage} », même après une nouvelle tentative.",
        "de": "Das Sprachmodell hat im Schritt «{stage}» auch nach einem "
        "zweiten Versuch eine unbrauchbare Antwort geliefert.",
        "it": "Il modello linguistico ha fornito una risposta inutilizzabile "
        "nella fase «{stage}», anche dopo un secondo tentativo.",
        "en": "The language model gave an unusable reply at the {stage} "
        "stage, even after a retry.",
    },
    "error.search": {
        "fr": "La recherche de jurisprudence est indisponible : aucune "
        "requête n'a abouti.",
        "de": "Die Rechtsprechungssuche ist nicht verfügbar: Keine Abfrage "
        "war erfolgreich.",
        "it": "La ricerca giurisprudenziale non è disponibile: nessuna "
        "interrogazione è riuscita.",
        "en": "The case-law search is unavailable: no query succeeded.",
    },
    "error.unexpected": {
        "fr": "Erreur inattendue à l'étape « {stage} ».",
        "de": "Unerwarteter Fehler im Schritt «{stage}».",
        "it": "Errore imprevisto nella fase «{stage}».",
        "en": "Unexpected error at the {stage} stage.",
    },
    # Warnings -----------------------------------------------------------
    "warn.citation_dropped": {
        "fr": "Renvoi [{id}] supprimé : il ne correspond à aucune source "
        "récupérée.",
        "de": "Verweis [{id}] entfernt: Er entspricht keiner gefundenen "
        "Quelle.",
        "it": "Rinvio [{id}] rimosso: non corrisponde ad alcuna fonte "
        "reperita.",
        "en": "Citation [{id}] removed: it matches no retrieved source.",
    },
    "warn.quote_dropped": {
        "fr": "Extrait attribué à {decision} introuvable dans le texte de la "
        "décision : supprimé.",
        "de": "Das {decision} zugeschriebene Zitat findet sich nicht im "
        "Text des Entscheids: entfernt.",
        "it": "Estratto attribuito a {decision} non reperito nel testo della "
        "decisione: rimosso.",
        "en": "Quotation attributed to {decision} not found in the "
        "decision's text: removed.",
    },
    "warn.amount_dropped": {
        "fr": "Montant {amount} attribué à {decision} introuvable dans le "
        "texte de la décision : supprimé.",
        "de": "Der {decision} zugeschriebene Betrag {amount} findet sich "
        "nicht im Text des Entscheids: entfernt.",
        "it": "Importo {amount} attribuito a {decision} non reperito nel "
        "testo della decisione: rimosso.",
        "en": "Amount {amount} attributed to {decision} not found in the "
        "decision's text: removed.",
    },
    "warn.read_in_part": {
        "fr": "{decision} dépasse ce que le modèle peut lire en une fois : "
        "lue par extraits (dispositif, passages sur la question, faits). "
        "Vérifier le reste avant de la citer.",
        "de": "{decision} übersteigt, was das Modell auf einmal lesen kann: "
        "in Auszügen gelesen (Dispositiv, Stellen zur Frage, Sachverhalt). "
        "Den Rest vor dem Zitieren prüfen.",
        "it": "{decision} supera quanto il modello può leggere in una volta: "
        "letta per estratti (dispositivo, passaggi sulla questione, fatti). "
        "Verificare il resto prima di citarla.",
        "en": "{decision} is longer than the model can read at once: read by "
        "excerpts (operative part, passages on the question, facts). Check "
        "the rest before citing it.",
    },
    "warn.amounts_capped": {
        "fr": "{decision} : {found} montants relevés, seuls {kept} sont "
        "repris (les montants alloués d'abord).",
        "de": "{decision}: {found} Beträge erfasst, nur {kept} werden "
        "übernommen (zugesprochene Beträge zuerst).",
        "it": "{decision}: {found} importi rilevati, ne sono ripresi solo "
        "{kept} (prima quelli accordati).",
        "en": "{decision}: {found} amounts found, only {kept} kept (awarded "
        "amounts first).",
    },
    "warn.days_dropped": {
        "fr": "Nombre de jours ({days}) indiqué pour le montant {amount} de "
        "{decision} introuvable dans le texte de la décision : non repris.",
        "de": "Die für den Betrag {amount} von {decision} angegebene Anzahl "
        "Tage ({days}) findet sich nicht im Text des Entscheids: nicht "
        "übernommen.",
        "it": "Numero di giorni ({days}) indicato per l'importo {amount} di "
        "{decision} non reperito nel testo della decisione: non ripreso.",
        "en": "Number of days ({days}) given for the amount {amount} of "
        "{decision} not found in the decision's text: not kept.",
    },
    # The case-law port's partial search failures ({courts}: one of the
    # "search.courts.*" names below).
    "warn.level_search_failed": {
        "fr": "La recherche n'a pas pu porter sur {courts} pour certaines "
        "requêtes : des décisions peuvent manquer.",
        "de": "Für einige Suchanfragen konnten {courts} nicht durchsucht "
        "werden: Entscheide daraus können fehlen.",
        "it": "Per alcune ricerche non è stato possibile consultare "
        "{courts}: possono mancare delle decisioni.",
        "en": "The {courts} could not be searched for some queries: "
        "decisions from them may be missing.",
    },
    "warn.level_search_partial": {
        "fr": "Certaines recherches portant sur {courts} n'ont donné que des "
        "résultats partiels : des décisions peuvent manquer.",
        "de": "Einige Suchanfragen für {courts} lieferten nur "
        "Teilergebnisse: Entscheide daraus können fehlen.",
        "it": "Alcune ricerche presso {courts} hanno dato risultati "
        "parziali: possono mancare delle decisioni.",
        "en": "Some searches of the {courts} returned partial results: "
        "decisions from them may be missing.",
    },
    "search.courts.federal": {
        "fr": "les tribunaux fédéraux",
        "de": "die eidgenössischen Gerichte",
        "it": "i tribunali federali",
        "en": "federal courts",
    },
    "search.courts.cantonal": {
        "fr": "les tribunaux cantonaux",
        "de": "die kantonalen Gerichte",
        "it": "i tribunali cantonali",
        "en": "cantonal courts",
    },
    "search.courts.international": {
        "fr": "les juridictions internationales",
        "de": "die internationalen Gerichte",
        "it": "le giurisdizioni internazionali",
        "en": "international courts",
    },
    "search.courts.administrative": {
        "fr": "les autorités administratives",
        "de": "die Verwaltungsbehörden",
        "it": "le autorità amministrative",
        "en": "administrative authorities",
    },
    "search.courts.arbitration": {
        "fr": "les tribunaux arbitraux",
        "de": "die Schiedsgerichte",
        "it": "i tribunali arbitrali",
        "en": "arbitral tribunals",
    },
    "warn.pinpoint_dropped": {
        "fr": "Renvoi « {pinpoint} » de {decision} introuvable dans le texte "
        "de la décision : supprimé.",
        "de": "Fundstelle «{pinpoint}» von {decision} nicht im Text des "
        "Entscheids gefunden: entfernt.",
        "it": "Rinvio «{pinpoint}» di {decision} non reperito nel testo "
        "della decisione: rimosso.",
        "en": 'Pinpoint "{pinpoint}" for {decision} not found in the '
        "decision's text: removed.",
    },
    "warn.pinpoint_moved": {
        "fr": "Renvoi « {pinpoint} » de {decision} corrigé en « {right} » : "
        "les montants cités y figurent, non au considérant indiqué.",
        "de": "Fundstelle «{pinpoint}» von {decision} auf «{right}» "
        "berichtigt: Die genannten Beträge stehen dort, nicht in der "
        "angegebenen Erwägung.",
        "it": "Rinvio «{pinpoint}» di {decision} corretto in «{right}»: gli "
        "importi citati vi figurano, non nel considerando indicato.",
        "en": 'Pinpoint "{pinpoint}" for {decision} corrected to "{right}": '
        "the amounts cited are there, not in the passage given.",
    },
    "warn.read_failed": {
        "fr": "Lecture automatique de {decision} impossible : seuls son "
        "résumé et ses métadonnées sont repris.",
        "de": "{decision} konnte nicht automatisch ausgewertet werden: Nur "
        "die Metadaten und die Zusammenfassung werden übernommen.",
        "it": "Lettura automatica di {decision} non riuscita: sono ripresi "
        "solo i metadati e il riassunto.",
        "en": "{decision} could not be read automatically: only its "
        "metadata and summary are included.",
    },
    "warn.search_failed": {
        "fr": "{failed} des {total} recherches de jurisprudence ont échoué "
        "et sont ignorées.",
        "de": "{failed} von {total} Rechtsprechungssuchen sind "
        "fehlgeschlagen und werden übergangen.",
        "it": "{failed} delle {total} ricerche giurisprudenziali non sono "
        "riuscite e sono ignorate.",
        "en": "{failed} of {total} case-law searches failed and were skipped.",
    },
    "warn.chooser_fallback": {
        "fr": "Le choix des décisions à lire par le modèle a échoué : les "
        "décisions lues sont celles du classement de la recherche.",
        "de": "Die Auswahl der zu lesenden Entscheide durch das Modell ist "
        "fehlgeschlagen: Gelesen wurden die Entscheide nach der Rangfolge "
        "der Suche.",
        "it": "La scelta delle decisioni da leggere da parte del modello non "
        "è riuscita: sono state lette le decisioni secondo la graduatoria "
        "della ricerca.",
        "en": "The model failed to choose the decisions to read: the "
        "decisions read are those the search ranked first.",
    },
    "warn.statutes_unavailable": {
        "fr": "La base légale n'a pas pu être entièrement consultée : "
        "certaines dispositions n'ont pas pu être vérifiées.",
        "de": "Die Gesetzesdatenbank konnte nicht vollständig abgefragt "
        "werden: Einzelne Bestimmungen konnten nicht überprüft werden.",
        "it": "Non è stato possibile consultare interamente la banca dati "
        "legislativa: alcune disposizioni non sono state verificate.",
        "en": "The statute database could not be fully consulted: some "
        "provisions could not be checked.",
    },
    "warn.statute_not_found": {
        "fr": "Disposition « {reference} » introuvable dans la base légale : "
        "elle n'est pas citée.",
        "de": "Bestimmung «{reference}» nicht in der Gesetzesdatenbank "
        "gefunden: Sie wird nicht zitiert.",
        "it": "Disposizione «{reference}» non reperita nella banca dati "
        "legislativa: non è citata.",
        "en": 'Provision "{reference}" not found in the statute database: '
        "it is not cited.",
    },
    "warn.reference_unparsed": {
        "fr": "Référence « {reference} » non reconnue : elle n'est pas citée.",
        "de": "Verweis «{reference}» nicht erkannt: Er wird nicht zitiert.",
        "it": "Riferimento «{reference}» non riconosciuto: non è citato.",
        "en": 'Reference "{reference}" not recognised: it is not cited.',
    },
    "warn.subdivision_not_found": {
        "fr": "« {reference} » : subdivision introuvable dans le texte de "
        "l'article ; le renvoi est ramené à « {label} ».",
        "de": "«{reference}»: Unterteilung im Artikeltext nicht gefunden; "
        "der Verweis lautet neu «{label}».",
        "it": "«{reference}»: suddivisione non reperita nel testo "
        "dell'articolo; il rinvio è ricondotto a «{label}».",
        "en": '"{reference}": subdivision not found in the article\'s '
        'text; the reference is reduced to "{label}".',
    },
    "warn.number_unsourced": {
        "fr": "« {value} » ne figure dans aucune source récupérée : calcul "
        "ou estimation à vérifier.",
        "de": "«{value}» ist in keiner gefundenen Quelle enthalten: "
        "Berechnung oder Schätzung überprüfen.",
        "it": "«{value}» non figura in alcuna fonte reperita: calcolo o "
        "stima da verificare.",
        "en": '"{value}" appears in no retrieved source: check the '
        "computation or estimate.",
    },
    "warn.rate_mismatch": {
        "fr": "Taux journalier à vérifier : {written} par jour est attribué "
        "à {decision}, qui a alloué {awarded} par jour (« {excerpt} »).",
        "de": "Tagesansatz überprüfen: {written} pro Tag wird {decision} "
        "zugeschrieben; dieser Entscheid hat jedoch {awarded} pro Tag "
        "zugesprochen («{excerpt}»).",
        "it": "Importo giornaliero da verificare: {written} al giorno è "
        "attribuito a {decision}, che ha riconosciuto {awarded} al giorno "
        "(«{excerpt}»).",
        "en": "Daily rate to check: {written} per day is attributed to "
        '{decision}, which awarded {awarded} per day ("{excerpt}").',
    },
    "warn.deadline_unsourced": {
        "fr": "Délai sans base légale citée (« {step} ») : à vérifier.",
        "de": "Frist ohne zitierte gesetzliche Grundlage («{step}»): zu "
        "überprüfen.",
        "it": "Termine senza base legale citata («{step}»): da verificare.",
        "en": 'Time limit with no cited legal basis ("{step}"): to be '
        "verified.",
    },
    "warn.issue_not_written": {
        "fr": "La question {id} n'a pas été traitée lors de la rédaction : "
        "elle figure sans analyse.",
        "de": "Die Frage {id} wurde beim Verfassen des Memos nicht behandelt: "
        "Sie erscheint ohne Analyse.",
        "it": "La questione {id} non è stata trattata nella redazione: "
        "figura senza analisi.",
        "en": "Issue {id} was not addressed when the memo was written: it "
        "is listed without analysis.",
    },
    "warn.citation_removed": {
        "fr": "Phrase supprimée : « {citation} » ne correspond à aucune "
        "source récupérée.",
        "de": "Satz entfernt: «{citation}» entspricht keiner gefundenen "
        "Quelle.",
        "it": "Frase rimossa: «{citation}» non corrisponde ad alcuna fonte "
        "reperita.",
        "en": 'Sentence removed: "{citation}" matches no retrieved source.',
    },
    "warn.plan_issues_folded": {
        "fr": "Les {total} questions juridiques proposées sont regroupées en "
        "{kept} : les dernières sont traitées dans la quatrième.",
        "de": "Die {total} vorgeschlagenen Rechtsfragen sind in {kept} "
        "zusammengefasst: die letzten werden in der vierten behandelt.",
        "it": "Le {total} questioni giuridiche proposte sono raggruppate in "
        "{kept}: le ultime sono trattate nella quarta.",
        "en": "The {total} legal issues proposed are grouped into {kept}: the "
        "last ones are dealt with in the fourth.",
    },
    "warn.plan_bases_truncated": {
        "fr": "Dispositions proposées limitées à {kept} par question ; non "
        "retenues : {cut}.",
        "de": "Vorgeschlagene Bestimmungen auf {kept} pro Frage beschränkt; "
        "nicht berücksichtigt: {cut}.",
        "it": "Disposizioni proposte limitate a {kept} per questione; non "
        "considerate: {cut}.",
        "en": "Proposed provisions limited to {kept} per issue; left out: "
        "{cut}.",
    },
    "warn.plan_queries_truncated": {
        "fr": "Une partie des requêtes de recherche proposées n'a pas été "
        "exécutée (nombre limité par langue).",
        "de": "Ein Teil der vorgeschlagenen Suchabfragen wurde nicht "
        "ausgeführt (Anzahl pro Sprache begrenzt).",
        "it": "Una parte delle interrogazioni proposte non è stata eseguita "
        "(numero limitato per lingua).",
        "en": "Some of the proposed search queries were not run (limited "
        "number per language).",
    },
    "warn.plan_scenarios_truncated": {
        "fr": "Analyse limitée aux {kept} premiers scénarios proposés.",
        "de": "Analyse auf die ersten {kept} vorgeschlagenen Szenarien "
        "beschränkt.",
        "it": "Analisi limitata ai primi {kept} scenari proposti.",
        "en": "Analysis limited to the first {kept} scenarios proposed.",
    },
    "warn.point_dropped": {
        "fr": "Règle de pratique attribuée à {decision} écartée : son extrait "
        "est introuvable dans le texte de la décision.",
        "de": "Praxisregel zu {decision} verworfen: Ihr Zitat findet sich "
        "nicht im Text des Entscheids.",
        "it": "Regola di prassi attribuita a {decision} scartata: il suo "
        "estratto non si trova nel testo della decisione.",
        "en": "Rule of practice attributed to {decision} dropped: its quote "
        "is not in the decision's text.",
    },
    "warn.unsupported_removed": {
        "fr": "Phrase supprimée : elle ne renvoyait qu'à des sources "
        "inexistantes — « {excerpt} ».",
        "de": "Satz entfernt: Er verwies nur auf nicht existierende Quellen "
        "— «{excerpt}».",
        "it": "Frase rimossa: rinviava solo a fonti inesistenti — "
        "«{excerpt}».",
        "en": "Sentence removed: it cited only non-existent sources — "
        '"{excerpt}".',
    },
    "warn.citation_corrected": {
        "fr": "Référence corrigée : « {citation} » devient « {right} », la "
        "décision des sources qui porte ce numéro.",
        "de": "Verweis berichtigt: «{citation}» wird zu «{right}», dem "
        "Entscheid der Quellen mit dieser Nummer.",
        "it": "Riferimento corretto: «{citation}» diventa «{right}», la "
        "decisione delle fonti con questo numero.",
        "en": 'Reference corrected: "{citation}" becomes "{right}", the '
        "decision in the sources with this number.",
    },
    "warn.marker_corrected": {
        "fr": "Renvoi corrigé : « {citation} » correspond à [{right}], non à "
        "[{wrong}].",
        "de": "Verweis berichtigt: «{citation}» entspricht [{right}], nicht "
        "[{wrong}].",
        "it": "Rinvio corretto: «{citation}» corrisponde a [{right}], non a "
        "[{wrong}].",
        "en": 'Citation corrected: "{citation}" is [{right}], not [{wrong}].',
    },
    "warn.quotation_removed": {
        "fr": "Phrase supprimée : le passage cité « {excerpt} » est "
        "introuvable dans les sources citées.",
        "de": "Satz entfernt: Die zitierte Passage «{excerpt}» findet sich "
        "nicht in den angeführten Quellen.",
        "it": "Frase rimossa: il passaggio citato «{excerpt}» non si trova "
        "nelle fonti citate.",
        "en": 'Sentence removed: the quoted passage "{excerpt}" is not in '
        "the cited sources.",
    },
    "warn.case_law_from_memory": {
        "fr": "Phrase supprimée faute de décision récupérée pour l'appuyer : "
        "« {excerpt} ».",
        "de": "Satz entfernt, da kein gefundener Entscheid ihn stützt: "
        "«{excerpt}».",
        "it": "Frase rimossa perché nessuna decisione reperita la sostiene: "
        "«{excerpt}».",
        "en": "Sentence removed because no retrieved decision supports it: "
        '"{excerpt}".',
    },
    "warn.practice_relabelled": {
        "fr": "Le mémo qualifiait de jurisprudence des décisions qui "
        "n'émanent pas d'un tribunal (autorités administratives, tribunaux "
        "arbitraux privés) : terme corrigé {count} fois.",
        "de": "Das Memo bezeichnete Entscheide, die nicht von einem Gericht "
        "stammen (Verwaltungsbehörden, private Schiedsgerichte), als "
        "Rechtsprechung: Begriff {count}-mal berichtigt.",
        "it": "Il memo qualificava come giurisprudenza decisioni che non "
        "provengono da un tribunale (autorità amministrative, tribunali "
        "arbitrali privati): termine corretto {count} volte.",
        "en": "The memo called decisions that no court took (administrative "
        "authorities, private arbitral tribunals) case law: term corrected "
        "{count} times.",
    },
    "warn.links_removed": {
        "fr": "Liens externes retirés du texte rédigé : {count}.",
        "de": "Aus dem Text entfernte externe Links: {count}.",
        "it": "Link esterni rimossi dal testo: {count}.",
        "en": "External links removed from the text: {count}.",
    },
    "deadline.to_verify": {
        "fr": "(à vérifier)",
        "de": "(zu überprüfen)",
        "it": "(da verificare)",
        "en": "(to be verified)",
    },
    "warn.deadline_figure": {
        "fr": "Délai à vérifier : la durée indiquée ne figure pas dans la "
        "disposition citée ({ids}) — « {excerpt} ».",
        "de": "Frist überprüfen: Die angegebene Dauer steht nicht in der "
        "zitierten Bestimmung ({ids}) — «{excerpt}».",
        "it": "Termine da verificare: la durata indicata non figura nella "
        "disposizione citata ({ids}) — «{excerpt}».",
        "en": "Time limit to check: the duration given is not in the cited "
        'provision ({ids}) — "{excerpt}".',
    },
    "warn.reference_partial": {
        "fr": "Référence « {reference} » reconnue en partie seulement : le "
        "reste n'est pas cité.",
        "de": "Verweis «{reference}» nur teilweise erkannt: Der Rest wird "
        "nicht zitiert.",
        "it": "Riferimento «{reference}» riconosciuto solo in parte: il resto "
        "non è citato.",
        "en": 'Reference "{reference}" only partly recognised: the rest is '
        "not cited.",
    },
    "warn.statutes_truncated": {
        "fr": "Dispositions légales limitées aux {kept} plus pertinentes sur "
        "{total} trouvées ; non retenues : {cut}.",
        "de": "Gesetzesbestimmungen auf die {kept} einschlägigsten von "
        "{total} gefundenen beschränkt; nicht berücksichtigt: {cut}.",
        "it": "Disposizioni legali limitate alle {kept} più pertinenti su "
        "{total} trovate; non considerate: {cut}.",
        "en": "Statutory provisions limited to the {kept} most relevant of "
        "{total} found; left out: {cut}.",
    },
    "warn.searches_truncated": {
        "fr": "Recherches de jurisprudence limitées à {kept} sur {total} "
        "requêtes prévues.",
        "de": "Rechtsprechungssuche auf {kept} von {total} geplanten Abfragen "
        "beschränkt.",
        "it": "Ricerca giurisprudenziale limitata a {kept} su {total} "
        "interrogazioni previste.",
        "en": "Case-law search limited to {kept} of {total} planned queries.",
    },
    # Statements the engine inserts --------------------------------------
    "statement.no_decision_issue": {
        "fr": "Aucune décision pertinente n'a été trouvée dans les sources "
        "consultées pour cette question.",
        "de": "Zu dieser Frage wurde in den durchsuchten Quellen kein "
        "einschlägiger Entscheid gefunden.",
        "it": "Nelle fonti consultate non è stata trovata alcuna decisione "
        "pertinente per questa questione.",
        "en": "No relevant decision was found in the sources searched for "
        "this issue.",
    },
    "statement.decisions_not_read": {
        "fr": "Des décisions portant sur cette question ont été trouvées, "
        "mais aucune n'a pu être analysée dans cette recherche ; aucune "
        "n'est citée ici.",
        "de": "Zu dieser Frage wurden Entscheide gefunden, aber keiner konnte "
        "in dieser Recherche ausgewertet werden; keiner wird hier zitiert.",
        "it": "Sono state trovate decisioni su questa questione, ma non è "
        "stato possibile analizzarne nessuna in questa ricerca; nessuna è "
        "citata qui.",
        "en": "Decisions on this issue were found, but none could be "
        "analysed in this research; none is cited here.",
    },
    "statement.no_decision_memo": {
        "fr": "Aucune décision pertinente n'a été trouvée dans les sources "
        "consultées ; ce qui suit repose uniquement sur les dispositions "
        "légales citées.",
        "de": "In den durchsuchten Quellen wurde kein einschlägiger "
        "Entscheid gefunden; das Folgende stützt sich ausschliesslich auf "
        "die zitierten Gesetzesbestimmungen.",
        "it": "Nelle fonti consultate non è stata trovata alcuna decisione "
        "pertinente; quanto segue si fonda unicamente sulle disposizioni "
        "legali citate.",
        "en": "No relevant decision was found in the sources searched; what "
        "follows rests solely on the statutory provisions cited.",
    },
    "statement.no_sources": {
        "fr": "Aucune décision ni disposition légale pertinente n'a été "
        "trouvée dans les sources consultées ; la question ne peut pas être "
        "tranchée sur cette base.",
        "de": "In den durchsuchten Quellen wurden weder einschlägige "
        "Entscheide noch Gesetzesbestimmungen gefunden; die Frage kann auf "
        "dieser Grundlage nicht beantwortet werden.",
        "it": "Nelle fonti consultate non sono state trovate né decisioni "
        "né disposizioni legali pertinenti; la questione non può essere "
        "risolta su questa base.",
        "en": "Neither a relevant decision nor a relevant statutory "
        "provision was found in the sources searched; the question cannot "
        "be answered on this basis.",
    },
    "statement.issue_not_analysed": {
        "fr": "Cette question n'a pas pu être analysée automatiquement ; à "
        "examiner directement dans les sources listées.",
        "de": "Diese Frage konnte nicht automatisch analysiert werden; sie "
        "ist direkt anhand der aufgeführten Quellen zu prüfen.",
        "it": "Non è stato possibile analizzare automaticamente questa "
        "questione; da esaminare direttamente nelle fonti elencate.",
        "en": "This issue could not be analysed automatically; examine it "
        "directly in the sources listed.",
    },
    "gap.cantonal_law": {
        "fr": "Aucune disposition de droit cantonal (lois, règlements, "
        "tarifs) n'a été retenue pour cette question : à vérifier "
        "séparément.",
        "de": "Für diese Frage wurde keine Bestimmung des kantonalen Rechts "
        "(Gesetze, Verordnungen, Tarife) berücksichtigt: separat zu prüfen.",
        "it": "Per questa domanda non è stata considerata alcuna "
        "disposizione di diritto cantonale (leggi, regolamenti, tariffe): "
        "da verificare separatamente.",
        "en": "No provision of cantonal law (statutes, regulations, tariffs) "
        "was used for this question: check it separately.",
    },
    # No quotation marks around the question: the verifier would take it
    # for a quotation of a source.
    "gap.no_decision": {
        "fr": "Aucune décision pertinente trouvée sur cette question : "
        "{question}.",
        "de": "Kein einschlägiger Entscheid gefunden zu dieser Frage: "
        "{question}.",
        "it": "Nessuna decisione pertinente trovata su questa questione: "
        "{question}.",
        "en": "No relevant decision found on this question: {question}.",
    },
    "gap.not_read": {
        "fr": "Des décisions ont été trouvées mais n'ont pas pu être "
        "analysées sur cette question : {question}.",
        "de": "Zu dieser Frage wurden Entscheide gefunden, aber nicht "
        "ausgewertet: {question}.",
        "it": "Su questa questione sono state trovate decisioni non "
        "analizzate: {question}.",
        "en": "Decisions were found but could not be analysed on this "
        "question: {question}.",
    },
    "gap.no_forum_practice": {
        "fr": "Aucune décision des tribunaux du for ({canton}) n'a été "
        "analysée : leur pratique reste à vérifier.",
        "de": "Kein Entscheid der Gerichte am Gerichtsstand ({canton}) wurde "
        "ausgewertet: Ihre Praxis ist noch zu prüfen.",
        "it": "Nessuna decisione dei tribunali del foro ({canton}) è stata "
        "analizzata: la loro prassi resta da verificare.",
        "en": "No decision of the courts of the forum ({canton}) was "
        "analysed: their practice remains to be checked.",
    },
    "confidence.no_forum_practice": {
        "fr": "La pratique des tribunaux du for ({canton}) n'a pas été "
        "trouvée.",
        "de": "Die Praxis der Gerichte am Gerichtsstand ({canton}) wurde "
        "nicht gefunden.",
        "it": "La prassi dei tribunali del foro ({canton}) non è stata "
        "trovata.",
        "en": "The practice of the courts of the forum ({canton}) was not "
        "found.",
    },
    "confidence.issues": {
        "fr": "Questions appuyées par une décision directement pertinente : "
        "{direct} sur {total}.",
        "de": "Durch einen unmittelbar einschlägigen Entscheid gestützte "
        "Fragen: {direct} von {total}.",
        "it": "Questioni sostenute da una decisione direttamente pertinente: "
        "{direct} su {total}.",
        "en": "Issues supported by a directly relevant decision: {direct} of "
        "{total}.",
    },
    "confidence.forum_practice": {
        "fr": "Décisions lues des tribunaux du for ({canton}) : {count}, la "
        "plus récente de {year}.",
        "de": "Gelesene Entscheide der Gerichte am Gerichtsstand ({canton}): "
        "{count}, der jüngste von {year}.",
        "it": "Decisioni lette dei tribunali del foro ({canton}): {count}, la "
        "più recente del {year}.",
        "en": "Decisions read of the courts of the forum ({canton}): {count}, "
        "the latest of {year}.",
    },
    "confidence.old_practice": {
        "fr": "La décision citée la plus récente date de {year} : vérifier la "
        "pratique actuelle.",
        "de": "Der jüngste zitierte Entscheid stammt von {year}: Die aktuelle "
        "Praxis ist zu prüfen.",
        "it": "La decisione citata più recente è del {year}: verificare la "
        "prassi attuale.",
        "en": "The latest decision cited dates from {year}: check the current "
        "practice.",
    },
    "confidence.to_consolidate": {
        "fr": "À consolider : {issues}.",
        "de": "Zu vertiefen: {issues}.",
        "it": "Da approfondire: {issues}.",
        "en": "To consolidate: {issues}.",
    },
    "confidence.no_decision": {
        "fr": "Aucune décision n'a été retenue : l'analyse repose sur les "
        "seules dispositions légales.",
        "de": "Kein Entscheid wurde berücksichtigt: Die Analyse stützt sich "
        "allein auf die gesetzlichen Bestimmungen.",
        "it": "Nessuna decisione è stata considerata: l'analisi si fonda "
        "sulle sole disposizioni di legge.",
        "en": "No decision was retained: the analysis rests on the statutes "
        "alone.",
    },
    "step.trigger_unknown": {
        "fr": "point de départ à confirmer",
        "de": "Fristbeginn zu bestätigen",
        "it": "decorrenza da confermare",
        "en": "starting point to be confirmed",
    },
    "calculation.placeholder": {
        "fr": "[montant à chiffrer]",
        "de": "[Betrag zu beziffern]",
        "it": "[importo da quantificare]",
        "en": "[amount to be quantified]",
    },
    "calculation.undetermined": {
        "fr": "Montant non déterminé : {reason}.",
        "de": "Betrag nicht bestimmt: {reason}.",
        "it": "Importo non determinato: {reason}.",
        "en": "Amount not determined: {reason}.",
    },
    "calculation.no_rate": {
        "fr": "le taux retenu ne figure dans aucun extrait vérifié des "
        "décisions ni dans les dispositions citées",
        "de": "Der angenommene Ansatz steht in keinem überprüften Auszug der "
        "zitierten Entscheide oder Bestimmungen",
        "it": "l'importo giornaliero adottato non figura in alcun estratto "
        "verificato delle decisioni o delle disposizioni citate",
        "en": "the rate used is in no verified excerpt of the cited "
        "decisions or provisions",
    },
    "calculation.no_days": {
        "fr": "la durée retenue ne correspond à aucune durée indiquée dans "
        "la question ni fixée pour ce cas par une disposition citée",
        "de": "Die angenommene Dauer entspricht keiner Dauer aus der Frage "
        "und keiner, die eine zitierte Bestimmung für diesen Fall festlegt",
        "it": "la durata adottata non corrisponde ad alcuna durata indicata "
        "nella domanda né fissata per questo caso da una disposizione citata",
        "en": "the duration used matches no duration given in the question "
        "or set for this case by a cited provision",
    },
    "calculation.missing_base_more": {
        "fr": "S'y ajoutent, à chiffrer une fois connu le montant de base "
        "({base}) :",
        "de": "Hinzu kommen, zu beziffern, sobald der Grundbetrag ({base}) "
        "bekannt ist:",
        "it": "Vi si aggiungono, da quantificare una volta noto l'importo di "
        "base ({base}):",
        "en": "To be added, once the base amount ({base}) is known:",
    },
    "calculation.incomplete": {
        "fr": "le calcul n'indique pas la durée et le taux qui le fondent",
        "de": "Die Berechnung nennt nicht die Dauer und den Ansatz, auf "
        "denen sie beruht",
        "it": "il calcolo non indica la durata e l'importo giornaliero su cui "
        "si fonda",
        "en": "the computation does not give the duration and the rate it "
        "rests on",
    },
    "calculation.lines_cut": {
        "fr": "le calcul compte plus de {count} postes : leur total n'est pas "
        "vérifié",
        "de": "Die Berechnung umfasst mehr als {count} Posten: Ihre Summe ist "
        "nicht geprüft",
        "it": "il calcolo comprende più di {count} voci: il loro totale non è "
        "verificato",
        "en": "the computation has more than {count} heads: their total is not "
        "verified",
    },
    "calculation.missing_base": {
        "fr": "la question ne donne pas le montant de base ({base}) sur "
        "lequel il se calcule",
        "de": "Die Frage nennt den Grundbetrag ({base}) nicht, auf dem die "
        "Berechnung beruht",
        "it": "la domanda non indica l'importo di base ({base}) su cui si "
        "fonda il calcolo",
        "en": "the question does not give the base amount ({base}) it is "
        "computed on",
    },
    "calculation.no_multiple": {
        "fr": "le multiple retenu ne correspond à aucun multiple alloué par "
        "une décision citée ni à une durée de la question ou d'une "
        "disposition citée",
        "de": "Das angenommene Vielfache entspricht keinem von einem "
        "zitierten Entscheid zugesprochenen Vielfachen und keiner Dauer aus "
        "der Frage oder einer zitierten Bestimmung",
        "it": "il multiplo adottato non corrisponde ad alcun multiplo "
        "accordato da una decisione citata né a una durata della domanda o "
        "di una disposizione citata",
        "en": "the multiple used matches no multiple a cited decision "
        "awarded, nor a duration of the question or of a cited provision",
    },
    "calculation.multiple_line": {
        "fr": "{label} : {quantity} {unit} de {base}{markers}.",
        "de": "{label}: {quantity} {unit} {base}{markers}.",
        "it": "{label}: {quantity} {unit} di {base}{markers}.",
        "en": "{label}: {quantity} {unit} of {base}{markers}.",
    },
    "calculation.practice": {
        "fr": "Les décisions lues sur la même base ont alloué {quantity} "
        "{unit} de {base}{median} ({count} décisions : {markers})",
        "de": "In den gelesenen Entscheiden auf derselben Grundlage wurden "
        "{quantity} {unit} {base} zugesprochen{median} ({count} Entscheide: "
        "{markers})",
        "it": "Nelle decisioni lette sulla stessa base sono stati accordati "
        "{quantity} {unit} di {base}{median} ({count} decisioni: {markers})",
        "en": "In the decisions read on the same basis, {quantity} {unit} of "
        "{base} awarded{median} ({count} decisions: {markers})",
    },
    "calculation.practice_median": {
        "fr": ", médiane {median}",
        "de": ", Median {median}",
        "it": ", mediana {median}",
        "en": ", median {median}",
    },
    "calculation.practice_forum": {
        "fr": " ; devant les tribunaux du canton ({canton}) : {quantity} "
        "{unit} {markers}",
        "de": "; vor den Gerichten des Kantons ({canton}): {quantity} {unit} "
        "{markers}",
        "it": "; davanti ai tribunali del Cantone ({canton}): {quantity} "
        "{unit} {markers}",
        "en": "; before the canton's courts ({canton}): {quantity} {unit} "
        "{markers}",
    },
    "calculation.multiple_range": {
        "fr": "{low} à {high}",
        "de": "{low} bis {high}",
        "it": "da {low} a {high}",
        "en": "{low} to {high}",
    },
    "calculation.multiple_ceiling": {
        "fr": "au plus {high}",
        "de": "höchstens {high}",
        "it": "al massimo {high}",
        "en": "at most {high}",
    },
    "calculation.base_theme": {
        "fr": "Chiffrage",
        "de": "Bezifferung",
        "it": "Quantificazione",
        "en": "Quantum",
    },
    "calculation.base_question": {
        "fr": "Montant de base du calcul : {base} ?",
        "de": "Grundbetrag der Berechnung: {base}?",
        "it": "Importo di base del calcolo: {base}?",
        "en": "Base amount of the calculation: {base}?",
    },
    "warn.calculation_multiple_capped": {
        "fr": "Le multiple de {base} est ramené à {cap} {unit}, le maximum "
        "qu'écrit la disposition citée.",
        "de": "Das Vielfache ({base}) wird auf {cap} {unit} gesenkt, das "
        "Höchstmass der zitierten Bestimmung.",
        "it": "Il multiplo di {base} è ridotto a {cap} {unit}, il massimo "
        "previsto dalla disposizione citata.",
        "en": "The multiple of {base} is lowered to {cap} {unit}, the "
        "maximum the cited provision writes.",
    },
    "figure.undetermined": {
        "fr": "(montant non déterminé)",
        "de": "(Betrag nicht bestimmt)",
        "it": "(importo non determinato)",
        "en": "(amount not determined)",
    },
    "warn.calculation_undetermined": {
        "fr": "Chiffrage non déterminé : {reason}.",
        "de": "Bezifferung nicht bestimmt: {reason}.",
        "it": "Quantificazione non determinata: {reason}.",
        "en": "Amount not determined: {reason}.",
    },
    "warn.calculation_figure_kept": {
        "fr": "Montant {figure} laissé tel qu'écrit, non confirmé par le "
        "calcul.",
        "de": "Betrag {figure} unverändert gelassen, von der Berechnung "
        "nicht bestätigt.",
        "it": "Importo {figure} lasciato invariato, non confermato dal "
        "calcolo.",
        "en": "Amount {figure} left as written, not confirmed by the "
        "calculation.",
    },
    "warn.calculation_figure_is_award": {
        "fr": "{figure} est à la fois le chiffre écrit pour le client et une "
        "somme allouée ou réclamée dans une décision citée : il est corrigé "
        "là où il est celui du client, laissé là où il parle de la décision ; "
        "vérifier que chaque mention vise le bon cas.",
        "de": "{figure} ist zugleich die für die Klientschaft berechnete Zahl "
        "und ein in einem zitierten Entscheid zugesprochener oder geforderter "
        "Betrag: korrigiert, wo es um die Klientschaft geht, belassen, wo vom "
        "Entscheid die Rede ist; zu prüfen ist, ob jede Erwähnung den "
        "richtigen Fall betrifft.",
        "it": "{figure} è sia la cifra scritta per il cliente sia un importo "
        "accordato o chiesto in una decisione citata: corretto dove è quella "
        "del cliente, lasciato dove si parla della decisione; verificare che "
        "ogni menzione riguardi il caso giusto.",
        "en": "{figure} is both the figure written for the client and a sum "
        "awarded or claimed in a cited decision: corrected where it is the "
        "client's, left where the decision is discussed; check that each "
        "mention concerns the right case.",
    },
    "warn.calculation_recomputed": {
        "fr": "Chiffrage recalculé par le moteur : {result}.",
        "de": "Bezifferung von der Software neu berechnet: {result}.",
        "it": "Quantificazione ricalcolata dal motore: {result}.",
        "en": "Amount recomputed by the engine: {result}.",
    },
    "warn.calculation_rate_recited": {
        "fr": "Le taux de {rate} n'est pas écrit dans la source citée pour "
        "lui ; il est rattaché aux sources citées qui l'écrivent : "
        "{sources}.",
        "de": "Der Ansatz von {rate} steht nicht in der dafür zitierten "
        "Quelle; er wird den zitierten Quellen zugeordnet, in denen er "
        "steht: {sources}.",
        "it": "L'importo giornaliero di {rate} non figura nella fonte citata "
        "a suo sostegno; è ricondotto alle fonti citate che lo riportano: "
        "{sources}.",
        "en": "The rate of {rate} is not written in the source cited for "
        "it; it is cited to the cited sources that write it: {sources}.",
    },
    "warn.calculation_range_comparable": {
        "fr": "Le taux de {rate} par jour devient le haut d'une fourchette : "
        "pour des durées comparables, la jurisprudence lue retient {low} par "
        "jour ({sources}).",
        "de": "Der Tagesansatz von {rate} wird zum oberen Ende einer Spanne: "
        "Für eine vergleichbare Dauer geht die gelesene Rechtsprechung von "
        "{low} pro Tag aus ({sources}).",
        "it": "L'importo di {rate} al giorno diventa il limite superiore di "
        "un intervallo: per durate comparabili, la giurisprudenza letta "
        "applica {low} al giorno ({sources}).",
        "en": "The rate of {rate} per day becomes the top of a range: for "
        "comparable durations, the case law read applies {low} per day "
        "({sources}).",
    },
    "warn.calculation_range_base": {
        "fr": "Le taux de {rate} par jour devient le haut d'une fourchette "
        "dont le bas est le taux de base de {low} par jour que posent "
        "{sources}, non un montant alloué : ces décisions ont alloué "
        "{awarded}.",
        "de": "Der Tagesansatz von {rate} wird zum oberen Ende einer Spanne, "
        "deren unteres Ende der Basisansatz von {low} pro Tag ist, den "
        "{sources} nennen, kein zugesprochener Betrag: Diese Entscheide "
        "sprachen {awarded} zu.",
        "it": "L'importo di {rate} al giorno diventa il limite superiore di "
        "un intervallo il cui limite inferiore è l'importo di base di {low} "
        "al giorno indicato da {sources}, non un importo accordato: queste "
        "decisioni hanno accordato {awarded}.",
        "en": "The rate of {rate} per day becomes the top of a range whose "
        "low end is the base rate of {low} per day {sources} state, not an "
        "amount awarded: these decisions awarded {awarded}.",
    },
    "warn.calculation_base_reserved": {
        "fr": "Bas de la fourchette sous réserve : selon la jurisprudence "
        "plus récente ({sources}), un taux de {rate} par jour a été jugé "
        "contraire au droit.",
        "de": "Unteres Ende der Spanne unter Vorbehalt: Gemäss der jüngeren "
        "Rechtsprechung ({sources}) wurde ein Ansatz von {rate} pro Tag als "
        "rechtswidrig beurteilt.",
        "it": "Limite inferiore dell'intervallo con riserva: secondo la "
        "giurisprudenza più recente ({sources}), un importo di {rate} al "
        "giorno è stato giudicato contrario al diritto.",
        "en": "Low end of the range subject to a reservation: according to "
        "the more recent case law ({sources}), a rate of {rate} per day was "
        "held contrary to the law.",
    },
    "warn.calculation_range_lowered": {
        "fr": "Le taux bas de {given} par jour devient {low} : pour des "
        "durées comparables, la jurisprudence lue retient {low} par jour "
        "({sources}).",
        "de": "Der untere Tagesansatz von {given} wird zu {low}: Für eine "
        "vergleichbare Dauer geht die gelesene Rechtsprechung von {low} pro "
        "Tag aus ({sources}).",
        "it": "L'importo inferiore di {given} al giorno diventa {low}: per "
        "durate comparabili, la giurisprudenza letta applica {low} al giorno "
        "({sources}).",
        "en": "The low rate of {given} per day becomes {low}: for comparable "
        "durations, the case law read applies {low} per day ({sources}).",
    },
    "warn.calculation_rate_replaced": {
        "fr": "Le taux de {rate} ne figure dans aucune source vérifiée : le "
        "chiffrage retient le taux de {reference} par jour que retiennent "
        "{sources}.",
        "de": "Der Ansatz von {rate} steht in keiner überprüften Quelle: Die "
        "Bezifferung beruht auf dem Tagesansatz von {reference}, den "
        "{sources} anwenden.",
        "it": "L'importo giornaliero di {rate} non figura in alcuna fonte "
        "verificata: la quantificazione si basa sull'importo giornaliero di "
        "{reference} applicato da {sources}.",
        "en": "The rate of {rate} is in no verified source: the amount rests "
        "on the daily rate of {reference} that {sources} apply.",
    },
    "risk.mitigation": {
        "fr": "Pour y parer :",
        "de": "Gegenmassnahme:",
        "it": "Per ovviare:",
        "en": "Mitigation:",
    },
    "calculation.range_note_base": {
        "fr": "Des décisions lues partent de {rate} par "
        "jour {markers}, puis adaptent ce taux de base aux circonstances du "
        "cas ({awarded}) : pris comme hypothèse basse, il donne une "
        "fourchette de {result}. Les deux bornes sont des hypothèses de "
        "calcul, non une prévision de l'indemnité.",
        "de": "Gelesene Entscheide gehen von {rate} pro "
        "Tag aus {markers} und passen diesen Basisansatz den Umständen des "
        "Falls an ({awarded}): Als untere Annahme ergibt er eine Spanne von "
        "{result}. Beide Enden sind Rechenannahmen, keine Prognose der "
        "Entschädigung.",
        "it": "Alcune decisioni lette partono da {rate} al giorno {markers}, "
        "poi adattano questo importo giornaliero di base alle circostanze del "
        "caso ({awarded}): preso come ipotesi inferiore, dà un intervallo di "
        "{result}. Entrambi i limiti sono ipotesi di calcolo, non una "
        "previsione dell'indennità.",
        "en": "Some decisions read start from {rate} per day "
        "{markers}, then adapt this base rate to the circumstances of the "
        "case ({awarded}): taken as the low assumption, it gives a range of "
        "{result}. Both ends are working assumptions, not a forecast of the "
        "award.",
    },
    # The last sentence of the note above, which cites nothing: the engine's
    # own statement, never listed as an unsupported one.
    "calculation.range_note_bounds": {
        "fr": "Les deux bornes sont des hypothèses de calcul, non une "
        "prévision de l'indemnité.",
        "de": "Beide Enden sind Rechenannahmen, keine Prognose der "
        "Entschädigung.",
        "it": "Entrambi i limiti sono ipotesi di calcolo, non una previsione "
        "dell'indennità.",
        "en": "Both ends are working assumptions, not a forecast of the "
        "award.",
    },
    "calculation.range_note_base_rate": {
        "fr": "Des décisions lues partent de {rate} par "
        "jour {markers}, puis adaptent ce taux de base aux circonstances du "
        "cas ({awarded}).",
        "de": "Gelesene Entscheide gehen von {rate} pro "
        "Tag aus {markers} und passen diesen Basisansatz den Umständen des "
        "Falls an ({awarded}).",
        "it": "Alcune decisioni lette partono da {rate} al giorno {markers}, "
        "poi adattano questo importo giornaliero di base alle circostanze del "
        "caso ({awarded}).",
        "en": "Some decisions read start from {rate} per day "
        "{markers}, then adapt this base rate to the circumstances of the "
        "case ({awarded}).",
    },
    "calculation.base_reserved": {
        "fr": "Réserve : la jurisprudence lue plus récente {markers} rapporte "
        "qu'un taux de {rate} par jour ainsi fixé a été jugé contraire au "
        "droit ; le bas de la fourchette est une hypothèse prudente, non la "
        "règle.",
        "de": "Vorbehalt: Die jüngere gelesene Rechtsprechung {markers} "
        "berichtet, dass ein so festgesetzter Ansatz von {rate} pro Tag als "
        "rechtswidrig beurteilt wurde; das untere Ende der Spanne ist eine "
        "vorsichtige Annahme, nicht die Regel.",
        "it": "Riserva: la giurisprudenza letta più recente {markers} "
        "riferisce che un importo di {rate} al giorno così fissato è stato "
        "giudicato contrario al diritto; il limite inferiore dell'intervallo "
        "è un'ipotesi prudente, non la regola.",
        "en": "Reservation: the more recent case law read {markers} reports "
        "that a rate of {rate} per day so fixed was held contrary to the law; "
        "the low end of the range is a cautious assumption, not the rule.",
    },
    "calculation.base_rate": {
        "fr": "taux de base",
        "de": "Basisansatz",
        "it": "importo giornaliero di base",
        "en": "base rate",
    },
    "calculation.range_note": {
        "fr": "Pour des durées comparables, la jurisprudence lue retient "
        "{rate} par jour {markers} : le montant se situe ainsi dans une "
        "fourchette de {result}.",
        "de": "Für eine vergleichbare Dauer geht die gelesene Rechtsprechung "
        "von {rate} pro Tag aus {markers}: Der Betrag liegt damit in einer "
        "Spanne von {result}.",
        "it": "Per durate comparabili, la giurisprudenza letta applica {rate} "
        "al giorno {markers}: l'importo si colloca quindi in un intervallo di "
        "{result}.",
        "en": "For comparable durations, the case law read applies {rate} "
        "per day {markers}: the amount thus lies in a range of {result}.",
    },
    "calculation.range_note_rate": {
        "fr": "Pour des durées comparables, la jurisprudence lue retient "
        "{rate} par jour {markers}.",
        "de": "Für eine vergleichbare Dauer geht die gelesene Rechtsprechung "
        "von {rate} pro Tag aus {markers}.",
        "it": "Per durate comparabili, la giurisprudenza letta applica "
        "{rate} al giorno {markers}.",
        "en": "For comparable durations, the case law read applies {rate} "
        "per day {markers}.",
    },
    "warn.established_dropped": {
        "fr": "Fait présenté comme établi mais absent de la question, "
        "retiré : « {fact} ».",
        "de": "Als feststehend dargestellte, in der Fragestellung nicht "
        "enthaltene Tatsache entfernt: «{fact}».",
        "it": "Fatto presentato come accertato ma assente dalla domanda, "
        "rimosso: «{fact}».",
        "en": "Fact given as established but not in the question, "
        'removed: "{fact}".',
    },
    "calculation.unreduced": {
        "fr": "{result} avant réduction",
        "de": "{result} vor Kürzung",
        "it": "{result} prima della riduzione",
        "en": "{result} before reduction",
    },
    "calculation.ceiling_note": {
        "fr": "{result} avant réduction : lorsque la durée atteint plusieurs "
        "mois, la jurisprudence lue réduit en règle générale le taux de "
        "{rate} par jour {markers}.",
        "de": "{result} vor Kürzung: Bei einer Dauer von mehreren Monaten "
        "setzt die gelesene Rechtsprechung den Ansatz von {rate} pro Tag in "
        "der Regel herab {markers}.",
        "it": "{result} prima della riduzione: quando la durata raggiunge "
        "diversi mesi, la giurisprudenza letta riduce di regola l'importo di "
        "{rate} al giorno {markers}.",
        "en": "{result} before reduction: when the duration reaches several "
        "months, the case law read as a rule reduces the rate of {rate} per "
        "day {markers}.",
    },
    "calculation.ceiling_note_line": {
        "fr": "{result} avant réduction pour « {label} » : lorsque la durée "
        "atteint plusieurs mois, la jurisprudence lue réduit en règle "
        "générale le taux de {rate} par jour {markers}.",
        "de": "{result} vor Kürzung für «{label}»: Bei einer Dauer von "
        "mehreren Monaten setzt die gelesene Rechtsprechung den Ansatz von "
        "{rate} pro Tag in der Regel herab {markers}.",
        "it": "{result} prima della riduzione per «{label}»: quando la durata "
        "raggiunge diversi mesi, la giurisprudenza letta riduce di regola "
        "l'importo di {rate} al giorno {markers}.",
        "en": '{result} before reduction for "{label}": when the duration '
        "reaches several months, the case law read as a rule reduces the "
        "rate of {rate} per day {markers}.",
    },
    "warn.calculation_ceiling": {
        "fr": "Aucune décision lue n'alloue de taux de base pour une durée "
        "comparable : {result} est une référence brute, que la jurisprudence "
        "lue réduit pour une longue durée ({sources}), et non un plafond.",
        "de": "Kein gelesener Entscheid wendet für eine vergleichbare Dauer "
        "einen Basisansatz an: {result} ist ein ungekürzter Richtwert, den "
        "die gelesene Rechtsprechung bei langer Dauer herabsetzt ({sources}), "
        "keine Obergrenze.",
        "it": "Nessuna decisione letta applica un importo giornaliero di base "
        "per una durata comparabile: {result} è un riferimento lordo, che la "
        "giurisprudenza letta riduce per una lunga durata ({sources}), non un "
        "tetto massimo.",
        "en": "No decision read awards a base rate for a comparable "
        "duration: {result} is an unreduced reference, which the case law "
        "read reduces for a long duration ({sources}), not a ceiling.",
    },
    "warn.calculation_rate_shorter": {
        "fr": "Le taux de {rate} par jour ne résulte que d'une indemnité pour "
        "une durée bien plus courte : le chiffrage retient le taux de "
        "{reference} par jour que retiennent {sources}.",
        "de": "Der Ansatz von {rate} pro Tag ergibt sich nur aus einer "
        "Entschädigung für eine viel kürzere Dauer: Die Bezifferung beruht "
        "auf dem Ansatz von {reference} pro Tag gemäss {sources}.",
        "it": "L'importo di {rate} al giorno risulta solo da un'indennità per "
        "una durata molto più breve: la quantificazione si basa sull'importo "
        "di {reference} al giorno applicato da {sources}.",
        "en": "The rate of {rate} per day comes only from an award for a "
        "much shorter duration: the amount rests on the rate of "
        "{reference} per day that {sources} apply.",
    },
    "warn.calculation_low_rate_above": {
        "fr": "Le taux bas de {rate} par jour dépasse le taux de {reference} "
        "par jour retenu : il n'est pas le bas de la fourchette.",
        "de": "Der tiefere Ansatz von {rate} pro Tag liegt über dem "
        "angewandten Ansatz von {reference} pro Tag: Er ist nicht das untere "
        "Ende der Spanne.",
        "it": "L'importo inferiore di {rate} al giorno supera l'importo di "
        "{reference} al giorno applicato: non è il limite inferiore "
        "dell'intervallo.",
        "en": "The lower rate of {rate} per day is above the rate of "
        "{reference} per day applied: it is not the low end of the range.",
    },
    "warn.calculation_low_rate_specific": {
        "fr": "Le taux bas de {rate} par jour tient aux circonstances propres "
        "d'une autre affaire, ou est inférieur à la moitié du taux : il "
        "n'est pas le bas de la fourchette.",
        "de": "Der tiefere Ansatz von {rate} pro Tag beruht auf den "
        "besonderen Umständen eines anderen Falls oder beträgt weniger als "
        "die Hälfte des Ansatzes: Er ist nicht das untere Ende der Spanne.",
        "it": "L'importo inferiore di {rate} al giorno dipende dalle "
        "circostanze proprie di un altro caso, o è inferiore alla metà "
        "dell'importo giornaliero applicato: non è il limite inferiore "
        "dell'intervallo.",
        "en": "The lower rate of {rate} per day rests on another case's own "
        "circumstances, or is below half the rate: it is not the low end "
        "of the range.",
    },
    "calculation.line": {
        "fr": "{label} : {quantity} {unit} "
        "\N{MULTIPLICATION SIGN} {rate} = {result}.",
        "de": "{label}: {quantity} {unit} "
        "\N{MULTIPLICATION SIGN} {rate} = {result}.",
        "it": "{label}: {quantity} {unit} "
        "\N{MULTIPLICATION SIGN} {rate} = {result}.",
        "en": "{label}: {quantity} {unit} "
        "\N{MULTIPLICATION SIGN} {rate} = {result}.",
    },
    "calculation.total": {
        "fr": "Total : {result}.",
        "de": "Total: {result}.",
        "it": "Totale: {result}.",
        "en": "Total: {result}.",
    },
    "calculation.unit.day": {
        "fr": "jours",
        "de": "Tage",
        "it": "giorni",
        "en": "days",
    },
    "calculation.unit.month": {
        "fr": "mois",
        "de": "Monate",
        "it": "mesi",
        "en": "months",
    },
    "warn.calculation_low_rate_dropped": {
        "fr": "Le taux bas de {rate} ne figure dans aucune source vérifiée "
        "citée : le chiffrage retient le seul taux vérifié.",
        "de": "Der tiefere Ansatz von {rate} steht in keiner überprüften "
        "zitierten Quelle: Die Bezifferung beruht nur auf dem überprüften "
        "Ansatz.",
        "it": "L'importo giornaliero inferiore di {rate} non figura in alcuna "
        "fonte verificata citata: la quantificazione si basa solo "
        "sull'importo giornaliero verificato.",
        "en": "The lower rate of {rate} is in no verified cited source: "
        "the amount rests on the verified rate alone.",
    },
    "pinpoint.unpublished": {
        "fr": "non publié",
        "de": "nicht publiziert",
        "it": "non pubblicato",
        "en": "unpublished",
    },
    "procedure.holidays": {
        "fr": "Féries judiciaires",
        "de": "Gerichtsferien",
        "it": "Ferie giudiziarie",
        "en": "Court holidays",
    },
    "procedure.step.claim": {
        "fr": "Faire valoir les prétentions en indemnisation",
        "de": "Entschädigungsansprüche geltend machen",
        "it": "Far valere le pretese di indennizzo",
        "en": "Raise the compensation claims",
    },
    "procedure.step.objection": {
        "fr": "Recours contre une ordonnance du ministère public (classement)",
        "de": "Beschwerde gegen eine Verfügung der Staatsanwaltschaft "
        "(Einstellung)",
        "it": "Reclamo contro un decreto del pubblico ministero (abbandono)",
        "en": "Objection to a public prosecutor's order (discontinuance)",
    },
    "procedure.step.appeal": {
        "fr": "Appel contre le jugement",
        "de": "Berufung gegen das Urteil",
        "it": "Appello contro la sentenza",
        "en": "Appeal against the judgment",
    },
    "procedure.step.federal_court": {
        "fr": "Recours au Tribunal fédéral",
        "de": "Beschwerde an das Bundesgericht",
        "it": "Ricorso al Tribunale federale",
        "en": "Appeal to the Federal Supreme Court",
    },
    "procedure.step.dismissal_objection": {
        "fr": "Opposition au congé et action en indemnité",
        "de": "Einsprache gegen die Kündigung und Klage auf Entschädigung",
        "it": "Opposizione alla disdetta e azione per indennità",
        "en": "Objection to the dismissal and claim for compensation",
    },
    "procedure.step.leave_to_sue": {
        "fr": "Dépôt de la demande après l'autorisation de procéder",
        "de": "Einreichung der Klage nach Erteilung der Klagebewilligung",
        "it": "Inoltro della petizione dopo l'autorizzazione ad agire",
        "en": "Filing the claim after leave to sue",
    },
    "procedure.step.lis_pendens": {
        "fr": "Introduire l'instance (requête de conciliation) dans le délai",
        "de": "Rechtshängigkeit begründen (Schlichtungsgesuch) innert Frist",
        "it": "Introdurre la causa (istanza di conciliazione) nel termine",
        "en": "Bring the action (conciliation request) within the time limit",
    },
    "procedure.step.decision_objection": {
        "fr": "Recours contre la décision",
        "de": "Beschwerde gegen den Entscheid",
        "it": "Reclamo contro la decisione",
        "en": "Objection to the decision",
    },
    "procedure.step.decision_appeal": {
        "fr": "Recours contre la décision",
        "de": "Beschwerde gegen die Verfügung",
        "it": "Ricorso contro la decisione",
        "en": "Appeal against the decision",
    },
    "procedure.step.enforcement_complaint": {
        "fr": "Plainte à l'autorité de surveillance",
        "de": "Beschwerde an die Aufsichtsbehörde",
        "it": "Ricorso all'autorità di vigilanza",
        "en": "Complaint to the supervisory authority",
    },
    "procedure.step.payment_order_objection": {
        "fr": "Opposition au commandement de payer",
        "de": "Rechtsvorschlag gegen den Zahlungsbefehl",
        "it": "Opposizione al precetto esecutivo",
        "en": "Objection to the payment order",
    },
    "procedure.step.insurer_objection": {
        "fr": "Opposition à la décision de l'assureur",
        "de": "Einsprache gegen die Verfügung des Versicherers",
        "it": "Opposizione alla decisione dell'assicuratore",
        "en": "Objection to the insurer's decision",
    },
    "procedure.why.criminal_compensation": {
        "fr": "Procédure de la demande : quand la présenter, voies de "
        "recours, délais et féries.",
        "de": "Verfahren des Anspruchs: wann er geltend zu machen ist, "
        "Rechtsmittel, Fristen und Gerichtsferien.",
        "it": "Procedura della pretesa: quando farla valere, rimedi "
        "giuridici, termini e ferie giudiziarie.",
        "en": "Procedure of the claim: when to raise it, remedies, time "
        "limits and court holidays.",
    },
    "procedure.why.costs": {
        "fr": "Frais mis à la charge du prévenu et leur compensation avec "
        "l'indemnité : ce qui réduit ou exclut l'indemnité.",
        "de": "Verfahrenskosten zulasten der beschuldigten Person und ihre "
        "Verrechnung mit der Entschädigung: was die Entschädigung "
        "herabsetzt oder ausschliesst.",
        "it": "Spese a carico dell'imputato e loro compensazione con "
        "l'indennità: ciò che riduce o esclude l'indennità.",
        "en": "Costs charged to the accused and their set-off against the "
        "compensation: what reduces or excludes the compensation.",
    },
    "procedure.why.detention": {
        "fr": "Début et fin de la détention provisoire : les jours à "
        "indemniser.",
        "de": "Beginn und Ende der Untersuchungshaft: die zu entschädigenden "
        "Tage.",
        "it": "Inizio e fine della carcerazione preventiva: i giorni da "
        "indennizzare.",
        "en": "When pre-trial detention begins and ends: the days to "
        "compensate.",
    },
    "procedure.why.dismissal": {
        "fr": "Opposition au congé abusif et délai de l'action en indemnité.",
        "de": "Einsprache gegen die missbräuchliche Kündigung und Frist der "
        "Klage auf Entschädigung.",
        "it": "Opposizione alla disdetta abusiva e termine dell'azione per "
        "indennità.",
        "en": "Objection to an abusive dismissal and time limit of the claim "
        "for compensation.",
    },
    "procedure.why.employment": {
        "fr": "Procédure, frais, féries, prescription et renonciation aux "
        "créances du contrat de travail.",
        "de": "Verfahren, Kosten, Gerichtsferien, Verjährung und Verzicht "
        "bei Forderungen aus dem Arbeitsvertrag.",
        "it": "Procedura, spese, ferie giudiziarie, prescrizione e rinuncia "
        "ai crediti derivanti dal contratto di lavoro.",
        "en": "Procedure, costs, court holidays, limitation and waiver of "
        "claims under the employment contract.",
    },
    "procedure.court.criminal": {
        "fr": "compétence chambre pénale de recours recours contre les "
        "ordonnances du Ministère public indemnité",
        "de": "Zuständigkeit Beschwerdekammer Strafsachen Beschwerde gegen "
        "Verfügungen der Staatsanwaltschaft Entschädigung",
        "it": "competenza corte dei reclami penali reclamo contro i decreti "
        "del Ministero pubblico indennità",
        "en": "competence criminal appeals chamber objection to the public "
        "prosecutor's orders compensation",
    },
    "procedure.court.employment": {
        "fr": "compétence tribunal des prud'hommes litiges découlant du "
        "contrat de travail appels",
        "de": "Zuständigkeit Arbeitsgericht Streitigkeiten aus dem "
        "Arbeitsverhältnis Berufung",
        "it": "competenza pretura tribunale del lavoro controversie derivanti "
        "dal contratto di lavoro appelli",
        "en": "competence labour court disputes under the employment "
        "contract appeals",
    },
    "procedure.court.generic": {
        "fr": "compétence juridiction connaît {question}",
        "de": "Zuständigkeit Gericht beurteilt {question}",
        "it": "competenza giurisdizione giudica {question}",
        "en": "competence court hears {question}",
    },
    "statute.forum_court": {
        "fr": "Juridiction compétente du canton du for et voies de recours "
        "devant elle.",
        "de": "Zuständiges Gericht des Gerichtsstandskantons und "
        "Rechtsmittel an dieses.",
        "it": "Giurisdizione competente del Cantone del foro e rimedi "
        "giuridici davanti ad essa.",
        "en": "Competent court of the forum canton and the remedies before "
        "it.",
    },
    "procedure.why.family.civil": {
        "fr": "Procédure civile : introduction de l'instance, conciliation, "
        "voies de recours, délais et féries, recours au Tribunal fédéral.",
        "de": "Zivilprozess: Rechtshängigkeit, Schlichtung, Rechtsmittel, "
        "Fristen und Gerichtsferien, Beschwerde an das Bundesgericht.",
        "it": "Procedura civile: litispendenza, conciliazione, rimedi "
        "giuridici, termini e ferie, ricorso al Tribunale federale.",
        "en": "Civil procedure: when the claim is brought, conciliation, "
        "remedies, time limits and court holidays, appeal to the Federal "
        "Supreme Court.",
    },
    "procedure.why.family.enforcement": {
        "fr": "Poursuite pour dettes : plainte, opposition, mainlevée, "
        "féries de poursuite, voies de recours et délais.",
        "de": "Schuldbetreibung: Beschwerde, Rechtsvorschlag, "
        "Rechtsöffnung, Betreibungsferien, Rechtsmittel und Fristen.",
        "it": "Esecuzione: ricorso all'autorità di vigilanza, opposizione, "
        "rigetto dell'opposizione, ferie, rimedi giuridici e termini.",
        "en": "Debt enforcement: complaint, objection, setting aside, "
        "enforcement holidays, remedies and time limits.",
    },
    "procedure.why.family.criminal": {
        "fr": "Procédure pénale : qualité pour recourir, recours et appel, "
        "délais, recours au Tribunal fédéral.",
        "de": "Strafprozess: Legitimation, Beschwerde und Berufung, "
        "Fristen, Beschwerde an das Bundesgericht.",
        "it": "Procedura penale: legittimazione, reclamo e appello, "
        "termini, ricorso al Tribunale federale.",
        "en": "Criminal procedure: standing, objection and appeal, time "
        "limits, appeal to the Federal Supreme Court.",
    },
    "procedure.why.family.social": {
        "fr": "Assurances sociales : opposition, recours, délais et féries, "
        "recours au Tribunal fédéral.",
        "de": "Sozialversicherung: Einsprache, Beschwerde, Fristen und "
        "Fristenstillstand, Beschwerde an das Bundesgericht.",
        "it": "Assicurazioni sociali: opposizione, ricorso, termini e "
        "ferie, ricorso al Tribunale federale.",
        "en": "Social insurance: objection, appeal, time limits and holidays, "
        "appeal to the Federal Supreme Court.",
    },
    "procedure.why.family.administrative": {
        "fr": "Procédure administrative : décision attaquable, recours, "
        "délais et féries, recours au Tribunal fédéral.",
        "de": "Verwaltungsverfahren: anfechtbare Verfügung, Beschwerde, "
        "Fristen und Fristenstillstand, Beschwerde an das Bundesgericht.",
        "it": "Procedura amministrativa: decisione impugnabile, ricorso, "
        "termini e ferie, ricorso al Tribunale federale.",
        "en": "Administrative procedure: appealable decision, appeal, time "
        "limits and holidays, appeal to the Federal Supreme Court.",
    },
    "procedure.court.tenancy": {
        "fr": "compétence tribunal des baux contrat de bail à loyer",
        "de": "Zuständigkeit Mietgericht Streitigkeiten Miete Pacht",
        "it": "competenza controversie locazione affitto",
        "en": "competence tenancy court lease disputes",
    },
    "procedure.why.tenancy": {
        "fr": "Procédure des litiges de bail : conciliation préalable et "
        "gratuite, proposition de décision, procédure simplifiée.",
        "de": "Verfahren in Mietsachen: vorgängige und kostenlose "
        "Schlichtung, Entscheidvorschlag, vereinfachtes Verfahren.",
        "it": "Procedura delle controversie di locazione: conciliazione "
        "preliminare e gratuita, proposta di decisione, procedura "
        "semplificata.",
        "en": "Procedure of lease disputes: prior conciliation free of "
        "costs, proposed judgment, simplified procedure.",
    },
    "procedure.act.time_limit": {
        "fr": "délai de recours trente jours dès la notification de la "
        "décision",
        "de": "Rekurs Beschwerde innert 30 Tagen seit Mitteilung schriftlich "
        "einzureichen Frist Form",
        "it": "termine di ricorso trenta giorni dalla notificazione della "
        "decisione",
        "en": "time limit for appeal thirty days from notification of the "
        "decision",
    },
    "procedure.act.authority": {
        "fr": "autorité de recours compétente recours contre les décisions "
        "tribunal cantonal",
        "de": "Rekursinstanz Beschwerdeinstanz Zuständigkeit Anordnungen "
        "Verfügungen unteren Behörde",
        "it": "autorità di ricorso competente Consiglio di Stato Tribunale "
        "cantonale amministrativo",
        "en": "competent appeal authority appeals against decisions cantonal "
        "court",
    },
    "procedure.act.suspensive_effect": {
        "fr": "effet suspensif recours",
        "de": "aufschiebende Wirkung Rekurs Beschwerde",
        "it": "effetto sospensivo ricorso",
        "en": "suspensive effect appeal",
    },
    "procedure.court.civil": {
        "fr": "compétence tribunal de première instance juridiction civile "
        "appel cour",
        "de": "Zuständigkeit Bezirksgericht Zivilgericht Berufung Obergericht",
        "it": "competenza pretore tribunale civile appello",
        "en": "competence civil court first instance appeal",
    },
    "procedure.court.enforcement": {
        "fr": "autorité de surveillance poursuites et faillites plainte "
        "compétence mainlevée",
        "de": "Aufsichtsbehörde Schuldbetreibung Konkurs Beschwerde "
        "Zuständigkeit Rechtsöffnung",
        "it": "autorità di vigilanza esecuzione fallimenti reclamo "
        "competenza rigetto",
        "en": "supervisory authority debt enforcement complaint competence",
    },
    "procedure.court.social": {
        "fr": "compétence chambre des assurances sociales recours "
        "assurances sociales délai",
        "de": "Zuständigkeit Sozialversicherungsgericht Beschwerde "
        "Sozialversicherung Frist",
        "it": "competenza tribunale delle assicurazioni sociali ricorso "
        "termine",
        "en": "competence social insurance court appeal time limit",
    },
    "procedure.court.administrative": {
        "fr": "recours contre les décisions compétence juridiction "
        "administrative délai de recours",
        "de": "Beschwerde gegen Verfügungen Zuständigkeit "
        "Verwaltungsgericht Beschwerdefrist",
        "it": "ricorso contro le decisioni competenza tribunale "
        "amministrativo termine di ricorso",
        "en": "appeal against decisions competence administrative court "
        "time limit",
    },
    "procedure.why.civil_remedies": {
        "fr": "Voies de recours contre le jugement et leurs délais : appel "
        "ou recours cantonal, puis recours au Tribunal fédéral.",
        "de": "Rechtsmittel gegen den Entscheid und ihre Fristen: Berufung "
        "oder Beschwerde im Kanton, dann Beschwerde an das Bundesgericht.",
        "it": "Rimedi giuridici contro la decisione e relativi termini: "
        "appello o reclamo cantonale, poi ricorso al Tribunale federale.",
        "en": "Remedies against the judgment and their time limits: cantonal "
        "appeal or objection, then appeal to the Federal Supreme Court.",
    },
    "procedure.why.interest": {
        "fr": "Taux de l'intérêt lorsqu'aucun autre n'est fixé : l'intérêt "
        "à demander sur les montants.",
        "de": "Zinssatz, wenn kein anderer bestimmt ist: der auf den "
        "Beträgen zu verlangende Zins.",
        "it": "Tasso d'interesse quando nessun altro è stabilito: gli "
        "interessi da chiedere sugli importi.",
        "en": "Interest rate when no other is set: the interest to claim on "
        "the sums.",
    },
    "procedure.why.default_interest": {
        "fr": "Intérêt moratoire : quand il court et à quel taux sur une "
        "somme d'argent dont le débiteur est en demeure.",
        "de": "Verzugszins: ab wann und zu welchem Satz er auf einer "
        "Geldschuld läuft, mit deren Zahlung der Schuldner im Verzug ist.",
        "it": "Interessi moratori: da quando decorrono e a quale tasso su un "
        "debito pecuniario di cui il debitore è in mora.",
        "en": "Default interest: from when and at what rate it runs on a sum "
        "of money the debtor is in default of paying.",
    },
    "procedure.why.convention": {
        "fr": "Garantie de la Convention dont la jurisprudence de la Cour "
        "européenne des droits de l'homme est recherchée pour la question.",
        "de": "Garantie der Konvention, zu der die Rechtsprechung des "
        "Europäischen Gerichtshofs für Menschenrechte gesucht wird.",
        "it": "Garanzia della Convenzione di cui si cerca la giurisprudenza "
        "della Corte europea dei diritti dell'uomo.",
        "en": "Convention guarantee whose case law of the European Court of "
        "Human Rights is searched for the issue.",
    },
    "decision.former_law_note": {
        "fr": "{provision}, modifié le {since}",
        "de": "{provision}, geändert am {since}",
        "it": "{provision}, modificato il {since}",
        "en": "{provision}, amended on {since}",
    },
    "decision.former_law_note_undated": {
        "fr": "{provision}, modifié depuis",
        "de": "{provision}, seither geändert",
        "it": "{provision}, modificato in seguito",
        "en": "{provision}, amended since",
    },
    "warn.stance_conflict": {
        "fr": "{decision} est citée à la fois pour et contre le client : "
        "vérifier les deux arguments.",
        "de": "{decision} wird für und gegen die Klientschaft zitiert: beide "
        "Argumente prüfen.",
        "it": "{decision} è citata sia a favore sia contro il cliente: "
        "verificare entrambi gli argomenti.",
        "en": "{decision} is cited both for and against the client: check "
        "both arguments.",
    },
    "statute.cited_for": {
        "fr": "Citée pour la question « {question} ».",
        "de": "Zitiert zur Frage «{question}».",
        "it": "Citata per la questione «{question}».",
        "en": 'Cited on the question "{question}".',
    },
    "statute.cited_by_case_law": {
        "fr": "Disposition citée par {count} décisions lues ({decisions}) ; "
        "ajoutée d'après la jurisprudence.",
        "de": "Von {count} gelesenen Entscheiden zitierte Bestimmung "
        "({decisions}); aus der Rechtsprechung ergänzt.",
        "it": "Disposizione citata da {count} decisioni lette "
        "({decisions}); aggiunta in base alla giurisprudenza.",
        "en": "Provision cited by {count} decisions read ({decisions}); "
        "added from the case law.",
    },
    "statute.found_by_search": {
        "fr": "Disposition trouvée par recherche pour la question {issue} ; "
        "pertinence à confirmer.",
        "de": "Bei der Suche zur Frage {issue} gefundene Bestimmung; "
        "Einschlägigkeit zu bestätigen.",
        "it": "Disposizione trovata tramite ricerca per la questione "
        "{issue}; pertinenza da confermare.",
        "en": "Provision found by searching for issue {issue}; relevance "
        "to be confirmed.",
    },
    "decision.not_read": {
        "fr": "Décision non analysée automatiquement ; à lire directement.",
        "de": "Entscheid nicht automatisch ausgewertet; direkt zu lesen.",
        "it": "Decisione non analizzata automaticamente; da leggere "
        "direttamente.",
        "en": "Decision not analysed automatically; read it directly.",
    },
    "disclaimer": {
        "fr": "Mémo de recherche généré automatiquement, à l'usage exclusif "
        "de professionnels du droit. Il ne constitue pas un avis juridique : "
        "vérifier chaque source citée et l'état actuel du droit avant tout "
        "usage.",
        "de": "Automatisch erstelltes Recherche-Memo, ausschliesslich für "
        "juristische Fachpersonen. Es stellt keine Rechtsberatung dar: Vor "
        "jeder Verwendung sind sämtliche zitierten Quellen und der aktuelle "
        "Rechtsstand zu überprüfen.",
        "it": "Memo di ricerca generato automaticamente, a uso esclusivo di "
        "professionisti del diritto. Non costituisce una consulenza legale: "
        "verificare ogni fonte citata e lo stato attuale del diritto prima di "
        "qualsiasi utilizzo.",
        "en": "Automatically generated research memo, for legal "
        "professionals only. It is not legal advice: check every cited "
        "source and the current state of the law before relying on it.",
    },
}


# The cantons by name, in the memo's language (one name when all agree).
_CANTON_NAMES: dict[str, str | dict[str, str]] = {
    "AG": {"fr": "Argovie", "de": "Aargau", "it": "Argovia", "en": "Aargau"},
    "AI": {
        "fr": "Appenzell Rhodes-Intérieures",
        "de": "Appenzell Innerrhoden",
        "it": "Appenzello Interno",
        "en": "Appenzell Innerrhoden",
    },
    "AR": {
        "fr": "Appenzell Rhodes-Extérieures",
        "de": "Appenzell Ausserrhoden",
        "it": "Appenzello Esterno",
        "en": "Appenzell Ausserrhoden",
    },
    "BE": {"fr": "Berne", "de": "Bern", "it": "Berna", "en": "Bern"},
    "BL": {
        "fr": "Bâle-Campagne",
        "de": "Basel-Landschaft",
        "it": "Basilea Campagna",
        "en": "Basel-Landschaft",
    },
    "BS": {
        "fr": "Bâle-Ville",
        "de": "Basel-Stadt",
        "it": "Basilea Città",
        "en": "Basel-Stadt",
    },
    "FR": {
        "fr": "Fribourg",
        "de": "Freiburg",
        "it": "Friburgo",
        "en": "Fribourg",
    },
    "GE": {"fr": "Genève", "de": "Genf", "it": "Ginevra", "en": "Geneva"},
    "GL": {"fr": "Glaris", "de": "Glarus", "it": "Glarona", "en": "Glarus"},
    "GR": {
        "fr": "Grisons",
        "de": "Graubünden",
        "it": "Grigioni",
        "en": "Graubünden",
    },
    "JU": "Jura",
    "LU": {"fr": "Lucerne", "de": "Luzern", "it": "Lucerna", "en": "Lucerne"},
    "NE": {
        "fr": "Neuchâtel",
        "de": "Neuenburg",
        "it": "Neuchâtel",
        "en": "Neuchâtel",
    },
    "NW": {
        "fr": "Nidwald",
        "de": "Nidwalden",
        "it": "Nidvaldo",
        "en": "Nidwalden",
    },
    "OW": {
        "fr": "Obwald",
        "de": "Obwalden",
        "it": "Obvaldo",
        "en": "Obwalden",
    },
    "SG": {
        "fr": "Saint-Gall",
        "de": "St. Gallen",
        "it": "San Gallo",
        "en": "St. Gallen",
    },
    "SH": {
        "fr": "Schaffhouse",
        "de": "Schaffhausen",
        "it": "Sciaffusa",
        "en": "Schaffhausen",
    },
    "SO": {
        "fr": "Soleure",
        "de": "Solothurn",
        "it": "Soletta",
        "en": "Solothurn",
    },
    "SZ": {"fr": "Schwytz", "de": "Schwyz", "it": "Svitto", "en": "Schwyz"},
    "TG": {
        "fr": "Thurgovie",
        "de": "Thurgau",
        "it": "Turgovia",
        "en": "Thurgau",
    },
    "TI": {"fr": "Tessin", "de": "Tessin", "it": "Ticino", "en": "Ticino"},
    "UR": "Uri",
    "VD": {"fr": "Vaud", "de": "Waadt", "it": "Vaud", "en": "Vaud"},
    "VS": {"fr": "Valais", "de": "Wallis", "it": "Vallese", "en": "Valais"},
    "ZG": {"fr": "Zoug", "de": "Zug", "it": "Zugo", "en": "Zug"},
    "ZH": {"fr": "Zurich", "de": "Zürich", "it": "Zurigo", "en": "Zurich"},
}


def canton_name(code: str, language: str) -> str:
    """The canton ``code`` (``GE``) by name in ``language`` (« Genève »)."""
    names = _CANTON_NAMES.get(code.upper())
    if names is None:
        return code
    if isinstance(names, str):
        return names
    return names.get(language) or names["fr"]


def t(key: str, language: str, /, **values: object) -> str:
    """Return the fixed text ``key`` in ``language``, formatted.

    Parameters
    ----------
    key
        Message key, e.g. ``"progress.reading.step"``.
    language
        ``fr``, ``de``, ``it`` or ``en``; anything else falls back to French.
    **values
        Placeholder values.

    Returns
    -------
    str
        The formatted message.
    """
    texts = _MESSAGES[key]
    template = texts.get(language) or texts["fr"]
    return template.format(**values) if values else template
