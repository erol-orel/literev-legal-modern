"""The outcome of a decision: admitted, partly admitted, dismissed, ...

A court's operative part says what became of the appeal before it: « 1. Le
recours est rejeté dans la mesure où il est recevable. », « Die Beschwerde
wird teilweise gutgeheissen … Im Übrigen wird die Beschwerde abgewiesen »,
« Il ricorso è inammissibile », « au fond : l'admet partiellement ; »,
« dit que le recours est devenu sans objet ». :func:`decision_outcome`
reads those clauses and gives one of five outcomes:

- ``admitted``: « admis », « gutgeheissen », « accolto »;
- ``partly_admitted``: « partiellement admis », « teilweise gutgeheissen »,
  « parzialmente accolto », or admitted and dismissed for the rest
  (« pour le surplus », « im Übrigen », « per il resto »);
- ``dismissed``: « rejeté », « abgewiesen », « respinto » (also when part
  of the appeal is inadmissible: « rejeté dans la mesure où il est
  recevable »);
- ``inadmissible``: « irrecevable », « nicht eingetreten »,
  « inammissibile », « irricevibile »;
- ``moot``: « sans objet », « gegenstandslos », « privo d'oggetto ».

It is strict on purpose: a wrong badge is worse than none. Only the
operative part :func:`lr_legal.split_decision` finds is read (published
ATF/BGE extracts have none), only clauses about the appeal itself count
(« La demande d'assistance judiciaire est rejetée » does not), the reading
stops where the court restates a dispositif (« comme suit : », « wie
folgt », « statuant à nouveau »), and several appeals ruled differently
(« L'appello di AP 1 è respinto. L'appello del procuratore pubblico è
accolto. ») give no outcome. First-instance judgments (convictions,
acquittals), ECtHR judgments on the merits (violation or not) and
admissibility rulings that only declare an application admissible have no
outcome either.

A court that classifies its own decisions (the Geneva chambers' « résultat »
field: ``ADMIS``, ``PARTIELMNT ADMIS``, ``REJETE``, ``IRRECEVABLE``, ``SANS
OBJET``) is read with :func:`outcome_from_label` instead.

Pure Python, unit-tested on trimmed real decisions.
"""

from __future__ import annotations

import re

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
    """An outcome and the operative words it was read from.

    Parameters
    ----------
    outcome
        The decision's outcome.
    passage
        The operative clauses that decide it (empty when the outcome comes
        from the court's own classification).
    """

    outcome: DecisionOutcome
    passage: str


def _words(*alternatives: str, before: str = r"\w") -> re.Pattern[str]:
    return re.compile(
        rf"(?<![{before}])(?:" + "|".join(alternatives) + r")(?!\w)",
        re.IGNORECASE,
    )


