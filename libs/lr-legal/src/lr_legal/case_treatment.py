"""Classify how one decision *treats* a decision it cites.

An edge in the citation graph says "A cites B"; it does not say *how*. This
module reads the sentence around one citation of B in A's text and labels it
with a treatment, so a decision whose case law has been abandoned or
criticised can be flagged "verify: still good law?" and distinguishing
authority can be surfaced.

Phase 2 of the adverse-authority feature (see ``docs/adverse-authority.md``).
It is a **deterministic, explainable** rule set — multilingual (fr/de/it) —
chosen over an LLM on purpose: a treatment label drives a professional-stakes
warning, so it must be reproducible and its evidence (the passage)
inspectable. Every rule ties the cue to *this* citation, not to the passage:

* **overruled** — the citation is named as case law that no longer stands:
  the reference of "la jurisprudence antérieure" or "die frühere
  Rechtsprechung" in a sentence about a change ("en modification de la
  jurisprudence antérieure (ATF 134 IV 132)"), the subject of "überholt",
  the object of "abandonner la jurisprudence". "Revirement de
  jurisprudence" and "Praxisänderung" are *not* cues: in citing passages
  they name the decision that made the change far more often than the one
  it overruled ("dans l'ATF 134 I 75, le Tribunal fédéral a procédé à un
  revirement").
* **criticized** — the case law is reported as criticised: "Cette
  jurisprudence est critiquée par une partie de la doctrine" right after
  the citation, "BGE … wird in der Lehre kritisiert". A party criticising
  the facts ("les constatations sont critiquées") is not one.
* **distinguished** — the court sets the present case apart from the cited
  one: "contrairement à l'arrêt 6B_461/2018", "anders als in BGE 142 IV
  307", "la présente cause se distingue de l'espèce de l'arrêt …", "das
  angeführte Urteil … sei nicht vergleichbar".

Anything else is **cited**. A label is kept only while a probe of the
corpus finds at least nine in ten of its passages right; "followed" did not
pass and is not a label (``docs/adverse-authority.md``). Pure Python (no
Django, no network), unit-tested in isolation.
"""

from __future__ import annotations

import re

from enum import Enum
from typing import Iterable

from .case_citations import find_citation_spans

__all__ = [
    "Treatment",
    "classify_treatment",
    "is_negative_treatment",
    "most_severe",
    "treatment_cues",
    "treatment_passage",
]


class Treatment(str, Enum):
    """How a citing decision treats the decision it cites (most→least severe)."""

    OVERRULED = "overruled"  # named as case law that no longer stands
    CRITICIZED = "criticized"  # its case law is reported as criticised
    DISTINGUISHED = "distinguished"  # the present case is set apart from it
    CITED = "cited"  # any other mention (default)


SEVERITY: tuple[Treatment, ...] = tuple(Treatment)

# Phrases that a passage carrying the treatment always contains, for a
# search that finds such passages before the classifier confirms them. They
# are whole words without apostrophes, so a search engine's analyzer reads
# them like the text; inflections are listed.
_SEARCH_CUES: dict[Treatment, tuple[str, ...]] = {
    Treatment.OVERRULED: (
        "jurisprudence antérieure",
        "jurisprudence ancienne",
        "jurisprudence précédente",
        "ancienne jurisprudence",
        "précédente jurisprudence",
        "pratique antérieure",
        "pratique ancienne",
        "pratique précédente",
        "ancienne pratique",
        "précédente pratique",
        "frühere Rechtsprechung",
        "früheren Rechtsprechung",
        "frühere Praxis",
        "früheren Praxis",
        "bisherige Rechtsprechung",
        "bisherigen Rechtsprechung",
        "bisherige Praxis",
        "bisherigen Praxis",
        "alte Rechtsprechung",
        "alten Rechtsprechung",
        "alte Praxis",
        "alten Praxis",
        "giurisprudenza precedente",
        "giurisprudenza anteriore",
        "giurisprudenza previgente",
        "prassi precedente",
        "prassi anteriore",
        "prassi previgente",
        "precedente giurisprudenza",
        "precedente prassi",
        "überholt",
        "abandonne",
        "abandonné",
        "abandonnée",
        "abandonnés",
        "abandonnées",
        "abandonner",
        "aufgegeben",
        "aufzugeben",
        "nicht mehr festgehalten",
        "nicht länger festgehalten",
        "abbandonata",
        "abbandonato",
        "abbandonare",
    ),
    Treatment.CRITICIZED: (
        "critiqué",
        "critiquée",
        "critiqués",
        "critiquées",
        "critiques",
        "kritisiert",
        "Kritik",
        "criticata",
        "criticato",
        "criticate",
    ),
    Treatment.DISTINGUISHED: (
        "contrairement",
        "différence",
        "anders als",
        "im Unterschied",
        "a differenza",
        "diversamente",
        "distingue",
        "distinguent",
        "unterscheidet",
        "unterscheiden",
        "vergleichbar",
        "übertragbar",
        "comparable",
        "comparables",
        "transposable",
        "transposables",
        "paragonabile",
        "paragonabili",
        "anders",
    ),
}

