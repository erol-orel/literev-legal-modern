"""Frozen rules of the « unsupported statements » count of the scorer.

``verification.unsupported_statements`` is the engine's own list, and each
version of the engine redefines which sentences it leaves out (advice,
checks still to make, unknown facts…): the same memos count 7.2 statements
under one version and 4.3 under a later one. ``scripts/eval_research.py``
therefore recounts every memo with this one frozen copy of the rules, so
memos of any version are compared on the same definition; the stored count
is only reported beside it (``--legacy``).

The rules were copied from ``lr_research.verifying`` (``_plain`` to
``unsupported_statements``) as they stood at 111c11e, then

* German and Italian advice in the infinitive was added: « Originaldaten
  sichern. », « Den Saldo vor Unterzeichnung prüfen. », « Die Belege sind
  zu sichern. », « Ricostruire subito le entrate. »;
* six more fields are read: ``assessment.chances.reason``,
  ``assessment.confidence.reason``, ``assessment.next_action``,
  ``next_steps``, ``conclusions`` and ``amounts.calculation.text``;
* every field is optional, so memos of older versions are counted too.

Do not edit these rules to follow the engine: a change makes earlier
scores incomparable. Change them only with a new ``RULES_VERSION`` and say
so in docs/rag-evaluation.md. Sentence splitting, normalization and the
statute and number parsers come from ``lr_research`` (``text``,
``references``, ``markers``), which the rules only use.
"""

from __future__ import annotations

import re

from typing import Any

from lr_research.i18n import t
from lr_research.markers import MARKER_RE
from lr_research.references import find_references
from lr_research.text import (
    NUMBER_PATTERN,
    fold,
    normalize,
    number_values,
    number_word_values,
    sentence_spans,
)

RULES_VERSION = "2"

_MARKDOWN_RE = re.compile(r"[*_`]+")
MIN_STATEMENT_WORDS = 6

_CASE_LAW_RE = re.compile(
    r"\b(?:tribunal\s+f[ée]d[ée]ral|TF|bundesgericht\w*|BGer|tribunale\s+"
    r"federale|federal\s+supreme\s+court|jurisprudence|rechtsprechung|"
    r"giurisprudenza|case[- ]law|cour\s+europ[ée]enne|cour\s?EDH|EGMR|"
    r"ECtHR|corte\s+europea|tribunal\s+cantonal|obergericht|"
    r"kantonsgericht|tribunale\s+cantonale|chambre\s+p[ée]nale|"
    r"cour\s+de\s+justice|cour\s+d'appel)\b",
    re.IGNORECASE,
)
# What only case law can back: a sentence saying what the courts hold.
# Naming a court as a forum (« recours à la Chambre pénale de recours dans
# les 10 jours ») is procedure, which the statutes back.
_CASE_LAW_CLAIM_RE = re.compile(
    r"\b(?:jurisprudence|rechtsprechung|giurisprudenza|case[- ]law|"
    r"praxis|pratique\s+(?:constante|judiciaire|des\s+tribunaux)|prassi|"
    r"ATF|BGE|DTF|selon\s+le\s+TF|nach\s+(?:der\s+)?bundesgericht\w*|"
    r"admet\s+que|hält\s+fest|a\s+jugé|hat\s+entschieden|"
    r"ha\s+stabilito|has\s+held)\b",
    re.IGNORECASE,
)

_COURT_WORD = (
    r"(?:tribuna\w*|\w*gericht\w*|cour|cours|corte|corti|courts?|TF|BGer"
    r"|chambre\s+p[ée]nale\w*|juges?|richter\w*|giudic[ei]|judges?"
    r"|juridictions?|instances|instanz\w*|istanz[ae]|pretor[ei])"
)


def _plain(sentence: str) -> str:
    return _MARKDOWN_RE.sub("", sentence).strip()


