# The tests quote French court texts verbatim (typographic apostrophes).
# ruff: noqa: RUF001
"""Tests for HUDOC HTML to plain text conversion."""

from __future__ import annotations

from typing import Callable

import pytest

from lr_echr.text import html_to_text, is_hard_wrapped, list_marker, reflow


def test_judgment_keeps_paragraphs_and_drops_style_and_script(
    load_html: Callable[[str], str],
) -> None:
    text = html_to_text(load_html("001-253455_roux_eng.html"))
    assert text.startswith(
        "FIFTH SECTION\n\nCASE OF ROUX v. SWITZERLAND\n\n"
        "(Application no. 45008/22)\n\nJUDGMENT"
    )
    # Non-breaking spaces and Word spacing spans collapse to single spaces.
    assert "\n\nIn the case of Roux v. Switzerland,\n\n" in text
    assert (
        "\n\n1. The applicant alleges that he was subjected to "
        "ill-treatment by the police" in text
    )
    # <br> inside a paragraph stays a single line break.
    assert "Mykola Gnatovskyy, President,\nAndreas Zünd,\n" in text
    for leak in ("font-size", "{", "window.__CF", "<", "&#xa0;", "\xa0"):
        assert leak not in text
    assert "\n\n\n" not in text
    assert text.endswith("Deputy Registrar President")


def test_ordered_list_numbers_are_restored(
    load_html: Callable[[str], str],
) -> None:
    text = html_to_text(load_html("001-253455_roux_eng.html"))
    assert "\n\n1. Declares the application admissible;\n\n" in text
    assert "\n\n2. Holds that there has been a violation of Article 3" in text
    assert "\n\n(a) that the respondent State is to pay the applicant" in text
    assert "\n\n(b) that from the expiry of the above-mentioned" in text
    assert "\n\n4. Dismisses the remainder of the applicant" in text


def test_french_judgment(load_html: Callable[[str], str]) -> None:
    text = html_to_text(load_html("001-231077_il2_fre.html"))
    assert "\n\nEn l’affaire I.L. c. Suisse (no 2),\n\n" in text
    assert "\n\nINTRODUCTION\n\n1. L’affaire concerne la régularité" in text
    assert "\n\n3. Dit qu’il y a eu violation de l’article 5 § 1" in text
    assert "(i) 32 500 EUR (trente-deux mille cinq cents euros)" in text


def test_table_rows_become_lines(load_html: Callable[[str], str]) -> None:
    text = html_to_text(load_html("001-253228_alonso_radesca_eng.html"))
    lines = text.split("\n\n")
    assert (
        "Application no. | Case name | Lodged on | Applicant Year of birth "
        "Place of residence Nationality | Represented by"
    ) in lines
    row = next(line for line in lines if line.startswith("30786/21 |"))
    assert row == (
        "30786/21 | Bragoni and Produit v. Switzerland | 07/06/2021 | "
        "Giorgio BRAGONI 1954 Playa Honda Swiss Yasmina PRODUIT 1972 "
        "Le Locle Swiss | Christian DANDRÈS"
    )


def test_typewritten_commission_decision_is_reflowed(
    load_html: Callable[[str], str],
) -> None:
    text = html_to_text(load_html("001-24341_ps_commission_fre.html"))
    assert (
        "\n\nVu l'article 25 de la Convention de Sauvegarde des Droits de "
        "l'Homme et des Libertés fondamentales ;\n\n"
    ) in text
    assert (
        "\n\nLe 18 avril 1983, le département de la santé publique du canton "
        'du Valais, qui estimait que l\'appellation "Sur les Scex" figurant '
        "sur les étiquettes"
    ) in text
    # Short lines (judges, headings) stay on their own.
    assert "\n\nS. TRECHSEL\n\nF. ERMACORA\n\n" in text
    assert "\n\nEN FAIT\n\n" in text


def test_modern_documents_are_not_reflowed(
    load_html: Callable[[str], str],
) -> None:
    for name in (
        "001-253455_roux_eng.html",
        "001-231077_il2_fre.html",
        "001-177720_clavien_fre.html",
    ):
        text = html_to_text(load_html(name))
        assert not is_hard_wrapped(text.split("\n\n")), name


def test_reflow_rules() -> None:
    line = "La Commission européenne des Droits de l'Homme, siégeant en"
    assert reflow(
        [
            line,
            "chambre du conseil le 2 avril 1990 en présence de",
            "EN FAIT",
            "Le requérant est domicilié au canton de Saint-Gall et il est né-",
            "gociant en vins depuis l'année 1975, selon les pièces produites.",
            "1. Premier paragraphe numéroté qui ne doit pas être joint ici.",
        ]
    ) == [
        f"{line} chambre du conseil le 2 avril 1990 en présence de",
        "EN FAIT",
        "Le requérant est domicilié au canton de Saint-Gall et il est "
        "né-gociant en vins depuis l'année 1975, selon les pièces produites.",
        "1. Premier paragraphe numéroté qui ne doit pas être joint ici.",
    ]


def test_hard_wrap_detection_needs_enough_lines() -> None:
    wrapped = ["a line of typewriter text that runs on and on and"] * 10
    assert not is_hard_wrapped(wrapped)
    assert is_hard_wrapped(wrapped * 3)


def test_synthetic_markup() -> None:
    html = (
        "<html><head><title>T</title><style>p{}</style></head><body>"
        "<h1>Title &amp; more</h1>"
        "<p>First&#xa0;&#xa0;para<span>graph</span>­.</p>"
        "<ul><li>bullet</li></ul>"
        '<ol type="I" start="3"><li>three</li><li>four</li></ol>'
        "<table><tr><td>a<p>b</p></td><td>c<td>d</tr>"
        "<tr><th>e</th></tr></table>"
        "<div>tail<br/>line</div><script>var x = 1;</script>"
        "</body></html>"
    )
    assert html_to_text(html) == (
        "Title & more\n\nFirst paragraph.\n\nbullet\n\n(III) three\n\n"
        "(IV) four\n\na b | c | d\n\ne\n\ntail\nline"
    )


@pytest.mark.parametrize("html", ["", "   ", "<style>p{}</style>", "<p> </p>"])
def test_empty_documents(html: str) -> None:
    assert html_to_text(html) == ""


@pytest.mark.parametrize(
    "list_type, number, marker",
    [
        ("1", 4, "4."),
        ("a", 2, "(b)"),
        ("a", 27, "(aa)"),
        ("A", 3, "(C)"),
        ("i", 4, "(iv)"),
        ("I", 9, "(IX)"),
        ("1", 0, "0."),
    ],
)
def test_list_markers(list_type: str, number: int, marker: str) -> None:
    assert list_marker(list_type, number) == marker
