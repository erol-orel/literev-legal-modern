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
from django.db import DatabaseError
from django.test import TestCase, TransactionTestCase, override_settings

from literev.libs.research import runner
from literev.libs.research.case_law import (
    CaseLawUnavailable,
    ElasticsearchCaseLawSearch,
)
from literev.libs.research.llm import LLMConfigurationError
from literev.libs.research.runner import STAGES
from literev.libs.research.similar import ElasticsearchSimilarCaseLaw
from literev.libs.sources import SOURCES
from literev.models import LegalResearch
from literev.tasks import run_legal_research
from lr_research.intake import question_with_facts

ALL_SOURCES = tuple(source.key for source in SOURCES)
HAS_INTERNATIONAL = any(source.level == "international" for source in SOURCES)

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
    context_tokens: int = 32768
    after_reading_reads: int = 4
    time_limit_s: float | None = None
    lawyer_reads: tuple[tuple[str, str, str], ...] = ()
    lawyer_excluded: tuple[tuple[str, str], ...] = ()
    known_reads: tuple[tuple[str, str, str], ...] = ()


@dataclass
class FakeResearchPorts:
    case_law: Any
    statutes: Any
    llm: Any
    similar_case_law: Any = None


@dataclass
class FakeEngine:
    """Stand-in for ``lr_research`` recording every ``run_research`` call.

    ``behaviour(on_progress)`` plays the run; a behaviour that also takes
    ``on_snapshot`` receives the partial-results callback too.
    """

    behaviour: Callable[..., Any]
    calls: list[dict[str, Any]] = field(default_factory=list)

    def module(self) -> types.ModuleType:
        module = types.ModuleType("lr_research")
        module.ResearchError = FakeResearchError  # type: ignore[attr-defined]
        module.ResearchOptions = FakeResearchOptions  # type: ignore[attr-defined]
        module.ResearchPorts = FakeResearchPorts  # type: ignore[attr-defined]
        module.run_research = self.run_research  # type: ignore[attr-defined]
        module.question_with_facts = question_with_facts  # type: ignore[attr-defined]
        return module

    def run_research(
        self,
        question: str,
        ports: Any,
        options: Any = None,
        on_progress: Callable[[str, int, str], None] | None = None,
        on_snapshot: Callable[[dict[str, Any]], None] | None = None,
    ) -> Any:
        self.calls.append(
            {
                "question": question,
                "ports": ports,
                "options": options,
                "on_progress": on_progress,
                "on_snapshot": on_snapshot,
            }
        )
        if "on_snapshot" in inspect.signature(self.behaviour).parameters:
            return self.behaviour(on_progress, on_snapshot=on_snapshot)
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
            patch.object(runner, "available_index_names", return_value=None),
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

    @override_settings(USE_HACTAR_LLM=False, RESEARCH_LLM_MAX_CONTEXT=128000)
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
        # The dense leg is off by default.
        self.assertIsNone(call["ports"].similar_case_law)
        options = call["options"]
        self.assertEqual(options.sources, ALL_SOURCES)
        self.assertEqual(options.languages, ("fr", "de", "it"))
        self.assertEqual(options.include_international, HAS_INTERNATIONAL)
        self.assertEqual(options.parent_context, "")
        self.assertEqual(options.context_tokens, 128000)

    def test_a_finished_research_starts_its_themes(self) -> None:
        with patch("literev.libs.research.analysis.start_analysis") as start:
            self._run(lambda on_progress: MEMO)
        start.assert_called_once()
        self.assertEqual(start.call_args.args[1].pk, self.research.pk)

    def test_themes_that_cannot_start_leave_the_memo(self) -> None:
        with patch(
            "literev.libs.research.analysis.start_analysis",
            side_effect=RuntimeError("broker down"),
        ):
            self._run(lambda on_progress: MEMO)
        self.assertEqual(self.research.status, LegalResearch.STATUS_COMPLETED)

    def test_the_engine_reads_the_lawyer_s_answers_after_the_question(
        self,
    ) -> None:
        self.research.facts = [
            {
                "question": "Comment la procédure s'est-elle terminée ?",
                "answer": "Acquittement définitif",
            },
            {"question": "Revenus ?", "answer": ""},
        ]
        self.research.save()

        engine = self._run(lambda on_progress: MEMO)

        self.assertEqual(
            engine.calls[0]["question"],
            self.research.question
            + "\n\nFaits précisés par l'avocat :\n- Comment la procédure "
            "s'est-elle terminée ? — Acquittement définitif",
        )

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

    def test_partial_results_are_shown_while_running_then_cleared(
        self,
    ) -> None:
        seen: list[Any] = []
        preview = {"language": "fr", "issues": [{"id": "I1", "question": "?"}]}

        def behaviour(
            on_progress: Callable[[str, int, str], None],
            on_snapshot: Callable[[dict[str, Any]], None],
        ) -> dict:
            on_snapshot(preview)
            on_progress("statutes", 15, "Recherche des dispositions…")
            seen.append(LegalResearch.objects.get(pk=self.research.pk).preview)
            return MEMO

        self._run(behaviour)

        self.assertEqual(seen, [preview])
        self.assertEqual(self.research.status, LegalResearch.STATUS_COMPLETED)
        self.assertIsNone(self.research.preview)

    def test_partial_results_are_cleared_when_the_research_fails(
        self,
    ) -> None:
        def behaviour(
            on_progress: Callable[[str, int, str], None],
            on_snapshot: Callable[[dict[str, Any]], None],
        ) -> dict:
            on_snapshot({"language": "fr", "title": "\x00Titre"})
            raise FakeResearchError("Le modèle n'a pas répondu.", "writing")

        self._run(behaviour)

        self.assertEqual(self.research.status, LegalResearch.STATUS_FAILED)
        self.assertIsNone(self.research.preview)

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

    @override_settings(
        RESEARCH_DENSE_ENABLED=True,
        RESEARCH_DENSE_K=30,
        RESEARCH_DENSE_NUM_CANDIDATES=120,
        USE_HACTAR_LLM=False,
    )
    def test_the_dense_leg_gets_its_port_when_enabled(self) -> None:
        engine = self._run(lambda _: MEMO)

        similar = engine.calls[0]["ports"].similar_case_law
        self.assertIsInstance(similar, ElasticsearchSimilarCaseLaw)
        self.assertEqual(self.research.status, LegalResearch.STATUS_COMPLETED)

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

    def test_memo_is_cleaned_before_it_is_stored(self) -> None:
        memo = {
            **MEMO,
            "title": "Titre\x00 propre",
            "case_law": [
                {
                    "quote": "texte\x00 avec NUL\x0cet saut de page",
                    "amounts": [{"amount": float("nan")}],
                    "score": float("inf"),
                    "note": "surrogate \ud800 seule",
                }
            ],
        }

        self._run(lambda _: memo)

        self.assertEqual(self.research.status, "completed")
        decision = self.research.result["case_law"][0]
        self.assertEqual(decision["quote"], "texte avec NUL et saut de page")
        self.assertIsNone(decision["amounts"][0]["amount"])
        self.assertIsNone(decision["score"])
        self.assertEqual(decision["note"], "surrogate  seule")
        self.assertEqual(self.research.title, "Titre propre")

    def test_search_warnings_are_added_to_the_memo(self) -> None:
        # Written in the memo's language (audit C9: a French memo carried
        # the port's English sentence).
        port = MagicMock()
        port.warnings_in.return_value = [
            "La recherche n'a pas pu porter sur les tribunaux cantonaux."
        ]
        memo = {**MEMO, "verification": {"warnings": ["Dropped S9"]}}
        with patch.object(
            runner, "ElasticsearchCaseLawSearch", return_value=port
        ):
            self._run(lambda _: memo)

        port.warnings_in.assert_called_once_with("fr")
        self.assertEqual(
            self.research.result["verification"]["warnings"],
            [
                "Dropped S9",
                "La recherche n'a pas pu porter sur les tribunaux cantonaux.",
            ],
        )

    def test_unknown_stages_are_never_stored(self) -> None:
        seen: list[str] = []

        def behaviour(on_progress: Callable[[str, int, str], None]) -> dict:
            on_progress("case_law", 35, "…")
            on_progress("fetching-decisions", 40, "…")
            seen.append(LegalResearch.objects.get(pk=self.research.pk).stage)
            raise FakeResearchError("échec", stage="post-processing")

        self._run(behaviour)

        self.assertEqual(seen, ["case_law"])
        self.assertEqual(self.research.stage, "case_law")
        self.assertIn(self.research.stage, STAGES)

    @override_settings(RESEARCH_TIME_LIMIT_S=60)
    def test_job_past_its_deadline_fails_itself(self) -> None:
        """The threads pool ignores Celery's time limits: the job's own
        deadline, checked at every progress report, ends it."""
        reached_end: list[bool] = []

        def behaviour(on_progress: Any) -> dict:
            on_progress("reading", 60, "…")
            start = on_progress._clock()
            on_progress._clock = lambda: start + 61
            on_progress("reading", 65, "…")
            reached_end.append(True)
            return MEMO

        self._run(behaviour)

        self.assertEqual(reached_end, [])
        self.assertEqual(self.research.status, LegalResearch.STATUS_FAILED)
        self.assertEqual(self.research.stage, "reading")
        self.assertIn("took longer than 1 minute and", self.research.error)

    def test_known_cause_wins_over_the_engine_message(self) -> None:
        def behaviour(_: Any) -> dict:
            try:
                raise CaseLawUnavailable("ConnectionError(10.0.0.5:9200)")
            except CaseLawUnavailable as exc:
                raise FakeResearchError(
                    f"Search failed: {exc}", stage="case_law"
                ) from exc

        self._run(behaviour)

        self.assertEqual(self.research.error, runner.SEARCH_UNAVAILABLE_ERROR)
        self.assertNotIn("10.0.0.5", self.research.error)


