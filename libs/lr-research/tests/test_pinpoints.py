"""The pinpoints checked one by one against 8 memos (2026-12-29): a wrapped
citation taken for a heading, a sub-heading left out, the appeal
instructions, a considérant left out of the ATF, a sum's considérant."""

from __future__ import annotations

import pytest

from lr_contracts.research import CaseLawHit
from lr_research.citations import find_decision_citations
from lr_research.model import Candidate
from lr_research.pinpoints import (
    check_pinpoint,
    cites_considerant,
    considerant_of_amount,
    considerant_of_sums,
    split_pinpoint,
)
from lr_research.reading import _Evidence
from lr_research.text import heading_before, heading_found
from lr_research.verifying import (
    DecisionSource,
    SourceIndex,
    _Log,
    check_text,
)

NBSP = "\N{NO-BREAK SPACE}"
DASH = "\N{EN DASH}"


def _heading(text: str, needle: str) -> str:
    return heading_before(text, text.index(needle), paragraphs=False)


# Headings ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("wrapped", "number"),
    [
        ("(sentenza 5A_208/2020 del 26 agosto 2020 consid.\n2.1 con", "2.1"),
        ("(TF 4A_19/2016 du 2 mai 2017 consid. \n2.2 ; TF", "2.2"),
        ("(BGE 132 III 321 Erw.\n5a hiervor", "5a"),
        ("(Urteil 4A_1/2020 vom 3. März 2020 E.\n2.3 mit Hinweis", "2.3"),
    ],
)
def test_a_citation_wrapped_before_its_number_is_no_heading(
    wrapped: str, number: str
) -> None:
    # 11.2019.36 and CACI 25 janvier 2023/29: the quotes after it were
    # pinned to « consid. 2.1 », « consid. 2.3 ».
    text = f"\n8. Premier point {wrapped} ...).\n\nLa règle est claire.\n"
    assert _heading(text, "La règle") == "8"
    assert not heading_found(number, text)


def test_a_heading_under_a_line_ending_on_an_initial_is_a_heading() -> None:
    text = "\n1. Recours formé par E.\n2.1 Le recourant se plaint.\n"
    assert _heading(text, "Le recourant") == "2.1"


def test_a_quote_opening_with_its_own_heading_is_under_it() -> None:
    # ATF 148 III 215: « 3.1.5 Conformément à … » was pinned to 3.1.4.
    text = "\n3.1.4 Le motif du congé.\n\n    3.1.5 Conformément à la règle\n"
    assert _heading(text, "3.1.5 Conf") == "3.1.5"


OLD = (
    "\nConsidérant :\n\n2. a) Le principe.\n\nb) En l'espèce, le congé est "
    "valable.\n\n3. L'indemnité est due aux conditions suivantes :\na) une "
    "faute ;\nb) un dommage.\nElle est refusée.\n"
)
TICINO = (
    f"\n{NBSP * 9} 8.{NBSP} Controverso\nè il reddito.\n\n{NBSP * 9} a){NBSP} "
    f"Per\nl'appellante no.\n\n{NBSP * 7} b){NBSP} Riguardo all'obbligo.\n"
)
GRAUBUENDEN = (
    "\n4a. Der Umstand genügt nicht.\n\nb/aa. Die Berufungsklägerinnen "
    "bestreiten.\n\nb/bb. Betrachtet man die Rampe, so fehlt ein Handlauf.\n"
    "\n5. Der Schaden.\n"
)


@pytest.mark.parametrize(
    ("text", "needle", "expected"),
    [
        (OLD, "Le principe", "2a"),
        (OLD, "En l'espèce", "2b"),
        (OLD, "b) En l'espèce", "2b"),
        (OLD, "Elle est refusée", "3"),
        (TICINO, "Riguardo", "8b"),
        (GRAUBUENDEN, "Der Umstand", "4a"),
        (GRAUBUENDEN, "Betrachtet", "4b"),
        (GRAUBUENDEN, "Der Schaden", "5"),
        # A letter out of order: the considérant alone is sure.
        ("\n2. Texte.\n\na) Un.\n\nd) Quatre.\n", "Quatre", "2"),
    ],
)
def test_the_sub_heading_of_an_older_decision_is_given(
    text: str, needle: str, expected: str
) -> None:
    assert _heading(text, needle) == expected
    assert heading_found(expected, text)


def test_a_considerant_headed_with_its_first_letter_is_found() -> None:
    assert heading_found("4", GRAUBUENDEN)
    assert heading_found("4b", GRAUBUENDEN)
    assert not heading_found("4c", GRAUBUENDEN)


GENEVA = (
    "EN FAIT\n\nA. L'employé a été licencié.\n\nEN DROIT\n\n1. L'appel est "
    "recevable.\n\n2. Le droit d'accès est limité aux données de l'intimé."
    "\n\nPAR CES MOTIFS,\n\nLa Chambre civile :\n\nRejette l'appel.\n\n"
    "Le recours doit être formé dans les trente jours qui suivent la "
    "notification de l'expédition complète de l'arrêt attaqué.\n"
)


