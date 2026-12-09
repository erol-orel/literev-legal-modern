"""The outcome of a decision: admitted, partly admitted, dismissed, ...

A court's operative part says what became of the appeal before it: « 1. Le
recours est rejeté dans la mesure où il est recevable. », « Die Beschwerde
wird teilweise gutgeheissen … Im Übrigen wird die Beschwerde abgewiesen »,
« Il ricorso è inammissibile », « au fond : l'admet partiellement ; »,
« dit que le recours est devenu sans objet ». :func:`decision_outcome`
reads those clauses and gives one of five outcomes:

- ``admitted``: « admis », « gutgeheissen », « accolto »;
- ``partly_admitted``: « partiellement admis », « admis en partie »,
  « teilweise » or « zum Teil gutgeheissen », « parzialmente accolto »,
  « accolto limitatamente », or admitted and dismissed for the rest
  (« pour le surplus », « im Übrigen », « per il resto »);
- ``dismissed``: « rejeté », « abgewiesen », « respinto » (also when part
  of the appeal is inadmissible: « rejeté dans la mesure où il est
  recevable »);
- ``inadmissible``: « irrecevable », « nicht eingetreten »,
  « inammissibile », « irricevibile »;
- ``moot``: « sans objet », « gegenstandslos », « privo d'oggetto ».

It fails closed: no outcome is better than a wrong one. Only the operative
part :func:`lr_legal.split_decision` finds is read (published ATF/BGE
extracts have none), accents and mojibake (« rejetÃ© ») are undone before
the clauses are matched, and once the appeal has been named:

- every clause that rules without naming anything else (« Au fond, il est
  rejeté. », « Per il resto è respinto. », « rejette celui de B ; ») counts;
  only a clause about costs or a side request (« La demande d'assistance
  judiciaire est rejetée ») is left out;
- a clause naming the appeal that says nothing the rules know (« prend acte
  du retrait du recours ») gives no outcome;
- « admis en la forme », « accolto in ordine », « déclare recevable »,
  « Auf die Berufung wird eingetreten » rule on admissibility, not on the
  merits, and what the court only records (« Es wird festgestellt, dass
  … », « prend acte ») rules on nothing;
- several appeals ruled differently (« Le recours de A est admis. Le
  recours de B est rejeté. », « Die Berufung wird abgewiesen. Die
  Anschlussberufung wird gutgeheissen. ») give no outcome, except the
  ordinary appeal and the subsidiary constitutional appeal of the same
  party, one of them inadmissible: the other one decides;
- « en tant que », « soweit », « in quanto » make a ruling partial only
  before what it covers (« in quanto ammissibile », « soweit darauf
  einzutreten ist »), not as a cause (« è irricevibile in quanto tardivo »);
  a moot appeal « en tant qu'il émane de B » is moot for one party only,
  and gives none;
- in an appeal or a criminal judgment, the claim (« Klage », « petizione »,
  the civil claim joined to the criminal case) is what the first instance
  ruled on: a clause on it does not decide, and an operative part that
  rules on nothing else gives none;
- the reading stops where the court restates a dispositif (« comme suit »,
  « en ce sens que », « wie folgt », « come segue », « statuant à
  nouveau », « Di conseguenza, … »), but a later « Confirme le jugement
  pour le surplus » is read;
- « admis » beside a judgment « confirmé pour le surplus » gives none (the
  appeal may have attacked only the points amended), « Annule le chiffre 5
  … Confirme le jugement pour le surplus » is ``partly_admitted`` and
  « Annule le chiffre 5 » alone gives none;
- an operative part longer than the window read gives none unless its
  closing (instructions on appeal, communication) is reached;
- after the closing, a new decree (« und erkennt sodann: », « Es wird
  erkannt: »: the Zurich « Beschluss » followed by its « Urteil ») starts
  a second set of rulings, which is read like the first, and the outcome
  gives none when it is not read; a clause after the closing that rules
  anew without one, or that announces a judgment to follow (« mit
  nachfolgendem Urteil »), gives none too; instructions and notes after
  the closing (deadlines, the Federal Court, a dissent) are not rulings.

First-instance judgments (convictions, acquittals), ECtHR judgments on the
merits (violation or not) and admissibility rulings that only declare an
application admissible have no outcome either.

:func:`decision_outcome` tells the two kinds of « no outcome » apart: no
operative part or no clause ruling on an appeal (``None``), or clauses that
rule but give no single outcome (an :class:`OutcomeRuling` whose
``outcome`` is ``None``). A court that classifies its own decisions (the
Geneva chambers' « résultat » field: ``ADMIS``, ``PARTIELMNT ADMIS``,
``REJETE``, ``IRRECEVABLE``, ``SANS OBJET``) is read with
:func:`outcome_from_label`, which only the first kind may fall back on.

Pure Python, unit-tested on trimmed real decisions.
"""

from __future__ import annotations

import re
import unicodedata

from dataclasses import dataclass
from enum import Enum

from .appeal_history import _clauses
from .structure import DecisionParts, split_decision

__all__ = [
    "DecisionOutcome",
    "OutcomeRuling",
    "decision_outcome",
    "outcome_from_label",
]


class DecisionOutcome(str, Enum):
    """What a decision did with the appeal (or claim) before it."""

    ADMITTED = "admitted"
    PARTLY_ADMITTED = "partly_admitted"
    DISMISSED = "dismissed"
    INADMISSIBLE = "inadmissible"
    MOOT = "moot"


@dataclass(frozen=True)
class OutcomeRuling:
    """What an operative part rules on the appeal, and its words.

    Parameters
    ----------
    outcome
        The decision's outcome; ``None`` when the operative part rules on
        an appeal but gives no single outcome (appeals ruled differently,
        a clause naming the appeal the rules cannot classify, an operative
        part cut off before its end).
    passage
        The operative clauses read, with the clause naming the appeal when
        a ruling only refers to it (« Reçoit l'appel … Le rejette. »).
    """

    outcome: DecisionOutcome | None
    passage: str


# Accents are undone before matching, one character for one, so that the
# positions found in the folded text are those of the clause as written.
_FOLDED = {
    code: decomposed[0]
    for code in range(0xC0, 0x250)
    if len(decomposed := unicodedata.normalize("NFD", chr(code))) > 1
}
# UTF-8 read as Latin-1 (« rejetÃ© »).
_MOJIBAKE_RE = re.compile("[ÂÃ][\u0080-¿]")


def _fold(text: str) -> str:
    """``text`` without accents (« rejeté » → « rejete »), same length."""
    return text.translate(_FOLDED)


