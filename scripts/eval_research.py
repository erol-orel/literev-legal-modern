#!/usr/bin/env python3
"""Offline quality evaluation for the legal research engine (lr-research).

A research memo is only useful if it finds the provisions and the leading
decisions a specialist would cite, covers the points a specialist would make,
and survives its own verification. This standalone script (no Django) scores
memos against the hand-made gold set ``scripts/research_gold_set.json``.

Scorer v2 (the default; docs/rag-evaluation.md explains each change):

  * **Statutes** - share of the gold provisions (``must_cite_statutes``,
    one per paragraph or letter) covered by the memo's ``legal_bases``. A
    memo citing a whole article or paragraph covers its paragraphs and
    letters; citing the wrong paragraph does not count. A second table
    splits it: ``strict`` (the basis names the gold paragraph and letter),
    ``articles`` (each gold article once, unweighted), ``planner`` (covered
    by a basis the planner chose), ``engine`` (covered only by a basis the
    engine added itself, ``lr_research.procedure``: its relevance is one of
    the engine's reasons) and ``in prose`` (missed by ``legal_bases`` but
    cited in the memo's own text).
  * **Decisions** - share of the gold decisions (``must_cite_decisions``
    and ``must_cite_awards``) the memo retrieved and analysed (in
    ``case_law``), matched by citation (ATF / BGE / DTF, docket, cantonal
    reference, ECtHR application; also Ticino « 38.2014.61 », Vaud « CACI
    20 janvier 2015/35 », Neuchâtel « CACIV.2016.26 » and Zurich
    « FV230138 »). ``awards`` counts the gold cantonal awards alone.
    ``mentioned`` also counts decisions the memo only names, outside its
    ``search_trace`` and the decisions a read decision cites
    (``case_law[].cited``).
  * **Pinpoints** - of the gold decisions retrieved that have a gold
    considérant, how many carry it (in the record's pinpoint or one of its
    points).
  * **Key points** - share of the gold ``key_points`` the memo covers, by
    language-neutral keywords: the decisions, articles and figures above 31
    each point names. A point counts as covered when at least half of its
    keywords occur in the memo. A point with a ``range`` is checked on the
    calculation instead: a range (low below high) whose low end is within
    ``tolerance`` of the gold ``low``. Points without keywords are not
    scored.
  * **Verification** - the memo's citations verified, the quotes, points
    and amounts the reading stage kept against those it extracted (``reader
    ok``), its warnings, and its unsupported statements recounted with one
    frozen copy of the rules (``scripts/eval_research_unsupported.py``), so
    memos of every engine version are counted alike.
  * **Practice** - what a practising lawyer checks on the memo's shape
    (docs/legal-research.md, "Content rules"): the words of page 1 (short
    answer, assessment, next steps), whether the figure is computed
    (``amounts.calculation`` determined), whether every deadline has its
    trigger, at most four issues of at most 250 words, at most three
    scenarios, gaps without issue ids or source keys, no « not verified »
    label in the prose, and decisions on both sides. Each rule is reported
    per memo and as the share of memos that meet it. These need no gold
    answer: they also score memos of questions outside the gold set.
  * **Note** (``--note``) - the gold decisions, provisions and key points
    found in the text of the exported note (the default Word export,
    ``literev.libs.research.report``, which shows less than the JSON).

``--legacy`` prints scorer v1's table instead (every string of the memo,
figures of any size, the stored unsupported count, quotes as stored,
``must_cite_decisions`` only), so earlier runs stay comparable; the JSON
output always holds both.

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
    python scripts/eval_research.py --memos memos/ --legacy
    python scripts/eval_research.py --memos memos/ --note
    python scripts/eval_research.py --memos memos/ --note exported-notes/
    python scripts/eval_research.py --ports my_ports:build --memos memos/
"""

from __future__ import annotations

import argparse
import html
import importlib
import io
import json
import math
import re
import sys
import time
import zipfile

from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_GOLD = ROOT / "scripts" / "research_gold_set.json"
# The default of RESEARCH_LLM_MAX_CONTEXT: production sizes the brief from it.
DEFAULT_CONTEXT_TOKENS = 128000
SCORER_VERSION = 2

try:  # Installed in the uv workspace; otherwise use the checkout.
    import lr_research  # noqa: F401
