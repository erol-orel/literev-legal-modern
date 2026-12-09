"""A generated federal abbreviation in a cantonal decision is the canton's
act: it neither backs the planner's federal basis nor supports the memo's
citation of the federal act."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

import pytest

import lr_fedlex.catalogue as catalogue_module

from lr_contracts.research import CaseLawHit
from lr_fedlex import CATALOGUE, ActCatalogue, FedlexAct
from lr_research.case_law import Search, merge_hits
from lr_research.reading import _Evidence
from lr_research.references import (
    find_references,
    parse_reference,
    same_reference_act,
)
from lr_research.verifying import (
    DecisionSource,
    SourceIndex,
    _statute_support,
)

LPERS = FedlexAct(
    sr="172.220.1",
    eli="eli/cc/2001/123",
    abbreviations=(("fr", "LPers"), ("de", "BPG"), ("it", "LPers")),
    titles=(
        ("fr", "Loi sur le personnel de la Confédération"),
        ("de", "Bundespersonalgesetz"),
    ),
    kind="act",
)

STAFF_TEXT = (
    "4. Selon l'art. 12 LPers, l'employeur peut résilier les rapports de "
    "travail pour de justes motifs."
)


@pytest.fixture(autouse=True)
def generated_catalogue(monkeypatch: pytest.MonkeyPatch) -> None:
    catalogue = ActCatalogue(CATALOGUE, [LPERS])
    monkeypatch.setattr(catalogue_module, "_path", "")
    monkeypatch.setattr(
        catalogue_module,
        "_current",
        catalogue_module.CatalogueSource(catalogue),
    )


def _hit(level: str, canton: str, source: str) -> CaseLawHit:
    return CaseLawHit(
        source=source,
        record_key="K1",
        court="Tribunal",
        level=level,  # type: ignore[arg-type]
        citation="X/1/2024",
        decision_date="2024-01-01",
        language="fr",
        title="Arrêt",
        summary="",
        url="",
        score=1.0,
        canton=canton,
    )


def _candidate(hit: CaseLawHit) -> Any:
    [candidate] = merge_hits(
        [Search("fr", "résiliation justes motifs", None, ("I1",), False)],
        [[hit]],
    )
    return candidate


def test_a_withheld_act_is_not_the_federal_act() -> None:
    federal = parse_reference("art. 12 LPers")
    [found] = find_references(STAFF_TEXT, federal=False)
    [cantonal] = found.references
    assert federal is not None and federal.sr == "172.220.1"
    assert cantonal.sr == ""
    assert not same_reference_act(cantonal, federal)
    assert not same_reference_act(federal, cantonal)
    # Two withheld references of the same name are the same act.
    assert same_reference_act(cantonal, cantonal)
    # Curated acts resolve in every text.
    [curated] = find_references("art. 429 CPP", federal=False)
    code = parse_reference("art. 429 CPP")
    assert code is not None
    assert same_reference_act(curated.references[0], code)


@pytest.mark.parametrize(
    ("level", "canton", "source", "kept"),
    [
        # A Vaud decision: the canton's staff act.
        ("cantonal", "VD", "vd_tc", False),
        # A cantonal level without a canton is not federal either.
        ("cantonal", "", "vd_tc", False),
        # A federal court reads the federal act.
        ("federal", "CH", "bger", True),
        ("federal", "", "bger", True),
        # A federal authority's practice is federal.
        ("administrative", "CH", "ch_bk", True),
    ],
)
def test_reader_basis_follows_the_courts_level(
    level: str, canton: str, source: str, kept: bool
) -> None:
    evidence = _Evidence(STAFF_TEXT, _candidate(_hit(level, canton, source)))
    expected = "art. 12 LPers" if kept else ""
    assert evidence.basis("art. 12 LPers") == expected


def test_reader_basis_kept_when_the_cantonal_text_names_the_federal_act() -> (
    None
):
    text = STAFF_TEXT.replace("art. 12 LPers", "art. 12 LPers (RS 172.220.1)")
    evidence = _Evidence(text, _candidate(_hit("cantonal", "VD", "vd_tc")))
    assert evidence.basis("art. 12 LPers") == "art. 12 LPers"


def _support(source: DecisionSource) -> bool:
    """Whether the memo's « art. 12 LPers » [S1] is unsupported."""
    index = SourceIndex([source], [])
    [found] = find_references("art. 12 LPers")
    _, unsupported = _statute_support(found, index, source.id)
    return unsupported


def test_memo_citation_needs_the_federal_act_in_the_decision() -> None:
    vaud = DecisionSource(
        id="S1",
        keys=frozenset({"cant:X/1/2024"}),
        text=STAFF_TEXT,
        haystack="x 1 2024",
        level="cantonal",
        canton="VD",
    )
    assert _support(vaud) is True
    assert _support(replace(vaud, level="federal", canton="CH")) is False
    named = replace(
        vaud,
        text=STAFF_TEXT.replace(
            "art. 12 LPers", "art. 12 LPers (RS 172.220.1)"
        ),
    )
    assert _support(named) is False
