"""Tests of normalization, quote matching, sentences, numbers, excerpts."""

from __future__ import annotations

import pytest

from lr_research.i18n import guess_language
from lr_research.text import (
    currency_of,
    durations_by_unit,
    durations_in_days,
    durations_in_months,
    extract_numbers,
    find_days,
    find_money,
    format_number,
    heading_before,
    heading_found,
    match_quote,
    money_values,
    normalize,
    number_word_values,
    percent_values,
    plain_separators,
    query_terms,
    sentence_spans,
    window_spans,
)

SOURCE = (
    "3.1 Selon l'art. 429 al. 1 let. c CPP, le prévenu acquitté a droit à "
    "une réparation du tort moral. En règle\ngénérale, un montant de 200 fr. "
    "par jour en cas de détention injustifiée de courte durée constitue une "
    "indem-\nnité appropriée, dans la mesure où il n\u2019existe pas de "
    "circonstances particulières."
)


def test_normalize_folds_layout_and_typography() -> None:
    assert normalize("  L\u2019indem-\n nité «due»  ") == 'l\'indemnité "due"'
    assert normalize("A\u00adB  C") == "ab c"


def test_exact_quote_is_verified_and_returned_as_in_the_source() -> None:
    match = match_quote(
        "En règle générale, un montant de 200 fr. par jour en cas de "
        "détention injustifiée de courte durée constitue une indemnité "
        "appropriée",
        SOURCE,
    )
    assert match.score == 100.0
    assert match.text == (
        "En règle générale, un montant de 200 fr. par jour en cas de "
        "détention injustifiée de courte durée constitue une indemnité "
        "appropriée"
    )


def test_quote_with_typographic_variants_and_case_is_verified() -> None:
    match = match_quote(
        "« dans la mesure où il n'existe pas de circonstances particulières »",
        SOURCE,
    )
    assert match.score == 100.0
    assert match.text == (
        "dans la mesure où il n\u2019existe pas de circonstances particulières"
    )


def test_elided_quote_matches_each_segment() -> None:
    match = match_quote(
        "le prévenu acquitté a droit à une réparation du tort moral […] un "
        "montant de 200 fr. par jour",
        SOURCE,
    )
    assert match.score == 100.0
    assert " […] " in match.text


def test_slightly_altered_quote_is_a_near_miss() -> None:
    match = match_quote(
        "En règle générale, un montant de 200 francs par jour en cas de "
        "détention injustifiée de courte durée constitue une indemnité "
        "adéquate",
        SOURCE,
    )
    assert 75.0 <= match.score < 100.0


def test_invented_quote_is_not_found() -> None:
    match = match_quote(
        "Le Tribunal fédéral accorde toujours mille francs par jour à toute "
        "personne détenue à tort",
        SOURCE,
    )
    assert match.score < 75.0
    assert match_quote("", SOURCE).score == 0.0
    assert match_quote("une réparation", "").score == 0.0


def test_translated_quote_is_not_found() -> None:
    match = match_quote(
        "As a rule, an amount of CHF 200 per day of unjustified detention "
        "of short duration is appropriate",
        SOURCE,
    )
    assert match.score < 75.0


def split_sentences(text: str) -> list[str]:
    return [text[start:end] for start, end in sentence_spans(text)]


def test_split_sentences_respects_legal_abbreviations() -> None:
    text = (
        "Selon l'art. 429 al. 1 let. c CPP, le prévenu a droit à une "
        "réparation [L1]. Le Tribunal fédéral l'a confirmé (ATF 143 IV 339 "
        "consid. 3.1) [S1]. Nach E. 4.1 gilt dies auch. Reste ouvert.\n"
        "- Point de liste sans renvoi\n## Titre"
    )
    assert split_sentences(text) == [
        "Selon l'art. 429 al. 1 let. c CPP, le prévenu a droit à une "
        "réparation [L1].",
        "Le Tribunal fédéral l'a confirmé (ATF 143 IV 339 consid. 3.1) [S1].",
        "Nach E. 4.1 gilt dies auch.",
        "Reste ouvert.",
        "Point de liste sans renvoi",
        "Titre",
    ]


def test_markers_after_the_period_stay_with_their_sentence() -> None:
    assert split_sentences("Premier point établi. [S1] Second point.") == [
        "Premier point établi. [S1]",
        "Second point.",
    ]


