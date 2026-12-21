"""The acts of Jura, read from the RSJU (``rsju.jura.ch``).

The fixtures are real answers of December 2026: the sitemap and the list
of the category 10, trimmed to a few entries, and four PDFs: the act on
the organisation of the courts (181.1, footnote calls glued to the
article numbers, repealed articles and a repealed range), the regulation
of the judicial council (181.112, items and text after them), the last
pages of the constitution (101, its transitional provisions numbering
their articles again) and a notice « non publié » (922.111.1, no article).
"""

from __future__ import annotations

import re

from pathlib import Path
from typing import Any

import pytest

from lr_fedlex.cantonal import (
    CantonalClient,
    CantonalListing,
    CantonalNoArticle,
    CantonalParseError,
)
from lr_fedlex.rsju import (
    RSJU_HOST,
    RsjuSource,
    parse_rsju_categories,
    parse_rsju_list,
    parse_rsju_pdf,
    rsju_version_date,
)

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def read(name: str, number: str) -> Any:
    return parse_rsju_pdf(
        fixture(name),
        number=number,
        title="Loi  d'organisation judiciaire (LOJ)",
        page=f"https://{RSJU_HOST}/fr/viewdocument.html?idn=20024&id=36876",
        version_date="2025-12-01",
    )


@pytest.fixture(scope="module")
def loj() -> Any:
    return read("rsju_181_1.pdf", "181.1")


def articles(parsed: Any) -> dict[str, Any]:
    ((lang, found),) = parsed.articles
    assert lang == "fr"
    return {article.article: article for article in found}


def test_categories_leave_out_the_abrogated_texts() -> None:
    page = fixture("rsju_sitemap_html.txt").decode("utf-8")
    assert parse_rsju_categories(page) == (
        "20001",
        "20002",
        "20003",
        "20004",
        "20005",
        "20006",
    )
    with pytest.raises(CantonalParseError):
        parse_rsju_categories("<html></html>")


def test_list_reads_each_act_once() -> None:
    entries = parse_rsju_list(
        fixture("rsju_list_20002_html.txt").decode("utf-8")
    )
    assert [entry.number for entry in entries][:4] == [
        "101",
        "102",
        "102.1",
        "102.141.1",
    ]
    assert len(entries) == len({entry.number for entry in entries}) == 10
    assert entries[0] == CantonalListing(
        number="101",
        title="Constitution de la République et Canton du Jura",
        key="/fr/viewdocument.html?idn=20002&id=36641",
    )
    # A category of subcategories only lists no act.
    assert parse_rsju_list(fixture("rsju_sitemap_html.txt").decode()) == ()


def test_version_date_from_the_file_name() -> None:
    header = 'attachment; filename="913.1_01.07.2026.pdf"'
    assert rsju_version_date(header) == "2026-07-01"
    assert rsju_version_date("") == ""


def test_act_entry(loj: Any) -> None:
    assert loj.act.sr == "JU 181.1"
    assert loj.act.titles == (("fr", "Loi d'organisation judiciaire (LOJ)"),)
    assert loj.act.url("fr").endswith("viewdocument.html?idn=20024&id=36876")
    assert loj.version_date == "2025-12-01"


def test_articles_in_order_without_footnote_calls(loj: Any) -> None:
    found = articles(loj)
    assert len(found) == 78
    assert list(found)[:9] == ["1", "2", "3", "4", "6", "7", "8", "8a", "8b"]
    assert list(found)[-3:] == ["76", "77", "78"]
    # « Art. 633) » is article 6 and note 33, « Art. 77)20) » article 7.
    assert found["6"].heading == "Effectifs"
    assert (
        found["6"]
        .paragraphs[0]
        .text.startswith(
            "Le Parlement fixe, par voie d'arrêté, les effectifs des juges"
        )
    )
    assert (
        found["6"]
        .paragraphs[0]
        .text.endswith("par les législations fédérale et cantonale.")
    )
    for article in found.values():
        for paragraph in article.paragraphs:
            assert re.fullmatch(r"(\d+[a-z]*)?", paragraph.number)


def test_paragraphs_items_and_headings(loj: Any) -> None:
    article = articles(loj)["7"]
    assert article.heading == "Eligibilité et élection a) Eligibilité"
    assert article.section_path == (
        "CHAPITRE II : Organisation du pouvoir judiciaire",
    )
    first, second = article.paragraphs
    assert first.number == "1"
    assert first.text == (
        "Est éligible en qualité de juge et de procureur toute personne :"
    )
    assert [label for label, _ in first.letters] == ["a", "b", "c", "d"]
    assert first.letters[0][1].startswith(
        "qui a l'exercice des droits civils;"
    )
    assert second.number == "2"
    assert articles(loj)["74b"].section_path == (
        "CHAPITRE IX : Dispositions transitoires et finales",
    )


