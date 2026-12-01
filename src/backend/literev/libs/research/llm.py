"""``LLMPort`` implementations for the research engine.

Two backends, picked by :func:`build_research_llm` the same way the rest of
the app picks its generator (``USE_HACTAR_LLM``):

- ``OpenAIResearchLLM``: the OpenAI chat API with ``RESEARCH_LLM_MODEL``
  (defaults to ``CHAT_MODEL``), JSON mode for ``complete_json``.
- ``HactarResearchLLM``: the UNIGE Hactar gateway's Ollama chat endpoint
  (``{HACTAR_BASE_URL}/ollama/api/chat``, as ``rag_classes.HactarGen``), with
  ``format: "json"`` for ``complete_json``.

Both retry rate limits, timeouts, connection errors and 5xx replies with
exponential backoff, and raise :class:`LLMServiceError` with a readable
message once retries are exhausted or the error is not transient.
``complete_json`` raises ``ValueError`` when the reply is not a JSON object,
as ``lr_contracts.research.LLMPort`` requires.
"""

from __future__ import annotations

import json
import logging
import random
import re
import time

from typing import Any, Callable

from django.conf import settings

logger = logging.getLogger(__name__)

REQUEST_TIMEOUT_S = 180.0
MAX_RETRIES = 4
BACKOFF_BASE_S = 2.0
MAX_BACKOFF_S = 60.0
# Ollama's default context window (2k to 4k tokens) is far too small for the
# memo-writing prompt; the gateway's mistral-small3.1 supports 128k.
HACTAR_NUM_CTX = 32768
HACTAR_DEFAULT_NUM_PREDICT = 4096
JSON_INSTRUCTION = "Reply with a single JSON object and nothing else."

_FENCE = re.compile(r"^```(?:json)?\s*(.*?)\s*```$", re.DOTALL)


class LLMConfigurationError(RuntimeError):
    """The language model is not configured (for example no API key)."""


class LLMServiceError(RuntimeError):
    """The language model failed after retries, or rejected the request."""


