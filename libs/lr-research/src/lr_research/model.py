"""Internal records passed between the pipeline stages."""

from __future__ import annotations

from dataclasses import dataclass, field

from lr_contracts.research import CaseLawHit, StatuteArticle

LEVELS: tuple[str, ...] = ("federal", "cantonal", "international")
RELEVANCE_LEVELS: tuple[str, ...] = ("high", "medium", "low", "none")
STANCES: tuple[str, ...] = ("favourable", "adverse", "mixed", "neutral")


@dataclass(frozen=True, slots=True)
class PlannedBasis:
    """A provision the planner thinks may apply, and why."""

    reference: str
    why: str


@dataclass(slots=True)
class PlannedIssue:
    """One legal issue of the research plan.

    ``queries`` searches for the governing rule and supporting decisions;
    ``adverse_queries`` searches for decisions that reduced or refused such
    claims, so the memo can face the other side's best authority.
    """

    id: str
    question: str
    bases: list[PlannedBasis] = field(default_factory=list)
    queries: dict[str, list[str]] = field(default_factory=dict)
    adverse_queries: dict[str, list[str]] = field(default_factory=dict)


@dataclass(slots=True)
class Plan:
    """The planner's analysis of the question."""

    language: str
    title: str
    facts: str
    assumptions: list[str]
    missing_facts: list[str]
    issues: list[PlannedIssue]
    procedure: list[str]
    evidence: list[str]


@dataclass(slots=True)
class StatuteEntry:
    """A statute article retrieved for the memo."""

    article: StatuteArticle
    paragraph: str
    letter: str
    relevance: str
    issues: list[str]
    from_plan: bool
    id: str = ""


@dataclass(slots=True)
class Candidate:
    """A decision returned by one or more case-law searches."""

    hit: CaseLawHit
    order: int
    score: float = 0.0
    issues: list[str] = field(default_factory=list)
    queries: list[str] = field(default_factory=list)
    passages: list[str] = field(default_factory=list)
    adverse_score: float = 0.0
    adverse: bool = False
    leading: bool = False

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
    """A sum a court awarded, as extracted and checked."""

    amount: float
    currency: str
    unit: str
    context: str
    category: str


@dataclass(slots=True)
class ReadDecision:
    """What the reading stage learnt from one decision."""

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
    id: str = ""


@dataclass(frozen=True, slots=True)
class AmountGroup:
    """Amounts of one kind across the decisions read."""

    category: str
    unit: str
    currency: str
    values: tuple[float, ...]
    decision_ids: tuple[str, ...]
    contexts: tuple[str, ...]
