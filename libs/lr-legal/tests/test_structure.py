"""Tests for ``split_decision`` on trimmed real decisions.

``fixtures/structure_cases.json`` holds decisions cut down to the regions
around their part boundaries (federal, cantonal and ECtHR; French, German,
Italian and English), each with the expected start of every part and the
text that follows the operative part. The full decisions split the same way.
"""

from __future__ import annotations

import json

from itertools import pairwise
from pathlib import Path
from typing import Any

import pytest

from lr_legal import DecisionParts, split_decision

CASES: list[dict[str, Any]] = json.loads(
    (Path(__file__).parent / "fixtures" / "structure_cases.json").read_text(
        encoding="utf-8"
    )
)
PARTS = ("facts", "reasoning", "operative")


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_split_decision_finds_the_headed_parts(case: dict[str, Any]) -> None:
    text = case["text"]
    expected = case["expected"]
    parts = split_decision(text)
    if expected is None:
        assert parts is None
        return
    assert parts is not None
    for name in PARTS:
        span = getattr(parts, name)
        if expected[name] is None:
            assert span is None, name
        else:
            assert span is not None, name
            assert text[span[0] :].startswith(expected[name]), name
    if parts.operative is not None:
        assert text[parts.operative[1] :].startswith(
            expected["after_operative"]
        )


@pytest.mark.parametrize("case", CASES, ids=[case["name"] for case in CASES])
def test_split_decision_spans_are_ordered(case: dict[str, Any]) -> None:
    text = case["text"]
    parts = split_decision(text)
    if parts is None:
        return
    spans = [
        span
        for span in (parts.facts, parts.reasoning, parts.operative)
        if span
    ]
    for start, end in spans:
        assert 0 <= start < end <= len(text)
    for (_, end), (start, _) in pairwise(spans):
        assert end <= start
    if parts.facts and parts.reasoning:
        assert parts.facts[1] == parts.reasoning[0]
    if parts.reasoning and parts.operative:
        assert parts.reasoning[1] == parts.operative[0]


def test_split_decision_without_text() -> None:
    assert split_decision("") is None
    assert split_decision("Le recours est rejeté.\n") is None


def test_running_text_is_not_a_heading() -> None:
    text = (
        "Le prévenu conteste les faits.\n\n"
        + "Il se trouvait à cet\nendroit\nce soir-là. " * 30
        + "\n\nPour ces motifs, le recours doit être rejeté.\n"
    )
    assert split_decision(text) is None


def test_as_dict_lists_only_found_parts() -> None:
    parts = DecisionParts(reasoning=(10, 50), operative=(50, 80))
    assert parts.as_dict() == {"reasoning": [10, 50], "operative": [50, 80]}
    assert DecisionParts().as_dict() == {}