# A word cut at a line break of the PDF (« Beschwerde- führerin »), not
# « Haupt- und Nebenpunkte ».
_LINE_BREAK_HYPHEN_RE = re.compile(
    r"(?<=[a-zäöüßàâçéèêëîïôûù])-\s+(?!(?:und|oder|bzw|sowie|et|ou|e|o)\b)"
    r"(?=[a-zäöüßàâçéèêëîïôûù])"
)


def _prepare(text: str) -> str:
    """The operative part with mojibake and line-break hyphens undone.

    UTF-8 read as Latin-1 is decoded again (« Ã© » → « é »), and words cut
    at a line break are joined (« Kläge- rin » → « Klägerin »).
    """

    def decode(match: re.Match[str]) -> str:
        try:
            return match[0].encode("latin-1").decode("utf-8")
        except UnicodeError:
            return match[0]

    return _LINE_BREAK_HYPHEN_RE.sub("", _MOJIBAKE_RE.sub(decode, text))


def _words(*alternatives: str) -> re.Pattern[str]:
    """Whole words or phrases, matched on folded text, any case."""
    return re.compile(
        r"(?<![\w-])(?:" + "|".join(alternatives) + r")(?![\w-])",
        re.IGNORECASE,
    )


# What the clause is about: the appeal, the claim, an ECtHR application,
# German compounds included (« Verfassungsbeschwerde », « Anschluss-
# berufung »). Not « Beschwerdeführer », « Beschwerdeverfahren »,
# « recourant », « SchKG-Klagen », « Einberufung », « la demande
# d'assistance judiciaire » or « la requête de mesures provisionnelles ».
_SUBJECT_RE = _words(
    r"recours",
    r"appels?",
    r"\w*beschwerden?",
    r"(?!(?:ein|ab)berufung)\w*berufung(?:en)?",
    r"\w*rekurse?",
    r"ricors[oi]",
    r"appell[oi]",
    r"reclam[oi]",
    r"revisionsgesuche?",
    r"klagen?",
    r"petizion[ei]",
    r"demandes? de revision",
    r"domand[ae] di revisione",
    r"requetes?(?!\s+(?:d['\u2019]|de\s|des\s|du\s|en\s|tendant|pour\s))",
    r"(?:the|this) applications?",
)
# The claim of a first-instance judgment (\u00ab Die Klage wird abgewiesen \u00bb,
# \u00ab La petizione \u00e8 accolta \u00bb). In a criminal judgment it is the private
# claimant's civil claim, in an appeal decision part of the judgment the
# court gives in place of the one under appeal: no outcome either way.
_CLAIM_RE = re.compile(r"klagen?|petizion[ei]", re.IGNORECASE)
# A criminal judgment (\u00ab schuldig gesprochen \u00bb, \u00ab acquitte \u00bb, \u00ab prosciolto
# \u00bb, the private claimant, the accused).
_CRIMINAL_RE = _words(
    r"schuldig (?:gesprochen|erklart|befunden|des|der|im sinne)",
    r"freigesprochen",
    r"(?:geld|freiheits)strafen?",
    r"tagessatzen?",
    r"privatklager(?:in|innen|schaft)?",
    r"beschuldigten?",
    r"coupables?",
    r"acquitt(?:e|ee|es|ees)",
    r"prevenue?s?",
    r"partie plaignante",
    r"peine (?:privative|pecuniaire)",
    r"jours?-amende",
    r"colpevoli?",
    r"prosciolt[oiae]",
    r"imputat[oiae]",
    r"accusatore privato",
    r"pena (?:detentiva|pecuniaria)",
    r"aliquote giornaliere",
)
# An appeal decision: the appeal, the parties to it, the court below.
_APPELLATE_RE = re.compile(
    r"(?<![\w-])(?:\w*(?<!ein)(?<!ab)berufung\w*|\w*beschwerde\w*|"
    r"\w*rekurs\w*|recour\w*|appel(?!\s+en\s+cause)\w*|ricors\w*|"
    r"reclam\w*|zweitinstanzlich\w*|obergerichtlich\w*|vorinstanz\w*|"
    r"deuxieme instance|seconde instance|seconda istanza|"
    r"intimee?s?)(?![\w-])",
    re.IGNORECASE,
)
# Only « sans objet » applies to the whole proceedings.
_MOOT_SUBJECT_RE = _words(
    r"cause",
    r"procedure",
    r"verfahren",
    r"beschwerdeverfahren",
    r"berufungsverfahren",
    r"caus[ae]",
    r"procedur[ae]",
    r"procediment[oi]",
)
# Words naming an appeal that is not the subject: the instructions on
# appeal, the stage of proceedings, the court's name (« la Chambre des
# recours civile », « l'Autorité de recours en matière pénale », « la
# Chambre pénale d'appel et de révision », « la Corte dei reclami
# penali »), the third-party notice (« appel en cause »).
_NOT_SUBJECT_RE = re.compile(
    r"(?:voies?|memoire|delai|acte|declaration|procedure|instance|stade|"
    r"annonces?)\s+"
    r"(?:de\s+|d['\u2019]\s*)(?:recours|appel)|"
    r"recours\s+(?:au|aupres du)\s+Tribunal\s+federal|"
    r"(?:Chambre|Cour|Autorite|Commission|Instance|Section|Tribunal)\s+"
    r"(?:\w+\s+)?(?:de\s+|des\s+|d['\u2019]\s*)(?:recours|appel)|"
    r"Corte\s+(?:dei\s+(?:reclami|ricorsi)|d['\u2019]\s*appello|"
    r"di\s+appello)|"
    r"(?:procedur[ae]|procediment[oi]|sede|fase|grado|oneri\s+processuali|"
    r"termine|esito|oggetto)\s+"
    r"(?:d['\u2019]\s*|di\s+|dell['\u2019]\s*|del\s+)(?:appello|ricorso|reclamo)|"
    r"appels?\s+en\s+cause",
    re.IGNORECASE,
)
# A clause about costs or a side request: « La richiesta di rifusione delle
# spese … del ricorso è respinta », « Rejette les exceptions
# préliminaires … de la requête », « Le recourant est admis au bénéfice de
# l'assistance judiciaire ».
_ANCILLARY_RE = _words(
    r"frais",
    r"depens",
    r"emoluments?",
    r"indemnites?",
    r"assistance (?:judiciaire|juridique)",
    r"effet suspensif",
    r"mesures? (?:provisionnelles?|superprovisionnelles?)",
    r"demandes?",
    r"conclusions?",
    r"exceptions?",
    r"griefs?",
    r"requetes? (?:d['\u2019]\w+|de|des|du|en|tendant|pour)",
    r"oppositions?",
    r"einsprachen?",
    r"opposizion[ei]",
    r"\w*kosten\w*",
    r"\w*gebuhr(?:en)?",
    r"\w*entschadigung\w*",
    r"genugtuung",
    r"\w*gesuche?s?",
    r"\w*antrage?n?",
    r"\w*begehren?s?",
    r"unentgeltliche",
    r"aufschiebende",
    r"spese",
    r"oneri",
    r"pretes[ae]",
    r"pretentions?",
    r"risarcimento",
    r"\w*forderung(?:en)?",
    r"zivilklagen?",
    r"widerklagen?",
    # An amount: the costs of the appeal (« appel : 1800 fr.) »).
    r"(?:chf|fr\.)\s*\d[\d'\u2019.,]*",
    r"\d[\d'\u2019.,]*\s*(?:chf|fr|francs)",
    r"ripetibili",
    r"tass[ae]",
    r"richiest[ae]",
    r"istanz[ae]",
    r"domand[ae]",
    r"effetto sospensivo",
    r"gratuito patrocinio",
    r"assistenza giudiziaria",
    r"costs",
    r"objections?",
    r"complaints?",
)
_ADMIT = (
    r"admise?s?",
    r"admet(?:tent)?",
    r"admettant",
    r"gutgeheissen",
    r"gutgeheißen",
    r"gutzuheissen",
    r"gutheissung",
    r"gutheißung",
    r"accolt[oiae]",
    r"accoglie",
    r"accoglimento",
)
_ADMITTED_RE = _words(*_ADMIT)
_PARTLY_WORDS = (
    r"(?:tres\s+)?partiellement",
    r"teilweise[rn]?",
    r"zum\s+teil",
    r"parzialmente",
    r"parziale",
    r"in\s+parte",
    r"en\s+partie",
    r"limitatamente",
    r"dans\s+une\s+(?:tres\s+|trop\s+)?(?:faible|petite|moindre|large|"
    r"certaine)\s+mesure",
    r"im\s+kostenpunkt",
    r"(?:s['\u2019]agissant|en\s+ce\s+qui\s+concerne|quant)\s+"
    r"(?:aux?|des?|du|les?)\s+(?:frais|depens)",
)


