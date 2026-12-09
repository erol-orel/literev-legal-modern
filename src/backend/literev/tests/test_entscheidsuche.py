"""Tests for the entscheidsuche.ch -> app ES schema mapper.

The fixtures under ``tests/data/entscheidsuche`` are real records fetched from
the public entscheidsuche endpoint (November 2026), with the decision text
trimmed to its first pages. ``practice_records.json`` holds trimmed records of
the administrative authorities and of the Swiss Sport Tribunal (December
2026), cut to the head of the text; the sports award keeps its head and a
hand-written summary of the parties and the facts in place of the rest.
"""

from __future__ import annotations

import copy
import json

from pathlib import Path
from typing import Any

import pytest

from literev.libs.entscheidsuche import (
    COURTS_BY_SOURCE,
    CourtSelector,
    DecisionDate,
    EntscheidsucheCourt,
    citation,
    court_for_record,
    decision_date,
    detect_language,
    geneva_decision_number,
    leading_decision_dockets,
    map_hit,
    needs_full_text,
)
from literev.management.commands.import_entscheidsuche import bulk_actions
from lr_fedlex import CATALOGUE, ActCatalogue, FedlexAct
from lr_fedlex import catalogue as catalogue_module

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
    # Upstream stores undated records with the placeholder 2021-01-01 and an
    # id ending in _nodate (or no date at all, GR's "_0000-00-00").
    source = record(ZH_OG)
    source["id"] = "ZH_OG_002_UH110338_nodate"
    source["date"] = "2021-01-01"
    text = source["attachment"]["content"]
    source["attachment"]["content"] = text.replace("Beschluss vom", "")
    doc = map_hit(source, collector_name="zh_og")
    assert doc is not None
    assert (doc["decision_date"], doc["decision_year"]) == (None, None)
    del source["date"]
    doc = map_hit(source, collector_name="zh_og")
    assert doc is not None
    assert doc["decision_date"] is None


def test_undated_record_dated_from_its_header() -> None:
    # "Beschluss vom 8. Januar 2013" opens the Zurich decision.
    doc = mapped(ZH_OG, id="ZH_OG_002_UH110338_nodate", date="2021-01-01")
    assert (doc["decision_date"], doc["decision_year"]) == ("2013-01-08", 2013)


def test_undated_leading_decision_gets_its_volume_year() -> None:
    source = record(ATF)
    source["id"] = "CH_BGE_006_BGE-143-IV-339_nodate"
    source["date"] = "2021-01-01"
    text = source["attachment"]["content"]
    source["attachment"]["content"] = text.replace("du 8 juin 2017", "")
    doc = map_hit(source, collector_name="atf")
    assert doc is not None
    # Only the year is known: it is not presented as 1 January.
    assert (doc["decision_date"], doc["decision_year"]) == (None, 2017)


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
            DecisionDate(expected, int(expected[:4]))
        )
    # A date outside the volume's years is not the decision date.
    assert decision_date(
        source, "du 3 mars 2001", refs, "leading_decision"
    ) == DecisionDate(None, 2019)


def test_full_dates_are_kept() -> None:
    assert decision_date(
        {"id": "x", "date": "2023-03-01"}, "", [], "case_number"
    ) == DecisionDate("2023-03-01", 2023)