# Advice to the lawyer states no rule: « Il faut obtenir le détail des
# frais », « Il est prudent de déposer un mémoire ventilé », « Pour le tort
# moral, documenter les conditions », « Relever immédiatement l'échéance »,
# « Les examiner avec la cliente ». A condition (« il faut que la détention
# soit illicite ») is a rule.
_ADVICE_VERBS = (
    # fr: the infinitive a memo's advice opens with.
    "examiner documenter v[ée]rifier r[ée]unir rassembler recueillir "
    "collecter obtenir demander solliciter r[ée]clamer produire joindre "
    "annexer conserver garder noter relever surveiller suivre calculer "
    "chiffrer motiver justifier prouver formuler r[ée]diger pr[ée]parer "
    "contr[ôo]ler consulter contacter informer discuter [ée]valuer "
    "anticiper pr[ée]server clarifier identifier lister pr[ée]voir "
    "planifier envisager privil[ée]gier [ée]viter veiller faire prendre "
    "transmettre soumettre [ée]tablir fournir d[ée]poser compl[ée]ter "
    "d[ée]tailler ventiler rechercher interroger recenser reconstituer "
    "constituer pr[ée]senter distinguer "
    # en
    "examine document verify gather collect obtain request keep note "
    "prepare check consider record establish"
).split()
# Italian infinitives, with the pronoun they may carry (« esaminarli »).
# Scorer v2 adds the verbs of the advice the 2026-12 audit found listed
# (« Mitigazione: ricostruire subito le entrate »).
_ADVICE_VERBS_IT = (
    "esaminar documentar verificar raccoglier ottener chieder produrr "
    "conservar preparar controllar valutar formular annotar calcolar "
    "stabilir fornir depositar "
    "ricostruir acquisir richieder allegar segnalar quantificar reperir "
    "predisporr monitorar sorvegliar contattar informar accertar chiarir "
    "elencar evitar far"
).split()
# German advice in the infinitive (scorer v2): the verb last and no finite
# verb before it (« Originaldaten (Zeiterfassung, E-Mails) sichern. »,
# « Den vollständigen Saldo vor Unterzeichnung prüfen. »). With a finite
# verb the sentence says what someone does or must do (« Die Klägerin muss
# den Schaden beweisen », « Das Gericht wird die Angaben prüfen »).
_DE_ADVICE_VERBS = (
    "prüfen pruefen überprüfen ueberpruefen sichern sammeln einholen "
    "anfordern beschaffen dokumentieren festhalten notieren klären klaeren "
    "abklären abklaeren beachten vorbereiten zusammenstellen zusammentragen "
    "aufbewahren kontrollieren verifizieren erfassen auflisten ermitteln "
    "berechnen beziffern rekonstruieren nachfragen erfragen besprechen"
).split()
_DE_FINITE_RE = re.compile(
    r"\b(?:ist|sind|war|waren|wird|werden|wurde|wurden|würde|würden|hat"
    r"|haben|hatte|hatten|muss|müssen|musste|mussten|kann|können|konnte"
    r"|könnte|könnten|soll|sollen|sollte|sollten|darf|dürfen|durfte|will"
    r"|wollen|mag|möchte|lässt|lassen|bleibt|bleiben|gilt|gelten|steht"
    r"|stehen|geht|gehen|liegt|liegen|empfiehlt|empfehlen)\b",
    re.IGNORECASE,
)
_DE_ADVICE_RE = re.compile(
    rf"\b(?:{'|'.join(_DE_ADVICE_VERBS)})\s*[.!]?\s*$", re.IGNORECASE
)


def _german_advice(clause: str) -> bool:
    """Whether ``clause`` is German advice in the infinitive: it ends with
    an advice verb and holds no finite verb."""
    return bool(
        _DE_ADVICE_RE.search(clause) and not _DE_FINITE_RE.search(clause)
    )


