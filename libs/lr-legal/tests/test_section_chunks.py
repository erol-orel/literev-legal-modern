"""Section chunks for the section RAG index (``lr_legal.section_chunks``)."""

from __future__ import annotations

import pytest

from lr_legal import SECTIONS, question_section_chunks, section_chunks

HEADNOTE = (
    "Art. 429 al. 1 let. c CPP; indemnité pour tort moral en cas de "
    "détention injustifiée. Le montant de CHF 200 par jour est un point de "
    "départ; il peut être réduit lorsque la détention a été longue."
)
FACTS = (
    "A. X. a été placée en détention provisoire du 1er mars au 15 juillet. "
    "La procédure a ensuite été classée par le Ministère public, qui lui a "
    "refusé toute indemnité pour le tort moral subi."
)
REASONING = (
    "1. Selon l'art. 429 al. 1 let. c CPP, le prévenu acquitté a droit à une "
    "réparation du tort moral subi en raison d'une atteinte particulièrement "
    "grave à sa personnalité, notamment en cas de privation de liberté.\n"
    "2. La jurisprudence retient un montant de CHF 200 par jour comme point "
    "de départ pour une détention de courte durée. Ce montant doit être "
    "adapté aux circonstances du cas d'espèce, notamment à la durée de la "
    "détention, à son retentissement sur la vie privée et professionnelle "
    "et à la gravité des faits reprochés."
)
DECISION = f"""{HEADNOTE}

Sachverhalt:

{FACTS}

Erwägungen:

{REASONING}

Demnach erkennt das Bundesgericht:

1. Die Beschwerde wird gutgeheissen.

Lausanne, 3. Mai 2021
"""


def test_the_parts_become_the_four_sections() -> None:
    chunks = section_chunks(DECISION)

    sections = [section for section, _ in chunks]
    assert sections == [
        "Majeure",
        "Mineure-Faits",
        "Mineure-Subsommation",
        "Conclusion",
    ]
    text = dict(chunks)
    assert "CHF 200 par jour" in text["Majeure"]
    assert "détention provisoire" in text["Mineure-Faits"]
    assert "Die Beschwerde wird gutgeheissen" in text["Conclusion"]


def test_a_decision_without_headings_is_one_reasoning_block() -> None:
    assert section_chunks("Le recours est rejeté.\nFrais à la charge.") == [
        ("Mineure-Subsommation", "Le recours est rejeté.\nFrais à la charge.")
    ]


def test_long_parts_are_cut_within_the_limit() -> None:
    long_reasoning = " ".join(
        f"Considérant {n} : la Cour retient que le grief est infondé."
        for n in range(60)
    )
    chunks = section_chunks(DECISION.replace(REASONING, long_reasoning), 200)

    reasoning = [c for s, c in chunks if s == "Mineure-Subsommation"]
    assert len(reasoning) > 5
    assert all(len(chunk) <= 200 for _, chunk in chunks)
    # Nothing is lost: every sentence is in some chunk.
    assert "Considérant 59" in " ".join(reasoning)


def test_a_short_text_before_the_facts_is_not_a_headnote() -> None:
    chunks = section_chunks(DECISION.replace(HEADNOTE, "6B_1/2021"))

    assert "Majeure" not in [section for section, _ in chunks]


def test_empty_text_and_bad_limit() -> None:
    assert section_chunks("   ") == []
    with pytest.raises(ValueError):
        section_chunks(DECISION, 0)


def test_the_chunks_closest_to_the_question_are_kept_in_text_order() -> None:
    # At 300 characters the reasoning is three chunks: the rule (tort
    # moral), the CHF 200 a day, the circumstances (durée, adapté).
    blocks = question_section_chunks(
        DECISION,
        "Quel montant par jour de détention pour le tort moral ?",
        top_k=1,
        max_chars=300,
    )
    assert list(blocks) == list(SECTIONS)
    [reasoning] = blocks["Mineure-Subsommation"]
    assert "CHF 200 par jour" in reasoning
    assert blocks["Conclusion"] == [
        chunk
        for section, chunk in section_chunks(DECISION, 300)
        if section == "Conclusion"
    ]

    kept = question_section_chunks(
        DECISION,
        "Le tort moral est-il adapté aux circonstances ?",
        top_k=2,
        max_chars=300,
    )["Mineure-Subsommation"]
    # The best is the third chunk, the next the first: kept in text order.
    assert [chunk.split()[0] for chunk in kept] == ["Erwägungen:", "Ce"]


def test_a_text_without_parts_is_one_reasoning_section() -> None:
    blocks = question_section_chunks(REASONING, "tort moral", top_k=8)
    assert blocks["Mineure-Subsommation"] == [REASONING]
    assert blocks["Majeure"] == blocks["Mineure-Faits"] == []
    assert blocks["Conclusion"] == []
    assert question_section_chunks("", "tort moral", top_k=8) == {
        section: [] for section in SECTIONS
    }
