"""Case-law stage: run the planned searches, merge, rank and select.

Every query runs in its own language against the Swiss sources (and, in
English and French, against the ECHR). Each issue's searches of the forum
canton's courts run first and are never cut by ``MAX_SEARCHES``; the other
searches share that budget by language (``lr_research.search_budget``).
Hits are merged by ``(source, record_key)``,
except that an ATF and the Federal Court docket it was published from (its
``aliases``) are one decision, kept under the ATF. Each search gives a
decision a rank-based contribution, computed within its court level; a
decision's retrieval score blends its best contribution with the mean of
its ``FUSION_DEPTH`` best (``BEST_SHARE``), so being returned by many
searches cannot outweigh ranking high in a few, nor first in one. That
matters because
the language pools differ in size: a small pool (few Italian decisions)
returns the same decisions to every query of its language, and summing
contributions would let them crowd out the leading decisions of a larger
pool. A small bonus goes to decisions ranking high for several issues;
decisions in another language than the question's (leading ones excepted)
then keep ``OTHER_LANGUAGE_FACTOR`` of their score; leading decisions (ATF /
BGE / DTF, ECtHR Grand Chamber) get a bonus, and so do the decisions the
decisions found keep citing (``lr_research.authority``, which also adds the
most cited of them when no search found them; that bonus is weighed by the
same factors as the score). Decisions of administrative authorities and
private tribunals (``model.PRACTICE_LEVELS``: practice, not case law) keep
``PRACTICE_FACTOR`` of theirs, so they rank below the court decisions ranked
as high in their own searches.

The selection keeps ``max_decisions``: the best decision of every issue,
the minimum per court level, the leading decisions that rank among the
first three of some search, the forum's (below), some adverse authority,
then the best remaining ones. Leading decisions take at most
``LEADING_SHARE`` of the budget and decisions in another language than the
question's at most ``OTHER_LANGUAGE_SHARE``, unless nothing else is left: the
budget goes to the question's language and the leading decisions, with room
for the courts' practice. When the question names the forum canton, up to ``FORUM_MIN``
decisions of its courts are read too; the searches scoped to the forum only
count for those slots, so they never lift a decision above the others.
Practice decisions never take more than ``model.practice_cap`` of the
reading set, have no minimum of their own and come after the court
decisions for an issue's first slot.

With a :class:`~lr_contracts.research.SimilarCaseLawPort` (the dense leg),
the keyword searches are joined by semantic ones: one per issue (its
statement and the facts) and one for the whole question
(:func:`similar_searches`), answered in one call. Their hits enter the same
merge as one more search each, with the same rank-based contribution (times
``SIMILAR_WEIGHT``), attributed to their issue, so a decision that shares no
word with the keyword queries can still be read. The dense leg fails open: an
error leaves the keyword searches' results as they are.
"""

from __future__ import annotations

import dataclasses
import logging
import math
import re

from collections.abc import Callable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any, Literal

from lr_contracts.research import (
    COURT_LEVELS,
    PRACTICE_LEVELS,
    CaseLawHit,
    CaseLawHits,
    CaseLawSearchPort,
    SearchReport,
    SimilarCaseLawPort,
)
from lr_fedlex.catalogue import find_act

from .citations import alias_keys, decision_keys
from .duplicates import merge_duplicates
from .i18n import t
from .mentions import act_key, issue_queries, named_articles
from .model import (
    CANTON_LANGUAGES,
    Candidate,
    Plan,
    PlannedIssue,
    is_practice,
    practice_cap,
)
from .search_budget import query_stems
from .text import fold

logger = logging.getLogger(__name__)

# Source keys searched with the English queries.
INTERNATIONAL_SOURCES: tuple[str, ...] = ("echr",)

# Court decisions a search keeps, shared round-robin by court level (about
# 13 per level). Measured on the server (9 plans, 41 gold decisions): 40
# against 20 read one more gold decision and put three more in the
# chooser's pool, for about 10 % more time.
SEARCH_SIZE = 40
# Keyword searches run at most, shared by language
# (``search_budget.budget_searches``); the forum searches (``FORUM_QUERIES``
# per issue at most) come on top. The keyword searches beyond the cap are
# reported as dropped. On the server (9 plans, 41 gold decisions, runs
# repeatable), 96 against 60 found 35 gold decisions against 32, pooled 23
# against 22 (MRR 0.24 against 0.22) and dropped 174 searches against 430,
# for about twice the search time.
MAX_SEARCHES = 96
# An issue's first queries in a language of the forum's courts, each also
# run on those courts alone. Replayed on stored G1 and G7 runs, four queries
# and an adverse one ranked the forum's gold decisions lower among the
# forum's (ACJC/1388/2025 11th instead of 2nd), as did ranking the forum's
# decisions by the fusion of their ranks among the forum's (13th).
FORUM_QUERIES = 2
# The leading decisions' own series: each issue's first query in the
# question's language runs there too, never cut by the budget. Research 218
# relied on art. 336b CO and never read ATF 149 III 304, the leading case on
# the objection it requires: run on every court, the query ranked it below
# dozens of cantonal decisions.
LEADING_SOURCES: tuple[str, ...] = ("atf",)
LEADING_QUERIES = 1
# A search contributes (RANK_K + 1) / (RANK_K + 1 + rank): 1.0 for the first
# decision of a court level, about 0.5 for the seventh.
RANK_K = 5
# The retrieval score is BEST_SHARE of the best contribution plus the rest
# of the mean of the FUSION_DEPTH best: a decision one precise search ranks
# first is not drowned by decisions ranked mid-list by many searches. On the
# server, 9 of 41 gold decisions were ranked high by one search and fused
# low. On the local G1 replay, 0.25 read 5 of 11 gold decisions, 0.5 four
# and 0 (the plain mean) five, the first five ranks holding four of them.
FUSION_DEPTH = 3
BEST_SHARE = 0.25
# Ranking within the first STRONG_RANK + 1 of a level ties a decision to the
# issue the search was for.
STRONG_RANK = 4
ISSUE_BONUS = 0.1
MAX_ISSUE_BONUS = 0.3
LEADING_BONUS = 0.25
# A leading decision ranking within the first LEADING_TOP_RANK + 1 of a
# search, and scoring at least LEADING_FLOOR of the best decision's score, is
# read (up to LEADING_SHARE of the reading budget). The floor keeps out a
# leading decision that ranks first only because a search matched little.
LEADING_TOP_RANK = 2
LEADING_FLOOR = 0.5
LEADING_SHARE = 0.5
OTHER_LANGUAGE_FACTOR = 0.8
# Share of its score a decision of an administrative authority or a private
# tribunal keeps: practice, not case law, it ranks below the court decisions
# ranked as high in their own searches.
PRACTICE_FACTOR = 0.7
# Decisions in another language than the question's (leading ones
# excepted) take at most this share of the reading budget.
OTHER_LANGUAGE_SHARE = 0.25
# Languages the decisions are reliably tagged with.
TAGGED_LANGUAGES = frozenset({"fr", "de", "it", "en"})
ADVERSE_MIN = 2
# Per-level quotas only take decisions scoring at least this share of the best
# decision's score.
SCORE_FLOOR = 0.25
FORMER_LAW_FACTOR = 0.5
# The levels whose contributions in a search are weighted by their best
# score against the best of the Swiss courts' (at most 1): the first hit of
# the small ECtHR level scored as much as the first ATF, however poorly it
# matched (audit S1); () turns it off.
SCORE_WEIGHTED_LEVELS: tuple[str, ...] = (
    "international",
    "administrative",
    "arbitration",
)
_SWISS_COURT_LEVELS = ("federal", "cantonal")
# The Swiss keyword searches (rule and adverse) search every level but the
# ECtHR's, which the ECHR searches cover: in a French search it took a third
# of the SEARCH_SIZE hits, leaving about 13 to the federal and to the
# cantonal courts against 20 in German or Italian (audit S2). False lets
# them search the ECtHR too.
SWISS_SEARCHES_WITHOUT_ECHR = True
SWISS_SEARCH_LEVELS = tuple(
    level
    for level in (*COURT_LEVELS, *PRACTICE_LEVELS)
    if level != "international"
)
# A Grand Chamber case is a leading decision only against Switzerland or
# when the Court lists it as a key case; False makes every one leading
# (audit S1).
GRAND_CHAMBER_SWISS_OR_KEY = True
# Each regime change demotes only the decisions dated before its own date
# whose issues are all on its act (an act the catalogue knows); False
# demotes every decision dated before the latest change (audit C2; the
# replay compares both with --set).
REGIME_CHANGES_BY_ACT = True
# A plan's queries are one search when their stems, numbers kept, are the
# same (search_budget.query_stems): numbers of one or two digits were
# dropped, so « art. 29 Cst » and « art. 9 Cst » merged and the second
# search was lost (audit 2-F8). False keeps the words longer than two
# letters only.
QUERY_KEY_STEMS = True
# Share of the reading budget kept for the decisions of the forum canton's
# courts: the practice the judge will follow (how its courts apply the rule,
# the amounts they award, their procedure), beside the Federal Court's
# principles. Only the decisions whose forum score clears the score floor
# (of the best raw score, without bonuses) count, so a forum with little on
# the point leaves its slots to the others (:func:`forum_reads`). Research
# 219 and 220 read 7 and 2 of the forum's decisions with a fixed minimum of
# 2, the model choosing the rest among a pool where the forum had 12 places
# of 66: the forum's share depended on the model's draw.
FORUM_SHARE = 1 / 3
# A similar search (the dense leg) contributes what a keyword search would at
# the same rank, times this weight. Its texts are cut (at a word) to these
# lengths in characters before they are embedded: the facts added to each
# issue's statement, and an issue's statement or the whole question.
SIMILAR_WEIGHT = 1.0
SIMILAR_FACTS_CHARS = 800
SIMILAR_TEXT_CHARS = 2000

