"""The memo v2 content rules and the verifier fixes found on real memos.

Each test states the defect of a real memo (docs/legal-research.md, "Memo
v2 fields" and "Content rules") it guards against. Fixtures are trimmed and
anonymised: no test calls a model.
"""

from __future__ import annotations

from typing import Any

import pytest

from research_fixtures import ALL_ARTICLES, FakeStatutes

from lr_contracts.research import CaseLawHit
from lr_research.content_rules import (
    CalculationSources,
    check_calculation,
    complete_triggers,
    date_day_spans,
    month_fractions,
    one_stance,
    scrub_issue_ids,
    settle_confidence,
)
from lr_research.memo import engine_gaps, mark_cited_in_body, merged
from lr_research.model import (
    Amount,
    Candidate,
    Plan,
    PlannedBasis,
    PlannedIssue,
    ReadDecision,
    RegimeChange,
)
from lr_research.planning import canton_in, fold_issue
from lr_research.procedure import add_procedural_bases
from lr_research.quantum import build_comparables, rate_groups
from lr_research.reading import (
    amount_kind,
    former_law_note,
    validate_reading,
    written_amount,
)
from lr_research.statutes import resolve_statutes
from lr_research.text import (
    day_values,
    heading_before,
    money_values,
    pinpoint_found,
)
from lr_research.verifying import _Log, remove_case_law_sentences

# Figures and pinpoints -----------------------------------------------------


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("165'996 fr. 10", 165996.10),
        ("12'021 fr.40", 12021.40),
        ("Fr. 5'000.\N{EN DASH}", 5000.0),
        ("CHF 5'000.-", 5000.0),
        ("5000 francs", 5000.0),
        ("5 000 fr.", 5000.0),
    ],
)
def test_swiss_money_formats_are_read(text: str, value: float) -> None:
    # G1/G2: « CHF 165'996.1 » was deleted although the decision reads
    # « 165'996 fr. 10 ».
    assert value in money_values(text)


def test_centimes_are_not_days() -> None:
    assert 30.0 in day_values("11'183 fr. 90 et 30 jours")
    assert money_values("11'183 fr. 30 jours") == {11183.0}


@pytest.mark.parametrize(
    "text",
    ["zwei bis drei Tage", "deux à trois jours", "2\N{EN DASH}3 jours"],
)
def test_day_ranges_match_across_languages(text: str) -> None:
    assert day_values(text) == {2.0, 3.0}


def test_day_ranges_with_or() -> None:
    assert day_values("deux ou trois jours") == {2.0, 3.0}


OLD_DECISION = (
    "1.- Faits.\n\n2.- a) Le principe.\n\nb) En l'espèce, le travailleur a "
    "droit au salaire.\n\n3.- Rejet."
)


def test_old_letter_pinpoints_are_found() -> None:
    # G2: « E. 2b » of ATF 123 III 86 was removed although sub-heading b)
    # exists under 2.
    assert pinpoint_found("E. 2b", OLD_DECISION)
    assert pinpoint_found("consid. 2b", OLD_DECISION)
    assert not pinpoint_found("consid. 3c", OLD_DECISION)


def test_a_bare_number_opening_a_line_is_not_a_considerant() -> None:
    # G2: « consid. 70 » of a 2001 judgment was a line number.
    text = "1.\nFaits.\n2.\nDroit.\n70 Le travailleur a droit au salaire.\n"
    assert (
        heading_before(text, text.index("Le travailleur"), paragraphs=False)
        == "2"
    )


def test_a_high_number_needs_the_heading_before_it() -> None:
    # « consid. 45 » out of a numbered list inside considérant 2.
    listed = "1.\nFaits.\n2.\nDroit.\n45. Le montant est dû.\n"
    assert (
        heading_before(listed, listed.index("Le montant"), paragraphs=False)
        == "2"
    )
    numbered = "\n".join(f"{n}.\nTexte {n}." for n in range(1, 13)) + "\nFin."
    assert (
        heading_before(numbered, numbered.index("Fin"), paragraphs=False)
        == "12"
    )


