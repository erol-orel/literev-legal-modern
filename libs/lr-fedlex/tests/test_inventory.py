"""Listing the acts in force from Fedlex (``lr_fedlex.inventory``).

``sparql_inventory_2.json`` and ``sparql_inventory_8.json`` are hand-written
answers to :func:`build_inventory_query` for the SR prefixes 2 and 8, in the
SPARQL JSON results format of the Fedlex endpoint, for real acts (titles as
``jolux:title`` gives them: enactment date and short-title parenthesis
included); ``sparql_inventory_revision.json`` is the answer for SR 235.1 on
the day the 2020 Data Protection Act replaced the 1992 one, the 1992 act's
repeal not recorded yet. Nothing here calls Fedlex.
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
    CatalogueRefusal,
    FedlexAct,
    FedlexClient,
    FedlexError,
    acts_from_rows,
    build_catalogue,
    build_inventory_query,
    build_latest_versions_query,
    catalogue_json,
    catalogue_problems,
    inventory,
    latest_versions,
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


def _compact(query: str) -> str:
    return " ".join(query.split())


def test_build_inventory_query() -> None:
    query = build_inventory_query("8", ON)
    assert 'FILTER(STRSTARTS(?sr, "8"))' in query
    # Only a repeal effective on the reference date excludes an act.
    assert (
        "FILTER NOT EXISTS { ?act jolux:dateNoLongerInForce ?repealed . "
        'FILTER(?repealed <= "2026-12-08"^^xsd:date) }'
    ) in _compact(query)
    assert '?validFrom <= "2026-12-08"^^xsd:date' in query
    assert "LIMIT" not in query
    paged = build_inventory_query("8", ON, limit=2000, offset=4000)
    assert paged.endswith(
        "ORDER BY ?sr ?act ?lang ?title ?titleShort\nLIMIT 2000 OFFSET 4000\n"
    )
    assert "MAX(?validFrom) AS ?current" in query
    assert "OPTIONAL { ?expression jolux:titleShort ?titleShort }" in query
    assert "language/FRA" in query and "language/ITA" in query
    for invalid in ("", "0", "0.1", '8") } DROP', "x"):
        with pytest.raises(ValueError, match="invalid SR prefix"):
            build_inventory_query(invalid, ON)


def test_list_acts_reads_each_prefix_in_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    expected, _ = _listed()
    # Pages of 18 rows: SR 2* (18 rows) needs a second, empty page.
    monkeypatch.setattr(inventory, "INVENTORY_PAGE", 18)
    session = FakeSession(_fixture("2"), EMPTY, _fixture("8"))
    client = FedlexClient(session=session, sleep=lambda _: None)  # type: ignore[arg-type]
    acts = list_acts(client, on=ON, prefixes=("2", "8"))
    assert [query.split("\n")[-2] for query in session.queries] == [
        "LIMIT 18 OFFSET 0",
        "LIMIT 18 OFFSET 18",
        "LIMIT 18 OFFSET 0",
    ]
    assert acts == expected

    # An endpoint that ignores OFFSET answers the same page forever.
    monkeypatch.setattr(inventory, "_MAX_PAGES", 2)
    session = FakeSession(_fixture("2"), _fixture("2"))
    client = FedlexClient(session=session, sleep=lambda _: None)  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="still rows after 2 pages of 18"):
        list_acts(client, on=ON, prefixes=("2",))


def test_a_total_revision_lists_the_act_applicable_on_the_date() -> None:
    # Both SR 235.1 acts in force by the query's rules: the one whose
    # version applies on the reference date wins.
    payload = json.loads(_fixture("revision"))
    rows = [
        {key: value["value"] for key, value in binding.items()}
        for binding in payload["results"]["bindings"]
    ]
    (act,) = acts_from_rows(rows)
    assert act.eli == "eli/cc/2022/491"
    assert dict(act.abbreviations) == {"fr": "LPD", "de": "DSG", "it": "LPD"}
    assert dict(act.titles)["de"] == "Bundesgesetz über den Datenschutz"
    # Without the 2020 act (before its version applies), the 1992 act.
    old_rows = [row for row in rows if not row["act"].endswith("/2022/491")]
    (old,) = acts_from_rows(old_rows)
    assert old.eli == "eli/cc/1993/1945_1945_1945"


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
            # The same date: the act enacted last wins, whatever the row
            # order (eli/cc/2000/10 after eli/cc/2000/2).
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


@pytest.mark.parametrize("reverse", [False, True])
def test_the_act_enacted_last_wins_an_sr_number(reverse: bool) -> None:
    # SR 700: Fedlex lists a 1972 urgent decree and the Spatial Planning Act
    # of 1979 in force with the same latest version; the import reads the
    # 1979 act, so must the catalogue (the smaller URI used to win).
    rows = [
        _row(
            act="https://fedlex.data.admin.ch/eli/cc/1972/644_652_576",
            sr="700",
            title="Arrêté fédéral du 17 mars 1972 instituant des mesures "
            "urgentes en matière d'aménagement du territoire",
        ),
        _row(
            act="https://fedlex.data.admin.ch/eli/cc/1979/1573_1573_1573",
            sr="700",
            title="Loi fédérale du 22 juin 1979 sur l'aménagement du "
            "territoire (Loi sur l'aménagement du territoire, LAT)",
        ),
        # A volume of the old compilation is older than any year.
        _row(
            act="https://fedlex.data.admin.ch/eli/cc/1950/1_1_1",
            sr="999.3",
            title="Loi C",
        ),
        _row(
            act="https://fedlex.data.admin.ch/eli/cc/24/233_245_233",
            sr="999.3",
            title="Loi D",
        ),
    ]
    acts = acts_from_rows(rows[::-1] if reverse else rows)
    assert [(act.sr, act.eli) for act in acts] == [
        ("700", "eli/cc/1979/1573_1573_1573"),
        ("999.3", "eli/cc/1950/1_1_1"),
    ]
    assert acts[0].abbreviation("fr") == "LAT"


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


def _ordinances(srs: list[str]) -> list[FedlexAct]:
    return [
        FedlexAct(
            sr=sr,
            eli=f"eli/cc/2000/{sr}",
            abbreviations=(),
            titles=(("fr", f"Ordonnance {sr}"),),
            kind="ordinance",
        )
        for sr in srs
    ]


def _curated() -> list[FedlexAct]:
    """The curated acts as listed from Fedlex (treaties are not)."""
    return [act for act in CATALOGUE if not act.is_treaty]


def test_catalogue_problems() -> None:
    nines = [f"9{n:02d}.1" for n in range(40)]
    listed = [*_curated(), *_ordinances(nines)]
    counts = {digit: 10 for digit in "123456789"}
    assert catalogue_problems(listed, counts) == []
    previous = ActCatalogue(CATALOGUE, _ordinances(nines))
    assert catalogue_problems(listed, counts, previous) == []

    # An empty first digit, a missing curated act, a drop of a quarter.
    shrunk = [*_curated()[1:], *_ordinances(nines[:30])]
    problems = catalogue_problems(shrunk, {**counts, "4": 0}, previous)
    assert problems == [
        "no row for SR 4* (a failed or truncated query?)",
        "curated acts not listed (repealed, or the query is wrong): SR "
        + _curated()[0].sr,
        "30 acts instead of 40 in the catalogue in use (more than 10% fewer)",
        "SR 9*: 30 acts instead of 40 (more than 10% fewer)",
    ]
    # An empty two-digit prefix matters only where acts were listed before.
    fine = {"90": 0, "95": 0}
    assert catalogue_problems(listed, fine) == []
    assert catalogue_problems(listed, fine, previous) == [
        "no row for SR 90* (a failed or truncated query?)"
    ]


def test_build_catalogue_refuses_a_partial_list_unless_forced() -> None:
    def client() -> FedlexClient:
        session = FakeSession(_fixture("2"), _fixture("8"))
        return FedlexClient(session=session, sleep=lambda _: None)  # type: ignore[arg-type]

    options: dict[str, Any] = {"on": ON, "prefixes": ("2", "8"), "min_acts": 5}
    # The fixtures list one curated act (the CC).
    with pytest.raises(CatalogueRefusal) as raised:
        build_catalogue(client(), **options)
    (problem,) = raised.value.problems
    assert problem.startswith("curated acts not listed")
    built = build_catalogue(client(), force=True, **options)
    assert built.warnings == (problem,)
    assert built.content == catalogue_json(_listed()[0], on=ON)


def test_latest_versions() -> None:
    query = build_latest_versions_query("0", ON, limit=10, offset=20)
    assert 'FILTER(STRSTARTS(?sr, "0"))' in query
    assert "SELECT ?sr (MAX(?validFrom) AS ?latest)" in query
    assert (
        "FILTER NOT EXISTS { ?act jolux:dateNoLongerInForce ?repealed . "
        'FILTER(?repealed <= "2026-12-08"^^xsd:date) }'
    ) in _compact(query)
    assert query.endswith("GROUP BY ?sr\nORDER BY ?sr\nLIMIT 10 OFFSET 20\n")
    with pytest.raises(ValueError, match="invalid SR prefix"):
        build_latest_versions_query("x", ON)

    def answer(*rows: tuple[str, str]) -> bytes:
        bindings = [
            {"sr": {"value": sr}, "latest": {"value": date}}
            for sr, date in rows
        ]
        return json.dumps({"results": {"bindings": bindings}}).encode()

    session = FakeSession(
        answer(("0.101", "2022-09-16")),
        answer(("312.0", "2025-04-01"), ("not an SR", "2025-01-01")),
    )
    client = FedlexClient(session=session, sleep=lambda _: None)  # type: ignore[arg-type]
    found = latest_versions(client, on=ON, prefixes=("0", "3"))
    assert found == {"0.101": "2022-09-16", "312.0": "2025-04-01"}
    assert 'STRSTARTS(?sr, "3")' in session.queries[1]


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
    # Seven first digits answer no row and most curated acts are missing:
    # refused, the problems listed.
    assert script.main(argv) == 1
    assert not output.exists()
    err = capsys.readouterr().err
    assert "Nothing written: the list looks partial:" in err
    assert "- no row for SR 1*, 3*, 4*, 5*, 6*, 7*, 9*" in err
    assert "- curated acts not listed" in err
    assert "SR 210," not in err


def test_the_script_writes_a_forced_catalogue(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    answers = [EMPTY] * 9
    answers[1], answers[7] = _fixture("2"), _fixture("8")
    module, _ = _script(monkeypatch, answers)
    output = tmp_path / "acts.json"
    argv = ["--on", "2026-12-08", "--output", str(output), "--min-acts", "5"]
    assert module.main([*argv, "--force"]) == 0
    text = output.read_text(encoding="utf-8")
    acts, _ = _listed()
    assert text == catalogue_json(acts, on=ON)
    captured = capsys.readouterr()
    assert f"{len(acts)} acts in force listed" in captured.out
    assert f"SHA-256 {hashlib.sha256(text.encode()).hexdigest()}" in (
        captured.out
    )
    assert "Written with --force despite: no row for SR 1*" in captured.err

    # The next build compares with this file: SR 8* lost its acts.
    answers = [EMPTY] * 9
    answers[1] = _fixture("2")
    module, _ = _script(monkeypatch, answers)
    assert module.main(argv) == 1
    err = capsys.readouterr().err
    assert (
        "- 5 acts instead of 9 in the catalogue in use (more than 10% fewer)"
    ) in err
    assert output.read_text(encoding="utf-8") == text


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
    # The fixtures hold one curated act: forced.
    assert module.main([*argv, "--fine", "--force"]) == 0
    assert len(session.queries) == 90
    assert 'STRSTARTS(?sr, "99")' in session.queries[-1]
    acts, _ = _listed()
    assert output.read_text(encoding="utf-8") == catalogue_json(acts, on=ON)