_CASE_NOUN = (
    r"(?:jurisprudences?|pratiques?|arrêts?|ATF|Rechtsprechung|Praxis|"
    r"Entscheid\w*|Urteil\w*|Bundesgerichts\w*|BGE|giurisprudenza|prassi|"
    r"sentenz[ae]|DTF)"
)
_CASE_NOUN_RE = re.compile(rf"(?<!\w){_CASE_NOUN}(?!\w)", re.IGNORECASE)

# --- overruled -------------------------------------------------------------
# Case law named as former. "antérieure à l'arrêt X" is the case law before
# X: X made the change.
_FORMER_RE = re.compile(
    r"(?<!\w)(?:"
    r"(?:ancienne|précédente) (?:jurisprudence|pratique)"
    r"|(?:jurisprudence|pratique) (?:antérieure|ancienne|précédente)"
    r"(?! (?:à|au|aux) )"
    r"|(?:frühere|bisherige|alte)[nrs]? (?:Rechtsprechung|Praxis)"
    r"|(?:giurisprudenza|prassi) (?:precedente|anteriore|previgente)"
    r"|precedente (?:giurisprudenza|prassi)"
    r")(?!\w)",
    re.IGNORECASE,
)
# "früher", "ancien", "alt" say the case law is gone; "bisherig",
# "antérieur", "précédent" only that it came before, so the sentence must
# also speak of a change.
_FORMER_ONLY_RE = re.compile(
    r"(?<!\w)(?:ancienne|frühere[nrs]?|alte[nrs]?)(?!\w)", re.IGNORECASE
)
_CHANGE_RE = re.compile(
    r"(?<!\w)(?:modifi\w*|abandon\w*|renon\w*|revirement|changement|"
    r"alors que|contrairement|désormais|dorénavant|Änderung|geändert|"
    r"abgewichen|abweich\w*|abgerückt|aufgegeben|Gegensatz|überholt|"
    r"mutament\w*|cambiament\w*|modific\w*|abbandon\w*|contrariamente)"
    r"(?!\w)",
    re.IGNORECASE,
)
# "une ancienne jurisprudence, antérieure à celle publiée sous l'ATF X":
# X is the case law that came after.
_BEFORE_RE = re.compile(
    r"(?<!\w)(?:antérieure?s? (?:à|au|aux)|avant|vor (?:dem|der|BGE)|"
    r"prima d\w*|anteriore a\w*)(?!\w)",
    re.IGNORECASE,
)
# Former case law that is confirmed, codified or referred to is still law.
_CONFIRM_RE = re.compile(
    r"(?<!\w)(?:confirm\w*|bestätig\w*|conferm\w*|kodifiziert|codifi\w*|"
    r"références?|Hinweis\w*|verwiesen|renvoi\w*|rinvi\w*)(?!\w)",
    re.IGNORECASE,
)
_OUTDATED_RE = re.compile(r"(?<!\w)überholt(?!\w)", re.IGNORECASE)
_ABANDON_RE = re.compile(
    r"(?<!\w)(?:abandonn\w*|aufgegeben|aufzugeben|"
    r"nicht (?:mehr|länger) festgehalten|abbandonat\w*|abbandonare)(?!\w)",
    re.IGNORECASE,
)
# "abandonne la jurisprudence publiée aux ATF …": the citation names the
# abandoned case law.
_ABANDON_OBJECT_RE = re.compile(
    r"(?<!\w)(?:abandonn\w*|abbandon\w*) (?:la|sa|cette|questa) "
    r"(?:jurisprudence|giurisprudenza)[^().;]{0,40}$",
    re.IGNORECASE,
)
# "la jurisprudence publiée aux ATF …" before "a été abandonnée".
_ATTACHED_NOUN_RE = re.compile(
    r"(?<!\w)(?:jurisprudence|pratique|Rechtsprechung|Praxis|giurisprudenza|"
    r"prassi)(?!\w)[^().;]{0,40}$",
    re.IGNORECASE,
)
_PASSIVE_RE = re.compile(
    r"^[^().;]{0,40}?(?:a été|ont été|est|sont|wird|wurde|ist|è stata|viene)"
    r"\s+(?:\w+\s+){0,3}$",
    re.IGNORECASE,
)
# "die in BGE … begründete Rechtsprechung wird aufgegeben".
_NOUN_PASSIVE_RE = re.compile(
    r"^[^().;]{0,40}?(?:Rechtsprechung|Praxis|jurisprudence|giurisprudenza)"
    r"\s+(?:wird|ist|wurde|a été|est|è stata|viene)\s+(?:\w+\s+){0,3}$",
    re.IGNORECASE,
)

