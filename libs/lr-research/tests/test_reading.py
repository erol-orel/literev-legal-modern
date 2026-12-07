"""Tests of the reading stage: excerpts, checks and failures."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

from research_fixtures import (
    ATF_TEXT,
    GE_TEXT,
    READINGS,
    FakeCaseLaw,
    FakeLLM,
    atf_143_iv_339,
    french_corpus,
    plan_response,
    writing_response,
)

from lr_research.case_law import Search, merge_hits
from lr_research.model import Plan, PlannedIssue
from lr_research.reading import (
    LEADING_READ_CHARS,
    MAX_READ_CHARS,
    OPERATIVE_SHARE,
    build_excerpts,
    read_budget,
    read_one,
)
from lr_research.text import pinpoint_found, query_terms


def _plan() -> Plan:
    return Plan(
        language="fr",
        title="",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=[
            PlannedIssue("I1", "Tort moral"),
            PlannedIssue("I2", "Perte de gain"),
        ],
        procedure=[],
        evidence=[],
    )


def _geneva_candidate(passages: tuple[str, ...] = ()) -> Any:
    stored = next(
        d for d in french_corpus() if d.hit.citation == "ACPR/9001/2099"
    )
    hit = stored.hit
    if passages:
        hit = replace(hit, passages=passages)
    [candidate] = merge_hits(
        [Search("fr", "perte de gain prostitution", None, ("I2",), False)],
        [[hit]],
    )
    return candidate


def _reader(reply: dict[str, Any]) -> FakeLLM:
    return FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=lambda s, u: reply,
        writing=writing_response,
    )


GOOD = {
    "relevance_level": "high",
    "stance": "adverse",
    "issues": ["I2", "I9"],
    "holding": "Perte de gain rejetée faute de preuve.",
    "relevance": "Preuve des revenus (I2).",
    "quote": "« Elle n\u2019a toutefois produit aucune pièce établissant les "
    "revenus tirés de son activité de prostitution »",
    "amounts": [
        {
            "amount": "14'000",
            "currency": "fr.",
            "unit": "total",
            "days": 70,
            "basis": "art. 429 al. 1 let. c CPP",
            "context": "tort moral",
        },
        {"amount": 50, "currency": "CHF", "unit": "%", "context": "réduction"},
    ],
}


def test_read_one_verifies_quote_and_amounts() -> None:
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=_reader(GOOD),
    )
    assert decision.ok
    assert decision.quote_verified is True
    # The source's own characters replace the model's typography.
    assert decision.quote == (
        "Elle n'a toutefois produit aucune pièce établissant les revenus "
        "tirés de son activité de prostitution"
    )
    assert decision.issues == ["I2"]
    assert [(a.amount, a.currency, a.unit) for a in decision.amounts] == [
        (14000.0, "CHF", "total")
    ]
    assert decision.amounts[0].days == 70
    assert decision.amounts[0].basis == "art. 429 al. 1 let. c CPP"
    assert any("50" in w for w in decision.warnings)
    # The pinpoint is the considérant under which the quote stands.
    assert decision.pinpoint == "consid. 4"
    assert decision.source_text == GE_TEXT


def test_near_miss_quote_is_dropped() -> None:
    reply = {
        **GOOD,
        "quote": "Elle n'a jamais produit le moindre document établissant les "
        "gains tirés de son activité de prostitution",
        "amounts": [],
    }
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=_reader(reply),
    )
    # Only verbatim quotes survive: a model's paraphrase may invert the
    # holding ("a droit" for "n'a pas droit").
    assert decision.quote == "" and decision.quote_verified is False
    assert any("introuvable" in w for w in decision.warnings)


def test_invented_quote_is_dropped_and_model_pinpoints_ignored() -> None:
    reply = {
        **GOOD,
        "quote": "La Chambre accorde toujours mille francs par jour.",
        "pinpoint": "consid. 7.2",
        "amounts": [],
    }
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=_reader(reply),
    )
    assert decision.quote == "" and decision.quote_verified is False
    # Without a verified quote there is no pinpoint, whatever the model says.
    assert decision.pinpoint == ""
    assert len(decision.warnings) == 1


def test_quote_is_checked_against_passages_when_text_is_unavailable() -> None:
    passage = (
        "Elle n'a toutefois produit aucune pièce établissant les revenus "
        "tirés de son activité de prostitution, ni déclaration fiscale."
    )
    llm = _reader({**GOOD, "amounts": []})
    decision = read_one(
        _geneva_candidate((passage,)),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(
            french_corpus(), unavailable_texts=["ACPR_9001_2099"]
        ),
        llm=llm,
    )
    assert decision.ok and decision.quote_verified
    [(_, _, user)] = llm.calls
    assert passage in user
    # The pinpoint number is not in the passage: it cannot be vouched for.
    assert decision.pinpoint == ""


def test_failing_llm_gives_an_unread_record() -> None:
    def broken(system: str, user: str) -> dict[str, Any]:
        raise RuntimeError("rate limited")

    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=broken,
        writing=writing_response,
    )
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=llm,
    )
    assert decision.ok is False
    assert decision.relevance_level == "low"
    assert decision.issues == ["I2"]
    assert decision.warnings == [
        "Lecture automatique de ACPR/9001/2099 impossible : seuls ses "
        "métadonnées et son résumé sont repris."
    ]


def test_reply_without_holding_is_repaired_once() -> None:
    replies: Iterator[dict[str, Any]] = iter(
        [{"quote": "x"}, {**GOOD, "amounts": []}]
    )
    llm = FakeLLM(
        planning=lambda s, u: plan_response(),
        reading=lambda s, u: next(replies),
        writing=writing_response,
    )
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=llm,
    )
    assert decision.ok
    assert len(llm.calls) == 2
    assert '"holding" string' in llm.calls[1][2]


def test_unreadable_decision_without_any_text() -> None:
    llm = _reader(GOOD)
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(
            french_corpus(), unavailable_texts=["ACPR_9001_2099"]
        ),
        llm=llm,
    )
    assert decision.ok is False
    assert llm.calls == []


def test_build_excerpts_uses_passages_windows_and_the_ending() -> None:
    filler = "Texte sans rapport avec la question posée. " * 150
    full_text = (
        filler
        + "La réparation du tort moral pour la détention est fixée à 200 fr. "
        "par jour. "
        + filler
        + "PAR CES MOTIFS : alloue 14'000 fr. à la recourante."
    )
    candidate = _geneva_candidate(("court extrait",))
    candidate.queries = ["tort moral détention"]
    excerpts = build_excerpts(
        candidate, full_text, query_terms(candidate.queries)
    )
    labels = [label for label, _ in excerpts]

    assert labels[0] == "1" and excerpts[0][1] == "court extrait"
    assert any("200 fr. par jour" in text for _, text in excerpts)
    assert labels[-1] == "End of the decision"
    assert excerpts[-1][1].endswith("alloue 14'000 fr. à la recourante.")
    assert sum(len(text) for _, text in excerpts) <= 12500


_FILLER = "Texte sans rapport avec la question posée. "


def _structured_text(dispositif_items: int = 3) -> str:
    """A Geneva-style judgment: facts, reasoning, operative part, signature."""
    items = "".join(
        f"{n}. Condamne l'Etat de Genève à verser à A______ {n}'000 fr. "
        "à titre de réparation du tort moral (art. 429 al. 1 let. c CPP).\n\n"
        for n in range(1, dispositif_items + 1)
    )
    return (
        "JUGEMENT\n\nDU TRIBUNAL DE POLICE\n\n"
        "EN FAIT\n\nA. La prévenue exerçait la prostitution à Genève. "
        + _FILLER * 120
        + "\n\nEN DROIT\n\n1. "
        + _FILLER * 150
        + "La réparation du tort moral pour la détention est fixée à 200 fr. "
        "par jour. "
        + _FILLER
        * 150
        + "\n\nPAR CES MOTIFS,\nLE TRIBUNAL DE POLICE\n\n"
        "statuant contradictoirement :\n\n"
        + items
        + "La Greffière\n\nCarole DUPONT\n\nLa Présidente\n\n"
        "Annexe : liste des pièces. " + _FILLER * 40
    )


def test_build_excerpts_reads_the_operative_part_first() -> None:
    full_text = _structured_text()
    candidate = _geneva_candidate(("court extrait",))
    candidate.queries = ["tort moral détention"]
    excerpts = build_excerpts(
        candidate, full_text, query_terms(candidate.queries)
    )
    labels = [label for label, _ in excerpts]

    assert labels[0] == "Operative part"
    operative = excerpts[0][1]
    assert operative.startswith("PAR CES MOTIFS,")
    assert operative.endswith("(art. 429 al. 1 let. c CPP).")
    assert labels[1] == "2" and excerpts[1][1] == "court extrait"
    reasoning = [text for label, text in excerpts if label == "Reasoning"]
    assert any("200 fr. par jour" in text for text in reasoning)
    assert labels[-1] == "Facts (beginning)"
    assert excerpts[-1][1].startswith("EN FAIT")
    assert len(excerpts[-1][1]) <= 1500
    assert not any(
        "Annexe" in text or "Greffière" in text for _, text in excerpts
    )
    assert sum(len(text) for _, text in excerpts) <= MAX_READ_CHARS + 200


def test_long_operative_part_is_capped_and_passages_not_repeated() -> None:
    full_text = _structured_text(dispositif_items=40)
    item = (
        "2. Condamne l'Etat de Genève à verser à A______ 2'000 fr. à titre de "
        "réparation du tort moral (art. 429 al. 1 let. c CPP)."
    )
    candidate = _geneva_candidate((item, "court extrait"))
    excerpts = build_excerpts(candidate, full_text, ["tort", "moral"])

    operative = [text for label, text in excerpts if label == "Operative part"]
    assert operative[0].startswith("PAR CES MOTIFS,")
    assert 4000 <= sum(map(len, operative)) <= OPERATIVE_SHARE * MAX_READ_CHARS
    assert [text for label, text in excerpts if label.isdigit()] == [
        "court extrait"
    ]
    assert sum(len(text) for _, text in excerpts) <= MAX_READ_CHARS + 200


def test_long_operative_part_reads_the_lines_matching_the_query() -> None:
    items = "".join(
        f"{n}. Ordonne la confiscation et la destruction de l'objet n° {n}.\n\n"
        for n in range(1, 120)
    )
    full_text = _structured_text().replace(
        "1. Condamne l'Etat", items + "120. Condamne l'Etat", 1
    )
    candidate = _geneva_candidate(("court extrait",))
    excerpts = build_excerpts(candidate, full_text, ["tort", "moral"])

    operative = [text for label, text in excerpts if label == "Operative part"]
    assert len(operative) >= 2 and operative[0].startswith("PAR CES MOTIFS,")
    assert "objet n° 119" not in operative[0]
    assert any(
        "120. Condamne l'Etat de Genève à verser" in text for text in operative
    )
    assert sum(map(len, operative)) <= OPERATIVE_SHARE * MAX_READ_CHARS + 200


def test_decision_without_operative_heading_keeps_its_ending() -> None:
    full_text = (
        "Sachverhalt:\n\nA. Der Beschwerdeführer wurde verhaftet. "
        + "Ein Satz ohne Bezug zur Frage. " * 120
        + "\n\nErwägungen:\n\n1. "
        + "Ein Satz ohne Bezug zur Frage. " * 200
        + "Die Genugtuung für die Haft beträgt 200 Franken pro Tag. "
        + "Ein Satz ohne Bezug zur Frage. " * 200
        + "Die Beschwerde wird abgewiesen. Die Kosten von 2'000 Franken "
        "trägt der Beschwerdeführer."
    )
    candidate = _geneva_candidate(("kurzer Auszug",))
    excerpts = build_excerpts(candidate, full_text, ["genugtuung", "haft"])
    labels = [label for label, _ in excerpts]

    assert "Operative part" not in labels
    assert any(label == "Reasoning" for label in labels)
    assert excerpts[labels.index("End of the decision")][1].endswith(
        "Die Kosten von 2'000 Franken trägt der Beschwerdeführer."
    )
    assert labels[-1] == "Facts (beginning)"
    assert sum(len(text) for _, text in excerpts) <= MAX_READ_CHARS + 200


def test_structured_decision_that_fits_is_read_in_full() -> None:
    full_text = _structured_text()[:3000] + "\n\nPAR CES MOTIFS,\n\nRejette."
    candidate = _geneva_candidate(("court extrait",))
    assert build_excerpts(candidate, full_text, ["tort"]) == [
        ("Full text", full_text.strip())
    ]


def test_one_word_slip_is_replaced_by_the_source_wording() -> None:
    reply = {
        **GOOD,
        "quote": "Elle n'a toutefois produit aucun document établissant les "
        "revenus tirés de son activité de prostitution",
        "amounts": [],
    }
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=_reader(reply),
    )
    assert decision.quote_verified is True
    assert "aucune pièce établissant" in decision.quote


def test_short_decision_is_read_in_full() -> None:
    candidate = _geneva_candidate()
    excerpts = build_excerpts(candidate, GE_TEXT, ["prostitution"])
    assert excerpts == [("Full text", GE_TEXT.strip())]


def test_pinpoint_found() -> None:
    text = "3.1 Selon la jurisprudence ... 13.2 autre ... § 45"
    assert pinpoint_found("consid. 3.1", text)
    assert not pinpoint_found("consid. 3.2", text)
    assert pinpoint_found("§ 45", text)
    assert pinpoint_found("dispositif", text)


def _atf_candidate() -> Any:
    [candidate] = merge_hits(
        [Search("fr", "429 CPP tort moral", None, ("I1",), False)],
        [[atf_143_iv_339().hit]],
    )
    return candidate


def test_pinpoints_come_from_the_quotes_position() -> None:
    decision = read_one(
        _atf_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=_reader(READINGS["ATF 143 IV 339"]),
    )
    assert decision.quote_verified and decision.pinpoint == "consid. 3.1"
    assert [(p.pinpoint, p.quote[:22]) for p in decision.points] == [
        ("consid. 3.1", "Le taux journalier n'e"),
        ("consid. 3.1", "lorsque la durée de dé"),
        ("consid. 3.2", "une appréhension, suiv"),
    ]
    # Cited decisions are kept as the decision itself writes them.
    assert decision.cited == ["6B_909/2015", "ATF 113 Ib 155 consid. 3b"]
    [amount] = decision.amounts
    assert (amount.amount, amount.unit, amount.days, amount.basis) == (
        200,
        "per_day",
        None,
        "art. 429 al. 1 let. c CPP",
    )


def test_points_cited_days_and_basis_are_checked() -> None:
    reply = READINGS["ACPR/9001/2099"]
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=_reader(reply),
    )
    # The invented rule of practice is dropped with a warning.
    assert [p.pinpoint for p in decision.points] == ["consid. 4"]
    assert any("Règle de pratique" in w for w in decision.warnings)
    # ATF 146 IV 231 is not cited by the decision.
    assert decision.cited == ["ATF 143 IV 339 consid. 3.1"]
    [total] = decision.amounts
    assert (total.amount, total.days) == (14000, 70)

    wrong = {
        **reply,
        "points": [],
        "amounts": [
            {
                "amount": 14000,
                "currency": "CHF",
                "unit": "total",
                "days": 135,
                "basis": "art. 431 al. 2 CPP",
                "context": "tort moral",
            }
        ],
    }
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(french_corpus()),
        llm=_reader(wrong),
    )
    # A day count or basis the decision does not state is not kept.
    [amount] = decision.amounts
    assert amount.days is None and amount.basis == ""


def test_leading_decisions_get_a_longer_reading_budget() -> None:
    atf = _atf_candidate()
    geneva = _geneva_candidate()
    assert atf.leading and not geneva.leading
    assert read_budget(atf) == LEADING_READ_CHARS == 2 * MAX_READ_CHARS
    assert read_budget(geneva) == MAX_READ_CHARS
    excerpts = build_excerpts(atf, ATF_TEXT, ["tort"])
    assert excerpts == [("Full text", ATF_TEXT.strip())]
