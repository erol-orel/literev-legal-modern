from __future__ import annotations

import pytest

from lr_preprocessing import detect_language


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("Le contrat de bail est résilié par le bailleur.", "fr"),
        ("Der Mietvertrag wird vom Vermieter gekündigt.", "de"),
        ("Il contratto di locazione è disdetto dal locatore.", "it"),
        ("The lease agreement is terminated by the landlord.", None),
        ("", None),
    ],
)
def test_detect_language(text: str, language: str | None) -> None:
    assert detect_language(text) == language