_ADVICE_RE = re.compile(
    r"^(?:[^,;:]{0,60},\s*)?(?:"
    r"il\s+(?:faut(?!\s+qu)|convient(?!\s+qu)|est\s+(?:\w+\s+)?"
    r"(?:prudent|recommand[ée]|conseill[ée]|utile|indiqu[ée]|pr[ée]f[ée]rable"
    r"|opportun))\b|nous\s+recommandons\b|il\s+ne\s+faut\s+(?:\w+\s+)?pas\b"
    r"|es\s+(?:empfiehlt\s+sich|ist\s+(?:\w+\s+)?(?:ratsam|angezeigt"
    r"|empfehlenswert|sinnvoll))\b|wir\s+empfehlen\b"
    r"|(?:occorre|conviene|bisogna|si\s+raccomanda)\b(?!\s+che)"
    r"|[èe]\s+(?:\w+\s+)?(?:opportuno|consigliabile|prudente|raccomandato"
    r"|utile)\b"
    r"|it\s+is\s+(?:\w+\s+)?(?:advisable|prudent|recommended|useful)\b"
    r"|we\s+recommend\b"
    r"|(?:(?:les|le|la|l['\N{RIGHT SINGLE QUOTATION MARK}]|leur|lui|en|y"
    r"|s['\N{RIGHT SINGLE QUOTATION MARK}]|se)\s*)?"
    rf"(?:{'|'.join(_ADVICE_VERBS)})\b"
    rf"|(?:{'|'.join(_ADVICE_VERBS_IT)})(?:e|l[aeio]|ne|gli)\b)",
    re.IGNORECASE,
)
# Advice put as what someone should do (research 61): « La cliente devrait
# reconstituer ses recettes… ». Only verbs of gathering and checking: « La
# cliente devrait obtenir une indemnité » states the law.
_SHOULD_VERBS = (
    "reconstituer r[ée]unir rassembler recueillir collecter documenter "
    "v[ée]rifier examiner contr[ôo]ler produire conserver garder pr[ée]parer "
    "chiffrer consulter demander solliciter fournir noter relever lister "
    "identifier"
).split()
_SHOULD_RE = re.compile(
    r"\b(?:devrai(?:t|ent)|dovrebbero|dovrebbe|should)\s+(?:d['\N{RIGHT SINGLE QUOTATION MARK}]abord\s+"
    r"|encore\s+|donc\s+|first\s+|also\s+|anche\s+)?"
    rf"(?:{'|'.join(_SHOULD_VERBS)}"
    r"|gather|collect|document|verify|check|examine|prepare|keep"
    r"|raccoglier\w*|documentar\w*|verificar\w*|esaminar\w*|conservar\w*)\b",
    re.IGNORECASE,
)
# What the client or the reader « peut » gather is advice (research 62:
# « La cliente peut réunir relevés et agendas », « Sie können die Belege
# sammeln »). With any other subject it is a right the law gives: « La
# partie plaignante peut documenter son dommage par tout moyen de preuve »,
# « Le lésé peut réunir ses prétentions civiles et pénales dans une seule
# demande » state the law. Only verbs of gathering papers (not
# « conserver »: « La cliente peut conserver l'indemnité »; not
# « demander »: « La cliente peut demander une indemnité »).
_MAY_VERBS = (
    "reconstituer r[ée]unir rassembler recueillir collecter documenter lister"
).split()
_READER_SUBJECT = (
    r"(?:(?:la|le|l['\N{RIGHT SINGLE QUOTATION MARK}]|notre|votre|il|lo|the|our|your|die|der|unsere?"
    r"|ihre?)\s*)?(?:client(?:e|es|s)?|clienti|mandant(?:e|es|s|in|en)?"
    r"|klient(?:in|en)?|assistit[oa])|vous|you|(?-i:Sie)"
)
_MAY_RE = re.compile(
    rf"^(?:[^,;:]{{0,60}},\s*)?(?:{_READER_SUBJECT})\s+(?:peu(?:t|vent)|pouvez"
    r"|pourr\w*|pu[oò]|possono|potete|can|may|could|kann|k[öo]nn(?:en|te|ten))"
    r"\s+(?:d['\N{RIGHT SINGLE QUOTATION MARK}]abord\s+|encore\s+|aussi\s+|d[ée]j[àa]\s+|also\s+"
    r"|already\s+|anche\s+|gi[àa]\s+)?"
    rf"(?:(?:{'|'.join(_MAY_VERBS)}|gather|collect|document|raccoglier\w*"
    r"|documentar\w*)\b|(?:\S+\s+){0,8}?(?:sammeln|zusammentragen"
    r"|zusammenstellen|dokumentieren)\b)",
    re.IGNORECASE,
)
# What remains to check (research 61): « Une compensation doit être
# examinée poste par poste », « Les revenus perdus doivent être
# documentés » (research 64), « Die Kosten sind zu prüfen ». It asserts
# nothing about the authority or the time limit it names (« La voie et
# l'autorité exactes doivent être contrôlées sur la décision reçue »), but
# for what an authority must examine (« Les prétentions doivent être
# examinées d'office »: :data:`_BY_AUTHORITY_RE`). « Le dommage doit être
# établi » states the law.
_TO_CHECK_RE = re.compile(
    r"\b(?:doi(?:t|vent)|devront|devra|deve|devono|must|should)\s+(?:encore\s+|donc\s+"
    r"|still\s+|ancora\s+)?(?:[êe]tre|essere|be)\s+(?:\w+\s+)?"
    r"(?:examin|v[ée]rifi|contr[ôo]l|confirm|clarifi|document|esaminat"
    r"|verificat|controllat|chiarit|documentat|checked|verified|examined"
    r"|confirmed|clarified|documented)\w*"
    r"|\b(?:ist|sind|bleibt|bleiben)\s+(?:\w+\s+){0,6}?(?:zu\s+pr[üu]fen"
    r"|abzukl[äa]ren|zu\s+kl[äa]ren|zu\s+[üu]berpr[üu]fen|zu\s+verifizieren"
    r"|zu\s+dokumentieren"
    # Scorer v2: « Die Belege sind zu sichern », « … sind einzuholen ».
    r"|zu\s+sichern|zu\s+sammeln|zu\s+beschaffen|zu\s+notieren"
    r"|einzuholen|anzufordern|festzuhalten|zusammenzustellen"
    r"|aufzubewahren)\b"
    r"|\bvanno\s+(?:\w+\s+)?(?:verificat|esaminat|controllat|documentat)\w*"
    r"|\bva\s+(?:\w+\s+)?(?:verificat|esaminat|controllat|documentat)\w*",
    re.IGNORECASE,
)
# What an authority must do states the law: « examinées d'office »,
# « vérifiées par l'autorité », « von Amtes wegen zu prüfen ».
_BY_AUTHORITY_RE = re.compile(
    r"\bd['\N{RIGHT SINGLE QUOTATION MARK}]office\b|\bvon\s+amtes\s+wegen\b|\bd['\N{RIGHT SINGLE QUOTATION MARK}]ufficio\b"
    r"|\bex\s+officio\b|\bof\s+its\s+own\s+motion\b"
    r"|\b(?:par|by|durch|da)\s+(?:l['\N{RIGHT SINGLE QUOTATION MARK}]|le\s+|la\s+|les\s+|the\s+|das\s+|die\s+"
    r"|den\s+|il\s+|la\s+|lo\s+)?"
    rf"(?:{_COURT_WORD}|autorit\w*|minist[èe]re\s+public|procureur\w*"
    r"|beh[öo]rde\w*|staatsanwalt\w*|ministero\s+pubblico|procurator\w*"
    r"|authorit\w*|prosecut\w*)\b",
    re.IGNORECASE,
)
# Court-appointed counsel (« défense d'office », « difensore d'ufficio »,
# research 61) names a lawyer, not something an authority does.
_APPOINTED_COUNSEL_RE = re.compile(
    r"\b(?:d[ée]fen(?:se|seur|seure)|avocate?|conseil|difes[ao]|difensore"
    r"|avvocat[oa]|patrocinatore)\s+(?:(?:commise?|d[ée]sign[ée]e?|nomm[ée]e?"
    r"|designat[oa]|nominat[oa])\s+)?d['\N{RIGHT SINGLE QUOTATION MARK}](?:office|ufficio)\b",
    re.IGNORECASE,
)
# A pointer to another part of the memo (« Les délais et leurs points de
# départ sont détaillés ci-dessous », research 68; « Les détails de
# computation et les féries sont exposés dans la procédure », research 62):
# it states nothing.
_CROSS_REFERENCE_RE = re.compile(
    r"\b(?:sont|est|seront|sera|figurent|figure)\s+(?:\w+\s+)?"
    r"(?:d[ée]taill|expos|pr[ée]sent|indiqu|d[ée]crit|r[ée]capitul|trait|repris"
    r"|list)\w*\s+(?:ci-dessous|ci-apr[èe]s|ci-dessus|plus\s+(?:bas|haut|loin)"
    r"|dans\s+(?:la|les|le)\s+(?:section|partie|rubrique|proc[ée]dure|tableau"
    r"|chapitre|calcul|suite|[ée]tapes?)\w*)"
    r"|\b(?:sind|ist|werden|wird)\s+(?:\w+\s+){0,3}?(?:unten|oben|nachstehend"
    r"|nachfolgend|im\s+abschnitt\s+\w+|im\s+verfahren)\s+(?:\w+\s+){0,2}"
    r"(?:dargestellt|aufgef[üu]hrt|erl[äa]utert|beschrieben|dargelegt|behandelt)"
    r"|\b(?:sono|è|vengono|viene)\s+(?:\w+\s+)?(?:illustrat|indicat|descritt"
    r"|riportat|espost|dettagliat|elencat)\w*\s+(?:di\s+seguito|qui\s+sotto"
    r"|sotto|sopra|nella\s+(?:sezione|procedura|parte))"
    r"|\b(?:are|is)\s+(?:\w+\s+)?(?:set\s+out|described|detailed|listed"
    r"|explained|shown|given)\s+(?:below|above|in\s+the\s+(?:section"
    r"|procedure|table))\b",
    re.IGNORECASE,
)
# A fact still unknown (« La part éventuellement excessive n'est pas encore
# connue », research 66; « Aucun montant de perte de gain ne peut
# actuellement être chiffré », research 61; « leur départ reste à
# déterminer »): no rule. Not « n'est pas établi », a finding on the facts,
# nor what the law, the courts or a fault settle or leave open (« Le taux
# journalier n'est pas précisé par la loi », « La responsabilité de l'État
# n'est pas déterminée par la faute de ses agents »): « déterminé » and
# « précisé » (« bestimmt », « determinato », « determined ») say a fact is
# unknown only when the file or the sources lack it (« pas encore », « à ce
# stade », « dans le dossier », « par la cliente », « par les sources »).
_NOT_BY_RULE = (
    r"(?!\w*\s+(?:par|selon|dans|en\s+vertu\s+d\w*|du|des|de|d['\N{RIGHT SINGLE QUOTATION MARK}]|dalla|dal"
    r"|nella|nel|by|in|under|to)\s*(?:la\s+|le\s+|les\s+|l['\N{RIGHT SINGLE QUOTATION MARK}]|the\s+|il\s+|lo\s+"
    r"|sa\s+|son\s+|ses\s+|leur\s+|its\s+|their\s+)?(?:lois?\b|l[ée]gislat"
    r"|jurisprudence|faute|code|r[èe]gle|ordonnance|convention|constitution"
    r"|ordre\s+juridique|droit\b|tribuna|juge"
    r"|legge|giurisprudenza|colpa|law\b|case\s+law|statute|fault|courts?\b"
    r"|rules?\b))"
)
_IN_THE_FILE = (
    r"(?=\w*\s+(?:[àa]\s+ce\s+(?:stade|jour)|en\s+l['\N{RIGHT SINGLE QUOTATION MARK}][ée]tat"
    r"|pour\s+l['\N{RIGHT SINGLE QUOTATION MARK}]instant|actuellement|ici\b|(?:dans|par)\s+(?:la\s+question"
    r"|le\s+dossier|les\s+pi[èe]ces|la\s+demande|l['\N{RIGHT SINGLE QUOTATION MARK}][ée]nonc[ée]|les\s+faits"
    r"|les\s+sources|les\s+d[ée]cisions)|par\s+(?:la\s+|le\s+|l['\N{RIGHT SINGLE QUOTATION MARK}]|notre\s+"
    r"|votre\s+)?(?:client|mandant)|in\s+questa\s+fase|allo\s+stato"
    r"|(?:nel|dal)\s+fascicolo|(?:nella|dalla)\s+domanda|(?:dalla|dal)\s+cliente"
    r"|(?:dalle|nelle)\s+(?:fonti|decisioni)|at\s+this\s+stage|in\s+the\s+file"
    r"|(?:by|in)\s+the\s+(?:question|sources|decisions)|by\s+the\s+client))"
)
_UNKNOWN_RE = re.compile(
    r"\b(?:n['\N{RIGHT SINGLE QUOTATION MARK}]\s*(?:est|sont)|ne\s+(?:sont|est))\s+(?:pas\s+)?"
    r"(?:(?:encore|actuellement)\s+(?:connu|chiffr|quantifi|d[ée]termin"
    rf"|pr[ée]cis)\w*{_NOT_BY_RULE}|(?:connu|chiffr|quantifi)\w*{_NOT_BY_RULE}"
    rf"|(?:d[ée]termin|pr[ée]cis)\w*{_IN_THE_FILE})"
    r"|\b(?:est|sont|reste(?:nt)?|demeure(?:nt)?)\s+(?:encore\s+)?inconnu\w*"
    rf"{_NOT_BY_RULE}"
    r"|\bne\s+peu(?:t|vent)\s+(?:pas\s+)?(?:encore\s+|actuellement\s+)?"
    r"(?:pas\s+)?[êe]tre\s+(?:chiffr|quantifi|calcul|d[ée]termin"
    rf"|tenu\w*\s+pour\s+acquis)\w*(?!\w*\s+qu){_NOT_BY_RULE}"
    r"|\breste(?:nt)?\s+(?:encore\s+)?[àa]\s+(?:d[ée]terminer|pr[ée]ciser"
    r"|chiffrer|[ée]tablir|clarifier|confirmer|v[ée]rifier)\b"
    r"|\b(?:ist|sind)\s+(?:noch\s+nicht\s+(?:bekannt|beziffert|bestimmt)"
    r"|nicht\s+(?:bekannt|beziffert)|(?:noch\s+)?unbekannt)\b"
    r"|\bsteh(?:t|en)\s+noch\s+nicht\s+fest\b"
    r"|\bbleib(?:t|en)\s+(?:noch\s+)?(?:offen|zu\s+bestimmen|zu\s+kl[äa]ren)\b"
    r"|\bnon\s+(?:è|sono)\s+(?:ancora\s+(?:not[oaie]|quantificat\w*"
    rf"|determinat\w*)|not[oaie]|quantificat\w*){_NOT_BY_RULE}"
    rf"|\bnon\s+(?:è|sono)\s+determinat\w*{_IN_THE_FILE}"
    r"|\bresta(?:no)?\s+da\s+(?:determinare|precisare"
    r"|quantificare|stabilire|chiarire|verificare)\b"
    r"|\b(?:is|are)\s+not\s+(?:yet\s+(?:known|quantified|determined)|known"
    rf"|quantified)\b{_NOT_BY_RULE}|\b(?:is|are)\s+not\s+determined{_IN_THE_FILE}"
    r"|\bremains?\s+to\s+be\s+(?:determined|quantified|established"
    r"|clarified|confirmed)\b",
    re.IGNORECASE,
)
# What the memo itself does not do (« Ces bases et postes ne sont pas
# additionnés ici », research 68).
_NOT_HERE_RE = re.compile(
    r"\b(?:pas|nicht|non|not)\s+(?:\w+\s+)?(?:additionn|cumul|addiert"
    r"|summiert|sommat|added|combined|totall?ed)\w*\s+(?:ici|hier|qui|here)\b",
    re.IGNORECASE,
)
# A point said to need its own examination (« Les conséquences concrètes
# exigent un examen séparé », research 64; « … nécessitent une vérification
# spécialisée », research 67): nothing more follows. « La réduction exige un
# examen des circonstances » goes on and is listed.
_NEEDS_REVIEW_RE = re.compile(
    r"\b(?:exige\w*|n[ée]cessit\w*|requi[eè]r\w*|appell?e\w*|m[ée]rit\w*"
    r"|erforder\w*|bedarf|bed[üu]rfen|verlang\w*|richied\w*|merit\w*"
    r"|requires?|calls?\s+for|needs?|warrants?)\s+(?:un|une|eine[rn]?|un[ao]?"
    r"|an?)\s+(?:\w+\s+)?(?:examen|v[ée]rification|analyse|pr[üu]fung"
    r"|abkl[äa]rung|esame|verifica|analisi|review|examination|check"
    r"|analysis)(?:\s+(?:s[ée]par[ée]e?|distincte?|sp[ée]cialis[ée]e?"
    r"|particuli[èe]re?|approfondie?|compl[ée]mentaire|individuelle?"
    r"|concr[èe]te?|gesondert\w*|separat\w*|vertieft\w*|separat[oa]"
    r"|specific[oa]|approfondit[oa]|separate|specific|specialist|further"
    r"|detailed))?\s*[.!]?\s*$",
    re.IGNORECASE,
)
# What makes a sentence a legal claim even when it gives advice or speaks
# of the sources: a time limit (« Il faut agir dans le délai de recours »,
# « dans les dix jours »; not « chiffrer les jours indemnisables »), a
# figure, a reference, the courts or an authority (« Déposer la demande
# auprès du Ministère public »: the forum).
_TIME_LIMIT_RE = re.compile(
    r"\b(?:d[ée]lais?|prescri\w*|p[ée]rim\w*|frist\w*|verj[äa]hr\w*"
    r"|verwirk\w*|termin[ei]|perent\w*|deadlines?|time[- ]limits?"
    r"|limitation)\b",
    re.IGNORECASE,
)
# A time limit the authority sets, of no length (« répondre dans le délai
# fixé », « innert der angesetzten Frist », research 61 and 62): no rule a
# source could ground.
_SET_LIMIT_RE = re.compile(
    r"\b(?:d[ée]lais?|frist\w*|termin[ei]|time[- ]limits?|deadlines?)\s+"
    r"(?:fix[ée]e?s?|impartie?s?|accord[ée]e?s?|indiqu[ée]e?s?|angesetzt\w*"
    r"|gesetzt\w*|fissat[oi]|assegnat[oi]|set|given)\b"
    r"|\b(?:angesetzt|gesetzt)\w*\s+frist\w*",
    re.IGNORECASE,
)
_DURATION_WORDS = (
    r"(?:jours?|semaines?|mois|ans|ann[ée]es?|tage?n?|wochen|monate?n?"
    r"|jahre?n?|giorni|settimane|mesi|anni|days?|weeks?|months?|years?)"
)
_DURATION_WORD_RE = re.compile(rf"\b{_DURATION_WORDS}\b", re.IGNORECASE)
_WITHIN_RE = re.compile(
    r"\b(?:dans|d[èe]s|sous|within|innert|binnen|innerhalb|entro)\s+"
    rf"(?:\S+\s+){{0,2}}?{_DURATION_WORDS}\b",
    re.IGNORECASE,
)
_AUTHORITY_RE = re.compile(
    rf"\b(?:{_COURT_WORD}|autorit\w*|minist[èe]re\s+public|procureur\w*"
    r"|police|beh[öo]rde\w*|staatsanwalt\w*|ministero\s+pubblico"
    r"|procurator\w*|polizia|authorit\w*|prosecut\w*)\b",
    re.IGNORECASE,
)
# A sentence about the sources (« Les sources ne tranchent pas le cumul
# des réparations »): what the memo could not find, not a rule.
_ABOUT_SOURCES_RE = re.compile(
    r"^(?:(?:les|the|die|le)\s+(?:\w+\s+)?(?:sources|quellen|fonti)\b"
    r"|(?:aucune|nessuna|keine|none)\s+(?:(?:des|delle|der|of\s+the)\s+)?"
    r"(?:sources?|fonti|quellen)\b)",
    re.IGNORECASE,
)
# A sentence about the decisions the one before cites (« Ces affaires
# concernaient des dépenses de défense »): that citation backs it.
_ABOUT_CITED_RE = re.compile(
    r"^(?:ces|cette|ce|ces\s+deux|diese[rsnm]?|queste?|questi|these|this"
    r"|those)\s+(?:\w+\s+)?(?:affaires?|d[ée]cisions?|arr[êe]ts?"
    r"|jugements?|esp[èe]ces?|pr[ée]c[ée]dents?|cas|entscheide?|urteile?"
    r"|f[äa]lle|fall|decisioni|sentenze|cause|casi|precedenti|cases?"
    r"|judgments?|rulings?)\b",
    re.IGNORECASE,
)