_LEADING_RE = re.compile(
    r"\b(?:ATF|BGE|DTF)\s+\d{1,3}\s+(?:I[AV]?|II|III|IV|V)\b", re.IGNORECASE
)
_GRAND_CHAMBER_RE = re.compile(
    r"\[GC\]|grand(?:e)?\s+cham|gro(?:ß|ss)e\s+kammer|grande\s+camera",
    re.IGNORECASE,
)
# A case against Switzerland, by its title: « X v. Switzerland », « X c.
# Suisse », « X gegen die Schweiz », « X c. Svizzera ».
_SWISS_RESPONDENT_RE = re.compile(
    r"\b(?:v\.|c\.|gegen)\s+(?:the\s+|la\s+|die\s+)?"
    r"(?:Switzerland|Suisse|Schweiz|Svizzera)\b",
    re.IGNORECASE,
)
_TAG_RE = re.compile(r"</?(?:em|mark|b|strong|i|span)(?:\s[^>]*)?>", re.I)


SearchKind = Literal["keyword", "forum", "leading", "similar", "after_reading"]


@dataclass(frozen=True, slots=True)
class Search:
    """One case-law query to run.

    ``kind`` is ``keyword`` for the planner's keyword queries (rule,
    adverse and ECHR), ``forum`` for a keyword query run only on the
    courts of the forum canton (``cantons``), ``leading`` for a keyword
    query run only on the leading decisions (``LEADING_SOURCES``), ``similar``
    for a semantic
    search of the dense leg, whose ``query`` is the natural-language text
    embedded and whose ``issues`` are empty for the whole question, and
    ``after_reading`` for a keyword query written after the reading for an
    issue still without a source (``lr_research.after_reading``), run as a
    rule query is.
    """

    language: str
    query: str
    sources: tuple[str, ...] | None
    issues: tuple[str, ...]
    adverse: bool
    kind: SearchKind = "keyword"
    cantons: tuple[str, ...] = ()


@dataclass(slots=True)
class CaseLawResult:
    """Outcome of the case-law stage.

    ``searches`` lists the searches run, the ``after_reading`` ones after the
    others (``lr_research.after_reading`` adds them after the reading) and the
    ``similar`` ones (the dense leg) last; ``dropped`` the keyword searches
    that ``MAX_SEARCHES`` (or the search after reading's own cap) left out;
    ``results`` each search's hits, in the order
    of ``searches`` (empty for a failed one), and ``outcomes`` how each
    went (:func:`search_outcome`). ``chooser`` says who chose the decisions
    to read (:func:`lr_research.choosing.choose_decisions`): ``model``,
    ``fallback:<error type>`` or ``ranking`` (nothing to choose from), and
    ``forum_chooser`` the same for the forum canton's slots (empty without
    any); ``lawyer`` what became of the decisions the lawyer chose
    (:func:`lr_research.lawyer.lawyer_first`), empty without any;
    ``known`` what became of the decisions of the memo being updated
    (:func:`lr_research.lawyer.keep_known`).
    """

    selected: list[Candidate]
    ranked: list[Candidate]
    searches: list[Search]
    sources_searched: list[str]
    sources_without_results: list[str]
    warnings: list[str] = field(default_factory=list)
    dropped: list[Search] = field(default_factory=list)
    results: list[list[CaseLawHit]] = field(default_factory=list)
    outcomes: list[dict[str, Any]] = field(default_factory=list)
    chooser: str = ""
    forum_chooser: str = ""
    lawyer: dict[str, Any] = field(default_factory=dict)
    known: dict[str, Any] = field(default_factory=dict)


class SearchUnavailable(Exception):
    """Every case-law search failed."""


def is_leading(hit: CaseLawHit) -> bool:
    """Whether ``hit`` is a leading decision (ATF series, ECtHR GC).

    With ``GRAND_CHAMBER_SWISS_OR_KEY``, a Grand Chamber case counts only
    against Switzerland (:func:`against_switzerland`) or when the Court
    lists it as a key case: long Grand Chamber judgments against other
    States, which hold every query word, topped the pool of Swiss questions
    (G1: *Demirtaş c. Turquie [GC]* second, ATF 143 IV 339 sixth).
    """
    if hit.source == "atf" or _LEADING_RE.search(hit.citation or ""):
        return True
    if hit.level == "international":
        text = " ".join((hit.citation or "", hit.title or "", hit.court or ""))
        if not _GRAND_CHAMBER_RE.search(text):
            return False
        return (
            not GRAND_CHAMBER_SWISS_OR_KEY
            or hit.key_case
            or against_switzerland(hit)
        )
    return False


