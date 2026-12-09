"""Tests for the entscheidsuche court and authority registry.

Every cantonal court published on entscheidsuche.ch is a searchable source
named after its lower-cased ``hierarchy`` code; the governments and
administrative authorities and the sports tribunals are sources of the
``administrative`` and ``arbitration`` levels, never of a court level; and
every entscheidsuche code with documents is either registered or
deliberately left out with a reason. ``hierarchy_counts.json`` holds the live
per-court and per-chamber document counts and, for the courts split by
``meta``, the first words of ``meta`` (December 2026).
"""

from __future__ import annotations

import json
import re

from pathlib import Path
from typing import Any

import pytest

from literev.libs.entscheidsuche import (
    ADMINISTRATIVE_BODIES,
    ALL_COURTS,
    ARBITRAL_TRIBUNALS,
    CANTONAL_COURTS,
    COURTS_BY_SOURCE,
    FEDERAL_COURTS,
    UNREGISTERED_CODES,
    CourtSelector,
)
from literev.libs.search import (
    SEARCH_SOURCE_VALUES,
    SECTION_SOURCES,
    validate_selected_indices,
)
from literev.libs.sources import SOURCES, SOURCES_BY_KEY

LIVE = json.loads(
    (
        Path(__file__).parent
        / "data"
        / "entscheidsuche"
        / "hierarchy_counts.json"
    ).read_text()
)
COUNTS: dict[str, int] = {**LIVE["court_counts"], **LIVE["chamber_counts"]}
META_WORDS: dict[str, dict[str, int]] = LIVE["meta_first_words"]

CANTONS_FR = {
    "AG": "Argovie",
    "AI": "Appenzell Rhodes-Intérieures",
    "AR": "Appenzell Rhodes-Extérieures",
    "BE": "Berne",
    "BL": "Bâle-Campagne",
    "BS": "Bâle-Ville",
    "FR": "Fribourg",
    "GE": "Genève",
    "GL": "Glaris",
    "GR": "Grisons",
    "JU": "Jura",
    "LU": "Lucerne",
    "NE": "Neuchâtel",
    "NW": "Nidwald",
    "OW": "Obwald",
    "SG": "Saint-Gall",
    "SH": "Schaffhouse",
    "SO": "Soleure",
    "SZ": "Schwytz",
    "TG": "Thurgovie",
    "TI": "Tessin",
    "UR": "Uri",
    "VD": "Vaud",
    "VS": "Valais",
    "ZG": "Zoug",
    "ZH": "Zurich",
}
# The Geneva chambers come from the internal Geneva corpus, not entscheidsuche.
GENEVA_CHAMBERS = {
    "chambre_administrative",
    "chambre_penale",
    "chambre_civile",
}
# Sources that were section-RAG eligible before the full cantonal coverage;
# every source added since uses the generic RAG pipeline.
SECTION_ELIGIBLE = {
    *GENEVA_CHAMBERS,
    "bundesgericht",
    "atf",
    "bundesverwaltungsgericht",
    "bundesstrafgericht",
    "bundespatentgericht",
    "vd_tc",
    "fr_tc",
    "ne_tc",
    "ju_tc",
    "vs_tc",
    "vs_bzg",
    "ge_tapi",
    "ge_tp",
    "be_vg",
}


def _selector_count(selector: CourtSelector) -> int:
    if not selector.meta:
        return COUNTS.get(selector.code, 0)
    words = META_WORDS.get(selector.code, {})
    return sum(
        count
        for word, count in words.items()
        if any(
            word.startswith(p[:-1].lower())
            if p.endswith("*")
            else word == p.lower()
            for p in selector.meta
        )
    )


def test_cantonal_courts_are_registered_cantonal_sources() -> None:
    for court in CANTONAL_COURTS:
        info = SOURCES_BY_KEY[court.source]
        assert info.level == "cantonal", court.source
        assert info.canton == court.source[:2].upper(), court.source
        assert court.source in SEARCH_SOURCE_VALUES


def test_only_the_previously_eligible_sources_use_section_rag() -> None:
    assert SECTION_SOURCES == SECTION_ELIGIBLE
    for source in SOURCES:
        assert source.section_rag is (source.key in SECTION_ELIGIBLE)