# Reading ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("kind", "context", "expected"),
    [
        ("awarded", "dépens de première instance", "costs"),
        ("awarded", "montant du jour-amende fixé à 30 fr.", "other"),
        ("awarded", "Tagessatz von CHF 30", "other"),
        ("awarded", "restitution de EUR 4'000 saisis", "other"),
        ("", "montant réclamé par le recourant", "claimed"),
        ("awarded", "tort moral pour 70 jours de détention", "awarded"),
    ],
)
def test_amount_kinds(kind: str, context: str, expected: str) -> None:
    # G1: daily-fine rates and restitutions were listed as comparables.
    assert amount_kind(kind, context) == expected


def test_a_split_grouped_number_is_made_whole() -> None:
    assert written_amount(795.0, {69795.0, 200.0}) == 69795.0
    assert written_amount(200.0, {69795.0, 200.0}) == 200.0
    assert written_amount(7777.0, {69795.0}) is None


def test_the_reader_states_comparability_facts() -> None:
    data = validate_reading(
        {
            "holding": "Réduction du tort moral.",
            "facts": "Prévenue acquittée après 70 jours de détention.",
            "former_law": {"provision": "art. 429 CPP", "since": "2024"},
        },
        ["I1"],
    )
    assert data["facts"] == "Prévenue acquittée après 70 jours de détention."
    assert data["former_law"] == {
        "provision": "art. 429 CPP",
        "since": "2024-01-01",
    }
    assert (
        validate_reading({"holding": "x", "former_law": True}, [])[
            "former_law"
        ]
        is None
    )


CHANGE = RegimeChange("CPP", "2024-01-01", ("art. 429",))


def test_former_law_names_the_provision_and_the_date() -> None:
    # G1/G2: blanket « ancien droit » flags named no provision.
    note = former_law_note(
        {"provision": "art. 429 al. 1 let. a CPP", "since": ""},
        [CHANGE],
        "2016-05-03",
        "fr",
    )
    assert note == "art. 429 al. 1 let. a CPP, modifié le 1.1.2024"


@pytest.mark.parametrize(
    ("former", "date"),
    [
        # Moral damages (art. 431) did not change in 2024.
        ({"provision": "art. 431 al. 2 CPP", "since": "2024-01-01"}, "2016"),
        # Decided under the current version.
        ({"provision": "art. 429 CPP", "since": "2024-01-01"}, "2025-02-01"),
        (None, "2016-05-03"),
    ],
)
def test_no_former_law_flag_without_a_changed_provision(
    former: dict[str, str] | None, date: str
) -> None:
    assert former_law_note(former, [CHANGE], date, "fr") == ""


# The calculation --------------------------------------------------------------------

G1_QUESTION = (
    "Éventuelle indemnisation d'une personne qui a fait 4,5 mois de "
    "détention préventive à Genève : sur quelles bases, pour quels montants ?"
)
G2_QUESTION = (
    "Unser Mandant (Lagerist, 8 Dienstjahre, Monatslohn CHF 5'600) wurde am "
    "3. März fristlos entlassen, weil er am 12. Februar Arbeitszeiten falsch "
    "erfasst haben soll. Welche Ansprüche hat er?"
)


def _component(
    quantity: float,
    rate: float,
    *,
    unit: str = "day",
    high: float | None = None,
    rate_ids: list[str] | None = None,
    ids: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "label": "",
        "basis": "",
        "quantity": quantity,
        "quantity_high": high,
        "unit": unit,
        "rate": {
            "amount": rate,
            "currency": "CHF",
            "unit": "per_month" if unit == "month" else "per_day",
            "citations": rate_ids or [],
        },
        "low_rate": None,
        "low": None,
        "high": None,
        "citations": ids or [],
    }


def _calc_memo(
    components: list[dict[str, Any]], short_answer: str = ""
) -> dict[str, Any]:
    return {
        "short_answer": short_answer,
        "amounts": {
            "calculation": {
                "text": "",
                "components": components,
                "low": None,
                "high": None,
                "currency": "CHF",
                "interest": "",
                "citations": [],
            }
        },
    }


