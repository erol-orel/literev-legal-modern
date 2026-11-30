"""Tests for the ``run_legal_research`` Celery task and its runner.

The research engine (``lr_research``) is replaced by a fake module in
``sys.modules`` whose ``run_research`` the tests control, and the port
factories are patched, so no Elasticsearch or LLM is needed. The task runs
synchronously through ``task.apply()``.
"""

from __future__ import annotations

import inspect
import sys
import types

from dataclasses import dataclass, field
from typing import Any, Callable
from unittest.mock import MagicMock, patch

import pytest

from celery.exceptions import SoftTimeLimitExceeded
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from literev.libs.research import runner
from literev.libs.research.case_law import (
    CaseLawUnavailable,
    ElasticsearchCaseLawSearch,
)
from literev.libs.research.llm import LLMConfigurationError
from literev.models import LegalResearch
from literev.tasks import run_legal_research

MEMO = {
    "language": "fr",
    "title": "Indemnisation pour 4,5 mois de détention provisoire",
    "short_answer": "Une indemnité est due [L1], en principe 200 francs par "
    "jour [S1, S2].",
    "issues": [],
}


class FakeResearchError(Exception):
    def __init__(self, message: str, stage: str = "") -> None:
        super().__init__(message)
        self.stage = stage


@dataclass
class FakeResearchOptions:
    sources: tuple[str, ...] | None = None
    languages: tuple[str, ...] = ("fr", "de", "it")
    include_international: bool = True
    max_decisions: int = 12
    per_level_min: int = 2
    max_workers: int = 4
    parent_context: str = ""


@dataclass
class FakeResearchPorts:
    case_law: Any
    statutes: Any
    llm: Any


@dataclass
class FakeEngine:
    """Stand-in for ``lr_research`` recording every ``run_research`` call."""

    behaviour: Callable[..., Any]
    calls: list[dict[str, Any]] = field(default_factory=list)

    def module(self) -> types.ModuleType:
        module = types.ModuleType("lr_research")
        module.ResearchError = FakeResearchError  # type: ignore[attr-defined]
        module.ResearchOptions = FakeResearchOptions  # type: ignore[attr-defined]
        module.ResearchPorts = FakeResearchPorts  # type: ignore[attr-defined]
        module.run_research = self.run_research  # type: ignore[attr-defined]
        return module

    def run_research(
        self,
        question: str,
        ports: Any,
        options: Any = None,
        on_progress: Callable[[str, int, str], None] | None = None,
    ) -> Any:
        self.calls.append(
            {
                "question": question,
                "ports": ports,
                "options": options,
                "on_progress": on_progress,
            }
        )
        return self.behaviour(on_progress)