def _near(words: tuple[str, ...], others: tuple[str, ...]) -> re.Pattern[str]:
    """One of ``words`` next to one of ``others``, in either order.

    « partiellement » next to the admission it limits, not « admis, les
    frais étant mis en partie à la charge … ».
    """
    first, second = "|".join(words), "|".join(others)
    return re.compile(
        rf"(?<![\w-])(?:{first})(?!\w)[^.;,:]{{0,30}}?(?<![\w-])(?:{second})"
        rf"(?!\w)|(?<![\w-])(?:{second})(?!\w)[^.;,:]{{0,30}}?(?<![\w-])"
        rf"(?:{first})(?!\w)",
        re.IGNORECASE,
    )


_PARTLY_ADMITTED_RE = _near(_PARTLY_WORDS, _ADMIT)
_DISMISSED_RE = _words(
    r"rejetee?s?",
    r"rejette(?:nt)?",
    r"abgewiesen",
    r"abzuweisen",
    r"abweisung",
    r"respint[oiae]",
    r"respinge",
    r"reiett[oiae]",
)
_INADMISSIBLE_RE = _words(
    r"irrecevables?",
    r"n['\u2019]entre pas en matiere",
    r"pas entree?s? en matiere",
    r"nicht eingetreten",
    r"nicht einzutreten",
    r"nichteintreten",
    r"inammissibil[ei]",
    r"irricevibil[ei]",
    r"non (?:si )?entra nel merito",
    r"inadmissible",
    r"unzulassig",
)
_MOOT_RE = _words(
    r"sans objet",
    r"gegenstandslos",
    r"priv[oaie] (?:d['\u2019]\s*|di )oggetto",
    r"senza oggetto",
)
# Admissibility: « admis en la forme », « accolto in ordine », « déclare
# recevable », « Reçoit l'appel », « zulässig »; the merits are elsewhere.
# « recevable » beside « irrecevable pour le surplus » too.
_FORMAL_RE = _words(
    r"(?:admise?s?|accolt[oiae]|recevables?|ricevibil[ei]|ammissibil[ei])"
    r"\s+(?:(?:en|a|quant a)\s+la\s+forme|in\s+ordine|formellement)",
    r"(?:en|a|quant a)\s+la\s+forme",
    r"in\s+ordine",
    r"in\s+formeller\s+hinsicht",
)
_ADMISSIBLE_RE = _words(
    r"(?<!ir)recevables?",
    r"(?<!un)zulassig",
    r"(?<!ir)ricevibil[ei]",
    r"(?<!in)ammissibil[ei]",
    r"(?<!in)admissible",
    r"(?<!nicht )eingetreten",
    r"(?<!pas )entree?s? en matiere",
    r"(?<!non )si entra nel merito",
)
# Procedural clauses naming the appeal: received, joined, a civil claim
# referred to the civil courts.
_PROCEDURAL_RE = _words(
    r"auf den zivilweg verwiesen",
    r"renvoyee?s? (?:a agir )?(?:devant le|au) (?:juge|for) civil",
    r"(?:rinviat[oiae]|rinvio) al (?:foro|giudice) civile",
    r"transmise?s?",
    r"transmet",
    r"trasmess[oiae]",
    r"uberwiesen",
    r"weitergeleitet",
    r"recoit",
    r"recoivent",
    r"joint",
    r"jointe?s",
    r"joindre",
    r"jonction",
    r"vereinigt",
    r"congiunt[oiae]",
    r"riunit[oiae]",
)
# What the court only records (« Es wird festgestellt, dass das Urteil …
# bezüglich Dispositivziffern 4 und 5 (Abweisung der Schadenersatz-
# forderung) in Rechtskraft erwachsen ist », « prend acte du retrait »):
# no ruling on the appeal, even with a ruling word in it.
_RECORDED_RE = _words(
    r"es wird (?:festgestellt|vorgemerkt|davon vormerk genommen)",
    r"(?:il est )?(?:constate|pris acte)",
    r"(?:prend|prenant) acte",
    r"si (?:accerta|prende atto)",
    r"(?:e )?(?:accertato|preso atto)",
)
# The decision under appeal set aside, amended or upheld (counted only
# once the appeal has been named).
_AMEND = (
    r"annulee?s?",
    r"annule",
    r"aufgehoben",
    r"annullat[oiae]",
    r"annulla",
    r"reformee?s?",
    r"reforme",
    r"reformiert",
    r"riformat[oiae]",
    r"modifiee?s?",
    r"abgeandert",
    r"modificat[oiae]",
)
_AMENDED_RE = _words(*_AMEND)
_PARTLY_AMENDED_RE = _near(_PARTLY_WORDS, _AMEND)
# Only some points of it: « Annule le chiffre 5 du dispositif ».
_SOME_POINTS_RE = _words(
    r"chiffres?",
    r"(?:dispositiv-)?ziffern?",
    r"cifr[ae]",
    r"punt[oi]",
    r"points?",
    r"(?:tres\s+)?partiellement",
    r"teilweise",
    r"parzialmente",
    r"en tant qu(?:e|['\u2019]\w+)",
    r"dans la mesure ou",
    r"soweit",
    r"in quanto",
)
_CONFIRMED_RE = _words(
    r"confirmee?s?",
    r"confirme",
    r"bestatigt",
    r"confermat[oiae]",
    r"conferma",
)
# « Pour le surplus, le recours est rejeté »: the rest of the same appeal.
_RESIDUAL_RE = _words(
    r"pour le surplus",
    r"au surplus",
    r"im ubrigen",
    r"weitergehend",
    r"per il resto",
    r"per il rimanente",
    r"for the rest",
    r"the remainder",
    # The claim above the amount awarded (« Die Beklagte wird verpflichtet,
    # … Fr. 5'000.-- zu bezahlen. Im Mehrbetrag wird die Klage
    # abgewiesen. »).
    r"im mehrbetrag",
    r"im (?:ubersteigenden|weitergehenden|daruber hinausgehenden) "
    r"(?:betrag|umfang)",
)
# The court restates a dispositif: what follows is not its ruling on the
# appeal (« statuant à nouveau : 1. … rejette les conclusions », « wird …
# bestätigt: "1. Die Klage wird teilweise gutgeheissen" », « réformée en
# ce sens que le recours est partiellement admis »).
_RESTATED_RE = re.compile(
    r"comme (?:il )?suit|suivante?s?\s*:|wie folgt|Folgendes|come segue|"
    r"en ce sens que|dans le sens que|nel senso che|in dem Sinne,? dass|"
    r"im Sinne,? dass|dahin ?gehend|teneur suivante|folgende Fassung|"
    r"(?:seguente|nuovo) tenore|tenore seguente|"
    r"statuant (?:a|de) nouveau|nuovamente statuendo|statuendo nuovamente|"
    r"neu gefasst|dispositif suivant|desormais (?:le|la) suivante?|"
    r"di conseguenza|:\s*(?=[\"«„“])",
    re.IGNORECASE,
)
# What closes the rulings: the instructions on appeal (« Gegen dieses
# Urteil kann innert 10 Tagen … Berufung angemeldet werden. … wird auf die
# Berufung … nicht eingetreten ») and the communication of the decision
# (« Le présent arrêt est communiqué … dont le recours a été admis »).
_CLOSER_RE = re.compile(
    r"Rechtsmittel(?!verfahren|instanz)|(?-i:Gegen) [^.;]{0,100}?\bkann\b|"
    r"kann innert|peut (?:etre (?:porte|depose|forme|interjete|attaque)|"
    r"faire l['\u2019]objet)|(?:peut|peuvent) (?:recourir|deposer|interjeter)|"
    r"(?:former|faire l['\u2019]objet d['\u2019]un) recours|"
    r"voies? de recours (?:contre|ouvertes?)|delai de recours|"
    r"Rimedi giuridici|"
    r"(?:puo|possono) essere impugnat|"
    r"conformement aux art(?:icles|\.) 82|"
    r"(?:Contro|Avverso) (?:la presente|questa|queste|questo|il presente) |"
    r"e dat[oa] (?:reclamo|ricorso)|"
    r"(?:le present|cet|la presente|ce) (?:arret|jugement|prononce|"
    r"decision|ordonnance)\s+(?:est|sera)\s+(?:communique|notifie)|"
    r"(?:communique|notifie) (?:le present|la presente|cet)|"
    r"(?:dieses?|der|das) (?:Urteil|Entscheid|Beschluss|Verfugung|"
    r"Dispositiv)\s+(?:wird|geht)\b[^.;]{0,200}?(?:mitgeteilt|"
    r"eroffnet|zugestellt|an\s*:)|"
    r"(?:Mitteilung|Zustellung|Versand)(?:en)? an|(?:zu eroffnen|mitzuteilen) an|"
    r"gegen (?:diesen|dieses|diese|den vorliegenden|das vorliegende|die vorliegende) "
    r"(?:Entscheid|Urteil|Beschluss|Verfugung|Erkenntnis)\b|"
    r"(?:Comunicazione|Intimazione) (?:a|al|alle|ai|agli)\b|"
    r"(?:comunica|intima) (?:la presente|il presente|questa)|"
    r"Siegeant\s*:|connait,? comme juridiction|"
    r"pour (?:interjeter|former|deposer) (?:un )?recours|"
    # The instructions' heading, alone: « Beschwerde in öffentlich-
    # rechtlichen Angelegenheiten », « Recours en matière civile ».
    r"^\W*(?:Beschwerde in (?:offentlich-rechtlichen Angelegenheiten|"
    r"Zivilsachen|Strafsachen)|recours en matiere (?:civile|penale|"
    r"de droit public)|ricorso in materia (?:civile|penale|"
    r"di diritto pubblico))\W*$",
    re.IGNORECASE,
)
# A clause sending the communication and the instructions on appeal to the
# judgment that follows (Zurich: « Es wird beschlossen: … 2. Schriftliche
# Mitteilung und Rechtsmittel mit nachfolgendem Urteil. Es wird erkannt:
# 1. … »): the rulings go on.
_FOLLOWING_RE = re.compile(
    r"(?:nach(?:folgend|stehend)|anschliessend)e[mnrs]?\s+"
    r"(?:Urteil|Erkenntnis|Entscheid|Beschluss|Verfugung)",
    re.IGNORECASE,
)
# The formula of a second set of rulings (« Es wird erkannt: », « Das
# Handelsgericht erkennt: », « und erkennt sodann: »).
_DECREE_RE = re.compile(
    r"\bwird (?:erkannt|beschlossen|verfugt|entschieden)\s*:|"
    r"\b(?:erkennt|beschliesst|verfugt|entscheidet)"
    r"(?:\s+(?:sodann|ferner|weiter|zudem))?\s*:|"
    r"\b(?:prononce|decide|arrete|ordonne|pronuncia|dispone|decreta|"
    r"giudica)\s*:",
    re.IGNORECASE,
)
# After the closing: the instructions on appeal and the law they cite
# (« Bei verspäteten Berufungsanmeldungen wird auf die Berufung nicht
# eingetreten », « Selon l'art. 85 LTF, … le recours est irrecevable si
# … ») and the notes on a later appeal, not a ruling.
_INSTRUCTION_RE = _words(
    r"bei",
    r"wenn",
    r"falls",
    r"sofern",
    r"kann",
    r"konnen",
    r"innert",
    r"\w*fristen?",
    r"si",
    r"lorsqu(?:e|['\u2019])",
    r"selon",
    r"peu(?:t|vent)",
    r"delai",
    r"se",
    r"qualora",
    r"puo",
    r"possono",
    r"entro",
    r"termine",
    r"in caso",
    # A note on the appeal to the Federal Court (« [Die an das
    # Bundesgericht erhobene Beschwerde wurde mit Urteil vom … abgewiesen
    # (9C_704/2015).] »).
    r"bundesgericht\w*",
    r"tribunal federal",
    r"tribunale federale",
    r"\d{1,2}[a-z]_\d+/\d{4}",
)
# A dissenting or separate opinion after the operative part.
_DISSENT_RE = _words(
    r"abweichende meinung",
    r"minderheit",
    r"opinions? (?:en partie )?(?:dissidente|separee|concordante)s?",
    r"opinion[ei] (?:dissenzient|concorrent|separat)[ei]",
    r"(?:partly )?(?:dissenting|concurring|separate) opinions?",
)
# How the ECtHR votes, between its verb and the object (« Rejette, à
# l'unanimité, la demande de satisfaction équitable »).
_VOTES_RE = re.compile(
    r",?\s*(?:a l['\u2019]unanimite|a la majorite|"
    r"par \w+ voix contre \w+|unanimously|by \w+ votes to \w+)\s*,?",
    re.IGNORECASE,
)
# The formula in capitals before a ruling without a colon (« PAR CES
# MOTIFS LA CHAMBRE ADMINISTRATIVE rejette … »), left out of the passage.
_FORMULA_RE = re.compile(
    r"\W*(?:PAR CES MOTIFS|AUS DIESEN GRUNDEN|PER QUESTI MOTIVI|"
    r"FOR THESE REASONS)(?:[\s,]+[A-Z'\u2019-]+)*\s*"
)
# Numbering before a ruling, left out of the passage (« 1. », « II. »).
_NUMBERING_RE = re.compile(r"^(?:(?:[IVX]{1,4}|\d{1,2}|[a-h])[.)]\s*)+")
# « déclare sans objet le recours en tant qu'il porte sur … »: part of it.
_PARTIAL_RE = _words(
    r"en tant qu(?:e|['\u2019]\w+)",
    r"dans la mesure ou",
    r"soweit",
    # « in quanto » before what it limits (« in quanto riguarda … »), not
    # as « because » (« stralciato dai ruoli in quanto divenuto privo
    # d'oggetto »).
    r"in quanto (?:(?:esso|lo stesso) )?(?:(?:e|sia) )?"
    r"(?:ammissibil|ricevibil|riguard|concern|dirett|rivolt|volt|tendent|"
    r"vert|si riferisc|attien|relativ|inerent|riferit|chied|domand|postul|"
    r"censur|contest|impugn)\w*",
    r"nella misura",
    r"pour le surplus",
    r"im ubrigen",
    r"per il resto",
)
# Part of it by party (« sans objet en tant qu'il émane de A », « in
# quanto presentato da B », « soweit sie von A erhoben wurde »): the
# appeal of another appellant.
_PARTY_SCOPE_RE = re.compile(
    r"(?:en tant qu|dans la mesure ou|soweit|in quanto|nella misura)"
    r"[^.;,]{0,40}?(?:emane|(?:forme|interjete|depose|introduit)e?s? par|"
    r"(?:presentat|interpost|propost|promoss)\w* da|"
    r"von [^.;,]{0,40}?(?:erhoben|eingereicht|eingelegt))",
    re.IGNORECASE,
)
# The appeal under the ordinary remedy and under the subsidiary
# constitutional appeal (art. 113 LTF): one is admissible, the other not.
_ORDINARY_RE = re.compile(
    r"beschwerde in (?:zivilsachen|strafsachen|"
    r"offentlich-rechtlichen angelegenheiten)|"
    r"recours en matiere (?:civile|penale|de droit public)|"
    r"ricors[oi] in materia (?:civile|penale|di diritto pubblico)",
    re.IGNORECASE,
)
_SUBSIDIARY_RE = re.compile(
    r"verfassungsbeschwerde|recours constitutionnel|"
    r"ricors[oi] (?:sussidiari[oi] in materia )?costituzional[ei]",
    re.IGNORECASE,
)
_WINDOW_CHARS = 20000
_PASSAGE_CHARS = 500
_CONTEXT_CHARS = 160

