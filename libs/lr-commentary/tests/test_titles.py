"""Reading what a commentary title comments (real titles)."""

from __future__ import annotations

import pytest

from lr_commentary.titles import TitleParts, parse_title


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("Art. 14 DBG", TitleParts("article", ("14",), "", "DBG")),
        ("Art. 14 LIFD", TitleParts("article", ("14",), "", "LIFD")),
        ("Art. 2a ZGB", TitleParts("article", ("2a",), "", "ZGB")),
        (
            "Art. 96 Abs. 2 lit. a BV",
            TitleParts("article", ("96",), "Abs. 2 lit. a", "BV"),
        ),
        (
            "Art. 96 cpv. 2 lett. a Cost.",
            TitleParts("article", ("96",), "cpv. 2 lett. a", "Cost."),
        ),
        ("Art. 54/55 ZGB", TitleParts("article", ("54", "55"), "", "ZGB")),
        ("Art. 85 und 86 ZGB", TitleParts("article", ("85", "86"), "", "ZGB")),
        (
            "Art. 106-109 SchKG",
            TitleParts("article", ("106", "107", "108", "109"), "", "SchKG"),
        ),
        (
            "Vorb. zu Art. 376-378 StPO",
            TitleParts("preliminary", ("376", "377", "378"), "", "StPO"),
        ),
        (
            "Rem. sur art. 376-378 CPP",
            TitleParts("preliminary", ("376", "377", "378"), "", "CPP"),
        ),
        (
            "Rem. to art. 376-378 CrimPC",
            TitleParts("preliminary", ("376", "377", "378"), "", "CrimPC"),
        ),
        (
            "Vorb. zu Art. 32 \N{EM DASH} 37 LugÜ",
            TitleParts(
                "preliminary", ("32", "33", "34", "35", "36", "37"), "", "LugÜ"
            ),
        ),
        (
            "Art. 1 CCC (Convention on Cybercrime)",
            TitleParts("article", ("1",), "", "CCC"),
        ),
        ("Einleitung KGTG", TitleParts("introduction", (), "", "KGTG")),
        (
            "Übergangsbestimmungen zur Aktienrechtsrevision vom 19. Juni 2020",
            TitleParts("other", (), "", ""),
        ),
    ],
)
def test_parse_title(title: str, expected: TitleParts) -> None:
    assert parse_title(title) == expected


@pytest.mark.parametrize(
    ("title", "key"),
    [
        ("Art. 96 Abs. 2 lit. a BV", "2 a"),
        ("Art. 96 al. 2 let. a Cst.", "2 a"),
        ("Art. 96 cpv. 2 lett. a Cost.", "2 a"),
        ("Art. 3 Abs. 1 und 2 BöB", "1 2"),
        ("Art. 3 par. 1 e 2 AIMP", "1 2"),
        ("Art. 31 Abs. 2 lit. e DSG", "2 e"),
        ("Art. 5 lit. f und g DSG", "f g"),
        ("Art. 14 DBG", ""),
    ],
)
def test_subdivision_key_is_the_same_in_every_language(
    title: str, key: str
) -> None:
    assert parse_title(title).subdivision_key == key


def test_title_spaces_are_normalised() -> None:
    assert parse_title("Art.\xa014  DBG") == parse_title("Art. 14 DBG")
