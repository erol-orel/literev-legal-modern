"""Split the Geneva Pouvoir judiciaire export into the three chamber sources.

The Geneva Cour de justice decisions (sources ``chambre_civile``,
``chambre_administrative`` and ``chambre_penale``) come from one export of the
court's database, one JSON record per line (``decis_internet.json``), with the
court's French field names (``cle_fiche``, ``coll_nom``, ``document_text``…).
Each record names its *collection* in ``coll_nom`` (``collector_name`` once
translated). This module maps collections to chambers and reads the export
line by line, so the whole file never has to fit in memory.

The mapping is the one the previous app used to build its indexes
(thegraphnetwork-literev/literev-legal issue #408); the counts it reported
for that export are kept in ``docs/services/elasticsearch.md``.
"""

from __future__ import annotations

import dataclasses
import json

from collections import Counter
from collections.abc import Iterable, Iterator
from typing import Any

#: Collection (``coll_nom``, lower case) → chamber source key.
GENEVA_COLLECTIONS: dict[str, str] = {
    # Chambre civile: arrêts (ACJC), sommaires, chambre des baux et loyers
    # (CABL), chambre des prud'hommes (CAPH), surveillance (DAS) and
    # surveillance des offices des poursuites et faillites (DCSO).
    "acjc": "chambre_civile",
    "sommaires": "chambre_civile",
    "cabl": "chambre_civile",
    "caph": "chambre_civile",
    "das": "chambre_civile",
    "dcso": "chambre_civile",
    # Chambre administrative (ATA), contrôle des communes (DCCR),
    # chambre constitutionnelle (CST) and assurances sociales (ATAS).
    "ata": "chambre_administrative",
    "dccr": "chambre_administrative",
    "cst": "chambre_administrative",
    "atas": "chambre_administrative",
    # Chambre pénale d'appel et de révision (PARP) and chambre pénale de
    # recours (PCPR).
    "parp": "chambre_penale",
    "pcpr": "chambre_penale",
}

GENEVA_CHAMBERS: tuple[str, ...] = (
    "chambre_civile",
    "chambre_administrative",
    "chambre_penale",
)

#: Field holding the decision's stable key, before and after translation.
RECORD_KEY_FIELDS = ("cle_fiche", "record_key")
#: Field holding the collection, before and after translation.
COLLECTION_FIELDS = ("coll_nom", "collector_name")


def collection_of(record: dict[str, Any]) -> str:
    """
    Return the record's collection, lower case, or ``""``.

    Parameters
    ----------
    record : dict[str, Any]
        One export record (French or translated field names).

    Returns
    -------
    str
        The collection code, e.g. ``"acjc"``.
    """
    for field in COLLECTION_FIELDS:
        value = record.get(field)
        if isinstance(value, str) and value.strip():
            return value.strip().lower()
    return ""


def chamber_of(record: dict[str, Any]) -> str:
    """
    Return the chamber source a record belongs to, or ``""`` if none.

    Parameters
    ----------
    record : dict[str, Any]
        One export record.

    Returns
    -------
    str
        ``chambre_civile``, ``chambre_administrative``, ``chambre_penale``
        or ``""`` for a collection outside the three chambers.
    """
    return GENEVA_COLLECTIONS.get(collection_of(record), "")


def record_key_of(record: dict[str, Any]) -> str:
    """
    Return the record's key (``cle_fiche``) as a string, or ``""``.

    Parameters
    ----------
    record : dict[str, Any]
        One export record.

    Returns
    -------
    str
        The key, used as the Elasticsearch document id.
    """
    for field in RECORD_KEY_FIELDS:
        value = record.get(field)
        if value is not None and str(value).strip():
            return str(value).strip()
    return ""


@dataclasses.dataclass
class ExportSummary:
    """What a pass over the export found.

    ``by_collection`` counts every record read, ``by_chamber`` the distinct
    decisions per chamber (a key seen twice counts once: the later record
    replaces the earlier one, as an Elasticsearch upsert would).
    """

    lines: int = 0
    by_collection: Counter[str] = dataclasses.field(default_factory=Counter)
    by_chamber: Counter[str] = dataclasses.field(default_factory=Counter)
    duplicates: Counter[str] = dataclasses.field(default_factory=Counter)
    skipped_collections: Counter[str] = dataclasses.field(
        default_factory=Counter
    )
    invalid_lines: list[int] = dataclasses.field(default_factory=list)
    missing_key_lines: list[int] = dataclasses.field(default_factory=list)


def iter_chamber_records(
    lines: Iterable[str],
    summary: ExportSummary,
    chambers: Iterable[str] = GENEVA_CHAMBERS,
) -> Iterator[tuple[str, str, dict[str, Any]]]:
    """
    Yield ``(chamber, record_key, record)`` for each usable export line.

    Blank lines are ignored. Lines that are not a JSON object, records
    without a key and collections outside ``chambers`` are counted in
    ``summary`` and skipped; nothing raises, so one bad line does not stop a
    rebuild (the caller decides whether the counts are acceptable).

    Parameters
    ----------
    lines : Iterable[str]
        The export, one JSON record per line.
    summary : ExportSummary
        Filled while iterating.
    chambers : Iterable[str]
        The chamber sources wanted; records of the others are skipped.

    Yields
    ------
    tuple[str, str, dict[str, Any]]
        The chamber source, the record key and the record.
    """
    wanted = set(chambers)
    seen: dict[str, set[str]] = {chamber: set() for chamber in wanted}
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        summary.lines += 1
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            summary.invalid_lines.append(number)
            continue
        if not isinstance(record, dict):
            summary.invalid_lines.append(number)
            continue
        collection = collection_of(record)
        summary.by_collection[collection or "(none)"] += 1
        chamber = GENEVA_COLLECTIONS.get(collection, "")
        if chamber not in wanted:
            summary.skipped_collections[collection or "(none)"] += 1
            continue
        key = record_key_of(record)
        if not key:
            summary.missing_key_lines.append(number)
            continue
        if key in seen[chamber]:
            summary.duplicates[chamber] += 1
        else:
            seen[chamber].add(key)
            summary.by_chamber[chamber] += 1
        yield chamber, key, record


def looks_like_json_array(first_chunk: str) -> bool:
    """
    Whether an export starts like one JSON array rather than JSON lines.

    Parameters
    ----------
    first_chunk : str
        The first characters of the file.

    Returns
    -------
    bool
        ``True`` when the first non-blank character is ``[``.
    """
    return first_chunk.lstrip().startswith("[")