# The court's own classification (Geneva « résultat »).
_LABELS = {
    "admis": DecisionOutcome.ADMITTED,
    "partielmnt admis": DecisionOutcome.PARTLY_ADMITTED,
    "partiellement admis": DecisionOutcome.PARTLY_ADMITTED,
    "rejete": DecisionOutcome.DISMISSED,
    "rejeté": DecisionOutcome.DISMISSED,
    "irrecevable": DecisionOutcome.INADMISSIBLE,
    "sans objet": DecisionOutcome.MOOT,
    "sans object": DecisionOutcome.MOOT,
}

_ADMITTED, _PARTLY, _DISMISSED, _INADMISSIBLE = (
    "admitted",
    "partly",
    "dismissed",
    "inadmissible",
)
_MOOT, _AMENDED, _AMENDED_PART, _CONFIRMED = (
    "moot",
    "amended",
    "amended_part",
    "confirmed",
)
_MIXED, _FORMAL = "mixed", "formal"
_POSITIVE = {_ADMITTED, _PARTLY}
_NEGATIVE = {_DISMISSED, _INADMISSIBLE}
_ON_THE_DECISION = {_AMENDED, _AMENDED_PART, _CONFIRMED}


def outcome_from_label(label: str | None) -> DecisionOutcome | None:
    """The outcome a court's own result label gives.

    Parameters
    ----------
    label
        A result field as the court publishes it (Geneva: ``ADMIS``,
        ``PARTIELMNT ADMIS``, ``REJETE``, ``IRRECEVABLE``, ``SANS OBJET``).

    Returns
    -------
    DecisionOutcome | None
        ``None`` for other labels (``REFUSE``, ``ACCORDE``, ``RETIRE``: a
        request granted or refused, an appeal withdrawn) and empty ones.
    """
    return _LABELS.get(" ".join((label or "").split()).casefold())


