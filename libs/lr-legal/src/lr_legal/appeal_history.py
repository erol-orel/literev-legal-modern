"""Subsequent history: a later decision ruling on an appeal against this one.

A decision on appeal names the decision under appeal in its header, before
the facts: "Objet …, recours contre l'arrêt rendu le 22 janvier 2024 par
l'Autorité de recours en matière pénale du Tribunal cantonal …
(ARMP.2023.167/sk). Faits: …", "Beschwerde gegen die Verfügung des
Kantonsgerichts Schwyz … vom 29. September 2021 (GPR 2021 8). Sachverhalt:".
Its operative part then says what became of it: "1. Le recours est admis.
L'arrêt attaqué est annulé …", "Die Beschwerde wird abgewiesen, soweit
darauf einzutreten ist." For a cantonal decision this is the most important
signal there is: the decision may have been set aside.

A case number alone is not enough: every decision of a Geneva procedure
shares its ``P/14384/2021``, and a cantonal court reuses its case number for
the decision it takes after a remand. The appeal clause must therefore name
both the case number and the decision's date ("du 7 décembre 2023", "vom
29. September 2021", "del 7 dicembre 2023").

This module reads those two places with a narrow heuristic — the header up
to "Faits" / "Sachverhalt" / "Fatti", the operative part after "Par ces
motifs" / "Demnach erkennt" / "Per questi motivi" — kept apart from the
rest so a structure detector that splits a decision into its parts can
replace :func:`decision_header` and :func:`operative_part` later. Pure
Python, unit-tested in isolation.
"""

from __future__ import annotations

import re

from dataclasses import dataclass
from enum import Enum
from typing import Sequence

__all__ = [
    "APPEAL_NOUNS",
    "APPEAL_PREPOSITIONS",
    "AppealOutcome",
    "AppealRuling",
    "appeal_ruling",
    "decision_header",
    "operative_part",
]


class AppealOutcome(str, Enum):
    """What an appeal ruling did to the decision under appeal."""

    SET_ASIDE = "set_aside"  # admis / gutgeheissen / accolto, annulé
    PARTLY_SET_ASIDE = "partly_set_aside"  # partiellement admis
    DISMISSED = "dismissed"  # rejeté / abgewiesen / respinto, irrecevable


@dataclass(frozen=True)
class AppealRuling:
    """The outcome of an appeal and the operative words that decide it."""

    outcome: AppealOutcome
    passage: str


#: Words of the appeal clause, for a search that finds the candidate
#: rulings: a noun, then within a few words a preposition ("recours en
#: matière pénale contre", "Beschwerde in Strafsachen gegen").
APPEAL_NOUNS: tuple[str, ...] = (
    "recours",
    "appel",
    "Beschwerde",
    "Berufung",
    "Rekurs",
    "ricorso",
    "appello",
    "reclamo",
)
APPEAL_PREPOSITIONS: tuple[str, ...] = ("contre", "gegen", "contro")

# The header ends where the facts or the reasoning start.
_HEADER_END_RE = re.compile(
    r"(?<!\w)(?:Faits|En fait|Sachverhalt|Fatti|In fatto|Considérant en fait|"
    r"Considérant en droit|Erwägungen|Considerando in fatto|Ritenuto in fatto)"
    r"\s*:",
)
_HEADER_CHARS = 4000
_APPEAL_CLAUSE_RE = re.compile(
    r"(?<!\w)(?:recours|appel|Beschwerde|Berufung|Rekurs|ricorso|appello|"
    r"reclamo)(?:\s+[\w'.-]+){0,4}?\s+(?:contre|gegen|contro)\s+"
    r"(?:l[ae']|le|les|das|den|die|la|il|lo)",
    re.IGNORECASE,
)

_MONTHS = {
    month: number
    for number, names in enumerate(
        (
            "janvier januar jänner gennaio",
            "février fevrier februar febbraio",
            "mars märz marzo",
            "avril april aprile",
            "mai maggio",
            "juin juni giugno",
            "juillet juli luglio",
            "août aout august agosto",
            "septembre september settembre",
            "octobre oktober ottobre",
            "novembre november",
            "décembre decembre dezember dicembre",
        ),
        start=1,
    )
    for month in names.split()
}
_DATE_RE = re.compile(
    r"(?<!\d)(?P<day>\d{1,2})(?:er|°|º)?\.?\s*(?:(?P<month>"
    + "|".join(sorted(_MONTHS, key=len, reverse=True))
    + r")\s+|(?P<number>\d{1,2})\.)(?P<year>(?:19|20)\d{2})(?!\d)",
    re.IGNORECASE,
)

