"""Tests for the entscheidsuche decision-text helpers.

The inputs reproduce, trimmed, what the live records and originals look like
(December 2026): a Federal Supreme Court HTML page, a Thurgau Confluence
page, a Valais PDF with Acrobat settings in its text, TPF and ARGVP page
slices.
"""

from __future__ import annotations

import pytest

from literev.libs.entscheidsuche_text import (
    CONTENT_CAP,
    document_to_text,
    has_usable_text,
    html_to_text,
    is_truncated,
    pdf_to_text,
    repair_mojibake,
    strip_pdf_settings,
    strip_site_chrome,
    trim_collection_entry,
    trim_numbered_entry,
)

BGER_HTML = (
    '<!DOCTYPE html><html lang="fr"><head><meta charset="utf-8"/>'
    "<title>6B_333/2025</title><style>.para{}</style></head><body>"
    '<div class="content"><div class="para">\u00a0</div>'
    '<div class="para">Bundesgericht\u00a0</div>'
    '<div class="para">Tribunal fédéral\u00a0</div>'
    '<div class="para">Objet</div>'
    '<div class="para">Viol; arbitraire,</div>'
    '<div class="para">\u00a0</div>'
    "<p>Par ces motifs, le Tribunal fédéral prononce&nbsp;:</p>"
    "<p>Les recours sont <b>rejetés</b>.</p>"
    "<script>var x = 1;</script></div></body></html>"
)


def _pdf(text: str) -> bytes:
    """A minimal one-page PDF whose text layer is ``text``."""
    content = f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(content)
        + content
        + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(out)


def test_html_to_text_keeps_blocks_and_drops_markup() -> None:
    text = html_to_text(BGER_HTML.encode("utf-8"), "text/html")
    assert text == (
        "Bundesgericht\nTribunal fédéral\nObjet\nViol; arbitraire,\n\n"
        "Par ces motifs, le Tribunal fédéral prononce :\n"
        "Les recours sont rejetés."
    )


def test_html_charset_comes_from_the_header_or_the_page() -> None:
    raw = "<p>Arrêt</p>".encode("windows-1252")
    assert html_to_text(raw, "text/html; charset=windows-1252") == "Arrêt"
    page = b'<meta charset="iso-8859-1"><p>' + "Arrêt".encode("latin-1")
    assert html_to_text(page + b"</p>", "text/html") == "Arrêt"


def test_pdf_to_text_reads_the_text_layer() -> None:
    assert pdf_to_text(_pdf("Urteil vom 29. Mai 2024")) == (
        "Urteil vom 29. Mai 2024"
    )


def test_document_to_text_dispatches_on_the_content() -> None:
    assert document_to_text(_pdf("Hello"), "application/octet-stream") == (
        "Hello"
    )
    assert document_to_text(b"<p>Hello</p>", "") == "Hello"
    with pytest.raises(ValueError):
        document_to_text(b"PK\x03\x04", "application/zip")


@pytest.mark.parametrize(
    ("content", "length", "expected"),
    [
        ("x" * 1000, 100_000, True),
        ("x" * 1000, 1000, False),
        ("x" * (CONTENT_CAP - 8), None, True),
        ("x" * 5000, None, False),
    ],
)
def test_is_truncated(content: str, length: object, expected: bool) -> None:
    assert is_truncated(content, length) is expected


def test_has_usable_text() -> None:
    assert not has_usable_text("RÉPUBLIQUE ET CANTON DE GENÈVE 2 3 4 5")
    assert has_usable_text("Le recours est rejeté. " * 20)


