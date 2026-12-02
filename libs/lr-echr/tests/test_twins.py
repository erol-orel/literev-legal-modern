"""Tests for keeping one document when HUDOC files a text twice."""

from __future__ import annotations

from typing import Any

from lr_echr.mapping import map_record
from lr_echr.records import HudocRecord
from lr_echr.twins import Candidate, resolve_twins

FRENCH = (
    "EN FAIT\n\nLe requérant se plaint de la durée de la procédure et de la "
    "violation de son droit à un procès équitable. Il soutient que les "
    "autorités ne lui ont pas donné la possibilité de se défendre dans le "
    "délai fixé par la loi et que la décision du tribunal est arbitraire. "
    "La Commission estime que la requête est irrecevable."
)
ENGLISH = (
    "THE FACTS\n\nThe applicant complains of the length of the proceedings "
    "and of the violation of his right to a fair trial. He submits that the "
    "authorities did not give him the opportunity to defend himself within "
    "the time-limit and that the decision of the court was arbitrary. The "
    "Commission considers that the application is inadmissible."
)


def candidate(
    rows: dict[str, dict[str, Any]],
    itemid: str,
    language: str,
    text: str,
    *,
    ocr: bool = True,
    **columns: str,
) -> Candidate:
    record = HudocRecord.from_columns(
        {
            **rows["001-24341"],
            "itemid": itemid,
            "languageisocode": language,
            **columns,
        }
    )
    document = map_record(record, text, ocr=ocr)
    assert document is not None
    return Candidate(record, document)


def ids(candidates: list[Candidate]) -> list[str]:
    return [c.record.itemid for c in candidates]


def test_identical_bilingual_scans_keep_one_correctly_labelled(
    rows: dict[str, dict[str, Any]],
) -> None:
    # Both entries of a D&R scan hold the same (English) text; HUDOC labels
    # one of them French.
    french_label = candidate(rows, "001-1", "FRE", ENGLISH)
    english_label = candidate(rows, "001-2", "ENG", ENGLISH)
    kept, dropped = resolve_twins([french_label, english_label])
    assert ids(kept) == ["001-2"]
    assert ids(dropped) == ["001-1"]
    assert kept[0].document["language"] == "en"
    assert kept[0].document["duplicate_itemids"] == ["001-1"]


def test_relabelled_scan_is_kept_when_alone(
    rows: dict[str, dict[str, Any]],
) -> None:
    only = candidate(rows, "001-1", "FRE", ENGLISH)
    kept, dropped = resolve_twins([only])
    assert ids(kept) == ["001-1"] and dropped == []
    assert kept[0].document["language"] == "en"
    assert kept[0].document["duplicate_itemids"] == []


def test_html_text_beats_a_scan_in_the_same_language(
    rows: dict[str, dict[str, Any]],
) -> None:
    scan = candidate(rows, "001-1", "ENG", ENGLISH.replace("the", "tlie"))
    clean = candidate(rows, "001-2", "FRE", ENGLISH, ocr=False)
    kept, dropped = resolve_twins([scan, clean])
    assert ids(kept) == ["001-2"]
    assert ids(dropped) == ["001-1"]


def test_complete_twin_beats_a_truncated_one(
    rows: dict[str, dict[str, Any]],
) -> None:
    # 001-76799 / 001-76800 (Schenk): the longer scan stops mid-sentence.
    truncated = candidate(
        rows,
        "001-1",
        "ENG",
        ENGLISH
        + "\n\nAt the beginning of June 1981 the applicant underwent an "
        "operation in hospital. Y. arrived in Switzerland on 12 June 1981 and "
        "telephoned Mrs. Schenk on",
    )
    complete = candidate(rows, "001-2", "ENG", ENGLISH)
    assert truncated.document["truncated"] is True
    kept, dropped = resolve_twins([truncated, complete])
    assert ids(kept) == ["001-2"]
    assert ids(dropped) == ["001-1"]


def test_french_and_english_versions_are_both_kept(
    rows: dict[str, dict[str, Any]],
) -> None:
    french = candidate(rows, "001-1", "FRE", FRENCH)
    english = candidate(rows, "001-2", "ENG", ENGLISH)
    kept, dropped = resolve_twins([french, english])
    assert ids(kept) == ["001-1", "001-2"]
    assert dropped == []


def test_twins_of_twins_are_all_recorded(
    rows: dict[str, dict[str, Any]],
) -> None:
    # Two identical English scans and a clean English text.
    scan_a = candidate(rows, "001-1", "ENG", ENGLISH.replace("the", "tlie"))
    scan_b = candidate(rows, "001-2", "FRE", ENGLISH.replace("the", "tlie"))
    clean = candidate(rows, "001-3", "ENG", ENGLISH, ocr=False)
    kept, dropped = resolve_twins([scan_a, scan_b, clean])
    assert ids(kept) == ["001-3"]
    assert sorted(ids(dropped)) == ["001-1", "001-2"]
    assert kept[0].document["duplicate_itemids"] == ["001-1", "001-2"]


def test_different_cases_are_never_twins(
    rows: dict[str, dict[str, Any]],
) -> None:
    first = candidate(rows, "001-1", "ENG", ENGLISH)
    other_case = candidate(rows, "001-2", "ENG", ENGLISH, appno="99999/99")
    other_date = candidate(
        rows, "001-3", "ENG", ENGLISH, kpdate="1990-04-03T00:00:00"
    )
    kept, dropped = resolve_twins([first, other_case, other_date])
    assert ids(kept) == ["001-1", "001-2", "001-3"]
    assert dropped == []


def test_documents_without_application_number_are_not_grouped(
    rows: dict[str, dict[str, Any]],
) -> None:
    first = candidate(rows, "001-1", "ENG", ENGLISH, appno="")
    second = candidate(rows, "001-2", "ENG", ENGLISH, appno="")
    assert first.document["application_numbers"] == []
    kept, dropped = resolve_twins([first, second])
    assert ids(kept) == ["001-1", "001-2"]
    assert dropped == []
