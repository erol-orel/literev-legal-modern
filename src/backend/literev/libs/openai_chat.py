"""The model-dependent part of an OpenAI chat completions request.

OpenAI's chat models do not accept the same request (Chat Completions,
checked against the API in December 2026):

=========================  ============  =========================  ===========  ======================
model                      max_tokens    max_completion_tokens      temperature  reasoning_effort
=========================  ============  =========================  ===========  ======================
gpt-4.1-mini               accepted      accepted                   accepted     rejected
gpt-5.4-mini               rejected      accepted                   accepted     accepted, incl. none
gpt-5.5, gpt-6-luna,       rejected      accepted                   rejected     accepted, incl. none
gpt-6.1-terra
gpt-6.2-sol, gpt-6.2-astra rejected      accepted                   rejected     low to max, not none
=========================  ============  =========================  ===========  ======================

:func:`chat_request_options` builds the part of a request that depends on
the model, so every chat call of the app works with any of them:

- the output cap is always sent as ``max_completion_tokens``;
- ``temperature`` is sent only to the models named by
  ``OPENAI_TEMPERATURE_MODEL_PREFIXES`` (gpt-4, gpt-3.5, ...). Every other
  model, a model released after this list included, is treated as a
  reasoning model and gets no ``temperature``: the request every model
  accepts;
- ``reasoning_effort`` is sent only to reasoning models, and only when one is
  configured. ``none`` is sent only to the models known to accept it
  (:data:`NO_REASONING_MODEL_PREFIXES`); elsewhere it is left out and the
  model reasons at its default effort;
- ``max_completion_tokens`` also counts the reasoning tokens, so a reasoning
  model gets :func:`reasoning_headroom_tokens` on top of the visible output
  the caller asked for: a tight cap would otherwise leave an empty or cut
  reply (``finish_reason`` "length").

JSON mode (``response_format={"type": "json_object"}``) works with all the
models above and is left to the callers.
"""

from __future__ import annotations

from typing import Any, Sequence

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured

# The reasoning efforts checked against the API (see the table above).
REASONING_EFFORTS = ("none", "low", "medium", "high", "xhigh", "max")
# Reasoning models that accept ``reasoning_effort="none"`` (checked against
# the API); "none" is left out for every other model.
NO_REASONING_MODEL_PREFIXES = (
    "gpt-5.4-mini",
    "gpt-5.5",
    "gpt-6-luna",
    "gpt-6.1-terra",
)
# Seconds a web request may spend waiting for model replies, all its calls
# together. gunicorn's threaded workers (containers/literev/scripts/start.sh)
# do not end a long request, so without this bound a slow or hung provider
# would hold a server thread for the SDK's 600 s and retries, long after the
# browser gave up. A request-path call gets this budget (or its share of it)
# as its timeout and is not retried, so the endpoint answers « service
# unavailable » instead; Celery tasks keep the providers' longer defaults.
WEB_REQUEST_LLM_BUDGET_S = 90.0
# Tokens a reasoning model may spend thinking, per effort, on top of the
# visible output; the model's default effort gets the "medium" headroom.
REASONING_HEADROOM_TOKENS = {
    "low": 8192,
    "medium": 16384,
    "high": 32768,
    "xhigh": 65536,
    "max": 65536,
}
DEFAULT_REASONING_HEADROOM_TOKENS = REASONING_HEADROOM_TOKENS["medium"]
# Upper bound of ``max_completion_tokens``: the output limit of OpenAI's
# reasoning models (128,000 tokens for the gpt-5 family).
MAX_COMPLETION_TOKENS = 128000


def _base_name(model: str) -> str:
    """``model`` without a provider prefix (``openai/``), lower case."""
    return model.rsplit("/", 1)[-1].strip().lower()


def _starts_with_any(name: str, prefixes: Sequence[str]) -> bool:
    return any(
        name.startswith(prefix.strip().lower())
        for prefix in prefixes
        if prefix.strip()
    )


def check_reasoning_effort(value: str) -> str:
    """Return the reasoning effort ``value``, normalised.

    Parameters
    ----------
    value
        A reasoning effort (:data:`REASONING_EFFORTS`), or ``""`` for the
        model's default.

    Returns
    -------
    str
        ``value`` stripped and in lower case.

    Raises
    ------
    ValueError
        When ``value`` is not a known effort.
    """
    effort = value.strip().lower()
    if effort and effort not in REASONING_EFFORTS:
        raise ValueError(
            f"Unknown reasoning effort {value!r}; expected one of "
            f"{', '.join(REASONING_EFFORTS)} or empty."
        )
    return effort


def accepts_temperature(
    model: str, temperature_prefixes: Sequence[str]
) -> bool:
    """Whether ``model`` takes ``temperature`` (and no ``reasoning_effort``).

    Parameters
    ----------
    model
        Model name, with or without a provider prefix (``openai/``).
    temperature_prefixes
        Name prefixes of the models that take ``temperature``
        (``OPENAI_TEMPERATURE_MODEL_PREFIXES``).

    Returns
    -------
    bool
        ``True`` for a model named by one of the prefixes; ``False`` for
        every other model, which is treated as a reasoning model.
    """
    return _starts_with_any(_base_name(model), temperature_prefixes)


