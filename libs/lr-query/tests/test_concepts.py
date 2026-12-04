"""Concept groups → boolean query: prompt, reply parsing, query building."""

from __future__ import annotations

import datetime
import json

import pytest

from lr_query import (
    Concept,
    ConceptQueryError,
    build_boolean_query,
    concept_prompt,
    format_term,
    normalize_languages,
    parse_concepts,
    process_search_query,
    process_search_query_elasticsearch,
)
from lr_query.concepts import MAX_CONCEPTS, MAX_TERMS_PER_LANGUAGE

# A reply like the one the prompt asks for, on the audit's benchmark
# question (compensation for pre-trial detention).
TRILINGUAL_REPLY = json.dumps(
    {
        "concepts": [
            {
                "concept": "indemnisation",
                "fr": [
                    "indemnisation",
                    "indemnité",
                    "réparation du tort moral",
                ],
                "de": ["Entschädigung", "Genugtuung"],
                "it": ["indennità", "riparazione del torto morale"],
            },
            {
                "concept": "détention",
                "fr": ["détention provisoire", "détention préventive"],
                "de": ["Untersuchungshaft", "Sicherheitshaft"],
                "it": ["carcerazione preventiva", "carcerazione di sicurezza"],
            },
            {
                "concept": "acquittement",
                "fr": ["acquittement", "classement"],
                "de": ["Freispruch", "Einstellung"],
                "it": ["assoluzione", "abbandono"],
            },
        ]
    },
    ensure_ascii=False,
)


def _query(reply: str, languages: tuple[str, ...]) -> str:
    concepts = parse_concepts(reply, languages)
    return build_boolean_query(concepts, languages).query


class TestLanguages:
    def test_keeps_supported_codes_in_canonical_order(self) -> None:
        assert normalize_languages(["it", "FR", "en", "fr"]) == ("fr", "it")

    def test_needs_one_supported_language(self) -> None:
        with pytest.raises(ValueError, match="fr, de, it"):
            normalize_languages(["en"])


class TestPrompt:
    def test_french_only_prompt_asks_for_french_terms_only(self) -> None:
        prompt = concept_prompt(["fr"])
        assert "rédigées en français." in prompt
        assert "autre langue que le français." in prompt
        assert 'clés de langue "fr"' in prompt
        # The examples carry only the requested language.
        assert '"fr": ["résiliation immédiate"' in prompt
        assert '"de"' not in prompt
        assert "fristlose Kündigung" not in prompt
        assert "genevois" not in prompt

    def test_trilingual_prompt_asks_for_every_language(self) -> None:
        prompt = concept_prompt(["it", "de", "fr"])
        assert "rédigées en français, en allemand et en italien." in prompt
        assert "que le français, l'allemand et l'italien." in prompt
        assert 'clés de langue "fr", "de", "it"' in prompt
        assert "fristlose Kündigung" in prompt
        assert "disdetta immediata" in prompt

    def test_prompt_keeps_the_concept_rules(self) -> None:
        prompt = concept_prompt(["fr", "de"])
        assert "2 à 4 concepts juridiques distincts" in prompt
        assert "jamais de terme en anglais" in prompt
        assert "détails personnels" in prompt
        assert "élément constitutif" in prompt
        assert "N'invente aucune référence" in prompt

    def test_examples_are_valid_json(self) -> None:
        prompt = concept_prompt(["fr", "de", "it"])
        replies = [
            line.removeprefix("Réponse : ")
            for line in prompt.splitlines()
            if line.startswith("Réponse : ")
        ]
        assert len(replies) == 3
        for reply in replies:
            concepts = parse_concepts(reply, ("fr", "de", "it"))
            assert all(set(c.terms) == {"fr", "de", "it"} for c in concepts)