@dataclass(frozen=True)
class _Clause:
    """One operative clause read as a ruling."""

    kind: str
    ruling: str  # the clause as written, from its ruling on
    folded: str  # the same, folded, for the rules
    named: bool  # names the appeal (not « Le rejette », « il est rejeté »)
    residual: bool  # « pour le surplus », « im Übrigen », « per il resto »
    claim: bool = False  # on the claim (« Die Klage wird abgewiesen »)
    second: bool = False  # in a second set of rulings (« Es wird erkannt: »)


def _kind(ruling: str, subject_seen: bool) -> str | None:
    """What one folded operative clause says about the appeal, if anything."""
    admitted = bool(_ADMITTED_RE.search(ruling))
    dismissed = bool(_DISMISSED_RE.search(ruling))
    inadmissible = bool(_INADMISSIBLE_RE.search(ruling))
    if admitted and (dismissed or inadmissible):
        return _PARTLY if _RESIDUAL_RE.search(ruling) else _MIXED
    if admitted:
        return _PARTLY if _PARTLY_ADMITTED_RE.search(ruling) else _ADMITTED
    if dismissed:
        return _DISMISSED
    if inadmissible:
        if _ADMISSIBLE_RE.search(ruling):
            return _FORMAL  # « recevable …, irrecevable pour le surplus »
        return _INADMISSIBLE
    if _MOOT_RE.search(ruling):
        return _MOOT
    if subject_seen and _AMENDED_RE.search(ruling):
        if _PARTLY_AMENDED_RE.search(ruling):
            return (
                _PARTLY  # « Le jugement dont appel est partiellement réformé »
            )
        return _AMENDED_PART if _SOME_POINTS_RE.search(ruling) else _AMENDED
    if subject_seen and _CONFIRMED_RE.search(ruling):
        return _CONFIRMED
    return None


