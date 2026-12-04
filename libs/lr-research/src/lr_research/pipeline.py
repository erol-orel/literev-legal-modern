"""``run_research``: plan, retrieve, read, write and verify a research memo."""

from __future__ import annotations

import logging

from collections.abc import Callable
from typing import Any, TypeVar

from .case_law import SearchUnavailable, search_case_law
from .chaining import cited_targets, dedupe_reads, find_cited, read_keys
from .citations import name_words
from .i18n import SWISS_LANGUAGES, guess_language, t
from .llm import RETRY_TOKEN_FACTOR
from .memo import assemble_memo, drop_uncited_search_statutes
from .model import ReadDecision
from .options import ResearchError, ResearchOptions, ResearchPorts
from .planning import plan_research
from .preview import Preview, SnapshotCallback
from .prompts import fit_writing_messages
from .quantum import build_comparables
from .reading import read_decisions
from .statutes import resolve_statutes
from .text import clear_caches, day_values, durations_in_days
from .verifying import (
    DecisionSource,
    Grounds,
    SourceIndex,
    StatuteSource,
    VerificationInput,
    money_grounds,
    question_numbers,
    verify_memo,
)
from .writing import WRITE_MAX_TOKENS, write_memo

logger = logging.getLogger(__name__)

ProgressCallback = Callable[[str, int, str], None]
T = TypeVar("T")

_LLM_STAGES = {"planning", "writing"}
# Conservative characters per token for French, German and Italian.
CHARS_PER_TOKEN = 3.0
_TOKEN_MARGIN = 500
_RELEVANCE_ORDER = {"high": 0, "medium": 1, "low": 2}


class _ProgressError(Exception):
    """Carries an exception raised by the caller's progress callback."""

    def __init__(self, original: Exception) -> None:
        super().__init__(str(original))
        self.original = original


class _Progress:
    """Reports progress with percents that never go backwards."""

    def __init__(self, callback: ProgressCallback | None) -> None:
        self.callback = callback
        self.percent = 0

    def __call__(self, stage: str, percent: int, message: str) -> None:
        self.percent = max(self.percent, min(100, int(percent)))
        if self.callback is None:
            return
        try:
            self.callback(stage, self.percent, message)
        except Exception as exc:
            raise _ProgressError(exc) from exc

    def steps(
        self,
        stage: str,
        start: int,
        span: int,
        message: Callable[[int, int], str],
    ) -> Callable[[int, int], None]:
        """Return an ``on_step(done, total)`` reporter for ``stage``."""

        def report(done: int, total: int) -> None:
            self(
                stage,
                start + span * done // max(total, 1),
                message(done, total),
            )

        return report


def _guarded(callback: SnapshotCallback | None) -> SnapshotCallback | None:
    """``callback`` with its exceptions carried past :func:`_stage`."""
    if callback is None:
        return None

    def call(snapshot: dict[str, Any]) -> None:
        try:
            callback(snapshot)
        except Exception as exc:
            raise _ProgressError(exc) from exc

    return call


def _stage(stage: str, language: str, action: Callable[[], T]) -> T:
    """Run one stage and turn its failures into :class:`ResearchError`."""
    try:
        return action()
    except (ResearchError, _ProgressError):
        raise
    except SearchUnavailable as exc:
        logger.error("Case-law search unavailable: %s", exc)
        raise ResearchError(stage, t("error.search", language)) from exc
    except ValueError as exc:
        logger.exception("Research stage %s failed", stage)
        key = (
            "error.invalid_output"
            if stage in _LLM_STAGES
            else "error.unexpected"
        )
        name = t(f"stage.{stage}", language)
        raise ResearchError(stage, t(key, language, stage=name)) from exc
    except Exception as exc:
        logger.exception("Research stage %s failed", stage)
        key = "error.llm" if stage in _LLM_STAGES else "error.unexpected"
        name = t(f"stage.{stage}", language)
        raise ResearchError(stage, t(key, language, stage=name)) from exc


def _languages(values: tuple[str, ...]) -> list[str]:
    languages: list[str] = []
    for value in values:
        code = str(value).strip().lower()[:2]
        if code in SWISS_LANGUAGES and code not in languages:
            languages.append(code)
    return languages or list(SWISS_LANGUAGES)


def _number_and_order(reads: list[ReadDecision]) -> list[ReadDecision]:
    """Drop irrelevant decisions and number the others ``S1``….

    Order: relevance (high, medium, low), then leading decisions first,
    then retrieval rank.
    """
    kept = [
        (index, read)
        for index, read in enumerate(reads)
        if read.relevance_level != "none"
    ]
    kept.sort(
        key=lambda pair: (
            _RELEVANCE_ORDER.get(pair[1].relevance_level, 2),
            not pair[1].candidate.leading,
            pair[0],
        )
    )
    numbered = [read for _, read in kept]
    for number, read in enumerate(numbered, start=1):
        read.id = f"S{number}"
    return numbered


