#!/usr/bin/env python3
"""Offline quality evaluation for the legal research engine (lr-research).

A research memo is only useful if it finds the provisions and the leading
decisions a specialist would cite, covers the points a specialist would make,
and survives its own verification. This standalone script (no Django) scores
memos against the hand-made gold set ``scripts/research_gold_set.json``:

  * **Statutes recall** - share of the gold provisions (``must_cite_statutes``,
    one per paragraph or letter) covered by the memo's ``legal_bases``. A
    memo citing a whole paragraph covers its letters; citing the wrong
    paragraph does not count.
  * **Decisions recall** - share of the gold decisions
    (``must_cite_decisions``) the memo retrieved and analysed (in
    ``case_law``), matched by citation (ATF / BGE / DTF, docket, cantonal
    reference, ECtHR application). ``mentioned`` also counts decisions only
    named in the memo (for example "cited in [S1]").
  * **Pinpoints** - of the gold decisions retrieved, how many carry the gold
    considérant (in the record's pinpoint or one of its points).
  * **Key points** - share of the gold ``key_points`` the memo covers, by
    language-neutral keywords: the decisions, articles and figures each point
    names. A point counts as covered when at least half of its keywords occur
    in the memo. Points without such keywords are not scored.
  * **Verification** - the memo's own ratios (citations and quotes verified),
    its warnings and its unsupported statements, and what the verifier
    removed or left unverified.
  * **Practice** - what a practising lawyer checks on the memo's shape
    (docs/legal-research.md, "Content rules"): the words of page 1 (short
    answer, assessment, next steps), whether the figure is computed
    (``amounts.calculation`` determined), whether every deadline has its
    trigger, at most four issues of at most 250 words, at most three
    scenarios, gaps without issue ids or source keys, no « not verified »
    label in the prose, and decisions on both sides. Each rule is reported
    per memo and as the share of memos that meet it. These need no gold
    answer: they also score memos of questions outside the gold set.

Memos are read from a directory of ``<case id>.json`` files (the ``result``
of a research, as stored by the API). With ``--ports``, the script first runs
the engine itself: ``module:function`` names a factory returning
``lr_research.ResearchPorts`` wired to real services (for example a module
that calls ``django.setup()`` and builds the Django adapters); the memos are
written to ``--memos`` and then scored.

Usage::

    python scripts/eval_research.py --memos memos/
    python scripts/eval_research.py --memos memos/ --only G1-crim-detention-compensation
    python scripts/eval_research.py --memos memos/ --json scores.json
    python scripts/eval_research.py --ports my_ports:build --memos memos/
"""

from __future__ import annotations

import argparse
import importlib
import json
import math
import re
import sys
import time

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GOLD = ROOT / "scripts" / "research_gold_set.json"
# The default of RESEARCH_LLM_MAX_CONTEXT: production sizes the brief from it.
DEFAULT_CONTEXT_TOKENS = 128000

try:  # Installed in the uv workspace; otherwise use the checkout.
    import lr_research  # noqa: F401
except ImportError:  # pragma: no cover - depends on the environment
    for lib in ("lr-contracts", "lr-fedlex", "lr-legal", "lr-research"):
        sys.path.insert(0, str(ROOT / "libs" / lib / "src"))

from lr_research.citations import find_decision_citations
from lr_research.references import (
    canonical_act,
    find_references,
    parse_references,
)
from lr_research.markers import MARKER_RE
from lr_research.text import number_values, pinpoint_numbers

_NUMBER_RE = re.compile(
    r"(?<![\w.'\N{RIGHT SINGLE QUOTATION MARK}])"
    r"\d[\d'\N{RIGHT SINGLE QUOTATION MARK}]*(?:[.,]\d+)?"
)


# Matching ---------------------------------------------------------------------


@dataclass(frozen=True)
class Provision:
    """A statute reference reduced to what is compared."""

    act: str
    article: str
    paragraph: str = ""
    letter: str = ""

    def covered_by(self, other: Provision) -> bool:
        """Whether ``other`` (a memo citation) covers this gold provision."""
        return (
            self.act == other.act
            and self.article == other.article
            and (
                not other.paragraph
                or not self.paragraph
                or other.paragraph == self.paragraph
            )
            and (
                not other.letter
                or not self.letter
                or other.letter == self.letter
            )
        )

    def label(self) -> str:
        parts = [f"art. {self.article}"]
        if self.paragraph:
            parts.append(f"al. {self.paragraph}")
        if self.letter:
            parts.append(f"let. {self.letter}")
        return " ".join([*parts, self.act])