class ResearchTaskTests(TestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="task-user", password="secure-password"
        )
        self.research = LegalResearch.objects.create(
            user=self.user,
            question="Indemnisation d'une prostituée après 4,5 mois de "
            "détention préventive ?",
            title="Indemnisation d'une prostituée",
            options={"sources": [], "languages": []},
        )
        self.statutes = MagicMock(name="statutes")
        self.llm = MagicMock(name="llm")
        patches = [
            patch.object(runner, "elasticsearch_client", return_value="es"),
            patch.object(
                runner, "build_statute_port", return_value=self.statutes
            ),
            patch.object(runner, "build_research_llm", return_value=self.llm),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)

    def _run(self, behaviour: Callable[..., Any]) -> FakeEngine:
        engine = FakeEngine(behaviour)
        with patch.dict(sys.modules, {"lr_research": engine.module()}):
            result = run_legal_research.apply(args=[self.research.pk])
        self.assertTrue(result.successful(), result.traceback)
        self.research.refresh_from_db()
        return engine

    def test_success_stores_the_memo_and_title(self) -> None:
        def behaviour(on_progress: Callable[[str, int, str], None]) -> dict:
            on_progress("planning", 5, "Analyse de la question…")
            return MEMO

        engine = self._run(behaviour)

        self.assertEqual(self.research.status, LegalResearch.STATUS_COMPLETED)
        self.assertEqual(self.research.stage, "done")
        self.assertEqual(self.research.progress, 100)
        self.assertEqual(self.research.result, MEMO)
        self.assertEqual(self.research.title, MEMO["title"])
        self.assertEqual(self.research.message, "")
        self.assertEqual(self.research.error, "")

        call = engine.calls[0]
        self.assertEqual(call["question"], self.research.question)
        self.assertIsInstance(call["ports"], FakeResearchPorts)
        self.assertIsInstance(
            call["ports"].case_law, ElasticsearchCaseLawSearch
        )
        self.assertIs(call["ports"].statutes, self.statutes)
        self.assertIs(call["ports"].llm, self.llm)
        options = call["options"]
        self.assertIsNone(options.sources)
        self.assertEqual(options.languages, ("fr", "de", "it"))
        self.assertTrue(options.include_international)
        self.assertEqual(options.parent_context, "")

    def test_progress_is_persisted_while_running(self) -> None:
        seen: list[tuple[str, str, int, str]] = []

        def behaviour(on_progress: Callable[[str, int, str], None]) -> dict:
            on_progress("case_law", 42, "Recherche de jurisprudence…")
            row = LegalResearch.objects.get(pk=self.research.pk)
            seen.append((row.status, row.stage, row.progress, row.message))
            return MEMO

        self._run(behaviour)

        self.assertEqual(
            seen,
            [("running", "case_law", 42, "Recherche de jurisprudence…")],
        )

    def test_engine_error_is_stored_with_its_stage(self) -> None:
        def behaviour(on_progress: Callable[[str, int, str], None]) -> dict:
            on_progress("planning", 10, "…")
            raise FakeResearchError(
                "Aucune décision pertinente trouvée.", stage="case_law"
            )

        self._run(behaviour)

        self.assertEqual(self.research.status, LegalResearch.STATUS_FAILED)
        self.assertEqual(self.research.stage, "case_law")
        self.assertEqual(
            self.research.error, "Aucune décision pertinente trouvée."
        )
        self.assertIsNone(self.research.result)

    def test_unexpected_error_does_not_leak_details(self) -> None:
        def behaviour(on_progress: Callable[[str, int, str], None]) -> dict:
            on_progress("reading", 60, "…")
            raise RuntimeError("password=hunter2")

        self._run(behaviour)

        self.assertEqual(self.research.status, LegalResearch.STATUS_FAILED)
        self.assertEqual(self.research.stage, "reading")
        self.assertEqual(self.research.error, runner.UNEXPECTED_ERROR)
        self.assertNotIn("hunter2", self.research.error)

    def test_known_causes_get_readable_errors(self) -> None:
        cases: list[tuple[BaseException, str]] = [
            (CaseLawUnavailable("refused"), runner.SEARCH_UNAVAILABLE_ERROR),
            (SoftTimeLimitExceeded(), "took longer than"),
        ]
        for error, expected in cases:
            LegalResearch.objects.filter(pk=self.research.pk).update(
                status=LegalResearch.STATUS_PENDING
            )

            def behaviour(_: Any, error: BaseException = error) -> dict:
                raise error

            self._run(behaviour)
            self.assertEqual(self.research.status, "failed")
            self.assertIn(expected, self.research.error)

    def test_configuration_error_is_reported(self) -> None:
        with patch.object(
            runner,
            "build_research_llm",
            side_effect=LLMConfigurationError("OPENAI_API_KEY is empty."),
        ):
            engine = self._run(lambda _: MEMO)

        self.assertEqual(engine.calls, [])
        self.assertEqual(self.research.status, "failed")
        self.assertEqual(self.research.error, "OPENAI_API_KEY is empty.")

    def test_missing_engine_is_reported(self) -> None:
        with patch.dict(sys.modules, {"lr_research": None}):
            run_legal_research.apply(args=[self.research.pk])
        self.research.refresh_from_db()

        self.assertEqual(self.research.status, "failed")
        self.assertEqual(self.research.error, runner.ENGINE_MISSING_ERROR)

    def test_invalid_memo_fails_the_research(self) -> None:
        self._run(lambda _: ["not", "a", "memo"])
        self.assertEqual(self.research.status, "failed")
        self.assertEqual(self.research.error, runner.INVALID_MEMO_ERROR)

    def test_memo_values_are_made_json_safe(self) -> None:
        import datetime

        self._run(lambda _: {**MEMO, "generated": datetime.date(2026, 11, 30)})
        self.assertEqual(self.research.result["generated"], "2026-11-30")

    def test_only_pending_research_runs(self) -> None:
        for status in ("running", "completed", "failed"):
            LegalResearch.objects.filter(pk=self.research.pk).update(
                status=status
            )
            engine = self._run(lambda _: MEMO)
            self.assertEqual(engine.calls, [])
            self.assertEqual(self.research.status, status)

    def test_missing_research_is_ignored(self) -> None:
        self.research.delete()
        engine = FakeEngine(lambda _: MEMO)
        with patch.dict(sys.modules, {"lr_research": engine.module()}):
            result = run_legal_research.apply(args=[self.research.pk])
        self.assertTrue(result.successful())
        self.assertEqual(engine.calls, [])

    def test_deleting_a_running_research_stops_the_engine(self) -> None:
        reached_end: list[bool] = []

        def behaviour(on_progress: Callable[[str, int, str], None]) -> dict:
            LegalResearch.objects.filter(pk=self.research.pk).delete()
            on_progress("reading", 70, "…")
            reached_end.append(True)
            return MEMO

        engine = FakeEngine(behaviour)
        with patch.dict(sys.modules, {"lr_research": engine.module()}):
            result = run_legal_research.apply(args=[self.research.pk])

        self.assertTrue(result.successful())
        self.assertEqual(reached_end, [])
        self.assertFalse(
            LegalResearch.objects.filter(pk=self.research.pk).exists()
        )

    def test_cancellation_wrapped_by_the_engine_is_still_a_stop(self) -> None:
        def behaviour(on_progress: Callable[[str, int, str], None]) -> dict:
            LegalResearch.objects.filter(pk=self.research.pk).delete()
            try:
                on_progress("reading", 70, "…")
            except runner.ResearchCancelled as exc:
                raise FakeResearchError("stopped", stage="reading") from exc
            return MEMO

        engine = FakeEngine(behaviour)
        with patch.dict(sys.modules, {"lr_research": engine.module()}):
            run_legal_research.apply(args=[self.research.pk])
        self.assertFalse(
            LegalResearch.objects.filter(pk=self.research.pk).exists()
        )


