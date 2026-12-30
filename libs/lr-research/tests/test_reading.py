"""Tests of the reading stage: excerpts, checks and failures."""

from __future__ import annotations

import re

from collections.abc import Iterator
from dataclasses import replace
from typing import Any

import pytest

from research_fixtures import (
    GE_TEXT,
    READINGS,
    FakeCaseLaw,
    FakeLLM,
    StoredDecision,
    atf_143_iv_339,
    french_corpus,
    plan_response,
    writing_response,
)

from lr_research.case_law import Search, merge_hits
from lr_research.i18n import t
from lr_research.model import Plan, PlannedIssue
from lr_research.pipeline import reading_room
from lr_research.reading import (
    MAX_AMOUNTS,
    OPERATIVE_SHARE,
    build_excerpts,
    date_span_days,
    read_one,
    written_amount,
)
from lr_research.text import day_values, pinpoint_found, query_terms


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


def test_sums_written_with_an_opening_quote_are_kept() -> None:
    corpus = [
        replace(
            stored,
            text=re.sub(r"(?<=\d)['\u2019](?=\d{3})", "\u2018", stored.text),
        )
        for stored in french_corpus()
    ]
    assert any("14\u2018000" in stored.text for stored in corpus)
    decision = read_one(
        _geneva_candidate(),
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw(corpus),
        llm=_reader(GOOD),
    )
    assert [a.amount for a in decision.amounts] == [14000.0]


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
        "Lecture automatique de ACPR/9001/2099 impossible : seuls son "
        "résumé et ses métadonnées sont repris."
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


# A model context the decisions of the tests of excerpts exceed.
SHORT = 12000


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
        candidate, full_text, query_terms(candidate.queries), SHORT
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
        candidate, full_text, query_terms(candidate.queries), SHORT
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
    assert len(excerpts[-1][1]) <= 6000
    assert not any(
        "Annexe" in text or "Greffière" in text for _, text in excerpts
    )
    assert sum(len(text) for _, text in excerpts) <= SHORT + 200


def test_long_operative_part_is_capped_and_passages_not_repeated() -> None:
    full_text = _structured_text(dispositif_items=40)
    item = (
        "2. Condamne l'Etat de Genève à verser à A______ 2'000 fr. à titre de "
        "réparation du tort moral (art. 429 al. 1 let. c CPP)."
    )
    candidate = _geneva_candidate((item, "court extrait"))
    excerpts = build_excerpts(candidate, full_text, ["tort", "moral"], SHORT)

    operative = [text for label, text in excerpts if label == "Operative part"]
    assert operative[0].startswith("PAR CES MOTIFS,")
    assert 4000 <= sum(map(len, operative)) <= OPERATIVE_SHARE * SHORT
    assert [text for label, text in excerpts if label.isdigit()] == [
        "court extrait"
    ]
    assert sum(len(text) for _, text in excerpts) <= SHORT + 200


def test_long_operative_part_reads_the_lines_matching_the_query() -> None:
    items = "".join(
        f"{n}. Ordonne la confiscation et la destruction de l'objet n° {n}.\n\n"
        for n in range(1, 120)
    )
    full_text = _structured_text().replace(
        "1. Condamne l'Etat", items + "120. Condamne l'Etat", 1
    )
    candidate = _geneva_candidate(("court extrait",))
    excerpts = build_excerpts(candidate, full_text, ["tort", "moral"], SHORT)

    operative = [text for label, text in excerpts if label == "Operative part"]
    assert len(operative) >= 2 and operative[0].startswith("PAR CES MOTIFS,")
    assert "objet n° 119" not in operative[0]
    assert any(
        "120. Condamne l'Etat de Genève à verser" in text for text in operative
    )
    assert sum(map(len, operative)) <= OPERATIVE_SHARE * SHORT + 200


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
    excerpts = build_excerpts(
        candidate, full_text, ["genugtuung", "haft"], SHORT
    )
    labels = [label for label, _ in excerpts]

    assert "Operative part" not in labels
    assert any(label == "Reasoning" for label in labels)
    assert excerpts[labels.index("End of the decision")][1].endswith(
        "Die Kosten von 2'000 Franken trägt der Beschwerdeführer."
    )
    assert labels[-1] == "Facts (beginning)"
    assert sum(len(text) for _, text in excerpts) <= SHORT + 200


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


def test_a_decision_is_read_whole_whatever_its_length() -> None:
    # CAPH/260/2005 (42,800 characters), 72.2015.14 (172,500): what an
    # excerpt left out, the memo called « non précisé ».
    text = _structured_text().replace(_FILLER * 120, _FILLER * 5000, 1)
    assert len(text) > 200000
    whole = [("Full text", text.strip())]
    assert build_excerpts(_geneva_candidate(), text, ["tort"]) == whole
    assert (
        build_excerpts(_geneva_candidate(), text, ["tort"], len(text)) == whole
    )
    # So is a text whose parts are not recognised, its passages not repeated.
    plain = _FILLER * 3000
    candidate = _geneva_candidate(("court extrait",))
    assert build_excerpts(candidate, plain, ["tort"]) == [
        ("Full text", plain.strip())
    ]


