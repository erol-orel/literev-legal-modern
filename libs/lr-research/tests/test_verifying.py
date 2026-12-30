"""Tests of the deterministic memo checks."""

from __future__ import annotations

from typing import Any

import pytest

from research_fixtures import (
    ART_89,
    ART_396,
    ART_429,
    ART_430,
    ATF_TEXT,
    GE_TEXT,
)

from lr_contracts.research import StatuteArticle, StatuteParagraph
from lr_research.citations import find_decision_citations
from lr_research.markers import MarkerReport, normalize_markers
from lr_research.verifying import (
    DecisionSource,
    Grounds,
    SourceIndex,
    StatuteSource,
    VerificationInput,
    find_quotations,
    unsupported_statements,
    verify_memo,
)

ATF = DecisionSource(
    id="S1",
    keys=frozenset({"atf:143:IV:339"}),
    text=ATF_TEXT,
    haystack="atf 143 iv 339 6b 478 2016",
    level="federal",
)
GENEVA = DecisionSource(
    id="S2",
    keys=frozenset({"cant:ACPR20999001"}),
    text=GE_TEXT,
    haystack="acpr 9001 2099",
    level="cantonal",
    days=frozenset({70.0}),
)
ECHR = DecisionSource(
    id="S3",
    keys=frozenset({"app:99999/99", "echr:ab:ch"}),
    text="45. The Court reiterates that Article 5 § 5 applies.",
    haystack="ab v switzerland no 99999 99",
    level="international",
)


def _index() -> SourceIndex:
    return SourceIndex(
        [ATF, GENEVA, ECHR],
        [
            StatuteSource("L1", ART_429),
            StatuteSource("L2", ART_430),
            StatuteSource("L3", ART_396),
        ],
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
    analysis: str,
    citations: list[str],
    confidence: str = "high",
    issue_id: str = "I1",
    conclusion: str = "",
) -> dict[str, Any]:
    return {
        "id": issue_id,
        "question": "Q",
        "analysis": analysis,
        "conclusion": conclusion,
        "confidence": confidence,
        "citations": citations,
    }


def _record(source: DecisionSource, holding: str = "") -> dict[str, Any]:
    return {
        "id": source.id,
        "holding": holding,
        "relevance": "",
        "quote": "",
        "quote_verified": False,
    }


def _verify(
    memo: dict[str, Any],
    *,
    status: dict[str, str] | None = None,
    money: set[float] | None = None,
    days: set[float] | None = None,
    question: set[float] | None = None,
) -> dict[str, Any]:
    verify_memo(
        memo,
        VerificationInput(
            language="fr",
            index=_index(),
            issue_status=status or {"I1": "retained"},
            grounds=Grounds(
                money=frozenset(money if money is not None else {200.0}),
                days=frozenset(days if days is not None else {10.0}),
                question=frozenset(question or set()),
            ),
            warnings=["avertissement antérieur"],
        ),
    )
    return memo["verification"]


def _ok(source_id: str, pinpoint: str) -> bool:
    return source_id == "S1" and pinpoint == "consid. 3.1"


# Markers ------------------------------------------------------------------------


def test_markers_ranges_pinpoints_parentheses_and_unknown_ids() -> None:
    report = MarkerReport()
    text = normalize_markers(
        "Voir [S1-S3] et [S9\N{EN DASH}S12], [S1, consid. 3.1], "
        "[S1, consid. 7.4], [S77 consid. 2], (S2), (S88), [S1234] et "
        "[L1; S1].",
        {"S1", "S2", "S3", "L1"},
        _ok,
        report,
    )
    assert "[S1] [S2] [S3]" in text
    assert "[S1] (consid. 3.1)" in text
    assert "consid. 7.4" not in text
    assert "S77" not in text and "S88" not in text and "S1234" not in text
    assert "[S2]" in text and "(S2)" not in text
    assert "[L1] [S1]" in text
    assert report.dropped == ["S9", "S10", "S11", "S12", "S77", "S88", "S1234"]
    assert report.bad_pinpoints == [
        ("S1", "consid. 7.4"),
        ("S77", "consid. 2"),
    ]


def test_markdown_links_and_urls_are_removed() -> None:
    report = MarkerReport()
    text = normalize_markers(
        "Voir [S1](https://evil.example/x) et [ici](http://a.b/c) ou "
        "https://example.org/page.",
        {"S1"},
        _ok,
        report,
    )
    assert text == "Voir [S1] et ici."
    assert report.links_removed == 3


def test_prose_brackets_keep_their_words() -> None:
    report = MarkerReport()
    text = normalize_markers(
        "Le principe (voir notamment l'analyse en S1 et S9) s'applique.",
        {"S1"},
        _ok,
        report,
    )
    assert text == (
        "Le principe (voir notamment l'analyse en [S1] et) s'applique."
    )
    assert report.dropped == ["S9"]


# Prose citations ------------------------------------------------------------------


def test_unretrieved_decisions_and_articles_cited_in_prose_are_removed() -> (
    None
):
    memo = _memo(
        case_law=[_record(ATF), _record(GENEVA), _record(ECHR)],
        short_answer=(
            "La réparation est due [L1]. Selon l'ATF 999 IV 1 consid. 7.4 "
            "[S1], la cliente a droit à 500 fr. par jour. L'art. 999 al. 3 "
            "CPP [L1] prévoit un délai de 30 jours. Le taux usuel est de "
            "200 fr. par jour (ATF 143 IV 339 consid. 3.1) [S1]."
        ),
        risks=[
            "Le Tribunal fédéral a jugé dans l'ATF 140 IV 74 que la "
            "prostitution exclut toute indemnité.",
            "Voir aussi l'arrêt 6B_1234/2020.",
        ],
        follow_up_questions=["Quelle est la portée de l'art. 432 CPP ?"],
    )
    verification = _verify(memo)

    assert memo["short_answer"] == (
        "La réparation est due [L1]. Le taux usuel est de 200 fr. par jour "
        "(ATF 143 IV 339 consid. 3.1) [S1]."
    )
    assert memo["risks"] == []
    assert memo["follow_up_questions"] == []
    warnings = " ".join(verification["warnings"])
    for label in (
        "ATF 999 IV 1",
        "art. 999 al. 3 CPP",
        "ATF 140 IV 74",
        "6B_1234/2020",
        "art. 432 CPP",
    ):
        assert label in warnings


def test_a_wrong_geneva_chamber_prefix_is_corrected_not_removed() -> None:
    # The writer named the ACPR/9001/2099 given as an AARP ruling: same
    # number and year, another Geneva criminal chamber.
    memo = _memo(
        case_law=[_record(ATF), _record(GENEVA), _record(ECHR)],
        short_answer=(
            "La Chambre a alloué 200 fr. par jour (AARP/9001/2099) [S2]. "
            "La réparation est due [L1]."
        ),
        risks=["L'OCPR/9001/2099 retient une faute concomitante."],
    )
    verification = _verify(memo)

    assert memo["short_answer"] == (
        "La Chambre a alloué 200 fr. par jour (ACPR/9001/2099) [S2]. "
        "La réparation est due [L1]."
    )
    assert memo["risks"] == [
        "L'ACPR/9001/2099 retient une faute concomitante."
    ]
    warnings = " ".join(verification["warnings"])
    assert "« AARP/9001/2099 » devient « ACPR/9001/2099 »" in warnings
    assert "AARP/9001/2099" not in verification.get("removed_items", [])
    assert verification["removed"] == 0


def test_a_geneva_citation_is_not_corrected_into_another_source() -> None:
    memo = _memo(
        case_law=[_record(ATF), _record(GENEVA), _record(ECHR)],
        short_answer=(
            # Its marker names another source: not a wrong prefix.
            "La Chambre a alloué 300 fr. par jour (AARP/9001/2099) [S1]. "
            # Another number, or another year.
            "Voir l'AARP/9002/2099. Voir l'ATA/9001/2098. "
            "La réparation est due [L1]."
        ),
    )
    verification = _verify(memo)

    assert memo["short_answer"] == "La réparation est due [L1]."
    warnings = " ".join(verification["warnings"])
    for label in ("AARP/9001/2099", "AARP/9002/2099", "ATA/9001/2098"):
        assert label in warnings
    assert "devient" not in warnings