def test_g1_detention_is_computed_from_the_question() -> None:
    # G1: « 4,5 mois » is about 137 days; 200 fr. per day is in the
    # verified extract of the decision cited: about CHF 27'400.
    memo = _calc_memo([_component(137, 200, rate_ids=["S3"])])
    warnings: list[str] = []
    determined = check_calculation(
        memo,
        CalculationSources(
            {"S3": ["CHF 200 par jour pour les six premiers mois"]},
            G1_QUESTION,
        ),
        lambda key, **values: warnings.append(key),
        "fr",
    )
    calculation = memo["amounts"]["calculation"]
    assert calculation["determined"] is True
    assert (calculation["low"], calculation["high"]) == (27400, 27400)
    assert 27400.0 in determined
    assert warnings == []


def test_g2_wages_and_indemnity_in_months() -> None:
    # G2: the rest of March and two months of notice (art. 335c OR), and
    # an indemnity of two to three monthly wages (art. 337c al. 3 OR).
    rest = 2 + 28 / 31
    memo = _calc_memo(
        [
            _component(rest, 5600, unit="month", ids=["L1"]),
            _component(2, 5600, unit="month", high=3, ids=["S1"]),
        ]
    )
    check_calculation(
        memo,
        CalculationSources(
            {
                "L1": [
                    "Kündigungsfrist von zwei Monaten im zweiten bis "
                    "neunten Dienstjahr"
                ],
                "S1": ["Die Entschädigung beträgt zwei bis drei Monatslöhne"],
            },
            G2_QUESTION,
        ),
        lambda key, **values: None,
        "de",
    )
    calculation = memo["amounts"]["calculation"]
    assert calculation["determined"] is True
    wages, indemnity = calculation["components"]
    assert wages["low"] == pytest.approx(16258, abs=1)
    assert (indemnity["low"], indemnity["high"]) == (11200, 16800)
    assert calculation["low"] == pytest.approx(27458, abs=1)


def test_an_unsourced_rate_leaves_the_figure_undetermined() -> None:
    memo = _calc_memo(
        [_component(137, 250, rate_ids=["S3"])],
        short_answer="Droit à réparation [L1]. Comptez CHF 34'250 [S3].",
    )
    memo["amounts"]["calculation"]["high"] = 34250
    warnings: list[str] = []
    determined = check_calculation(
        memo,
        CalculationSources({"S3": ["200 fr. par jour"]}, G1_QUESTION),
        lambda key, **values: warnings.append(key),
        "fr",
    )
    calculation = memo["amounts"]["calculation"]
    assert determined == set()
    assert calculation["determined"] is False
    assert calculation["low"] is calculation["high"] is None
    assert "taux retenu" in calculation["reason"]
    # The short answer never states a figure the engine could not check.
    assert "34'250" not in memo["short_answer"]
    assert memo["short_answer"].startswith("Droit à réparation [L1].")
    assert "Montant non déterminé" in memo["short_answer"]
    assert warnings == ["warn.calculation_undetermined"]


def test_dates_of_the_question_give_days_and_parts_of_a_month() -> None:
    assert date_day_spans(G2_QUESTION) == {19.0, 20.0}
    assert month_fractions("am 3. März") == {
        round(28 / 31, 4),
        round(29 / 31, 4),
    }


# Stance, triggers, confidence, ids ------------------------------------------------


def test_one_stance_per_decision() -> None:
    memo = {
        "case_law": [{"id": "S1", "stance": "adverse", "citation": "ATF 1"}],
        "arguments": {
            "for": [{"text": "Pour le client [S1].", "citations": ["S1"]}],
            "against": [{"text": "Contre [S1].", "citations": ["S1"]}],
        },
    }
    warned: list[dict[str, Any]] = []
    one_stance(memo, lambda key, **values: warned.append(values))
    assert memo["arguments"]["for"] == []
    assert memo["arguments"]["against"][0]["citations"] == ["S1"]
    assert warned == [{"decision": "ATF 1"}]


