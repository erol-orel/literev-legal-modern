"""ElasticsearchStatuteStore tests against an in-memory fake client."""

from __future__ import annotations

import datetime as dt

from typing import Any, Callable

import pytest

from lr_contracts import StatuteArticle, StatutePort
from lr_fedlex import (
    ACT_KIND_WEIGHTS,
    ACT_KINDS,
    ElasticsearchStatuteStore,
    StatuteIndexError,
    language_preference,
    search_body,
)


@pytest.fixture
def store(
    make_es: Callable[..., Any], statute_documents: list[dict[str, Any]]
) -> ElasticsearchStatuteStore:
    return ElasticsearchStatuteStore(make_es(statute_documents))


def test_store_implements_the_statute_port(
    store: ElasticsearchStatuteStore,
) -> None:
    assert isinstance(store, StatutePort)


def test_get_returns_the_article_with_paragraphs(
    store: ElasticsearchStatuteStore,
) -> None:
    article = store.get("CPP", "429", lang="fr")
    assert isinstance(article, StatuteArticle)
    assert (article.sr, article.act_abbr, article.lang, article.article) == (
        "312.0",
        "CPP",
        "fr",
        "429",
    )
    assert article.act_title == "Code de procédure pénale suisse"
    assert article.heading == "Prétentions"
    assert article.version_date == "2025-04-01"
    # The link pins the indexed version (``?version=YYYYMMDD``).
    assert article.url == (
        "https://www.fedlex.admin.ch/eli/cc/2010/267/fr"
        "?version=20250401#art_429"
    )
    assert article.section_path == (
        "Titre 10 Frais de procédure, indemnités et réparation du tort moral",
        "Chapitre 3 Indemnités et réparation du tort moral",
        "Section 1 Prévenu",
    )
    assert article.valid_until == ""
    assert [p.number for p in article.paragraphs] == ["1", "2", "3"]
    assert article.paragraphs[0].letters[2][0] == "c"
    assert article.text.startswith("1 Si le prévenu est acquitté")


@pytest.mark.parametrize(
    ("act", "article", "lang", "expected_lang"),
    [
        ("StPO", "429", "de", "de"),
        ("stpo", "Art. 429", "de", "de"),
        ("312.0", "429", "fr", "fr"),
        ("RS 312.0", "429", "de", "de"),
        ("CPP", "429", "it", "fr"),  # no Italian text: French first
        ("CPP", "55a", "de", "fr"),  # not in the German fixture
        ("CPP", "55 a", "fr", "fr"),
        ("EMRK", "5", "de", "fr"),
        ("CEDU", "5", "it", "fr"),
        ("CEDH", "5", "xx", "fr"),
    ],
)
def test_get_accepts_any_abbreviation_and_falls_back_on_language(
    store: ElasticsearchStatuteStore,
    act: str,
    article: str,
    lang: str,
    expected_lang: str,
) -> None:
    result = store.get(act, article, lang=lang)
    assert result is not None
    assert result.lang == expected_lang


def test_get_missing_article_or_act(store: ElasticsearchStatuteStore) -> None:
    assert store.get("CPP", "999", lang="fr") is None
    assert store.get("LPAC", "20", lang="fr") is None
    assert store.get("", "429", lang="fr") is None
    assert store.get("CPP", "", lang="fr") is None
    assert store.get("CPP", "abc", lang="fr") is None


def test_get_asks_for_all_languages_in_one_round_trip(
    make_es: Callable[..., Any], statute_documents: list[dict[str, Any]]
) -> None:
    client = make_es(statute_documents)
    ElasticsearchStatuteStore(client).get("StPO", "429", lang="de")
    assert client.mgets == [["312.0:de:429", "312.0:fr:429", "312.0:it:429"]]