def test_two_geneva_rulings_with_the_number_leave_the_citation_out() -> None:
    appeal = DecisionSource(
        id="S4",
        keys=frozenset({"cant:AARP20999001"}),
        text=GE_TEXT.replace("ACPR/9001/2099", "AARP/9001/2099"),
        haystack="aarp 9001 2099",
        level="cantonal",
    )
    index = SourceIndex([ATF, GENEVA, appeal], [StatuteSource("L1", ART_429)])
    citation = next(
        c
        for c in find_decision_citations("Voir l'OARP/9001/2099.")
        if c.key.startswith("cant:")
    )
    assert index.match_sibling_chamber(citation) is None


def test_prose_pinpoints_and_adjacent_markers_are_checked() -> None:
    memo = _memo(
        case_law=[_record(ATF), _record(GENEVA), _record(ECHR)],
        short_answer=(
            "Le principe est posé dans l'ATF 143 IV 339 consid. 7.4 [S2]. "
            "L'art. 430 al. 1 let. a CPP [L1] permet une réduction. "
            "L'art. 429 al. 4 CPP [L1] est invoqué."
        ),
    )
    verification = _verify(memo)
    assert memo["short_answer"] == (
        "Le principe est posé dans l'ATF 143 IV 339 [S1]. L'art. 430 al. 1 "
        "let. a CPP [L2] permet une réduction."
    )
    warnings = " ".join(verification["warnings"])
    assert "consid. 7.4" in warnings
    assert "[S1], non à [S2]" in warnings
    assert "[L2], non à [L1]" in warnings
    assert "art. 429 al. 4 CPP" in warnings


def test_echr_names_and_application_numbers() -> None:
    memo = _memo(
        case_law=[_record(ATF), _record(GENEVA), _record(ECHR)],
        short_answer=(
            "Le droit à réparation est subsidiaire (A.B. c. Suisse, no "
            "99999/99, § 45) [S3]. La Cour l'a rappelé dans Buzadji c. "
            "République de Moldova. Voir aussi la requête no 12345/20."
        ),
    )
    _verify(memo)
    assert memo["short_answer"] == (
        "Le droit à réparation est subsidiaire (A.B. c. Suisse, no 99999/99, "
        "§ 45) [S3]."
    )


def test_reader_fields_may_cite_what_the_decision_itself_cites() -> None:
    memo = _memo(
        case_law=[
            _record(
                ATF,
                "Rappelant l'art. 429 al. 1 let. c CPP, le TF fixe 200 fr. "
                "par jour. Il renvoie à l'ATF 999 IV 1.",
            )
        ]
    )
    _verify(memo)
    assert memo["case_law"][0]["holding"] == (
        "Rappelant l'art. 429 al. 1 let. c CPP, le TF fixe 200 fr. par jour."
    )


# Quotations ---------------------------------------------------------------------


def test_quotations_in_every_style_are_checked() -> None:
    text = (
        "Le TF retient « un montant de 200 fr. par jour en cas de détention "
        "injustifiée de courte durée » [S1]. Das Bundesgericht hält fest: "
        "„Personen in Untersuchungshaft erhalten stets tausend Franken pro "
        'Tag“ [S1]. The court held: "detained persons always receive one '
        'thousand francs per day" [S1]. Il a dit « toujours mille francs '
        "par jour » [S1]."
    )
    assert len(find_quotations(text)) == 4
    memo = _memo(issues=[_issue(text, ["S1"])])
    verification = _verify(memo)
    assert memo["issues"][0]["analysis"] == (
        "Le TF retient « un montant de 200 fr. par jour en cas de détention "
        "injustifiée de courte durée » [S1]."
    )
    assert (
        sum(
            "Phrase supprimée : le passage cité" in w
            for w in verification["warnings"]
        )
        == 3
    )


def test_verified_quotation_takes_the_source_wording() -> None:
    memo = _memo(
        amounts={
            "summary": "Le TF juge « qu\N{RIGHT SINGLE QUOTATION MARK}un montant de 200 fr. par jour en cas "
            "de détention injustifiée de courte durée » est approprié [S1].",
            "items": [],
        }
    )
    _verify(memo)
    assert (
        "« qu'un montant de 200 fr. par jour en cas de détention injustifiée "
        "de courte durée »" not in memo["amounts"]["summary"]
    )
    assert "un montant de 200 fr. par jour" in memo["amounts"]["summary"]


def test_a_quotation_comes_from_the_decision_its_sentence_names() -> None:
    # The Geneva ruling's words, attributed in prose to the ATF with no
    # marker: they are not in the ATF, so the sentence goes.
    words = "Faute de preuve du dommage économique, sa prétention fondée"
    memo = _memo(
        issues=[
            _issue(
                "Dans l'ATF 143 IV 339, le Tribunal fédéral a jugé que "
                f"« {words} ». Dans l'arrêt ACPR/9001/2099, la Chambre a "
                f"jugé que « {words} ».",
                ["S1", "S2"],
            )
        ],
        case_law=[_record(ATF), _record(GENEVA)],
    )
    verification = _verify(memo)
    assert memo["issues"][0]["analysis"] == (
        f"Dans l'arrêt ACPR/9001/2099, la Chambre a jugé que « {words} »."
    )
    assert any(
        "Phrase supprimée : le passage cité" in w
        for w in verification["warnings"]
    )


def test_a_quotation_naming_no_source_is_checked_against_all() -> None:
    words = "Faute de preuve du dommage économique, sa prétention fondée"
    memo = _memo(
        issues=[_issue(f"La Chambre a jugé que « {words} ».", [])],
        case_law=[_record(ATF), _record(GENEVA)],
    )
    _verify(memo)
    assert words in memo["issues"][0]["analysis"]


# Decisions not read ------------------------------------------------------------


def _unread_index() -> SourceIndex:
    unread = DecisionSource(
        id="S4",
        keys=frozenset({"atf:150:III:1"}),
        text="",
        haystack="atf 150 iii 1",
        level="federal",
        read=False,
    )
    return SourceIndex([ATF, GENEVA, unread], [StatuteSource("L1", ART_429)])


def _verify_unread(memo: dict[str, Any], status: dict[str, str]) -> None:
    verify_memo(
        memo,
        VerificationInput(
            language="fr",
            index=_unread_index(),
            issue_status=status,
            grounds=Grounds(
                money=frozenset({200.0}),
                days=frozenset(),
                question=frozenset(),
            ),
            warnings=[],
        ),
    )


def test_a_decision_not_read_backs_no_holding() -> None:
    # Audit: an issue whose only decision could not be read is « not read »;
    # what the writer drew from its summary goes, the statement is added.
    memo = _memo(
        issues=[
            _issue(
                "Le Tribunal fédéral admet le congé abusif [S4]. "
                "L'art. 429 CPP s'applique [L1].",
                ["S4", "L1"],
            )
        ],
        case_law=[_record(ATF), {**_record(GENEVA), "id": "S4"}],
    )
    _verify_unread(memo, {"I1": "not_read"})
    issue = memo["issues"][0]
    assert "Le Tribunal fédéral admet" not in issue["analysis"]
    assert "L'art. 429 CPP s'applique [L1]." in issue["analysis"]
    assert issue["confidence"] == "low"


def test_a_holding_cited_only_to_an_unread_decision_goes_elsewhere() -> None:
    # The issue has a decision read (S1): only the sentence resting on the
    # unread S4 goes, the one citing S1 stays.
    memo = _memo(
        issues=[
            _issue(
                "Le Tribunal fédéral admet le congé abusif [S4]. "
                "Le Tribunal fédéral alloue 200 fr. par jour [S1].",
                ["S1", "S4"],
            )
        ],
        short_answer="Le Tribunal fédéral admet le congé abusif [S4].",
        case_law=[_record(ATF), {**_record(GENEVA), "id": "S4"}],
    )
    _verify_unread(memo, {"I1": "retained"})
    assert memo["issues"][0]["analysis"] == (
        "Le Tribunal fédéral alloue 200 fr. par jour [S1]."
    )
    assert "admet le congé abusif" not in memo["short_answer"]


# No decision ---------------------------------------------------------------------


def test_no_decision_issue_loses_case_law_sentences() -> None:
    memo = _memo(
        case_law=[_record(ATF)],
        issues=[
            _issue(
                "Le prévenu acquitté a droit à une réparation [L1]. Le "
                "Tribunal fédéral alloue en règle générale 200 fr. par jour.",
                ["L1"],
                issue_id="I2",
                conclusion="Selon la jurisprudence, 200 fr. par jour.",
            )
        ],
    )
    verification = _verify(memo, status={"I2": "none"})
    issue = memo["issues"][0]
    assert issue["analysis"] == (
        "Aucune décision pertinente n'a été trouvée dans les sources "
        "consultées pour cette question.\n\nLe prévenu acquitté a droit à une "
        "réparation [L1]."
    )
    assert issue["conclusion"] == ""
    assert issue["confidence"] == "low"
    assert any(
        "Phrase supprimée faute de décision" in w
        for w in verification["warnings"]
    )


