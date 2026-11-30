"""Tests of the deterministic memo checks."""

from __future__ import annotations

from typing import Any

from lr_research.verifying import (
    VerificationInput,
    clean_citations,
    clean_markers,
    unsourced_numbers,
    unsourced_quotations,
    unsupported_statements,
    verify_memo,
)


def _memo(**overrides: Any) -> dict[str, Any]:
    memo: dict[str, Any] = {
        "title": "Titre",
        "short_answer": "",
        "facts": {"summary": "", "assumptions": [], "missing_facts": []},
        "issues": [],
        "amounts": {"summary": "", "items": []},
        "arguments": {"for": [], "against": []},
        "procedure": [],
        "court_preparation": {
            "checklist": [],
            "evidence": [],
            "client_questions": [],
            "pleading_outline": [],
        },
        "risks": [],
        "follow_up_questions": [],
        "case_law": [],
    }
    memo.update(overrides)
    return memo


def _issue(
    analysis: str, citations: list[str], confidence: str = "high"
) -> dict[str, Any]:
    return {
        "id": "I1",
        "question": "Q",
        "analysis": analysis,
        "conclusion": "",
        "confidence": confidence,
        "citations": citations,
    }


def test_clean_markers_drops_unknown_ids_and_splits_lists() -> None:
    dropped: list[str] = []
    text, cited = clean_markers(
        "Le droit existe [L1, S9]. Montant établi [S9]. Voir [s2; L1] et "
        "[S7 et S2].\nFin [S9]",
        {"L1", "S2"},
        dropped,
    )
    assert text == (
        "Le droit existe [L1]. Montant établi. Voir [S2] [L1] et [S2].\nFin"
    )
    assert cited == ["L1", "S9", "S2", "S7"]
    assert dropped == ["S9", "S7"]


def test_clean_markers_leaves_other_brackets_alone() -> None:
    text, cited = clean_markers(
        "« un montant […] approprié » [voir note]", {"L1"}, []
    )
    assert text == "« un montant […] approprié » [voir note]"
    assert cited == []


def test_clean_citations_counts_per_unit_and_fills_lists() -> None:
    memo = _memo(
        short_answer="Droit à réparation [L1] [S1] [S3].",
        issues=[_issue("Analyse [S1].", ["L1", "S5", "ATF 143 IV 339"])],
        arguments={
            "for": [{"text": "Taux de référence [S1].", "citations": []}],
            "against": [],
        },
        risks=["Réduction [S2]"],
    )
    tally = clean_citations(memo, {"L1", "S1", "S2"})

    # short answer 3 ids (2 ok), issue {S1, L1, S5} (2 ok), argument 1, risk 1.
    assert (tally.total, tally.verified) == (8, 6)
    assert tally.dropped == ["S3", "S5"]
    assert memo["issues"][0]["citations"] == ["S1", "L1"]
    assert memo["arguments"]["for"][0]["citations"] == ["S1"]
    assert memo["short_answer"] == "Droit à réparation [L1] [S1]."


def test_unsupported_statements() -> None:
    memo = _memo(
        short_answer=(
            "La cliente a droit à une réparation du tort moral [L1]. Le "
            "montant dépend fortement de la durée de la détention subie. "
            "Deux hypothèses :\n- Acquittement complet de la cliente [S1]\n"
            "- Classement partiel de la procédure pénale en cours\nCourt."
        ),
        issues=[
            _issue(
                "Aucune décision pertinente n'a été trouvée dans les sources "
                "consultées pour cette question.\n\nLe juge statue d'office "
                "sur les prétentions du prévenu acquitté.",
                [],
            )
        ],
        arguments={
            "for": [{"text": "Argument sourcé.", "citations": ["S1"]}],
            "against": [
                {"text": "L'État invoquera la faute.", "citations": []}
            ],
        },
    )
    assert unsupported_statements(
        memo,
        [
            "Aucune décision pertinente n'a été trouvée dans les sources "
            "consultées pour cette question."
        ],
    ) == [
        "Le montant dépend fortement de la durée de la détention subie.",
        "Classement partiel de la procédure pénale en cours",
        "Le juge statue d'office sur les prétentions du prévenu acquitté.",
        "L'État invoquera la faute.",
    ]


def test_unsourced_numbers() -> None:
    memo = _memo(
        short_answer=(
            "Le taux est de 200 fr. par jour [S1]. Pour 135 jours, "
            "l'estimation est de 135 \u00d7 CHF 200 = CHF 27'000 [S1]. Certains "
            "tribunaux allouent CHF 350 par jour. Délai de 30 jours. Un "
            "montant de EUR 5'000 a été alloué. Soit 90 jours de détention."
        ),
        amounts={
            "summary": "",
            "items": [
                {"label": "Total", "value": "Fr. 14'000.--", "citations": []}
            ],
        },
    )
    # 4.5 (months, from the question) grounds "135 jours"; 3 grounds "90".
    corpus = {200.0, 14000.0, 3.0, 4.5}
    assert unsourced_numbers(memo, corpus) == ["CHF 350", "EUR 5'000"]


def test_unsourced_quotations() -> None:
    sources = {
        "S1": "En règle générale, un montant de 200 fr. par jour en cas de "
        "détention injustifiée de courte durée constitue une indemnité "
        "appropriée.",
        "L1": "Le prévenu acquitté a droit à une réparation du tort moral.",
    }
    memo = _memo(
        short_answer=(
            "Le Tribunal fédéral retient « un montant de 200 fr. par jour en "
            "cas de détention injustifiée de courte durée » [S1].\n\n"
            "Il ajoute « que la jurisprudence accorde systématiquement mille "
            "francs par jour » [S1].\n\nSans renvoi : « Le prévenu acquitté "
            "a droit à une réparation du tort moral »."
        )
    )
    assert unsourced_quotations(memo, sources) == [
        "que la jurisprudence accorde systématiquement mille francs par jour"
    ]


def test_verify_memo_enforces_no_decision_statements_and_caps_confidence() -> (
    None
):
    memo = _memo(
        short_answer="Réponse fondée sur la loi [L1].",
        issues=[
            _issue("Le droit découle de la loi [L1].", ["L1"]),
            {**_issue("Analyse sans source.", [], "high"), "id": "I2"},
        ],
        procedure=[
            {
                "step": "Recours",
                "details": "",
                "deadline": "10 jours",
                "citations": [],
            }
        ],
    )
    verify_memo(
        memo,
        VerificationInput(
            language="fr",
            known_ids={"L1"},
            issue_decisions={"I1": [], "I2": []},
            source_texts={"L1": "dans le délai de dix jours"},
            number_corpus={10.0},
            has_statutes=True,
            warnings=["avertissement antérieur"],
        ),
    )
    statement = (
        "Aucune décision pertinente n'a été trouvée dans les sources "
        "consultées pour cette question."
    )
    first, second = memo["issues"]
    assert first["analysis"].startswith(statement)
    assert first["confidence"] == "medium"
    assert second["analysis"].startswith(statement)
    assert second["confidence"] == "low"
    assert memo["short_answer"].startswith("Aucune décision pertinente")
    verification = memo["verification"]
    assert verification["warnings"][0] == "avertissement antérieur"
    assert any("Recours" in w for w in verification["warnings"])
    assert (
        verification["citations_total"] == verification["citations_verified"]
    )
    assert "Analyse sans source." not in verification["unsupported_statements"]