def test_get_unknown_abbreviation_uses_the_stored_abbreviations(
    make_es: Callable[..., Any], statute_documents: list[dict[str, Any]]
) -> None:
    documents = [dict(doc) for doc in statute_documents]
    for doc in documents:
        doc["act_abbrs"] = [*doc["act_abbrs"], "StPO-CH"]
    client = make_es(documents)
    result = ElasticsearchStatuteStore(client).get("StPO-CH", "430", lang="de")
    assert result is not None
    assert (result.article, result.lang) == ("430", "de")
    assert client.searches[0]["query"]["bool"]["filter"] == [
        {"term": {"act_abbrs": "StPO-CH"}},
        {"term": {"article": "430"}},
    ]


def test_search_is_restricted_to_the_language(
    make_es: Callable[..., Any], statute_documents: list[dict[str, Any]]
) -> None:
    client = make_es(statute_documents)
    store = ElasticsearchStatuteStore(client)
    results = store.search("tort moral détention", lang="fr", size=3)
    assert results
    assert all(result.lang == "fr" for result in results)
    assert results[0].article == "431"
    body = client.searches[0]
    assert body["size"] == 3
    assert body["query"]["bool"]["filter"] == [{"term": {"lang": "fr"}}]
    fields = body["query"]["bool"]["must"][0]["combined_fields"]["fields"]
    assert fields == ["heading_full.fr^2", "section_path.fr", "text.fr"]
    german = store.search("Genugtuung", lang="de")
    assert {result.lang for result in german} == {"de"}


def test_search_edge_cases(store: ElasticsearchStatuteStore) -> None:
    assert store.search("", lang="fr") == []
    assert store.search("   ", lang="fr") == []
    assert store.search("détention", lang="fr", size=0) == []
    # Unknown languages fall back to French.
    assert all(r.lang == "fr" for r in store.search("détention", lang="xx"))


def test_missing_index_is_an_error_not_an_empty_result(
    make_es: Callable[..., Any],
) -> None:
    # Elasticsearch answers mget on a missing index with 200 and an error
    # per document, and search with a 404.
    store = ElasticsearchStatuteStore(make_es(missing=True))
    with pytest.raises(StatuteIndexError, match="index_not_found"):
        store.get("CPP", "429", lang="fr")
    with pytest.raises(StatuteIndexError, match="does not exist"):
        store.search("détention", lang="fr")


def test_failed_shards_are_an_error(
    make_es: Callable[..., Any], statute_documents: list[dict[str, Any]]
) -> None:
    store = ElasticsearchStatuteStore(
        make_es(statute_documents, failed_shards=1)
    )
    with pytest.raises(StatuteIndexError, match="shard"):
        store.search("détention", lang="fr")


def test_search_body_combines_notes_sections_and_text() -> None:
    body = search_body("tort moral", "de", 7)
    query = body["query"]["bool"]
    assert body["size"] == 7
    assert query["filter"] == [{"term": {"lang": "de"}}]
    assert query["must"][0]["combined_fields"]["query"] == "tort moral"
    assert query["should"][0]["match"]["act_title.de"]["boost"] == 0.5
    assert query["should"][1]["match_phrase"]["text.de"]["slop"] == 3


def test_search_body_leaves_lapsed_acts_out() -> None:
    [lapsed] = search_body("masque", "fr", 7)["query"]["bool"]["must_not"]
    bounds = lapsed["range"]["valid_until"]
    # Not the open-ended versions, whose date is empty.
    assert "" < bounds["gt"] < "2022-12-31" < bounds["lt"]
    assert bounds["lt"] < dt.date.today().isoformat()


