from __future__ import annotations

from typing import Any

import pytest

from lr_fedlex import (
    CATALOGUE,
    LANGUAGES,
    ActCatalogue,
    FedlexAct,
    default_catalogue,
    find_act,
)
from lr_fedlex.catalogue import (
    act_from_record,
    act_record,
    load_generated_acts,
    normalize_act_key,
)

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


def _generated(
    sr: str, *abbreviations: tuple[str, str], kind: str = "act"
) -> FedlexAct:
    return FedlexAct(
        sr=sr,
        eli=f"eli/cc/2000/{sr.replace('.', '_')}",
        abbreviations=abbreviations,
        titles=(("fr", f"Acte {sr}"), ("de", f"Erlass {sr}")),
        kind=kind,
    )


LCD = _generated("241", ("fr", "LCD"), ("de", "UWG"), ("it", "LCSl"))
LPA = _generated("455", ("fr", "LPA"), ("de", "TSchG"), ("it", "LPAn"))


def test_default_catalogue_lists_curated_acts_first() -> None:
    catalogue = default_catalogue()
    assert catalogue.acts[: len(CATALOGUE)] == CATALOGUE
    assert all(act.is_curated for act in CATALOGUE)
    assert not any(act.is_curated for act in catalogue.generated)


def test_the_curated_treaties_are_ranked_after_the_acts() -> None:
    treaties = [act for act in CATALOGUE if act.kind == "treaty"]
    assert len(treaties) == 19
    assert all(act.is_treaty for act in treaties)
    for name, sr in (
        ("KRK", "0.107"),
        ("ALCP", "0.142.112.681"),
        ("CL", "0.275.12"),
    ):
        act = find_act(name)
        assert act is not None
        assert (act.sr, act.kind) == (sr, "treaty")


def test_curated_entries_win_over_generated_ones() -> None:
    catalogue = ActCatalogue(
        CATALOGUE,
        [
            # The same SR number as the curated CPP: left out.
            _generated("312.0", ("fr", "PPF")),
            # A generated act may not take a curated abbreviation.
            _generated("999.1", ("fr", "CO"), ("de", "XYZG")),
            LCD,
        ],
    )
    assert [act.sr for act in catalogue.generated] == ["999.1", "241"]
    cpp = catalogue.find("312.0")
    assert cpp is not None and cpp.kind == "core"
    assert catalogue.find("PPF") is None
    co = catalogue.find("CO")
    assert co is not None and co.sr == "220"
    other = catalogue.find("999.1")
    assert other is not None and other.abbreviations == (("de", "XYZG"),)
    assert catalogue.find("XYZG") is other
    assert not catalogue.ambiguous("CO")


def test_generated_abbreviations_resolve_only_when_unambiguous() -> None:
    catalogue = ActCatalogue(
        CATALOGUE,
        [
            LCD,
            LPA,
            _generated("943.02", ("fr", "LMI"), ("de", "BGBM")),
            _generated("999.2", ("fr", "LMI")),
            _generated("632.10", ("fr", "LD"), ("de", "ZG")),
        ],
    )
    for name in ("LCD", "UWG", "LCSl"):
        found = catalogue.find(name)
        assert found is not None and found.sr == "241", name
        assert not catalogue.ambiguous(name)
    # Generated abbreviations resolve only as written, like in citations.
    for name in ("lcd", "uwg", "LCSL"):
        assert catalogue.find(name) is None, name
        assert not catalogue.ambiguous(name), name
    # Two acts use LMI; LPA is withheld (the Geneva administrative procedure
    # act in the corpus); ZG is a canton.
    for name in ("LMI", "lmi", "LPA", "ZG"):
        assert catalogue.find(name) is None, name
        assert catalogue.ambiguous(name), name
    # Withheld even when no act of the catalogue uses it.
    assert ActCatalogue(CATALOGUE).ambiguous("LPA")
    # The Geneva acts the corpus cites without their canton never resolve to
    # a federal act of the same name.
    geneva = ActCatalogue(CATALOGUE, [_generated("999.3", ("fr", "LCI"))])
    for name in ("LCI", "LIPP", "LOJ", "LIP", "LPol"):
        assert geneva.find(name) is None, name
        assert geneva.ambiguous(name), name
    # The acts stay reachable by SR number and by their other abbreviations.
    for name, sr in (("943.02", "943.02"), ("BGBM", "943.02"), ("455", "455")):
        found = catalogue.find(name)
        assert found is not None and found.sr == sr
    assert catalogue.find("TSchG") is not None
    assert catalogue.find("LD") is not None
    assert "LCD" in catalogue.generated_abbreviations
    assert "LMI" not in catalogue.generated_abbreviations
    assert "LPA" not in catalogue.generated_abbreviations
    assert not catalogue.ambiguous("CPP")
    assert not catalogue.ambiguous("")