def test_every_cantonal_source_is_importable() -> None:
    cantonal = {s.key for s in SOURCES if s.level == "cantonal"}
    assert cantonal - GENEVA_CHAMBERS == {c.source for c in CANTONAL_COURTS}


def test_cantonal_source_keys_are_the_lower_cased_court_code() -> None:
    for court in CANTONAL_COURTS:
        assert court.source == court.codes[0].lower()


def test_cantonal_labels_name_the_canton_and_the_court() -> None:
    for court in CANTONAL_COURTS:
        label = SOURCES_BY_KEY[court.source].label
        canton = SOURCES_BY_KEY[court.source].canton
        assert label.startswith(f"{CANTONS_FR[canton]} — "), label
        assert court.court_name and " — " not in court.court_name
        assert label.endswith(court.court_name)


def test_existing_cantonal_sources_keep_their_labels() -> None:
    # Keys and labels are stored on projects: they must not change.
    expected = {
        "vd_tc": "Vaud — Tribunal cantonal",
        "fr_tc": "Fribourg — Tribunal cantonal",
        "ne_tc": "Neuchâtel — Tribunal cantonal",
        "ju_tc": "Jura — Tribunal cantonal",
        "vs_tc": "Valais — Tribunal cantonal",
        "vs_bzg": "Valais — Tribunaux de district",
        "ge_tapi": "Genève — Tribunal administratif de première instance",
        "ge_tp": "Genève — Tribunal pénal",
        "be_vg": "Berne — Tribunal administratif",
    }
    for key, label in expected.items():
        assert SOURCES_BY_KEY[key].label == label


def test_cantonal_sources_pass_validation() -> None:
    keys = [court.source for court in CANTONAL_COURTS]
    assert validate_selected_indices(keys) == keys


def test_geneva_cour_de_justice_is_not_registered() -> None:
    # GE_CJ's chambers feed the chambre_* Geneva sources through
    # update_geneva_chambers, which skips the decisions they already hold;
    # only the social insurance (ATAS) and constitutional (ACST) chambers
    # are sources of their own.
    assert all("GE_CJ" not in court.codes for court in ALL_COURTS)
    assert "GE_CJ" in UNREGISTERED_CODES
    assert "ge_cj" not in SEARCH_SOURCE_VALUES
    geneva_cj = {
        code
        for court in ALL_COURTS
        for code in court.codes
        if code.startswith("GE_CJ")
    }
    assert geneva_cj == {"GE_CJ_014", "GE_CJ_015"}


def test_every_court_with_documents_is_registered_or_excluded() -> None:
    registered = {code for court in ALL_COURTS for code in court.codes}
    registered_courts = {
        code.rsplit("_", 1)[0] if code.count("_") == 2 else code
        for code in registered
    }
    courts_with_documents = set(LIVE["court_counts"])
    assert courts_with_documents <= registered_courts | set(UNREGISTERED_CODES)
    assert set(UNREGISTERED_CODES) <= courts_with_documents
    # A code is either registered or excluded, except GE_CJ whose two
    # chambers are registered on their own.
    assert registered.isdisjoint(UNREGISTERED_CODES)


def test_every_registered_court_has_documents() -> None:
    for court in ALL_COURTS:
        count = sum(_selector_count(s) for s in court.selectors)
        assert count > 0, court.source


@pytest.mark.parametrize("code", sorted(META_WORDS))
def test_meta_split_courts_cover_every_record_once(code: str) -> None:
    for word in META_WORDS[code]:
        record = {
            "hierarchy": [code[:2], code, f"{code}_999"],
            "meta": {"de": f"{word.upper()} x"},
        }
        owners = [c.source for c in ALL_COURTS if c.matches(record)]
        assert len(owners) == 1, (word, owners)


def test_appenzell_government_decisions_are_administrative() -> None:
    government = {
        "hierarchy": ["AR", "AR_KG", "AR_KG_005"],
        "meta": {"de": "Verwaltung"},
    }
    court = {
        "hierarchy": ["AR", "AR_KG", "AR_KG_005"],
        "meta": {"de": "KG"},
    }
    assert [c.source for c in ALL_COURTS if c.matches(government)] == ["ar_vb"]
    assert SOURCES_BY_KEY["ar_vb"].level == "administrative"
    assert [c.source for c in ALL_COURTS if c.matches(court)] == ["ar_kg"]


