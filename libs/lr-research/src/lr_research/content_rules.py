"""Content rules of the memo that the engine enforces itself.

What the writing prompt asks and the engine can check is checked here, on
the memo dict, after the citation checks of :mod:`lr_research.verifying`:

- ``amounts.calculation``: the rate must be written in a verified quote,
  point or award of a cited decision (a daily rate: also a total it awarded
  over its days), in a cited statute or, as a sum of money, in the
  question; a daily rate no source gives is replaced by the one most read
  decisions award on the line's basis; the quantity (days, months) must be a duration
  or a span of dates of the question or the facts, or a duration a cited
  source writes; the arithmetic is recomputed and a wrong total is
  corrected where page 1 states it. Otherwise the figure is not determined
  and page 1 and the conclusions do not state it;
- one stance per decision: a decision the reader found favourable or
  adverse and argued on both sides is reported (never deleted);
- every deadline has the event it runs from;
- ``assessment.confidence`` agrees with what was found (forum practice, any
  decision at all);
- no issue id (``I3``) in the texts a lawyer reads.

See docs/legal-research.md, "Memo v2 fields".
"""

from __future__ import annotations

import re

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field, replace
from datetime import date
from typing import Any

from .citations import find_decision_citations
from .dates import date_day_spans, month_fractions
from .i18n import canton_name, t
from .markers import MARKER_RE, marker_ids
from .quantum import basis_key, basis_members
from .reading import amount_kind
from .text import (
    NUMBER_PATTERN,
    Duration,
    Figure,
    apply_edits,
    currency_of,
    durations_in_days,
    durations_in_months,
    extract_numbers,
    find_durations,
    find_money,
    fold,
    format_number,
    money_ranges,
    money_values,
    number_values,
    number_word_values,
    range_opening,
    sentence_spans,
)
from .writing import MAX_THEMES, STEP_FIELDS

# Relative tolerance when comparing a figure with its recomputation.
TOLERANCE = 0.01


def _close(a: float, b: float, tolerance: float = TOLERANCE) -> bool:
    return abs(a - b) <= max(0.5, tolerance * max(abs(a), abs(b)))


def _number(value: float) -> int | float:
    value = round(value, 2)
    return int(value) if float(value).is_integer() else value


# The calculation ------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class CalculationSources:
    """What a calculation may rest on, and the sums it must leave alone.

    ``rate_texts`` gives, per source id, the texts a rate may be read in:
    the verified quotes, points and awards of a decision, the text of a
    statute. ``question`` is the lawyer's question, the only facts a
    quantity, a rate or a protected sum may come from (the facts the writer
    adds never do). ``amounts`` gives, per decision id, the sums the
    reading checked in its text and found awarded or claimed: a figure in
    a sentence speaking of that decision and equal to one of them is not
    the calculation's. ``keys`` gives, per decision id, the keys it may be
    named by in prose (« ACPR/9001/2099 », « ATF 143 IV 339 »): a sentence
    naming it cites it as its marker would. ``daily_rates`` gives the daily
    rates the decisions read award or write (:class:`DailyRate`).
    ``length_reduction`` gives the decisions whose verified quote or points
    say the daily rate is reduced for a long duration
    (:func:`states_length_reduction`), in their order. ``base_rates`` gives
    the base daily rates the decisions read state they start from before
    adapting them to their own claimant (:func:`is_base_rate`): never a
    reference nor an award, only a decision's base rate for its own
    comparable award (:func:`_base_rates`). ``multiples`` gives, per
    decision id, the multiples of a base it awarded or its verified quote
    and points state (« trois mois de salaire »), as ``(unit, value)``
    pairs (:func:`base_multiples`): the only decision figures a line
    counted in an unknown base may take (:func:`_check_multiples`).
    ``awarded_multiples`` gives the multiples of a base the decisions read
    awarded, each with its legal basis and whether a court of the forum
    canton awarded it (:class:`AwardedMultiple`): the practice a line
    counted in an unknown base is set against (:func:`practice_range`).
    ``forum`` is the forum canton's code, or ``""``. ``dates`` gives the
    decisions' dates, and ``rejected`` the daily rates a decision read says
    were quashed or held contrary to the law (:func:`rejected_rates`), as
    ``(decision id, rate)`` pairs.
    """

    rate_texts: dict[str, list[str]]
    question: str
    amounts: dict[str, frozenset[float]] = field(default_factory=dict)
    keys: dict[str, frozenset[str]] = field(default_factory=dict)
    daily_rates: tuple[DailyRate, ...] = ()
    length_reduction: tuple[str, ...] = ()
    base_rates: tuple[DailyRate, ...] = ()
    multiples: dict[str, frozenset[tuple[str, float]]] = field(
        default_factory=dict
    )
    awarded_multiples: tuple[AwardedMultiple, ...] = ()
    forum: str = ""
    dates: dict[str, str] = field(default_factory=dict)
    rejected: tuple[tuple[str, float], ...] = ()


@dataclass(frozen=True, slots=True)
class AwardedMultiple:
    """A multiple of a base one decision read awarded: ``value`` ``unit``
    (« 3 mois de salaire ») on ``basis`` (a :func:`basis_key`), the reading
    having checked the sum in the decision's text; ``forum`` when a court of
    the forum canton awarded it."""

    source_id: str
    unit: str
    value: float
    basis: str
    forum: bool = False


@dataclass(frozen=True, slots=True)
class DailyRate:
    """A daily rate a read decision gives, in the order of the decisions:
    a sum it awarded per day or over its days (``basis``: its legal basis,
    :func:`~lr_research.quantum.basis_key`), or a sum its verified quote or
    points write per day (no basis). ``stated`` when written per day, not a
    total divided by its days; ``days`` the days an award was for, when the
    reading found them; ``specific`` when the rate is not one for the
    duration (:func:`specific_rate`): set for the claimant's own
    circumstances, for another harm, a day-fine or, written in a quote, a
    sum claimed or one for another head of damage (the loss of earnings,
    costs). A specific rate is never the low end of a range. ``base`` when
    it is a base rate the decision starts from, not a sum it awarded
    (:func:`is_base_rate`)."""

    source_id: str
    rate: float
    currency: str
    basis: str
    stated: bool
    days: float | None = None
    specific: bool = False
    base: bool = False


# What follows a sum written per day (« 200 fr. par jour », « Fr. 200.--
# pro Tag », « CHF 200 al giorno », « CHF 200/day »), on folded text.
_PER_DAY_RE = re.compile(
    r"[\s.\-]*(?:(?:par|pro|al|per|a|au)\s+(?:jour|tag|giorno|day)\b"
    r"|/\s*(?:jour|tag|giorno|day|j\b))"
)

# What makes a daily rate the claimant's own rather than one for the
# duration, on folded text: the cost or standard of living where he lives,
# his ties to Switzerland, his personal or financial situation, a home
# abroad (« adapté au niveau de vie », « absence d'attaches avec la
# Suisse », « coût de la vie »); another harm than the deprivation of
# liberty itself: its conditions (« conditions carcérales », « conditions
# de sa détention », « surpopulation », « traitement dégradant », « art. 3
# CEDH », « cellule forte », « isolement », « Überbelegung »,
# « Isolationshaft », « sovraffollamento », « overcrowding », « solitary
# confinement »), substitute measures, the length of the proceedings, the
# publicity of an arrest; a day-fine (« jour-amende », « Geldstrafe »,
# « peine pécuniaire », « 30 Tagessätze zu »: « Tagessatz » alone is also
# the daily rate of the compensation). Not « s'attache à », « ausländischen
# Staatsangehörigen », nor « illicite » alone: a detention beyond the
# sentence (art. 431 al. 2 CPP) is unlawful too, and is the duration's.
_OWN_RATE_RE = re.compile(
    r"\bcout de la vie\b|\bniveau de vie\b|\bpouvoir d.achat\b"
    r"|\battaches\b|\battache avec\b"
    r"|\bsituation (?:personnelle|financiere|economique)\b|\bl.etranger\b"
    r"|\bpays d.origine\b"
    r"|\bconditions (?:de (?:sa |leur |la )?detention|carcerales|illicites"
    r"|illegales)\b"
    r"|\bsurpopulation\b|\btraitements? (?:inhumains?|degradants?)\b"
    r"|\bcellules? fortes?\b|\bisolement\b"
    r"|\bart(?:icle|\.)?\s*3\s+(?:de la |der |della |of the )?"
    r"(?:cedh|emrk|cedu|echr)\b"
    r"|\bmesures? de substitution\b|\bduree (?:excessive )?de la procedure\b"
    r"|\bpublicite\b|\bjours?.amendes?\b|\bpeines? pecuniaires?\b"
    r"|\blebenshaltungskosten\b|\blebensstandard\b|\bkaufkraft\b"
    r"|\b(?:bezug|beziehung\w*) zur schweiz\b"
    r"|\b(?:personlich|wirtschaftlich|finanziell)\w* verhaltniss\w*"
    r"|\bausland\b|\bheimat\w*|\bhaftbedingungen\b|\buberbelegung\b"
    r"|\bisolationshaft\b|\bersatzmassnahm\w*|\bverfahrensdauer\b"
    r"|\bgeldstrafe\w*|\btagessatz(?:e|en)?\s+zu\b"
    r"|\bcosto della vita\b|\btenore di vita\b|\bpotere d.acquisto\b"
    r"|\blegami\b|\bsituazione (?:personale|finanziaria|economica)\b"
    r"|\bestero\b|\bpaese d.origine\b|\bcondizioni (?:di|della) detenzione\b"
    r"|\bcondizioni detentive\b|\bsovraffollamento\b|\bisolamento\b"
    r"|\bmisure sostitutive\b|\bdurata del procedimento\b"
    r"|\baliquot\w* giornalier\w*|\bpen[ae] pecuniari[ae]\b"
    r"|\bcost of living\b|\bstandard of living\b|\bpurchasing power\b"
    r"|\bties\b|\b(?:personal|financial) situation\b|\babroad\b"
    r"|\bhome country\b|\bconditions of detention\b"
    r"|\b(?:detention|prison) conditions\b|\bovercrowding\b"
    r"|\bdegrading treatment\b|\bsolitary confinement\b"
    r"|\bsubstitute measures?\b|\blength of the proceedings\b"
    r"|\bday.fines?\b|\bmonetary penalt(?:y|ies)\b"
)
# What reduces the rate for the claimant's record or conduct, unless
# denied (« faiblement atténuée par les antécédents du demandeur »; not
# « aucune réduction pour faute », nor « faute de circonstances
# particulières », for lack of them).
_OWN_FACTOR_RE = re.compile(
    r"\bantecedents\b|\bfaut(?:if|ive)s?\b|\bfautes?\b(?!\s+d(?:e|u|es)?\b)"
    r"|\bfaute de (?:sa|leur) part\b|\bvorstrafen\b|\b\w*verschulden\b"
    r"|\bprecedenti penali\b|\bcolpa\b|\bprevious convictions?\b"
    r"|\bcriminal record\b|\bfault\b"
)
_DENIED_RE = re.compile(
    r"\b(?:sans|aucune?|pas|ni|non|kein\w*|ohne|nicht|nessun\w*|senza|no"
    r"|not|without)\b[^.;]{0,25}$"
)
# A reduction still to decide, not applied (« sous réserve … d'une
# éventuelle réduction liée au niveau de vie », « avant adaptation »;
# « détention avant jugement », « detention before trial » is the
# pre-trial detention), within :data:`PENDING_REACH` characters before the
# word it bears on, in its clause (« sous réserve de majorations pour les
# périodes de cellule forte et d'isolement »).
_PENDING_RE = re.compile(
    r"\b(?:sous reserve|eventuel\w*|le cas echeant|vorbehalt\w*"
    r"|allenfall\w*|gegebenenfalls|eventuell\w*|riserva|eventual\w*"
    r"|subject to|possible|possibly)\b"
    r"|\bavant (?:toute |une |d.une )?(?:adaptation|reduction|ajustement)\b"
    r"|\bbefore (?:any )?(?:adjustment|reduction)\b"
)
PENDING_REACH = 100
# Where a clause ends inside a sentence, on folded text: a semicolon or a
# contrast (« alors que », « tandis que », « mais », « whereas », « but »,
# « wohingegen », « mentre »; « while », « während », « jedoch »,
# « invece » and « ma » only after a comma, where they open a clause:
# « während 150 Tagen », « er verlangt jedoch 300 Fr. », « ma détention »
# do not).
_CLAUSE_RE = re.compile(
    r";|\b(?:alors|tandis) qu(?:e\b|['\N{RIGHT SINGLE QUOTATION MARK}])"
    r"|\b(?:mais|whereas|but|wohingegen|mentre)\b"
    r"|,\s*(?:while|wahrend|jedoch|invece|ma)\b"
)
# A word claiming a sum, in a quote (« le recourant réclame », « conclut
# à », « a demandé », « verlangt », « chiede », « claimed »): not « la Cour
# conclut que », « la demande est admise », « au demandeur », « the
# claimant ».
_CLAIMED_RE = re.compile(
    r"\breclam\w*|\bconclu\w* (?:a|au|aux|en)\b|\bpretend\w*|\bsollicit\w*"
    r"|\brequier\w*|\b(?:a|ont|avait|avaient) demandee?s?\b"
    r"|\bdemand(?:ait|aient|ant)\b|\bdemande(?:nt)? (?:une?\b|\d|chf\b|fr\b)"
    r"|\bverlang\w*|\bforder\w*|\bgefordert\b|\bbeantrag\w*|\bbegehr\w*"
    r"|\bchied\w*|\bchiest\w*|\brichiest\w*"
    r"|\bclaim(?:s|ed|ing)?\b|\bsought\b|\bseek(?:s|ing)?\b"
    r"|\brequest(?:s|ed|ing)?\b|\bdemand(?:s|ed|ing)?\b"
)
# A word awarding a sum, in a quote (« la Cour lui alloue », « fixe »,
# « zugesprochen », « riconosce », « awarded »): a sum after it is no
# longer the one claimed before it.
_AWARD_RE = re.compile(
    r"\ballou\w*|\baccord(?!ance)[aei]\w*|\boctroi(?:e|ent)\b|\boctroy\w*"
    r"|\bfix(?:e|ee|es|ees|ent|er|ait|ant|ed)\b"
    r"|\barret(?:e|ee|es|ees|ent|er|ait)\b|\bretien\w*|\bretenu\w*"
    r"|\bretenir\b|\bzu(?:zu)?sprechen\b|\bzuspr(?:icht|ach|achen)\b"
    r"|\bzugesprochen\b|\bzuerkannt\b|\bzuzuerkennen\b"
    r"|\bgewahr(?:t|te|ten|en)\b|\bfest(?:gesetzt|zusetzen|setzt)\b"
    r"|\briconosc(?:e|ono|iut[aeio]|ere|endo)\b"
    r"|\bassegn(?:a|ano|at[aeio]|are)\b"
    r"|\bawarded\b|\bawarding\b|\bgranted\b|\bgranting\b|\ballowed\b"
)
# Another head of damage than the moral damages for the deprivation of
# liberty, in a quoted clause: the loss of earnings, a salary or income,
# costs (« La perte de gain s'élève à 450 fr. par jour », « 450 fr. par
# jour de perte de gain »), before the sum or just after it
# (:data:`OTHER_HEAD_REACH` characters, no comma between: not « alloue 200
# fr. par jour, les frais étant à la charge de l'Etat »). A quote's rate
# carries no basis: it would count for the line otherwise.
_OTHER_HEAD_RE = re.compile(
    r"\bperte de gain\b|\bsalaires?\b|\brevenus?\b|\bfrais\b"
    r"|\bdepens(?:es?)?\b|\berwerbsausfall\w*|\bverdienstausfall\w*"
    r"|\b\w*lohn\w*|\beinkommen\w*|\b\w*kosten\b|\bperdita di guadagno\b"
    r"|\bsalari[oi]?\b|\bspese\b|\bloss of earnings\b|\bincome\b"
    r"|\bwages?\b|\bcosts?\b"
)
OTHER_HEAD_REACH = 40


def _clause_span(
    folded: str, at: int, ends: re.Pattern[str] = _CLAUSE_RE
) -> tuple[int, int]:
    """The span of the clause of the sentence ``folded`` that holds the
    offset ``at``, between the ``ends`` around it (:data:`_CLAUSE_RE`)."""
    start, end = 0, len(folded)
    for match in ends.finditer(folded):
        if match.end() <= at:
            start = match.end()
        elif match.start() >= at:
            end = match.start()
            break
    return start, end


def _own_case(folded: str) -> bool:
    """Whether ``folded`` sets a daily rate for the claimant's own case or
    another harm (:data:`_OWN_RATE_RE`, :data:`_OWN_FACTOR_RE`): a cue
    counts unless a reduction still to decide stands before it in its
    clause (:data:`_PENDING_RE`) or, for his record or fault, it is
    denied."""
    for pattern in (_OWN_RATE_RE, _OWN_FACTOR_RE):
        for match in pattern.finditer(folded):
            start, _ = _clause_span(folded, match.start())
            before = folded[
                max(start, match.start() - PENDING_REACH) : match.start()
            ]
            if _PENDING_RE.search(before):
                continue
            if pattern is _OWN_FACTOR_RE and _DENIED_RE.search(before[-40:]):
                continue
            return True
    return False


def _claimed(clause: str, at: int) -> bool:
    """Whether the sum at offset ``at`` of the folded ``clause`` is
    claimed: a claim word stands before it (:data:`_CLAIMED_RE`) with no
    award word in between (:data:`_AWARD_RE`)."""
    claims = list(_CLAIMED_RE.finditer(clause[:at]))
    return bool(claims) and not _AWARD_RE.search(clause[claims[-1].end() : at])


def _other_head(clause: str, at: int) -> bool:
    """Whether the sum at offset ``at`` of the folded ``clause`` is for
    another head of damage (:data:`_OTHER_HEAD_RE`)."""
    return any(
        match.end() <= at
        or (
            match.start() - at <= OTHER_HEAD_REACH
            and "," not in clause[at : match.start()]
        )
        for match in _OTHER_HEAD_RE.finditer(clause)
    )


def specific_rate(text: str, at: int | None = None) -> bool:
    """Whether the daily rate ``text`` speaks of is not one for the
    duration: set for the claimant's own circumstances (the cost of living
    abroad, no ties to Switzerland, his situation, his record or fault),
    for another harm (the conditions of detention, substitute measures, the
    length of the proceedings), or a day-fine.

    ``text`` is an award's context, or a sentence of a decision's verified
    quote or points with ``at`` the offset of the sum it writes: then only
    the clause holding the sum counts (:data:`_CLAUSE_RE`), and a sum
    claimed (:func:`_claimed`) or for another head of damage (the loss of
    earnings, costs: :func:`_other_head`) is specific too. In « Le
    recourant conclut à 300 fr. par jour, alors que la Cour lui alloue 200
    fr. par jour », 300 is claimed and 200 is not.
    """
    folded = fold(text or "")
    if at is None:
        return _own_case(folded)
    start, end = _clause_span(folded, at)
    clause = folded[start:end]
    return (
        _own_case(clause)
        or _other_head(clause, at - start)
        or _claimed(clause, at - start)
    )


# What joins the two ends of a range each written with its currency (« de
# CHF 100 à CHF 200 par jour », « entre CHF 100 et CHF 200 », « CHF 100 -
# CHF 200 », « von CHF 100 bis CHF 200 », « da CHF 100 a CHF 200 », « CHF
# 100 to CHF 200 »), on folded text.
_RATE_RANGE_JOIN_RE = re.compile(
    r"[\s.\-]*(?:[\-\N{EN DASH}\N{EM DASH}]|a|et|bis|und|e|al|to|and)\s*"
)


def per_day_rates(text: str) -> list[tuple[float, bool]]:
    """The sums ``text`` writes per day, each end of a range included, in
    order, each with whether its sentence makes it specific
    (:func:`specific_rate`, as a quote). The low end of a range whose ends
    each carry their currency (« de CHF 100 à CHF 200 par jour ») is per
    day with its high end; a larger sum before it (« CHF 25'500 et CHF 200
    par jour ») is not."""
    spans = sentence_spans(text)
    found: list[tuple[float, bool]] = []
    figures = find_money(text)
    per_day = [
        bool(_PER_DAY_RE.match(fold(text[figure.end : figure.end + 24])))
        for figure in figures
    ]
    for index in range(len(figures) - 2, -1, -1):
        low, high = figures[index], figures[index + 1]
        if (
            per_day[index + 1]
            and max((n for value in low.values for n in value), default=0)
            < min((n for value in high.values for n in value), default=0)
            and _RATE_RANGE_JOIN_RE.fullmatch(fold(text[low.end : high.start]))
        ):
            per_day[index] = True
    for figure, daily in zip(figures, per_day, strict=True):
        if daily:
            start, end = next(
                ((s, e) for s, e in spans if s <= figure.start < e),
                (0, len(text)),
            )
            specific = specific_rate(text[start:end], at=figure.start - start)
            for value in figure.values:
                found += [(number, specific) for number in sorted(value)]
    return found


def per_day_values(text: str) -> set[float]:
    """The sums ``text`` writes per day, each end of a range included."""
    return {value for value, _ in per_day_rates(text)}


