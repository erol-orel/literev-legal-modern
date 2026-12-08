"""``embed_sections_to_es`` writes into a versioned index behind an alias."""

from __future__ import annotations

import io

from typing import Any, Iterator
from unittest import mock

import pytest

from literev.management.commands.embed_sections_to_es import Command
from lr_search import section_index_mapping


class FakeIndices:
    """Indexes and aliases; deleting through an alias fails like ES does."""

    def __init__(
        self, indexes: set[str], aliases: dict[str, set[str]] | None = None
    ) -> None:
        self.indexes = set(indexes)
        self.aliases = {name: set(t) for name, t in (aliases or {}).items()}
        self.created: dict[str, dict[str, Any]] = {}
        self.deleted: list[str] = []

    def exists(self, *, index: str) -> bool:
        return index in self.indexes or index in self.aliases

    def exists_alias(self, *, name: str) -> bool:
        return name in self.aliases

    def get_alias(self, *, name: str) -> dict[str, Any]:
        return {index: {"aliases": {name: {}}} for index in self.aliases[name]}

    def create(self, *, index: str, **body: Any) -> None:
        assert not self.exists(index=index)
        self.indexes.add(index)
        self.created[index] = body

    def delete(self, *, index: list[str]) -> None:
        for name in index:
            assert name not in self.aliases, "ES refuses to delete an alias"
            self.indexes.remove(name)
            self.deleted.append(name)
            for targets in self.aliases.values():
                targets.discard(name)
        self.aliases = {n: t for n, t in self.aliases.items() if t}

    def update_aliases(self, *, actions: list[dict[str, Any]]) -> None:
        for action in actions:
            ((kind, spec),) = action.items()
            assert kind == "add" and spec["index"] in self.indexes
            self.aliases.setdefault(spec["alias"], set()).add(spec["index"])


class FakeClient:
    def __init__(self, indices: FakeIndices) -> None:
        self.indices = indices


def _ensure(indices: FakeIndices, recreate: bool) -> str:
    out = io.StringIO()
    command = Command(stdout=out)
    command._ensure_index(FakeClient(indices), "atf_sections", 3072, recreate)
    return out.getvalue()


def _version(indices: FakeIndices) -> str:
    (index,) = indices.aliases["atf_sections"]
    assert index.startswith("atf_sections-")
    return index


def test_a_new_index_is_a_version_behind_the_alias() -> None:
    indices = FakeIndices(set())

    output = _ensure(indices, recreate=False)

    index = _version(indices)
    assert indices.created == {index: section_index_mapping(3072)}
    assert f"created index {index} behind the alias atf_sections" in output


@pytest.mark.parametrize(
    ("indexes", "aliases"),
    [
        ({"atf_sections-1"}, {"atf_sections": {"atf_sections-1"}}),
        ({"atf_sections"}, {}),  # built before aliases: kept, written to
    ],
)
def test_an_existing_index_is_kept(
    indexes: set[str], aliases: dict[str, set[str]]
) -> None:
    indices = FakeIndices(indexes, aliases)

    _ensure(indices, recreate=False)

    assert indices.created == {}
    assert indices.deleted == []


def test_recreate_deletes_the_indexes_behind_the_alias() -> None:
    indices = FakeIndices(
        {"atf_sections-1"}, {"atf_sections": {"atf_sections-1"}}
    )

    output = _ensure(indices, recreate=True)

    assert indices.deleted == ["atf_sections-1"]
    assert _version(indices) != "atf_sections-1"
    assert "dropped atf_sections-1" in output


def test_recreate_replaces_an_index_built_before_aliases() -> None:
    indices = FakeIndices({"atf_sections"})

    _ensure(indices, recreate=True)

    assert indices.deleted == ["atf_sections"]
    assert indices.indexes == {_version(indices)}


def test_recreate_refuses_an_index_that_is_not_a_version() -> None:
    indices = FakeIndices({"atf_backup"}, {"atf_sections": {"atf_backup"}})

    with pytest.raises(ValueError, match="atf_backup"):
        _ensure(indices, recreate=True)
    assert indices.deleted == []
    assert indices.created == {}


def _chunks(source: str, limit: int) -> Iterator[dict[str, Any]]:
    for n in range(3):
        yield {
            "record_key": "ATF-1",
            "section": "Majeure",
            "text": f"chunk {n}",
            "decision_date": None,
        }


def _embed(texts: list[str], engine: str) -> list[list[float]]:
    return [[0.5] * 4 for _ in texts]


def _bulk(client: Any, actions: list[Any], **_: Any) -> tuple[int, list[Any]]:
    return len(actions), []


def _migrate(
    client: Any, embed: mock.MagicMock, bulk: mock.MagicMock, recreate: bool
) -> None:
    command = Command(stdout=io.StringIO())
    with (
        mock.patch.object(command, "_client", return_value=client),
        mock.patch.object(command, "_iter_chunks_es", side_effect=_chunks),
        mock.patch("literev.libs.chroma_utils.embed_texts", embed),
        mock.patch("elasticsearch.helpers.bulk", bulk),
    ):
        command._migrate_source(
            "atf",
            engine="openai",
            reader="es",
            batch_size=2,
            limit=0,
            recreate=recreate,
            skip_existing=False,
            dry_run=False,
        )


def test_chunks_are_written_through_the_alias() -> None:
    indices = FakeIndices(
        {"atf_sections-1"}, {"atf_sections": {"atf_sections-1"}}
    )
    bulk = mock.MagicMock(side_effect=_bulk)

    _migrate(
        FakeClient(indices), mock.MagicMock(side_effect=_embed), bulk, True
    )

    new_index = _version(indices)
    assert new_index != "atf_sections-1"
    assert indices.created[new_index] == section_index_mapping(4)
    targets = {
        action["_index"]
        for call in bulk.call_args_list
        for action in call.args[1]
    }
    assert targets == {"atf_sections"}


def test_a_refused_recreate_embeds_nothing() -> None:
    indices = FakeIndices({"atf_backup"}, {"atf_sections": {"atf_backup"}})
    embed = mock.MagicMock(side_effect=_embed)

    with pytest.raises(ValueError, match="atf_backup"):
        _migrate(FakeClient(indices), embed, mock.MagicMock(), True)
    embed.assert_not_called()
    assert indices.deleted == []