def test_extract_numbers_reads_swiss_formats() -> None:
    values = extract_numbers(
        "CHF 27'000.-, Fr. 1\u2019500.50, 4,5 mois, 14 000 francs, 200.--, 1.000"
    )
    assert {27000.0, 1500.5, 4.5, 14000.0, 200.0, 1.0, 1000.0} <= values


def test_format_number() -> None:
    assert format_number(27000) == "27'000"
    assert format_number(4.5) == "4.5"
    assert format_number(200.0) == "200"


def test_window_spans_centre_on_dense_terms() -> None:
    filler = "Lorem ipsum dolor sit amet. " * 200
    text = (
        filler + "La réparation du tort moral pour la détention provisoire "
        "injustifiée est fixée à 200 fr. par jour. " + filler
    )
    terms = query_terms(["tort moral détention provisoire"])
    assert terms == ["tort", "moral", "detention", "provisoire"]
    spans = window_spans(text, terms, window=400, budget=600)
    assert len(spans) == 1
    [(start, end)] = spans
    assert "200 fr. par jour" in text[start:end]
    assert end - start <= 420
    assert window_spans(text, ["introuvable"], window=400, budget=600) == []


def test_guess_language() -> None:
    assert (
        guess_language(
            "éventuelle indemnisation d'une prostituée qui a fait 4,5 mois de "
            "détention préventive"
        )
        == "fr"
    )
    assert guess_language("Entschädigung für die Untersuchungshaft") == "de"
    assert guess_language("indennità per la carcerazione preventiva") == "it"
    assert guess_language("compensation for the pre-trial detention") == "en"
    assert guess_language("429 CPP") == "fr"


def test_heading_found_only_for_considerant_headings() -> None:
    text = (
        "le recourant se plaint.\n2.1 Selon la jurisprudence (ATF 146 IV 231 "
        "consid. 2.3.1; 143 IV 339 consid. 3.1; arrêt 6B_984/2018 consid. "
        "5.1), le montant est fixé. 2.2 Le Tribunal fédéral confirme.\n"
        "3. Le recours est rejeté. Voir art. 3.4 Le texte.\n45. The Court."
    )
    for number in ("2.1", "2.2", "3", "45"):
        assert heading_found(number, text), number
    for number in ("2.3.1", "3.1", "5.1", "3.4", "7"):
        assert not heading_found(number, text), number


ATF_HEADER = (
    "Urteilskopf\n\n\n139 IV 206\n\n\n28. Extrait de l'arrêt de la Cour de "
    "droit pénal dans la cause X. contre Ministère public de la République "
    "et canton de Genève (recours en matière pénale)\n\n6B_668/2012 du 11 "
    "avril 2013\n\nRegeste\n\nArt. 429 al. 1 CPP.\n\nSachverhalt\n\n    A. Par "
    "jugement du 18 janvier 2012, le Tribunal de police a condamné l'Etat "
    "de Genève à payer à X. la somme de 2'700 fr.\n\nErwägungen\n\nExtrait "
    "des considérants:\n\n    1. Contrairement au tribunal de police, la "
    "cour cantonale a appliqué le CPP.\n"
)


def test_publication_number_of_a_leading_decision_is_no_considerant() -> None:
    """The ``28.`` opening an ATF header is the decision's number in its
    volume, not consid. 28 (found end to end on BGE 139 IV 206)."""
    facts = ATF_HEADER.index("Par jugement")
    reasons = ATF_HEADER.index("Contrairement")
    assert heading_before(ATF_HEADER, facts, paragraphs=False) == ""
    assert heading_before(ATF_HEADER, reasons, paragraphs=False) == "1"
    assert not heading_found("28", ATF_HEADER)
    assert heading_found("1", ATF_HEADER)
    for header in (
        "\n6. Auszug aus dem Urteil der Strafrechtlichen Abteilung i.S. A. "
        "gegen Staatsanwaltschaft\n",
        "\n12. Estratto della sentenza della Corte di diritto penale nella "
        "causa A. contro Ministero pubblico\n",
    ):
        number = header.strip().split(".")[0]
        assert not heading_found(number, header), header
    # A considérant that merely starts with such a word still counts.
    assert heading_found("4", "\n4. Arrêt attaqué: la cour a jugé que…\n")