@pytest.mark.parametrize(
    ("upstream", "text", "expected"),
    [
        # Basel-Stadt, undated: "ENTSCHEID" and its date on separate lines.
        (
            "2021-01-01",
            "Appellationsgericht des Kantons Basel-Stadt\nEinzelgericht\n"
            "BES.2017.39\n\nENTSCHEID\n\nvom 2. Mai 2017\n\nMitwirkende",
            DecisionDate("2017-05-02", 2017),
        ),
        # Thurgau yearbook, year only upstream: the closing line.
        (
            "2005-01-01",
            "Vorgehen bei zuviel bezahlten Unterhaltsbeiträgen\n"
            + "Der Rekurs ist begründet. " * 40
            + "\nObergericht, 9. März 2005, ZR.2005.1",
            DecisionDate("2005-03-09", 2005),
        ),
        # Year only upstream: a later Federal Court ruling cited in the
        # tail is outside the year range, the cantonal one is taken.
        (
            "2020-01-01",
            "Die Beschwerde wird abgewiesen.\n"
            "Entscheid des Verwaltungsgerichts VG.2019.66/E vom 5. Februar "
            "2020\nDas Bundesgericht hat die Beschwerde mit Urteil "
            "1C_390/2020 vom 14. Januar 2022 abgewiesen.",
            DecisionDate("2020-02-05", 2020),
        ),
        # Appenzell Ausserrhoden ARGVP entry, undated: "KGP 20.09.2005".
        (
            None,
            "3464\nArbeitsvertrag. "
            + "Die Klage ist abzuweisen. " * 40
            + "\nKGP 20.09.2005",
            DecisionDate("2005-09-20", 2005),
        ),
        # Undated: a cited date far from the closing line is not taken.
        (
            None,
            "Die Beschwerde ist abzuweisen. " * 30
            + "Die Vorinstanz stützte sich auf das Urteil vom 3. März 2010. "
            + "Die Beschwerde ist abzuweisen. " * 20,
            DecisionDate(None, None),
        ),
    ],
)
def test_dates_read_from_the_text(
    upstream: str | None, text: str, expected: DecisionDate
) -> None:
    source: dict[str, Any] = {"id": "X"}
    if upstream:
        source["date"] = upstream
    assert decision_date(source, text, [], "case_number") == expected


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


@pytest.mark.parametrize(
    ("hierarchy", "meta", "expected"),
    [
        (
            ["VS", "VS_BZG", "VS_BZG_999"],
            "KGVS Z1 Zivilrecht ordentlich",
            "vs_tc",
        ),
        (
            ["VS", "VS_BZG", "VS_BZG_999"],
            "TDSIO Z1 Zivilrecht ordentlich",
            "vs_bzg",
        ),
        (
            ["VS", "VS_BZG", "VS_BZG_999"],
            "BGVIS S1 Strafrecht ordentlich",
            "vs_bzg",
        ),
        (["VS", "VS_BZG", "VS_BZG_999"], "KRK FI Steuerrecht", "vs_srk"),
        (["VS", "VS_BZG", "VS_BZG_999"], "TRA TR Arbeit", "vs_ag"),
        (["VS", "VS_BZG", "VS_BZG_999"], "XYZ unbekannt", None),
        (["AR", "AR_KG", "AR_KG_005"], "OG", "ar_og"),
        (["AR", "AR_KG", "AR_KG_005"], "KG", "ar_kg"),
        (["AR", "AR_KG", "AR_KG_005"], "Verwaltung", "ar_vb"),
        (["AR", "AR_OG", "AR_OG_002"], "OG", "ar_og"),
        (["GE", "GE_CJ", "GE_CJ_014"], "Genève Cour de justice", "ge_cj_014"),
        (["GE", "GE_CJ", "GE_CJ_015"], "Genève Cour de justice", "ge_cj_015"),
        (["GE", "GE_CJ", "GE_CJ_013"], "Genève Cour de justice", None),
        (["AI", "AI_XX", "AI_XX_001"], "Sammelwerk", None),
    ],
)
def test_records_are_routed_to_their_court(
    hierarchy: list[str], meta: str, expected: str | None
) -> None:
    source = {"hierarchy": hierarchy, "meta": {"de": meta, "fr": meta}}
    court = court_for_record(source)
    assert (court.source if court else None) == expected


def test_valais_labour_court_record() -> None:
    meta = {lang: "TRA TR Arbeit" for lang in ("de", "fr", "it")}
    doc = mapped(VS_KGVS, meta=meta)
    assert doc["collector_name"] == "vs_ag"
    assert doc["court"] == "Tribunal du travail (Arbeitsgericht)"