def test_repealed_articles_and_ranges(loj: Any) -> None:
    assert loj.repealed == (
        "5",
        "11a",
        "23",
        "37",
        "39",
        "40",
        "41",
        "42",
        "45",
        "58",
        "71",
    )
    assert not set(loj.repealed) & set(articles(loj))


def test_text_after_items_is_a_paragraph_of_its_own() -> None:
    found = articles(read("rsju_181_112.pdf", "181.112"))
    assert list(found) == [
        "1",
        "2",
        "3",
        "4",
        "5",
        "6",
        "7",
        "8",
        "8a",
        "8b",
        "9",
        "10",
        "11",
    ]
    numbers = [paragraph.number for paragraph in found["4"].paragraphs]
    assert numbers == ["1", "2", "", "3"]
    assert found["4"].paragraphs[1].letters[-1] == (
        "h",
        "le procureur général est remplacé, selon l'ordre d'ancienneté, "
        "par un procureur.",
    )
    assert found["4"].paragraphs[2].text == (
        "A ancienneté égale, le membre le plus âgé est remplaçant."
    )
    # A margin note split in two runs (« Empêchement » « s »).
    assert found["5"].heading == "Empêchements"


def test_transitional_numbering_is_left_out() -> None:
    parsed = read("rsju_101_end.pdf", "101")
    found = articles(parsed)
    assert list(found)[-1] == "137"
    assert "1" not in found and "10" not in found
    assert parsed.repealed == ("138", "139")


def test_pdf_without_article() -> None:
    with pytest.raises(CantonalNoArticle):
        read("rsju_922_111_1.pdf", "922.111.1")
    with pytest.raises(CantonalParseError):
        read("rsju_sitemap_html.txt", "1")


class _Response:
    def __init__(self, body: bytes, headers: dict[str, str]) -> None:
        self.status_code = 200
        self.content = body
        self.headers = headers
        self.encoding = "utf-8"


class _Session:
    def __init__(self, answers: dict[str, _Response]) -> None:
        self.answers = answers
        self.urls: list[str] = []

    def get(self, url: str, *, headers: dict[str, str], timeout: float) -> Any:
        self.urls.append(url)
        return self.answers[url]


def source(answers: dict[str, _Response]) -> tuple[RsjuSource, _Session]:
    session = _Session(answers)
    client = CantonalClient(
        [RSJU_HOST],
        session=session,  # type: ignore[arg-type]
        delay=0,
        sleep=lambda _: None,
    )
    return RsjuSource(client), session


def test_source_reads_the_index_and_an_act() -> None:
    base = f"https://{RSJU_HOST}"
    sitemap = _Response(fixture("rsju_sitemap_html.txt"), {})
    listing = _Response(fixture("rsju_list_20002_html.txt"), {})
    empty = _Response(b"<html></html>", {})
    answers = {
        f"{base}/Scripts/Modules/Sitemap/Sitemap.aspx?idn=9574": sitemap,
        **{
            f"{base}/Scripts/Modules/CustomView/List.aspx?idn={idn}"
            "&name=SubCategories": listing if idn == "20002" else empty
            for idn in ("20001", "20002", "20003", "20004", "20005", "20006")
        },
        f"{base}/fr/viewdocument.html?idn=20024&id=38103&download=1": _Response(
            fixture("rsju_181_112.pdf"),
            {
                "Content-Disposition": (
                    'attachment; filename="181.112_10.11.2017.pdf"'
                )
            },
        ),
    }
    rsju, session = source(answers)
    index = rsju.fetch_index("JU")
    assert len(index) == 10 and index[0].number == "101"
    parsed = rsju.fetch_act(
        "JU",
        CantonalListing(
            number="181.112",
            title="Règlement du Conseil de surveillance de la magistrature",
            key="/fr/viewdocument.html?idn=20024&id=38103",
        ),
    )
    assert parsed.version_date == "2017-11-10"
    assert parsed.act.page == f"{base}/fr/viewdocument.html?idn=20024&id=38103"
    assert len(parsed.articles[0][1]) == 13
    assert session.urls[-1].endswith("id=38103&download=1")
    with pytest.raises(CantonalParseError):
        rsju.fetch_act("JU", CantonalListing(number="1", title="", key="/x"))
