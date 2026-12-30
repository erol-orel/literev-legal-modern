#!/usr/bin/env python3
"""Replay the case-law stage of the research engine and score its retrieval.

The research engine finds its decisions in one deterministic stage
(``lr_research.case_law.search_case_law``) between two LLM stages. This
script replays that stage alone, from a plan, against a real case-law port
and without the model, so that a retrieval change (query building, fusion,
selection, the Elasticsearch body, the reranker) is measured on the gold set
``scripts/research_gold_set.json`` before it ships.

A plan file is either

  * a stored research: a memo, or the API's research detail with the memo
    under ``result``; the searches its ``search_trace`` records (``queries``,
    ``dropped``, ``forum_canton``, ``regime_changes``) run again exactly as
    they ran (``lr_research.case_law.run_searches``), but those of the
    search after reading (kind ``after_reading``), which the reads wrote,
    or
  * a hand-written plan in the planner's JSON shape (``language``,
    ``forum_canton``, ``issues`` with ``question``, ``queries``,
    ``adverse_queries`` and ``echr_queries``), such as those in
    ``scripts/retrieval_plans/``, validated like a planner reply
    (``lr_research.planning.validate_plan``) and searched as
    ``search_case_law`` does. Measure a change to how the searches are
    built (the cap, deduplication, the forum search) on such plans, or
    with ``--rebuild`` on a stored research: its recorded searches, run
    and dropped, become a plan again (each issue's queries per language in
    the order they were recorded) and are built anew, cap included.

``--dense`` adds the dense leg (the similar-decision searches over the
``<source>_sections`` indexes, ``RESEARCH_DENSE_ENABLED``): a hand-written
plan's from its ``question``, ``facts`` and issues; a stored research's from
its trace (``similar``), else, for one stored without the dense leg, from
the memo's issues and facts and the detail's ``question`` (the issues as the
memo words them, so the texts differ a little from the planner's).
``--no-dense`` leaves it out, also for a research that ran with it. Without
either, the default port follows ``RESEARCH_DENSE_ENABLED`` and a ``--port``
factory's port is used when it also has ``similar``. The dense leg embeds its
texts once per plan with ``HYBRID_EMBED_ENGINE``: the only call to a model.

The gold case is ``--case``, else the plan's ``case`` key, else the file
name. For every gold decision (``must_cite_decisions``, matched by citation,
including the docket an ATF was published from) the script prints its rank
in the fused ranking, its rank within its court level, its best rank within
its level in any single search (``1-search``), whether the model choosing
the reading set would see it (``pool``, ``lr_research.choosing
.chooser_pool`` or, for the forum's decisions, ``forum_pool``), whether the quotas put it in the reading set (``read``)
and how many of the decisions found cite it (``cited``,
``lr_research.authority``); then the reading set, the leading decisions
ranked on top of the pool read beside the picks
(``lr_research.choosing.keep_top_leading``), the decision of the pool or
of the forum's decisions found beyond it (``choosing.low_award_pool``) read
beside them for the lowest daily rate its passages state
(``lr_research.choosing.keep_low_award``), both applied here to the quotas'
reading set, and the searches the cap dropped. ``MRR`` is the mean over the
gold decisions of 1 / rank within the level (0 for a decision not
retrieved). A gold decision missing from the
indexes cannot be retrieved: compare runs on the same indexes, or run
``scripts/diagnose_gold.py`` to see why a search misses it. The first line
of each plan ends with the seconds the case-law stage took.

A plan is **invalid** when a search did not run whole: the port reported a
partial or failed search (its ``warnings``, as the Django adapter reports
shards that failed and court levels it could not search) or the engine
reported searches that failed. Its gold ranks say nothing about the change
measured: the report marks it ``INVALID`` with the warnings, the JSON has
``valid: false`` and ``warnings``, and the totals leave it out. Each plan
gets a port of its own, so that its warnings are its own.

The default port is the Django adapter on ``ES_HOST_URL`` (``django.setup()``
with ``DJANGO_SETTINGS_MODULE``, default ``config.settings.dev``); it only
reads. ``--rerank`` / ``--no-rerank`` override ``RERANK_ENABLED`` for it.
``--port module:function`` names another factory returning a
``CaseLawSearchPort``, called once per plan. ``--set module:NAME=<json>`` overrides a module
constant for the run (applied after the port is built), to measure a change
before making it; ``lr_research.authority`` and ``lr_research.choosing``
read the constants of ``lr_research.case_law`` through that module
(``case_law.RANK_K``, ``case_law.FORUM_SHARE``…), so one override reaches
them too, while a name a module imports into its own namespace keeps its
value there. Nothing calls a chat model. With several plans, a last
line totals the gold decisions read, in the chooser's pool and found, the
MRR and the seconds over the valid ones.

Usage::

    python scripts/replay_retrieval.py scripts/retrieval_plans/*.json
    python scripts/replay_retrieval.py research-42.json --case G1-crim-detention-compensation
    python scripts/replay_retrieval.py plan.json --no-forum
    python scripts/replay_retrieval.py plan.json --no-rerank --json out.json
    python scripts/replay_retrieval.py plan.json --set lr_research.case_law:MAX_SEARCHES=80
    python scripts/replay_retrieval.py research-42.json --rebuild
    python scripts/replay_retrieval.py scripts/retrieval_plans/*.json --no-dense --json keyword.json
    python scripts/replay_retrieval.py scripts/retrieval_plans/*.json --dense --json dense.json
"""