def run_research(
    question: str,
    ports: ResearchPorts,
    options: ResearchOptions = ResearchOptions(),
    on_progress: ProgressCallback | None = None,
    on_snapshot: SnapshotCallback | None = None,
) -> dict[str, Any]:
    """Research a legal question and return the memo.

    Parameters
    ----------
    question
        The lawyer's question, in French, German, Italian or English.
    ports
        Case-law search, statute lookup and chat model.
    options
        Sources, languages and limits of the run.
    on_progress
        Called as ``on_progress(stage, percent, message)`` with the stages
        and percent ranges of docs/legal-research.md, from the calling
        thread, with non-decreasing percents. Exceptions it raises propagate
        unchanged (which lets the caller cancel a run).
    on_snapshot
        Called as ``on_snapshot(preview)`` with the partial results of
        docs/legal-research.md ("Partial results"): after planning, the
        statutes and the case-law search, and as each reading completes.
        Same thread and exception rules as ``on_progress``.

    Returns
    -------
    dict[str, Any]
        The memo, matching "Memo (result)" in docs/legal-research.md.

    Raises
    ------
    ResearchError
        When a stage fails; ``stage`` names it.
    """
    try:
        return _run(
            question,
            ports,
            options,
            _Progress(on_progress),
            Preview(_guarded(on_snapshot)),
        )
    except _ProgressError as exc:
        raise exc.original from None
    finally:
        clear_caches()