# A rate reduced for a long duration, on folded text: « lorsque la durée de
# détention est de plusieurs mois, convient-il en règle générale de réduire
# le montant journalier », « un montant dégressif est admis », « Bei
# längerer Untersuchungshaft … ist der Tagessatz … herabzusetzen », « quando
# la durata della carcerazione raggiunge diversi mesi … ridurre ».
_LONG_DURATION_RE = re.compile(
    r"\bplusieurs mois\b|\blongues? (?:duree|detention)s?\b"
    r"|\bdetentions? (?:plus )?longues?\b|\bduree prolongee\b"
    r"|\bmehrere\w* monat\w*|\blanger\w* (?:untersuchungs)?haft\w*"
    r"|\blange\w* haftdauer\b|\blanger\w* dauer\b"
    r"|\bdiversi mesi\b|\bpiu mesi\b|\blunga durata\b"
    r"|\b(?:detenzione|carcerazione) (?:piu )?lunga\b"
    r"|\bseveral months\b|\blong(?:er)? (?:detention|duration|period)s?\b"
)
_REDUCE_RE = re.compile(
    r"\bredui\w*|\breduc\w*|\bdiminu\w*|\babaiss\w*|\bherab\w*|\breduzier\w*"
    r"|\breduktion\w*|\btiefer\w*|\bniedriger\w*|\brid[ou]\w*"
    r"|\blower(?:ed|ing|s)?\b(?!\s+(?:courts?|instances?))|\bdecreas\w*"
)
_DEGRESSIVE_RE = re.compile(r"\bdegressi\w*")
# A negation in the clause of a reduction (« il n'y a pas lieu de
# réduire », « rechtfertigt sich nicht », « non si giustifica », « is not
# reduced »): the decision says the opposite.
NEGATION_RE = re.compile(
    r"\b(?:ne|pas|aucune?|jamais|ni|sans|nicht|kein\w*|nie|niemals|ohne"
    r"|non|nessun\w*|senza|not|no|never|without|cannot|neither|nor)\b"
    r"|\bn['\N{RIGHT SINGLE QUOTATION MARK}]"
    r"|n['\N{RIGHT SINGLE QUOTATION MARK}]t\b"
)
# A reduction's clause also ends where its reason begins (« … de réduire
# le montant journalier, dès lors que le caractère pénible de la détention
# ne s'accroît pas … »): a negation there is not the reduction's.
_REASON_RE = re.compile(
    _CLAUSE_RE.pattern
    + r"|\b(?:des lors|parce|vu|etant donne|attendu|du fait|puis)"
    r" ?qu(?:e\b|['\N{RIGHT SINGLE QUOTATION MARK}])"
    r"|\b(?:car|weil|denn|zumal|poiche|perche|siccome|giacche|because)\b"
    r"|,\s*(?:da|since|as)\b"
)
# What a reduction bears on: the daily rate or the compensation
# (:data:`_RATE_WORD_RE`), or the sentence (:data:`_SENTENCE_WORD_RE`:
# « sa peine a été réduite », « the sentence was reduced »).
_RATE_WORD_RE = re.compile(
    r"\bmontants?\b|\btaux\b|\btarif\w*|\bindemnit\w*|\btort moral\b"
    r"|\breparation\w*|\bsommes?\b|\bjournali\w*|\bpar jour\b"
    r"|\b\w*ansatz\w*|\btagessatz\w*|\bgenugtuung\w*|\b\w*entschadigung\w*"
    r"|\bbetrag\w*|\bpro tag\b"
    r"|\bimport[oi]\b|\briparazion\w*|\bsomm[ae]\b"
    r"|\bgiornalier\w*|\bal giorno\b"
    r"|\brates?\b|\bamounts?\b|\bcompensation\b|\bawards?\b|\bdamages\b"
    r"|\bper day\b|\bdaily\b"
)
_SENTENCE_WORD_RE = re.compile(
    r"\bpeines?\b|\bcondamnations?\b|\b\w*strafe\w*|\bstrafmass\w*"
    r"|\bpen[ae]\b|\bcondann\w*|\bsentences?\b|\bpenalt(?:y|ies)\b"
)


def _gap(match: re.Match[str], start: int, end: int) -> int:
    """Characters between ``match`` and the span ``start`` to ``end``."""
    return max(match.start() - end, start - match.end(), 0)


def _reduces_rate(folded: str, start: int, end: int) -> bool:
    """Whether the reduction word at ``start`` to ``end`` of the folded
    sentence reduces the daily rate or the compensation: its clause, up to
    its reason (:data:`_REASON_RE`), holds no negation
    (:data:`NEGATION_RE`) and, of the words naming what is
    reduced, the nearest names the rate or the compensation, not the
    sentence."""
    low, high = _clause_span(folded, start, _REASON_RE)
    clause = folded[low:high]
    if NEGATION_RE.search(clause):
        return False
    objects = [
        (_gap(match, start - low, end - low), rate)
        for pattern, rate in (
            (_RATE_WORD_RE, True),
            (_SENTENCE_WORD_RE, False),
        )
        for match in pattern.finditer(clause)
    ]
    return bool(objects) and min(objects, key=lambda item: item[0])[1]


def states_length_reduction(text: str) -> bool:
    """Whether a sentence of ``text`` says the daily rate is reduced for a
    long duration: a duration of several months and a reduction, or a
    degressive rate, the reduction bearing on the rate or the compensation
    (not on the sentence) and not negated (:func:`_reduces_rate`). A
    decision saying the rate is not reduced is no reduction: a false
    negative only leaves a ceiling out."""
    for start, end in sentence_spans(text or ""):
        folded = fold(text[start:end])
        words = list(_DEGRESSIVE_RE.finditer(folded))
        if _LONG_DURATION_RE.search(folded):
            words += _REDUCE_RE.finditer(folded)
        if any(
            _reduces_rate(folded, word.start(), word.end()) for word in words
        ):
            return True
    return False


# A rate held contrary to the law, on folded text (« avait donc violé le
# droit fédéral », « contraire au droit fédéral », « verletzt Bundesrecht »,
# « bundesrechtswidrig », « viola il diritto federale », « violates federal
# law »).
_LAW = (
    r"(?:(?:le |the |il )?(?:droit|diritto) feder\w+|(?:le |la )?(?:droit|loi)\b"
    r"|bundesrecht\w*|federal law|la legge)"
)
_HELD_UNLAWFUL_RE = re.compile(
    rf"\bviol\w*\s+(?:\w+\s+)?{_LAW}|\bcontrai?re?i?\w*\s+(?:au|al|a la|alla)\s+"
    rf"{_LAW}|\bcontrary to\s+{_LAW}"
    r"|\bbundesrechtswidrig\w*|\bverletz\w*\s+(?:\w+\s+){0,3}bundesrecht\w*"
    r"|\bbundesrecht\w*\s+(?:\w+\s+)?verletz\w*"
)
# The denial of it (« n'a pas violé le droit fédéral », « verletzt kein
# Bundesrecht »), in the words just before or within it.
_NOT_UNLAWFUL_RE = re.compile(
    r"(?:\b(?:ne|pas|aucun\w*|nicht|kein\w*|non|not|nor|sans|ohne|senza"
    r"|without)\b|\bn['\N{RIGHT SINGLE QUOTATION MARK}])"
)
# What a party argues, not what a court held.
_ARGUED_RE = re.compile(
    r"\b(?:soutien\w*|fait valoir|font valoir|reproch\w*|invoqu\w*"
    r"|se plain\w*|allegu\w*|pretend\w*|grief\w*|selon l[ae] recourant\w*"
    r"|rug\w*|macht\w* geltend|behaupt\w*|bringt vor|sosti\w*|lament\w*"
    r"|censur\w*|argu(?:es|ed)|contends?|submits?|complain\w*|alleg\w*)\b"
)


def rejected_rates(text: str) -> set[float]:
    """The daily rates ``text`` says a court held contrary to the law: a
    sum given as a rate (per day, a base amount, a daily indemnity) in the
    sentence saying so (« La CPAR, en considérant qu'il n'y avait pas de
    motif de déroger au montant de base de CHF 100.- issu de sa pratique,
    avait donc violé le droit fédéral »), not denied nor a party's
    argument."""
    rates: set[float] = set()
    if not text or not _HELD_UNLAWFUL_RE.search(fold(text)):
        return rates
    for start, end in sentence_spans(text):
        sentence = text[start:end]
        folded = fold(sentence)
        held = _HELD_UNLAWFUL_RE.search(folded)
        if (
            held is None
            or _ARGUED_RE.search(folded)
            or _NOT_UNLAWFUL_RE.search(
                folded, max(0, held.start() - 20), held.end()
            )
        ):
            continue
        # « …, alors que l'indemnité est de 200 fr. par jour » is the rule.
        low, high = _clause_span(folded, held.start())
        for figure in find_money(sentence):
            if low <= figure.start < high and (
                _is_daily(sentence, figure)
                or _BASE_BEFORE_RE.search(folded, 0, figure.start)
            ):
                rates |= {value for end_ in figure.values for value in end_}
    return rates


# A base amount named just before a sum, on folded text.
_BASE_BEFORE_RE = re.compile(
    r"\b(?:de base|base|grundbetrag\w*|basisansatz\w*|ansatz\w*|taux|tarif\w*"
    r"|tariffa|importo giornaliero|rate)\b[^.;:\d]{0,30}$"
)


def _reservation(
    low_rate: dict[str, Any] | None, sources: CalculationSources
) -> list[str]:
    """The decisions read, later than every one ``low_rate`` rests on, that
    say such a rate was held contrary to the law
    (:attr:`CalculationSources.rejected`)."""
    if not low_rate:
        return []
    stating = [
        sources.dates.get(source_id, "")
        for source_id in low_rate.get("citations") or []
    ]
    if not stating or not all(stating):
        return []
    return [
        source_id
        for source_id, rate in sources.rejected
        if _equal(rate, float(low_rate["amount"]))
        and sources.dates.get(source_id, "") > max(stating)
    ]


# A salary word, on folded text (« Monatslohn », « salaire mensuel »,
# « stipendio », « wages »).
_SALARY_RE = re.compile(
    r"\w*(?:lohn|gehalt|salaire|salari[oa]|stipendi|retribuzion|einkommen"
    r"|revenu)\w*|\b(?:salary|salaries|wages?)\b"
)
_SALARY_NUMBER_RE = re.compile(
    rf"(?<![\d.,'\N{{RIGHT SINGLE QUOTATION MARK}}])(?:{NUMBER_PATTERN})"
)


def salary_values(text: str) -> set[float]:
    """The salaries ``text`` writes without a currency (« Monatslohn
    5'600 », « salaire mensuel de 6'500.- », « 6'000.- Monatsgehalt »): a
    number of 100 or more at most 25 characters after a salary word, or 15
    before it."""
    folded = fold(text or "")
    words = [match.span() for match in _SALARY_RE.finditer(folded)]
    values: set[float] = set()
    for match in _SALARY_NUMBER_RE.finditer(folded):
        start, end = match.span()
        if any(
            0 <= start - word_end <= 25 or 0 <= word_start - end <= 15
            for word_start, word_end in words
        ):
            values |= {v for v in number_values(match.group(0)) if v >= 100}
    return values


def _told_money(sources: CalculationSources, currency: str) -> set[float]:
    """The sums of the question in ``currency``, with the salaries it
    writes without a currency when it names no other one."""
    figures = find_money(sources.question)
    values = {
        value
        for figure in figures
        if currency_of(figure.label) == currency
        for end in figure.values
        for value in end
    }
    if all(currency_of(figure.label) == currency for figure in figures):
        values |= salary_values(sources.question)
    return values


def _rate_ok(
    rate: dict[str, Any] | None,
    ids: list[str],
    sources: CalculationSources,
    currency: str,
    unit: str = "",
) -> bool:
    """Whether the rate is written in a cited source (a verified quote,
    point or award, a statute's text) or in the question (a salary, with
    or without its currency), in the calculation's currency. A rate per
    ``day`` may also be a cited decision's daily rate (:class:`DailyRate`:
    a total it awarded over its days, to the franc), as the brief's
    comparables give it."""
    if not rate:
        return True
    if (rate.get("currency") or currency) != currency:
        return False
    written = _told_money(sources, currency)
    for source_id in ids:
        for text in sources.rate_texts.get(source_id, []):
            written |= money_values(text) | extract_numbers(text)
    value = round(float(rate["amount"]), 2)
    if value in {round(known, 2) for known in written}:
        return True
    return unit == "day" and any(
        daily.source_id in ids
        for daily in _daily_rates(value, sources, currency)
    )


def _daily_rates(
    value: float, sources: CalculationSources, currency: str
) -> list[DailyRate]:
    """The daily rates of the decisions read equal to ``value``, to the
    franc (233.33 written 233)."""
    return [
        daily
        for daily in sources.daily_rates
        if daily.currency == currency and _equal(daily.rate, value)
    ]


def reference_rate(
    basis: str, sources: CalculationSources, currency: str
) -> tuple[float, list[str]] | None:
    """The daily rate the most decisions read give for ``basis``, and
    those decisions, in their order; ``None`` when none can be told.

    The sums awarded on the same legal basis come first (200 fr. for an
    unjustified detention is never 50 fr. for its conditions), then those
    awarded under the same article (« art. 429 CPP » for « art. 429 al. 1
    let. c CPP »); without one, the rates the decisions' verified quotes and
    points write per day, when they all give one rate. Ties go to the rate
    more decisions state per day, then to the first decision.
    """
    rates = [
        daily
        for daily in sources.daily_rates
        if daily.currency == currency and not daily.specific
    ]
    key = basis_key(basis)
    article = _article(key)
    pool = [daily for daily in rates if key and daily.basis == key] or [
        daily
        for daily in rates
        if article
        and daily.basis
        and all(
            member == article or member.startswith(f"{article} ")
            for member in basis_members(daily.basis)
        )
    ]
    if not pool:
        written = [daily for daily in rates if not daily.basis]
        if len({round(daily.rate, 2) for daily in written}) != 1:
            return None
        pool = written
    groups: dict[float, tuple[list[str], set[str], int]] = {}
    for index, daily in enumerate(pool):
        ids, stated, _ = groups.setdefault(
            round(daily.rate, 2), ([], set(), index)
        )
        if daily.source_id not in ids:
            ids.append(daily.source_id)
        if daily.stated:
            stated.add(daily.source_id)
    rate, (ids, _, _) = min(
        groups.items(),
        key=lambda item: (-len(item[1][0]), -len(item[1][1]), item[1][2]),
    )
    return rate, ids


# The awards whose days are within this factor of the client's are for a
# comparable duration: 68 to 274 days for 137.
COMPARABLE_DAYS_FACTOR = 2.0

# Legal bases whose daily rates are one rate: the moral damages for a
# deprivation of liberty after an acquittal or a discontinuance (art. 429
# al. 1 let. c CPP) and for an unlawful coercive measure (art. 431 al. 1).
# The case law read applies to both the same reference rate for a short
# detention and reduces it alike for a detention of several months; a rate
# set for the conditions of detention (art. 431 al. 1 as well) is another
# harm, which its award's context tells (:func:`specific_rate`).
SAME_RATE_BASES: tuple[frozenset[str], ...] = (
    frozenset({"CPP 429 1 c", "CPP 431", "CPP 431 1"}),
)

# Bases whose lines may also rest on the rates of others, one way only. The
# detention a convicted person served beyond the sentence (art. 431 al. 2
# CPP) is compensated from the base rate of an unjustified detention
# (AARP/167/2024 starts from CHF 200 a day), but the case law on excess
# detention does not set the moral damages of an unjustified detention: its
# rates and its reductions for a long detention never ground a line on
# art. 429 al. 1 let. c (the review of the G1 dossier of 12 December 2026).
BORROWED_RATE_BASES: dict[str, frozenset[str]] = {
    "CPP 431 2": SAME_RATE_BASES[0],
}


def _article(key: str) -> str:
    """The act and article of the first provision of ``key``."""
    members = basis_members(key)
    return " ".join(members[0].split()[:2]) if members else ""


def _shortens(member: str, base: str) -> bool:
    """Whether ``member`` is ``base`` or a less precise form of it."""
    return base == member or base.startswith(f"{member} ")


def _line_bases(key: str) -> frozenset[str]:
    """The bases whose daily rates a line on ``key`` may rest on: each of
    its provisions, the bases of its rate (:data:`SAME_RATE_BASES`) and
    those it borrows (:data:`BORROWED_RATE_BASES`), a less precise
    provision (« art. 429 CPP ») taking those of the bases it shortens."""
    bases: set[str] = set()
    for member in basis_members(key):
        bases.add(member)
        for family in SAME_RATE_BASES:
            if any(_shortens(member, base) for base in family):
                bases |= family
        for line, borrowed in BORROWED_RATE_BASES.items():
            if _shortens(member, line):
                bases |= {line, *borrowed}
    return frozenset(bases)


# A comparable decision's base rate below this share of the reference rate
# (:func:`reference_top`) is no reduction for the duration but one for its
# own claimant or case: in the G1 memos, CHF 30 to 75 a day for 120 to 270
# days (no ties to Switzerland, the standard of living abroad, prior
# convictions, the excessive detention of a convicted person, an award of
# 1987), while the case law read reduces the rate of CHF 200 for several
# months down to half of it (CHF 100). Never the low end of a range. The
# award's context alone cannot tell: the reading words it differently from
# one run to the next.
LOW_RATE_FLOOR = 0.5

# From this many days, a detention lasts « several months »: a daily rate
# set for a short one is then a ceiling (:func:`ceiling_sources`).
LONG_DURATION_DAYS = 60


def _same_rate(key: str, basis: str) -> bool:
    """Whether a daily rate awarded on ``basis`` (a key) is one for a line
    on ``key``: no stated basis, the line's basis or one of its rate
    (:func:`_line_bases`: :data:`SAME_RATE_BASES`, and
    :data:`BORROWED_RATE_BASES` for a line that borrows), or a less precise
    form of one (« art. 429 CPP »), never another basis (« art. 429 al. 1
    let. b CPP », the loss of earnings; « art. 431 al. 2 CPP », an excess
    detention, for a line on art. 429 al. 1 let. c). A line on a less
    precise basis (« art. 429 CPP », « art. 429 al. 1 CPP ») takes the
    bases of the rate whose member it shortens (« art. 429 al. 1 let. c
    CPP »). An award on several provisions is one for the line only when
    each of them is: « art. 429 al. 1 let. c et 431 al. 2 CPP » is an excess
    detention, never an unjustified one."""
    if not basis:
        return True
    if not key:
        return False
    bases = _line_bases(key)
    return all(
        any(_shortens(member, base) for base in bases)
        for member in basis_members(basis)
    )


def _reduces_for(
    key: str, source_id: str, sources: CalculationSources
) -> bool:
    """Whether a decision saying the daily rate is reduced for a long
    duration says it of a line on ``key``: the line states no basis, none
    of the decision's awards states one, or one states a basis of the
    line's rate (:func:`_same_rate`). AARP/167/2024 reduces the rate of an
    excess detention (art. 431 al. 2 CPP), which bounds no line on an
    unjustified detention."""
    if not key:
        return True
    bases = {
        daily.basis
        for daily in sources.daily_rates
        if daily.source_id == source_id and daily.basis
    }
    return not bases or any(_same_rate(key, basis) for basis in bases)


def reference_top(
    basis: str, rate: float, sources: CalculationSources, currency: str
) -> float:
    """The reference a daily line at ``rate`` is measured against: the
    highest rate the decisions read state per day on a basis of its rate
    (:func:`_same_rate`), not specific (:attr:`DailyRate.specific`), or
    ``rate`` when higher. In G1, CHF 200 a day for a short detention, even
    where the writer took CHF 150 or 160 from a longer one."""
    key = basis_key(basis)
    stated = [
        daily.rate
        for daily in sources.daily_rates
        if daily.currency == currency
        and daily.stated
        and not daily.specific
        and _same_rate(key, daily.basis)
    ]
    return max([rate, *stated])


def is_base_rate(amount: dict[str, Any]) -> bool:
    """Whether a sum the reading found is a base daily rate the court
    states it starts from: a sum per day of kind ``other`` (neither awarded
    nor claimed as such) on a basis of :data:`SAME_RATE_BASES`, whose
    context is not specific to its own case (:func:`specific_rate`: a
    day-fine, another head of damage). G1, AARP/605/2013 and ACPR/434/2014:
    « Taux journalier généralement admis par la Chambre avant adaptation
    aux circonstances », CHF 100 a day, before CHF 35 and 30 for claimants
    living abroad."""
    if amount.get("kind") != "other" or amount.get("unit") != "per_day":
        return False
    key = basis_key(str(amount.get("basis") or ""))
    return (
        bool(key)
        and any(
            _same_rate(member, key)
            for family in SAME_RATE_BASES
            for member in family
        )
        and not specific_rate(str(amount.get("context") or ""))
    )


def _comparable_awards(
    basis: str, days: float, sources: CalculationSources, currency: str
) -> dict[str, list[DailyRate]]:
    """Per decision read, the daily rates it awards for a comparable
    duration on ``basis`` (:func:`comparable_rates`), specific ones
    included, in their order."""
    if days <= 0:
        return {}
    key = basis_key(basis)
    awards: dict[str, list[DailyRate]] = {}
    for daily in sources.daily_rates:
        if (
            daily.currency == currency
            and daily.days
            and days / COMPARABLE_DAYS_FACTOR
            <= float(daily.days)
            <= days * COMPARABLE_DAYS_FACTOR
            and _same_rate(key, daily.basis)
        ):
            awards.setdefault(daily.source_id, []).append(daily)
    return awards