from __future__ import annotations

import argparse
import importlib
import json
import math
import os
import re
import sys
import time

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Sequence

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GOLD = ROOT / "scripts" / "research_gold_set.json"

try:  # Installed in the uv workspace; otherwise use the checkout.
    import lr_research  # noqa: F401
except ImportError:  # pragma: no cover - depends on the environment
    for lib in ("lr-contracts", "lr-fedlex", "lr-research"):
        sys.path.insert(0, str(ROOT / "libs" / lib / "src"))

from lr_contracts.research import (
    CaseLawHit,
    CaseLawSearchPort,
    SimilarCaseLawPort,
)
from lr_research import ResearchOptions
from lr_research.case_law import (
    CaseLawResult,
    Search,
    canton_of,
    run_searches,
    search_case_law,
    search_from_record,
    search_record,
    similar_languages,
    similar_searches,
)
from lr_research.choosing import (
    chooser_pool,
    forum_pool,
    keep_top_leading,
    low_award_pool,
    low_awards,
)
from lr_research.i18n import t
from lr_research.citations import decision_keys, find_decision_citations
from lr_research.model import Plan, PlannedIssue, RegimeChange
from lr_research.planning import validate_plan

# Loading ------------------------------------------------------------------------


def load_plan(path: Path) -> dict[str, Any]:
    """Read the plan or the stored research in ``path``.

    Parameters
    ----------
    path
        A hand-written plan, a memo or a research detail (memo under
        ``result``).

    Returns
    -------
    dict[str, Any]
        A hand-written plan in the planner's JSON shape, or, for a stored
        research, ``{"case", "language", "search_trace", "question",
        "facts", "issues"}`` (the last three for the dense leg).

    Raises
    ------
    SystemExit
        When the file holds neither a plan nor a memo whose trace records
        its searches.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit(f"{path}: expected a JSON object")
    result = data.get("result")
    memo: dict[str, Any] = result if isinstance(result, dict) else data
    trace = memo.get("search_trace")
    if isinstance(trace, dict):
        if not isinstance(trace.get("queries"), list) or (
            "forum_canton" not in trace
        ):
            raise SystemExit(
                f"{path}: the memo's search_trace does not record its "
                "searches (it was stored before they were traced)"
            )
        facts = memo.get("facts")
        summary = facts.get("summary") if isinstance(facts, dict) else facts
        return {
            "case": data.get("case", ""),
            "language": memo.get("language", ""),
            "search_trace": trace,
            "question": str(data.get("question") or ""),
            "facts": str(summary or ""),
            "issues": [
                issue
                for issue in memo.get("issues") or []
                if isinstance(issue, dict)
            ],
        }
    if isinstance(data.get("issues"), list):
        return data
    raise SystemExit(f"{path}: neither a plan nor a memo")


def build_plan(
    raw: dict[str, Any], options: ResearchOptions, *, forum: bool = True
) -> Plan:
    """Validate ``raw`` as a planner reply.

    Parameters
    ----------
    raw
        The plan in the planner's JSON shape.
    options
        The run's options (query languages, ECHR on or off).
    forum
        ``False`` empties the forum canton, to measure what its searches
        bring.

    Returns
    -------
    Plan
        The plan the case-law stage runs.
    """
    languages = list(options.languages)
    plan = validate_plan(
        raw,
        query_languages=languages,
        fallback_language=str(raw.get("language") or languages[0]),
        international=options.include_international,
        matter=str(raw.get("question") or ""),
    )
    if not forum:
        plan.forum_canton = ""
    return plan


def recorded_searches(
    raw: dict[str, Any],
    options: ResearchOptions,
    *,
    forum: bool = True,
    dense: bool = False,
) -> tuple[Plan, list[Search], list[Search]]:
    """The searches a stored research ran, and the plan to run them under.

    Parameters
    ----------
    raw
        :func:`load_plan`'s reply for a stored research.
    options
        The run's options (sources).
    forum
        ``False`` leaves out the forum canton's searches.
    dense
        Build the dense leg's searches from the memo when the trace records
        none (a research run without it).

    Returns
    -------
    tuple[Plan, list[Search], list[Search]]
        A plan holding what the stage reads from it (language, issues,
        facts, forum canton, regime changes), the searches run, the similar
        ones last, and those the cap dropped. The searches after reading
        (kind ``after_reading``) are left out: the case-law stage did not
        run them, the reads it led to wrote them.
    """
    trace = raw["search_trace"]
    canton = str(trace.get("forum_canton") or "") if forum else ""
    sources = tuple(options.sources) if options.sources else None

    def rebuild(records: Any) -> list[Search]:
        return [
            search_from_record(record, sources=sources, forum_canton=canton)
            for record in records or []
            if isinstance(record, dict)
            and (canton or record.get("kind") != "forum")
            and record.get("kind") != "after_reading"
        ]

    searches = rebuild(trace.get("queries"))
    similar = rebuild(trace.get("similar"))
    statements = {
        str(issue.get("id") or ""): str(issue.get("question") or "")
        for issue in raw.get("issues") or []
    }
    issues = dict.fromkeys(
        i for search in [*searches, *similar] for i in search.issues
    )
    if dense and not similar:
        issues.update(dict.fromkeys(key for key in statements if key))
    plan = Plan(
        language=str(raw.get("language") or options.languages[0]),
        title="",
        facts=str(raw.get("facts") or ""),
        assumptions=[],
        missing_facts=[],
        issues=[
            PlannedIssue(issue, statements.get(issue, "")) for issue in issues
        ],
        procedure=[],
        evidence=[],
        regime_changes=[
            RegimeChange(str(change.get("act", "")), str(change["since"]))
            for change in trace.get("regime_changes") or []
            if isinstance(change, dict) and change.get("since")
        ],
        forum_canton=canton,
    )
    if dense and not similar:
        similar = similar_searches(
            plan, str(raw.get("question") or ""), sources=sources
        )
    return plan, [*searches, *similar], rebuild(trace.get("dropped"))


def plan_from_trace(
    raw: dict[str, Any], options: ResearchOptions, *, forum: bool = True
) -> Plan:
    """A stored research's searches, run and dropped, as a plan again.

    Parameters
    ----------
    raw
        :func:`load_plan`'s reply for a stored research.
    options
        The run's options (query languages).
    forum
        ``False`` leaves out the forum canton.

    Returns
    -------
    Plan
        Its issues hold the rule, adverse and ECHR queries of the trace's
        ``queries`` then ``dropped``, per language in the order recorded (a
        query that served several issues goes to each). The forum and
        similar searches are left to ``search_case_law``, which builds
        them, and the cap, anew from the plan.
    """
    trace = raw["search_trace"]
    statements = {
        str(issue.get("id") or ""): str(issue.get("question") or "")
        for issue in raw.get("issues") or []
    }
    issues: dict[str, PlannedIssue] = {}
    records = [*(trace.get("queries") or []), *(trace.get("dropped") or [])]
    for record in records:
        if not isinstance(record, dict):
            continue
        kind = str(record.get("kind") or "rule")
        language = str(record.get("language") or "")
        query = str(record.get("query") or "")
        if kind not in ("rule", "adverse", "echr") or not query:
            continue
        for issue_id in record.get("issues") or []:
            key = str(issue_id)
            issue = issues.setdefault(
                key, PlannedIssue(key, statements.get(key, ""))
            )
            pool = {
                "rule": issue.queries,
                "adverse": issue.adverse_queries,
                "echr": issue.echr_queries,
            }[kind]
            queries = pool.setdefault(language, [])
            if query not in queries:
                queries.append(query)
    return Plan(
        language=str(raw.get("language") or options.languages[0]),
        title="",
        facts=str(raw.get("facts") or ""),
        assumptions=[],
        missing_facts=[],
        issues=list(issues.values()),
        procedure=[],
        evidence=[],
        regime_changes=[
            RegimeChange(str(change.get("act", "")), str(change["since"]))
            for change in trace.get("regime_changes") or []
            if isinstance(change, dict) and change.get("since")
        ],
        forum_canton=str(trace.get("forum_canton") or "") if forum else "",
    )


def load_factory(spec: str) -> Callable[[], CaseLawSearchPort]:
    """Import the ``module:function`` port factory."""
    module_name, _, attribute = spec.partition(":")
    if not module_name or not attribute:
        raise SystemExit(f"--port expects module:function, got {spec!r}")
    sys.path.insert(0, str(Path.cwd()))
    factory: Callable[[], CaseLawSearchPort] = getattr(
        importlib.import_module(module_name), attribute
    )
    return factory


def django_ports(
    rerank: bool | None = None, dense: bool | None = None
) -> tuple[Callable[[], CaseLawSearchPort], SimilarCaseLawPort | None]:
    """The Django case-law adapters on ``ES_HOST_URL``.

    Parameters
    ----------
    rerank
        Overrides ``RERANK_ENABLED`` when not ``None``.
    dense
        Overrides ``RESEARCH_DENSE_ENABLED`` when not ``None``.

    Returns
    -------
    tuple
        A factory of the keyword search (one port per plan, each with its
        own warnings, on one client), and the similar-decision search
        (``None`` when the dense leg is off).
    """
    sys.path.insert(0, str(ROOT / "src" / "backend"))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
    import django

    django.setup()
    from django.conf import settings
    from literev.libs.research.case_law import ElasticsearchCaseLawSearch
    from literev.libs.research.es_client import elasticsearch_client
    from literev.libs.research.similar import build_similar_port

    if rerank is not None:
        settings.RERANK_ENABLED = rerank
    client = elasticsearch_client()

    def keyword_port() -> CaseLawSearchPort:
        port: CaseLawSearchPort = ElasticsearchCaseLawSearch(client)
        return port

    return keyword_port, build_similar_port(client, enabled=dense)


# The engine's warning for searches that raised (``lr_research.case_law``),
# in every language.
_SEARCH_FAILED_RE = re.compile(
    "^(?:"
    + "|".join(
        re.sub(
            r"\\\{\w+\\\}", ".+?", re.escape(t("warn.search_failed", language))
        )
        for language in ("fr", "de", "it", "en")
    )
    + ")$",
    re.DOTALL,
)


def search_warnings(
    port: CaseLawSearchPort, result: CaseLawResult
) -> list[str]:
    """What made a replay's searches incomplete: the port's warnings (a
    partial or failed search) and the engine's failed searches."""
    reported = getattr(port, "warnings", None) or []
    warnings = [str(warning) for warning in reported]
    warnings += [
        warning
        for warning in result.warnings
        if _SEARCH_FAILED_RE.match(warning) and warning not in warnings
    ]
    return warnings