class StoreFailureTests(TransactionTestCase):
    """A memo the database rejects ends ``failed``, not stuck ``running``.

    A transaction test: in autocommit mode (as in the worker) the failed
    INSERT does not poison the connection used to record the failure.
    """

    def test_rejected_memo_marks_the_research_failed(self) -> None:
        user = get_user_model().objects.create_user(
            username="store-user", password="secure-password"
        )
        research = LegalResearch.objects.create(
            user=user, question="Question juridique de test ?"
        )
        engine = FakeEngine(
            lambda on_progress: (
                on_progress("verifying", 96, "…")
                or {**MEMO, "quote": "NUL \x00 inside"}
            )
        )
        with (
            patch.dict(sys.modules, {"lr_research": engine.module()}),
            patch.object(runner, "elasticsearch_client"),
            patch.object(runner, "build_statute_port"),
            patch.object(runner, "build_research_llm"),
            patch.object(runner, "clean_json", side_effect=lambda memo: memo),
        ):
            result = run_legal_research.apply(args=[research.pk])

        self.assertTrue(result.successful(), result.traceback)
        research.refresh_from_db()
        self.assertEqual(research.status, LegalResearch.STATUS_FAILED)
        self.assertEqual(research.stage, "verifying")
        self.assertEqual(research.error, runner.STORE_ERROR)
        self.assertIsNone(research.result)


