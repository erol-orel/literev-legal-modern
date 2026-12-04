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
    they ran (``lr_research.case_law.run_searches``), or
  * a hand-written plan in the planner's JSON shape (``language``,
    ``forum_canton``, ``issues`` with ``question``, ``queries``,
    ``adverse_queries`` and ``echr_queries``), such as those in
    ``scripts/retrieval_plans/``, validated like a planner reply
    (``lr_research.planning.validate_plan``) and searched as
    ``search_case_law`` does. Measure a change to how the searches are
    built (the cap, deduplication, the forum search) on such plans.

The gold case is ``--case``, else the plan's ``case`` key, else the file
name. For every gold decision (``must_cite_decisions``, matched by citation,
including the docket an ATF was published from) the script prints its rank
in the fused ranking, its rank within its court level and whether it is in
the reading set; then the reading set and the searches the cap dropped.
``MRR`` is the mean over the gold decisions of 1 / rank within the level
(0 for a decision not retrieved). A gold decision missing from the indexes
cannot be retrieved: compare runs on the same indexes.

The default port is the Django adapter on ``ES_HOST_URL`` (``django.setup()``
with ``DJANGO_SETTINGS_MODULE``, default ``config.settings.dev``); it only
reads. ``--rerank`` / ``--no-rerank`` override ``RERANK_ENABLED`` for it.
``--port module:function`` names another factory returning a
``CaseLawSearchPort``. ``--set module:NAME=<json>`` overrides a module
constant for the run (applied after the port is built), to measure a change
before making it. Nothing calls an LLM.

