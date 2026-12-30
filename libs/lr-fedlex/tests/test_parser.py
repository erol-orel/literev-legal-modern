"""Parser tests on trimmed real Fedlex Akoma Ntoso files (tests/fixtures)."""

from __future__ import annotations

from pathlib import Path

import pytest

from lr_fedlex import FedlexParseError, ParsedAct, ParsedArticle, parse_act

FIXTURES = Path(__file__).parent / "fixtures"


def _act(name: str) -> ParsedAct:
    return parse_act((FIXTURES / name).read_bytes())


def _by_article(act: ParsedAct) -> dict[str, ParsedArticle]:
    return {article.article: article for article in act.articles}


def test_cpp_french_metadata() -> None:
    act = _act("cpp_fr_title10.xml")
    assert (act.sr, act.lang, act.version_date, act.abbreviation) == (
        "312.0",
        "fr",
        "2025-04-01",
        "CPP",
    )
    assert act.title.startswith("Code de procédure pénale suisse")
    assert [article.article for article in act.articles] == [
        "55a",
        "132",
        "428",
        "429",
        "430",
        "431",
        "432",
        "433",
    ]


def test_cpp_429_french() -> None:
    article = next(
        a for a in _act("cpp_fr_title10.xml").articles if a.article == "429"
    )
    assert article.eid == "art_429"
    assert article.heading == "Prétentions"
    assert article.section_path == (
        "Titre 10 Frais de procédure, indemnités et réparation du tort moral",
        "Chapitre 3 Indemnités et réparation du tort moral",
        "Section 1 Prévenu",
    )
    first, second, third = article.paragraphs
    assert first.number == "1"
    assert first.text == (
        "Si le prévenu est acquitté totalement ou en partie ou s\u2019il bénéficie "
        "d\u2019une ordonnance de classement, il a droit à:"
    )
    assert [label for label, _ in first.letters] == ["a", "b", "c"]
    assert first.letters[2][1] == (
        "une réparation du tort moral subi en raison d\u2019une atteinte "
        "particulièrement grave à sa personnalité, notamment en cas de "
        "privation de liberté."
    )
    assert second.number == "2"
    assert third.number == "3"
    # Footnotes (amendment history) are removed.
    assert "RO" not in article.text
    assert "LF du 17 juin 2022" not in article.text
    assert "Nouvelle teneur" not in article.text
    lines = article.text.split("\n")
    assert len(lines) == 3
    assert lines[0].startswith("1 Si le prévenu est acquitté")
    assert " c. une réparation du tort moral" in lines[0]
    assert lines[2].startswith("3 Lorsque le prévenu a chargé un défenseur")


def test_cpp_431_heading_without_footnote() -> None:
    article = next(
        a for a in _act("cpp_fr_title10.xml").articles if a.article == "431"
    )
    assert article.heading == (
        "Indemnité et réparation du tort moral en cas de mesures de contrainte "
        "illicites ou de détention excédant la durée autorisée"
    )
    assert [p.number for p in article.paragraphs] == ["1", "2", "3"]
    assert [label for label, _ in article.paragraphs[2].letters] == ["a", "b"]


def test_cpp_inserted_article_and_single_paragraph() -> None:
    articles = _by_article(_act("cpp_fr_title10.xml"))
    article = articles["55a"]
    assert article.eid == "art_55_a"
    assert article.heading == (
        "Compétence du tribunal des mesures de contrainte"
    )
    (paragraph,) = article.paragraphs
    assert paragraph.number == ""
    assert paragraph.text.startswith(
        "Lorsqu\u2019une autorité de poursuite pénale"
    )


def test_nested_lists_are_inlined_in_their_letter() -> None:
    article = _by_article(_act("cpp_fr_title10.xml"))["132"]
    letters = dict(article.paragraphs[0].letters)
    assert letters["a"].startswith(
        "en cas de défense obligatoire: 1. si le prévenu"
    )
    assert "2. si le mandat est retiré" in letters["a"]
    assert letters["b"].startswith("si le prévenu ne dispose pas")


def test_cpp_429_german() -> None:
    act = _act("cpp_de_title10.xml")
    assert (act.lang, act.abbreviation) == ("de", "StPO")
    article = _by_article(act)["429"]
    assert article.heading == "Ansprüche"
    assert article.section_path == (
        "10. Titel: Verfahrenskosten, Entschädigung und Genugtuung",
        "3. Kapitel: Entschädigung und Genugtuung",
        "1. Abschnitt: Beschuldigte Person",
    )
    first = article.paragraphs[0]
    assert first.letters[2] == (
        "c",
        "Genugtuung für besonders schwere Verletzungen ihrer persönlichen "
        "Verhältnisse, insbesondere bei Freiheitsentzug.",
    )
    assert "AS" not in article.text