def similar_port_of(
    port: CaseLawSearchPort, dense: bool | None
) -> SimilarCaseLawPort | None:
    """A ``--port`` factory's port as the dense leg's, when it has one.

    Raises
    ------
    SystemExit
        With ``--dense``, when the port has no ``similar``.
    """
    if dense is False:
        return None
    if isinstance(port, SimilarCaseLawPort):
        return port
    if dense:
        raise SystemExit("--dense: the --port factory's port has no similar")
    return None


def apply_override(spec: str) -> tuple[Any, str, Any]:
    """Set the module constant named by ``module:NAME=<json>``.

    Returns
    -------
    tuple[Any, str, Any]
        The module, the name and the previous value, to restore it.
    """
    target, _, value = spec.partition("=")
    module_name, _, name = target.partition(":")
    if not module_name or not name or not value:
        raise SystemExit(f"--set expects module:NAME=<json>, got {spec!r}")
    module = importlib.import_module(module_name)
    if not hasattr(module, name):
        raise SystemExit(f"--set: {module_name} has no {name}")
    previous = getattr(module, name)
    setattr(module, name, json.loads(value))
    return module, name, previous


# Replaying and scoring ------------------------------------------------------------


def replay(
    plan: Plan,
    port: CaseLawSearchPort,
    options: ResearchOptions,
    recorded: tuple[list[Search], list[Search]] | None = None,
    *,
    similar_port: SimilarCaseLawPort | None = None,
    question: str = "",
) -> CaseLawResult:
    """Run the case-law stage as ``run_research`` would.

    Parameters
    ----------
    plan
        The plan to search, or the plan :func:`recorded_searches` built.
    port
        The case-law port.
    options
        The run's options.
    recorded
        The searches run and dropped by a stored research, run again
        instead of the plan's.
    similar_port
        The dense leg's port; ``None`` runs the keyword searches alone.
    question
        The question of a hand-written plan, for the dense leg.
    """
    sources = tuple(options.sources) if options.sources else None
    limits: dict[str, Any] = {
        "max_decisions": max(1, options.max_decisions),
        "per_level_min": max(0, options.per_level_min),
        "max_workers": max(1, options.max_workers),
        "on_step": lambda done, total: None,
        "similar_port": similar_port,
    }
    if recorded is not None:
        searches, dropped = recorded
        return run_searches(
            plan,
            searches,
            port,
            dropped=dropped,
            sources=sources,
            languages=similar_languages(
                list(options.languages), options.include_international
            ),
            **limits,
        )
    return search_case_law(
        plan,
        port,
        languages=list(options.languages),
        sources=sources,
        include_international=options.include_international,
        question=question,
        **limits,
    )


