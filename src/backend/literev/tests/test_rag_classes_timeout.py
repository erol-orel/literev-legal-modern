"""Hactar chat requests of the project RAG are bounded in time."""

from __future__ import annotations

from unittest import mock

from literev.libs import rag_classes


def test_every_hactar_chat_request_has_a_timeout(settings) -> None:
    settings.HACTAR_BASE_URL = "https://hactar.example"
    reply = mock.MagicMock()
    reply.json.return_value = {"message": {"content": "Réponse"}}
    with (
        mock.patch.object(rag_classes.requests, "get"),
        mock.patch.object(
            rag_classes.requests, "post", return_value=reply
        ) as post,
    ):
        for system_message in ("Système", ""):
            generator = rag_classes.HactarGen(
                api_key="key",
                model_name="model",
                system_message=system_message,
                prompt_template="{query} {context}",
            )
            generator.generate("Question ?", ["Contexte."])
    assert post.call_count == 2
    for call in post.call_args_list:
        assert call.kwargs["timeout"] == rag_classes.CHAT_TIMEOUT_S
