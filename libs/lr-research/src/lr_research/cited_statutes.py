"""Statutes cited by the case law read: the articles the plan missed.

The statutes stage resolves the planner's legal bases before any decision
is read, so a memo can miss an article the decisions read all rely on: the
courts ruling on a compensation for unjustified detention add interest at
5 % (art. 73 CO) and refer to the Convention's right to compensation
(art. 5 par. 5 CEDH), which a plan on the code of criminal procedure does
not list. Once the reading is done (citation chaining and the extra rounds
included), :func:`statutes_from_case_law` counts the articles the decisions
read cite and resolves, through the statute port, those that enough of them
cite and that the statutes stage did not retrieve. They become ordinary
statute entries for the writer, flagged in ``search_trace``
(``statutes_from_case_law``).

What counts is chosen against the obvious biases:

(a) **Decisions, not mentions.** An article counts once per decision,
    however often that decision cites it; the decisions are those left once
    the reads of one judgment (an ATF and its docket) are merged
    (:func:`lr_research.chaining.dedupe_reads`).
(b) **The law that governs the matter.** Only the court decisions read as a
    source for an issue count (read successfully, judged ``high`` or
    ``medium`` and tied to an issue; never the practice of authorities or
    tribunals). Only federal law (and treaties) and the forum canton's law
    count: a Geneva act cited by a Geneva decision counts only with a Geneva
    forum, and an act a cantonal decision leaves unresolved is read as the
    forum canton's act, and only in a decision of the forum's courts. A
    decision the reader found to apply the former law does not count at
    all, nor does a decision dated before (or without a date, so not shown
    to be after) a regime change the plan records for the act cited.
(c) **The text in force.** The article is fetched from the statute port,
    which serves current versions; one it does not hold (repealed,
    renumbered, not imported) or whose version has expired is skipped and
    recorded.
(d) **No flood of procedural articles.** The acts of the federal courts'
    own procedure (:data:`EXCLUDED_ACTS`: the LTF, the LTAF, the LOAP) are
    left out entirely: every Federal Court judgment cites them for
    admissibility, the scope of review and its costs, whatever the matter.
    Then only the court's reasoning is read, never its headers, facts
    (the parties' pleadings and the lower court's ruling) or operative part
    (costs and fees): :func:`lr_legal.structure.split_decision`, the whole
    text only when no reasoning is found. And an article must be cited, in
    at least one counting decision, near a passage the reader kept for an
    issue (its verified quote or the quote of a rule of practice, within
    :data:`KEPT_PASSAGE_CHARS`): a generic article (arbitrariness, the right
    to be heard) cited in every appeal but never where the rule the
    research needs is stated stays out. Thresholds, not a list of articles,
    decide: :data:`MIN_DECISIONS` decisions and :data:`MIN_SHARE` of the
    counting decisions.
(e) **Fails open.** When nothing qualifies nothing changes; an error is
    logged and recorded as the outcome, and the research goes on with the
    statutes it had.
"""

from __future__ import annotations

import logging
import unicodedata

from collections import Counter
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from lr_contracts.research import StatuteArticle, StatutePort
from lr_fedlex.articles import normalize_article
from lr_fedlex.catalogue import find_act
from lr_legal.structure import split_decision

from .after_reading import SOURCE_LEVELS
from .case_law import canton_of
from .i18n import t
from .model import Plan, ReadDecision, StatuteEntry, is_practice
from .references import (
    ArticleReference,
    find_references,
    format_label,
    same_article,
)
from .statutes import _key, _Lookup, check_subdivision, statute_languages
from .text import best_quote_match

logger = logging.getLogger(__name__)

