"""silgeneve.ch: parsing trimmed real act pages, the client, the import.

The fixtures are pages of silgeneve.ch (official acts, not protected by
copyright: art. 5 LDA), trimmed to a few articles and kept in their
windows-1252 encoding.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import requests

from lr_fedlex import (
    GenevaAct,
    SilgeneveClient,
    SilgeneveError,
    SilgeneveNoArticle,
    SilgeneveNotFound,
    SilgeneveParseError,
    import_geneva_act,
    parse_silgeneve_act,
    rsge_table_acts,
    rsge_table_numbers,
)

FIXTURES = Path(__file__).parent / "fixtures"


def page(name: str) -> bytes:
    return (FIXTURES / f"silgeneve_{name}_html.txt").read_bytes()


def articles(name: str) -> dict[str, Any]:
    return {
        article.article: article
        for article in parse_silgeneve_act(page(name)).articles
    }


def test_header_gives_number_title_abbreviation_and_version() -> None:
    act = parse_silgeneve_act(page("lacp"))
    assert act.sr == "E 4 10"
    assert act.lang == "fr"
    assert act.abbreviation == "LaCP"
    assert act.title == (
        "Loi d'application du code pénal suisse et d'autres lois fédérales "
        "en matière pénale"
    )
    # « Dernières modifications au 26 janvier 2024 ».
    assert act.version_date == "2024-01-26"


def test_articles_paragraphs_letters_and_headings() -> None:
    found = articles("lacp")
    assert list(found)[:4] == ["1", "2", "3", "9"]
    first = found["1"]
    assert first.heading == "Objet"
    assert first.section_path == ("Titre I Dispositions générales",)
    assert [p.number for p in first.paragraphs] == ["1", "2"]
    letters = first.paragraphs[0].letters
    assert [code for code, _ in letters] == list("abcdefghij")
    # The footnote call after letter h is not part of its text.
    assert letters[7][1].endswith("(ci-après : LSCPT);")
    assert first.paragraphs[1].text.startswith(
        "Elle complète les dispositions"
    )
    assert (
        found["3"].heading
        == "Tribunal d'application des peines et des mesures"
    )
    assert found["3"].section_path == (
        "Titre II Application du code pénal suisse (CP)",
        "Chapitre I Autorités judiciaires",
    )


def test_inserted_article_and_unnumbered_paragraph() -> None:
    article = articles("lacp")["10a"]
    assert article.heading.startswith("Activités de la police")
    assert article.paragraphs[0].number == ""
    assert article.paragraphs[0].text.startswith(
        "En matière de procédure pénale"
    )
    assert article.eid == ""


def test_repealed_article_is_listed_not_returned() -> None:
    act = parse_silgeneve_act(page("lacp"))
    assert "19" in act.repealed
    assert "19" not in {article.article for article in act.articles}
    assert "20" in {article.article for article in act.articles}


def test_whole_act_without_its_history_table() -> None:
    act = parse_silgeneve_act(page("lrec"))
    assert act.sr == "A 2 40" and act.abbreviation == "LREC"
    # « Dernières modifications au 1<sup>er</sup> mai 2018 ».
    assert act.version_date == "2018-05-01"
    assert [article.article for article in act.articles] == [
        "1",
        "2",
        "3",
        "4",
        "6",
        "7",
        "8",
        "9",
        "10",
        "11",
    ]
    assert act.repealed == ("5",)
    assert all("Date d'adoption" not in a.text for a in act.articles)
    last = act.articles[-1]
    assert last.heading == "Dispositions transitoires"
    assert last.text.endswith("à l'époque où ils ont eu lieu.")


def test_table_rows_become_items() -> None:
    article = articles("rtfmp")["4"]
    letters = article.paragraphs[0].letters
    assert letters[0] == (
        "a",
        "délivrance de copies (papier ou numérique), jusqu'au format A3 "
        "inclus, par page 1 fr.",
    )
    assert [code for code, _ in letters][:3] == ["a", "b", "c"]


def test_sub_notes_and_header_typed_in_another_style() -> None:
    act = parse_silgeneve_act(page("lrgc"))
    found = {article.article: article for article in act.articles}
    # « Publication » is a sub-note of art. 42, kept as an unnumbered paragraph.
    assert found["42"].paragraphs[0].text == "Publication"
    assert found["42"].paragraphs[1].number == "1"
    # « Art. 43 Contenu » is styled as a sub-note on the page.
    assert found["43"].heading == "Contenu"
    codes = [code for code, _ in found["43"].paragraphs[0].letters]
    # Letter g was repealed: only its footnote call is left.
    assert "g" not in codes and "h" in codes
    # « [Art. 73, 74] »: a repealed group; the preamble is no article.
    assert {"73", "74"} <= set(act.repealed)
    assert "Préambule" in act.skipped
    assert "78a" in found


def test_text_after_the_last_rule_and_nested_items() -> None:
    act = parse_silgeneve_act(page("lcp"))
    found = {article.article: article for article in act.articles}
    # « 1. Vente de biens immeubles » is a heading typed as text.
    assert found["117"].section_path[-2:] == (
        "§ 4 Ventes",
        "1. Vente de biens immeubles",
    )
    # The extract of an amending act after the rule is not art. 4 LCP.
    assert "4" not in found
    assert "text after the act's last rule" in act.skipped
    # Items « 1° … » under a letter are written into its text.
    paragraph = next(p for p in found["459"].paragraphs if p.number == "7")
    first = paragraph.letters[0][1]
    assert "1° jusqu'à 31 kW 182 fr." in first
    assert "5° en sus" in first


def test_version_without_modification_date_falls_back_to_entry_into_force() -> (
    None
):
    act = parse_silgeneve_act(page("laslp"))
    assert act.sr == "J 4 04"
    assert act.version_date >= "2025-01-01"


def test_page_that_is_no_act_is_refused() -> None:
    with pytest.raises(SilgeneveParseError):
        parse_silgeneve_act(b"<html><body><p>Erreur</p></body></html>")


def test_a_single_article_act_has_its_article_unique() -> None:
    # rsGE L 5 15 (LOECA, 1878): « Article unique ».
    act = parse_silgeneve_act(page("loeca"))
    assert act.sr == "L 5 15"
    [article] = act.articles
    assert article.article == "unique"
    assert article.paragraphs[0].text.startswith("Tout entrepreneur est tenu")


def test_an_act_without_articles_is_told_apart() -> None:
    # rsGE A 1 01, the Act of Union of 1814, is running text.
    with pytest.raises(SilgeneveNoArticle, match="A 1 01: no article"):
        parse_silgeneve_act(page("acu"))


# Client ----------------------------------------------------------------------


class FakeResponse:
    def __init__(self, status_code: int, content: bytes = b"") -> None:
        self.status_code = status_code
        self.content = content


class FakeSession:
    def __init__(self, answers: list[Any]) -> None:
        self.answers = list(answers)
        self.calls: list[tuple[str, dict[str, str]]] = []

    def get(
        self, url: str, *, headers: dict[str, str], timeout: float
    ) -> FakeResponse:
        self.calls.append((url, headers))
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class Clock:
    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def make_client(
    answers: list[Any], clock: Clock, **options: Any
) -> tuple[SilgeneveClient, FakeSession]:
    session = FakeSession(answers)
    client = SilgeneveClient(
        session=session,  # type: ignore[arg-type]
        sleep=clock.sleep,
        clock=clock,
        **options,
    )
    return client, session


def test_client_fetches_the_act_page_with_a_generic_user_agent() -> None:
    clock = Clock()
    client, session = make_client([FakeResponse(200, page("lpa"))], clock)
    assert client.fetch_act("E 5 10") == page("lpa")
    url, headers = session.calls[0]
    assert url == "https://silgeneve.ch/legis/data/rsg_e5_10.htm"
    assert headers["User-Agent"].startswith("literev-silgeneve/")


def test_client_waits_between_requests() -> None:
    clock = Clock()
    client, _ = make_client(
        [FakeResponse(200, b"x"), FakeResponse(200, b"y")], clock, delay=2.0
    )
    client.get("https://silgeneve.ch/legis/data/rsg_e5_10.htm")
    client.get("https://silgeneve.ch/legis/data/rsg_e4_10.htm")
    assert clock.sleeps == [2.0]


def test_client_retries_server_errors_and_network_failures() -> None:
    clock = Clock()
    client, session = make_client(
        [
            FakeResponse(503),
            requests.ConnectionError("reset"),
            FakeResponse(200, b"page"),
        ],
        clock,
        delay=0.0,
        backoff=1.0,
    )
    assert (
        client.get("https://silgeneve.ch/legis/data/rsg_e5_10.htm") == b"page"
    )
    assert len(session.calls) == 3
    assert clock.sleeps == [1.0, 2.0]


def test_client_reports_a_missing_act_and_gives_up() -> None:
    clock = Clock()
    client, _ = make_client([FakeResponse(404)], clock)
    with pytest.raises(SilgeneveNotFound):
        client.fetch_act("E 9 99")
    client, _ = make_client([FakeResponse(503)] * 2, clock, retries=2)
    with pytest.raises(SilgeneveError):
        client.fetch_act("E 5 10")


def test_client_reads_silgeneve_only() -> None:
    client, session = make_client([], Clock())
    with pytest.raises(SilgeneveError):
        client.get("https://example.org/rsg_e5_10.htm")
    with pytest.raises(SilgeneveError):
        client.get("http://silgeneve.ch/legis/data/rsg_e5_10.htm")
    assert session.calls == []


# Import ----------------------------------------------------------------------


class PageClient:
    def __init__(self, pages: dict[str, bytes]) -> None:
        self.pages = pages
        self.fetched: list[str] = []

    def fetch_act(self, number: str) -> bytes:
        self.fetched.append(number)
        return self.pages[number]


def test_import_builds_documents_from_the_page() -> None:
    client = PageClient({"E 5 10": page("lpa")})
    result = import_geneva_act(client, "e 5 10")  # type: ignore[arg-type]
    assert client.fetched == ["E 5 10"]
    assert result.act == GenevaAct(
        "E 5 10", "LPA", "Loi sur la procédure administrative"
    )
    documents = {doc["article"]: doc for doc in result.documents}
    assert documents["62"]["heading"] == "Délai de recours"
    assert (
        documents["62"]["version_date"] == result.version_date == "2025-06-01"
    )
    assert documents["62"]["version_articles"] == len(result.documents)
    assert documents["62"]["paragraphs"][0]["letters"][0][0] == "a"


def test_import_keeps_catalogue_aliases_and_refuses_another_act() -> None:
    client = PageClient({"F 2 10": page("lpa")})
    with pytest.raises(SilgeneveParseError):
        import_geneva_act(client, "F 2 10")  # type: ignore[arg-type]
    with pytest.raises(ValueError):
        import_geneva_act(client, "LPA")  # type: ignore[arg-type]


def _row(slug: str, number: str, title: str) -> str:
    return (
        f'<tr><td><p><a href="htm/rsg_{slug}.htm">{number}</a></p></td>'
        f"<td><p>{title}</p></td></tr>"
    )


def test_the_rsge_table_gives_every_act_once() -> None:
    table = "".join(
        (
            _row("a1_01", "A 1 01", "Acte d&#8217;union (AcU-GE-CH)"),
            _row(
                "e3_10",
                "E 3 10",
                "Loi sur le Tribunal des\nprud'hommes (LTPH)",
            ),
            _row("e3_10p03", "E 3 10.03", "Règlement (RTPH)"),
            _row(
                "e3_10", "E 3 10", "Loi sur le Tribunal des prud'hommes (LTPH)"
            ),
            _row("e4_55p0", "E 4 55.0", "Loi autorisant (L-CLDPA)"),
            '<tr><td><a href="content.htm">Contenu</a></td></tr>',
        )
    ).encode("windows-1252")
    assert rsge_table_numbers(table) == ["A 1 01", "E 3 10", "E 3 10.03"]
    ltph = rsge_table_acts(table)[1]
    assert (ltph.abbreviation, ltph.title) == (
        "LTPH",
        "Loi sur le Tribunal des prud'hommes",
    )