def test_decisions_found_but_not_read_are_named_as_such() -> None:
    memo = _memo(
        case_law=[_record(ATF)],
        issues=[_issue("Analyse sur la loi [L1].", ["L1"], issue_id="I3")],
    )
    _verify(memo, status={"I3": "not_read"})
    assert memo["issues"][0]["analysis"].startswith(
        "Des décisions portant sur cette question ont été trouvées"
    )
    assert memo["issues"][0]["confidence"] == "medium"


def test_memo_without_decisions_says_so_everywhere() -> None:
    memo = _memo(
        short_answer="Selon la jurisprudence constante, 200 fr. par jour. La "
        "loi prévoit une réparation [L1].",
        risks=["Le Tribunal fédéral pourrait réduire le montant de moitié."],
    )
    _verify(memo, status={})
    assert memo["short_answer"] == (
        "Aucune décision pertinente n'a été trouvée dans les sources "
        "consultées ; ce qui suit repose uniquement sur les dispositions "
        "légales citées.\n\nLa loi prévoit une réparation [L1]."
    )
    assert memo["risks"] == []


# Unsupported statements ------------------------------------------------------------


def test_unsupported_statements_cover_every_legal_field() -> None:
    memo = _memo(
        case_law=[_record(ATF)],
        short_answer=(
            "La cliente a droit à une réparation du tort moral [L1]. Le "
            "montant dépend fortement de la durée de la détention subie. "
            "Deux hypothèses :\n- Acquittement complet de la cliente [S1]\n"
            "- Classement partiel de la procédure pénale en cours\nCourt."
        ),
        issues=[
            _issue(
                "Analyse étayée par la loi [L1].",
                ["L1"],
                conclusion="La cliente obtiendra certainement gain de cause.",
            ),
            _issue(
                "Analyse sans aucune source citée dans ce paragraphe.",
                [],
                issue_id="I2",
                conclusion="Le juge statue librement sur ce point précis.",
            ),
        ],
        amounts={
            "summary": "Les montants varient beaucoup selon les cantons suisses.",
            "items": [
                {"label": "Tort moral", "value": "CHF 200", "citations": []}
            ],
        },
        procedure=[
            {
                "step": "Requête",
                "details": "Adresser la requête à l'autorité pénale.",
                "deadline": "",
                "citations": [],
            }
        ],
        risks=["Une réduction pour faute reste toujours possible ici."],
        arguments={
            "for": [{"text": "Argument sourcé [S1].", "citations": []}],
            "against": [
                {"text": "L'État invoquera la faute.", "citations": []}
            ],
        },
    )
    verification = _verify(memo, status={"I1": "retained", "I2": "retained"})
    assert verification["unsupported_statements"] == [
        "Le montant dépend fortement de la durée de la détention subie.",
        "Classement partiel de la procédure pénale en cours",
        "Analyse sans aucune source citée dans ce paragraphe.",
        "Le juge statue librement sur ce point précis.",
        "Les montants varient beaucoup selon les cantons suisses.",
        "Une réduction pour faute reste toujours possible ici.",
        "L'État invoquera la faute.",
        "Tort moral : CHF 200",
        "Requête — Adresser la requête à l'autorité pénale.",
    ]
    assert memo["arguments"]["for"][0]["citations"] == ["S1"]


def test_engine_fallback_statement_is_not_unsupported() -> None:
    fallback = (
        "Cette question n'a pas pu être analysée automatiquement ; à examiner "
        "directement dans les sources listées."
    )
    memo = _memo(case_law=[_record(ATF)], issues=[_issue(fallback, [])])
    verify_memo(
        memo,
        VerificationInput(
            language="fr",
            index=_index(),
            issue_status={"I1": "retained"},
            grounds=Grounds(frozenset(), frozenset(), frozenset()),
            warnings=[],
            statements=[fallback],
        ),
    )
    assert memo["verification"]["unsupported_statements"] == []


# Research 47 (G1): advice the writer gave without a source.
ADVICE = [
    # Research 61: advice put as what the client should do, what remains to
    # be checked, or opening with a verb the rule did not know.
    "La cliente devrait reconstituer ses recettes habituelles et les charges "
    "économisées, les périodes réellement travaillées et l'interruption "
    "causée par la détention, au moyen notamment d'agendas, relevés "
    "bancaires, pièces comptables et témoignages.",
    "Une compensation et les réductions invoquées doivent être examinées "
    "poste par poste.",
    "Reconstituer toutes les sanctions et imputations avant de chiffrer ce "
    "poste.",
    "Die Höhe der Genugtuung ist im Einzelfall genau zu prüfen.",
    "Le singole voci vanno verificate con la cliente prima del deposito.",
    # Research 61 and 62: a time limit the authority sets, of no length.
    "Obtenir immédiatement les actes et répondre à toute invitation dans le "
    "délai fixé.",
    "Obtenir immédiatement l'invitation et répondre dans le délai fixé.",
    "Constituer un dossier cohérent avant de chiffrer.",
    "Pour le tort moral, documenter les conditions et conséquences "
    "personnelles.",
    "Il faut donc obtenir le détail des frais, prestations et comportements "
    "reprochés, sans présumer une faute.",
    "Il est néanmoins prudent de déposer avant la décision un mémoire "
    "ventilé, avec pièces et réquisitions de preuves.",
    "Examiner les pièces et les risques avec la cliente avant leur dépôt, "
    "sans renoncer pour autant à la preuve nécessaire.",
    "Il faut néanmoins la formuler dès que possible, sans supposer qu'une "
    "demande ultérieure sera recevable dans ce dossier.",
    "Relever immédiatement l'échéance indiquée sur chaque notification reçue.",
    "Il ne faut toutefois pas attendre la fin de la procédure pour réunir "
    "les pièces.",
    # Research 53.
    "Établir les circonstances propres à la cliente.",
    "Les examiner avec la cliente avant dépôt.",
    # A check to make on the ruling asserts nothing about the authority it
    # names (research 61 and 64).
    "La recevabilité et la désignation des autorités doivent être vérifiées "
    "sur le prononcé.",
    "La voie et l\N{RIGHT SINGLE QUOTATION MARK}autorité exactes doivent être contrôlées sur la décision "
    "reçue.",
    "Obtenir les décomptes avant de chiffrer les jours indemnisables.",
    "Les sources ne tranchent pas le cumul des réparations pour la même "
    "détention.",
    "Esaminarli con la cliente prima del deposito della domanda.",
    "Es empfiehlt sich, die Belege über die Haftbedingungen vollständig zu "
    "sammeln.",
    "Occorre raccogliere tutti i documenti sulle condizioni della detenzione.",
    "It is advisable to gather every document on the conditions of detention.",
]
# What stays a legal claim though it reads as advice.
CLAIMS = [
    # What someone should obtain, or what must be established, is law.
    "La cliente devrait obtenir une indemnité pour le tort moral subi.",
    "Le dommage doit être établi par la partie qui en demande réparation.",
    # What an authority examines is law (ATF 146 IV 332).
    "Les prétentions en indemnité doivent être examinées d'office.",
    "Il faut que la détention ait été injustifiée pour fonder une indemnité.",
    "Il faut agir dans le délai de recours contre l'ordonnance de classement.",
    "Répondre dans le délai fixé de dix jours.",
    "Il convient de retenir un montant réduit selon la jurisprudence "
    "constante.",
    "Il faut déposer la demande dans les dix jours suivant la notification.",
    "Il faut invoquer l'art. 429 CPP devant l'autorité pénale compétente.",
    "Demander une indemnité de 200 francs par jour de détention subie.",
    "L'imputation peut absorber toute la détention, y compris après "
    "classement partiel.",
    "Déposer la demande auprès du Ministère public avant la clôture de "
    "l'instruction.",
    "Statuer sur l'indemnité relève de l'autorité pénale qui clôt la "
    "procédure.",
    "Les sources ne fixent pas de délai chiffré autonome pour déposer la "
    "demande.",
    "Réunir les pièces dans un mois au plus tard après la notification.",
    "Ces affaires ne garantissent pas une extrapolation linéaire du taux.",
]


