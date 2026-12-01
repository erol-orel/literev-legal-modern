"""Tests for the entscheidsuche.ch -> app ES schema mapper.

The fixtures under ``tests/data/entscheidsuche`` are real records fetched from
the public entscheidsuche endpoint (November 2026), with the decision text
trimmed to its first pages.
"""

from __future__ import annotations

import copy
import json

from pathlib import Path
from typing import Any

import pytest

from literev.libs.entscheidsuche import (
    COURTS_BY_SOURCE,
    citation,
    court_for_record,
    decision_date,
    detect_language,
    map_hit,
)
from literev.management.commands.import_entscheidsuche import bulk_actions

DATA = Path(__file__).parent / "data" / "entscheidsuche"
BGER = "CH_BGer_006_6B-1374-2021_2023-01-18"
ATF = "CH_BGE_006_BGE-143-IV-339_2017"
ZH_OG = "ZH_OG_002_UH110338_2013-01-08"
TI_TRAP = "TI_TRAP_002_60-2018-3_2018-04-17"
VS_KGVS = "VS_BZG_999_C1-17-184_2020-04-07"

FRENCH_TEXT = (
    "Le Tribunal cantonal statue sur l'indemnité réclamée par le prévenu "
    "acquitté pour la détention provisoire subie. Selon la jurisprudence, "
    "le montant de la réparation du tort moral est fixé en fonction de la "
    "durée de la détention et des circonstances particulières du cas. "
    "La Cour admet partiellement le recours et alloue une indemnité de "
    "200 francs par jour de détention injustifiée."
)


def record(name: str) -> dict[str, Any]:
    """Load one real entscheidsuche record."""
    return json.loads((DATA / f"{name}.json").read_text())


def mapped(name: str, **changes: Any) -> dict[str, Any]:
    source = {**record(name), **changes}
    court = court_for_record(source)
    assert court is not None
    document = map_hit(source, collector_name=court.source)
    assert document is not None
    return document


def test_maps_a_federal_supreme_court_decision() -> None:
    doc = mapped(BGER)
    assert doc["record_key"] == BGER
    assert doc["collector_name"] == "bundesgericht"
    assert doc["document_text"].lstrip().startswith("Bundesgericht")
    assert doc["decision_date"] == "2023-01-18"
    assert doc["decision_type"] == "6B_1374/2021"
    assert doc["procedure_type"] == "Tribunal fédéral (Bundesgericht)"
    assert doc["language"] == "fr"
    assert doc["court"] == "Tribunal fédéral"
    assert doc["canton"] == "CH"
    assert doc["citation"] == "6B_1374/2021"
    assert doc["url"] == (
        "https://www.entscheidsuche.ch/docs/CH_BGer/"
        "CH_BGer_006_6B-1374-2021_2023-01-18.html"
    )
    # No abstract upstream: the subject ("Objet") of the decision is used.
    assert doc["summary"] == ""
    assert doc["title"] == "Indemnité de détention injustifiée; arbitraire"


def test_maps_a_leading_decision_with_its_official_citation() -> None:
    doc = mapped(ATF)
    assert doc["collector_name"] == "atf"
    assert doc["citation"] == "ATF 143 IV 339"
    assert doc["court"] == "Tribunal fédéral"
    assert doc["canton"] == "CH"
    # Upstream only has the volume year; the header gives the exact date
    # ("6B_478/2016 du 8 juin 2017").
    assert doc["decision_date"] == "2017-06-08"
    assert doc["summary"].startswith("Art. 215, 217 ss, 429 al. 1 let. c CPP")
    assert "Regeste" not in doc["summary"]
    # The title is the regeste heading sentence.
    assert doc["title"] == (
        "Art. 215, 217 ss, 429 al. 1 let. c CPP; art. 51, 110 al. 7 CP; "
        "durée de l'atteinte à la liberté de mouvement donnant droit à une "
        "indemnisation pour détention injustifiée."
    )


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("fr", "ATF 143 IV 339"),
        ("de", "BGE 143 IV 339"),
        ("it", "DTF 143 IV 339"),
    ],
)
def test_leading_decision_citation_follows_the_decision_language(
    language: str, expected: str
) -> None:
    source = record(ATF)
    source["attachment"]["language"] = language
    doc = map_hit(source, collector_name="atf")
    assert doc is not None
    assert doc["citation"] == expected