# --- criticized ------------------------------------------------------------
_CRITIC_SUBJECT = (
    r"(?:cette|ladite|une telle) (?:jurisprudence|pratique|solution|approche)"
    r"|(?:diese[rs]?|jene[rs]?) (?:Rechtsprechung|Praxis|Lösung)"
    r"|(?:questa|tale) (?:giurisprudenza|prassi|soluzione)"
)
_CRITIC_PREDICATE = (
    r"(?:(?:est|a été|ont été|étant|été|sont|wird|wurde|ist|sind|è stata|"
    r"viene|venne)\s+(?:\w+\s+){0,4}?(?:critiqu\w+|kritisiert|criticat\w+)"
    r"|fait l'objet de (?:\w+\s+){0,2}critiques"
    r"|(?:ist|wurde)\s+(?:\w+\s+){0,5}?Kritik erwachsen)"
)
# The cue follows the citation in its sentence ("…; cette pratique étant
# critiquée") or opens the next one ("(ATF …). Cette jurisprudence est
# certes critiquée par une partie de la doctrine").
_CRITIC_RE = re.compile(
    rf"(?<!\w)(?:{_CRITIC_SUBJECT})(?!\w)[^.;:]{{0,60}}?{_CRITIC_PREDICATE}"
    r"(?!\w)",
    re.IGNORECASE,
)
# "BGE … wird in der Lehre kritisiert": the citation is the subject.
_CRITIC_AFTER_CITATION_RE = re.compile(
    r"^[^().;:]{0,60}?(?:est|a été|wird|wurde|ist|è stata|viene)\s+"
    r"(?:\w+\s+){0,4}?(?:critiqu\w+|kritisiert|criticat\w+)(?!\w)",
    re.IGNORECASE,
)
# Criticism the court sets aside is not a treatment of the case law.
_CRITIC_DISMISSED_RE = re.compile(
    r"(?<!\w)(?:trotz|entgegen|ungeachtet|malgré|nonobstant|en dépit|"
    r"relativis\w*|nonostante|malgrado|écart\w*|rejet\w*|irrecevables?|"
    r"zurückgewiesen|appellatoir\w*|appellatorisch\w*)(?!\w)",
    re.IGNORECASE,
)

