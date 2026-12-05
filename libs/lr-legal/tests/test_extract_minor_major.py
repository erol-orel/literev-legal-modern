from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from lr_legal import (
    normalize_text,
    openai_llm_call,
    pack_chunks,
    split_sentences_fr_legal,
)


def test_normalize_text_merges_wrapped_lines() -> None:
    normalized = normalize_text(
        "Premiere ligne sans point\nseconde ligne.\nTroisieme ligne."
    )

    assert normalized == (
        "Premiere ligne sans point seconde ligne. Troisieme ligne."
    )


def test_split_sentences_fr_legal_handles_abbreviations() -> None:
    sentences = split_sentences_fr_legal(
        "Selon l'art. 5 CPC. La demande est admise."
    )

    assert len(sentences) == 2
    assert sentences[0] == "Selon l'art. 5 CPC."
    assert sentences[1] == "La demande est admise."


def test_pack_chunks_groups_sentences() -> None:
    chunks = pack_chunks(
        ["Premiere phrase.", "Deuxieme phrase."],
        max_tokens=40,
        overlap_tokens=0,
    )

    assert chunks
    assert "Premiere phrase." in chunks[0]


class _FakeClient:
    """Captures the chat request and replies with an empty JSON object."""

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **kwargs: Any) -> SimpleNamespace:
        self.requests.append(kwargs)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="{}"))]
        )


def test_openai_llm_call_adds_the_callers_request_options() -> None:
    client = _FakeClient()

    reply = openai_llm_call(
        "sys",
        "user",
        client=client,
        model="gpt-6.2-sol",
        request_options={"reasoning_effort": "low"},
    )

    assert reply == "{}"
    assert client.requests == [
        {
            "model": "gpt-6.2-sol",
            "messages": [
                {"role": "system", "content": "sys"},
                {"role": "user", "content": "user"},
            ],
            "reasoning_effort": "low",
            "response_format": {"type": "json_object"},
        }
    ]


def test_openai_llm_call_without_options_sends_no_sampling_parameter() -> None:
    client = _FakeClient()

    openai_llm_call(
        "sys", "user", client=client, model="gpt-4.1-mini", json_only=False
    )

    assert set(client.requests[0]) == {"model", "messages"}