def against_switzerland(hit: CaseLawHit) -> bool:
    """Whether ``hit`` is an ECtHR case against Switzerland: by its
    ``respondents`` when the backend gives them, else by its title."""
    if hit.respondents:
        return "CHE" in hit.respondents
    text = " ".join((hit.citation or "", hit.title or ""))
    return bool(_SWISS_RESPONDENT_RE.search(text))


def clean_passage(text: str) -> str:
    """Strip highlight markup and collapse whitespace."""
    return re.sub(r"[ \t]+", " ", _TAG_RE.sub("", text or "")).strip()


def canton_of(hit: CaseLawHit) -> str:
    """Return the decision's canton.

    The hit's ``canton`` wins when set; otherwise federal decisions are
    ``CH``, international ones have none, and cantonal ones take the canton
    prefix of their source key (``vd_tc`` → ``VD``) when it is one.
    """
    if hit.canton:
        return hit.canton
    if hit.level == "federal":
        return "CH"
    if hit.level == "cantonal":
        prefix = hit.source.split("_", 1)[0].upper()
        return prefix if prefix in CANTON_LANGUAGES else ""
    return ""


def forum_reads(
    ranked: list[Candidate], forum: str, max_decisions: int
) -> int:
    """The reading slots kept for the forum canton's courts.

    ``FORUM_SHARE`` of ``max_decisions`` (rounded, at least one when there
    is a forum), never more than the forum's decisions whose
    ``forum_score`` reaches ``SCORE_FLOOR`` of the best raw score of all
    decisions (raw scores on both sides: bonuses would put the floor out of
    a forum decision's reach). None without a forum.
    """
    if not forum or max_decisions <= 0:
        return 0
    floor = SCORE_FLOOR * max((c.score for c in ranked), default=0.0)
    above = sum(
        1
        for candidate in forum_decisions(ranked, forum, skip=set())
        if candidate.forum_score >= floor
    )
    return min(max(1, round(FORUM_SHARE * max_decisions)), above)


def forum_decisions(
    ranked: list[Candidate], forum: str, *, skip: set[tuple[str, str]]
) -> list[Candidate]:
    """The forum canton's court decisions a search found, best first.

    Parameters
    ----------
    ranked
        Candidates, best first.
    forum
        The forum canton's code (``""``: none).
    skip
        Keys of candidates to leave out.

    Returns
    -------
    list[Candidate]
        The cantonal decisions of ``forum`` with a ``forum_score``, not in
        ``skip``, best ``forum_score`` first (ties in ``ranked`` order). A
        decision found by the forum's searches alone has no score of its
        own and ranks last in ``ranked``.
    """
    if not forum:
        return []
    local = [
        candidate
        for candidate in ranked
        if candidate.key not in skip
        and candidate.forum_score > 0
        and candidate.hit.level == "cantonal"
        and canton_of(candidate.hit) == forum
    ]
    return sorted(local, key=lambda candidate: -candidate.forum_score)


def search_kind(search: Search) -> str:
    """What a search looks for: ``forum``, ``leading``, ``similar``,
    ``after_reading``, ``rule``, ``adverse`` or ``echr``."""
    if search.kind != "keyword":
        return search.kind
    if search.sources and set(search.sources) <= set(INTERNATIONAL_SOURCES):
        return "echr"
    return "adverse" if search.adverse else "rule"


def search_record(search: Search) -> dict[str, Any]:
    """A search as the memo's ``search_trace`` records it."""
    return {
        "language": search.language,
        "query": search.query,
        "kind": search_kind(search),
        "issues": list(search.issues),
    }


def search_from_record(
    record: dict[str, Any],
    *,
    sources: tuple[str, ...] | None,
    forum_canton: str,
) -> Search:
    """The search a :func:`search_record` describes, to run it again.

    Parameters
    ----------
    record
        One entry of ``search_trace.queries`` or ``search_trace.dropped``.
    sources
        The sources the research searched, or ``None`` for all.
    forum_canton
        The canton whose courts a ``forum`` search is scoped to.

    Returns
    -------
    Search
        The search :func:`build_searches` (or :func:`similar_searches`,
        or the search after reading) built.
    """
    kind = str(record.get("kind") or "rule")
    scope = sources
    if kind == "echr":
        scope = tuple(
            s for s in INTERNATIONAL_SOURCES if sources is None or s in sources
        )
    built: SearchKind = "keyword"
    if kind == "forum":
        built = "forum"
    elif kind == "leading":
        built = "leading"
        scope = _leading_sources(sources)
    elif kind == "similar":
        built = "similar"
    elif kind == "after_reading":
        built = "after_reading"
    return Search(
        str(record.get("language") or ""),
        str(record.get("query") or ""),
        scope,
        tuple(str(issue) for issue in record.get("issues") or ()),
        kind == "adverse",
        kind=built,
        cantons=(forum_canton,) if kind == "forum" else (),
    )


def _query_key(language: str, query: str) -> tuple[str, frozenset[str]]:
    """Queries with the same words (in any order) are the same search.

    With ``QUERY_KEY_STEMS`` the words are the query's stems, its numbers
    kept (:func:`~lr_research.search_budget.query_stems`); without it,
    its words longer than two letters.
    """
    if QUERY_KEY_STEMS:
        words = set(query_stems(query))
    else:
        words = {w for w in re.findall(r"\w+", fold(query)) if len(w) > 2}
    return language, frozenset(words or {fold(query).strip()})


def _forum_queries(
    issue: PlannedIssue, plan: Plan, languages: list[str]
) -> tuple[str, list[str]] | None:
    """The issue's first ``FORUM_QUERIES`` keyword queries in a language of
    the forum's courts.

    The question's language is preferred when the forum's courts use it.
    """
    spoken = CANTON_LANGUAGES.get(plan.forum_canton, ())
    order = [plan.language] if plan.language in spoken else []
    order += [lang for lang in spoken if lang not in order]
    for lang in order:
        queries = issue.queries.get(lang, [])
        if lang in languages and queries:
            return lang, queries[:FORUM_QUERIES]
    return None


def _leading_sources(
    sources: tuple[str, ...] | None,
) -> tuple[str, ...]:
    """The leading decisions' sources among ``sources`` (``None``: all)."""
    return tuple(s for s in LEADING_SOURCES if sources is None or s in sources)


def _leading_language(plan: Plan, languages: list[str]) -> str:
    """The language of the leading-decision searches: the question's, or,
    for a question in no query language (English), the first query
    language the planner wrote queries in; ``""`` when there is none."""
    if plan.language in languages:
        return plan.language
    return next(
        (
            language
            for language in languages
            if any(issue.queries.get(language) for issue in plan.issues)
        ),
        "",
    )


