"""Tests of the subsequent-history heuristic on trimmed real decisions."""

from __future__ import annotations

from lr_legal import AppealOutcome, appeal_ruling
from lr_legal.appeal_history import decision_header, operative_part

FR = (
    "Arrêt du 24 juin 2025 IIe Cour de droit pénal Composition MM. et Mme "
    "les Juges fédéraux Abrecht, Président, Koch et Hofmann. Participants à "
    "la procédure A.________, recourant, contre Ministère public de la "
    "République et canton de Neuchâtel, intimé. Objet Ordonnance de "
    "classement (indemnisation), recours contre l'arrêt rendu le 22 janvier "
    "2024 par l'Autorité de recours en matière pénale du Tribunal cantonal "
    "de la République et canton de Neuchâtel (ARMP.2023.167/sk). Faits : "
    "A. Par ordonnance du 5 octobre 2023, le ministère public a classé la "
    "procédure. Le recours de A.________ (ARMP.2023.167) a été rejeté. "
    "Considérant en droit : 1. Le recours est recevable. "
    "Par ces motifs, le Tribunal fédéral prononce : {ruling} 2. Les frais "
    "judiciaires, arrêtés à 1'200 fr., sont mis à la charge du recourant. "
    "3. Le présent arrêt est communiqué aux parties. Lausanne, le 24 juin "
    "2025 Au nom de la IIe Cour de droit pénal"
)
DE = (
    "Urteil vom 7. September 2022 Strafrechtliche Abteilung Besetzung "
    "Bundesrichterin Jacquemoud-Rossari, Präsidentin. Verfahrensbeteiligte "
    "A.________, Beschwerdeführer, gegen Oberstaatsanwaltschaft des Kantons "
    "Schwyz, Beschwerdegegnerin. Gegenstand Entschädigung, Genugtuung "
    "(Einstellung), Beschwerde gegen die Verfügung des Kantonsgerichts "
    "Schwyz, Kantonsgerichtsvizepräsident, vom 29. September 2021 (GPR 2021 "
    "8). Sachverhalt: A. Die Staatsanwaltschaft stellte das Verfahren ein. "
    "Erwägungen: 1. Die Beschwerde ist zulässig. Demnach erkennt das "
    "Bundesgericht: {ruling} 2. Das Gesuch des Beschwerdeführers um "
    "unentgeltliche Rechtspflege wird abgewiesen. 3. Dieses Urteil wird den "
    "Parteien schriftlich mitgeteilt. Lausanne, 7. September 2022 Im Namen "
    "der Strafrechtlichen Abteilung"
)


def test_dismissed() -> None:
    text = FR.format(
        ruling="1. Le recours est rejeté dans la mesure où il est recevable."
    )
    ruling = appeal_ruling(text, ["ARMP.2023.167"], "2024-01-22")
    assert ruling is not None
    assert ruling.outcome == AppealOutcome.DISMISSED
    assert ruling.passage == (
        "1. Le recours est rejeté dans la mesure où il est recevable."
    )


def test_set_aside() -> None:
    text = FR.format(
        ruling="1. Le recours est admis, l'arrêt attaqué est annulé et la "
        "cause est renvoyée à l'autorité cantonale pour nouvelle décision."
    )
    ruling = appeal_ruling(text, ["ARMP.2023.167"], "2024-01-22")
    assert ruling is not None
    assert ruling.outcome == AppealOutcome.SET_ASIDE


def test_partly_set_aside() -> None:
    text = DE.format(
        ruling="1. Die Beschwerde wird teilweise gutgeheissen. Die Verfügung "
        "des Kantonsgerichts Schwyz vom 29. September 2021 (GPR 2021 8) wird "
        "aufgehoben und die Sache an die Vorinstanz zurückgewiesen."
    )
    ruling = appeal_ruling(text, ["GPR 2021 8"], "2021-09-29")
    assert ruling is not None
    assert ruling.outcome == AppealOutcome.PARTLY_SET_ASIDE
    # The legal-aid request is not about the appeal; a date is not a
    # sentence end.
    assert ruling.passage.startswith("1. Die Beschwerde wird teilweise")
    assert "zurückgewiesen." in ruling.passage
    assert "Rechtspflege" not in ruling.passage


