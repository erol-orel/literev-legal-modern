"""Versioned Elasticsearch indexes behind an alias.

A rebuild writes into a new index ``<alias>-<UTC timestamp>`` and, once it
is complete, points ``alias`` at it and drops the indexes the alias named
before, in one atomic ``_aliases`` request: readers never see a gap or a
half-built index.

The swap only deletes indexes it can tell were made this way, the versions
of the alias (``<alias>-<digits>``), plus, when the caller explicitly allows
it, a concrete index called ``alias`` built before aliases were used. Any
other index behind the alias makes it refuse, so a mistyped alias cannot
destroy data the caller cannot rebuild.

A rebuild that stops before its swap leaves a version the alias does not
name (:func:`detached_versions`); the caller can resume filling it, or
delete it before starting over.
"""

from __future__ import annotations

import dataclasses
import datetime as dt

from typing import Any

__all__ = [
    "AliasState",
    "AliasSwapRefused",
    "alias_state",
    "detached_versions",
    "is_version_of",
    "swap_alias",
    "swap_refusal",
    "versioned_index_name",
]


class AliasSwapRefused(RuntimeError):
    """The swap would delete an index that is not a version of the alias."""


@dataclasses.dataclass(frozen=True)
class AliasState:
    """What ``alias`` currently is in the cluster.

    ``indices`` are the indexes behind the alias; ``concrete`` is set when
    ``alias`` is itself a concrete index (``indices`` is then ``(alias,)``).
    """

    alias: str
    indices: tuple[str, ...]
    concrete: bool

    @property
    def exists(self) -> bool:
        return bool(self.indices)


def _body(response: Any) -> Any:
    return getattr(response, "body", response)


def alias_state(client: Any, alias: str) -> AliasState:
    """Resolve ``alias`` to the index(es) holding its documents."""
    if client.indices.exists_alias(name=alias):
        names = tuple(sorted(_body(client.indices.get_alias(name=alias))))
        return AliasState(alias=alias, indices=names, concrete=False)
    if client.indices.exists(index=alias):
        return AliasState(alias=alias, indices=(alias,), concrete=True)
    return AliasState(alias=alias, indices=(), concrete=False)


def versioned_index_name(alias: str, now: dt.datetime | None = None) -> str:
    """Name of a new version of ``alias``: ``<alias>-<UTC timestamp>``."""
    moment = now or dt.datetime.now(dt.UTC)
    return f"{alias}-{moment:%Y%m%d%H%M%S%f}"


def is_version_of(index: str, alias: str) -> bool:
    """Whether ``index`` is named like a version of ``alias``."""
    prefix = f"{alias}-"
    suffix = index[len(prefix) :]
    return index.startswith(prefix) and suffix.isdigit()


def detached_versions(client: Any, alias: str) -> list[str]:
    """Versions of ``alias`` the alias does not point to, oldest first.

    Parameters
    ----------
    client : Any
        An ``elasticsearch.Elasticsearch`` client.
    alias : str
        The alias readers search.

    Returns
    -------
    list[str]
        Indexes named ``<alias>-<digits>`` (:func:`is_version_of`) that
        are not behind the alias: rebuilds that did not finish.
    """
    served = set(alias_state(client, alias).indices)
    names = _body(client.indices.get(index=f"{alias}-*"))
    return sorted(
        name
        for name in names or ()
        if is_version_of(name, alias) and name not in served
    )


def swap_refusal(
    state: AliasState, new_index: str = "", *, replace_concrete: bool = False
) -> str:
    """Why swapping ``state.alias`` to a new index must not happen.

    Returns an empty string when the swap is safe: every index it would
    delete is a version of the alias, or the concrete index named like the
    alias with ``replace_concrete``.

    Parameters
    ----------
    state : AliasState
        The alias as :func:`alias_state` resolved it.
    new_index : str
        The index the alias will point to (never deleted).
    replace_concrete : bool
        Allow replacing a concrete index named like the alias.

    Returns
    -------
    str
        The reason to refuse, or ``""``.
    """
    if state.concrete:
        if replace_concrete:
            return ""
        return (
            f"'{state.alias}' is a concrete index, not an alias: replacing "
            "it would delete it, and it may hold data this import cannot "
            "rebuild."
        )
    foreign = [
        index
        for index in state.indices
        if index != new_index and not is_version_of(index, state.alias)
    ]
    if foreign:
        return (
            f"alias '{state.alias}' points to {', '.join(foreign)}, which "
            f"are not versions of it ('{state.alias}-<digits>'): refusing "
            "to delete them."
        )
    return ""


def swap_alias(
    client: Any,
    alias: str,
    new_index: str,
    *,
    replace_concrete: bool = False,
) -> list[str]:
    """Point ``alias`` at ``new_index`` and drop what it named before.

    One atomic ``_aliases`` request removes the previous versions (or the
    concrete index called ``alias``, with ``replace_concrete``) and adds the
    alias, so the name never stops resolving.

    Parameters
    ----------
    client : Any
        An ``elasticsearch.Elasticsearch`` client.
    alias : str
        The alias readers search.
    new_index : str
        The complete new index.
    replace_concrete : bool
        Allow replacing a concrete index named like the alias (the first
        rebuild of an index created before aliases were used).

    Returns
    -------
    list[str]
        The indexes that were deleted.

    Raises
    ------
    AliasSwapRefused
        When the swap would delete an index that is not a version of the
        alias (see :func:`swap_refusal`); nothing is changed.
    """
    state = alias_state(client, alias)
    refusal = swap_refusal(state, new_index, replace_concrete=replace_concrete)
    if refusal:
        raise AliasSwapRefused(refusal)
    previous = [index for index in state.indices if index != new_index]
    actions: list[dict[str, Any]] = [
        {"remove_index": {"index": index}} for index in previous
    ]
    actions.append({"add": {"index": new_index, "alias": alias}})
    client.indices.update_aliases(actions=actions)
    return previous