def build_searches(
    plan: Plan,
    *,
    languages: list[str],
    sources: tuple[str, ...] | None,
    include_international: bool,
) -> tuple[list[Search], list[Search]]:
    """List the searches to run, deduplicated and prioritised.

    Parameters
    ----------
    plan
        The research plan.
    languages
        Swiss query languages.
    sources
        Source keys to search, or ``None`` for all.
    include_international
        Whether to run the English queries against the ECHR.

    Returns
    -------
    tuple[list[Search], list[Search]]
        The searches to run, best first, and the keyword searches the cap
        left out. Each issue's searches of the forum canton's courts (its
        first ``FORUM_QUERIES`` queries in the forum's language) come first
        and are never dropped, then, never dropped either, its first
        ``LEADING_QUERIES`` queries in the question's language (for an
        English question, the first query language with queries) run on the
        leading decisions alone (``LEADING_SOURCES``). The keyword searches follow, queries with the
        same words merged, each issue's first query in every language before
        any second query; :func:`~lr_research.search_budget.budget_searches`
        merges the near duplicates and keeps ``MAX_SEARCHES`` of them, each
        query language (and the ECHR) its share, so the cap trims each
        language's least useful ones.
    """
    international = tuple(
        s for s in INTERNATIONAL_SOURCES if sources is None or s in sources
    )
    use_echr = include_international and bool(international)
    merged: dict[tuple[str, frozenset[str]], Search] = {}
    order: list[tuple[str, frozenset[str]]] = []

    def add(search: Search, target: str) -> None:
        key = (
            f"{search.language}:{target}",
            _query_key(search.language, search.query)[1],
        )
        known = merged.get(key)
        if known is None:
            merged[key] = search
            order.append(key)
        elif search.issues[0] not in known.issues:
            merged[key] = dataclasses.replace(
                known, issues=(*known.issues, *search.issues)
            )

    for issue in plan.issues:
        forum = _forum_queries(issue, plan, languages)
        if forum is None:
            continue
        lang, queries = forum
        for query in queries:
            add(
                Search(
                    lang,
                    query,
                    sources,
                    (issue.id,),
                    False,
                    kind="forum",
                    cantons=(plan.forum_canton,),
                ),
                f"forum:{plan.forum_canton}",
            )
    leading = _leading_sources(sources)
    lead_language = _leading_language(plan, languages)
    if leading and lead_language:
        for issue in plan.issues:
            for query in issue.queries.get(lead_language, [])[
                :LEADING_QUERIES
            ]:
                add(
                    Search(
                        lead_language,
                        query,
                        leading,
                        (issue.id,),
                        False,
                        kind="leading",
                    ),
                    "leading",
                )
    priority = len(order)

    pools = [i.queries for i in plan.issues] + [
        i.adverse_queries for i in plan.issues
    ]
    if use_echr:
        pools += [i.echr_queries for i in plan.issues]
    depth = max([len(q) for pool in pools for q in pool.values()] + [0])
    for rank in range(depth):
        for kind in ("rule", "adverse", "echr"):
            if kind == "echr" and not use_echr:
                continue
            for issue in plan.issues:
                if kind == "echr":
                    for lang, queries in issue.echr_queries.items():
                        if rank < len(queries):
                            add(
                                Search(
                                    lang,
                                    queries[rank],
                                    international,
                                    (issue.id,),
                                    False,
                                ),
                                "echr",
                            )
                    continue
                adverse = kind == "adverse"
                pool = issue.adverse_queries if adverse else issue.queries
                for lang in languages:
                    queries = pool.get(lang, [])
                    if rank < len(queries):
                        add(
                            Search(
                                lang,
                                queries[rank],
                                sources,
                                (issue.id,),
                                adverse,
                            ),
                            "ch",
                        )
    searches = [merged[key] for key in order]
    # Imported here: the budget builds on this module's searches.
    from .search_budget import budget_searches

    kept, dropped = budget_searches(
        searches[priority:], language=plan.language, limit=MAX_SEARCHES
    )
    return searches[:priority] + kept, dropped


def _shortened(text: str, limit: int) -> str:
    """``text`` with its whitespace collapsed, cut to ``limit`` at a word."""
    flat = " ".join((text or "").split())
    if len(flat) <= limit:
        return flat
    cut = flat.rfind(" ", 0, limit + 1)
    return flat[: cut if cut > 0 else limit]


def similar_searches(
    plan: Plan, question: str, *, sources: tuple[str, ...] | None
) -> list[Search]:
    """The semantic searches of the dense leg, in the question's language.

    Parameters
    ----------
    plan
        The research plan: its issues and the facts as stated.
    question
        The lawyer's question.
    sources
        Source keys to search, or ``None`` for all.

    Returns
    -------
    list[Search]
        One ``similar`` search per issue, for its statement followed by the
        facts (``SIMILAR_FACTS_CHARS`` of them), then one for the whole
        question, which serves no issue; each text at most
        ``SIMILAR_TEXT_CHARS``. Issues with the same text share one search.
    """
    facts = _shortened(plan.facts, SIMILAR_FACTS_CHARS)
    texts: dict[str, list[str]] = {}
    for issue in plan.issues:
        statement = _shortened(issue.question, SIMILAR_TEXT_CHARS)
        if statement:
            text = _shortened(f"{statement} {facts}", SIMILAR_TEXT_CHARS)
            texts.setdefault(text, []).append(issue.id)
    whole = _shortened(question, SIMILAR_TEXT_CHARS)
    if whole:
        texts.setdefault(whole, [])
    return [
        Search(
            plan.language, text, sources, tuple(issues), False, kind="similar"
        )
        for text, issues in texts.items()
    ]


def search_arguments(search: Search) -> dict[str, Any]:
    """The keyword arguments of ``port.search`` for ``search``'s query.

    Swiss keyword searches must match most terms: requiring them was
    measured on the Swiss searches only (``docs/rag-evaluation.md``); the
    ECHR queries match on any term. With ``SWISS_SEARCHES_WITHOUT_ECHR``,
    the rule, adverse and after-reading searches leave the ECtHR out
    (``levels``: ``SWISS_SEARCH_LEVELS``). ``scripts/diagnose_gold.py``
    probes a search with the same arguments.
    """
    kind = search_kind(search)
    arguments: dict[str, Any] = {
        "languages": (search.language,),
        "sources": search.sources,
        "size": SEARCH_SIZE,
        "cantons": search.cantons or None,
        "require_most_terms": kind != "echr",
    }
    if SWISS_SEARCHES_WITHOUT_ECHR and kind in (
        "rule",
        "adverse",
        "after_reading",
    ):
        arguments["levels"] = SWISS_SEARCH_LEVELS
    return arguments


def run_search(port: CaseLawSearchPort, search: Search) -> CaseLawHits:
    """Run one keyword search (:func:`search_arguments`), with the port's
    report on it (an empty one when the port gives none)."""
    found = port.search(search.query, **search_arguments(search))
    if isinstance(found, CaseLawHits):
        return found
    return CaseLawHits(found)