def test_maps_a_german_speaking_cantonal_decision() -> None:
    doc = mapped(ZH_OG)
    assert doc["collector_name"] == "zh_og"
    assert doc["language"] == "de"
    assert doc["court"] == "Tribunal supérieur (Obergericht)"
    assert doc["procedure_type"] == "Zurich — Tribunal supérieur (Obergericht)"
    assert doc["canton"] == "ZH"
    assert doc["citation"] == "UH110338"
    assert doc["decision_date"] == "2013-01-08"
    assert doc["title"] == "Entschädigung / Genugtuung"
    assert doc["url"].endswith("/ZH_OG_002_UH110338_2013-01-08.pdf")


def test_maps_an_italian_speaking_cantonal_decision() -> None:
    doc = mapped(TI_TRAP)
    assert doc["collector_name"] == "ti_trap"
    assert doc["language"] == "it"
    assert doc["court"] == (
        "Tribunal d'appel, droit pénal (Tribunale di appello, diritto penale)"
    )
    assert doc["canton"] == "TI"
    assert doc["citation"] == "60.2018.3"
    assert doc["title"].startswith("Reclamo contro il decreto di abbandono")


def test_valais_cantonal_court_decisions_go_to_vs_tc() -> None:
    # entscheidsuche files them under VS_BZG; "KGVS" in meta marks the
    # Kantonsgericht Wallis.
    doc = mapped(VS_KGVS)
    assert doc["collector_name"] == "vs_tc"
    assert doc["court"] == "Tribunal cantonal"
    assert doc["procedure_type"] == "Valais — Tribunal cantonal"
    assert doc["canton"] == "VS"


def test_valais_district_court_decisions_go_to_vs_bzg() -> None:
    meta = {lang: "TDSIO Z1 Zivilrecht ordentlich" for lang in ("de", "fr")}
    source = {**record(VS_KGVS), "meta": meta}
    court = court_for_record(source)
    assert court is COURTS_BY_SOURCE["vs_bzg"]
    doc = map_hit(source, collector_name="vs_bzg")
    assert doc is not None
    assert doc["court"] == "Tribunaux de district"


def test_echr_judgments_are_not_leading_decisions() -> None:
    source = record(ATF)
    source["hierarchy"] = ["CH", "CH_BGE", "CH_BGE_012"]
    assert court_for_record(source) is None
    assert not COURTS_BY_SOURCE["atf"].matches(source)


def test_unregistered_court_keeps_a_readable_label() -> None:
    source = record(BGER)
    source["hierarchy"] = ["GE", "GE_CJ", "GE_CJ_013"]
    source["meta"] = {"fr": "Genève Cour de Justice Chambre pénale"}
    doc = map_hit(source, collector_name="ge_cj")
    assert doc is not None
    assert doc["court"] == ""
    assert doc["procedure_type"] == "Genève Cour de Justice Chambre pénale"
    assert doc["citation"] == "6B_1374/2021"


def test_map_hit_uses_attachment_language() -> None:
    source = record(ATF)
    source["attachment"]["language"] = "de"
    doc = map_hit(source, collector_name="atf")
    assert doc is not None
    assert doc["language"] == "de"
    # localized fields follow the detected language
    assert doc["summary"].startswith("Art. 215, 217 ff., 429 Abs. 1 lit. c")


