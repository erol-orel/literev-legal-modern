"""Cut a court decision into section chunks for the section RAG index.

The Geneva section index was built by classifying every sentence with a model
(Majeure, Mineure-Faits, Mineure-Subsommation, Conclusion). For decisions
whose parts are announced by headings — the Federal Court's, the ATF series,
most cantonal courts — the parts give the sections without a model:
:func:`split_decision` finds the facts, the reasoning and the operative part,
and :func:`section_chunks` maps them

- the text before the facts (an ATF's headnote, the Regeste) to ``Majeure``,
  the rule the decision states;
- the facts to ``Mineure-Faits``;
- the reasoning to ``Mineure-Subsommation``;
- the operative part to ``Conclusion``.

A decision whose parts cannot be placed is one ``Mineure-Subsommation``
block. Each part is cut at line breaks into chunks of at most ``max_chars``
characters; a longer line is cut at sentence ends, then at a space.

:func:`question_section_chunks` picks, per section, the chunks of one
decision that share the most words with a question: the section context of
a decision that has no chunks in the section index yet.
"""

from __future__ import annotations

import re

from .structure import split_decision

__all__ = [
    "DEFAULT_CHUNK_CHARS",
    "SECTIONS",
    "question_section_chunks",
    "section_chunks",
]

DEFAULT_CHUNK_CHARS = 1200
MIN_HEADNOTE_CHARS = 80
SECTIONS: tuple[str, ...] = (
    "Majeure",
    "Mineure-Faits",
    "Mineure-Subsommation",
    "Conclusion",
)
# A question word: four letters or more, so that articles and prepositions
# ("le", "der", "di") do not rank the chunks.
_WORD = re.compile(r"\w{4,}")
_SENTENCE_END = re.compile(r"(?<=[.;:!?])\s+")
_BLANKS = re.compile(r"[ \t\xa0]+")


def _pieces(line: str, max_chars: int) -> list[str]:
    """``line`` cut at sentence ends, then at spaces, to ``max_chars``."""
    if len(line) <= max_chars:
        return [line]
    pieces: list[str] = []
    for sentence in _SENTENCE_END.split(line):
        while len(sentence) > max_chars:
            cut = sentence.rfind(" ", 0, max_chars)
            if cut <= 0:
                cut = max_chars
            pieces.append(sentence[:cut].strip())
            sentence = sentence[cut:].strip()
        if sentence:
            pieces.append(sentence)
    return pieces


def _chunks(text: str, max_chars: int) -> list[str]:
    """``text`` packed line by line into chunks of at most ``max_chars``."""
    chunks: list[str] = []
    current = ""
    for raw in text.splitlines():
        line = _BLANKS.sub(" ", raw).strip()
        if not line:
            continue
        for piece in _pieces(line, max_chars):
            if current and len(current) + 1 + len(piece) > max_chars:
                chunks.append(current)
                current = piece
            else:
                current = f"{current}\n{piece}" if current else piece
    if current:
        chunks.append(current)
    return chunks


def section_chunks(
    text: str, max_chars: int = DEFAULT_CHUNK_CHARS
) -> list[tuple[str, str]]:
    """The decision's ``(section, chunk)`` pairs, in text order.

    Parameters
    ----------
    text
        The decision's full text.
    max_chars
        Longest chunk, in characters.

    Returns
    -------
    list[tuple[str, str]]
        One pair per chunk; empty for an empty text.

    Raises
    ------
    ValueError
        When ``max_chars`` is not positive.
    """
    if max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if not text or not text.strip():
        return []
    parts = split_decision(text)
    spans: list[tuple[str, tuple[int, int]]] = []
    if parts is None or parts.reasoning is None:
        spans.append(("Mineure-Subsommation", (0, len(text))))
    else:
        first = (parts.facts or parts.reasoning)[0]
        if len(text[:first].strip()) >= MIN_HEADNOTE_CHARS:
            spans.append(("Majeure", (0, first)))
        if parts.facts is not None:
            spans.append(("Mineure-Faits", parts.facts))
        spans.append(("Mineure-Subsommation", parts.reasoning))
        if parts.operative is not None:
            spans.append(("Conclusion", parts.operative))
    return [
        (section, chunk)
        for section, (start, end) in spans
        for chunk in _chunks(text[start:end], max_chars)
    ]


def _words(text: str) -> set[str]:
    return set(_WORD.findall(text.casefold()))


def question_section_chunks(
    text: str,
    question: str,
    *,
    top_k: int,
    max_chars: int = DEFAULT_CHUNK_CHARS,
) -> dict[str, list[str]]:
    """A decision's chunks per section, those closest to ``question`` first.

    Parameters
    ----------
    text
        The decision's full text.
    question
        The question asked of the decision.
    top_k
        Most chunks kept per section.
    max_chars
        Longest chunk, in characters (:func:`section_chunks`).

    Returns
    -------
    dict[str, list[str]]
        Each of :data:`SECTIONS` → its ``top_k`` chunks sharing the most
        words of four letters or more with ``question`` (ties: the first in
        the text), in text order; ``[]`` for a section the text lacks.
    """
    terms = _words(question)
    ranked: dict[str, list[tuple[int, int, str]]] = {
        section: [] for section in SECTIONS
    }
    for position, (section, chunk) in enumerate(
        section_chunks(text, max_chars)
    ):
        if section in ranked:
            ranked[section].append(
                (-len(terms & _words(chunk)), position, chunk)
            )
    return {
        section: [
            chunk
            for _, _, chunk in sorted(
                sorted(chunks)[:top_k], key=lambda item: item[1]
            )
        ]
        for section, chunks in ranked.items()
    }