def comparable_rates(
    basis: str, days: float, sources: CalculationSources, currency: str
) -> dict[str, DailyRate]:
    """The base award of each decision read that awards a daily rate for a
    comparable duration on ``basis``, in their order.

    An award is comparable when its days are within
    :data:`COMPARABLE_DAYS_FACTOR` of ``days`` and its basis gives the
    line's rate (:func:`_same_rate`: the bases of :data:`SAME_RATE_BASES`
    together, a less precise one, or none). A decision counts for its
    highest comparable rate, the base rate it starts from, not one it
    reduced for its own claimant: a specific award
    (:attr:`DailyRate.specific`) never counts, nor does a total over its
    days that comes to one of the decision's specific rates, which holds
    the reduction (research 62: ACPR/434/2014 set CHF 100 a day as its base
    rate for 123 days and allowed 30, its claimant having no ties to
    Switzerland, CHF 3'690 in all); a total coming to another rate stays
    (CHF 14'000 for 140 days beside CHF 50 a day for the conditions of
    that detention is a base rate of CHF 100). A decision with no other
    rate does not count here; :func:`_base_rates` gives it the base rate it
    states, if any.
    """
    rates: dict[str, DailyRate] = {}
    for source_id, found in _comparable_awards(
        basis, days, sources, currency
    ).items():
        reduced = [
            daily.rate
            for daily in sources.daily_rates
            if daily.source_id == source_id
            and daily.currency == currency
            and daily.specific
        ]
        kept = [
            daily
            for daily in found
            if not daily.specific
            and (daily.stated or not _among(daily.rate, reduced))
        ]
        if kept:
            rates[source_id] = max(kept, key=lambda daily: daily.rate)
    return rates


def _base_rates(
    basis: str,
    days: float,
    rate: float,
    sources: CalculationSources,
    currency: str,
) -> dict[str, DailyRate]:
    """:func:`comparable_rates` without the base rates below
    :data:`LOW_RATE_FLOOR` of the reference (:func:`reference_top`).

    A decision whose comparable award is below that floor, or only specific
    to its own claimant, counts for the base rate it states it started from
    (:func:`_stated_base`), for the days of that award: G1, AARP/605/2013
    awarded CHF 35 a day for 182 days to a claimant living in Tunisia, from
    the CHF 100 a day the chamber generally admits; ACPR/434/2014 CHF 30 a
    day for 123 days, from the same CHF 100. Their award is the claimant's
    case, their base rate the forum's practice for several months.
    """
    top = reference_top(basis, rate, sources, currency)
    floor = LOW_RATE_FLOOR * top
    comparable = comparable_rates(basis, days, sources, currency)
    rates: dict[str, DailyRate] = {}
    for source_id, found in _comparable_awards(
        basis, days, sources, currency
    ).items():
        daily = comparable.get(source_id)
        if daily is not None and daily.rate + 0.5 >= floor:
            rates[source_id] = daily
            continue
        base = _stated_base(source_id, basis, top, sources, currency)
        if base is not None:
            longest = max(float(award.days or 0) for award in found)
            rates[source_id] = replace(base, days=longest)
    return rates


def _stated_base(
    source_id: str,
    basis: str,
    top: float,
    sources: CalculationSources,
    currency: str,
) -> DailyRate | None:
    """The base rate decision ``source_id`` states on a basis of the line's
    rate (:func:`_same_rate`): the highest of its base rates
    (:attr:`CalculationSources.base_rates`) and of the rates its verified
    quote and points write per day, not specific, at least
    :data:`LOW_RATE_FLOOR` of ``top`` and below it (``top`` itself is the
    rate for a short detention, never a base for several months); ``None``
    when it states none."""
    key = basis_key(basis)
    floor = LOW_RATE_FLOOR * top
    stated = [
        daily
        for daily in (*sources.base_rates, *sources.daily_rates)
        if daily.source_id == source_id
        and daily.currency == currency
        and daily.stated
        and not daily.specific
        and (daily.base or not daily.days)
        and _same_rate(key, daily.basis)
        and floor <= daily.rate + 0.5
        and daily.rate < top - 0.5
    ]
    return max(stated, key=lambda daily: daily.rate, default=None)


def comparable_low_rate(
    basis: str,
    days: float,
    rate: float,
    sources: CalculationSources,
    currency: str,
) -> tuple[float, list[str]] | None:
    """The low end of a daily line at ``rate``: the lowest base rate the
    decisions read award for a comparable duration (:func:`comparable_rates`)
    below ``rate``, and the decisions awarding it; ``None`` when there is
    none.

    A base rate below :data:`LOW_RATE_FLOOR` of the reference
    (:func:`reference_top`) is the decision's own case, not the duration's,
    and never counts (G1 research 64: CHF 61 a day for 197 days of a
    convicted person's excessive detention, beside CHF 100 a day for 263
    days). The lowest, not the median: the range spans what the courts
    awarded for a comparable duration. In G1 research 48, 49 and 53 the
    writer took CHF 160, 150 and 200 a day from three different decisions,
    while the decisions read awarded CHF 100 a day for 76 and for 180 days;
    in research 61 the only award on the basis was for 24 days, and one of
    no stated basis gave CHF 26'100 for 171 days.
    """
    lower = {
        source_id: daily.rate
        for source_id, daily in _base_rates(
            basis, days, rate, sources, currency
        ).items()
        if daily.rate < rate - 0.5
    }
    if not lower:
        return None
    low = min(lower.values())
    return low, [
        source_id for source_id, value in lower.items() if _equal(value, low)
    ]


def awarded_below(
    source_id: str,
    basis: str,
    days: float,
    value: float,
    sources: CalculationSources,
    currency: str,
) -> list[float]:
    """The daily rates decision ``source_id`` awarded for a comparable
    duration on ``basis`` (:func:`_comparable_awards`, specific ones
    included) below ``value``, highest first: when the low end of a range
    is a base rate the decision states it starts from, what it then awarded
    its own claimant. G1, research 192: AARP/605/2013 and ACPR/434/2014
    state the CHF 100 a day the chamber generally admits and awarded CHF 35
    and 30; page 1 said « la jurisprudence lue retient CHF 100 par jour »,
    which a lawyer's review read as a rate no decision awarded."""
    found = _comparable_awards(basis, days, sources, currency).get(
        source_id, []
    )
    rates: list[float] = []
    for daily in sorted(found, key=lambda daily: -daily.rate):
        if daily.rate < value - 0.5 and not _among(daily.rate, rates):
            rates.append(daily.rate)
    return rates


def low_rate_specific(
    basis: str,
    low: float,
    rate: float,
    sources: CalculationSources,
    currency: str,
) -> bool:
    """Whether a lower daily rate the writer gave is no low end of its
    line at ``rate``: below :data:`LOW_RATE_FLOOR` of the reference
    (:func:`reference_top`), or, when decisions read give it as a daily
    rate, only as one specific to their own case, a day-fine or a sum
    claimed (G1 research 62: CHF 30 a day, set for a claimant with no ties
    to Switzerland). A rate only the text of a source writes stays, as its
    checks grounded it."""
    if low + 0.5 < LOW_RATE_FLOOR * reference_top(
        basis, rate, sources, currency
    ):
        return True
    given = _daily_rates(low, sources, currency)
    return bool(given) and all(daily.specific for daily in given)


def shorter_award_rate(
    basis: str,
    days: float,
    rate: float,
    sources: CalculationSources,
    currency: str,
) -> tuple[float, list[str]] | None:
    """The rate for a daily line whose ``rate`` only a total awarded for a
    much shorter duration gives (fewer than ``days`` divided by
    :data:`COMPARABLE_DAYS_FACTOR`), above the rate the decisions read state
    per day for a short duration on its basis (for no stated days, or as
    few): the highest of those, and the decisions stating it; ``None``
    otherwise, or when that rate is below :data:`LOW_RATE_FLOOR` of
    ``rate`` (a reduced rate, not the reference). The rate falls with the
    duration: G1 research 47 took CHF 233.33 a day, CHF 5'600 for 24 days,
    for 137 days, while the decisions read state CHF 200 for a short
    detention."""
    equal = [
        daily
        for daily in _daily_rates(rate, sources, currency)
        if not daily.specific
    ]
    if not equal or any(
        daily.stated
        or not daily.days
        or float(daily.days) * COMPARABLE_DAYS_FACTOR >= days
        for daily in equal
    ):
        return None
    key = basis_key(basis)
    stated = [
        daily
        for daily in sources.daily_rates
        if daily.currency == currency
        and daily.stated
        and not daily.specific
        and daily.rate < rate - 0.5
        and _same_rate(key, daily.basis)
        and (
            not daily.days or float(daily.days) * COMPARABLE_DAYS_FACTOR < days
        )
    ]
    if not stated:
        return None
    top = max(daily.rate for daily in stated)
    if top + 0.5 < LOW_RATE_FLOOR * rate:
        return None
    return top, list(
        dict.fromkeys(d.source_id for d in stated if _equal(d.rate, top))
    )


def stating_sources(
    basis: str,
    rate: float,
    sources: CalculationSources,
    currency: str,
    cited: list[str],
) -> list[str]:
    """The decisions read that state ``rate`` per day on a basis of the
    line's rate (:func:`_same_rate`), not specific, those ``cited`` first:
    a rate only a total over its days gives is stated by none (G1 research
    47: CHF 233.33, CHF 5'600 for 24 days)."""
    key = basis_key(basis)
    stating = [
        daily.source_id
        for daily in _daily_rates(rate, sources, currency)
        if daily.stated and not daily.specific and _same_rate(key, daily.basis)
    ]
    ordered = [i for i in cited if i in stating]
    return ordered + [i for i in dict.fromkeys(stating) if i not in ordered]


def ceiling_sources(
    basis: str,
    days: float,
    rate: float,
    sources: CalculationSources,
    currency: str,
    cited: list[str],
) -> list[str]:
    """The decisions that make a daily line at ``rate`` for ``days`` a
    ceiling, at most two, those ``cited`` first; ``[]`` when it is none.

    The line is a ceiling when the detention lasts several months
    (:data:`LONG_DURATION_DAYS`), ``rate`` is the reference: a decision
    read states it per day (:func:`stating_sources`; a rate no decision
    states is no reference, and the note would name a rate its sources do
    not write) and none states a higher one (:func:`reference_top`), no
    award as long as ``days`` or longer gives it, no decision read awards a
    base rate for a comparable duration as long or longer
    (:func:`comparable_rates`; one for fewer days at the full rate does not
    bound it below, the rate falling with the duration), and a decision
    read says the rate is reduced for a long duration
    (:attr:`CalculationSources.length_reduction`) on the line's basis
    (:func:`_reduces_for`: never a reduction of the rate of an excess
    detention for an unjustified one). G1 research 65, 66 and
    68 gave CHF 27'400, 137 days at the CHF 200 of a short detention, with
    no award read for a comparable duration.
    """
    key = basis_key(basis)
    reducing = [
        source_id
        for source_id in sources.length_reduction
        if _reduces_for(key, source_id, sources)
    ]
    if days < LONG_DURATION_DAYS or not reducing:
        return []
    if reference_top(
        basis, rate, sources, currency
    ) > rate + 0.5 or not stating_sources(
        basis, rate, sources, currency, cited
    ):
        return []
    longer = [
        *(
            daily
            for daily in _daily_rates(rate, sources, currency)
            if not daily.specific
        ),
        *_base_rates(basis, days, rate, sources, currency).values(),
    ]
    if any(float(daily.days or 0) >= days for daily in longer):
        return []
    stating = [i for i in cited if i in reducing]
    stating += [i for i in reducing if i not in stating]
    return stating[:2]


# How far a quantity may be from a duration the sources give: one day (a
# span counted with or without its first day), or 0.02 month (rounding of
# 28/31 to 2.9).
QUANTITY_TOLERANCE = {"day": 1.0, "month": 0.02}

# A duration set as a bound (« ne peut excéder six mois », « bis zu sechs
# Monaten », « den Lohn für sechs Monate nicht übersteigen »), on folded
# text around the duration.
_BOUND_RE = re.compile(
    r"jusqu'?\s?a\b|\bau (?:plus|maximum)\b|\bmaximum\b|\bmaximal\w*"
    r"|\bdepass\w*|\bexced\w*|\bhochstens\b|\bbis zu\b|\bubersteig\w*"
    r"|\buberschreit\w*|\bfino a\b|\bal massimo\b|\bsuperi\w*|\bsuperar\w*"
    r"|\b(?:nicht|kein\w*)\s+(?:mehr|langer) als\b|\bpas plus de\b"
    r"|\bnon piu di\b"
    r"|\becced\w*|\bup to\b|\bat most\b|\bexceed\w*|\b(?:no|not) more than\b"
)


# A line that says its upper end is a ceiling (« Indemnité, au plus six
# mois de salaire », « höchstens sechs Monatslöhne », « max. 6 mesi »), on
# folded text.
_CEILING_RE = re.compile(
    _BOUND_RE.pattern + r"|\bmax\b|\bplafon\w*|\bobergrenze\b|\bhochst\w*"
    r"|\bmassim\w*|\btetto\b|\bceiling\b|\bcap(?:ped)?\b"
)


def _bound(
    folded: str, duration: Duration, others: Sequence[Duration] = ()
) -> bool:
    """Whether ``duration`` is written as a bound in ``folded``: a word of
    :data:`_BOUND_RE` in its clause, with none of ``others`` between them
    (« darf den Betrag nicht übersteigen, der dem Lohn des Arbeitnehmers
    für sechs Monate entspricht »)."""
    start = max(
        [
            match.end()
            for match in re.finditer(r"[.;:]\s", folded[: duration.start])
        ]
        + [other.end for other in others if other.end <= duration.start]
        + [0]
    )
    stop = min(
        [
            duration.end + match.start()
            for match in re.finditer(r"[.;:](?:\s|$)", folded[duration.end :])
        ]
        + [other.start for other in others if other.start >= duration.end]
        + [len(folded)]
    )
    return bool(
        _BOUND_RE.search(folded, start, duration.start)
        or _BOUND_RE.search(folded, duration.end, stop)
    )


def _in_unit(duration: Duration, unit: str) -> set[float]:
    if unit == "month":
        return set(duration.values) if duration.unit == "month" else set()
    if duration.unit == "week":
        return {round(value * 7, 2) for value in duration.values}
    return set(duration.values) if duration.unit == "day" else set()


# Years of service, on folded text: the noun (« Dienstjahr », « année de
# service », « anno di servizio », « year of service ») and the words for
# what follows the last tier (« nachher », « ultérieurement »).
_SERVICE_YEAR_RE = re.compile(
    r"\w*dienstjahr\w*|\b(?:ans?|annees?)\s+de\s+service\b"
    r"|\bann[io]\s+di\s+servizio\b|\byears?\s+of\s+service\b"
)
_LATER_RE = re.compile(
    r"\b(?:nachher|danach|darauf|ensuite|ulterieurement|par la suite"
    r"|in seguito|successivamente|thereafter|afterwards)\b"
)
_ORDINAL_STEMS = {
    1: ("premier", "premiere", "primo", "prima", "first"),
    2: ("deuxieme", "seconde", "secondo", "seconda", "second"),
    3: ("troisieme", "terzo", "terza", "third"),
    4: ("quatrieme", "quarto", "quarta", "fourth"),
    5: ("cinquieme", "quinto", "quinta", "fifth"),
    6: ("sixieme", "sesto", "sesta", "sixth"),
    7: ("septieme", "settimo", "settima", "seventh"),
    8: ("huitieme", "ottavo", "ottava", "eighth"),
    9: ("neuvieme", "nono", "nona", "ninth"),
    10: ("dixieme", "decimo", "decima", "tenth"),
    11: ("onzieme", "undicesimo", "undicesima", "eleventh"),
    12: ("douzieme", "dodicesimo", "dodicesima", "twelfth"),
}
_GERMAN_ORDINALS = {
    1: "erst",
    2: "zweit",
    3: "dritt",
    4: "viert",
    5: "funft",
    6: "sechst",
    7: "siebt|siebent",
    8: "acht",
    9: "neunt",
    10: "zehnt",
    11: "elft",
    12: "zwolft",
}
_ORDINAL_VALUES = {
    word: value for value, words in _ORDINAL_STEMS.items() for word in words
}
_ORDINAL_RE = re.compile(
    r"\b(?:(?P<word>"
    + "|".join(sorted(_ORDINAL_VALUES, key=len, reverse=True))
    + r")\b|(?P<de>"
    + "|".join(_GERMAN_ORDINALS.values())
    + r")e[mnrs]?\b|(?P<n>\d{1,2})(?:\.|e|er|re|eme|st|nd|rd|th)(?=\s))"
)
_GERMAN_STEMS = {
    stem: value
    for value, stems in _GERMAN_ORDINALS.items()
    for stem in stems.split("|")
}
# « ab sechstem Dienstjahr », « à partir de la sixième année », « dal
# sesto anno »: from that year on.
_FROM_RE = re.compile(
    r"(?:\bab|\ba partir d[eu]|\bdes|\bdal|\bdall|\bfrom|\bafter)"
    r"\s*(?:la\s+|l'|the\s+|dem\s+)?$"
)
# A number of years of service in the question: « 8 Dienstjahre », « huit
# ans de service », « seit 8 Jahren angestellt », « employée depuis 8 ans ».
_YEARS_OF_SERVICE_RE = re.compile(
    r"\b(?P<n>\d{1,2}|[a-z]+)\s+(?:volle\s+|complete?s?\s+)?"
    r"(?:dienstjahr\w*|(?:ans?|annees?)\s+de\s+service"
    r"|anni\s+di\s+servizio|years?\s+of\s+service)"
    r"|\b(?:seit|depuis|da|for)\s+(?P<m>\d{1,2}|[a-z]+)\s+"
    r"(?:jahren|ans|annees|anni|years)\b"
)
_EMPLOYMENT_RE = re.compile(
    r"angestellt|beschaftigt|tatig|arbeit|anstellung|employ|travail|engag"
    r"|lavor|impieg|assunt|\bwork"
)

Tier = tuple[float, float]


def _ordinal(match: re.Match[str]) -> int:
    if match.group("word"):
        return _ORDINAL_VALUES[match.group("word")]
    if match.group("de"):
        return _GERMAN_STEMS[match.group("de")]
    return int(match.group("n"))


def _tiers(folded: str, start: int, end: int) -> list[Tier]:
    """The years of service each tier of ``folded[start:end]`` covers, in
    order: « im zweiten bis und mit dem neunten Dienstjahr » is (2, 9),
    « ab sechstem Dienstjahr » (6, ∞), « nachher » the years after the
    tier before."""
    tiers: list[Tier] = []
    anchors = sorted(
        [
            *_SERVICE_YEAR_RE.finditer(folded, start, end),
            *_LATER_RE.finditer(folded, start, end),
        ],
        key=lambda match: match.start(),
    )
    previous = start
    for anchor in anchors:
        if _LATER_RE.fullmatch(anchor.group(0)):
            if tiers:
                tiers.append((tiers[-1][1] + 1, float("inf")))
            previous = anchor.end()
            continue
        ordinals = list(_ORDINAL_RE.finditer(folded, previous, anchor.start()))
        previous = anchor.end()
        if not ordinals:
            continue
        values = [float(_ordinal(match)) for match in ordinals]
        if len(values) > 1:
            tiers.append((min(values), max(values)))
        elif _FROM_RE.search(folded, start, ordinals[0].start()):
            tiers.append((values[0], float("inf")))
        else:
            tiers.append((values[0], values[0]))
    return tiers


def service_years(question: str) -> set[float]:
    """The year of service the question puts the client in: « im ersten
    Dienstjahr » is 1; « 8 Dienstjahre », « depuis 8 ans » (employed) 8
    or 9, the year completed or the one begun."""
    folded = fold(question or "")
    years: set[float] = set()
    for anchor in _SERVICE_YEAR_RE.finditer(folded):
        ordinal = None
        for ordinal in _ORDINAL_RE.finditer(
            folded, max(0, anchor.start() - 25), anchor.start()
        ):
            pass
        if ordinal is not None:
            years.add(float(_ordinal(ordinal)))
    for match in _YEARS_OF_SERVICE_RE.finditer(folded):
        if match.group("m") and not _EMPLOYMENT_RE.search(
            folded, max(0, match.start() - 40), match.end() + 40
        ):
            continue
        word = match.group("n") or match.group("m")
        values = {float(word)} if word.isdigit() else number_word_values(word)
        for value in values:
            years |= {value, value + 1}
    return years


def _statute_durations(
    text: str, unit: str, years: set[float]
) -> tuple[set[float], set[float]]:
    """The durations in ``unit`` a statute's ``text`` sets, and its bounds.

    A duration counts only when the provision sets one (all its durations
    in ``unit`` are the same), or when its tiers (« ein Monat im ersten
    Dienstjahr, zwei Monate im zweiten bis neunten ») are paired with its
    durations one for one and one tier covers every year of service the
    question allows (``years``)."""
    folded = fold(text)
    bounds: set[float] = set()
    durations = []
    written = find_durations(text)
    for duration in written:
        if _bound(folded, duration, written):
            bounds |= _in_unit(duration, unit)
        elif duration.unit != "year":
            durations.append(duration)
    values = {value for d in durations for value in _in_unit(d, unit)}
    if len(values) <= 1:
        return values, bounds
    fixed: set[float] = set()
    cuts = [0, *(m.end() for m in re.finditer(r"[;\n]|\.\s", folded))]
    for start, end in zip(cuts, [*cuts[1:], len(folded)]):
        inside = [d for d in durations if start <= d.start < end]
        tiers = _tiers(folded, start, end)
        if not tiers or len(tiers) != len(inside) or not years:
            continue
        for (low, high), duration in zip(tiers, inside):
            if all(low <= year <= high for year in years):
                fixed |= _in_unit(duration, unit)
    return fixed, bounds