def level_rank_of(hits: Sequence[CaseLawHit], key: str) -> int | None:
    """The 1-based rank within its court level of the decision ``key``
    names among one search's ``hits``, or ``None`` when absent.

    Ranks are the engine's (``lr_research.case_law.merge_hits``): by score
    within the level, ties in the order returned.
    """
    for position, hit in enumerate(hits):
        if key not in decision_keys(hit):
            continue
        same = [
            (index, other)
            for index, other in enumerate(hits)
            if other.level == hit.level
        ]
        same.sort(
            key=lambda pair: (
                -(pair[1].score if math.isfinite(pair[1].score) else -1e18),
                pair[0],
            )
        )
        return 1 + [index for index, _ in same].index(position)
    return None


def best_search_rank(
    result: CaseLawResult, key: str
) -> tuple[int | None, Search | None]:
    """The decision's best rank within its level in any single search.

    Returns
    -------
    tuple[int | None, Search | None]
        The rank (1-based) and the first search reaching it; ``(None,
        None)`` when no search returned the decision.
    """
    best: tuple[int | None, Search | None] = (None, None)
    for search, hits in zip(result.searches, result.results):
        rank = level_rank_of(hits, key)
        if rank is not None and (best[0] is None or rank < best[0]):
            best = (rank, search)
    return best


