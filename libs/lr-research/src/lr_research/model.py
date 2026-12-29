"""Internal records passed between the pipeline stages."""

from __future__ import annotations

import math

from dataclasses import dataclass, field

from lr_contracts.research import (
    COURT_LEVELS,
    PRACTICE_LEVELS,
    PRACTICE_SHARE,
    CaseLawHit,
    StatuteArticle,
)

# Every level of the case-law sources: the courts, then the practice of
# administrative authorities and private tribunals (not case law).
LEVELS: tuple[str, ...] = (*COURT_LEVELS, *PRACTICE_LEVELS)
RELEVANCE_LEVELS: tuple[str, ...] = ("high", "medium", "low", "none")
STANCES: tuple[str, ...] = ("favourable", "adverse", "mixed", "neutral")
# The 26 cantons and the official languages of their courts, main first.
CANTON_LANGUAGES: dict[str, tuple[str, ...]] = {
    **dict.fromkeys(("GE", "VD", "NE", "JU"), ("fr",)),
    **dict.fromkeys(("FR", "VS"), ("fr", "de")),
    "BE": ("de", "fr"),
    "GR": ("de", "it"),
    "TI": ("it",),
    **dict.fromkeys(
        ("AG AI AR BL BS GL LU NW OW SG SH SO SZ TG UR ZG ZH".split()),
        ("de",),
    ),
}


def is_practice(hit: CaseLawHit) -> bool:
    """Whether ``hit`` was decided by a body that is not a court.

    The Federal Council, an administrative authority or a private arbitral
    or sports tribunal (:data:`~lr_contracts.research.PRACTICE_LEVELS`):
    its decision is practice, not case law.
    """
    return hit.level in PRACTICE_LEVELS


def practice_cap(max_decisions: int) -> int:
    """How many practice decisions a reading set of ``max_decisions`` holds.

    ``PRACTICE_SHARE`` of the budget (rounded down), at least one, so the
    practice of the administration is read when it is relevant but never
    takes most of the places of the court decisions.
    """
    if max_decisions <= 0:
        return 0
    return max(1, math.floor(PRACTICE_SHARE * max_decisions))


@dataclass(frozen=True, slots=True)
class PlannedBasis:
    """A provision the planner thinks may apply, and why.

    ``added`` marks a procedural provision the engine added itself
    (:mod:`lr_research.procedure`): one the statute index lacks is skipped
    without a warning. ``procedural`` marks every provision of the forum's
    procedure the engine requests, added by it or already listed by the
    planner: it keeps its place under the statutes' cap and in the memo,
    cited or not. ``requested`` marks every provision the engine requests,
    procedural or of substance (the claim's own articles, the interest
    rate, the Convention article the plan's searches target), added by it
    or already listed by the planner: it is kept on top of the statutes'
    cap and takes no place of the planner's other references.
    """

    reference: str
    why: str
    added: bool = False
    procedural: bool = False
    requested: bool = False