def _hard_content(sentence: str) -> bool:
    """Whether ``sentence`` holds a figure, a reference or a word of case
    law: what no pointer, unknown fact or check to make holds."""
    return bool(
        re.search(r"\d", sentence)
        or _CASE_LAW_RE.search(sentence)
        or _CASE_LAW_CLAIM_RE.search(sentence)
        or find_references(sentence)
    )


def _legal_content(sentence: str) -> bool:
    """Whether ``sentence`` holds a figure, a time limit, a reference, a
    court, an authority or a word of case law."""
    return bool(
        _hard_content(sentence)
        or _TIME_LIMIT_RE.search(_SET_LIMIT_RE.sub(" ", sentence))
        or _WITHIN_RE.search(sentence)
        or (
            number_word_values(sentence) and _DURATION_WORD_RE.search(sentence)
        )
        or _AUTHORITY_RE.search(sentence)
    )


# Clauses of one sentence (« La part n'est pas encore connue ; les intérêts
# doivent être demandés »), and a label before a colon (« Pour y parer : »,
# « Mitigation: »).
_CLAUSE_RE = re.compile(r"\s*[;:]\s+")
_LABEL_HEAD_RE = re.compile(r"^([^;:]*?)\s*:\s+\S")
MAX_LABEL_WORDS = 3
# A label states nothing: the remedy of a risk (``risk.mitigation``,
# « Mitigation: »), a heading (« Risque : », « À vérifier : », « Hinweis: »,
# « Nota: », « Note: », « Estimation : », a scenario's letter), a purpose or
# a topic (« Pour le tort moral : », « Quant aux frais : »), on folded text.
# Any other first clause is checked like the rest: « L'indemnité est
# exclue : », « Die Klage verjährt: », « Indemnité due : » state the law.
_HEADINGS = (
    # fr
    r"risques?|remarques?|notes?|nota(?:\s+bene)?|n\.?\s?b\.?|attention"
    r"|important|conseils?|recommandations?|parades?|mitigation|attenuation"
    r"|exemples?|conclusions?|resume|bilan|strategie|estimations?"
    r"|avertissement|rappel|observations?|precisions?|options?|pistes?"
    r"|preuves?|pieces?|prochaines?\s+etapes?|points?\s+ouverts?"
    r"|points?\s+d['\N{RIGHT SINGLE QUOTATION MARK}]attention|en\s+(?:pratique|resume|bref|somme)|concretement"
    # de
    r"|risik(?:o|en)|hinweise?|bemerkungen?|anmerkungen?|achtung|vorsicht"
    r"|wichtig|empfehlungen?|gegenma(?:ss|ß)nahmen?|abhilfe|fazit|beispiele?"
    r"|strategie|schatzung|zusammenfassung|beweise?|belege"
    r"|nachste[rn]?\s+schritte?|offene\s+punkte|in\s+der\s+praxis|konkret"
    # it
    r"|rischi?o?|osservazion[ei]|attenzione|avvertenza|importante"
    r"|raccomandazion[ei]|rimedi?o?|mitigazione|esempi?o?|conclusion[ei]"
    r"|strategia|stima|prov[ae]|prossimi\s+passi|punti\s+aperti"
    r"|in\s+(?:pratica|sintesi)|concretamente"
    # en
    r"|risks?|remarks?|caution|caveat|warning|recommendations?|remedy"
    r"|examples?|strategy|estimate|evidence|summary|next\s+steps?"
    r"|open\s+points|in\s+(?:practice|short)"
)
_LABEL_RE = re.compile(
    r"^(?:"
    # A purpose or a topic: « Pour y parer », « Per ovviare », « Zur Höhe ».
    r"(?:pour|afin\s+d|quant\s+aux?|s['\N{RIGHT SINGLE QUOTATION MARK}]agissant\s+d|concernant"
    r"|en\s+ce\s+qui\s+concerne|fur|zur|zum|bezuglich|hinsichtlich"
    r"|betreffend|per|quanto\s+a|riguardo\s+a|for|to|as\s+(?:to|for)"
    r"|regarding|concerning)\b.*"
    # What remains to do: « À vérifier », « Zu prüfen », « Da verificare ».
    r"|(?:a|da)\s+(?:verifier|controler|examiner|noter|retenir|prevoir"
    r"|clarifier|preciser|confirmer|documenter|eviter|surveiller|verificare"
    r"|controllare|notare|chiarire|evitare|documentare)"
    r"|(?:noch\s+)?zu\s+(?:prufen|beachten|klaren|verifizieren|dokumentieren"
    r"|vermeiden)"
    # A heading, alone or with its complement (« Risque principal »,
    # « Hinweis zur Frist »).
    rf"|(?:{_HEADINGS})(?:\s+(?:principale?|majeure?|importante?|essentielle?"
    r"|cles?|haupt\w*|wichtig\w*|maggiore|main|key|major)"
    r"|\s+(?:de|d['\N{RIGHT SINGLE QUOTATION MARK}]|du|des|sur|pour|zur?|zum|der|bei|fur|di|del\w*|su|of"
    r"|on|for)\b.*)?"
    # A scenario's letter (« A : », « B/C : »).
    r"|[a-h](?:\s*[/,-]\s*[a-h])*"
    r")$"
)


