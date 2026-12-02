from __future__ import annotations

import pytest

from lr_fedlex import CATALOGUE, LANGUAGES, find_act
from lr_fedlex.catalogue import normalize_act_key

REQUIRED = {
    "101": ("Cst.", "BV"),
    "210": ("CC", "ZGB"),
    "220": ("CO", "OR"),
    "311.0": ("CP", "StGB"),
    "311.1": ("DPMin", "JStG"),
    "312.0": ("CPP", "StPO"),
    "312.1": ("PPMin", "JStPO"),
    "312.5": ("LAVI", "OHG"),
    "272": ("CPC", "ZPO"),
    "281.1": ("LP", "SchKG"),
    "291": ("LDIP", "IPRG"),
    "173.110": ("LTF", "BGG"),
    "173.32": ("LTAF", "VGG"),
    "173.71": ("LOAP", "StBOG"),
    "172.021": ("PA", "VwVG"),
    "142.20": ("LEI", "AIG"),
    "142.31": ("LAsi", "AsylG"),
    "741.01": ("LCR", "SVG"),
    "812.121": ("LStup", "BetmG"),
    "235.1": ("LPD", "DSG"),
    "830.1": ("LPGA", "ATSG"),
    "832.20": ("LAA", "UVG"),
    "831.20": ("LAI", "IVG"),
    "831.10": ("LAVS", "AHVG"),
    "837.0": ("LACI", "AVIG"),
    "822.11": ("LTr", "ArG"),
    "955.0": ("LBA", "GwG"),
    "170.32": ("LRCF", "VG"),
    "0.101": ("CEDH", "EMRK"),
    "0.103.2": ("Pacte ONU II", "UNO-Pakt II"),
}


def test_catalogue_covers_the_required_acts() -> None:
    by_sr = {act.sr: act for act in CATALOGUE}
    assert set(REQUIRED) <= set(by_sr)
    for sr, (fr, de) in REQUIRED.items():
        act = by_sr[sr]
        assert act.abbreviation("fr") == fr
        assert act.abbreviation("de") == de


def test_every_act_has_three_languages_and_an_eli() -> None:
    for act in CATALOGUE:
        assert act.eli.startswith("eli/cc/")
        for lang in LANGUAGES:
            assert act.abbreviation(lang), (act.sr, lang)
            assert act.title(lang), (act.sr, lang)


@pytest.mark.parametrize(
    ("name", "sr"),
    [
        ("CPP", "312.0"),
        ("StPO", "312.0"),
        ("cpp", "312.0"),
        ("Cst.", "101"),
        ("cst", "101"),
        ("CST", "101"),
        ("BV", "101"),
        ("Cost.", "101"),
        ("EMRK", "0.101"),
        ("CEDU", "0.101"),
        ("ECHR", "0.101"),
        ("LEtr", "142.20"),
        ("AuG", "142.20"),
        ("LStrI", "142.20"),
        ("UNO-Pakt II", "0.103.2"),
        ("uno pakt ii", "0.103.2"),
        ("Pacte II ONU", "0.103.2"),
        ("312.0", "312.0"),
        ("RS 312.0", "312.0"),
        ("SR 0.101", "0.101"),
        ("  OR ", "220"),
        ("LAINF", "832.20"),
        ("LRD", "955.0"),
        ("VG", "170.32"),
    ],
)
def test_find_act_by_abbreviation_or_sr(name: str, sr: str) -> None:
    act = find_act(name)
    assert act is not None
    assert act.sr == sr


@pytest.mark.parametrize("name", ["", "   ", None, "LPAC", "999.9", "art."])
def test_find_act_unknown(name: str | None) -> None:
    assert find_act(name) is None


def test_abbreviation_keys_are_unique_across_acts() -> None:
    owners: dict[str, str] = {}
    for act in CATALOGUE:
        for abbreviation in act.all_abbreviations:
            key = normalize_act_key(abbreviation)
            assert owners.setdefault(key, act.sr) == act.sr, abbreviation


def test_urls_and_language_fallback() -> None:
    act = find_act("CPP")
    assert act is not None
    assert act.url("de", "art_55_a") == (
        "https://www.fedlex.admin.ch/eli/cc/2010/267/de#art_55_a"
    )
    assert act.url("xx") == "https://www.fedlex.admin.ch/eli/cc/2010/267/fr"
    assert act.title("xx") == "Code de procédure pénale suisse"
    assert act.is_treaty is False
    cedh = find_act("CEDH")
    assert cedh is not None and cedh.is_treaty


def test_version_pinned_url() -> None:
    act = find_act("CPP")
    assert act is not None
    # www.fedlex.admin.ch selects a consolidation with ?version=YYYYMMDD;
    # /eli/cc/2010/267/20250401/fr is not a page.
    assert act.url("fr", "art_429", version="2025-04-01") == (
        "https://www.fedlex.admin.ch/eli/cc/2010/267/fr?version=20250401#art_429"
    )
    assert act.url("it", version="2025-04-01") == (
        "https://www.fedlex.admin.ch/eli/cc/2010/267/it?version=20250401"
    )


def test_total_revision_of_the_data_protection_act() -> None:
    lpd = find_act("DSG")
    assert lpd is not None
    assert (lpd.sr, lpd.replaced_on, lpd.previous_eli) == (
        "235.1",
        "2023-09-01",
        "eli/cc/1993/1945_1945_1945",
    )
    assert lpd.predates("2023-08-31")
    assert not lpd.predates("2023-09-01")
    assert not lpd.predates("")


def test_acts_without_a_predecessor_never_predate() -> None:
    cc = find_act("CC")
    assert cc is not None
    assert (cc.replaced_on, cc.previous_eli) == ("", "")
    assert not cc.predates("1950-01-01")
    for act in CATALOGUE:
        assert bool(act.replaced_on) == bool(act.previous_eli), act.sr
        assert act.previous_eli != act.eli
