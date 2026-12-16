"""Unit tests for the research LLM port (``libs.research.llm``).

Network-free: the OpenAI client and the Hactar HTTP session are mocks. Covers
JSON mode, the retry/backoff/deadline policy, the output and context limits,
fixed user-facing errors (no raw details), the ``ValueError`` the ``LLMPort``
protocol requires for non-JSON replies, and backend selection.
"""

from __future__ import annotations

import datetime
import threading

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import httpx
import openai
import pytest
import requests

from django.test import override_settings

from literev.libs.research import llm
from lr_contracts.research import ReplyTruncated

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


def _status_error(
    cls: type,
    status: int,
    body: object = None,
    headers: dict | None = None,
    message: str = "error",
) -> Exception:
    response = httpx.Response(status, request=_REQUEST, headers=headers)
    return cls(message, response=response, body=body)


def _openai_llm(
    *replies: object, model: str = "gpt-4.1-mini", **kwargs: object
) -> tuple[llm.OpenAIResearchLLM, MagicMock, MagicMock]:
    client = MagicMock()
    client.chat.completions.create.side_effect = list(replies)
    sleep = MagicMock()
    port = llm.OpenAIResearchLLM(
        client=client,
        model=model,
        sleep=sleep,
        temperature_prefixes=("gpt-4",),
        **kwargs,
    )
    return port, client.chat.completions.create, sleep


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class TestParseJsonObject:
    def test_plain_fenced_and_wrapped_objects(self) -> None:
        assert llm.parse_json_object('{"a": 1}') == {"a": 1}
        assert llm.parse_json_object('```json\n{"a": 1}\n```') == {"a": 1}
        assert llm.parse_json_object('Voici :\n{"a": 1}\nFin.') == {"a": 1}

    def test_non_objects_raise_value_error(self) -> None:
        for content in ("[1, 2]", "not json", "", '{"a": '):
            with pytest.raises(ValueError):
                llm.parse_json_object(content)

    def test_non_finite_numbers_are_rejected(self) -> None:
        for content in ('{"a": NaN}', '{"a": Infinity}', '{"a": -Infinity}'):
            with pytest.raises(ValueError):
                llm.parse_json_object(content)

    def test_truncation_is_explained(self) -> None:
        with pytest.raises(ValueError, match="token limit"):
            llm.parse_json_object('{"a": "b', truncated=True)

    def test_truncation_is_its_own_error(self) -> None:
        # 4-W4: the engine records a reply cut off at the output limit.
        with pytest.raises(ReplyTruncated):
            llm.parse_json_object('{"a": "b', truncated=True)
        with pytest.raises(ValueError) as caught:
            llm.parse_json_object('{"a": "b')
        assert not isinstance(caught.value, ReplyTruncated)


class TestRetryHelpers:
    def test_retry_after_variants(self) -> None:
        assert llm.retry_after_seconds({"retry-after-ms": "1500"}) == 1.5
        assert llm.retry_after_seconds({"retry-after": "7"}) == 7.0
        ten_o_clock = datetime.datetime(
            2026, 12, 1, 10, 0, tzinfo=datetime.timezone.utc
        ).timestamp()
        assert (
            llm.retry_after_seconds(
                {"retry-after": "Tue, 01 Dec 2026 10:00:20 GMT"},
                now=lambda: ten_o_clock,
            )
            == 20.0
        )
        assert llm.retry_after_seconds({"retry-after": "soon"}) is None
        assert llm.retry_after_seconds({}) is None

    def test_request_timeout_follows_the_output_and_the_deadline(
        self,
    ) -> None:
        limits = llm.LLMLimits(request_timeout_s=240, deadline_s=420)
        assert llm.request_timeout(limits, 1500, 400) == 30 + 1500 / 40
        assert llm.request_timeout(limits, 12000, 400) == 240
        assert llm.request_timeout(limits, 12000, 50) == 50

    def test_request_timeout_adds_the_time_to_read_a_long_prompt(
        self,
    ) -> None:
        limits = llm.LLMLimits(request_timeout_s=240, deadline_s=420)
        # A full 128k-token Hactar context: ~256 s to read, on top of the
        # output's 240 s, within the 400 s left of the deadline.
        prompt_chars = int(128_000 * llm.PROMPT_CHARS_PER_TOKEN)
        assert llm.request_timeout(limits, 1500, 400, 30_000) == (
            30 + 1500 / 40 + 30_000 / 3 / 500
        )
        assert llm.request_timeout(limits, 12000, 400, prompt_chars) == 400
        assert llm.request_timeout(limits, 1500, 400, prompt_chars) > 240