@dataclass
class GoldRow:
    """Where one gold decision ended up.

    ``search_rank`` is its best rank within its level in a single search
    (``search``: that search's record), ``pool`` whether the model choosing
    the reading set sees it, ``cited_by`` how many decisions found cite it.
    """

    label: str
    key: str
    level: str = ""
    rank: int | None = None
    level_rank: int | None = None
    read: bool = False
    issues: list[str] = field(default_factory=list)
    search_rank: int | None = None
    search: dict[str, Any] | None = None
    pool: bool = False
    cited_by: int = 0


@dataclass
class CaseReplay:
    """The replay of one plan: gold ranks, reading set and searches."""

    case: str
    plan: str
    forum_canton: str
    searches: int
    dropped: list[dict[str, Any]]
    gold: list[GoldRow]
    reading: list[dict[str, Any]]
    similar: int = 0
    seconds: float = 0.0
    warnings: list[str] = field(default_factory=list)
    low_awards: list[dict[str, Any]] = field(default_factory=list)
    top_leading: list[dict[str, Any]] = field(default_factory=list)

    @property
    def valid(self) -> bool:
        """Whether every search ran whole (no partial or failed search)."""
        return not self.warnings

    @property
    def gold_read(self) -> int:
        """Gold decisions in the reading set."""
        return sum(1 for row in self.gold if row.read)

    @property
    def gold_pool(self) -> int:
        """Gold decisions the model choosing the reading set sees."""
        return sum(1 for row in self.gold if row.pool)

    @property
    def mrr(self) -> float | None:
        """Mean of 1 / rank within the level over the gold decisions."""
        if not self.gold:
            return None
        return sum(
            1 / row.level_rank for row in self.gold if row.level_rank
        ) / len(self.gold)


