import json

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import joblib

from django.conf import settings
from django.test import TestCase, override_settings

from literev.libs import nlp
from literev.libs.nlp import (
    documents_language,
    get_top_documents_from_cluster,
    nlp_topic_description,
    project_courts,
)
from literev.models import (
    Cluster,
    ClusterElement,
    Document,
    Project,
)
from lr_clustering import ClusterDescription

DATA_PATH = Path(__file__).parent / "sample_test"

GERMAN_TEXT = (
    "Der Mieter focht die Kündigung des Mietvertrags an. Das Obergericht "
    "hielt die Kündigung für missbräuchlich, weil der Vermieter keinen "
    "schutzwürdigen Grund nachweisen konnte."
)
FRENCH_TEXT = (
    "Le locataire a contesté la résiliation du bail. La Chambre a jugé le "
    "congé abusif, faute pour le bailleur d'établir un motif légitime."
)


class FakeAugmenter:
    """Stands in for the embedding search: returns the chunks unchanged."""

    def search(self, query: str, data: list[str]) -> list[str]:
        return list(data)


class ScriptedLLM:
    """Answers the query call with a query and the description call with JSON."""

    def __init__(self, description_reply: str) -> None:
        self.description_reply = description_reply
        self.prompts: list[tuple[str, bool]] = []

    def __call__(self, prompt: str, *args: Any, **kwargs: Any) -> str:
        json_reply = bool(kwargs.get("json_reply"))
        self.prompts.append((prompt, json_reply))
        if json_reply:
            return self.description_reply
        return "Kündigung Mietvertrag missbräuchlich"

    def description_prompt(self) -> str:
        return next(prompt for prompt, as_json in self.prompts if as_json)