class TestOpenAIResearchLLM:
    def test_complete_json_uses_json_mode(self) -> None:
        port, create, _ = _openai_llm(_completion('{"issues": []}'))

        result = port.complete_json(
            system="Tu es juriste.", user="Analyse.", max_tokens=500
        )

        assert result == {"issues": []}
        kwargs = create.call_args.kwargs
        assert kwargs["model"] == "gpt-4.1-mini"
        assert kwargs["response_format"] == {"type": "json_object"}
        assert kwargs["max_completion_tokens"] == 500
        assert kwargs["temperature"] == 0.0
        assert 0 < kwargs["timeout"] <= port.limits.request_timeout_s
        system = kwargs["messages"][0]["content"]
        assert system.startswith("Tu es juriste.")
        assert llm.JSON_INSTRUCTION in system
        assert kwargs["messages"][1] == {"role": "user", "content": "Analyse."}

    def test_prompt_that_mentions_json_is_left_alone(self) -> None:
        port, create, _ = _openai_llm(_completion("{}"))
        port.complete_json(system="Return JSON.", user="x")
        assert create.call_args.kwargs["messages"][0]["content"] == (
            "Return JSON."
        )

    def test_complete_text_has_no_json_mode(self) -> None:
        port, create, _ = _openai_llm(_completion("Réponse"))

        assert port.complete_text(system="s", user="u") == "Réponse"
        kwargs = create.call_args.kwargs
        assert "response_format" not in kwargs
        assert "max_completion_tokens" not in kwargs

    def test_reasoning_models_get_effort_and_headroom_not_temperature(
        self,
    ) -> None:
        port, create, _ = _openai_llm(
            _completion("{}"), model="gpt-6.2-sol", reasoning_effort="high"
        )
        port.complete_json(
            system="json", user="u", max_tokens=500, temperature=0.0
        )
        kwargs = create.call_args.kwargs
        assert kwargs["model"] == "gpt-6.2-sol"
        assert "temperature" not in kwargs
        assert "max_tokens" not in kwargs
        assert kwargs["reasoning_effort"] == "high"
        assert kwargs["max_completion_tokens"] == 500 + 32768
        assert kwargs["response_format"] == {"type": "json_object"}

    def test_the_model_default_effort_sends_no_effort(self) -> None:
        port, create, _ = _openai_llm(
            _completion("Texte"), model="gpt-6.2-sol"
        )
        port.complete_text(system="s", user="u", max_tokens=500)
        kwargs = create.call_args.kwargs
        assert "reasoning_effort" not in kwargs
        assert "temperature" not in kwargs
        assert kwargs["max_completion_tokens"] == 500 + 16384

    def test_none_effort_only_for_models_that_accept_it(self) -> None:
        port, create, _ = _openai_llm(
            _completion("a"),
            model="gpt-6.1-terra",
            reasoning_effort="none",
        )
        port.complete_text(system="s", user="u", max_tokens=500)
        assert create.call_args.kwargs["reasoning_effort"] == "none"
        assert create.call_args.kwargs["max_completion_tokens"] == 500

        port, create, _ = _openai_llm(
            _completion("a"), model="gpt-6.2-sol", reasoning_effort="none"
        )
        port.complete_text(system="s", user="u", max_tokens=500)
        assert "reasoning_effort" not in create.call_args.kwargs
        assert create.call_args.kwargs["max_completion_tokens"] == 500 + 16384

    def test_reasoning_headroom_lengthens_the_request_timeout(self) -> None:
        limits = llm.LLMLimits(request_timeout_s=10_000, deadline_s=20_000)
        plain, plain_create, _ = _openai_llm(_completion("a"), limits=limits)
        reasoning, reasoning_create, _ = _openai_llm(
            _completion("a"),
            model="gpt-6.2-sol",
            reasoning_effort="low",
            limits=limits,
        )
        plain.complete_text(system="s", user="u", max_tokens=500)
        reasoning.complete_text(system="s", user="u", max_tokens=500)

        prompt = (
            2 / llm.PROMPT_CHARS_PER_TOKEN / llm.SLOWEST_PROMPT_TOKENS_PER_S
        )
        assert plain_create.call_args.kwargs["timeout"] == pytest.approx(
            30 + 500 / 40 + prompt
        )
        assert reasoning_create.call_args.kwargs["timeout"] == pytest.approx(
            30 + (500 + 8192) / 40 + prompt
        )

    def test_max_tokens_are_capped_to_the_model_limit(self) -> None:
        port, create, _ = _openai_llm(
            _completion("{}"),
            _completion("{}"),
            limits=llm.LLMLimits(max_output_tokens=8000),
        )
        port.complete_json(system="json", user="u", max_tokens=6000)
        assert create.call_args.kwargs["max_completion_tokens"] == 6000
        port.complete_json(system="json", user="u", max_tokens=16000)
        assert create.call_args.kwargs["max_completion_tokens"] == 8000

    def test_the_cap_applies_to_the_visible_output_of_a_reasoning_model(
        self,
    ) -> None:
        port, create, _ = _openai_llm(
            _completion("{}"),
            model="gpt-6.2-sol",
            reasoning_effort="medium",
            limits=llm.LLMLimits(max_output_tokens=8000),
        )
        port.complete_json(system="json", user="u", max_tokens=16000)
        assert create.call_args.kwargs["max_completion_tokens"] == 8000 + 16384

    def test_non_json_reply_raises_value_error(self) -> None:
        port, _, _ = _openai_llm(_completion("Je ne sais pas."))
        with pytest.raises(ValueError):
            port.complete_json(system="s", user="u")

    def test_retries_transient_errors_with_backoff(self) -> None:
        port, create, sleep = _openai_llm(
            _status_error(openai.RateLimitError, 429),
            _status_error(openai.InternalServerError, 503),
            _status_error(openai.APIStatusError, 408),
            _status_error(openai.ConflictError, 409),
            openai.APIConnectionError(request=_REQUEST),
            _completion('{"ok": true}'),
            limits=llm.LLMLimits(max_retries=5),
        )

        assert port.complete_json(system="json", user="u") == {"ok": True}
        assert create.call_count == 6
        delays = [call.args[0] for call in sleep.call_args_list]
        assert len(delays) == 5
        assert delays[0] < delays[2]
        assert all(0 < delay <= llm.MAX_BACKOFF_S for delay in delays)

    def test_retry_after_headers_are_honoured(self) -> None:
        port, _, sleep = _openai_llm(
            _status_error(
                openai.RateLimitError, 429, headers={"retry-after-ms": "2500"}
            ),
            _status_error(
                openai.InternalServerError, 503, headers={"retry-after": "7"}
            ),
            _completion("{}"),
        )
        port.complete_json(system="json", user="u")
        assert [call.args[0] for call in sleep.call_args_list] == [2.5, 7.0]

    def test_gives_up_after_max_retries(self) -> None:
        errors = [
            _status_error(openai.RateLimitError, 429)
            for _ in range(llm.MAX_RETRIES + 1)
        ]
        port, _, sleep = _openai_llm(*errors)

        with pytest.raises(llm.LLMServiceError) as raised:
            port.complete_json(system="json", user="u")
        assert str(raised.value) == llm.RATE_LIMIT_ERROR
        assert sleep.call_count == llm.MAX_RETRIES

    def test_a_call_never_outlives_its_deadline(self) -> None:
        clock = FakeClock()
        create = MagicMock()

        def slow_failure(**kwargs: object) -> None:
            clock.now += float(kwargs["timeout"])  # type: ignore[arg-type]
            raise openai.APITimeoutError(request=_REQUEST)

        create.side_effect = slow_failure
        client = MagicMock()
        client.chat.completions.create = create
        port = llm.OpenAIResearchLLM(
            client=client,
            model="gpt-test",
            limits=llm.LLMLimits(
                request_timeout_s=100, deadline_s=150, max_retries=10
            ),
            sleep=lambda seconds: setattr(clock, "now", clock.now + seconds),
            clock=clock,
        )

        with pytest.raises(llm.LLMServiceError) as raised:
            port.complete_text(system="s", user="u", max_tokens=8000)

        assert str(raised.value) == llm.TIMEOUT_ERROR
        assert clock.now <= 150
        timeouts = [call.kwargs["timeout"] for call in create.call_args_list]
        # The output's 100 s plus reading a two-character prompt.
        assert timeouts[0] == pytest.approx(100, abs=0.01)
        assert timeouts[-1] < 100

    def test_requests_timing_out_say_so(self) -> None:
        """A model that keeps timing out is slow, not unreachable (found end
        to end: the job failed with "could not be reached")."""
        port, _, sleep = _openai_llm(
            *[
                openai.APITimeoutError(request=_REQUEST)
                for _ in range(llm.MAX_RETRIES + 1)
            ]
        )
        with pytest.raises(llm.LLMServiceError) as raised:
            port.complete_json(system="json", user="u")
        assert str(raised.value) == llm.TIMEOUT_ERROR
        assert sleep.call_count == llm.MAX_RETRIES

        port, _, _ = _openai_llm(
            *[
                openai.APIConnectionError(request=_REQUEST)
                for _ in range(llm.MAX_RETRIES + 1)
            ]
        )
        with pytest.raises(llm.LLMServiceError) as raised:
            port.complete_json(system="json", user="u")
        assert str(raised.value) == llm.UNREACHABLE_ERROR

    @pytest.mark.parametrize(
        "body",
        [
            {"code": "insufficient_quota"},
            # A prepaid account whose balance is spent (production).
            {"code": "credit_balance_exhausted", "type": "insufficient_quota"},
            {"code": None, "type": "insufficient_quota"},
        ],
    )
    def test_exhausted_quota_is_not_retried(self, body: dict) -> None:
        port, _, sleep = _openai_llm(
            _status_error(openai.RateLimitError, 429, body)
        )
        with pytest.raises(llm.LLMServiceError) as raised:
            port.complete_json(system="json", user="u")
        assert str(raised.value) == llm.QUOTA_ERROR
        sleep.assert_not_called()

    def test_rejections_get_fixed_messages_without_details(self) -> None:
        cases = [
            (_status_error(openai.AuthenticationError, 401), llm.AUTH_ERROR),
            (
                _status_error(
                    openai.BadRequestError,
                    400,
                    {"code": "context_length_exceeded"},
                ),
                llm.PROMPT_TOO_LONG_ERROR,
            ),
            (
                _status_error(
                    openai.BadRequestError,
                    400,
                    message="secret-org-123 model gpt-x not allowed",
                ),
                llm.REJECTED_ERROR,
            ),
        ]
        for error, expected in cases:
            port, _, sleep = _openai_llm(error)
            with pytest.raises(llm.LLMServiceError) as raised:
                port.complete_text(system="s", user="u")
            assert str(raised.value) == expected
            assert "secret" not in str(raised.value)
            sleep.assert_not_called()


