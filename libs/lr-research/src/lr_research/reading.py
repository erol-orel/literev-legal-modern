"""Reading stage: the model reads each kept decision; the engine checks it.

For each decision the model receives the issues it matched and the whole
decision. Only one longer than the model's context is read by excerpts: when
:func:`lr_legal.split_decision` finds its parts, the operative part where the
amounts are awarded (or, without one, the decision's last characters), the
search highlights, windows of the reasoning cut around the query terms and the
beginning of the facts; otherwise the highlights, windows of the whole text
and its last characters. It extracts the holding, relevance, stance, one
verbatim quote, rules of practice with their quotes, the leading decisions the
court relies on, and the amounts awarded with the days they compensate and
their legal basis. The engine then checks every quote, amount, day count,
basis and cited decision against the decision's own text, takes the pinpoint
from the considérant under which the verified quote stands, and drops what it
cannot find. A failing read never stops the run.

An ATF is the published extract of a Federal Court judgment. When a search
also returned that judgment (``Candidate.twin``), the model reads it too: it
holds the amounts the extract leaves out. Text from either version is accepted; a quote
found only in the judgment is pinpointed in it (``6B_478/2016 consid. 4``).
"""

from __future__ import annotations

import dataclasses
import logging
import re
import threading
import unicodedata

from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from datetime import date
from typing import Any

from lr_contracts.research import (
    AMOUNT_KINDS,
    CaseLawHit,
    CaseLawSearchPort,
    LLMPort,
)
from lr_legal.structure import DecisionParts, split_decision

from .case_law import canton_of
from .citations import find_decision_citations
from .i18n import t
from .llm import SchemaError, as_text, call_json
from .model import (
    RELEVANCE_LEVELS,
    STANCES,
    Amount,
    Candidate,
    Plan,
    Point,
    ReadDecision,
    RegimeChange,
)
from .page_breaks import without_page_breaks
from .pinpoints import considerant_of_amount
from .prompts import reading_messages
from .quantum import basis_key, basis_members, calculation_steps
from .references import (
    ArticleReference,
    find_references,
    parse_reference,
    same_act,
    same_article,
    same_reference_act,
)
from .text import (
    QUOTE_MIN_SCORE,
    best_quote_match,
    day_values,
    durations_by_unit,
    fold,
    format_number,
    heading_before,
    heading_found,
    money_values,
    number_values,
    percent_values,
    plain_separators,
    query_terms,
    window_spans,
)

logger = logging.getLogger(__name__)

