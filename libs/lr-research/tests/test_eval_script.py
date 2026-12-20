"""Tests of the scoring in ``scripts/eval_research.py`` (the gold-set run)."""

from __future__ import annotations

import importlib.util
import json
import sys

from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from research_fixtures import (
    ALL_ARTICLES,
    QUESTION,
    FakeCaseLaw,
    FakeLLM,
    FakeStatutes,
    french_corpus,
    plan_response,
    reading_response,
    writing_response,
)

from lr_research import ResearchOptions, ResearchPorts, run_research

SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "eval_research.py"


@pytest.fixture(scope="module")
def script() -> ModuleType:
    if not SCRIPT.exists():
        pytest.skip("scripts/eval_research.py is not in this checkout")
    spec = importlib.util.spec_from_file_location("eval_research", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["eval_research"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def memo() -> dict[str, Any]:
    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=reading_response,
        writing=writing_response,
    )
    return run_research(
        QUESTION,
        ResearchPorts(
            case_law=FakeCaseLaw(french_corpus()),
            statutes=FakeStatutes(ALL_ARTICLES),
            llm=llm,
        ),
        ResearchOptions(),
    )


CASE = {
    "id": "fixture",
    "language": "fr",
    "must_cite_statutes": [
        "art. 429 al. 1 let. b et c CPP",
        "art. 429 al. 3 CPP",
        "art. 46 al. 1 LTF",
        "art. 73 CO",
    ],
    "must_cite_decisions": [
        "ATF 143 IV 339 consid. 3.1 (et 3.2)",
        "ATF 113 Ib 155 consid. 3b",
        "ATF 149 IV 289 consid. 2.1",
    ],
    "key_points": [
        "200 fr. per day for a short detention (ATF 143 IV 339 consid. 3.1).",
        "5 % interest (art. 73 CO) and art. 42 al. 2 CO estimation.",
        "Proof of income is the key evidence question.",
    ],
}


def test_scores_a_memo_against_a_gold_case(
    script: ModuleType, memo: dict[str, Any]
) -> None:
    score = script.score_memo(CASE, memo)

    # Art. 429 al. 1 covers its letters; al. 3 and art. 73 CO are missing;
    # art. 46 LTF was planned and the memo never cites it, but it states
    # the court holidays: the memo lists it.
    assert (score.statutes_found, score.statutes_total) == (3, 5)
    assert score.missing_statutes == ["art. 429 al. 3 CPP", "art. 73 CO"]
    # Retrieved: ATF 143 IV 339 (with its pinpoint). Mentioned only:
    # ATF 113 Ib 155, cited in it.
    assert (score.decisions_found, score.decisions_total) == (1, 3)
    assert score.decisions_mentioned == 2
    assert score.pinpoints_found == 1
    # The third point has no keyword and is not scored.
    assert (score.key_points_covered, score.key_points_scored) == (1, 2)
    assert score.uncovered_points == [2]
    verification = memo["verification"]
    assert score.citations_total == verification["citations_total"]
    assert score.warnings == len(verification["warnings"])


def test_cli_prints_a_table_and_writes_json(
    script: ModuleType,
    memo: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gold = tmp_path / "gold.json"
    gold.write_text(
        json.dumps([CASE, {**CASE, "id": "absent"}]), encoding="utf-8"
    )
    memos = tmp_path / "memos"
    memos.mkdir()
    (memos / "fixture.json").write_text(
        json.dumps({"result": memo}), encoding="utf-8"
    )
    out = tmp_path / "scores.json"

    assert (
        script.main(
            ["--gold", str(gold), "--memos", str(memos), "--json", str(out)]
        )
        == 0
    )
    table = capsys.readouterr().out
    assert "fixture" in table and "3/5" in table and "missing" in table
    data = json.loads(out.read_text(encoding="utf-8"))
    assert [case["status"] for case in data["cases"]] == ["ok", "missing"]
    assert data["summary"]["statutes"] == pytest.approx(0.6)


def test_runs_the_engine_through_a_ports_factory(
    script: ModuleType, tmp_path: Path
) -> None:
    def factory() -> ResearchPorts:
        return ResearchPorts(
            case_law=FakeCaseLaw(french_corpus()),
            statutes=FakeStatutes(ALL_ARTICLES),
            llm=FakeLLM(
                planning=lambda s, u: plan_response(),
                reading=reading_response,
                writing=writing_response,
            ),
        )

    case = {**CASE, "question": QUESTION}
    failures = script.run_cases([case], factory, tmp_path)
    assert failures == {}
    [score] = script.evaluate([case], tmp_path)
    assert score.status == "ok" and score.statutes_found == 3


def test_scores_the_practice_rules_of_the_engine_memo(
    script: ModuleType, memo: dict[str, Any]
) -> None:
    score = script.score_memo(CASE, memo)

    assert score.calculation == "determined"
    # The procedure step without a statute has no trigger.
    assert (score.deadlines_with_trigger, score.deadlines_total) == (2, 4)
    assert score.issues == 3 and score.scenarios == 2
    assert score.ids_in_gaps == 0
    assert score.inline_marks == 0
    assert score.sides == "both"
    assert score.removed == memo["verification"]["removed"] > 0
    met = script.practice(score)
    assert met["figure"] and met["clean gaps"] and met["no marks"]
    assert not met["triggers"]


def test_practice_flags_what_lawyers_criticised(script: ModuleType) -> None:
    # A v1 memo: no calculation, a gap naming an issue id and a source key,
    # a « not verified » label in the prose, eight issues, only favourable
    # decisions.
    memo = {
        "short_answer": "CHF 7'777 (montant non vérifié) [S1].",
        "assessment": {"scenarios": [{}] * 5},
        "issues": [{"analysis": "mot " * 300, "conclusion": ""}] * 8,
        "procedure": [{"step": "Recours", "deadline": "10 jours"}],
        "gaps": ["Aucune décision pour I2.", "Aucune décision dans ge_tp."],
        "case_law": [{"stance": "favourable"}],
        "verification": {},
    }
    score = script.score_memo({"id": "v1"}, memo)

    assert score.calculation == "none"
    assert (score.deadlines_with_trigger, score.deadlines_total) == (0, 1)
    assert (score.issues, score.max_issue_words) == (8, 300)
    assert score.ids_in_gaps == 2
    assert score.inline_marks == 1
    assert score.sides == "for"
    met = script.practice(score)
    assert met.pop("page 1")  # a one-line short answer
    assert not any(met.values())
    table = script.format_table([score])
    assert "memos meeting each rule" in table


# Scorer v2 ------------------------------------------------------------------------


def test_unsupported_is_recounted_with_one_frozen_rule_set(
    script: ModuleType,
) -> None:
    # Audit 5-F1: the stored list is each engine version's own definition
    # (the same memos gave 7.2, 5.5 and 4.3). W5: German infinitive advice
    # was listed; W6: chances, confidence, next action, next steps and
    # conclusions were never read.
    memo = {
        "short_answer": (
            "Originaldaten (Zeiterfassung, E-Mails) sofort sichern. Den "
            "vollständigen Saldo vor Unterzeichnung prüfen. Die Klägerin "
            "muss den Schaden im Einzelnen beweisen."
        ),
        "assessment": {
            "chances": {
                "reason": "Gegen einen ausschliesslich auf das abgeurteilte "
                "Delikt gestützten Widerruf bestehen gute Erfolgsaussichten."
            },
            "next_action": {
                "action": "Die Arbeitszeitbelege sind sofort zu sichern.",
                "citations": [],
            },
        },
        "next_steps": [
            {
                "action": "Der Arbeitgeber haftet für den gesamten "
                "Lohnausfall der Klägerin.",
                "citations": [],
            },
            {
                "action": "Der Lohn ist bis zum Ende der Kündigungsfrist "
                "geschuldet [L1].",
                "citations": ["L1"],
            },
        ],
        "conclusions": [
            "Die Kündigung ist missbräuchlich und die Entschädigung beträgt "
            "sechs Monatslöhne."
        ],
        "verification": {"unsupported_statements": ["a", "b", "c", "d"]},
    }

    score = script.score_memo({"id": "de"}, memo)
    assert score.unsupported_statements == [
        "Die Klägerin muss den Schaden im Einzelnen beweisen.",
        "Gegen einen ausschliesslich auf das abgeurteilte Delikt gestützten "
        "Widerruf bestehen gute Erfolgsaussichten.",
        "Die Kündigung ist missbräuchlich und die Entschädigung beträgt "
        "sechs Monatslöhne.",
        "Der Arbeitgeber haftet für den gesamten Lohnausfall der Klägerin.",
    ]
    assert (score.unsupported, score.unsupported_stored) == (4, 4)
    assert script.score_memo({"id": "de"}, memo, legacy=True).unsupported == 4

    italian = {
        "short_answer": (
            "Mitigazione: ricostruire subito le ore lavorate con i documenti "
            "disponibili. Richiedere al datore di lavoro il conteggio "
            "completo delle ore. Il datore di lavoro risponde dell'intero "
            "danno subito dalla lavoratrice."
        )
    }
    assert script.unsupported_statements(italian) == [
        "Il datore di lavoro risponde dell'intero danno subito dalla "
        "lavoratrice."
    ]


RANGE_POINT = {
    "text": "For about 137 days: 13'700 to 27'400 fr. depending on the rate "
    "(100-200 fr.), with 5 % interest (art. 73 CO) from the mid-point.",
    "range": {"low": 13700, "tolerance": 1500},
}


def _computed(low: float, high: float, determined: bool = True) -> dict:
    return {
        "short_answer": "Détention de 137 jours, taux de 100 à 200 fr. par "
        "jour, intérêt de 5 % (art. 73 CO).",
        "amounts": {
            "calculation": {"determined": determined, "low": low, "high": high}
        },
    }


@pytest.mark.parametrize(
    ("low", "high", "determined", "covered"),
    [
        (27400, 27400, True, False),  # a bare 27'400: no range
        (13700, 27400, True, True),
        (14500, 27400, True, True),  # within the tolerance
        (20000, 27400, True, False),  # the low end is not the gold's
        (13700, 27400, False, False),  # undetermined
    ],
)
def test_the_range_key_point_needs_the_computed_range(
    script: ModuleType,
    low: float,
    high: float,
    determined: bool,
    covered: bool,
) -> None:
    # Audit 5-F2: G1#3 was covered in 27 of 27 memos by its small anchors
    # (5, 100, 137, 200), while only 10 gave a range.
    case = {"id": "range", "key_points": [RANGE_POINT]}
    memo = _computed(low, high, determined)

    score = script.score_memo(case, memo)
    assert (score.key_points_covered, score.key_points_scored) == (
        int(covered),
        1,
    )
    legacy = script.score_memo(case, memo, legacy=True)
    assert legacy.key_points_covered == 1


def test_figures_up_to_31_are_no_keywords(script: ModuleType) -> None:
    text = "De 1 à 30 jours, 5 %, 2 mois, puis 137 jours: 13'700 fr."
    assert script.anchors(text).numbers == {137.0, 13700.0}
    assert {1.0, 5.0, 30.0} <= script.anchors(text, legacy=True).numbers


def test_mentioned_ignores_the_search_trace_and_cited_decisions(
    script: ModuleType,
) -> None:
    # Audit 5-F6: 14 % of the « mentioned » hits came only from the
    # decisions a read decision cites or from the search trace.
    case = {
        "id": "mentioned",
        "must_cite_decisions": [
            "ATF 143 IV 339 consid. 3.1",
            "ATF 144 IV 202 consid. 2.2",
            "ATF 137 IV 352 consid. 2.4.2",
            "ATF 146 IV 332",
        ],
    }
    memo = {
        "short_answer": "Voir aussi l'ATF 146 IV 332.",
        "case_law": [
            {
                "citation": "ATF 143 IV 339",
                "pinpoint": "consid. 3.1",
                "cited": ["ATF 144 IV 202"],
            }
        ],
        "search_trace": {"queries": [{"query": "ATF 137 IV 352"}]},
    }

    score = script.score_memo(case, memo)
    assert (score.decisions_found, score.decisions_mentioned) == (1, 2)
    # Only gold decisions found with a gold considérant are scored.
    assert (score.pinpoints_found, score.pinpoints_scored) == (1, 1)
    assert script.score_memo(case, memo, legacy=True).decisions_mentioned == 4


@pytest.mark.parametrize(
    ("text", "key"),
    [
        ("CACI 20 janvier 2015/35", "cant:CACI201535"),
    ],
)
def test_cantonal_forms_get_a_key(
    script: ModuleType, text: str, key: str
) -> None:
    # Audit 5-F12: 46 of 678 memo records had no citation key.
    assert [c.key for c in script.decision_citations(text)] == [key]
    assert script.decision_citations(text, extended=False) == []


@pytest.mark.parametrize(
    ("text", "key"),
    [
        # The engine keys every canton's docket shape itself.
        ("TI CARP 38.2014.61", "cant:38201461"),
        ("CACIV.2016.26", "cant:CACIV201626"),
        ("OGer ZH FV230138", "cant:FV2023138"),
        ("OGer ZH LB180012-O", "cant:LB201812"),
    ],
)
def test_the_engine_keys_every_canton_s_dockets(
    script: ModuleType, text: str, key: str
) -> None:
    assert [
        c.key for c in script.decision_citations(text, extended=False)
    ] == [key]


def test_cantonal_keys_take_the_engines_form(script: ModuleType) -> None:
    dated = script.decision_citations("CACI 20 janvier 2015/35")
    plain = script.decision_citations("CACI 2015/35", extended=False)
    assert dated[0].key == plain[0].key
    for text in ("le 12.03.2014", "SR 220", "SR220000", "CHF 27'400"):
        assert script.decision_citations(text) == []


def test_gold_awards_and_cantonal_records_are_matched(
    script: ModuleType,
) -> None:
    case = {
        "id": "awards",
        "must_cite_decisions": ["TI CARP 38.2014.61 consid. 2"],
        "must_cite_awards": ["CPR GE ACPR/532/2018", "CPAR GE AARP/328/2015"],
    }
    memo = {
        "case_law": [
            {"citation": "38.2014.61", "pinpoint": "consid. 2"},
            {"citation": "ACPR/532/2018"},
        ]
    }

    score = script.score_memo(case, memo)
    assert (score.decisions_found, score.decisions_total) == (2, 3)
    assert (score.awards_found, score.awards_total) == (1, 2)
    assert score.missing_decisions == ["AARP/328/2015"]
    legacy = script.score_memo(case, memo, legacy=True)
    # The engine keys the Ticino docket itself now.
    assert (legacy.decisions_found, legacy.decisions_total) == (1, 1)


def test_statutes_are_split_by_who_chose_them(script: ModuleType) -> None:
    from lr_research.i18n import t

    case = {
        "id": "statutes",
        "must_cite_statutes": [
            "art. 429 al. 1 let. a CPP",
            "art. 429 al. 2 CPP",
            "art. 73 CO",
            "art. 431 al. 1 CPP",
            "art. 51 CP",
        ],
    }
    memo = {
        "short_answer": "L'art. 431 al. 1 CPP ouvre une indemnité pour la "
        "détention illicite.",
        "legal_bases": [
            {"act": "CPP", "article": "429", "relevance": "Indemnité."},
            {
                "act": "CO",
                "article": "73",
                "relevance": t("procedure.why.interest", "fr"),
            },
        ],
    }

    score = script.score_memo(case, memo)
    # A whole article covers its paragraphs (lenient), not strictly.
    # Art. 73 CO names no paragraph: the article is strictly it.
    assert (score.statutes_found, score.statutes_strict) == (3, 1)
    assert (score.articles_found, score.articles_total) == (2, 4)
    assert (score.statutes_planner, score.statutes_engine) == (2, 1)
    assert score.statutes_in_prose == 1
    assert score.named_in_prose == ["art. 431 al. 1 CPP"]
    assert "named in prose but not in legal_bases: art. 431 al. 1 CPP" in (
        script.format_table([score])
    )


def test_reader_ok_counts_what_the_reader_dropped(
    script: ModuleType,
) -> None:
    from lr_research.i18n import t

    # Audit 5-F « quotes ok »: 100 % by construction, the reader blanks the
    # quotes it cannot find. A memo stored before ``reader_total`` is
    # counted from its records and the reader's warnings.
    memo = {
        "case_law": [
            {"quote": "texte", "points": [{}, {}], "amounts": []},
            {"quote": "", "points": [], "amounts": [{}]},
        ],
        "verification": {
            "quotes_total": 1,
            "quotes_verified": 1,
            "warnings": [
                t("warn.quote_dropped", "de", decision="BGE 143 IV 339"),
                t(
                    "warn.amount_dropped",
                    "it",
                    amount="CHF 7'000",
                    decision="DTF 143 IV 339",
                ),
                t("warn.citation_removed", "fr", citation="ATF 999 IV 1"),
            ],
        },
    }
    assert script.reader_counts(memo) == (4, 6)
    memo["verification"].update(reader_total=9, reader_verified=7)
    assert script.reader_counts(memo) == (7, 9)


def test_the_exported_note_is_scored_from_its_text(
    script: ModuleType,
    memo: dict[str, Any],
    tmp_path: Path,
) -> None:
    # Audit 6-F3: the note shows less than the JSON (G1 mentioned 5.78 in
    # the JSON, 4.70 in the note).
    memos = tmp_path / "memos"
    memos.mkdir()
    (memos / "fixture.json").write_text(
        json.dumps({"result": memo}), encoding="utf-8"
    )
    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "fixture.txt").write_text(
        "Indemnité selon l'art. 429 al. 1 CPP; ATF 143 IV 339 consid. 3.1: "
        "200 fr. par jour.",
        encoding="utf-8",
    )
    absent = {**CASE, "id": "absent-note"}
    (memos / "absent-note.json").write_text(json.dumps(memo), encoding="utf-8")

    noted, missing = script.evaluate([CASE, absent], memos, note=str(notes))
    assert noted.note == "ok"
    assert noted.note_mentioned == 1
    assert noted.note_statutes_found == 2  # art. 429 al. 1 let. b and c
    assert noted.note_key_points_covered == 1
    assert missing.note == "missing"
    table = script.format_table([noted, missing])
    assert "the exported note beside the JSON memo" in table


def test_the_note_is_rendered_from_the_memo(
    script: ModuleType, memo: dict[str, Any], tmp_path: Path
) -> None:
    pytest.importorskip("docx")
    try:
        text = script.render_note(memo, QUESTION)
    except ImportError as error:  # the backend is not on the path
        pytest.skip(str(error))
    assert "ATF 143 IV 339" in text
    [score] = script.evaluate([CASE], _memo_dir(tmp_path, memo), note="")
    assert score.note == "ok" and score.note_mentioned >= 1


def _memo_dir(tmp_path: Path, memo: dict[str, Any]) -> Path:
    memos = tmp_path / "memos"
    memos.mkdir(exist_ok=True)
    (memos / "fixture.json").write_text(json.dumps(memo), encoding="utf-8")
    return memos


def test_legacy_prints_scorer_v1_and_the_json_holds_both(
    script: ModuleType,
    memo: dict[str, Any],
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    gold = tmp_path / "gold.json"
    gold.write_text(json.dumps([CASE]), encoding="utf-8")
    memos = _memo_dir(tmp_path, memo)
    out = tmp_path / "scores.json"

    script.main(["--gold", str(gold), "--memos", str(memos)])
    table = capsys.readouterr().out
    assert "reader ok" in table and "statutes, split:" in table
    assert "quotes ok" not in table

    script.main(
        [
            "--gold",
            str(gold),
            "--memos",
            str(memos),
            "--legacy",
            "--json",
            str(out),
        ]
    )
    table = capsys.readouterr().out
    assert "quotes ok" in table and "reader ok" not in table
    assert "statutes, split:" not in table
    data = json.loads(out.read_text(encoding="utf-8"))
    assert data["scorer"] == 2 and data["rules"]
    assert "reader ok" in data["summary"]
    assert "quotes ok" in data["legacy"]["summary"]
    assert data["legacy"]["cases"][0]["legacy"] is True


def test_the_gold_set_parses_under_both_scorers(script: ModuleType) -> None:
    cases = json.loads(script.DEFAULT_GOLD.read_text(encoding="utf-8"))
    g1 = next(case for case in cases if case["id"].startswith("G1"))
    decisions, awards = script.case_decisions(g1)
    assert len(awards) == len(g1["must_cite_awards"]) == 5
    assert len(decisions) == len(g1["must_cite_decisions"]) + 5
    legacy, _ = script.case_decisions(g1, legacy=True)
    assert len(legacy) == len(g1["must_cite_decisions"])
    ranged = [p for p in g1["key_points"] if isinstance(p, dict)]
    assert ranged and ranged[0]["range"]["low"] == 13700
    for case in cases:
        script.score_memo(case, {})
        script.score_memo(case, {}, legacy=True)
