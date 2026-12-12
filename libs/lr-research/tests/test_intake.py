"""The key questions asked before a research, and the answers joined to it."""

from __future__ import annotations

from typing import Any

import pytest

from lr_research import key_questions, question_with_facts
from lr_research.intake import KEY_QUESTIONS_SYSTEM, MAX_KEY_QUESTIONS

G1 = (
    "Éventuelle indemnisation d'une prostituée qui a fait 4,5 mois de "
    "détention préventive à Genève : sur quelles bases, pour quels montants, "
    "avec quels risques et dans quels délais ?"
)


class ScriptedLLM:
    """Returns the scripted replies in order, recording the prompts."""

    def __init__(self, *replies: Any) -> None:
        self.replies = list(replies)
        self.calls: list[tuple[str, str]] = []

    def complete_json(self, *, system: str, user: str, **_: Any) -> Any:
        self.calls.append((system, user))
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply

    def complete_text(self, *, system: str, user: str, **_: Any) -> str:
        raise AssertionError


def _questions(count: int) -> dict[str, Any]:
    return {
        "questions": [
            {"question": f"Question {n} ?", "why": f"Enjeu {n}"}
            for n in range(count)
        ]
    }


def test_the_model_lists_the_key_facts_to_ask() -> None:
    llm = ScriptedLLM(
        {
            "questions": [
                {
                    "question": "Comment la procédure s'est-elle terminée ?",
                    "why": "le droit à l'indemnité",
                },
                "Quels étaient ses revenus mensuels ?",
                {"question": "Quels étaient ses revenus mensuels ?"},
                {"question": "", "why": "vide"},
                {"question": "Quand la décision a-t-elle été notifiée ?"},
                42,
            ]
        }
    )
    assert key_questions(G1, llm) == [
        {
            "question": "Comment la procédure s'est-elle terminée ?",
            "why": "le droit à l'indemnité",
        },
        {"question": "Quels étaient ses revenus mensuels ?", "why": ""},
        {"question": "Quand la décision a-t-elle été notifiée ?", "why": ""},
    ]
    system, user = llm.calls[0]
    assert system == KEY_QUESTIONS_SYSTEM
    assert G1 in user


def test_at_most_five_questions_are_kept() -> None:
    questions = key_questions(G1, ScriptedLLM(_questions(8)))
    assert len(questions) == MAX_KEY_QUESTIONS


def test_too_few_questions_are_asked_again_then_refused() -> None:
    llm = ScriptedLLM(_questions(2), _questions(4))
    assert len(key_questions(G1, llm)) == 4
    assert len(llm.calls) == 2
    with pytest.raises(ValueError):
        key_questions(G1, ScriptedLLM(_questions(1), {"questions": "x"}))


def test_the_answers_follow_the_question_as_facts() -> None:
    text = question_with_facts(
        G1,
        [
            {
                "question": "Comment la procédure s'est-elle terminée ?",
                "answer": "  Acquittement,\n définitif ",
            },
            {"question": "Revenus mensuels ?", "answer": ""},
            {"question": "", "answer": "Détenue à Champ-Dollon"},
        ],
    )
    assert text == "\n".join(
        [
            G1,
            "",
            "Faits précisés par l'avocat :",
            "- Comment la procédure s'est-elle terminée ? — Acquittement, "
            "définitif",
            "- Détenue à Champ-Dollon",
        ]
    )


def test_the_heading_is_in_the_question_s_language() -> None:
    text = question_with_facts(
        "Entschädigung für eine ungerechtfertigte Untersuchungshaft von "
        "vier Monaten in Zürich: welche Ansprüche und Fristen?",
        [{"question": "Ausgang des Verfahrens?", "answer": "Freispruch"}],
    )
    assert "Vom Anwalt präzisierte Tatsachen:" in text


def test_without_answers_the_question_is_unchanged() -> None:
    assert question_with_facts(G1, []) == G1
    assert question_with_facts(G1, [{"question": "Q ?", "answer": " "}]) == G1
