"""Tests of the keyword-search budget (``lr_research.search_budget``)."""

from __future__ import annotations

import pytest

from lr_research import search_budget
from lr_research.case_law import INTERNATIONAL_SOURCES, Search
from lr_research.search_budget import (
    budget_searches,
    merge_near_duplicates,
    query_stems,
)


def _swiss(
    language: str, query: str, issue: str = "I1", *, adverse: bool = False
) -> Search:
    return Search(language, query, None, (issue,), adverse)


def _echr(query: str, issue: str = "I1") -> Search:
    return Search("en", query, tuple(INTERNATIONAL_SOURCES), (issue,), False)


def test_inflections_are_one_word_compounds_are_not() -> None:
    assert query_stems("indemnités injustifiées") == query_stems(
        "indemnité injustifié"
    )
    assert query_stems("Untersuchungshaft") != query_stems(
        "Untersuchungsrichter"
    )
    # Numbers count (« art. 5 » is not « art. 6 »); short words do not.
    assert query_stems("429 CPP al. 1") == frozenset({"429", "cpp", "1"})
    assert query_stems("art. 5 CEDH") != query_stems("art. 6 CEDH")


def test_near_duplicates_merge_into_the_first() -> None:
    searches = [
        _swiss("fr", "429 CPP indemnité détention injustifiée", "I1"),
        _swiss("fr", "429 CPP indemnités détention injustifiée", "I2"),
        _swiss("fr", "429 CPP indemnité détention montant", "I3"),
        # Another language, or an adverse search, never merges.
        _swiss("de", "429 CPP indemnité détention injustifiée", "I4"),
        _swiss(
            "fr", "429 CPP indemnité détention injustifiée", "I5", adverse=True
        ),
    ]

    kept = merge_near_duplicates(searches)

    assert [s.query for s in kept] == [
        searches[0].query,
        searches[2].query,
        searches[3].query,
        searches[4].query,
    ]
    assert kept[0].issues == ("I1", "I2")


def test_each_language_keeps_its_share() -> None:
    searches = (
        [_swiss("fr", f"français terme{n}", f"I{n}") for n in range(10)]
        + [_swiss("de", f"deutsch begriff{n}", f"I{n}") for n in range(10)]
        + [_swiss("it", f"italiano termine{n}", f"I{n}") for n in range(2)]
    )

    kept, dropped = budget_searches(searches, language="fr", limit=12)

    by_language = {
        lang: [s for s in kept if s.language == lang]
        for lang in "fr de it".split()
    }
    # Italian has two searches; French and German share the rest.
    assert [len(by_language[lang]) for lang in ("fr", "de", "it")] == [5, 5, 2]
    # The question's language gives first; each queue keeps its best.
    assert kept[0].language == "fr"
    assert by_language["de"] == searches[10:15]
    assert dropped == searches[5:10] + searches[15:20]


def test_the_echr_queue_is_capped(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(search_budget, "MAX_ECHR_SEARCHES", 2)
    searches = [_echr(f"detention compensation{n}") for n in range(5)]
    searches += [_swiss("fr", f"français terme{n}") for n in range(5)]

    kept, dropped = budget_searches(searches, language="fr", limit=6)

    assert sum(1 for s in kept if s.sources) == 2
    assert sum(1 for s in kept if not s.sources) == 4
    # The ECHR comes last in each turn.
    assert kept[0].language == "fr" and kept[1].sources
    assert len(dropped) == 4


def test_a_budget_larger_than_the_searches_keeps_them_all() -> None:
    searches = [
        _swiss("fr", "bail résiliation"),
        _swiss("de", "Miete Kündigung"),
    ]

    kept, dropped = budget_searches(searches, language="it", limit=10)

    assert sorted(s.query for s in kept) == sorted(s.query for s in searches)
    assert dropped == []