class TestParseConcepts:
    def test_reads_terms_per_language(self) -> None:
        concepts = parse_concepts(TRILINGUAL_REPLY, ("fr", "de", "it"))
        assert [c.label for c in concepts] == [
            "indemnisation",
            "détention",
            "acquittement",
        ]
        assert concepts[1].terms["de"] == (
            "Untersuchungshaft",
            "Sicherheitshaft",
        )

    def test_drops_languages_not_requested(self) -> None:
        concepts = parse_concepts(TRILINGUAL_REPLY, ("fr",))
        assert all(set(c.terms) == {"fr"} for c in concepts)

    @pytest.mark.parametrize(
        "wrap",
        [
            "```json\n{}\n```",
            "```\n{}\n```",
            "Voici les concepts :\n{}\nBonne recherche.",
        ],
    )
    def test_accepts_fenced_or_surrounded_json(self, wrap: str) -> None:
        reply = wrap.replace("{}", TRILINGUAL_REPLY)
        assert len(parse_concepts(reply, ("fr",))) == 3

    def test_accepts_a_bare_list(self) -> None:
        reply = json.dumps(json.loads(TRILINGUAL_REPLY)["concepts"])
        assert len(parse_concepts(reply, ("de",))) == 3

    def test_accepts_a_bare_list_of_one_concept_in_prose(self) -> None:
        reply = 'Voici : [{"concept": "divorce", "fr": ["divorce"]}] Voilà.'
        (concept,) = parse_concepts(reply, ("fr",))
        assert concept.terms == {"fr": ("divorce",)}

    def test_deeply_nested_reply_is_not_json(self) -> None:
        with pytest.raises(ConceptQueryError, match="not valid JSON"):
            parse_concepts("[" * 100_000 + "]" * 100_000, ("fr",))

    def test_cleans_and_deduplicates_terms(self) -> None:
        reply = json.dumps(
            {
                "concepts": [
                    {
                        "concept": " détention ",
                        "fr": [
                            '"détention provisoire"',
                            "Détention  provisoire",
                            "(prison OR geôle)",
                            "l\u2019autorité",
                            "x",
                            "",
                            42,
                            "?",
                        ],
                        "de": "Untersuchungshaft",
                    }
                ]
            }
        )
        (concept,) = parse_concepts(reply, ("fr", "de"))
        assert concept.label == "détention"
        assert concept.terms["fr"] == (
            "détention provisoire",
            "prison",
            "geôle",
            "l'autorité",
        )
        assert concept.terms["de"] == ("Untersuchungshaft",)

    def test_wildcard_terms_are_dropped(self) -> None:
        # The search has no wildcards: « licenc* » would find nothing.
        reply = json.dumps(
            {"concepts": [{"concept": "a", "fr": ["licenc*", "licenciement"]}]}
        )
        (concept,) = parse_concepts(reply, ("fr",))
        assert concept.terms["fr"] == ("licenciement",)

    def test_concept_of_wildcards_only_is_dropped(self) -> None:
        reply = json.dumps(
            {
                "concepts": [
                    {"concept": "a", "fr": ["détent*", "arr?t"]},
                    {"concept": "b", "fr": ["divorce"]},
                ]
            }
        )
        assert [c.label for c in parse_concepts(reply, ("fr",))] == ["b"]

    @pytest.mark.parametrize(
        ("term", "expected"),
        [
            ("divorce, séparation", ("divorce", "séparation")),
            ("divorce; séparation", ("divorce", "séparation")),
            ("prison or geôle", ("prison", "geôle")),
            ("vol AND brigandage", ("vol", "brigandage")),
            ("indemnité de 1,5 mois", ("indemnité de 1,5 mois",)),
            ("art. 8 al. 1 CEDH", ("art. 8 al. 1 CEDH",)),
        ],
    )
    def test_several_terms_in_one_are_split(
        self, term: str, expected: tuple[str, ...]
    ) -> None:
        reply = json.dumps({"concepts": [{"concept": "a", "fr": [term]}]})
        (concept,) = parse_concepts(reply, ("fr",))
        assert concept.terms["fr"] == expected

    def test_drops_concepts_without_requested_terms(self) -> None:
        reply = json.dumps(
            {
                "concepts": [
                    {"concept": "a", "de": ["Haft"]},
                    {"concept": "b", "fr": ["détention"]},
                    "not a concept",
                ]
            }
        )
        assert [c.label for c in parse_concepts(reply, ("fr",))] == ["b"]

    @pytest.mark.parametrize(
        ("reply", "message"),
        [
            ("détention AND indemnité", "not valid JSON"),
            ("", "not valid JSON"),
            ('{"concepts": "détention"}', "no list of concepts"),
            ('{"query": "a AND b"}', "no list of concepts"),
            ('{"concepts": [{"concept": "a", "en": ["x"]}]}', "fr, de"),
        ],
    )
    def test_unusable_replies_raise_a_clear_error(
        self, reply: str, message: str
    ) -> None:
        with pytest.raises(ConceptQueryError, match=message):
            parse_concepts(reply, ("fr", "de"))