def _label_key(text: str) -> str:
    """``text`` folded, without markdown or end punctuation, for matching
    a label."""
    return " ".join(fold(_plain(text)).strip(" *_-•.").split())


def _is_label(clause: str, titles: frozenset[str]) -> bool:
    """Whether ``clause``, before a colon, is a label: a heading, the
    remedy of a risk, a purpose, a topic, or one of ``titles`` (the memo's
    issue questions and amount labels, :func:`_label_key`)."""
    key = _label_key(clause)
    if key in titles:
        return True
    return bool(
        len(clause.split()) <= MAX_LABEL_WORDS
        and not _hard_content(clause)
        and _LABEL_RE.match(key)
    )


def _clause_needs_no_source(clause: str) -> bool:
    """Whether ``clause`` asserts no rule: advice, a sentence about the
    sources, a pointer to another part of the memo, a fact still unknown, a
    point left for its own examination, or a check still to make."""
    if _BY_AUTHORITY_RE.search(_APPOINTED_COUNSEL_RE.sub(" ", clause)):
        return False
    if _hard_content(clause):
        return False
    if (
        _CROSS_REFERENCE_RE.search(clause)
        or _UNKNOWN_RE.search(clause)
        or _NOT_HERE_RE.search(clause)
        or _NEEDS_REVIEW_RE.search(clause)
        or _TO_CHECK_RE.search(clause)
    ):
        return True
    return bool(
        (
            _ADVICE_RE.match(clause)
            or _german_advice(clause)
            or _SHOULD_RE.search(clause)
            or _MAY_RE.match(clause)
            or _ABOUT_SOURCES_RE.match(clause)
        )
        and not _legal_content(clause)
    )