def gold_provisions(entries: Iterable[str]) -> list[Provision]:
    """Each paragraph or letter named by the gold ``must_cite_statutes``."""
    found: list[Provision] = []
    for entry in entries:
        for reference in parse_references(entry):
            provision = Provision(
                canonical_act(reference.act),
                reference.article,
                reference.paragraph,
                reference.letter,
            )
            if provision not in found:
                found.append(provision)
    return found


def memo_provisions(memo: dict[str, Any]) -> list[Provision]:
    """The provisions of the memo's verified ``legal_bases``."""
    return [
        Provision(
            canonical_act(str(basis.get("act", ""))),
            str(basis.get("article", "")),
            str(basis.get("paragraph", "") or ""),
            str(basis.get("letter", "") or ""),
        )
        for basis in memo.get("legal_bases", [])
    ]


@dataclass(frozen=True)
class GoldDecision:
    """A decision of the gold set: its key and its pinpoint numbers."""

    key: str
    label: str
    pinpoints: tuple[str, ...]


def gold_decisions(entries: Iterable[str]) -> list[GoldDecision]:
    """The decisions named by the gold ``must_cite_decisions``."""
    found: list[GoldDecision] = []
    for entry in entries:
        citations = find_decision_citations(entry)
        if not citations:
            continue
        first = citations[0]
        # "consid. 3.1 (et 3.2)", "E. 4.2-4.3": every number after it.
        numbers = tuple(pinpoint_numbers(entry[first.end :]))
        if all(decision.key != first.key for decision in found):
            found.append(GoldDecision(first.key, first.label, numbers))
    return found


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def memo_text(memo: dict[str, Any]) -> str:
    """Every text of the memo except the engine's verification report."""
    parts = {k: v for k, v in memo.items() if k not in {"verification"}}
    return "\n".join(_strings(parts))


def _record_keys(record: dict[str, Any]) -> set[str]:
    text = f"{record.get('citation', '')} {record.get('record_key', '')}"
    keys = {citation.key for citation in find_decision_citations(text)}
    return keys


def _record_pinpoints(record: dict[str, Any]) -> set[str]:
    numbers = set(pinpoint_numbers(record.get("pinpoint", "")))
    for point in record.get("points", []) or []:
        numbers |= set(pinpoint_numbers(point.get("pinpoint", "")))
    return numbers


def _pinpoint_matches(gold: Sequence[str], memo: set[str]) -> bool:
    for wanted in gold:
        for have in memo:
            if (
                have == wanted
                or have.startswith(wanted + ".")
                or wanted.startswith(have + ".")
            ):
                return True
    return False


def _numbers(text: str) -> set[float]:
    values: set[float] = set()
    for match in _NUMBER_RE.finditer(text):
        values |= {round(v, 2) for v in number_values(match.group(0))}
    return values


def _blank(text: str, spans: Iterable[tuple[int, int]]) -> str:
    chars = list(text)
    for start, end in spans:
        for index in range(max(0, start), min(len(chars), end)):
            chars[index] = " "
    return "".join(chars)


@dataclass(frozen=True)
class Anchors:
    """The language-neutral keywords of a text."""

    decisions: frozenset[str]
    articles: frozenset[tuple[str, str]]
    numbers: frozenset[float]

    @property
    def size(self) -> int:
        return len(self.decisions) + len(self.articles) + len(self.numbers)


def anchors(text: str) -> Anchors:
    """Decisions, articles and figures named in ``text``."""
    citations = find_decision_citations(text)
    references = find_references(text)
    articles = {
        (canonical_act(reference.act), reference.article)
        for found in references
        for reference in found.references
    }
    rest = _blank(
        text,
        [(c.start, c.stop) for c in citations]
        + [(found.start, found.end) for found in references],
    )
    return Anchors(
        frozenset(c.key for c in citations),
        frozenset(articles),
        frozenset(_numbers(rest)),
    )


