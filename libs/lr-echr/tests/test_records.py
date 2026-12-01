"""Tests for parsing HUDOC metadata rows."""

from __future__ import annotations

import datetime

from typing import Any

import pytest

from lr_echr.records import HudocRecord


def test_judgment_row(records: dict[str, HudocRecord]) -> None:
    record = records["001-231077"]
    assert record.docname == "AFFAIRE I.L. c. SUISSE (N° 2)"
    assert record.language == "fr"
    assert record.kind == "judgment"
    assert record.branch == "CHAMBER"
    assert record.decision_date == datetime.date(2024, 2, 20)
    assert record.application_numbers == ("36609/16",)
    assert record.articles == ("3", "5", "5-1", "5-1-e", "5-4")
    assert record.respondents == ("CHE",)
    assert record.importance == 4
    assert record.ecli == "ECLI:CE:ECHR:2024:0220JUD003660916"
    assert not record.is_grand_chamber
    assert not record.is_commission
    assert not record.separate_opinion


def test_placeholder_rows(records: dict[str, HudocRecord]) -> None:
    # Roux c. Suisse exists in English only; the French entry announces a
    # translation that HUDOC has not published (its text answers 204).
    assert records["001-253732"].placeholder
    assert not records["001-253455"].placeholder


def test_grand_chamber_row(records: dict[str, HudocRecord]) -> None:
    record = records["001-99817"]
    assert record.language == "en"
    assert record.is_grand_chamber
    assert record.importance == 1
    assert record.separate_opinion


def test_several_application_numbers(records: dict[str, HudocRecord]) -> None:
    assert records["001-253228"].application_numbers == (
        "38204/19",
        "30379/21",
        "30786/21",
    )


def test_decision_rows(records: dict[str, HudocRecord]) -> None:
    court_decision = records["001-177720"]
    assert court_decision.kind == "decision"
    assert court_decision.branch == "ADMISSIBILITY"
    assert not court_decision.is_commission
    commission = records["001-24341"]
    assert commission.kind == "decision"
    assert commission.is_commission
    assert commission.decision_date == datetime.date(1990, 4, 2)


def test_pre_1998_court_admissibility_decision_is_a_commission_one(
    rows: dict[str, dict[str, Any]],
) -> None:
    # HUDOC files some 1980s Commission decisions under ADMISSIBILITY.
    columns = {
        **rows["001-177720"],
        "doctypebranch": "ADMISSIBILITY",
        "kpdate": "1986-12-01T00:00:00",
    }
    assert HudocRecord.from_columns(columns).is_commission
    columns["kpdate"] = "1998-12-15T00:00:00"
    assert not HudocRecord.from_columns(columns).is_commission


def test_screening_panel_decision_is_not_a_commission_one(
    rows: dict[str, dict[str, Any]],
) -> None:
    columns = {
        **rows["001-177720"],
        "doctypebranch": "SCREENINGPANEL",
        "kpdate": "1996-01-01T00:00:00",
    }
    record = HudocRecord.from_columns(columns)
    assert record.kind == "decision"
    assert not record.is_commission


def test_date_falls_back_to_judgement_and_decision_dates(
    rows: dict[str, dict[str, Any]],
) -> None:
    columns = {**rows["001-231077"], "kpdate": ""}
    assert HudocRecord.from_columns(columns).decision_date == datetime.date(
        2024, 2, 20
    )
    columns = {**rows["001-177720"], "kpdate": "garbage"}
    assert HudocRecord.from_columns(columns).decision_date == datetime.date(
        2017, 9, 12
    )
    columns = {
        **rows["001-177720"],
        "kpdate": "",
        "decisiondate": "",
        "judgementdate": "",
    }
    assert HudocRecord.from_columns(columns).decision_date is None


def test_messy_values_are_normalised(rows: dict[str, dict[str, Any]]) -> None:
    columns = {
        **rows["001-177720"],
        "docname": "  Z.S.   c. SUISSE ",
        "appno": "39488/14; ;39488/14;not-a-number",
        "importance": "x",
        "respondent": "che;ita",
        "article": None,
    }
    record = HudocRecord.from_columns(columns)
    assert record.docname == "Z.S. c. SUISSE"
    assert record.application_numbers == ("39488/14",)
    assert record.importance is None
    assert record.respondents == ("CHE", "ITA")
    assert record.articles == ()


def test_rows_without_itemid_or_with_other_languages_are_rejected(
    rows: dict[str, dict[str, Any]],
) -> None:
    with pytest.raises(ValueError, match="itemid"):
        HudocRecord.from_columns({**rows["001-177720"], "itemid": ""})
    with pytest.raises(ValueError, match="language"):
        HudocRecord.from_columns(
            {**rows["001-177720"], "languageisocode": "RUS"}
        )


def test_commission_report_row(rows: dict[str, dict[str, Any]]) -> None:
    record = HudocRecord.from_columns(
        {
            **rows["001-24341"],
            "doctype": "HEREP",
            "documentcollectionid2": "CASELAW;REPORTS;ENG",
        }
    )
    assert record.kind == "report"
    assert record.is_commission


def test_publication_and_extracted_numbers(
    rows: dict[str, dict[str, Any]],
) -> None:
    record = HudocRecord.from_columns(
        {
            **rows["001-24341"],
            "appno": "",
            "publishedby": "D.R. 65, p. 123",
            "extractedappno": "12425/86;5310/71;garbage",
        }
    )
    assert record.application_numbers == ()
    assert record.published_in == "D.R. 65, p. 123"
    assert record.extracted_application_numbers == ("12425/86", "5310/71")


@pytest.mark.parametrize(
    "language, docname, unofficial",
    [
        ("FRE", "AFFAIRE BUCHS c. SUISSE", False),
        ("ENG", "CASE OF BUCHS v. SWITZERLAND", False),
        (
            "FRE",
            "AFFAIRE BUCHS c. SUISSE - [Traduction française] par O. Bleicker",
            True,
        ),
        ("GER", "CASE OF BRUN v. SWITZERLAND", True),
        ("ITA", "CASE OF BRUN v. SWITZERLAND", True),
    ],
)
def test_unofficial_translations(
    rows: dict[str, dict[str, Any]],
    language: str,
    docname: str,
    unofficial: bool,
) -> None:
    record = HudocRecord.from_columns(
        {
            **rows["001-177720"],
            "languageisocode": language,
            "docname": docname,
        }
    )
    assert record.unofficial_translation is unofficial
