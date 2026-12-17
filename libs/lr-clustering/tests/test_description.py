from __future__ import annotations

import json

import pytest

from lr_clustering import (
    ClusterDescription,
    build_description_prompt,
    build_query_prompt,
    clean_label,
    dominant_language,
    parse_description_reply,
)

KEYWORDS = "mietvertrag, kündigung, mieter, vermieter, missbräuchlich"
COURTS = [
    "Tribunal fédéral (Bundesgericht) (Swiss federal court)",
    "Zurich — Tribunal supérieur (Obergericht) (canton of ZH)",
]


def test_dominant_language_counts_supported_codes_only() -> None:
    assert dominant_language(["de", "fr", "de", "", None, "xx"]) == "de"
    assert dominant_language(["DE-CH", "it", "it"]) == "it"


def test_dominant_language_ties_go_to_the_first_document() -> None:
    assert dominant_language(["it", "de", "de", "it"]) == "it"


def test_dominant_language_falls_back_to_default() -> None:
    assert dominant_language([]) == "fr"
    assert dominant_language(["", None, "xx"], default="de") == "de"


def test_description_prompt_names_courts_and_language() -> None:
    prompt = build_description_prompt(
        KEYWORDS, ["Der Mieter focht die Kündigung an."], "de", COURTS
    )

    assert "Tribunal fédéral (Bundesgericht)" in prompt
    assert "Zurich — Tribunal supérieur" in prompt
    assert "Write in German:" in prompt
    assert f"keywords that characterise the cluster are: {KEYWORDS}." in prompt
    assert "document 1: Der Mieter focht die Kündigung an." in prompt
    assert '{"label": "...", "summary": "..."}' in prompt
    assert "JSON" in prompt  # required by OpenAI's JSON mode
    assert "Geneva" not in prompt
    assert "French" not in prompt


def test_description_prompt_sets_the_cluster_apart_from_the_others() -> None:
    prompt = build_description_prompt(
        KEYWORDS, [], "fr", [], ["détention, indemnité", "", "frais, avocat"]
    )

    assert "- détention, indemnité\n- frais, avocat\n" in prompt
    assert "what sets this cluster apart from them" in prompt
    assert "other clusters" not in build_description_prompt(
        KEYWORDS, [], "fr", []
    )


def test_description_prompt_without_courts_or_excerpts() -> None:
    prompt = build_description_prompt(KEYWORDS, [], "it", [])

    assert "court decisions from: Swiss courts." in prompt
    assert "(no excerpt available)" in prompt
    assert "Write in Italian:" in prompt


def test_prompts_count_courts_beyond_the_named_ones() -> None:
    courts = [f"Court {index}" for index in range(9)]

    prompt = build_query_prompt(KEYWORDS, "fr", courts)

    assert "Court 5; and 3 other courts." in prompt
    assert "Court 6" not in prompt


def test_query_prompt_has_spaces_between_sentences() -> None:
    prompt = build_query_prompt(KEYWORDS, "fr", COURTS)

    assert "Write one search query in French that retrieves" in prompt
    for glued in ("searcha", "thequery", "system.Your", "ofthe"):
        assert glued not in prompt


def test_parse_plain_json_reply() -> None:
    reply = json.dumps(
        {
            "label": "Résiliation abusive du bail",
            "summary": "Les décisions examinent la validité du congé.",
        },
        ensure_ascii=False,
    )

    assert parse_description_reply(reply) == ClusterDescription(
        label="Résiliation abusive du bail",
        summary="Les décisions examinent la validité du congé.",
    )


def test_parse_fenced_reply_with_text_around_it() -> None:
    reply = (
        "Voici la description :\n```json\n"
        '{"Label": "Kündigung des Mietvertrags.", '
        '"Summary": "Die Entscheide betreffen Kündigungen."}\n```'
    )

    description = parse_description_reply(reply)

    assert description.label == "Kündigung des Mietvertrags"
    assert description.summary == "Die Entscheide betreffen Kündigungen."


def test_parse_reply_with_unescaped_quotes() -> None:
    reply = (
        '{"label": "Congé "abusif" du bailleur", '
        '"summary": "Le tribunal juge le congé "abusif" lorsque le motif '
        'est un prétexte."}'
    )

    description = parse_description_reply(reply)

    assert description.label == 'Congé "abusif" du bailleur'
    assert description.summary == (
        'Le tribunal juge le congé "abusif" lorsque le motif est un prétexte.'
    )