class EngineOptionsTests(TestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="options-user", password="secure-password"
        )
        # Elasticsearch availability unknown: every source counts (fail-open).
        patcher = patch.object(
            runner, "available_index_names", return_value=None
        )
        self.available = patcher.start()
        self.addCleanup(patcher.stop)

    def _research(self, **fields: Any) -> LegalResearch:
        defaults: dict[str, Any] = {
            "user": self.user,
            "question": "Question juridique de test ?",
            "options": {"sources": [], "languages": []},
        }
        defaults.update(fields)
        return LegalResearch.objects.create(**defaults)

    @override_settings(
        RESEARCH_MAX_DECISIONS=9,
        RESEARCH_MAX_WORKERS=3,
        USE_HACTAR_LLM=False,
        RESEARCH_LLM_MAX_CONTEXT=128000,
        RESEARCH_AFTER_READING_READS=2,
        RESEARCH_TIME_LIMIT_S=1200,
    )
    def test_defaults(self) -> None:
        options = runner.engine_options(self._research())
        self.assertEqual(
            options,
            {
                "sources": ALL_SOURCES,
                "languages": ("fr", "de", "it"),
                "include_international": HAS_INTERNATIONAL,
                "max_decisions": 9,
                "max_workers": 3,
                "parent_context": "",
                "context_tokens": 128000,
                "after_reading_reads": 2,
                "time_limit_s": 1200.0,
                "lawyer_reads": (),
                "lawyer_excluded": (),
                "known_reads": (),
            },
        )

    def test_the_lawyer_s_selection_reaches_the_engine(self) -> None:
        research = self._research()
        research.options = {
            "sources": [],
            "languages": [],
            "read": [
                {"source": "atf", "record_key": "K1", "citation": "ATF 1"}
            ],
            "exclude": [{"source": "atf", "record_key": "K2", "citation": ""}],
        }
        options = runner.engine_options(research)
        self.assertEqual(options["lawyer_reads"], (("atf", "K1", "ATF 1"),))
        self.assertEqual(options["lawyer_excluded"], (("atf", "K2"),))

    @override_settings(RESEARCH_AFTER_READING_READS=0)
    def test_the_search_after_reading_can_be_turned_off(self) -> None:
        options = runner.engine_options(self._research())
        self.assertEqual(options["after_reading_reads"], 0)

    @override_settings(
        USE_HACTAR_LLM=True,
        RESEARCH_HACTAR_MAX_CONTEXT=65536,
        RESEARCH_LLM_MAX_CONTEXT=128000,
    )
    def test_hactar_route_uses_the_hactar_context(self) -> None:
        options = runner.engine_options(self._research())
        self.assertEqual(options["context_tokens"], 65536)

    @override_settings(USE_HACTAR_LLM=False, RESEARCH_LLM_MAX_CONTEXT=1000000)
    def test_openai_route_uses_the_configured_context(self) -> None:
        options = runner.engine_options(self._research())
        self.assertEqual(options["context_tokens"], 1000000)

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

    def test_only_deployed_sources_are_searched(self) -> None:
        """Registered sources without an index are not searched, so the
        memo does not list dozens of them as "searched without results"
        (found end to end: 69 of 100 registered sources had no index)."""
        self.available.return_value = {"atf", "vd_tc-20261201", "vd_tc"}

        options = runner.engine_options(self._research())
        chosen = runner.engine_options(
            self._research(
                options={"sources": ["vd_tc", "ge_tapi"], "languages": []}
            )
        )
        undeployed = runner.engine_options(
            self._research(options={"sources": ["ge_tapi"], "languages": []})
        )

        self.assertEqual(options["sources"], ("atf", "vd_tc"))
        self.assertEqual(chosen["sources"], ("vd_tc",))
        self.assertEqual(undeployed["sources"], ("atf", "vd_tc"))

    def test_no_deployed_source_falls_back_to_the_registry(self) -> None:
        self.available.return_value = set()

        options = runner.engine_options(self._research())

        self.assertEqual(options["sources"], ALL_SOURCES)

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

    def test_every_citation_form_and_link_is_stripped(self) -> None:
        text = runner.strip_citations(
            "Indemnité due [S1-S3], voir [S2, consid. 3] et [L4 al. 2]. "
            "Voir [l'arrêt](https://example.ch/x) et [S4](#S4). Fin."
        )
        self.assertEqual(text, "Indemnité due, voir et. Voir l'arrêt et. Fin.")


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
        self.scheduled: list[tuple[float, Callable[[], None], MagicMock]] = []
        self.recorder = runner.ProgressRecorder(
            self.research.pk,
            interval_s=1.0,
            clock=lambda: self.now,
            schedule=self._schedule,
        )

    def _schedule(
        self, delay_s: float, action: Callable[[], None]
    ) -> MagicMock:
        timer = MagicMock()
        self.scheduled.append((delay_s, action, timer))
        return timer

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

    def test_unknown_stage_keeps_the_last_valid_one(self) -> None:
        self.recorder("reading", 60, "a")
        self.now = 2
        self.recorder("bogus-stage", 65, "b")
        self.assertEqual(self._row(), ("reading", 65, "b"))

    def test_control_characters_never_reach_the_row(self) -> None:
        self.recorder("reading", 60, "Lecture\x00 de\x07 S1")
        self.assertEqual(self._row()[2], "Lecture de S1")

    def test_deadline_is_checked_on_every_report(self) -> None:
        recorder = runner.ProgressRecorder(
            self.research.pk, deadline_s=10, clock=lambda: self.now
        )
        recorder("planning", 1, "")
        self.now = 9.5
        recorder("planning", 2, "")
        self.now = 10.5
        with self.assertRaises(runner.ResearchTimedOut):
            recorder("planning", 3, "")
        # The report that came too late was not stored.
        self.assertEqual(self._row()[1], 2)

    def test_no_deadline_by_default(self) -> None:
        self.now = 10**9
        self.recorder("planning", 1, "")
        self.assertEqual(self._row()[1], 1)

    def test_row_that_left_running_cancels_the_job(self) -> None:
        LegalResearch.objects.filter(pk=self.research.pk).update(
            status=LegalResearch.STATUS_FAILED
        )
        with self.assertRaises(runner.ResearchCancelled):
            self.recorder("planning", 1, "")

    def _preview(self) -> Any:
        self.research.refresh_from_db()
        return self.research.preview

    def test_snapshot_is_stored_cleaned(self) -> None:
        self.recorder.snapshot({"title": "Ti\x00tre", "score": float("nan")})
        self.assertEqual(self._preview(), {"title": "Titre", "score": None})

    def test_throttled_snapshot_goes_out_with_the_next_write(self) -> None:
        self.recorder("reading", 55, "a")
        self.now = 0.2
        self.recorder.snapshot({"decisions": [1]})
        self.assertIsNone(self._preview())
        self.now = 0.4
        self.recorder.snapshot({"decisions": [1, 2]})
        self.assertIsNone(self._preview())
        # A stage change always writes, with the latest snapshot.
        self.now = 0.5
        self.recorder("writing", 80, "b")
        self.assertEqual(self._preview(), {"decisions": [1, 2]})
        self.assertEqual(self._row()[0], "writing")

    def test_throttled_snapshot_is_written_when_the_interval_ends(
        self,
    ) -> None:
        self.recorder("reading", 55, "a")
        self.now = 0.2
        self.recorder.snapshot({"decisions": [1]})
        self.now = 0.4
        self.recorder.snapshot({"decisions": [1, 2]})
        # One delayed write, due when the interval since the last one ends.
        [(delay, flush, _)] = self.scheduled
        self.assertAlmostEqual(delay, 0.8)
        self.assertIsNone(self._preview())
        self.now = 1.0
        flush()
        self.assertEqual(self._preview(), {"decisions": [1, 2]})
        # Nothing left to write: a second run of the timer is a no-op.
        self.now = 3.0
        flush()
        self.assertEqual(self._row(), ("reading", 55, "a"))

    def test_close_calls_off_the_delayed_write(self) -> None:
        self.recorder("reading", 55, "a")
        self.now = 0.2
        self.recorder.snapshot({"decisions": [1]})
        [(_, flush, timer)] = self.scheduled
        self.recorder.close()
        timer.cancel.assert_called_once()
        flush()
        self.assertIsNone(self._preview())

    def test_delayed_write_to_a_row_that_left_running_is_dropped(
        self,
    ) -> None:
        self.recorder("reading", 55, "a")
        self.now = 0.2
        self.recorder.snapshot({"decisions": [1]})
        [(_, flush, _)] = self.scheduled
        LegalResearch.objects.filter(pk=self.research.pk).update(
            status=LegalResearch.STATUS_COMPLETED
        )
        self.now = 1.0
        flush()
        self.assertIsNone(self._preview())

    def test_a_failed_preview_write_does_not_stop_the_research(self) -> None:
        update = runner.ProgressRecorder._update

        def preview_fails(
            recorder: runner.ProgressRecorder, fields: dict[str, Any]
        ) -> None:
            if "preview" in fields:
                raise DatabaseError("value too long")
            update(recorder, fields)

        with (
            patch.object(runner.ProgressRecorder, "_update", preview_fails),
            self.assertLogs(runner.logger, "WARNING"),
        ):
            self.recorder("reading", 55, "a")
            self.now = 0.5
            self.recorder("reading", 58, "b")
            self.now = 2.0
            # Written without the preview: the progress held back goes out.
            self.recorder.snapshot({"decisions": [1]})
        self.assertIsNone(self._preview())
        self.assertEqual(self._row(), ("reading", 58, "b"))

    def test_snapshot_after_the_interval_is_written_at_once(self) -> None:
        self.recorder("reading", 55, "a")
        self.now = 1.5
        self.recorder.snapshot({"decisions": [1]})
        self.assertEqual(self._preview(), {"decisions": [1]})

    def test_snapshot_never_reaches_a_row_that_left_running(self) -> None:
        LegalResearch.objects.filter(pk=self.research.pk).update(
            status=LegalResearch.STATUS_COMPLETED
        )
        with self.assertRaises(runner.ResearchCancelled):
            self.recorder.snapshot({"decisions": [1]})
        self.assertIsNone(self._preview())

    def test_snapshot_checks_the_deadline(self) -> None:
        recorder = runner.ProgressRecorder(
            self.research.pk, deadline_s=10, clock=lambda: self.now
        )
        self.now = 11
        with self.assertRaises(runner.ResearchTimedOut):
            recorder.snapshot({"decisions": [1]})
        self.assertIsNone(self._preview())


def test_add_search_warnings_creates_the_verification_block() -> None:
    memo = {"title": "T"}
    result = runner.add_search_warnings(memo, ["W1", "W1", "W2"])
    assert result["verification"] == {"warnings": ["W1", "W2"]}
    assert "verification" not in memo
    assert runner.add_search_warnings(memo, []) is memo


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
        "context_tokens",
        "after_reading_reads",
        "time_limit_s",
    ):
        assert name in parameters
    ports = inspect.signature(lr_research.ResearchPorts).parameters
    assert {"case_law", "statutes", "llm"} <= set(ports)
    run_parameters = inspect.signature(lr_research.run_research).parameters
    assert {"on_progress", "on_snapshot"} <= set(run_parameters)
