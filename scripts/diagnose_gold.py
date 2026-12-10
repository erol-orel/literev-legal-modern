#!/usr/bin/env python3
"""Say why the case-law stage misses or ranks low each gold decision.

``scripts/replay_retrieval.py`` tells where each gold decision of the gold
set (``scripts/research_gold_set.json``) ends up; this script tells why. It
replays the plans the same way (stored research or hand-written plan, the
same options, ``--rebuild`` and ``--set`` included; keyword searches only,
no dense leg), then, for each gold decision:

1. looks it up in every case-law index by citation, docket or record key
   (``literev.libs.research.gold_probe.GoldProbe.locate``): source, record
   key, court level, language and date, or ``missing``;
2. probes every search the plan ran or the cap dropped (forum, rule,
   adverse and ECHR searches) with the exact Elasticsearch sub-search the
   engine sends for the decision's court level, restricted to the decision:
   whether it matches and at which rank among the level's hits; if not,
   whether it matches without the language filter, without requiring most
   of the query's words, or without both, and which words it lacks;
3. names the first cause that applies:

   ``missing``
       in no case-law index;
   ``read``
       in the reading set of the quotas;
   ``pool``
       in the pool the model chooses the reading set from
       (``lr_research.choosing.chooser_pool``), not read by the quotas;
   ``fused-low``
       found by a search but ranked out of that pool after fusion;
   ``dropped``
       a search the cap dropped would have returned it;
   ``depth``
       a search matches it, below the hits a search keeps per court level
       (``SEARCH_SIZE`` interleaved over the levels);
   ``language``
       the language filter excludes it (tagged with another language);
   ``terms``
       a search would match it without requiring most of its words;
   ``language+terms``
       only without both;
   ``no-match``
       no search reaching its court level matches any of its words;
   ``scope``
       no search reaches its court level or index (sources, forum canton).

One line per gold decision, then the causes counted over all of them. The
line gives the decision's fused rank and rank within its level, its best
rank in a single search, whether it is in the chooser's pool and read, how
many decisions found cite it, how many run searches match it (``match
m/n``: matching / reaching its level) and how many dropped ones would.
Ranks are Elasticsearch's, before any reranking. Read-only; nothing calls a
model. Runs inside the app container, like ``replay_retrieval.py``.

Usage::

    python scripts/diagnose_gold.py scripts/retrieval_plans/*.json
    python scripts/diagnose_gold.py /tmp/replay/research-*.json --rebuild
    python scripts/diagnose_gold.py plan.json --json diagnosis.json
"""

from __future__ import annotations

import argparse
import json
import sys
import time

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Protocol, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent))

import replay_retrieval

from lr_research import ResearchOptions
from lr_research.case_law import CaseLawResult, Search, search_record
from lr_research.model import Plan

CAUSES: tuple[str, ...] = (
    "missing",
    "read",
    "pool",
    "fused-low",
    "dropped",
    "depth",
    "language",
    "terms",
    "language+terms",
    "no-match",
    "scope",
)
QUERY_CHARS = 70


class Probe(Protocol):
    """One search's outcome for one document (``gold_probe.Probe``)."""

    in_scope: bool
    rank: int | None
    unfiltered: bool
    lenient: bool
    loose: bool
    words: list[str]
    present: list[str]
    needed: int
    error: str


class Prober(Protocol):
    """Locates a gold decision and probes searches for it
    (``gold_probe.GoldProbe``)."""

    def locate(self, key: str, label: str) -> Sequence[Any]: ...

    def probe(
        self, decision: Any, searches: Sequence[Search]
    ) -> list[Any]: ...


@dataclass
class SearchOutcome:
    """What one search reaching the gold decision's level does with it.

    ``returned`` is its rank within its level among the hits the engine kept
    (run searches only); ``rank`` its rank among Elasticsearch's hits for
    the exact sub-search (``None``: no match).
    """

    search: dict[str, Any]
    ran: bool
    returned: int | None = None
    rank: int | None = None
    unfiltered: bool = False
    lenient: bool = False
    loose: bool = False
    words: list[str] = field(default_factory=list)
    present: list[str] = field(default_factory=list)
    needed: int = 1
    error: str = ""

    @property
    def missing(self) -> list[str]:
        """The query's words the decision lacks."""
        return [word for word in self.words if word not in self.present]