def test_advice_to_the_lawyer_is_not_unsupported() -> None:
    memo = _memo(risks=[*ADVICE, *CLAIMS])
    unsupported = unsupported_statements(memo, [])
    assert unsupported == CLAIMS


# The sentences candidate B (research 64, 66, 68) and its first version
# (research 61, 62) still listed that assert no rule: a pointer to another
# part of the memo, a fact still unknown, what the memo does not do, a
# point left to its own examination, a check to make, a label before the
# advice.
META = [
    "Les délais et leurs points de départ sont détaillés ci-dessous.",
    "Les détails de computation et les féries sont exposés dans la procédure.",
    "Die Fristen und ihr Beginn sind unten im Einzelnen dargestellt.",
    "I termini e la loro decorrenza sono illustrati di seguito.",
    "The time limits and when they start are set out below.",
    "La part éventuellement excessive n\N{RIGHT SINGLE QUOTATION MARK}est pas encore connue.",
    "Aucun revenu ni frais de défense de la cliente ne sont chiffrés.",
    "Aucun montant de perte de gain ne peut actuellement être chiffré.",
    "Aucun dommage n\N{RIGHT SINGLE QUOTATION MARK}est actuellement chiffrable.",
    "Ici, ni issue ni sanction ni conditions concrètes ne sont connues : "
    "aucune de ces bases ne peut encore être tenue pour acquise.",
    "Der Anteil der Überhaft ist noch nicht bekannt.",
    "La quota eccessiva della detenzione non è ancora nota.",
    "The excessive part of the detention is not yet known.",
    "Ces bases et postes ne sont pas additionnés ici.",
    "Les conséquences concrètes exigent un examen séparé.",
    "Les conséquences fiscales, sociales et administratives de la "
    "production des revenus nécessitent une vérification spécialisée.",
    "Les revenus nets perdus, les charges évitées et les prestations de "
    "remplacement doivent être documentés.",
    "La cliente peut réunir relevés, quittances disponibles, agendas, "
    "déclarations, pièces comptables et témoignages.",
    "Mitigation: contrôler chaque sanction et conserver séparément les "
    "griefs d\N{RIGHT SINGLE QUOTATION MARK}illicéité.",
    "Pour y parer : déposer un décompte documenté dans le délai fixé et "
    "examiner immédiatement la restitution en cas d\N{RIGHT SINGLE QUOTATION MARK}empêchement.",
    # Court-appointed counsel is no authority acting of its own motion.
    "Produire convention, décompte détaillé et paiements, en distinguant "
    "défense d'office et privée.",
    "Il faut ventiler notes, paiements, défense d\N{RIGHT SINGLE QUOTATION MARK}office et prestations de "
    "tiers.",
    # What the file does not give (research 220, 222, 225, 227).
    "Les dates de décision et de notification manquent : aucun délai ne "
    "peut être déclaré ouvert ou expiré.",
    "Les dates de fin et de notification ne sont pas fournies : l\N{RIGHT SINGLE QUOTATION MARK}état de "
    "ces délais est inconnu.",
    "Les dates fournies ne permettent pas de calculer l\N{RIGHT SINGLE QUOTATION MARK}échéance ni de "
    "dire si ces délais sont ouverts.",
    "L\N{RIGHT SINGLE QUOTATION MARK}année manquant, il est impossible de dire si ce délai est encore "
    "ouvert.",
    "Les années et les clauses du bail manquent pour trancher l\N{RIGHT SINGLE QUOTATION MARK}échéance.",
    "Ein entsprechender Entscheid und sein Zustellungsdatum sind nicht "
    "mitgeteilt; der Fristablauf ist unbekannt.",
    "The dates of the decision are not given: whether the time limit is "
    "open cannot be determined.",
]
# What stays listed: a rule, a figure, a reference, a court, or a clause
# stating the law beside a fact still unknown.
STILL_CLAIMS = [
    "Les intérêts doivent être expressément demandés ; leur départ reste à "
    "déterminer.",
    "La demande indicative de tort moral repose sur un cas de détention "
    "courte ; le montant journalier est généralement réduit pour plusieurs "
    "mois.",
    "Il convient néanmoins de déposer spontanément des conclusions écrites "
    "distinctes, chiffrées et documentées auprès de l\N{RIGHT SINGLE QUOTATION MARK}autorité saisie, "
    "avant sa décision.",
    "Les délais de dix jours et de trente jours sont détaillés ci-dessous "
    "selon l'art. 396 CPP.",
    "La réduction exige un examen des circonstances de la faute.",
    "La cliente peut demander une indemnité pour le tort moral subi.",
    "La faute de la cliente n'est pas établie par le dossier pénal.",
    "Ces bases et périodes ne doivent pas être additionnées automatiquement.",
    "Mitigation: la cliente a droit à une indemnité pour la détention.",
    "Il faut ventiler les notes ; l'avocat d'office est rémunéré par l'État.",
    # Lacking a quality is a rule; so is a time limit beside the data.
    "Les faits manquent de gravité pour fonder un tort moral.",
    "Les dates manquent ; le délai de recours est de dix jours.",
    "Le délai d'opposition court dès la réception du congé, même si les "
    "pièces manquent.",
]


def test_pointers_unknown_facts_and_checks_are_not_unsupported() -> None:
    memo = _memo(risks=[*META, *STILL_CLAIMS])
    assert unsupported_statements(memo, []) == STILL_CLAIMS


# Review of candidate D: a short first clause before a colon was taken for
# a label whatever it said, « n'est pas déterminé / précisé » for a fact
# still unknown whatever followed, and « peut réunir / documenter » for
# advice whoever its subject: these state the law and stay listed.
STATED_BEFORE_A_COLON = [
    "L'indemnité est exclue : les revenus perdus doivent être documentés.",
    "Die Klage verjährt: die Belege sind noch zu prüfen.",
    "Indemnité due : son montant reste à déterminer.",
]
RULES_NOT_UNKNOWN_FACTS = [
    "La responsabilité de l'État n'est pas déterminée par la faute de ses "
    "agents.",
    "Le taux journalier n'est pas précisé par la loi.",
    "Le montant du tort moral n'est pas déterminé par la loi mais laissé à "
    "l'appréciation du juge.",
    "Der Tagessatz der Genugtuung ist nicht bestimmt.",
]
RIGHTS_NOT_ADVICE = [
    "La partie plaignante peut documenter son dommage par tout moyen de "
    "preuve.",
    "Le lésé peut réunir ses prétentions civiles et pénales dans une seule "
    "demande.",
    "Die geschädigte Person kann ihre Ansprüche im Strafverfahren sammeln.",
    "The injured party may document the damage by any means of evidence.",
]
# What is still left out: a real label, a fact the file lacks, what the
# client or the reader may gather.
STILL_LEFT_OUT = [
    "Risque : la cliente devrait réunir ses relevés bancaires et agendas.",
    "À vérifier : la date de notification doit être contrôlée sur la "
    "décision.",
    "Hinweis: die Belege sind im Einzelnen noch zu prüfen.",
    "Nota: i singoli documenti vanno verificati con la cliente.",
    "Note: the exact dates must be checked with the client.",
    "Estimation : reconstituer les revenus perdus mois par mois.",
    "Perte de gain : réunir les relevés et les attestations de revenus.",
    "Le revenu mensuel de la cliente n'est pas précisé dans la question.",
    "Le montant de la perte de gain n'est pas déterminé à ce stade.",
    "La durée exacte de l'activité reste inconnue.",
    "Vous pouvez rassembler relevés, quittances et agendas utiles.",
    "Die Mandantin kann ihre Kontoauszüge und Agenden vollständig sammeln.",
    "La cliente può raccogliere estratti conto e ricevute disponibili.",
    "The client can gather bank statements, receipts and diaries.",
]


def test_only_labels_unknown_facts_and_the_readers_gathering_are_left_out() -> (
    None
):
    listed = [
        *STATED_BEFORE_A_COLON,
        *RULES_NOT_UNKNOWN_FACTS,
        *RIGHTS_NOT_ADVICE,
    ]
    memo = _memo(
        risks=[*STILL_LEFT_OUT, *listed],
        amounts={
            "summary": "",
            "items": [
                {"label": "Perte de gain", "value": "", "citations": ["S1"]}
            ],
        },
    )
    assert unsupported_statements(memo, []) == listed
    # A label is the memo's own title only as it is written.
    memo["amounts"]["items"] = []
    assert unsupported_statements(memo, []) == [
        "Perte de gain : réunir les relevés et les attestations de revenus.",
        *listed,
    ]


