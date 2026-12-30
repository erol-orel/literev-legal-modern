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


def test_each_search_has_its_own_index() -> None:
    """rago's default index is one object for every thread: a job running
    beside another searched the other's chunks."""
    with override_settings(USE_HACTAR_LLM=False, OPENAI_API_KEY="sk-test"):
        first, second = nlp._augmenter(), nlp._augmenter()
    assert first.db is not second.db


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
    def test_a_very_long_or_failing_decision_leaves_the_theme_titled(
        self,
    ) -> None:
        first = Document.objects.filter(
            clusterelement__cluster=self.cluster
        ).first()
        assert first is not None
        first.raw_document_text = "Kündigung " * 200_000
        first.save()
        seen: list[int] = []

        class Augmenter:
            def search(self, query: str, data: list[str]) -> list[str]:
                total = sum(len(chunk) for chunk in data)
                seen.append(total)
                if len(seen) == 1:
                    raise RuntimeError("max_tokens_per_request")
                return list(data)

        llm = ScriptedLLM(json.dumps({"label": "Kündigung", "summary": "S."}))
        with (
            patch.object(nlp, "call_chatgpt", side_effect=llm),
            patch.object(nlp, "_augmenter", return_value=Augmenter()),
        ):
            description = nlp_topic_description(self.cluster)
        self.assertEqual(description.label, "Kündigung")
        # Overlapping chunks of the first PASSAGE_SOURCE_CHARS, not 2M chars.
        self.assertLess(max(seen), 2 * nlp.PASSAGE_SOURCE_CHARS)
        self.assertGreater(len(seen), 1)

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
        DEBUG=False,
        HACTAR_API_KEY="hactar-test",
        HACTAR_BASE_URL="https://hactar.example/",
        RESEARCH_LLM_TIMEOUT_S=99,
        USE_HACTAR_LLM=True,
    )
    def test_hactar_route_sends_ollama_options_and_json_format(self) -> None:
        replies = iter(
            [
                {"message": {"content": "Kündigung Mietvertrag"}},
                {
                    "message": {
                        "content": '{"label": "Bail", "summary": "Résumé."}'
                    },
                    "done_reason": "stop",
                },
            ]
        )
        with (
            patch.object(nlp.requests, "post") as post,
            patch.object(nlp, "_augmenter", return_value=FakeAugmenter()),
        ):
            post.return_value.json.side_effect = lambda: next(replies)
            description = nlp_topic_description(self.cluster)

        self.assertEqual(description, ClusterDescription("Bail", "Résumé."))
        query_call, description_call = post.call_args_list
        self.assertEqual(
            description_call.args[0], "https://hactar.example/ollama/api/chat"
        )
        self.assertEqual(description_call.kwargs["timeout"], 99)
        payload = description_call.kwargs["json"]
        self.assertEqual(payload["model"], nlp.LLM_MODEL)
        self.assertIs(payload["stream"], False)
        self.assertEqual(payload["format"], "json")
        self.assertNotIn("max_tokens", payload)
        options = payload["options"]
        self.assertEqual(options["temperature"], 0.0)
        self.assertEqual(options["num_predict"], nlp.DESCRIPTION_MAX_TOKENS)
        prompt = payload["messages"][0]["content"]
        # The window holds the prompt (~3 characters a token) and the reply.
        self.assertGreaterEqual(
            options["num_ctx"], len(prompt) // 3 + nlp.DESCRIPTION_MAX_TOKENS
        )
        self.assertLessEqual(options["num_ctx"], nlp.HACTAR_MAX_CONTEXT)
        query_payload = query_call.kwargs["json"]
        self.assertNotIn("format", query_payload)
        self.assertEqual(
            query_payload["options"]["num_predict"], nlp.MAX_TOKENS_RESPONSE
        )

    @override_settings(
        DEBUG=False,
        HACTAR_API_KEY="hactar-test",
        RESEARCH_LLM_TIMEOUT_S=600,
        USE_HACTAR_LLM=True,
    )
    def test_a_bounded_description_shares_its_timeout(self) -> None:
        """Asked in a web request, both calls together stay in the budget."""
        with (
            patch.object(nlp.requests, "post") as post,
            patch.object(nlp, "_augmenter", return_value=FakeAugmenter()),
        ):
            post.return_value.json.return_value = {
                "message": {"content": '{"label": "Bail", "summary": "R."}'}
            }
            nlp_topic_description(self.cluster, timeout_s=90.0)

        timeouts = [call.kwargs["timeout"] for call in post.call_args_list]
        self.assertEqual(timeouts, [45.0, 45.0])

    def test_hactar_call_fails_soft(self) -> None:
        with patch.object(nlp.requests, "post") as post:
            post.side_effect = nlp.requests.exceptions.ConnectionError("down")
            self.assertEqual(nlp.call_model("Prompt", "key"), "")

            post.side_effect = None
            post.return_value.json.return_value = {"error": "no model"}
            self.assertEqual(nlp.call_model("Prompt", "key"), "")

            post.reset_mock()
            too_long = "x" * (nlp.HACTAR_MAX_CONTEXT * 4)
            self.assertEqual(nlp.call_model(too_long, "key"), "")
            post.assert_not_called()

    @override_settings(DEBUG=True, OPENAI_API_KEY="", USE_HACTAR_LLM=False)
    def test_dev_mode_without_key_returns_a_dummy_summary(self) -> None:
        with patch.object(nlp, "call_chatgpt") as chatgpt:
            description = nlp_topic_description(self.cluster)

        chatgpt.assert_not_called()
        self.assertEqual(description.label, "")
        self.assertIn("dev mode dummy summary", description.summary)


@override_settings(CHAT_MODEL="gpt-4.1-mini")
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
    assert second.kwargs["max_completion_tokens"] == nlp.MAX_TOKENS_RESPONSE
    assert "max_tokens" not in second.kwargs
    assert second.kwargs["model"] == "gpt-4.1-mini"
    assert second.kwargs["temperature"] == 0


@override_settings(CHAT_MODEL="gpt-6.1-terra", CHAT_REASONING_EFFORT="none")
def test_chatgpt_sends_a_reasoning_model_what_it_accepts() -> None:
    client = MagicMock()
    client.chat.completions.create.return_value.choices = [
        MagicMock(message=MagicMock(content="bail"))
    ]

    with patch.object(nlp, "openai_client", new=client):
        nlp.call_chatgpt("Write a query.")

    kwargs = client.chat.completions.create.call_args.kwargs
    assert kwargs["model"] == "gpt-6.1-terra"
    assert kwargs["reasoning_effort"] == "none"
    assert kwargs["max_completion_tokens"] == nlp.MAX_TOKENS_RESPONSE
    assert "temperature" not in kwargs
    assert "max_tokens" not in kwargs


@override_settings(CHAT_MODEL="gpt-4.1-mini")
def test_chatgpt_with_a_timeout_is_bounded_and_not_retried() -> None:
    """A web request's call waits at most its timeout, with no retry; other
    calls keep the client's defaults."""
    client = MagicMock()
    bounded = client.with_options.return_value
    bounded.chat.completions.create.return_value.choices = [
        MagicMock(message=MagicMock(content="bail"))
    ]

    with patch.object(nlp, "openai_client", new=client):
        assert nlp.call_chatgpt("Write a query.", timeout_s=30.0) == "bail"
        nlp.call_chatgpt("Write a query.")

    client.with_options.assert_called_once_with(timeout=30.0, max_retries=0)
    bounded.chat.completions.create.assert_called_once()
    client.chat.completions.create.assert_called_once()