def _needs_no_source(
    sentence: str, after_citation: bool, titles: frozenset[str] = frozenset()
) -> bool:
    """Whether ``sentence`` is no legal assertion: every clause of it
    advice, a sentence about the sources, a pointer to another part of the
    memo, a fact still unknown or a check still to make, holding no
    figure, reference or case law (advice and sentences about the sources
    no time limit, court or authority either), after a label before a
    colon (:func:`_is_label`, ``titles`` the memo's own); or a sentence
    about the decisions the sentence before it cites."""
    if after_citation and _ABOUT_CITED_RE.match(sentence):
        return True
    clauses = [c for c in _CLAUSE_RE.split(sentence) if c.strip()]
    head = _LABEL_HEAD_RE.match(sentence)
    if len(clauses) > 1 and head and _is_label(head.group(1), titles):
        clauses = clauses[1:]
    return all(_clause_needs_no_source(clause) for clause in clauses)


# A number written in a sentence.
_FIGURE_RE = re.compile(rf"(?<![\d.,'\u2019])(?:{NUMBER_PATTERN})")


def _calculation_figures(memo: dict[str, Any]) -> frozenset[float]:
    """The figures of the memo's verified calculation: its totals, and each
    line's quantity, rates and amounts."""
    calculation = _calculation(memo)
    if not calculation or not calculation.get("determined", True):
        return frozenset()
    figures: set[float] = set()

    def note(value: Any) -> None:
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            figures.add(round(float(value), 2))

    for name in ("low", "high"):
        note(calculation.get(name))
    for component in calculation.get("components") or []:
        for name in ("quantity", "quantity_high", "low", "high"):
            note(component.get(name))
        for name in ("rate", "low_rate"):
            rate = component.get(name)
            if isinstance(rate, dict):
                note(rate.get("amount"))
    return frozenset(figures)


