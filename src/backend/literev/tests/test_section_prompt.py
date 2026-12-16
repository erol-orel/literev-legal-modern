"""The section-RAG answer prompt (``section_rag``)."""

from __future__ import annotations

from unittest import mock

from literev.libs import section_rag


def test_the_prompt_separates_the_court_from_the_parties() -> None:
    system = section_rag.PROMPTS[0]["system"]
    user = section_rag.PROMPTS[0]["user_template"]

    assert "Ne présentez jamais un argument" in system
    assert "laisse une question ouverte" in system
    assert "attribue chaque argument à son auteur" in user


def test_the_french_only_line_is_the_one_replaced() -> None:
    assert section_rag.FRENCH_ONLY in section_rag.PROMPTS[0]["system"]


def test_a_french_decision_keeps_the_prompt() -> None:
    system = section_rag.PROMPTS[0]["system"]
    with mock.patch("lr_preprocessing.detect_language", return_value="fr"):
        assert section_rag.section_system_prompt(system, "texte") == system


def test_a_german_decision_is_answered_in_german() -> None:
    system = section_rag.PROMPTS[0]["system"]
    with mock.patch("lr_preprocessing.detect_language", return_value="de"):
        prompt = section_rag.section_system_prompt(system, "Text")

    assert section_rag.FRENCH_ONLY not in prompt
    assert "strictement en allemand" in prompt
    assert "clés de l'objet JSON restent en français" in prompt


def test_detection_failure_keeps_french() -> None:
    system = section_rag.PROMPTS[0]["system"]
    with mock.patch(
        "lr_preprocessing.detect_language", side_effect=RuntimeError
    ):
        assert section_rag.section_system_prompt(system, "x") == system