# The operative part opens with the court's formula; the last one in the
# text is the court's own (earlier ones may be quoted). A bare
# "Dispositiv" is not one: "Dispositiv-Ziffer 3" is cited in the reasons.
_OPERATIVE_RE = re.compile(
    r"(?:Par ces motifs|PAR CES MOTIFS|Demnach erkennt|Demnach beschliesst|"
    r"Per questi motivi|Es wird (?:erkannt|beschlossen)\s*:|"
    r"(?:Dispositiv|Dispositif|Dispositivo)\s*:)",
)
# "…, le Tribunal fédéral prononce :", "das Bundesgericht:".
_FORMULA_END_RE = re.compile(r"^[^.:]{0,80}:")
_OPERATIVE_CHARS = 1500
# The signature closes it.
_SIGNATURE_RE = re.compile(
    r"(?:Lausanne|Luzern|Lucerne|Bellinzona|St\. Gallen|Saint-Gall),? "
    r"(?:le |den )?\d|Au nom de|Im Namen de|In nome de"
)
# A clause ends at a semicolon, or at a full stop that is not a day's
# ("vom 6. Oktober"), a numbering's ("2. Le recours") or an
# abbreviation's ("200 fr. est allouée", "art. 429", "M. A______"); a
# year's is ("… 6B_254/2024. 3. La demande").
_CLAUSE_END_RE = re.compile(r"(?P<word>\w*)(?P<mark>[.;])(?=\s|$)")
_ABBREVIATIONS = frozenset(
    "abs al art avv bzw ch chf cf cons consid cpv dott dr e erw ff fr let "
    "lett lic lit m me mm mme n nr no p prof s sig ss vgl z ziff".split()
)
# The appeal itself, not "Beschwerdeführer" or "recourant".
_APPEAL_SUBJECT_RE = re.compile(
    r"(?<!\w)(?:recours|appels?|Beschwerden?|Berufungen|Berufung|Rekurse?|"
    r"ricors[oi]|appell[oi]|reclam[oi])(?!\w)",
    re.IGNORECASE,
)
_ALLOWED_RE = re.compile(
    r"(?<!\w)(?:admise?s?|gutgeheissen|gutgeheißen|accolt[oiae])(?!\w)",
    re.IGNORECASE,
)
# The decision under appeal is set aside or amended, whatever the clause's
# subject ("L'arrêt attaqué est annulé", "Das Urteil … wird aufgehoben").
_ANNULLED_RE = re.compile(
    r"(?<!\w)(?:annulée?s?|aufgehoben|annullat[oiae]|réformée?s?|reformiert|"
    r"riformat[oiae])(?!\w)",
    re.IGNORECASE,
)
_DISMISSED_RE = re.compile(
    r"(?<!\w)(?:rejetée?s?|abgewiesen|respint[oiae]|irrecevables?|"
    r"nicht eingetreten|inammissibil[ei]|irricevibil[ei])(?!\w)",
    re.IGNORECASE,
)
_PARTLY_RE = re.compile(
    r"(?<!\w)(?:partiellement|teilweise|parzialmente|in parte)(?!\w)",
    re.IGNORECASE,
)
_EVIDENCE_CHARS = 500
_WS_RE = re.compile(r"\s+")


def _fold(text: str) -> str:
    return _WS_RE.sub(" ", text.replace("\u2019", "'")).strip().casefold()


def decision_header(text: str) -> str:
    """The header of a decision: everything before its facts.

    Returns
    -------
    str
        The text before "Faits :", "Sachverhalt:", "Fatti:" (or the
        reasoning) within the first few thousand characters; empty when no
        such heading is found, so an unusual layout is never guessed.
    """
    end = _HEADER_END_RE.search(text or "", 0, _HEADER_CHARS)
    return text[: end.start()] if end else ""