class EngineOptionsTests(TestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="options-user", password="secure-password"
        )

    def _research(self, **fields: Any) -> LegalResearch:
        defaults: dict[str, Any] = {
            "user": self.user,
            "question": "Question juridique de test ?",
            "options": {"sources": [], "languages": []},
        }
        defaults.update(fields)
        return LegalResearch.objects.create(**defaults)

    @override_settings(RESEARCH_MAX_DECISIONS=9, RESEARCH_MAX_WORKERS=3)
    def test_defaults(self) -> None:
        options = runner.engine_options(self._research())
        self.assertEqual(
            options,
            {
                "sources": None,
                "languages": ("fr", "de", "it"),
                "include_international": True,
                "max_decisions": 9,
                "max_workers": 3,
                "parent_context": "",
            },
        )

    def test_selected_sources_and_languages(self) -> None:
        options = runner.engine_options(
            self._research(
                options={
                    "sources": ["vd_tc", "bundesgericht", "gone"],
                    "languages": ["fr"],
                }
            )
        )
        self.assertEqual(options["sources"], ("vd_tc", "bundesgericht"))
        self.assertEqual(options["languages"], ("fr",))
        self.assertFalse(options["include_international"])

    def test_international_source_enables_international_case_law(
        self,
    ) -> None:
        intl = MagicMock(level="international")
        with patch.object(
            runner,
            "source_info",
            side_effect=lambda key: intl if key == "echr" else None,
        ):
            options = runner.engine_options(
                self._research(options={"sources": ["echr"], "languages": []})
            )
        self.assertEqual(options["sources"], ("echr",))
        self.assertTrue(options["include_international"])

    def test_follow_up_gets_the_parent_question_and_short_answer(
        self,
    ) -> None:
        parent = self._research(
            question="Indemnisation pour détention provisoire ?",
            status=LegalResearch.STATUS_COMPLETED,
            result=MEMO,
        )
        context = runner.engine_options(self._research(parent=parent))[
            "parent_context"
        ]

        self.assertIn(
            "Previous question: Indemnisation pour détention provisoire ?",
            context,
        )
        self.assertIn("Une indemnité est due, en principe", context)
        self.assertNotIn("[L1]", context)
        self.assertNotIn("S2", context)


