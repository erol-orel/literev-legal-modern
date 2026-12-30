"""Tests of the OpenAI chat requests of the app (``libs.openai_chat``).

Network-free. The helper is checked against the facts table of
``openai_chat`` for every model family; then each OpenAI chat call of the
app gets a fake client that captures its request, which must take its model
from the settings and be a request that model accepts, for reasoning models
(gpt-6.x) and for gpt-4.1-mini alike. The research port and the
natural-language -> boolean conversion have their own tests
(``test_research_llm``, ``api/test_search_api``); the conversion's wire body
through litellm is checked here.
"""

from __future__ import annotations

import asyncio
import json
import os
import subprocess  # nosec B404
import sys
import uuid

from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import litellm
import pytest

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.test import override_settings

from literev.libs import extract_minor_major as minor_major
from literev.libs import (
    nlp,
    openai_chat,
    rag_classes,
    rag_pdf,
    scoring,
    search,
    section_rag,
)
from literev.libs.openai_chat import (
    MAX_COMPLETION_TOKENS,
    REASONING_HEADROOM_TOKENS,
    chat_model_request,
    chat_request_options,
    check_reasoning_effort,
    reasoning_headroom_tokens,
)
from literev.libs.rag_classes import OpenAIChatGen
from literev.management.commands import count_tokens, faithfulness_metrics
from literev.management.commands.utils import classify_mineur_majeur

TEMPERATURE_PREFIXES = ("gpt-4", "gpt-3.5", "chatgpt-4o")
EFFORTS = ("", "none", "low", "medium", "high", "xhigh", "max")
# The models of the facts table in ``openai_chat``.
MODELS = (
    "gpt-4.1-mini",
    "gpt-5.4-mini",
    "gpt-5.5",
    "gpt-6-luna",
    "gpt-6.1-terra",
    "gpt-6.2-sol",
    "gpt-6.2-astra",
)
# Models the call sites are checked with: two reasoning models (one that
# accepts reasoning_effort "none", one that does not) and gpt-4.1-mini.
CALL_SITE_MODELS = ("gpt-6.2-sol", "gpt-6.1-terra", "gpt-4.1-mini")


def request_problems(model: str, request: dict[str, Any]) -> list[str]:
    """What ``model`` would reject in ``request``: the facts table, as data.

    Independent of ``openai_chat``, so the helper is checked against the
    API's behaviour rather than against itself.
    """
    problems = []
    if "max_tokens" in request and model != "gpt-4.1-mini":
        problems.append("max_tokens")
    if "temperature" in request and model not in {
        "gpt-4.1-mini",
        "gpt-5.4-mini",
    }:
        problems.append("temperature")
    effort = request.get("reasoning_effort")
    if effort is not None:
        if model == "gpt-4.1-mini":
            problems.append("reasoning_effort")
        elif effort not in EFFORTS[1:]:
            problems.append(f"reasoning_effort {effort!r}")
        elif effort == "none" and model.startswith("gpt-6.2"):
            problems.append("reasoning_effort none")
    return problems


def _completion(content: str) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content),
                finish_reason="stop",
            )
        ]
    )


class FakeChatClient:
    """An OpenAI client whose chat calls are captured, not sent."""

    def __init__(self, *replies: str) -> None:
        self.requests: list[dict[str, Any]] = []
        self.init_kwargs: dict[str, Any] = {}
        self._replies = list(replies) or ["{}"]
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def __call__(self, **kwargs: Any) -> FakeChatClient:
        """Stand in for the ``OpenAI`` class: remember how it was built."""
        self.init_kwargs = kwargs
        return self

    def _create(self, **kwargs: Any) -> SimpleNamespace:
        self.requests.append(kwargs)
        reply = (
            self._replies.pop(0)
            if len(self._replies) > 1
            else self._replies[0]
        )
        return _completion(reply)


def _visible(max_completion_tokens: int, model: str, effort: str) -> int:
    """The visible output cap inside ``max_completion_tokens``."""
    return max_completion_tokens - reasoning_headroom_tokens(
        model,
        reasoning_effort=effort,
        temperature_prefixes=TEMPERATURE_PREFIXES,
    )