Usage::

    python scripts/replay_retrieval.py scripts/retrieval_plans/*.json
    python scripts/replay_retrieval.py research-42.json --case G1-crim-detention-compensation
    python scripts/replay_retrieval.py plan.json --no-forum
    python scripts/replay_retrieval.py plan.json --no-rerank --json out.json
    python scripts/replay_retrieval.py plan.json --set lr_research.case_law:MAX_SEARCHES=80
"""

from __future__ import annotations

import argparse
import importlib
import json
import os
import sys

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

from lr_contracts.research import CaseLawSearchPort
from lr_research import ResearchOptions
from lr_research.case_law import (
    CaseLawResult,
    Search,
    canton_of,
    run_searches,
    search_case_law,
    search_from_record,
    search_record,
)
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
        research, ``{"case", "language", "search_trace"}``.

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
        return {
            "case": data.get("case", ""),
            "language": memo.get("language", ""),
            "search_trace": trace,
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
    )
    if not forum:
        plan.forum_canton = ""
    return plan


def recorded_searches(
    raw: dict[str, Any], options: ResearchOptions, *, forum: bool = True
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

    Returns
    -------
    tuple[Plan, list[Search], list[Search]]
        A plan holding what the stage reads from it (language, issue ids,
        forum canton, regime changes), the searches run and those the cap
        dropped.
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
        ]

    searches = rebuild(trace.get("queries"))
    issues = dict.fromkeys(i for search in searches for i in search.issues)
    plan = Plan(
        language=str(raw.get("language") or options.languages[0]),
        title="",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=[PlannedIssue(issue, "") for issue in issues],
        procedure=[],
        evidence=[],
        regime_changes=[
            RegimeChange(str(change.get("act", "")), str(change["since"]))
            for change in trace.get("regime_changes") or []
            if isinstance(change, dict) and change.get("since")
        ],
        forum_canton=canton,
    )
    return plan, searches, rebuild(trace.get("dropped"))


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


def django_port(rerank: bool | None = None) -> CaseLawSearchPort:
    """The Django case-law adapter on ``ES_HOST_URL``.

    Parameters
    ----------
    rerank
        Overrides ``RERANK_ENABLED`` when not ``None``.
    """
    sys.path.insert(0, str(ROOT / "src" / "backend"))
    os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.dev")
    import django

    django.setup()
    from django.conf import settings
    from literev.libs.research.case_law import ElasticsearchCaseLawSearch
    from literev.libs.research.es_client import elasticsearch_client

    if rerank is not None:
        settings.RERANK_ENABLED = rerank
    port: CaseLawSearchPort = ElasticsearchCaseLawSearch(
        elasticsearch_client()
    )
    return port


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
    """
    sources = tuple(options.sources) if options.sources else None
    limits: dict[str, Any] = {
        "max_decisions": max(1, options.max_decisions),
        "per_level_min": max(0, options.per_level_min),
        "max_workers": max(1, options.max_workers),
        "on_step": lambda done, total: None,
    }
    if recorded is not None:
        searches, dropped = recorded
        return run_searches(
            plan, searches, port, dropped=dropped, sources=sources, **limits
        )
    return search_case_law(
        plan,
        port,
        languages=list(options.languages),
        sources=sources,
        include_international=options.include_international,
        **limits,
    )


@dataclass
class GoldRow:
    """Where one gold decision ended up."""

    label: str
    key: str
    level: str = ""
    rank: int | None = None
    level_rank: int | None = None
    read: bool = False
    issues: list[str] = field(default_factory=list)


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

    @property
    def gold_read(self) -> int:
        """Gold decisions in the reading set."""
        return sum(1 for row in self.gold if row.read)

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
                row.issues = list(candidate.issues)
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
    )


# Output -------------------------------------------------------------------------


def _number(value: int | None) -> str:
    return "-" if value is None else str(value)


def format_replay(replay: CaseReplay) -> str:
    """A plain-text report of one replay."""
    lines = [
        f"{replay.case} ({replay.plan}): {replay.searches} "
        f"searches, {len(replay.dropped)} dropped, forum "
        f"{replay.forum_canton or '-'}"
    ]
    if replay.gold:
        width = max(len(row.label) for row in replay.gold)
        lines.append(
            f"  {'gold decision'.ljust(width)}  level     rank  in level  read"
            "  issues"
        )
        for row in replay.gold:
            lines.append(
                f"  {row.label.ljust(width)}  {(row.level or '-').ljust(8)}"
                f"  {_number(row.rank).rjust(4)}  "
                f"{_number(row.level_rank).rjust(8)}  "
                f"{'yes' if row.read else 'no '}   {','.join(row.issues)}"
            )
        mrr = replay.mrr
        lines.append(
            f"  gold read {replay.gold_read}/{len(replay.gold)}, MRR in level "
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
    for search in replay.dropped:
        lines.append(
            f"  dropped [{search['kind']} {search['language']}] "
            f"{search['query']}"
        )
    return "\n".join(lines)


def replay_record(replay: CaseReplay) -> dict[str, Any]:
    """A replay as JSON, with its summary figures."""
    return {**asdict(replay), "gold_read": replay.gold_read, "mrr": replay.mrr}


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
        "--no-forum",
        action="store_true",
        help="ignore the plan's forum canton",
    )
    parser.add_argument(
        "--set",
        action="append",
        default=[],
        dest="overrides",
        metavar="module:NAME=<json>",
        help="override a module constant for the run (repeatable)",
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
    port = load_factory(args.port)() if args.port else django_port(args.rerank)
    for spec in args.overrides:
        apply_override(spec)

    replays = []
    for path in args.plans:
        raw = load_plan(path)
        case = args.case or str(raw.get("case") or "") or path.stem
        if case not in gold:
            print(
                f"{case}: not in the gold set, nothing scored", file=sys.stderr
            )
        if "search_trace" in raw:
            plan, searches, dropped = recorded_searches(
                raw, options, forum=not args.no_forum
            )
            result = replay(plan, port, options, (searches, dropped))
        else:
            plan = build_plan(raw, options, forum=not args.no_forum)
            result = replay(plan, port, options)
        replays.append(
            score(case, path.name, plan, result, gold.get(case, []))
        )
        print(format_replay(replays[-1]))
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
