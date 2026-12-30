"""Public configuration objects of the research engine.

``ResearchPorts`` bundles the outside-world ports from
``lr_contracts.research``; ``ResearchOptions`` tunes a run; ``ResearchError``
is the single exception type ``run_research`` raises.
"""

from __future__ import annotations

from dataclasses import dataclass

from lr_contracts.research import (
    CaseLawSearchPort,
    LLMPort,
    SimilarCaseLawPort,
    StatutePort,
)

# Pipeline stages with their progress range ``(stage, start, end)``.
STAGES: tuple[tuple[str, int, int], ...] = (
    ("planning", 0, 15),
    ("statutes", 15, 30),
    ("case_law", 30, 55),
    ("reading", 55, 80),
    ("writing", 80, 95),
    ("verifying", 95, 100),
)


@dataclass(frozen=True, slots=True)
class ResearchPorts:
    """The ports the engine talks to.

    Parameters
    ----------
    case_law
        Full-text search over the case-law indexes.
    statutes
        Lookup and search over the statute index.
    llm
        Chat model returning JSON objects.
    similar_case_law
        Semantic search for decisions close in meaning to the issues and the
        question (the dense leg of the case-law stage), or ``None`` to find
        decisions with the keyword searches alone.
    """

    case_law: CaseLawSearchPort
    statutes: StatutePort
    llm: LLMPort
    similar_case_law: SimilarCaseLawPort | None = None


@dataclass(frozen=True, slots=True)
class ResearchOptions:
    """Tuning knobs for one research run.

    Parameters
    ----------
    sources
        Case-law source keys to search; ``None`` (or empty) searches every
        source the case-law port knows. Passing the explicit list also makes
        ``search_trace.sources_without_results`` complete.
    languages
        Query languages for the Swiss sources (``fr``, ``de``, ``it``).
    include_international
        Also query the ECHR source (``echr``) in English.
    max_decisions
        Number of decisions read in depth.
    per_level_min
        Keep at least this many federal, cantonal and international decisions
        when the search found them (no minimum for administrative practice
        and arbitration, whose share is capped instead).
    max_workers
        Concurrent searches and LLM reads.
    parent_context
        Previous question and memo summary when this run is a follow-up.
        It is context only: never treated as a source.
    context_tokens
        Context window of the chat model (or the part of it the deployment
        is willing to pay for). The writing brief is trimmed so that it and
        the memo fit; the Django runner sets it from the configured model.
    after_reading_reads
        Decisions read at most by the search after reading, for the issues
        still without a source once the reading is done
        (``lr_research.after_reading``), on top of ``max_decisions``; 0
        turns that round off.
    lawyer_reads
        Decisions the lawyer chose to read (source, record key, citation),
        read first, beyond ``max_decisions`` if need be
        (:func:`lr_research.lawyer.lawyer_first`).
    known_reads
        Decisions the memo being updated judged highly relevant (source,
        record key, citation), read again beside the engine's choice
        (:func:`lr_research.lawyer.keep_known`).
    lawyer_excluded
        Decisions the lawyer set aside (source, record key): no search
        returns them (:class:`lr_research.lawyer.ExcludingCaseLaw`).
    time_limit_s
        Seconds the run may take (the job enforces its own limit); the
        search after reading is skipped when less than
        ``after_reading.AFTER_READING_RESERVE_S`` of it would be left.
        ``None``: no limit.
    """

    sources: tuple[str, ...] | None = None
    languages: tuple[str, ...] = ("fr", "de", "it")
    include_international: bool = True
    max_decisions: int = 12
    per_level_min: int = 2
    max_workers: int = 4
    parent_context: str = ""
    context_tokens: int = 32768
    after_reading_reads: int = 4
    lawyer_reads: tuple[tuple[str, str, str], ...] = ()
    lawyer_excluded: tuple[tuple[str, str], ...] = ()
    known_reads: tuple[tuple[str, str, str], ...] = ()
    time_limit_s: float | None = None


class ResearchError(Exception):
    """A research run failed at ``stage``.

    Parameters
    ----------
    stage
        Pipeline stage that failed (one of the names in ``STAGES``).
    message
        Human-readable explanation, in the question's language when known.
    """

    stage: str

    def __init__(self, stage: str, message: str) -> None:
        super().__init__(message)
        self.stage = stage
        self.message = message

    def __str__(self) -> str:
        return self.message

    def __reduce__(self) -> tuple[type[ResearchError], tuple[str, str]]:
        return (ResearchError, (self.stage, self.message))
