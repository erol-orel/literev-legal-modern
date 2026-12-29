"""The corpus analysis of a research: its dossier's « Jurisprudence » map
and « Analyse » questions (ADR 0008).

A completed research lists the decisions its searches found
(``search_trace.found``; the first ``search_trace.candidates.ranked`` in
memos stored before it) and those it read (``case_law``). Analysing it
creates a :class:`~literev.models.Project` linked to the research that
collects those decisions by ``record_key`` instead of running a Boolean
query, then runs the project pipeline (preprocessing, cluster map); its
questions are the project's RAG runs.

The lawyer may instead analyse a Boolean keyword query of their own, over
the sources and dates they choose (what the expert keyword search did
before it moved into the dossier): the project then runs that query, as
any corpus project. One analysis per research: asking again returns the
one there is, unless its pipeline failed (started again as it was, by the
next request or when the dossier is opened) or the lawyer asks to replace it
(deleted with its questions, then the new one started). A keyword query
matching more than ``PROJECT_MAX_DOCUMENTS`` decisions is refused.
"""

from __future__ import annotations

import datetime
import logging

from typing import Any, TypedDict, cast

from django.conf import settings
from django.contrib.auth.models import User
from django.core.cache import cache
from django.db import transaction

from literev.libs.pipeline import pipeline_fields
from literev.libs.search import (
    SearchPayload,
    count_search_documents,
    within_document_limit,
)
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
    mode: str
    query: str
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
    """The research's analysis project, or ``None``; a stalled pipeline is
    marked failed first, so it is started again."""
    from literev.libs.project_listing import expire_stalled_projects

    expire_stalled_projects()
    return research.analyses.order_by("-id").first()


def analysis_state(project: Project | None) -> AnalysisState | None:
    """What the dossier page shows of an analysis, ``None`` without one."""
    if project is None:
        return None
    return {
        "project_id": project.pk,
        "mode": "keywords" if project.query else "found",
        "query": project.query,
        "is_finish": bool(project.is_finish),
        "is_running": bool(project.is_running),
        "step": project.step,
        "total_documents": project.total_documents,
        "collected_documents": Document.objects.filter(
            project=project
        ).count(),
    }


def _stalled(project: Project) -> bool:
    """Neither running nor finished: the pipeline never started, or failed
    (``literev.tasks.fail_project_pipeline``)."""
    return not project.is_running and not project.is_finish


def _project_fields(
    research: LegalResearch, keywords: SearchPayload | None
) -> dict[str, Any]:
    """The new analysis project's fields: the research's decisions, or the
    lawyer's keyword query.

    Raises
    ------
    AnalysisUnavailable
        Too few decisions found, or none matching the query, or more than
        ``PROJECT_MAX_DOCUMENTS``.
    """
    today = datetime.date.today()
    if keywords is not None:
        total = count_search_documents(keywords)
        if total == 0:
            raise AnalysisUnavailable(
                "No documents were found for this query."
            )
        if not within_document_limit(total):
            raise AnalysisUnavailable(
                f"The query matches {total} decisions, more than the "
                f"{settings.PROJECT_MAX_DOCUMENTS} an analysis can collect: "
                "narrow the query, the courts or the dates."
            )
        return {
            "query": keywords["query"],
            "natural_language_query": keywords["natural_language_query"],
            "range_begin_date": keywords["range_begin_date"],
            "range_end_date": keywords["range_end_date"],
            "selected_indices": keywords["selected_indices"],
            "seed_decisions": [],
            "total_documents": total,
        }
    seeds = seed_decisions(cast(dict[str, Any], research.result))
    if len(seeds) < MIN_ANALYSIS_DECISIONS:
        raise AnalysisUnavailable("The research found too few decisions.")
    return {
        "query": "",
        "natural_language_query": "",
        "range_begin_date": today,
        "range_end_date": today,
        "selected_indices": sorted({seed["source"] for seed in seeds}),
        "seed_decisions": list(seeds),
        "total_documents": len(seeds),
    }


def start_analysis(
    user: User,
    research: LegalResearch,
    keywords: SearchPayload | None = None,
    replace: bool = False,
) -> Project:
    """Create and start the research's analysis, or return the one there is.

    Parameters
    ----------
    user
        The research's owner.
    research
        A completed research.
    keywords
        A validated keyword search (query, sources, dates) to analyse
        instead of the decisions the research found.
    replace
        Delete the analysis there is (with its questions) and start this one.

    Raises
    ------
    AnalysisUnavailable
        The research is not completed or was deleted meanwhile, found too
        few decisions, or the query matches none.
    literev.libs.utils.SearchUnavailable
        Elasticsearch cannot count the query's decisions.
    """
    from literev.tasks import launch_process, running_delete

    if research.status != LegalResearch.STATUS_COMPLETED or not isinstance(
        research.result, dict
    ):
        raise AnalysisUnavailable("The research is not completed.")
    with transaction.atomic():
        # One analysis per research, even for two clicks at once: the new
        # project is marked running before the lock is released, so a
        # caller waiting on it never takes it for a stalled one.
        if (
            LegalResearch.objects.select_for_update()
            .filter(pk=research.pk)
            .first()
            is None
        ):
            raise AnalysisUnavailable("The research was deleted.")
        existing = research_analysis(research)
        if existing is not None and not replace and not _stalled(existing):
            return existing
        if existing is not None and not replace and keywords is None:
            # Started again as it was: its own decisions or keyword query.
            fields = {
                name: value
                for name, value in pipeline_fields(existing).items()
                if name not in ("user", "research", "name", "creation_date")
            }
        else:
            fields = _project_fields(research, keywords)
        if existing is not None:
            running_delete(existing.pk)
        project = Project.objects.create(
            user=user,
            research=research,
            name=(research.title or research.question)[:256],
            creation_date=datetime.date.today(),
            **fields,
        )
        launch_process(project)
    project.refresh_from_db()
    logger.info(
        "Analysis %s started for research %s (%d decisions, %s).",
        project.pk,
        research.pk,
        project.total_documents,
        "keywords" if keywords is not None else "found",
    )
    return project


# How long a research without themes waits before opening it tries again
# (one that found too few decisions has none and need not be asked twice).
THEMES_RETRY_S = 3600


def ensure_themes(research: LegalResearch) -> None:
    """Start the themes of a completed research that has none, or whose
    analysis failed or was left unfinished.

    The themes start on their own when a memo is stored; a research of
    before, or one whose start or pipeline failed, gets them when it is
    opened, so the lawyer never starts them by hand. Tried once an hour per research; a
    failure is logged and the research is shown as it is.
    """
    if research.status != LegalResearch.STATUS_COMPLETED or not isinstance(
        research.result, dict
    ):
        return
    existing = research_analysis(research)
    if existing is not None and not _stalled(existing):
        return
    if not cache.add(f"themes-tried:{research.pk}", 1, THEMES_RETRY_S):
        return
    try:
        start_analysis(research.user, research)
    except AnalysisUnavailable as exc:
        logger.info("Research %s has no themes: %s", research.pk, exc)
    except Exception:
        logger.exception("Themes of research %s did not start.", research.pk)