def point_covered(point: Anchors, memo: Anchors) -> bool | None:
    """Whether the memo names at least half of the point's keywords.

    ``None`` when the point has no keyword to look for.
    """
    if not point.size:
        return None
    present = (
        len(point.decisions & memo.decisions)
        + len(point.articles & memo.articles)
        + len(point.numbers & memo.numbers)
    )
    return present >= math.ceil(point.size / 2)


# Scoring ----------------------------------------------------------------------


@dataclass
class CaseScore:
    """The scores of one memo against its gold case."""

    id: str
    language: str
    status: str = "ok"
    statutes_found: int = 0
    statutes_total: int = 0
    decisions_found: int = 0
    decisions_mentioned: int = 0
    decisions_total: int = 0
    pinpoints_found: int = 0
    key_points_covered: int = 0
    key_points_scored: int = 0
    citations_verified: int = 0
    citations_total: int = 0
    quotes_verified: int = 0
    quotes_total: int = 0
    warnings: int = 0
    unsupported: int = 0
    removed: int = 0
    unverified: int = 0
    page_one_words: int = 0
    calculation: str = "none"
    deadlines_with_trigger: int = 0
    deadlines_total: int = 0
    issues: int = 0
    max_issue_words: int = 0
    scenarios: int = 0
    ids_in_gaps: int = 0
    inline_marks: int = 0
    sides: str = "-"
    missing_statutes: list[str] = field(default_factory=list)
    missing_decisions: list[str] = field(default_factory=list)
    uncovered_points: list[int] = field(default_factory=list)

    def ratio(self, found: str, total: str) -> float | None:
        denominator = getattr(self, total)
        return getattr(self, found) / denominator if denominator else None


def score_memo(case: dict[str, Any], memo: dict[str, Any]) -> CaseScore:
    """Score one memo against one gold case.

    Parameters
    ----------
    case
        A gold case (``must_cite_statutes``, ``must_cite_decisions``,
        ``key_points``).
    memo
        The memo produced for ``case["question"]``.

    Returns
    -------
    CaseScore
        Counts for every metric, with what was missed.
    """
    score = CaseScore(case["id"], case.get("language", ""))

    wanted = gold_provisions(case.get("must_cite_statutes", []))
    cited = memo_provisions(memo)
    score.statutes_total = len(wanted)
    for provision in wanted:
        if any(provision.covered_by(other) for other in cited):
            score.statutes_found += 1
        else:
            score.missing_statutes.append(provision.label())

    decisions = gold_decisions(case.get("must_cite_decisions", []))
    records = memo.get("case_law", [])
    text = memo_text(memo)
    mentioned = {c.key for c in find_decision_citations(text)}
    score.decisions_total = len(decisions)
    for decision in decisions:
        record = next(
            (r for r in records if decision.key in _record_keys(r)), None
        )
        if record is not None:
            score.decisions_found += 1
            if decision.pinpoints and _pinpoint_matches(
                decision.pinpoints, _record_pinpoints(record)
            ):
                score.pinpoints_found += 1
        else:
            score.missing_decisions.append(decision.label)
        if record is not None or decision.key in mentioned:
            score.decisions_mentioned += 1

    memo_anchors = anchors(text)
    memo_anchors = Anchors(
        memo_anchors.decisions,
        memo_anchors.articles | {(p.act, p.article) for p in cited},
        memo_anchors.numbers,
    )
    for number, point in enumerate(case.get("key_points", []), start=1):
        covered = point_covered(anchors(point), memo_anchors)
        if covered is None:
            continue
        score.key_points_scored += 1
        if covered:
            score.key_points_covered += 1
        else:
            score.uncovered_points.append(number)

    verification = memo.get("verification", {}) or {}
    score.citations_verified = int(verification.get("citations_verified", 0))
    score.citations_total = int(verification.get("citations_total", 0))
    score.quotes_verified = int(verification.get("quotes_verified", 0))
    score.quotes_total = int(verification.get("quotes_total", 0))
    score.warnings = len(verification.get("warnings", []) or [])
    score.unsupported = len(
        verification.get("unsupported_statements", []) or []
    )
    score.removed = int(verification.get("removed", 0) or 0)
    score.unverified = int(verification.get("unverified", 0) or 0)
    score_practice(score, memo)
    return score


# Practice ----------------------------------------------------------------------