@dataclass
class GoldDiagnosis:
    """Where one gold decision ended up and why."""

    case: str
    label: str
    key: str
    documents: list[dict[str, Any]]
    rank: int | None = None
    level_rank: int | None = None
    search_rank: int | None = None
    pool: bool = False
    read: bool = False
    cited_by: int = 0
    former_law: bool = False
    searches: list[SearchOutcome] = field(default_factory=list)
    cause: str = ""
    detail: str = ""


# Probing ----------------------------------------------------------------------


def _better(first: Probe, second: Probe) -> Probe:
    """The probe of the two documents (ATF, docket) that comes closer."""

    def closeness(probe: Probe) -> tuple[Any, ...]:
        return (
            probe.rank is None,
            probe.rank or 0,
            not probe.unfiltered,
            not probe.lenient,
            not probe.loose,
            -len(probe.present),
        )

    return first if closeness(first) <= closeness(second) else second


def returned_depth(result: CaseLawResult) -> dict[str, int]:
    """The most hits of each court level one run search kept."""
    depth: dict[str, int] = {}
    for hits in result.results:
        counts: dict[str, int] = {}
        for hit in hits:
            counts[hit.level] = counts.get(hit.level, 0) + 1
        for level, count in counts.items():
            depth[level] = max(depth.get(level, 0), count)
    return depth


def probed_searches(result: CaseLawResult) -> list[tuple[Search, bool, int]]:
    """The keyword searches to probe: ``(search, ran, position)``, the run
    ones first (``position`` indexes ``result.results``, ``-1`` when
    dropped)."""
    run = [
        (search, True, position)
        for position, search in enumerate(result.searches)
        if search.kind != "similar"
    ]
    return run + [(search, False, -1) for search in result.dropped]


def outcomes(
    prober: Prober,
    documents: Sequence[Any],
    key: str,
    result: CaseLawResult,
) -> list[SearchOutcome]:
    """Each search reaching one of ``documents``, with its best outcome."""
    searches = probed_searches(result)
    best: list[Probe | None] = [None] * len(searches)
    for document in documents:
        for number, probe in enumerate(
            prober.probe(document, [search for search, _, _ in searches])
        ):
            if not probe.in_scope:
                continue
            known = best[number]
            best[number] = probe if known is None else _better(known, probe)
    found: list[SearchOutcome] = []
    for (search, ran, position), probe in zip(searches, best):
        if probe is None:
            continue
        found.append(
            SearchOutcome(
                search=search_record(search),
                ran=ran,
                returned=(
                    replay_retrieval.level_rank_of(
                        result.results[position], key
                    )
                    if ran and position < len(result.results)
                    else None
                ),
                rank=probe.rank,
                unfiltered=probe.unfiltered,
                lenient=probe.lenient,
                loose=probe.loose,
                words=list(probe.words),
                present=list(probe.present),
                needed=probe.needed,
                error=probe.error,
            )
        )
    return found


def former_law(plan: Plan, documents: Sequence[Any]) -> bool:
    """Whether every document predates the plan's latest regime change
    (the engine then scales its score down)."""
    since = [
        change.since[:10] for change in plan.regime_changes if change.since
    ]
    if not since or not documents:
        return False
    cutoff = max(since)
    return all(
        document.date and document.date[:10] < cutoff for document in documents
    )


# Causes -------------------------------------------------------------------------


def _query(outcome: SearchOutcome) -> str:
    search = outcome.search
    query = str(search["query"])
    if len(query) > QUERY_CHARS:
        query = query[: QUERY_CHARS - 1] + "…"
    return f'[{search["kind"]} {search["language"]}] "{query}"'


