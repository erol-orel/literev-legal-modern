"""Contracts shared by the legal research assistant and its data sources.

The research engine (``lr_research``) only talks to the outside world through
the ports below (three required, the semantic case-law search and the
doctrine optional), so it can run against Elasticsearch and an LLM in the
app, and against in-memory fakes in tests. See ``docs/legal-research.md``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import (
    Any,
    Iterable,
    Literal,
    Protocol,
    Sequence,
    runtime_checkable,
)

CourtLevel = Literal[
    "federal", "cantonal", "international", "administrative", "arbitration"
]
# Levels of the courts, whose decisions are case law.
COURT_LEVELS: tuple[CourtLevel, ...] = ("federal", "cantonal", "international")
# Levels of bodies that are not state courts: governments and administrative
# authorities (``administrative``: the Federal Council, federal offices and
# commissions, cantonal governments and departments) and private arbitral and
# sports tribunals (``arbitration``). Their decisions are practice, not case
# law, and must never be presented as such.
PRACTICE_LEVELS: tuple[CourtLevel, ...] = ("administrative", "arbitration")
# Share of a case-law search, or of the decisions read, that practice may
# take on top of (search) or within (reading) the court decisions.
PRACTICE_SHARE = 0.25

# Shape of the research memo (docs/legal-research.md, "Memo (result)"),
# shared by the engine that writes it and the tools that score it.
# What a sum stated in a decision is: allowed by the court, asked by a party
# and not allowed, court or party costs (fees, VAT), or something else. Only
# ``awarded`` sums are comparables for a client's claim.
AmountKind = Literal["awarded", "claimed", "costs", "other"]
AMOUNT_KINDS: tuple[AmountKind, ...] = ("awarded", "claimed", "costs", "other")
# At most this many legal issues, scenarios (open facts) and next steps.
MEMO_MAX_ISSUES = 4
MEMO_MAX_SCENARIOS = 3
MEMO_MAX_NEXT_STEPS = 5


@dataclass(frozen=True, slots=True)
class CaseLawHit:
    """One decision returned by a case-law search.

    ``source`` is the Elasticsearch index (source key) and ``record_key`` the
    decision's id inside it; together they identify the decision. ``level``
    is one of :data:`COURT_LEVELS`, or of :data:`PRACTICE_LEVELS` for a
    decision of an administrative authority or a private tribunal.
    ``passages`` holds the excerpts that matched the query, best first.
    ``canton`` is the two-letter canton code, ``CH`` for federal courts and
    empty for international courts or when unknown. ``aliases`` lists the
    other citations of the same judgment: the docket number a leading
    decision (ATF / BGE / DTF) was published from (``6B_478/2016``), so the
    engine ranks and cites the ATF and its Federal Court docket as one
    decision, the ATF, and reads the docket's own content with it.
    ``truncated`` tells that the source holds the text cut short (a decision
    entscheidsuche.ch publishes truncated whose original could not be read):
    a copy of the same decision with the whole text is preferred.
    ``respondents`` lists the respondent States of an ECtHR case (ISO
    codes, ``CHE``) and ``key_case`` tells that the Court lists it as a key
    case (HUDOC importance 1), when the backend gives them.
    """

    source: str
    record_key: str
    court: str
    level: CourtLevel
    citation: str
    decision_date: str | None
    language: str
    title: str
    summary: str
    url: str
    score: float
    passages: tuple[str, ...] = ()
    canton: str = ""
    aliases: tuple[str, ...] = ()
    truncated: bool = False
    respondents: tuple[str, ...] = ()
    key_case: bool = False


@dataclass(frozen=True, slots=True)
class SearchReport:
    """How the backend answered one case-law search.

    ``failed_shards`` of the ``total_shards`` searched returned nothing (the
    hits are partial when it is not 0), ``retried`` counts the rounds the
    search was sent again after the backend rejected it for load, and
    ``failed_levels`` names the court levels (:data:`COURT_LEVELS` or
    :data:`PRACTICE_LEVELS`) that could not be searched at all.
    """

    failed_shards: int = 0
    total_shards: int = 0
    retried: int = 0
    failed_levels: tuple[str, ...] = ()


class CaseLawHits(list[CaseLawHit]):
    """The hits of one search, with the backend's :class:`SearchReport`.

    ``CaseLawSearchPort.search`` may return one instead of a plain list, so
    the engine can record how each search went (partial results, retries)
    in the memo's ``search_trace``; a plain list reports nothing.
    """

    __slots__ = ("report",)

    def __init__(
        self,
        hits: Iterable[CaseLawHit] = (),
        report: SearchReport | None = None,
    ) -> None:
        super().__init__(hits)
        self.report = report if report is not None else SearchReport()


class ReplyTruncated(ValueError):
    """The model's reply was cut off at the output limit.

    ``LLMPort.complete_json`` raises it, rather than a plain ``ValueError``,
    when it knows the reply is not a JSON object because the model ran out
    of output tokens (finish reason ``length``), so the engine can record
    the truncation.
    """


@dataclass(frozen=True, slots=True)
class StatuteParagraph:
    """One paragraph (alinéa / Absatz / capoverso) of a statute article."""

    number: str
    text: str
    letters: tuple[tuple[str, str], ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class StatuteArticle:
    """One article of a Swiss act, federal or cantonal, in one language.

    ``sr`` is the Classified Compilation number (``312.0`` for the CPP) and
    ``act_abbr`` the abbreviation in ``lang`` (``CPP`` / ``StPO`` / ``CPP``).
    ``article`` is the article number as written (``429``, ``5a``).
    ``section_path`` holds the titles and marginal notes above the article,
    outermost first. ``version_date`` and ``valid_until`` bound the
    consolidated version the text comes from; ``valid_until`` is empty when
    no end date is known. ``canton`` is the two-letter code of a cantonal
    act's canton (``GE``), whose ``sr`` is then the canton's systematic
    number (``E 4 10``); it is empty for federal law.
    """

    sr: str
    act_abbr: str
    act_title: str
    lang: str
    article: str
    heading: str
    text: str
    url: str
    version_date: str = ""
    paragraphs: tuple[StatuteParagraph, ...] = ()
    section_path: tuple[str, ...] = ()
    valid_until: str = ""
    canton: str = ""


@runtime_checkable
class CaseLawSearchPort(Protocol):
    """Full-text search over the case-law indexes.

    ``size`` is the total number of court decisions across all court levels
    (:data:`COURT_LEVELS`). Decisions of the :data:`PRACTICE_LEVELS` come
    after them, at most :data:`PRACTICE_SHARE` of ``size`` more (rounded
    up), so they never take the place of a court decision. Languages
    are a preference, not a filter: decisions with a missing or unreliable
    language tag are still returned. ``search`` must raise (not return an
    empty list) when the search backend is unavailable, so an outage is never
    mistaken for "no relevant case law".

    ``cantons`` restricts the search to the cantonal courts of these cantons
    (two-letter codes, within ``sources``): the forum's own practice.
    ``require_most_terms`` asks for decisions containing most of the query's
    terms rather than any of them; the engine sets it for the planner's Swiss
    keyword queries (an article and a few terms of art). ``levels``, when
    given, restricts the search to the sources of these levels (the engine
    leaves the ECtHR out of its Swiss keyword searches, which it searches on
    its own); the engine passes it only when it restricts. ``search`` may
    return :class:`CaseLawHits` to report partial results and retries.
    """

    def search(
        self,
        query: str,
        *,
        languages: Sequence[str] = (),
        sources: Sequence[str] | None = None,
        size: int = 20,
        cantons: Sequence[str] | None = None,
        require_most_terms: bool = False,
        levels: Sequence[CourtLevel] | None = None,
    ) -> list[CaseLawHit]: ...

    def fetch_text(self, source: str, record_key: str) -> str: ...


@runtime_checkable
class SimilarCaseLawPort(Protocol):
    """Semantic (dense) search for decisions close in meaning to a text.

    Optional: the engine runs on :class:`CaseLawSearchPort` alone when it
    has none. ``similar`` answers a batch of natural-language ``texts`` (an
    issue with the facts, a whole question) at once, so an adapter embeds
    them in one call: for each text, in order, up to ``size`` court
    decisions (:data:`COURT_LEVELS`, never practice) whose passages are
    closest in meaning, best first within each court level, with those
    passages in ``passages``. ``score`` orders decisions of one court level
    only. Matching crosses languages; ``languages`` only
    drops decisions tagged with another known language, as ``search`` does.
    Sources without a semantic index are skipped. ``similar`` raises when
    the embedding model or the backend is unavailable; the engine then
    carries on with the keyword searches.
    """

    def similar(
        self,
        texts: Sequence[str],
        *,
        languages: Sequence[str] = (),
        sources: Sequence[str] | None = None,
        size: int = 20,
    ) -> list[list[CaseLawHit]]: ...


@runtime_checkable
class StatutePort(Protocol):
    """Lookup and search over the statute indexes.

    ``get`` takes an act's abbreviation or systematic number; a cantonal
    act is designated by its canton's number (``E 4 10``) or by its
    abbreviation followed by the canton (``LPA/GE``, ``LPA-GE``), a bare
    abbreviation always meaning federal law. ``search`` searches federal
    law, and with ``canton`` (a two-letter code) that canton's law too, one
    article of each in turn; a canton without a statute index adds nothing.
    """

    def get(
        self, act: str, article: str, *, lang: str
    ) -> StatuteArticle | None: ...

    def search(
        self, query: str, *, lang: str, size: int = 10, canton: str = ""
    ) -> list[StatuteArticle]: ...


@dataclass(frozen=True, slots=True)
class DoctrinePassage:
    """One margin paragraph of a commentary on a statute article.

    ``key`` identifies the paragraph in its source (``source`` is
    ``onlinekommentar``); ``sr`` and ``article`` are the statute article
    the passage was found for, ``act`` and ``title`` the commentary's own
    abbreviation and title in ``language`` (``DBG``, ``Art. 14 DBG``).
    ``number`` is the margin number (``N. 12``) and ``text`` the
    paragraph's words, footnotes left out. ``citation`` is the short
    citation the commentary suggests with that number
    (``OK-Bentele/Hongler, Art. 14 DBG N. 12``), ``citation_long`` the full
    one. ``url`` opens the commentary at the paragraph. ``licence`` names
    the licence the text is published under (``CC BY 4.0``), whose
    attribution renderers must show; ``translated`` tells that ``text``
    is the platform's machine translation, not the authors' own words.
    """

    source: str
    key: str
    sr: str
    article: str
    act: str
    title: str
    number: str
    text: str
    language: str
    citation: str
    citation_long: str = ""
    authors: tuple[str, ...] = ()
    editors: tuple[str, ...] = ()
    url: str = ""
    date: str = ""
    licence: str = ""
    licence_url: str = ""
    translated: bool = False
    headings: tuple[str, ...] = ()
    score: float = 0.0


@runtime_checkable
class DoctrinePort(Protocol):
    """Commentaries (doctrine) on statute articles.

    Optional: the engine writes memos without doctrine when it has none.
    ``passages`` returns, best first, up to ``size`` margin paragraphs of
    the commentaries on article ``article`` of the act with SR number
    ``sr`` that match ``query`` best (BM25), read in ``lang`` when the
    commentary exists in that language and returned in the language the
    commentary was written in; an empty list when no commentary covers the
    article. It raises when the backend is unavailable; the engine then
    carries on without doctrine.
    """

    def passages(
        self, sr: str, article: str, query: str, *, lang: str, size: int = 3
    ) -> list[DoctrinePassage]: ...


@runtime_checkable
class LLMPort(Protocol):
    """Chat model used by the research engine.

    ``complete_json`` must return the parsed JSON object the model produced
    and raise ``ValueError`` when the reply is not a JSON object
    (:class:`ReplyTruncated` when it was cut off at the output limit).
    """

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> dict[str, Any]: ...

    def complete_text(
        self,
        *,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> str: ...