def _ruling_start(masked: str) -> int:
    """Where the ruling of a folded clause starts, after its formula.

    « Par ces motifs, le Tribunal fédéral prononce : 1. Le recours est
    rejeté. » rules from « 1. Le recours ».
    """
    words = (
        _SUBJECT_RE,
        _ADMITTED_RE,
        _DISMISSED_RE,
        _INADMISSIBLE_RE,
        _MOOT_RE,
        _AMENDED_RE,
        _CONFIRMED_RE,
    )
    first = min(
        (match.start() for word in words if (match := word.search(masked))),
        default=0,
    )
    colon = masked.rfind(":", 0, first) + 1
    formula = _FORMULA_RE.match(masked, colon, max(colon, first))
    return formula.end() if formula is not None else colon


def _ruling_text(clause: str) -> str:
    """A clause without its leading numbering and trailing colon."""
    ruling = _NUMBERING_RE.sub("", clause.strip()).rstrip(" :")
    return ruling or clause.strip()


def _side_matter(masked: str) -> bool:
    """Whether a clause not naming the appeal rules on a side matter.

    The side matter stands before the ruling word (« La demande
    d'assistance judiciaire est rejetée ») or is its object (« Rejette les
    conclusions », « est admis au bénéfice de l'assistance judiciaire »),
    not after a conjunction (« Le rejette et condamne A aux frais »).
    """
    verb = min(
        (
            match
            for word in (
                _ADMITTED_RE,
                _DISMISSED_RE,
                _INADMISSIBLE_RE,
                _MOOT_RE,
            )
            if (match := word.search(masked))
        ),
        key=lambda match: match.start(),
        default=None,
    )
    if verb is None:
        verb = min(
            (
                match
                for word in (_AMENDED_RE, _CONFIRMED_RE)
                if (match := word.search(masked))
            ),
            key=lambda match: match.start(),
            default=None,
        )
    if verb is None:
        return bool(_ANCILLARY_RE.search(masked))
    if _ANCILLARY_RE.search(masked, 0, verb.start()):
        return True
    rest = masked[verb.end() :]
    object_end = re.search(r",|;|\s(?:et|und|e|and)\s", rest)
    scope = rest[: object_end.start()] if object_end else rest
    return bool(_ANCILLARY_RE.search(scope))


def _named_remedy(clause: _Clause, own: re.Pattern[str]) -> bool:
    return clause.named and bool(own.search(clause.folded))


# Who lodged the remedy, between its name and the ruling (« Le recours en
# matière civile de A est irrecevable »: « de A »).
_REMEDY_PARTY_RE = re.compile(
    r"\s*(?:subsidiaire|sussidiari[oa])?\s*(?P<party>.*?)\s*"
    r"(?:(?<![\w-])(?:est|sont|wird|werden|e|sono|is|are)(?![\w-])|[,;.:]|$)",
    re.IGNORECASE,
)


def _remedy_party(clause: _Clause, own: re.Pattern[str]) -> str:
    """Who lodged the remedy a clause names, as written (« de a », « »)."""
    remedy = own.search(clause.folded)
    rest = clause.folded[remedy.end() :] if remedy is not None else ""
    party = _REMEDY_PARTY_RE.match(rest)
    return " ".join(party["party"].split()).casefold() if party else rest


def _decided_remedy(clauses: list[_Clause]) -> list[_Clause]:
    """Leave out the inadmissible one of the ordinary and subsidiary appeal.

    « Auf die Beschwerde in Zivilsachen wird nicht eingetreten. Die
    subsidiäre Verfassungsbeschwerde wird gutgeheissen. »: the appeal the
    court entered into decides, when the same party lodged both (not « Le
    recours en matière civile de A est irrecevable. Le recours
    constitutionnel subsidiaire de B est admis. »).
    """
    kept = []
    for clause in clauses:
        if clause.kind == _INADMISSIBLE and any(
            _named_remedy(clause, own)
            and any(
                other.kind not in (_INADMISSIBLE, *_ON_THE_DECISION)
                and _named_remedy(other, partner)
                and _remedy_party(other, partner) == _remedy_party(clause, own)
                for other in clauses
            )
            for own, partner in (
                (_ORDINARY_RE, _SUBSIDIARY_RE),
                (_SUBSIDIARY_RE, _ORDINARY_RE),
            )
        ):
            continue
        kept.append(clause)
    return kept


