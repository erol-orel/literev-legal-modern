"""Ranking of ``search`` on a real statute index (opt-in).

These tests need an Elasticsearch cluster with the statute index built by
``manage.py import_fedlex``; they are skipped unless ``LR_FEDLEX_ES_URL`` is
set, so the default suite never touches the network::

    LR_FEDLEX_ES_URL=http://localhost:9200 pytest libs/lr-fedlex/tests/test_search_ranking.py

``LR_FEDLEX_INDEX`` names the index or alias (default ``fedlex_articles``).
Each query is one a lawyer would type, with the article that answers it and
the rank it must reach. The search is lexical: an article whose marginal
note contains the query's words outranks the leading provision whose note
does not (PA 29 "Droit d'être entendu" before Cst. 29 "Garanties générales
de procédure"); those cases are expected failures, kept to measure changes.
"""

from __future__ import annotations

import os

from typing import Any

import pytest

from lr_fedlex import INDEX_NAME, ElasticsearchStatuteStore

ES_URL = os.environ.get("LR_FEDLEX_ES_URL", "")

pytestmark = pytest.mark.skipif(
    not ES_URL, reason="set LR_FEDLEX_ES_URL to run against a real index"
)

LEXICAL_LIMIT = pytest.mark.xfail(
    strict=True,
    reason="the leading provision's marginal note does not use the words",
)


@pytest.fixture(scope="module")
def store() -> ElasticsearchStatuteStore:
    elasticsearch: Any = pytest.importorskip("elasticsearch")
    client = elasticsearch.Elasticsearch(ES_URL)
    index = os.environ.get("LR_FEDLEX_INDEX", INDEX_NAME)
    if not client.indices.exists(index=index):
        pytest.skip(f"index {index} does not exist")
    return ElasticsearchStatuteStore(client, index=index)


@pytest.mark.parametrize(
    ("query", "lang", "sr", "article", "top"),
    [
        ("licenciement en temps inopportun maladie", "fr", "220", "336c", 3),
        ("Kündigung zur Unzeit Krankheit", "de", "220", "336c", 3),
        ("disdetta in tempo inopportuno malattia", "it", "220", "336c", 3),
        (
            "Entschädigung ungerechtfertigte Haft Genugtuung",
            "de",
            "312.0",
            "429",
            3,
        ),
        ("détention provisoire durée", "fr", "312.0", "227", 3),
        ("bail résiliation délai", "fr", "220", "266a", 3),
        ("legittima difesa", "it", "311.0", "15", 3),
        # CPP 431 (unlawful coercive measures) and 436 rank first, which
        # also answers the question.
        (
            "indemnité détention injustifiée tort moral",
            "fr",
            "312.0",
            "429",
            10,
        ),
        pytest.param(
            "droit d'être entendu", "fr", "101", "29", 10, marks=LEXICAL_LIMIT
        ),
        pytest.param(
            "rechtliches Gehör", "de", "101", "29", 5, marks=LEXICAL_LIMIT
        ),
        pytest.param(
            "diritto di essere sentito",
            "it",
            "101",
            "29",
            10,
            marks=LEXICAL_LIMIT,
        ),
        pytest.param(
            "responsabilité délictuelle dommage",
            "fr",
            "220",
            "41",
            10,
            marks=LEXICAL_LIMIT,
        ),
        pytest.param(
            "unerlaubte Handlung Schaden",
            "de",
            "220",
            "41",
            10,
            marks=LEXICAL_LIMIT,
        ),
        pytest.param(
            "atto illecito danno", "it", "220", "41", 10, marks=LEXICAL_LIMIT
        ),
    ],
)
def test_answering_article_rank(
    store: ElasticsearchStatuteStore,
    query: str,
    lang: str,
    sr: str,
    article: str,
    top: int,
) -> None:
    results = store.search(query, lang=lang, size=top)
    found = [(result.sr, result.article) for result in results]
    assert (sr, article) in found, found
    assert all(result.lang == lang for result in results)