def test_cedh_article_5_french() -> None:
    act = _act("cedh_fr_art5.xml")
    assert (act.sr, act.lang, act.abbreviation) == ("0.101", "fr", "CEDH")
    article = _by_article(act)["5"]
    assert article.heading == "Droit à la liberté et à la sûreté"
    assert article.section_path == ("Titre I Droits et libertés",)
    paragraphs = article.paragraphs
    # "1." / "a)" labels are normalised to "1" / "a".
    assert [p.number for p in paragraphs] == ["1", "2", "3", "4", "5"]
    assert [label for label, _ in paragraphs[0].letters] == list("abcdef")
    assert paragraphs[4].text == (
        "Toute personne victime d\u2019une arrestation ou d\u2019une détention dans des "
        "conditions contraires aux dispositions de cet article a droit à "
        "réparation."
    )


def test_marginal_notes_come_from_levels_and_repealed_ranges() -> None:
    act = _act("cp_fr_sample.xml")
    articles = _by_article(act)
    assert articles["111"].heading == "Meurtre"
    assert articles["1"].heading == "Pas de sanction sans loi"
    assert articles["48"].heading == "Circonstances atténuantes"
    # "Art. 37 à 39" is one repealed element standing for three articles.
    assert act.repealed == ("37", "38", "39")
    assert "37" not in articles


def test_civil_code_final_title_and_repealed_articles() -> None:
    act = _act("cc_de_sample.xml")
    articles = _by_article(act)
    assert set(articles) == {"1", "28b", "1 Tit. fin."}
    final = articles["1 Tit. fin."]
    assert final.eid == "disp_u1/art_1"
    assert final.heading == "Regel der Nichtrückwirkung"
    # Paragraph numbers marked with <sup> are split into paragraphs.
    assert [p.number for p in final.paragraphs] == ["1", "2", "3"]
    assert final.paragraphs[0].text.startswith(
        "Die rechtlichen Wirkungen von Tatsachen"
    )
    assert final.section_path[0].startswith("Schlusstitel")
    # "Art. 50 und 51 - Aufgehoben"
    assert act.repealed == ("50", "51")
    # The old marital property law block is not indexed.
    assert act.skipped == ("disp_u2",)
    assert [p.number for p in articles["28b"].paragraphs] == [
        "1",
        "2",
        "3",
        "3bis",
        "4",
    ]
    assert articles["28b"].paragraphs[0].letters[0][0] == "1"


def test_constitution_transitional_provisions() -> None:
    articles = _by_article(_act("cst_fr_sample.xml"))
    article = articles["197"]
    numbers = [p.number for p in article.paragraphs]
    assert numbers[:5] == ["1", "2", "3", "4", "5"]
    assert "6" not in numbers  # repealed chiffre
    first = article.paragraphs[0]
    assert first.text.startswith(
        "Adhésion de la Suisse à l\u2019ONU 1 La Suisse"
    )
    assert [p.number for p in articles["8"].paragraphs] == ["1", "2", "3", "4"]


def test_german_echr_paragraph_numbers_in_parentheses() -> None:
    act = _act("emrk_de_art5.xml")
    article = _by_article(act)["5"]
    assert act.abbreviation == "EMRK"
    assert article.heading == "Recht auf Freiheit und Sicherheit"
    # "(1)" ... "(5)" are normalised like the French "1." ... "5.".
    assert [p.number for p in article.paragraphs] == ["1", "2", "3", "4", "5"]
    assert article.paragraphs[0].letters[0][0] == "a"
    assert article.text.split("\n")[4].startswith("5 Jede Person, die unter")


