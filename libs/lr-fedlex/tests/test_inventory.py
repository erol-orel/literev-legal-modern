"""Listing the acts in force from Fedlex (``lr_fedlex.inventory``).

``sparql_inventory_2.json`` and ``sparql_inventory_8.json`` are hand-written
answers to :func:`build_inventory_query` for the SR prefixes 2 and 8, in the
SPARQL JSON results format of the Fedlex endpoint, for real acts (titles as
``jolux:title`` gives them: enactment date and short-title parenthesis
included); nothing here calls Fedlex.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import importlib.util
import json

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from lr_fedlex import (
    CATALOGUE,
    ActCatalogue,
    FedlexAct,
    FedlexClient,
    FedlexError,
    acts_from_rows,
    build_inventory_query,
    catalogue_json,
    list_acts,
)
from lr_fedlex.catalogue import (
    GENERATED_ACTS_FILE,
    act_record,
    load_generated_acts,
)
from lr_fedlex.inventory import (
    FINE_SR_PREFIXES,
    act_kind,
    clean_title,
    short_form,
)

FIXTURES = Path(__file__).parent / "fixtures"
PACKAGE = Path(__file__).parents[1] / "src" / "lr_fedlex"
ON = dt.date(2026, 12, 8)


@dataclass
class FakeResponse:
    status_code: int
    content: bytes = b""


class FakeSession:
    """Answers the SPARQL queries in order with the given payloads."""

    def __init__(self, *answers: bytes) -> None:
        self.answers = list(answers)
        self.queries: list[str] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.queries.append(kwargs["data"]["query"])
        if not self.answers:
            return FakeResponse(503)
        return FakeResponse(200, self.answers.pop(0))


def _fixture(prefix: str) -> bytes:
    return (FIXTURES / f"sparql_inventory_{prefix}.json").read_bytes()


def _listed() -> tuple[list[FedlexAct], FakeSession]:
    session = FakeSession(_fixture("2"), _fixture("8"))
    client = FedlexClient(session=session, sleep=lambda _: None)  # type: ignore[arg-type]
    seen: list[tuple[str, int]] = []
    acts = list_acts(
        client,
        on=ON,
        prefixes=("2", "8"),
        progress=lambda prefix, rows: seen.append((prefix, rows)),
    )
    assert seen == [("2", 18), ("8", 12)]
    return acts, session


def test_build_inventory_query() -> None:
    query = build_inventory_query("8", ON)
    assert 'FILTER(STRSTARTS(?sr, "8"))' in query
    assert "FILTER NOT EXISTS { ?act jolux:dateNoLongerInForce" in query
    assert '?validFrom <= "2026-12-08"^^xsd:date' in query
    assert "MAX(?validFrom) AS ?current" in query
    assert "OPTIONAL { ?expression jolux:titleShort ?titleShort }" in query
    assert "language/FRA" in query and "language/ITA" in query
    for invalid in ("", "0", "0.1", '8") } DROP', "x"):
        with pytest.raises(ValueError, match="invalid SR prefix"):
            build_inventory_query(invalid, ON)


def test_list_acts_from_the_fedlex_answers() -> None:
    acts, session = _listed()
    assert 'STRSTARTS(?sr, "2")' in session.queries[0]
    assert 'STRSTARTS(?sr, "8")' in session.queries[1]
    records = {act.sr: act_record(act) for act in acts}
    assert list(records) == [
        "210",
        "221.229.1",
        "221.411",
        "232.14",
        "241",
        "251",
        "822.111",
        "832.10",
        "832.102",
        "832.112.31",
    ]
    assert records["241"] == {
        "sr": "241",
        "eli": "eli/cc/1988/223_223_223",
        "kind": "act",
        "abbreviations": {"fr": "LCD", "de": "UWG", "it": "LCSl"},
        "titles": {
            "fr": "Loi fédérale contre la concurrence déloyale",
            "de": "Bundesgesetz gegen den unlauteren Wettbewerb",
            "it": "Legge federale contro la concorrenza sleale",
        },
    }
    # A short title that is not an abbreviation, and none at all: the
    # abbreviation comes from the title's parenthesis.
    assert records["221.229.1"]["abbreviations"] == {
        "fr": "LCA",
        "de": "VVG",
        "it": "LCA",
    }
    assert records["832.112.31"]["kind"] == "departmental"
    assert records["832.112.31"]["titles"]["fr"] == (
        "Ordonnance du DFI sur les prestations dans l'assurance obligatoire "
        "des soins en cas de maladie"
    )
    assert records["832.112.31"]["abbreviations"]["de"] == "KLV"
    assert records["822.111"]["kind"] == "ordinance"
    assert (
        records["822.111"]["titles"]["de"] == "Verordnung 1 zum Arbeitsgesetz"
    )
    assert records["822.111"]["abbreviations"]["fr"] == "OLT 1"
    assert records["832.102"]["kind"] == "ordinance"
    assert records["221.411"]["kind"] == "ordinance"
    assert records["210"]["titles"]["de"] == "Schweizerisches Zivilgesetzbuch"
    assert {records[sr]["kind"] for sr in ("232.14", "251", "832.10")} == {
        "act"
    }


def test_curated_acts_keep_their_entries() -> None:
    acts, _ = _listed()
    catalogue = ActCatalogue(CATALOGUE, acts)
    # SR 210 is curated: the listed entry is left out.
    assert [act.sr for act in catalogue.generated][:2] == [
        "221.229.1",
        "221.411",
    ]
    cc = catalogue.find("210")
    assert cc is not None and cc.kind == "core"
    assert catalogue.find("LCart") is not None
    assert catalogue.find("Kartellgesetz") is None
    lca = catalogue.find("LCA")
    assert lca is not None and lca.sr == "221.229.1"


def test_a_failed_query_fails_the_listing() -> None:
    session = FakeSession(_fixture("2"))
    client = FedlexClient(session=session, sleep=lambda _: None, retries=1)  # type: ignore[arg-type]
    with pytest.raises(FedlexError):
        list_acts(client, on=ON, prefixes=("2", "8"))


def _row(**values: str) -> dict[str, str]:
    row = {
        "act": "https://fedlex.data.admin.ch/eli/cc/2000/1",
        "sr": "999.1",
        "current": "2026-01-01",
        "lang": "FRA",
        "title": "Loi fédérale du 1er janvier 2000 sur les essais (LEss)",
        "titleShort": "",
    }
    row.update(values)
    return row


def test_rows_give_one_act_per_sr_number() -> None:
    older = "https://fedlex.data.admin.ch/eli/cc/1990/1"
    other = "https://fedlex.data.admin.ch/eli/cc/2000/2"
    acts = acts_from_rows(
        [
            _row(),
            # The same SR number with an older applicable version loses.
            _row(act=older, current="2025-01-01", title="Loi ancienne"),
            # The same date: the smaller URI wins, whatever the row order.
            _row(act=other, sr="999.2", title="Loi B"),
            _row(
                act="https://fedlex.data.admin.ch/eli/cc/2000/10",
                sr="999.2",
                title="Loi C",
            ),
            # Several titles in one language: the first in sorted order.
            _row(
                title="Loi fédérale sur les essais (Loi sur les essais, LEss)"
            ),
        ]
    )
    assert [(act.sr, act.eli) for act in acts] == [
        ("999.1", "eli/cc/2000/1"),
        ("999.2", "eli/cc/2000/10"),
    ]
    assert acts[0].title("fr") == "Loi fédérale sur les essais"
    assert acts[0].abbreviation("fr") == "LEss"


@pytest.mark.parametrize(
    "row",
    [
        # A cantonal constitution guaranteed by the Confederation.
        _row(sr="131.211", title="Constitution du canton de Zurich"),
        _row(act="https://fedlex.data.admin.ch/eli/oc/2000/1"),
        _row(sr="0.101"),
        _row(sr="SR 1"),
        _row(lang="ROH"),
        _row(title="  "),
    ],
)
def test_rows_that_are_not_acts_in_force_are_skipped(
    row: dict[str, str],
) -> None:
    assert acts_from_rows([row]) == []


@pytest.mark.parametrize(
    ("title", "cleaned"),
    [
        (
            "Loi fédérale du 25 juin 1982 sur l'assurance-chômage obligatoire "
            "et l'indemnité en cas d'insolvabilité (Loi sur l'assurance-"
            "chômage, LACI)",
            "Loi fédérale sur l'assurance-chômage obligatoire et l'indemnité "
            "en cas d'insolvabilité",
        ),
        (
            "Bundesgesetz vom 18. Dezember 1987 über das Internationale "
            "Privatrecht (IPRG)",
            "Bundesgesetz über das Internationale Privatrecht",
        ),
        (
            "Legge federale dell'11 aprile 1889 sulla esecuzione e sul "
            "fallimento (LEF)",
            "Legge federale sulla esecuzione e sul fallimento",
        ),
        ("Code civil suisse du 10 décembre 1907", "Code civil suisse"),
        (
            "Ordonnance du 1er octobre 2010 sur les essais",
            "Ordonnance sur les essais",
        ),
        (
            "Ordinanza del 1° ottobre 2010 sulle prove",
            "Ordinanza sulle prove",
        ),
        ("Asylgesetz\u00a0vom 26. Juni 1998 (AsylG)", "Asylgesetz"),
        ("(AsylG)", "(AsylG)"),
        ("Loi sur l'asile", "Loi sur l'asile"),
    ],
)
def test_clean_title(title: str, cleaned: str) -> None:
    assert clean_title(title) == cleaned


@pytest.mark.parametrize(
    ("title_short", "title", "abbreviation"),
    [
        ("LACI", "", "LACI"),
        ("OLT 1", "", "OLT 1"),
        ("nLPD", "", "nLPD"),
        ("CO2-Gesetz", "", "CO2-Gesetz"),
        ("Loi sur l'asile", "Loi sur l'asile (LAsi)", "LAsi"),
        ("", "Loi fédérale (Loi sur l'assurance-chômage, LACI)", "LACI"),
        ("", "Ordonnance sur les chiens", ""),
        ("", "Ordonnance (texte consolidé)", ""),
        ("Ordonnance sur les chiens", "", ""),
        ("A", "", ""),
        ("Loi sur le CO2", "", ""),
    ],
)
def test_short_form(title_short: str, title: str, abbreviation: str) -> None:
    assert short_form(title_short, title) == abbreviation


@pytest.mark.parametrize(
    ("titles", "kind"),
    [
        ({"de": "Bundesgesetz über den Datenschutz"}, "act"),
        ({"de": "Zollgesetz"}, "act"),
        ({"de": "Schweizerische Strafprozessordnung"}, "act"),
        ({"de": "Militärstrafprozess"}, "act"),
        ({"de": "Verordnung über die Krankenversicherung"}, "ordinance"),
        ({"de": "Verordnung 1 zum Arbeitsgesetz"}, "ordinance"),
        ({"de": "Asylverordnung 1 über Verfahrensfragen"}, "ordinance"),
        (
            {"de": "Verordnung der Bundesversammlung über die Pflege"},
            "ordinance",
        ),
        ({"de": "Verordnung des EDI über Leistungen"}, "departmental"),
        (
            {"de": "Verordnung der Eidgenössischen Finanzmarktaufsicht"},
            "departmental",
        ),
        ({"de": "Gebührenverordnung des BAKOM"}, "departmental"),
        ({"de": "Reglement über die Kosten"}, "other"),
        ({"de": "Bundesbeschluss über die Genehmigung"}, "other"),
        # German first, then French, then Italian.
        (
            {
                "fr": "Ordonnance du DFI sur les prestations",
                "de": "Zollgesetz",
            },
            "act",
        ),
        ({"fr": "Loi fédérale sur les essais"}, "act"),
        ({"fr": "Ordonnance de l'Assemblée fédérale sur"}, "ordinance"),
        ({"fr": "Ordonnance de l'OFSP sur"}, "departmental"),
        ({"fr": "Ordonnance du DFI sur les prestations"}, "departmental"),
        ({"fr": "Ordonnance 1 relative à la loi sur le travail"}, "ordinance"),
        ({"fr": "Règlement du Tribunal fédéral"}, "other"),
        ({"it": "Ordinanza della FINMA sulle banche"}, "departmental"),
        ({"it": "Ordinanza dell'UFSP sulle prove"}, "departmental"),
        ({"it": "Ordinanza sulla protezione"}, "ordinance"),
        ({"it": "Ordinanza dell'Assemblea federale"}, "ordinance"),
        ({"it": "Codice delle obbligazioni"}, "act"),
        ({}, "other"),
    ],
)
def test_act_kind(titles: dict[str, str], kind: str) -> None:
    assert act_kind(titles) == kind


def test_catalogue_json_is_deterministic_and_reloads() -> None:
    acts, _ = _listed()
    text = catalogue_json(reversed(acts), on=ON)
    assert text == catalogue_json(acts, on=ON)
    assert text.endswith("\n")
    lines = text.splitlines()
    assert lines[:3] == [
        "{",
        '  "source": "https://fedlex.data.admin.ch/sparqlendpoint",',
        '  "in_force_on": "2026-12-08",',
    ]
    # One act per line, sorted by SR number.
    records = [json.loads(line.strip().rstrip(",")) for line in lines[4:-2]]
    assert [record["sr"] for record in records] == sorted(
        act.sr for act in acts
    )
    assert json.loads(text)["acts"] == records
    assert list(load_generated_acts(text)) == acts
    assert catalogue_json([], on=ON).endswith('"acts": []\n}\n')
    assert load_generated_acts(catalogue_json([], on=ON)) == ()


def test_the_packaged_catalogue_file_is_valid() -> None:
    text = (PACKAGE / GENERATED_ACTS_FILE).read_text(encoding="utf-8")
    payload = json.loads(text)
    acts = load_generated_acts(text)
    if payload["in_force_on"]:
        # Written by scripts/build_fedlex_catalogue.py, unedited.
        assert text == catalogue_json(
            acts, on=dt.date.fromisoformat(payload["in_force_on"])
        )
    # Consistent with the curated acts (raises otherwise).
    ActCatalogue(CATALOGUE, acts)


SCRIPT = (
    Path(__file__).resolve().parents[3]
    / "scripts"
    / "build_fedlex_catalogue.py"
)
EMPTY = json.dumps({"results": {"bindings": []}}).encode()


def _script(
    monkeypatch: pytest.MonkeyPatch, answers: list[bytes]
) -> tuple[Any, FakeSession]:
    """``scripts/build_fedlex_catalogue.py`` over the fake SPARQL answers."""
    if not SCRIPT.exists():
        pytest.skip(
            "scripts/build_fedlex_catalogue.py is not in this checkout"
        )
    spec = importlib.util.spec_from_file_location("build_catalogue", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    session = FakeSession(*answers)
    monkeypatch.setattr(
        module,
        "FedlexClient",
        lambda: FedlexClient(session=session, sleep=lambda _: None),  # type: ignore[arg-type]
    )
    return module, session


@pytest.fixture
def script(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The script, one query per first digit of the SR number, 1 to 9."""
    answers = [EMPTY] * 9
    answers[1], answers[7] = _fixture("2"), _fixture("8")
    return _script(monkeypatch, answers)[0]