def _combine(clauses: list[_Clause]) -> DecisionOutcome | None:
    """One outcome for the clauses read, ``None`` when they disagree."""
    clauses = _decided_remedy(clauses)
    found = [clause.kind for clause in clauses]
    if _MIXED in found:
        return None
    if _MOOT in found and set(found) != {_MOOT}:
        # The appeal moot in part (« déclare sans objet le recours en tant
        # qu'il porte sur … ») beside the ruling on the rest; moot for one
        # appeal or cause and ruled for another: no outcome.
        if any(
            clause.kind == _MOOT
            and not (
                clause.named
                and _PARTIAL_RE.search(clause.folded)
                and not _PARTY_SCOPE_RE.search(clause.folded)
            )
            for clause in clauses
        ):
            return None
        clauses = [clause for clause in clauses if clause.kind != _MOOT]
        found = [clause.kind for clause in clauses]
    main = [kind for kind in found if kind not in _ON_THE_DECISION]
    if _MOOT in main:
        return DecisionOutcome.MOOT
    upheld_for_the_rest = any(
        clause.kind == _CONFIRMED and clause.residual for clause in clauses
    )
    positive = [kind for kind in main if kind in _POSITIVE]
    if positive:
        first = found.index(positive[0])
        for index, clause in enumerate(clauses):
            if clause.kind in _NEGATIVE and (
                index < first or not clause.residual
            ):
                return None  # another appeal, ruled the other way
        if _PARTLY in positive or any(kind in _NEGATIVE for kind in main):
            return DecisionOutcome.PARTLY_ADMITTED
        if upheld_for_the_rest:
            # « Le recours est admis. Le jugement est confirmé pour le
            # surplus. »: admitted, or only in part? Not said.
            return None
        return DecisionOutcome.ADMITTED
    if main:
        if _AMENDED in found or _AMENDED_PART in found:
            return None  # dismissed, yet the decision is amended
        if all(clause.residual for clause in clauses):
            return None  # only the rest of an appeal ruled elsewhere
        if set(main) == {_INADMISSIBLE}:
            return DecisionOutcome.INADMISSIBLE
        return DecisionOutcome.DISMISSED
    # Only the decision under appeal: set aside, amended, upheld.
    amended = _AMENDED in found or _AMENDED_PART in found
    if amended and _CONFIRMED in found:
        return DecisionOutcome.PARTLY_ADMITTED
    if _AMENDED_PART in found:
        return None  # some points set aside; the others? Not said.
    if amended:
        return DecisionOutcome.ADMITTED
    if _CONFIRMED in found:
        return DecisionOutcome.DISMISSED
    return None


# A party's initial ending a clause too early (« L'appel de X. » « est
# partiellement admis. »).
_INITIAL_END_RE = re.compile(r"(?<![\w.])[A-Z]\.$")


def _rulings(operative: str) -> list[str]:
    """The clauses of an operative part, not cut after a party's initial."""
    joined: list[str] = []
    for clause in _clauses(operative):
        if (
            joined
            and clause[:1].islower()
            and _INITIAL_END_RE.search(joined[-1])
        ):
            joined[-1] = f"{joined[-1]} {clause}"
        else:
            joined.append(clause)
    return joined


@dataclass
class _Reading:
    """What the clauses of an operative part say, read in order."""

    clauses: list[_Clause]
    # The clauses shown, each with whether it is about the claim.
    evidence: list[tuple[str, bool]]
    undetermined: str = ""  # why no single outcome can be given
    claim_undetermined: str = ""  # the same, from a clause on the claim

    def show(self, ruling: str, claim: bool) -> None:
        if (ruling, claim) not in self.evidence:
            self.evidence.append((ruling, claim))


def _masked(folded: str) -> tuple[str, str]:
    """A folded clause without its admissibility ruling, then also without
    the names of courts and stages of appeal and the votes."""
    merits = _FORMAL_RE.sub(lambda match: " " * len(match[0]), folded)
    masked = _NOT_SUBJECT_RE.sub(lambda name: " " * len(name[0]), merits)
    masked = _VOTES_RE.sub(lambda votes: " " * len(votes[0]), masked)
    return merits, masked


def _closer(folded: str, restated: bool) -> re.Match[str] | None:
    """Where a folded clause closes the rulings, if it does.

    Not in brackets: an aside (« neu zu befinden haben (mit
    Rechtsmittelmöglichkeit) ») or, within a restated dispositif, the
    placeholder of one of its points (« 10. (Rechtsmittel) », « 6.-7.
    [Zustellung und Rechtsmittel] »): the court's own rulings may follow.
    A placeholder in square brackets outside one is the court's own
    closing, left out of the publication (« [Rechtsmittelbelehrung] »).
    """
    for match in _CLOSER_RE.finditer(folded):
        before = folded[: match.start()]
        if before.count("(") <= before.count(")") and (
            not restated or before.count("[") <= before.count("]")
        ):
            return match
    return None


def _rules_after_closing(folded: str) -> bool:
    """Whether a clause after the closing rules on the appeal.

    « Mitteilung an die Parteien. 3. Die Berufung wird gutgeheissen. »,
    not the instructions on appeal (« Bei verspäteten Berufungsanmeldungen
    wird auf die Berufung nicht eingetreten »).
    """
    if _INSTRUCTION_RE.search(folded):
        return False
    masked = _masked(folded)[1]
    subject = _SUBJECT_RE.search(masked)
    if subject is None or _ANCILLARY_RE.search(masked, 0, subject.start()):
        return False
    return _kind(masked, True) not in (None, _FORMAL, *_ON_THE_DECISION)


def _shown(clause: str, cut: int) -> str:
    """A clause cut where it restates a dispositif, as shown.

    The rest of its sentence before a colon or a quotation mark is kept
    (« réformée en ce sens que la requête est rejetée »), and « … »
    marks what is left out (« modifié comme il suit … »).
    """
    rest = clause[cut:]
    tail = re.split('[:"\u00ab\u00bb\u201e\u201c\u201d]', rest, maxsplit=1)[0]
    if len(tail) > _CONTEXT_CHARS:
        tail = ""
    shown = clause[:cut] + tail
    if rest[len(tail) :].strip():
        return shown.rstrip(" :") + " …"
    return shown