class TestChatRequestOptions:
    @pytest.mark.parametrize("model", MODELS)
    def test_every_combination_is_a_request_the_model_accepts(
        self, model: str
    ) -> None:
        for effort in EFFORTS:
            for temperature in (None, 0.0):
                for max_tokens in (None, 500):
                    options = chat_request_options(
                        model,
                        max_tokens=max_tokens,
                        temperature=temperature,
                        reasoning_effort=effort,
                        temperature_prefixes=TEMPERATURE_PREFIXES,
                    )
                    assert request_problems(model, options) == [], (
                        effort,
                        temperature,
                        max_tokens,
                    )
                    assert "max_tokens" not in options
                    assert ("max_completion_tokens" in options) == bool(
                        max_tokens
                    )

    def test_gpt_4_1_mini_gets_temperature_and_its_cap(self) -> None:
        for effort in EFFORTS:
            assert chat_request_options(
                "gpt-4.1-mini",
                max_tokens=500,
                temperature=0.0,
                reasoning_effort=effort,
                temperature_prefixes=TEMPERATURE_PREFIXES,
            ) == {"temperature": 0.0, "max_completion_tokens": 500}

    @pytest.mark.parametrize(
        "model", ["gpt-5.4-mini", "gpt-5.5", "gpt-6-luna", "gpt-6.1-terra"]
    )
    def test_models_that_accept_none_get_none_and_no_headroom(
        self, model: str
    ) -> None:
        assert chat_request_options(
            model,
            max_tokens=500,
            temperature=0.0,
            reasoning_effort="none",
            temperature_prefixes=TEMPERATURE_PREFIXES,
        ) == {"reasoning_effort": "none", "max_completion_tokens": 500}

    @pytest.mark.parametrize("model", ["gpt-6.2-sol", "gpt-6.2-astra"])
    def test_none_is_left_out_for_models_that_reject_it(
        self, model: str
    ) -> None:
        assert chat_request_options(
            model,
            max_tokens=500,
            reasoning_effort="none",
            temperature_prefixes=TEMPERATURE_PREFIXES,
        ) == {
            "max_completion_tokens": 500 + REASONING_HEADROOM_TOKENS["medium"]
        }

    def test_effort_sets_the_reasoning_headroom(self) -> None:
        for effort, headroom in REASONING_HEADROOM_TOKENS.items():
            assert chat_request_options(
                "gpt-6.2-sol",
                max_tokens=1000,
                reasoning_effort=effort,
                temperature_prefixes=TEMPERATURE_PREFIXES,
            ) == {
                "reasoning_effort": effort,
                "max_completion_tokens": 1000 + headroom,
            }

    def test_headroom_stays_within_the_output_limit(self) -> None:
        options = chat_request_options(
            "gpt-6.2-sol",
            max_tokens=120_000,
            reasoning_effort="max",
            temperature_prefixes=TEMPERATURE_PREFIXES,
        )
        assert options["max_completion_tokens"] == MAX_COMPLETION_TOKENS

    def test_unknown_models_are_treated_as_reasoning_models(self) -> None:
        for model in ("gpt-7-nova", "o3-mini", "openai/gpt-6.2-sol"):
            options = chat_request_options(
                model,
                max_tokens=100,
                temperature=0.0,
                reasoning_effort="low",
                temperature_prefixes=TEMPERATURE_PREFIXES,
            )
            assert options == {
                "reasoning_effort": "low",
                "max_completion_tokens": 100
                + REASONING_HEADROOM_TOKENS["low"],
            }
        # "none" is sent only where it was checked against the API.
        assert "reasoning_effort" not in chat_request_options(
            "gpt-7-nova",
            reasoning_effort="none",
            temperature_prefixes=TEMPERATURE_PREFIXES,
        )

    def test_a_provider_prefix_and_case_are_ignored(self) -> None:
        assert chat_request_options(
            "openai/GPT-4.1-mini",
            temperature=0.0,
            temperature_prefixes=TEMPERATURE_PREFIXES,
        ) == {"temperature": 0.0}

    def test_no_temperature_and_no_cap_send_nothing(self) -> None:
        assert (
            chat_request_options(
                "gpt-4.1-mini", temperature_prefixes=TEMPERATURE_PREFIXES
            )
            == {}
        )
        assert (
            chat_request_options(
                "gpt-6.2-sol",
                reasoning_effort="",
                temperature_prefixes=TEMPERATURE_PREFIXES,
            )
            == {}
        )

    @override_settings(
        CHAT_REASONING_EFFORT="high",
        OPENAI_TEMPERATURE_MODEL_PREFIXES=["gpt-6.1"],
    )
    def test_effort_and_prefixes_default_to_the_settings(self) -> None:
        assert chat_request_options("gpt-6.2-sol", max_tokens=10) == {
            "reasoning_effort": "high",
            "max_completion_tokens": 10 + REASONING_HEADROOM_TOKENS["high"],
        }
        assert chat_request_options(
            "gpt-6.1-terra", max_tokens=10, temperature=0.2
        ) == {"temperature": 0.2, "max_completion_tokens": 10}
        assert chat_request_options("gpt-4.1-mini", temperature=0.2) == {
            "reasoning_effort": "high"
        }

    @override_settings(CHAT_MODEL="gpt-6.2-astra", CHAT_REASONING_EFFORT="low")
    def test_chat_model_request_names_chat_model(self) -> None:
        assert chat_model_request(max_tokens=100, temperature=0) == {
            "model": "gpt-6.2-astra",
            "reasoning_effort": "low",
            "max_completion_tokens": 100 + REASONING_HEADROOM_TOKENS["low"],
        }

    def test_unknown_efforts_are_refused(self) -> None:
        assert check_reasoning_effort(" High ") == "high"
        assert check_reasoning_effort("") == ""
        for value in ("minimal", "turbo"):
            with pytest.raises(ValueError, match="Unknown reasoning effort"):
                check_reasoning_effort(value)
            with pytest.raises(ValueError):
                chat_request_options("gpt-6.2-sol", reasoning_effort=value)


