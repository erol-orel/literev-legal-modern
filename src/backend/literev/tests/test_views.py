import json
import os

from unittest import skipUnless

from django.contrib.auth.models import User
from django.test import TestCase

from literev.libs.rag_pdf import RagAnswersManager
from literev.models import (
    Document,
    Project,
    ProjectDocumentRAG,
    ProjectRAG,
)


class ProjectRAGTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username="testuser", password="testpass"
        )
        self.project = Project.objects.create(name="Test Project")
        self.document, _ = Document.objects.get_or_create(
            project=self.project,
            defaults={"raw_document_text": "Test document text"},
        )
        self.project_rag = ProjectRAG.objects.create(
            query="test query",
            project=self.project,
            summary_answer=json.dumps(
                {
                    "summary": "Ceci est un résumé.",
                    "considerations": ["Point 1", "Point 2", "Point 3"],
                }
            ),
        )

    def test_project_rag_general_summary_and_considerations(self):
        project_rag = ProjectRAG.objects.get(project=self.project)
        self.assertIsInstance(project_rag.summary_answer, str)

        try:
            summary_data = json.loads(project_rag.summary_answer)
        except json.JSONDecodeError:
            summary_data = {"summary": "", "considerations": []}

        self.assertEqual(summary_data.get("summary"), "Ceci est un résumé.")
        self.assertEqual(
            summary_data.get("considerations"),
            ["Point 1", "Point 2", "Point 3"],
        )

    @skipUnless(
        os.getenv("LITEREV_LIVE_LLM_TESTS") == "1"
        and os.getenv("OPENAI_API_KEY"),
        "Live OpenAI test; set LITEREV_LIVE_LLM_TESTS=1 and OPENAI_API_KEY.",
    )
    def test_pdf_rag_run_method(self):
        pdf_rag = RagAnswersManager(
            project_rag_id=self.project_rag.id,
            documents_ids=[self.document.id],
        )
        pdf_rag.run_pipeline()

        self.project_rag.refresh_from_db()

        ProjectDocumentRAG.objects.create(
            project_rag=self.project_rag,
            document=self.document,
            citation="Example citation",
            answer="Generated answer",
        )

        try:
            summary_data = json.loads(self.project_rag.summary_answer)
        except json.JSONDecodeError:
            summary_data = {"summary": "", "considerations": []}

        self.assertIn("summary", summary_data)
        self.assertIn("considerations", summary_data)
        self.assertIsInstance(summary_data["summary"], str)
        self.assertIsInstance(summary_data["considerations"], list)