@override_settings(ARTICLE_DATA=DATA_PATH)
class NLPTest(TestCase):
    def setUp(self) -> None:
        self.project = Project.objects.create(
            id=30,
            name="test project",
            query="europe and paris not (trainer or pitbull)",
            selected_indices=["bundesgericht", "chambre_penale", "zz_unknown"],
        )
        self.cluster = Cluster.objects.create(
            project=self.project,
            topic="kündigung, mietvertrag, mieter",
        )
        list_id_docs = joblib.load(
            settings.ARTICLE_DATA
            / f"id_list_project_{self.cluster.project.id}.pkl"
        )
        for id_doc in list_id_docs:
            document = Document.objects.create(
                id=id_doc,
                project=self.project,
                raw_document_text=f"raw text {id_doc}",
                language="de",
            )
            ClusterElement.objects.create(
                pos_x=0.0,
                pos_y=0.0,
                document=document,
                cluster=self.cluster,
            )

    def test_get_top_docs_from_cluster(self):
        """Test get top docs from cluster"""
        sorted_documents = get_top_documents_from_cluster(self.cluster)
        top_document = sorted_documents[0]
        self.assertEqual(top_document.raw_document_text, "raw text 1496")

        top_10th_document = sorted_documents[-1]
        self.assertEqual(top_10th_document.raw_document_text, "raw text 1459")

        self.assertEqual(len(sorted_documents), 10)

    def test_project_courts_names_every_source(self) -> None:
        self.assertEqual(
            project_courts(self.project),
            [
                "Tribunal fédéral (Bundesgericht) (Swiss federal court)",
                "Chambre Penale (canton of GE)",
                "zz_unknown",
            ],
        )

    def test_documents_language_detects_text_without_feed_language(
        self,
    ) -> None:
        french = Document(raw_document_text=FRENCH_TEXT, language="")
        german = Document(raw_document_text=GERMAN_TEXT, language=None)
        italian = Document(raw_document_text=FRENCH_TEXT, language="it")

        self.assertEqual(documents_language([french, french, german]), "fr")
        self.assertEqual(documents_language([german, italian]), "de")
        self.assertEqual(documents_language([italian]), "it")
        self.assertEqual(documents_language([Document()]), "fr")

    @override_settings(
        DEBUG=False, OPENAI_API_KEY="sk-test", USE_HACTAR_LLM=False
    )
    def test_description_is_written_in_the_documents_language(self) -> None:
        llm = ScriptedLLM(
            json.dumps(
                {
                    "label": "Missbräuchliche Kündigung der Miete",
                    "summary": "Die Entscheide betreffen Kündigungen.",
                },
                ensure_ascii=False,
            )
        )
        with (
            patch.object(nlp, "call_chatgpt", side_effect=llm) as chatgpt,
            patch.object(nlp, "_augmenter", return_value=FakeAugmenter()),
        ):
            description = nlp_topic_description(self.cluster)

        self.assertEqual(
            description,
            ClusterDescription(
                label="Missbräuchliche Kündigung der Miete",
                summary="Die Entscheide betreffen Kündigungen.",
            ),
        )
        # One query call, then one description call in JSON mode.
        self.assertEqual(chatgpt.call_count, 2)
        query_prompt = llm.prompts[0][0]
        self.assertIn("search query in German", query_prompt)
        self.assertNotIn("Geneva", query_prompt)

        prompt = llm.description_prompt()
        self.assertIn("Write in German:", prompt)
        self.assertIn(
            "Tribunal fédéral (Bundesgericht) (Swiss federal court)", prompt
        )
        self.assertIn("Chambre Penale (canton of GE)", prompt)
        self.assertIn("kündigung, mietvertrag, mieter", prompt)
        self.assertIn("document 1: raw text 1496", prompt)
        self.assertNotIn("Geneva", prompt)
        self.assertNotIn("French", prompt)
        self.assertEqual(
            chatgpt.call_args.kwargs["max_tokens"],
            nlp.DESCRIPTION_MAX_TOKENS,
        )

    @override_settings(
        DEBUG=False, OPENAI_API_KEY="sk-test", USE_HACTAR_LLM=False
    )
    def test_plain_text_reply_is_kept_as_the_summary(self) -> None:
        llm = ScriptedLLM("Les décisions portent sur le bail.")
        with (
            patch.object(nlp, "call_chatgpt", side_effect=llm),
            patch.object(nlp, "_augmenter", return_value=FakeAugmenter()),
        ):
            description = nlp_topic_description(self.cluster)

        self.assertEqual(
            description,
            ClusterDescription(summary="Les décisions portent sur le bail."),
        )

    @override_settings(
        DEBUG=False, HACTAR_API_KEY="hactar-test", USE_HACTAR_LLM=True
    )
    def test_hactar_route_sends_the_token_cap_at_the_top_level(self) -> None:
        reply = {
            "choices": [
                {
                    "message": {
                        "content": '{"label": "Bail", "summary": "Résumé."}'
                    }
                }
            ]
        }
        with (
            patch.object(nlp.requests, "post") as post,
            patch.object(nlp, "_augmenter", return_value=FakeAugmenter()),
        ):
            post.return_value.json.return_value = reply
            description = nlp_topic_description(self.cluster)

        self.assertEqual(description, ClusterDescription("Bail", "Résumé."))
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["max_tokens"], nlp.DESCRIPTION_MAX_TOKENS)
        self.assertEqual(payload["temperature"], 0.0)
        self.assertEqual(set(payload["messages"][0]), {"role", "content"})
        self.assertEqual(
            post.call_args.kwargs["timeout"], nlp.HACTAR_TIMEOUT_S
        )

    @override_settings(DEBUG=True, OPENAI_API_KEY="", USE_HACTAR_LLM=False)
    def test_dev_mode_without_key_returns_a_dummy_summary(self) -> None:
        with patch.object(nlp, "call_chatgpt") as chatgpt:
            description = nlp_topic_description(self.cluster)

        chatgpt.assert_not_called()
        self.assertEqual(description.label, "")
        self.assertIn("dev mode dummy summary", description.summary)


def test_chatgpt_json_mode_is_requested_only_for_the_description() -> None:
    client = MagicMock()
    client.chat.completions.create.return_value.choices = [
        MagicMock(message=MagicMock(content='{"label": "Bail"}'))
    ]

    with patch.object(nlp, "openai_client", new=client):
        reply = nlp.call_chatgpt("Reply in JSON.", json_reply=True)
        nlp.call_chatgpt("Write a query.")

    first, second = client.chat.completions.create.call_args_list
    assert reply == '{"label": "Bail"}'
    assert first.kwargs["response_format"] == {"type": "json_object"}
    assert "response_format" not in second.kwargs
    assert second.kwargs["max_tokens"] == nlp.MAX_TOKENS_RESPONSE