def _http_response(
    status: int, payload: object = None, headers: dict | None = None
) -> MagicMock:
    response = MagicMock()
    response.status_code = status
    response.headers = headers or {}
    response.text = "error body from gateway.internal:11434"
    response.json.return_value = payload
    return response


def _hactar(
    *replies: object, **kwargs: object
) -> tuple[llm.HactarResearchLLM, MagicMock, MagicMock]:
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
        **kwargs,
    )
    return port, session.post, sleep


class TestHactarResearchLLM:
    def test_complete_json_posts_an_ollama_chat_request(self) -> None:
        port, post, _ = _hactar(
            _http_response(
                200,
                {"message": {"content": '{"a": 1}'}, "done_reason": "stop"},
            )
        )

        assert port.complete_json(system="s", user="u", max_tokens=900) == {
            "a": 1
        }
        call = post.call_args
        assert call.args[0] == "https://hactar.example/ollama/api/chat"
        assert call.kwargs["headers"]["Authorization"] == "Bearer secret"
        assert call.kwargs["verify"] is False
        assert 0 < call.kwargs["timeout"] <= port.limits.request_timeout_s
        payload = call.kwargs["json"]
        assert payload["model"] == "mistral-test"
        assert payload["stream"] is False
        assert payload["format"] == "json"
        assert payload["options"]["num_predict"] == 900
        assert payload["options"]["num_ctx"] == llm.HACTAR_MIN_CTX

    def test_context_window_is_sized_from_the_prompt(self) -> None:
        port, post, _ = _hactar(
            _http_response(200, {"message": {"content": "ok"}})
        )
        system, user = "s" * 3000, "u" * 30000

        port.complete_text(system=system, user=user, max_tokens=1500)

        options = post.call_args.kwargs["json"]["options"]
        needed = 33000 / llm.HACTAR_CHARS_PER_TOKEN + 256 + 1500
        assert options["num_ctx"] >= needed
        assert options["num_ctx"] % llm.HACTAR_CTX_STEP == 0
        assert options["num_ctx"] < needed + llm.HACTAR_CTX_STEP

    def test_prompt_that_cannot_fit_fails_clearly(self) -> None:
        port, post, _ = _hactar(max_context=8192)
        with pytest.raises(llm.LLMServiceError) as raised:
            port.complete_text(system="s", user="u" * 30000, max_tokens=1500)
        assert str(raised.value) == llm.PROMPT_TOO_LONG_ERROR
        post.assert_not_called()

    def test_complete_text_has_no_format(self) -> None:
        port, post, _ = _hactar(
            _http_response(200, {"message": {"content": "ok"}})
        )
        assert port.complete_text(system="s", user="u") == "ok"
        assert "format" not in post.call_args.kwargs["json"]

    def test_retries_overload_and_connection_errors(self) -> None:
        port, _, sleep = _hactar(
            _http_response(503),
            _http_response(409),
            requests.ConnectionError("reset"),
            _http_response(200, {"message": {"content": "{}"}}),
        )
        assert port.complete_json(system="s", user="u") == {}
        assert sleep.call_count == 3

    def test_errors_do_not_leak_hosts_or_bodies(self) -> None:
        cases = [
            ([_http_response(401)], llm.AUTH_ERROR),
            ([_http_response(400)], llm.REJECTED_ERROR),
            (
                [
                    requests.ConnectionError("gateway.internal:11434 refused")
                    for _ in range(llm.MAX_RETRIES + 1)
                ],
                llm.UNREACHABLE_ERROR,
            ),
            (
                [
                    requests.ReadTimeout("gateway.internal:11434 read timeout")
                    for _ in range(llm.MAX_RETRIES + 1)
                ],
                llm.TIMEOUT_ERROR,
            ),
        ]
        for replies, expected in cases:
            port, _, _ = _hactar(*replies)
            with pytest.raises(llm.LLMServiceError) as raised:
                port.complete_text(system="s", user="u")
            assert str(raised.value) == expected
            assert "gateway.internal" not in str(raised.value)

    def test_non_json_reply_raises_value_error(self) -> None:
        port, _, _ = _hactar(
            _http_response(200, {"message": {"content": "pas du json"}})
        )
        with pytest.raises(ValueError):
            port.complete_json(system="s", user="u")

    def test_each_thread_gets_its_own_session(self) -> None:
        port = llm.HactarResearchLLM(
            model="m", base_url="https://h", api_key="k", verify_ssl=True
        )
        sessions: list[object] = []
        with patch("requests.Session", side_effect=lambda: object()):
            threads = [
                threading.Thread(
                    target=lambda: sessions.append(port._session())
                )
                for _ in range(2)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            same_thread = (port._session(), port._session())

        assert len(sessions) == 2
        assert sessions[0] is not sessions[1]
        assert same_thread[0] is same_thread[1]


class TestLogsCarryNoContent:
    """Logs name the model, status and sizes, never prompts or replies."""

    SECRET = "Mme Rochat a frappe son voisin"

    def _logged(self, caplog: pytest.LogCaptureFixture) -> str:
        return "\n".join(record.getMessage() for record in caplog.records)

    def test_openai_errors_log_class_status_and_code_only(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level("WARNING", logger=llm.logger.name)
        port, _, _ = _openai_llm(
            _status_error(
                openai.InternalServerError, 500, message=f"echo {self.SECRET}"
            ),
            _status_error(
                openai.BadRequestError,
                400,
                {"code": "invalid_prompt"},
                message=f"Your prompt '{self.SECRET}' was flagged",
            ),
        )
        with pytest.raises(llm.LLMServiceError):
            port.complete_text(system="s", user=self.SECRET)

        logged = self._logged(caplog)
        assert self.SECRET not in logged
        assert "InternalServerError, HTTP 500" in logged
        assert "BadRequestError, HTTP 400, code invalid_prompt" in logged

    def test_hactar_bad_replies_log_sizes_and_keys_only(
        self, caplog: pytest.LogCaptureFixture
    ) -> None:
        caplog.set_level("ERROR", logger=llm.logger.name)
        not_json = MagicMock(status_code=200, headers={}, text=self.SECRET)
        not_json.json.side_effect = ValueError(self.SECRET)
        no_message = MagicMock(status_code=200, headers={}, text="{}")
        no_message.json.return_value = {"error": self.SECRET}
        rejected = MagicMock(status_code=400, headers={}, text=self.SECRET)

        for reply in (not_json, no_message, rejected):
            port, _, _ = _hactar(reply)
            with pytest.raises(llm.LLMServiceError):
                port.complete_text(system="s", user=self.SECRET)

        logged = self._logged(caplog)
        assert self.SECRET not in logged
        assert f"{len(self.SECRET)} characters" in logged
        assert "keys ['error']" in logged
        assert "HTTP 400" in logged


class TestBuildResearchLLM:
    @override_settings(
        USE_HACTAR_LLM=False,
        OPENAI_API_KEY="sk-test",
        RESEARCH_LLM_MODEL="m1",
        RESEARCH_LLM_REASONING_EFFORT="",
    )
    def test_openai_by_default(self) -> None:
        port = llm.build_research_llm()
        assert isinstance(port, llm.OpenAIResearchLLM)
        assert port.model == "m1"
        assert port.reasoning_effort == ""

    @override_settings(
        USE_HACTAR_LLM=False,
        OPENAI_API_KEY="sk-test",
        CHAT_MODEL="gpt-4.1-mini",
        CHAT_REASONING_EFFORT="none",
        RESEARCH_LLM_MODEL="gpt-6.2-sol",
        RESEARCH_LLM_REASONING_EFFORT="xhigh",
        OPENAI_TEMPERATURE_MODEL_PREFIXES=["gpt-4"],
    )
    def test_the_model_and_its_options_come_from_the_research_settings(
        self,
    ) -> None:
        port = llm.build_research_llm()
        assert isinstance(port, llm.OpenAIResearchLLM)
        assert port.model == "gpt-6.2-sol"
        assert port.reasoning_effort == "xhigh"
        assert port.temperature_prefixes == ("gpt-4",)

        create = MagicMock(return_value=_completion("{}"))
        port._client = MagicMock()
        port._client.chat.completions.create = create
        port.complete_json(system="json", user="u", max_tokens=1000)
        kwargs = create.call_args.kwargs
        assert kwargs["model"] == "gpt-6.2-sol"
        assert kwargs["reasoning_effort"] == "xhigh"
        assert kwargs["max_completion_tokens"] == 1000 + 65536
        assert "temperature" not in kwargs

    @override_settings(
        USE_HACTAR_LLM=False,
        OPENAI_API_KEY="sk-test",
        RESEARCH_LLM_MODEL="gpt-4.1-mini",
        RESEARCH_LLM_REASONING_EFFORT="high",
        OPENAI_TEMPERATURE_MODEL_PREFIXES=["gpt-4"],
    )
    def test_a_temperature_model_gets_temperature_and_no_effort(self) -> None:
        port = llm.build_research_llm()
        assert isinstance(port, llm.OpenAIResearchLLM)
        create = MagicMock(return_value=_completion("{}"))
        port._client = MagicMock()
        port._client.chat.completions.create = create
        port.complete_json(system="json", user="u", max_tokens=1000)
        kwargs = create.call_args.kwargs
        assert kwargs["model"] == "gpt-4.1-mini"
        assert kwargs["temperature"] == 0.0
        assert kwargs["max_completion_tokens"] == 1000
        assert "reasoning_effort" not in kwargs

    @override_settings(
        USE_HACTAR_LLM=False,
        OPENAI_API_KEY="sk-test",
        RESEARCH_TIME_LIMIT_S=600,
        RESEARCH_LLM_DEADLINE_S=420,
        RESEARCH_LLM_TIMEOUT_S=240,
        RESEARCH_LLM_MAX_OUTPUT_TOKENS=20000,
    )
    def test_deadline_stays_well_inside_the_job_time_limit(self) -> None:
        limits = llm.build_research_llm().limits
        assert limits.deadline_s == (600 - 60) / 3
        assert limits.request_timeout_s == limits.deadline_s
        assert limits.max_output_tokens == 20000

    @override_settings(USE_HACTAR_LLM=False, OPENAI_API_KEY="")
    def test_missing_openai_key_is_a_configuration_error(self) -> None:
        with pytest.raises(llm.LLMConfigurationError, match="OPENAI_API_KEY"):
            llm.build_research_llm()

    @override_settings(
        USE_HACTAR_LLM=True,
        HACTAR_API_KEY="hk",
        RESEARCH_HACTAR_MODEL="mistral-x",
        RESEARCH_HACTAR_MAX_CONTEXT=65536,
    )
    def test_hactar_when_enabled(self) -> None:
        port = llm.build_research_llm()
        assert isinstance(port, llm.HactarResearchLLM)
        assert port.model == "mistral-x"
        assert port.max_context == 65536

    @override_settings(USE_HACTAR_LLM=True, HACTAR_API_KEY="")
    def test_missing_hactar_key_is_a_configuration_error(self) -> None:
        with pytest.raises(llm.LLMConfigurationError, match="HACTAR_API_KEY"):
            llm.build_research_llm()
