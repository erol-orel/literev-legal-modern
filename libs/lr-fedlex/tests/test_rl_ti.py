"""Ticino's Raccolta delle leggi (RL): the listing and the act pages.

The fixtures are real pages of www3.ti.ch trimmed to a few articles: the
listing (``elenco-atti``), the fire protection regulation (705.210 RPA:
capoversi, letters, nested dashes, a repealed article and paragraph, a
footnote), the Constitution (101.000: titles, notes over several articles,
« Art. 34 » with a superscript « bis », a repealed article) and the
judiciary act (177.100 LOG: a repealed group « Art. 9-16 », lists nested in
a list).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import requests

from lr_fedlex.cantonal import (
    CantonalClient,
    CantonalListing,
    CantonalNoArticle,
    CantonalNotFound,
    CantonalParseError,
    import_cantonal_act,
)
from lr_fedlex.parser import ParsedArticle
from lr_fedlex.rl_ti import (
    RL_HOST,
    RlSource,
    parse_rl_act,
    parse_rl_listing,
    rl_page,
)

FIXTURES = Path(__file__).parent / "fixtures"
BASE = "https://www3.ti.ch/CAN/RLeggi/public/index.php/raccolta-leggi"


def page(name: str) -> str:
    return (FIXTURES / f"rl_ti_{name}_html.txt").read_text("utf-8")


def articles(name: str, number: str, key: str) -> dict[str, ParsedArticle]:
    parsed = parse_rl_act(page(name), number, key)
    ((lang, read),) = parsed.articles
    assert lang == "it"
    return {article.article: article for article in read}


class _Response:
    def __init__(self, status: int, body: str = "") -> None:
        self.status_code = status
        self.content = body.encode("utf-8")
        self.encoding = "utf-8"


class _Session:
    def __init__(self, answers: dict[str, Any]) -> None:
        self.answers = answers
        self.urls: list[str] = []

    def get(self, url: str, *, headers: dict[str, str], timeout: float) -> Any:
        self.urls.append(url)
        answer = self.answers[url]
        if isinstance(answer, Exception):
            raise answer
        return answer


def source(answers: dict[str, Any]) -> tuple[RlSource, _Session]:
    session = _Session(answers)
    client = CantonalClient(
        [RL_HOST],
        session=session,  # type: ignore[arg-type]
        delay=0,
        backoff=0,
        sleep=lambda _: None,
    )
    return RlSource(client), session


def test_the_listing_gives_number_title_and_id_of_each_act() -> None:
    listing = parse_rl_listing(page("elenco"))

    assert [entry.number for entry in listing] == [
        "101.000",
        "110.100",
        "110.110",
        "120.300",
        "705.210",
        "861.110",
    ]
    by_number = {entry.number: entry for entry in listing}
    assert by_number["705.210"] == CantonalListing(
        number="705.210",
        title="Regolamento sulla protezione antincendio (RPA)",
        key="808",
    )
    # « -18 dicembre 1985 »: the date is dropped without its space too.
    assert by_number["861.110"].title == (
        "Regolamento di applicazione della legge sull\u2019abitazione"
    )
    assert by_number["101.000"].key == "1"


def test_a_page_without_acts_is_no_listing() -> None:
    with pytest.raises(CantonalParseError):
        parse_rl_listing("<html><body><ul></ul></body></html>")


def test_the_header_gives_title_abbreviation_and_version() -> None:
    parsed = parse_rl_act(page("rpa"), "705.210", "808")

    assert parsed.act.canton == "TI"
    assert parsed.act.number == "705.210"
    assert parsed.act.sr == "TI 705.210"
    assert parsed.act.titles == (
        ("it", "Regolamento sulla protezione antincendio"),
    )
    assert parsed.act.abbreviations == (("it", "RPA"),)
    assert parsed.act.all_abbreviations == ("RPA", "RPA/TI")
    assert parsed.act.url("it") == rl_page("808")
    assert rl_page("808") == f"{BASE}/legge/num/808"
    # « del 6 dicembre 2023 (stato 18 dicembre 2026) ».
    assert parsed.version_date == "2026-12-18"
    assert parsed.valid_until == ""


def test_an_article_has_its_heading_capoversi_and_letters() -> None:
    read = articles("rpa", "705.210", "808")

    first = read["1"]
    # « Oggetto (art. 1 LPA) »: the provision applied is left out.
    assert first.heading == "Oggetto"
    assert first.section_path == ("Capitolo primo Disposizioni generali",)
    assert first.paragraphs[0].number == ""
    assert first.paragraphs[0].text.startswith("Il presente regolamento")

    third = read["3"]
    # The footnote call « [1] » after « Art. 3 » is dropped.
    assert [p.number for p in third.paragraphs] == ["1", "2"]
    assert "[1]" not in third.text
    letters = third.paragraphs[1].letters
    assert letters[0] == ("a", "la compartimentazione tagliafuoco;")
    assert [label for label, _ in letters] == list("abcdefghi")
    # The provision applied on a line of its own is left out too.
    assert read["5"].heading == (
        "Collaudo dell\u2019installazione di un impianto di rivelazione incendio "
        "o di spegnimento"
    )
    assert not read["5"].text.startswith("(art.")


def test_dashes_under_a_letter_are_written_into_it() -> None:
    read = articles("rpa", "705.210", "808")

    letters = read["6"].paragraphs[1].letters
    assert [label for label, _ in letters] == ["a", "b"]
    assert letters[0][1] == "ogni dieci anni per: - edifici amministrativi;"
    # Dashes without a letter are the paragraph's items.
    commission = read["11"]
    members = commission.paragraphs[1]
    assert members.number == "1bis"
    assert members.letters[0] == (
        "-",
        "Associazione Svizzera d\u2019Assicurazioni;",
    )
    assert members.letters[-1] == ("-", "Comuni.")
    # The text after the list is a paragraph without a number.
    assert commission.paragraphs[2].number == ""
    assert commission.paragraphs[2].text.startswith("Della stessa")
    assert commission.paragraphs[3].number == "1ter"


def test_repealed_articles_and_paragraphs_are_left_out() -> None:
    parsed = parse_rl_act(page("rpa"), "705.210", "808")
    read = {article.article: article for article in parsed.articles[0][1]}

    # « Art. 8 …[8] ».
    assert "8" not in read
    assert parsed.repealed == ("8",)
    # « 7 …[7] »: the paragraph goes, the others stay.
    assert [p.number for p in read["7"].paragraphs] == ["1", "6", "8"]


def test_a_number_holding_the_first_letter_of_the_text_is_split() -> None:
    read = articles("rpa", "705.210", "808")

    numbers = [p.number for p in read["13"].paragraphs]
    assert numbers == ["1", "2", "3", "4", "4bis", "5"]
    assert read["13"].paragraphs[4].text.startswith("Il termine")


def test_what_follows_the_last_article_is_not_read() -> None:
    read = articles("rpa", "705.210", "808")

    last = read["14"]
    assert [p.number for p in last.paragraphs] == ["1", "2"]
    assert "Pubblicato" not in last.text
    assert "Allegato" not in last.text
    assert list(read)[-1] == "14"
    assert read["14"].heading == "Entrata in vigore"
    assert read["14"].section_path == (
        "Capitolo quarto Organizzazione della protezione antincendio",
    )


def test_titles_and_lettered_parts_make_the_section_path() -> None:
    parsed = parse_rl_act(page("costituzione"), "101.000", "1")
    read = {article.article: article for article in parsed.articles[0][1]}

    assert parsed.act.titles == (
        ("it", "Costituzione della Repubblica e Cantone Ticino"),
    )
    assert parsed.act.abbreviations == (("it", ""),)
    # « (stato 1° ottobre 2026) ».
    assert parsed.version_date == "2026-10-01"
    assert parsed.act.kind == "core"
    assert read["1"].section_path == ("TITOLO I Natura e scopo del Cantone",)
    assert read["51"].section_path == (
        "TITOLO VIII Autorità",
        "A. Norme comuni",
    )
    assert read["66"].section_path == (
        "TITOLO VIII Autorità",
        "C. Potere esecutivo",
    )
    assert read["96"].section_path == ("TITOLO X Norme transitorie e finali",)
    assert parsed.repealed == ("67",)


def test_notes_above_an_article_keep_their_topic() -> None:
    read = articles("costituzione", "101.000", "1")

    assert read["16"].heading == "1.2 autonomia residua"
    assert read["16"].heading_full == (
        "Comune / 1. garanzia / 1.1 autonomia / 1.2 autonomia residua"
    )
    # « 2. organizzazione » alone above Art. 17: still the Comune's.
    assert read["17"].heading_full == "Comune / 2. organizzazione"
    assert read["18"].heading_full == "Comune / 3. elezione"
    assert read["27"].heading_full == (
        "Diritti politici / 1. organizzazione ed esercizio"
    )


def test_a_superscript_suffix_belongs_to_the_article_number() -> None:
    read = articles("costituzione", "101.000", "1")

    assert {"34", "34bis", "34ter", "34quater"} <= set(read)
    assert read["34bis"].heading == "Principi generali"
    assert read["34bis"].section_path == ("TITOLO Vbis Regime finanziario",)
    assert [p.number for p in read["34bis"].paragraphs] == ["1", "2", "3"]
    assert read["34quater"].paragraphs[0].text.startswith("La revisione")


def test_a_repealed_group_lists_each_article() -> None:
    parsed = parse_rl_act(page("log"), "177.100", "132")

    assert parsed.repealed == tuple(str(number) for number in range(9, 17))
    assert parsed.act.abbreviations == (("it", "LOG"),)
    assert parsed.version_date == "2026-08-21"


def test_lists_inside_a_list_are_written_into_their_item() -> None:
    read = articles("log", "177.100", "132")

    article = read["48"]
    assert article.section_path == (
        "TITOLO II Autorità giudiziarie",
        "Capitolo IV Tribunale di appello",
        "Sezione 2 Sezione di diritto civile",
    )
    (paragraph,) = article.paragraphs
    assert [label for label, _ in paragraph.letters] == ["a", "b"]
    first = paragraph.letters[0][1]
    assert first.startswith(
        "la Prima Camera civile, di tre membri, che giudica: "
        "in seconda istanza: 1. gli appelli"
    )
    # « 8a) » and « e, nella composizione … » stay in the letter, the
    # repealed points « 4. …; » go.
    assert "; 8a. i reclami contro le decisioni in materia di spese" in first
    assert "e, nella composizione di un giudice unico, decide:" in first
    assert "…" not in first
    assert "; 5. i ricorsi" in first


def test_a_page_that_is_no_act_is_refused() -> None:
    with pytest.raises(CantonalParseError):
        parse_rl_act("<html><body><p>Errore</p></body></html>", "1.0", "1")
    no_article = page("rpa").split('<p style="margin:12pt')[0]
    with pytest.raises(CantonalNoArticle):
        parse_rl_act(no_article, "705.210", "808")


def test_the_listing_title_completes_a_header_without_abbreviation() -> None:
    header_less = page("rpa").replace("(RPA)</span>", "</span>")
    parsed = parse_rl_act(
        header_less,
        "705.210",
        "808",
        title="Regolamento sulla protezione antincendio (RPA)",
    )

    assert parsed.act.abbreviations == (("it", "RPA"),)


def test_the_source_reads_the_listing_and_an_act() -> None:
    rl, session = source(
        {
            f"{BASE}/elenco-atti": _Response(200, page("elenco")),
            f"{BASE}/legge-piatta/num/808": _Response(200, page("rpa")),
        }
    )

    listing = rl.fetch_index("TI")
    entry = next(item for item in listing if item.number == "705.210")
    imported = import_cantonal_act(rl, "TI", entry)

    assert session.urls == [
        f"{BASE}/elenco-atti",
        f"{BASE}/legge-piatta/num/808",
    ]
    ((lang, documents),) = imported.documents
    assert lang == "it"
    first = documents[0]
    assert first["sr"] == "TI 705.210"
    assert first["article"] == "1"
    assert first["act_abbr"] == "RPA"
    assert first["act_kind"] == "ordinance"
    assert first["version_date"] == "2026-12-18"
    assert first["url"] == f"{BASE}/legge/num/808"
    assert first["version_articles"] == len(documents)


def test_the_source_refuses_another_canton_and_reports_failures() -> None:
    rl, _ = source({f"{BASE}/legge-piatta/num/1": _Response(404)})

    with pytest.raises(ValueError):
        rl.fetch_index("VD")
    with pytest.raises(CantonalParseError):
        rl.fetch_act("TI", CantonalListing(number="101.000", title=""))
    with pytest.raises(CantonalNotFound):
        rl.fetch_act("TI", CantonalListing("101.000", "", key="1"))

    other, _ = source(
        {f"{BASE}/legge-piatta/num/808": _Response(200, page("rpa"))}
    )
    with pytest.raises(CantonalParseError):
        import_cantonal_act(
            other, "TI", CantonalListing("101.000", "", key="808")
        )

    broken, _ = source(
        {f"{BASE}/elenco-atti": requests.ConnectionError("down")}
    )
    with pytest.raises(Exception, match="ConnectionError"):
        broken.fetch_index("TI")