def test_a_decision_beyond_the_model_s_context_is_said_to_be_read_in_part() -> (
    None
):
    candidate = _geneva_candidate()
    length = len(FakeCaseLaw(french_corpus()).fetch_text(*candidate.key))

    def warnings(max_chars: int | None) -> list[str]:
        return read_one(
            candidate,
            question="Q",
            plan=_plan(),
            case_law=FakeCaseLaw(french_corpus()),
            llm=_reader({**GOOD}),
            max_chars=max_chars,
        ).warnings

    said = t("warn.read_in_part", "fr", decision=candidate.display)
    assert said not in warnings(None)
    assert said not in warnings(length)
    assert said in warnings(length - 1)


def test_the_reading_room_is_the_model_s_context() -> None:
    # The longest decision of 307 read in real runs has 172,000 characters.
    assert reading_room(128000) > 300000
    assert reading_room(1_050_000) > 3_000_000
    assert reading_room(8000) == 12000


# GE_TP P/25508/2023 (trimmed): one day of detention, written in words.
ONE_DAY_TEXT = """\
5.1. Selon la jurisprudence, un montant de CHF 200.- par jour en cas de \
détention injustifiée de courte durée constitue une indemnité appropriée, \
dans la mesure où il n'existe pas de circonstances particulières qui \
pourraient fonder le versement d'un montant inférieur ou supérieur (arrêt du \
Tribunal fédéral 6B_909/2015 du 22 juin 2016 consid. 2.2.1).

5.2. Au vu du verdict d'acquittement, il sera fait droit à la conclusion des \
prévenus tendant à l'octroi d'une indemnité pour un jour de détention \
injustifiée, à hauteur de CHF 200.-.
"""

# ATF 140 I 246 (trimmed): a period written as two dates.
DATE_SPAN_TEXT = """\
Il l'a condamné à une peine privative de liberté de dix-huit mois, sous \
déduction de 357 jours de détention avant jugement. Le tribunal a ordonné le \
maintien en détention de X. pour des motifs de sûreté et lui a alloué une \
indemnité de 250 fr. en compensation de ses conditions de détention du 10 au \
20 août 2012.
"""


def _stored_candidate(citation: str, text: str, language: str = "fr") -> Any:
    geneva = next(
        d for d in french_corpus() if d.hit.citation == "ACPR/9001/2099"
    )
    hit = replace(
        geneva.hit,
        record_key=citation.replace("/", "_").replace(" ", "_"),
        citation=citation,
        language=language,
    )
    [candidate] = merge_hits(
        [Search(language, "indemnité détention", None, ("I1",), False)],
        [[hit]],
    )
    return candidate, StoredDecision(hit, text)


def _read_amounts(
    citation: str, text: str, amounts: list[dict[str, Any]]
) -> Any:
    candidate, stored = _stored_candidate(citation, text)
    return read_one(
        candidate,
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw([stored]),
        llm=_reader({**GOOD, "quote": "", "amounts": amounts}),
    )


def test_one_day_written_in_words_is_kept() -> None:
    # 3-R3: « pour un jour » gave no day, so the award of ATF 143 IV 339
    # and of the decisions following it had no daily rate (22 of 22 runs).
    assert day_values("CHF 200 pour un jour") == {1.0}
    assert day_values("Fr. 200.00 für einen Tag Haft") == {1.0}
    assert day_values("CHF 200 per un giorno di detenzione") == {1.0}
    assert day_values("d'un jour à l'autre") == {1.0}
    # « eines Tages » is some day, not one day.
    assert day_values("eines Tages wurde er verhaftet") == set()
    decision = _read_amounts(
        "P/25508/2023",
        ONE_DAY_TEXT,
        [
            {
                "amount": 200,
                "currency": "CHF",
                "unit": "total",
                "days": 1,
                "context": "indemnité pour un jour de détention injustifiée",
                "kind": "awarded",
            }
        ],
    )
    [amount] = decision.amounts
    assert (amount.amount, amount.days) == (200, 1)
    assert not any("jours" in w for w in decision.warnings)


