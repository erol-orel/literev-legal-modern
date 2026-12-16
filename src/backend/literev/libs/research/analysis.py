"""The corpus analysis of a research: its dossier's « Jurisprudence » map
and « Analyse » questions (ADR 0008).

A completed research lists the decisions its searches found
(``search_trace.found``; the first ``search_trace.candidates.ranked`` in
memos stored before it) and those it read (``case_law``). Analysing it
creates a :class:`~literev.models.Project` linked to the research that
collects those decisions by ``record_key`` instead of running a Boolean
query, then runs the project pipeline (preprocessing, cluster map); its
questions are the project's RAG runs. One analysis per research: asking
again returns the one there is, unless it was left unfinished by a worker
that died, which is started again.
"""

from __future__ import annotations

import datetime
import logging

from typing import Any, TypedDict

from django.contrib.auth.models import User
from django.db import transaction

from literev.models import Document, LegalResearch, Project

logger = logging.getLogger(__name__)

# Fewer decisions than this make no map nor a question worth asking.
MIN_ANALYSIS_DECISIONS = 2


class SeedDecision(TypedDict):
    source: str
    record_key: str
    rank: int


class AnalysisState(TypedDict):
    project_id: int
    is_finish: bool
    is_running: bool
    step: str
    total_documents: int
    collected_documents: int


class AnalysisUnavailable(Exception):
    """The research cannot be analysed (not completed, too few decisions)."""


def _pairs(entries: Any) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    if not isinstance(entries, list):
        return pairs
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        source = str(entry.get("source") or "").strip()
        record_key = str(entry.get("record_key") or "").strip()
        if source and record_key:
            pairs.append((source, record_key))
    return pairs


def seed_decisions(memo: dict[str, Any]) -> list[SeedDecision]:
    """The decisions a research's analysis collects, best first: those the
    searches found (``search_trace.found``, else the trace's
    ``candidates.ranked``), then the decisions read that no search ranked
    (chained, authorities, read after reading), each once."""
    trace = memo.get("search_trace")
    trace = trace if isinstance(trace, dict) else {}
    found = trace.get("found")
    if not isinstance(found, list) or not found:
        candidates = trace.get("candidates")
        found = (
            candidates.get("ranked") if isinstance(candidates, dict) else None
        )
    seeds: list[SeedDecision] = []
    seen: set[tuple[str, str]] = set()
    for pair in _pairs(found) + _pairs(memo.get("case_law")):
        if pair in seen:
            continue
        seen.add(pair)
        seeds.append(
            {"source": pair[0], "record_key": pair[1], "rank": len(seeds) + 1}
        )
    return seeds


def research_analysis(research: LegalResearch) -> Project | None:
    """The research's analysis project, or ``None``."""
    return research.analyses.order_by("-id").first()


def analysis_state(project: Project | None) -> AnalysisState | None:
    """What the dossier page shows of an analysis, ``None`` without one."""
    if project is None:
        return None
    return {
        "project_id": project.pk,
        "is_finish": bool(project.is_finish),
        "is_running": bool(project.is_running),
        "step": project.step,
        "total_documents": project.total_documents,
        "collected_documents": Document.objects.filter(
            project=project
        ).count(),
    }


def _stalled(project: Project) -> bool:
    """Neither running nor finished: the pipeline never started or its
    worker died before it ended."""
    return not project.is_running and not project.is_finish


def start_analysis(user: User, research: LegalResearch) -> Project:
    """Create and start the research's analysis, or return the one there is.

    Raises
    ------
    AnalysisUnavailable
        The research is not completed, or found too few decisions.
    """
    from literev.tasks import launch_process, running_delete

    if research.status != LegalResearch.STATUS_COMPLETED or not isinstance(
        research.result, dict
    ):
        raise AnalysisUnavailable("The research is not completed.")
    seeds = seed_decisions(research.result)
    today = datetime.date.today()
    with transaction.atomic():
        # One analysis per research, even for two clicks at once.
        LegalResearch.objects.select_for_update().filter(
            pk=research.pk
        ).first()
        existing = research_analysis(research)
        if existing is not None and not _stalled(existing):
            return existing
        if len(seeds) < MIN_ANALYSIS_DECISIONS:
            raise AnalysisUnavailable("The research found too few decisions.")
        if existing is not None:
            running_delete(existing.pk)
        project = Project.objects.create(
            user=user,
            research=research,
            name=(research.title or research.question)[:256],
            creation_date=today,
            query="",
            natural_language_query="",
            range_begin_date=today,
            range_end_date=today,
            selected_indices=sorted({seed["source"] for seed in seeds}),
            seed_decisions=list(seeds),
            total_documents=len(seeds),
        )
    launch_process(project)
    project.refresh_from_db()
    logger.info(
        "Analysis %s started for research %s (%d decisions).",
        project.pk,
        research.pk,
        len(seeds),
    )
    return project