def _source_durations(
    unit: str, ids: list[str], sources: CalculationSources
) -> tuple[set[float], set[float]]:
    """The durations in ``unit`` the statutes among ``ids`` write: those
    they set for the client (:func:`_statute_durations`), and their
    maximums (« darf den Lohn für sechs Monate nicht übersteigen »). A
    decision's durations are another person's: none counts."""
    fixed: set[float] = set()
    ceilings: set[float] = set()
    years = service_years(sources.question)
    for source_id in ids:
        if not source_id.startswith("L"):
            continue
        for text in sources.rate_texts.get(source_id, []):
            found, bounds = _statute_durations(text, unit, years)
            fixed |= found
            ceilings |= bounds
    return fixed, ceilings


def _quantities(
    unit: str,
    ids: list[str],
    sources: CalculationSources,
    *,
    end: str = "",
) -> set[float]:
    """The days or months a quantity of a line citing ``ids`` may be.

    Only durations count, never a bare number (a year, a salary, the day
    of a date). A quantity is a duration of the question (for days, also a
    span between two of its dates; for months, also plus the rest of the
    month a date leaves: 2 months + 28/31 of March), or a duration a
    statute the line cites sets for the client (« Kündigungsfrist von zwei
    Monaten », the tier of art. 335c OR the question's years of service
    fall in). Each end of a range is grounded the same way; the lower end
    (``end="low"``) may also be 0, and the upper end of a line that says it
    is a ceiling (``end="ceiling"``) a maximum a statute the line cites
    writes (« darf den Lohn für sechs Monate nicht übersteigen »). A
    decision's durations (the 274 days its appellant spent in detention)
    are another person's: never the client's, nor an end of the client's
    range.
    """
    told = sources.question
    fixed, ceilings = _source_durations(unit, ids, sources)
    if unit == "month":
        months = durations_in_months(told) | fixed
        fractions = month_fractions(told)
        singles = (
            months
            | fractions
            | {round(m + f, 4) for m in months for f in fractions}
        )
    else:
        singles = durations_in_days(told) | date_day_spans(told) | fixed
    if end == "low":
        return singles | {0.0}
    if end == "ceiling":
        return singles | ceilings
    return singles


def _quantity_ok(
    value: float | None,
    unit: str,
    ids: list[str],
    sources: CalculationSources,
    *,
    end: str = "",
) -> bool:
    if value is None:
        return True
    tolerance = QUANTITY_TOLERANCE.get(unit, QUANTITY_TOLERANCE["day"])
    return any(
        abs(float(value) - known) <= tolerance
        for known in _quantities(unit, ids, sources, end=end)
    )


# A word naming the base a multiple counts in (« mois de salaire »,
# « Monatslöhne », « mesi di pigione », « months' rent »), on folded text:
# a salary or income word, or a rent.
_BASE_WORD_RE = re.compile(
    _SALARY_RE.pattern
    + r"|\bloyers?\b|\bmiet\w*|\w*mietzins\w*|\bpigion\w*|\bcanon[ei]\b"
    r"|\brents?\b"
)
# How far after a duration its base is written (« trois mois de salaire
# brut »), within its clause.
BASE_WORD_REACH = 30


def base_multiples(text: str) -> set[tuple[str, float]]:
    """The multiples of a base ``text`` states, as ``(unit, value)``: a
    duration in days or months whose unit or the words just after it, in
    its clause, name a salary, an income or a rent (« trois mois de
    salaire », « sechs Monatslöhne », « due mensilità », « 30 jours de
    salaire »). A duration alone (« un délai de trois mois ») is none."""
    folded = fold(text or "")
    found: set[tuple[str, float]] = set()
    for duration in find_durations(text or ""):
        if duration.unit not in ("day", "month"):
            continue
        after = re.split(
            r"[.;:](?:\s|$)",
            folded[duration.end : duration.end + BASE_WORD_REACH],
        )[0]
        if _BASE_WORD_RE.search(folded[duration.start : duration.end]) or (
            _BASE_WORD_RE.search(after)
        ):
            found |= {(duration.unit, value) for value in duration.values}
    return found


def _decision_multiples(
    unit: str, ids: list[str], sources: CalculationSources
) -> set[float]:
    """The multiples in ``unit`` the decisions among ``ids`` give."""
    return {
        value
        for source_id in ids
        if not source_id.startswith("L")
        for found_unit, value in sources.multiples.get(source_id, ())
        if found_unit == unit
    }


def _check_multiples(
    component: dict[str, Any],
    sources: CalculationSources,
    language: str,
    warn: Callable[..., None] | None,
) -> str:
    """Check a line counted in a base the question does not give (``base``
    named, no ``rate``: « 2 à 4 mois de salaire »), in place.

    The line has no sum: ``low`` and ``high`` are ``None``. Its multiples
    (``quantity``, ``quantity_high``) are grounded on the line's own
    citations, like a quantity: a duration of the question or one a cited
    statute sets for the client (:func:`_quantities`), or a multiple a
    cited decision awarded or states (:attr:`CalculationSources.multiples`);
    the lower end of a range may be 0, its upper end a maximum a cited
    statute writes. An upper end above every such maximum is lowered to the
    highest (``warn.calculation_multiple_capped``): a line never exceeds
    what its own article allows in any case. Not to the lowest: an article
    often caps a special case lower than the rule (art. 336a CO: six months'
    salary, two for one ground of dismissal, research 222), and which case
    the client's is, the engine cannot tell. A line giving only its maximum
    runs from 0. A multiple no source gives is dropped, both ends, and the
    reason says so; otherwise the reason is the missing base.
    """
    base = str(component["base"])
    component.update(low=None, high=None, low_rate=None)
    component.pop("ceiling", None)
    quantity = component.get("quantity")
    high = component.get("quantity_high")
    if quantity is None and high is None:
        return t("calculation.missing_base", language, base=base)
    if quantity is None:
        quantity = 0
    ids = list(component.get("citations", []))
    unit = component.get("unit", "day")
    tolerance = QUANTITY_TOLERANCE.get(unit, QUANTITY_TOLERANCE["day"])
    low_end, high_end = sorted(
        (float(quantity), float(quantity if high is None else high))
    )
    _, caps = _source_durations(unit, ids, sources)
    if caps and high_end > max(caps) + tolerance:
        cap = max(caps)
        if low_end >= cap - tolerance:
            # The whole range is above the law's maximum: nothing to keep.
            component.update(quantity=None, quantity_high=None)
            return t("calculation.no_multiple", language)
        capped = high_end = cap
    else:
        capped = None
    ranged = high is not None and high_end - low_end > tolerance
    known = _quantities(unit, ids, sources) | _decision_multiples(
        unit, ids, sources
    )

    def grounded(value: float, extra: set[float]) -> bool:
        return any(abs(value - k) <= tolerance for k in known | extra)

    if ranged:
        ok = grounded(low_end, {0.0}) and grounded(high_end, caps)
    else:
        ok = grounded(high_end, set())
    if not ok:
        component.update(quantity=None, quantity_high=None)
        return t("calculation.no_multiple", language)
    if capped is not None and warn:
        warn(
            "warn.calculation_multiple_capped",
            base=base,
            cap=format_number(capped),
            unit=t(f"calculation.unit.{unit}", language),
        )
    component["quantity"] = _number(low_end if ranged else high_end)
    component["quantity_high"] = _number(high_end) if ranged else None
    return t("calculation.missing_base", language, base=base)


def check_component(
    component: dict[str, Any],
    calculation_ids: list[str],
    sources: CalculationSources,
    language: str,
    currency: str = "CHF",
    warn: Callable[..., None] | None = None,
) -> str:
    """Check and recompute one line of the calculation, in place.

    The rate may rest on the rate's own citations, else the line's and the
    calculation's; the quantity only on what the line itself cites. A rate
    its own citations do not write, but another source the line or the
    calculation cites does (« 200 fr. par jour » cited to a judgment that
    quashed such an award, written in the ATF read beside it), is cited to
    those sources instead, as is a daily rate only a decision read but not
    cited awards. A lower rate no cited source writes (one the model worked
    out from another case's total) is left out: the line keeps its rate
    alone. A daily rate no decision read gives (research 47: 233.33 fr.
    worked out from nothing written) is replaced by :func:`reference_rate`,
    with its decisions, and only without one is the line undetermined. A
    lower rate is always below the line's rate: one above it is left out.
    Each end of a range is grounded like a single quantity,
    its lower end may be 0, and its upper end a statute's maximum when the
    line's label or basis says it is a ceiling (« au plus », « höchstens »,
    « max. »); a range whose two ends are the same is thus a single
    quantity. A line giving only its upper end (``quantity`` null,
    ``quantity_high`` set) is a ceiling: its quantity becomes 0. A line
    counted in a base the question does not give (``base`` named, no
    ``rate``) is checked by :func:`_check_multiples` and is never
    determined. Returns the reason it is not determined, or ``""``;
    ``warn`` is told of each rate cited anew or left out.
    """
    if component.get("base") and not component.get("rate"):
        return _check_multiples(component, sources, language, warn)
    component["base"] = ""
    component.pop("ceiling", None)
    rate = component.get("rate")
    quantity = component.get("quantity")
    # A line giving only its maximum (« höchstens sechs Monatslöhne »:
    # ``quantity`` null, ``quantity_high`` 6) runs from 0: rep36/G2 lost
    # CHF 33'600 to « höchstens [Betrag zu beziffern] ».
    ceiling_only = (
        quantity is None and component.get("quantity_high") is not None
    )
    if ceiling_only:
        quantity = component["quantity"] = 0
    if not rate or quantity is None:
        component.update(low=None, high=None)
        return t("calculation.incomplete", language)
    ids = list(component.get("citations", []))
    rate_ids = list(dict.fromkeys([*ids, *calculation_ids]))
    unit = component.get("unit", "day")
    for key in ("rate", "low_rate"):
        given = component.get(key)
        if not given:
            continue
        own = list(given.get("citations") or [])
        if _rate_ok(given, own or rate_ids, sources, currency, unit):
            continue
        stating = [
            source_id
            for source_id in rate_ids
            if source_id not in own
            and _rate_ok(given, [source_id], sources, currency, unit)
        ]
        if not stating and unit == "day":
            # A decision read but not cited for it awards that rate.
            stating = list(
                dict.fromkeys(
                    daily.source_id
                    for daily in _daily_rates(
                        float(given["amount"]), sources, currency
                    )
                )
            )
        figure = f"{currency} {format_number(float(given['amount']))}"
        if stating:
            given["citations"] = stating
            if warn:
                warn(
                    "warn.calculation_rate_recited",
                    rate=figure,
                    sources=", ".join(f"[{i}]" for i in stating),
                )
            continue
        if key == "low_rate":
            component["low_rate"] = None
            if warn:
                warn("warn.calculation_low_rate_dropped", rate=figure)
            continue
        reference = (
            reference_rate(
                str(component.get("basis") or ""), sources, currency
            )
            if unit == "day"
            else None
        )
        if reference is None:
            component.update(low=None, high=None)
            return t("calculation.no_rate", language)
        value, stating = reference
        given.update(
            amount=_number(value), currency=currency, citations=stating
        )
        component["citations"] = list(dict.fromkeys([*ids, *stating]))
        if warn:
            warn(
                "warn.calculation_rate_replaced",
                rate=figure,
                reference=f"{currency} {format_number(value)}",
                sources=", ".join(f"[{i}]" for i in stating),
            )
    high_quantity = component.get("quantity_high")
    shorter = (
        shorter_award_rate(
            str(component.get("basis") or ""),
            float(quantity),
            float(rate["amount"]),
            sources,
            currency,
        )
        if unit == "day" and high_quantity is None
        else None
    )
    if shorter is not None:
        value, stating = shorter
        figure = f"{currency} {format_number(float(rate['amount']))}"
        rate.update(
            amount=_number(value), currency=currency, citations=stating
        )
        component["citations"] = list(dict.fromkeys([*ids, *stating]))
        if warn:
            warn(
                "warn.calculation_rate_shorter",
                rate=figure,
                reference=f"{currency} {format_number(value)}",
                sources=", ".join(f"[{i}]" for i in stating),
            )
    low_rate = component.get("low_rate")
    if (
        unit == "day"
        and low_rate is not None
        and low_rate_specific(
            str(component.get("basis") or ""),
            float(low_rate["amount"]),
            float(rate["amount"]),
            sources,
            currency,
        )
    ):
        # A rate set for another claimant's own case is no low end: the
        # line gets the comparable range instead, or stays one figure.
        component["low_rate"] = None
        if warn:
            warn(
                "warn.calculation_low_rate_specific",
                rate=f"{currency} {format_number(float(low_rate['amount']))}",
            )
        low_rate = None
    if (
        low_rate is not None
        and float(low_rate["amount"]) > float(rate["amount"]) + 0.5
    ):
        # A lower rate above the line's rate is no low end (CHF 250 for a
        # line at 200, once a rate only a much shorter award gives made way
        # for the one stated for a short duration): the line keeps its
        # rate.
        component["low_rate"] = None
        if warn:
            warn(
                "warn.calculation_low_rate_above",
                rate=f"{currency} {format_number(float(low_rate['amount']))}",
                reference=f"{currency} {format_number(float(rate['amount']))}",
            )
        low_rate = None
    if high_quantity is None:
        grounded = _quantity_ok(quantity, unit, ids, sources)
    else:
        # Both ends are the client's: 274 to 274 days is one quantity.
        low_end, high_end = sorted((float(quantity), float(high_quantity)))
        said = " ".join(
            str(component.get(key) or "") for key in ("label", "basis")
        )
        top = (
            "ceiling"
            if ceiling_only or _CEILING_RE.search(fold(said))
            else "high"
        )
        grounded = _quantity_ok(
            low_end, unit, ids, sources, end="low"
        ) and _quantity_ok(high_end, unit, ids, sources, end=top)
    if not grounded:
        component.update(low=None, high=None)
        return t("calculation.no_days", language)
    if unit == "day" and low_rate is None and high_quantity is None:
        low_rate = _comparable_range(component, sources, currency, warn)
        if low_rate is None:
            basis = str(component.get("basis") or "")
            cited = list(
                dict.fromkeys([*(rate.get("citations") or []), *rate_ids])
            )
            ceiling = ceiling_sources(
                basis,
                float(quantity),
                float(rate["amount"]),
                sources,
                currency,
                cited,
            )
            if ceiling:
                # The note names the rate: it cites a decision stating it,
                # before those reducing it when none of them does.
                stating = stating_sources(
                    basis, float(rate["amount"]), sources, currency, cited
                )
                if not set(stating) & set(ceiling):
                    ceiling = [*stating[:2], *ceiling]
                component["ceiling"] = ceiling
    elif unit == "day" and low_rate is not None and high_quantity is None:
        # The writer's lower rate is no lower than what the decisions read
        # award for a comparable duration: G1, candidate J, run 3 took CHF
        # 150 a day while 6B_909/2015, read, awards CHF 100 for 180 days.
        low_rate = (
            _comparable_range(
                component,
                sources,
                currency,
                warn,
                below=float(low_rate["amount"]),
            )
            or low_rate
        )
    if low_rate is not None and unit == "day":
        reserved = _reservation(low_rate, sources)
        if reserved:
            low_rate["reserved"] = reserved
    low_value = float(quantity) * float((low_rate or rate)["amount"])
    high_value = float(high_quantity or quantity) * float(rate["amount"])
    component["low"] = _number(min(low_value, high_value))
    component["high"] = _number(max(low_value, high_value))
    return ""


def _comparable_range(
    component: dict[str, Any],
    sources: CalculationSources,
    currency: str,
    warn: Callable[..., None] | None,
    below: float | None = None,
) -> dict[str, Any] | None:
    """The lower rate of a daily line: the lowest base rate the decisions
    read award for a comparable duration below the line's
    (:func:`comparable_low_rate`); set as the line's ``low_rate``, with its
    decisions, and ``warn`` is told. ``below`` is the lower rate the writer
    gave, if any: only a lower one replaces it, the range spanning what the
    courts awarded for a comparable duration whatever rate the writer
    took."""
    rate = component["rate"]
    found = comparable_low_rate(
        str(component.get("basis") or ""),
        float(component["quantity"]),
        float(rate["amount"]),
        sources,
        currency,
    )
    if found is None:
        return None
    value, ids = found
    if below is not None and value >= below - 0.5:
        return None
    low_rate: dict[str, Any] = {
        "amount": _number(value),
        "currency": currency,
        "citations": ids,
    }
    awarded = [
        {"amount": _number(rate_value), "citations": [source_id]}
        for source_id in ids
        for rate_value in awarded_below(
            source_id,
            str(component.get("basis") or ""),
            float(component["quantity"]),
            value,
            sources,
            currency,
        )
    ]
    if awarded and all(
        any(item["citations"] == [source_id] for item in awarded)
        for source_id in ids
    ):
        low_rate["awarded"] = awarded
    component["low_rate"] = low_rate
    component["citations"] = list(
        dict.fromkeys([*component.get("citations", []), *ids])
    )
    if warn and below is not None:
        warn(
            "warn.calculation_range_lowered",
            given=f"{currency} {format_number(below)}",
            low=f"{currency} {format_number(value)}",
            sources=", ".join(f"[{i}]" for i in ids),
        )
    elif warn and "awarded" in low_rate:
        warn(
            "warn.calculation_range_base",
            rate=f"{currency} {format_number(float(rate['amount']))}",
            low=f"{currency} {format_number(value)}",
            sources=", ".join(f"[{i}]" for i in ids),
            awarded=_awarded_text(low_rate, currency),
        )
    elif warn:
        warn(
            "warn.calculation_range_comparable",
            rate=f"{currency} {format_number(float(rate['amount']))}",
            low=f"{currency} {format_number(value)}",
            sources=", ".join(f"[{i}]" for i in ids),
        )
    return low_rate


Pair = tuple[float, float]


def _pair(low: object, high: object) -> Pair | None:
    """``(low, high)`` of two figures the model wrote, either may be
    missing."""
    values = [
        float(value)
        for value in (low, high)
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    ]
    if not values:
        return None
    return min(values), max(values)


def _products(component: dict[str, Any]) -> Pair | None:
    """What the line's own quantities and rates make, before any check."""
    rate = component.get("rate")
    quantity = component.get("quantity")
    if not rate or quantity is None:
        return None
    high_quantity = component.get("quantity_high")
    low = float(quantity) * float(
        (component.get("low_rate") or rate)["amount"]
    )
    high = float(high_quantity or quantity) * float(rate["amount"])
    return min(low, high), max(low, high)


@dataclass(frozen=True, slots=True)
class _Stated:
    """The figures the model wrote, before any check: its totals, each
    line's figures and products, its rates."""

    totals: Pair | None
    lines: list[Pair | None]
    products: list[Pair | None]
    rates: frozenset[float]


def _stated(calculation: dict[str, Any]) -> _Stated:
    components = calculation.get("components", [])
    return _Stated(
        totals=_pair(calculation.get("low"), calculation.get("high")),
        lines=[_pair(c.get("low"), c.get("high")) for c in components],
        products=[_products(c) for c in components],
        rates=frozenset(
            float(rate["amount"])
            for c in components
            for rate in (c.get("rate"), c.get("low_rate"))
            if rate
        ),
    )


def _equal(a: float, b: float) -> bool:
    return abs(a - b) <= 0.5


def _among(value: float, values: Iterable[float]) -> bool:
    return any(_equal(value, known) for known in values)


# Approximation words written before a figure (« environ CHF 27'000 »).
# A threshold (« plus de », « über », « mehr als », « oltre », « over »)
# is no approximation: « Streitwert über CHF 30'000 » states a bound.
_APPROX_RE = re.compile(
    r"\b(?:environ|env\."
    r"|approximativement|quelque|pr[eè]s\s+de"
    r"|rund|ungef[äa]hr|etwa|circa|ca\.|zirka|knapp"
    r"|approssimativamente|quasi|about|approximately|approx\."
    r"|around|roughly|some)\s*$",
    re.IGNORECASE,
)
# The « .-- » after a sum (« Fr. 27'400.-- »).
_DASH_AFTER_RE = re.compile(r"\.[-\N{EN DASH}\N{EM DASH}]{1,2}")


def _rounds(value: float, targets: Iterable[float]) -> bool:
    """Whether ``value`` is a round figure (a multiple of 100, 500, 1'000,
    5'000…) that rounds one of ``targets`` to its last non-zero place."""
    step = 0.0
    unit = 100.0
    while unit <= value:
        for size in (unit, 5 * unit):
            if value % size == 0:
                step = size
        unit *= 10
    return step > 0 and any(
        abs(value - target) <= step / 2 for target in targets
    )


def _figure_span(text: str, figure: Figure) -> tuple[int, int, bool]:
    """Where ``figure`` stands in ``text`` (a range from its opening word,
    the approximation word before it and a « .-- » after it included), and
    whether it has an approximation word."""
    start = figure.start + text[figure.start : figure.end].find(figure.label)
    end = start + len(figure.label)
    start = min(start, range_opening(text, figure))
    dash = _DASH_AFTER_RE.match(text, end)
    if dash:
        end = dash.end()
    approx = _APPROX_RE.search(text, 0, start)
    if not approx:
        return start, end, False
    # « d'environ CHF 27'000 »: the elided word stays.
    elided = text[approx.start() - 1 : approx.start()] in (
        "'",
        "\N{RIGHT SINGLE QUOTATION MARK}",
    )
    return (start if elided else approx.start()), end, True