def test_aargau_judicial_administration_is_the_obergericht() -> None:
    record = {"hierarchy": ["AG", "AG_JL", "AG_JL_001"], "meta": {"de": "x"}}
    assert [c.source for c in ALL_COURTS if c.matches(record)] == ["ag_og"]


def test_every_canton_but_obwalden_has_a_court() -> None:
    covered = {
        SOURCES_BY_KEY[court.source].canton for court in CANTONAL_COURTS
    }
    # Obwalden publishes abstracts only: entscheidsuche has no decision text.
    assert covered == set(CANTONS_FR) - {"OW"}
    assert all(
        UNREGISTERED_CODES[code] for code in ("OW_OG", "OW_VB", "OW_VG")
    )


# -- bodies that are not courts ----------------------------------------------


def test_administrative_bodies_are_administrative_sources() -> None:
    for body in ADMINISTRATIVE_BODIES:
        info = SOURCES_BY_KEY[body.source]
        assert info.level == "administrative", body.source
        assert not info.section_rag
        assert body.source in SEARCH_SOURCE_VALUES
        if info.canton == "CH":
            assert info.label.startswith("Confédération — "), info.label
            assert body.codes[0].startswith("CH_")
        else:
            assert info.canton == body.source[:2].upper()
            assert info.label.startswith(f"{CANTONS_FR[info.canton]} — ")
        assert body.court_name and " — " not in body.court_name


def test_sports_tribunals_are_arbitration_sources() -> None:
    assert [t.source for t in ARBITRAL_TRIBUNALS] == ["ta_sst", "ta_dzk"]
    for tribunal in ARBITRAL_TRIBUNALS:
        info = SOURCES_BY_KEY[tribunal.source]
        assert info.level == "arbitration"
        assert info.canton == ""
        assert info.label.startswith("Arbitrage — ")
        assert info.languages == ("fr", "de", "it")


def test_no_court_level_holds_a_body_that_is_not_a_court() -> None:
    practice = {body.source for body in ADMINISTRATIVE_BODIES}
    practice |= {tribunal.source for tribunal in ARBITRAL_TRIBUNALS}
    for source in SOURCES:
        is_practice = source.level in {"administrative", "arbitration"}
        assert is_practice is (source.key in practice), source.key


def test_federal_authorities_decide_in_three_languages() -> None:
    assert SOURCES_BY_KEY["ch_br"].languages == ("fr", "de", "it")
    assert SOURCES_BY_KEY["lu_rr"].languages == ("de",)
    assert SOURCES_BY_KEY["be_vb"].languages == ("fr", "de")


def test_left_out_chambers_have_documents_and_stay_out() -> None:
    # The ECtHR judgments are the echr source; the UN Committee against
    # Torture and the cantonal courts are not Swiss administrative practice;
    # the data protection commissioner's "Weiterzüge" are court rulings.
    assert COURTS_BY_SOURCE["ch_vb"].excluded_codes == (
        "CH_VB_013",
        "CH_VB_021",
        "CH_VB_027",
    )
    assert COURTS_BY_SOURCE["ch_edoeb"].excluded_codes == ("CH_EDÖB_002",)
    for code in ("CH_VB_013", "CH_VB_021", "CH_VB_027", "CH_EDÖB_002"):
        assert COUNTS[code] > 0
        record = {"hierarchy": ["CH", code.rsplit("_", 1)[0], code]}
        assert [c for c in ALL_COURTS if c.matches(record)] == []


def test_every_jaac_chamber_names_its_authority() -> None:
    named = dict(COURTS_BY_SOURCE["ch_vb"].authorities)
    excluded = set(COURTS_BY_SOURCE["ch_vb"].excluded_codes)
    chambers = {
        code
        for code in COUNTS
        if code.startswith("CH_VB_") and not code.endswith("_999")
    }
    assert chambers - excluded <= set(named)
    assert named["CH_VB_008"] == "Conseil fédéral"


# -- es_filter() and matches() select the same records -----------------------


def _tokens(value: Any) -> list[str]:
    return re.findall(r"\w+", value.lower()) if isinstance(value, str) else []


def _field(record: dict[str, Any], field: str) -> Any:
    value: Any = record
    for part in field.split("."):
        value = value.get(part) if isinstance(value, dict) else None
    return value


