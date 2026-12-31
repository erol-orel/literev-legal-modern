from __future__ import annotations

from django.contrib.auth import get_user_model
from django.urls import reverse
from rest_framework import status
from rest_framework.test import APITestCase

from literev.libs.document_content import highlight_passages
from literev.models import Document, Project, ProjectDocumentRAG, ProjectRAG


class DocumentContentApiTests(APITestCase):
    def setUp(self) -> None:
        self.user = get_user_model().objects.create_user(
            username="doc-user",
            email="doc-user@example.com",
            password="secure-password",
        )
        self.client.force_authenticate(user=self.user)

        self.project = Project.objects.create(
            user=self.user,
            name="Doc Project",
            query='"housing"',
            range_begin_date="2020-01-01",
            range_end_date="2020-12-31",
            total_documents=1,
            selected_indices=["chambre_administrative"],
            step="plotting",
            step_number=0,
            is_finish=True,
        )
        self.document = Document.objects.create(
            project=self.project,
            decision_type="Decision",
            procedure_type="Appeal",
            raw_document_text="This is a sentence. Another sentence.",
            document_html_text="<p>HTML document</p>",
            decision_date="2020-01-01",
        )
        self.project_rag = ProjectRAG.objects.create(
            project=self.project,
            query="What is the ruling?",
            status="completed",
        )
        self.document_rag = ProjectDocumentRAG.objects.create(
            project_rag=self.project_rag,
            document=self.document,
            citation="This is a sentence.",
            citation_context={
                "Mineure-Faits": ["This is a sentence."],
                "Mineure-Subsommation": [],
            },
            answer="Answer",
        )

    def test_document_content_endpoint_returns_payload(self) -> None:
        response = self.client.get(
            reverse("api-document-content", args=[self.document.id])
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payload = response.json()
        self.assertEqual(payload["document"]["id"], self.document.id)
        self.assertEqual(
            payload["content"]["html_text"], "<p>HTML document</p>"
        )
        self.assertEqual(
            payload["content"]["raw_text"],
            "This is a sentence. Another sentence.",
        )

    def test_highlighted_document_endpoint_returns_payload(self) -> None:
        response = self.client.get(
            reverse(
                "api-document-content-highlighted",
                args=[self.document_rag.id],
            )
        )

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        payload = response.json()
        self.assertEqual(payload["document"]["id"], self.document.id)
        self.assertEqual(
            payload["content"]["highlighted_text"],
            "<mark>This is a sentence.</mark> Another sentence.",
        )

    def test_highlighting_marks_the_generic_pipeline_citation(self) -> None:
        """The generic pipeline keeps its retrieved chunks in
        ``citation_context`` and the cited passage in ``citation``."""
        self.document_rag.citation_context = ["A whole retrieved chunk."]
        self.document_rag.citation = "Another sentence."
        self.document_rag.save()

        response = self.client.get(
            reverse(
                "api-document-content-highlighted",
                args=[self.document_rag.id],
            )
        )

        self.assertEqual(
            response.json()["content"]["highlighted_text"],
            "This is a sentence. <mark>Another sentence.</mark>",
        )

    def test_highlighting_marks_sentences_of_a_long_section_chunk(
        self,
    ) -> None:
        """A decision answered from its own text keeps chunks of many
        sentences; each of their sentences is matched on its own."""
        self.document_rag.citation_context = {
            "Majeure": [],
            "Mineure-Faits": [],
            "Mineure-Subsommation": [
                "Another sentence. "
                + " ".join(
                    f"Unrelated filler number {n} about other matters."
                    for n in range(12)
                )
            ],
        }
        self.document_rag.citation = ""
        self.document_rag.save()

        response = self.client.get(
            reverse(
                "api-document-content-highlighted",
                args=[self.document_rag.id],
            )
        )

        self.assertEqual(
            response.json()["content"]["highlighted_text"],
            "This is a sentence. <mark>Another sentence.</mark>",
        )


def test_highlighting_escapes_the_text_and_keeps_its_line_breaks() -> None:
    html = highlight_passages(
        "Art. 1 <b>LPA</b> applies.\n\nThe appeal is admitted.",
        ["The appeal is admitted."],
    )

    assert html == (
        "Art. 1 &lt;b&gt;LPA&lt;/b&gt; applies.\n\n"
        "<mark>The appeal is admitted.</mark>"
    )


def test_a_quoted_passage_is_marked_alone_and_whole() -> None:
    """Only where it stands word for word, across line breaks and
    abbreviations, not the sentences that resemble it."""
    text = (
        "Le délai de art. 271 al. 1 CO\nest de 30 jours. Le délai de "
        "art. 273 al. 1 CO est de 30 jours."
    )
    assert highlight_passages(
        text,
        [
            "Le délai de art. 271 al. 1 CO est de 30 jours.",
            "est de 30 jours. Le délai",
            "",
        ],
    ) == (
        "<mark>Le délai de art. 271 al. 1 CO\nest de 30 jours.</mark>"
        "<mark> Le délai</mark> de art. 273 al. 1 CO est de 30 jours."
    )
