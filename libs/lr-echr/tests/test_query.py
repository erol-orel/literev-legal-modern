"""Tests for the HUDOC query builder."""

from __future__ import annotations

import datetime

import pytest

from lr_echr.query import (
    SELECT_COLUMNS,
    HudocQuery,
    build_itemid_query,
    build_params,
    build_query,
)

BASE = (
    "contentsitename:ECHR AND "
    "(NOT (doctype=PR OR doctype=HFCOMOLD OR doctype=HECOMOLD))"
)


def test_default_query_targets_swiss_judgments_decisions_and_reports() -> None:
    assert build_query(HudocQuery()) == (
        f'{BASE} AND ((respondent="CHE")) AND '
        '((documentcollectionid2="JUDGMENTS") OR '
        '(documentcollectionid2="DECISIONS") OR '
        '(documentcollectionid2="REPORTS")) AND '
        '((languageisocode="FRE") OR (languageisocode="ENG"))'
    )


def test_query_with_dates_and_articles() -> None:
    query = HudocQuery(
        respondents=("CHE", "ITA"),
        collections=("GRANDCHAMBER",),
        languages=("FRE",),
        since=datetime.date(2000, 1, 1),
        until=datetime.date(2010, 12, 31),
        articles=("5", "P1-1"),
    )
    assert build_query(query) == (
        f'{BASE} AND ((respondent="CHE") OR (respondent="ITA")) AND '
        '((documentcollectionid2="GRANDCHAMBER")) AND '
        '((languageisocode="FRE")) AND '
        '(kpdate>="2000-01-01T00:00:00.0Z" AND '
        'kpdate<="2010-12-31T00:00:00.0Z") AND '
        '((article="5") OR (article="P1-1"))'
    )


def test_query_with_one_date_bound() -> None:
    query = HudocQuery(until=datetime.date(1999, 6, 30))
    assert build_query(query).endswith('(kpdate<="1999-06-30T00:00:00.0Z")')


def test_query_without_respondent_filter() -> None:
    query = HudocQuery(respondents=())
    assert "respondent=" not in build_query(query)


def test_query_by_importance() -> None:
    query = HudocQuery(
        respondents=(), collections=("JUDGMENTS",), importance=(1, 2)
    )
    assert build_query(query) == (
        f'{BASE} AND ((documentcollectionid2="JUDGMENTS")) AND '
        '((importance="1") OR (importance="2")) AND '
        '((languageisocode="FRE") OR (languageisocode="ENG"))'
    )
    assert "importance=" not in build_query(HudocQuery())


@pytest.mark.parametrize("level", [0, 5])
def test_invalid_importance_is_rejected(level: int) -> None:
    with pytest.raises(ValueError, match="importance"):
        HudocQuery(importance=(level,))


def test_build_params_always_sends_a_sort() -> None:
    params = build_params(HudocQuery(), start=500, length=250)
    assert params["sort"] == "kpdate Descending,itemid Ascending"
    assert params["start"] == "500"
    assert params["length"] == "250"
    assert params["select"] == ",".join(SELECT_COLUMNS)
    assert params["query"] == build_query(HudocQuery())


def test_select_columns_cover_the_mapped_metadata() -> None:
    for column in (
        "itemid",
        "docname",
        "appno",
        "kpdate",
        "languageisocode",
        "conclusion",
        "article",
        "respondent",
        "doctypebranch",
        "ecli",
        "importance",
    ):
        assert column in SELECT_COLUMNS


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"respondents": ("Switzerland",)}, "respondent"),
        ({"respondents": ('CHE") OR (respondent="ITA',)}, "respondent"),
        ({"collections": ("JUDGEMENTS",)}, "collection"),
        ({"collections": ()}, "collection"),
        ({"languages": ("RUS",)}, "language"),
        ({"languages": ()}, "language"),
        ({"articles": ("5 § 5",)}, "article"),
        ({"articles": ('5") OR ("1',)}, "article"),
        (
            {
                "since": datetime.date(2020, 1, 2),
                "until": datetime.date(2020, 1, 1),
            },
            "since",
        ),
    ],
)
def test_invalid_filters_are_rejected(
    kwargs: dict[str, object], message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        HudocQuery(**kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize("article", ["5", "5-5", "5-1-c", "P1-1", "P7-4-1"])
def test_hudoc_article_codes_are_accepted(article: str) -> None:
    assert HudocQuery(articles=(article,)).articles == (article,)


def test_itemid_query() -> None:
    assert build_itemid_query(["001-231077", "001-177720"]) == (
        'contentsitename:ECHR AND ((itemid="001-231077") OR '
        '(itemid="001-177720"))'
    )


@pytest.mark.parametrize("itemid", ["", "231077", '001-1") OR ("x', "abc"])
def test_itemid_query_rejects_other_values(itemid: str) -> None:
    with pytest.raises(ValueError, match="itemid"):
        build_itemid_query([itemid])


def test_translations_can_be_requested() -> None:
    query = build_query(HudocQuery(languages=("GER", "ITA")))
    assert '((languageisocode="GER") OR (languageisocode="ITA"))' in query
