from __future__ import annotations

import datetime

import pytest

from lr_query.parsing import (
    date_range_filter,
    process_search_query_elasticsearch,
    tokenize_expression,
    validate_expression,
)


def test_tokenize_and_validate_expression() -> None:
    tokens = tokenize_expression("(contrat AND bail) OR locataire")
    is_valid, error = validate_expression(tokens)
    assert is_valid is True
    assert error is None


def test_process_search_query_elasticsearch_adds_date_filter() -> None:
    query = process_search_query_elasticsearch(
        search_query="contrat AND bail",
        start_date=datetime.date(2024, 1, 1),
        end_date=datetime.date(2024, 12, 31),
    )
    assert query["query"]["bool"]["filter"] == [
        date_range_filter(
            datetime.date(2024, 1, 1), datetime.date(2024, 12, 31)
        )
    ]


def _matches(clause: dict, document: dict) -> bool:
    """Evaluate the subset of the query DSL used by ``date_range_filter``."""
    if "bool" in clause:
        spec = clause["bool"]
        if any(_matches(c, document) for c in spec.get("must_not", [])):
            return False
        should = spec.get("should", [])
        if should:
            hits = sum(_matches(c, document) for c in should)
            return hits >= spec.get("minimum_should_match", 1)
        return True
    if "exists" in clause:
        return document.get(clause["exists"]["field"]) is not None
    ((field, bounds),) = clause["range"].items()
    value = document.get(field)
    return value is not None and bounds["gte"] <= value <= bounds["lte"]


def test_date_range_filter_keeps_undated_decisions() -> None:
    clause = date_range_filter(
        datetime.date(2015, 6, 1), datetime.date(2016, 12, 31)
    )
    assert _matches(clause, {"decision_date": "2015-06-01"})
    assert _matches(clause, {"decision_date": "2016-12-31"})
    assert not _matches(clause, {"decision_date": "2015-05-31"})
    # Only the year is known: matched on the years of the range.
    assert _matches(clause, {"decision_date": None, "decision_year": 2015})
    assert not _matches(clause, {"decision_year": 2014})
    # Nothing is known: kept, rather than silently excluded.
    assert _matches(clause, {})
    # A known day wins over the year.
    assert not _matches(
        clause, {"decision_date": "2010-01-05", "decision_year": 2015}
    )


@pytest.mark.parametrize(
    ("query", "subjects"),
    [
        ("responsabilité AND l'employeur", ["responsabilité", "l'employeur"]),
        ("licenciement AND d'autrui", ["licenciement", "d'autrui"]),
        ("qu'il AND l\u2019employeur", ["qu'il", "l\u2019employeur"]),
        # An apostrophe at a word boundary is no part of the word.
        ("'bail' OR (loyer')", ["bail", "loyer"]),
        ("' AND bail", ["bail"]),
    ],
)
def test_apostrophes_inside_words_are_kept(
    query: str, subjects: list[str]
) -> None:
    tokens = tokenize_expression(query)
    assert [t.value for t in tokens if t.is_subject()] == subjects


def test_an_elided_word_reaches_elasticsearch_whole() -> None:
    query = process_search_query_elasticsearch(
        "l'employeur AND abusif",
        datetime.date(2000, 1, 1),
        datetime.date(2026, 1, 1),
    )
    assert "l'employeur" in str(query)
    assert "lemployeur" not in str(query)