def gold_rows(entries: Sequence[str]) -> list[GoldRow]:
    """One row per decision named by ``must_cite_decisions``."""
    rows: list[GoldRow] = []
    for entry in entries:
        citations = find_decision_citations(entry)
        if citations and all(row.key != citations[0].key for row in rows):
            rows.append(GoldRow(citations[0].label, citations[0].key))
    return rows


def score(
    case: str,
    plan_name: str,
    plan: Plan,
    result: CaseLawResult,
    gold: Sequence[str],
) -> CaseReplay:
    """Locate each gold decision in ``result``."""
    rows = gold_rows(gold)
    selected = {candidate.key for candidate in result.selected}
    pooled = chooser_pool(result.ranked, plan.forum_canton)
    pool = {candidate.key for candidate in pooled} | {
        candidate.key
        for candidate in forum_pool(result.ranked, plan.forum_canton)
    }
    read = keep_top_leading(result.selected, pooled)
    level_seen: dict[str, int] = {}
    for rank, candidate in enumerate(result.ranked, start=1):
        level = candidate.hit.level
        level_seen[level] = level_seen.get(level, 0) + 1
        keys = decision_keys(candidate.hit)
        for row in rows:
            if row.rank is None and row.key in keys:
                row.level, row.rank = level, rank
                row.level_rank = level_seen[level]
                row.read = candidate.key in selected
                row.pool = candidate.key in pool
                row.issues = list(candidate.issues)
                row.cited_by = candidate.cited_by
    for row in rows:
        row.search_rank, search = best_search_rank(result, row.key)
        row.search = None if search is None else search_record(search)
    reading = [
        {
            "level": candidate.hit.level,
            "canton": canton_of(candidate.hit),
            "citation": candidate.display,
            "source": candidate.hit.source,
            "record_key": candidate.hit.record_key,
            "score": round(candidate.score, 3),
            "forum_score": round(candidate.forum_score, 3),
            "issues": list(candidate.issues),
        }
        for candidate in result.selected
    ]
    return CaseReplay(
        case=case,
        plan=plan_name,
        forum_canton=plan.forum_canton,
        searches=len(result.searches),
        dropped=[search_record(search) for search in result.dropped],
        gold=rows,
        reading=reading,
        similar=sum(1 for s in result.searches if s.kind == "similar"),
        low_awards=[
            {
                "citation": candidate.display,
                "rate": rate,
                "gold": any(
                    row.key in decision_keys(candidate.hit) for row in rows
                ),
            }
            for rate, candidate in low_awards(
                read, low_award_pool(pooled, result.ranked, plan.forum_canton)
            )
        ],
        top_leading=[
            {
                "citation": candidate.display,
                "rank": [c.key for c in pooled].index(candidate.key) + 1,
                "gold": any(
                    row.key in decision_keys(candidate.hit) for row in rows
                ),
            }
            for candidate in read[len(result.selected) :]
        ],
    )