class ProgressRecorderTests(TestCase):
    def setUp(self) -> None:
        user = get_user_model().objects.create_user(
            username="progress-user", password="secure-password"
        )
        self.research = LegalResearch.objects.create(
            user=user,
            question="Question juridique de test ?",
            status=LegalResearch.STATUS_RUNNING,
        )
        self.now = 0.0
        self.recorder = runner.ProgressRecorder(
            self.research.pk, interval_s=1.0, clock=lambda: self.now
        )

    def _row(self) -> tuple[str, int, str]:
        self.research.refresh_from_db()
        return (
            self.research.stage,
            self.research.progress,
            self.research.message,
        )

    def test_writes_are_throttled_within_a_stage(self) -> None:
        self.recorder("case_law", 30, "a")
        self.now = 0.5
        self.recorder("case_law", 35, "b")
        self.assertEqual(self._row(), ("case_law", 30, "a"))

        self.now = 1.6
        self.recorder("case_law", 40, "c")
        self.assertEqual(self._row(), ("case_law", 40, "c"))

    def test_stage_change_is_written_immediately(self) -> None:
        self.recorder("case_law", 30, "a")
        self.now = 0.1
        self.recorder("reading", 55, "b")
        self.assertEqual(self._row(), ("reading", 55, "b"))

    def test_progress_never_goes_backwards_and_is_clamped(self) -> None:
        self.recorder("reading", 70, "a")
        self.now = 2
        self.recorder("reading", 60, "b")
        self.assertEqual(self._row()[1], 70)
        self.now = 4
        self.recorder("verifying", 140, "c")
        self.assertEqual(self._row()[1], 100)

    def test_row_that_left_running_cancels_the_job(self) -> None:
        LegalResearch.objects.filter(pk=self.research.pk).update(
            status=LegalResearch.STATUS_FAILED
        )
        with self.assertRaises(runner.ResearchCancelled):
            self.recorder("planning", 1, "")


def test_describe_failure_prefers_the_engine_message() -> None:
    engine = FakeEngine(lambda _: None)
    with patch.dict(sys.modules, {"lr_research": engine.module()}):
        message = runner.describe_failure(
            FakeResearchError("Le modèle n'a pas répondu.", stage="writing")
        )
    assert message == "Le modèle n'a pas répondu."


def test_engine_options_match_the_real_research_options() -> None:
    """Guard for integration: our kwargs are accepted by ``lr_research``."""
    lr_research = pytest.importorskip("lr_research")
    parameters = inspect.signature(lr_research.ResearchOptions).parameters
    for name in (
        "sources",
        "languages",
        "include_international",
        "max_decisions",
        "max_workers",
        "parent_context",
    ):
        assert name in parameters
    ports = inspect.signature(lr_research.ResearchPorts).parameters
    assert {"case_law", "statutes", "llm"} <= set(ports)
    assert (
        "on_progress" in inspect.signature(lr_research.run_research).parameters
    )