def _restates_calculation(sentence: str, figures: frozenset[float]) -> bool:
    """Whether ``sentence`` only restates the verified calculation, which
    cites its own sources (« Les quelque 137 jours donnent ainsi un repère
    brut de CHF 27'400, non une estimation ferme », research 68): each of
    its numbers is a figure of the calculation, and it holds no reference,
    case law, court, authority or time limit."""
    tokens = [match.group(0) for match in _FIGURE_RE.finditer(sentence)]
    if not figures or not tokens:
        return False
    if (
        find_references(sentence)
        or _CASE_LAW_RE.search(sentence)
        or _CASE_LAW_CLAIM_RE.search(sentence)
        or _AUTHORITY_RE.search(sentence)
        or _TIME_LIMIT_RE.search(sentence)
    ):
        return False
    return all(
        any(
            abs(value - figure) <= 0.5
            for value in number_values(token)
            for figure in figures
        )
        for token in tokens
    )


def _assertions(
    text: str,
    ignored: set[str],
    figures: frozenset[float] = frozenset(),
    titles: frozenset[str] = frozenset(),
) -> list[str]:
    found: list[str] = []
    after_citation = False
    for start, end in sentence_spans(text):
        sentence = text[start:end]
        cited = bool(MARKER_RE.search(sentence))
        if cited:
            after_citation = True
            continue
        plain = _plain(sentence)
        if not (
            plain.endswith((":", "?"))
            or len(plain.split()) < MIN_STATEMENT_WORDS
            or normalize(plain) in ignored
            or _needs_no_source(plain, after_citation, titles)
            or _restates_calculation(plain, figures)
        ):
            found.append(plain)
        after_citation = False
    return found