class TestFormatTerm:
    @pytest.mark.parametrize(
        ("term", "expected"),
        [
            ("divorce", "divorce"),
            ("Untersuchungshaft", "Untersuchungshaft"),
            ("429", "429"),
            ("détention provisoire", '"détention provisoire"'),
            ("l'autorité", '"l\'autorité"'),
            ("non-entrée", '"non-entrée"'),
            ("429 CPP", '"429 CPP"'),
            ("art. 429", '"art. 429"'),
            ("6B_528/2021", '"6B_528/2021"'),
            ("or", '"or"'),
            ("NOT", '"NOT"'),
        ],
    )
    def test_quotes_everything_but_plain_words(
        self, term: str, expected: str
    ) -> None:
        assert format_term(term) == expected


class TestBuildBooleanQuery:
    def test_french_only(self) -> None:
        assert _query(TRILINGUAL_REPLY, ("fr",)) == (
            '(indemnisation OR indemnité OR "réparation du tort moral")'
            ' AND ("détention provisoire" OR "détention préventive")'
            " AND (acquittement OR classement)"
        )

    def test_trilingual_groups_every_language_per_concept(self) -> None:
        assert _query(TRILINGUAL_REPLY, ("fr", "de", "it")) == (
            '(indemnisation OR indemnité OR "réparation du tort moral"'
            " OR Entschädigung OR Genugtuung"
            ' OR indennità OR "riparazione del torto morale")'
            ' AND ("détention provisoire" OR "détention préventive"'
            " OR Untersuchungshaft OR Sicherheitshaft"
            ' OR "carcerazione preventiva" OR "carcerazione di sicurezza")'
            " AND (acquittement OR classement OR Freispruch OR Einstellung"
            " OR assoluzione OR abbandono)"
        )

    def test_query_is_valid_for_the_search(self) -> None:
        query = _query(TRILINGUAL_REPLY, ("fr", "de", "it"))
        _parsed, (valid, error) = process_search_query(query)
        assert valid, error
        body = process_search_query_elasticsearch(
            query,
            start_date=datetime.date(2000, 1, 1),
            end_date=datetime.date(2024, 12, 31),
        )
        must = body["query"]["bool"]["must"]
        assert len(must) == 3
        # Quoted terms are phrases, plain words full-text matches.
        detention = must[1]["bool"]["should"]
        assert {
            "match_phrase": {"document_text": "détention provisoire"}
        } in detention
        assert {
            "multi_match": {
                "query": "Untersuchungshaft",
                "fields": ["document_text"],
            }
        } in detention

    def test_single_term_concept_has_no_parentheses(self) -> None:
        concepts = [
            Concept("divorce", {"fr": ("divorce",)}),
            Concept("art. 337 CO", {"fr": ("337 CO",), "it": ("337 CO",)}),
        ]
        assert build_boolean_query(concepts, ("fr", "it")).query == (
            'divorce AND "337 CO"'
        )

    def test_deduplicates_terms_across_languages_and_groups(self) -> None:
        concepts = [
            Concept("a", {"fr": ("dol", "Dol"), "it": ("dolo", "DOL")}),
            Concept("b", {"fr": ("dolo",), "it": ("dol",)}),
            Concept("c", {"fr": ("faute",)}),
        ]
        result = build_boolean_query(concepts, ("fr", "it"))
        assert result.query == "(dol OR dolo) AND faute"
        # The duplicate group is not listed among the concepts used.
        assert [c.label for c in result.concepts] == ["a", "c"]
        assert result.languages == ("fr", "it")

    def test_caps_concepts_and_terms(self) -> None:
        concepts = [
            Concept(
                f"c{i}",
                {"fr": tuple(f"terme{i}x{j}" for j in range(10))},
            )
            for i in range(MAX_CONCEPTS + 2)
        ]
        result = build_boolean_query(concepts, ("fr",))
        query = result.query
        assert len(result.concepts) == MAX_CONCEPTS
        assert query.count(" AND ") == MAX_CONCEPTS - 1
        assert query.split(" AND ")[0].count(" OR ") == (
            MAX_TERMS_PER_LANGUAGE - 1
        )

    def test_no_term_in_the_languages_raises(self) -> None:
        with pytest.raises(ConceptQueryError, match="No concept"):
            build_boolean_query([Concept("a", {"de": ("Haft",)})], ("fr",))

    def test_invalid_terms_are_refused(self) -> None:
        with pytest.raises(ConceptQueryError, match="invalid"):
            build_boolean_query([Concept("a", {"fr": ('a"b c',)})], ("fr",))