def search_outcome(
    hits: int, *, failed: bool, report: SearchReport | None = None
) -> dict[str, Any]:
    """How one search went, as the memo's ``search_trace.outcomes`` holds it.

    Parameters
    ----------
    hits
        The hits it returned.
    failed
        Whether it failed (no hits kept).
    report
        The port's report (:class:`~lr_contracts.research.SearchReport`):
        the shards that failed of those searched, the retries of
        unanswered sub-searches and the court levels whose sub-search
        failed outright.

    Returns
    -------
    dict[str, Any]
        ``hits``, ``failed``, ``failed_shards``, ``total_shards``,
        ``retried`` and ``failed_levels``.
    """
    report = report if report is not None else SearchReport()
    return {
        "hits": hits,
        "failed": failed,
        "failed_shards": report.failed_shards,
        "total_shards": report.total_shards,
        "retried": report.retried,
        "failed_levels": list(report.failed_levels),
    }


def _run_similar(
    port: SimilarCaseLawPort,
    searches: list[Search],
    languages: tuple[str, ...],
) -> list[list[CaseLawHit]]:
    """Run the dense leg's searches in one call to the port.

    Raises
    ------
    ValueError
        When the port does not answer every text.
    """
    answers = port.similar(
        [search.query for search in searches],
        languages=languages,
        sources=searches[0].sources,
        size=SEARCH_SIZE,
    )
    if len(answers) != len(searches):
        raise ValueError("The similar-decision search skipped some texts.")
    return [list(hits) for hits in answers]


def _store_similar(
    future: Future[list[list[CaseLawHit]]],
    results: list[list[CaseLawHit]],
    start: int,
) -> bool:
    """Put the dense leg's hits in ``results`` from ``start``, failing open.

    A failure is logged and leaves the keyword searches' results as they
    are. Only counts and the error's type are logged: the texts restate the
    client's facts. Returns whether the dense leg answered.
    """
    try:
        answers = future.result()
    except Exception as exc:
        logger.warning(
            "Similar-decision search failed (%s); the research goes on "
            "with the keyword searches.",
            type(exc).__name__,
        )
        return False
    for offset, hits in enumerate(answers):
        results[start + offset] = hits
    logger.info(
        "Similar-decision search: %d texts, %d hits",
        len(answers),
        sum(len(hits) for hits in answers),
    )
    return True


def _strong_issues(candidate: Candidate) -> list[str]:
    """Issues the decision ranks high for.

    A decision no search found takes the issues it was cited for when
    citation chaining found it. An authority no search found
    (``lr_research.authority``) has none: it is cited for every issue whose
    searches found a decision citing it, and would otherwise stand in for
    all of them in the reading set.
    """
    searched = bool(candidate.contributions or candidate.forum_score)
    if candidate.chained and not searched:
        return candidate.issues
    return candidate.strong_issues


def _fused(contributions: list[float]) -> float:
    """``BEST_SHARE`` of the best contribution, the rest the mean of the
    ``FUSION_DEPTH`` best (0 without any)."""
    if not contributions:
        return 0.0
    best = sorted(contributions, reverse=True)
    mean = sum(best[:FUSION_DEPTH]) / FUSION_DEPTH
    return BEST_SHARE * best[0] + (1 - BEST_SHARE) * mean


def final_score(candidate: Candidate, *, authority: bool = True) -> float:
    """Ranking score of a merged decision.

    The fused score with the issue bonus and the co-citation ``authority``
    (``lr_research.authority``; left out with ``authority=False``), times
    the language and practice factors, plus the leading bonus. The former
    law's factor is already in the score and the bonus
    (:func:`apply_regime_changes`).
    """
    extra = max(0, len(_strong_issues(candidate)) - 1)
    bonus = min(MAX_ISSUE_BONUS, ISSUE_BONUS * extra)
    if authority:
        bonus += candidate.authority
    factor = candidate.language_factor
    if is_practice(candidate.hit):
        factor *= PRACTICE_FACTOR
    return (candidate.score + bonus) * factor + (
        LEADING_BONUS if candidate.leading else 0
    )


def issue_acts(
    plan: Plan, searches: Sequence[Search] = ()
) -> dict[str, frozenset[str]]:
    """The acts each issue is on: those its legal bases and its queries
    name with an article (:func:`lr_research.mentions.named_articles`).

    ``searches`` adds the queries of the keyword searches serving each
    issue, so a replayed plan, rebuilt from its searches alone, gets the
    same acts.
    """
    texts: dict[str, list[str]] = {}
    for issue in plan.issues:
        texts.setdefault(issue.id, []).extend(
            [basis.reference for basis in issue.bases] + issue_queries(issue)
        )
    for search in searches:
        if search.kind == "similar":
            continue
        for issue_id in search.issues:
            texts.setdefault(issue_id, []).append(search.query)
    return {
        issue_id: frozenset(act for act, _ in named_articles(written))
        for issue_id, written in texts.items()
    }


def apply_regime_changes(
    candidates: list[Candidate],
    plan: Plan,
    searches: Sequence[Search] = (),
) -> list[Candidate]:
    """Down-weight decisions taken before the governing law applied.

    When the planner reports that the law governing the issues changed on a
    date (for example the CPP on 1 January 2011), a decision dated before
    that date keeps only ``FORMER_LAW_FACTOR`` of its score, its forum score
    and its co-citation bonus (run after ``lr_research.authority``, so the
    authorities no search found are demoted too). Candidates are returned
    re-ranked.

    With ``REGIME_CHANGES_BY_ACT``, a change whose act the catalogue does
    not know (« AIG: Einführung der migra… ») is ignored, and a change
    demotes a decision only when every issue it was found for (every issue
    of the plan for one found for none) is on the change's act
    (:func:`issue_acts`, with ``searches``): a revision of the CPC (ZPO
    2025) no longer halves the leading cases on art. 337 CO (G2). A decision
    is demoted once, whatever the number of changes. Without it, every
    decision dated before the latest change is demoted.
    """
    changes = plan.regime_changes
    if not changes:
        return candidates
    if REGIME_CHANGES_BY_ACT:
        acts = issue_acts(plan, searches)
        everything = list(acts) or [issue.id for issue in plan.issues]
        known = [
            (act_key(change.act), change.since)
            for change in changes
            if find_act(change.act) is not None
        ]

        def former(candidate: Candidate, decided: str) -> bool:
            served = candidate.issues or everything
            return any(
                decided < since
                and all(act in acts.get(issue, ()) for issue in served)
                for act, since in known
            )

    else:
        cutoff = max(change.since for change in changes)

        def former(candidate: Candidate, decided: str) -> bool:
            return decided < cutoff

    for candidate in candidates:
        decided = (candidate.hit.decision_date or "")[:10]
        if decided and former(candidate, decided):
            candidate.score *= FORMER_LAW_FACTOR
            candidate.forum_score *= FORMER_LAW_FACTOR
            candidate.forum_own *= FORMER_LAW_FACTOR
            candidate.authority *= FORMER_LAW_FACTOR
    return sorted(candidates, key=lambda c: (-final_score(c), c.order))