# An article must be cited by at least MIN_DECISIONS distinct decisions
# read, and by at least MIN_SHARE of the decisions that count: one decision
# is an opinion, not the practice; with many decisions read, two among
# twenty are an aside. 2 and 15 % keep an article two of twelve decisions
# rely on (17 %), not one of a single decision.
MIN_DECISIONS = 2
MIN_SHARE = 0.15
# Articles added at most, the most cited first: the writer's brief and the
# memo's legal bases stay led by the plan.
MAX_ADDED = 5
# Characters on either side of a kept passage (a verified quote) within
# which a citation is "near" it: about a considérant's paragraph, as the
# reading's windows (lr_research.reading.WINDOW_CHARS).
KEPT_PASSAGE_CHARS = 1600
# SR numbers of the acts of the federal courts' own procedure, cited by
# their judgments for admissibility, review and costs whatever the matter:
# the LTF (BGG), the LTAF (VGG) and the LOAP (StBOG). The engine requests
# the remedies to the Federal Court itself (lr_research.procedure).
EXCLUDED_ACTS = frozenset({"173.110", "173.32", "173.71"})

OUTCOME_RAN = "ran"
OUTCOME_NONE = "none"


@dataclass(slots=True)
class _Count:
    """What the decisions counting say of one article."""

    reference: ArticleReference
    decisions: list[str] = field(default_factory=list)
    near_kept: int = 0
    issues: list[str] = field(default_factory=list)
    paragraphs: Counter[str] = field(default_factory=Counter)
    first: int = 0


@dataclass(slots=True)
class CitedStatutes:
    """What :func:`statutes_from_case_law` did.

    ``outcome`` is ``ran`` (articles qualified, whatever their lookup),
    ``none`` (none qualified) or ``failed:<error type>``; ``decisions`` the
    number of decisions that counted; ``articles`` one record per article
    that qualified, most cited first: its ``article`` label, ``cited_by``
    (distinct decisions), ``near_kept`` (of those, the decisions citing it
    near a kept passage) and ``outcome`` (``added``, ``not_found``,
    ``not_in_force``, ``unavailable``: the port failed, or ``cap``);
    ``added`` the new entries.
    """

    outcome: str
    decisions: int = 0
    articles: list[dict[str, Any]] = field(default_factory=list)
    added: list[StatuteEntry] = field(default_factory=list)

    def record(self) -> dict[str, Any]:
        """The step as ``search_trace.statutes_from_case_law`` holds it."""
        return {
            "outcome": self.outcome,
            "decisions": self.decisions,
            "articles": [dict(article) for article in self.articles],
        }


def counts(read: ReadDecision) -> bool:
    """Whether ``read`` is a decision whose citations count.

    A court decision (not practice) read successfully as a source for an
    issue (relevance in :data:`lr_research.after_reading.SOURCE_LEVELS`),
    which the reader did not find to apply the former law.
    """
    return (
        read.ok
        and read.relevance_level in SOURCE_LEVELS
        and bool(read.issues)
        and not read.former_law
        and not is_practice(read.candidate.hit)
    )


def _reasoning(text: str) -> str:
    """``text`` with all but the court's reasoning blanked (same length, so
    offsets hold): the reasoning when it is found, else the text without
    the facts and the operative part found, else the whole text."""
    try:
        parts = split_decision(text)
    except Exception:  # the structure is a refinement, never a failure
        logger.exception("Splitting a decision failed; whole text read.")
        parts = None
    if parts is None:
        return text
    if parts.reasoning is not None:
        start, end = parts.reasoning
        return " " * start + text[start:end] + " " * (len(text) - end)
    blanked = text
    for span in (parts.facts, parts.operative):
        if span is not None:
            start, end = span
            blanked = blanked[:start] + " " * (end - start) + blanked[end:]
    return blanked


def _kept_spans(read: ReadDecision, text: str) -> list[tuple[int, int]]:
    """The spans of ``text`` within :data:`KEPT_PASSAGE_CHARS` of a passage
    the reader kept (the verified quote and the rules' quotes)."""
    quotes = [read.quote] if read.quote_verified and read.quote else []
    quotes += [point.quote for point in read.points if point.quote]
    spans: list[tuple[int, int]] = []
    for quote in quotes:
        first = quote.split(" […] ")[0].strip()
        start = text.find(first) if first else -1
        if start < 0:
            start = best_quote_match(quote, [text]).start
        if start < 0:
            continue
        spans.append(
            (
                max(0, start - KEPT_PASSAGE_CHARS),
                start + len(quote) + KEPT_PASSAGE_CHARS,
            )
        )
    return spans


