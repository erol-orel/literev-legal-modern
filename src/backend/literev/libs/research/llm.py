"""``LLMPort`` implementations for the research engine.

Two backends, picked by :func:`build_research_llm` the same way the rest of
the app picks its generator (``USE_HACTAR_LLM``):

- ``OpenAIResearchLLM``: the OpenAI chat API with ``RESEARCH_LLM_MODEL``
  and ``RESEARCH_LLM_REASONING_EFFORT``, JSON mode for ``complete_json``;
  the model-dependent options of each request come from
  :func:`literev.libs.openai_chat.chat_request_options`.
- ``HactarResearchLLM``: the UNIGE Hactar gateway's Ollama chat endpoint
  (``{HACTAR_BASE_URL}/ollama/api/chat``, as ``rag_classes.HactarGen``), with
  ``format: "json"`` for ``complete_json``.

Both share one retry policy (:func:`call_with_retries`): HTTP 408, 409, 429
and 5xx replies, timeouts and connection errors are retried with exponential
backoff (honouring ``retry-after-ms`` and ``Retry-After``), within an overall
deadline per call (``RESEARCH_LLM_DEADLINE_S``); each request gets a timeout
sized to the requested output length, with a reasoning model's reasoning
headroom (at most ``RESEARCH_LLM_TIMEOUT_S``), plus the time to read its
prompt.
Failures raise :class:`LLMServiceError` with a fixed, readable message; error
details go to the log only, and only as status codes, error codes, request ids
and sizes: never prompts, replies or the provider's error messages, which may
quote the request (client facts, docs/legal-research.md "Confidentiality").
``complete_json`` raises ``ValueError`` when the reply is not a JSON object,
as ``lr_contracts.research.LLMPort`` requires.

The ports are called from the engine's worker threads: they hold no Django
state (settings are read once, by the factory), the OpenAI client is
thread-safe and Hactar requests use one HTTP session per thread.
"""

from __future__ import annotations

import json
import logging
import math
import random
import re
import threading
import time

from dataclasses import dataclass
from email.utils import parsedate_to_datetime
from typing import Any, Callable, Mapping, Sequence, TypeVar

from django.conf import settings

from literev.libs.openai_chat import (
    chat_request_options,
    reasoning_headroom_tokens,
)
from lr_contracts.research import ReplyTruncated

logger = logging.getLogger(__name__)

T = TypeVar("T")

MAX_RETRIES = 4
BACKOFF_BASE_S = 2.0
MAX_BACKOFF_S = 30.0
# Request timeout = MIN_REQUEST_TIMEOUT_S + requested tokens / the slowest
# generation speed we budget for, capped by RESEARCH_LLM_TIMEOUT_S, plus the
# prompt's tokens / the slowest prompt reading speed (a full Hactar context
# of 128k tokens takes minutes to read), all within the call's deadline.
MIN_REQUEST_TIMEOUT_S = 30.0
SLOWEST_TOKENS_PER_S = 40.0
SLOWEST_PROMPT_TOKENS_PER_S = 500.0
PROMPT_CHARS_PER_TOKEN = 3.0
EXPECTED_TOKENS = 4000
RETRYABLE_STATUSES = frozenset({408, 409, 429})
# Ollama's default context window (2k to 4k tokens) is far too small for
# the memo-writing prompt, so every Hactar request sets ``num_ctx`` from the
# prompt length plus the output budget. Tokens are estimated conservatively
# (French, German and Italian average more than 3 characters per token), so
# the window is never smaller than the prompt.
HACTAR_CHARS_PER_TOKEN = 3.0
HACTAR_TEMPLATE_TOKENS = 256
HACTAR_MIN_CTX = 4096
HACTAR_CTX_STEP = 1024
HACTAR_DEFAULT_NUM_PREDICT = 4096
JSON_INSTRUCTION = "Reply with a single JSON object and nothing else."