def _rewrite_figures(
    text: str,
    choose: Callable[[float, bool], str | None],
    currency: str = "CHF",
    keep: Callable[[Figure], bool] | None = None,
) -> tuple[str, bool]:
    """``text`` with each sum of money in ``currency`` for which ``choose(
    value, approximate)`` returns a text replaced by it, unless ``keep(
    figure)``: a range as a whole, with the approximation word before it
    and a « .-- » after it. A sum in another currency is never replaced."""
    edits: list[tuple[int, int, str]] = []
    for figure in money_ranges(text):
        if currency_of(figure.label) != currency:
            continue
        start, end, approximate = _figure_span(text, figure)
        replacement = next(
            (
                new
                for end_values in figure.values
                for value in sorted(end_values)
                if (new := choose(value, approximate)) is not None
            ),
            None,
        )
        if replacement is None or (keep is not None and keep(figure)):
            continue
        edits.append((start, end, replacement))
    if not edits:
        return text, False
    return apply_edits(text, edits), True


@dataclass(frozen=True, slots=True)
class _Text:
    """A text of the memo the calculation's figures may stand in, with the
    citations of the item it belongs to."""

    get: Callable[[], str]
    put: Callable[[str], None]
    citations: tuple[str, ...] = ()


def _entry(
    container: dict[str, Any], key: str, citations: object = ()
) -> _Text:
    def get() -> str:
        value = container.get(key)
        return value if isinstance(value, str) else ""

    def put(value: str) -> None:
        container[key] = value

    ids = tuple(citations) if isinstance(citations, (list, tuple)) else ()
    return _Text(get, put, ids)


def _listed(items: list[Any], index: int) -> _Text:
    def get() -> str:
        value = items[index]
        return value if isinstance(value, str) else ""

    def put(value: str) -> None:
        items[index] = value

    return _Text(get, put)


def _listed_all(items: object) -> Iterable[_Text]:
    if isinstance(items, list):
        for index in range(len(items)):
            yield _listed(items, index)


def _memo_fields(memo: dict[str, Any]) -> Iterable[_Text]:
    """What the memo states besides the short answer and ``amounts``: the
    scenarios, the reasons of the chances and the confidence, the next
    action and its deadline, each next step's action, deadline, trigger
    and authority, the risks, the conclusions, each issue's analysis and
    conclusion, the arguments, the court preparation, what remains to
    complete and the draft's outline."""
    assessment = memo.get("assessment") or {}
    for scenario in assessment.get("scenarios") or []:
        ids = scenario.get("citations") or ()
        yield _entry(scenario, "outcome", ids)
        yield _entry(scenario, "amount_range", ids)
    for key in ("chances", "confidence"):
        if isinstance(assessment.get(key), dict):
            yield _entry(assessment[key], "reason")
    action = assessment.get("next_action")
    if isinstance(action, dict):
        for key in ("action", "deadline"):
            yield _entry(action, key, action.get("citations") or ())
    for step in memo.get("next_steps") or []:
        for key in STEP_FIELDS:
            yield _entry(step, key, step.get("citations") or ())
    yield from _listed_all(memo.get("risks"))
    yield from _listed_all(memo.get("conclusions"))
    for issue in memo.get("issues") or []:
        if isinstance(issue, dict):
            for key in ("analysis", "conclusion"):
                yield _entry(issue, key, issue.get("citations") or ())
    for side in (memo.get("arguments") or {}).values():
        for argument in side if isinstance(side, list) else []:
            if isinstance(argument, dict):
                yield _entry(argument, "text", argument.get("citations") or ())
    preparation = memo.get("court_preparation") or {}
    for items in preparation.values() if isinstance(preparation, dict) else ():
        yield from _listed_all(items)
    for theme in memo.get("to_complete") or []:
        if isinstance(theme, dict):
            yield from _listed_all(theme.get("questions"))
            yield from _listed_all(theme.get("documents"))
    draft = memo.get("draft")
    if isinstance(draft, dict):
        yield from _listed_all(draft.get("outline"))


# A sum the client or a party claims is never the calculation's figure.
_AMOUNT_KINDS_KEPT = ("claimed", "costs", "other")


def _amount_fields(memo: dict[str, Any]) -> Iterable[_Text]:
    """``amounts.summary`` and the value of each of ``amounts.items``,
    but an item claimed, of costs or of another kind (its label decides)."""
    amounts = memo.get("amounts") or {}
    yield _entry(amounts, "summary")
    for item in amounts.get("items") or []:
        if not isinstance(item, dict):
            continue
        label = item.get("label")
        kind = amount_kind("", label if isinstance(label, str) else "")
        if kind not in _AMOUNT_KINDS_KEPT:
            yield _entry(item, "value", item.get("citations") or ())


# A finite verb of claiming, on folded text: « la cliente réclame CHF
# 30'000 » is her claim, whatever the calculation finds. The infinitive of
# an action (« Réclamer CHF 27'400 », « … geltend zu machen ») and the
# noun (« une demande en paiement », « la demande est fondée ») are the
# memo's own figure.
_CLAIM_RE = re.compile(
    r"\b(?:reclam(?:e|es|ent|ait|aient|ee|ees)"
    r"|(?<!\bune )(?<!\bla )(?<!\bsa )(?<!\bles )(?<!\bdes )(?<!\bses )"
    r"(?<!\bcette )(?<!\bvotre )(?<!\bnotre )(?<!\bleur )(?<!\bde )"
    r"(?<!\bd')(?<!\bl')(?<!\ben )(?<!\bnouvelle )demandes?"
    r"|demand(?:ent|ait|aient)|conclu(?:t|ent|ait)|pretend(?:ent)?"
    r"|verlangt|fordert|beantragt|geltend(?!\s+(?:zu\s+)?machen)"
    r"|chied(?:e|ono|eva)|rivendica(?:no|va|to)?|claimed|seeks|sought"
    r"|demanded|(?<!\bthe )(?<!\bher )(?<!\bhis )(?<!\btheir )(?<!\bits )"
    r"(?:claims|demands))\b"
)


# A claim written in the passive (« peut être réclamée », « können …
# verlangt werden », « si chiede », « can be claimed ») or as a participle
# (« le montant réclamé ») has no claimant: it is the client's claim only
# when the clause names the client.
_FR_PERFECT_RE = re.compile(
    r"\b(?:a|ont|avait|avaient|aura|auront|aurait|auraient|ayant|avons"
    r"|avez|ai)\s+(?:\w+\s+){0,2}$"
)
_DE_PASSIVE_RE = re.compile(r"\b(?:werden|wird|wurden?|worden)\b")
_EN_PASSIVE_RE = re.compile(
    r"\b(?:be|is|are|was|were|been|being)\s+(?:\w+\s+)?$"
)
# The client named: « la cliente », « votre mandante », « Ihrem Klienten »,
# « al cliente », « your client ».
CLIENT_RE = re.compile(
    r"(?i:\b(?:vous|votre|vos|client\w*|mandant\w*|klient\w*|assistit[oaie]"
    r"|your|you)\b)|\b(?:Ihnen|Ihrem|Ihrer|Ihren|Ihres|Ihre|Ihr)\b"
)


def _passive_claim(clause: str, match: re.Match[str]) -> bool:
    """Whether the claim verb ``match`` (on the folded ``clause``) is a
    passive or a participle, which names no claimant."""
    word = clause[match.start() : match.end()].lower()
    before = clause[: match.start()].lower()
    if word.startswith(("réclam", "demand")):
        return word.endswith(("é", "ée", "és", "ées")) and not (
            _FR_PERFECT_RE.search(before)
        )
    if word in ("verlangt", "fordert", "beantragt"):
        return bool(_DE_PASSIVE_RE.search(clause.lower()))
    if word.startswith("chied"):
        return before.rstrip().endswith(" si") or before.strip() == "si"
    if word in ("claimed", "sought", "demanded"):
        return bool(_EN_PASSIVE_RE.search(before))
    return False


def _claims(clause: str) -> bool:
    """Whether ``clause`` states a claim: a finite verb of claiming
    (:data:`_CLAIM_RE`), a passive one only when the clause names the
    client."""
    return any(
        not _passive_claim(clause, match) or CLIENT_RE.search(clause)
        for match in _CLAIM_RE.finditer(fold(clause))
    )


# A past award told of a case (« la Chambre a alloué CHF 14'000 », « das
# Obergericht hat … zugesprochen », « il Pretore ha accordato », « the
# court awarded »), on the lower-cased text (« a » is not « à »): a fact
# of that case, not the client's figure, unless the client is its subject.
_PAST_AWARD_RE = re.compile(
    r"\b(?:a|ont|avait|avaient|eut|eurent)\s+(?:été\s+)?"
    r"(?:[\w'\N{RIGHT SINGLE QUOTATION MARK}]+\s+){0,2}?"
    r"(?:allou|accord|octroy|attribu|reconnu|fix|arrêt)\w*"
    r"|\b(?:alloua|accorda|octroya|attribua|allouèrent|accordèrent)\b"
    r"|\b(?:hat|haben|hatte|hatten|wurden?|worden)\b[^.;:]{0,80}?"
    r"\b(?:zugesprochen|zuerkannt|gewährt|zugebilligt|festgesetzt)\b"
    r"|\b(?:sprach|sprachen|billigte|billigten|setzte|setzten)\b[^.;:]{0,80}?"
    r"\b(?:zu|fest)\b|\bgewährten?\b|\bbemass(?:en)?\b"
    r"|\b(?:ha|hanno|aveva|avevano|è\s+stat[oaie]|sono\s+stat[ie]"
    r"|era\s+stat[oa]|erano\s+stat[ie])\s+"
    r"(?:[\w'\N{RIGHT SINGLE QUOTATION MARK}]+\s+){0,2}?"
    r"(?:accordat|riconosciut|assegnat|attribuit|concess|liquidat|fissat)"
    r"[oaie]\b"
    r"|\b(?:riconobbe|concesse|assegnò|accordò|liquidò|fissò)\b"
    r"|\b(?:has|have|had)\s+(?:been\s+)?(?:\w+\s+){0,2}?"
    r"(?:awarded|allocated|granted)\b"
    r"|(?<!\bbe )(?<!\bis )(?<!\bare )(?<!\bbeing )(?<!\bwill )"
    r"(?<!\bwould )(?<!\bshould )(?<!\bcould )(?<!\bto )"
    r"\b(?:awarded|allocated|granted)\b"
)


def _past_award(clause: str) -> bool:
    """Whether ``clause`` tells an award made in the past, the client not
    its subject (:data:`_PAST_AWARD_RE`)."""
    lowered = clause.lower()
    return any(
        not CLIENT_RE.search(clause, 0, match.start())
        for match in _PAST_AWARD_RE.finditer(lowered)
    )


# A sentence pointing at the decision it cites (« dans cet arrêt », « in
# diesem Entscheid », « in quella sentenza », « in that judgment »).
_DECISION_REFERENCE_RE = re.compile(
    r"\b(?:cet|l['\N{RIGHT SINGLE QUOTATION MARK}]|ledit|le\s+même)\s*arrêt\b"
    r"|\b(?:cette|ladite|la\s+même)\s+décision\b|\bce\s+jugement\b"
    r"|\b(?:dies|jen|selb|zitiert|erwähnt)\w*\s+(?:Entscheid|Urteil)\w*"
    r"|\b(?:questa|quella|tale|detta|citata|stessa)\s+(?:sentenza|decisione)\b"
    r"|\b(?:this|that|the\s+cited|the\s+same)\s+(?:decision|judgment|ruling)\b",
    re.IGNORECASE,
)
# A clause, or the label before it, telling what a case held without
# naming it: a comparable (« Comparable : », « Cas de référence : »,
# « dans un cas proche », « Vergleichsfall: », « Caso analogo: », « in a
# similar case »; « comparable » and « précédent » as nouns only), case law
# as the subject (« la jurisprudence genevoise retient »), or an award told
# in the passive or inverted (« a été jugée adéquate », « Zugesprochen
# wurden », « wurde als angemessen erachtet », « è stata ritenuta »). Like a
# sentence pointing at a decision, it speaks of the decisions it cites: a
# figure stays only when one of them holds it, and never when its clause
# names the client.
_TOLD_OF_A_CASE_RE = re.compile(
    r"(?:^\s*|\b(?:un|une|le|les|des|du|ce|ces|a|the|another)\s+)"
    r"comparables?\b"
    r"|\b(?:un|le|les|des|ce|ces)\s+précédents?\b|\b(?:a|the)\s+precedents?\b"
    r"|\b(?:un|il|i)\s+precedent[ei]\b"
    r"|\bcas\s+(?:de\s+référence|analogue|similaire|proche|voisin|comparable"
    r"|semblable)s?\b"
    r"|\b(?:affaire|décision|arrêt|jugement)s?\s+(?:analogue|similaire|proche"
    r"|voisine?|comparable|semblable)s?\b"
    r"|\bdans\s+(?:un|une)\s+(?:autre\s+)?(?:cas|affaire)\b"
    r"|\bla\s+jurisprudence\b[^.;:]{0,40}?\b(?:retient|retenait|a\s+retenu"
    r"|alloue|allouait|accorde|accordait|admet|admettait|fixe|fixait)\b"
    r"|\b(?:a|ont|avait|avaient)\s+été\s+(?:[\w'\N{RIGHT SINGLE QUOTATION MARK}]+"
    r"\s+){0,2}?(?:jugé|retenu|considéré|estimé|admis|tenu)e?s?\b"
    r"|\bVergleichsf(?:all|älle)\w*|\bReferenzfall\w*|\bPräjudiz\w*"
    r"|\b(?:vergleichbar|ähnlich|analog)\w*\s+Fall\w*"
    r"|\bin\s+einem\s+(?:anderen|ähnlichen|vergleichbaren)\s+(?:Fall|Verfahren)\b"
    r"|\b(?:zugesprochen|zuerkannt|gewährt|zugebilligt|festgesetzt)\s+"
    r"(?:wurden?|worden)\b"
    r"|\b(?:wurden?|worden)\b[^.;:]{0,80}?\b(?:erachtet|befunden|angesehen)\b"
    r"|\bcas[oi]\s+(?:analog|simil|comparabil|di\s+riferimento|vicin)\w*"
    r"|\bin\s+un\s+(?:altro\s+)?caso\b"
    r"|\b(?:è|sono|era|erano)\s+stat[oaie]\s+(?:\w+\s+){0,2}?"
    r"(?:ritenut|giudicat|considerat|stimat)[oaie]\b"
    r"|\b(?:similar|analogous|comparable)\s+cases?\b"
    r"|\bin\s+(?:a|another)\s+(?:similar\s+|comparable\s+|analogous\s+)?case\b"
    r"|\b(?:was|were|has\s+been|had\s+been)\s+(?:\w+\s+){0,2}?"
    r"(?:held|found|considered|deemed)\b",
    re.IGNORECASE,
)


def _label(text: str, start: int, figure: Figure) -> str:
    """The label a colon puts before the clause of ``figure`` in the
    sentence starting at ``start`` (« Comparable : CHF 14'000 »,
    « Vergleichsfall: … »), or ``""``."""
    colon = text.rfind(":", start, figure.start)
    if colon < 0:
        return ""
    before = max(text.rfind(";", start, colon), text.rfind(":", start, colon))
    return text[before + 1 if before >= 0 else start : colon]


def _told_of_a_case(
    text: str, start: int, clause: str, figure: Figure
) -> bool:
    """Whether the clause of ``figure``, or the label before it, tells what
    a case held (:data:`_TOLD_OF_A_CASE_RE`), the client not named."""
    if CLIENT_RE.search(clause):
        return False
    return bool(
        _TOLD_OF_A_CASE_RE.search(clause)
        or _TOLD_OF_A_CASE_RE.search(_label(text, start, figure))
    )


# A sum given for another duration than the client's: « CHF 14'000 pour
# 70 jours », « CHF 15'000 für 150 Tage », « fr. 14'000 per 70 giorni ».
_FOR_RE = re.compile(
    r"(?:\s*\.[-\N{EN DASH}\N{EM DASH}]{1,2})?\s*(?:pour|für|fur|per|for"
    r"|pendant|während|wahrend)\b",
    re.IGNORECASE,
)
# A quotation: a source's own words, never rewritten.
_QUOTED_RE = re.compile(
    r"«[^«»]*»|„[^„\N{LEFT DOUBLE QUOTATION MARK}\N{RIGHT DOUBLE QUOTATION MARK}]*"
    r"[\N{LEFT DOUBLE QUOTATION MARK}\N{RIGHT DOUBLE QUOTATION MARK}]"
    r"|\N{LEFT DOUBLE QUOTATION MARK}[^\N{LEFT DOUBLE QUOTATION MARK}"
    r"\N{RIGHT DOUBLE QUOTATION MARK}]*\N{RIGHT DOUBLE QUOTATION MARK}"
    r'|"[^"\n]*"'
)


def _clause(text: str, start: int, end: int, figure: Figure) -> str:
    """The clause of the sentence ``text[start:end]`` that holds
    ``figure``: between the semicolons or colons around it."""
    cut = max(
        text.rfind(";", start, figure.start),
        text.rfind(":", start, figure.start),
    )
    stops = [
        found
        for found in (
            text.find(";", figure.end, end),
            text.find(":", figure.end, end),
        )
        if found >= 0
    ]
    return text[cut + 1 if cut >= 0 else start : min(stops, default=end)]


@dataclass(frozen=True, slots=True)
class _Guard:
    """What protects a figure from being rewritten or blanked.

    A figure is left as written when it stands in a quotation (a source's
    own words, not reported), when it equals a sum of the question
    (``question``: its sums and salaries, the client's own figures), when
    its clause tells a past award whose subject is not the client (« la
    Chambre a alloué CHF 14'000 », « das Obergericht hat … zugesprochen »),
    or when a source its sentence speaks of holds it: the sums the reading
    found a decision awarded or claimed, the texts it may ground a rate in.
    Which sources a sentence speaks of depends on how it says them:

    - a sentence naming a retrieved decision (« Dans l'ACPR/9001/2099 … »,
      read like its marker) or pointing at one (« cet arrêt », « dieser
      Entscheid ») speaks of the decisions it cites (its clause's markers
      and names, else its sentence's, else the item's decisions);
    - a sum given for another duration than the client's (« CHF 14'000
      pour 70 jours ») speaks of those and of any decision holding it;
    - any other sentence speaks of its statutes only: a decision's marker
      alone does not make « l'indemnité se situe entre CHF 15'000 et CHF
      27'400 [S4] » anything but the client's estimate.

    When the calculation is determined (``determined``), a figure is also
    kept when its citations are all other decisions than the
    calculation's, unless it is a range one end of which the calculation
    gives (``rights``: the client's estimate), and when its clause states a
    claim (:func:`_claims`). Leaving a figure the calculation does not
    confirm is reported (``warn.calculation_figure_kept``).
    """

    sources: CalculationSources
    calculation_ids: frozenset[str]
    question: frozenset[float]
    quantities: tuple[tuple[str, float], ...]
    rights: frozenset[float]
    determined: bool
    warn: Callable[..., None]

    def protects(
        self, text: str, citations: tuple[str, ...]
    ) -> Callable[[Figure], bool]:
        """Whether a figure of ``text`` (an item citing ``citations``) is
        protected; a protected figure is reported."""
        spans = sentence_spans(text)
        quoted = [match.span() for match in _QUOTED_RE.finditer(text)]
        decisions = tuple(
            source_id for source_id in citations if source_id.startswith("S")
        )

        def protected(figure: Figure) -> bool:
            if any(start <= figure.start < end for start, end in quoted):
                return True
            start, end = next(
                ((s, e) for s, e in spans if s <= figure.start < e),
                (0, len(text)),
            )
            clause = _clause(text, start, end, figure)
            sentence = text[start:end]
            # The markers and named decisions of the figure's clause, else
            # of its sentence, else the item's decisions.
            named = self._named(clause) or self._named(sentence)
            markers = tuple(MARKER_RE.findall(clause)) or tuple(
                MARKER_RE.findall(sentence)
            )
            ids = markers + named or decisions
            values = [value for found in figure.values for value in found]
            # A sentence naming or pointing at a decision speaks of the
            # decisions it cites; a sum for another duration, of any
            # decision holding it; a clause telling what a case held (the
            # client not named), of the decisions it cites; any other, of
            # its statutes only.
            if named or _DECISION_REFERENCE_RE.search(sentence):
                holders = ids
            elif self._for_another_duration(text, figure):
                holders = (*ids, *self.sources.amounts)
            elif _told_of_a_case(text, start, clause, figure):
                holders = ids
            else:
                holders = tuple(i for i in markers if i.startswith("L"))
            kept = (
                any(_among(value, self.question) for value in values)
                or _past_award(clause)
                or any(
                    _among(value, self._numbers(source_id))
                    for source_id in holders
                    for value in values
                )
            )
            if self.determined and not kept:
                estimate = len(figure.values) == 2 and any(
                    _among(value, self.rights) for value in values
                )
                kept = (
                    not estimate
                    and bool(ids)
                    and all(
                        source_id.startswith("S")
                        and source_id not in self.calculation_ids
                        for source_id in ids
                    )
                ) or _claims(clause)
            if kept:
                self.report(figure)
            return kept

        return protected

    def report(self, figure: Figure) -> None:
        """Report a figure left as written that the calculation does not
        confirm."""
        self.warn("warn.calculation_figure_kept", figure=figure.label)

    def _numbers(self, source_id: str) -> set[float]:
        numbers: set[float] = set(self.sources.amounts.get(source_id, ()))
        for text in self.sources.rate_texts.get(source_id, []):
            numbers |= money_values(text) | extract_numbers(text)
        return numbers

    def _named(self, text: str) -> tuple[str, ...]:
        """The retrieved decisions ``text`` names in prose."""
        keys = {citation.key for citation in find_decision_citations(text)}
        return tuple(
            source_id
            for source_id, known in self.sources.keys.items()
            if keys & known
        )

    def _for_another_duration(self, text: str, figure: Figure) -> bool:
        """Whether ``figure`` is given for a duration the calculation does
        not count (« CHF 14'000 pour 70 jours » beside the client's 137)."""
        found = _FOR_RE.match(text, figure.end)
        if not found:
            return False
        rest = text[found.end() : found.end() + 60]
        duration = next(iter(find_durations(rest)), None)
        if (
            duration is None
            or duration.unit == "year"
            or re.search(r"[\d.;:,]", rest[: duration.start])
            or len(rest[: duration.start].split()) > 3
        ):
            return False
        days = durations_in_days(rest[: duration.end])
        for unit, quantity in self.quantities:
            if unit == "month" and duration.unit == "month":
                if any(abs(v - quantity) <= 0.02 for v in duration.values):
                    return False
            elif unit != "month" and any(
                abs(value - quantity) <= 1 for value in days
            ):
                return False
        return True


