"""Sentence splitting of Geneva decisions (minor/major classification input)."""

from __future__ import annotations

from literev.management.commands.utils.split_document import (
    legal_sentence_split,
)


def test_legal_abbreviations_do_not_end_a_sentence() -> None:
    text = (
        "Selon l'art. 8 s. CC, la preuve incombe au demandeur. "
        "Le recourant habite av. de la Gare et invoque l'art. 29 al. 2 de la Constitution. "
        "La Cour statue."
    )

    sentences = legal_sentence_split(text)

    assert sentences[0].startswith("Selon l'art. 8 s. CC")
    assert any("av. de la Gare" in sentence for sentence in sentences)
    assert sentences[-1].strip() == "La Cour statue."