def _evaluate(clause: dict[str, Any], record: dict[str, Any]) -> bool:
    """Evaluate the subset of the query DSL used by the court filters."""
    ((kind, spec),) = clause.items()
    if kind == "bool":
        if not all(_evaluate(c, record) for c in spec.get("filter", [])):
            return False
        if any(_evaluate(c, record) for c in spec.get("must_not", [])):
            return False
        should = spec.get("should", [])
        if should:
            matched = sum(_evaluate(c, record) for c in should)
            return matched >= spec.get("minimum_should_match", 1)
        return True
    if kind in {"term", "terms"}:
        ((field, wanted),) = spec.items()
        values = record.get(field) or []
        wanted = wanted if isinstance(wanted, list) else [wanted]
        return any(value in values for value in wanted)
    if kind == "span_first":
        assert spec["end"] == 1
        match = spec["match"]
        if "span_term" in match:
            ((field, value),) = match["span_term"].items()
            return _tokens(_field(record, field))[:1] == [value]
        ((field, prefix),) = match["span_multi"]["match"]["prefix"].items()
        first = _tokens(_field(record, field))[:1]
        return bool(first) and first[0].startswith(prefix["value"])
    raise AssertionError(f"unexpected clause {kind}")


def _records() -> list[dict[str, Any]]:
    records = []
    codes = {code for court in ALL_COURTS for code in court.codes}
    codes |= {code for court in ALL_COURTS for code in court.excluded_codes}
    codes |= {"GE_CJ", "CH_BGE"} | set(UNREGISTERED_CODES)
    for code in sorted(codes):
        court_code = code if code.count("_") == 1 else code.rsplit("_", 1)[0]
        hierarchy = [code[:2], court_code]
        if code != court_code:
            hierarchy.append(code)
        else:
            hierarchy.append(f"{code}_001")
        for words in ["", *META_WORDS.get(court_code, {})]:
            meta = f"{words.upper()} Zivilrecht" if words else "Kammer"
            records.append(
                {"hierarchy": hierarchy, "meta": {"de": meta, "fr": meta}}
            )
    records.append(
        {"hierarchy": ["CH", "CH_BGE", "CH_BGE_012"], "meta": {"de": "EGMR"}}
    )
    records.append(
        {"hierarchy": ["CH", "CH_BGE", "CH_BGE_006"], "meta": {"de": "BGE"}}
    )
    return records


@pytest.mark.parametrize("source", sorted(COURTS_BY_SOURCE))
def test_es_filter_selects_what_matches_selects(source: str) -> None:
    court = COURTS_BY_SOURCE[source]
    for record in _records():
        assert _evaluate(court.es_filter(), record) is court.matches(record), (
            source,
            record,
        )


def test_valais_court_filters_select_the_same_records() -> None:
    cantonal = {
        "hierarchy": ["VS", "VS_BZG", "VS_BZG_999"],
        "meta": {"de": "KGVS Z1"},
    }
    district = {
        "hierarchy": ["VS", "VS_BZG", "VS_BZG_999"],
        "meta": {"de": "TDSIO Z1"},
    }
    tax = {
        "hierarchy": ["VS", "VS_BZG", "VS_BZG_999"],
        "meta": {"de": "KRK FI"},
    }
    later = {"hierarchy": ["VS", "VS_TC", "VS_TC_001"], "meta": {"de": "KGVS"}}
    expectations = {
        "vs_tc": (cantonal, later),
        "vs_bzg": (district,),
        "vs_srk": (tax,),
    }
    everything = (cantonal, district, tax, later)
    for source, selected in expectations.items():
        court = COURTS_BY_SOURCE[source]
        for record in everything:
            expected = record in selected
            assert court.matches(record) is expected, (source, record)
            assert _evaluate(court.es_filter(), record) is expected


def test_all_courts_lists_courts_then_other_bodies() -> None:
    assert ALL_COURTS == (
        *FEDERAL_COURTS,
        *CANTONAL_COURTS,
        *ADMINISTRATIVE_BODIES,
        *ARBITRAL_TRIBUNALS,
    )
    sources = [court.source for court in ALL_COURTS]
    assert len(sources) == len(set(sources))
    assert set(COURTS_BY_SOURCE) == set(sources)