def classify(
    diagnosis: GoldDiagnosis, depth: dict[str, int]
) -> tuple[str, str]:
    """The first cause (``CAUSES``) that explains ``diagnosis``, and its
    evidence."""
    found = (
        f"fused rank {diagnosis.rank}, {diagnosis.level_rank} in its level, "
        f"best single-search rank {diagnosis.search_rank}"
    )
    if diagnosis.read:
        return "read", found
    if diagnosis.pool:
        return "pool", f"{found}; the quotas leave it to the chooser"
    if diagnosis.rank is not None:
        return "fused-low", f"{found}; out of the chooser's pool"
    if not diagnosis.documents:
        return "missing", "in no case-law index"
    reaching = diagnosis.searches
    if not reaching:
        return "scope", "no search reaches its court level or index"
    level = str(diagnosis.documents[0]["level"])
    kept = depth.get(level, 0)
    matched = sorted(
        (o for o in reaching if o.rank is not None),
        key=lambda o: (o.rank or 0, not o.ran),
    )
    dropped = [o for o in matched if not o.ran and (o.rank or 0) <= kept]
    if dropped:
        return (
            "dropped",
            f"{_query(dropped[0])} ranks it {dropped[0].rank} in its level "
            f"(a search keeps up to {kept}) but the cap dropped it",
        )
    if matched:
        return (
            "depth",
            f"{len(matched)} searches match it, best rank {matched[0].rank} "
            f"in its level with {_query(matched[0])}; a search keeps up to "
            f"{kept}",
        )
    language = str(diagnosis.documents[0].get("language") or "-")
    for cause, flag in (
        ("language", "unfiltered"),
        ("terms", "lenient"),
        ("language+terms", "loose"),
    ):
        flagged = [o for o in reaching if getattr(o, flag)]
        if not flagged:
            continue
        closest = max(flagged, key=lambda o: len(o.present) - o.needed)
        words = (
            f"has {len(closest.present)}/{len(closest.words)} words, needs "
            f"{closest.needed}; lacks {', '.join(closest.missing) or '-'}"
        )
        if cause == "language":
            return cause, (
                f"tagged {language}: {len(flagged)} searches would match it "
                f"without the language filter, e.g. {_query(closest)}"
            )
        return cause, f"{_query(closest)} {words}"
    closest = max(reaching, key=lambda o: len(o.present))
    return "no-match", (
        f"none of {len(reaching)} searches matches it; closest "
        f"{_query(closest)} has {len(closest.present)}/{len(closest.words)} "
        f"words, lacks {', '.join(closest.missing) or '-'}"
    )


def diagnose(
    case: str,
    plan: Plan,
    result: CaseLawResult,
    replay: replay_retrieval.CaseReplay,
    prober: Prober,
) -> list[GoldDiagnosis]:
    """Diagnose each gold decision of one replayed plan.

    Parameters
    ----------
    case
        The gold case id.
    plan
        The plan replayed.
    result
        The case-law stage's result.
    replay
        :func:`replay_retrieval.score`'s reply for it.
    prober
        Locates each decision and probes the searches for it.

    Returns
    -------
    list[GoldDiagnosis]
        One per gold decision, in the gold set's order.
    """
    depth = returned_depth(result)
    diagnoses: list[GoldDiagnosis] = []
    for row in replay.gold:
        documents = list(prober.locate(row.key, row.label))
        diagnosis = GoldDiagnosis(
            case=case,
            label=row.label,
            key=row.key,
            documents=[asdict(document) for document in documents],
            rank=row.rank,
            level_rank=row.level_rank,
            search_rank=row.search_rank,
            pool=row.pool,
            read=row.read,
            cited_by=row.cited_by,
            former_law=former_law(plan, documents),
        )
        if documents:
            diagnosis.searches = outcomes(prober, documents, row.key, result)
        diagnosis.cause, diagnosis.detail = classify(diagnosis, depth)
        diagnoses.append(diagnosis)
    return diagnoses


# Output -------------------------------------------------------------------------


def _number(value: int | None) -> str:
    return "-" if value is None else str(value)


def format_diagnosis(diagnosis: GoldDiagnosis, width: int = 0) -> str:
    """One line for one gold decision."""
    head = f"{diagnosis.case} {diagnosis.label.ljust(width)}"
    if diagnosis.cause == "missing":
        return f"{head}  {diagnosis.cause}: {diagnosis.detail}"
    where = "not located"
    if diagnosis.documents:
        document = diagnosis.documents[0]
        where = (
            f"{document['level']} {document['language'] or '-'} "
            f"{document['date'] or '-'} {document['source']}:"
            f"{document['record_key']}"
        )
    if len(diagnosis.documents) > 1:
        where += f" (+{len(diagnosis.documents) - 1})"
    reaching = [o for o in diagnosis.searches if o.ran]
    dropped = [
        o for o in diagnosis.searches if not o.ran and o.rank is not None
    ]
    figures = (
        f"rank {_number(diagnosis.rank)}/{_number(diagnosis.level_rank)} "
        f"1-search {_number(diagnosis.search_rank)} "
        f"pool {'y' if diagnosis.pool else 'n'} "
        f"read {'y' if diagnosis.read else 'n'} cited {diagnosis.cited_by} "
        f"match {sum(1 for o in reaching if o.rank is not None)}/"
        f"{len(reaching)} dropped {len(dropped)}"
    )
    former = " former-law" if diagnosis.former_law else ""
    return (
        f"{head}  {where}  {figures}{former}  "
        f"{diagnosis.cause}: {diagnosis.detail}"
    )