def _level_ranks(hits: list[CaseLawHit]) -> dict[tuple[str, str], int]:
    """Rank of each hit within its court level, best first.

    Scores of different levels (separate sub-searches, reranker logits) are
    not comparable, so only the order within a level is used.
    """
    by_level: dict[str, list[tuple[int, CaseLawHit]]] = {}
    for position, hit in enumerate(hits):
        by_level.setdefault(hit.level, []).append((position, hit))
    ranks: dict[tuple[str, str], int] = {}
    for entries in by_level.values():
        entries.sort(
            key=lambda pair: (
                -(pair[1].score if math.isfinite(pair[1].score) else -1e18),
                pair[0],
            )
        )
        for rank, (_, hit) in enumerate(entries):
            ranks.setdefault((hit.source, hit.record_key), rank)
    return ranks


def _twin_identity(
    results: list[list[CaseLawHit]],
) -> Callable[[CaseLawHit], tuple[str, str]]:
    """Map each hit to its decision's identity, twins to the ATF.

    A hit with ``aliases`` (an ATF and the docket it was published from)
    owns them: any other hit citable under one of them is the same
    judgment and takes the ATF's ``(source, record_key)``.
    """
    owners: dict[str, tuple[str, str]] = {}
    for hits in results:
        for hit in hits:
            for key in alias_keys(hit):
                owners.setdefault(key, (hit.source, hit.record_key))

    def identity(hit: CaseLawHit) -> tuple[str, str]:
        own = (hit.source, hit.record_key)
        if not owners or hit.aliases:
            return own
        return next(
            (owners[key] for key in decision_keys(hit) if key in owners), own
        )

    return identity


def level_weights(hits: list[CaseLawHit]) -> dict[str, float]:
    """The weight of each level of ``SCORE_WEIGHTED_LEVELS`` in one search.

    A level's best score over the best of the Swiss courts' (federal and
    cantonal), at most 1. A level is left out (weight 1) when the search
    found no Swiss court decision (an ECHR search) or a best score is not
    positive (a reranker's logits).
    """
    best: dict[str, float] = {}
    for hit in hits:
        if math.isfinite(hit.score):
            best[hit.level] = max(best.get(hit.level, hit.score), hit.score)
    swiss = max(
        (best[level] for level in _SWISS_COURT_LEVELS if level in best),
        default=0.0,
    )
    if swiss <= 0:
        return {}
    return {
        level: min(1.0, best[level] / swiss)
        for level in SCORE_WEIGHTED_LEVELS
        if best.get(level, 0.0) > 0
    }


def _per_decision(
    hits: list[CaseLawHit],
    identity: Callable[[CaseLawHit], tuple[str, str]],
) -> list[tuple[tuple[str, str], int, list[CaseLawHit]]]:
    """One ``(identity, rank, hits)`` per decision of one search's hits.

    Twins keep the better rank of the two; ``hits`` holds both, the ATF's
    own hit first.
    """
    ranks = _level_ranks(hits)
    found: dict[tuple[str, str], tuple[int, list[CaseLawHit]]] = {}
    for hit in hits:
        key = identity(hit)
        rank = ranks[(hit.source, hit.record_key)]
        known = found.get(key)
        if known is None:
            found[key] = (rank, [hit])
        elif (hit.source, hit.record_key) == key:
            found[key] = (min(rank, known[0]), [hit, *known[1]])
        else:
            found[key] = (min(rank, known[0]), [*known[1], hit])
    return [(key, rank, same) for key, (rank, same) in found.items()]


def _add_passages(passages: list[str], hit: CaseLawHit) -> None:
    """Append ``hit``'s cleaned passages not yet in ``passages``."""
    for passage in hit.passages:
        cleaned = clean_passage(passage)
        if cleaned and cleaned not in passages:
            passages.append(cleaned)


def _merge_twin(
    candidate: Candidate, hit: CaseLawHit, key: tuple[str, str]
) -> None:
    """Record ``hit``, one version of ``candidate``'s judgment.

    The ATF (``key``) replaces its docket found first, which becomes its
    ``twin``; a docket found after the ATF becomes the twin if it has none.
    Each version keeps its own passages.
    """
    own = (hit.source, hit.record_key)
    if own == candidate.key:
        _add_passages(candidate.passages, hit)
        return
    if own == key:
        candidate.twin, candidate.hit = candidate.hit, hit
        candidate.twin_passages, candidate.passages = candidate.passages, []
        candidate.leading = is_leading(hit)
        _add_passages(candidate.passages, hit)
        return
    if candidate.twin is None:
        candidate.twin = hit
    if own == (candidate.twin.source, candidate.twin.record_key):
        _add_passages(candidate.twin_passages, hit)


def merge_hits(
    searches: list[Search],
    results: list[list[CaseLawHit]],
    *,
    language: str = "",
) -> list[Candidate]:
    """Merge search results into ranked candidates.

    Each search contributes ``(RANK_K + 1) / (RANK_K + 1 + rank)`` to a
    decision, where ``rank`` is its position within its court level in that
    search, times its level's weight in a keyword search
    (:func:`level_weights`); a ``similar`` search (the dense leg)
    contributes that times ``SIMILAR_WEIGHT``. The decision's score is ``BEST_SHARE`` of its best
    contribution plus the rest of the mean of its ``FUSION_DEPTH`` best
    (:func:`_fused`); its ``language_factor`` is
    ``OTHER_LANGUAGE_FACTOR`` when it is tagged with another language than
    ``language`` and is not a leading decision. A similar search's text is
    not added to the decision's ``queries``, whose terms the reader looks
    for: its passages, the closest in meaning, show where to read.

    Parameters
    ----------
    searches
        The searches, in order.
    results
        Their hits (empty list for a failed search).
    language
        The question's language, or ``""`` for no preference.

    Returns
    -------
    list[Candidate]
        Best first; ties keep the order in which decisions were first found.
        An ATF and the docket it was published from (one of its
        ``aliases``) are one candidate under the ATF, with the better rank
        of the two in each search; the docket is its ``twin``, with its own
        passages. A forum search's contribution counts in
        ``forum_score`` only: the decision's best contribution in any
        search, so a decision found by one forum search scores what it
        would have as the first hit of a keyword search.
    """
    results = merge_duplicates(results)
    identity = _twin_identity(results)
    candidates: dict[tuple[str, str], Candidate] = {}
    rule_score: dict[tuple[str, str], float] = {}
    forum_found: dict[tuple[str, str], list[float]] = {}
    for search, hits in zip(searches, results, strict=True):
        weights = level_weights(hits) if search.kind != "similar" else {}
        for key, rank, same in _per_decision(hits, identity):
            norm = (RANK_K + 1) / (RANK_K + 1 + rank)
            norm *= weights.get(same[0].level, 1.0)
            candidate = candidates.get(key)
            if candidate is None:
                candidate = Candidate(
                    hit=same[0],
                    order=len(candidates),
                    leading=is_leading(same[0]),
                )
                candidates[key] = candidate
            for hit in same:
                _merge_twin(candidate, hit, key)
            for issue_id in search.issues:
                if issue_id not in candidate.issues:
                    candidate.issues.append(issue_id)
            if (
                search.kind != "similar"
                and search.query not in candidate.queries
            ):
                candidate.queries.append(search.query)
            if search.kind == "forum":
                forum_found.setdefault(key, []).append(norm)
                continue
            if search.kind == "similar":
                norm *= SIMILAR_WEIGHT
            candidate.contributions.append(norm)
            candidate.best_rank = min(candidate.best_rank, rank)
            if search.adverse:
                candidate.adverse_score += norm
            else:
                rule_score[key] = rule_score.get(key, 0.0) + norm
            for issue_id in search.issues:
                if (
                    rank <= STRONG_RANK
                    and issue_id not in candidate.strong_issues
                ):
                    candidate.strong_issues.append(issue_id)
    preferred = language if language in TAGGED_LANGUAGES else ""
    for key, candidate in candidates.items():
        candidate.score = _fused(candidate.contributions)
        candidate.forum_score = max(
            candidate.contributions + forum_found.get(key, [])
        )
        candidate.forum_own = max(forum_found.get(key, [0.0]))
        tagged = (candidate.hit.language or "").lower()
        if (
            preferred
            and not candidate.leading
            and tagged in TAGGED_LANGUAGES
            and tagged != preferred
        ):
            candidate.language_factor = OTHER_LANGUAGE_FACTOR
        # Found mainly by the searches for decisions that reduced or refused
        # such claims.
        candidate.adverse = candidate.adverse_score > rule_score.get(key, 0.0)
    return sorted(
        candidates.values(), key=lambda c: (-final_score(c), c.order)
    )