def test_the_appeal_instructions_are_in_no_considerant() -> None:
    # 10 of 505 rules were pinned to the last considérant before them.
    hit = CaseLawHit(
        source="ge",
        level="cantonal",
        court="Cour de justice",
        record_key="k",
        citation="ACJC/1/2025",
        title="",
        summary="",
        score=1.0,
        decision_date="2025-01-01",
        language="fr",
        url="",
        canton="GE",
    )
    evidence = _Evidence(GENEVA, Candidate(hit=hit, order=0))
    quote = "Le recours doit être formé dans les trente jours qui suivent"
    assert evidence.quote(quote) == (quote, "")
    assert evidence.quote("Le droit d'accès est limité aux données")[1] == (
        "consid. 2"
    )


# Lists of numbers --------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "pinpoint"),
    [
        ("ATF 144 III 481 consid. 4.7.6, 4.7.9 e 4.9.4 [S1]", "4.9.4"),
        (f"BGE 139 I 16 E. 2.2.1 und 3.1{DASH}3.2 [S6]", f"3.1{DASH}3.2"),
        ("ATF 123 III 306 consid. 3b/aa und 5b [S9]", "5b"),
        ("BGE 131 III 12 E. 4, 7.1 und 9.5 [S19]", "9.5"),
        ("ATF 135 III 66 consid. 3.1 à 3.4 [S1]", "3.4"),
        # What follows a list is no part of it.
        ("ATF 143 IV 339 consid. 3, 30 jours", "3"),
        ("ATF 143 IV 339 consid. 4.1 et 142 IV 129", "4.1"),
        ("ATF 143 IV 339 consid. 3 et 12.2015.178", "3"),
        ("ATF 143 IV 339 consid. 1.3 et 6B_472/2012", "1.3"),
        ("ATF 143 IV 339 consid. 1.3 et 5 % d'intérêts", "1.3"),
    ],
)
def test_the_whole_list_of_considerants_is_the_pinpoint(
    text: str, pinpoint: str
) -> None:
    assert find_decision_citations(text)[0].pinpoint.endswith(pinpoint)


def test_split_pinpoint() -> None:
    assert split_pinpoint("consid. 4.7.6, 4.7.9 e 5.1-5.2") == (
        "consid. ",
        [("", "4.7.6"), (", ", "4.7.9"), (" e ", "5.1-5.2")],
    )


# The unpublished considérants of an ATF ----------------------------------------

ATF = "\n    2. (...)\n\n    2.1.2 Le taux.\n\n    5.2 Pas de compensation.\n"
JUDGMENT = "\n2.1.2. Le taux.\n\n3.2. La jurisprudence.\n\n5.2. Pas de.\n"


def _check(pinpoint: str, language: str = "fr", inside: bool = False) -> str:
    notes = {"fr": "non publié", "de": "nicht publiziert"}
    return check_pinpoint(
        pinpoint,
        ATF + JUDGMENT,
        published=ATF,
        docket="6B_53/2013",
        note=notes[language],
        language=language,
        in_parenthesis=inside,
    ).text


def test_a_considerant_the_atf_leaves_out_says_so() -> None:
    # 17 pinpoints of 237: « ATF 139 IV 243 consid. 3.2 » is only in
    # 6B_53/2013, no reader of the ATF finds it.
    assert _check("consid. 5.2") == "consid. 5.2"
    assert _check("consid. 3.2") == "consid. 3.2 (6B_53/2013, non publié)"
    assert _check("consid. 3.2", inside=True) == (
        "consid. 3.2, 6B_53/2013, non publié"
    )
    assert _check("E. 3.2 und 5.2", "de") == (
        "E. 5.2 und 3.2 (6B_53/2013, nicht publiziert)"
    )


def test_only_the_wrong_number_of_a_list_goes() -> None:
    checked = check_pinpoint("consid. 2.1.2, 9.9 et 5.2", ATF)
    assert checked.text == "consid. 2.1.2 et 5.2"
    assert checked.dropped == ["9.9"]
    assert check_pinpoint("consid. 2.1.2, 5.2 et 9.9", ATF).text == (
        "consid. 2.1.2 et 5.2"
    )
    assert check_pinpoint("consid. 9.9", ATF).text == ""


def _index() -> SourceIndex:
    return SourceIndex(
        [
            DecisionSource(
                id="S1",
                keys=frozenset({"atf:139:IV:243", "docket:6B:53:2013"}),
                text=ATF + JUDGMENT,
                haystack="",
                level="federal",
                canton="CH",
                published=ATF,
                docket="6B_53/2013",
            ),
            DecisionSource(
                id="S2",
                keys=frozenset({"cant:ACPR20255"}),
                text=AWARD,
                haystack="",
                level="cantonal",
                canton="GE",
            ),
        ],
        [],
    )