PAGE_ONE_WORDS = 350
MAX_ISSUES = 4
MAX_ISSUE_WORDS = 250
MAX_SCENARIOS = 3
# An issue id (« I3 ») or a source key (« ge_tp », « CH_BGer_006_… »).
_ID_OR_KEY_RE = re.compile(
    r"\bI\d{1,2}\b|\b[a-z]{2,}_[a-z0-9_]+\b|\b[A-Z]{2}_[A-Za-z]+_\d{3}\b"
)
_INLINE_MARK_RE = re.compile(
    r"\((?:montant|durée|Betrag|Dauer|importo|durata|amount|duration) "
    r"(?:non vérifiée?|nicht überprüft|non verificat[ao]|not verified)\)"
)
UNKNOWN_TRIGGER = (
    "point de départ à confirmer",
    "Fristbeginn zu bestätigen",
    "decorrenza da confermare",
    "starting point to be confirmed",
)


def _words(text: str) -> int:
    return len(MARKER_RE.sub(" ", text or "").split())


def score_practice(score: CaseScore, memo: dict[str, Any]) -> None:
    """Fill the practice metrics of ``score`` from ``memo``, in place."""
    assessment = memo.get("assessment") or {}
    steps = memo.get("next_steps") or []
    page_one = [memo.get("short_answer", "")]
    page_one += [
        (assessment.get(key) or {}).get("reason", "")
        for key in ("chances", "confidence")
    ]
    page_one += [step.get("action", "") for step in steps]
    score.page_one_words = sum(_words(text) for text in page_one)

    calculation = (memo.get("amounts") or {}).get("calculation")
    if calculation:
        score.calculation = (
            "determined" if calculation.get("determined") else "undetermined"
        )

    for step in [*steps, *(memo.get("procedure") or [])]:
        if not step.get("deadline"):
            continue
        score.deadlines_total += 1
        trigger = step.get("trigger", "")
        if trigger and trigger not in UNKNOWN_TRIGGER:
            score.deadlines_with_trigger += 1

    issues = memo.get("issues") or []
    score.issues = len(issues)
    score.max_issue_words = max(
        (
            _words(
                f"{issue.get('analysis', '')} {issue.get('conclusion', '')}"
            )
            for issue in issues
        ),
        default=0,
    )
    score.scenarios = len(assessment.get("scenarios") or [])
    score.ids_in_gaps = sum(
        len(_ID_OR_KEY_RE.findall(gap)) for gap in memo.get("gaps") or []
    )
    body = {
        key: value
        for key, value in memo.items()
        if key not in {"verification", "search_trace", "case_law"}
    }
    score.inline_marks = sum(
        len(_INLINE_MARK_RE.findall(text)) for text in _strings(body)
    )
    stances = {
        record.get("stance")
        for record in memo.get("case_law") or []
        if record.get("cited_in_body", True)
    }
    favourable = bool(stances & {"favourable", "mixed"})
    adverse = bool(stances & {"adverse", "mixed"})
    score.sides = (
        "both"
        if favourable and adverse
        else "for"
        if favourable
        else "against"
        if adverse
        else "-"
    )


PRACTICE_RULES: tuple[tuple[str, Callable[[CaseScore], bool]], ...] = (
    ("page 1", lambda s: s.page_one_words <= PAGE_ONE_WORDS),
    ("figure", lambda s: s.calculation == "determined"),
    ("triggers", lambda s: s.deadlines_with_trigger == s.deadlines_total),
    ("issues", lambda s: s.issues <= MAX_ISSUES),
    ("issue words", lambda s: s.max_issue_words <= MAX_ISSUE_WORDS),
    ("scenarios", lambda s: s.scenarios <= MAX_SCENARIOS),
    ("clean gaps", lambda s: s.ids_in_gaps == 0),
    ("no marks", lambda s: s.inline_marks == 0),
    ("both sides", lambda s: s.sides == "both"),
)


def practice(score: CaseScore) -> dict[str, bool]:
    """Which practice rules the memo meets."""
    return {name: rule(score) for name, rule in PRACTICE_RULES}


METRICS = (
    ("statutes", "statutes_found", "statutes_total"),
    ("decisions", "decisions_found", "decisions_total"),
    ("mentioned", "decisions_mentioned", "decisions_total"),
    ("pinpoints", "pinpoints_found", "decisions_found"),
    ("key points", "key_points_covered", "key_points_scored"),
    ("citations ok", "citations_verified", "citations_total"),
    ("quotes ok", "quotes_verified", "quotes_total"),
)