def test_a_restated_calculation_is_backed_by_the_calculation() -> None:
    # Research 68: the short answer restated the verified calculation
    # (137 days at CHF 200) without its markers.
    restated = (
        "Les quelque 137 jours donnent ainsi un repère brut de CHF 27'400, "
        "non une estimation ferme ni un minimum."
    )
    other = "Les quelque 137 jours donnent un repère brut de CHF 30'000."
    calculation = {
        "determined": True,
        "text": "137 jours x CHF 200 = CHF 27'400 [S1].",
        "low": 27400,
        "high": 27400,
        "components": [
            {
                "quantity": 137,
                "quantity_high": None,
                "rate": {"amount": 200, "currency": "CHF"},
                "low_rate": None,
                "low": 27400,
                "high": 27400,
            }
        ],
    }
    memo = _memo(
        short_answer=f"{restated} {other}",
        amounts={"summary": "", "items": [], "calculation": calculation},
    )
    assert unsupported_statements(memo, []) == [other]
    # An undetermined calculation backs nothing.
    calculation["determined"] = False
    assert unsupported_statements(memo, []) == [restated, other]
    # Nor does it back a sentence naming a court.
    calculation["determined"] = True
    memo["short_answer"] = (
        "Le Tribunal fédéral retient ainsi CHF 27'400 pour 137 jours."
    )
    assert unsupported_statements(memo, []) == [memo["short_answer"]]


def test_a_sentence_about_the_decisions_just_cited_is_backed_by_them() -> None:
    about = (
        "Ces affaires concernaient des dépenses de défense et non une "
        "détention."
    )
    memo = _memo(
        issues=[
            _issue(
                f"Le Tribunal fédéral réduit le taux pour une longue "
                f"détention [S1]. {about} Ces affaires ne garantissent pas "
                f"une extrapolation linéaire du taux.",
                ["S1"],
            )
        ]
    )
    # The first follows a cited sentence; the second follows the first.
    assert unsupported_statements(memo, []) == [
        "Ces affaires ne garantissent pas une extrapolation linéaire du taux."
    ]


def test_the_undetermined_amount_statement_is_not_unsupported() -> None:
    statement = (
        "Montant non déterminé : le taux retenu ne figure dans aucun extrait "
        "vérifié des décisions ni dans les dispositions citées."
    )
    memo = _memo(
        short_answer=f"La cliente peut être indemnisée [L1]. {statement}",
        amounts={
            "summary": statement,
            "items": [],
            "calculation": {"determined": False, "text": statement},
        },
    )
    assert unsupported_statements(memo, []) == []
    memo["amounts"]["calculation"]["determined"] = True
    assert unsupported_statements(memo, []) == [statement]


# Figures and deadlines ---------------------------------------------------------------


def test_money_is_grounded_only_by_sourced_amounts() -> None:
    memo = _memo(
        case_law=[_record(ATF)],
        short_answer=(
            "Le taux est de 200 fr. par jour [S1]. Pour 135 jours, "
            "l'estimation est de 135 \N{MULTIPLICATION SIGN} 200 = CHF 27'000 "
            "[S1]. Certains tribunaux allouent CHF 350 par jour [S1]. Un "
            "montant de EUR 5'000 a été alloué [S1]. Les montants vont de 100 "
            "à 200 fr. [S1]. Soit 1,5 million de francs [S1]."
        ),
    )
    verification = _verify(memo, days=set(range(126, 141)))
    flagged = [
        w for w in verification["warnings"] if "ne figure dans aucune" in w
    ]
    assert flagged == [
        "« CHF 350 » ne figure dans aucune source récupérée : calcul ou "
        "estimation à vérifier.",
        "« EUR 5'000 » ne figure dans aucune source récupérée : calcul ou "
        "estimation à vérifier.",
        "« 100 à 200 fr. » ne figure dans aucune source récupérée : calcul ou "
        "estimation à vérifier.",
        "« 1,5 million de francs » ne figure dans aucune source récupérée : "
        "calcul ou estimation à vérifier.",
    ]


def test_day_counts_and_time_limits() -> None:
    memo = _memo(
        case_law=[_record(ATF), _record(GENEVA)],
        short_answer=(
            "La Chambre a jugé une détention de 70 jours [S2]. Une détention "
            "de 90 jours est comparable. Le recours doit être déposé dans "
            "les 10 jours [L3]. Le délai de recours est de 30 jours [L3]. "
            "Le recours au Tribunal fédéral doit être déposé dans les 20 "
            "jours."
        ),
        procedure=[
            {
                "step": "Recours",
                "details": "",
                "deadline": "10 jours",
                "citations": ["L3"],
            }
        ],
    )
    verification = _verify(memo)
    warnings = verification["warnings"]
    assert not any("70 jours" in w for w in warnings)
    assert any("« 90 jours »" in w for w in warnings)
    assert not any("dans les 10 jours" in w for w in warnings)
    assert any(
        "Délai à vérifier" in w and "30 jours" in w and "L3" in w
        for w in warnings
    )
    assert any(
        "Délai sans base légale" in w and "20 jours" in w for w in warnings
    )
    assert not any("« 10 jours" in w for w in warnings)


def test_a_duration_a_cited_decision_states_needs_no_statute() -> None:
    told = (
        "La Chambre a retenu une détention de 70 jours, le délai de recours "
        "étant échu [S2]."
    )

    def warned(**fields: Any) -> bool:
        memo = _memo(case_law=[_record(ATF), _record(GENEVA)], **fields)
        return any(
            "Délai sans base légale" in w for w in _verify(memo)["warnings"]
        )

    assert not warned(short_answer=told)
    # Another length than the decision's, or no decision cited.
    assert warned(short_answer=told.replace("70", "71"))
    assert warned(short_answer=told.replace(" [S2]", ""))
    # A step of the procedure needs its statute all the same.
    assert warned(
        procedure=[
            {
                "step": "Recours",
                "details": "",
                "deadline": "70 jours",
                "citations": ["S2"],
            }
        ]
    )


def test_counts_and_citation_lists() -> None:
    memo = _memo(
        case_law=[_record(ATF)],
        short_answer="Droit à réparation [L1] [S1] [S7].",
        issues=[_issue("Analyse [S1].", ["L1", "S5", "ATF 143 IV 339"])],
        risks=["Réduction possible [L2]."],
    )
    verification = _verify(memo)
    # short answer 3 ids (2 ok), issue {S1, L1, S5} (2 ok), risk 1.
    assert verification["citations_total"] == 7
    assert verification["citations_verified"] == 5
    assert memo["issues"][0]["citations"] == ["S1", "L1"]
    assert memo["short_answer"] == "Droit à réparation [L1] [S1]."
    assert verification["warnings"][0] == "avertissement antérieur"


def test_unverified_figures_are_marked_in_the_sentence() -> None:
    """Real-data regression: an invented "CHF 7'777" was flagged in the
    warnings but left unmarked in the short answer, with [S1] attached."""
    memo = _memo(
        case_law=[_record(ATF)],
        short_answer=(
            "Le Tribunal fédéral alloue en règle générale CHF 7'777 pour "
            "une telle détention [S1]. Le taux usuel est de 200 fr. par "
            "jour [S1]. La détention a duré 45 jours [S1]."
        ),
        amounts={
            "summary": "",
            "items": [
                {
                    "label": "Tort moral",
                    "value": "CHF 750 par jour",
                    "citations": [],
                    "days": None,
                    "basis": "",
                }
            ],
        },
    )
    text = memo["short_answer"]
    verification = _verify(memo)
    # Reported and counted, never marked inside the prose: a lawyer reads
    # « (montant non vérifié) » next to a plain figure as noise.
    assert memo["short_answer"] == text
    assert memo["amounts"]["items"][0]["value"] == "CHF 750 par jour"
    assert any("CHF 7'777" in w for w in verification["warnings"])
    assert any("CHF 750" in w for w in verification["warnings"])
    assert any("45 jours" in w for w in verification["warnings"])
    assert verification["unverified"] == 3