def test_days_of_a_period_written_as_dates_are_kept() -> None:
    # 3-R3: ATF 140 I 246 « du 10 au 20 août 2012 » (11 days, both ends
    # counted) lost its days in 20 of 20 runs.
    assert date_span_days("du 10 au 20 août 2012") == {10.0, 11.0}
    assert date_span_days("vom 3. März bis 2. April 2021") == {30.0, 31.0}
    assert date_span_days("dal 1° al 5 giugno 2020") == {4.0, 5.0}
    assert date_span_days("du 10.08.2012 au 20.08.2012") == {10.0, 11.0}
    assert date_span_days("du 2 au 4") == set()
    decision = _read_amounts(
        "ATF 140 I 246",
        DATE_SPAN_TEXT,
        [
            {
                "amount": 250,
                "currency": "fr.",
                "unit": "total",
                "days": 11,
                "context": "conditions de détention illicites",
                "kind": "awarded",
            }
        ],
    )
    [amount] = decision.amounts
    assert (amount.amount, amount.days) == (250, 11)


def test_days_the_decision_does_not_state_are_dropped_with_a_warning() -> None:
    decision = _read_amounts(
        "P/25508/2023",
        ONE_DAY_TEXT,
        [
            {
                "amount": 200,
                "currency": "CHF",
                "unit": "total",
                "days": 5,
                "context": "indemnité pour détention injustifiée",
                "kind": "awarded",
            }
        ],
    )
    [amount] = decision.amounts
    assert amount.days is None
    assert (
        t(
            "warn.days_dropped",
            "fr",
            days="5",
            amount="CHF 200",
            decision=decision.candidate.display,
        )
        in decision.warnings
    )


def _claims_then_award_text() -> str:
    claims = " ".join(
        f"Le recourant réclame encore CHF {1000 + 100 * n:,}.- (poste {n})."
        for n in range(1, 27)
    ).replace(",", "'")
    return (
        f"{claims}\n\nLa Chambre alloue à A. une indemnité de CHF 5'600.- "
        "pour 24 jours de détention injustifiée, ainsi que CHF 1'500.- à "
        "titre de dépens et CHF 2'000.- de frais de la procédure. Elle "
        "confirme la peine de 10 jours-amende à CHF 30.- le jour.\n"
    )


def test_the_reader_keeps_the_awards_when_it_cuts_its_amounts() -> None:
    # 3-R1: ACPR/604/2022 (forum court, 40 sums) was cut to its first 12
    # sums in 14 of 14 runs; the claims of its facts came first and pushed
    # out its CHF 5'600 for 24 days.
    claims = [
        {
            "amount": 1000 + 100 * n,
            "currency": "CHF",
            "unit": "total",
            "context": f"poste {n} réclamé par le recourant",
            "kind": "claimed",
        }
        for n in range(1, 27)
    ]
    costs = [
        {
            "amount": 1500,
            "currency": "CHF",
            "unit": "total",
            "context": "à titre de dépens",
            "kind": "costs",
        },
        {
            "amount": 2000,
            "currency": "CHF",
            "unit": "total",
            "context": "frais de la procédure",
            "kind": "costs",
        },
    ]
    award = {
        "amount": 5600,
        "currency": "CHF",
        "unit": "total",
        "days": 24,
        "context": "indemnité pour 24 jours de détention injustifiée",
        "kind": "awarded",
    }
    day_fine = {
        "amount": 30,
        "currency": "CHF",
        "unit": "per_day",
        "context": "jour-amende",
        "kind": "other",
    }
    reply = [*claims, *costs, award, day_fine]
    decision = _read_amounts("ACPR/604/2022", _claims_then_award_text(), reply)
    assert decision.amounts_found == 30
    assert len(decision.amounts) == MAX_AMOUNTS == 24
    kinds = [amount.kind for amount in decision.amounts]
    assert kinds.count("awarded") == 1
    assert "costs" not in kinds and "other" not in kinds
    award_kept = next(a for a in decision.amounts if a.kind == "awarded")
    assert (award_kept.amount, award_kept.days) == (5600, 24)
    # Those kept stay in the reader's order.
    assert [a.amount for a in decision.amounts][:3] == [1100, 1200, 1300]
    assert (
        t(
            "warn.amounts_capped",
            "fr",
            decision=decision.candidate.display,
            found=30,
            kept=24,
        )
        in decision.warnings
    )
    # Below the cap, nothing is cut and nothing is said.
    decision = _read_amounts(
        "ACPR/604/2022", _claims_then_award_text(), [*claims[:3], award]
    )
    assert decision.amounts_found == 4 and len(decision.amounts) == 4
    assert not any("montants relevés" in w for w in decision.warnings)