NOT_CONFIGURED_OPENAI = (
    "The language model is not configured: OPENAI_API_KEY is empty."
)
NOT_CONFIGURED_HACTAR = (
    "The language model is not configured: USE_HACTAR_LLM is on but "
    "HACTAR_API_KEY is empty."
)
AUTH_ERROR = "The language model rejected the configured API key."
QUOTA_ERROR = "The language model account has no quota left."
# How OpenAI says the account has no credit left (HTTP 429): the code
# ``insufficient_quota``, or, for a prepaid account whose balance is spent,
# the code ``credit_balance_exhausted`` with the type ``insufficient_quota``
# (production, 2026-12-07 and 12-12: retried five times, then shown as a
# rate limit). Retrying never helps.
QUOTA_CODES = frozenset({"insufficient_quota", "credit_balance_exhausted"})
RATE_LIMIT_ERROR = (
    "The language model is overloaded (rate limit); try again in a few "
    "minutes."
)
UNREACHABLE_ERROR = "The language model could not be reached; try again later."
UNAVAILABLE_ERROR = (
    "The language model is temporarily unavailable; try again later."
)
TIMEOUT_ERROR = "The language model did not answer in time; try again later."
REJECTED_ERROR = (
    "The language model rejected the request; the administrator should "
    "check the model settings."
)
INVALID_REPLY_ERROR = "The language model returned an unreadable reply."
PROMPT_TOO_LONG_ERROR = (
    "The research needs more text than the language model can read at once; "
    "try a narrower question or fewer sources."
)

_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


class LLMConfigurationError(RuntimeError):
    """The language model is not configured (for example no API key)."""


class LLMServiceError(RuntimeError):
    """The language model failed after retries, or rejected the request."""


class TransientLLMError(Exception):
    """A failure worth retrying, with the message to show if retries end."""

    def __init__(
        self, user_message: str, detail: str, retry_after: float | None = None
    ) -> None:
        super().__init__(detail)
        self.user_message = user_message
        self.retry_after = retry_after


@dataclass(frozen=True)
class LLMLimits:
    """Time and size limits of one LLM call.

    Parameters
    ----------
    request_timeout_s
        Upper bound of one HTTP request.
    deadline_s
        Upper bound of one call, retries and backoff included.
    max_output_tokens
        Cap applied to the ``max_tokens`` the engine asks for.
    max_retries
        Retries after the first attempt.
    """

    request_timeout_s: float = 240.0
    deadline_s: float = 420.0
    max_output_tokens: int = 16384
    max_retries: int = MAX_RETRIES


def describe_openai_error(exc: Exception) -> str:
    """Class, HTTP status, error code and request id of an OpenAI error.

    The provider's message is left out: it may quote the request.
    """
    parts = [type(exc).__name__]
    status = getattr(exc, "status_code", None)
    if status:
        parts.append(f"HTTP {status}")
    code = getattr(exc, "code", None)
    if code:
        parts.append(f"code {code}")
    request_id = getattr(exc, "request_id", None)
    if request_id:
        parts.append(f"request {request_id}")
    return ", ".join(parts)


def _reject_constant(name: str) -> Any:
    raise ValueError(f"{name} is not valid JSON")