# A decision is read whole, whatever its length: only the model's context
# window (``max_chars``, :func:`lr_research.pipeline.reading_room`) bounds it,
# and the excerpts below serve a decision longer than that. By excerpts of
# 12,000 characters, then of 60,000, the memo printed « non précisé » of what
# they left out: CAPH/161/2014 awards two months of salary, CAPH/260/2005
# settles the court's jurisdiction (docs/legal-research.md, « Reading a
# decision »).
WINDOW_CHARS = 1600
TAIL_CHARS = 1500
# Share of the budget for the operative part; a longer one is read from its
# beginning and the lines where the query terms are densest.
OPERATIVE_SHARE = 0.4
FACTS_CHARS = 6000
# The amounts kept from one reading, the court's awards first when the
# reader gave more (:func:`validate_reading`): ACPR/604/2022 writes some 40
# sums, and the first 12 in the reader's order (its claims, from the facts)
# left out its award of CHF 5'600 for 24 days of detention in 2 of 14 runs.
MAX_AMOUNTS = 24
# Output of one reading: about 100 tokens an amount (with its context) for
# MAX_AMOUNTS, beside the holding, the quote, the points and the facts.
READ_MAX_TOKENS = 4000
MAX_POINTS = 3
MAX_CITED = 8
# Share of the room the judgment an ATF was published from takes, when both
# together exceed it.
TWIN_SHARE = 1 / 3
# A sum compensating a detention beyond the sentence, on folded text
# (« détention excessive », « surdétention », « Überhaft », « detenzione
# eccessiva »), and a negation just before it (« pas de détention
# excessive »).
_EXCESS_DETENTION_RE = re.compile(
    r"\b(?:detention\s+excessive|surdetention|uber-?haft\w*|ueberhaft\w*"
    r"|(?:detenzione|carcerazione)\s+eccessiva|sovradetenzione"
    r"|excess(?:ive)?\s+detention)"
)
_EXCESS_NEGATION_RE = re.compile(
    r"\b(?:pas|aucune?|ni|sans|nicht|kein\w*|ohne|non|nessun\w*|senza|not"
    r"|no|without)\b[^.;]{0,25}$"
)
# The keys of an unjustified detention's moral damage, which an excess
# detention is read on by mistake (not ``content_rules``: it imports this
# module).
_UNJUSTIFIED_DETENTION = frozenset({"CPP 429", "CPP 429 1", "CPP 429 1 c"})
# The basis of an excess detention, in the decision's language.
_EXCESS_BASIS = {
    "de": "Art. 431 Abs. 2 StPO",
    "it": "art. 431 cpv. 2 CPP",
}
_CURRENCIES = {
    "CHF": "CHF",
    "FR": "CHF",
    "FR.": "CHF",
    "FRS": "CHF",
    "SFR": "CHF",
    "SFR.": "CHF",
    "FRANCS": "CHF",
    "FRANKEN": "CHF",
    "FRANCHI": "CHF",
    "EUR": "EUR",
    "€": "EUR",
    "EURO": "EUR",
    "EUROS": "EUR",
}
_UNITS = {
    "per_day": "per_day",
    "per day": "per_day",
    "daily": "per_day",
    "day": "per_day",
    "per_month": "per_month",
    "per month": "per_month",
    "monthly": "per_month",
    "month": "per_month",
    "total": "total",
    "lump_sum": "total",
    "lump sum": "total",
    "percent": "percent",
    "percentage": "percent",
    "%": "percent",
}
# What a sum stated in a decision is, when its context says so whatever the
# reader answered: the costs of a proceeding (court and party costs, fees,
# VAT) are never an award for the client's head of claim. Only the costs of
# a proceeding count: « frais médicaux », « Medikamentenkosten », « Kosten
# der Heilbehandlung » are damage heads, so neither « frais » nor
# « Kosten » followed by what they are for counts. Folded text (lower case,
# no accents).
_PROCEDURE_COSTS = (
    r"gerichts|verfahrens|prozess|partei|anwalts|vertretungs|verteidigungs"
    r"|beschwerde|berufungs|rekurs|revisions|rechtsmittel|einsprache"
    r"|schlichtungs|entscheid"
)
_COSTS_RE = re.compile(
    r"\b(?:frais (?:de (?:la )?)?(?:procedure|justice|defense|recours"
    r"|d'avocat|judiciaires?|de premiere instance)|frais et depens|depens"
    r"|emoluments?|honoraires?|debours|tva"
    rf"|\w*(?:{_PROCEDURE_COSTS})kosten\w*"
    r"|kosten (?:des|der) (?:\w+ )?(?:\w*verfahrens|prozesses|instanz"
    r"|untersuchung)|kosten(?!\s+(?:der|des|fur|von|im|in|einer?|eines|zur"
    r"|zum|bei|wegen)\b)"
    r"|kostenvorschuss|parteientschadigung\w*|prozessentschadigung\w*"
    r"|\w*gebuhr\w*|mwst|mehrwertsteuer"
    r"|anwaltshonorar\w*|honorar(?:e|note)?|spese (?:giudiziarie"
    r"|processuali|di procedura|legali)|ripetibili|tassa di giustizia|iva"
    r"|onorari\w*|court costs|legal (?:costs|fees)|costs of the proceedings"
    r"|vat)\b"
)
# An indemnity under art. 429 CPP (the acquitted person's defence costs,
# economic loss and moral harm) is an award, whatever costs it names.
_CRIMINAL_INDEMNITY_RE = re.compile(
    r"\bart\.?\s*429\b[^;)]{0,40}?\b(?:cpp|stpo)\b"
)
# A clause that only says who bears the costs (« die Kosten des
# Verfahrens trägt der Staat; Genugtuung CHF 5'000 »), before the clause of
# the sum.
_COSTS_BORNE_RE = re.compile(
    r"\b(?:tragt|tragen|ubernimmt|auferlegt|zu lasten|a la charge|laisses?"
    r"|a carico|borne by|charged to)\b"
)
# A sum that is neither an award nor costs, whatever the reader answered:
# a day-fine rate, a fine, a restitution, a confiscation, a compensatory
# claim of the State.
_OTHER_RE = re.compile(
    r"\b(?:jours?[- ]amendes?|peine pecuniaire|amendes?|restitu\w*"
    r"|confiscation|creance compensatrice|tagess[a]tz\w*|tagessatze\w*"
    r"|geldstrafe|bussen?|ruckerstatt\w*|einziehung|ersatzforderung"
    r"|aliquot\w* giornalier\w*|pena pecuniaria|multa|confisca"
    r"|day[- ]fines?|fines|fined|criminal fine|a fine of|confiscat\w*)\b"
)
# The head of an award: an indemnity for defence costs (art. 429 al. 1
# let. a CPP) is an award to the client, not the costs of the decision.
_AWARD_HEAD_RE = re.compile(
    r"\b(?:indemnite|entschadigung|indennita|compensation|tort moral"
    r"|genugtuung|riparazione|dommages?|schaden\w*|danni|damages|salaire"
    r"|lohn\w*|salario|wages?)\b"
)
# An award head that names the costs of a proceeding: « indemnité de
# procédure », « indemnité à titre de dépens », « Entschädigung für das
# bundesgerichtliche Verfahren », « indennità per ripetibili ». Not the
# expenses of the defence (« indemnité pour les dépenses de défense »,
# art. 429 al. 1 let. a CPP): « dépens » is a whole word.
_COSTS_QUALIFIER_RE = re.compile(
    r"\s*(?:de procedure|(?:a titre |au titre )?(?:de |des |pour (?:les )?)"
    r"depens\b|fur (?:das|den|die) (?:\w+ )?(?!\w*strafverfahren)"
    r"\w*verfahren\b|(?:per|di) (?:le )?ripetibili|for the proceedings)"
)
# A term negated next to it: « Busse nicht ausgesprochen », « aucune
# amende », « keine Kosten ».
_NEGATED_BEFORE_RE = re.compile(
    r"\b(?:keine?[mnrs]?|aucune?|sans|pas d'|nessun[oa]?|senza|no|not)\s+"
    r"(?:\w+\s+)?$"
)
_NEGATED_AFTER_RE = re.compile(
    r"^\w*\s+(?:\w+\s+){0,2}?(?:nicht|kein\w*|pas|non|not)\b"
)
# A sum a party asked for, when the reader gave no kind.
_CLAIMED_RE = re.compile(
    r"\b(?:reclam\w*|concl\w*|demand\w*|pretend\w*|requis\w*|verlangt\w*"
    r"|fordert\w*|forderung|beantragt\w*|geltend\w*|chiest\w*|pretes\w*"
    r"|domand\w*|claim\w*|sought|requested)\b"
)
# A sum the court upheld (« Taux de l'indemnité confirmée », 6B_111/2012: the
# reader called « other » the Federal Court's own CHF 160 a day), on folded
# text; not a usual or base rate, which is no award.
_UPHELD_RE = re.compile(
    r"\b(?:confirm\w*|maintenue?s?|bestatigt\w*|geschutzt\w*|confermat\w*"
    r"|upheld|affirmed)\b"
)
_USUAL_RATE_RE = re.compile(
    r"\b(?:generalement|en\s+principe|en\s+regle|usuel\w*|de\s+base"
    r"|habituel\w*|ublich\w*|grundsatzlich|praxisgemass|di\s+regola"
    r"|usual\w*|as\s+a\s+rule)\b"
)
# Which amounts the cap keeps first: what the court awarded, then what a
# party claimed, the other sums, the costs.
_KIND_RANK = {"awarded": 0, "claimed": 1, "other": 2, "costs": 3}
_AMOUNT_RE = re.compile(
    r"\d[\d'\N{RIGHT SINGLE QUOTATION MARK}\N{NO-BREAK SPACE}"
    r"\N{NARROW NO-BREAK SPACE}\N{THIN SPACE} ]*(?:[.,]\d+)?"
)
_PINPOINT_PREFIX = {"de": "E.", "en": "§", "fr": "consid.", "it": "consid."}