def test_provision_lists_go_to_standards_deduplicated() -> None:
    # Geneva's Tribunal pénal lists the provisions as its abstract.
    source = record(VS_KGVS)
    source["abstract"] = {"fr": "CP.123; CP.123; CP.126;;CP.126; LMDPu10"}
    doc = map_hit(source, collector_name="vs_tc")
    assert doc is not None
    # Then the federal articles the text cites ("art. 336 CO").
    assert doc["standards"] == "CP.123;CP.126;LMDPu10;CO.336"
    assert doc["summary"] == ""
    # The text states its subject, which wins over the provisions.
    assert (
        doc["title"]
        == "contrat de travail ; résiliation abusive [art. 336 CO]"
    )
    source["attachment"]["content"] = source["attachment"]["content"].replace(
        "(contrat de travail ; résiliation abusive [art. 336 CO])", ""
    )
    doc = map_hit(source, collector_name="vs_tc")
    assert doc is not None
    assert doc["title"] == "CP.123; CP.126; LMDPu10"


def test_abstract_copying_the_text_start_is_not_a_summary() -> None:
    # Valais stores the first 500 characters of the text as "abstract".
    doc = mapped(VS_KGVS)
    assert doc["summary"] == ""
    assert (
        doc["title"]
        == "contrat de travail ; résiliation abusive [art. 336 CO]"
    )


def test_short_heading_repeated_by_the_text_is_kept() -> None:
    source = record(ZH_OG)
    source["attachment"]["content"] = (
        "Entschädigung / Genugtuung\n" + source["attachment"]["content"]
    )
    doc = map_hit(source, collector_name="zh_og")
    assert doc is not None
    assert doc["summary"] == "Entschädigung / Genugtuung"


def test_summary_segments_in_another_language_are_dropped() -> None:
    # Fribourg files German keywords on French decisions.
    source = record(VS_KGVS)
    source["abstract"] = {
        "fr": "Arrêt de la Chambre pénale du Tribunal cantonal | "
        "Entschädigung und Genugtuung (Art. 429-436 StPO)"
    }
    doc = map_hit(source, collector_name="vs_tc")
    assert doc is not None
    assert doc["summary"] == "Arrêt de la Chambre pénale du Tribunal cantonal"
    # A segment that only names the decision type is no subject line.
    assert (
        doc["title"]
        == "contrat de travail ; résiliation abusive [art. 336 CO]"
    )


def test_scraper_debris_is_dropped_from_abstracts() -> None:
    source = record(ZH_OG)
    source["abstract"] = {
        "de": "Praxis Kantonsgericht | Regeste: siehe PKG-Dokument\\x3Cbr\\x3E"
        " | java.util.HashMap/1797211028"
    }
    doc = map_hit(source, collector_name="zh_og")
    assert doc is not None
    assert doc["summary"] == ""


@pytest.mark.parametrize(
    ("abstract", "expected"),
    [
        (
            "Wiederherstellung der Frist nach dem Urteil vom 21. März 2019 "
            "der II. Kammer. Weitere Ausführungen folgen hier.",
            "Wiederherstellung der Frist nach dem Urteil vom 21. März 2019 "
            "der II. Kammer.",
        ),
        (
            "Art. 147 und 206 Abs. 1 ZPO i.V.m. Art. 284 ZPO: Säumnisfolgen "
            "im Abänderungsverfahren. Zweiter Satz.",
            "Art. 147 und 206 Abs. 1 ZPO i.V.m. Art. 284 ZPO: Säumnisfolgen "
            "im Abänderungsverfahren.",
        ),
    ],
)
def test_titles_do_not_end_at_ordinals_or_abbreviations(
    abstract: str, expected: str
) -> None:
    source = record(ZH_OG)
    source["abstract"] = {"de": abstract}
    doc = map_hit(source, collector_name="zh_og")
    assert doc is not None
    assert doc["title"] == expected


def test_capped_text_is_flagged_truncated() -> None:
    source = record(BGER)
    source["attachment"]["content_length"] = 100_000
    doc = map_hit(source, collector_name="bundesgericht")
    assert doc is not None
    assert doc["truncated"] is True
    assert needs_full_text(source)
    complete = map_hit(
        source,
        collector_name="bundesgericht",
        full_text=source["attachment"]["content"] + "\nPar ces motifs …",
    )
    assert complete is not None
    assert complete["truncated"] is False
    assert complete["document_text"].endswith("Par ces motifs …")
    assert not mapped(BGER)["truncated"]