def test_strip_site_chrome_removes_the_thurgau_confluence_frame() -> None:
    text = (
        "Skip to main content\n\tMain navigation\n\tClose\n\tMain\n"
        "Entscheide RBOG\n\tRBOG 2025\n\tRBOG 2005\n\tRBOG 2005 Nr. 09\n"
        "Breadcrumbs\nHome\nRechtsprechung Obergericht\nEntscheide RBOG\n"
        "RBOG 2005\nRBOG 2005 Nr. 09\n"
        "Vorgehen bei zuviel bezahlten Unterhaltsbeiträgen\n"
        "Art. 81 SchKG\n1. Zwischen den Parteien ist das Verfahren hängig.\n"
        "Obergericht, 9. März 2005, ZR.2005.1\n\n\n\t\t\t\n"
        "\t\t\t\t\tObergericht\n\n\t\t\t\t\tVerwaltungsgericht\n\n"
        "\t\t\tCopyright  Kanton Thurgau\n"
        "\t\t\tPowered by Scroll\u00a0Sites & Atlassian\u00a0Confluence"
    )
    assert strip_site_chrome(text, ["RBOG 2005 Nr. 09", "ZR.2005.1"]) == (
        "Vorgehen bei zuviel bezahlten Unterhaltsbeiträgen\n"
        "Art. 81 SchKG\n1. Zwischen den Parteien ist das Verfahren hängig.\n"
        "Obergericht, 9. März 2005, ZR.2005.1"
    )


def test_strip_site_chrome_leaves_other_texts_alone() -> None:
    text = "Obergericht des Kantons Zürich\nUrteil vom 29. Mai 2024"
    assert strip_site_chrome(text, ["SB230452"]) == text


def test_repair_mojibake() -> None:
    broken = "Das Bezirksamt bÃ¼sste X wegen TÃ¤tlichkeit (Â§ 49 Abs. 1)."
    assert repair_mojibake(broken) == (
        "Das Bezirksamt büsste X wegen Tätlichkeit (§ 49 Abs. 1)."
    )
    # Two stray sequences are not enough to touch a text.
    rare = "São Tomé et Ã© ou Ã¨ ici"
    assert repair_mojibake(rare) == rare


def test_strip_pdf_settings_removes_distiller_parameters() -> None:
    text = (
        "Jurisprudence des cours civiles du Tribunal cantonal\n"
        "  /PDFXTrapped /False\n"
        "  /CreateJDFFile false\n"
        "  /Description <<\n"
        "    /ARA <FEFF06270633062A062E062F0645002006470630064700200627064406"
        "250639062F0627062F0627062A>\n"
        "  >>\n"
        ">> setdistillerparams\n"
        "Le recours est admis."
    )
    assert strip_pdf_settings(text) == (
        "Jurisprudence des cours civiles du Tribunal cantonal\n\n"
        "Le recours est admis."
    )
    clean = "Art. 8 /ZGB\nLe recours est admis."
    assert strip_pdf_settings(clean) == clean


def test_trim_collection_entry_keeps_one_entry() -> None:
    text = (
        "TPF 2009 40\n40 TPF 2009 40\n"
        "11. Auszug aus dem Präsidialentscheid der Strafkammer in Sachen A. "
        "gegen Bundesanwaltschaft vom 12. März 2009 (SN.2009.3)\n"
        "Beschlagnahme. Der Entscheid wird bestätigt.\n"
        "TPF 2009 44\n"
        "12. Auszug aus dem Entscheid der I. Beschwerdekammer in Sachen B. "
        "vom 2. März 2009 (BP.2008.68)\nUnentgeltliche Rechtspflege."
    )
    assert trim_collection_entry(text) == (
        "11. Auszug aus dem Präsidialentscheid der Strafkammer in Sachen A. "
        "gegen Bundesanwaltschaft vom 12. März 2009 (SN.2009.3)\n"
        "Beschlagnahme. Der Entscheid wird bestätigt."
    )


def test_trim_collection_entry_without_headings_is_a_no_op() -> None:
    text = "Der Entscheid wird bestätigt.\nA. Durch Urteil vom 5. April 1892"
    assert trim_collection_entry(text) == text


def test_trim_numbered_entry() -> None:
    text = (
        "B. Gerichtsentscheide 3463, 3464\nEnde des vorherigen Eintrags.\n"
        "3464\nArbeitsvertrag. Sorgfaltspflicht des Arbeitnehmers.\n"
        "KGP 20.09.2005\n123\n3465\nNächster Eintrag."
    )
    assert trim_numbered_entry(text, "3464") == (
        "3464\nArbeitsvertrag. Sorgfaltspflicht des Arbeitnehmers.\n"
        "KGP 20.09.2005\n123"
    )
    assert trim_numbered_entry(text, "9999") == text