def test_the_reader_is_asked_for_the_months_of_wages() -> None:
    # 3-R2: « months » was wired from the reader to the writer but never
    # asked for: 0 of 3,872 amounts carried it, though BGE 119 II 157
    # writes « vier Monatslöhne ».
    prompts: list[str] = []

    def reply(system: str, user: str) -> dict[str, Any]:
        prompts.append(system)
        return {
            **GOOD,
            "quote": "",
            "amounts": [
                {
                    "amount": 20000,
                    "currency": "CHF",
                    "unit": "total",
                    "months": 4,
                    "basis": "Art. 337c Abs. 3 OR",
                    "context": "Entschädigung von vier Monatslöhnen",
                    "kind": "awarded",
                }
            ],
        }

    candidate, stored = _stored_candidate(
        "BGE 119 II 157",
        "Das Obergericht sprach dem Kläger eine Entschädigung nach Art. 337c "
        "Abs. 3 OR von Fr. 20'000.-, entsprechend vier Monatslöhnen, zu.",
        language="de",
    )
    decision = read_one(
        candidate,
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw([stored]),
        llm=FakeLLM(
            planning=lambda s, u: plan_response(),
            reading=reply,
            writing=writing_response,
        ),
    )
    assert '"months"' in prompts[0] and "vier Monatslöhne" in prompts[0]
    [amount] = decision.amounts
    assert (amount.amount, amount.months) == (20000, 4)


# Modelled on AARP/167/2024 (CPAR, 17.5.2024): the court lowers its base
# rate twice and awards the total of the last rate.
STEPS_TEXT = """\
AARP/9002/2099 — décision fictive établie pour les tests.

En droit :
4.2. La détention excessive à indemniser correspond à 425 jours. Dès lors
que la détention s'est étendue sur une longue durée, il se justifie d'adapter
à la baisse le montant de base de l'indemnité, fixé à CHF 200.- le jour. La
Cour considère qu'une indemnité journalière de CHF 120.- apparaît
proportionnée. L'écart de pouvoir d'achat justifie une réduction de 50% du
montant de l'indemnité journalière, qui sera dès lors ramenée à CHF 60.-.
L'indemnité due à l'appelant sera fixée à CHF 25'500.- (425 x CHF 60.-).

PAR CES MOTIFS, LA COUR : alloue à A______ une indemnité de CHF 25'500.-, à
titre de réparation du tort moral pour la détention injustifiée (art. 429
al. 1 let. c et 431 al. 2 CPP).
"""


def test_the_rates_a_court_lowered_before_its_award_are_no_awards() -> None:
    stored = next(
        d for d in french_corpus() if d.hit.citation == "ACPR/9001/2099"
    )
    hit = replace(stored.hit, citation="AARP/9002/2099")
    [candidate] = merge_hits(
        [Search("fr", "tort moral détention", None, ("I1",), False)], [[hit]]
    )
    basis = "art. 429 al. 1 let. c et 431 al. 2 CPP"
    step = {"currency": "CHF", "unit": "per_day", "kind": "awarded"}
    reply = {
        **GOOD,
        "issues": ["I1"],
        "amounts": [
            {**step, "amount": 200, "context": "montant de base"},
            {**step, "amount": 120, "context": "longue détention"},
            {**step, "amount": 60, "basis": "art. 431 al. 2 CPP"},
            {
                "amount": "25'500",
                "currency": "CHF",
                "unit": "total",
                "days": 425,
                "basis": basis,
                "kind": "awarded",
                "context": "tort moral",
            },
        ],
    }
    decision = read_one(
        candidate,
        question="Q",
        plan=_plan(),
        case_law=FakeCaseLaw([StoredDecision(hit, STEPS_TEXT)]),
        llm=_reader(reply),
    )
    assert [(a.amount, a.kind) for a in decision.amounts] == [
        (200.0, "other"),
        (120.0, "other"),
        (60.0, "awarded"),
        (25500.0, "awarded"),
    ]


@pytest.mark.parametrize(
    ("amount", "unit", "found"),
    [
        (3088000, "total", 3088000.0),
        (2100, "total", 2100.0),
        (5558.05, "total", 5558.05),
        (2100, "per_day", None),
        (12100, "total", None),
        (5558, "total", None),
        (1207.5, "total", None),
    ],
)
def test_a_sum_in_a_list_counts_without_its_currency(
    amount: float, unit: str, found: float | None
) -> None:
    text = "composés de 3'088'000 à titre de gain (2'100 + 1'207); 5'558.05"
    assert written_amount(amount, set(), text, unit=unit) == found


def test_a_sum_written_with_a_point_for_its_thousands_is_restored() -> None:
    money = {72000.0, 46039.8, 200.0}
    assert written_amount(72.000, money, "") == 72000.0
    assert written_amount(46.03980, money, "") == 46039.8
    assert written_amount(200, money, "") == 200.0
    assert written_amount(73, money, "") is None
    # « fr. 10 milioni » read as 10.
    assert written_amount(10, money | {1e7}, "") == 1e7
    assert written_amount(72, money, "", unit="per_day") is None