def test_text_cut_at_the_cap_is_flagged_without_content_length() -> None:
    source = record(BGER)
    source["attachment"]["content"] = "Le recours est rejeté. " * 4348
    source["attachment"].pop("content_length", None)
    assert len(source["attachment"]["content"]) >= 99_990
    assert needs_full_text(source)


def test_collection_entry_is_trimmed_to_its_own_heading() -> None:
    # TPF entries are page slices: tail of the previous decision, the entry,
    # then the running header and heading of the next one.
    text = (
        "TPF 2008 86\n86\ndélibérément soutenu ces groupes terroristes.\n"
        "TPF 2008 86\n"
        "21. Extrait de l\u2019arrêt de la Ire Cour des plaintes dans la cause A. "
        "contre B. du 1er juillet 2008 (BB.2008.40)\n"
        "Retard injustifié. Déni de justice.\n"
        + "La plainte est fondée et doit être admise. "
        * 20
        + "\nTPF 2008 88\n"
        "22. Extrait de l\u2019arrêt de la IIe Cour des plaintes dans la cause A. "
        "contre Juge d\u2019instruction du 2 juillet 2008 (RR.2008.23).\n"
        "Entraide judiciaire internationale."
    )
    source = {
        "id": "CH_BSTG_001_TPF-2008-86_2008",
        "date": "2008-01-01",
        "hierarchy": ["CH", "CH_BSTG", "CH_BSTG_001"],
        "reference": ["TPF 2008 86"],
        "abstract": {"fr": "Retard injustifié. Déni de justice."},
        "attachment": {"language": "fr", "content": text},
    }
    doc = map_hit(source, collector_name="bundesstrafgericht")
    assert doc is not None
    assert doc["document_text"].startswith("21. Extrait de l\u2019arrêt")
    assert doc["document_text"].endswith("doit être admise.")
    assert (doc["decision_date"], doc["decision_year"]) == ("2008-07-01", 2008)


def test_argvp_entry_is_cut_to_its_number_and_titled() -> None:
    text = (
        "C. Gerichtsentscheide 3008, 3009\n"
        "Erbengemeinschaft. Ende des vorherigen Eintrags.\n"
        "OGer 3.10.1985 (RBer 1985/86, S. 30)\n"
        "1.4 Sachenrecht\n"
        "3009\n"
        "Zugehör. Der Heustock ist nicht Zugehör (Art. 643, 645 ZGB).\n"
        + "Ein Heustock ist weder Bestandteil noch Zugehör. " * 10
        + "\nOGer28.5.1913 (RBer 1912/13, S .40)\n351"
    )
    source = {
        "id": "AR_KG_005_ARGVP-1988-3009_nodate",
        "date": "2021-01-01",
        "hierarchy": ["AR", "AR_KG", "AR_KG_005"],
        "reference": ["ARGVP 1988 3009"],
        "meta": {"de": "OG"},
        "abstract": {"de": text[:400]},
        "attachment": {"language": "de", "content": text},
    }
    doc = map_hit(source, collector_name="ar_og")
    assert doc is not None
    assert doc["collector_name"] == "ar_og"
    assert doc["document_text"].startswith("3009\nZugehör.")
    assert doc["title"] == (
        "Zugehör. Der Heustock ist nicht Zugehör (Art. 643, 645 ZGB)."
    )
    assert doc["summary"] == ""
    assert (doc["decision_date"], doc["decision_year"]) == ("1913-05-28", 1913)


def test_standards_are_the_articles_the_text_cites() -> None:
    # The most cited first; LTF 42/66/68/78/90/100 (appeal and costs) never.
    assert mapped(ATF)["standards"] == (
        "CPP.215;CPP.217;CPP.429;CP.51;CP.110;LTF.105"
    )
    source = record(BGER)
    source["attachment"] = {
        **source["attachment"],
        "content": source["attachment"]["content"]
        + "\nVu les art. 42, 66 al. 1 et 68 al. 1 LTF, art. 78 LTF et "
        "art. 429 CPP; art. 20 LPAC; art. 1 Tit. fin. CC.",
    }
    doc = map_hit(source, collector_name="bundesgericht")
    assert doc is not None
    assert doc["standards"] == "CPP.429;LTF.80"