def test_uncited_statutes_are_dropped_after_writing() -> None:
    from lr_research.memo import drop_uncited_statutes
    from lr_research.model import Plan, PlannedIssue, StatuteEntry

    def entry(source_id: str, from_plan: bool) -> StatuteEntry:
        return StatuteEntry(
            article=ART_429,
            paragraph="",
            letter="",
            relevance="",
            issues=["I1"],
            from_plan=from_plan,
            id=source_id,
        )

    memo = _memo(
        short_answer="Droit à réparation [L1] [L3].",
        issues=[_issue("Analyse.", ["L4"])],
        legal_bases=[{"id": f"L{n}"} for n in range(1, 6)],
    )
    entries = [
        entry("L1", True),
        entry("L2", True),
        entry("L3", False),
        entry("L4", False),
        entry("L5", False),
    ]
    plan = Plan(
        language="fr",
        title="",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=[PlannedIssue("I1", "Droit à réparation")],
        procedure=[],
        evidence=[],
    )
    drop_uncited_statutes(memo, entries, plan)
    # Planned or found by search, an article stays only when the memo
    # cites it (in the text or in a citations list).
    assert [b["id"] for b in memo["legal_bases"]] == ["L1", "L3", "L4"]
    # A search find says which question it serves, not « to be confirmed »:
    # the issue citing it, else the issue it was found for.
    assert memo["legal_bases"][1]["relevance"] == (
        "Citée pour la question « Droit à réparation »."
    )
    assert memo["legal_bases"][2]["relevance"] == (
        "Citée pour la question « Q »."
    )


def _holiday_entry(source_id: str = "L23") -> Any:
    from lr_research.model import StatuteEntry

    return StatuteEntry(
        article=ART_89,
        paragraph="",
        letter="",
        relevance="Procédure de la demande",
        issues=["I1"],
        from_plan=True,
        id=source_id,
        procedural=True,
    )


def test_court_holidays_are_stated_from_the_listed_article() -> None:
    # Research 34 and 45: art. 89 CPP was in the brief, and the memo wrote
    # that the sources did not say whether court holidays apply.
    from lr_research.memo import state_required_steps

    left_open = (
        "Les sources fournies ne permettent pas de déterminer si les féries "
        "judiciaires suspendent les délais du CPP: vérifier le texte "
        "applicable."
    )
    memo = _memo(
        legal_bases=[{"id": "L5"}, {"id": "L23"}],
        issues=[
            _issue(
                f"Le délai court dès la notification [L5]. {left_open} "
                "Pour la LTF, voir l'art. 46 LTF.",
                ["L5"],
            )
        ],
        procedure=[
            {
                "step": "Appel",
                "details": f"Annonce dans les 10 jours [L5]. {left_open}",
                "deadline": "10 jours",
                "trigger": "notification",
                "authority": "",
                "citations": ["L5"],
            }
        ],
        gaps=[
            "Les textes fournis ne déterminent pas les féries applicables "
            "aux délais du CPP.",
            "Revenus à documenter.",
        ],
    )
    state_required_steps(memo, [_holiday_entry()], "fr")
    assert memo["issues"][0]["analysis"] == (
        "Le délai court dès la notification [L5]. Pour la LTF, voir l'art. "
        "46 LTF."
    )
    assert memo["procedure"][0]["details"] == "Annonce dans les 10 jours [L5]."
    assert memo["gaps"] == ["Revenus à documenter."]
    assert memo["procedure"][-1] == {
        "step": "Féries judiciaires",
        "details": "Art. 89 al. 2 CPP : « La procédure pénale ne connaît pas "
        "de féries » [L23]",
        "deadline": "",
        "deadline_short": "",
        "trigger": "",
        "authority": "",
        "citations": ["L23"],
    }


def test_court_holidays_already_stated_are_left_alone() -> None:
    from lr_research.memo import state_required_steps

    stated = "La procédure pénale ne connaît pas de féries judiciaires [L23]."
    rule = (
        "Selon les dispositions de la LTF, les délais ne courent pas pendant "
        "les féries [L28]."
    )
    memo = _memo(
        legal_bases=[{"id": "L23"}],
        procedure=[
            {
                "step": "Délais",
                "details": f"{stated} {rule}",
                "deadline": "",
                "trigger": "",
                "authority": "",
                "citations": [],
            }
        ],
    )
    state_required_steps(memo, [_holiday_entry()], "fr")
    assert len(memo["procedure"]) == 1
    assert memo["procedure"][0]["details"] == f"{stated} {rule}"


def test_court_holidays_left_open_stay_without_their_article() -> None:
    # Without an article stating them, saying the sources leave court
    # holidays open is the honest answer.
    from lr_research.memo import state_required_steps

    left_open = (
        "Les sources ne permettent pas de déterminer si les féries "
        "suspendent les délais."
    )
    memo = _memo(legal_bases=[{"id": "L5"}], gaps=[left_open])
    state_required_steps(memo, [_holiday_entry("L23")], "fr")
    assert memo["gaps"] == [left_open]
    assert memo["procedure"] == []


def _procedural_entry(article: Any, source_id: str) -> Any:
    from lr_research.model import StatuteEntry

    return StatuteEntry(
        article=article,
        paragraph="",
        letter="",
        relevance="Procédure de la demande",
        issues=["I1"],
        from_plan=True,
        id=source_id,
        procedural=True,
    )


def test_a_remedy_step_left_open_gets_its_article() -> None:
    # Research 46: art. 396 CPP listed, and the objection step said the
    # sources give no time limit.
    from lr_research.memo import state_required_steps

    memo = _memo(
        legal_bases=[{"id": "L4"}],
        procedure=[
            {
                "step": "Recours contre l'ordonnance de classement",
                "details": "Contester le refus d'indemnité devant la Chambre "
                "pénale de recours. Le délai ne figure pas dans les sources "
                "fournies.",
                "deadline": "à confirmer",
                "trigger": "notification de l'ordonnance",
                "authority": "Chambre pénale de recours",
                "citations": [],
            },
            {
                "step": "Recours au Tribunal fédéral",
                "details": "Recours en matière pénale.",
                "deadline": "",
                "trigger": "",
                "authority": "Tribunal fédéral",
                "citations": [],
            },
        ],
    )
    state_required_steps(memo, [_procedural_entry(ART_396, "L4")], "fr")
    objection, federal = memo["procedure"]
    assert objection["details"] == (
        "Contester le refus d'indemnité devant la Chambre pénale de recours. "
        "Art. 396 al. 1 CPP : « Le recours contre les décisions notifiées » "
        "[L4]"
    )
    assert objection["deadline"] == ""
    assert objection["trigger"] == "notification de l'ordonnance"
    assert objection["citations"] == ["L4"]
    assert federal["details"] == "Recours en matière pénale."


def test_a_missing_step_is_added_in_its_place() -> None:
    # Research 47: art. 429 and 399 CPP listed, no step on the claim or the
    # appeal; the claim comes first, the appeal last.
    from lr_research.memo import state_required_steps

    writers = {
        "step": "Audience",
        "details": "Plaider l'indemnité [S1].",
        "deadline": "",
        "trigger": "",
        "authority": "",
        "citations": ["S1"],
    }
    memo = _memo(
        legal_bases=[{"id": "L1"}, {"id": "L6"}, {"id": "L7"}],
        procedure=[dict(writers)],
    )
    state_required_steps(
        memo,
        [
            _procedural_entry(ART_429, "L1"),
            _procedural_entry(ART_430, "L6"),
            _procedural_entry(ART_89, "L7"),
        ],
        "fr",
    )
    assert [step["step"] for step in memo["procedure"]] == [
        "Faire valoir les prétentions en indemnisation",
        "Audience",
        "Féries judiciaires",
    ]
    assert memo["procedure"][0]["details"] == (
        "Art. 429 al. 2 CPP : « L'autorité pénale examine d'office les "
        "prétentions du prévenu. » [L1]"
    )
    assert memo["procedure"][1] == writers


def test_an_article_the_procedure_cites_adds_no_step() -> None:
    from lr_research.memo import state_required_steps

    step = {
        "step": "Recours",
        "details": "Dans les dix jours [L4].",
        "deadline": "10 jours",
        "trigger": "notification",
        "authority": "",
        "citations": ["L4"],
    }
    memo = _memo(legal_bases=[{"id": "L4"}], procedure=[dict(step)])
    state_required_steps(memo, [_procedural_entry(ART_396, "L4")], "fr")
    assert memo["procedure"] == [step]