@dataclass(slots=True)
class PlannedIssue:
    """One legal issue of the research plan.

    ``queries`` searches the Swiss sources for the governing rule and
    supporting decisions, one list per language; ``adverse_queries`` searches
    for decisions that reduced or refused such claims, so the memo can face
    the other side's best authority; ``echr_queries`` searches the ECHR
    source, in English and in French.
    """

    id: str
    question: str
    bases: list[PlannedBasis] = field(default_factory=list)
    queries: dict[str, list[str]] = field(default_factory=dict)
    adverse_queries: dict[str, list[str]] = field(default_factory=dict)
    echr_queries: dict[str, list[str]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Scenario:
    """One state of a fact the answer depends on (``A``: acquittal…)."""

    id: str
    condition: str


@dataclass(frozen=True, slots=True)
class RegimeChange:
    """The date from which the law governing the issues applies.

    Decisions before ``since`` applied the former law and rank lower.
    """

    act: str
    since: str
    provisions: tuple[str, ...] = ()


@dataclass(slots=True)
class Plan:
    """The planner's analysis of the question.

    ``forum_canton`` is the two-letter code of the canton whose courts would
    hear the matter, or ``""`` when the question names none. ``dropped``
    lists what validating the planner's reply left out, one record each
    (``kind``, ``value``, ``reason`` and, for an issue's part, ``issue``;
    :func:`lr_research.planning.validate_plan`), for the memo's
    ``search_trace``.
    """

    language: str
    title: str
    facts: str
    assumptions: list[str]
    missing_facts: list[str]
    issues: list[PlannedIssue]
    procedure: list[str]
    evidence: list[str]
    terminology: list[str] = field(default_factory=list)
    scenarios: list[Scenario] = field(default_factory=list)
    regime_changes: list[RegimeChange] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    forum_canton: str = ""
    dropped: list[dict[str, str]] = field(default_factory=list)


@dataclass(slots=True)
class StatuteEntry:
    """A statute article retrieved for the memo. ``procedural`` marks one
    of the forum's procedural articles the engine requests, added to the
    plan or already in it (:func:`lr_research.procedure.add_procedural_bases`)."""

    article: StatuteArticle
    paragraph: str
    letter: str
    relevance: str
    issues: list[str]
    from_plan: bool
    id: str = ""
    procedural: bool = False


@dataclass(slots=True)
class Candidate:
    """A decision returned by one or more case-law searches.

    ``issues`` lists every issue whose searches found the decision;
    ``strong_issues`` only those where it ranked among the first results of
    its court level. ``contributions`` holds what each search gave it,
    ``best_rank`` its best rank within its level in any search, and
    ``language_factor`` the weight of a decision in another language than
    the question's. ``forum_score`` is its best contribution in any
    search, the ones scoped to the forum canton's courts included: it only
    decides the forum's reserved reading slots, never the decision's rank
    among all decisions; ``forum_own`` is its best contribution in the
    searches of the forum's courts alone. ``twin`` is the Federal Court judgment an ATF was
    published from (one of its ``aliases``) when a search returned it too,
    with its own search passages in ``twin_passages``: the ATF is ranked and
    cited, and the reader also reads the judgment, which holds the facts,
    the considérants not published and the operative part.
    ``cited_by`` counts the other decisions found whose matched passages
    cite it, and ``authority`` is the ranking bonus that earns it
    (``lr_research.authority``).
    """

    hit: CaseLawHit
    order: int
    score: float = 0.0
    issues: list[str] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)
    passages: list[str] = field(default_factory=list)
    adverse_score: float = 0.0
    adverse: bool = False
    leading: bool = False
    chained: bool = False
    strong_issues: list[str] = field(default_factory=list)
    contributions: list[float] = field(default_factory=list)
    best_rank: int = 1_000
    language_factor: float = 1.0
    forum_score: float = 0.0
    forum_own: float = 0.0
    twin: CaseLawHit | None = None
    twin_passages: list[str] = field(default_factory=list)
    cited_by: int = 0
    authority: float = 0.0

    @property
    def key(self) -> tuple[str, str]:
        """The decision's identity: ``(source, record_key)``."""
        return self.hit.source, self.hit.record_key

    @property
    def display(self) -> str:
        """How the decision is named in warnings."""
        return self.hit.citation or self.hit.title or self.hit.record_key


@dataclass(frozen=True, slots=True)
class Amount:
    """A sum a decision states, as extracted and checked.

    ``days`` is the number of days (of detention, of the period) the sum
    compensates when the decision states it; ``basis`` the legal basis the
    court applied (``art. 429 al. 1 let. c CPP``) when stated; ``kind``
    whether the court ``awarded`` it, a party ``claimed`` it, or it is
    ``costs`` (court or party costs, fees, VAT) or ``other`` (a day-fine
    rate, a restitution…: :data:`~lr_contracts.research.AMOUNT_KINDS`);
    ``months`` the number of monthly wages it amounts to when the decision
    says so (« trois mois de salaire »); ``pinpoint`` the considérant that
    holds the sum, found by the engine when there is exactly one.
    """

    amount: float
    currency: str
    unit: str
    context: str
    days: float | None = None
    basis: str = ""
    kind: str = "awarded"
    months: float | None = None
    pinpoint: str = ""


@dataclass(frozen=True, slots=True)
class Point:
    """A rule of practice a decision states, with its verified quote."""

    rule: str
    quote: str
    pinpoint: str


@dataclass(slots=True)
class ReadDecision:
    """What the reading stage learnt from one decision.

    ``facts`` states the facts that make it comparable (or not) with the
    client's matter; ``former_law_note`` the provision that changed since
    and the date (``art. 429 CPP, 1.1.2024``) when ``former_law`` is set;
    ``dropped`` counts the quotes, points and amounts the checks removed;
    ``amounts_found`` the amounts the reader gave, before the cap of
    :data:`lr_research.reading.MAX_AMOUNTS` and the checks;
    ``published_text`` is the ATF alone when ``source_text`` also holds the
    full judgment it was published from, else ``""``.
    """

    candidate: Candidate
    ok: bool
    holding: str
    relevance: str
    relevance_level: str
    stance: str
    pinpoint: str
    quote: str
    quote_verified: bool
    amounts: list[Amount]
    issues: list[str]
    source_text: str
    warnings: list[str] = field(default_factory=list)
    points: list[Point] = field(default_factory=list)
    cited: list[str] = field(default_factory=list)
    former_law: bool = False
    outcome: str = ""
    id: str = ""
    facts: str = ""
    former_law_note: str = ""
    dropped: int = 0
    amounts_found: int = 0
    published_text: str = ""