def test_the_script_writes_the_catalogue(
    script: Any, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    output = tmp_path / "acts.json"
    argv = ["--on", "2026-12-08", "--output", str(output), "--min-acts", "5"]
    assert script.main(argv) == 0
    text = output.read_text(encoding="utf-8")
    acts, _ = _listed()
    assert text == catalogue_json(acts, on=ON)
    out = capsys.readouterr().out
    assert f"{len(acts)} acts in force listed" in out
    assert f"SHA-256 {hashlib.sha256(text.encode()).hexdigest()}" in out
    # The curated CC is listed; the other curated acts are not in the
    # fixtures, so they are reported.
    assert "curated acts missing from the list" in out
    assert "SR 210," not in out


def test_the_script_refuses_a_short_or_failed_list(
    script: Any, tmp_path: Path
) -> None:
    output = tmp_path / "acts.json"
    argv = ["--on", "2026-12-08", "--output", str(output)]
    # Fewer acts listed than the default minimum.
    assert script.main(argv) == 1
    assert not output.exists()
    # The fake endpoint has no answer left: HTTP 503.
    assert script.main([*argv, "--min-acts", "1"]) == 1
    assert not output.exists()


def test_the_script_can_split_the_queries_further(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # --fine: one query per first two digits, 10 to 99.
    assert FINE_SR_PREFIXES[:2] == ("10", "11")
    assert len(FINE_SR_PREFIXES) == 90
    answers = [EMPTY] * 90
    answers[FINE_SR_PREFIXES.index("21")] = _fixture("2")
    answers[FINE_SR_PREFIXES.index("83")] = _fixture("8")
    module, session = _script(monkeypatch, answers)
    output = tmp_path / "acts.json"
    argv = ["--on", "2026-12-08", "--output", str(output), "--min-acts", "5"]
    assert module.main([*argv, "--fine"]) == 0
    assert len(session.queries) == 90
    assert 'STRSTARTS(?sr, "99")' in session.queries[-1]
    acts, _ = _listed()
    assert output.read_text(encoding="utf-8") == catalogue_json(acts, on=ON)
