"""Cluster labels where the cluster keywords used to be the only title."""

from __future__ import annotations

import io

from unittest.mock import patch

import pandas as pd

from django.contrib.auth.models import User
from django.test import TestCase

from literev.libs import select_functions, table_choice
from literev.models import (
    Cluster,
    ClusterElement,
    Document,
    Project,
    TableChoice,
)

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

    def _export(self, user: User) -> pd.DataFrame:
        with patch.object(select_functions, "CLUSTERING_MIN_DOCUMENTS", 1):
            text = select_functions.create_final_file(self.project, user)
        return pd.read_csv(
            io.StringIO(text), index_col=0, keep_default_na=False
        )

    def test_csv_export_has_the_label_and_unclustered_rows(self) -> None:
        user = User.objects.create_user("exporter", password="pw")
        unclustered = Document.objects.create(
            project=self.project,
            raw_document_text="The applicant complained under Article 5.",
            language="en",
        )
        for document in (self.clustered, unclustered):
            TableChoice.objects.create(
                project=self.project,
                user=user,
                document=document,
                is_check=True,
            )

        frame = self._export(user)

        self.assertEqual(list(frame["topic_label"]), [LABEL, ""])
        self.assertEqual(list(frame["topic"]), [TEN_KEYWORDS, ""])
        self.assertEqual(list(frame["number_cluster"]), ["1", ""])
        # The label is appended last: the older columns keep their positions.
        self.assertEqual(
            list(frame.columns[:3]),
            ["number_cluster", "topic", "decision_type"],
        )
        self.assertEqual(frame.columns[-1], "topic_label")

    def test_csv_export_holds_only_the_users_own_selection(self) -> None:
        owner = User.objects.create_user("owner", password="pw")
        viewer = User.objects.create_user("viewer", password="pw")
        other = Document.objects.create(
            project=self.project,
            raw_document_text="Autre décision.",
            decision_type="ACJC/2/2024",
        )
        TableChoice.objects.create(
            project=self.project,
            user=owner,
            document=self.clustered,
            is_check=True,
        )
        TableChoice.objects.create(
            project=self.project, user=viewer, document=other, is_check=True
        )

        self.assertEqual(
            list(self._export(owner)["decision_type"]), ["ACJC/1/2024"]
        )
        self.assertEqual(
            list(self._export(viewer)["decision_type"]), ["ACJC/2/2024"]
        )

    def test_csv_export_opens_with_its_accents_in_excel(self) -> None:
        user = User.objects.create_user("excel", password="pw")
        TableChoice.objects.create(
            project=self.project,
            user=user,
            document=self.clustered,
            is_check=True,
        )
        response = select_functions.download_finalcsv(self.project, user)
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        self.assertTrue(response.content.startswith(b"\xef\xbb\xbf"))
