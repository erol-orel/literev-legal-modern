"""The language-independent vectors of a multilingual corpus's map."""

from __future__ import annotations

from unittest.mock import patch

import numpy as np

from literev.libs import document_vectors as dv

EMBED = "literev.libs.document_vectors.embed_texts"


def test_a_corpus_is_multilingual_from_a_tenth_in_a_second_language() -> None:
    assert not dv.is_multilingual(["fr"] * 20)
    assert not dv.is_multilingual(["fr"] * 19 + ["de"])
    assert dv.is_multilingual(["fr"] * 18 + ["de"] * 2)
    # Unknown languages are left out.
    assert not dv.is_multilingual(["fr"] * 5 + [""] * 5)


def test_centring_takes_out_each_languages_mean() -> None:
    # Two themes (x, y), each written in two languages (offset +10 on z).
    vectors = np.array(
        [[1, 0, 0], [0, 1, 0], [1, 0, 10], [0, 1, 10]], dtype=float
    )
    centred = dv.centre_languages(vectors, ["fr", "fr", "de", "de"])
    assert np.allclose(np.linalg.norm(centred, axis=1), 1)
    # The same theme in both languages is now the same vector.
    assert np.allclose(centred[0], centred[2])
    assert np.allclose(centred[1], centred[3])


def test_document_vectors_embeds_in_batches_and_centres() -> None:
    calls: list[int] = []

    def fake(texts: list[str], engine: str) -> list[list[float]]:
        calls.append(len(texts))
        assert all(len(text) <= dv.EMBED_CHARS for text in texts)
        return [[float(len(calls)), 1.0] for _ in texts]

    texts = ["x" * (dv.EMBED_CHARS + 50)] * (dv.EMBED_BATCH + 3)
    with patch(EMBED, side_effect=fake):
        vectors = dv.document_vectors(texts, ["fr"] * len(texts))
    assert calls == [dv.EMBED_BATCH, 3]
    assert vectors is not None and vectors.shape == (len(texts), 2)


def test_a_failing_engine_keeps_tf_idf() -> None:
    with patch(EMBED, side_effect=RuntimeError("down")):
        assert dv.document_vectors(["a", "b"], ["fr", "de"]) is None
    with patch(EMBED, return_value=[[1.0]]):
        assert dv.document_vectors(["a", "b"], ["fr", "de"]) is None


def test_the_clustering_task_embeds_only_a_multilingual_corpus() -> None:
    from types import SimpleNamespace

    from literev.task_clustering import _map_vectors

    french = [SimpleNamespace(language="fr", raw_document_text="t")] * 4
    with patch("literev.task_clustering.document_vectors") as vectors:
        assert _map_vectors(french) is None
        vectors.assert_not_called()
        mixed = [
            *french,
            SimpleNamespace(language="de", raw_document_text="t"),
        ]
        _map_vectors(mixed)
        vectors.assert_called_once()
