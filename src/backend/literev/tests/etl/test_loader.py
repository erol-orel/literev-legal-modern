"""``DataLoader.load_into_es`` creates case-law indexes with elision."""

from __future__ import annotations

import json

from pathlib import Path
from typing import Any

from literev.libs.etl import DataLoader, DataReader
from lr_search import case_law_index_body


class FakeIndices:
    def __init__(self, existing: set[str]) -> None:
        self.existing = set(existing)
        self.created: dict[str, dict[str, Any]] = {}

    def exists(self, *, index: str) -> bool:
        return index in self.existing

    def create(self, *, index: str, **body: Any) -> None:
        self.created[index] = body
        self.existing.add(index)


class FakeClient:
    def __init__(self, existing: set[str]) -> None:
        self.indices = FakeIndices(existing)
        self.documents: dict[str, dict[str, Any]] = {}

    def index(self, *, index: str, document: dict[str, Any], **kwargs: Any):
        assert index in self.indices.existing
        self.documents[kwargs["id"]] = document
        return {"result": "created"}


def _loader(tmp_path: Path) -> DataLoader:
    path = tmp_path / "chambre.jsonl"
    path.write_text(
        "\n".join(
            json.dumps({"record_key": key, "document_text": "L'autorité"})
            for key in ("a", "b")
        ),
        encoding="utf-8",
    )
    return DataLoader(DataReader(str(path)))


def test_new_index_gets_the_case_law_mapping(tmp_path: Path) -> None:
    client = FakeClient(set())
    _loader(tmp_path).load_into_es(client, "chambre_penale")  # type: ignore[arg-type]
    assert client.indices.created == {"chambre_penale": case_law_index_body()}
    assert set(client.documents) == {"a", "b"}


def test_existing_index_keeps_its_mapping(tmp_path: Path) -> None:
    client = FakeClient({"chambre_penale"})
    _loader(tmp_path).load_into_es(client, "chambre_penale")  # type: ignore[arg-type]
    assert client.indices.created == {}
    assert set(client.documents) == {"a", "b"}