def test_unusable_recorded_language_is_detected_from_the_text() -> None:
    # Placeholder languages such as "lt" come from bad upstream detection;
    # Obwalden records carry no language at all.
    source = record(VS_KGVS)
    source["attachment"]["language"] = "lt"
    assert mapped(VS_KGVS, attachment=source["attachment"])["language"] == "fr"
    del source["attachment"]["language"]
    assert mapped(VS_KGVS, attachment=source["attachment"])["language"] == "fr"


def test_english_text_gets_no_language() -> None:
    source = record(BGER)
    source["attachment"] = {
        "content": "The Court finds that there has been a violation of "
        "Article 5 of the Convention. " * 10,
        "language": "en",
    }
    doc = map_hit(source, collector_name="bundesgericht")
    assert doc is not None
    assert doc["language"] == ""


def test_map_hit_accepts_attachment_list() -> None:
    source = record(BGER)
    source["attachment"] = [{"language": "fr", "content": FRENCH_TEXT}]
    doc = map_hit(source, collector_name="bundesgericht")
    assert doc is not None
    assert doc["document_text"] == FRENCH_TEXT
    assert doc["url"] == ""


@pytest.mark.parametrize(
    "content",
    [
        "",
        "1102\n\n [...]",
        "RÉPUBLIQUE ET CANTON DE GENÈVE\n\nPOUVOIR JUDICIAIRE\n\n2 3 4 5 6",
    ],
)
def test_map_hit_skips_records_without_usable_text(content: str) -> None:
    source = record(BGER)
    source["attachment"] = {**source["attachment"], "content": content}
    assert map_hit(source, collector_name="bundesgericht") is None


def test_map_hit_skips_without_text_field() -> None:
    source = {k: v for k, v in record(BGER).items() if k != "attachment"}
    assert map_hit(source, collector_name="bundesgericht") is None


def test_map_hit_skips_without_signature() -> None:
    source = {k: v for k, v in record(BGER).items() if k != "id"}
    assert map_hit(source, collector_name="bundesgericht") is None


def test_undated_records_have_no_decision_date() -> None:
    # Upstream stores undated records with the placeholder 2021-01-01.
    doc = mapped(ZH_OG, id="ZH_OG_002_UH110338_nodate", date="2021-01-01")
    assert doc["decision_date"] is None
    source = record(ZH_OG)
    del source["date"]
    assert map_hit(source, collector_name="zh_og")["decision_date"] is None


def test_undated_leading_decision_gets_its_volume_year() -> None:
    source = record(ATF)
    source["id"] = "CH_BGE_006_BGE-143-IV-339_nodate"
    source["date"] = "2021-01-01"
    text = source["attachment"]["content"]
    source["attachment"]["content"] = text.replace("du 8 juin 2017", "")
    doc = map_hit(source, collector_name="atf")
    assert doc is not None
    assert doc["decision_date"] == "2017-01-01"


def test_leading_decision_header_date_in_other_languages() -> None:
    refs = ["BGE 145 IV 94"]
    source = {"id": "x", "date": "2019-01-01"}
    cases = {
        "Urteilskopf 145 IV 94 6B_1011/2018 vom 7. Dezember 2018": "2018-12-07",
        "6B_1011/2018 del 7 dicembre 2018": "2018-12-07",
        "6B_1011/2018 dell'11 gennaio 2019": "2019-01-11",
        "6B_1011/2018 du 1er mars 2019": "2019-03-01",
    }
    for text, expected in cases.items():
        assert decision_date(source, text, refs, "leading_decision") == (
            expected
        )
    # A date outside the volume's years is not the decision date.
    assert (
        decision_date(source, "du 3 mars 2001", refs, "leading_decision")
        == "2019-01-01"
    )


@pytest.mark.parametrize(
    ("references", "expected"),
    [
        (["6B_1374/2021"], "6B_1374/2021"),
        (["9C 130/2023", "9C_130/2023"], "9C_130/2023"),
        (["12T_2/2026"], "12T_2/2026"),
        # before 2007 the court wrote 1P.573/1999 (recorded with a dash)
        (["1P-573/1999"], "1P.573/1999"),
        (["1S-13/2005"], "1S.13/2005"),
        # former Federal Insurance Court: I 106/95
        (["I_106/1995"], "I 106/95"),
        (["U_49/1998"], "U 49/98"),
        ([], ""),
    ],
)
def test_federal_court_case_numbers(
    references: list[str], expected: str
) -> None:
    assert citation(references, "fr", "federal_court") == expected