def build_excerpts(
    candidate: Candidate,
    full_text: str,
    terms: list[str],
    max_chars: int | None = None,
) -> list[tuple[str, str]]:
    """Choose what the model reads from one decision.

    Parameters
    ----------
    candidate
        The decision with its search passages.
    full_text
        The decision's full text, or ``""`` when unavailable.
    terms
        Folded query terms to cut windows around.
    max_chars
        What the model's context holds; ``None``: no bound.

    Returns
    -------
    list[tuple[str, str]]
        ``(label, text)`` pairs within ``max_chars``. The whole text when it
        fits, as nearly every decision does. Otherwise, when :func:`lr_legal.split_decision` finds
        the operative part or the reasoning: the operative part (up to
        ``OPERATIVE_SHARE`` of the budget: its beginning and the lines where
        the terms are densest), the search passages, windows of the reasoning
        where the terms are densest, the end of the decision when no
        operative part was found, and the beginning of the facts. When it
        finds neither: the search passages, then (when they fill less than
        half the budget) windows of the whole text, then its end.
    """
    if full_text.strip() and (
        max_chars is None or len(full_text) <= max_chars
    ):
        return [("Full text", full_text.strip())]
    budget = (
        sum(map(len, candidate.passages)) if max_chars is None else max_chars
    )
    parts = split_decision(full_text) if full_text else None
    if parts is not None and (parts.operative or parts.reasoning):
        return _structured_excerpts(candidate, full_text, terms, budget, parts)
    excerpts: list[tuple[str, str]] = []
    used = 0
    for passage in candidate.passages:
        if used >= budget:
            break
        piece = passage[: budget - used]
        excerpts.append((str(len(excerpts) + 1), piece))
        used += len(piece)
    if not full_text:
        return excerpts
    covered_until = 0
    if used < budget // 2:
        tail = TAIL_CHARS if len(full_text) > 2 * WINDOW_CHARS else 0
        room = budget - used - tail
        spans = window_spans(
            full_text, terms, window=WINDOW_CHARS, budget=room
        ) or [(0, room)]
        for start, end in spans:
            excerpts.append(
                (str(len(excerpts) + 1), full_text[start:end].strip())
            )
            used += end - start
        covered_until = spans[-1][1]
    room = min(TAIL_CHARS, budget - used)
    if room >= 300 and len(full_text) > room:
        start = max(covered_until, len(full_text) - room)
        space = full_text.find(" ", start)
        ending = full_text[space:].strip() if space >= 0 else ""
        if ending:
            # Not labelled as the operative part: the last characters may
            # be signatures, appeal instructions or an appendix.
            excerpts.append(("End of the decision", ending))
    return excerpts


def _structured_excerpts(
    candidate: Candidate,
    full_text: str,
    terms: list[str],
    budget: int,
    parts: DecisionParts,
) -> list[tuple[str, str]]:
    """Operative part, passages, reasoning windows, end, facts."""
    excerpts: list[tuple[str, str]] = []
    operative = ""
    if parts.operative:
        for start, end in _operative_spans(
            full_text, parts.operative, terms, int(budget * OPERATIVE_SHARE)
        ):
            piece = _clip(full_text, start, end)
            excerpts.append(("Operative part", piece))
            operative += piece + " "
    used = len(operative)
    facts_room = (
        min(FACTS_CHARS, parts.facts[1] - parts.facts[0]) if parts.facts else 0
    )
    in_operative = " ".join(operative.split())
    for passage in candidate.passages:
        room = budget - facts_room - used
        if room < 300:
            break
        if " ".join(passage.split()) in in_operative:
            continue
        piece = passage[:room]
        excerpts.append((str(len(excerpts) + 1), piece))
        used += len(piece)
    # The reasoning, or everything before the operative part.
    region_start, region_end = parts.reasoning or (
        0,
        parts.operative[0] if parts.operative else len(full_text),
    )
    # Without an operative part, the decision's last characters may hold
    # the ruling (an inline « DECLARES THE APPLICATION INADMISSIBLE »).
    tail = 0 if parts.operative else min(TAIL_CHARS, region_end - region_start)
    room = budget - facts_room - used - tail
    region = full_text[region_start:region_end]
    covered = region_start
    if room >= 300 and region.strip():
        spans = window_spans(
            region, terms, window=WINDOW_CHARS, budget=room
        ) or [(0, min(room, len(region)))]
        for start, end in spans:
            label = "Reasoning" if parts.reasoning else str(len(excerpts) + 1)
            excerpts.append(
                (
                    label,
                    _clip(full_text, region_start + start, region_start + end),
                )
            )
            used += end - start
        covered = region_start + spans[-1][1]
    if tail >= 300 and covered < region_end:
        start = max(covered, region_end - tail)
        ending = _clip(full_text, start, region_end)
        if ending:
            excerpts.append(("End of the decision", ending))
            used += len(ending)
    if parts.facts:
        room = min(facts_room, budget - used)
        if room >= 300:
            start = parts.facts[0]
            excerpts.append(
                ("Facts (beginning)", _clip(full_text, start, start + room))
            )
    return excerpts