def test_search_body_weighs_the_kind_of_act() -> None:
    body = search_body("tort moral", "fr", 7)
    rescore = body["rescore"]
    assert rescore["window_size"] == 100
    assert (
        search_body("tort moral", "fr", 150)["rescore"]["window_size"] == 150
    )
    assert rescore["query"]["score_mode"] == "multiply"
    function_score = rescore["query"]["rescore_query"]["function_score"]
    assert function_score["query"] == {"match_all": {}}
    assert function_score["score_mode"] == "first"
    assert function_score["boost_mode"] == "replace"
    weights = {
        function["filter"]["term"]["act_kind"]: function["weight"]
        for function in function_score["functions"][:-1]
    }
    assert weights == {
        kind: weight
        for kind, weight in ACT_KIND_WEIGHTS.items()
        if weight != 1.0
    }
    # Core acts and documents without a kind keep their score.
    assert function_score["functions"][-1] == {"weight": 1.0}
    assert set(ACT_KIND_WEIGHTS) == set(ACT_KINDS)
    assert ACT_KIND_WEIGHTS["core"] == 1.0
    assert (
        ACT_KIND_WEIGHTS["core"]
        > ACT_KIND_WEIGHTS["act"]
        > ACT_KIND_WEIGHTS["ordinance"]
        > ACT_KIND_WEIGHTS["departmental"]
    )


def test_get_refuses_an_abbreviation_of_several_acts(
    make_es: Callable[..., Any], statute_documents: list[dict[str, Any]]
) -> None:
    # The Animal Protection Act (LPA) is indexed, but in the corpus "LPA" is
    # mostly a cantonal administrative procedure act.
    documents = [
        {**doc, "sr": "455", "act_abbrs": ["LPA", "TSchG"]}
        for doc in statute_documents
        if doc["sr"] == "312.0"
    ]
    client = make_es(documents)
    store = ElasticsearchStatuteStore(client)
    assert store.get("LPA", "429", lang="fr") is None
    assert store.get("lpa", "429", lang="fr") is None
    assert client.searches == [] and client.mgets == []
    found = store.get("455", "429", lang="fr")
    assert found is not None and found.sr == "455"


def test_get_by_stored_abbreviation_refuses_several_acts(
    make_es: Callable[..., Any], statute_documents: list[dict[str, Any]]
) -> None:
    cpp = [doc for doc in statute_documents if doc["sr"] == "312.0"]
    documents = [{**doc, "act_abbrs": ["XStPO"]} for doc in cpp] + [
        {**doc, "sr": "999.1", "act_abbrs": ["XStPO"]} for doc in cpp
    ]
    client = make_es(documents)
    assert (
        ElasticsearchStatuteStore(client).get("XStPO", "429", lang="fr")
        is None
    )


def test_generated_acts_match_their_abbreviation_as_written(
    make_es: Callable[..., Any], statute_documents: list[dict[str, Any]]
) -> None:
    # The Water Protection Act is LPAc in Italian; LPAC is a Geneva act.
    leaux = [
        {
            **doc,
            "sr": "814.20",
            "act_abbr": "LEaux",
            "act_abbrs": ["LEaux", "GSchG", "LPAc"],
            "act_kind": "act",
        }
        for doc in statute_documents
        if doc["sr"] == "312.0"
    ]
    store = ElasticsearchStatuteStore(make_es(leaux))
    assert store.get("LPAC", "429", lang="fr") is None
    assert store.get("lpac", "429", lang="fr") is None
    found = store.get("LPAc", "429", lang="fr")
    assert found is not None and found.sr == "814.20"
    found = store.get("GSchG", "429", lang="fr")
    assert found is not None and found.sr == "814.20"
    # A curated act's stored abbreviation matches in any case.
    curated = [
        {**doc, "act_abbrs": [*doc["act_abbrs"], "StPO-CH"]}
        for doc in statute_documents
    ]
    found = ElasticsearchStatuteStore(make_es(curated)).get(
        "stpo-ch", "429", lang="fr"
    )
    assert found is not None and found.sr == "312.0"


def test_other_errors_are_raised() -> None:
    class Broken:
        def mget(self, **kwargs: Any) -> None:
            raise ConnectionError("cluster down")

    with pytest.raises(ConnectionError):
        ElasticsearchStatuteStore(Broken()).get("CPP", "429", lang="fr")


def test_language_preference() -> None:
    assert language_preference("de") == ("de", "fr", "it")
    assert language_preference("IT") == ("it", "fr", "de")
    assert language_preference("en") == ("fr", "de", "it")
    assert language_preference("") == ("fr", "de", "it")
