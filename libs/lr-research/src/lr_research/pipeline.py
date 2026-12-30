"""``run_research``: plan, retrieve, read, write and verify a research memo."""

from __future__ import annotations

import copy
import logging

from collections.abc import Callable
from dataclasses import replace
from time import monotonic
from typing import Any, TypeVar

# Through the module: tests and replays patch its limits.
from . import chaining
from .after_reading import (
    AfterReading,
    add_round,
    issues_without_source,
    round_outcome,
    search_after_reading,
)
from .case_law import SearchUnavailable, search_case_law
from .chaining import (
    Target,
    authority_targets,
    cited_targets,
    dedupe_reads,
    find_cited,
    read_keys,
)
from .choosing import choose_decisions
from .cited_statutes import CitedStatutes, statutes_from_case_law
from .forum_rates import forum_rate_record, forum_rate_round
from .grounding import Grounding, apply_grounding, ground_sentences
from .i18n import SWISS_LANGUAGES, guess_language, t
from .lawyer import (
    ExcludingCaseLaw,
    ExcludingSimilarCaseLaw,
    keep_known,
    lawyer_first,
)
from .llm import RETRY_TOKEN_FACTOR, CallTrace
from .memo import (
    assemble_memo,
    drop_uncited_statutes,
    found_records,
    mark_cited_in_body,
    state_required_steps,
)
from .model import ReadDecision
from .options import ResearchError, ResearchOptions, ResearchPorts
from .planning import plan_research
from .preview import Preview, SnapshotCallback
from .prompts import fit_writing_messages
from .quantum import build_comparables
from .reading import READ_MAX_TOKENS, read_decisions
from .statutes import resolve_statutes
from .text import clear_caches
from .verifying import (
    SourceIndex,
    StatuteSource,
    VerificationInput,
    decision_source,
    figure_grounds,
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


def writing_budget(context_tokens: int) -> tuple[int, int]:
    """Split the model's context between the writing brief and the memo.

    Parameters
    ----------
    context_tokens
        Context window of the chat model (``ResearchOptions.context_tokens``).

    Returns
    -------
    tuple[int, int]
        ``(output_tokens, brief_chars)``: a third of the context for the memo
        (at least 2,000 tokens, at most ``WRITE_MAX_TOKENS``) and the rest,
        less a margin, for the brief, in characters.
    """
    output_tokens = min(WRITE_MAX_TOKENS, max(2000, context_tokens // 3))
    brief_chars = int(
        (context_tokens - output_tokens - _TOKEN_MARGIN) * CHARS_PER_TOKEN
    )
    return output_tokens, brief_chars


# What a reading call holds besides the decision: the instructions, the
# question, the issues and the database summary, in characters; and what the
# model may think before it answers, in tokens.
READ_PROMPT_CHARS = 12000
READ_REASONING_TOKENS = 16384
MIN_READING_ROOM = 12000


def reading_room(context_tokens: int) -> int:
    """Characters of a decision one reading call holds: the model's context
    less the answer, the thinking and the rest of the prompt. The only bound
    on what is read of a decision (some 310,000 characters in a context of
    128,000 tokens; the longest of 307 decisions read had 172,000)."""
    tokens = (
        context_tokens
        - READ_MAX_TOKENS
        - READ_REASONING_TOKENS
        - _TOKEN_MARGIN
    )
    return max(
        MIN_READING_ROOM, int(tokens * CHARS_PER_TOKEN) - READ_PROMPT_CHARS
    )


class _ProgressError(Exception):
    """Carries an exception raised by the caller's progress callback."""

    def __init__(self, original: Exception) -> None:
        # Not ``str(original)``: the caller's error text may hold user content
        # and this module's messages are kept by error reporting.
        super().__init__("The progress callback failed.")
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
        statutes and the case-law search, when chaining or the search after
        reading add decisions, and as each reading completes. Same thread
        and exception rules as ``on_progress``.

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
    started = monotonic()
    text = (question or "").strip()
    guessed = guess_language(text)
    if not text:
        raise ResearchError("planning", t("error.empty_question", guessed))
    languages = _languages(options.languages)
    sources = tuple(options.sources) if options.sources else None
    parent_context = options.parent_context or ""
    max_workers = max(1, options.max_workers)
    excluded = frozenset(options.lawyer_excluded)
    if excluded:
        ports = replace(
            ports,
            case_law=ExcludingCaseLaw(ports.case_law, excluded),
            similar_case_law=(
                ExcludingSimilarCaseLaw(ports.similar_case_law, excluded)
                if ports.similar_case_law is not None
                else None
            ),
        )
    # The European Court's case law is searched only when the sources hold
    # it: the planner writes no ECtHR searches otherwise, and the engine
    # requests no Convention article from them (lr_research.procedure).
    echr_searched = options.include_international and (
        sources is None or "echr" in sources
    )

    planning_call = CallTrace()
    progress("planning", 0, t("progress.planning.start", guessed))
    plan = _stage(
        "planning",
        guessed,
        lambda: plan_research(
            text,
            ports.llm,
            languages=languages,
            include_international=echr_searched,
            parent_context=parent_context,
            fallback_language=guessed,
            trace=planning_call,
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
    if echr_searched:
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
            question=text,
            similar_port=ports.similar_case_law,
        ),
    )

    def chosen_by(outcome: str) -> None:
        case_law.chooser = outcome

    def forum_chosen_by(outcome: str) -> None:
        case_law.forum_chooser = outcome

    case_law.selected = choose_decisions(
        ports.llm,
        question,
        plan,
        case_law.ranked,
        case_law.selected,
        max_decisions=max(1, options.max_decisions),
        on_outcome=chosen_by,
        on_forum_outcome=forum_chosen_by,
    )
    if options.lawyer_reads or excluded:
        case_law.selected, case_law.lawyer = lawyer_first(
            case_law.selected,
            case_law.ranked,
            options.lawyer_reads,
            ports.case_law,
            max_decisions=max(1, options.max_decisions),
        )
        case_law.lawyer["excluded"] = len(excluded)
    if options.known_reads:
        case_law.selected, case_law.known = keep_known(
            case_law.selected,
            case_law.ranked,
            [pick for pick in options.known_reads if pick[:2] not in excluded],
            ports.case_law,
        )
    preview.decisions(case_law.selected, found=len(case_law.ranked))
    preview.found(found_records(case_law))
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
            on_step=progress.steps("reading", 55, 15, reading_message),
            on_read=preview.read,
            max_chars=reading_room(options.context_tokens),
        ),
    )

    def read_more(
        targets: list[Target], limit: int, start: int, span: int
    ) -> list[ReadDecision]:
        """Find up to ``limit`` of ``targets`` and read them."""
        selected = {c.key for c in case_law.selected}
        more = find_cited(
            ports.case_law,
            targets,
            first_order=len(case_law.ranked),
            found=[c for c in case_law.ranked if c.key not in selected],
            limit=limit,
        )
        if not more:
            return []
        ranked = {c.key for c in case_law.ranked}
        case_law.selected.extend(more)
        case_law.ranked.extend(c for c in more if c.key not in ranked)
        preview.decisions(more, found=len(case_law.ranked))
        return read_decisions(
            more,
            question=text,
            plan=plan,
            case_law=ports.case_law,
            llm=ports.llm,
            max_workers=max_workers,
            on_step=progress.steps("reading", start, span, reading_message),
            on_read=preview.read,
            max_chars=reading_room(options.context_tokens),
        )

    def follow_citations() -> list[ReadDecision]:
        known: set[str] = set()
        for read in reads:
            known |= read_keys(read)
        chained = read_more(
            cited_targets(reads, known), chaining.MAX_CHAINED, 70, 3
        )
        # Then the authorities still unread: cited by the decisions read
        # (the chained ones included) and by the decisions found. A round of
        # its own: the chained reads' citations count as evidence, and their
        # texts name the docket an ATF was published from (read_keys), so
        # the same judgment is not read twice.
        for read in chained:
            known |= read_keys(read)
        return chained + read_more(
            authority_targets(reads + chained, case_law.ranked, known),
            chaining.AUTHORITY_CHAINED,
            73,
            2,
        )

    reads += _stage("reading", lang, follow_citations)

    def search_again() -> tuple[AfterReading, list[ReadDecision]]:
        """Search once more for the issues still without a source, then
        read what it found (``lr_research.after_reading``)."""
        missing = issues_without_source(plan, reads)
        skipped = round_outcome(
            max_reads=options.after_reading_reads,
            missing=missing,
            elapsed_s=monotonic() - started,
            time_limit_s=options.time_limit_s,
        )
        if skipped:
            return AfterReading(skipped, issues=missing), []
        progress(
            "reading",
            75,
            t("progress.after_reading.start", lang, count=len(missing)),
        )
        try:
            found = search_after_reading(
                ports.llm,
                text,
                plan,
                missing,
                reads=reads,
                statutes=statutes.entries,
                ran=case_law.searches,
                port=ports.case_law,
                languages=languages,
                sources=sources,
                max_reads=options.after_reading_reads,
                max_workers=max_workers,
                on_step=progress.steps(
                    "reading",
                    75,
                    1,
                    lambda done, total: t(
                        "progress.after_reading.step",
                        lang,
                        done=done,
                        total=total,
                    ),
                ),
            )
        except _ProgressError:
            raise
        except Exception as exc:  # the round must never fail the research
            logger.exception("The search after reading failed; skipped.")
            failed = AfterReading(f"failed:{type(exc).__name__}", missing)
            return failed, []
        add_round(case_law, found)
        if not found.selected:
            return found, []
        preview.decisions(found.selected, found=len(case_law.ranked))
        return found, read_decisions(
            found.selected,
            question=text,
            plan=plan,
            case_law=ports.case_law,
            llm=ports.llm,
            max_workers=max_workers,
            on_step=progress.steps("reading", 76, 3, reading_message),
            on_read=preview.read,
            max_chars=reading_room(options.context_tokens),
        )

    after_reading, read_after = _stage("reading", lang, search_again)
    reads += read_after

    def read_forum_rates() -> tuple[AfterReading, list[ReadDecision]]:
        """Read the forum's practice on a daily rate when the reads lack
        it (``lr_research.forum_rates``)."""
        try:
            found = forum_rate_round(
                ports.case_law,
                question=text,
                forum=plan.forum_canton,
                reads=reads,
                case_law=case_law,
                languages=languages,
                sources=sources,
                elapsed_s=monotonic() - started,
                time_limit_s=options.time_limit_s,
                max_workers=max_workers,
                on_step=lambda done, total: None,
            )
        except _ProgressError:
            raise
        except Exception as exc:  # the round must never fail the research
            logger.exception("The forum's daily-rate search failed; skipped.")
            return AfterReading(f"failed:{type(exc).__name__}"), []
        add_round(case_law, found)
        if not found.selected:
            return found, []
        preview.decisions(found.selected, found=len(case_law.ranked))
        return found, read_decisions(
            found.selected,
            question=text,
            plan=plan,
            case_law=ports.case_law,
            llm=ports.llm,
            max_workers=max_workers,
            on_step=progress.steps("reading", 79, 1, reading_message),
            on_read=preview.read,
            max_chars=reading_room(options.context_tokens),
        )

    forum_rates, read_rates = _stage("reading", lang, read_forum_rates)
    reads += read_rates
    decisions = _number_and_order(dedupe_reads(reads))

    def add_cited_statutes() -> CitedStatutes:
        """Add the articles the decisions read rely on and the plan
        missed (``lr_research.cited_statutes``)."""
        try:
            found = statutes_from_case_law(
                plan,
                decisions,
                statutes.entries,
                ports.statutes,
                languages=languages,
            )
        except Exception as exc:  # the step must never fail the research
            logger.exception("Statutes cited by the case law: skipped.")
            return CitedStatutes(f"failed:{type(exc).__name__}")
        if found.added:
            statutes.entries.extend(found.added)
            statutes.considered += len(found.added)
            preview.statutes(statutes.entries)
        return found

    cited_statutes = _stage("reading", lang, add_cited_statutes)
    comparables = build_comparables(decisions, plan.forum_canton)

    issue_status = {
        issue.id: (
            # Only a decision read backs an issue: one the reading stage
            # could not read (its summary alone) leaves it « not read ».
            "retained"
            if any(issue.id in d.issues for d in decisions if d.ok)
            else "not_read"
            if any(issue.id in c.issues for c in case_law.ranked)
            else "none"
        )
        for issue in plan.issues
    }

    progress("writing", 80, t("progress.writing.start", lang))
    output_tokens, budget_chars = writing_budget(options.context_tokens)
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
    writing_call = CallTrace()
    written = _stage(
        "writing",
        lang,
        lambda: write_memo(
            ports.llm,
            system=system,
            user=user,
            max_tokens=output_tokens,
            retry_max_tokens=retry_tokens,
            trace=writing_call,
        ),
    )
    progress("writing", 94, t("progress.writing.done", lang))

    progress("verifying", 95, t("progress.verifying.start", lang))
    warnings = (
        list(plan.warnings) + list(statutes.warnings) + list(case_law.warnings)
    )
    if case_law.chooser.startswith(
        "fallback:"
    ) or case_law.forum_chooser.startswith("fallback:"):
        warnings.append(t("warn.chooser_fallback", lang))
    for decision in decisions:
        warnings += decision.warnings

    def verify(
        written: dict[str, Any], grounding: Grounding | None = None
    ) -> dict[str, Any]:
        """Assemble and verify a copy of ``written`` (assembling and
        verifying edit the memo, and the warnings, in place)."""
        written = copy.deepcopy(written)
        run_warnings = list(warnings)
        memo = assemble_memo(
            question=text,
            plan=plan,
            written=written,
            statutes=statutes.entries,
            decisions=decisions,
            case_law=case_law,
            statutes_considered=statutes.considered,
            warnings=run_warnings,
            issue_status=issue_status,
            statutes_cut=statutes.cut,
            llm_calls={
                "planning": planning_call.record(),
                **(
                    {"after_reading": after_reading.call.record()}
                    if after_reading.call is not None
                    else {}
                ),
                "writing": writing_call.record(),
                **(
                    {"grounding": grounding.call.record()}
                    if grounding is not None and grounding.call is not None
                    else {}
                ),
            },
            after_reading=after_reading.record(),
            forum_rates=forum_rate_record(forum_rates),
        )
        memo["search_trace"]["statutes_from_case_law"] = (
            cited_statutes.record()
        )
        if grounding is not None:
            memo["search_trace"]["grounding"] = grounding.record()
        articles = [entry.article for entry in statutes.entries]
        index = SourceIndex(
            [decision_source(decision.id, decision) for decision in decisions],
            [
                StatuteSource(id=entry.id, article=entry.article)
                for entry in statutes.entries
            ],
            plan.forum_canton,
        )
        verify_memo(
            memo,
            VerificationInput(
                language=lang,
                index=index,
                issue_status=issue_status,
                grounds=figure_grounds(text, articles, decisions, comparables),
                warnings=run_warnings,
                statements=[t("statement.issue_not_analysed", lang)],
                question=text,
                forum_canton=plan.forum_canton,
                issue_titles={
                    issue.id: issue.question for issue in plan.issues
                },
                reader_dropped=sum(d.dropped for d in decisions),
            ),
        )
        drop_uncited_statutes(memo, statutes.entries, plan)
        state_required_steps(memo, statutes.entries, lang, question=text)
        mark_cited_in_body(memo)
        return memo

    def verify_and_ground() -> dict[str, Any]:
        """Verify the memo, ground the sentences it leaves without a
        source (``lr_research.grounding``), and verify it again."""
        memo = verify(written)
        grounding = ground_sentences(ports.llm, memo, question=text)
        if grounding.cite or grounding.drop:
            return verify(apply_grounding(written, grounding), grounding)
        memo["search_trace"]["grounding"] = grounding.record()
        if grounding.call is not None:
            memo["search_trace"]["llm_calls"]["grounding"] = (
                grounding.call.record()
            )
        return memo

    memo = _stage("verifying", lang, verify_and_ground)
    progress("verifying", 100, t("progress.verifying.done", lang))
    return memo