def test_find_money_reads_ranges_and_multipliers() -> None:
    def values(text: str) -> list[list[float]]:
        return [[sorted(v)[0] for v in f.values] for f in find_money(text)]

    assert values("CHF 200 par jour") == [[200.0]]
    assert values("200 fr. par jour") == [[200.0]]
    assert values("Fr. 200.-- pro Tag") == [[200.0]]
    assert values("de 100 à 200 fr. par jour") == [[100.0, 200.0]]
    assert values("entre 100 et 200 francs") == [[100.0, 200.0]]
    assert values("CHF 100-200") == [[100.0, 200.0]]
    assert values("1,5 million de francs") == [[1500000.0]]
    assert values("CHF 2 Mio.") == [[2000000.0]]
    assert values("page 200 du dossier, 2021, art. 429 CPP") == []


def test_find_days_and_durations() -> None:
    assert [f.label for f in find_days("dans le délai de dix jours")] == [
        "dix jours"
    ]
    assert [
        sorted(v)[0]
        for f in find_days("innert zwanzig Tagen")
        for v in f.values
    ] == [20.0]
    assert find_days("dès le 30 juin") == []
    months = durations_in_days("4,5 mois de détention préventive")
    assert min(months) == 126 and max(months) == 140
    assert percent_values("réduite de moitié, soit 50 %") == {50.0}


@pytest.mark.parametrize(
    ("text", "unit", "value"),
    [
        ("dans les vingt-cinq jours", "day", 25),
        ("cent quatre-vingts jours", "day", 180),
        ("quatre-vingt-dix-huit jours", "day", 98),
        ("trente et un jours", "day", 31),
        ("dans les trente (30) jours", "day", 30),
        ("dix-huit mois", "month", 18),
        ("innert fünfundvierzig Tagen", "day", 45),
        ("hundertzwanzig Tage", "day", 120),
        ("die 30-tägige Beschwerdefrist", "day", 30),
        ("zehntägige Frist", "day", 10),
        ("dreimonatige Kündigungsfrist", "month", 3),
        ("die 30-Tage-Frist", "day", 30),
        ("eine fünfjährige Verjährungsfrist", "year", 5),
        ("sei mesi di salario", "month", 6),
        ("entro ventotto giorni", "day", 28),
        ("centoventi giorni", "day", 120),
        ("one hundred and twenty days", "day", 120),
        ("a 30-day time limit", "day", 30),
        ("three-month notice", "month", 3),
    ],
)
def test_a_duration_is_read_in_every_wording(
    text: str, unit: str, value: float
) -> None:
    assert durations_by_unit(text) == {unit: {value}}


def test_an_age_or_an_unknown_day_is_no_duration() -> None:
    assert durations_by_unit("ein vierjähriges Kind") == {}
    assert durations_by_unit("a 4-year-old child") == {}
    assert find_days("eines Tages") == []


def test_the_german_subjunctive_is_no_number() -> None:
    assert number_word_values("Es sei eine Frist anzusetzen.") == set()
    assert number_word_values("sei mesi di salario") == {6.0}


def test_the_parts_of_a_duration_add_up_and_none_stands_alone() -> None:
    for text in (
        "un an et deux mois",
        "ein Jahr und zwei Monate",
        "un anno e due mesi",
        "one year and two months",
    ):
        assert 425 in durations_in_days(text)
        assert not {60, 365} & durations_in_days(text)
        assert durations_in_months(text) == {14.0}
    assert durations_in_days("30 ans", years_alone=False) == set()


@pytest.mark.parametrize(
    "sentence",
    [
        "Die Kündigung vom 15. Mai 2024 ist nichtig.",
        "Dies folgt aus Art. 429 StPO i.V.m. Art. 436 StPO.",
        "Das Urteil der 2. Kammer gilt gem. Art. 5 OR, z.B. Abs. 2.",
        "Die II. Abteilung bejaht dies.",
        "Der Lohn inkl. Bonus beträgt max. CHF 200.",
        "Es wurden 200 Fr. Genugtuung zugesprochen.",
    ],
)
def test_an_abbreviation_or_an_ordinal_ends_no_sentence(
    sentence: str,
) -> None:
    assert sentence_spans(sentence) == [(0, len(sentence))]


@pytest.mark.parametrize(
    "text",
    [
        "Le montant est de 200 fr. Le juge le réduit.",
        "Il produit ses agendas, relevés, etc. Selon la Cour, cela suffit.",
        "Der Lohn beträgt 200 Fr. Die Klage ist begründet.",
        "Voir l'art. 5. Le recours est admis.",
        "Il versamento è di 200 fr. La causa è chiusa.",
    ],
)
def test_a_closing_abbreviation_before_a_new_sentence_ends_one(
    text: str,
) -> None:
    assert len(sentence_spans(text)) == 2