def _temperature_prefixes(value: Sequence[str] | None) -> Sequence[str]:
    if value is None:
        return tuple(settings.OPENAI_TEMPERATURE_MODEL_PREFIXES)
    return value


def _effective_effort(
    model: str, reasoning_effort: str | None
) -> tuple[str, bool]:
    """The effort to send to a reasoning model, and whether it reasons."""
    effort = check_reasoning_effort(
        str(settings.CHAT_REASONING_EFFORT)
        if reasoning_effort is None
        else reasoning_effort
    )
    if effort == "none":
        if _starts_with_any(_base_name(model), NO_REASONING_MODEL_PREFIXES):
            return "none", False
        return "", True
    return effort, True


def reasoning_headroom_tokens(
    model: str,
    *,
    reasoning_effort: str | None = None,
    temperature_prefixes: Sequence[str] | None = None,
) -> int:
    """Tokens ``model`` may spend reasoning before its visible reply.

    Parameters
    ----------
    model
        Model name.
    reasoning_effort
        The configured effort; ``None`` reads ``CHAT_REASONING_EFFORT``.
    temperature_prefixes
        ``None`` reads ``OPENAI_TEMPERATURE_MODEL_PREFIXES``.

    Returns
    -------
    int
        0 for a model that does not reason (a temperature model, or
        ``none`` on a model that accepts it), else the headroom of the
        effort (:data:`REASONING_HEADROOM_TOKENS`).

    Raises
    ------
    ValueError
        When the effort is unknown.
    """
    if accepts_temperature(model, _temperature_prefixes(temperature_prefixes)):
        return 0
    effort, reasons = _effective_effort(model, reasoning_effort)
    if not reasons:
        return 0
    return REASONING_HEADROOM_TOKENS.get(
        effort, DEFAULT_REASONING_HEADROOM_TOKENS
    )


def chat_request_options(
    model: str,
    *,
    max_tokens: int | None = None,
    temperature: float | None = None,
    reasoning_effort: str | None = None,
    temperature_prefixes: Sequence[str] | None = None,
) -> dict[str, Any]:
    """The options of a chat request that ``model`` accepts.

    Parameters
    ----------
    model
        Model name, with or without a provider prefix (``openai/``).
    max_tokens
        Cap on the visible output, if any. Sent as
        ``max_completion_tokens``, plus the reasoning headroom for a
        reasoning model (at most :data:`MAX_COMPLETION_TOKENS`).
    temperature
        Sampling temperature, sent only to the models that take one.
    reasoning_effort
        ``""`` for the model's default; ``None`` reads
        ``CHAT_REASONING_EFFORT``. Sent only to reasoning models.
    temperature_prefixes
        Name prefixes of the models that take ``temperature``; ``None``
        reads ``OPENAI_TEMPERATURE_MODEL_PREFIXES``.

    Returns
    -------
    dict[str, Any]
        Some of ``max_completion_tokens``, ``temperature`` and
        ``reasoning_effort``, to add to the request's ``model`` and
        ``messages``.

    Raises
    ------
    ValueError
        When the reasoning effort is unknown.
    """
    prefixes = _temperature_prefixes(temperature_prefixes)
    options: dict[str, Any] = {}
    if accepts_temperature(model, prefixes):
        if temperature is not None:
            options["temperature"] = temperature
    else:
        effort, _ = _effective_effort(model, reasoning_effort)
        if effort:
            options["reasoning_effort"] = effort
    if max_tokens:
        headroom = reasoning_headroom_tokens(
            model,
            reasoning_effort=reasoning_effort,
            temperature_prefixes=prefixes,
        )
        options["max_completion_tokens"] = min(
            int(max_tokens) + headroom, MAX_COMPLETION_TOKENS
        )
    return options


def chat_model_request(
    *, max_tokens: int | None = None, temperature: float | None = None
) -> dict[str, Any]:
    """``CHAT_MODEL`` and the options it accepts, for a chat request.

    Parameters
    ----------
    max_tokens
        Cap on the visible output, if any.
    temperature
        Sampling temperature, for the models that take one.

    Returns
    -------
    dict[str, Any]
        ``model`` plus :func:`chat_request_options` for ``CHAT_MODEL`` and
        ``CHAT_REASONING_EFFORT``; add ``messages`` (and
        ``response_format``) and pass it to ``chat.completions.create``.
    """
    model = str(settings.CHAT_MODEL)
    return {
        "model": model,
        **chat_request_options(
            model, max_tokens=max_tokens, temperature=temperature
        ),
    }


def check_settings() -> None:
    """Refuse an unknown ``CHAT_REASONING_EFFORT`` or research effort.

    Called when the app starts, so a typo stops every process at once
    instead of failing each model call.

    Raises
    ------
    ImproperlyConfigured
        When one of the reasoning-effort settings is not a known effort.
    """
    for name in ("CHAT_REASONING_EFFORT", "RESEARCH_LLM_REASONING_EFFORT"):
        try:
            check_reasoning_effort(str(getattr(settings, name)))
        except ValueError as exc:
            raise ImproperlyConfigured(f"{name}: {exc}") from exc