# Output -------------------------------------------------------------------------


def _number(value: int | None) -> str:
    return "-" if value is None else str(value)


def format_replay(replay: CaseReplay) -> str:
    """A plain-text report of one replay."""
    lines = [
        f"{replay.case} ({replay.plan}): {replay.searches} "
        f"searches ({replay.similar} similar), {len(replay.dropped)} "
        f"dropped, forum {replay.forum_canton or '-'}, "
        f"{replay.seconds:.1f} s"
    ]
    if not replay.valid:
        lines.append(
            "  INVALID: some searches were partial or failed, the ranks are "
            "void:"
        )
        lines += [f"    {warning}" for warning in replay.warnings]
    if replay.gold:
        width = max(len(row.label) for row in replay.gold)
        lines.append(
            f"  {'gold decision'.ljust(width)}  level     rank  in level"
            "  1-search  pool  read  cited  issues"
        )
        for row in replay.gold:
            lines.append(
                f"  {row.label.ljust(width)}  {(row.level or '-').ljust(8)}"
                f"  {_number(row.rank).rjust(4)}  "
                f"{_number(row.level_rank).rjust(8)}  "
                f"{_number(row.search_rank).rjust(8)}  "
                f"{'yes' if row.pool else 'no '}   "
                f"{'yes' if row.read else 'no '}   "
                f"{str(row.cited_by).rjust(5)}  {','.join(row.issues)}"
            )
        mrr = replay.mrr
        lines.append(
            f"  gold read {replay.gold_read}/{len(replay.gold)}, in pool "
            f"{replay.gold_pool}/{len(replay.gold)}, MRR in level "
            f"{0.0 if mrr is None else mrr:.2f}"
        )
    lines.append("  reading set:")
    for entry in replay.reading:
        canton = f" {entry['canton']}" if entry["canton"] else ""
        lines.append(
            f"    {entry['level']}{canton}: {entry['citation']} "
            f"(score {entry['score']}, forum {entry['forum_score']}; "
            f"{','.join(entry['issues'])})"
        )
    for leading in replay.top_leading:
        lines.append(
            f"  read as a leading decision ranked on top: "
            f"{leading['citation']} (pool rank {leading['rank']}"
            f"{', gold' if leading['gold'] else ''})"
        )
    for award in replay.low_awards:
        lines.append(
            f"  read for the lowest daily rate: {award['citation']} "
            f"({award['rate']:g} a day{', gold' if award['gold'] else ''})"
        )
    for search in replay.dropped:
        lines.append(
            f"  dropped [{search['kind']} {search['language']}] "
            f"{search['query']}"
        )
    return "\n".join(lines)


def format_total(replays: Sequence[CaseReplay]) -> str:
    """The gold decisions read, in the chooser's pool and found, the MRR in
    level and the seconds over the valid replays; the invalid ones are
    counted apart."""
    valid = [replay for replay in replays if replay.valid]
    rows = [row for replay in valid for row in replay.gold]
    read = sum(1 for row in rows if row.read)
    pool = sum(1 for row in rows if row.pool)
    found = sum(1 for row in rows if row.rank is not None)
    mrr = sum(1 / row.level_rank for row in rows if row.level_rank)
    seconds = sum(replay.seconds for replay in valid)
    total = (
        f"total over {len(valid)} plans: gold read {read}/{len(rows)}, "
        f"in pool {pool}/{len(rows)}, found {found}/{len(rows)}, "
        f"MRR in level {mrr / len(rows) if rows else 0.0:.2f}, "
        f"{seconds:.0f} s"
    )
    invalid = len(replays) - len(valid)
    if invalid:
        total += (
            f"; {invalid} invalid plan{'s' if invalid > 1 else ''} left out "
            "(partial or failed searches)"
        )
    return total