def _guard(
    calculation: dict[str, Any],
    sources: CalculationSources,
    warn: Callable[..., None],
    *,
    determined: bool,
    rights: Iterable[float] = (),
) -> _Guard:
    ids = set(calculation.get("citations", []))
    quantities: list[tuple[str, float]] = []
    for component in calculation.get("components", []):
        ids |= set(component.get("citations", []))
        for rate in (component.get("rate"), component.get("low_rate")):
            if rate:
                ids |= set(rate.get("citations", []))
        for key in ("quantity", "quantity_high"):
            value = component.get(key)
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                quantities.append((component.get("unit", "day"), float(value)))
    return _Guard(
        sources=sources,
        calculation_ids=frozenset(ids),
        question=frozenset(
            money_values(sources.question) | salary_values(sources.question)
        ),
        quantities=tuple(quantities),
        rights=frozenset(rights),
        determined=determined,
        warn=warn,
    )


def _scrub_undetermined(
    memo: dict[str, Any],
    targets: set[float],
    guard: _Guard,
    currency: str,
    statement: str,
    language: str,
) -> None:
    """Replace by a placeholder each figure equal to one of ``targets``
    (or, after an approximation word, rounding one) in the short answer,
    the rest of the memo (:func:`_memo_fields`) and ``amounts``; the short
    answer also says why. A range goes as a whole; a protected figure
    stays."""
    placeholder = t("calculation.placeholder", language)

    def choose(value: float, approximate: bool) -> str | None:
        if value > 0 and (
            _among(value, targets) or (approximate and _rounds(value, targets))
        ):
            return placeholder
        return None

    short = memo.get("short_answer") or ""
    short, changed = _rewrite_figures(
        short, choose, currency, guard.protects(short, ())
    )
    if changed and fold(statement) not in fold(short):
        short = f"{short.rstrip()} {statement}"
    memo["short_answer"] = short
    for field_ in (*_memo_fields(memo), *_amount_fields(memo)):
        text = field_.get()
        new, changed = _rewrite_figures(
            text, choose, currency, guard.protects(text, field_.citations)
        )
        if changed:
            field_.put(new)


# How a range's opening reads once the range is one sum (« se situe entre
# CHF 20'000 et 30'000 » → « se situe à CHF 27'400 »), on folded text: the
# end of the text before the figure, its opening word last, matched in
# order; the group ``cut`` (else the whole match) is replaced. A transitive
# verb (« obtenir entre … ») and the start of a clause drop the opening.
_FR_TAKES_A = (
    r"situ\w*|estim\w*|evalu\w*|fix\w*|chiffr\w*|arret\w*|porte\w*"
    r"|quantifi\w*|elev\w*|se\s+mont\w*|calcul\w*"
)
_FR_TRANSITIVE = (
    r"allou\w*|accord\w*|octroy\w*|obten\w*|obtien\w*|reclam\w*|demand\w*"
    r"|recev\w*|recoi\w*|percev\w*|percoi\w*|touch\w*|pay\w*|vers\w*"
    r"|attribu\w*|reten\w*|retien\w*|reconn\w*|prevoi\w*|prevo\w*|envisag\w*"
    r"|attein\w*|represent\w*|compt\w*|esper\w*"
)
# A verb whose object is a range « de X à Y » (« obtenir de CHF 20'000 à
# 30'000 »): its forms only, never a noun (« une demande de … »).
_FR_TAKES_RANGE = (
    r"obtenir|obtiendr\w*|obtien(?:t|nent)|recevoir|recevr\w*|recoi(?:t|vent)"
    r"|percevoir|percevr\w*|percoi(?:t|vent)|toucher\w*|touch(?:e|ent)"
    r"|esperer|compter|atteindr\w*|atteint|allouer\w*|allou(?:e|ent)"
    r"|accorder\w*|accord(?:e|ent)|octroyer|octroier\w*|octroi(?:e|ent)"
    r"|reclamer\w*|demander\w*|verser\w*|vers(?:e|ent)|payer\w*"
    r"|attribuer\w*"
)
# An adverb between the verb and the range (« allouera vraisemblablement
# entre … »).
_FR_ADVERB = r"(?:\w+ment\s+)?"
_IT_TRANSITIVE = (
    r"otten\w*|ottien\w*|chied\w*|chiede\w*|riconosc\w*|accord\w*"
    r"|percepi\w*|ricev\w*|pretend\w*|rivendic\w*|vers\w*|pagar\w*"
    r"|attribui\w*|assegn\w*|raggiung\w*"
)
# Its verb forms, for a range « da X a Y » (never « un versamento da … »).
_IT_TAKES_RANGE = (
    r"otten\w*|ottien\w*|chied\w*|ricev\w*|percepi\w*|riconosc\w*"
    r"|raggiung\w*|pagar\w*|versar\w*|attribuir\w*|assegnar\w*|accordar\w*"
)
_CLAUSE_START = r"(?:^|[.,:;(«\"\N{EN DASH}\N{EM DASH}-])\s*"
# The opening stays as written (« une indemnité de X à Y » → « une
# indemnité de X »).
_KEEP = None
_COLLAPSE_RULES: tuple[tuple[re.Pattern[str], str | None], ...] = tuple(
    (re.compile(pattern + r"$"), replacement)
    for pattern, replacement in (
        # French: « entre X et Y ».
        (_CLAUSE_START + r"(?P<cut>entre)", ""),
        (r"\b(?:varie|oscille|fluctue)\s+entre", "s'élève à"),
        (r"\b(?:varient|oscillent|fluctuent)\s+entre", "s'élèvent à"),
        (r"\b(?:variant|oscillant|compris\w*)\s+entre", "de"),
        (rf"\b(?:{_FR_TAKES_A})\s+{_FR_ADVERB}(?P<cut>entre)", "à"),
        (rf"\b(?:{_FR_TRANSITIVE})\s+{_FR_ADVERB}(?P<cut>entre)", ""),
        (r"\b(?P<cut>entre)", "de"),
        # French: « de X à Y ».
        (
            r"\b(?:va|varie|oscille|s['\N{RIGHT SINGLE QUOTATION MARK}]?\s*echelonne|s['\N{RIGHT SINGLE QUOTATION MARK}]?\s*etend)\s+d[eu]",
            "s'élève à",
        ),
        (
            r"\b(?:vont|varient|oscillent|s['\N{RIGHT SINGLE QUOTATION MARK}]?\s*echelonnent|s['\N{RIGHT SINGLE QUOTATION MARK}]?\s*etendent)\s+d[eu]",
            "s'élèvent à",
        ),
        (
            r"\b(?:allant|variant|oscillant|s['\N{RIGHT SINGLE QUOTATION MARK}]?\s*echelonnant)\s+d[eu]",
            "de",
        ),
        (_CLAUSE_START + r"(?P<cut>d[eu])", ""),
        (rf"\b(?:{_FR_TAKES_RANGE})\s+{_FR_ADVERB}(?P<cut>d[eu])", ""),
        (r"\bd[eu]", _KEEP),
        # German: « zwischen X und Y ».
        (_CLAUSE_START + r"(?P<cut>zwischen)", ""),
        (
            r"\b(?:liegt|liegen|lag|lagen|lage|lagen)\s+(?P<cut>zwischen)",
            "bei",
        ),
        (r"\b(?:bewegt\s+sich|schwankt|variiert)\s+zwischen", "liegt bei"),
        (r"\b(?:bewegen\s+sich|schwanken|variieren)\s+zwischen", "liegen bei"),
        (
            r"\b(?:betragt|betragen|betrug|ergibt|ergeben|auf|mit|um|fur"
            r"|uber|unter)\s+(?P<cut>zwischen)",
            "",
        ),
        (
            r"\b(?:geschatzt|veranschlagt|beziffert|festgesetzt|bemessen"
            r"|festgelegt|angesetzt)\s+(?P<cut>zwischen)",
            "auf",
        ),
        (r"\b(?P<cut>zwischen)", "von"),
        # German: « von X bis Y ».
        (r"\b(?:reicht|erstreckt\s+sich|bewegt\s+sich)\s+von", "beträgt"),
        (r"\b(?:reichen|erstrecken\s+sich|bewegen\s+sich)\s+von", "betragen"),
        (_CLAUSE_START + r"(?P<cut>von)", ""),
        (r"\bvon", _KEEP),
        # Italian: « tra X e Y ».
        (_CLAUSE_START + r"(?P<cut>tra|fra)", ""),
        (
            r"\b(?:oscilla|varia|si\s+situa|si\s+colloca)\s+(?:tra|fra)",
            "ammonta a",
        ),
        (
            r"\b(?:oscillano|variano|si\s+situano|si\s+collocano)\s+(?:tra|fra)",
            "ammontano a",
        ),
        (r"\b(?:compres[aoie])\s+(?:tra|fra)", "di"),
        (r"\bsi\s+aggira\s+(?:tra|fra)", "si aggira intorno a"),
        (r"\bsi\s+aggirano\s+(?:tra|fra)", "si aggirano intorno a"),
        (
            r"\b(?:stimat|valutat|quantificat|fissat|calcolat)[aoie]\s+"
            r"(?P<cut>tra|fra)",
            "in",
        ),
        (r"\b(?:ammonta|ammontano)\s+(?P<cut>tra|fra)", "a"),
        (rf"\b(?:{_IT_TRANSITIVE})\s+(?P<cut>tra|fra)", ""),
        (r"\b(?P<cut>tra|fra)", "di"),
        # Italian: « da X a Y ».
        (r"\b(?:va|varia|oscilla)\s+dal?", "ammonta a"),
        (r"\b(?:vanno|variano|oscillano)\s+dal?", "ammontano a"),
        (_CLAUSE_START + r"(?P<cut>dal?)", ""),
        (rf"\b(?:{_IT_TAKES_RANGE})\s+(?P<cut>dal?)", ""),
        (r"\b(?P<cut>dal?)", "di"),
        # English: « between X and Y », « from X to Y ».
        (_CLAUSE_START + r"(?P<cut>between)", ""),
        (r"\b(?:ranges|varies|lies|falls)\s+(?:between|from)", "amounts to"),
        (r"\b(?:range|vary|lie|fall)\s+(?:between|from)", "amount to"),
        (r"\b(?:ranging|varying)\s+(?:between|from)", "of"),
        (
            r"\b(?:is|are|be|of|obtain\w*|claim\w*|receive\w*|get|recover\w*"
            r"|seek\w*|awarded|(?:may|can|could|will|would|to)\s+award)\s+"
            r"(?P<cut>between)",
            "",
        ),
        (r"\b(?P<cut>between|from)", "of"),
    )
)
# After a German range: « … zwischen X und Y liegen » reads « bei X
# liegen », « … bewegen » « um X bewegen », « … geschätzt » « auf X
# geschätzt »; « … zwischen X und Y fordern », « … betragen », « …
# verlangt werden » drop the opening.
_DE_LIEGEN_AFTER_RE = re.compile(r"\s*(?:zu\s+)?lieg\w*\b")
_DE_BEWEGEN_AFTER_RE = re.compile(r"\s*(?:zu\s+)?beweg\w*\b")
_DE_ESTIMATED_AFTER_RE = re.compile(
    r"\s*(?:geschatzt|veranschlagt|beziffert|festgesetzt|bemessen"
    r"|festgelegt|angesetzt|zu\s+schatzen|zu\s+beziffern)\b"
)
_DE_VERB_AFTER_RE = re.compile(
    r"\s*(?:zu\s+)?(?:fordern|verlangen|erhalten|beanspruchen|einklagen"
    r"|geltend|zusprechen|zuzusprechen|zugesprochen|bezahlen|zahlen"
    r"|ersetzen|beantragen|einfordern|ausrichten|betragen|ausmachen"
    r"|erreichen|kosten|verlangt|gefordert|beantragt|bezahlt|ersetzt"
    r"|ausgerichtet|beansprucht|eingeklagt)\b"
)


def _collapsed_opening(
    text: str, opening: int, figure: Figure
) -> tuple[int, str]:
    """Where the words before an equal range begin and what replaces them
    once it is one sum (:data:`_COLLAPSE_RULES`); the opening word and the
    verb that governs it, read on folded text."""
    word = fold(text[opening : figure.start]).strip()
    head = fold(text[: figure.start]).rstrip()
    if word == "zwischen":
        after = fold(text[figure.end :])
        if _DE_LIEGEN_AFTER_RE.match(after):
            return opening, "bei "
        if _DE_BEWEGEN_AFTER_RE.match(after):
            return opening, "um "
        if _DE_VERB_AFTER_RE.match(after):
            return opening, ""
        if _DE_ESTIMATED_AFTER_RE.match(after) and not re.search(
            r"\bauf\s+zwischen$", head
        ):
            return opening, "auf "
    for pattern, replacement in _COLLAPSE_RULES:
        found = pattern.search(head)
        if found is None:
            continue
        if replacement is _KEEP:
            return figure.start, ""
        start = (
            found.start("cut")
            if "cut" in pattern.groupindex
            else found.start()
        )
        return start, f"{replacement} " if replacement else ""
    return opening, ""


# The start of a sentence, before a range whose opening goes.
_SENTENCE_START_RE = re.compile(r"(?:^|[.!?]\s+)\s*$")
# The word joining the two ends of a range (« et », « und », « à », « - »).
_RANGE_JOIN_RE = re.compile(
    r"\s*(?:[-\N{EN DASH}\N{EM DASH}]|\b(?:à|a|bis|to|und|et|e|and)\b)\s*",
    re.IGNORECASE,
)


def _corrected(
    text: str,
    figure: Figure,
    corrections: dict[float, float],
    ranges: dict[Pair, Pair],
) -> list[tuple[int, int, str]] | None:
    """The edits writing ``figure`` of ``text`` as recomputed: a range
    whose two ends are a wrong pair (both ends rewritten, the words around
    them kept; a range recomputed to one sum loses its second end and its
    opening reads as one sum's: « se situe entre CHF 20'000 et 30'000 »
    becomes « se situe à CHF 27'400 », :func:`_collapsed_opening`), a
    single sum equal to a wrong figure; ``None`` for anything else."""
    if len(figure.spans) == 2:
        right = next(
            (
                new
                for (low, high), new in ranges.items()
                if _among(low, figure.values[0])
                and _among(high, figure.values[1])
            ),
            None,
        )
        if right is None:
            return None
        (low_start, low_end), (high_start, high_end) = figure.spans
        if _equal(*right):
            # « zwischen 20'000 und CHF 30'000 »: the currency written
            # between the ends stays, unless one is written before them.
            number = format_number(right[0])
            between = _RANGE_JOIN_RE.sub(
                "", text[low_end:high_start], count=1
            ).strip()
            if between and not text[figure.start : low_start].strip():
                number = f"{between} {number}"
            edits = [(low_start, high_end, number)]
            opening = range_opening(text, figure)
            if opening < figure.start:
                start, words = _collapsed_opening(text, opening, figure)
                head = text[figure.start : low_start]
                if not words and _SENTENCE_START_RE.search(text, 0, start):
                    # « Da fr. 20'000 a 30'000 possono … » → « Fr. 27'400
                    # possono … »: the sentence starts with a capital.
                    edits.append(
                        (start, low_start, head[:1].upper() + head[1:])
                    )
                    if not head:
                        edits[0] = (low_start, high_end, number.capitalize())
                else:
                    edits.append((start, figure.start, words))
            return edits
        return [
            (low_start, low_end, format_number(right[0])),
            (high_start, high_end, format_number(right[1])),
        ]
    right_value = next(
        (
            new
            for wrong, new in corrections.items()
            if _among(wrong, figure.values[0])
        ),
        None,
    )
    if right_value is None:
        return None
    start, end = figure.spans[0]
    return [(start, end, format_number(right_value))]


def _correct_figures(
    text: str,
    corrections: _Corrections,
    currency: str,
    guard: _Guard,
    citations: tuple[str, ...],
) -> str:
    """``text`` with each figure the model got wrong written as recomputed
    (:func:`_corrected`). A sum in another currency, a protected figure, or
    a wrong figure written in a way not safely rewritten (a range with one
    wrong end, a figure that maps to two values) stays, and is reported."""
    keep = guard.protects(text, citations)
    edits: list[tuple[int, int, str]] = []
    for figure in money_ranges(text):
        if currency_of(figure.label) != currency:
            continue
        new = (
            _corrected(text, figure, corrections.singles, corrections.ranges)
            if figure.spans
            else None
        )
        if new is None:
            if any(
                _among(wrong, end)
                for end in figure.values
                for wrong in corrections.wrongs
            ):
                guard.report(figure)
            continue
        if not keep(figure):
            edits += new
    return apply_edits(text, edits) if edits else text


def _corrected_fields(
    memo: dict[str, Any], calculation: dict[str, Any]
) -> list[_Text]:
    """The texts a corrected figure is written in: the short answer, the
    calculation's text, the rest of the memo (:func:`_memo_fields`) and
    ``amounts``."""
    return [
        _entry(memo, "short_answer"),
        _entry(calculation, "text", calculation.get("citations") or ()),
        *_memo_fields(memo),
        *_amount_fields(memo),
    ]


def _rewrite_recomputed(
    memo: dict[str, Any],
    corrections: _Corrections,
    guard: _Guard,
    currency: str,
) -> None:
    """Write the recomputed figures where the model wrote its own wrong
    ones: the short answer, the rest of the memo (:func:`_memo_fields`),
    ``amounts`` and the calculation's text."""
    calculation = memo["amounts"]["calculation"]
    for field_ in _corrected_fields(memo, calculation):
        text = field_.get()
        new = _correct_figures(
            text, corrections, currency, guard, field_.citations
        )
        if new != text:
            field_.put(new)


@dataclass(frozen=True, slots=True)
class _Corrections:
    """The model's wrong figures: ``singles`` maps each one to its single
    recomputed value, ``ranges`` each wrong (low, high) to the recomputed
    one, ``wrongs`` holds every wrong figure (also those that map to two
    values, which stay as written)."""

    singles: dict[float, float]
    ranges: dict[Pair, Pair]
    wrongs: frozenset[float]


# A sum given per day: its unit after it (:data:`_PER_DAY_RE`), or a daily
# rate named just before it (« un taux journalier de CHF 180 »).
_DAILY_BEFORE_RE = re.compile(
    r"\b(?:journali\w*|par jour|tagess?(?:atz|atze|ansatz\w*)|pro tag"
    r"|giornalier\w*|al giorno|daily|per day)\b[^.;:\d]{0,30}$"
)


def _is_daily(text: str, figure: Figure) -> bool:
    return bool(
        _PER_DAY_RE.match(fold(text[figure.end : figure.end + 24]))
        or _DAILY_BEFORE_RE.search(
            fold(text[max(0, figure.start - 60) : figure.start])
        )
    )


# The two rates of a range written as a list: « des taux de CHF 180 et 200
# par jour », which no range reads.
_RATE_LIST_RE = re.compile(
    r"(?P<low>\d[\d'\N{RIGHT SINGLE QUOTATION MARK}]*(?:\.\d+)?)"
    r"(?=\s*(?:et|ou|und|oder|e|o|and|or)\s+(?:(?:CHF|Fr\.?)\s*)?"
    r"(?P<high>\d[\d'\N{RIGHT SINGLE QUOTATION MARK}]*(?:\.\d+)?)\b(?P<rest>.{0,24}))",
    re.IGNORECASE,
)


def _listed_rates(
    sentence: str, ranges: dict[Pair, Pair]
) -> list[tuple[int, int, str]]:
    """The edits that write the low rate the engine kept in a sentence
    giving both rates of a range as a list (:data:`_RATE_LIST_RE`)."""
    edits = []
    for match in _RATE_LIST_RE.finditer(sentence):
        values = [
            next(iter(number_values(match[k])), 0.0) for k in ("low", "high")
        ]
        if not (
            _PER_DAY_RE.match(fold(match["rest"]))
            or _DAILY_BEFORE_RE.search(
                fold(sentence[max(0, match.start() - 60) : match.start()])
            )
        ):
            continue
        for before, after in ranges.items():
            if (
                _equal(values[0], before[0])
                and _equal(values[1], before[1])
                and after[0] < after[1]
            ):
                edits.append((*match.span("low"), format_number(after[0])))
    return edits