class TestSettings:
    @pytest.mark.parametrize(
        "name", ["CHAT_REASONING_EFFORT", "RESEARCH_LLM_REASONING_EFFORT"]
    )
    def test_an_unknown_effort_stops_the_app(self, name: str) -> None:
        with override_settings(**{name: "turbo"}):
            with pytest.raises(ImproperlyConfigured, match=name):
                openai_chat.check_settings()

    @override_settings(
        CHAT_REASONING_EFFORT="none", RESEARCH_LLM_REASONING_EFFORT=""
    )
    def test_known_efforts_pass(self) -> None:
        openai_chat.check_settings()

    def test_empty_variables_get_the_defaults(self) -> None:
        """``.env`` rendered from ``.env.tpl`` leaves unset variables empty."""
        env = {
            **os.environ,
            "CHAT_MODEL": "",
            "CHAT_REASONING_EFFORT": " ",
            "OPENAI_TEMPERATURE_MODEL_PREFIXES": "",
            "RESEARCH_LLM_MODEL": "",
            "RESEARCH_LLM_REASONING_EFFORT": "",
        }
        code = (
            "import json, config.settings.base as s; print(json.dumps(["
            "s.CHAT_MODEL, s.CHAT_REASONING_EFFORT,"
            " s.OPENAI_TEMPERATURE_MODEL_PREFIXES, s.RESEARCH_LLM_MODEL,"
            " s.RESEARCH_LLM_REASONING_EFFORT]))"
        )
        result = subprocess.run(  # nosec B603
            [sys.executable, "-c", code],
            cwd=Path(settings.BASE_DIR),
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
            check=True,
        )
        assert json.loads(result.stdout.strip().splitlines()[-1]) == [
            "gpt-6.1-terra",
            "low",
            ["gpt-4", "gpt-3.5", "chatgpt-4o"],
            "gpt-6.1-terra",
            "",
        ]


@pytest.fixture(params=CALL_SITE_MODELS)
def chat_model(request: pytest.FixtureRequest) -> Any:
    """``CHAT_MODEL`` set to each checked model, effort "none"."""
    with override_settings(
        CHAT_MODEL=request.param,
        CHAT_REASONING_EFFORT="none",
        OPENAI_TEMPERATURE_MODEL_PREFIXES=list(TEMPERATURE_PREFIXES),
        OPENAI_API_KEY="sk-test",
        USE_HACTAR_LLM=False,
    ):
        yield request.param


