"""The ``es`` reader of ``embed_sections_to_es``: chunks cut from a case-law index."""

from __future__ import annotations

from typing import Any
from unittest import mock

from literev.management.commands.embed_sections_to_es import Command

REASONING = "Erwägungen:\n\n" + "\n".join(
    f"{n}. Das Bundesgericht hält fest, dass die Rüge unbegründet ist."
    for n in range(1, 12)
)
DECISION = (
    "Regeste: Art. 429 StPO; Genugtuung für ungerechtfertigte Haft. "
    "Der Tagesansatz von Fr. 200.- ist ein Ausgangspunkt.\n\n"
    "Sachverhalt:\n\nA. A. wurde vom 1. März bis 15. Juli in "
    "Untersuchungshaft versetzt. Das Verfahren wurde später eingestellt "
    "und eine Genugtuung verweigert, wogegen sie Beschwerde erhob.\n\n"
    f"{REASONING}\n"
)
HITS = [
    {
        "_source": {
            "record_key": "atf-1",
            "document_text": DECISION,
            "decision_date": "2021-05-03",
        }
    },
    {"_source": {"record_key": "", "document_text": DECISION}},
    {"_source": {"record_key": "atf-2", "document_text": ""}},
]


def _chunks(limit: int = 0) -> list[dict[str, Any]]:
    command = Command()
    with (
        mock.patch.object(command, "_client"),
        mock.patch(
            "elasticsearch.helpers.scan", return_value=iter(HITS)
        ) as scan,
    ):
        chunks = list(command._iter_chunks_es("atf", limit))
    assert scan.call_args.kwargs["index"] == "atf"
    return chunks


def test_decisions_are_cut_into_their_sections() -> None:
    chunks = _chunks()

    assert {c["record_key"] for c in chunks} == {"atf-1"}
    assert [c["section"] for c in chunks] == [
        "Majeure",
        "Mineure-Faits",
        "Mineure-Subsommation",
    ]
    assert "Fr. 200.-" in chunks[0]["text"]
    assert all(c["decision_date"] == "2021-05-03" for c in chunks)


def test_the_limit_counts_chunks() -> None:
    assert len(_chunks(limit=2)) == 2


def test_chunk_ids_are_stable_per_decision() -> None:
    first = [c["doc_id"] for c in Command._with_ids(iter(_chunks()))]
    second = [c["doc_id"] for c in Command._with_ids(iter(_chunks()))]

    assert first == second
    assert len(set(first)) == len(first)