def _citing(name: str, words: str) -> dict[str, Any]:
    source = record(name)
    source["attachment"] = {
        **source["attachment"],
        "content": source["attachment"]["content"] + words,
    }
    court = court_for_record(source)
    assert court is not None
    doc = map_hit(source, collector_name=court.source)
    assert doc is not None
    return doc


def test_generated_acts_count_in_federal_decisions_only(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # ``BPG`` in a Zurich decision is the canton's staff act.
    bpg = FedlexAct(
        sr="172.220.1",
        eli="eli/cc/2001/123",
        abbreviations=(("fr", "LPers"), ("de", "BPG")),
        titles=(("de", "Bundespersonalgesetz"),),
        kind="act",
    )
    monkeypatch.setattr(catalogue_module, "_path", "")
    monkeypatch.setattr(
        catalogue_module,
        "_current",
        catalogue_module.CatalogueSource(ActCatalogue(CATALOGUE, [bpg])),
    )
    words = " Art. 12 BPG. Art. 12 BPG. Art. 12 BPG."
    assert "LPers.12" in _citing(BGER, words)["standards"].split(";")
    assert "LPers.12" not in _citing(ZH_OG, words)["standards"].split(";")
    # Unless the decision names the federal act.
    named = _citing(ZH_OG, words + " (SR 172.220.1)")
    assert "LPers.12" in named["standards"].split(";")


def test_standards_fit_the_document_field() -> None:
    source = record(BGER)
    source["attachment"] = {
        **source["attachment"],
        "content": source["attachment"]["content"]
        + "".join(f" art. {n} CP" for n in range(100, 160)),
    }
    doc = map_hit(source, collector_name="bundesgericht")
    assert doc is not None
    tokens = doc["standards"].split(";")
    assert len(tokens) == 20
    assert len(doc["standards"]) <= 480
    assert tokens[0] == "CPP.429"


def test_scrape_date_is_kept() -> None:
    assert mapped(ATF)["scraped_at"] == "2026-05-01"
    assert mapped(ZH_OG, scrapedate="2026-07-05T03:12:00")["scraped_at"] == (
        "2026-07-05"
    )
    assert mapped(ZH_OG, scrapedate="")["scraped_at"] is None


# Trimmed from the Zurich Obergericht record UH110338 (8 January 2013): the
# signatures, then the digest entscheidsuche appends.
ZURICH_DIGEST = (
    "\n\n- 14 - \n\nZürich, 8. Januar 2013 \n \n\nObergericht des Kantons "
    "Zürich \nIII. Strafkammer \n\n \nPräsident: \n\n \n \n \n\nlic. iur. "
    "Th. Meyer \n\nGerichtsschreiber: \n \n \n \n\nlic. iur. L. Künzli \n "
    "\n\n\n\tBeschluss vom 8. Januar 2013\n\t\r\n\tErwägungen:\n\t1. In "
    "teilweiser Gutheissung der Beschwerde wird Dispositiv-Ziffer 4 der "
    "Verfügung vom 22. September 2011 (B-2/2009/5548) aufgehoben und wie "
    "folgt neu gefasst:\n\t6. Schriftliche Mitteilung an:\n\t\uf02d die "
    "Staatsanwaltschaft Zürich-Limmat (gegen Empfangsbestätigung)\n\n\t7. "
    "Rechtsmittel:  Gegen diesen Entscheid kann Beschwerde in Strafsachen "
    "erhoben werden. Die Beschwerde ist innert 30 Tagen, vom Empfang an "
    "gerechnet, bei der Ersten öffentlich-rechtlichen Abteilung des "
    "Bundesgerichtes (1000 Lausanne 14) in der in Art...."
)


def test_the_zurich_digest_is_cut_on_import() -> None:
    source = record(ZH_OG)
    content = source["attachment"]["content"]
    source["attachment"] = {
        **source["attachment"],
        "content": content + ZURICH_DIGEST,
    }
    doc = map_hit(source, collector_name="zh_og")
    assert doc is not None
    assert doc["document_text"].endswith("lic. iur. L. Künzli")
    assert "Beschluss vom 8. Januar 2013\n" not in doc["document_text"]
    # Another canton's record is never cut by Zurich's rule.
    source["canton"] = "VS"
    source["hierarchy"] = ["VS", "VS_BZG", "VS_BZG_999"]
    doc = map_hit(source, collector_name="vs_bzg")
    assert doc is not None
    assert doc["document_text"].rstrip().endswith("in Art....")


def test_leading_decision_stores_the_docket_it_was_published_from() -> None:
    # "6B_478/2016 du 8 juin 2017" in the header of ATF 143 IV 339: the same
    # judgment is in `bundesgericht` under that docket.
    assert mapped(ATF)["dockets"] == ["6B_478/2016"]
    assert mapped(BGER)["dockets"] == []


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (
            "Urteilskopf\n\n139 IV 199\n\n27. Auszug aus dem Urteil\n\n"
            "6B_611/2012 / 6B_693/2012 vom 19. April 2013\n\nRegeste\n\n"
            "Hinweis auf 6B_1/2010.",
            ["6B_611/2012", "6B_693/2012"],
        ),
        (
            "Urteilskopf\n\n126 I 1\n\n1. Auszug\n\n1P.573/1999 vom "
            "8. Februar 2000\n\nRegeste",
            ["1P.573/1999"],
        ),
        ("Urteilskopf\n\n80 II 1\n\nRegeste\n\nVgl. 5C.1/1953.", []),
        # The former Federal Insurance Court.
        (
            "Urteilskopf\n\n130 V 121\n\n19. Auszug aus dem Urteil i.S. X. "
            "gegen Y.\n\nU 123/04 vom 25. März 2004\n\nRegeste",
            ["U 123/04"],
        ),
        (
            "Urteilskopf\n\n152 IV 14\n\n2. Auszug\n\n6B_924/2023 und "
            "andere vom 26. August 2025\n\nRegeste",
            ["6B_924/2023"],
        ),
        (
            "Urteilskopf\n\n146 IV 1\n\n1. Estratto della sentenza\n\n"
            "6B_12/2019 dell'11 marzo 2020\n\nRegesto",
            ["6B_12/2019"],
        ),
        # A revision request: the revised judgment is another judgment.
        (
            "Urteilskopf\n\n145 III 1\n\n1. Extrait de l'arrêt dans la "
            "cause A. contre B. (demande de révision de l'arrêt 4A_123/2018 "
            "du 1er mai 2018)\n\n4F_1/2019 du 5 mars 2019\n\nRegeste",
            ["4F_1/2019"],
        ),
        # A docket the header only mentions.
        (
            "Urteilskopf\n\n126 I 1\n\n1. Auszug (vgl. 1P.1/1998)\n\nRegeste",
            [],
        ),
    ],
)
def test_leading_decision_dockets_are_read_from_the_header(
    header: str, expected: list[str]
) -> None:
    assert leading_decision_dockets(header) == expected


