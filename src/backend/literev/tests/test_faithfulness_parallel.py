"""Unit tests for parallel faithfulness scoring (``compute_faithfulness_scores``).

Network/DB-free: the LLM scorer and the on-disk faithfulness cache are mocked,
so the tests assert only on the scoring/cache logic and that cached results
skip the LLM entirely.
"""

from __future__ import annotations

from unittest import mock

from literev.libs import rag_pdf


class _FakeRagDoc:
    """Minimal stand-in for a ProjectDocumentRAG row (no DB)."""

    def __init__(
        self, pk: int, document_id: int, answer: str, citation_context: list
    ) -> None:
        self.pk = pk
        self.document_id = document_id
        self.answer = answer
        self.citation_context = citation_context


async def _fake_score(query: str, answer: str, citation: list) -> float:
    return {"a": 0.5, "b": 0.9}[answer]


def test_parallel_cache_miss_computes_and_caches() -> None:
    docs = [
        _FakeRagDoc(1, 10, "a", ["ctx-a"]),
        _FakeRagDoc(2, 20, "b", ["ctx-b"]),
    ]
    saved: dict = {}
    with (
        mock.patch.object(rag_pdf, "get_faithfulness_score", new=_fake_score),
        mock.patch.object(rag_pdf.FAITH_CACHE, "load", return_value=None),
        mock.patch.object(
            rag_pdf.FAITH_CACHE,
            "save",
            side_effect=lambda key, value: saved.__setitem__(key, value),
        ),
    ):
        result = rag_pdf.compute_faithfulness_scores("q", docs)

    assert result == {1: 0.5, 2: 0.9}
    # Both misses were written back to the cache.
    assert len(saved) == 2


def test_cache_hit_skips_the_llm() -> None:
    docs = [_FakeRagDoc(3, 30, "a", ["ctx"])]
    called = False

    async def _should_not_run(*args: object, **kwargs: object) -> float:
        nonlocal called
        called = True
        return 0.0

    with (
        mock.patch.object(
            rag_pdf, "get_faithfulness_score", new=_should_not_run
        ),
        mock.patch.object(
            rag_pdf.FAITH_CACHE, "load", return_value={"score": 0.7}
        ),
        mock.patch.object(rag_pdf.FAITH_CACHE, "save") as save,
    ):
        result = rag_pdf.compute_faithfulness_scores("q", docs)

    assert result == {3: 0.7}
    assert called is False
    save.assert_not_called()


def test_empty_input_is_noop() -> None:
    assert rag_pdf.compute_faithfulness_scores("q", []) == {}


def test_section_answer_is_scored_against_the_chunks_it_was_given() -> None:
    doc = _FakeRagDoc(
        4,
        40,
        '{"Examen des faits": "Le bail a été résilié.", '
        '"Analyse juridique (subsomption)": ["La Cour retient", "le congé"], '
        '"Décision finale": ""}',
        {
            "Majeure": ["règle"],
            "Mineure-Faits": ["fait 1", "fait 2"],
            "Mineure-Subsommation": ["motif"],
            "Conclusion": [],
        },
    )

    sample = rag_pdf.section_faithfulness_input(doc)  # type: ignore[arg-type]

    assert sample.pk == 4
    assert sample.document_id == 40
    assert sample.answer == (
        "Examen des faits: Le bail a été résilié.\n"
        "Analyse juridique (subsomption): La Cour retient\nle congé"
    )
    # The Majeure is not shown to the model, so it is not its context either.
    assert sample.citation_context == ["fait 1", "fait 2", "motif"]


def test_section_answer_that_is_not_json_gives_an_empty_answer() -> None:
    doc = _FakeRagDoc(5, 50, "No relevant context was found.", {})

    sample = rag_pdf.section_faithfulness_input(doc)  # type: ignore[arg-type]

    assert sample.answer == ""
    assert sample.citation_context == []


def test_section_generator_saves_the_scores() -> None:
    docs = [
        mock.MagicMock(pk=7, document_id=70, answer="{}", citation_context={})
    ]
    generator = rag_pdf.CustomRagAnswersGenerator.__new__(
        rag_pdf.CustomRagAnswersGenerator
    )
    generator.project_rag = mock.MagicMock(query="q")
    with mock.patch.object(
        rag_pdf, "compute_faithfulness_scores", return_value={7: 0.75}
    ) as compute:
        generator.save_faithfulness_scores(docs)

    assert compute.call_args.args[0] == "q"
    assert docs[0].confidence_score == 0.75
    docs[0].save.assert_called_once_with(update_fields=["confidence_score"])