def select_decisions(
    ranked: list[Candidate],
    *,
    max_decisions: int,
    per_level_min: int,
    issue_ids: list[str],
    forum: str = "",
) -> list[Candidate]:
    """Choose the decisions to read: the forum's, then the others.

    The forum canton's courts get :func:`forum_reads` slots, filled with
    their best decisions by ``forum_score``; the rest of the budget is
    chosen among the other decisions by :func:`select_general`. In rank
    order.
    """
    slots = forum_reads(ranked, forum, max_decisions)
    local = forum_decisions(ranked, forum, skip=set())[:slots]
    keys = {candidate.key for candidate in local}
    general = select_general(
        [candidate for candidate in ranked if candidate.key not in keys],
        max_decisions=max_decisions - len(local),
        per_level_min=per_level_min,
        issue_ids=issue_ids,
    )
    rank_of = {c.key: index for index, c in enumerate(ranked)}
    return sorted(general + local, key=lambda c: rank_of[c.key])


def select_general(
    ranked: list[Candidate],
    *,
    max_decisions: int,
    per_level_min: int,
    issue_ids: list[str],
) -> list[Candidate]:
    """Choose the decisions to read by quotas.

    Parameters
    ----------
    ranked
        Candidates, best first.
    max_decisions
        How many to keep.
    per_level_min
        Minimum per court level (federal, cantonal, international), taken
        round-robin by rank when available. The practice levels have none.
    issue_ids
        Issues that should each get at least one decision.

    Returns
    -------
    list[Candidate]
        The selection, in rank order: first the best decision of every
        issue that has one (so no issue is left unread while decisions
        exist; a decision no search found, added because the others cite
        it, answers no issue here), then the level minimum, then the
        leading decisions ranking among the first ``LEADING_TOP_RANK + 1``
        of some search, then up to
        ``ADVERSE_MIN`` decisions found mainly by adverse queries, then the
        best remaining ones. Leading decisions take at most
        ``LEADING_SHARE`` of the budget, and decisions in another language
        than the question's (leading ones excepted) at most
        ``OTHER_LANGUAGE_SHARE``, unless nothing else is left or an issue
        has no other decision. Every other quota only takes decisions
        scoring at least ``SCORE_FLOOR`` (leading ones ``LEADING_FLOOR``)
        of the best one, the best measured without its co-citation bonus
        so that the bonus does not raise the floors. Decisions of the
        practice levels (administrative authorities, private tribunals)
        never take more than ``practice_cap(max_decisions)`` places, and an
        issue's first decision is a court decision whenever one was found
        for it.
    """
    chosen: list[Candidate] = []
    keys: set[tuple[str, str]] = set()
    leading_cap = math.ceil(LEADING_SHARE * max_decisions)
    foreign_cap = math.ceil(OTHER_LANGUAGE_SHARE * max_decisions)
    practice_room = practice_cap(max_decisions)

    def foreign(candidate: Candidate) -> bool:
        return candidate.language_factor < 1.0

    def room(candidate: Candidate) -> bool:
        """Whether the shares leave room for ``candidate``."""
        if candidate.leading and (
            sum(1 for c in chosen if c.leading) >= leading_cap
        ):
            return False
        return not (
            foreign(candidate)
            and sum(1 for c in chosen if foreign(c)) >= foreign_cap
        )

    def take(candidate: Candidate, *, shares: bool = True) -> bool:
        if len(chosen) >= max_decisions or candidate.key in keys:
            return False
        if is_practice(candidate.hit) and (
            sum(1 for c in chosen if is_practice(c.hit)) >= practice_room
        ):
            return False
        if shares and not room(candidate):
            return False
        chosen.append(candidate)
        keys.add(candidate.key)
        return True

    for issue_id in issue_ids:
        if any(issue_id in _strong_issues(c) for c in chosen):
            continue
        matching = [c for c in ranked if issue_id in _strong_issues(c)] or [
            c for c in ranked if issue_id in c.issues
        ]
        # Court decisions first: practice answers an issue only when no
        # court decision was found for it.
        matching.sort(key=lambda c: is_practice(c.hit))
        best = next((c for c in matching if room(c)), None)
        if best is None and matching:
            best = matching[0]
        if best is not None:
            take(best, shares=False)
    # Quotas never bring in decisions far below the best one: a generic
    # ECtHR hit is not worth a reading slot because it is international.
    # The best is measured without its co-citation bonus, which would raise
    # the floors above the decisions the searches rank first.
    best_score = max(
        (final_score(c, authority=False) for c in ranked), default=0.0
    )
    floor = SCORE_FLOOR * best_score
    for level in COURT_LEVELS:
        have = sum(1 for c in chosen if c.hit.level == level)
        for candidate in ranked:
            if have >= per_level_min:
                break
            if (
                candidate.hit.level == level
                and final_score(candidate) >= floor
                and take(candidate)
            ):
                have += 1
    for candidate in ranked:
        if (
            candidate.leading
            and candidate.best_rank <= LEADING_TOP_RANK
            and final_score(candidate) >= LEADING_FLOOR * best_score
        ):
            take(candidate)
    missing_adverse = ADVERSE_MIN - sum(1 for c in chosen if c.adverse)
    for candidate in ranked:
        if missing_adverse <= 0:
            break
        if candidate.adverse and take(candidate):
            missing_adverse -= 1
    # The rest of the budget goes to the practice of the courts as much as
    # to leading decisions; the decisions those cite are added by citation
    # chaining after the reading.
    for candidate in ranked:
        take(candidate)
    for candidate in ranked:
        take(candidate, shares=False)
    rank_of = {c.key: index for index, c in enumerate(ranked)}
    return sorted(chosen, key=lambda c: rank_of[c.key])