ART_336B_OR = StatuteArticle(
    sr="220",
    act_abbr="OR",
    act_title="Obligationenrecht",
    lang="de",
    article="336b",
    heading="Sanktionen",
    text=(
        "1 Wer gestützt auf Artikel 336 und 336a eine Entschädigung geltend "
        "machen will, muss gegen die Kündigung längstens bis zum Ende der "
        "Kündigungsfrist beim Kündigenden schriftlich Einsprache erheben.\n"
        "2 Ist die Einsprache gültig erfolgt und einigen sich die Parteien "
        "nicht über die Fortsetzung des Arbeitsverhältnisses, so kann die "
        "Partei, der gekündigt worden ist, ihren Anspruch auf Entschädigung "
        "geltend machen. Wird nicht innert 180 Tagen nach Beendigung des "
        "Arbeitsverhältnisses eine Klage anhängig gemacht, ist der Anspruch "
        "verwirkt."
    ),
    url="https://www.fedlex.admin.ch/eli/cc/27/317_321_377/de#art_336_b",
    paragraphs=(
        StatuteParagraph("1", "Wer gestützt auf Artikel 336 und 336a"),
        StatuteParagraph("2", "Ist die Einsprache gültig erfolgt"),
    ),
)


@pytest.mark.parametrize(
    ("question", "stated"),
    [
        # rep36/G8 (production): a fall on an icy staircase got the step
        # « Einsprache gegen die Kündigung » quoting art. 336b OR.
        (
            "Unsere Klientin stürzte im Januar auf einer unbeleuchteten, "
            "vereisten Aussentreppe eines Mehrfamilienhauses, als sie eine "
            "Freundin besuchte, und brach sich das Handgelenk (drei Monate "
            "Lohnausfall). Haftet die Eigentümerin, und was ist zu beachten?",
            False,
        ),
        (
            "Unser Mandant (Lagerist, 8 Dienstjahre, Monatslohn CHF 5'600) "
            "wurde am 3. März fristlos entlassen. Welche Ansprüche hat er?",
            True,
        ),
    ],
)
def test_the_objection_to_a_dismissal_needs_a_dismissal(
    question: str, stated: bool
) -> None:
    from lr_research.memo import state_required_steps

    memo = _memo(legal_bases=[{"id": "L26"}])
    state_required_steps(
        memo,
        [_procedural_entry(ART_336B_OR, "L26")],
        "de",
        question=question,
    )
    steps = [step["step"] for step in memo["procedure"]]
    expected = ["Einsprache gegen die Kündigung und Klage auf Entschädigung"]
    assert steps == (expected if stated else [])


@pytest.mark.parametrize(
    ("sentence", "left_open"),
    [
        ("Le délai ne figure pas dans les sources fournies.", True),
        ("Les sources fournies ne donnent pas ce délai.", True),
        ("Die Frist steht nicht in den Quellen.", True),
        ("Il termine non figura nelle fonti fornite.", True),
        ("The time limit is not in the sources provided.", True),
        ("Le recours est motivé et adressé dans les dix jours [L4].", False),
    ],
)
def test_a_sentence_saying_the_sources_leave_a_point_open(
    sentence: str, left_open: bool
) -> None:
    from lr_research.memo import _says_left_open

    assert _says_left_open(sentence) is left_open


@pytest.mark.parametrize(
    ("sentence", "left_open"),
    [
        ("Die Quellen regeln nicht, ob Gerichtsferien gelten.", True),
        (
            "I testi forniti non precisano se valgono le ferie giudiziarie.",
            True,
        ),
        ("The sources do not say whether court holidays apply.", True),
        ("Im Strafverfahren gibt es keine Gerichtsferien [L23].", False),
        (
            "Nel procedimento penale non vi sono ferie giudiziarie [L23].",
            False,
        ),
        (
            "Selon les dispositions de la LTF, les délais ne courent pas "
            "pendant les féries [L28].",
            False,
        ),
    ],
)
def test_court_holidays_left_open_in_each_language(
    sentence: str, left_open: bool
) -> None:
    from lr_research.memo import _left_open

    assert _left_open(sentence) is left_open


def test_procedural_articles_stay_listed_uncited() -> None:
    # Research 45: the writer cited neither art. 399 nor art. 89 CPP, both
    # added by the engine for the procedure; dropped, the memo gave no
    # appeal time limit and no word on court holidays.
    from lr_research.memo import drop_uncited_statutes
    from lr_research.model import Plan, PlannedIssue, StatuteEntry

    def entry(source_id: str, procedural: bool) -> StatuteEntry:
        return StatuteEntry(
            article=ART_429,
            paragraph="",
            letter="",
            relevance="Procédure de la demande",
            issues=["I1"],
            from_plan=True,
            id=source_id,
            procedural=procedural,
        )

    memo = _memo(
        short_answer="Droit à réparation [L1].",
        legal_bases=[
            {"id": "L1", "relevance": "Procédure de la demande"},
            {"id": "L2", "relevance": "Procédure de la demande"},
            {"id": "L3", "relevance": "Procédure de la demande"},
        ],
    )
    plan = Plan(
        language="fr",
        title="",
        facts="",
        assumptions=[],
        missing_facts=[],
        issues=[PlannedIssue("I1", "Droit à réparation")],
        procedure=[],
        evidence=[],
    )
    drop_uncited_statutes(
        memo, [entry("L1", False), entry("L2", True), entry("L3", False)], plan
    )
    assert [b["id"] for b in memo["legal_bases"]] == ["L1", "L2"]
    assert memo["legal_bases"][1]["relevance"] == "Procédure de la demande"


# What verification counts ---------------------------------------------------------


def test_removed_counts_each_removal_not_each_distinct_warning() -> None:
    # Audit W7: two sentences removed for the same unknown « ATF 999 IV 1 »
    # gave one warning and ``removed`` 1.
    memo = _memo(
        case_law=[_record(ATF), _record(GENEVA), _record(ECHR)],
        short_answer=(
            "La réparation est due [L1]. Selon l'ATF 999 IV 1 [S1], le taux "
            "est de 500 fr. par jour. L'ATF 999 IV 1 [S1] exclut toute "
            "réduction."
        ),
    )
    verification = _verify(memo)

    assert memo["short_answer"] == "La réparation est due [L1]."
    removed = [w for w in verification["warnings"] if "ATF 999 IV 1" in w]
    assert len(removed) == 1
    assert verification["removed"] == 2


def test_removed_counts_an_unknown_marker_once_per_text() -> None:
    # The same unknown [S99] in two texts is two removals; in one unit's
    # text and its citations list, one.
    memo = _memo(
        case_law=[_record(ATF), _record(GENEVA), _record(ECHR)],
        short_answer="La réparation est due [L1] [S99].",
        risks=["L'indemnité peut être réduite [L2] [S99]."],
        issues=[_issue("La réparation est due [L1] [S99].", ["L1", "S99"])],
    )
    verification = _verify(memo)

    assert "S99" not in memo["short_answer"] + memo["risks"][0]
    assert memo["issues"][0]["citations"] == ["L1"]
    assert sum("S99" in w for w in verification["warnings"]) == 1
    assert verification["removed"] == 3


def test_reader_counts_what_the_reading_stage_extracted() -> None:
    # Audit 5-F « quotes ok »: the reader blanks the quotes it cannot find,
    # so quotes_verified / quotes_total is 100 % by construction. The
    # reader's own drops make the denominator.
    read = {
        **_record(ATF),
        "quote": "taux de 200 fr. par jour",
        "quote_verified": True,
        "points": [
            {"rule": "r", "quote": "q", "pinpoint": "", "quote_verified": True}
        ]
        * 2,
        "amounts": [
            {
                "amount": 300.0,
                "currency": "CHF",
                "unit": "total",
                "kind": "costs",
                "context": "frais de procédure",
            }
        ],
    }
    memo = _memo(case_law=[read, _record(GENEVA), _record(ECHR)])
    verify_memo(
        memo,
        VerificationInput(
            language="fr",
            index=_index(),
            issue_status={},
            grounds=Grounds(
                money=frozenset(), days=frozenset(), question=frozenset()
            ),
            warnings=[],
            reader_dropped=3,
        ),
    )
    verification = memo["verification"]

    assert verification["quotes_total"] == verification["quotes_verified"]
    assert verification["reader_verified"] == 4
    assert verification["reader_total"] == 7
    assert verification["removed"] == 3


def _article(sr: str, abbr: str, article: str, *paragraphs: str) -> Any:
    return StatuteArticle(
        sr=sr,
        act_abbr=abbr,
        act_title="",
        lang="fr",
        article=article,
        heading="",
        text="\n".join(f"{n} {t}" for n, t in enumerate(paragraphs, 1)),
        url="",
        paragraphs=tuple(
            StatuteParagraph(str(n), text)
            for n, text in enumerate(paragraphs, 1)
        ),
    )