# What the clause is about: the appeal, the claim, an ECtHR application.
# Not « Beschwerdeführer », « recourant », « SchKG-Klagen », « la demande
# d'assistance judiciaire » or « la requête de mesures provisionnelles ».
_SUBJECT_RE = _words(
    r"recours",
    r"appels?",
    r"Beschwerden?",
    r"Berufung(?:en)?",
    r"Rekurse?",
    r"ricors[oi]",
    r"appell[oi]",
    r"reclam[oi]",
    r"Revisionsgesuche?",
    r"Klagen?",
    r"petizion[ei]",
    r"demandes? de révision",
    r"domand[ae] di revisione",
    r"requ[êeé]tes?(?!\s+(?:d['\u2019]|de\s|des\s|du\s|en\s|tendant|pour\s))",
    r"(?:the|this) applications?",
    before=r"\w-",
)
# Only « sans objet » applies to the whole proceedings.
_MOOT_SUBJECT_RE = _words(
    r"cause",
    r"procédure",
    r"Verfahren",
    r"Beschwerdeverfahren",
    r"Berufungsverfahren",
    r"caus[ae]",
    r"procedur[ae]",
    r"procediment[oi]",
)
# Instructions on appeal mention the « recours » without ruling on it.
_NOT_SUBJECT_RE = re.compile(
    r"(?:voies?|mémoire|délai|acte)\s+de\s+recours|"
    r"recours\s+(?:au|auprès du)\s+Tribunal\s+fédéral|"
    # The court's name: « la Chambre des recours civile », « l'Autorité de
    # recours en matière pénale », « la Chambre pénale d'appel et de
    # révision », « la Corte dei reclami penali », « la Corte di appello ».
    r"(?:Chambre|Cour|Autorité|Commission|Instance|Section)\s+(?:\w+\s+)?"
    r"(?:de\s+|des\s+|d['\u2019]\s*)(?:recours|appel)|"
    r"Corte\s+(?:dei\s+(?:reclami|ricorsi)|d['\u2019]\s*appello|di\s+appello)",
    re.IGNORECASE,
)
# A clause about costs or a side request names the appeal after them
# (« La richiesta di rifusione delle spese … del ricorso è respinta »,
# « Rejette les exceptions préliminaires … de la requête »).
_ANCILLARY_RE = _words(
    r"frais",
    r"dépens",
    r"émoluments?",
    r"indemnités?",
    r"assistance (?:judiciaire|juridique)",
    r"effet suspensif",
    r"mesures? (?:provisionnelles?|superprovisionnelles?)",
    r"demandes?",
    r"conclusions?",
    r"exceptions?",
    r"griefs?",
    r"\w*kosten",
    r"\w*gebühr(?:en)?",
    r"Entschädigung(?:en)?",
    r"Genugtuung",
    r"\w*gesuche?s?",
    r"\w*anträge?n?",
    r"\w*begehren?s?",
    r"unentgeltliche",
    r"aufschiebende",
    r"spese",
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


def _names_subject(clause: str) -> bool:
    """Whether ``clause`` is about the appeal, not a side matter."""
    subject = _SUBJECT_RE.search(clause)
    if subject is None:
        return False
    side = _ANCILLARY_RE.search(clause, 0, subject.start())
    return side is None


# A clause without the subject, about it: « au fond : l'admet
# partiellement ; », « le rejette ; », « Im Übrigen wird sie abgewiesen ».
_PRONOUN_RE = re.compile(
    r"^(?:\W*(?:au fond|sur le fond|nel merito|im übrigen|im Übrigen|"
    r"pour le surplus|per il resto)\W*)?"
    r"(?:(?:[IVX]{1,4}|\d{1,2}|[a-h])[.)]\s*)*"
    r"(?:(?:l['\u2019]\s*|les?\s+|la\s+)(?:admet|rejette|déclare)|"
    r"(?:lo|la|li|le)\s+(?:accoglie|respinge|dichiara))|"
    r"(?<!\w)(?:(?:wird|werden)\s+sie|sie\s+(?:wird|werden))(?!\w)",
    re.IGNORECASE,
)
_ADMITTED_RE = _words(
    r"admise?s?",
    r"admet(?:tent)?",
    r"admettant",
    r"gutgeheissen",
    r"gutgeheißen",
    r"Gutheissung",
    r"Gutheißung",
    r"accolt[oiae]",
    r"accoglie",
    r"accoglimento",
)
_PARTLY_RE = _words(
    r"partiellement",
    r"teilweise[rn]?",
    r"parzialmente",
    r"parziale",
    r"in parte",
)
_DISMISSED_RE = _words(
    r"rejetée?s?",
    r"rejette(?:nt)?",
    r"abgewiesen",
    r"Abweisung",
    r"respint[oiae]",
    r"respinge",
    r"reiett[oiae]",
)
_INADMISSIBLE_RE = _words(
    r"irrecevables?",
    r"n['\u2019]entre pas en matière",
    r"nicht eingetreten",
    r"Nichteintreten",
    r"inammissibil[ei]",
    r"irricevibil[ei]",
    r"non (?:si )?entra nel merito",
    r"inadmissible",
)
# « recevable » / « zulässig » / « admissible » next to « irrecevable pour
# le surplus » is a ruling on admissibility, the merits are elsewhere.
_ADMISSIBLE_RE = _words(
    r"(?<!ir)recevables?",
    r"(?<!un)zulässig",
    r"(?<!ir)ricevibil[ei]",
    r"(?<!in)ammissibil[ei]",
    r"(?<!in)admissible",
)
_MOOT_RE = _words(
    r"sans objet",
    r"gegenstandslos",
    r"priv[oaie] (?:d['\u2019]\s*|di )oggetto",
    r"senza oggetto",
)
# The decision under appeal set aside, amended or upheld (counted only
# once the appeal has been named).
_AMENDED_RE = _words(
    r"annulée?s?",
    r"annule",
    r"aufgehoben",
    r"annullat[oiae]",
    r"annulla",
    r"réformée?s?",
    r"réforme",
    r"reformiert",
    r"riformat[oiae]",
    r"modifiée?s?",
    r"abgeändert",
    r"modificat[oiae]",
)
_CONFIRMED_RE = _words(
    r"confirmée?s?",
    r"confirme",
    r"bestätigt",
    r"confermat[oiae]",
    r"conferma",
)
# « Pour le surplus, le recours est rejeté »: the rest of the same appeal.
_RESIDUAL_RE = _words(
    r"pour le surplus",
    r"au surplus",
    r"im übrigen",
    r"weitergehend",
    r"per il resto",
    r"per il rimanente",
    r"for the rest",
    r"the remainder",
)
# The court restates a dispositif: what follows is not its ruling on the
# appeal (« statuant à nouveau : 1. … rejette les conclusions », « wird …
# bestätigt: "1. Die Klage wird teilweise gutgeheissen" »).
_RESTATED_RE = re.compile(
    r"comme (?:il )?suit|suivante?s?\s*:|wie folgt|Folgendes|"
    r"statuant (?:à|de) nouveau|nuovamente statuendo|statuendo nuovamente|"
    r"neu gefasst|:\s*(?=[\"«„“])",
    re.IGNORECASE,
)
# The instructions on appeal close the operative part (« Gegen dieses
# Urteil kann innert 10 Tagen … Berufung angemeldet werden. … wird auf
# die Berufung … nicht eingetreten »).
_INSTRUCTIONS_RE = re.compile(
    r"Rechtsmittel|Gegen (?:diesen|dieses|den vorliegenden) \w+ kann|"
    r"kann innert|peut (?:être porté|faire l['\u2019]objet)|"
    r"(?:former|faire l['\u2019]objet d['\u2019]un) recours|"
    r"voies? de recours (?:contre|ouvertes?)|délai de recours|"
    r"Rimedi giuridici|"
    r"(?:può|possono) essere impugnat|"
    r"conformément aux art(?:icles|\.) 82|"
    r"(?:Contro|Avverso) (?:la presente|questa|il presente) ",
    re.IGNORECASE,
)
# Numbering before a ruling, left out of the passage (« 1. », « II. »).
_NUMBERING_RE = re.compile(r"^(?:(?:[IVX]{1,4}|\d{1,2}|[a-h])[.)]\s*)+")
# « déclare sans objet le recours en tant qu'il porte sur … »: part of it.
_PARTIAL_RE = _words(
    r"en tant qu(?:e|['\u2019]\w+)",
    r"dans la mesure où",
    r"soweit",
    r"in quanto",
    r"nella misura",
    r"pour le surplus",
    r"im übrigen",
    r"per il resto",
)
_WINDOW_CHARS = 2500
_PASSAGE_CHARS = 500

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
_MOOT, _AMENDED, _CONFIRMED, _MIXED = "moot", "amended", "confirmed", "mixed"
_POSITIVE = {_ADMITTED, _PARTLY}
_NEGATIVE = {_DISMISSED, _INADMISSIBLE}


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


def _kind(clause: str, subject_seen: bool) -> str | None:
    """What one operative clause says about the appeal, if anything."""
    admitted = bool(_ADMITTED_RE.search(clause))
    partly = bool(_PARTLY_RE.search(clause))
    dismissed = bool(_DISMISSED_RE.search(clause))
    inadmissible = bool(_INADMISSIBLE_RE.search(clause))
    if admitted and partly:
        return _PARTLY
    if admitted and (dismissed or inadmissible):
        return _PARTLY if _RESIDUAL_RE.search(clause) else _MIXED
    if admitted:
        return _ADMITTED
    if dismissed:
        return _DISMISSED
    if inadmissible:
        if _ADMISSIBLE_RE.search(clause):
            return None
        return _INADMISSIBLE
    if _MOOT_RE.search(clause):
        return _MOOT
    if subject_seen and _AMENDED_RE.search(clause):
        return _PARTLY if partly else _AMENDED
    if subject_seen and _CONFIRMED_RE.search(clause):
        return _CONFIRMED
    return None


def _combine(kinds: list[tuple[str, str]]) -> DecisionOutcome | None:
    """One outcome for the clauses' kinds, ``None`` when they disagree."""
    found = [kind for kind, _ in kinds]
    if _MIXED in found:
        return None
    if _MOOT in found and set(found) != {_MOOT}:
        # Moot in part (« en tant qu'il porte sur … ») beside the ruling on
        # the rest; moot for one appeal and ruled for another: no outcome.
        if any(k == _MOOT and not _PARTIAL_RE.search(c) for k, c in kinds):
            return None
        kinds = [(k, c) for k, c in kinds if k != _MOOT]
        found = [kind for kind, _ in kinds]
    main = [kind for kind in found if kind not in (_AMENDED, _CONFIRMED)]
    if _MOOT in main:
        return DecisionOutcome.MOOT
    positive = [kind for kind in main if kind in _POSITIVE]
    if positive:
        first = found.index(positive[0])
        for index, (kind, clause) in enumerate(kinds):
            if kind in _NEGATIVE and (
                index < first or not _RESIDUAL_RE.search(clause)
            ):
                return None  # another appeal, ruled the other way
        if _PARTLY in positive or any(k in _NEGATIVE for k in main):
            return DecisionOutcome.PARTLY_ADMITTED
        return DecisionOutcome.ADMITTED
    if main:
        if all(_RESIDUAL_RE.search(clause) for _, clause in kinds):
            return None  # only the rest of an appeal ruled elsewhere
        if set(main) == {_INADMISSIBLE}:
            return DecisionOutcome.INADMISSIBLE
        return DecisionOutcome.DISMISSED
    # Only the decision under appeal: set aside, amended, upheld.
    amended, confirmed = _AMENDED in found, _CONFIRMED in found
    if amended and confirmed:
        return DecisionOutcome.PARTLY_ADMITTED
    if amended:
        return DecisionOutcome.ADMITTED
    if confirmed:
        return DecisionOutcome.DISMISSED
    return None


def _ruling(clause: str) -> str:
    """A clause without the formula and numbering that lead its ruling.

    « Par ces motifs, le Tribunal fédéral prononce : 1. Le recours est
    rejeté. » gives « Le recours est rejeté. ».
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
    # The court's name is no ruling word (« LA CHAMBRE PÉNALE D'APPEL »).
    masked = _NOT_SUBJECT_RE.sub(lambda name: " " * len(name[0]), clause)
    first = min(
        (match.start() for word in words if (match := word.search(masked))),
        default=0,
    )
    ruling = clause[clause.rfind(":", 0, first) + 1 :].strip()
    return _NUMBERING_RE.sub("", ruling).rstrip(" :") or clause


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
        The outcome and the clauses it was read from; ``None`` when the
        decision has no operative part, its operative part does not rule
        on an appeal, or it rules on several appeals differently.
    """
    if parts is None:
        parts = split_decision(text or "")
    if parts is None or parts.operative is None:
        return None
    start, end = parts.operative
    operative = text[start : min(end, start + _WINDOW_CHARS)]
    kinds: list[tuple[str, str]] = []
    subject_seen = False
    for clause in _clauses(operative):
        if _INSTRUCTIONS_RE.search(clause):
            break
        restated = _RESTATED_RE.search(clause)
        if restated is not None:
            clause = clause[: restated.end()]
        cleaned = _NOT_SUBJECT_RE.sub(" ", clause)
        has_subject = _names_subject(_ruling(cleaned))
        about = (
            has_subject
            or (subject_seen and bool(_PRONOUN_RE.search(clause)))
            or (
                bool(_MOOT_RE.search(clause))
                and bool(_MOOT_SUBJECT_RE.search(cleaned))
            )
        )
        subject_seen = subject_seen or has_subject
        kind = _kind(clause, subject_seen)
        if kind is not None and (about or kind in (_AMENDED, _CONFIRMED)):
            kinds.append((kind, clause))
        if restated is not None:
            break
    outcome = _combine(kinds)
    if outcome is None:
        return None
    passage = " ".join(_ruling(clause) for _, clause in kinds)
    if len(passage) > _PASSAGE_CHARS:
        passage = passage[: _PASSAGE_CHARS - 1].rstrip() + "…"
    return OutcomeRuling(outcome=outcome, passage=passage)