def _rewrite_rates(
    memo: dict[str, Any],
    changes: list[tuple[Pair, Pair]],
    guard: _Guard,
    figures: Iterable[float],
    currency: str,
) -> None:
    """Write a line's daily rates as the engine left them, wherever the memo
    states the ones it changed: « soit CHF 180 à 200 par jour » beside a
    range whose low rate became CHF 100 contradicts it.

    ``changes`` gives ``(low, high)`` before and after, for each line whose
    lower rate was replaced or left out. Only a sum per day changes, in the
    texts of :func:`_rewrite_recomputed`, unless ``guard`` protects it or a
    decision marked in the sentence holds it: then it is that decision's own
    award, but in a sentence stating the client's figures (``figures``) or
    naming the client, whose range is the calculation's.
    """
    ranges = {
        before: after for before, after in changes if before[0] < before[1]
    }
    kept = [value for _, after in changes for value in after]
    singles = {
        before[0]: after[0]
        for before, after in changes
        if not _among(before[0], kept)
    }
    quiet = replace(guard, warn=lambda key, **values: None)
    totals = [value for value in figures if value > 0]

    def rewritten(text: str, citations: tuple[str, ...]) -> str:
        keep = quiet.protects(text, citations)
        edits: list[tuple[int, int, str]] = []
        for figure in money_ranges(text):
            if (
                currency_of(figure.label) != currency
                or not figure.spans
                or not _is_daily(text, figure)
            ):
                continue
            new = _corrected(text, figure, singles, ranges)
            if new is None or keep(figure):
                continue
            start, end = next(
                (s, e)
                for s, e in sentence_spans(text)
                if s <= figure.start < e
            )
            sentence = text[start:end]
            clients = CLIENT_RE.search(sentence) or any(
                _among(value, totals)
                for other in money_ranges(sentence)
                for found in other.values
                for value in found
            )
            held = {
                value
                for source_id in MARKER_RE.findall(sentence)
                for value in quiet.sources.amounts.get(source_id, ())
            }
            if (len(figure.values) == 1 or not clients) and all(
                any(_among(value, held) for value in found)
                for found in figure.values
            ):
                continue
            edits += new
        for start, end in sentence_spans(text):
            # Beside the client's own figures only: elsewhere the list gives
            # what two decisions awarded.
            if any(
                _among(value, totals)
                for figure in money_ranges(text[start:end])
                for found in figure.values
                for value in found
            ):
                edits += [
                    (start + a, start + b, new)
                    for a, b, new in _listed_rates(text[start:end], ranges)
                    if not any(
                        a + start < y and x < b + start for x, y, _ in edits
                    )
                ]
        return apply_edits(text, edits) if edits else text

    calculation = memo["amounts"]["calculation"]
    for field_ in _corrected_fields(memo, calculation):
        text = field_.get()
        new = rewritten(text, field_.citations)
        if new != text:
            field_.put(new)


def _rate_changes(
    components: Iterable[dict[str, Any]],
    rates: Iterable[float | None],
    lows: Iterable[dict[str, Any] | None],
) -> list[tuple[Pair, Pair]]:
    """Each line's ``(low rate, rate)`` before the checks and after them,
    for the lines whose lower rate they changed or left out; a line without
    a lower rate has its rate at both ends."""
    changes = []
    for component, rate, low in zip(components, rates, lows, strict=True):
        after = _rate_amount(component)
        if rate is None or low is None or after is None:
            continue
        before = (float(low["amount"]), rate)
        kept = component.get("low_rate")
        now = (float(kept["amount"]) if kept else after, after)
        if not _equal(before[0], now[0]):
            changes.append((before, now))
    return changes


def _corrections(
    stated: _Stated, computed: list[tuple[Pair | None, Pair]]
) -> _Corrections:
    """Compare each figure the model wrote with its recomputation; a wrong
    figure equal to a right one elsewhere, or to a rate, is no wrong."""
    rights = [value for _, pair in computed for value in pair]
    mapped: dict[float, set[float]] = {}
    ranges: dict[Pair, Pair] = {}
    for written, right in computed:
        if written is None:
            continue
        if not (_equal(written[0], right[0]) and _equal(written[1], right[1])):
            ranges[written] = right
        for wrong, new in zip(written, right):
            if not _equal(wrong, new):
                mapped.setdefault(wrong, set()).add(round(new, 2))
    wrongs = {
        wrong
        for wrong in mapped
        if wrong > 0
        and not _among(wrong, rights)
        and not _among(wrong, stated.rates)
    }
    return _Corrections(
        singles={
            wrong: next(iter(mapped[wrong]))
            for wrong in wrongs
            if len(mapped[wrong]) == 1
        },
        ranges=ranges,
        wrongs=frozenset(wrongs),
    )


def check_calculation(
    memo: dict[str, Any],
    sources: CalculationSources,
    warn: Callable[..., None],
    language: str,
) -> set[float]:
    """Check ``amounts.calculation`` in place; return the figures it
    determines (its totals and each determined line's), to ground them
    elsewhere.

    Each line is determined on its own. When every line is, the totals are
    recomputed and a figure the model got wrong is written as recomputed
    on page 1, in the conclusions, in ``amounts`` and in the calculation's
    text, only where it is exactly the model's wrong figure (a range only
    when both ends are). When a line is not, the calculation is not
    determined: ``low`` and ``high`` become ``None``, ``text`` says why; a
    determined line's wrong figure is written as recomputed, as above, and
    each figure exactly equal to the model's total or to an undetermined
    line's figure (or rounding one after « environ ») is replaced by a
    placeholder there, the short answer saying why. A figure in another
    currency is never touched, nor one :class:`_Guard` protects: a quoted
    figure, a sum of the question, a past award told of another case, a
    sum of a decision the sentence speaks of; when the calculation is
    determined, also a figure citing only other decisions or stated as a
    claim. A wrong figure that is also a decision's award is warned of.
    """
    calculation = (memo.get("amounts") or {}).get("calculation")
    if not calculation:
        return set()
    currency = calculation.get("currency") or "CHF"
    stated = _stated(calculation)
    components = calculation.get("components", [])
    rates_before = [_rate_amount(component) for component in components]
    lows_before = [component.get("low_rate") for component in components]
    reasons = [
        check_component(
            component,
            calculation.get("citations", []),
            sources,
            language,
            currency,
            warn,
        )
        for component in components
    ]
    good = [
        (float(component["low"]), float(component["high"]))
        for component, reason in zip(components, reasons)
        if not reason
    ]
    # A line counted in a base the question does not give has no sum: when
    # every line with a sum is determined, those are the calculation's
    # figures, and the base lines are added to it as heads to complete
    # (research 222: a loss of income in months of an unknown income made
    # the moral damages of CHF 13'700 - 27'400 undetermined).
    with_sum = [i for i, c in enumerate(components) if not c.get("base")]
    partial = len(with_sum) < len(components) and bool(with_sum)
    partial = partial and not any(reasons[i] for i in with_sum)
    reason = "" if partial else next((found for found in reasons if found), "")
    bases = list(
        dict.fromkeys(
            [
                *(str(c["base"]) for c in components if c.get("base")),
                *calculation.get("missing_bases", []),
            ]
        )
    )
    calculation["missing_bases"] = bases
    if bases:
        _ask_bases(memo, bases, language)
    if not components:
        reason = (
            t("calculation.missing_base", language, base=", ".join(bases))
            if bases
            else t("calculation.incomplete", language)
        )
    if calculation.pop("lines_cut", False):
        # Heads were left out (:data:`~lr_research.writing.MAX_COMPONENTS`):
        # the sum of the others is not the client's figure.
        reason = t("calculation.lines_cut", language, count=len(components))
        partial = False
    if reason:
        # The decisions making a line a ceiling are for a determined sum.
        calculation.pop("ceiling", None)
        for component in components:
            component.pop("ceiling", None)
        calculation.update(
            determined=False, reason=reason, low=None, high=None
        )
        statement = " ".join(
            [
                t("calculation.undetermined", language, reason=reason),
                *_multiples_text(components, language, sources, sources.forum),
            ]
        )
        calculation["text"] = statement
        _cite_practice(calculation)
        warn("warn.calculation_undetermined", reason=reason)
        lines = [
            (stated.lines[index], (float(c["low"]), float(c["high"])))
            for index, (c, found) in enumerate(zip(components, reasons))
            if not found
        ]
        fixes = _corrections(stated, lines)
        rights = [value for pair in good for value in pair]
        guard = _guard(
            calculation, sources, warn, determined=True, rights=rights
        )
        targets = _undetermined(stated, reasons, good)
        _warn_awards(fixes.wrongs | targets, sources, calculation, warn)
        if fixes.wrongs or fixes.ranges:
            for written, right in lines:
                if written and not (
                    _equal(written[0], right[0])
                    and _equal(written[1], right[1])
                ):
                    warn(
                        "warn.calculation_recomputed",
                        result=_money(calculation, *right),
                    )
            _rewrite_recomputed(memo, fixes, guard, currency)
        _rewrite_rates(
            memo,
            [
                change
                for component, before, low, found in zip(
                    components, rates_before, lows_before, reasons
                )
                if not found
                for change in _rate_changes([component], [before], [low])
            ],
            guard,
            rights,
            currency,
        )
        _scrub_undetermined(
            memo,
            targets,
            _guard(calculation, sources, warn, determined=False),
            currency,
            statement,
            language,
        )
        return {round(value, 2) for pair in good for value in pair}
    every = components
    if partial:
        components = [components[i] for i in with_sum]
        calculation["components"] = components
        stated = _stated(calculation)
        rates_before = [rates_before[i] for i in with_sum]
        lows_before = [lows_before[i] for i in with_sum]
    low = sum(pair[0] for pair in good)
    high = sum(pair[1] for pair in good)
    # Where the model wrote no figure, what its own quantities and rates
    # make is what its prose says (« entre CHF 20'550 et 27'400 » from a
    # lower rate left out).
    figures: list[Pair | None] = [
        line or product for line, product in zip(stated.lines, stated.products)
    ]
    totals = stated.totals
    if totals is None and figures and all(figures):
        totals = (
            sum(pair[0] for pair in figures if pair),
            sum(pair[1] for pair in figures if pair),
        )
    # A rate replaced by the reference rate is a wrong figure like any
    # other: written as the reference where the prose gives it.
    replaced: list[tuple[Pair | None, Pair]] = [
        ((before, before), (after, after))
        for before, after in zip(
            rates_before, (_rate_amount(c) for c in components)
        )
        if before is not None and after is not None and before != after
    ]
    if replaced:
        stated = replace(
            stated,
            rates=stated.rates - {pair[0] for pair, _ in replaced if pair},
        )
    corrections = _corrections(
        stated, [(totals, (low, high)), *zip(figures, good), *replaced]
    )
    rights = [float(low), float(high), *(v for pair in good for v in pair)]
    guard = _guard(calculation, sources, warn, determined=True, rights=rights)
    _warn_awards(corrections.wrongs, sources, calculation, warn)
    if corrections.wrongs or corrections.ranges:
        warn(
            "warn.calculation_recomputed",
            result=_money(calculation, low, high),
        )
        _rewrite_recomputed(memo, corrections, guard, currency)
    _rewrite_rates(
        memo,
        _rate_changes(components, rates_before, lows_before),
        guard,
        rights,
        currency,
    )
    calculation.update(
        determined=True, reason="", low=_number(low), high=_number(high)
    )
    ranged = [
        component
        for component, before in zip(components, lows_before)
        if component.get("low_rate") is not None
        and component.get("low_rate") is not before
    ]
    # A lower rate the writer gave and the engine left out: the text the
    # writer wrote still multiplies it.
    dropped = [
        component
        for component, before in zip(components, lows_before)
        if before is not None and component.get("low_rate") is None
    ]
    calculation.pop("ceiling", None)
    if replaced or ranged or dropped:
        calculation["text"] = _calculation_text(calculation, language)
    if ranged:
        _note_range(memo, calculation, ranged[0]["low_rate"], language)
    else:
        capped = [c for c in components if c.get("ceiling")]
        if capped:
            _note_ceiling(memo, calculation, capped[0], language, warn)
    for component in components:
        if (component.get("low_rate") or {}).get("reserved"):
            _note_reserved(memo, calculation, component, language, warn)
    # The decisions making a line a ceiling are cited by now: the memo
    # keeps only ``calculation["ceiling"]``.
    for component in components:
        component.pop("ceiling", None)
    first = components[0]
    if first.get("unit", "day") == "day":
        calculation.update(
            days=first["quantity"],
            rate=first["rate"],
            low_rate=first.get("low_rate"),
        )
    if partial:
        calculation["components"] = every
        calculation["text"] = " ".join(
            [
                _calculation_text(
                    {**calculation, "components": components}, language
                ),
                t(
                    "calculation.missing_base_more",
                    language,
                    base=", ".join(bases),
                ),
                *_multiples_text(every, language, sources, sources.forum),
            ]
        )
        _cite_practice(calculation)
    determined = {low, high}
    for pair in good:
        determined |= set(pair)
    return {round(value, 2) for value in determined}


# Decisions read awarding a multiple on the line's basis needed to state the
# practice: one award is a case, not a practice.
PRACTICE_MIN = 2


def _articles_of(key: str) -> set[str]:
    """The articles of a basis key, without paragraph or letter (« CO
    336a » for ``CO 336a 1 + CO 336a 2``)."""
    return {" ".join(member.split()[:2]) for member in basis_members(key)}


def practice_range(
    component: dict[str, Any], sources: CalculationSources
) -> dict[str, Any] | None:
    """What the decisions read awarded for a line counted in a base the
    question does not give (« 2 à 4 mois de salaire »), or ``None``.

    The awards counted are the multiples the reading checked as awarded
    (:attr:`CalculationSources.awarded_multiples`) in the line's unit, on
    the line's legal basis: every article the award rests on is one the line
    cites (an award on art. 337c CO is no practice for a line on art. 336a
    CO), an award with no stated basis never counts. Each decision counts
    once, with its highest award. With at least ``PRACTICE_MIN`` decisions,
    returns ``low``, ``high``, ``median`` (with three decisions or more),
    ``decisions`` (their count) and ``citations`` (their ids, lowest award
    first), and ``forum``, the same for the forum's courts alone (with the
    ``canton``) when one of them awarded such a multiple. The practice is what courts did for
    other claimants: the line itself keeps its own checked multiples.
    """
    articles = _articles_of(basis_key(str(component.get("basis") or "")))
    unit = component.get("unit", "day")
    if not articles:
        return None
    best: dict[str, AwardedMultiple] = {}
    for award in sources.awarded_multiples:
        if award.unit != unit or award.value <= 0:
            continue
        cited = _articles_of(award.basis)
        if not cited or not cited <= articles:
            continue
        known = best.get(award.source_id)
        if known is None or award.value > known.value:
            best[award.source_id] = award
    if len(best) < PRACTICE_MIN:
        return None

    def summary(awards: list[AwardedMultiple]) -> dict[str, Any]:
        ordered = sorted(awards, key=lambda a: (a.value, a.source_id))
        values = [a.value for a in ordered]
        middle = len(values) // 2
        median = (
            values[middle]
            if len(values) % 2
            else (values[middle - 1] + values[middle]) / 2
        )
        return {
            "low": _number(values[0]),
            "high": _number(values[-1]),
            "median": _number(median) if len(values) >= 3 else None,
            "decisions": len(values),
            "citations": [a.source_id for a in ordered],
        }

    found = summary(list(best.values()))
    local = [a for a in best.values() if a.forum]
    found["forum"] = (
        {**summary(local), "canton": sources.forum} if local else None
    )
    return found


def _practice_text(
    component: dict[str, Any], language: str, canton: str
) -> list[str]:
    """« Les décisions lues sur la même base ont alloué 1 à 6 mois de salaire,
    médiane 3 (4 décisions [S2] [S5] [S1] [S9]) ; devant les tribunaux du
    canton (GE) : 6 mois [S9]. » for a line with a ``practice``."""
    practice = component.get("practice")
    if not practice:
        return []
    unit = t(f"calculation.unit.{component.get('unit', 'day')}", language)

    def span(found: dict[str, Any]) -> str:
        low, high = float(found["low"]), float(found["high"])
        if low == high:
            return format_number(low)
        return t(
            "calculation.multiple_range",
            language,
            low=format_number(low),
            high=format_number(high),
        )

    def markers(found: dict[str, Any]) -> str:
        return " ".join(f"[{i}]" for i in found["citations"])

    median = practice.get("median")
    text = t(
        "calculation.practice",
        language,
        quantity=span(practice),
        unit=unit,
        base=str(component["base"]),
        median=(
            t(
                "calculation.practice_median",
                language,
                median=format_number(float(median)),
            )
            if median is not None
            else ""
        ),
        count=str(practice["decisions"]),
        markers=markers(practice),
    )
    local = practice.get("forum")
    if local:
        text += t(
            "calculation.practice_forum",
            language,
            canton=canton,
            quantity=span(local),
            unit=unit,
            markers=markers(local),
        )
    return [text + "."]


def _cite_practice(calculation: dict[str, Any]) -> None:
    """Add the decisions a line's ``practice`` rests on to the
    calculation's ``citations``, after its own."""
    cited = list(calculation.get("citations", []))
    for component in calculation.get("components", []):
        for source_id in (component.get("practice") or {}).get(
            "citations", []
        ):
            if source_id not in cited:
                cited.append(source_id)
    calculation["citations"] = cited


def _multiples_text(
    components: list[dict[str, Any]],
    language: str,
    sources: CalculationSources | None = None,
    canton: str = "",
) -> list[str]:
    """« Indemnité : 2 à 4 mois de salaire [S3] [L1]. »: one sentence per
    line counted in a base the question does not give, its multiples
    checked (:func:`_check_multiples`); a line whose multiples were dropped
    has none. With ``sources``, each such line gets its ``practice``
    (:func:`practice_range`), stated after it (:func:`_practice_text`),
    even when its own multiples were dropped."""
    lines = []
    for component in components:
        if not component.get("base"):
            continue
        if sources is not None:
            practice = practice_range(component, sources)
            if practice is None:
                component.pop("practice", None)
            else:
                component["practice"] = practice
        if component.get("quantity") is None:
            lines += _practice_text(component, language, canton)
            continue
        low = float(component["quantity"])
        high = component.get("quantity_high")
        if high is None:
            quantity = format_number(low)
        elif low == 0:
            quantity = t(
                "calculation.multiple_ceiling",
                language,
                high=format_number(float(high)),
            )
        else:
            quantity = t(
                "calculation.multiple_range",
                language,
                low=format_number(low),
                high=format_number(float(high)),
            )
        markers = " ".join(f"[{i}]" for i in component.get("citations", []))
        lines.append(
            t(
                "calculation.multiple_line",
                language,
                label=component.get("label") or "",
                quantity=quantity,
                unit=t(
                    f"calculation.unit.{component.get('unit', 'day')}",
                    language,
                ),
                base=component["base"],
                markers=f" {markers}" if markers else "",
            )
        )
        lines += _practice_text(component, language, canton)
    return lines


# Letters of a word of a base that name it in a question (« salai » for
# « salaire mensuel », « lohn » for « Lohn »).
BASE_STEM = 5


def _asks_for(text: str, base: str) -> bool:
    """Whether ``text`` asks for ``base``: one of its words of four letters
    or more, by its first :data:`BASE_STEM` letters, accents and case
    aside."""
    folded = fold(text)
    return any(
        word[:BASE_STEM] in folded
        for word in re.findall(r"[^\W\d_]{4,}", fold(base))
    )


def _ask_bases(memo: dict[str, Any], bases: list[str], language: str) -> None:
    """Ask in ``to_complete`` (and ``facts.missing_facts``) for each base a
    line is counted in that no question there asks for yet: a new theme
    « Chiffrage », or the last theme's questions when there are
    :data:`~lr_research.writing.MAX_THEMES` already."""
    themes = memo.get("to_complete")
    if not isinstance(themes, list):
        return
    facts = memo.get("facts") if isinstance(memo.get("facts"), dict) else {}
    missing = facts.get("missing_facts") if facts else None
    asked = [
        *(q for theme in themes for q in theme.get("questions", [])),
        *(missing if isinstance(missing, list) else []),
    ]
    for base in bases:
        if any(_asks_for(question, base) for question in asked):
            continue
        question = t("calculation.base_question", language, base=base)
        heads = [
            str(c.get("label") or "")
            for c in (memo.get("amounts") or {})
            .get("calculation", {})
            .get("components", [])
            if c.get("base") == base and c.get("label")
        ]
        if len(themes) >= MAX_THEMES:
            themes[-1].setdefault("questions", []).append(question)
        else:
            themes.append(
                {
                    "theme": t("calculation.base_theme", language),
                    "stakes": ", ".join(dict.fromkeys(heads)),
                    "questions": [question],
                    "documents": [],
                }
            )
        if isinstance(missing, list):
            missing.append(question)
        asked.append(question)


def _awarded_text(low_rate: dict[str, Any], currency: str) -> str:
    """« CHF 35 [S6], CHF 30 [S7] »: what the decisions giving a base rate
    as the low end awarded (:func:`awarded_below`)."""
    return ", ".join(
        f"{currency} {format_number(float(item['amount']))} "
        + " ".join(f"[{i}]" for i in item.get("citations") or [])
        for item in low_rate.get("awarded") or []
    )


def _written_at(text: str, value: float) -> int:
    """Where ``text`` writes ``value`` as a number of its own (7'400, not
    the end of 27'400), or -1."""
    found = re.search(
        rf"(?<![\d'.,]){re.escape(format_number(value))}(?![\d']|[.,]\d)",
        text,
    )
    return found.start() if found else -1