_SYNTHETIC = """<?xml version="1.0" encoding="UTF-8"?>
<akomaNtoso xmlns="http://docs.oasis-open.org/legaldocml/ns/akn/3.0">
<act><meta><identification>
<FRBRWork><FRBRnumber value="832.20"/></FRBRWork>
<FRBRExpression><FRBRlanguage language="de"/></FRBRExpression>
</identification></meta><body>
<article eId="art_22"><num><b>Art. 22</b></num>
<paragraph eId="art_22/para_1"><num>1</num><content><p>Erster Absatz.</p>
</content></paragraph>
<paragraph eId="art_22/para_4und"><num>4 und </num><content>
<p><sup>5</sup> …<authorialNote><p>Aufgehoben durch ...</p></authorialNote></p>
</content></paragraph></article>
<article eId="art_31"><num><b>Art. 31</b></num>
<paragraph eId="art_31/para_1"><num>(1)</num><content>
<blockList><listIntroduction>Die Renten betragen:</listIntroduction>
<item><num><placeholder>[tab]</placeholder></num><p>40 Prozent,</p></item>
<item><num>für Halbwaisen:  </num><p>15 Prozent.</p></item>
<item><num>b) </num><p>…</p></item>
</blockList></content></paragraph></article>
</body></act></akomaNtoso>"""


def test_the_articles_of_the_annexes_named_follow_the_act_s() -> None:
    def annex(numeral: str) -> str:
        return (
            "<component><doc name='annex'><mainBody>"
            f"<level eId='annex_{numeral}/lvl_u1'><num>I. </num>"
            "<heading>Dispositions générales</heading>"
            f"<article eId='annex_{numeral}/lvl_u1/art_22'>"
            "<num><b>Art. 22</b></num><heading>Ordre public</heading>"
            f"<paragraph eId='annex_{numeral}/lvl_u1/art_22/para_1'>"
            "<num>(1)</num><content><p>Les droits.</p></content></paragraph>"
            "</article></level></mainBody></doc></component>"
        )

    document = _SYNTHETIC.replace(
        "</body>",
        f"</body><components>{annex('I')}{annex('II')}</components>",
    )
    assert [a.article for a in parse_act(document).articles] == ["22", "31"]
    act = parse_act(document, annexes=("I",))
    assert [a.article for a in act.articles] == ["22", "31", "22 annexe I"]
    article = act.articles[-1]
    assert article.eid == "annex_I/lvl_u1/art_22"
    assert article.heading == "Ordre public"
    assert article.section_path == ("annexe I", "I. Dispositions générales")


def test_a_document_without_body_has_no_articles() -> None:
    # A <doc> keeps its articles in <mainBody>; a document with neither
    # container (a preface only) has none, which is not a parse error.
    doc = _SYNTHETIC.replace("<act>", "<doc>").replace("</act>", "</doc>")
    doc = doc.replace("<body>", "<mainBody>").replace("</body>", "</mainBody>")
    assert [a.article for a in parse_act(doc).articles] == ["22", "31"]
    start, end = _SYNTHETIC.index("<body>"), _SYNTHETIC.index("</body>")
    empty = parse_act(_SYNTHETIC[:start] + _SYNTHETIC[end + len("</body>") :])
    assert empty.articles == ()
    assert empty.sr == "832.20" and empty.lang == "de"


def test_placeholders_labels_and_repealed_paragraph_groups() -> None:
    act = parse_act(_SYNTHETIC)
    articles = _by_article(act)
    # "4 und 5 …" is a repealed group of paragraphs.
    assert [p.number for p in articles["22"].paragraphs] == ["1"]
    paragraph = articles["31"].paragraphs[0]
    assert paragraph.number == "1"
    # The "[tab]" placeholder is not a label; repealed items are dropped.
    assert paragraph.letters == (
        ("", "40 Prozent,"),
        ("für Halbwaisen:", "15 Prozent."),
    )
    assert articles["31"].text == (
        "1 Die Renten betragen: 40 Prozent, für Halbwaisen: 15 Prozent."
    )


def test_mislabelled_and_nested_articles_in_the_italian_ldip() -> None:
    """Fedlex defects: "Art. 180" has eId art_180_b, and art. 180b is nested
    at the end of art. 180a (same for art. 185 / 185a)."""
    act = _act("ldip_it_defect.xml")
    articles = _by_article(act)
    assert set(articles) == {"180", "180a", "185"}
    # The printed number wins; the element id stays the URL anchor.
    assert articles["180"].eid == "art_180_b"
    assert (
        articles["180"].paragraphs[0].text
        == "Un arbitro può essere ricusato se:"
    )
    assert articles["185"].eid == "art_185_a"
    # Art. 180a keeps its own three paragraphs, without art. 180b's text.
    host = articles["180a"]
    assert [p.number for p in host.paragraphs] == ["1", "2", "3"]
    assert "Art. 180" not in host.text
    assert "destituito" not in host.text
    assert act.skipped == (
        "art_180_a (embedded art. 180b)",
        "art_185_a (embedded art. 185a)",
    )
    # The container notes belong to the nested articles; the empty
    # marginal levels just before carry the hosts' own notes.
    assert articles["180"].heading == "Motivi"
    assert articles["180a"].heading == "Procedura"
    assert articles["185"].heading == "Ulteriore collaborazione del giudice"


