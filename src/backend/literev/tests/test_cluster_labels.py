"""Cluster labels where the cluster keywords used to be the only title."""

from __future__ import annotations

import tempfile

from pathlib import Path
from unittest.mock import patch

import pandas as pd

from django.test import TestCase, override_settings

from literev import task_clustering
from literev.libs import select_functions, table_choice
from literev.models import (
    Cluster,
    ClusterElement,
    Document,
    Project,
    TableChoice,
)
from literev.task_plotting import plot_clusters
from lr_clustering import ClusterDescription

TOPIC = (
    "bail, congé, locataire, bailleur, résiliation, loyer, abusif, motif, "
    "prolongation, délai, logement"
)
TEN_KEYWORDS = ", ".join(TOPIC.split(", ")[:10])
LABEL = "Tenancy termination by the landlord"


class ClusterLabelDisplayTests(TestCase):
    def setUp(self) -> None:
        self.project = Project.objects.create(
            name="labels",
            query="bail and congé",
            selected_indices=["chambre_civile"],
            step="",
            is_finish=True,
        )
        self.cluster = Cluster.objects.create(
            project=self.project, order=1, topic=TOPIC, label=LABEL
        )
        self.clustered = Document.objects.create(
            project=self.project,
            raw_document_text="Le bailleur a résilié le bail.",
            decision_type="ACJC/1/2024",
        )
        ClusterElement.objects.create(
            cluster=self.cluster, document=self.clustered, pos_x=0, pos_y=0
        )

    def _render_rows(self) -> list[dict]:
        choice = TableChoice.objects.create(
            project=self.project, document=self.clustered
        )
        topic_scores = {
            self.clustered.id: {
                "topic": f"Topic 1 : {TOPIC}",
                "hdbscan_score": 87.5,
            }
        }
        with (
            patch.object(table_choice, "get_es_scores", return_value={}),
            patch.object(table_choice, "load_hdbscan_prob", return_value=[1]),
            patch.object(
                table_choice,
                "get_topic_and_hdbscan_score",
                return_value=topic_scores,
            ),
        ):
            rows, has_topics, _ = table_choice.render_table_choice(
                self.project, [choice]
            )
        self.assertTrue(has_topics)
        return rows

    def test_table_selection_badge_shows_the_label(self) -> None:
        row = self._render_rows()[0]

        self.assertEqual(row["topic"], f"Topic 1 : {LABEL}")
        self.assertEqual(row["topic_keywords"], TEN_KEYWORDS)
        self.assertTrue(row["color"])

    def test_table_selection_badge_falls_back_to_keywords(self) -> None:
        Cluster.objects.filter(pk=self.cluster.pk).update(label="")

        row = self._render_rows()[0]

        self.assertEqual(row["topic"], f"Topic 1 : {TEN_KEYWORDS}")
        # Already on the badge: not repeated as secondary text.
        self.assertEqual(row["topic_keywords"], "")

    def test_csv_export_has_the_label_and_unclustered_rows(self) -> None:
        unclustered = Document.objects.create(
            project=self.project,
            raw_document_text="The applicant complained under Article 5.",
            language="en",
        )
        for document in (self.clustered, unclustered):
            TableChoice.objects.create(
                project=self.project, document=document, is_check=True
            )

        with (
            tempfile.TemporaryDirectory() as tmp,
            override_settings(ARTICLE_DATA=Path(tmp)),
            patch.object(select_functions, "CLUSTERING_MIN_DOCUMENTS", 1),
        ):
            frame = pd.read_csv(
                select_functions.create_final_file(self.project),
                index_col=0,
                keep_default_na=False,
            )

        self.assertEqual(list(frame["topic_label"]), [LABEL, ""])
        self.assertEqual(list(frame["topic"]), [TEN_KEYWORDS, ""])
        self.assertEqual(list(frame["number_cluster"]), ["1", ""])
        # The label is appended last: the older columns keep their positions.
        self.assertEqual(
            list(frame.columns[:3]),
            ["number_cluster", "topic", "decision_type"],
        )
        self.assertEqual(frame.columns[-1], "topic_label")

    def test_cluster_map_hover_shows_label_and_keywords(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            plot_clusters(
                self.project,
                folder / "plot.html",
                folder / "div.html",
                folder / "script.html",
            )
            script = (folder / "script.html").read_text()

        self.assertIn("@topic_label", script)
        self.assertIn(LABEL, script)
        self.assertIn("Keywords:", script)


class DescribeClusterTests(TestCase):
    def test_failed_description_does_not_stop_clustering(self) -> None:
        project = Project.objects.create(name="p")
        cluster = Cluster.objects.create(project=project, topic="a, b")

        with patch.object(
            task_clustering,
            "nlp_topic_description",
            side_effect=RuntimeError("embeddings unavailable"),
        ):
            description = task_clustering._describe_cluster(cluster)

        self.assertEqual(description, ClusterDescription())

    def test_description_is_returned(self) -> None:
        project = Project.objects.create(name="p")
        cluster = Cluster.objects.create(project=project, topic="a, b")
        expected = ClusterDescription(label="Bail", summary="Résumé.")

        with patch.object(
            task_clustering, "nlp_topic_description", return_value=expected
        ):
            self.assertEqual(
                task_clustering._describe_cluster(cluster), expected
            )