# --- distinguished ---------------------------------------------------------
_UNLIKE_RE = re.compile(
    r"(?<!\w)(?:anders als|im Unterschied zu[mr]?|contrairement (?:à|au|aux)|"
    r"à la différence (?:de|du|des)|a differenza d\w*|diversamente da\w*)"
    r"(?!\w)",
    re.IGNORECASE,
)
# What an "unlike" compares with must be a decision, named before any
# parenthesis or comma: "anders als in dem von der Verteidigung erwähnten
# Urteil 6B_1102/2019", not "anders als im Erwachsenenstrafrecht (vgl.
# Entscheid …)".
_UNLIKE_OBJECT_RE = re.compile(
    r"^[^(),;.]{0,60}?(?<!\w)(?:Urteil\w*|Entscheid\w*|BGE|Fall|Fällen|"
    r"arrêts?|ATF|affaires?|situations? (?:de l'arrêt|examinée|jugée|"
    r"tranchée)|cas (?:jugés?|examinés?|tranchés?)|DTF|sentenz[ae]|cas[oi])"
    r"(?!\w)",
    re.IGNORECASE,
)
# "contrairement aux considérants contraignants de l'arrêt de renvoi" is a
# lower court not following a decision, not the case set apart from it.
_NOT_A_CASE_RE = re.compile(
    r"(?<!\w)(?:considérants?|Erwägung\w*|considerand\w*|injonctions?|"
    r"instructions?|Weisung\w*)(?!\w)",
    re.IGNORECASE,
)
# A party setting the cases apart is an argument, not the court's
# treatment: "Il estime qu'à la différence de ces affaires …".
_PARTY_ARGUMENT_RE = re.compile(
    r"(?<!\w)(?:(?:recourant\w*|appelant\w*|intimé\w*|prévenu\w*|"
    r"requérant\w*|il|elle) (?:estime|soutient|fait valoir|allègue|"
    r"prétend|argue|invoque)|macht\w* geltend|bring\w* vor|"
    r"argumentier\w*|behaupte\w*|sostien\w*|fa valere)(?!\w)",
    re.IGNORECASE,
)
# A comparison of cases: the cited decision as subject or the present case
# as subject.
_NOT_COMPARABLE_RE = re.compile(
    r"(?<!\w)(?:(?:n'est|n'était|ne serait|ne sont|n'étaient) pas "
    r"(?:comparables?|transposables?)|nicht (?:vergleichbar|übertragbar)|"
    r"non (?:è|sono) paragonabil\w+)(?!\w)",
    re.IGNORECASE,
)
_DIFFERS_RE = re.compile(
    r"(?<!\w)(?:(?<!ne )se distingu\w+|unterscheide?t sich|"
    r"unterscheiden sich|si distingu\w+|präsentier\w+ sich [^.;]{0,40}?anders|"
    r"(?:n'est|n'était|ne serait|ne sont|n'étaient) pas "
    r"(?:comparables?|transposables?)|nicht (?:vergleichbar|übertragbar)|"
    r"non (?:è|sono) paragonabil\w+)(?!\w)",
    re.IGNORECASE,
)
# The present case as the subject of "differs".
_PRESENT_RE = re.compile(
    r"(?<!\w)(?:(?:le|du) présent (?:dossier|cas|litige)|"
    r"la présente (?:cause|affaire|espèce)|le cas d'espèce|"
    r"(?:la situation|le cas|les faits) (?:d'espèce|de l'espèce|en l'espèce)|"
    r"(?:der|die|das|des) vorliegenden? (?:Fall|Falles|Sachverhalt|"
    r"Konstellation|Situation|Ausgangslage)|vorliegend|"
    r"die beiden Fälle|les deux (?:cas|affaires)|"
    r"il caso (?:di specie|in esame|concreto)|la fattispecie)(?!\w)",
    re.IGNORECASE,
)
# What the present case differs from must be a decision.
_DIFFERS_OBJECT_RE = re.compile(
    r"(?<!\w)(?:Urteil\w*|Entscheid\w*|Bundesgerichtsentscheid\w*|"
    r"Bundesgerichtsurteil\w*|Fall|Fällen|Sachverhalt\w*|arrêts?|affaires?|"
    r"l'espèce de l'arrêt|sentenz[ae]|cas[oi])(?!\w)",
    re.IGNORECASE,
)
# A cue sentence without a citation of its own points back to the previous
# sentence's: "Le présent dossier se distingue de l'affaire susmentionnée."
_ANAPHOR_RE = re.compile(
    r"(?<!\w)(?:susmentionnée?s?|précitée?s?|citée?s?|invoquée?s?|"
    r"genannten|erwähnten|zitierten|angeführten|jene[mnrs]?|citat[aoei]|"
    r"menzionat[aoei]|richiamat[aoei])(?!\w)",
    re.IGNORECASE,
)

