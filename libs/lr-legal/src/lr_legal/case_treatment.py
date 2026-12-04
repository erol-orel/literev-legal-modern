"""Classify how one decision *treats* another it cites.

An edge in the citation graph says "A cites B"; it does not say *how*. This
module labels the citing passage — the sentence around the citation — with a
treatment, so a decision that has been overruled or criticised can be flagged
"verify: still good law?" and distinguishing authority can be surfaced.

Phase 2 of the adverse-authority feature (see ``docs/adverse-authority.md``).
It is a **deterministic, explainable** keyword classifier — multilingual
(fr/de/it) — chosen over an LLM on purpose: a citation-treatment label drives a
professional-stakes warning, so it must be reproducible and its evidence (the
matched cue and passage) inspectable. An LLM pass can be layered on later for
the ambiguous middle; the heuristic is the dependable floor.

Pure Python (no Django, no network), unit-tested in isolation.
"""

from __future__ import annotations

import re

from enum import Enum

__all__ = [
    "Treatment",
    "classify_treatment",
    "is_negative_treatment",
    "treatment_cues",
]


class Treatment(str, Enum):
    """How a citing decision treats the decision it cites (most→least severe)."""

    OVERRULED = "overruled"  # revirement / abandoned / no longer good law
    CRITICIZED = "criticized"  # doubted / contestable
    DISTINGUISHED = "distinguished"  # does not apply to these facts
    FOLLOWED = "followed"  # confirmed / applied
    CITED = "cited"  # neutral mention (default)


# Cue phrases per treatment, ordered strongest-first. Multilingual (fr/de/it),
# lower-case, matched case-insensitively at the start of a word on a
# whitespace-normalised passage. Deliberately narrow — a false "overruled" is
# worse than a missed one, so only cues that, measured on citing passages,
# speak of case law: "confirmée" alone is mostly the lower court's judgment
# ("la condamnation étant confirmée"), "gemäss" / "conformément à" a statute,
# "contrairement à" / "a differenza di" a party's argument ("contrairement à
# ce que soutient le recourant"), "nicht anwendbar" / "ne s'applique pas" a
# provision ("Art. 430 StPO ist nicht anwendbar"), "aufgegeben" anything
# given up ("seinen Wohnsitz aufgegeben").
_CUES: tuple[tuple[Treatment, tuple[str, ...]], ...] = (
    (
        Treatment.OVERRULED,
        (
            "revirement de jurisprudence",
            "changement de jurisprudence",
            "abandonne la jurisprudence",
            "ne saurait être maintenue",
            "n'est plus valable",
            "n'est plus d'actualité",
            "praxisänderung",
            "wird aufgegeben",
            "nicht mehr gefolgt",
            "nicht mehr festgehalten",
            "cambiamento di giurisprudenza",
            "non più valida",
        ),
    ),
    (
        Treatment.CRITICIZED,
        (
            "critiquée",
            "critiquable",
            "contestable",
            "doute sur",
            "kritisiert",
            "zweifelhaft",
            "criticata",
            "discutibile",
        ),
    ),
    (
        Treatment.DISTINGUISHED,
        (
            "à distinguer",
            "se distingue",
            "cas différent",
            "contrairement à l'arrêt",
            "contrairement à l'atf",
            "contrairement au cas",
            "contrairement à l'affaire",
            "abzugrenzen",
            "im unterschied zu bge",
            "im unterschied zum urteil",
            "im unterschied zum entscheid",
            "anders als in bge",
            "a differenza della dtf",
            "a differenza della sentenza",
            "a differenza del caso",
        ),
    ),
    (
        Treatment.FOLLOWED,
        (
            "confirme la jurisprudence",
            "confirme sa jurisprudence",
            "conformément à la jurisprudence",
            "dans le même sens",
            "il y a lieu de suivre",
            "selon la jurisprudence",
            "jurisprudence constante",
            "bestätigt die rechtsprechung",
            "bestätigt seine rechtsprechung",
            "gemäss der rechtsprechung",
            "gemäss rechtsprechung",
            "gemäss ständiger rechtsprechung",
            "gemäss bundesgerichtlicher rechtsprechung",
            "nach ständiger rechtsprechung",
            "nach der rechtsprechung",
            "in gleichem sinne",
            "conferma la giurisprudenza",
            "conformemente alla giurisprudenza",
            "secondo la giurisprudenza",
            "giurisprudenza costante",
        ),
    ),
)
_CUE_PATTERNS: tuple[tuple[Treatment, re.Pattern[str]], ...] = tuple(
    (
        treatment,
        re.compile(
            "|".join(rf"(?<!\w){re.escape(cue)}" for cue in cues),
            re.IGNORECASE,
        ),
    )
    for treatment, cues in _CUES
)

# A negation in the clause before a cue cancels it: "dont les principes
# n'ont pas été affectés par le changement de jurisprudence", "weder eine
# Praxisänderung", "ne sauraient conduire à un revirement de jurisprudence".
# The clause starts after the last ";", ":", "?", "!" or sentence end
# (abbreviations such as "art. 42" or "lit. c" do not end it) and is cut to
# the last _NEGATION_WINDOW characters.
_NEGATION_RE = re.compile(
    r"(?<!\w)(?:n'(?=\w)|(?:ne|pas|aucune?|nullement|ni|sans|nicht|"
    r"kein(?:e[mnrs]?)?|weder|ohne|non|nessun[oa]?|né|senza)(?!\w))",
    re.IGNORECASE,
)
_CLAUSE_END_RE = re.compile(r"[;:!?]|\.\s+(?=[A-ZÀ-ÖØ-Þ])")
_NEGATION_WINDOW = 120
_WS_RE = re.compile(r"\s+")


def _normalise(passage: str) -> str:
    return _WS_RE.sub(" ", passage.replace("\u2019", "'")).strip()


def _negated(text: str, position: int) -> bool:
    """Whether the clause before ``text[position]`` holds a negation."""
    start = max(0, position - _NEGATION_WINDOW)
    # One character past the cue, so a sentence end right before it counts.
    for end in _CLAUSE_END_RE.finditer(text, start, position + 1):
        start = min(end.end(), position)
    return bool(_NEGATION_RE.search(text, start, position))


def classify_treatment(passage: str) -> Treatment:
    """Return the treatment expressed in a citing ``passage``.

    Scans strongest-cue-first and skips a cue negated in its clause; falls
    back to ``CITED`` (a neutral mention) when no cue matches, so an
    unrecognised passage never over-claims.
    """
    text = _normalise(passage or "")
    if not text:
        return Treatment.CITED
    for treatment, pattern in _CUE_PATTERNS:
        for match in pattern.finditer(text):
            if not _negated(text, match.start()):
                return treatment
    return Treatment.CITED


def treatment_cues(treatment: Treatment) -> tuple[str, ...]:
    """The lower-cased cue phrases that signal ``treatment``.

    Lets a search look for the passages that may carry a treatment (a
    negative one is rare, and may be anywhere among the citing decisions)
    before :func:`classify_treatment` confirms each passage.
    """
    for candidate, cues in _CUES:
        if candidate is treatment:
            return cues
    return ()


def is_negative_treatment(treatment: Treatment) -> bool:
    """Whether the treatment should trigger a "verify: still good law?" flag."""
    return treatment in (Treatment.OVERRULED, Treatment.CRITICIZED)