def operative_part(text: str) -> str:
    """The operative part of a decision, up to its signature.

    Returns
    -------
    str
        The text after the last "Par ces motifs", "Demnach erkennt", "Per
        questi motivi" (or a "Dispositif" heading), cut at the signature;
        empty when there is none.
    """
    starts = list(_OPERATIVE_RE.finditer(text or ""))
    if not starts:
        return ""
    body = text[starts[-1].end() : starts[-1].end() + _OPERATIVE_CHARS]
    formula = _FORMULA_END_RE.match(body)
    if formula is not None:
        body = body[formula.end() :]
    signature = _SIGNATURE_RE.search(body)
    return body[: signature.start()] if signature else body


def _dates(text: str) -> set[str]:
    """ISO dates written out in ``text`` ("7 décembre 2023", "6.10.2022")."""
    found = set()
    for match in _DATE_RE.finditer(text):
        month = (
            _MONTHS[match["month"].casefold()]
            if match["month"]
            else int(match["number"])
        )
        day = int(match["day"])
        if 1 <= month <= 12 and 1 <= day <= 31:
            found.add(f"{match['year']}-{month:02d}-{day:02d}")
    return found


def _names_appealed(
    header: str, phrases: Sequence[str], decision_date: str
) -> bool:
    clause = _APPEAL_CLAUSE_RE.search(header.replace("\u2019", "'"))
    if clause is None:
        return False
    named = _fold(header[clause.start() :])
    return decision_date[:10] in _dates(named) and any(
        re.search(rf"(?<![\w.]){re.escape(_fold(phrase))}(?!\.?\w)", named)
        for phrase in phrases
        if phrase.strip()
    )


def _clauses(text: str) -> list[str]:
    clauses = []
    start = 0
    for end in _CLAUSE_END_RE.finditer(text):
        word = end["word"]
        if end["mark"] == "." and (
            (word.isdigit() and len(word) <= 2)
            or word.casefold() in _ABBREVIATIONS
        ):
            continue
        clauses.append(text[start : end.end()])
        start = end.end()
    clauses.append(text[start:])
    return [" ".join(clause.split()) for clause in clauses if clause.strip()]


def appeal_ruling(
    text: str, phrases: Sequence[str], decision_date: str
) -> AppealRuling | None:
    """How ``text`` ruled on an appeal against the decision of ``phrases``.

    Parameters
    ----------
    text
        A later decision's text.
    phrases
        How the earlier decision is cited (its case number,
        ``ARMP.2023.167``, ``GPR 2021 8``, a docket ``6B_478/2016``).
    decision_date
        The earlier decision's date, ISO ``YYYY-MM-DD``.

    Returns
    -------
    AppealRuling | None
        ``None`` unless the header of ``text`` names one of ``phrases`` and
        ``decision_date`` after its appeal clause ("recours contre …",
        "Beschwerde gegen …", "ricorso contro …") and its operative part
        says whether the appeal was allowed or the decision set aside
        ("admis", "gutgeheissen", "accolto", "annulé", "aufgehoben"),
        partly ("partiellement", "teilweise", "parzialmente", or allowed
        and dismissed in part) or dismissed ("rejeté", "abgewiesen",
        "respinto", "irrecevable", "nicht eingetreten").
    """
    if not decision_date or not _names_appealed(
        decision_header(text), phrases, decision_date
    ):
        return None
    return _ruling(operative_part(text))


def _ruling(operative: str) -> AppealRuling | None:
    """The outcome an operative part gives the appeal, if it says."""
    allowed = partly = dismissed = False
    evidence: list[str] = []
    for clause in _clauses(operative):
        about_appeal = bool(_APPEAL_SUBJECT_RE.search(clause))
        set_aside = bool(_ANNULLED_RE.search(clause)) or (
            about_appeal and bool(_ALLOWED_RE.search(clause))
        )
        rejected = about_appeal and bool(_DISMISSED_RE.search(clause))
        if not set_aside and not rejected:
            continue
        partly = partly or (set_aside and bool(_PARTLY_RE.search(clause)))
        allowed = allowed or set_aside
        dismissed = dismissed or rejected
        evidence.append(clause)
    if not evidence:
        return None
    if partly or (allowed and dismissed):
        outcome = AppealOutcome.PARTLY_SET_ASIDE
    elif allowed:
        outcome = AppealOutcome.SET_ASIDE
    else:
        outcome = AppealOutcome.DISMISSED
    passage = " ".join(evidence)
    if len(passage) > _EVIDENCE_CHARS:
        passage = passage[: _EVIDENCE_CHARS - 1].rstrip() + "…"
    return AppealRuling(outcome=outcome, passage=passage)