# --- negation --------------------------------------------------------------
# A negation in the clause before a cue cancels it: "n'a pas modifié sa
# jurisprudence antérieure", "ist nicht überholt". The clause starts after
# the last ";" or ":" and is cut to the last _NEGATION_WINDOW characters.
_NEGATION_RE = re.compile(
    r"(?<!\w)(?:n'(?=\w)|(?:ne|pas|aucune?|nullement|sans|nicht|"
    r"kein(?:e[mnrs]?)?|weder|ohne|non|nessun[oa]?|senza)(?!\w))",
    re.IGNORECASE,
)
_NEGATION_WINDOW = 60

# --- sentences -------------------------------------------------------------
# A sentence ends at ". ", "! ", "? " (after a closing bracket or quote too)
# before an upper-case letter, a digit or an opening quote, unless the word
# before the full stop is an abbreviation ("consid. 2", "cf. ATF", "vgl.
# BGE", "z.B. BGE", "S. 242") or the full stop is a German date's ("vom
# 31. Oktober 2013").
_SENTENCE_END_RE = re.compile(
    r"(?P<word>[\w.]*)[.!?…][\"'»”)\]]*\s+(?=[\"'«“(]?[A-ZÀ-ÖØ-Þ0-9])"
    r"(?!(?:Januar|Jänner|Februar|März|April|Mai|Juni|Juli|August|"
    r"September|Oktober|November|Dezember)(?!\w))"
)
_ABBREVIATIONS = frozenset(
    (
        "abs act ad al anm art aufl bd bspw bst bzw ca cf cfr ch chap cit "
        "cons consid cpv doss dr ed env erw etc evtl ff fn ggf hrsg ibid "
        "inkl insb iur let lett lic lit me mm mme nn no nos not nr op ord "
        "pag pagg par parr pce pp prof pt ref resp rz réf segg sog spéc ss "
        "st urk vd vgl vol ziff éd"
    ).split()
)
_PARAGRAPH_NUMBER_RE = re.compile(r"^\s*[\d.\s-]*$")
_SENTENCE_REACH = 1500
PASSAGE_REACH = 600


def _is_sentence_end(match: re.Match[str]) -> bool:
    word = match["word"].lower()
    if not word:
        return True
    if "." in word or (len(word) == 1 and not word.isdigit()):
        return False
    return word not in _ABBREVIATIONS


def _sentence(text: str, position: int) -> tuple[int, int]:
    """``[start, end)`` of the sentence holding ``text[position]``."""
    low = max(0, position - _SENTENCE_REACH)
    high = min(len(text), position + _SENTENCE_REACH)
    starts = [
        match.end()
        for match in _SENTENCE_END_RE.finditer(text, low, high)
        if _is_sentence_end(match)
    ]
    start = max((s for s in starts if s <= position), default=low)
    end = min((s for s in starts if s > position), default=high)
    return start, end


def _next_sentence(text: str, end: int) -> tuple[int, int] | None:
    """The sentence after one ending at ``end``, past paragraph numbers."""
    while end < len(text):
        low, high = _sentence(text, end)
        if not _PARAGRAPH_NUMBER_RE.match(text[low:high]):
            return low, high
        end = high
    return None


def _negated(text: str, position: int, start: int) -> bool:
    """Whether the clause before ``text[position]`` holds a negation."""
    clause_start = max(start, position - _NEGATION_WINDOW)
    for separator in re.finditer(r"[;:]", text[clause_start:position]):
        clause_start = max(clause_start, clause_start + separator.end())
    return bool(_NEGATION_RE.search(text, clause_start, position))


