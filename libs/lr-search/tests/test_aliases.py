from __future__ import annotations

import datetime as dt

from typing import Any

import pytest

from lr_search import (
    AliasState,
    AliasSwapRefused,
    alias_state,
    detached_versions,
    is_version_of,
    swap_alias,
    swap_refusal,
    versioned_index_name,
)


class FakeIndices:
    """Indexes and aliases; ``update_aliases`` applies actions atomically."""

    def __init__(
        self, indexes: set[str], aliases: dict[str, set[str]] | None = None
    ) -> None:
        self.indexes = set(indexes)
        self.aliases = {name: set(t) for name, t in (aliases or {}).items()}
        self.requests: list[list[dict[str, Any]]] = []

    def exists(self, *, index: str) -> bool:
        return index in self.indexes or index in self.aliases

    def exists_alias(self, *, name: str) -> bool:
        return name in self.aliases

    def get_alias(self, *, name: str) -> dict[str, Any]:
        return {index: {"aliases": {name: {}}} for index in self.aliases[name]}

    def get(self, *, index: str) -> dict[str, Any]:
        assert index.endswith("*")
        prefix = index[:-1]
        return {name: {} for name in self.indexes if name.startswith(prefix)}

    def update_aliases(self, *, actions: list[dict[str, Any]]) -> None:
        self.requests.append(actions)
        indexes = set(self.indexes)
        aliases = {name: set(t) for name, t in self.aliases.items()}
        for action in actions:
            ((kind, spec),) = action.items()
            if kind == "remove_index":
                indexes.remove(spec["index"])
                for targets in aliases.values():
                    targets.discard(spec["index"])
            else:
                assert kind == "add"
                assert spec["index"] in indexes
                aliases.setdefault(spec["alias"], set()).add(spec["index"])
        assert not set(aliases) & indexes, "an alias named like an index"
        self.indexes = indexes
        self.aliases = {name: t for name, t in aliases.items() if t}


class FakeClient:
    def __init__(self, indices: FakeIndices) -> None:
        self.indices = indices


def test_versioned_index_name_is_a_version_of_the_alias() -> None:
    name = versioned_index_name(
        "atf", dt.datetime(2026, 12, 1, 12, 30, 5, 42, tzinfo=dt.UTC)
    )
    assert name == "atf-20261201123005000042"
    assert is_version_of(name, "atf")


@pytest.mark.parametrize(
    "index",
    ["atf", "atf-", "atf-new", "atf_avant_1954-1", "chambre_penale", "xatf-1"],
)
def test_is_version_of_rejects_other_names(index: str) -> None:
    assert not is_version_of(index, "atf")


def test_alias_state() -> None:
    indices = FakeIndices({"atf-1", "zh_og"}, aliases={"atf": {"atf-1"}})
    client = FakeClient(indices)
    assert alias_state(client, "atf") == AliasState("atf", ("atf-1",), False)
    assert alias_state(client, "zh_og") == AliasState(
        "zh_og", ("zh_og",), True
    )
    assert not alias_state(client, "vd_tc").exists


def test_swap_creates_the_alias() -> None:
    indices = FakeIndices({"atf-1"})
    assert swap_alias(FakeClient(indices), "atf", "atf-1") == []
    assert indices.aliases == {"atf": {"atf-1"}}


def test_swap_moves_the_alias_and_drops_the_previous_version() -> None:
    indices = FakeIndices({"atf-1", "atf-2"}, aliases={"atf": {"atf-1"}})
    assert swap_alias(FakeClient(indices), "atf", "atf-2") == ["atf-1"]
    assert indices.requests == [
        [
            {"remove_index": {"index": "atf-1"}},
            {"add": {"index": "atf-2", "alias": "atf"}},
        ]
    ]
    assert indices.indexes == {"atf-2"}
    assert indices.aliases == {"atf": {"atf-2"}}


def test_swap_to_the_current_index_deletes_nothing() -> None:
    indices = FakeIndices({"atf-1"}, aliases={"atf": {"atf-1"}})
    assert swap_alias(FakeClient(indices), "atf", "atf-1") == []
    assert indices.indexes == {"atf-1"}


def test_swap_refuses_to_replace_a_concrete_index_by_default() -> None:
    indices = FakeIndices({"chambre_penale", "chambre_penale-1"})
    with pytest.raises(AliasSwapRefused, match="concrete index"):
        swap_alias(FakeClient(indices), "chambre_penale", "chambre_penale-1")
    assert indices.requests == []
    assert indices.indexes == {"chambre_penale", "chambre_penale-1"}


def test_swap_replaces_a_concrete_index_when_allowed() -> None:
    indices = FakeIndices({"atf", "atf-1"})
    removed = swap_alias(
        FakeClient(indices), "atf", "atf-1", replace_concrete=True
    )
    assert removed == ["atf"]
    # One request: the old index goes and the alias comes in the same call.
    assert indices.requests == [
        [
            {"remove_index": {"index": "atf"}},
            {"add": {"index": "atf-1", "alias": "atf"}},
        ]
    ]
    assert indices.aliases == {"atf": {"atf-1"}}


def test_swap_refuses_to_delete_indexes_that_are_not_versions() -> None:
    indices = FakeIndices(
        {"penal_2024", "chambre_penale-1"},
        aliases={"chambre_penale": {"penal_2024"}},
    )
    with pytest.raises(AliasSwapRefused, match="penal_2024"):
        swap_alias(
            FakeClient(indices),
            "chambre_penale",
            "chambre_penale-1",
            replace_concrete=True,
        )
    assert indices.requests == []


def test_swap_refusal_is_empty_when_safe() -> None:
    assert swap_refusal(AliasState("atf", (), False)) == ""
    assert swap_refusal(AliasState("atf", ("atf-1",), False), "atf-2") == ""
    assert swap_refusal(AliasState("atf", ("atf",), True)) != ""


def test_detached_versions_are_unfinished_rebuilds() -> None:
    indices = FakeIndices(
        {"atf-1", "atf-3", "atf-2", "atf-old", "atf_avant_1954-1"},
        aliases={"atf": {"atf-2"}},
    )
    assert detached_versions(FakeClient(indices), "atf") == ["atf-1", "atf-3"]
    assert detached_versions(FakeClient(FakeIndices(set())), "atf") == []