# -- bodies that are not courts ----------------------------------------------
#
# ``practice_records.json`` holds records of the administrative authorities
# and of the Swiss Sport Tribunal in the live record shape, their texts cut to
# the head (the parties' representatives and the panel left out).

PRACTICE = json.loads((DATA / "practice_records.json").read_text())


def practice(name: str) -> dict[str, Any]:
    source = copy.deepcopy(PRACTICE[name])
    court = court_for_record(source)
    assert court is not None
    document = map_hit(source, collector_name=court.source)
    assert document is not None
    return document


def test_maps_a_federal_council_decision_by_its_date() -> None:
    doc = practice("CH_BR_001_2025-10-08-beschwerde-eda")
    assert doc["collector_name"] == "ch_br"
    assert doc["court"] == "Conseil fédéral"
    assert doc["canton"] == "CH"
    assert doc["procedure_type"] == (
        "Confédération — Conseil fédéral, décisions sur recours (Bundesrat)"
    )
    # The recorded reference is a web page path, not a case number.
    assert doc["decision_type"] == ""
    assert doc["citation"] == "Conseil fédéral, 8 octobre 2025"
    assert doc["title"].startswith(
        "Décision du Conseil fédéral sur le recours de Palestinian Centre"
    )


def test_maps_jaac_numbers_in_the_decision_language() -> None:
    old = practice("CH_VB_031_JAAC-64-92--_1999-12-29")
    assert old["collector_name"] == "ch_vb"
    assert old["court"] == "Commission suisse de recours en matière d'asile"
    assert old["decision_type"] == "JAAC 64.92"
    assert old["citation"] == "GAAC 64.92"
    # A recent entry records an archive number; its JAAC number is in the
    # issue's heading ("2016.8 (S. 62-70)").
    recent = practice("CH_VB_003_150000341_2016-10-27")
    assert recent["court"] == "Office fédéral de la justice"
    assert recent["decision_type"] == "JAAC 2016.8"
    assert recent["citation"] == "VPB 2016.8"
    assert citation(["JAAC 2016.8"], "fr", "jaac") == "JAAC 2016.8"