def _regime_acts(plan: Plan) -> list[tuple[str, str]]:
    """``(sr, since)`` of each regime change whose act the catalogue
    knows."""
    changes: list[tuple[str, str]] = []
    for change in plan.regime_changes:
        act = find_act(change.act)
        if act is not None and change.since:
            changes.append((act.sr, change.since[:10]))
    return changes


def _identity(
    reference: ArticleReference, decision_canton: str, forum: str
) -> tuple[str, str, ArticleReference] | None:
    """The key of an article cited by a decision of ``decision_canton``,
    and the reference to look it up by; ``None`` when it does not count
    (another canton's law, an act of :data:`EXCLUDED_ACTS`, an article only
    implied by a range)."""
    article = normalize_article(reference.article) or reference.article
    if reference.implied or not article:
        return None
    if reference.canton:
        if reference.canton != forum or not reference.sr:
            return None
        return f"{reference.canton}:{reference.sr}", article, reference
    if reference.sr:
        if reference.sr in EXCLUDED_ACTS:
            return None
        return reference.sr, article, reference
    # Unresolved: the forum canton's act, in a decision of its courts only.
    written = reference.written_act or reference.act
    if not forum or decision_canton != forum or not written:
        return None
    local = f"{written}/{forum}"
    return (
        f"{forum}:{written.lower()}",
        article,
        ArticleReference(local, article, reference.paragraph, "", local),
    )


def _cited(
    read: ReadDecision, plan: Plan, regimes: list[tuple[str, str]]
) -> dict[tuple[str, str], tuple[ArticleReference, bool, set[str]]]:
    """The articles ``read`` cites in its reasoning that count, each once:
    its lookup reference, whether it is cited near a kept passage, and the
    paragraphs cited."""
    text = unicodedata.normalize("NFC", read.source_text or "")
    if not text.strip():
        return {}
    hit = read.candidate.hit
    canton = canton_of(hit)
    federal = canton in ("CH", "")
    decided = (hit.decision_date or "")[:10]
    reasoning = _reasoning(text)
    kept = _kept_spans(read, text)
    found: dict[tuple[str, str], tuple[ArticleReference, bool, set[str]]] = {}
    for citation in find_references(
        reasoning,
        federal=federal,
        canton="" if federal else canton,
    ):
        near = any(a <= citation.start <= b for a, b in kept)
        for reference in citation.references:
            identity = _identity(reference, canton, plan.forum_canton)
            if identity is None:
                continue
            act, article, lookup = identity
            if any(
                act == sr and (not decided or decided < since)
                for sr, since in regimes
            ):
                continue
            key = (act, article)
            before = found.get(key)
            paragraphs = {reference.paragraph} - {""}
            if before is None:
                found[key] = (lookup, near, paragraphs)
            else:
                found[key] = (
                    before[0],
                    before[1] or near,
                    before[2] | paragraphs,
                )
    return found


def _in_force(article: StatuteArticle, today: str) -> bool:
    """Whether the version the port returned is still in force."""
    return not article.valid_until or article.valid_until[:10] >= today