def test_parse_reply_cut_off_by_the_token_limit() -> None:
    reply = (
        '{"label": "Detenzione preventiva ingiustificata", '
        '"summary": "Le decisioni riguardano l\'indennità per'
    )

    description = parse_description_reply(reply)

    assert description.label == "Detenzione preventiva ingiustificata"
    assert description.summary == "Le decisioni riguardano l'indennità per"


def test_non_json_reply_becomes_the_summary() -> None:
    reply = "Les décisions portent sur la détention provisoire."

    assert parse_description_reply(reply) == ClusterDescription(
        label="", summary=reply
    )


@pytest.mark.parametrize("reply", ["", "   ", None])
def test_empty_reply_gives_an_empty_description(reply: str | None) -> None:
    assert parse_description_reply(reply) == ClusterDescription()


def test_json_without_label_keeps_the_summary() -> None:
    description = parse_description_reply('{"summary": ["Un.", "Deux."]}')

    assert description == ClusterDescription(label="", summary="Un. Deux.")


def test_non_object_json_is_kept_as_summary() -> None:
    assert parse_description_reply('["a", "b"]') == ClusterDescription(
        summary='["a", "b"]'
    )


def test_clean_label_trims_long_and_odd_labels() -> None:
    assert clean_label("  « Bail\n à loyer »  ") == "Bail à loyer"
    assert clean_label(42) == ""
    long_label = " ".join(f"mot{index}" for index in range(12))
    assert clean_label(long_label) == (
        "mot0 mot1 mot2 mot3 mot4 mot5 mot6 mot7…"
    )
    assert len(clean_label("x" * 300)) == 120


@pytest.mark.parametrize(
    ("reply", "label", "summary"),
    [
        (
            '{"titre": "Résiliation du bail", "résumé": "Les décisions."}',
            "Résiliation du bail",
            "Les décisions.",
        ),
        (
            '{"Titel": "Kündigung des Mietvertrags", '
            '"Zusammenfassung": "Die Entscheide."}',
            "Kündigung des Mietvertrags",
            "Die Entscheide.",
        ),
        (
            '{"titolo": "Detenzione preventiva", "riassunto": "Le decisioni."}',
            "Detenzione preventiva",
            "Le decisioni.",
        ),
        (
            '{"title": "Unlawful detention", "description": "The judgments."}',
            "Unlawful detention",
            "The judgments.",
        ),
        (
            '{"label": "Bail", "résumé": "Les décisions."}',
            "Bail",
            "Les décisions.",
        ),
    ],
)
def test_parse_reply_with_translated_keys(
    reply: str, label: str, summary: str
) -> None:
    assert parse_description_reply(reply) == ClusterDescription(
        label=label, summary=summary
    )


def test_parse_reply_with_nested_object() -> None:
    reply = '{"cluster": {"label": "Bail", "summary": "Les décisions."}}'

    assert parse_description_reply(reply) == ClusterDescription(
        label="Bail", summary="Les décisions."
    )


def test_json_with_unknown_keys_keeps_its_longest_text() -> None:
    reply = '{"titre": "Bail", "texte": "Les décisions portent sur le congé."}'

    assert parse_description_reply(reply) == ClusterDescription(
        label="Bail", summary="Les décisions portent sur le congé."
    )


def test_json_with_a_null_summary_keeps_only_the_label() -> None:
    reply = '{"label": "Bail", "summary": null}'

    assert parse_description_reply(reply) == ClusterDescription(label="Bail")


def test_parse_reply_with_a_trailing_comma() -> None:
    reply = (
        '{"label": "Bail", "summary": "Les décisions "valident" le congé.",}'
    )

    assert parse_description_reply(reply) == ClusterDescription(
        label="Bail", summary='Les décisions "valident" le congé.'
    )


def test_quoted_words_followed_by_a_colon_do_not_end_the_summary() -> None:
    reply = (
        '{"label": "Bail", "summary": "Le juge a répondu "oui", "non": '
        'selon le "motif"."}'
    )

    description = parse_description_reply(reply)

    assert description.summary == (
        'Le juge a répondu "oui", "non": selon le "motif".'
    )


def test_label_cut_off_by_the_token_limit_is_dropped() -> None:
    reply = '{"summary": "Le "congé" est valable.", "label": "Résiliation du b'

    assert parse_description_reply(reply) == ClusterDescription(
        label="", summary='Le "congé" est valable.'
    )


@pytest.mark.parametrize("reply", ["[" * 100_000, '{"a": ' * 100_000])
def test_deeply_nested_reply_does_not_raise(reply: str) -> None:
    description = parse_description_reply(reply)

    assert description.label == ""