except ImportError:  # pragma: no cover - depends on the environment
    for lib in ("lr-contracts", "lr-fedlex", "lr-legal", "lr-research"):
        sys.path.insert(0, str(ROOT / "libs" / lib / "src"))
# The frozen unsupported-sentence rules live beside this script.
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from eval_research_unsupported import RULES_VERSION, unsupported_statements
from lr_research.citations import find_decision_citations
from lr_research.i18n import t
from lr_research.markers import MARKER_RE
from lr_research.references import (
    canonical_act,
    find_references,
    parse_references,
)
from lr_research.text import fold, number_values, pinpoint_numbers

_NUMBER_RE = re.compile(
    r"(?<![\w.'\N{RIGHT SINGLE QUOTATION MARK}])"
    r"\d[\d'\N{RIGHT SINGLE QUOTATION MARK}]*(?:[.,]\d+)?"
)
# Figures up to 31 (days of a month, « 5 % », small counts) are no evidence
# that a memo makes a point: nearly every memo names some of them.
MAX_SMALL_NUMBER = 31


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

    def strictly_covered_by(self, other: Provision) -> bool:
        """Whether ``other`` names this provision's own paragraph and
        letter: a whole article or paragraph does not cover them here."""
        return (
            self.act == other.act
            and self.article == other.article
            and (not self.paragraph or other.paragraph == self.paragraph)
            and (not self.letter or other.letter == self.letter)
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


def _basis_provision(basis: dict[str, Any]) -> Provision:
    return Provision(
        canonical_act(str(basis.get("act", ""))),
        str(basis.get("article", "")),
        str(basis.get("paragraph", "") or ""),
        str(basis.get("letter", "") or ""),
    )


def memo_provisions(memo: dict[str, Any]) -> list[Provision]:
    """The provisions of the memo's verified ``legal_bases``."""
    return [
        _basis_provision(basis)
        for basis in memo.get("legal_bases", [])
        if isinstance(basis, dict)
    ]


def text_provisions(text: str) -> list[Provision]:
    """The provisions cited in ``text``."""
    return [
        Provision(
            canonical_act(reference.act),
            reference.article,
            reference.paragraph,
            reference.letter,
        )
        for found in find_references(text)
        for reference in found.references
    ]


# The reasons the engine gives the provisions it adds itself
# (``lr_research.procedure``): a basis giving one of them was not the
# planner's choice.
_ENGINE_REASON_KEYS = (
    "procedure.why.criminal_compensation",
    "procedure.why.costs",
    "procedure.why.detention",
    "procedure.why.employment",
    "procedure.why.interest",
    "procedure.why.default_interest",
    "procedure.why.convention",
)
_LANGUAGES = ("fr", "de", "it", "en")


def _folded(text: str) -> str:
    return " ".join(fold(text).split())


def _translations(keys: Iterable[str]) -> list[str]:
    found = []
    for key in keys:
        for language in _LANGUAGES:
            try:
                found.append(t(key, language))
            except KeyError:  # pragma: no cover - a key the engine dropped
                continue
    return found


ENGINE_REASONS = tuple(
    sorted(
        {_folded(text) for text in _translations(_ENGINE_REASON_KEYS)} - {""},
        key=len,
        reverse=True,
    )
)
_WORD_RE = re.compile(r"\w")


def added_by_engine(basis: dict[str, Any]) -> bool:
    """Whether the engine added ``basis`` itself (the planner did not list
    it): its relevance is one or more of the engine's reasons and nothing
    else (``lr_research.procedure``; the memo has no other mark)."""
    rest = _folded(str(basis.get("relevance") or ""))
    found = False
    for reason in ENGINE_REASONS:
        if reason in rest:
            found = True
            rest = rest.replace(reason, " ")
    return found and not _WORD_RE.search(rest)


@dataclass(frozen=True)
class Cited:
    """A decision cited in a text: its key, the citation, where the
    citation ends (``end``, before its considérant) and stops (after it)."""

    key: str
    label: str
    start: int
    end: int
    stop: int


_MONTHS = (
    r"janvier|f[ée]vrier|mars|avril|mai|juin|juillet|ao[ûu]t|septembre"
    r"|octobre|novembre|d[ée]cembre"
)
_NOT_A_COURT = {"CH", "SR", "RS", "AS", "RO", "FF", "BB", "CHF", "EUR"}
# Cantonal references ``lr_research.citations`` does not key: the scorer
# keys them itself, in the engine's form where the engine has one.
_EXTRA_CANTONAL: tuple[
    tuple[re.Pattern[str], Callable[[re.Match[str]], str]], ...
] = (
    # Neuchâtel « CACIV.2016.26 » (the engine keys four letters at most).
    (
        re.compile(
            r"(?<![\w.])(?P<pre>[A-Z]{5,6})\.(?P<year>\d{4})\.(?P<num>\d{1,5})"
            r"(?!\w|\.\d)"
        ),
        lambda m: f"cant:{m['pre']}{m['year']}{int(m['num'])}",
    ),
    # Vaud « CACI 20 janvier 2015/35 »: the key of « CACI 2015/35 ».
    (
        re.compile(
            r"\b(?P<pre>[A-Z]{2,6})\s+(?:du\s+)?\d{1,2}(?:er)?\s+"
            rf"(?i:{_MONTHS})\s+(?P<year>\d{{4}})\s*/\s*(?P<num>\d{{1,5}})\b"
        ),
        lambda m: f"cant:{m['pre']}{m['year']}{int(m['num'])}",
    ),
    # Ticino « 38.2014.61 » (chamber, year, number).
    (
        re.compile(
            r"(?<![\w.,/])(?P<chamber>\d{1,2})\.(?P<year>(?:19|20)\d{2})"
            r"\.(?P<num>\d{1,5})(?![\w/]|[.,]\d)"
        ),
        lambda m: f"cant:TI{int(m['chamber'])}.{m['year']}.{int(m['num'])}",
    ),
    # Zurich « FV230138 », « LB180012-O ».
    (
        re.compile(r"(?<![\w/.-])(?P<pre>[A-Z]{2})(?P<num>\d{6})(?!\d)"),
        lambda m: f"cant:ZH{m['pre']}{m['num']}",
    ),
)


def decision_citations(text: str, *, extended: bool = True) -> list[Cited]:
    """The decisions cited in ``text``, in order: those
    ``lr_research.citations`` finds and, with ``extended``, the cantonal
    forms it does not key (``_EXTRA_CANTONAL``)."""
    text = text or ""
    found = [
        Cited(c.key, c.label, c.start, c.end, c.stop)
        for c in find_decision_citations(text)
    ]
    if extended:
        for pattern, key in _EXTRA_CANTONAL:
            for match in pattern.finditer(text):
                if match.groupdict().get("pre") in _NOT_A_COURT:
                    continue
                if any(
                    match.start() < c.stop and c.start < match.end()
                    for c in found
                ):
                    continue
                found.append(
                    Cited(
                        key(match),
                        match.group(0),
                        match.start(),
                        match.end(),
                        match.end(),
                    )
                )
    return sorted(found, key=lambda cited: cited.start)


@dataclass(frozen=True)
class GoldDecision:
    """A decision of the gold set: its key and its pinpoint numbers."""

    key: str
    label: str
    pinpoints: tuple[str, ...]


def gold_decisions(
    entries: Iterable[str], *, extended: bool = True
) -> list[GoldDecision]:
    """The decisions named by gold entries (``must_cite_decisions``)."""
    found: list[GoldDecision] = []
    for entry in entries:
        citations = decision_citations(entry, extended=extended)
        if not citations:
            continue
        first = citations[0]
        # "consid. 3.1 (et 3.2)", "E. 4.2-4.3": every number after it.
        numbers = tuple(pinpoint_numbers(entry[first.end :]))
        if all(decision.key != first.key for decision in found):
            found.append(GoldDecision(first.key, first.label, numbers))
    return found


def case_decisions(
    case: dict[str, Any], *, legacy: bool = False
) -> tuple[list[GoldDecision], set[str]]:
    """The gold decisions of ``case`` and the keys of its awards
    (``must_cite_awards``, which scorer v1 did not read)."""
    decisions = gold_decisions(
        case.get("must_cite_decisions", []), extended=not legacy
    )
    awards: set[str] = set()
    if not legacy:
        for award in gold_decisions(case.get("must_cite_awards", [])):
            if all(award.key != decision.key for decision in decisions):
                decisions.append(award)
                awards.add(award.key)
    return decisions, awards


def point_text(point: Any) -> str:
    """The text of a gold key point (a string, or ``{"text": …}``)."""
    if isinstance(point, dict):
        return str(point.get("text") or "")
    return str(point or "")


def _strings(value: Any) -> Iterable[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)


def memo_text(memo: dict[str, Any], *, legacy: bool = False) -> str:
    """Every text of the memo but its verification report, its search trace
    and the decisions a read decision cites (``case_law[].cited``): none of
    them is something the memo says. ``legacy`` keeps the last two, as
    scorer v1 did."""
    if legacy:
        parts = {k: v for k, v in memo.items() if k != "verification"}
        return "\n".join(_strings(parts))
    parts = {
        key: value
        for key, value in memo.items()
        if key not in {"verification", "search_trace", "case_law"}
    }
    records = [
        {key: value for key, value in record.items() if key != "cited"}
        for record in memo.get("case_law") or []
        if isinstance(record, dict)
    ]
    return "\n".join([*_strings(parts), *_strings(records)])


def prose_text(memo: dict[str, Any]) -> str:
    """What the memo writes itself: every text but the verification
    report, the search trace, the statutes listed and the decisions read."""
    skipped = {"verification", "search_trace", "legal_bases", "case_law"}
    parts = {key: value for key, value in memo.items() if key not in skipped}
    return "\n".join(_strings(parts))


def _record_keys(record: dict[str, Any], *, extended: bool = True) -> set[str]:
    text = f"{record.get('citation', '')} {record.get('record_key', '')}"
    return {c.key for c in decision_citations(text, extended=extended)}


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


def anchors(text: str, *, legacy: bool = False) -> Anchors:
    """Decisions, articles and figures named in ``text``: figures above
    ``MAX_SMALL_NUMBER`` only, figures of any size with ``legacy``."""
    citations = decision_citations(text, extended=not legacy)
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
    numbers = _numbers(rest)
    if not legacy:
        numbers = {value for value in numbers if value > MAX_SMALL_NUMBER}
    return Anchors(
        frozenset(c.key for c in citations),
        frozenset(articles),
        frozenset(numbers),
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


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def calculation_range(memo: dict[str, Any]) -> tuple[float, float] | None:
    """The range the memo computes, ``(low, high)``: a determined
    calculation whose low end is below its high end; else ``None``."""
    calculation = (memo.get("amounts") or {}).get("calculation") or {}
    if not isinstance(calculation, dict) or not calculation.get("determined"):
        return None
    low = _finite(calculation.get("low"))
    high = _finite(calculation.get("high"))
    if low is None or high is None or not low < high:
        return None
    return low, high


def range_covered(spec: dict[str, Any], memo: dict[str, Any]) -> bool:
    """Whether the memo computes the range a gold point asks for: a range
    whose low end is within ``tolerance`` of ``low``."""
    found = calculation_range(memo)
    if found is None:
        return False
    wanted = _finite(spec.get("low"))
    tolerance = _finite(spec.get("tolerance")) or 0.0
    return wanted is None or abs(found[0] - wanted) <= tolerance


def _range_spec(point: Any) -> dict[str, Any] | None:
    if isinstance(point, dict) and isinstance(point.get("range"), dict):
        return point["range"]
    return None


# Scoring ----------------------------------------------------------------------


@dataclass
class CaseScore:
    """The scores of one memo against its gold case.

    A scorer v1 score (``legacy``) fills only the fields v1 had, with v1's
    meaning; the others keep their defaults.
    """

    id: str
    language: str
    status: str = "ok"
    legacy: bool = False
    statutes_found: int = 0
    statutes_total: int = 0
    statutes_strict: int = 0
    articles_found: int = 0
    articles_total: int = 0
    statutes_planner: int = 0
    statutes_engine: int = 0
    statutes_in_prose: int = 0
    decisions_found: int = 0
    decisions_mentioned: int = 0
    decisions_total: int = 0
    awards_found: int = 0
    awards_total: int = 0
    pinpoints_found: int = 0
    pinpoints_scored: int = 0
    key_points_covered: int = 0
    key_points_scored: int = 0
    citations_verified: int = 0
    citations_total: int = 0
    quotes_verified: int = 0
    quotes_total: int = 0
    reader_verified: int = 0
    reader_total: int = 0
    warnings: int = 0
    unsupported: int = 0
    unsupported_stored: int = 0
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
    note: str = ""
    note_mentioned: int = 0
    note_statutes_found: int = 0
    note_key_points_covered: int = 0
    missing_statutes: list[str] = field(default_factory=list)
    named_in_prose: list[str] = field(default_factory=list)
    missing_decisions: list[str] = field(default_factory=list)
    uncovered_points: list[int] = field(default_factory=list)
    unsupported_statements: list[str] = field(default_factory=list)

    def ratio(self, found: str, total: str) -> float | None:
        denominator = getattr(self, total)
        return getattr(self, found) / denominator if denominator else None


def _score_statutes(
    score: CaseScore, case: dict[str, Any], memo: dict[str, Any]
) -> list[Provision]:
    wanted = gold_provisions(case.get("must_cite_statutes", []))
    bases = [b for b in memo.get("legal_bases", []) if isinstance(b, dict)]
    cited = [_basis_provision(basis) for basis in bases]
    score.statutes_total = len(wanted)
    for provision in wanted:
        if any(provision.covered_by(other) for other in cited):
            score.statutes_found += 1
        else:
            score.missing_statutes.append(provision.label())
    if score.legacy:
        return cited
    planner = [_basis_provision(b) for b in bases if not added_by_engine(b)]
    engine = [_basis_provision(b) for b in bases if added_by_engine(b)]
    prose = text_provisions(prose_text(memo))
    for provision in wanted:
        if any(provision.strictly_covered_by(other) for other in cited):
            score.statutes_strict += 1
        if any(provision.covered_by(other) for other in planner):
            score.statutes_planner += 1
        elif any(provision.covered_by(other) for other in engine):
            score.statutes_engine += 1
        elif any(provision.covered_by(other) for other in prose):
            score.statutes_in_prose += 1
            score.named_in_prose.append(provision.label())
    articles = {(p.act, p.article) for p in wanted}
    score.articles_total = len(articles)
    score.articles_found = sum(
        1
        for act, article in articles
        if any(p.act == act and p.article == article for p in cited)
    )
    return cited


def _score_decisions(
    score: CaseScore, case: dict[str, Any], memo: dict[str, Any], text: str
) -> None:
    extended = not score.legacy
    decisions, awards = case_decisions(case, legacy=score.legacy)
    records = [r for r in memo.get("case_law", []) if isinstance(r, dict)]
    mentioned = {c.key for c in decision_citations(text, extended=extended)}
    score.decisions_total = len(decisions)
    score.awards_total = len(awards)
    for decision in decisions:
        record = next(
            (
                r
                for r in records
                if decision.key in _record_keys(r, extended=extended)
            ),
            None,
        )
        if record is not None:
            score.decisions_found += 1
            score.awards_found += decision.key in awards
            if decision.pinpoints:
                score.pinpoints_scored += 1
                if _pinpoint_matches(
                    decision.pinpoints, _record_pinpoints(record)
                ):
                    score.pinpoints_found += 1
        else:
            score.missing_decisions.append(decision.label)
        if record is not None or decision.key in mentioned:
            score.decisions_mentioned += 1


# The reading stage's warnings for what it could not find in the decision
# (``lr_research.reading``): memos stored before
# ``verification.reader_total`` are counted from them.
_READER_DROP_KEYS = (
    "warn.quote_dropped",
    "warn.point_dropped",
    "warn.amount_dropped",
)


def _template_pattern(template: str) -> str:
    return re.sub(r"\\\{\w+\\\}", ".+?", re.escape(template))


_READER_DROP_RE = re.compile(
    "^(?:"
    + "|".join(
        _template_pattern(text) for text in _translations(_READER_DROP_KEYS)
    )
    + ")$",
    re.DOTALL,
)


def reader_counts(memo: dict[str, Any]) -> tuple[int, int]:
    """``(kept, extracted)``: the quotes, points and amounts the reading
    stage found in the decisions' texts, and all those it extracted.

    From ``verification.reader_verified`` and ``reader_total`` when the
    memo has them; for an older memo, the quotes, points and amounts of its
    ``case_law`` plus the reading warnings of those it dropped.
    """
    verification = memo.get("verification") or {}
    if "reader_total" in verification:
        return (
            int(verification.get("reader_verified") or 0),
            int(verification.get("reader_total") or 0),
        )
    kept = 0
    for record in memo.get("case_law") or []:
        if isinstance(record, dict):
            kept += bool(record.get("quote"))
            kept += len(record.get("points") or [])
            kept += len(record.get("amounts") or [])
    dropped = sum(
        1
        for warning in verification.get("warnings") or []
        if isinstance(warning, str) and _READER_DROP_RE.match(warning)
    )
    return kept, kept + dropped


def score_memo(
    case: dict[str, Any], memo: dict[str, Any], *, legacy: bool = False
) -> CaseScore:
    """Score one memo against one gold case.

    Parameters
    ----------
    case
        A gold case (``must_cite_statutes``, ``must_cite_decisions``,
        ``must_cite_awards``, ``key_points``).
    memo
        The memo produced for ``case["question"]``.
    legacy
        Score as scorer v1 did (see the module docstring).

    Returns
    -------
    CaseScore
        Counts for every metric, with what was missed.
    """
    score = CaseScore(case["id"], case.get("language", ""), legacy=legacy)
    cited = _score_statutes(score, case, memo)
    text = memo_text(memo, legacy=legacy)
    _score_decisions(score, case, memo, text)

    found = anchors(text, legacy=legacy)
    memo_anchors = Anchors(
        found.decisions,
        found.articles | {(p.act, p.article) for p in cited},
        found.numbers,
    )
    for number, point in enumerate(case.get("key_points", []), start=1):
        spec = None if legacy else _range_spec(point)
        covered = (
            range_covered(spec, memo)
            if spec is not None
            else point_covered(
                anchors(point_text(point), legacy=legacy), memo_anchors
            )
        )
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
    score.unsupported_stored = len(
        verification.get("unsupported_statements", []) or []
    )
    if legacy:
        score.unsupported = score.unsupported_stored
    else:
        score.reader_verified, score.reader_total = reader_counts(memo)
        score.unsupported_statements = unsupported_statements(memo)
        score.unsupported = len(score.unsupported_statements)
    score.removed = int(verification.get("removed", 0) or 0)
    score.unverified = int(verification.get("unverified", 0) or 0)
    score_practice(score, memo)
    return score


# The exported note ------------------------------------------------------------

_DOCX_TEXT_RE = re.compile(r"<w:t(?:\s[^>]*)?>([^<]*)</w:t>")
_DOCX_SPACE_RE = re.compile(r"<w:(?:tab|br)\b[^>]*/>")


def docx_text(data: bytes) -> str:
    """The text of a ``.docx`` file, one line per paragraph."""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        xml = archive.read("word/document.xml").decode("utf-8")
    lines = []
    for paragraph in xml.split("</w:p>"):
        paragraph = _DOCX_SPACE_RE.sub("<w:t> </w:t>", paragraph)
        line = "".join(
            html.unescape(part) for part in _DOCX_TEXT_RE.findall(paragraph)
        )
        if line.strip():
            lines.append(line)
    return "\n".join(lines)


def render_note(memo: dict[str, Any], question: str = "") -> str:
    """The text of the note the app exports for ``memo``: its default Word
    export (``literev.libs.research.report.build_research_docx``, which
    needs python-docx but not Django)."""
    backend = str(ROOT / "src" / "backend")
    if backend not in sys.path:
        sys.path.insert(0, backend)
    from literev.libs.research.report import build_research_docx

    return docx_text(build_research_docx(memo, question=question, mode="note"))


def read_note(directory: Path, case_id: str) -> str | None:
    """The exported note of ``case_id`` in ``directory``: ``<id>.docx`` (the
    Word export) or ``<id>.txt`` (its text); ``None`` when there is none."""
    docx = directory / f"{case_id}.docx"
    if docx.exists():
        return docx_text(docx.read_bytes())
    text = directory / f"{case_id}.txt"
    if text.exists():
        return text.read_text(encoding="utf-8")
    return None


def score_note(
    score: CaseScore, case: dict[str, Any], memo: dict[str, Any], note: str
) -> None:
    """Fill the note metrics of ``score``: the gold decisions the note
    names, the gold provisions it cites and the key points it covers (a
    range point when the memo computes the range and the note shows its
    low end)."""
    score.note = "ok"
    named = {cited.key for cited in decision_citations(note)}
    decisions, _ = case_decisions(case)
    score.note_mentioned = sum(1 for d in decisions if d.key in named)
    cited = text_provisions(note)
    score.note_statutes_found = sum(
        1
        for provision in gold_provisions(case.get("must_cite_statutes", []))
        if any(provision.covered_by(other) for other in cited)
    )
    note_anchors = anchors(note)
    note_numbers = _numbers(note)
    for point in case.get("key_points", []):
        spec = _range_spec(point)
        if spec is not None:
            found = calculation_range(memo)
            covered: bool | None = (
                found is not None
                and range_covered(spec, memo)
                and round(found[0], 2) in note_numbers
            )
        else:
            covered = point_covered(anchors(point_text(point)), note_anchors)
        score.note_key_points_covered += bool(covered)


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
    ("awards", "awards_found", "awards_total"),
    ("mentioned", "decisions_mentioned", "decisions_total"),
    ("pinpoints", "pinpoints_found", "pinpoints_scored"),
    ("key points", "key_points_covered", "key_points_scored"),
    ("citations ok", "citations_verified", "citations_total"),
    ("reader ok", "reader_verified", "reader_total"),
)
STATUTE_METRICS = (
    ("strict", "statutes_strict", "statutes_total"),
    ("articles", "articles_found", "articles_total"),
    ("planner", "statutes_planner", "statutes_total"),
    ("engine", "statutes_engine", "statutes_total"),
    ("in prose", "statutes_in_prose", "statutes_total"),
)
NOTE_METRICS = (
    ("mentioned", "decisions_mentioned", "decisions_total"),
    ("note mentioned", "note_mentioned", "decisions_total"),
    ("statutes", "statutes_found", "statutes_total"),
    ("note statutes", "note_statutes_found", "statutes_total"),
    ("key points", "key_points_covered", "key_points_scored"),
    ("note key points", "note_key_points_covered", "key_points_scored"),
)
# Scorer v1's columns (``--legacy``).
LEGACY_METRICS = (
    ("statutes", "statutes_found", "statutes_total"),
    ("decisions", "decisions_found", "decisions_total"),
    ("mentioned", "decisions_mentioned", "decisions_total"),
    ("pinpoints", "pinpoints_found", "decisions_found"),
    ("key points", "key_points_covered", "key_points_scored"),
    ("citations ok", "citations_verified", "citations_total"),
    ("quotes ok", "quotes_verified", "quotes_total"),
)


def _is_legacy(scores: Sequence[CaseScore]) -> bool:
    done = [s for s in scores if s.status == "ok"]
    return bool(done) and all(s.legacy for s in done)


def _macro(
    scores: Sequence[CaseScore], metrics: Sequence[tuple[str, str, str]]
) -> dict[str, float | None]:
    summary: dict[str, float | None] = {}
    for name, found, total in metrics:
        values = [
            v for v in (s.ratio(found, total) for s in scores) if v is not None
        ]
        summary[name] = sum(values) / len(values) if values else None
    return summary


def summarize(scores: list[CaseScore]) -> dict[str, float | None]:
    """Macro averages (mean of the per-case ratios) over scored memos:
    scorer v1's for scores made with ``legacy``."""
    done = [s for s in scores if s.status == "ok"]
    legacy = _is_legacy(scores)
    summary = _macro(done, LEGACY_METRICS if legacy else METRICS)
    if not legacy:
        for name, value in _macro(done, STATUTE_METRICS).items():
            summary[f"statutes: {name}"] = value
        noted = [s for s in done if s.note == "ok"]
        for name, value in _macro(noted, NOTE_METRICS).items():
            if name.startswith("note "):
                summary[name.replace("note ", "note: ", 1)] = value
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


def _average(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}"


def _table(headers: Sequence[str], rows: Sequence[Sequence[str]]) -> list[str]:
    widths = [
        max(len(str(row[i])) for row in [headers, *rows])
        for i in range(len(headers))
    ]

    def line(cells: Sequence[str]) -> str:
        return "  ".join(str(c).ljust(w) for c, w in zip(cells, widths))

    return [
        line(headers),
        line(["-" * w for w in widths]),
        *(line(row) for row in rows),
    ]


def _metric_table(
    scores: Sequence[CaseScore],
    metrics: Sequence[tuple[str, str, str]],
    average: Sequence[float | None],
    counts: bool = False,
) -> list[str]:
    """One row per case (``counts`` adds warnings and unsupported), then
    the ``average`` row."""
    headers = ["case", "lang", *(name for name, _, _ in metrics)]
    if counts:
        headers += ["warnings", "unsupported"]
    rows = []
    for s in scores:
        if s.status != "ok":
            rows.append(
                [s.id, s.language, s.status] + [""] * (len(headers) - 3)
            )
            continue
        row = [s.id, s.language]
        row += [_cell(getattr(s, f), getattr(s, t)) for _, f, t in metrics]
        if counts:
            row += [str(s.warnings), str(s.unsupported)]
        rows.append(row)
    rows.append(
        ["average", ""]
        + [_percent(value) for value in average[: len(metrics)]]
        + [_average(value) for value in average[len(metrics) :]]
    )
    return _table(headers, rows)


def format_table(scores: list[CaseScore]) -> str:
    """The plain-text report: one row per case, then the macro averages;
    then the statutes split, the practice table and, with ``--note``, the
    note table. Scorer v1's report for scores made with ``legacy``."""
    summary = summarize(scores)
    legacy = _is_legacy(scores)
    metrics = LEGACY_METRICS if legacy else METRICS
    out = _metric_table(
        scores,
        metrics,
        [summary[name] for name, _, _ in metrics]
        + [summary["warnings"], summary["unsupported"]],
        counts=True,
    )
    done = [s for s in scores if s.status == "ok"]
    if not legacy:
        out += ["", "statutes, split:"]
        out += _metric_table(
            done,
            STATUTE_METRICS,
            [summary[f"statutes: {name}"] for name, _, _ in STATUTE_METRICS],
        )
    out += ["", format_practice(scores, summary)]
    noted = [s for s in done if s.note == "ok"]
    if noted and not legacy:
        average = _macro(noted, NOTE_METRICS)
        out += ["", "the exported note beside the JSON memo:"]
        out += _metric_table(
            noted,
            NOTE_METRICS,
            [average[name] for name, _, _ in NOTE_METRICS],
        )
    for s in done:
        missed = []
        if s.missing_statutes:
            missed.append("statutes: " + ", ".join(s.missing_statutes))
        if s.named_in_prose:
            missed.append(
                "named in prose but not in legal_bases: "
                + ", ".join(s.named_in_prose)
            )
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
    out = _table(headers, rows)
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
    *,
    legacy: bool = False,
    note: str | None = None,
) -> list[CaseScore]:
    """Score every case whose memo exists in ``memos``.

    ``legacy`` scores as scorer v1 did. ``note`` scores the exported note
    as well: ``""`` renders it from the memo, a directory reads
    ``<case id>.docx`` or ``<case id>.txt`` from there (a case without one
    is marked ``note = "missing"``).
    """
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
            stored = json.loads(path.read_text(encoding="utf-8"))
            memo = stored.get("result", stored)
            score = score_memo(case, memo, legacy=legacy)
            if note is not None and not legacy:
                question = str(
                    stored.get("question") or case.get("question", "")
                )
                text = (
                    render_note(memo, question)
                    if note == ""
                    else read_note(Path(note), case["id"])
                )
                if text is None:
                    score.note = "missing"
                else:
                    score_note(score, case, memo, text)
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
        "--legacy",
        action="store_true",
        help="print scorer v1's table (the JSON always holds both)",
    )
    parser.add_argument(
        "--note",
        nargs="?",
        const="",
        default=None,
        metavar="DIR",
        help="also score the exported note: rendered from each memo (needs "
        "python-docx), or read from DIR (<case id>.docx or <case id>.txt)",
    )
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
    scores = evaluate(cases, args.memos, failures, note=args.note)
    legacy = evaluate(cases, args.memos, failures, legacy=True)
    print(format_table(legacy if args.legacy else scores))
    if args.json:
        args.json.write_text(
            json.dumps(
                {
                    "scorer": SCORER_VERSION,
                    "rules": RULES_VERSION,
                    "cases": [asdict(score) for score in scores],
                    "summary": summarize(scores),
                    "legacy": {
                        "cases": [asdict(score) for score in legacy],
                        "summary": summarize(legacy),
                    },
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