@pytest.mark.parametrize(
    ("references", "language", "expected"),
    [
        (["BGE 152 IV 96"], "fr", "ATF 152 IV 96"),
        (["BGE 120 IA 314"], "fr", "ATF 120 Ia 314"),
        (["BGE 120 IB 326"], "it", "DTF 120 Ib 326"),
        (["BGE 79 I 375"], "de", "BGE 79 I 375"),
        (["BGE 147 IV 73"], "", "ATF 147 IV 73"),
        (["Gerichtsentscheide 2025"], "de", "Gerichtsentscheide 2025"),
    ],
)
def test_leading_decision_citations(
    references: list[str], language: str, expected: str
) -> None:
    assert citation(references, language, "leading_decision") == expected


def test_cantonal_citation_is_the_first_reference() -> None:
    assert citation(["CACIV.2026.39", "INT.2026.492"], "fr") == "CACIV.2026.39"
    source = record(ZH_OG)
    source["reference"] = ["undefined", " VB.2025.00146"]
    assert map_hit(source, collector_name="zh_og")["citation"] == (
        "VB.2025.00146"
    )


def test_abstract_cleanup() -> None:
    source = record(ATF)
    source["abstract"] = {
        "de": "Regeste\n<br><i>Diese Zusammenfassung existiert nur auf "
        "Französisch.</i>\n<br>",
        "fr": "Entschädigung (Art. 429 StPO);;Entschädigung (Art. 429 "
        "StPO) | Einstellung",
    }
    source["attachment"]["language"] = "de"
    doc = map_hit(source, collector_name="atf")
    assert doc is not None
    # The German entry is only a translation note: the French one is used.
    assert doc["summary"] == "Entschädigung (Art. 429 StPO) | Einstellung"


def test_long_titles_are_shortened() -> None:
    source = record(ZH_OG)
    words = " ".join(["Genugtuung"] * 60)
    source["abstract"] = {"de": words}
    title = map_hit(source, collector_name="zh_og")["title"]
    assert len(title) <= 201
    assert title.endswith("…")


def test_detect_language() -> None:
    assert detect_language({"attachment": {"language": "de"}}) == "de"
    assert detect_language({"attachment": {"language": "IT"}}) == "it"
    assert detect_language({"language": "fr"}) == "fr"  # legacy fallback
    assert detect_language({"attachment": {"language": "rm"}}) == ""
    assert detect_language({}) == ""


def test_map_hit_does_not_mutate_the_record() -> None:
    source = record(ATF)
    before = copy.deepcopy(source)
    map_hit(source, collector_name="atf")
    assert source == before


def test_bulk_actions_shapes_index_requests() -> None:
    docs = [
        {"record_key": "CH_BGer_1", "document_text": "un", "language": "fr"},
        {"record_key": "CH_BGer_2", "document_text": "deux", "language": "fr"},
    ]
    actions = list(bulk_actions("bundesgericht", docs))
    assert len(actions) == 2
    assert actions[0] == {
        "_index": "bundesgericht",
        "_id": "CH_BGer_1",
        "_source": docs[0],
    }
    # the id is the record_key, so re-imports overwrite rather than duplicate
    assert actions[1]["_id"] == "CH_BGer_2"
    assert actions[1]["_index"] == "bundesgericht"


def test_bulk_actions_is_lazy() -> None:
    # Generator: nothing is consumed from the source until iterated.
    def _explode() -> object:
        raise AssertionError("bulk_actions must not eagerly consume input")
        yield  # pragma: no cover

    bulk_actions("bundesgericht", _explode())  # no iteration -> no error