def search_case_law(
    plan: Plan,
    port: CaseLawSearchPort,
    *,
    languages: list[str],
    sources: tuple[str, ...] | None,
    include_international: bool,
    max_decisions: int,
    per_level_min: int,
    max_workers: int,
    on_step: Callable[[int, int], None],
    question: str = "",
    similar_port: SimilarCaseLawPort | None = None,
) -> CaseLawResult:
    """Run the case-law stage: :func:`build_searches` (and, with a
    ``similar_port``, :func:`similar_searches` for ``question``), then
    :func:`run_searches`.

    Raises
    ------
    SearchUnavailable
        When every keyword search failed.
    """
    searches, dropped = build_searches(
        plan,
        languages=languages,
        sources=sources,
        include_international=include_international,
    )
    if similar_port is not None:
        searches += similar_searches(plan, question, sources=sources)
    return run_searches(
        plan,
        searches,
        port,
        dropped=dropped,
        sources=sources,
        max_decisions=max_decisions,
        per_level_min=per_level_min,
        max_workers=max_workers,
        on_step=on_step,
        similar_port=similar_port,
        languages=similar_languages(languages, include_international),
    )


def similar_languages(
    languages: list[str], include_international: bool
) -> tuple[str, ...]:
    """The languages the dense leg's decisions may be tagged with: the
    Swiss query languages, and English with the ECHR."""
    english = include_international and "en" not in languages
    return (*languages, "en") if english else tuple(languages)


def run_searches(
    plan: Plan,
    searches: list[Search],
    port: CaseLawSearchPort,
    *,
    dropped: list[Search],
    sources: tuple[str, ...] | None,
    max_decisions: int,
    per_level_min: int,
    max_workers: int,
    on_step: Callable[[int, int], None],
    similar_port: SimilarCaseLawPort | None = None,
    languages: tuple[str, ...] = (),
) -> CaseLawResult:
    """Run ``searches``, then merge, rank and select their decisions.

    ``plan`` gives the question's language, the issues, the forum canton
    and the regime changes; ``dropped`` the searches the cap left out.
    After the merge, :func:`lr_research.authority.add_authorities` ranks
    the decisions the decisions found keep citing higher, and adds the
    most cited of them that no search found (looked up through ``port``).
    ``scripts/replay_retrieval.py`` runs a stored research's searches
    (rebuilt with :func:`search_from_record`) through it.

    The ``similar`` searches run only with a ``similar_port``: in one call,
    started first and run alongside the keyword searches, for decisions
    tagged with one of ``languages`` or with none (no ``languages``: any).
    They come last, in the merge and in ``CaseLawResult.searches``. When
    the call fails, the failure is logged and the keyword searches' results
    are kept: the dense leg never fails a research. Each search's hits,
    failure and the port's report on it (failed shards, retries) are in
    ``CaseLawResult.outcomes``.

    Raises
    ------
    SearchUnavailable
        When every keyword search failed.
    """
    language = plan.language
    keyword = [search for search in searches if search.kind != "similar"]
    similar = [
        search
        for search in searches
        if search.kind == "similar" and similar_port is not None
    ]
    searches = keyword + similar
    if dropped:
        # Counts only: the queries carry the client's facts (they are in the
        # memo's search_trace).
        logger.info(
            "Case-law search capped: %d searches run, %d dropped",
            len(keyword),
            len(dropped),
        )
    results: list[list[CaseLawHit]] = [[] for _ in searches]
    reports: dict[int, SearchReport] = {}
    failed: dict[int, Exception] = {}
    similar_failed = False
    steps = len(keyword) + (1 if similar else 0)
    if steps:
        pool = ThreadPoolExecutor(max_workers=max(1, min(max_workers, steps)))
        pending: list[Future[Any]] = []
        similar_future: Future[list[list[CaseLawHit]]] | None = None
        if similar and similar_port is not None:
            # Submitted first: one embedding call, then one batch of
            # searches, while the keyword searches run.
            similar_future = pool.submit(
                _run_similar, similar_port, similar, languages
            )
            pending.append(similar_future)
        futures: dict[Future[CaseLawHits], int] = {
            pool.submit(run_search, port, search): index
            for index, search in enumerate(keyword)
        }
        pending.extend(futures)
        try:
            for done, future in enumerate(as_completed(pending), start=1):
                if similar_future is not None and future is similar_future:
                    similar_failed = not _store_similar(
                        similar_future, results, len(keyword)
                    )
                else:
                    index = futures[future]
                    try:
                        found = future.result()
                        results[index] = list(found)
                        reports[index] = found.report
                    except Exception as exc:
                        logger.exception("Case-law search failed")
                        failed[index] = exc
                on_step(done, steps)
        except BaseException:
            pool.shutdown(wait=False, cancel_futures=True)
            raise
        pool.shutdown(wait=True)
    if keyword and len(failed) == len(keyword):
        # A fixed message: the port's error text can quote the query, which
        # is built from the client's facts. Each failure was logged above.
        raise SearchUnavailable("Every case-law search failed.") from next(
            iter(failed.values())
        )
    warnings = []
    if dropped:
        warnings.append(
            t(
                "warn.searches_truncated",
                language,
                kept=len(keyword),
                total=len(keyword) + len(dropped),
            )
        )
    if failed:
        warnings.append(
            t(
                "warn.search_failed",
                language,
                failed=len(failed),
                total=len(keyword),
            )
        )
    # Imported here: the co-citation step builds on this module's ranking.
    from .authority import add_authorities

    ranked = add_authorities(
        merge_hits(searches, results, language=plan.language),
        port,
        sources=sources,
        max_workers=max_workers,
        forum=plan.forum_canton,
        language=plan.language,
    )
    ranked = apply_regime_changes(ranked, plan, searches)
    selected = select_decisions(
        ranked,
        max_decisions=max_decisions,
        per_level_min=per_level_min,
        issue_ids=[issue.id for issue in plan.issues],
        forum=plan.forum_canton,
    )
    # Before the copies of one decision are merged into one source's
    # record: the other source returned it too.
    with_hits = {hit.source for hits in results for hit in hits}
    if sources:
        searched = list(sources)
    else:
        searched = sorted(with_hits)
        if any(s.sources == INTERNATIONAL_SOURCES for s in searches):
            searched += [s for s in INTERNATIONAL_SOURCES if s not in searched]
    without = [source for source in searched if source not in with_hits]
    return CaseLawResult(
        selected=selected,
        ranked=ranked,
        searches=searches,
        sources_searched=searched,
        sources_without_results=without,
        warnings=warnings,
        dropped=dropped,
        results=results,
        outcomes=[
            search_outcome(
                len(hits),
                failed=index in failed
                or (index >= len(keyword) and similar_failed),
                report=reports.get(index),
            )
            for index, hits in enumerate(results)
        ],
    )