def parse_json_object(content: str, *, truncated: bool = False) -> dict:
    """Parse a model reply into a JSON object.

    Tolerates a Markdown code fence and prose around the object (some local
    models add them). Raises ``ValueError`` when no JSON object can be read.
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
            parsed = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(parsed, dict):
            return parsed
        raise ValueError(
            f"The model returned JSON {type(parsed).__name__}, not an object."
        )
    reason = (
        "the reply was cut off at the token limit"
        if truncated
        else "the reply is not valid JSON"
    )
    raise ValueError(f"The model did not return a JSON object: {reason}.")


def _with_json_instruction(system: str, user: str) -> str:
    """Make sure the prompt asks for JSON (OpenAI JSON mode requires it)."""
    if "json" in f"{system}\n{user}".lower():
        return system
    return f"{system.rstrip()}\n\n{JSON_INSTRUCTION}".strip()


def _backoff_delay(attempt: int, retry_after: float | None) -> float:
    if retry_after is not None and retry_after >= 0:
        return min(retry_after, MAX_BACKOFF_S)
    delay = BACKOFF_BASE_S * (2**attempt)
    return float(min(delay + random.uniform(0, 1), MAX_BACKOFF_S))  # nosec B311


def _retry_after_seconds(headers: Any) -> float | None:
    if not headers:
        return None
    try:
        value = headers.get("retry-after")
    except AttributeError:
        return None
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


class OpenAIResearchLLM:
    """``LLMPort`` over the OpenAI chat completions API.

    Parameters
    ----------
    client
        An ``openai.OpenAI`` client, ideally created with ``max_retries=0``
        since this class retries itself.
    model
        Chat model name.
    max_retries
        Retries after the first attempt for transient errors.
    sleep
        Sleep function, injectable for tests.
    """

    def __init__(
        self,
        *,
        client: Any,
        model: str,
        max_retries: int = MAX_RETRIES,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._client = client
        self.model = model
        self._max_retries = max_retries
        self._sleep = sleep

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
        import openai

        retryable = (
            openai.RateLimitError,
            openai.APITimeoutError,
            openai.APIConnectionError,
            openai.InternalServerError,
        )
        request: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
        }
        if max_tokens:
            request["max_completion_tokens"] = int(max_tokens)
        if json_mode:
            request["response_format"] = {"type": "json_object"}

        attempt = 0
        while True:
            try:
                response = self._client.chat.completions.create(**request)
                break
            except retryable as exc:
                quota = getattr(exc, "code", None) == "insufficient_quota"
                if quota or attempt >= self._max_retries:
                    raise LLMServiceError(_openai_message(exc)) from exc
                response_headers = getattr(
                    getattr(exc, "response", None), "headers", None
                )
                delay = _backoff_delay(
                    attempt, _retry_after_seconds(response_headers)
                )
                logger.warning(
                    "OpenAI call failed (%s); retry %d/%d in %.1fs.",
                    type(exc).__name__,
                    attempt + 1,
                    self._max_retries,
                    delay,
                )
                self._sleep(delay)
                attempt += 1
            except openai.APIError as exc:
                raise LLMServiceError(_openai_message(exc)) from exc

        if not response.choices:
            raise LLMServiceError("The language model returned no answer.")
        choice = response.choices[0]
        return choice.message.content or "", choice.finish_reason or ""


def _openai_message(exc: Exception) -> str:
    import openai

    if isinstance(exc, openai.AuthenticationError):
        return "The language model rejected the API key (OPENAI_API_KEY)."
    if isinstance(exc, openai.RateLimitError):
        if getattr(exc, "code", None) == "insufficient_quota":
            return "The language model account has no quota left."
        return (
            "The language model is rate-limited; try again in a few minutes."
        )
    if isinstance(exc, (openai.APITimeoutError, openai.APIConnectionError)):
        return "The language model could not be reached."
    if isinstance(exc, openai.InternalServerError):
        return "The language model is unavailable (server error)."
    if isinstance(exc, (openai.NotFoundError, openai.BadRequestError)):
        return f"The language model rejected the request: {exc}"
    return f"The language model failed: {exc}"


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
    session
        A ``requests``-compatible session, injectable for tests.
    """

    def __init__(
        self,
        *,
        model: str,
        base_url: str,
        api_key: str,
        verify_ssl: bool,
        timeout: float = REQUEST_TIMEOUT_S,
        max_retries: int = MAX_RETRIES,
        session: Any | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        import requests

        self.model = model
        self._url = f"{base_url.rstrip('/')}/ollama/api/chat"
        self._headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        self._verify = verify_ssl
        self._timeout = timeout
        self._max_retries = max_retries
        self._session = session if session is not None else requests.Session()
        self._sleep = sleep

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
        import requests

        payload: dict[str, Any] = {
            "model": self.model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": False,
            "options": {
                "temperature": temperature,
                "num_ctx": HACTAR_NUM_CTX,
                "num_predict": int(max_tokens or HACTAR_DEFAULT_NUM_PREDICT),
            },
        }
        if json_mode:
            payload["format"] = "json"

        attempt = 0
        while True:
            transient: str | None = None
            retry_after: float | None = None
            try:
                response = self._session.post(
                    self._url,
                    headers=self._headers,
                    json=payload,
                    verify=self._verify,
                    timeout=self._timeout,
                )
            except (requests.ConnectionError, requests.Timeout) as exc:
                transient = f"Hactar could not be reached ({exc})."
            else:
                status = response.status_code
                if status == 429 or status >= 500:
                    transient = f"Hactar answered HTTP {status}."
                    retry_after = _retry_after_seconds(response.headers)
                elif status in (401, 403):
                    raise LLMServiceError(
                        "Hactar rejected the API key (HACTAR_API_KEY)."
                    )
                elif status >= 400:
                    raise LLMServiceError(
                        f"Hactar rejected the request (HTTP {status}): "
                        f"{response.text[:300]}"
                    )
            if transient is None:
                break
            if attempt >= self._max_retries:
                raise LLMServiceError(
                    f"The language model is unavailable: {transient}"
                )
            delay = _backoff_delay(attempt, retry_after)
            logger.warning(
                "%s Retry %d/%d in %.1fs.",
                transient,
                attempt + 1,
                self._max_retries,
                delay,
            )
            self._sleep(delay)
            attempt += 1

        try:
            data = response.json()
        except ValueError as exc:
            raise LLMServiceError(
                "Hactar returned a reply that is not JSON."
            ) from exc
        message = data.get("message") if isinstance(data, dict) else None
        if not isinstance(message, dict):
            raise LLMServiceError("Hactar returned no message.")
        return str(message.get("content") or ""), str(
            data.get("done_reason") or ""
        )


def build_research_llm() -> OpenAIResearchLLM | HactarResearchLLM:
    """Return the configured ``LLMPort`` for the research engine.

    Hactar when ``USE_HACTAR_LLM`` is set, OpenAI otherwise.

    Raises
    ------
    LLMConfigurationError
        When the selected backend has no API key.
    """
    if getattr(settings, "USE_HACTAR_LLM", False):
        api_key = str(getattr(settings, "HACTAR_API_KEY", "") or "")
        if not api_key:
            raise LLMConfigurationError(
                "The language model is not configured: USE_HACTAR_LLM is on "
                "but HACTAR_API_KEY is empty."
            )
        return HactarResearchLLM(
            model=str(settings.RESEARCH_HACTAR_MODEL),
            base_url=str(settings.HACTAR_BASE_URL),
            api_key=api_key,
            verify_ssl=bool(settings.HACTAR_VERIFY_SSL),
        )

    api_key = str(getattr(settings, "OPENAI_API_KEY", "") or "")
    if not api_key:
        raise LLMConfigurationError(
            "The language model is not configured: OPENAI_API_KEY is empty."
        )
    from openai import OpenAI

    client = OpenAI(api_key=api_key, timeout=REQUEST_TIMEOUT_S, max_retries=0)
    return OpenAIResearchLLM(
        client=client, model=str(settings.RESEARCH_LLM_MODEL)
    )