def _run(
    question: str,
    ports: ResearchPorts,
    options: ResearchOptions,
    progress: _Progress,
    preview: Preview,
) -> dict[str, Any]:
    text = (question or "").strip()
    guessed = guess_language(text)
    if not text:
        raise ResearchError("planning", t("error.empty_question", guessed))
    languages = _languages(options.languages)
    sources = tuple(options.sources) if options.sources else None
    parent_context = options.parent_context or ""
    max_workers = max(1, options.max_workers)

    progress("planning", 0, t("progress.planning.start", guessed))
    plan = _stage(
        "planning",
        guessed,
        lambda: plan_research(
            text,
            ports.llm,
            languages=languages,
            include_international=options.include_international,
            parent_context=parent_context,
            fallback_language=guessed,
        ),
    )
    lang = plan.language
    preview.plan(plan)
    progress(
        "planning",
        14,
        t("progress.planning.done", lang, issues=len(plan.issues)),
    )

    progress("statutes", 15, t("progress.statutes.start", lang))
    statutes = _stage(
        "statutes",
        lang,
        lambda: resolve_statutes(
            plan,
            ports.statutes,
            languages=languages,
            on_step=progress.steps(
                "statutes",
                15,
                14,
                lambda done, total: t(
                    "progress.statutes.step", lang, done=done, total=total
                ),
            ),
        ),
    )
    preview.statutes(statutes.entries)
    progress(
        "statutes",
        29,
        t("progress.statutes.done", lang, count=len(statutes.entries)),
    )

    searched_languages = list(languages)
    if options.include_international and (
        sources is None or "echr" in sources
    ):
        searched_languages.append("en")
    label = ", ".join(searched_languages)
    progress(
        "case_law", 30, t("progress.case_law.start", lang, languages=label)
    )
    case_law = _stage(
        "case_law",
        lang,
        lambda: search_case_law(
            plan,
            ports.case_law,
            languages=languages,
            sources=sources,
            include_international=options.include_international,
            max_decisions=max(1, options.max_decisions),
            per_level_min=max(0, options.per_level_min),
            max_workers=max_workers,
            on_step=progress.steps(
                "case_law",
                30,
                24,
                lambda done, total: t(
                    "progress.case_law.step",
                    lang,
                    languages=label,
                    done=done,
                    total=total,
                ),
            ),
        ),
    )
    preview.decisions(case_law.selected, found=len(case_law.ranked))
    progress(
        "case_law",
        54,
        t(
            "progress.case_law.done",
            lang,
            considered=len(case_law.ranked),
            kept=len(case_law.selected),
        ),
    )

    def reading_message(done: int, total: int) -> str:
        return t("progress.reading.step", lang, done=done, total=total)

    progress("reading", 55, reading_message(0, len(case_law.selected)))
    reads = _stage(
        "reading",
        lang,
        lambda: read_decisions(
            case_law.selected,
            question=text,
            plan=plan,
            case_law=ports.case_law,
            llm=ports.llm,
            max_workers=max_workers,
            on_step=progress.steps("reading", 55, 19, reading_message),
            on_read=preview.read,
        ),
    )

    def follow_citations() -> list[ReadDecision]:
        known: set[str] = set()
        for read in reads:
            known |= read_keys(read)
        selected = {c.key for c in case_law.selected}
        chained = find_cited(
            ports.case_law,
            cited_targets(reads, known),
            first_order=len(case_law.ranked),
            found=[c for c in case_law.ranked if c.key not in selected],
        )
        if not chained:
            return []
        ranked = {c.key for c in case_law.ranked}
        case_law.selected.extend(chained)
        case_law.ranked.extend(c for c in chained if c.key not in ranked)
        preview.decisions(chained, found=len(case_law.ranked))
        return read_decisions(
            chained,
            question=text,
            plan=plan,
            case_law=ports.case_law,
            llm=ports.llm,
            max_workers=max_workers,
            on_step=progress.steps("reading", 74, 5, reading_message),
            on_read=preview.read,
        )

    reads += _stage("reading", lang, follow_citations)
    decisions = _number_and_order(dedupe_reads(reads))
    comparables = build_comparables(decisions)

    issue_status = {
        issue.id: (
            "retained"
            if any(issue.id in d.issues for d in decisions)
            else "not_read"
            if any(issue.id in c.issues for c in case_law.ranked)
            else "none"
        )
        for issue in plan.issues
    }

    progress("writing", 80, t("progress.writing.start", lang))
    output_tokens = min(
        WRITE_MAX_TOKENS, max(2000, options.context_tokens // 3)
    )
    budget_chars = int(
        (options.context_tokens - output_tokens - _TOKEN_MARGIN)
        * CHARS_PER_TOKEN
    )
    system, user = fit_writing_messages(
        text,
        budget_chars=budget_chars,
        plan=plan,
        statutes=statutes.entries,
        decisions=decisions,
        comparables=comparables,
        parent_context=parent_context,
        issue_status=issue_status,
    )
    prompt_tokens = int((len(system) + len(user)) / CHARS_PER_TOKEN)
    retry_tokens = max(
        output_tokens,
        min(
            int(output_tokens * RETRY_TOKEN_FACTOR),
            options.context_tokens - prompt_tokens - _TOKEN_MARGIN,
        ),
    )
    written = _stage(
        "writing",
        lang,
        lambda: write_memo(
            ports.llm,
            system=system,
            user=user,
            max_tokens=output_tokens,
            retry_max_tokens=retry_tokens,
        ),
    )
    progress("writing", 94, t("progress.writing.done", lang))

    progress("verifying", 95, t("progress.verifying.start", lang))
    warnings = (
        list(plan.warnings) + list(statutes.warnings) + list(case_law.warnings)
    )
    for decision in decisions:
        warnings += decision.warnings

    def verify() -> dict[str, Any]:
        memo = assemble_memo(
            question=text,
            plan=plan,
            written=written,
            statutes=statutes.entries,
            decisions=decisions,
            case_law=case_law,
            statutes_considered=statutes.considered,
            warnings=warnings,
            issue_status=issue_status,
        )
        statute_texts = [entry.article.text for entry in statutes.entries]
        decision_texts = [decision.source_text for decision in decisions]
        index = SourceIndex(
            [
                DecisionSource(
                    id=decision.id,
                    keys=frozenset(read_keys(decision)),
                    text=decision.source_text,
                    haystack=name_words(
                        f"{decision.candidate.hit.citation} "
                        f"{decision.candidate.hit.title}"
                    ),
                    level=decision.candidate.hit.level,
                    days=frozenset(day_values(decision.source_text)),
                )
                for decision in decisions
            ],
            [
                StatuteSource(id=entry.id, article=entry.article)
                for entry in statutes.entries
            ],
        )
        asked = question_numbers(text)
        money = money_grounds(statute_texts + decision_texts) | asked
        for decision in decisions:
            money |= {
                round(a.amount, 2)
                for a in decision.amounts
                if a.unit != "percent"
            }
        # The implied daily rates of the comparables are the engine's own
        # computation from those amounts.
        money |= {
            round(float(row["daily_rate"]), 2)
            for row in comparables
            if row["daily_rate"] is not None
        }
        asked_days = durations_in_days(text)
        days = set(asked_days)
        for statute_text in statute_texts:
            days |= day_values(statute_text)
        # An estimate of the client's claim: a duration of the question times
        # a daily rate the decisions awarded ("135 jours x 200 fr.").
        rates = {
            float(row["daily_rate"])
            for row in comparables
            if row["daily_rate"] is not None
        }
        estimates = {
            round(duration * rate, 2)
            for duration in asked_days
            for rate in rates
        }
        verify_memo(
            memo,
            VerificationInput(
                language=lang,
                index=index,
                issue_status=issue_status,
                grounds=Grounds(
                    money=frozenset(money),
                    days=frozenset(days),
                    question=frozenset(asked),
                    estimates=frozenset(estimates),
                ),
                warnings=warnings,
                statements=[t("statement.issue_not_analysed", lang)],
            ),
        )
        drop_uncited_search_statutes(memo, statutes.entries)
        return memo

    memo = _stage("verifying", lang, verify)
    progress("verifying", 100, t("progress.verifying.done", lang))
    return memo