def test_a_deadline_without_its_trigger_says_so() -> None:
    memo = {
        "next_steps": [
            {"action": "Recours", "deadline": "10 jours", "trigger": ""},
            {"action": "Pièces", "deadline": "", "trigger": ""},
        ],
        "procedure": [{"step": "Ancien format", "deadline": "30 jours"}],
    }
    complete_triggers(memo, "fr")
    assert memo["next_steps"][0]["trigger"] == "point de départ à confirmer"
    assert memo["next_steps"][1]["trigger"] == ""
    assert "trigger" not in memo["procedure"][0]


def test_confidence_follows_what_was_found() -> None:
    memo = {
        "assessment": {"confidence": {"level": "high", "reason": "Clair."}},
        "case_law": [{"level": "federal", "canton": "CH"}],
    }
    settle_confidence(memo, "GE", "fr")
    confidence = memo["assessment"]["confidence"]
    assert confidence["level"] == "medium"
    assert "Genève" in confidence["reason"]
    memo["case_law"] = []
    settle_confidence(memo, "", "fr")
    assert confidence["level"] == "low"


def test_issue_ids_become_the_issue_question() -> None:
    texts = ["Voir I2 ci-dessous.", "Le montant (I1, I3) est dû."]

    def field(index: int) -> tuple[Any, Any]:
        def put(value: str) -> None:
            texts[index] = value

        return (lambda: texts[index]), put

    scrub_issue_ids(
        [field(0), field(1)], {"I2": "Montant du tort moral ?"}, "fr"
    )
    assert texts == [
        "Voir « Montant du tort moral » ci-dessous.",
        "Le montant est dû.",
    ]


# Case law removed only where it is claimed ----------------------------------------


def test_statute_backed_procedure_is_kept_without_decisions() -> None:
    # G1: procedural sentences backed by the CPP were deleted « faute de
    # décision » because they name the Chambre pénale de recours.
    log = _Log("fr")
    text = (
        "Le recours à la Chambre pénale de recours est ouvert dans les "
        "10 jours (art. 396 al. 1 CPP). La jurisprudence du Tribunal "
        "fédéral alloue 200 fr. par jour."
    )
    kept = remove_case_law_sentences(text, log)
    assert kept.startswith("Le recours à la Chambre pénale de recours")
    assert "jurisprudence" not in kept
    assert (
        remove_case_law_sentences(
            "Le Tribunal cantonal statue sur le recours.",
            log,
            statute_backed=True,
        )
        == "Le Tribunal cantonal statue sur le recours."
    )


# Procedure provisions -------------------------------------------------------------


def _plan(language: str, *bases: str, procedure: str = "") -> Plan:
    issues = [
        PlannedIssue("I1", "Droit", [PlannedBasis(b, "") for b in bases])
    ]
    if procedure:
        issues.append(PlannedIssue("I2", procedure))
    return Plan(
        language=language,
        title="",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=issues,
        procedure=[],
        evidence=[],
    )


def test_criminal_compensation_gets_its_procedure() -> None:
    plan = _plan(
        "fr", "art. 429 al. 1 let. c CPP", procedure="Procédure et délais"
    )
    added = add_procedural_bases(plan)
    assert added == [
        "art. 318 CPP",
        "art. 396 CPP",
        "art. 399 CPP",
        "art. 430 CPP",
        "art. 431 CPP",
        "art. 100 LTF",
    ]
    assert [b.reference for b in plan.issues[1].bases] == added
    assert all(b.added for b in plan.issues[1].bases)


def test_employment_claims_get_their_procedure_in_german() -> None:
    plan = _plan("de", "Art. 337c Abs. 3 OR")
    added = add_procedural_bases(plan)
    assert "Art. 336b OR" in added and "Art. 243 ZPO" in added
    assert "Art. 74 BGG" in added
    assert plan.issues[0].bases[-1].reference == "Art. 74 BGG"
    # The reason becomes the article's relevance: in the memo language.
    assert plan.issues[0].bases[-1].why.startswith("Verfahren, Kosten")


def test_unrelated_plans_get_nothing() -> None:
    assert add_procedural_bases(_plan("fr", "art. 271 CO")) == []