def replay_record(replay: CaseReplay) -> dict[str, Any]:
    """A replay as JSON, with its summary figures."""
    return {
        **asdict(replay),
        "gold_read": replay.gold_read,
        "gold_pool": replay.gold_pool,
        "mrr": replay.mrr,
        "valid": replay.valid,
    }


# CLI ----------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("plans", nargs="+", type=Path, help="plan files")
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument("--case", help="gold case id (one plan only)")
    parser.add_argument(
        "--port",
        help="module:function returning a CaseLawSearchPort "
        "(default: the Django adapter on ES_HOST_URL)",
    )
    parser.add_argument(
        "--rerank",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="override RERANK_ENABLED (default port only)",
    )
    parser.add_argument(
        "--dense",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="add or leave out the similar-decision searches (default: "
        "RESEARCH_DENSE_ENABLED, or whether the --port port has similar)",
    )
    parser.add_argument(
        "--no-forum",
        action="store_true",
        help="ignore the plan's forum canton",
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="build a stored research's searches anew from its trace (cap "
        "and deduplication included) instead of running them again as run",
    )
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        dest="overrides",
        metavar="module:NAME=<json>",
        help=(
            "override a module constant for the run (repeatable); the "
            "modules reading it as module.NAME see it, a copy imported "
            "by name does not"
        ),
    )
    parser.add_argument(
        "--languages", default="fr,de,it", help="Swiss query languages"
    )
    parser.add_argument(
        "--no-international",
        action="store_true",
        help="do not search the ECHR",
    )
    parser.add_argument("--json", type=Path, help="write the replays here")
    args = parser.parse_args(argv)

    if args.case and len(args.plans) > 1:
        raise SystemExit("--case needs exactly one plan")
    options = ResearchOptions(
        languages=tuple(code for code in args.languages.split(",") if code),
        include_international=not args.no_international,
    )
    gold = {
        case["id"]: case.get("must_cite_decisions", [])
        for case in json.loads(args.gold.read_text(encoding="utf-8"))
    }
    similar: SimilarCaseLawPort | None
    factory: Callable[[], CaseLawSearchPort]
    if args.port:
        factory = load_factory(args.port)
        port = factory()
        similar = similar_port_of(port, args.dense)
    else:
        factory, similar = django_ports(args.rerank, args.dense)
        if args.dense and similar is None:
            raise SystemExit(
                "--dense: the dense leg stays off (see the warning above)"
            )
        port = factory()
    for spec in args.overrides:
        apply_override(spec)

    replays = []
    for number, path in enumerate(args.plans):
        if number:
            # A port per plan: the port's warnings are the plan's alone.
            port = factory()
            if args.port:
                similar = similar_port_of(port, args.dense)
        raw = load_plan(path)
        case = args.case or str(raw.get("case") or "") or path.stem
        if case not in gold:
            print(
                f"{case}: not in the gold set, nothing scored", file=sys.stderr
            )
        started = time.perf_counter()
        if "search_trace" in raw and not args.rebuild:
            plan, searches, dropped = recorded_searches(
                raw,
                options,
                forum=not args.no_forum,
                dense=similar is not None,
            )
            result = replay(
                plan, port, options, (searches, dropped), similar_port=similar
            )
        else:
            if "search_trace" in raw:
                plan = plan_from_trace(raw, options, forum=not args.no_forum)
            else:
                plan = build_plan(raw, options, forum=not args.no_forum)
            result = replay(
                plan,
                port,
                options,
                similar_port=similar,
                question=str(raw.get("question") or ""),
            )
        seconds = time.perf_counter() - started
        replays.append(
            score(case, path.name, plan, result, gold.get(case, []))
        )
        replays[-1].seconds = seconds
        replays[-1].warnings = search_warnings(port, result)
        print(format_replay(replays[-1]))
    if len(replays) > 1:
        print(format_total(replays))
    if args.json:
        args.json.write_text(
            json.dumps(
                [replay_record(replay) for replay in replays],
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