# The engine's own statements (``lr_research.i18n``), in every language.
_STATEMENT_KEYS = (
    "statement.no_decision_issue",
    "statement.decisions_not_read",
    "statement.no_decision_memo",
    "statement.no_sources",
    "statement.issue_not_analysed",
)
_LANGUAGES = ("fr", "de", "it", "en")


def engine_statements() -> list[str]:
    """The statements the engine inserts, in every language: never the
    model's assertions."""
    found: list[str] = []
    for key in _STATEMENT_KEYS:
        for language in _LANGUAGES:
            try:
                found.append(t(key, language))
            except KeyError:  # pragma: no cover - a key the engine dropped
                continue
    return found


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _calculation(memo: dict[str, Any]) -> dict[str, Any]:
    return _dict(_dict(memo.get("amounts")).get("calculation"))


def unsupported_statements(
    memo: dict[str, Any], statements: list[str] | None = None
) -> list[str]:
    """List the memo's legal assertions that cite no source, by the frozen
    rules.

    The engine's fields are read as ``lr_research.verifying`` read them at
    111c11e: the sentences of the short answer, the issue analyses, the
    amounts summary and the risks one by one; an issue's conclusion when
    the issue cites nothing; arguments, amount items and procedure steps
    without citations as a whole; each scenario outcome without citations.
    Scorer v2 also reads, sentence by sentence, the reasons of the chances
    and of the confidence, the conclusions, the next action and each next
    step without citations (action and deadline), and the calculation's
    text when it cites nothing. Sentences that state no rule (advice, checks
    to make, unknown facts, pointers, labels, the engine's statements, an
    undetermined amount's text, a restated calculation) are left out as
    the module docstring says.

    Parameters
    ----------
    memo
        A stored memo (``LegalResearch.result``), of any engine version.
    statements
        The engine's statements to leave out; by default
        :func:`engine_statements`.

    Returns
    -------
    list[str]
        Each unsupported sentence once, in the memo's order.
    """
    if statements is None:
        statements = engine_statements()
    ignored = {normalize(statement) for statement in statements}
    amounts = _dict(memo.get("amounts"))
    calculation = _calculation(memo)
    if calculation and not calculation.get("determined", True):
        ignored.add(normalize(_text(calculation.get("text"))))
    figures = _calculation_figures(memo)
    issues = [_dict(issue) for issue in _list(memo.get("issues"))]
    items = [_dict(item) for item in _list(amounts.get("items"))]
    titles = frozenset(
        key
        for key in [
            *(_label_key(_text(issue.get("question"))) for issue in issues),
            *(_label_key(_text(item.get("label"))) for item in items),
        ]
        if key
    )
    found: list[str] = []

    def add(texts: list[str]) -> None:
        for text in texts:
            if text and text not in found:
                found.append(text)

    def check(value: Any) -> list[str]:
        return _assertions(_text(value), ignored, figures, titles)

    add(check(memo.get("short_answer")))
    for issue in issues:
        add(check(issue.get("analysis")))
        if not issue.get("citations"):
            add(check(issue.get("conclusion")))
    add(check(amounts.get("summary")))
    for risk in _list(memo.get("risks")):
        add(check(risk))
    arguments = _dict(memo.get("arguments"))
    for side in ("for", "against"):
        for argument in _list(arguments.get(side)):
            argument = _dict(argument)
            if not argument.get("citations"):
                add([_plain(_text(argument.get("text")))])
    for item in items:
        if not item.get("citations"):
            label = f"{_text(item.get('label'))} : {_text(item.get('value'))}"
            add([_plain(label.strip(" :"))])
    for step in _list(memo.get("procedure")):
        step = _dict(step)
        if not step.get("citations"):
            text = " — ".join(
                part
                for part in (
                    _text(step.get("step")),
                    _text(step.get("details")),
                )
                if part
            )
            add([_plain(text)])
    assessment = _dict(memo.get("assessment"))
    for scenario in _list(assessment.get("scenarios")):
        scenario = _dict(scenario)
        if not scenario.get("citations") and scenario.get("outcome"):
            add([_plain(_text(scenario.get("outcome")))])
    # Scorer v2: the fields the engine's list never read.
    for name in ("chances", "confidence"):
        add(check(_dict(assessment.get(name)).get("reason")))
    for conclusion in _list(memo.get("conclusions")):
        add(check(conclusion))
    for step in [
        _dict(assessment.get("next_action")),
        *(_dict(step) for step in _list(memo.get("next_steps"))),
    ]:
        if step and not step.get("citations"):
            add(check(step.get("action")))
            add(check(step.get("deadline")))
    if calculation.get("determined", True) and not calculation.get(
        "citations"
    ):
        add(check(calculation.get("text")))
    return found
