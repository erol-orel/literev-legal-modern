"""Unit tests for the embedding engines in ``literev.libs.embeddings``.

These are network-free: the OpenAI and Hactar backends are mocked so the tests
assert only on *which* engine is chosen and *how* the Hactar request is shaped.
"""

from __future__ import annotations

from unittest import mock

from django.test import override_settings

from literev.libs import embeddings, openai_client


@override_settings(
    HACTAR_BASE_URL="https://hactar.example/",
    HACTAR_API_KEY="secret-token",
    HACTAR_EMBED_MODEL="mxbai-embed-large:latest",
    HACTAR_VERIFY_SSL=False,
)
def test_hactar_embed_request_shape() -> None:
    fake_response = mock.Mock()
    fake_response.json.return_value = {"embeddings": [[0.1, 0.2, 0.3]]}
    fake_response.raise_for_status.return_value = None

    with mock.patch.object(
        embeddings.requests, "post", return_value=fake_response
    ) as post:
        result = embeddings.hactar_embed(["bonjour"])

    assert result == [[0.1, 0.2, 0.3]]
    post.assert_called_once()
    _, kwargs = post.call_args
    # Trailing slash on the base URL must be collapsed, not doubled.
    assert post.call_args[0][0] == "https://hactar.example/ollama/api/embed"
    assert kwargs["json"] == {
        "model": "mxbai-embed-large:latest",
        "input": ["bonjour"],
    }
    assert kwargs["headers"]["Authorization"] == "Bearer secret-token"
    assert kwargs["verify"] is False


@override_settings(HACTAR_BASE_URL="https://hactar.example")
def test_hactar_embed_rejects_unexpected_payload() -> None:
    fake_response = mock.Mock()
    fake_response.json.return_value = {"unexpected": "shape"}
    fake_response.raise_for_status.return_value = None

    with mock.patch.object(
        embeddings.requests, "post", return_value=fake_response
    ):
        try:
            embeddings.hactar_embed(["x"])
        except ValueError:
            pass
        else:  # pragma: no cover - defensive
            raise AssertionError("expected ValueError on unexpected payload")


def test_embed_texts_routes_hactar() -> None:
    with (
        mock.patch.object(
            embeddings, "hactar_embed", return_value=[[9.0, 9.0]]
        ) as hactar,
        mock.patch.object(embeddings, "openai_client") as openai,
    ):
        vectors = embeddings.embed_texts(["q"], "hactar")

    assert vectors == [[9.0, 9.0]]
    hactar.assert_called_once_with(["q"])
    openai.embeddings.create.assert_not_called()


def test_embed_texts_routes_openai() -> None:
    fake_openai_response = mock.Mock()
    fake_openai_response.data = [mock.Mock(embedding=[1.0, 2.0])]

    with (
        mock.patch.object(embeddings, "hactar_embed") as hactar,
        mock.patch.object(embeddings, "openai_client") as openai,
    ):
        openai.embeddings.create.return_value = fake_openai_response
        vectors = embeddings.embed_texts(["q"], "openai")

    assert vectors == [[1.0, 2.0]]
    hactar.assert_not_called()
    openai.embeddings.create.assert_called_once()


def test_embed_texts_empty_is_noop() -> None:
    assert embeddings.embed_texts([], "hactar") == []
    assert embeddings.embed_texts([], "openai") == []


def test_embed_texts_bounds_the_openai_request_when_asked() -> None:
    response = mock.Mock()
    response.data = [mock.Mock(embedding=[1.0]), mock.Mock(embedding=[2.0])]

    with mock.patch.object(embeddings, "openai_client") as openai:
        bounded = openai.with_options.return_value
        bounded.embeddings.create.return_value = response
        vectors = embeddings.embed_texts(["a", "b"], "openai", timeout=7.5)

    assert vectors == [[1.0], [2.0]]
    openai.with_options.assert_called_once_with(timeout=7.5)
    bounded.embeddings.create.assert_called_once()
    openai.embeddings.create.assert_not_called()


def test_embed_texts_passes_the_timeout_to_hactar() -> None:
    with mock.patch.object(
        embeddings, "hactar_embed", return_value=[[3.0]]
    ) as hactar:
        assert embeddings.embed_texts(["a"], "hactar", timeout=4.0) == [[3.0]]

    hactar.assert_called_once_with(["a"], timeout=4.0)


def test_a_dunder_probe_does_not_build_the_openai_client() -> None:
    """mock.patch probes « __func__ » and « _is_coroutine »: without a key,
    building the client would raise."""
    client = openai_client._LazyOpenAIClient()

    assert not hasattr(client, "__func__")
    assert not hasattr(client, "_is_coroutine")
    assert client._client is None