def test_an_added_provision_the_index_lacks_is_skipped_silently() -> None:
    plan = _plan("fr", "art. 429 al. 1 let. c CPP")
    add_procedural_bases(plan)
    result = resolve_statutes(
        plan,
        FakeStatutes(ALL_ARTICLES),
        languages=["fr"],
        on_step=lambda done, total: None,
    )
    assert not any("318" in warning for warning in result.warnings)


# Memo assembly -------------------------------------------------------------------


def test_gaps_name_questions_and_forum_never_keys() -> None:
    plan = _plan("fr", "art. 429 CPP")
    plan.forum_canton = "GE"

    class Trace:
        sources_without_results = ["ge_tp", "zh_og"]

    gaps = engine_gaps(
        plan, {"I1": "none"}, Trace(), written=["Tarif cantonal ?"]
    )
    assert gaps == [
        "Aucune décision des tribunaux du for (Genève) n'a été analysée : "
        "leur pratique reste à vérifier.",
        "Aucune décision pertinente trouvée sur cette question : Droit.",
    ]
    assert not any("ge_tp" in gap or "I1" in gap for gap in gaps)


def test_client_questions_merge_into_missing_facts() -> None:
    assert merged(
        ["Revenus effectifs ?"], ["revenus effectifs", "Domicile ?"]
    ) == ["Revenus effectifs ?", "Domicile ?"]


def test_cited_in_body_ignores_the_comparables() -> None:
    memo = {
        "short_answer": "Réparation [S1].",
        "amounts": {"comparables": [{"source_id": "S2"}], "summary": ""},
        "case_law": [{"id": "S1"}, {"id": "S2"}],
        "gaps": ["[S2]"],
    }
    mark_cited_in_body(memo)
    assert [d["cited_in_body"] for d in memo["case_law"]] == [True, False]


# Planning and comparables ---------------------------------------------------------


def test_folding_keeps_the_searches_of_an_issue_beyond_the_cap() -> None:
    kept = PlannedIssue("I4", "Procédure", queries={"fr": ["recours"]})
    extra = PlannedIssue(
        "I5",
        "Délais",
        bases=[PlannedBasis("art. 396 CPP", "")],
        queries={"fr": ["délai recours"]},
    )
    fold_issue(kept, extra)
    assert kept.queries["fr"] == ["recours", "délai recours"]
    assert [b.reference for b in kept.bases] == ["art. 396 CPP"]


def test_the_question_names_its_forum() -> None:
    assert canton_in(G1_QUESTION) == "GE"
    assert canton_in("Zürcher Arbeitsgericht") == "ZH"
    assert canton_in("Genève ou Lausanne ?") == ""


def _decision(source_id: str, canton: str, *amounts: Amount) -> ReadDecision:
    hit = CaseLawHit(
        source="x",
        record_key=source_id,
        title="",
        court="Cour",
        level="cantonal",
        canton=canton,
        language="fr",
        decision_date="2024-01-01",
        citation=source_id,
        summary="",
        score=1.0,
        url="",
    )
    return ReadDecision(
        candidate=Candidate(hit=hit, order=0),
        ok=True,
        holding="",
        relevance="",
        relevance_level="high",
        stance="neutral",
        pinpoint="",
        quote="",
        quote_verified=False,
        amounts=list(amounts),
        issues=[],
        source_text="",
        id=source_id,
    )


def test_comparables_put_forum_awards_first_and_skip_other_sums() -> None:
    basis = "art. 429 al. 1 let. c CPP"
    rows = build_comparables(
        [
            _decision(
                "S1", "VD", Amount(100, "CHF", "per_day", "", basis=basis)
            ),
            _decision(
                "S2",
                "GE",
                Amount(200, "CHF", "per_day", "", basis=basis),
                Amount(30, "CHF", "per_day", "jour-amende", kind="other"),
            ),
        ],
        "GE",
    )
    assert [(r["source_id"], r["kind"]) for r in rows] == [
        ("S2", "awarded"),
        ("S1", "awarded"),
        ("S2", "other"),
    ]
    [group] = rate_groups(rows)
    assert group.rates == (200.0, 100.0)
