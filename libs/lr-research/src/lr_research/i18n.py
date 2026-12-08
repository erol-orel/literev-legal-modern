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
    "progress.writing.start": {
        "fr": "Rédaction de la note de recherche…",
        "de": "Redaktion des Recherchememos…",
        "it": "Redazione della nota di ricerca…",
        "en": "Writing the research memo…",
    },
    "progress.writing.done": {
        "fr": "Note rédigée",
        "de": "Memo verfasst",
        "it": "Nota redatta",
        "en": "Memo written",
    },
    "progress.verifying.start": {
        "fr": "Vérification des citations, des extraits et des montants…",
        "de": "Prüfung der Verweise, Zitate und Beträge…",
        "it": "Verifica dei rinvii, degli estratti e degli importi…",
        "en": "Checking citations, quotations and amounts…",
    },
    "progress.verifying.done": {
        "fr": "Note de recherche terminée",
        "de": "Recherchememo fertiggestellt",
        "it": "Nota di ricerca completata",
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
        "Bitte in einigen Minuten erneut versuchen.",
        "it": "Il modello linguistico non ha risposto nella fase «{stage}». "
        "Riprovare tra qualche minuto.",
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
    "warn.read_failed": {
        "fr": "Lecture automatique de {decision} impossible : seuls ses "
        "métadonnées et son résumé sont repris.",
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
    "warn.statutes_unavailable": {
        "fr": "La base légale n'a pas pu être entièrement consultée : "
        "certaines dispositions n'ont pas pu être vérifiées.",
        "de": "Die Gesetzesdatenbank konnte nicht vollständig abgefragt "
        "werden: Einzelne Bestimmungen konnten nicht überprüft werden.",
        "it": "La banca dati legislativa non ha potuto essere consultata "
        "interamente: alcune disposizioni non hanno potuto essere "
        "verificate.",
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
        "de": "Die Frage {id} wurde bei der Redaktion nicht behandelt: Sie "
        "erscheint ohne Analyse.",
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
    "warn.plan_issues_truncated": {
        "fr": "Analyse limitée aux {kept} premières questions juridiques sur "
        "{total} proposées.",
        "de": "Analyse auf die ersten {kept} von {total} vorgeschlagenen "
        "Rechtsfragen beschränkt.",
        "it": "Analisi limitata alle prime {kept} questioni giuridiche su "
        "{total} proposte.",
        "en": "Analysis limited to the first {kept} of {total} legal issues "
        "proposed.",
    },
    "warn.plan_bases_truncated": {
        "fr": "Dispositions proposées limitées à {kept} par question.",
        "de": "Vorgeschlagene Bestimmungen auf {kept} pro Frage beschränkt.",
        "it": "Disposizioni proposte limitate a {kept} per questione.",
        "en": "Proposed provisions limited to {kept} per issue.",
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
    "figure.unverified": {
        "fr": "(montant non vérifié)",
        "de": "(Betrag nicht überprüft)",
        "it": "(importo non verificato)",
        "en": "(amount not verified)",
    },
    "figure.unverified_days": {
        "fr": "(durée non vérifiée)",
        "de": "(Dauer nicht überprüft)",
        "it": "(durata non verificata)",
        "en": "(duration not verified)",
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
        "{total} trouvées.",
        "de": "Gesetzesbestimmungen auf die {kept} einschlägigsten von "
        "{total} gefundenen beschränkt.",
        "it": "Disposizioni legali limitate alle {kept} più pertinenti su "
        "{total} trovate.",
        "en": "Statutory provisions limited to the {kept} most relevant of "
        "{total} found.",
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
        "it": "Sono state trovate decisioni su questa questione, ma nessuna "
        "ha potuto essere analizzata in questa ricerca; nessuna è citata qui.",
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
        "it": "Questa questione non ha potuto essere analizzata "
        "automaticamente; da esaminare direttamente nelle fonti elencate.",
        "en": "This issue could not be analysed automatically; examine it "
        "directly in the sources listed.",
    },
    "gap.cantonal_law": {
        "fr": "Le droit cantonal (lois, règlements, tarifs) n'est pas couvert "
        "par la base légale consultée : à vérifier séparément.",
        "de": "Kantonales Recht (Gesetze, Verordnungen, Tarife) ist in der "
        "abgefragten Gesetzesdatenbank nicht enthalten: separat zu prüfen.",
        "it": "Il diritto cantonale (leggi, regolamenti, tariffe) non è "
        "coperto dalla banca dati consultata: da verificare separatamente.",
        "en": "Cantonal law (statutes, regulations, tariffs) is not covered "
        "by the statute database: check it separately.",
    },
    "gap.no_decision": {
        "fr": "Aucune décision pertinente trouvée pour {id} ({question}).",
        "de": "Kein einschlägiger Entscheid gefunden zu {id} ({question}).",
        "it": "Nessuna decisione pertinente trovata per {id} ({question}).",
        "en": "No relevant decision found for {id} ({question}).",
    },
    "gap.not_read": {
        "fr": "Des décisions ont été trouvées pour {id} ({question}) mais "
        "n'ont pas pu être analysées.",
        "de": "Zu {id} ({question}) wurden Entscheide gefunden, aber nicht "
        "ausgewertet.",
        "it": "Per {id} ({question}) sono state trovate decisioni non "
        "analizzate.",
        "en": "Decisions were found for {id} ({question}) but could not be "
        "analysed.",
    },
    "gap.sources_without_results": {
        "fr": "Aucune décision trouvée dans : {sources}.",
        "de": "Keine Entscheide gefunden in: {sources}.",
        "it": "Nessuna decisione trovata in: {sources}.",
        "en": "No decision found in: {sources}.",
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
        "fr": "Note de recherche générée automatiquement, à l'usage exclusif "
        "de professionnels du droit. Elle ne constitue pas un avis "
        "juridique : vérifier chaque source citée et l'état actuel du droit "
        "avant tout usage.",
        "de": "Automatisch erstelltes Recherchememo, ausschliesslich für "
        "juristische Fachpersonen. Es stellt keine Rechtsberatung dar: Vor "
        "jeder Verwendung sind sämtliche zitierten Quellen und der aktuelle "
        "Rechtsstand zu überprüfen.",
        "it": "Nota di ricerca generata automaticamente, a uso esclusivo di "
        "professionisti del diritto. Non costituisce una consulenza legale: "
        "verificare ogni fonte citata e lo stato attuale del diritto prima "
        "di qualsiasi utilizzo.",
        "en": "Automatically generated research memo, for legal "
        "professionals only. It is not legal advice: check every cited "
        "source and the current state of the law before relying on it.",
    },
}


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