def statutes_from_case_law(
    plan: Plan,
    reads: list[ReadDecision],
    entries: list[StatuteEntry],
    port: StatutePort,
    *,
    languages: list[str],
    today: str | None = None,
) -> CitedStatutes:
    """Resolve the articles the decisions read rely on and the plan missed.

    Parameters
    ----------
    plan
        The research plan (its language, forum canton, issues and regime
        changes).
    reads
        The decisions read, one reading per judgment
        (:func:`lr_research.chaining.dedupe_reads`).
    entries
        The statute entries already retrieved, numbered ``L1``…; the
        articles among them are not added again.
    port
        The statute port.
    languages
        Swiss query languages of the run.
    today
        ISO date the versions must be in force on (today by default).

    Returns
    -------
    CitedStatutes
        The step's record, with the new entries numbered after ``entries``
        (``from_plan`` false, tied to the issues of the decisions citing
        them). See the module documentation for what counts and why.
    """
    day = today or date.today().isoformat()
    regimes = _regime_acts(plan)
    counting = [read for read in reads if counts(read)]
    tally: dict[tuple[str, str], _Count] = {}
    for read in counting:
        name = read.candidate.display
        for key, (reference, near, paragraphs) in _cited(
            read, plan, regimes
        ).items():
            entry = tally.get(key)
            if entry is None:
                entry = tally[key] = _Count(reference, first=len(tally))
            entry.decisions.append(name)
            entry.near_kept += int(near)
            # A decision naming one paragraph (bare citations aside) backs
            # it; one naming several backs none.
            if len(paragraphs) == 1:
                entry.paragraphs[next(iter(paragraphs))] += 1
            for issue in read.issues:
                if issue not in entry.issues:
                    entry.issues.append(issue)
    threshold = max(MIN_DECISIONS, MIN_SHARE * len(counting))
    known = [(e.article.sr, e.article.article) for e in entries]
    qualified = sorted(
        (
            entry
            for (_, article), entry in tally.items()
            if len(entry.decisions) >= threshold
            and entry.near_kept >= 1
            and not any(
                sr == entry.reference.sr and same_article(number, article)
                for sr, number in known
                if sr
            )
        ),
        key=lambda e: (-len(e.decisions), -e.near_kept, e.first),
    )
    result = CitedStatutes(
        OUTCOME_RAN if qualified else OUTCOME_NONE, decisions=len(counting)
    )
    if not qualified:
        return result
    lookup = _Lookup(
        port, statute_languages(plan.language, languages), plan.forum_canton
    )
    have = {_key(entry.article) for entry in entries}
    issue_order = [issue.id for issue in plan.issues]
    for entry in qualified:
        reference = entry.reference
        record: dict[str, Any] = {
            "article": f"art. {reference.article} {reference.act}",
            "cited_by": len(entry.decisions),
            "near_kept": entry.near_kept,
        }
        result.articles.append(record)
        if len(result.added) >= MAX_ADDED:
            record["outcome"] = "cap"
            continue
        failures = lookup.failures
        article = lookup.get(reference)
        if lookup.failures > failures:
            record["outcome"] = "unavailable"
            continue
        if article is None or (
            not reference.sr and article.canton != plan.forum_canton
        ):
            record["outcome"] = "not_found"
            continue
        if not _in_force(article, day):
            record["outcome"] = "not_in_force"
            continue
        if _key(article) in have:
            # The plan's article under another spelling: nothing to add.
            result.articles.pop()
            continue
        paragraph, _, _ = check_subdivision(article, _common(entry), "", "")
        have.add(_key(article))
        added = StatuteEntry(
            article=article,
            paragraph=paragraph,
            letter="",
            relevance=t(
                "statute.cited_by_case_law",
                plan.language,
                count=len(entry.decisions),
                decisions=", ".join(entry.decisions[:3]),
            ),
            issues=sorted(
                entry.issues,
                key=lambda i: issue_order.index(i) if i in issue_order else 99,
            ),
            from_plan=False,
            id=f"L{len(entries) + len(result.added) + 1}",
        )
        result.added.append(added)
        record["article"] = format_label(article, paragraph)
        record["outcome"] = "added"
    return result


def _common(entry: _Count) -> str:
    """The paragraph more than half of the decisions citing it name."""
    for paragraph, number in entry.paragraphs.most_common(1):
        if number * 2 > len(entry.decisions):
            return paragraph
    return ""