# --- Reproductions from the review against the official HTML rendering -----


def test_text_after_a_list_stays_after_its_items() -> None:
    article = _by_article(_act("cedh_fr_art37.xml"))["37"]
    first = article.paragraphs[0]
    assert [label for label, _ in first.letters] == ["a", "b", "c", ""]
    assert first.letters[-1][1].startswith("Toutefois, la Cour poursuit")
    text = article.text
    assert text.index("c. que, pour tout autre motif") < text.index(
        "Toutefois, la Cour poursuit"
    )
    offence = _by_article(_act("cp_it_sample.xml"))["264"]
    assert offence.text.index("d. trasferisce") < offence.text.index(
        "è punito con una pena detentiva a vita"
    )


def test_unnumbered_subdivisions_continue_the_paragraph() -> None:
    article = _by_article(_act("lp_fr_219.xml"))["219"]
    assert [p.number for p in article.paragraphs] == ["1", "2", "3", "4", "5"]
    assert article.paragraphs[1].text.startswith(
        "Lorsqu\u2019une créance est garantie"
    )
    fourth = article.paragraphs[3]
    entries = [text for label, text in fourth.letters if not label]
    assert entries[0] == "Première classe"
    assert "Deuxième classe" in entries
    assert entries[-2:] == ["Troisième classe", "Toutes les autres créances."]
    assert [label for label, _ in article.paragraphs[4].letters] == [
        "1",
        "2",
        "3",
    ]


@pytest.mark.parametrize(
    ("name", "article", "heading"),
    [
        # Marginal note on a <title fedlex:role="marginal">.
        ("cc_fr_861.xml", "861", "Titre de gage"),
        ("cc_de_861.xml", "861", "Pfandtitel"),
        ("co_de_784.xml", "784", "Urkunde"),
        # First word(s) of the note in <num>.
        ("cp_it_sample.xml", "126", "Vie di fatto"),
        ("cp_de_242.xml", "242", "In Umlaufsetzen falschen Geldes"),
        ("cc_it_948.xml", "948", "Libro giornale, documenti"),
    ],
)
def test_marginal_notes(name: str, article: str, heading: str) -> None:
    assert _by_article(_act(name))[article].heading == heading


def test_heading_full_joins_the_marginal_notes() -> None:
    articles = _by_article(_act("cp_fr_sample.xml"))
    assert articles["111"].notes == ("Homicide", "Meurtre")
    assert articles["111"].heading_full == "Homicide / Meurtre"
    assert articles["48"].heading_full == (
        "Atténuation de la peine / Circonstances atténuantes"
    )
    cpp = _by_article(_act("cpp_fr_title10.xml"))["429"]
    assert cpp.heading_full == "Prétentions"


def test_repealed_groups_and_editorial_marks_are_dropped() -> None:
    # "2 a …": a repealed paragraph 2a.
    assert [
        p.number for p in _by_article(_act("lstup_fr_9.xml"))["9"].paragraphs
    ] == [
        "1",
        "2",
        "4",
        "5",
    ]
    # "2bis und 2ter …", "4 und 5bis …".
    avig = _by_article(_act("avig_de_13.xml"))
    assert [p.number for p in avig["13"].paragraphs] == ["1", "2", "4", "5"]
    assert [p.number for p in avig["14"].paragraphs] == ["1", "2", "3"]
    # The Constitution's "*" (transitional provision in art. 197).
    cst = _by_article(_act("cst_fr_sample.xml"))
    assert cst["62"].heading == "Instruction publique"
    assert "*" not in cst["118"].text


def test_label_written_inside_the_item_text() -> None:
    article = _by_article(_act("cpc_fr_250.xml"))["250"]
    companies = dict(article.paragraphs[0].letters)["c"]
    assert "14. réinscription au registre du commerce" in companies
    assert "14.réinscription" not in article.text


@pytest.mark.parametrize(
    "document",
    [b"", b"not xml", b"<html><body/></html>", "<akomaNtoso/>"],
)
def test_invalid_documents(document: bytes | str) -> None:
    with pytest.raises(FedlexParseError):
        parse_act(document)