def _citation_free(text: str, start: int, end: int) -> bool:
    return not find_citation_spans(text[start:end])


# --- rules -----------------------------------------------------------------


def _former_case_law(text: str, start: int, sentence: tuple[int, int]) -> bool:
    """The citation is the reference of "la jurisprudence antérieure"."""
    low, high = sentence
    if _CONFIRM_RE.search(text, low, high):
        return False
    for former in _FORMER_RE.finditer(text, low, start):
        gap = text[former.end() : start]
        if (
            len(gap) > 120
            or ")" in gap
            or ";" in gap
            or _BEFORE_RE.search(gap)
        ):
            continue
        if _FORMER_ONLY_RE.match(former[0]):
            return True
        return any(
            not _negated(text, change.start(), low)
            for change in _CHANGE_RE.finditer(text, low, high)
        )
    return False


def _outdated(
    text: str, start: int, end: int, sentence: tuple[int, int]
) -> bool:
    """The citation is the subject of "überholt"."""
    low, high = sentence
    if not _CASE_NOUN_RE.search(text, low, end):
        return False
    in_brackets = text.rfind("(", low, start) > text.rfind(")", low, start)
    for cue in _OUTDATED_RE.finditer(text, end, high):
        between = text[end : cue.start()]
        # "(Urteile 6B_499/2013 …), ist zwar überholt".
        closed = between.split(")")
        if len(closed) > 2 or (
            len(closed) == 2 and (not in_brackets or len(closed[1]) > 30)
        ):
            continue
        if not _negated(text, cue.start(), low):
            return True
    return False


def _abandoned(
    text: str, start: int, end: int, sentence: tuple[int, int]
) -> bool:
    """The citation names the case law that is abandoned."""
    low, high = sentence
    before = text[low:start]
    if _ABANDON_OBJECT_RE.search(before):
        return not _negated(text, start, low)
    for cue in _ABANDON_RE.finditer(text, end, high):
        between = text[end : cue.start()]
        if _NOUN_PASSIVE_RE.match(between) or (
            _PASSIVE_RE.match(between) and _ATTACHED_NOUN_RE.search(before)
        ):
            return not _negated(text, cue.start(), low)
    return False


def _criticized(
    text: str, start: int, end: int, sentence: tuple[int, int]
) -> bool:
    low, high = sentence
    dismissed = _CRITIC_DISMISSED_RE.search(text, low, high)
    if not dismissed and _CRITIC_AFTER_CITATION_RE.search(text[end:high]):
        return True
    if not dismissed and any(
        not _negated(text, cue.start(), low)
        for cue in _CRITIC_RE.finditer(text, end, high)
    ):
        return True
    following = _next_sentence(text, high)
    if following is None:
        return False
    next_low, next_high = following
    cue = _CRITIC_RE.search(text, next_low, next_high)
    if cue is None or cue.start() - next_low > 40:
        return False
    if _CRITIC_DISMISSED_RE.search(text, next_low, next_high):
        return False
    return _citation_free(text, next_low, cue.start()) and not _negated(
        text, cue.start(), next_low
    )


