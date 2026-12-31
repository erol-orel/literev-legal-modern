from pathlib import Path

from django.test import TestCase, override_settings

from literev.libs.data_files import (
    get_es_scores,
    load_hdbscan_prob,
)
from literev.models import (
    Project,
)

DATA_PATH = Path(__file__).parent / "sample_test"


@override_settings(ARTICLE_DATA=DATA_PATH)
class DataFilesTest(TestCase):
    def setUp(self) -> None:
        self.project = Project.objects.create(
            id=30,
            name="test project",
            query="europe and paris not (trainer or pitbull)",
        )

    def test_load_hdbscan_prob(self):
        """Loads hdbscan prob scores"""
        scores = load_hdbscan_prob(self.project)

        self.assertTrue(isinstance(scores, list))

    def test_get_es_scores(self):
        """Tests load elasticsearch scores"""
        scores = get_es_scores(self.project)

        # check the most scored and the least scored

        highest_score = scores[1459]
        lowest_score = scores[1450]

        self.assertTrue(highest_score > lowest_score)
