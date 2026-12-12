"""Index documents of a commentary, one per margin paragraph."""

from __future__ import annotations

from typing import Any

from lr_commentary.content import parse_content
from lr_commentary.index import index_mapping
from lr_commentary.mapping import (
    LICENCE,
    LICENCE_URL,
    citation_stem,
    paragraph_documents,
    short_citation,
)
from lr_commentary.works import Listed


def test_short_citation_fills_the_margin_number() -> None:
    template = "OK-Bentele/Hongler, Art. 14 DBG N. XXX."

    assert (
        short_citation(template, "12")
        == "OK-Bentele/Hongler, Art. 14 DBG N. 12"
    )
    assert citation_stem(template) == "OK-Bentele/Hongler, Art. 14 DBG"
    assert (
        citation_stem("OK-Bentele/Hongler, Art. 14 LIFD N. XXX.")
        == "OK-Bentele/Hongler, Art. 14 LIFD"
    )


def test_short_citation_without_placeholder_or_template() -> None:
    assert (
        short_citation("OK-Muster, Art. 1 BV.", "3")
        == "OK-Muster, Art. 1 BV N. 3"
    )
    assert (
        short_citation(
            "", "4", title="Art. 1 BV", authors=("Anna Muster", "Ben Beispiel")
        )
        == "OK-Muster/Beispiel, Art. 1 BV N. 4"
    )
    assert short_citation("", "4") == ""


def _documents(
    listing: dict[str, list[dict[str, Any]]],
    detail: dict[str, Any],
    language: str,
    original_id: str,
) -> list[dict[str, Any]]:
    listed = Listed.from_item(listing[language][0])
    return paragraph_documents(
        listed,
        detail,
        parse_content(detail["content"]),
        work_key=listed.work_key,
        original_id=original_id,
        original_language="de",
        sr="642.11",
        act_abbrs=["DBG", "LIFD", "FDTA", "LIFD"],
    )


def test_original_documents_carry_citation_link_and_licence(
    listing: dict[str, list[dict[str, Any]]], detail_de: dict[str, Any]
) -> None:
    documents = _documents(listing, detail_de, "de", detail_de["id"])

    assert len(documents) == 8
    first = documents[0]
    assert first["_id"] == f"{detail_de['id']}:1"
    assert first["original"] is True
    assert first["translated"] is False
    assert first["citation"] == "OK-Bentele/Hongler, Art. 14 DBG N. 1"
    assert first["citation_long"].startswith(
        "Jeremias Bentele/Peter Hongler, Kommentierung zu Art. 14 DBG"
    )
    assert first["url"] == "https://onlinekommentar.ch/de/kommentare/dbg14#p1"
    assert first["authors"] == ["Jeremias Bentele", "Peter Hongler"]
    assert first["licence"] == LICENCE
    assert first["licence_url"] == LICENCE_URL
    assert first["act_abbrs"] == ["DBG", "FDTA", "LIFD"]
    assert first["sr"] == "642.11"
    assert first["articles"] == ["14"]
    assert first["date"] == "2026-12-08"
    assert [d["position"] for d in documents] == list(range(1, 9))
    assert {d["paragraphs"] for d in documents} == {8}


def test_translation_documents_point_to_the_original(
    listing: dict[str, list[dict[str, Any]]],
    detail_de: dict[str, Any],
    detail_fr: dict[str, Any],
) -> None:
    documents = _documents(listing, detail_fr, "fr", detail_de["id"])

    first = documents[0]
    assert first["original"] is False
    assert first["translated"] is True
    assert first["original_id"] == detail_de["id"]
    assert first["citation"] == "OK-Bentele/Hongler, Art. 14 LIFD N. 1"
    assert first["url"] == "https://onlinekommentar.ch/fr/kommentare/dbg14#p1"


def test_documents_match_the_strict_mapping(
    listing: dict[str, list[dict[str, Any]]], detail_de: dict[str, Any]
) -> None:
    fields = set(index_mapping()["mappings"]["properties"])

    for document in _documents(listing, detail_de, "de", detail_de["id"]):
        assert set(document) - {"_id"} == fields