def test_maps_competition_commission_file_numbers() -> None:
    ruling = practice("CH_WBK_001_Fl-gel-und-Klaviere_2015-12-14")
    assert ruling["court"] == "Commission de la concurrence"
    assert ruling["decision_type"] == "22-0429"
    assert ruling["citation"] == "WEKO 22-0429"
    # The recorded reference is the subject.
    assert ruling["descriptors"] == "Flügel und Klaviere"
    assert ruling["title"] == "Flügel und Klaviere"
    assert citation(["22-0429"], "fr", "competition") == "COMCO 22-0429"
    # An advice states no file number: it is cited by its date.
    advice = practice("CH_WBK_001_Kollektivkrankentagg_2026-08-20")
    assert advice["decision_type"] == ""
    assert advice["citation"] == "COMCO, 20 août 2026"


def test_maps_a_data_protection_recommendation() -> None:
    doc = practice("CH_EDÖB_006_Empfehlung-vom-5--No_2026-11-05")
    assert doc["collector_name"] == "ch_edoeb"
    assert doc["court"] == (
        "Préposé fédéral à la protection des données et à la transparence"
    )
    assert doc["citation"] == "PFPDT, 5 novembre 2026"
    assert doc["descriptors"].startswith("Empfehlung vom 5. November 2026")


def test_reads_the_decision_number_of_a_building_law_extract() -> None:
    doc = practice("AG_BG_001_Anbaute_2021-08-20")
    assert doc["collector_name"] == "ag_bg"
    # "(EBVU \n21.108)" closes the heading.
    assert doc["decision_type"] == "EBVU 21.108"
    assert doc["citation"] == "EBVU 21.108"
    assert doc["title"] == "Anbaute"


def test_maps_cantonal_government_decisions() -> None:
    lucerne = practice("LU_RR_001_RRE-Nr--1191_2025-11-04")
    assert lucerne["collector_name"] == "lu_rr"
    assert lucerne["court"] == "Conseil d'État (Regierungsrat)"
    assert lucerne["canton"] == "LU"
    assert lucerne["citation"] == "RRE Nr. 1191"
    # Appenzell Ausserrhoden's government decisions of the ARGVP collection.
    appenzell = practice("AR_KG_005_ARGVP-1988-1001_nodate")
    assert appenzell["collector_name"] == "ar_vb"
    assert appenzell["court"] == (
        "Conseil d'État et administration (Regierungsrat und Verwaltung)"
    )
    assert appenzell["citation"] == "ARGVP 1988 1001"


def test_a_sports_tribunal_award_has_no_canton() -> None:
    doc = practice("TA_SST_001_TSS-2025-E-68_2026-08-28")
    assert PRACTICE["TA_SST_001_TSS-2025-E-68_2026-08-28"]["canton"] == "TA"
    assert doc["collector_name"] == "ta_sst"
    assert doc["canton"] == ""
    assert doc["court"] == "Tribunal du sport suisse (Schweizer Sportgericht)"
    assert doc["citation"] == "TSS 2025/E/68"
    assert doc["language"] == "fr"


def test_dated_citations_write_the_date_in_french() -> None:
    assert (
        citation(
            [], "de", "dated", authority="Conseil fédéral", day="2025-06-01"
        )
        == "Conseil fédéral, 1er juin 2025"
    )
    assert citation([], "fr", "dated", authority="PFPDT") == "PFPDT"
    assert citation(["RRB 2021-000519"], "de", "dated") == "RRB 2021-000519"