def test_abbreviations_written_differently_resolve_as_written() -> None:
    # OASA (the ordinance on foreigners' admission) and OAS-A, KLV (health
    # care benefits) and KlV are four acts: each resolves as it is written,
    # although they are the same once case and hyphens are dropped.
    catalogue = ActCatalogue(
        CATALOGUE,
        [
            _generated("142.201", ("fr", "OASA"), ("de", "VZAE")),
            _generated("814.812.34", ("it", "OAS-A")),
            _generated("832.112.31", ("fr", "OPAS"), ("de", "KLV")),
            _generated("814.310.1", ("de", "KlV")),
            _generated("999.4", ("de", "AB-CD")),
        ],
    )
    for name, sr in (
        ("OASA", "142.201"),
        ("OAS-A", "814.812.34"),
        ("OAS A", "814.812.34"),
        ("KLV", "832.112.31"),
        ("KlV", "814.310.1"),
        # Without its hyphen, an abbreviation only one act writes so.
        ("ABCD", "999.4"),
    ):
        found = catalogue.find(name)
        assert found is not None and found.sr == sr, name
        assert not catalogue.ambiguous(name), name
        assert name in catalogue.generated_abbreviations or name in (
            "OAS A",
            "ABCD",
        )
    # Neither written form: both acts claim it.
    for name in ("oasa", "klv", "Klv"):
        assert catalogue.find(name) is None, name
        assert catalogue.ambiguous(name), name


@pytest.mark.parametrize(
    ("curated", "generated", "message"),
    [
        ((), [LCD, LCD], "duplicate SR number"),
        (
            (_generated("1", ("fr", "AB")), _generated("1", ("fr", "CD"))),
            [],
            "duplicate SR number",
        ),
        (
            (_generated("1", ("fr", "AB")), _generated("2", ("fr", "A.B."))),
            [],
            "ambiguous",
        ),
    ],
)
def test_inconsistent_catalogues_are_refused(
    curated: tuple[FedlexAct, ...],
    generated: list[FedlexAct],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        ActCatalogue(curated, generated)


def test_acts_without_an_abbreviation_are_designated_by_sr_number() -> None:
    act = _generated("832.112.4", kind="departmental")
    assert act.abbreviation("fr") == "RS 832.112.4"
    assert act.abbreviation("de") == "SR 832.112.4"
    assert act.label("fr") == "SR 832.112.4"
    assert LCD.label("de") == "UWG (SR 241)"
    assert LCD.label("xx") == "LCD (SR 241)"
    # A missing language falls back to French, then to any language.
    only_german = FedlexAct(
        sr="1",
        eli="eli/cc/1/1",
        abbreviations=(("de", "AG1"),),
        titles=(("de", "Erlass"),),
        kind="other",
    )
    assert only_german.abbreviation("it") == "AG1"
    assert only_german.title("fr") == "Erlass"


def test_act_records_round_trip() -> None:
    record = act_record(LCD)
    assert record == {
        "sr": "241",
        "eli": "eli/cc/2000/241",
        "kind": "act",
        "abbreviations": {"fr": "LCD", "de": "UWG", "it": "LCSl"},
        "titles": {"fr": "Acte 241", "de": "Erlass 241"},
    }
    assert act_from_record(record) == LCD
    # Blank values and unknown languages are dropped.
    sparse = act_from_record(
        {**record, "abbreviations": {"fr": " ", "en": "UCA"}}
    )
    assert sparse.abbreviations == ()


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"sr": "SR 241"}, "invalid SR number"),
        ({"sr": ""}, "invalid SR number"),
        ({"eli": "eli/oc/2000/1"}, "invalid ELI path"),
        ({"titles": {"en": "Act"}}, "no title"),
        ({"kind": "core"}, "invalid kind"),
        ({"kind": "law"}, "invalid kind"),
    ],
)
def test_invalid_act_records(change: dict[str, Any], message: str) -> None:
    with pytest.raises(ValueError, match=message):
        act_from_record({**act_record(LCD), **change})


@pytest.mark.parametrize("text", ["[]", '{"acts": {}}', '{"source": "x"}'])
def test_invalid_generated_files(text: str) -> None:
    with pytest.raises(ValueError, match="no list of acts"):
        load_generated_acts(text)
