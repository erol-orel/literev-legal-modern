"""Unit tests for the research LLM port (``libs.research.llm``).

Network-free: the OpenAI client and the Hactar HTTP session are mocks. Covers
JSON mode, the retry/backoff policy, readable errors, the ``ValueError`` the
``LLMPort`` protocol requires for non-JSON replies, and backend selection.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import httpx
import openai
import pytest
import requests

from django.test import override_settings

from literev.libs.research import llm

_REQUEST = httpx.Request("POST", "https://api.openai.com/v1/chat/completions")


def _completion(content: str, finish_reason: str = "stop") -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content=content),
                finish_reason=finish_reason,
            )
        ]
    )


def _status_error(cls: type, status: int, body: object = None) -> Exception:
    response = httpx.Response(status, request=_REQUEST)
    return cls("error", response=response, body=body)


def _openai_llm(*replies: object) -> tuple[llm.OpenAIResearchLLM, MagicMock]:
    client = MagicMock()
    client.chat.completions.create.side_effect = list(replies)
    sleep = MagicMock()
    port = llm.OpenAIResearchLLM(client=client, model="gpt-test", sleep=sleep)
    return port, sleep


class TestParseJsonObject:
    def test_plain_fenced_and_wrapped_objects(self) -> None:
        assert llm.parse_json_object('{"a": 1}') == {"a": 1}
        assert llm.parse_json_object('```json\n{"a": 1}\n```') == {"a": 1}
        assert llm.parse_json_object('Voici :\n{"a": 1}\nFin.') == {"a": 1}

    def test_non_objects_raise_value_error(self) -> None:
        for content in ("[1, 2]", "not json", "", '{"a": '):
            with pytest.raises(ValueError):
                llm.parse_json_object(content)

    def test_truncation_is_explained(self) -> None:
        with pytest.raises(ValueError, match="token limit"):
            llm.parse_json_object('{"a": "b', truncated=True)


class TestOpenAIResearchLLM:
    def test_complete_json_uses_json_mode(self) -> None:
        port, _ = _openai_llm(_completion('{"issues": []}'))

        result = port.complete_json(
            system="Tu es juriste.", user="Analyse.", max_tokens=500
        )

        assert result == {"issues": []}
        kwargs = port._client.chat.completions.create.call_args.kwargs
        assert kwargs["model"] == "gpt-test"
        assert kwargs["response_format"] == {"type": "json_object"}
        assert kwargs["max_completion_tokens"] == 500
        assert kwargs["temperature"] == 0.0
        system = kwargs["messages"][0]["content"]
        assert system.startswith("Tu es juriste.")
        assert llm.JSON_INSTRUCTION in system
        assert kwargs["messages"][1] == {"role": "user", "content": "Analyse."}

    def test_prompt_that_mentions_json_is_left_alone(self) -> None:
        port, _ = _openai_llm(_completion("{}"))
        port.complete_json(system="Return JSON.", user="x")
        kwargs = port._client.chat.completions.create.call_args.kwargs
        assert kwargs["messages"][0]["content"] == "Return JSON."

    def test_complete_text_has_no_json_mode(self) -> None:
        port, _ = _openai_llm(_completion("Réponse"))

        assert port.complete_text(system="s", user="u") == "Réponse"
        kwargs = port._client.chat.completions.create.call_args.kwargs
        assert "response_format" not in kwargs
        assert "max_completion_tokens" not in kwargs

    def test_non_json_reply_raises_value_error(self) -> None:
        port, _ = _openai_llm(_completion("Je ne sais pas."))
        with pytest.raises(ValueError):
            port.complete_json(system="s", user="u")

    def test_retries_rate_limits_and_server_errors_with_backoff(self) -> None:
        port, sleep = _openai_llm(
            _status_error(openai.RateLimitError, 429),
            _status_error(openai.InternalServerError, 503),
            openai.APIConnectionError(request=_REQUEST),
            _completion('{"ok": true}'),
        )

        assert port.complete_json(system="json", user="u") == {"ok": True}
        assert port._client.chat.completions.create.call_count == 4
        delays = [call.args[0] for call in sleep.call_args_list]
        assert len(delays) == 3
        assert delays[0] < delays[2]
        assert all(0 < delay <= llm.MAX_BACKOFF_S for delay in delays)

    def test_retry_after_header_is_honoured(self) -> None:
        error = openai.RateLimitError(
            "slow down",
            response=httpx.Response(
                429, request=_REQUEST, headers={"retry-after": "7"}
            ),
            body=None,
        )
        port, sleep = _openai_llm(error, _completion("{}"))
        port.complete_json(system="json", user="u")
        sleep.assert_called_once_with(7.0)

    def test_gives_up_after_max_retries(self) -> None:
        errors = [
            _status_error(openai.RateLimitError, 429)
            for _ in range(llm.MAX_RETRIES + 1)
        ]
        port, sleep = _openai_llm(*errors)

        with pytest.raises(llm.LLMServiceError, match="rate-limited"):
            port.complete_json(system="json", user="u")
        assert sleep.call_count == llm.MAX_RETRIES

    def test_exhausted_quota_is_not_retried(self) -> None:
        port, sleep = _openai_llm(
            _status_error(
                openai.RateLimitError, 429, {"code": "insufficient_quota"}
            )
        )
        with pytest.raises(llm.LLMServiceError, match="quota"):
            port.complete_json(system="json", user="u")
        sleep.assert_not_called()

    def test_authentication_error_is_not_retried(self) -> None:
        port, sleep = _openai_llm(
            _status_error(openai.AuthenticationError, 401)
        )
        with pytest.raises(llm.LLMServiceError, match="API key"):
            port.complete_text(system="s", user="u")
        sleep.assert_not_called()


def _http_response(
    status: int, payload: object = None, headers: dict | None = None
) -> MagicMock:
    response = MagicMock()
    response.status_code = status
    response.headers = headers or {}
    response.text = "error body"
    response.json.return_value = payload
    return response


def _hactar(*replies: object) -> tuple[llm.HactarResearchLLM, MagicMock]:
    session = MagicMock()
    session.post.side_effect = list(replies)
    sleep = MagicMock()
    port = llm.HactarResearchLLM(
        model="mistral-test",
        base_url="https://hactar.example/",
        api_key="secret",
        verify_ssl=False,
        session=session,
        sleep=sleep,
    )
    return port, sleep


class TestHactarResearchLLM:
    def test_complete_json_posts_an_ollama_chat_request(self) -> None:
        port, _ = _hactar(
            _http_response(
                200,
                {"message": {"content": '{"a": 1}'}, "done_reason": "stop"},
            )
        )

        assert port.complete_json(system="s", user="u", max_tokens=900) == {
            "a": 1
        }
        call = port._session.post.call_args
        assert call.args[0] == "https://hactar.example/ollama/api/chat"
        assert call.kwargs["headers"]["Authorization"] == "Bearer secret"
        assert call.kwargs["verify"] is False
        payload = call.kwargs["json"]
        assert payload["model"] == "mistral-test"
        assert payload["stream"] is False
        assert payload["format"] == "json"
        assert payload["options"]["num_predict"] == 900
        assert payload["options"]["num_ctx"] == llm.HACTAR_NUM_CTX

    def test_complete_text_has_no_format(self) -> None:
        port, _ = _hactar(_http_response(200, {"message": {"content": "ok"}}))
        assert port.complete_text(system="s", user="u") == "ok"
        assert "format" not in port._session.post.call_args.kwargs["json"]

    def test_retries_overload_and_connection_errors(self) -> None:
        port, sleep = _hactar(
            _http_response(503),
            requests.ConnectionError("reset"),
            _http_response(200, {"message": {"content": "{}"}}),
        )
        assert port.complete_json(system="s", user="u") == {}
        assert sleep.call_count == 2

    def test_rejected_key_is_not_retried(self) -> None:
        port, sleep = _hactar(_http_response(401))
        with pytest.raises(llm.LLMServiceError, match="HACTAR_API_KEY"):
            port.complete_text(system="s", user="u")
        sleep.assert_not_called()

    def test_non_json_reply_raises_value_error(self) -> None:
        port, _ = _hactar(
            _http_response(200, {"message": {"content": "pas du json"}})
        )
        with pytest.raises(ValueError):
            port.complete_json(system="s", user="u")


class TestBuildResearchLLM:
    @override_settings(
        USE_HACTAR_LLM=False, OPENAI_API_KEY="sk-test", RESEARCH_LLM_MODEL="m1"
    )
    def test_openai_by_default(self) -> None:
        port = llm.build_research_llm()
        assert isinstance(port, llm.OpenAIResearchLLM)
        assert port.model == "m1"

    @override_settings(USE_HACTAR_LLM=False, OPENAI_API_KEY="")
    def test_missing_openai_key_is_a_configuration_error(self) -> None:
        with pytest.raises(llm.LLMConfigurationError, match="OPENAI_API_KEY"):
            llm.build_research_llm()

    @override_settings(
        USE_HACTAR_LLM=True,
        HACTAR_API_KEY="hk",
        RESEARCH_HACTAR_MODEL="mistral-x",
    )
    def test_hactar_when_enabled(self) -> None:
        port = llm.build_research_llm()
        assert isinstance(port, llm.HactarResearchLLM)
        assert port.model == "mistral-x"

    @override_settings(USE_HACTAR_LLM=True, HACTAR_API_KEY="")
    def test_missing_hactar_key_is_a_configuration_error(self) -> None:
        with pytest.raises(llm.LLMConfigurationError, match="HACTAR_API_KEY"):
            llm.build_research_llm()