# ``geneva_records.json`` holds records of the Geneva courts in the live
# record shape (December 2026), their texts cut to the head.

GENEVA = json.loads((DATA / "geneva_records.json").read_text())


def geneva(name: str) -> dict[str, Any]:
    return copy.deepcopy(GENEVA[name])


@pytest.mark.parametrize(
    ("name", "source", "number"),
    [
        ("GE_CJ_014_A-1951-2013_2014-09-29", "ge_cj_014", "ATAS/1030/2014"),
        # A subject code between the case and the decision number.
        ("GE_TAPI_001_A-1963-2020_2021-03-29", "ge_tapi", "JTAPI/323/2021"),
    ],
)
def test_geneva_courts_are_cited_by_their_decision_number(
    name: str, source: str, number: str
) -> None:
    record = geneva(name)
    court = court_for_record(record)
    assert court is not None
    assert court.source == source
    document = map_hit(record, collector_name=source)
    assert document is not None
    assert document["citation"] == number
    # The case number stays where every entscheidsuche source has it.
    assert document["decision_type"] == record["reference"][0]
    assert document["canton"] == "GE"


def test_a_geneva_header_without_number_is_cited_by_its_case() -> None:
    record = geneva("GE_CJ_014_A-1951-2013_2014-09-29")
    content = record["attachment"]["content"]
    assert "Vu la décision du" in content[:1000]
    # Its own number gone from the header, a ruling of its series and year
    # cited in the head of the text is not taken for it.
    record["attachment"]["content"] = content.replace(
        "ATAS/1030/2014", ""
    ).replace(
        "Vu la décision du", "Vu l'arrêt ATAS/1000/2014 et la décision du"
    )
    document = map_hit(record, collector_name="ge_cj_014")
    assert document is not None
    assert document["citation"] == "A/1951/2013"


OARP_KEY = "GE_CJ_009_P-16296-2020_2022-05-12"


def test_an_ordinance_is_not_numbered_by_the_judgment_it_cites() -> None:
    # « Vu ... l'arrêt AARP/98/2022 du 8 avril 2022 »: the judgment the
    # ordinance OARP/19/2022 follows, in the same case and series.
    record = geneva(OARP_KEY)
    content = record["attachment"]["content"]
    assert "AARP/98/2022" in content[:1000]
    record["attachment"]["content"] = content.replace("OARP/19/2022", "")
    text = record["attachment"]["content"]
    assert geneva_decision_number(record, text, 2022) is None
    # Mapped as the chamber update maps it (cited by decision number).
    court = EntscheidsucheCourt(
        "chambre_penale",
        (CourtSelector("GE_CJ_009"),),
        citation_style="geneva",
    )
    document = map_hit(record, collector_name="parp", court=court)
    assert document is not None
    assert document["citation"] == "P/16296/2020"
    complete = map_hit(geneva(OARP_KEY), collector_name="parp", court=court)
    assert complete is not None
    assert complete["citation"] == "OARP/19/2022"


@pytest.mark.parametrize(
    ("name", "number"),
    [
        ("GE_CJ_002_C-4866-2025_2025-10-06", "ACJC/1352/2025"),
        ("GE_CJ_011_P-19546-2024_2025-10-07", "ACPR/813/2025"),
        ("GE_CJ_013_A-2770-2025_2025-09-08", "ATA/975/2025"),
        ("GE_CJ_007_A-4561-2025_2026-11-06", "DCSO/868/26"),
        ("GE_CJ_009_P-16296-2020_2022-05-12", "OARP/19/2022"),
        ("GE_CJ_013_A-304-2001_2002-02-05", None),
    ],
)
def test_reads_the_cour_de_justice_numbers(
    name: str, number: str | None
) -> None:
    record = geneva(name)
    text = record["attachment"]["content"]
    year = int(record["date"][:4])
    assert geneva_decision_number(record, text, year) == number


def test_courts_without_a_series_have_no_number() -> None:
    record = geneva("GE_CJ_014_A-1951-2013_2014-09-29")
    record["hierarchy"] = ["GE", "GE_TP", "GE_TP_001"]
    assert geneva_decision_number(record, "P/1/2020 JTCO/1/2020", 2020) is None