def _read(operative: str, cut: bool) -> _Reading:
    """Read the clauses of an operative part, failing closed.

    ``cut`` tells that the operative part goes on past ``operative``.
    """
    reading = _Reading(clauses=[], evidence=[])
    subject_clause = ""  # the last clause naming the appeal
    subject_seen = restated = closed = second = announced = False
    claim_subject = appellate = criminal = False
    for clause in _rulings(operative):
        folded = _fold(clause)
        if closed:
            # Past the closing only a second set of rulings is read (« Es
            # wird beschlossen: … Es wird erkannt: … »); any other ruling
            # on the appeal there gives no outcome.
            decree = _DECREE_RE.search(folded)
            if decree is None:
                if _DISSENT_RE.search(folded):
                    break
                if _rules_after_closing(folded):
                    reading.undetermined = "a ruling follows the closing"
                    reading.show(_ruling_text(clause), False)
                    break
                continue
            clause, folded = clause[decree.start() :], folded[decree.start() :]
            closed = restated = False
            second = True
        # « 2. Schriftliche Mitteilung und Rechtsmittel mit nachfolgendem
        # Urteil. » closes the first set of rulings, not the decision.
        following = bool(_FOLLOWING_RE.search(folded))
        closer = None if following else _closer(folded, restated)
        dissent = closer is not None and bool(
            _DISSENT_RE.search(folded, closer.start())
        )
        if closer is not None:
            clause, folded = clause[: closer.start()], folded[: closer.start()]
        closed = closer is not None or following
        announced = announced or following
        shown = clause
        restatement = None if restated else _RESTATED_RE.search(folded)
        if restatement is not None:
            shown = _shown(clause, restatement.end())
            clause = clause[: restatement.end()]
            folded = folded[: restatement.end()]
        appellate = appellate or bool(_APPELLATE_RE.search(folded))
        criminal = criminal or bool(_CRIMINAL_RE.search(folded))
        merits, masked = _masked(folded)
        start = _ruling_start(masked)
        ruling, masked = shown[start:], masked[start:]
        recorded = bool(
            _RECORDED_RE.match(_NUMBERING_RE.sub("", masked.strip(" -\u2013")))
        )
        if recorded:
            # What the court records of the judgment under appeal, in
            # brackets: « Es wird vorgemerkt, dass Dispositiv-Ziffer 3
            # (Abweisung der Klage …) in Rechtskraft erwachsen ist ».
            masked = re.sub(
                r"\([^()]*\)", lambda part: " " * len(part[0]), masked
            )
        subject = _SUBJECT_RE.search(masked)
        side = subject is not None and bool(
            _ANCILLARY_RE.search(masked, 0, subject.start())
        )
        named = subject is not None and not side
        if named:
            claim_subject = all(
                _CLAIM_RE.fullmatch(name[0])
                for name in _SUBJECT_RE.finditer(masked)
            )
        kind = _kind(masked, subject_seen or named)
        if restated:
            # Within a restated dispositif only the court's own « Confirme
            # le jugement pour le surplus » is read again.
            if kind == _CONFIRMED and _RESIDUAL_RE.search(masked):
                reading.clauses.append(
                    _Clause(
                        kind,
                        _ruling_text(ruling),
                        masked,
                        False,
                        True,
                        second=second,
                    )
                )
                reading.show(_ruling_text(ruling), False)
            if dissent:
                break
            continue
        if recorded and not named:
            kind = None  # « Es wird festgestellt, dass … (Abweisung …) »
        formal = (
            merits != folded
            or kind == _FORMAL
            or recorded
            or bool(_ADMISSIBLE_RE.search(masked))
            or bool(_PROCEDURAL_RE.search(masked))
        )
        moot_named = kind == _MOOT and bool(_MOOT_SUBJECT_RE.search(folded))
        claim = claim_subject and not moot_named
        if named:
            about = True
        elif side:
            about = False
        else:
            about = moot_named or (subject_seen and not _side_matter(masked))
        if (
            named
            and kind is None
            and not formal
            and closer is None
            and not _ANCILLARY_RE.search(masked)
        ):
            # It names the appeal and says what the rules cannot read (not
            # the heading of the instructions on appeal before a closer,
            # not the costs of the appeal).
            if claim:
                reading.claim_undetermined = (
                    "a clause on the claim is not read"
                )
            else:
                reading.undetermined = "a clause on the appeal is not read"
            reading.show(_ruling_text(ruling), claim)
        if about and kind is not None and kind != _FORMAL:
            if not named and not moot_named and subject_clause:
                reading.show(subject_clause, claim)
            reading.clauses.append(
                _Clause(
                    kind,
                    _ruling_text(ruling),
                    masked,
                    named,
                    bool(_RESIDUAL_RE.search(masked)),
                    claim=claim,
                    second=second,
                )
            )
            reading.show(_ruling_text(ruling), claim)
        if named:
            subject_seen = True
            subject_clause = _ruling_text(ruling)
            if len(subject_clause) > _CONTEXT_CHARS:
                subject_clause = (
                    subject_clause[: _CONTEXT_CHARS - 1].rstrip() + "…"
                )
        restated = restatement is not None
        if dissent:
            break
    if appellate or criminal:
        # The claim in an appeal decision or a criminal judgment: not the
        # outcome of the appeal.
        reading.clauses = [
            clause for clause in reading.clauses if not clause.claim
        ]
        reading.evidence = [
            shown for shown in reading.evidence if not shown[1]
        ]
    elif reading.claim_undetermined and not reading.undetermined:
        reading.undetermined = reading.claim_undetermined
    if (
        (second or announced)
        and reading.clauses
        and not reading.undetermined
        and not any(clause.second for clause in reading.clauses)
    ):
        # A Beschluss read, then an Urteil whose rulings are not (« Auf die
        # Berufung der Staatsanwaltschaft wird nicht eingetreten. … Es wird
        # erkannt: 1. Der Beschuldigte ist schuldig … »).
        reading.undetermined = "the second set of rulings is not read"
    if (
        cut
        and not closed
        and (reading.clauses or reading.undetermined)
        # Past a restated dispositif only « confirmé pour le surplus » is
        # read, which changes nothing but an admission.
        and (
            not restated
            or _combine(reading.clauses) in (None, DecisionOutcome.ADMITTED)
        )
    ):
        reading.undetermined = "the rulings may go on past the window read"
    return reading


def decision_outcome(
    text: str, parts: DecisionParts | None = None
) -> OutcomeRuling | None:
    """The outcome a decision's operative part gives its appeal.

    Parameters
    ----------
    text
        The decision's full text.
    parts
        Its parts, when the caller already split it (``split_decision`` is
        called otherwise).

    Returns
    -------
    OutcomeRuling | None
        ``None`` when the decision has no operative part or no clause of it
        rules on an appeal (a court's own label may then say the outcome).
        Otherwise the clauses read and their outcome, ``None`` when they
        give no single one: appeals ruled differently, a clause naming the
        appeal that the rules cannot classify, an operative part cut off
        before its end.
    """
    if parts is None:
        parts = split_decision(text or "")
    if parts is None or parts.operative is None:
        return None
    start, end = parts.operative
    window_end = min(end, start + _WINDOW_CHARS)
    reading = _read(_prepare(text[start:window_end]), cut=end > window_end)
    if not reading.clauses and not reading.undetermined:
        return None
    outcome = None if reading.undetermined else _combine(reading.clauses)
    passage = " ".join(shown for shown, _ in reading.evidence)
    if len(passage) > _PASSAGE_CHARS:
        passage = passage[: _PASSAGE_CHARS - 1].rstrip() + "…"
    return OutcomeRuling(outcome=outcome, passage=passage)