def summarize(scores: list[CaseScore]) -> dict[str, float | None]:
    """Macro averages (mean of the per-case ratios) over scored memos."""
    done = [s for s in scores if s.status == "ok"]
    summary: dict[str, float | None] = {}
    for name, found, total in METRICS:
        values = [
            v for v in (s.ratio(found, total) for s in done) if v is not None
        ]
        summary[name] = sum(values) / len(values) if values else None
    summary["warnings"] = (
        sum(s.warnings for s in done) / len(done) if done else None
    )
    summary["unsupported"] = (
        sum(s.unsupported for s in done) / len(done) if done else None
    )
    for name, rule in PRACTICE_RULES:
        summary[f"practice: {name}"] = (
            sum(1 for s in done if rule(s)) / len(done) if done else None
        )
    return summary


def _cell(found: int, total: int) -> str:
    return f"{found}/{total}" if total else "-"


def _percent(value: float | None) -> str:
    return "-" if value is None else f"{100 * value:.0f}%"


def format_table(scores: list[CaseScore]) -> str:
    """A plain-text table, one row per case, then the macro averages."""
    headers = ["case", "lang"] + [name for name, _, _ in METRICS]
    headers += ["warnings", "unsupported"]
    rows = []
    for s in scores:
        if s.status != "ok":
            rows.append(
                [s.id, s.language, s.status] + [""] * (len(headers) - 3)
            )
            continue
        rows.append(
            [s.id, s.language]
            + [_cell(getattr(s, f), getattr(s, t)) for _, f, t in METRICS]
            + [str(s.warnings), str(s.unsupported)]
        )
    summary = summarize(scores)
    rows.append(
        ["average", ""]
        + [_percent(summary[name]) for name, _, _ in METRICS]
        + [
            "-"
            if summary["warnings"] is None
            else f"{summary['warnings']:.1f}",
            "-"
            if summary["unsupported"] is None
            else f"{summary['unsupported']:.1f}",
        ]
    )
    widths = [
        max(len(str(row[i])) for row in [headers, *rows])
        for i in range(len(headers))
    ]

    def line(cells: Sequence[str]) -> str:
        return "  ".join(str(c).ljust(w) for c, w in zip(cells, widths))

    out = [line(headers), line(["-" * w for w in widths])]
    out += [line(row) for row in rows]
    out += ["", format_practice(scores, summary)]
    for s in scores:
        if s.status != "ok":
            continue
        missed = []
        if s.missing_statutes:
            missed.append("statutes: " + ", ".join(s.missing_statutes))
        if s.missing_decisions:
            missed.append("decisions: " + ", ".join(s.missing_decisions))
        if s.uncovered_points:
            missed.append(
                "key points: " + ", ".join(f"#{n}" for n in s.uncovered_points)
            )
        if missed:
            out.append(f"\n{s.id} missed")
            out += [f"  {item}" for item in missed]
    return "\n".join(out)


def format_practice(
    scores: list[CaseScore], summary: dict[str, float | None]
) -> str:
    """The practice table: the measures, then the share of memos meeting
    each rule."""
    headers = [
        "case",
        "page 1 words",
        "figure",
        "triggers",
        "issues",
        "max words",
        "scenarios",
        "ids in gaps",
        "marks",
        "sides",
        "removed",
        "unverified",
    ]
    rows = [
        [
            s.id,
            str(s.page_one_words),
            s.calculation,
            _cell(s.deadlines_with_trigger, s.deadlines_total),
            str(s.issues),
            str(s.max_issue_words),
            str(s.scenarios),
            str(s.ids_in_gaps),
            str(s.inline_marks),
            s.sides,
            str(s.removed),
            str(s.unverified),
        ]
        for s in scores
        if s.status == "ok"
    ]
    widths = [
        max(len(row[i]) for row in [headers, *rows])
        for i in range(len(headers))
    ]

    def line(cells: Sequence[str]) -> str:
        return "  ".join(c.ljust(w) for c, w in zip(cells, widths))

    out = [line(headers), line(["-" * w for w in widths])]
    out += [line(row) for row in rows]
    met = ", ".join(
        f"{name} {_percent(summary[f'practice: {name}'])}"
        for name, _ in PRACTICE_RULES
    )
    out.append(f"memos meeting each rule: {met}")
    return "\n".join(out)