def _note_range(
    memo: dict[str, Any],
    calculation: dict[str, Any],
    low_rate: dict[str, Any],
    language: str,
) -> None:
    """Say on page 1 that the amount is a range, after the sentence giving
    its upper end (else at the end of the short answer): the writer wrote
    one figure, the engine found a lower rate for comparable durations
    (:func:`_comparable_range`). A scenario giving that figure alone gives
    the range instead (:func:`_note_scenarios`). When that sentence gives
    the range already (the writer's own lower rate, lowered and rewritten),
    the note gives the rate alone: « entre CHF 13'700 et 27'400 » is not
    followed by « une fourchette de CHF 13'700 - 27'400 »."""
    value = float(low_rate["amount"])
    result = _money(
        calculation, float(calculation["low"]), float(calculation["high"])
    )
    values = {
        "rate": _money(calculation, value, value),
        "markers": " ".join(f"[{i}]" for i in low_rate.get("citations") or []),
    }
    # A base rate the decisions state, not one they awarded: say so, with
    # what they awarded (:func:`awarded_below`).
    base = ""
    if low_rate.get("awarded"):
        base = "_base"
        values["awarded"] = _awarded_text(
            low_rate, str(low_rate.get("currency") or "")
        )
    _note_scenarios(memo, calculation, float(calculation["high"]), result)
    text = memo.get("short_answer") or ""
    at = _written_at(text, float(calculation["high"]))
    if at < 0:
        note = t(
            f"calculation.range_note{base}", language, result=result, **values
        )
        memo["short_answer"] = f"{text.rstrip()}\n\n{note}".strip()
        return
    start, end = next(
        (span for span in sentence_spans(text) if span[0] <= at < span[1]),
        (0, len(text)),
    )
    low = format_number(float(calculation["low"]))
    key = (
        f"calculation.range_note{base}_rate"
        if low in text[start:end]
        else f"calculation.range_note{base}"
    )
    note = t(key, language, result=result, **values)
    memo["short_answer"] = f"{text[:end].rstrip()} {note}{text[end:]}"


def _note_reserved(
    memo: dict[str, Any],
    calculation: dict[str, Any],
    component: dict[str, Any],
    language: str,
    warn: Callable[..., None],
) -> None:
    """Say beside the low end of a range that a later decision read reports
    such a rate held contrary to the law (:func:`_reservation`): after the
    short answer's last sentence giving that rate per day (else at its end)
    and at the end of the calculation's text; ``warn`` is told. The low end
    stays, as the hypothesis it is."""
    low_rate = component["low_rate"]
    value = float(low_rate["amount"])
    rate = _money(calculation, value, value)
    reserved = low_rate["reserved"]
    markers = " ".join(f"[{i}]" for i in reserved)
    note = t("calculation.base_reserved", language, rate=rate, markers=markers)
    for owner in (calculation, component):
        owner["citations"] = list(
            dict.fromkeys([*owner.get("citations", []), *reserved])
        )
    calculation["text"] = f"{(calculation.get('text') or '').rstrip()} {note}"
    text = memo.get("short_answer") or ""
    at = next(
        (
            stop
            for start, stop in reversed(sentence_spans(text))
            if value in per_day_values(text[start:stop])
        ),
        len(text),
    )
    memo["short_answer"] = f"{text[:at].rstrip()} {note}{text[at:]}".strip()
    warn(
        "warn.calculation_base_reserved",
        rate=rate,
        sources=", ".join(f"[{i}]" for i in reserved),
    )


def _note_ceiling(
    memo: dict[str, Any],
    calculation: dict[str, Any],
    component: dict[str, Any],
    language: str,
    warn: Callable[..., None],
) -> None:
    """Say that a daily line's figure is the rate of a short detention before
    its reduction, not a ceiling the case law sets (« ceiling » in the code,
    :func:`ceiling_sources`):
    a sentence after the short answer's sentence giving it (else at the end
    of the short answer), the same at the end of the calculation's text,
    and ``warn`` is told. The writer wrote the rate of a short detention
    for several months and no decision read awards a rate for a comparable
    duration (G1 research 65, 66 and 68: « CHF 27'400 » alone). The note
    cites the decisions reducing the rate, after those stating it when
    none of them does (:func:`stating_sources`). With one
    line, its bound is the total's: the calculation gets ``ceiling``. With
    several, the note names the line (its label, else its basis, else its
    quantity) and the calculation gets no ``ceiling``: « Total CHF 41'100.
    CHF 27'400 avant réduction » would read as a bound on the total. A
    scenario giving the line's figure alone says it is unreduced too (« CHF
    27'400 avant réduction », :func:`_note_scenarios`)."""
    high = float(component["high"])
    rate = float(component["rate"]["amount"])
    markers = " ".join(f"[{i}]" for i in component["ceiling"])
    values = {
        "result": _money(calculation, high, high),
        "rate": _money(calculation, rate, rate),
        "markers": markers,
    }
    if len(calculation.get("components", [])) > 1:
        label = str(
            component.get("label") or component.get("basis") or ""
        ).strip() or " ".join(
            (
                format_number(float(component["quantity"])),
                t(
                    f"calculation.unit.{component.get('unit', 'day')}",
                    language,
                ),
            )
        )
        note = t(
            "calculation.ceiling_note_line", language, label=label, **values
        )
    else:
        note = t("calculation.ceiling_note", language, **values)
        calculation["ceiling"] = True
    calculation["citations"] = list(
        dict.fromkeys(
            [*calculation.get("citations", []), *component["ceiling"]]
        )
    )
    component["citations"] = list(
        dict.fromkeys([*component.get("citations", []), *component["ceiling"]])
    )
    text = calculation.get("text") or ""
    if note not in text:
        calculation["text"] = f"{text.rstrip()} {note}".strip()
    warn(
        "warn.calculation_ceiling",
        result=_money(calculation, high, high),
        sources=", ".join(f"[{i}]" for i in component["ceiling"]),
    )
    # Page 1's scenarios: « CHF 27'400 avant réduction ».
    _note_scenarios(
        memo,
        calculation,
        high,
        t("calculation.unreduced", language, result=values["result"]),
        said=t("calculation.unreduced", language, result="").strip(),
    )
    summary = memo.get("short_answer") or ""
    if note in summary:
        return
    at = _written_at(summary, high)
    if at < 0:
        memo["short_answer"] = f"{summary.rstrip()}\n\n{note}".strip()
        return
    end = next(
        (
            stop
            for start, stop in sentence_spans(summary)
            if start <= at < stop
        ),
        len(summary),
    )
    memo["short_answer"] = f"{summary[:end].rstrip()} {note}{summary[end:]}"


def _note_scenarios(
    memo: dict[str, Any],
    calculation: dict[str, Any],
    figure: float,
    replacement: str,
    said: str = "",
) -> None:
    """Write ``replacement`` (« CHF 13'700 - 27'400 », « CHF 27'400 avant
    réduction ») in place of ``figure`` written alone in a scenario's
    ``amount_range``, page 1's « Fourchette » column, which must not give
    one figure beside the calculation's range: G1 research 22, 24 and 27
    showed « CHF 27'400 » there beside CHF 13'700 - 27'400. The
    figure goes with its approximation word and « .-- »; a range the
    writer gave stays, as does a figure in another currency. Words
    start lower case within a sentence. ``said`` is what the replacement
    adds to the figure (« avant réduction »): a figure whose next words
    already say it (its last word, « réduction », « Kürzung ») keeps its
    text (G1 run 74: « CHF 27'400 avant réduction avant réduction »)."""
    currency = calculation.get("currency") or "CHF"
    assessment = memo.get("assessment")
    scenarios = (
        assessment.get("scenarios") if isinstance(assessment, dict) else None
    )
    for scenario in scenarios if isinstance(scenarios, list) else []:
        text = (
            scenario.get("amount_range")
            if isinstance(scenario, dict)
            else None
        )
        if not isinstance(text, str):
            continue
        edits = []
        for found in money_ranges(text):
            if len(found.values) != 1 or currency_of(found.label) != currency:
                continue
            if not _among(figure, found.values[0]):
                continue
            start, end, _ = _figure_span(text, found)
            if said and _says_next(text[end:], said):
                continue
            new = replacement
            before = text[:start].rstrip()
            if (
                before
                and not before.endswith((".", "!", "?"))
                and new[:1].isupper()
                and new[1:2].islower()
            ):
                new = new[0].lower() + new[1:]
            edits.append((start, end, new))
        if edits:
            scenario["amount_range"] = apply_edits(text, edits)


# How many words after a figure may already say what a note adds to it.
SAID_REACH = 4


def _says_next(after: str, said: str) -> bool:
    """Whether the first :data:`SAID_REACH` words of ``after`` include the
    last word of ``said`` (« avant réduction », « vor Kürzung »), accents
    and case aside: « avant toute réduction » says it too."""
    words = fold(said).split()
    if not words:
        return False
    return any(
        word.strip(".,;:()«»\"'") == words[-1]
        for word in fold(after).split()[:SAID_REACH]
    )


def _rate_amount(component: dict[str, Any]) -> float | None:
    rate = component.get("rate")
    return float(rate["amount"]) if rate else None


def _line_text(
    calculation: dict[str, Any],
    component: dict[str, Any],
    language: str,
    rate: str,
) -> str:
    """One line of the calculation's arithmetic, its rates written as
    ``rate``."""
    quantity = format_number(float(component["quantity"]))
    if component.get("quantity_high") is not None:
        quantity = (
            f"{quantity} \N{EN DASH} "
            f"{format_number(float(component['quantity_high']))}"
        )
    return t(
        "calculation.line",
        language,
        label=component.get("label") or "",
        quantity=quantity,
        unit=t(f"calculation.unit.{component.get('unit', 'day')}", language),
        rate=rate,
        result=_money(
            calculation, float(component["low"]), float(component["high"])
        ),
    )


def _calculation_text(calculation: dict[str, Any], language: str) -> str:
    """The calculation's arithmetic, written by the engine: « Tort moral :
    137 jours x CHF 200 [S3] [S7] = CHF 27'400. » per line (with the
    multiplication sign), then the total
    when there are several."""
    lines = []
    for component in calculation["components"]:
        rate = component["rate"]
        low_rate = component.get("low_rate")
        if low_rate and low_rate.get("awarded"):
            # « CHF 100 [S6] [S7] (taux de base), then 200 [S2] »: the low end
            # a base rate the decisions state, the top a rate awarded.
            low_markers = " ".join(
                f"[{i}]" for i in low_rate.get("citations") or []
            )
            high_markers = " ".join(
                f"[{i}]" for i in rate.get("citations") or []
            )
            low_money = _money(
                calculation,
                float(low_rate["amount"]),
                float(low_rate["amount"]),
            )
            high_value = format_number(float(rate["amount"]))
            lines.append(
                _line_text(
                    calculation,
                    component,
                    language,
                    f"{low_money} {low_markers} "
                    f"({t('calculation.base_rate', language)}) "
                    f"\N{EN DASH} {high_value} {high_markers}".strip(),
                )
            )
            continue
        rates = (
            _money(
                calculation, float(low_rate["amount"]), float(rate["amount"])
            )
            if low_rate
            else _money(
                calculation, float(rate["amount"]), float(rate["amount"])
            )
        )
        markers = " ".join(
            f"[{source_id}]"
            for source_id in dict.fromkeys(
                [
                    *rate.get("citations", []),
                    *((low_rate or {}).get("citations") or []),
                ]
            )
        )
        lines.append(
            _line_text(
                calculation, component, language, f"{rates} {markers}".strip()
            )
        )
    if len(lines) > 1:
        lines.append(
            t(
                "calculation.total",
                language,
                result=_money(
                    calculation,
                    float(calculation["low"]),
                    float(calculation["high"]),
                ),
            )
        )
    return " ".join(lines)


def _warn_awards(
    wrongs: Iterable[float],
    sources: CalculationSources,
    calculation: dict[str, Any],
    warn: Callable[..., None],
) -> None:
    """Warn of each wrong figure that is also a sum a read decision awards
    or claims: where it speaks of that decision it stays, elsewhere it is
    the client's and goes (``warn.calculation_figure_is_award``)."""
    held = {value for amounts in sources.amounts.values() for value in amounts}
    for wrong in sorted(wrongs):
        if _among(wrong, held):
            warn(
                "warn.calculation_figure_is_award",
                figure=_money(calculation, wrong, wrong),
            )


def _undetermined(
    stated: _Stated, reasons: list[str], good: list[Pair]
) -> set[float]:
    """The figures an undetermined calculation leaves without ground: the
    model's totals (as written and as its lines make them) and each figure
    of a line not determined, but a rate or a determined line's figure."""
    pairs = [stated.totals]
    if stated.products and all(stated.products):
        pairs.append(
            (
                sum(pair[0] for pair in stated.products if pair),
                sum(pair[1] for pair in stated.products if pair),
            )
        )
    for index, reason in enumerate(reasons):
        if reason:
            pairs += [stated.lines[index], stated.products[index]]
    rights = [value for pair in good for value in pair]
    return {
        value
        for pair in pairs
        if pair
        for value in pair
        if value > 0
        and not _among(value, rights)
        and not _among(value, stated.rates)
    }


def _money(calculation: dict[str, Any], low: float, high: float) -> str:
    """« CHF 27'400 », or « CHF 16'260 - 27'460 » for a range."""
    currency = calculation.get("currency") or "CHF"
    if _close(low, high, 0.0):
        return f"{currency} {format_number(low)}"
    return f"{currency} {format_number(low)} \N{EN DASH} {format_number(high)}"


# One stance per decision -----------------------------------------------------


def one_stance(memo: dict[str, Any], warn: Callable[..., None]) -> None:
    """Warn when a decision the reader found clearly favourable or adverse
    is argued both for and against the client.

    Nothing is deleted: a decision may support one point and defeat
    another, and a sentence citing it often cites other decisions too. A
    ``mixed`` or ``neutral`` decision may stand on both sides.
    """
    sides = memo["arguments"]

    def cited(side: str) -> set[str]:
        ids: set[str] = set()
        for item in sides[side]:
            ids |= {
                source_id
                for source_id in [
                    *marker_ids(item["text"]),
                    *item["citations"],
                ]
                if source_id.startswith("S")
            }
        return ids

    stances = {d["id"]: d.get("stance", "") for d in memo["case_law"]}
    labels = {d["id"]: d.get("citation") or d["id"] for d in memo["case_law"]}
    both = cited("for") & cited("against")
    for source_id in sorted(both, key=lambda i: (len(i), i)):
        if stances.get(source_id) in {"favourable", "adverse"}:
            warn(
                "warn.stance_conflict",
                decision=labels.get(source_id, source_id),
            )


# Deadlines, confidence, issue ids -------------------------------------------------


# A « deadline » that sets no time limit, only says to act at once or that
# none applies (« sans attendre », « umgehend handeln », « keine konkrete
# Frist »), on folded text.
_URGENCY_RE = re.compile(
    r"\b(?:sans attendre|sans tarder|sans delai|immediatement"
    r"|des que possible|au plus vite|aucun delai"
    r"|umgehend|sofort|unverzuglich|so rasch wie moglich"
    r"|so bald wie moglich|keine (?:konkrete |gesetzliche |bestimmte )?frist"
    r"|senza indugio|immediatamente|al piu presto|nessun termine"
    r"|without delay|immediately|as soon as possible"
    r"|no (?:statutory |set )?(?:time limit|deadline))\b"
)


def complete_triggers(memo: dict[str, Any], language: str) -> None:
    """A deadline without the event it runs from says that it must be
    confirmed (next steps, and procedure steps of v2 memos).

    A « deadline » without a figure that only says to act at once, or that
    no time limit applies, is none: it joins the step's action (its details
    for a procedure step) and the deadline is left empty, rather than
    marked as running from an event to confirm (« Keine konkrete Frist aus
    den vorliegenden Quellen; umgehend handeln », four times in the G2 and
    G8 memos of the candidate F measure)."""
    unknown = t("step.trigger_unknown", language)
    for step in [*memo.get("next_steps", []), *memo.get("procedure", [])]:
        deadline = step.get("deadline") or ""
        if "trigger" not in step or not deadline or step["trigger"]:
            continue
        if not re.search(r"\d", deadline) and _URGENCY_RE.search(
            fold(deadline)
        ):
            key = "action" if "action" in step else "details"
            urgency = deadline.strip().rstrip(".")
            text = (step.get(key) or "").strip()
            step[key] = f"{text} ({urgency})" if text else urgency
            step["deadline"] = ""
            if "deadline_short" in step:
                step["deadline_short"] = ""
            continue
        step["trigger"] = unknown


# The memo's reliability is counted from its sources, not declared by the
# writer: over 13 memos the model answered « medium » 13 times.
# Share of the issues a directly relevant decision supports, for « high » and
# below which it is « low ».
RELIABLE_SHARE = 2 / 3
WEAK_SHARE = 1 / 3
# Years after which the newest decision cited no longer shows the practice.
PRACTICE_YEARS = 10


def issue_support(issue: dict[str, Any], decisions: dict[str, Any]) -> str:
    """How well its sources support an issue: ``high`` with a decision cited
    that the reading found directly relevant, ``medium`` with another source,
    ``low`` with none (or when a check already lowered it)."""
    cited = issue.get("citations") or []
    if issue.get("confidence") == "low" or not cited:
        return "low"
    if any(
        decisions[i].get("relevance_level") == "high"
        for i in cited
        if i in decisions
    ):
        return "high"
    return "medium"


def settle_confidence(
    memo: dict[str, Any], forum_canton: str, language: str
) -> None:
    """Set the reliability of each issue and of the memo from its sources.

    An issue's ``confidence`` is :func:`issue_support`. The memo's
    ``assessment.confidence`` is ``high`` when a directly relevant decision
    supports :data:`RELIABLE_SHARE` of the issues, the practice of the forum's
    courts was read (when the question names a forum) and a decision cited is
    less than :data:`PRACTICE_YEARS` old; ``low`` without any decision or
    below :data:`WEAK_SHARE`; else ``medium``. The reason starts with these
    counts and names the issues to consolidate; the writer's own follows.
    """
    decisions = {d["id"]: d for d in memo["case_law"]}
    supports = [issue_support(i, decisions) for i in memo["issues"]]
    for issue, support in zip(memo["issues"], supports, strict=True):
        issue["confidence"] = support
    confidence = (memo.get("assessment") or {}).get("confidence")
    if not confidence:
        return
    reason = str(confidence.get("reason") or "")

    def settle(level: str, notes: list[str]) -> None:
        confidence["level"] = level
        confidence["reason"] = " ".join(
            part
            for part in (*(n for n in notes if n not in reason), reason)
            if part
        )

    if not decisions:
        settle("low", [t("confidence.no_decision", language)])
        return
    total = len(supports)
    direct = supports.count("high")
    share = direct / total if total else 0.0
    notes = [
        t("confidence.issues", language, direct=str(direct), total=str(total))
    ]
    local = [
        d
        for d in decisions.values()
        if d.get("level") == "cantonal" and d.get("canton") == forum_canton
    ]
    canton = canton_name(forum_canton, language) if forum_canton else ""
    if forum_canton and local:
        notes.append(
            t(
                "confidence.forum_practice",
                language,
                canton=canton,
                count=str(len(local)),
                year=max(str(d.get("decision_date") or "")[:4] for d in local)
                or "?",
            )
        )
    elif forum_canton:
        notes.append(
            t("confidence.no_forum_practice", language, canton=canton)
        )
    cited = {i for issue in memo["issues"] for i in issue["citations"]}
    newest = max(
        (
            str(d.get("decision_date") or "")
            for i, d in decisions.items()
            if i in cited
        ),
        default="",
    )
    today = date.today()
    recent = newest[:10] >= f"{today.year - PRACTICE_YEARS}{today:-%m-%d}"
    if newest and not recent:
        notes.append(t("confidence.old_practice", language, year=newest[:4]))
    weak = [
        str(issue.get("question") or "").strip().rstrip(" ?.")
        for issue, support in zip(memo["issues"], supports, strict=True)
        if support != "high" and issue.get("question")
    ]
    if weak and direct:
        notes.append(
            t("confidence.to_consolidate", language, issues=" ; ".join(weak))
        )
    if share < WEAK_SHARE:
        level = "low"
    elif share >= RELIABLE_SHARE and recent and (local or not forum_canton):
        level = "high"
    else:
        level = "medium"
    settle(level, notes)


_ISSUE_ID_RE = re.compile(r"\bI(\d{1,2})\b")
_ISSUE_LIST_RE = re.compile(
    r"\s*\(\s*I\d{1,2}(?:\s*(?:,|/|et|und|e|and)\s*I\d{1,2})*\s*\)"
)
_QUOTES = {"fr": ("« ", " »"), "it": ("«", "»"), "de": ("«", "»")}
TITLE_CHARS = 90


def scrub_issue_ids(
    texts: Iterable[tuple[Callable[[], str], Callable[[str], None]]],
    titles: dict[str, str],
    language: str,
) -> None:
    """Replace the issue ids written in the memo's texts by the issue's
    question (« I3 » becomes « Montant du tort moral »); an id in brackets
    after the words it stands for is removed."""
    opening, closing = _QUOTES.get(language, ('"', '"'))

    def title(match: re.Match[str]) -> str:
        question = titles.get(f"I{match.group(1)}")
        if not question:
            return match.group(0)
        if len(question) > TITLE_CHARS:
            question = question[:TITLE_CHARS].rsplit(" ", 1)[0] + "…"
        return f"{opening}{question.rstrip(' ?.')}{closing}"

    for get, put in texts:
        text = get()
        if not text or not _ISSUE_ID_RE.search(MARKER_RE.sub("", text)):
            continue
        text = _ISSUE_LIST_RE.sub("", text)
        put(_ISSUE_ID_RE.sub(title, text))