AWARD = (
    "\nA. Le Tribunal a alloué CHF 9'000.- au prévenu.\n\nEN DROIT\n\n"
    "3.3. L'indemnité sera fixée à CHF 47'160.- (262 jours à CHF 180.-)."
    "\n\n4.1. Le dommage.\n\n4.2. Le lésé doit prouver le lien de causalité."
    "\n\n5. L'indemnité de CHF 47'160.- porte intérêt à 5 %.\n\n6. La valeur "
    "litigieuse est de CHF 52'000.-.\n"
)


def test_the_memo_and_the_readers_texts_name_the_unpublished_judgment() -> (
    None
):
    index, log = _index(), _Log("fr")
    text = "Le taux est de 200 fr. ATF 139 IV 243 consid. 3.2 [S1] le retient."
    fixed = check_text(text, index, log)
    assert "consid. 3.2 (6B_53/2013, non publié) [S1] le" in fixed
    # Once said, it is not said again.
    assert check_text(fixed, index, log) == fixed
    holding = "Au consid. 3.2, le taux est rappelé (consid. 5.2)."
    assert check_text(holding, index, log, own_id="S1") == (
        "Au consid. 3.2 (6B_53/2013, non publié), le taux est rappelé "
        "(consid. 5.2)."
    )
    rule = "Le taux est de 200 fr. (consid. 3.2)."
    assert check_text(rule, index, log, own_id="S1", pinpointed=True) == rule
    assert not log.warnings


def test_a_pinpoint_of_the_readers_text_the_decision_lacks_goes() -> None:
    index, log = _index(), _Log("fr")
    assert check_text(
        "L'indemnité est due (consid. 8.4).", index, log, own_id="S2"
    ) == ("L'indemnité est due.")
    assert len(log.warnings) == 1
    # « (...) »: 4.1 follows a 4.0 no text has, 3.2 may be left out before
    # 3.3.
    kept = "L'indemnité est due (consid. 3.2)."
    assert check_text(kept, index, log, own_id="S2") == kept


# The considérant of a sum ------------------------------------------------------


def test_the_sums_give_the_pinpoint_when_the_one_cited_has_no_figure() -> None:
    # g1: « ACPR/5/2025 consid. 4.2 accorde CHF 47'160 pour 262 jours ».
    index, log = _index(), _Log("fr")
    text = (
        "ACPR/5/2025 consid. 4.2 [S2] accorde CHF 47'160 pour 262 jours, "
        "soit CHF 180 par jour ; la durée réduit le taux."
    )
    assert "consid. 3.3 [S2]" in check_text(text, index, log)
    assert log.counts == {"warn.pinpoint_moved": 1}


@pytest.mark.parametrize(
    ("clause", "pinpoint"),
    [
        # A figure of the clause is in the considérant cited.
        ("accorde CHF 47'160 pour 262 jours", "consid. 3.3"),
        ("accorde CHF 180 par jour", f"consid. 3{DASH}4"),
        # No sum, or a sum of the facts only: the reasons may be cited.
        ("exige la preuve du dommage", "consid. 4.2"),
        ("confirme CHF 9'000", "consid. 4.2"),
        # Written in two considérants: either could be meant.
        ("accorde CHF 47'160", "consid. 4.2"),
        # The value in dispute is no award.
        ("concerne CHF 52'000", "consid. 4.2"),
        # Not in the decision.
        ("accorde CHF 1'234", "consid. 4.2"),
    ],
)
def test_a_pinpoint_that_may_stand_is_not_moved(
    clause: str, pinpoint: str
) -> None:
    assert considerant_of_sums(clause, pinpoint, [AWARD]) == ""


def test_cites_considerant() -> None:
    assert cites_considerant("consid. 3 et 5b", "3.2.1")
    assert cites_considerant("consid. 3 et 5b", "5b")
    assert cites_considerant("consid. 3 et 5b", "5")
    assert not cites_considerant("consid. 3 et 5b", "5c")
    assert cites_considerant(f"consid. 9{DASH}13", "11a")
    assert not cites_considerant(f"consid. 3.1{DASH}3.4", "3.5")
    assert not cites_considerant("consid. 3", "31")


AWARDS = (
    "EN DROIT\n\n1. Le recours est recevable, la valeur litigieuse étant de "
    "15'000 fr.\n\n3.2. L'employée réclame 40'000 fr. Le premier juge a "
    "alloué 8'000 fr.\n\n3.3. Au vu de la gravité de l'atteinte, un montant "
    "de 15'000 fr. est équitable. Les 8'000 fr. alloués sont insuffisants."
    "\n\nPAR CES MOTIFS,\n\nCondamne l'intimée à verser 15'000 fr. et 1'200 "
    "fr. de dépens."
)


@pytest.mark.parametrize(
    ("amount", "number"),
    [
        (15000, "3.3"),  # not the value in dispute nor the operative part
        (40000, "3.2"),
        (8000, ""),  # two considérants hold it
        (1200, ""),  # the operative part only
        (999, ""),
    ],
)
def test_a_sum_has_the_one_considerant_that_holds_it(
    amount: float, number: str
) -> None:
    assert considerant_of_amount(amount, AWARDS) == number