@pytest.mark.parametrize(
    ("article", "title"),
    [
        # Every branch's remedy, not only the criminal one: a listed
        # article that sets a time limit gives its step.
        (
            _article(
                "272",
                "CPC",
                "62",
                "L'instance est introduite par le "
                "dépôt de la requête de conciliation.",
            ),
            "Introduire l'instance (requête de conciliation) dans le délai",
        ),
        (
            _article(
                "272", "CPC", "311", "L'appel est introduit dans les 30 jours."
            ),
            "Appel contre le jugement",
        ),
        (
            _article(
                "281.1",
                "LP",
                "17",
                "Plainte possible.",
                "La plainte doit être déposée dans les dix jours.",
            ),
            "Plainte à l'autorité de surveillance",
        ),
        (
            _article("281.1", "LP", "74", "Opposition dans les dix jours."),
            "Opposition au commandement de payer",
        ),
        (
            _article(
                "830.1", "LPGA", "52", "Opposition dans les trente jours."
            ),
            "Opposition à la décision de l'assureur",
        ),
        (
            _article(
                "172.021",
                "PA",
                "50",
                "Le recours doit être déposé dans les 30 jours.",
            ),
            "Recours contre la décision",
        ),
    ],
)
def test_every_branch_s_remedy_is_stated_from_its_article(
    article: Any, title: str
) -> None:
    from lr_research.memo import state_required_steps

    memo = _memo(legal_bases=[{"id": "L7"}], procedure=[])
    state_required_steps(memo, [_procedural_entry(article, "L7")], "fr")
    assert [step["step"] for step in memo["procedure"]] == [title]
    assert memo["procedure"][0]["citations"] == ["L7"]
    assert article.paragraphs[-1].text in memo["procedure"][0]["details"]


def test_the_writer_s_conciliation_step_gets_art_62_cpc() -> None:
    # Audit of research 218: the 180 days of art. 336b CO are met by the
    # conciliation request (art. 62 CPC); the writer's step on it quotes it.
    from lr_research.memo import state_required_steps

    step = {
        "step": "Requête de conciliation",
        "details": "Déposer la requête au tribunal.",
        "deadline": "",
        "trigger": "",
        "authority": "",
        "citations": [],
    }
    memo = _memo(legal_bases=[{"id": "L3"}], procedure=[step])
    article = _article(
        "272",
        "CPC",
        "62",
        "L'instance est introduite par le dépôt de la "
        "requête de conciliation.",
    )
    state_required_steps(memo, [_procedural_entry(article, "L3")], "fr")
    assert len(memo["procedure"]) == 1
    assert "requête de conciliation" in memo["procedure"][0]["details"]
    assert "[L3]" in memo["procedure"][0]["details"]


def _figures(text: str, language: str = "fr", **more: Any) -> dict[str, Any]:
    memo = _memo(short_answer=text, case_law=[_record(ATF)])
    verify_memo(
        memo,
        VerificationInput(
            language=language,
            index=_index(),
            issue_status={},
            grounds=Grounds(
                money=frozenset({200.0}),
                days=frozenset({137.0}),
                question=frozenset({14.0}),
                **more,
            ),
            warnings=[],
        ),
    )
    return memo


@pytest.mark.parametrize(
    ("language", "text", "flagged"),
    [
        # Art. 396 CPP [L3]: ten days.
        ("de", "Innert der 30-tägigen Beschwerdefrist handeln [L3].", True),
        ("de", "Innert der 10-tägigen Beschwerdefrist handeln [L3].", False),
        ("de", "Beschwerde innert vierzehn Tagen erheben [L3].", True),
        ("en", "The 30-day time limit applies here too [L3].", True),
        ("en", "The appeal is filed within fourteen days [L3].", True),
        ("en", "The appeal is filed within ten days [L3].", False),
        ("it", "Il reclamo va presentato entro undici giorni [L3].", True),
        (
            "fr",
            "Recours dans les 10 jours, puis dans les 90 jours [L3].",
            True,
        ),
        # Another duration of the sentence is the question's.
        (
            "fr",
            "Après 14 ans de séjour, le délai est de dix jours [L3].",
            False,
        ),
        (
            "de",
            "Innert 10 Tagen seit der Eröffnung vom 3. März 2025 ist "
            "Beschwerde zu erheben [L3].",
            False,
        ),
        # A duration told is no time limit.
        (
            "fr",
            "Dans les affaires comparables, 137 jours ont été indemnisés "
            "[S1].",
            False,
        ),
        (
            "en",
            "Detention within the meaning of the case law lasted 137 days "
            "[S1].",
            False,
        ),
    ],
)
def test_every_time_limit_is_the_statutes(
    language: str, text: str, flagged: bool
) -> None:
    report = _figures(text, language)["verification"]
    assert bool(report["warnings"]) is flagged, report["warnings"]


def test_a_sum_is_grounded_in_its_own_currency() -> None:
    def warned(text: str, **more: Any) -> bool:
        return bool(_figures(text, **more)["verification"]["warnings"])

    assert warned("La cliente peut réclamer USD 90'000 [S1].")
    assert warned("La cliente peut réclamer EUR 200 [S1].")
    assert not warned("La cliente peut réclamer CHF 200 [S1].")
    euros = frozenset({("EUR", 200.0)})
    assert not warned("La cliente peut réclamer EUR 200 [S1].", foreign=euros)


def test_a_removed_sentence_goes_alone_and_whole() -> None:
    assert (
        _figures(
            "Die Entschädigung vom 15. Mai 2024 ist nach BGE 999 IV 1 "
            "geschuldet.",
            "de",
        )["short_answer"]
        == ""
    )
    kept = "Le montant journalier alloué est de 200 fr."
    memo = _figures(f"{kept} Selon l'ATF 999 IV 1, il est doublé.")
    assert memo["short_answer"] == kept


@pytest.mark.parametrize(
    "name", ["A-1234/2019", "E-1234/2018", "6B 9999/2020", "6B_9999/2020"]
)
def test_an_unretrieved_docket_is_removed_in_every_shape(name: str) -> None:
    memo = _figures(f"Selon l'arrêt {name}, la réparation est due [S1].")
    assert memo["short_answer"] == ""


def test_a_pinpoint_after_the_date_is_checked_and_the_date_kept() -> None:
    memo = _figures("L'ATF 143 IV 339 du 8 juin 2017 consid. 99.9 l'admet.")
    assert memo["short_answer"] == "L'ATF 143 IV 339 du 8 juin 2017 l'admet."
    (cited,) = find_decision_citations(
        "Urteil 2C_1/2020 vom 3. März 2021 E. 2.1 und 2.3"
    )
    assert cited.pinpoint == "E. 2.1 und 2.3"


@pytest.mark.parametrize(
    ("text", "listed"),
    [
        ("Si la date manque, le congé est nul de plein droit.", True),
        (
            "Les éléments constitutifs font défaut et la procédure doit être "
            "classée.",
            True,
        ),
        (
            "Lorsque le dommage ne peut être chiffré, le juge le fixe en "
            "équité.",
            True,
        ),
        (
            "Il est impossible de déterminer le dommage, de sorte que "
            "l'indemnité est exclue.",
            True,
        ),
        ("Das Datum fehlt, weshalb die Kündigung nichtig ist.", True),
        ("Fehlt das Datum, haftet der Arbeitgeber trotzdem voll.", True),
        ("If the document is missing, the termination is void.", True),
        ("Se manca la data, la disdetta è nulla e senza effetto.", True),
        # The file's own gaps, as real memos write them.
        (
            "L'année manquant, il est impossible de dire si ce délai est "
            "encore ouvert.",
            False,
        ),
        (
            "Les dates et le stade de la procédure ne permettent pas de "
            "déterminer si les délais sont encore ouverts.",
            False,
        ),
        (
            "Le salaire n'est pas connu, de sorte que le montant ne peut "
            "être chiffré.",
            False,
        ),
        (
            "Eine Zustellung und damit der Fristablauf sind nicht bekannt.",
            False,
        ),
    ],
)
def test_a_rule_on_missing_data_is_an_assertion(
    text: str, listed: bool
) -> None:
    report = _figures(text)["verification"]
    assert bool(report["unsupported_statements"]) is listed