def test_allowed_and_dismissed_in_part() -> None:
    text = FR.format(
        ruling="1. Le recours est admis. L'arrêt attaqué est réformé en ce "
        "sens qu'une indemnité de 200 fr. est allouée. Pour le surplus, le "
        "recours est rejeté."
    )
    ruling = appeal_ruling(text, ["ARMP.2023.167"], "2024-01-22")
    assert ruling is not None
    assert ruling.outcome == AppealOutcome.PARTLY_SET_ASIDE


def test_italian() -> None:
    text = (
        "Sentenza del 28 agosto 2014 Corte di diritto penale. Oggetto "
        "Truffa, ricorso contro la sentenza emanata il 23 gennaio 2013 dalla "
        "Corte di appello e di revisione penale del Cantone Ticino "
        "(17.2012.45). Fatti: A. Il pretore ha condannato. Per questi "
        "motivi, il Tribunale federale pronuncia: 1. Il ricorso è "
        "parzialmente accolto. La sentenza impugnata è annullata. 2. Le "
        "spese sono poste a carico del ricorrente. Losanna, 28 agosto 2014"
    )
    ruling = appeal_ruling(text, ["17.2012.45"], "2013-01-23")
    assert ruling is not None
    assert ruling.outcome == AppealOutcome.PARTLY_SET_ASIDE


def test_another_decision_of_the_same_procedure_is_not_named() -> None:
    # A Geneva procedure number is shared by every decision taken in it:
    # the appeal is against the decision of 7 December 2023 only.
    text = FR.replace(
        "rendu le 22 janvier 2024 par l'Autorité de recours en matière "
        "pénale du Tribunal cantonal de la République et canton de Neuchâtel "
        "(ARMP.2023.167/sk)",
        "de la Cour de justice de la République et canton de Genève, Chambre "
        "pénale d'appel et de révision, du 7 décembre 2023 (P/14384/2021 "
        "AARP/454/2023)",
    ).format(ruling="1. Le recours est rejeté.")
    assert appeal_ruling(text, ["P/14384/2021"], "2023-05-02") is None
    ruling = appeal_ruling(text, ["P/14384/2021"], "2023-12-07")
    assert ruling is not None
    assert ruling.outcome == AppealOutcome.DISMISSED


def test_a_citation_outside_the_appeal_clause_is_not_an_appeal() -> None:
    text = FR.replace("(ARMP.2023.167/sk)", "(ARMP.2023.999/sk)").format(
        ruling="1. Le recours est rejeté."
    )
    # ARMP.2023.167 is cited in the facts, not appealed against.
    assert appeal_ruling(text, ["ARMP.2023.167"], "2024-01-22") is None
    assert appeal_ruling(text, ["ARMP.2023"], "2024-01-22") is None


def test_no_operative_words_no_ruling() -> None:
    text = FR.format(ruling="1. La cause est rayée du rôle.")
    assert appeal_ruling(text, ["ARMP.2023.167"], "2024-01-22") is None
    assert appeal_ruling(FR, ["ARMP.2023.167"], "") is None


def test_parts() -> None:
    text = DE.format(ruling="1. Die Beschwerde wird abgewiesen.")
    assert decision_header(text).endswith("(GPR 2021 8). ")
    assert operative_part(text).startswith(" 1. Die Beschwerde")
    assert "Im Namen" not in operative_part(text)
    assert decision_header("Pas de faits ici.") == ""
    assert operative_part("Pas de dispositif.") == ""
    # A reference to an item of the operative part is not its heading.
    assert operative_part("Die Dispositiv-Ziffer 3 wird aufgehoben.") == ""
