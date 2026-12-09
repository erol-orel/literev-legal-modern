"""Defects of the G1 memo (research 31): a marker group corrected into a
duplicate, a cut marker, a procedural act crowded out by the cap."""

from __future__ import annotations

from test_verifying import ATF, ECHR, GENEVA, _memo, _record, _verify

from lr_research.llm import as_text


def test_a_marker_group_naming_the_right_source_is_kept() -> None:
    # « art. 396 et 429 CPP [L3] [L1] »: L1 is art. 429's source; turning
    # L3 into L1 left « [L1] [L1] » and lost art. 396's source.
    memo = _memo(
        case_law=[_record(ATF), _record(GENEVA), _record(ECHR)],
        short_answer=(
            "Le recours de l'art. 396 al. 1 CPP et la prétention de l'art. "
            "429 al. 1 CPP [L3] [L1] sont soumis à des délais."
        ),
    )
    verification = _verify(memo)
    assert "[L3] [L1]" in memo["short_answer"]
    assert "[L1] [L1]" not in memo["short_answer"]
    assert not any("non à" in warning for warning in verification["warnings"])


def test_a_wrong_marker_alone_is_still_corrected() -> None:
    memo = _memo(
        case_law=[_record(ATF), _record(GENEVA), _record(ECHR)],
        short_answer="L'art. 430 al. 1 let. a CPP [L1] permet une réduction.",
    )
    verification = _verify(memo)
    assert memo["short_answer"] == (
        "L'art. 430 al. 1 let. a CPP [L2] permet une réduction."
    )
    assert "[L2], non à [L1]" in " ".join(verification["warnings"])


def test_a_group_without_the_right_source_corrects_its_first_marker() -> None:
    memo = _memo(
        case_law=[_record(ATF), _record(GENEVA), _record(ECHR)],
        short_answer="L'art. 430 al. 1 let. a CPP [L1] [L3] le permet.",
    )
    _verify(memo)
    assert "[L2] [L3]" in memo["short_answer"]


def test_a_text_cut_through_a_marker_loses_the_half_marker() -> None:
    text = "L'intérêt moratoire suppose la demeure [L12] et court dès [L6]."
    cut = as_text(text, text.index("[L6]") + 3)
    assert cut == "L'intérêt moratoire suppose la demeure [L12] et court dès"
    # A cut through a link drops it as well.
    linked = "Voir [S3](https://example.org/arret/123) pour le taux."
    assert as_text(linked, 25) == "Voir"
    # A text that fits is untouched, brackets included.
    assert as_text("Taux [voir note", 100) == "Taux [voir note"


def test_a_time_limit_told_of_a_decision_needs_no_statute() -> None:
    # G1 warned « Délai sans base légale citée » on a decision's facts.
    told = (
        "Représentée par un avocat, elle a déposé sa note d'honoraires cinq "
        "jours après l'échéance du délai prolongé."
    )
    memo = _memo(
        case_law=[
            {**_record(ATF), "facts": told},
            _record(GENEVA),
            _record(ECHR),
        ],
        procedure=[
            {
                "step": "Recours",
                "details": "",
                "deadline": "Dans les dix jours.",
                "citations": [],
            }
        ],
    )
    verification = _verify(memo)
    warnings = " ".join(verification["warnings"])
    assert "note d'honoraires" not in warnings
    # The client's own time limit without its statute is still flagged.
    assert "Recours" in warnings
