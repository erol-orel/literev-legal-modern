"""Tests for the import scopes (``lr_echr.scope``)."""

from __future__ import annotations

import datetime

from typing import Any

import pytest

from lr_echr.mapping import CREDIT, map_record
from lr_echr.query import HudocQuery, build_query
from lr_echr.records import HudocRecord
from lr_echr.scope import leading_scope

BASE = (
    "contentsitename:ECHR AND "
    "(NOT (doctype=PR OR doctype=HFCOMOLD OR doctype=HECOMOLD))"
)
LANGUAGES = '((languageisocode="FRE") OR (languageisocode="ENG"))'


def hudoc_matches(query: HudocQuery, columns: dict[str, Any]) -> bool:
    """Whether HUDOC returns the row for ``query``.

    The documented semantics of the filters (docs/echr-integration.md): a
    row matches a list filter when one of its ``;``-separated values is one
    of the filter's values.
    """
    values = {
        "respondent": set(columns["respondent"].split(";")),
        "documentcollectionid2": set(
            columns["documentcollectionid2"].split(";")
        ),
        "importance": {columns["importance"]},
        "languageisocode": {columns["languageisocode"]},
    }
    filters = {
        "respondent": set(query.respondents),
        "documentcollectionid2": set(query.collections),
        "importance": {str(level) for level in query.importance},
        "languageisocode": set(query.languages),
    }
    return all(
        not wanted or bool(values[field] & wanted)
        for field, wanted in filters.items()
    )


def test_leading_scope_queries() -> None:
    parts = leading_scope()
    assert [part.name for part in parts] == [
        "switzerland",
        "grand-chamber",
        "key-judgments",
        "key-decisions",
        "chamber-level-2",
    ]
    assert [build_query(part.query) for part in parts] == [
        f'{BASE} AND ((respondent="CHE")) AND '
        '((documentcollectionid2="JUDGMENTS") OR '
        '(documentcollectionid2="DECISIONS") OR '
        f'(documentcollectionid2="REPORTS")) AND {LANGUAGES}',
        f'{BASE} AND ((documentcollectionid2="GRANDCHAMBER")) AND {LANGUAGES}',
        f'{BASE} AND ((documentcollectionid2="JUDGMENTS")) AND '
        f'((importance="1") OR (importance="2")) AND {LANGUAGES}',
        f'{BASE} AND ((documentcollectionid2="DECISIONS")) AND '
        f'((importance="1")) AND {LANGUAGES}',
        f'{BASE} AND ((documentcollectionid2="CHAMBER")) AND '
        f'((importance="3")) AND {LANGUAGES}',
    ]


def test_filters_apply_to_every_part() -> None:
    parts = leading_scope(
        languages=("FRE",),
        since=datetime.date(2000, 1, 1),
        until=datetime.date(2009, 12, 31),
        articles=("6",),
    )
    for part in parts:
        query = build_query(part.query)
        assert '((languageisocode="FRE"))' in query
        assert 'kpdate>="2000-01-01T00:00:00.0Z"' in query
        assert 'kpdate<="2009-12-31T00:00:00.0Z"' in query
        assert query.endswith('((article="6"))')


def test_invalid_filters_are_rejected() -> None:
    with pytest.raises(ValueError, match="language"):
        leading_scope(languages=("RUS",))


def test_every_swiss_document_stays_in_scope(
    rows: dict[str, dict[str, Any]],
) -> None:
    switzerland = leading_scope()[0].query
    # Committee judgments, Commission decisions and level 3 cases included.
    assert all(hudoc_matches(switzerland, row) for row in rows.values())


def test_leading_case_law_of_other_states_is_in_scope(
    other_states: dict[str, dict[str, Any]],
) -> None:
    parts = leading_scope()
    found = {
        part.name: sorted(
            itemid
            for itemid, row in other_states.items()
            if hudoc_matches(part.query, row)
        )
        for part in parts
    }
    assert found == {
        "switzerland": [],
        # Salduz (en, fr) and Ibrahim and Others.
        "grand-chamber": ["001-990101", "001-990102", "001-990103"],
        # The Grand Chamber judgments again (imported once), and the
        # key-case Chamber judgment against France.
        "key-judgments": [
            "001-990101",
            "001-990102",
            "001-990103",
            "001-990104",
        ],
        "key-decisions": ["001-990109"],
        # The level 2 judgment against Italy and its French placeholder.
        "chamber-level-2": ["001-990105", "001-990106"],
    }
    in_scope = {itemid for items in found.values() for itemid in items}
    # Left out: a Chamber judgment of level 3, a committee judgment and an
    # inadmissibility decision that is not a key case.
    assert set(other_states) - in_scope == {
        "001-990107",
        "001-990108",
        "001-990110",
    }


def test_documents_against_other_states_keep_their_ranking_fields(
    other_states: dict[str, dict[str, Any]],
) -> None:
    salduz = map_record(
        HudocRecord.from_columns(other_states["001-990102"]),
        "EN FAIT\n\nLe requérant a été arrêté par la police.",
    )
    assert salduz is not None
    assert salduz["citation"] == (
        "Salduz c. Turquie [GC], n° 36391/02, 27 novembre 2008"
    )
    assert salduz["respondents"] == ["TUR"]
    assert salduz["importance"] == 1
    assert salduz["grand_chamber"] is True
    assert salduz["credit"] == CREDIT
    assert salduz["unofficial_translation"] is False
    assert salduz["court"] == "Cour européenne des droits de l'homme"

    ibrahim = map_record(
        HudocRecord.from_columns(other_states["001-990103"]),
        "THE FACTS\n\nThe applicants were arrested.",
    )
    assert ibrahim is not None
    assert ibrahim["citation"] == (
        "Ibrahim and Others v. the United Kingdom [GC], nos. 50541/08 and "
        "3 others, 13 September 2016"
    )
    assert ibrahim["respondents"] == ["GBR"]

    chamber = map_record(
        HudocRecord.from_columns(other_states["001-990105"]),
        "THE FACTS\n\nThe applicant complains.",
    )
    assert chamber is not None
    assert chamber["citation"] == "C.D. v. Italy, no. 12002/16, 4 March 2021"
    assert chamber["respondents"] == ["ITA"]
    assert chamber["importance"] == 3
    assert chamber["grand_chamber"] is False