def format_summary(diagnoses: Sequence[GoldDiagnosis]) -> str:
    """The causes counted over every gold decision, with their labels."""
    by_cause: dict[str, list[str]] = {}
    for diagnosis in diagnoses:
        by_cause.setdefault(diagnosis.cause, []).append(
            f"{diagnosis.case} {diagnosis.label}"
        )
    counts = ", ".join(
        f"{cause} {len(by_cause[cause])}"
        for cause in CAUSES
        if cause in by_cause
    )
    lines = [f"causes over {len(diagnoses)} gold decisions: {counts}"]
    for cause in CAUSES:
        if cause in by_cause and cause != "read":
            lines.append(f"  {cause}: {'; '.join(by_cause[cause])}")
    return "\n".join(lines)


def format_header(
    case: str,
    plan_name: str,
    plan: Plan,
    result: CaseLawResult,
    seconds: float,
) -> str:
    """The plan's line: searches run and dropped, depth per level, time."""
    depth = ", ".join(
        f"{level} {count}" for level, count in returned_depth(result).items()
    )
    return (
        f"{case} ({plan_name}): {len(result.searches)} searches run, "
        f"{len(result.dropped)} dropped, forum {plan.forum_canton or '-'}, "
        f"kept per level up to {depth or '-'}, {seconds:.1f} s"
    )


# CLI ----------------------------------------------------------------------------


def django_prober(
    rerank: bool | None,
) -> tuple[Any, Prober]:
    """The Django case-law adapter on ``ES_HOST_URL`` and its probe: one
    port from the replay's factory, for every plan."""
    factory, _similar = replay_retrieval.django_ports(rerank, dense=False)
    port = factory()
    from literev.libs.research.case_law import ElasticsearchCaseLawSearch
    from literev.libs.research.es_client import elasticsearch_client
    from literev.libs.research.gold_probe import GoldProbe

    if not isinstance(port, ElasticsearchCaseLawSearch):
        raise SystemExit("the gold probe needs the Elasticsearch adapter")
    return port, GoldProbe(elasticsearch_client(), port)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("plans", nargs="+", type=Path, help="plan files")
    parser.add_argument(
        "--gold", type=Path, default=replay_retrieval.DEFAULT_GOLD
    )
    parser.add_argument("--case", help="gold case id (one plan only)")
    parser.add_argument(
        "--rerank",
        action=argparse.BooleanOptionalAction,
        default=None,
        help="override RERANK_ENABLED for the replay",
    )
    parser.add_argument(
        "--no-forum",
        action="store_true",
        help="ignore the plan's forum canton",
    )
    parser.add_argument(
        "--rebuild",
        action="store_true",
        help="build a stored research's searches anew from its trace",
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
    parser.add_argument("--json", type=Path, help="write the diagnoses here")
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
    port, prober = django_prober(args.rerank)
    for spec in args.overrides:
        replay_retrieval.apply_override(spec)

    diagnoses: list[GoldDiagnosis] = []
    for path in args.plans:
        raw = replay_retrieval.load_plan(path)
        case = args.case or str(raw.get("case") or "") or path.stem
        if case not in gold:
            print(
                f"{case}: not in the gold set, nothing to diagnose",
                file=sys.stderr,
            )
            continue
        started = time.perf_counter()
        if "search_trace" in raw and not args.rebuild:
            plan, searches, dropped = replay_retrieval.recorded_searches(
                raw, options, forum=not args.no_forum
            )
            result = replay_retrieval.replay(
                plan, port, options, (searches, dropped)
            )
        else:
            if "search_trace" in raw:
                plan = replay_retrieval.plan_from_trace(
                    raw, options, forum=not args.no_forum
                )
            else:
                plan = replay_retrieval.build_plan(
                    raw, options, forum=not args.no_forum
                )
            result = replay_retrieval.replay(plan, port, options)
        seconds = time.perf_counter() - started
        replay = replay_retrieval.score(
            case, path.name, plan, result, gold[case]
        )
        print(format_header(case, path.name, plan, result, seconds))
        found = diagnose(case, plan, result, replay, prober)
        width = max((len(d.label) for d in found), default=0)
        for diagnosis in found:
            print(format_diagnosis(diagnosis, width))
        diagnoses += found
    if diagnoses:
        print(format_summary(diagnoses))
    if args.json:
        args.json.write_text(
            json.dumps(
                [asdict(diagnosis) for diagnosis in diagnoses],
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