# Running the engine -------------------------------------------------------------


def load_factory(spec: str) -> Callable[[], Any]:
    """Import ``module:function``."""
    module_name, _, attribute = spec.partition(":")
    if not module_name or not attribute:
        raise SystemExit(f"--ports expects module:function, got {spec!r}")
    sys.path.insert(0, str(Path.cwd()))
    return getattr(importlib.import_module(module_name), attribute)


def run_cases(
    cases: list[dict[str, Any]],
    factory: Callable[[], Any],
    out: Path,
    context_tokens: int = DEFAULT_CONTEXT_TOKENS,
) -> dict[str, str]:
    """Run the engine on each case and write ``<id>.json`` to ``out``.

    ``context_tokens`` sizes the writing brief, as the runner does from
    ``RESEARCH_LLM_MAX_CONTEXT``. Returns the error message of each case
    that failed.
    """
    from lr_research import ResearchError, ResearchOptions, run_research

    out.mkdir(parents=True, exist_ok=True)
    ports = factory()
    failures: dict[str, str] = {}
    for case in cases:
        began = time.monotonic()
        print(f"running {case['id']}…", file=sys.stderr)
        try:
            memo = run_research(
                case["question"],
                ports,
                ResearchOptions(context_tokens=context_tokens),
                on_progress=lambda stage, percent, message: print(
                    f"  {percent:3d}% {message}", file=sys.stderr
                ),
            )
        except ResearchError as error:
            failures[case["id"]] = f"{error.stage}: {error}"
            continue
        path = out / f"{case['id']}.json"
        path.write_text(
            json.dumps(memo, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(
            f"  done in {time.monotonic() - began:.0f} s -> {path}",
            file=sys.stderr,
        )
    return failures


# CLI ----------------------------------------------------------------------------


def evaluate(
    cases: list[dict[str, Any]],
    memos: Path,
    failures: dict[str, str] | None = None,
) -> list[CaseScore]:
    """Score every case whose memo exists in ``memos``."""
    scores = []
    for case in cases:
        path = memos / f"{case['id']}.json"
        if failures and case["id"] in failures:
            score = CaseScore(case["id"], case.get("language", ""))
            score.status = "failed"
        elif not path.exists():
            score = CaseScore(case["id"], case.get("language", ""))
            score.status = "missing"
        else:
            memo = json.loads(path.read_text(encoding="utf-8"))
            score = score_memo(case, memo.get("result", memo))
        scores.append(score)
    return scores


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--gold", type=Path, default=DEFAULT_GOLD)
    parser.add_argument(
        "--memos",
        type=Path,
        required=True,
        help="directory of <case id>.json memos (written there with --ports)",
    )
    parser.add_argument(
        "--ports",
        help="module:function returning lr_research.ResearchPorts; runs the "
        "engine on every case before scoring",
    )
    parser.add_argument(
        "--only", action="append", default=[], help="case id (repeatable)"
    )
    parser.add_argument("--json", type=Path, help="write the scores here")
    parser.add_argument(
        "--context-tokens",
        type=int,
        default=DEFAULT_CONTEXT_TOKENS,
        help="context window of the chat model, which sizes the writing "
        "brief (default %(default)s, as RESEARCH_LLM_MAX_CONTEXT)",
    )
    args = parser.parse_args(argv)

    cases = json.loads(args.gold.read_text(encoding="utf-8"))
    if args.only:
        cases = [case for case in cases if case["id"] in args.only]
        if not cases:
            raise SystemExit("no gold case matches --only")
    failures: dict[str, str] = {}
    if args.ports:
        failures = run_cases(
            cases, load_factory(args.ports), args.memos, args.context_tokens
        )
        for case_id, message in failures.items():
            print(f"{case_id} failed: {message}", file=sys.stderr)
    scores = evaluate(cases, args.memos, failures)
    print(format_table(scores))
    if args.json:
        args.json.write_text(
            json.dumps(
                {
                    "cases": [asdict(score) for score in scores],
                    "summary": summarize(scores),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