def test_a_sum_keeps_its_currency() -> None:
    assert [currency_of(f.label) for f in find_money("USD 90'000, £ 500")] == [
        "USD",
        "GBP",
    ]
    assert currency_of("CHF 200") == "CHF"


@pytest.mark.parametrize(
    ("text", "value"),
    [
        ("dès le 1er juin 2000 et 117'652 fr. 50 avec intérêt", 117652.5),
        ("en juillet 2005 et 982 fr. 55 de solde", 982.55),
        ("les sommes de 699 euros 95 avec intérêts", 699.95),
        ("1'197 francs 95 à titre d'indemnité", 1197.95),
    ],
)
def test_the_centimes_after_the_currency_are_read(
    text: str, value: float
) -> None:
    assert value in money_values(text)


@pytest.mark.parametrize("mark", ["\u2018", "\u201b", "\u00b4", "`", "\u2032"])
def test_odd_thousands_separators_are_read_as_apostrophes(mark: str) -> None:
    # Bundesstrafgericht SK.2017.35 writes « Fr. 12\u2018000.-- ».
    text = f"Genugtuung von Fr. 12{mark}000.-- und Fr. 1{mark}644{mark}640.10"
    plain = plain_separators(text)
    assert len(plain) == len(text)
    assert set(money_values(plain)) == {12000.0, 1644640.1}


def test_other_opening_quotes_are_left_alone() -> None:
    text = "Ziff. 3 \u2018200 Tage\u2019, 5\u20181234, \u201812\u2019"
    assert plain_separators(text) == text


@pytest.mark.parametrize(
    ("text", "values"),
    [
        ("da marzo 2018 di fr. 5558.05 mensili", {5558.05}),
        ("4 \nfr. 27'149.05", {27149.05}),
        ("arrêtés à 200 fr pour l'effet suspensif", {200.0}),
        ("la somme nette de 22'642 fr (ch. 2)", {22642.0}),
        ("limitatamente a fr. 19'379. 70, oltre", {19379.0, 19379.7}),
        ("200 fr. 300 fr.", {200.0, 300.0}),
        ("12'021 fr. 40", {12021.0, 12021.4}),
        ("fr. 200. 30 giorni", {200.0}),
        # Every operative part of the Vaud courts.
        ("Un émolument de 600 (six cents) francs est mis", {600.0}),
        ("3'000 fr. (trois mille francs)", {3000.0}),
    ],
)
def test_a_currency_is_read_with_its_own_number(
    text: str, values: set[float]
) -> None:
    assert set(money_values(text)) == values


def test_a_year_is_no_end_of_a_span_of_days() -> None:
    assert durations_by_unit("entre 2015 et 42 jours") == {"day": {42.0}}
    assert durations_by_unit("entre 20 et 42 jours") == {"day": {20.0, 42.0}}


def test_the_last_part_of_an_elided_quotation_may_be_short() -> None:
    source = (
        "Erweist sich die Verfügung angesichts der Auflage des "
        "Kollokationsplanes (vgl. dazu Art. 250 SchKG) als rechtzeitig."
    )
    quote = (
        "erweist sich die Verfügung angesichts der Auflage des "
        "Kollokationsplanes […] als rechtzeitig"
    )
    found = match_quote(quote, source)
    assert found.score == 100
    assert found.text.endswith("Kollokationsplanes […] als rechtzeitig")
    # Word for word, and a single word is not enough.
    assert match_quote(quote.replace("als r", "als un"), source).score == 0
    assert match_quote(quote.replace("als r", "r"), source).score == 0
    # The full stop after a closing omission is no part.
    closed = quote.removesuffix(" als rechtzeitig") + "."
    assert match_quote(closed, source).score == 100
    # A short first part is refused: it may hide a negation.
    assert match_quote(f"Die Verfügung […] {quote}", source).score == 0


def test_a_range_of_rates_gives_both_ends() -> None:
    assert percent_values("eine Reduktion um weitere 10-30 Prozent") == {
        10.0,
        30.0,
    }
    assert percent_values("de 10 à 30 %") == {10.0, 30.0}
    assert percent_values("50 %") == {50.0}