def _operative_spans(
    full_text: str, span: tuple[int, int], terms: list[str], cap: int
) -> list[tuple[int, int]]:
    """The operative part, or its beginning and its densest lines.

    A long operative part (convictions, sentences, costs, compensation,
    notifications) is cut to ``cap`` characters: its first half, then
    windows where the query terms are densest, else its last characters.
    """
    start, end = span
    if end - start <= cap:
        return [(start, end)]
    # The beginning, up to the end of a line.
    head = full_text.rfind("\n", start + cap // 4, start + cap // 2)
    head = head if head > 0 else start + cap // 2
    rest = full_text[head:end]
    room = cap - (head - start)
    windows = window_spans(rest, terms, window=WINDOW_CHARS // 2, budget=room)
    if not windows:
        windows = [(len(rest) - room, len(rest))]
    return [(start, head), *((head + a, head + b) for a, b in windows)]


def _clip(text: str, start: int, end: int) -> str:
    """``text[start:end]`` stripped, cut back to a space if mid-word."""
    if 0 < end < len(text) and not (
        text[end - 1].isspace() or text[end].isspace()
    ):
        space = text.rfind(" ", start, end)
        end = space if space > start else end
    return text[start:end].strip()


def twin_excerpts(
    candidate: Candidate,
    text: str,
    published: str,
    max_chars: int | None = None,
) -> list[tuple[str, str]]:
    """Choose what the model reads from the judgment an ATF was published from.

    Parameters
    ----------
    candidate
        The ATF, with its ``twin`` and ``twin_passages``.
    text
        The judgment's full text, or ``""`` when unavailable.
    published
        The ATF's text, whose passages are not repeated.
    max_chars
        What is left of the model's context; ``None``: no bound.

    Returns
    -------
    list[tuple[str, str]]
        ``(label, text)`` pairs within ``max_chars``, labelled with the
        docket: the whole judgment when it fits. Otherwise the judgment's search passages not in the ATF (at most half
        the budget), then its facts and its operative part (up to half of
        what is left: its beginning and the lines where the query terms are
        densest), or its last characters when :func:`lr_legal.split_decision`
        finds no operative part.
    """
    if candidate.twin is None:
        return []
    docket = candidate.twin.citation or candidate.twin.record_key
    if text.strip() and (max_chars is None or len(text) <= max_chars):
        return [(f"{docket}, full text", text.strip())]
    budget = (
        sum(map(len, candidate.twin_passages)) * 2
        if max_chars is None
        else max_chars
    )
    folded = " ".join(published.split())
    excerpts: list[tuple[str, str]] = []
    used = 0
    for passage in candidate.twin_passages:
        if used >= budget // 2:
            break
        if " ".join(passage.split()) in folded:
            continue
        piece = passage[: budget // 2 - used]
        excerpts.append((f"{docket}, {len(excerpts) + 1}", piece))
        used += len(piece)
    room = budget - used
    if not text.strip():
        return excerpts
    parts = split_decision(text)
    start = parts.facts[0] if parts is not None and parts.facts else 0
    if parts is not None and parts.operative:
        spans = _operative_spans(
            text, parts.operative, query_terms(candidate.queries), room // 2
        )
        ruling = [
            (f"{docket}, operative part", _clip(text, a, b)) for a, b in spans
        ]
        read = sum(b - a for a, b in spans)
        stop = min(start + room - read, parts.operative[0])
    else:
        ending = min(TAIL_CHARS, room // 2)
        stop = start + room - ending
        tail = max(stop, len(text) - ending)
        ruling = [(f"{docket}, end of the judgment", text[tail:].strip())]
    pieces = [(f"{docket}, facts", _clip(text, start, stop)), *ruling]
    return [*excerpts, *((label, piece) for label, piece in pieces if piece)]


def _parse_amount(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    match = _AMOUNT_RE.search(as_text(value, 60))
    if not match:
        return None
    values = number_values(match.group(0).strip())
    return max(values) if values else None


def excess_detention_basis(
    basis: str, context: str, evidence: _Evidence
) -> str:
    """An excess detention's basis: art. 431 al. 2 CPP.

    The reader gives one provision per sum; a sum whose context compensates
    a detention beyond the sentence (:data:`_EXCESS_DETENTION_RE`, not
    negated) on art. 429 (al. 1 let. c) CPP alone becomes art. 431 al. 2
    CPP when the decision cites art. 431 CPP; costs and lost earnings
    (let. a and b) keep their basis. Its rate then never sets the line of an
    unjustified detention (``content_rules.SAME_RATE_BASES``): AARP/167/2024
    awarded CHF 60 a day for 425 days of excess detention, and its basis
    read as art. 429 al. 1 let. c CPP would lower that line.

    Parameters
    ----------
    basis
        The basis kept by :meth:`_Evidence.basis`.
    context
        What the sum compensates, as the reader wrote it.
    evidence
        The decision read.

    Returns
    -------
    str
        ``basis``, or art. 431 al. 2 CPP in the decision's language.
    """
    members = basis_members(basis_key(basis))
    if not members or not set(members) <= _UNJUSTIFIED_DETENTION:
        return basis
    folded = fold(context)
    match = next(
        (
            found
            for found in _EXCESS_DETENTION_RE.finditer(folded)
            if not _EXCESS_NEGATION_RE.search(folded[: found.start()])
        ),
        None,
    )
    if match is None:
        return basis
    language = evidence.candidate.hit.language
    excess = _EXCESS_BASIS.get(language, "art. 431 al. 2 CPP")
    return evidence.basis(excess) or basis


def _amounts(value: object) -> list[dict[str, Any]]:
    amounts: list[dict[str, Any]] = []
    for entry in value if isinstance(value, list) else []:
        if not isinstance(entry, dict):
            continue
        amount = _parse_amount(entry.get("amount"))
        if amount is None:
            continue
        unit = _UNITS.get(as_text(entry.get("unit"), 30).lower(), "total")
        currency = _CURRENCIES.get(
            as_text(entry.get("currency"), 10).upper(), ""
        )
        if unit != "percent" and not currency:
            currency = "CHF"
        if unit == "percent":
            currency = ""
        context = as_text(entry.get("context"), 400)
        amounts.append(
            {
                "amount": amount,
                "currency": currency,
                "unit": unit,
                "days": _parse_amount(entry.get("days")),
                "months": _parse_amount(entry.get("months")),
                "basis": as_text(entry.get("basis"), 120),
                "context": context,
                "kind": amount_kind(entry.get("kind"), context),
            }
        )
    return amounts


def _capped(amounts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """At most ``MAX_AMOUNTS`` of ``amounts``, the awards first, then the
    claims, the other sums and the costs; those kept stay in the reader's
    order."""
    if len(amounts) <= MAX_AMOUNTS:
        return amounts
    ranked = sorted(
        range(len(amounts)),
        key=lambda index: _KIND_RANK.get(amounts[index]["kind"], 2),
    )
    return [amounts[index] for index in sorted(ranked[:MAX_AMOUNTS])]


def amount_kind(value: object, context: str) -> str:
    """What a sum is: the reader's ``kind``, corrected by its context.

    The first term of the context decides. The costs of a proceeding
    (« Gerichtskosten », « Kosten des Verfahrens », « Gebühr », « à titre
    de dépens ») make the sum ``costs`` whatever the reader said, unless
    the context cites art. 429 CPP (the defence costs of an acquitted
    person are an award to the client); a damage head is no such cost
    (« Medikamentenkosten », « Kosten der Heilbehandlung »). A day-fine
    rate, a fine, a restitution or a confiscation make the sum ``other``.
    An award head first (« indemnité pour frais de défense », « indemnité
    pour les dépenses de défense », « Entschädigung für das eingestellte
    Strafverfahren »; « Genugtuung …, reduziert wegen
    Lebenshaltungskosten ») keeps the reader's kind, unless it names the
    costs of a proceeding (« indemnité de procédure », « Entschädigung für
    das bundesgerichtliche Verfahren ») and the context does not cite art.
    429 CPP; one said to be upheld (« indemnité … confirmée ») is
    ``awarded`` where the reader said ``other``, unless it is a usual or
    base rate. A negated term
    (« Busse nicht ausgesprochen »), or a clause saying who bears the
    costs before the sum's own clause (« die Kosten trägt der Staat;
    Genugtuung … »), does not count. Without a valid kind, a context naming
    a claim makes the sum ``claimed``, and anything else ``awarded`` (the
    reader is asked for the sums the court awarded).
    """
    kind = as_text(value, 20).lower()
    folded = fold(context).strip()
    first = _first_term(folded)
    if first is not None:
        name, match = first
        if name in ("head", "costs") and _CRIMINAL_INDEMNITY_RE.search(folded):
            return kind if kind in AMOUNT_KINDS else "awarded"
        if name == "head":
            if _COSTS_QUALIFIER_RE.match(folded, match.end()):
                return "costs"
            if (
                kind == "other"
                and _UPHELD_RE.search(folded)
                and not _USUAL_RATE_RE.search(folded)
            ):
                return "awarded"
        else:
            return name
    if kind in AMOUNT_KINDS:
        return kind
    if _CLAIMED_RE.search(folded):
        return "claimed"
    return "awarded"


def _first_term(folded: str) -> tuple[str, re.Match[str]] | None:
    """The first award head, costs or other term of ``folded`` that is not
    negated, with what it is (``head``, ``costs`` or ``other``)."""
    found: list[tuple[int, str, re.Match[str]]] = []
    for name, pattern in (
        ("head", _AWARD_HEAD_RE),
        ("costs", _COSTS_RE),
        ("other", _OTHER_RE),
    ):
        for match in pattern.finditer(folded):
            negated = _NEGATED_BEFORE_RE.search(
                folded, 0, match.start()
            ) or _NEGATED_AFTER_RE.match(folded[match.end() :])
            if name != "head" and negated:
                continue
            clause_end = folded.find(";", match.end())
            if (
                name == "costs"
                and clause_end >= 0
                and _COSTS_BORNE_RE.search(folded, match.end(), clause_end)
            ):
                continue
            found.append((match.start(), name, match))
            break
    if not found:
        return None
    _, name, match = min(found, key=lambda entry: entry[0])
    return name, match


def _points(value: object) -> list[dict[str, str]]:
    points: list[dict[str, str]] = []
    for entry in value if isinstance(value, list) else []:
        if not isinstance(entry, dict):
            continue
        rule = as_text(entry.get("rule"), 500)
        quote = as_text(entry.get("quote"), 1200)
        if rule and quote:
            points.append({"rule": rule, "quote": quote})
    return points[:MAX_POINTS]


def validate_reading(
    raw: dict[str, Any], issue_ids: list[str]
) -> dict[str, Any]:
    """Normalize the model's reading of one decision.

    ``amounts`` keeps at most ``MAX_AMOUNTS`` sums, the awards first
    (:func:`_capped`); ``amounts_found`` counts those the reader gave.

    Raises
    ------
    SchemaError
        When the reply has no ``holding``.
    """
    if not isinstance(raw.get("holding"), str):
        raise SchemaError('the reply must contain a "holding" string')
    level = as_text(raw.get("relevance_level"), 20).lower()
    stance = as_text(raw.get("stance"), 20).lower()
    issues = raw.get("issues")
    cited = raw.get("cited")
    amounts = _amounts(raw.get("amounts"))
    return {
        "relevance_level": level if level in RELEVANCE_LEVELS else "low",
        "stance": stance if stance in STANCES else "neutral",
        "issues": [
            i
            for i in (issues if isinstance(issues, list) else [])
            if isinstance(i, str) and i in issue_ids
        ],
        "holding": as_text(raw.get("holding"), 1200),
        "relevance": as_text(raw.get("relevance"), 800),
        "quote": as_text(raw.get("quote"), 1500),
        "points": _points(raw.get("points")),
        "cited": [
            as_text(entry, 120)
            for entry in (cited if isinstance(cited, list) else [])
            if as_text(entry, 120)
        ][:MAX_CITED],
        "amounts": _capped(amounts),
        "amounts_found": len(amounts),
        "former_law": _former_law(raw.get("former_law")),
        "outcome": as_text(raw.get("outcome"), 160),
        "facts": as_text(raw.get("facts"), 600),
    }


_ISO_DATE_RE = re.compile(r"(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?")


def _former_law(value: object) -> dict[str, str] | None:
    """The reader's ``former_law``: the provision that changed and the
    date of the change, or ``None`` (``true`` alone names no provision and
    is not enough)."""
    if not isinstance(value, dict):
        return None
    provision = as_text(value.get("provision"), 120)
    match = _ISO_DATE_RE.match(as_text(value.get("since"), 20))
    if not provision:
        return None
    since = ""
    if match:
        year, month, day = match.groups()
        since = f"{year}-{month or '01'}-{day or '01'}"
    return {"provision": provision, "since": since}


def _same_provision(
    reference: ArticleReference, provision: str, act: str
) -> bool:
    """Whether ``provision`` (from the plan, its act possibly left out)
    is the article of ``reference``: same act, same article."""
    other = parse_reference(provision) or parse_reference(f"{provision} {act}")
    return (
        other is not None
        and same_act(reference.act, other.act)
        and same_article(reference.article, other.article)
    )


# The former version of an article, the way Swiss courts write it:
# « aArt. 429 StPO », « Art. 429 aStPO », « art. 429 aCPP », « vCPP ».
_FORMER_ARTICLE_RE = re.compile(r"\b[av](?=[Aa]rt\b)")
_FORMER_ACT_RE = re.compile(r"(?<![\w.])[av](?=[A-Z][A-Za-z]{1,9}\b)")


def _current_form(provision: str) -> str:
    """``provision`` without the « a » / « v » marking a former version
    (``aArt. 429 StPO`` -> ``Art. 429 StPO``), so its act and article can
    be read."""
    return _FORMER_ACT_RE.sub("", _FORMER_ARTICLE_RE.sub("", provision))


def former_law_note(
    former: dict[str, str] | None,
    changes: list[RegimeChange],
    language: str,
) -> str:
    """The note on a decision that applied a former version of the law
    (« art. 429 CPP, modifié le 1.1.2024 »), or ``""`` to clear the flag.

    The reader must name the provision, in any of the usual notations of a
    former version (« aArt. 429 StPO », « art. 429 aCPP »). When the
    planner found changes of the law, the reader's provision must be one of
    them: one of the provisions a change lists (same act and same article,
    ``art. 431 CPP`` is not ``art. 429 CPP``; the change's date is the
    planner's), or an article of the act of a change that lists none; a
    provision that did not change gets no flag. Without any change found,
    the reader's flag stands with its own date. The decision's date never
    clears the flag on its own: under transitional law (art. 453 CPP)
    courts apply the former version after the change.
    """
    if former is None:
        return ""
    reference = parse_reference(_current_form(former["provision"]))
    since = former["since"]
    if changes:
        listed = [
            change
            for change in changes
            if change.provisions
            and reference is not None
            and any(
                _same_provision(reference, provision, change.act)
                for provision in change.provisions
            )
        ]
        whole_act = [
            change
            for change in changes
            if not change.provisions
            and reference is not None
            and same_act(reference.act, change.act)
        ]
        if listed:
            since = listed[0].since
        elif whole_act:
            since = since or whole_act[0].since
        else:
            return ""
    when = swiss_date(since) if since else ""
    return t(
        "decision.former_law_note"
        if when
        else "decision.former_law_note_undated",
        language,
        provision=former["provision"],
        since=when,
    )


def swiss_date(iso: str) -> str:
    """``2024-01-01`` as the Swiss write it: ``1.1.2024``."""
    match = _ISO_DATE_RE.fullmatch(iso)
    if not match:
        return iso
    year, month, day = match.groups()
    if not (month and day):
        return year
    return f"{int(day)}.{int(month)}.{year}"


def _unread(
    candidate: Candidate, language: str, source_text: str
) -> ReadDecision:
    hit = candidate.hit
    return ReadDecision(
        candidate=candidate,
        ok=False,
        holding=hit.summary.strip()[:600] if hit.summary else "",
        relevance=t("decision.not_read", language),
        relevance_level="low",
        stance="neutral",
        pinpoint="",
        quote="",
        quote_verified=False,
        amounts=[],
        issues=list(candidate.issues),
        source_text=source_text,
        warnings=[t("warn.read_failed", language, decision=candidate.display)],
    )


def read_one(
    candidate: Candidate,
    *,
    question: str,
    plan: Plan,
    case_law: CaseLawSearchPort,
    llm: LLMPort,
    max_chars: int | None = None,
) -> ReadDecision:
    """Read and check one decision; never raises.

    Parameters
    ----------
    candidate
        The decision to read.
    question
        The lawyer's question.
    plan
        The research plan (issues, memo language, regime changes).
    case_law
        Case-law port, for the full text.
    llm
        Chat-model port.
    max_chars
        Characters of decision text the model's context holds; ``None``: no
        bound.

    Returns
    -------
    ReadDecision
        The checked reading, or an unread record with a warning.
    """
    try:
        return _read(
            candidate,
            question=question,
            plan=plan,
            case_law=case_law,
            llm=llm,
            max_chars=max_chars,
        )
    except Exception:
        logger.exception("Reading %s failed", candidate.display)
        return _unread(candidate, plan.language, "")


class _Evidence:
    """The decision's own text, for checking what the model extracted.

    ``twin_text`` is the judgment an ATF was published from: what the model
    extracted may come from either version.
    """

    def __init__(
        self,
        text: str,
        candidate: Candidate,
        twin_text: str = "",
        language: str = "fr",
    ) -> None:
        self.own = unicodedata.normalize("NFC", text)
        self.twin = unicodedata.normalize("NFC", twin_text)
        self.text = f"{self.own}\n\n{self.twin}" if self.twin else self.own
        self.candidate = candidate
        self.language = language
        self.money = money_values(self.text)
        self.percents = percent_values(self.text)
        self.days = day_values(self.text) | date_span_days(self.text)

    def quote(self, quote: str) -> tuple[str, str]:
        """The verified source wording of ``quote`` and its pinpoint.

        A quote found in the ATF is pinpointed in it. One found only in the
        judgment it was published from keeps the ATF as the reference: its
        considérant when the ATF has one with that number (the published
        extract keeps the judgment's numbering), else the judgment's
        considérant marked unpublished, with the docket in brackets
        (« consid. 2.6 (6B_1160/2022, non publié) »). The docket never
        stands where the ATF reference is expected. A quote from the
        operative part or the appeal instructions under it (« Le recours
        doit être formé dans les trente jours … ») is in no considérant and
        has no pinpoint.
        """
        if not quote:
            return "", ""
        hit, text, twin_used = self.candidate.hit, self.own, False
        match = best_quote_match(quote, [text])
        twin = self.candidate.twin
        missed = match.score < QUOTE_MIN_SCORE or not match.text
        if missed and twin is not None and self.twin:
            hit, text, twin_used = twin, self.twin, True
            match = best_quote_match(quote, [text])
        if match.score < QUOTE_MIN_SCORE or not match.text:
            return "", ""
        paragraphs = hit.level == "international"
        parts = split_decision(text)
        if parts and parts.operative and match.start >= parts.operative[0]:
            return match.text, ""
        number = heading_before(text, match.start, paragraphs=paragraphs)
        own = self.candidate.hit
        prefix = (
            "§"
            if paragraphs
            else _PINPOINT_PREFIX.get(own.language or hit.language, "consid.")
        )
        if not number:
            return match.text, ""
        pinpoint = f"{prefix} {number}"
        if (
            twin_used
            and twin is not None
            and not heading_found(number, self.own)
        ):
            docket = twin.citation or twin.record_key
            unpublished = t("pinpoint.unpublished", self.language)
            pinpoint = f"{pinpoint} ({docket}, {unpublished})"
        return match.text, pinpoint

    def amount_pinpoint(self, amount: float, unit: str) -> str:
        """The considérant of the decision's own text that holds a sum."""
        hit = self.candidate.hit
        if unit == "percent" or hit.level == "international":
            return ""
        number = considerant_of_amount(amount, self.own)
        prefix = _PINPOINT_PREFIX.get(hit.language, "consid.")
        return f"{prefix} {number}" if number else ""

    def basis(self, basis: str) -> str:
        """``basis`` when it names an article the decision itself cites.

        The decision's text is read as federal only when its court is
        federal: in a cantonal decision, ``art. 12 LPers`` is the canton's
        act and does not back the federal one the planner named. A Geneva
        decision reads a bare abbreviation of a Geneva act as that act.
        """
        canton = canton_of(self.candidate.hit)
        federal = canton == "CH"
        canton = "" if federal else canton
        reference = parse_reference(basis, canton)
        if reference is None:
            return ""
        for found in find_references(
            self.text, federal=federal, canton=canton
        ):
            for cited in found.references:
                if same_article(cited.article, reference.article) and (
                    same_reference_act(cited, reference)
                ):
                    return basis
        return ""

    def cited(self, entries: list[str]) -> list[str]:
        """The cited decisions found in the text, as the text writes them."""
        in_text = {c.key: c for c in find_decision_citations(self.text)}
        found: list[str] = []
        for entry in entries:
            for citation in find_decision_citations(entry):
                source = in_text.get(citation.key)
                if source is None:
                    continue
                label = self.text[source.start : source.stop].strip(" ,;")
                label = re.sub(r"\s+", " ", label)
                if label not in found:
                    found.append(label)
        return found


def _fetch(case_law: CaseLawSearchPort, hit: CaseLawHit) -> str:
    """The decision's full text, or ``""`` when it cannot be fetched."""
    try:
        text = case_law.fetch_text(hit.source, hit.record_key) or ""
        return without_page_breaks(plain_separators(text), hit.citation)
    except Exception:
        logger.exception("Could not fetch %s/%s", hit.source, hit.record_key)
        return ""


def _read(
    candidate: Candidate,
    *,
    question: str,
    plan: Plan,
    case_law: CaseLawSearchPort,
    llm: LLMPort,
    max_chars: int | None,
) -> ReadDecision:
    language = plan.language
    hit = candidate.hit
    full_text = _fetch(case_law, hit)
    judgment = _fetch(case_law, candidate.twin) if candidate.twin else ""
    twin_room = None
    own_room = max_chars
    if max_chars is not None and candidate.twin is not None:
        # The ATF first; a judgment that does not fit beside it gives way.
        twin_room = max(
            max_chars - len(full_text), int(max_chars * TWIN_SHARE)
        )
        own_room = max_chars - min(len(judgment), twin_room)
    excerpts = build_excerpts(
        candidate, full_text, query_terms(candidate.queries), own_room
    )
    # What the decision itself says: its full text, or the excerpts read when
    # the full text is unavailable. The database summary is never evidence.
    own_text = full_text or "\n\n".join(text for _, text in excerpts)
    twin_text = ""
    if candidate.twin is not None:
        more = twin_excerpts(candidate, judgment, own_text, twin_room)
        excerpts += more
        twin_text = judgment or "\n\n".join(text for _, text in more)
    source_text = f"{own_text}\n\n{twin_text}" if twin_text else own_text
    if not source_text.strip() and not hit.summary:
        return _unread(candidate, language, "")
    issues = [
        i for i in plan.issues if i.id in candidate.issues
    ] or plan.issues
    issue_ids = [issue.id for issue in plan.issues]
    system, user = reading_messages(
        question,
        language=language,
        issues=issues,
        candidate=candidate,
        excerpts=excerpts,
        regime_changes=plan.regime_changes,
    )
    try:
        data = call_json(
            llm,
            system=system,
            user=user,
            validate=lambda raw: validate_reading(raw, issue_ids),
            max_tokens=READ_MAX_TOKENS,
        )
    except Exception:
        logger.exception("Reading %s failed", candidate.display)
        return _unread(candidate, language, source_text)

    evidence = _Evidence(own_text, candidate, twin_text, language)
    warnings: list[str] = []
    if full_text and all(label != "Full text" for label, _ in excerpts):
        warnings.append(
            t("warn.read_in_part", language, decision=candidate.display)
        )
    dropped = 0
    quote, pinpoint = evidence.quote(data["quote"])
    if data["quote"] and not quote:
        dropped += 1
        warnings.append(
            t("warn.quote_dropped", language, decision=candidate.display)
        )
    points: list[Point] = []
    for entry in data["points"]:
        point_quote, point_pinpoint = evidence.quote(entry["quote"])
        if not point_quote:
            dropped += 1
            warnings.append(
                t("warn.point_dropped", language, decision=candidate.display)
            )
            continue
        points.append(Point(entry["rule"], point_quote, point_pinpoint))
    if data["amounts_found"] > len(data["amounts"]):
        warnings.append(
            t(
                "warn.amounts_capped",
                language,
                decision=candidate.display,
                found=data["amounts_found"],
                kept=len(data["amounts"]),
            )
        )
    amounts: list[Amount] = []
    for entry in data["amounts"]:
        if entry["unit"] == "percent":
            value: float | None = round(entry["amount"], 2)
            found = value in evidence.percents
        else:
            value = written_amount(
                entry["amount"],
                evidence.money,
                evidence.text,
                unit=entry["unit"],
            )
            found = value is not None
        if not found or value is None:
            shown = format_number(entry["amount"])
            label = (
                f"{shown} %"
                if entry["unit"] == "percent"
                else f"{entry['currency']} {shown}"
            )
            dropped += 1
            warnings.append(
                t(
                    "warn.amount_dropped",
                    language,
                    amount=label,
                    decision=candidate.display,
                )
            )
            continue
        days = entry["days"]
        if days is not None and days not in evidence.days:
            warnings.append(
                t(
                    "warn.days_dropped",
                    language,
                    days=format_number(days),
                    amount=f"{entry['currency']} {format_number(value)}"
                    if entry["unit"] != "percent"
                    else f"{format_number(value)} %",
                    decision=candidate.display,
                )
            )
            days = None
        amounts.append(
            Amount(
                amount=value,
                currency=entry["currency"],
                unit=entry["unit"],
                context=entry["context"],
                days=days,
                basis=excess_detention_basis(
                    evidence.basis(entry["basis"]), entry["context"], evidence
                ),
                kind=entry["kind"],
                months=entry["months"]
                if entry["months"] is not None
                and entry["months"] in _month_values(evidence.text)
                else None,
                pinpoint=evidence.amount_pinpoint(value, entry["unit"]),
            )
        )
    # A rate the court reduced before awarding a total is no award.
    steps = calculation_steps(
        [dataclasses.asdict(amount) for amount in amounts]
    )
    amounts = [
        dataclasses.replace(amount, kind="other")
        if position in steps
        else amount
        for position, amount in enumerate(amounts)
    ]
    note = former_law_note(data["former_law"], plan.regime_changes, language)
    return ReadDecision(
        candidate=candidate,
        ok=True,
        holding=data["holding"],
        relevance=data["relevance"],
        relevance_level=data["relevance_level"],
        stance=data["stance"],
        pinpoint=pinpoint,
        quote=quote,
        quote_verified=bool(quote),
        amounts=amounts,
        issues=data["issues"] or list(candidate.issues),
        source_text=source_text,
        warnings=warnings,
        points=points,
        cited=evidence.cited(data["cited"]),
        former_law=bool(note),
        former_law_note=note,
        outcome=data["outcome"],
        facts=data["facts"],
        dropped=dropped,
        amounts_found=data["amounts_found"],
        published_text=own_text if twin_text else "",
    )


# Month names, folded (lower case, no accents), for the periods a decision
# writes as two dates.
_MONTH_NUMBERS: dict[str, int] = {
    name: number
    for number, names in enumerate(
        (
            ("janvier", "januar", "gennaio", "january"),
            ("fevrier", "februar", "febbraio", "february"),
            ("mars", "marz", "marzo", "march"),
            ("avril", "april", "aprile"),
            ("mai", "maggio", "may"),
            ("juin", "juni", "giugno", "june"),
            ("juillet", "juli", "luglio", "july"),
            ("aout", "august", "agosto"),
            ("septembre", "september", "settembre"),
            ("octobre", "oktober", "ottobre", "october"),
            ("novembre", "november"),
            ("decembre", "dezember", "dicembre", "december"),
        ),
        start=1,
    )
    for name in names
}
_MONTH_NAME = "|".join(sorted(_MONTH_NUMBERS, key=len, reverse=True))


def _span_date(side: str) -> str:
    """One end of a period: « 8 », « 8. », « 1er », « 1° », « 20 août
    2012 », « 20. August », « 20.08.2012 »."""
    return (
        rf"(?P<{side}_day>[0-3]?\d)(?:(?:er|st|nd|rd|th)\b|[°º.])?\s*"
        rf"(?:(?P<{side}_month>{_MONTH_NAME})\b\.?|(?P<{side}_num>[01]?\d)\.)?"
        rf"\s*(?P<{side}_year>(?:19|20)\d{{2}}(?!\d))?"
    )


# A period written as two dates: « du 8 au 20 août 2012 », « vom 8. bis
# zum 20. August 2012 », « dal 8 al 20 agosto 2012 », « from 8 to 20 August
# 2012 », « entre le 1er et le 3 mai ».
_DATE_SPAN_RE = re.compile(
    r"\b(?:du|vom|dal|dall'|dalla|from(?:\s+the)?|entre\s+le|zwischen\s+dem"
    r"|tra\s+il|between(?:\s+the)?)\s*"
    + _span_date("start")
    + r"\s*(?:au|bis(?:\s+(?:zum|am))?|al|all'|alla|to(?:\s+the)?"
    r"|until(?:\s+the)?|et\s+le|und\s+dem|e\s+il|and(?:\s+the)?)\s+"
    + _span_date("end")
)
# Longest period read as days: ten years.
_MAX_SPAN_DAYS = 3660


def _span_month(match: re.Match[str], side: str) -> int | None:
    name = match.group(f"{side}_month")
    if name:
        return _MONTH_NUMBERS[name]
    number = match.group(f"{side}_num")
    return int(number) if number else None


def date_span_days(text: str) -> set[float]:
    """The days of the periods ``text`` writes as two dates (« du 8 au 20
    août 2012 »: 12 days, 13 counting both), so a reader's days the
    decision gives that way are kept. A start without its month or year
    takes the end's (the year before when it would follow the end); a
    year written nowhere is a common and a leap year."""
    spans: set[float] = set()
    for match in _DATE_SPAN_RE.finditer(fold(text or "")):
        end_month = _span_month(match, "end")
        if end_month is None:
            continue
        start_month = _span_month(match, "start") or end_month
        end_year = match.group("end_year")
        start_year = match.group("start_year")
        years = [int(end_year)] if end_year else [2023, 2024]
        for year in years:
            try:
                end = date(year, end_month, int(match.group("end_day")))
                first = int(start_year) if start_year else year
                start = date(first, start_month, int(match.group("start_day")))
                if start > end and not start_year:
                    start = start.replace(year=first - 1)
            except ValueError:
                continue
            days = (end - start).days
            if 0 < days <= _MAX_SPAN_DAYS:
                spans |= {float(days), float(days + 1)}
    return spans


def _month_values(text: str) -> set[float]:
    """The numbers of months (of wages) the decision writes."""
    return durations_by_unit(text).get("month", set())


def _writes_grouped(value: float, text: str) -> bool:
    """Whether ``text`` writes ``value`` with apostrophes between its
    thousands: « 3'088'000 », « 5'558.05 »."""
    francs, cents = f"{value:,.2f}".split(".")
    number = francs.replace(",", "['\N{RIGHT SINGLE QUOTATION MARK}]")
    tail = r"(?:[.,]00)?" if cents == "00" else rf"[.,]{cents}"
    return bool(
        re.search(
            rf"(?<![\d'\N{{RIGHT SINGLE QUOTATION MARK}}.,]){number}{tail}"
            r"(?!['\N{RIGHT SINGLE QUOTATION MARK}]?\d|[.,]\d)",
            text,
        )
    )


def written_amount(
    amount: float, money: set[float], text: str = "", *, unit: str = "total"
) -> float | None:
    """The sum the decision writes for the reader's ``amount``, or ``None``.

    ``money`` holds every sum the decision writes, read the Swiss ways
    (``69'795``, ``69 795``, ``69'795.-``, ``12'021 fr. 40``). A reader that
    split a number grouped with a space (``795`` out of ``69 795 fr.``) gets
    the whole number back, but only when ``text`` writes the reader's
    number as the last group of that sum, and never for a daily rate. A sum
    of a thousand or more also counts when the decision writes the number
    with its separators and no currency beside it, as in a table or a list
    (« composés de 3'088'000 à titre de perte de gain », « 2'100 + 1'207 »).
    A sum the reader wrote with a full stop between its thousands comes a
    thousand times too small: it is the decision's sum when that one is
    written exactly.
    """
    value = round(float(amount), 2)
    if value in money:
        return value
    if unit == "per_day":
        return None
    if value >= 1000:
        return value if _writes_grouped(value, text or "") else None
    # « 72.000 » written as a JSON number is 72, « 46.03980 » 46.0398: the
    # decision's 72'000 and 46'039.80.
    thousands = round(float(amount) * 1000, 2)
    if thousands >= 1000 and thousands in money:
        return thousands
    # « fr. 10 milioni » read as 10.
    millions = round(float(amount) * 1_000_000, 2)
    if millions in money:
        return millions
    if not (value.is_integer() and value > 0):
        return None
    group = re.compile(
        r"(?<![\d'\N{RIGHT SINGLE QUOTATION MARK}.,])(\d{1,3})"
        r"[ \N{NO-BREAK SPACE}\N{NARROW NO-BREAK SPACE}\N{THIN SPACE}]"
        rf"({int(value):03d})(?![\d'\N{{RIGHT SINGLE QUOTATION MARK}}]|[.,]\d)"
    )
    wholes = {
        float(match.group(1) + match.group(2))
        for match in group.finditer(text or "")
    } & money
    return wholes.pop() if len(wholes) == 1 else None


def read_decisions(
    candidates: list[Candidate],
    *,
    question: str,
    plan: Plan,
    case_law: CaseLawSearchPort,
    llm: LLMPort,
    max_workers: int,
    on_step: Callable[[int, int], None],
    on_read: Callable[[ReadDecision], None] | None = None,
    max_chars: int | None = None,
) -> list[ReadDecision]:
    """Read the selected decisions concurrently, each whole within
    ``max_chars`` (:func:`read_one`).

    ``on_read(read)`` then ``on_step(done, total)`` are called from the
    calling thread as each read completes. Results keep the order of
    ``candidates``. When a callback raises (the run is cancelled), reads not
    yet started never call the model and the engine does not wait for the
    ones in flight.
    """
    if not candidates:
        return []
    results: list[ReadDecision | None] = [None] * len(candidates)
    stop = threading.Event()

    def guarded(candidate: Candidate) -> ReadDecision | None:
        if stop.is_set():
            return None
        return read_one(
            candidate,
            question=question,
            plan=plan,
            case_law=case_law,
            llm=llm,
            max_chars=max_chars,
        )

    pool = ThreadPoolExecutor(
        max_workers=max(1, min(max_workers, len(candidates)))
    )
    futures: dict[Future[ReadDecision | None], int] = {
        pool.submit(guarded, candidate): index
        for index, candidate in enumerate(candidates)
    }
    try:
        for done, future in enumerate(as_completed(futures), start=1):
            read = future.result()
            results[futures[future]] = read
            if read is not None and on_read is not None:
                on_read(read)
            on_step(done, len(candidates))
    except BaseException:
        stop.set()
        pool.shutdown(wait=False, cancel_futures=True)
        raise
    pool.shutdown(wait=True)
    return [result for result in results if result is not None]
