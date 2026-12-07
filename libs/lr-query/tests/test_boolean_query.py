"""The LLM call of the natural-language → boolean conversion (faked)."""

from __future__ import annotations

import json

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from lr_query import ConceptQueryError, concept_prompt, convert_nl_to_boolean

REPLY = json.dumps(
    {
        "concepts": [
            {
                "concept": "résiliation immédiate",
                "fr": ["résiliation immédiate"],
                "de": ["fristlose Kündigung"],
                "it": ["disdetta immediata"],
            },
            {
                "concept": "justes motifs",
                "fr": ["justes motifs"],
                "de": ["wichtigen Gründen"],
                "it": ["cause gravi"],
            },
        ]
    },
    ensure_ascii=False,
)


def _reply(content: Any) -> MagicMock:
    response = MagicMock()
    response.choices[0].message.content = content
    return response


@patch("lr_query.boolean_query.litellm")
def test_builds_the_query_from_the_reply(litellm: MagicMock) -> None:
    litellm.completion.return_value = _reply(REPLY)

    result = convert_nl_to_boolean(
        "Licenciement immédiat pour justes motifs",
        languages=["de", "fr"],
        model_name="openai/gpt-4.1-mini",
    )

    assert result.languages == ("fr", "de")
    assert result.query == (
        '("résiliation immédiate" OR "fristlose Kündigung")'
        ' AND ("justes motifs" OR "wichtigen Gründen")'
    )
    assert [c.label for c in result.concepts] == [
        "résiliation immédiate",
        "justes motifs",
    ]


@patch("lr_query.boolean_query.litellm")
def test_openai_call_asks_for_json(litellm: MagicMock) -> None:
    litellm.completion.return_value = _reply(REPLY)

    convert_nl_to_boolean(
        "question",
        languages=["fr"],
        model_name="openai/gpt-6.2-sol",
        api_key="sk-test",
        json_mode=True,
        request_options={
            "max_completion_tokens": 10240,
            "reasoning_effort": "low",
        },
    )

    litellm.completion.assert_called_once_with(
        model="openai/gpt-6.2-sol",
        messages=[
            {"role": "system", "content": concept_prompt(["fr"])},
            {"role": "user", "content": "question"},
        ],
        max_completion_tokens=10240,
        reasoning_effort="low",
        allowed_openai_params=["max_completion_tokens", "reasoning_effort"],
        response_format={"type": "json_object"},
        api_key="sk-test",
    )


@patch("lr_query.boolean_query.litellm")
def test_no_request_options_sends_only_model_and_messages(
    litellm: MagicMock,
) -> None:
    litellm.completion.return_value = _reply(REPLY)

    convert_nl_to_boolean(
        "question", languages=["fr"], model_name="openai/gpt-4.1-mini"
    )

    assert set(litellm.completion.call_args.kwargs) == {"model", "messages"}


@patch("lr_query.boolean_query.litellm")
def test_hactar_call_uses_its_base_url_without_json_mode(
    litellm: MagicMock,
) -> None:
    litellm.completion.return_value = _reply(f"```json\n{REPLY}\n```")

    result = convert_nl_to_boolean(
        "test input",
        languages=["fr", "de", "it"],
        model_name="openai/mistral-small3.1:24b",
        base_url="http://legal-literev.unige.ch/hactar/api",
        api_key="test-key",
    )

    kwargs = litellm.completion.call_args.kwargs
    assert kwargs["api_base"] == "http://legal-literev.unige.ch/hactar/api"
    assert kwargs["api_key"] == "test-key"
    assert "response_format" not in kwargs
    assert kwargs["messages"][0]["content"] == concept_prompt(
        ["fr", "de", "it"]
    )
    assert "cause gravi" in result.query


@patch("lr_query.boolean_query.litellm")
def test_model_failure_raises_runtime_error(litellm: MagicMock) -> None:
    litellm.completion.side_effect = ConnectionError("hactar is down")

    with pytest.raises(RuntimeError, match="Failed to convert"):
        convert_nl_to_boolean(
            "test", languages=["fr"], model_name="openai/gpt-4.1-mini"
        )


@pytest.mark.parametrize("content", [None, "", "AND (", '{"concepts": []}'])
@patch("lr_query.boolean_query.litellm")
def test_unusable_reply_raises_concept_error(
    litellm: MagicMock, content: Any
) -> None:
    litellm.completion.return_value = _reply(content)

    with pytest.raises(ConceptQueryError):
        convert_nl_to_boolean(
            "test", languages=["fr"], model_name="openai/gpt-4.1-mini"
        )