def parse_json_object(content: str, *, truncated: bool = False) -> dict:
    """Parse a model reply into a JSON object.

    Tolerates a Markdown code fence and prose around the object (some local
    models add them). ``NaN`` and ``Infinity`` are rejected: they are not
    JSON and the database cannot store them. Raises ``ValueError`` when no
    JSON object can be read, :class:`~lr_contracts.research.ReplyTruncated`
    when ``truncated`` (the reply stopped at the output limit).
    """
    text = (content or "").strip()
    fenced = _FENCE.match(text)
    if fenced:
        text = fenced.group(1).strip()
    candidates = [text]
    start, end = text.find("{"), text.rfind("}")
    if 0 <= start < end:
        candidates.append(text[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate, parse_constant=_reject_constant)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            return parsed
        raise ValueError(
            f"The model returned JSON {type(parsed).__name__}, not an object."
        )
    if truncated:
        raise ReplyTruncated(
            "The model did not return a JSON object: the reply was cut off "
            "at the token limit."
        )
    raise ValueError(
        "The model did not return a JSON object: the reply is not valid JSON."
    )


def _with_json_instruction(system: str, user: str) -> str:
    """Make sure the prompt asks for JSON (OpenAI JSON mode requires it)."""
    if "json" in f"{system}\n{user}".lower():
        return system
    return f"{system.rstrip()}\n\n{JSON_INSTRUCTION}".strip()


def retry_after_seconds(
    headers: Mapping[str, Any] | None,
    now: Callable[[], float] = time.time,
) -> float | None:
    """Seconds to wait according to ``retry-after-ms`` / ``Retry-After``.

    ``Retry-After`` may be a number of seconds or an HTTP date.
    """
    if not headers:
        return None
    try:
        millis = headers.get("retry-after-ms")
        value = headers.get("retry-after")
    except AttributeError:
        return None
    if millis is not None:
        try:
            return max(0.0, float(millis) / 1000)
        except (TypeError, ValueError):
            pass
    if value is None:
        return None
    try:
        return max(0.0, float(value))
    except (TypeError, ValueError):
        pass
    try:
        when = parsedate_to_datetime(str(value))
    except (TypeError, ValueError, IndexError):
        return None
    return max(0.0, when.timestamp() - now())


def backoff_delay(attempt: int, retry_after: float | None) -> float:
    """Delay before retry ``attempt`` (0-based), capped at MAX_BACKOFF_S."""
    if retry_after is not None:
        return min(retry_after, MAX_BACKOFF_S)
    delay = BACKOFF_BASE_S * (2**attempt) + random.uniform(0, 1)  # nosec B311
    return float(min(delay, MAX_BACKOFF_S))


def request_timeout(
    limits: LLMLimits,
    max_tokens: int | None,
    remaining: float,
    prompt_chars: int = 0,
) -> float:
    """Timeout of one request: sized to the prompt and the output.

    The output's share is capped by ``limits.request_timeout_s``; reading
    the prompt adds its own time; the call's remaining deadline caps both.
    """
    output = min(
        limits.request_timeout_s,
        MIN_REQUEST_TIMEOUT_S
        + (max_tokens or EXPECTED_TOKENS) / SLOWEST_TOKENS_PER_S,
    )
    prompt = (
        prompt_chars / PROMPT_CHARS_PER_TOKEN / SLOWEST_PROMPT_TOKENS_PER_S
    )
    return max(1.0, min(output + prompt, remaining))


def call_with_retries(
    send: Callable[[float], T],
    *,
    limits: LLMLimits,
    max_tokens: int | None,
    backend: str,
    prompt_chars: int = 0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> T:
    """Call ``send(timeout)`` until it succeeds, retrying transient errors.

    Each timeout is sized by :func:`request_timeout` to the prompt's
    ``prompt_chars`` and ``max_tokens``.

    Raises
    ------
    LLMServiceError
        When retries or the call's deadline run out.
    """
    start = clock()
    attempt = 0
    while True:
        remaining = limits.deadline_s - (clock() - start)
        if remaining <= 0:
            raise LLMServiceError(TIMEOUT_ERROR)
        try:
            return send(
                request_timeout(limits, max_tokens, remaining, prompt_chars)
            )
        except TransientLLMError as exc:
            logger.warning(
                "%s call failed (attempt %d/%d): %s",
                backend,
                attempt + 1,
                limits.max_retries + 1,
                exc,
            )
            if attempt >= limits.max_retries:
                raise LLMServiceError(exc.user_message) from exc
            delay = backoff_delay(attempt, exc.retry_after)
            if delay >= limits.deadline_s - (clock() - start):
                raise LLMServiceError(TIMEOUT_ERROR) from exc
            sleep(delay)
            attempt += 1


def _cap_tokens(max_tokens: int | None, limits: LLMLimits) -> int | None:
    if not max_tokens:
        return None
    return max(1, min(int(max_tokens), limits.max_output_tokens))


class OpenAIResearchLLM:
    """``LLMPort`` over the OpenAI chat completions API.

    Parameters
    ----------
    client
        An ``openai.OpenAI`` client created with ``max_retries=0``: this class
        retries itself.
    model
        Chat model name.
    limits
        Timeouts, deadline and output cap of a call.
    reasoning_effort
        Reasoning effort, sent to reasoning models only; ``""`` for the
        model's default.
    temperature_prefixes
        Name prefixes of the models that take ``temperature``
        (``OPENAI_TEMPERATURE_MODEL_PREFIXES``, read when ``None``); any
        other model is treated as a reasoning model.
    sleep, clock
        Injectable for tests.
    """

    def __init__(
        self,
        *,
        client: Any,
        model: str,
        limits: LLMLimits | None = None,
        reasoning_effort: str = "",
        temperature_prefixes: Sequence[str] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._client = client
        self.model = model
        self.limits = limits or LLMLimits()
        self.reasoning_effort = reasoning_effort
        self.temperature_prefixes = (
            None
            if temperature_prefixes is None
            else tuple(temperature_prefixes)
        )
        self._sleep = sleep
        self._clock = clock

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        """Return the JSON object the model produced (JSON mode)."""
        content, finish_reason = self._chat(
            _with_json_instruction(system, user),
            user,
            temperature,
            max_tokens,
            json_mode=True,
        )
        return parse_json_object(content, truncated=finish_reason == "length")

    def complete_text(
        self,
        *,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> str:
        """Return the model's plain-text reply."""
        content, _ = self._chat(
            system, user, temperature, max_tokens, json_mode=False
        )
        return content

    def _chat(
        self,
        system: str,
        user: str,
        temperature: float,
        max_tokens: int | None,
        *,
        json_mode: bool,
    ) -> tuple[str, str]:
        tokens = _cap_tokens(max_tokens, self.limits)
        request: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            **chat_request_options(
                self.model,
                max_tokens=tokens,
                temperature=temperature,
                reasoning_effort=self.reasoning_effort,
                temperature_prefixes=self.temperature_prefixes,
            ),
        }
        if json_mode:
            request["response_format"] = {"type": "json_object"}
        # The request's timeout also covers the reasoning tokens.
        budget = (tokens or EXPECTED_TOKENS) + reasoning_headroom_tokens(
            self.model,
            reasoning_effort=self.reasoning_effort,
            temperature_prefixes=self.temperature_prefixes,
        )

        response = call_with_retries(
            lambda timeout: self._send(request, timeout),
            limits=self.limits,
            max_tokens=budget,
            backend="OpenAI",
            prompt_chars=len(system) + len(user),
            sleep=self._sleep,
            clock=self._clock,
        )
        if not response.choices:
            logger.error(
                "OpenAI returned no choices (model %s, response %s).",
                self.model,
                getattr(response, "id", None),
            )
            raise LLMServiceError(INVALID_REPLY_ERROR)
        choice = response.choices[0]
        return choice.message.content or "", choice.finish_reason or ""

    def _send(self, request: dict[str, Any], timeout: float) -> Any:
        import openai

        try:
            return self._client.chat.completions.create(
                **request, timeout=timeout
            )
        except openai.RateLimitError as exc:
            if (
                getattr(exc, "code", None) in QUOTA_CODES
                or getattr(exc, "type", None) == "insufficient_quota"
            ):
                logger.error(
                    "OpenAI quota exhausted (%s).", describe_openai_error(exc)
                )
                raise LLMServiceError(QUOTA_ERROR) from exc
            raise TransientLLMError(
                RATE_LIMIT_ERROR,
                describe_openai_error(exc),
                retry_after_seconds(exc.response.headers),
            ) from exc
        except openai.APITimeoutError as exc:
            # A subclass of APIConnectionError: the model was slow, not
            # unreachable.
            raise TransientLLMError(
                TIMEOUT_ERROR, describe_openai_error(exc)
            ) from exc
        except openai.APIConnectionError as exc:
            raise TransientLLMError(
                UNREACHABLE_ERROR, describe_openai_error(exc)
            ) from exc
        except openai.APIStatusError as exc:
            status = exc.status_code
            if status in RETRYABLE_STATUSES or status >= 500:
                raise TransientLLMError(
                    UNAVAILABLE_ERROR,
                    describe_openai_error(exc),
                    retry_after_seconds(exc.response.headers),
                ) from exc
            logger.error(
                "OpenAI rejected the request (model %s, %s).",
                self.model,
                describe_openai_error(exc),
            )
            if status in (401, 403):
                raise LLMServiceError(AUTH_ERROR) from exc
            if getattr(exc, "code", None) == "context_length_exceeded":
                raise LLMServiceError(PROMPT_TOO_LONG_ERROR) from exc
            raise LLMServiceError(REJECTED_ERROR) from exc
        except openai.APIError as exc:
            logger.error(
                "OpenAI call failed (model %s, %s).",
                self.model,
                describe_openai_error(exc),
            )
            raise LLMServiceError(UNAVAILABLE_ERROR) from exc


def context_window(
    system: str, user: str, output_tokens: int, max_context: int
) -> int:
    """The Ollama ``num_ctx`` that fits the prompt and ``output_tokens``.

    Raises
    ------
    LLMServiceError
        When even ``max_context`` cannot hold them: Ollama would otherwise
        silently drop the start of the prompt.
    """
    prompt_chars = len(system) + len(user)
    needed = (
        math.ceil(prompt_chars / HACTAR_CHARS_PER_TOKEN)
        + HACTAR_TEMPLATE_TOKENS
        + output_tokens
    )
    if needed > max_context:
        logger.error(
            "Hactar prompt needs ~%d tokens, more than the %d-token context.",
            needed,
            max_context,
        )
        raise LLMServiceError(PROMPT_TOO_LONG_ERROR)
    rounded = math.ceil(needed / HACTAR_CTX_STEP) * HACTAR_CTX_STEP
    return min(max(HACTAR_MIN_CTX, rounded), max_context)


class HactarResearchLLM:
    """``LLMPort`` over Hactar's Ollama chat endpoint.

    Parameters
    ----------
    model
        Ollama model name (``RESEARCH_HACTAR_MODEL``).
    base_url
        ``HACTAR_BASE_URL``; requests go to ``{base_url}/ollama/api/chat``.
    api_key
        ``HACTAR_API_KEY`` (Bearer token).
    verify_ssl
        ``HACTAR_VERIFY_SSL`` (the gateway may use a self-signed
        certificate).
    limits
        Timeouts, deadline and output cap of a call.
    max_context
        The model's context window in tokens (``RESEARCH_HACTAR_MAX_CONTEXT``).
    session
        A ``requests``-compatible session shared by all threads (tests);
        by default each thread gets its own ``requests.Session``.
    sleep, clock
        Injectable for tests.
    """

    def __init__(
        self,
        *,
        model: str,
        base_url: str,
        api_key: str,
        verify_ssl: bool,
        limits: LLMLimits | None = None,
        max_context: int = 131072,
        session: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.model = model
        self.limits = limits or LLMLimits()
        self.max_context = max_context
        self._url = f"{base_url.rstrip('/')}/ollama/api/chat"
        self._headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        self._verify = verify_ssl
        self._shared_session = session
        self._local = threading.local()
        self._sleep = sleep
        self._clock = clock

    def _session(self) -> Any:
        if self._shared_session is not None:
            return self._shared_session
        session = getattr(self._local, "session", None)
        if session is None:
            import requests

            session = requests.Session()
            self._local.session = session
        return session

    def complete_json(
        self,
        *,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> dict[str, Any]:
        """Return the JSON object the model produced (``format: json``)."""
        content, done_reason = self._chat(
            _with_json_instruction(system, user),
            user,
            temperature,
            max_tokens,
            json_mode=True,
        )
        return parse_json_object(content, truncated=done_reason == "length")

    def complete_text(
        self,
        *,
        system: str,
        user: str,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> str:
        """Return the model's plain-text reply."""
        content, _ = self._chat(
            system, user, temperature, max_tokens, json_mode=False
        )
        return content

    def _chat(
        self,
        system: str,
        user: str,
        temperature: float,
        max_tokens: int | None,
        *,
        json_mode: bool,
    ) -> tuple[str, str]:
        tokens = _cap_tokens(max_tokens, self.limits) or min(
            HACTAR_DEFAULT_NUM_PREDICT, self.limits.max_output_tokens
        )
        num_ctx = context_window(system, user, tokens, self.max_context)
        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_ctx": num_ctx,
                "num_predict": tokens,
            },
        }
        if json_mode:
            payload["format"] = "json"

        response = call_with_retries(
            lambda timeout: self._send(payload, timeout),
            limits=self.limits,
            max_tokens=tokens,
            backend="Hactar",
            prompt_chars=len(system) + len(user),
            sleep=self._sleep,
            clock=self._clock,
        )
        try:
            data = response.json()
        except ValueError as exc:
            logger.error(
                "Hactar reply is not JSON (model %s, %d characters).",
                self.model,
                len(response.text or ""),
            )
            raise LLMServiceError(INVALID_REPLY_ERROR) from exc
        message = data.get("message") if isinstance(data, dict) else None
        if not isinstance(message, dict):
            logger.error(
                "Hactar reply has no message (model %s, keys %s).",
                self.model,
                sorted(map(str, data)) if isinstance(data, dict) else "-",
            )
            raise LLMServiceError(INVALID_REPLY_ERROR)
        return str(message.get("content") or ""), str(
            data.get("done_reason") or ""
        )

    def _send(self, payload: dict[str, Any], timeout: float) -> Any:
        import requests

        try:
            response = self._session().post(
                self._url,
                headers=self._headers,
                json=payload,
                verify=self._verify,
                timeout=timeout,
            )
        except requests.ReadTimeout as exc:
            raise TransientLLMError(TIMEOUT_ERROR, repr(exc)) from exc
        except (requests.ConnectionError, requests.Timeout) as exc:
            raise TransientLLMError(UNREACHABLE_ERROR, repr(exc)) from exc
        status = response.status_code
        if status in RETRYABLE_STATUSES or status >= 500:
            raise TransientLLMError(
                UNAVAILABLE_ERROR,
                f"HTTP {status}",
                retry_after_seconds(response.headers),
            )
        if status >= 400:
            logger.error(
                "Hactar rejected the request (HTTP %s, model %s, "
                "%d-character body).",
                status,
                self.model,
                len(response.text or ""),
            )
            if status in (401, 403):
                raise LLMServiceError(AUTH_ERROR)
            raise LLMServiceError(REJECTED_ERROR)
        return response


def _limits_from_settings() -> LLMLimits:
    """Call limits from the settings.

    The per-call deadline is kept to at most a third of the job's time limit
    (minus the hard-limit margin), so a slow call cannot eat the whole job
    and a cancelled job stops within one call.
    """
    job_budget = (int(settings.RESEARCH_TIME_LIMIT_S) - 60) / 3
    deadline = max(
        60.0, min(float(settings.RESEARCH_LLM_DEADLINE_S), job_budget)
    )
    return LLMLimits(
        request_timeout_s=min(
            float(settings.RESEARCH_LLM_TIMEOUT_S), deadline
        ),
        deadline_s=deadline,
        max_output_tokens=int(settings.RESEARCH_LLM_MAX_OUTPUT_TOKENS),
    )


def build_research_llm(
    limits: LLMLimits | None = None,
) -> OpenAIResearchLLM | HactarResearchLLM:
    """Return the configured ``LLMPort`` for the research engine.

    Hactar when ``USE_HACTAR_LLM`` is set, OpenAI otherwise. All settings are
    read here, in the calling thread. ``limits`` replaces the job's call
    limits (a call made inside a web request has tighter ones).

    Raises
    ------
    LLMConfigurationError
        When the selected backend has no API key.
    """
    limits = limits or _limits_from_settings()
    if getattr(settings, "USE_HACTAR_LLM", False):
        api_key = str(getattr(settings, "HACTAR_API_KEY", "") or "")
        if not api_key:
            raise LLMConfigurationError(NOT_CONFIGURED_HACTAR)
        return HactarResearchLLM(
            model=str(settings.RESEARCH_HACTAR_MODEL),
            base_url=str(settings.HACTAR_BASE_URL),
            api_key=api_key,
            verify_ssl=bool(settings.HACTAR_VERIFY_SSL),
            limits=limits,
            max_context=int(settings.RESEARCH_HACTAR_MAX_CONTEXT),
        )

    api_key = str(getattr(settings, "OPENAI_API_KEY", "") or "")
    if not api_key:
        raise LLMConfigurationError(NOT_CONFIGURED_OPENAI)
    from openai import OpenAI

    client = OpenAI(
        api_key=api_key, timeout=limits.request_timeout_s, max_retries=0
    )
    return OpenAIResearchLLM(
        client=client,
        model=str(settings.RESEARCH_LLM_MODEL),
        limits=limits,
        reasoning_effort=str(settings.RESEARCH_LLM_REASONING_EFFORT),
        temperature_prefixes=settings.OPENAI_TEMPERATURE_MODEL_PREFIXES,
    )
