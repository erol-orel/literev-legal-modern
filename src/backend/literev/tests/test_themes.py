"""A dossier's themes: semantic map, cached vectors, titles, fallbacks."""

from __future__ import annotations

import tempfile

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import numpy as np

from django.core.cache import cache
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext

from literev.libs import themes
from literev.models import Cluster, ClusterElement, Document, Project
from literev.task_clustering import back_building_themes
from lr_clustering import ClusterDescription

EMBED = "literev.libs.themes.embed_texts"
DESCRIBE = "literev.libs.nlp.nlp_topic_description"
LOCMEM = {
    "default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}
}


def _fake_vectors(texts: list[str], engine: str) -> list[list[float]]:
    """Two topics, whatever the language: tenancy or detention."""
    rng = np.random.default_rng(len(texts))
    vectors = []
    for text in texts:
        topic = 0 if "bail" in text or "Miete" in text else 1
        base = np.zeros(16)
        base[topic] = 5.0
        vectors.append(list(base + rng.normal(size=16) * 0.1))
    return vectors


@override_settings(CACHES=LOCMEM)
class BuildThemesTests(TestCase):
    def setUp(self) -> None:
        cache.clear()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.project = Project.objects.create(name="dossier")
        texts = [
            ("fr", "Résiliation du bail et congé du locataire"),
            ("de", "Kündigung der Miete durch den Vermieter"),
            ("fr", "Indemnité pour détention injustifiée"),
            ("de", "Entschädigung für ungerechtfertigte Haft"),
        ]
        for n in range(24):
            language, text = texts[n % 4]
            Document.objects.create(
                project=self.project,
                chamber="atf",
                record_key=f"k{n}",
                raw_document_text=f"{text} {n}",
                language=language,
            )

    def _build(self) -> int:
        with (
            override_settings(ARTICLE_DATA=Path(self.tmp.name)),
            patch(
                DESCRIBE,
                return_value=ClusterDescription(
                    label="Titre", summary="Résumé"
                ),
            ),
        ):
            return themes.build_themes(self.project)

    def test_themes_group_by_meaning_across_languages(self) -> None:
        with patch(EMBED, side_effect=_fake_vectors):
            count = self._build()
        self.assertGreaterEqual(count, 2)
        for cluster in Cluster.objects.filter(project=self.project):
            texts = ClusterElement.objects.filter(cluster=cluster).values_list(
                "document__raw_document_text", "document__language"
            )
            topics = {"bail" in text or "Miete" in text for text, _ in texts}
            self.assertEqual(len(topics), 1)
            self.assertEqual(cluster.label, "Titre")
            self.assertTrue(cluster.topic)
        self.assertEqual(
            sorted(Cluster.objects.values_list("order", flat=True)),
            list(range(1, count + 1)),
        )
        points = themes.theme_map(self.project)
        self.assertEqual(len(points), 24)
        self.assertEqual(points[0]["source"], "atf")

    def test_each_title_is_asked_beside_the_other_themes(self) -> None:
        with (
            override_settings(ARTICLE_DATA=Path(self.tmp.name)),
            patch(EMBED, side_effect=_fake_vectors),
            patch(
                DESCRIBE, return_value=ClusterDescription(label="T")
            ) as describe,
        ):
            count = themes.build_themes(self.project)
        topics = dict(
            Cluster.objects.filter(project=self.project).values_list(
                "pk", "topic"
            )
        )
        self.assertEqual(describe.call_count, count)
        for call in describe.call_args_list:
            cluster = call.args[0]
            others = call.kwargs["other_themes"]
            self.assertNotIn(topics[cluster.pk], others)
            self.assertEqual(len(others), count - 1)

    def test_neighbours_share_the_meaning_across_languages(self) -> None:
        with patch(EMBED, side_effect=_fake_vectors):
            self._build()
            tenancy = Document.objects.get(record_key="k0")
            found = themes.neighbours(self.project, tenancy.pk, count=5)
        assert found is not None
        self.assertEqual(len(found), 5)
        self.assertNotIn(tenancy.pk, [n["document_id"] for n in found])
        texts = Document.objects.in_bulk([n["document_id"] for n in found])
        languages = set()
        for neighbour in found:
            document = texts[neighbour["document_id"]]
            text = document.raw_document_text or ""
            self.assertTrue("bail" in text or "Miete" in text)
            languages.add(document.language)
        self.assertEqual(languages, {"fr", "de"})
        similarities = [n["similarity"] for n in found]
        self.assertEqual(similarities, sorted(similarities, reverse=True))

    def test_neighbours_fall_back_to_the_map(self) -> None:
        with patch(EMBED, side_effect=_fake_vectors):
            self._build()
        cache.clear()
        document = Document.objects.get(record_key="k2")
        with patch(EMBED, side_effect=RuntimeError("down")):
            found = themes.neighbours(self.project, document.pk, count=3)
        assert found is not None
        self.assertEqual(len(found), 3)

    def test_neighbours_read_no_text_and_embed_no_whole_project(
        self,
    ) -> None:
        with patch(EMBED, side_effect=_fake_vectors):
            self._build()
        document = Document.objects.get(record_key="k2")
        # Vectors cached: one query, no text loaded, nothing embedded.
        with (
            patch(EMBED) as embed,
            CaptureQueriesContext(connection) as queries,
        ):
            found = themes.neighbours(self.project, document.pk, count=3)
        assert found is not None
        embed.assert_not_called()
        self.assertEqual(len(queries), 1)
        self.assertNotIn("raw_document_text", queries[0]["sql"])
        # Cache gone: the request does not embed all 24 decisions, the map
        # serves.
        cache.clear()
        with patch(EMBED) as embed:
            found = themes.neighbours(self.project, document.pk, count=3)
        embed.assert_not_called()
        assert found is not None
        self.assertEqual(len(found), 3)

    def test_a_decision_off_the_map_has_no_neighbours(self) -> None:
        with patch(EMBED, side_effect=_fake_vectors):
            self._build()
        self.assertIsNone(themes.neighbours(self.project, 10**9))

    def test_geneva_decisions_are_named_by_their_source(self) -> None:
        # A chamber's decisions hold the court's collection.
        Document.objects.filter(record_key__in=["k0", "k1"]).update(
            chamber="acjc"
        )
        Document.objects.filter(record_key="k2").update(chamber="unknown")
        with patch(EMBED, side_effect=_fake_vectors):
            self._build()
            sources = {
                point["record_key"]: point["source"]
                for point in themes.theme_map(self.project)
            }
            document = Document.objects.get(record_key="k0")
            near = themes.neighbours(self.project, document.pk, count=30)
        self.assertEqual(
            [sources[key] for key in ("k0", "k1", "k2", "k3")],
            ["chambre_civile", "chambre_civile", "unknown", "atf"],
        )
        assert near is not None
        self.assertIn(
            ("chambre_civile", "k1"),
            {(n["source"], n["record_key"]) for n in near},
        )
        port = MagicMock()
        port.return_value.similar.return_value = [
            [
                SimpleNamespace(
                    source="chambre_civile",
                    record_key=key,
                    citation=key,
                    court="",
                    title="",
                    decision_date="",
                    score=1.0,
                )
                for key in ("k0", "k1", "elsewhere")
            ]
        ]
        with (
            patch.object(themes, "ElasticsearchSimilarCaseLaw", port),
            patch.object(themes, "elasticsearch_client"),
        ):
            found = themes.outside_neighbours(self.project, document.pk)
        assert found is not None
        self.assertEqual([n["record_key"] for n in found], ["elsewhere"])

    def test_the_map_reads_no_text(self) -> None:
        with patch(EMBED, side_effect=_fake_vectors):
            self._build()
        with CaptureQueriesContext(connection) as queries:
            self.assertEqual(len(themes.theme_map(self.project)), 24)
        self.assertEqual(len(queries), 1)
        self.assertNotIn("raw_document_text", queries[0]["sql"])

    def test_outside_neighbours_leave_the_dossier_out(self) -> None:
        with patch(EMBED, side_effect=_fake_vectors):
            self._build()
        document = Document.objects.get(record_key="k0")
        inside = Document.objects.get(record_key="k1")

        def hit(source: str, key: str, score: float) -> SimpleNamespace:
            return SimpleNamespace(
                source=source,
                record_key=key,
                citation=f"C {key}",
                court="Cour",
                title="Titre",
                decision_date="2021-02-03",
                score=score,
            )

        port = MagicMock()
        port.return_value.similar.return_value = [
            [
                hit(inside.chamber or "", "k1", 0.9),
                hit("atf", "ATF_1", 0.8),
                hit("chambre_civile", "ACJC_2", 0.7),
            ]
        ]
        with (
            patch.object(themes, "ElasticsearchSimilarCaseLaw", port),
            patch.object(themes, "elasticsearch_client"),
        ):
            found = themes.outside_neighbours(self.project, document.pk)
        assert found is not None
        self.assertEqual(
            [(n["source"], n["record_key"]) for n in found],
            [("atf", "ATF_1"), ("chambre_civile", "ACJC_2")],
        )
        self.assertEqual(found[0]["year"], 2021)
        # The cached vector is the query: nothing new is embedded.
        embed = port.call_args.kwargs["embed"]
        self.assertEqual(len(embed(["x"])[0]), 16)
        self.assertIsNone(themes.outside_neighbours(self.project, 10**9))

    def test_keywords_leave_function_words_out(self) -> None:
        texts = [
            "pour dans être consid indemnité détention injustifiée",
            "pour dans nicht eine Haftentschädigung Genugtuung",
            "pour dans that with frais défense avocat",
        ]
        keywords = themes.theme_keywords(texts, np.array([0, 1, 2]), 3)
        joined = ", ".join(keywords)
        for word in (
            "pour",
            "dans",
            "être",
            "nicht",
            "eine",
            "that",
            "consid",
        ):
            self.assertNotIn(word, joined.split(", "))
        self.assertIn("indemnité", keywords[0])
        self.assertIn("haftentschädigung", keywords[1])

    def test_vectors_are_cached_per_decision(self) -> None:
        with patch(EMBED, side_effect=_fake_vectors) as embed:
            self._build()
            self._build()
        self.assertEqual(embed.call_count, 1)

    def test_a_failed_engine_falls_back_to_tf_idf(self) -> None:
        with patch(EMBED, side_effect=RuntimeError("down")):
            count = self._build()
        self.assertGreaterEqual(count, 1)
        self.assertEqual(
            ClusterElement.objects.filter(
                cluster__project=self.project
            ).count(),
            24,
        )

    def test_a_failed_title_keeps_the_theme(self) -> None:
        with (
            override_settings(ARTICLE_DATA=Path(self.tmp.name)),
            patch(EMBED, side_effect=_fake_vectors),
            patch(DESCRIBE, side_effect=RuntimeError("no model")),
        ):
            themes.build_themes(self.project)
        self.assertEqual(
            set(Cluster.objects.values_list("label", flat=True)), {""}
        )

    def test_the_task_marks_the_project_finished(self) -> None:
        with (
            override_settings(ARTICLE_DATA=Path(self.tmp.name)),
            patch(EMBED, side_effect=_fake_vectors),
            patch(DESCRIBE, return_value=ClusterDescription()),
        ):
            back_building_themes.apply(args=(self.project.pk,))
        self.project.refresh_from_db()
        self.assertTrue(self.project.is_finish)
        self.assertFalse(self.project.is_running)
        self.assertEqual(self.project.step, "")


def test_colours_are_stable_and_unclassified_is_grey() -> None:
    topics, palette = themes.get_color_map(
        ["a", themes.UNCLASSIFIED_PAPERS_TOPIC, "b"]
    )
    assert topics == ["a", "b", themes.UNCLASSIFIED_PAPERS_TOPIC]
    assert palette[-1] == themes.UNCLASSIFIED_PAPERS_COLOR
    assert themes.get_color_map(["a", "b"])[1] == palette[:2]
