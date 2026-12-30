"""Page marks taken out of a decision's text (trimmed real passages)."""

from __future__ import annotations

import pytest

from lr_research.page_breaks import without_page_breaks
from lr_research.text import (
    QUOTE_MIN_SCORE,
    best_quote_match,
    heading_found,
    money_values,
)


def _found(quote: str, text: str) -> bool:
    return best_quote_match(quote, [text]).score >= QUOTE_MIN_SCORE


def test_the_running_header_of_a_published_decision() -> None:
    # BGE 122 II 433, refused in the memo on an expulsion.
    text = (
        "Dem Resozialisierungsgedanken des Strafrechts ist aber im Rahmen der "
        "umfassenden fremdenpolizeilichen Interessenabwägung BGE 122 II 433 "
        "S. 436 ebenfalls Rechnung zu tragen (BGE 114 Ib 1 S. 4)."
    )
    quote = (
        "Dem Resozialisierungsgedanken des Strafrechts ist aber im Rahmen der "
        "umfassenden fremdenpolizeilichen Interessenabwägung ebenfalls "
        "Rechnung zu tragen"
    )
    before = best_quote_match(quote, [text]).score
    plain = without_page_breaks(text, "BGE 122 II 433")
    assert before < best_quote_match(quote, [plain]).score == 100
    assert len(plain) == len(text)
    assert _found(quote, plain)
    # A citation of another decision stays, as do all in a docket's text.
    assert "BGE 114 Ib 1 S. 4" in plain
    assert without_page_breaks(text, "2C_1/2020") == text


@pytest.mark.parametrize(
    "mark",
    [
        "- 11 -",
        " \N{EN DASH} 11 \N{EN DASH} ",
        "Seite 11 von 12",
        "Page 11",
        "Pagina 11/12",
    ],
)
def test_a_sum_across_two_pages(mark: str) -> None:
    text = (
        f"au tarif horaire de 180 \n\n\n\n{mark}\n\nfrancs. A ces honoraires"
    )
    plain = without_page_breaks(text)
    assert len(plain) == len(text)
    assert 180.0 not in money_values(text)
    assert money_values(plain) == {180.0}


def test_a_word_cut_by_the_page_is_joined() -> None:
    text = "die Nutzung der öffentli-\n\n\n\n - 2 - \n\nchen Sache gestört"
    plain = without_page_breaks(text)
    assert len(plain) == len(text)
    assert _found("die Nutzung der öffentlichen Sache gestört", plain)


def test_a_heading_after_a_page_still_opens_its_line() -> None:
    text = "Die Klage wird abgewiesen.\n\n- 5 -\n\n3.1 Der Kläger rügt dies."
    plain = without_page_breaks(text)
    assert "- 5 -" not in plain
    assert heading_found("3.1", plain)


def test_the_docket_repeated_above_each_page_goes_too() -> None:
    page = "der Kläger macht\n\nC-2545/2012 \n\nSeite {} \n\ngeltend, dass "
    text = "".join(page.format(n) for n in (2, 3, 4))
    plain = without_page_breaks(text)
    assert len(plain) == len(text)
    assert "C-2545/2012" not in plain
    assert _found("der Kläger macht geltend, dass", plain)
    # Once only, it is the text's.
    assert "C-2545/2012" in without_page_breaks(page.format(2))


def test_pages_of_a_total_need_two() -> None:
    text = "le recours\n\n2/9\n\nest rejeté, les frais\n\n3/9\n\nsont mis"
    assert "/9" not in without_page_breaks(text)
    alone = "Dossier\n04/22\nest clos"
    assert without_page_breaks(alone) == alone


def test_bare_numbers_must_count_the_pages() -> None:
    pages = "".join(
        f"le recours formé\n\n\n\n{n}\n\ncontre l'arrêt " for n in (2, 3, 4)
    )
    plain = without_page_breaks(pages)
    assert len(plain) == len(pages)
    assert not any(character.isdigit() for character in plain)
    area = "surface de 67 m\n2\n et une de 68 m\n3\n puis le\n5\nmai"
    assert without_page_breaks(area) == area


def test_a_text_without_page_marks_is_unchanged() -> None:
    text = "3.1 Le recourant - 2 enfants - gagne CHF 5'000.\n\n3.2 Page un."
    assert without_page_breaks(text, "ATF 143 IV 339") == text