def _distinguished(
    text: str, start: int, end: int, sentence: tuple[int, int]
) -> bool:
    low, high = sentence
    # "anders als in BGE …", "contrairement à l'arrêt …".
    if _PARTY_ARGUMENT_RE.search(text, low, start):
        return False
    for unlike in _UNLIKE_RE.finditer(text, max(low, start - 200), start):
        named = _UNLIKE_OBJECT_RE.search(text[unlike.end() : start])
        if named is None or _NOT_A_CASE_RE.search(named[0]):
            continue
        named_end = unlike.end() + named.end()
        gap = text[named_end:start]
        if ")" in gap:
            continue
        if gap.lstrip().startswith("(") or _citation_free(
            text, named_end, start
        ):
            return True
    for differs in _DIFFERS_RE.finditer(text, low, high):
        if differs.start() >= end:
            between = text[end : differs.start()]
            if len(between) > 150 or ")" in between:
                continue
            if not _CASE_NOUN_RE.search(text, max(low, start - 60), end):
                continue
            # "das angeführte Urteil … sei nicht vergleichbar", "l'arrêt …
            # se distingue du présent cas".
            if _NOT_COMPARABLE_RE.match(differs[0]) or _PRESENT_RE.search(
                text, differs.end(), high
            ):
                return True
        elif differs.end() <= start and _PRESENT_RE.search(
            text, low, differs.start()
        ):
            # "la présente cause se distingue de l'espèce de l'arrêt (…)",
            # "unterscheidet sich vom Urteil …".
            between = text[differs.end() : start]
            if len(between) <= 200 and (
                _DIFFERS_OBJECT_RE.search(between)
                or _ANAPHOR_RE.search(between)
            ):
                return True
    # A next sentence that distinguishes "the decision mentioned".
    following = _next_sentence(text, high)
    if following is None:
        return False
    next_low, next_high = following
    later = _DIFFERS_RE.search(text, next_low, next_high)
    if later is None:
        return False
    clause = re.search(r"[;:]", text[later.end() : next_high])
    clause_end = later.end() + clause.start() if clause else next_high
    if not _citation_free(text, next_low, clause_end):
        return False
    return bool(
        _ANAPHOR_RE.search(text, next_low, clause_end)
        and _PRESENT_RE.search(text, next_low, clause_end)
    )


def classify_treatment(text: str, start: int, end: int) -> Treatment:
    """How ``text`` treats the decision it cites at ``text[start:end]``.

    Parameters
    ----------
    text
        The citing decision's text, or a passage of it.
    start, end
        Where the citation (``ATF 143 IV 339``, ``6B_478/2016``,
        ``ARMP.2023.167``) is in ``text``.

    Returns
    -------
    Treatment
        The most severe treatment whose rule holds for this citation;
        ``CITED`` when none does, so an unclear passage never over-claims.
    """
    if not text or not 0 <= start < end <= len(text):
        return Treatment.CITED
    text = text.replace("\u2019", "'")
    sentence = _sentence(text, start)
    if (
        _former_case_law(text, start, sentence)
        or _outdated(text, start, end, sentence)
        or _abandoned(text, start, end, sentence)
    ):
        return Treatment.OVERRULED
    if _criticized(text, start, end, sentence):
        return Treatment.CRITICIZED
    if _distinguished(text, start, end, sentence):
        return Treatment.DISTINGUISHED
    return Treatment.CITED


def treatment_passage(text: str, start: int, end: int) -> tuple[int, int]:
    """Where :func:`classify_treatment` reads a citation's treatment.

    Returns
    -------
    tuple[int, int]
        ``[start, end)`` of the citation's sentence and the next one, the
        passage to show as the evidence of its treatment; at most
        :data:`PASSAGE_REACH` characters on either side of the citation.
    """
    if not text or not 0 <= start < end <= len(text):
        return 0, len(text or "")
    low, high = _sentence(text, start)
    following = _next_sentence(text, high)
    if following is not None:
        high = following[1]
    return max(low, start - PASSAGE_REACH), min(high, end + PASSAGE_REACH)


def most_severe(treatments: Iterable[Treatment]) -> Treatment:
    """The most severe of ``treatments``; ``CITED`` when there are none."""
    return min(treatments, key=SEVERITY.index, default=Treatment.CITED)


def treatment_cues(treatment: Treatment) -> tuple[str, ...]:
    """Phrases that every passage carrying ``treatment`` contains.

    Lets a search find the passages that may carry a treatment (a negative
    one is rare, and may be anywhere among the citing decisions) before
    :func:`classify_treatment` confirms each one. They are whole words
    without apostrophes, so an analyzer reads them like the text.
    """
    return _SEARCH_CUES.get(treatment, ())


def is_negative_treatment(treatment: Treatment) -> bool:
    """Whether the treatment should trigger a "verify: still good law?" flag."""
    return treatment in (Treatment.OVERRULED, Treatment.CRITICIZED)
