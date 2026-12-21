"""Before the research: the key facts to ask the lawyer.

A lawyer may ask in one sentence, or first answer the few questions whose
answers change the analysis. :func:`key_questions` asks the model for them;
:func:`question_with_facts` joins the lawyer's answers to the question, so
every stage of :func:`~lr_research.pipeline.run_research` reads them as
facts the question states (the planner, the statute and amount checks, the
established facts of the memo).

A lawyer's review of the G1 dossier found the memo spending pages on what
remained to be proven (the dates, how the proceedings ended, the income,
the conditions of detention): asked before the run, those answers make the
first memo the right one.
"""

from __future__ import annotations

import re

from collections.abc import Iterable, Mapping
from typing import Any

from lr_contracts.research import LLMPort

from .i18n import guess_language
from .llm import SchemaError, as_text, call_json
from .text import fold

# Questions the lawyer is asked at most, and at least when the model has
# any: fewer than three is no intake, more than five is a form.
MAX_KEY_QUESTIONS = 5
MIN_KEY_QUESTIONS = 3
QUESTION_CHARS = 300
WHY_CHARS = 200
# Output cap of the call: five short questions and their reasons.
KEY_QUESTIONS_MAX_TOKENS = 2000

KEY_QUESTIONS_SYSTEM = """\
You are a senior Swiss litigator. A lawyer is about to research a legal \
question. Before the research, list the facts you must know from the \
lawyer: the ones whose answer changes the legal analysis, the amount, the \
time limits or the evidence the most.

Rules:
- Between three and five questions, the most decisive first.
- Each asks one fact the lawyer can answer in a few words (a date, a \
duration, an outcome, an amount, yes or no), never a legal question the \
research must answer, never a fact the question already states.
- Write in the language of the lawyer's question, plainly, without \
citing any statute or decision.
- "why": what the answer decides, in a few words (« le droit à \
l'indemnité », « le montant du tort moral », « le délai pour agir »).
- When the question asks for an amount (compensation, damages, an \
indemnity, wages or rent owed, a reduction), ask for every fact the \
calculation needs that the question does not give: the base amount it is \
computed on (the salary, the rent, the income, the value), the durations, \
dates and rates it multiplies. Without them no figure can be given.

Answer with a JSON object only:
{"questions": [{"question": "", "why": ""}]}
"""

# The heading of the lawyer's answers, in the question's language.
FACTS_HEADING = {
    "fr": "Faits précisés par l'avocat :",
    "de": "Vom Anwalt präzisierte Tatsachen:",
    "it": "Fatti precisati dall'avvocato:",
    "en": "Facts given by the lawyer:",
}

_SPACE_RE = re.compile(r"\s+")

# A question asking for an amount, on folded text (« quelles indemnités »,
# « combien », « Genugtuung », « wie viel », « risarcimento », « how
# much »).
_AMOUNT_QUESTION_RE = re.compile(
    r"\bindemni\w*|\bdommages?\b|\btort moral\b|\bmontants?\b|\bcombien\b"
    r"|\breparation\b|\bchiffr\w*|\bentschadigung\w*|\bgenugtuung\w*"
    r"|\bschadenersatz\w*|\bbetrag\w*|\bbetrage\b|\bwie ?viel\w*"
    r"|\babfindung\w*|\bbeziffer\w*|\bindennit\w*|\brisarciment\w*"
    r"|\bimporti?\b|\bquanto\b|\bammontare\b|\bcompensation\b|\bdamages\b"
    r"|\bhow much\b|\bamounts?\b"
)

# What the model is told when the question asks for an amount.
AMOUNT_NOTE = (
    "THE QUESTION ASKS FOR AN AMOUNT: among the questions, ask for the base "
    "amount the calculation needs (the salary, the rent, the income, the "
    "value) and the durations or dates it multiplies, unless the question "
    "gives them."
)


def asks_for_amount(question: str) -> bool:
    """Whether ``question`` asks for an amount (an indemnity, damages, a
    sum owed), in French, German, Italian or English."""
    return bool(_AMOUNT_QUESTION_RE.search(fold(question)))


def _validate(raw: dict[str, Any]) -> list[dict[str, str]]:
    items = raw.get("questions")
    if not isinstance(items, list):
        raise SchemaError('"questions" must be a list.')
    questions: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if isinstance(item, str):
            item = {"question": item}
        if not isinstance(item, Mapping):
            continue
        question = as_text(item.get("question"), QUESTION_CHARS)
        key = question.casefold()
        if not question or key in seen:
            continue
        seen.add(key)
        questions.append(
            {"question": question, "why": as_text(item.get("why"), WHY_CHARS)}
        )
        if len(questions) == MAX_KEY_QUESTIONS:
            break
    if len(questions) < MIN_KEY_QUESTIONS:
        raise SchemaError(
            f"Give between {MIN_KEY_QUESTIONS} and {MAX_KEY_QUESTIONS} "
            "questions."
        )
    return questions


def key_questions(question: str, llm: LLMPort) -> list[dict[str, str]]:
    """The facts to ask the lawyer before researching ``question``.

    Parameters
    ----------
    question
        The lawyer's question.
    llm
        The chat-model port.

    Returns
    -------
    list[dict[str, str]]
        Three to five ``{"question", "why"}``, the most decisive first, in
        the question's language. When the question asks for an amount
        (:func:`asks_for_amount`), the model is told to ask for the base
        amount, durations and dates the calculation needs.

    Raises
    ------
    ValueError
        When the model's reply is still unusable after the repair retry.
    """
    user = f"LAWYER'S QUESTION\n{question.strip()}"
    if asks_for_amount(question):
        user = f"{user}\n\n{AMOUNT_NOTE}"
    return call_json(
        llm,
        system=KEY_QUESTIONS_SYSTEM,
        user=user,
        validate=_validate,
        max_tokens=KEY_QUESTIONS_MAX_TOKENS,
    )


def _line(text: str) -> str:
    return _SPACE_RE.sub(" ", text).strip()


def question_with_facts(
    question: str, facts: Iterable[Mapping[str, Any]]
) -> str:
    """``question`` followed by the lawyer's answers to the key questions.

    Each answered fact is one line « question — answer » under a heading in
    the question's language (:data:`FACTS_HEADING`); a fact without an
    answer is left out, and without any the question is returned as it is.
    """
    lines = []
    for fact in facts:
        answer = _line(str(fact.get("answer") or ""))
        if not answer:
            continue
        asked = _line(str(fact.get("question") or ""))
        lines.append(f"- {asked} — {answer}" if asked else f"- {answer}")
    if not lines:
        return question
    heading = FACTS_HEADING[guess_language(question)]
    return "\n".join([question.rstrip(), "", heading, *lines])
