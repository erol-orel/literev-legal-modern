"""Convert a natural-language question into a boolean query with an LLM.

The model only names the legal concepts of the question and their terms in
each requested language (:func:`lr_query.concepts.concept_prompt`); the
query itself is built deterministically from that reply
(:func:`lr_query.concepts.build_boolean_query`). Pure Python, no Django.
"""

from __future__ import annotations

import logging

from collections.abc import Iterable, Mapping
from typing import Any

import litellm

from .concepts import (
    BooleanQuery,
    build_boolean_query,
    concept_prompt,
    normalize_languages,
    parse_concepts,
)

logger = logging.getLogger(__name__)

# Seconds the model call may take by default: the conversion runs in a web
# request, which must answer while the browser still waits.
DEFAULT_TIMEOUT_S = 90.0


def convert_nl_to_boolean(
    text: str,
    *,
    languages: Iterable[str],
    model_name: str,
    base_url: str | None = None,
    api_key: str | None = None,
    json_mode: bool = False,
    request_options: Mapping[str, Any] | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> BooleanQuery:
    """Convert a legal question into a boolean query over ``languages``.

    Parameters
    ----------
    text
        The question, in French, German or Italian.
    languages
        Languages of the decisions to find (``fr``, ``de``, ``it``): each
        concept gets its terms in every one of them.
    model_name
        litellm model name, e.g. ``openai/gpt-6.1-terra``.
    base_url
        API base of an OpenAI-compatible server (Hactar), if any.
    api_key
        API key of the model provider.
    json_mode
        Ask the provider for a JSON object (``response_format``); only for
        providers that support it (OpenAI). The reply is parsed leniently
        either way.
    request_options
        The options of the request that depend on the model (output cap,
        ``temperature``, ``reasoning_effort``), chosen by the caller for
        ``model_name``; added to the litellm call as given, and named in
        ``allowed_openai_params`` so that a litellm release older than the
        model sends them instead of refusing them. The reply needs about
        2,000 tokens.
    timeout_s
        Seconds to wait for the reply; the call is not retried, so a hung
        provider fails within this time.

    Returns
    -------
    BooleanQuery
        The query, the concepts it was built from and its languages.

    Raises
    ------
    RuntimeError
        When the model cannot be reached or fails.
    lr_query.concepts.ConceptQueryError
        When the reply cannot be turned into a query.
    """
    codes = normalize_languages(languages)
    kwargs: dict[str, Any] = {
        "model": model_name,
        "messages": [
            {"role": "system", "content": concept_prompt(codes)},
            {"role": "user", "content": text},
        ],
        **(request_options or {}),
        "timeout": timeout_s,
        "num_retries": 0,
    }
    if request_options:
        # litellm checks each option against its own model table, which
        # lags new models (litellm 1.97 refuses reasoning_effort for
        # gpt-6.x); the caller already chose these options for the model.
        kwargs["allowed_openai_params"] = sorted(request_options)
    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}
    if base_url:
        kwargs["api_base"] = base_url
    if api_key:
        kwargs["api_key"] = api_key

    try:
        response = litellm.completion(**kwargs)
        reply = str(response.choices[0].message.content or "")
    except Exception as error:
        logger.exception("Error generating boolean query")
        raise RuntimeError(
            "Failed to convert natural language to boolean query."
        ) from error

    return build_boolean_query(parse_concepts(reply, codes), codes)