class TestCallSites:
    """Each OpenAI chat call: model from the settings, a valid request."""

    def test_cluster_description_and_search_query(
        self, chat_model: str
    ) -> None:
        client = FakeChatClient('{"label": "Bail"}')
        with patch.object(nlp, "openai_client", new=client):
            nlp.call_chatgpt("Reply in JSON.", json_reply=True)
            nlp.call_chatgpt("Write a query.", max_tokens=250)

        for request in client.requests:
            assert request["model"] == chat_model
            assert request_problems(chat_model, request) == []
        assert (
            _visible(
                client.requests[1]["max_completion_tokens"], chat_model, "none"
            )
            == 250
        )

    def test_section_answer(self, chat_model: str) -> None:
        client = FakeChatClient('{"answer": "a"}')
        with patch.object(section_rag, "openai_client", new=client):
            reply = section_rag.llm_answer(
                "Question ?", {"Mineure-Faits": ["Le bail a été résilié."]}
            )

        assert reply == '{"answer": "a"}'
        (request,) = client.requests
        assert request["model"] == chat_model
        assert request["response_format"] == {"type": "json_object"}
        assert request_problems(chat_model, request) == []

    def test_table_summary(self, chat_model: str) -> None:
        client = FakeChatClient('{"summary": "s"}')
        generator = object.__new__(rag_pdf.CustomRagAnswersGenerator)
        with patch.object(rag_pdf, "openai_client", new=client):
            reply = generator.create_table_summary(
                "Question ?", {1: "réponse"}, {1: "majeure"}
            )

        assert reply == '{"summary": "s"}'
        (request,) = client.requests
        assert request["model"] == chat_model
        assert request["response_format"] == {"type": "json_object"}
        assert request_problems(chat_model, request) == []

    def test_rag_generator_structured_output(self, chat_model: str) -> None:
        client = FakeChatClient('{"answer": "Oui.", "highlight": "Extrait."}')
        with patch.object(rag_classes, "OpenAI", new=client):
            generator = rag_pdf.get_rag_generator(
                prompt_template="Q: {query}\n{context}",
                structured_output=rag_pdf.RAGAnswer,
            )
            answer = generator.generate("Question ?", ["Contexte."])

        assert isinstance(generator, OpenAIChatGen)
        assert client.init_kwargs == {"api_key": "sk-test"}
        assert answer == rag_pdf.RAGAnswer(answer="Oui.", highlight="Extrait.")
        (request,) = client.requests
        assert request["model"] == chat_model
        assert request["response_format"] == {"type": "json_object"}
        assert request_problems(chat_model, request) == []
        assert (
            _visible(request["max_completion_tokens"], chat_model, "none")
            == 2048
        )
        system, user = request["messages"]
        assert system["role"] == "system"
        assert '"highlight"' in system["content"]
        assert user == {"role": "user", "content": "Q: Question ?\nContexte."}

    def test_document_answer(self, chat_model: str) -> None:
        client = FakeChatClient('{"answer": "Oui.", "highlight": "Extrait."}')

        class FakeRago:
            def __init__(self, **parts: Any) -> None:
                self.generation = parts["generation"]
                self.logs: dict[str, Any] = {}

            def prompt(self, query: str) -> Any:
                return self.generation.generate(query, ["Contexte."])

        with (
            patch.object(rag_classes, "OpenAI", new=client),
            patch.object(rag_pdf, "OpenAIAug", new=MagicMock()) as search,
            patch.object(rag_pdf, "Rago", new=FakeRago),
        ):
            reader = rag_pdf.OpenAIAnswerClient("sk-test")
            answer = reader.get_answer(
                "Question ?", ["Le bail a été résilié."]
            )
            client.requests.clear()
            reader.get_answer("Autre question ?", ["Le bail a été résilié."])

        # Decisions are read in parallel: each search has its own index.
        first, second = (call.kwargs["db"] for call in search.call_args_list)
        assert first is not second
        assert answer["answer"] == "Oui."
        (request,) = client.requests
        assert request["model"] == chat_model
        assert request_problems(chat_model, request) == []
        assert (
            _visible(request["max_completion_tokens"], chat_model, "none")
            == 16384
        )

    def test_minor_major_classification(
        self, chat_model: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        client = FakeChatClient('{"majeure": [], "mineure": []}')
        monkeypatch.setattr(minor_major, "_openai_client", client)

        minor_major.openai_llm_call("sys", "user")

        (request,) = client.requests
        assert request["model"] == chat_model
        assert request["response_format"] == {"type": "json_object"}
        assert request_problems(chat_model, request) == []

    def test_decision_segmentation_command(
        self, chat_model: str, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        client = FakeChatClient("Majeure: ...", '{"Majeure": []}')
        monkeypatch.setattr(classify_mineur_majeur, "_openai_client", client)

        result = classify_mineur_majeur.classify_decision("Texte.")

        assert result == {"Majeure": []}
        assert len(client.requests) == 2
        for request in client.requests:
            assert request["model"] == chat_model
            assert request_problems(chat_model, request) == []
        assert client.requests[1]["response_format"] == {"type": "json_object"}

    def test_faithfulness_judge(self, chat_model: str) -> None:
        client = FakeChatClient('{"statements": []}')
        with patch.object(scoring, "OpenAIClient", new=client):
            judge = scoring.faithfulness_llm(hactar=False)
            asyncio.run(judge._call("prompt"))

        # The SDK's own base URL (OPENAI_BASE_URL overrides it), no other.
        assert client.init_kwargs == {"api_key": "sk-test"}
        (request,) = client.requests
        assert request["model"] == chat_model
        assert request_problems(chat_model, request) == []
        assert (
            _visible(request["max_completion_tokens"], chat_model, "none")
            == scoring.FAITHFULNESS_MAX_TOKENS
        )


class TestCallSiteDetails:
    @override_settings(
        CHAT_MODEL="gpt-6.2-sol",
        CHAT_REASONING_EFFORT="low",
        OPENAI_TEMPERATURE_MODEL_PREFIXES=list(TEMPERATURE_PREFIXES),
        OPENAI_API_KEY="sk-test",
    )
    def test_a_reply_that_does_not_fit_the_schema_raises(self) -> None:
        client = FakeChatClient('{"answer": "Oui."}')
        with patch.object(rag_classes, "OpenAI", new=client):
            generator = rag_pdf.get_rag_generator(
                prompt_template="{query} {context}",
                structured_output=rag_pdf.RAGAnswer,
            )
            with pytest.raises(ValueError, match="expected JSON object"):
                generator.generate("q", ["c"])

    @override_settings(
        CHAT_MODEL="gpt-6.2-sol",
        CHAT_REASONING_EFFORT="low",
        OPENAI_TEMPERATURE_MODEL_PREFIXES=list(TEMPERATURE_PREFIXES),
    )
    def test_plain_generation_returns_text_without_json_mode(self) -> None:
        client = FakeChatClient("  Réponse.  ")
        with patch.object(rag_classes, "OpenAI", new=client):
            generator = OpenAIChatGen(
                api_key="sk-test",
                model_name=settings.CHAT_MODEL,
                prompt_template="{query} {context}",
                temperature=0,
                output_max_length=100,
            )
            assert generator.generate("q", ["c"]) == "Réponse."

        (request,) = client.requests
        assert "response_format" not in request
        assert request["reasoning_effort"] == "low"
        assert request["messages"] == [{"role": "user", "content": "q c"}]
        assert generator.logs["model_params"] == {
            key: value for key, value in request.items() if key != "messages"
        }

    def test_generation_needs_a_model_name(self) -> None:
        with patch.object(rag_classes, "OpenAI", new=FakeChatClient()):
            with pytest.raises(ValueError, match="model name"):
                OpenAIChatGen(api_key="sk-test", model_name="")

    @override_settings(
        HACTAR_API_KEY="hk",
        HACTAR_BASE_URL="https://hactar.local",
        RESEARCH_HACTAR_MODEL="mistral-x",
    )
    def test_faithfulness_judge_on_hactar_keeps_its_options(self) -> None:
        client = FakeChatClient("{}")
        with patch.object(scoring, "OpenAIClient", new=client):
            judge = scoring.faithfulness_llm(hactar=True)
            asyncio.run(judge._call("prompt"))
            named = scoring.faithfulness_llm(
                hactar=True, hactar_model="phi3:14b"
            )

        assert client.init_kwargs == {
            "api_key": "hk",
            "base_url": "https://hactar.local/api",
        }
        assert judge.model == "mistral-x"
        assert named.model == "phi3:14b"
        (request,) = client.requests
        assert request["model"] == "mistral-x"
        assert request["max_tokens"] == scoring.FAITHFULNESS_MAX_TOKENS
        assert request["temperature"] == 0.0

    @override_settings(CHAT_MODEL="gpt-6.1-terra")
    def test_faithfulness_benchmark_aliases(self) -> None:
        judge = MagicMock()
        scorer = MagicMock()
        scorer.return_value.single_turn_ascore = AsyncMock(return_value=0.5)
        with (
            patch.object(faithfulness_metrics, "faithfulness_llm", new=judge),
            patch.object(faithfulness_metrics, "Faithfulness", new=scorer),
        ):
            for alias in ("openai", "phi3"):
                entry = faithfulness_metrics.MODEL_MAP[alias]
                asyncio.run(
                    faithfulness_metrics._timed_score(
                        entry["provider"], entry["model"], "q", "a", ["c"]
                    )
                )

        assert [call.kwargs for call in judge.call_args_list] == [
            {"hactar": False, "hactar_model": ""},
            {"hactar": True, "hactar_model": "phi3:14b"},
        ]
        # The command's default aliases all exist.
        assert {"openai", "mistral-24b", "phi3"} <= set(
            faithfulness_metrics.MODEL_MAP
        )

    def test_token_count_uses_chat_model_with_a_fallback(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        known = SimpleNamespace(encode=lambda text: text.split())
        fallback = SimpleNamespace(encode=lambda text: list(text))

        def encoding_for_model(model: str) -> Any:
            if model == "gpt-4.1-mini":
                return known
            raise KeyError(model)

        monkeypatch.setattr(
            count_tokens.tiktoken, "encoding_for_model", encoding_for_model
        )
        monkeypatch.setattr(
            count_tokens.tiktoken,
            "get_encoding",
            lambda name: fallback if name == "o200k_base" else None,
        )
        count_tokens.chat_model_encoding.cache_clear()
        try:
            with override_settings(CHAT_MODEL="gpt-4.1-mini"):
                assert count_tokens.count_tokens("a b c") == 3
            with override_settings(CHAT_MODEL="gpt-6.2-sol"):
                assert count_tokens.count_tokens("a b c") == 5
        finally:
            count_tokens.chat_model_encoding.cache_clear()


def _litellm_reply(content: str) -> dict[str, Any]:
    return {
        "id": "chatcmpl-test",
        "object": "chat.completion",
        "created": 0,
        "model": "test",
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": content},
                "finish_reason": "stop",
            }
        ],
        "usage": {
            "prompt_tokens": 1,
            "completion_tokens": 1,
            "total_tokens": 2,
        },
    }


@pytest.mark.parametrize(
    ("model", "effort"),
    [
        ("gpt-6.2-sol", "xhigh"),
        ("gpt-6.1-terra", "none"),
        ("gpt-4.1-mini", "low"),
    ],
)
def test_boolean_query_body_sent_through_litellm(
    model: str, effort: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """litellm checks parameters itself: the body it sends is the one built.

    The HTTP transport is a mock; a fresh API key keeps litellm from reusing
    a cached client built with another transport.
    """
    bodies: list[dict[str, Any]] = []
    concepts = json.dumps(
        {"concepts": [{"concept": "bail", "fr": ["bail", "congé"]}]}
    )

    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(200, json=_litellm_reply(concepts))

    monkeypatch.setattr(
        litellm,
        "client_session",
        httpx.Client(transport=httpx.MockTransport(handler)),
    )
    with override_settings(
        USE_HACTAR_LLM_FOR_BOOLEAN_QUERY=False,
        CHAT_MODEL=model,
        CHAT_REASONING_EFFORT=effort,
        OPENAI_TEMPERATURE_MODEL_PREFIXES=list(TEMPERATURE_PREFIXES),
        OPENAI_API_KEY=f"sk-wire-{uuid.uuid4().hex}",
    ):
        result = search.convert_natural_language_query(
            "Le congé du bail est-il valable ?", ["chambre_civile"]
        )

    assert "bail" in result.query
    (body,) = bodies
    assert body["model"] == model
    assert body["response_format"] == {"type": "json_object"}
    assert request_problems(model, body) == []
    expected = chat_request_options(
        model,
        max_tokens=search.BOOLEAN_QUERY_MAX_TOKENS,
        temperature=0,
        reasoning_effort=effort,
        temperature_prefixes=TEMPERATURE_PREFIXES,
    )
    assert {key: body[key] for key in expected} == expected
    unexpected = {"max_tokens", "temperature", "reasoning_effort"} - set(
        expected
    )
    assert not unexpected & set(body)
    assert "allowed_openai_params" not in body
