"""Rebuild the Geneva chamber sources from the Pouvoir judiciaire export.

The three Geneva Cour de justice sources (``chambre_civile``,
``chambre_administrative``, ``chambre_penale``) are built from one export of
the court's database: a JSON-lines file (``decis_internet.json``), one
decision per line, with French field names. This command reads it once,
routes each record to its chamber by collection (``coll_nom``, see
:mod:`lr_search.geneva_export`), translates and normalises it like
``scripts/elasticsearch_loader.py`` (:mod:`literev.libs.etl`) and bulk-loads
it into a new version ``<chamber>-<timestamp>`` created with the case-law
mapping. Only when every chamber loaded completely does it point each alias
at its new version (:func:`lr_search.swap_alias`), deleting the previous
one; on any failure the new indexes are deleted and the sources stay as
they were.

A new version that would hold far fewer decisions than the one it replaces
(a truncated or partial export) is refused: see ``--min-ratio``.

Examples
--------
Count what the export holds, per collection and chamber, change nothing::

    python manage.py import_geneva_export /data/decis_internet.json --dry-run

Rebuild the three chambers; the first rebuild of a chamber restored from a
snapshot (a concrete index, not an alias) needs ``--migrate-concrete-index``::

    python manage.py import_geneva_export /data/decis_internet.json \\
        --migrate-concrete-index

Afterwards rerun ``es-legal-setup`` (its write block on the chambers applies
to the version it finds) and take a new snapshot.
"""

from __future__ import annotations

import copy

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from django.conf import settings
from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)

from literev.libs.etl import DataNormalizer, DataTranslator
from lr_search import (
    alias_state,
    case_law_index_body,
    swap_alias,
    swap_refusal,
    versioned_index_name,
)
from lr_search.geneva_export import (
    GENEVA_CHAMBERS,
    ExportSummary,
    iter_chamber_records,
    looks_like_json_array,
)

_REQUEST_TIMEOUT_S = 120
BULK_CHUNK_SIZE = 500
# The language of every decision of the Geneva chambers.
GENEVA_LANGUAGE = "fr"


class ImportFailed(RuntimeError):
    """The import stopped; every source was left unchanged."""


def _body(response: Any) -> Any:
    return getattr(response, "body", response)


@dataclass
class ChamberLoad:
    """One chamber being loaded into its new version."""

    source: str
    new_index: str
    previous_count: int = 0
    errors: list[str] = field(default_factory=list)
    swapped: bool = False


class Command(BaseCommand):
    help = (
        "Rebuild the Geneva chamber sources (chambre_civile, "
        "chambre_administrative, chambre_penale) from the court's "
        "JSON-lines export."
    )
    #: Decisions indexed without dates the normaliser could not read.
    undated = 0

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("export", help="Path of the JSON-lines export.")
        parser.add_argument(
            "--chamber",
            default="",
            help=(
                "Comma-separated chambers to rebuild (default: all three); "
                "records of the other chambers are skipped."
            ),
        )
        parser.add_argument(
            "--min-ratio",
            type=float,
            default=0.95,
            help=(
                "Refuse to replace a chamber whose new version holds fewer "
                "decisions than this share of the current one (default "
                "0.95; 0 disables the check)."
            ),
        )
        parser.add_argument(
            "--migrate-concrete-index",
            action="store_true",
            help=(
                "Allow replacing a chamber that is a concrete index (one "
                "restored from a snapshot or loaded before aliases)."
            ),
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Read the export and report its counts, change nothing.",
        )

    def _client(self) -> Any:
        from elasticsearch import Elasticsearch

        return Elasticsearch(
            [getattr(settings, "ES_HOST_URL", "")],
            basic_auth=(
                getattr(settings, "ES_USERNAME", ""),
                getattr(settings, "ES_PASSWORD", ""),
            ),
            verify_certs=bool(getattr(settings, "ES_SSL_CERTS", False)),
            request_timeout=_REQUEST_TIMEOUT_S,
        )

    # -- input -----------------------------------------------------------

    def _chambers(self, raw: str) -> list[str]:
        wanted = [name.strip() for name in raw.split(",") if name.strip()]
        unknown = [name for name in wanted if name not in GENEVA_CHAMBERS]
        if unknown:
            raise CommandError(
                f"Unknown chamber(s): {', '.join(unknown)}. Expected "
                f"{', '.join(GENEVA_CHAMBERS)}."
            )
        return wanted or list(GENEVA_CHAMBERS)

    def _lines(self, path: Path) -> Iterator[str]:
        with path.open(encoding="utf-8") as handle:
            if looks_like_json_array(handle.read(4096)):
                raise CommandError(
                    f"{path} is one JSON array, not JSON lines. Convert it "
                    f"first: jq -c '.[]' {path.name} > export.jsonl"
                )
            handle.seek(0)
            yield from handle

    def _document(self, record: dict[str, Any]) -> dict[str, Any]:
        """Translate and normalise one export record for indexing.

        The export records no language; the Geneva chambers decide in
        French, and a decision without ``language`` loses the language boost
        of French searches.
        """
        doc = DataTranslator().translate_document_fields(copy.deepcopy(record))
        doc["language"] = doc.get("language") or GENEVA_LANGUAGE
        try:
            return DataNormalizer().normalize_document(doc)
        except (ValueError, TypeError, KeyError):
            # An unexpected date format must not drop the decision: index it
            # without the dates the normaliser could not read.
            self.undated += 1
            doc["decision_date"] = None
            for appeal in doc.get("appeals") or []:
                for name in (
                    "creation_timestamp",
                    "modification_timestamp",
                    "start_date",
                    "end_date",
                    "modification_date",
                ):
                    appeal[name] = None
            return doc

    # -- reporting -------------------------------------------------------

    def _report(self, summary: ExportSummary) -> None:
        self.stdout.write(f"Records read: {summary.lines}")
        for collection, count in sorted(summary.by_collection.items()):
            self.stdout.write(f"  {collection}: {count}")
        for chamber in GENEVA_CHAMBERS:
            if chamber in summary.by_chamber or chamber in summary.duplicates:
                self.stdout.write(
                    f"{chamber}: {summary.by_chamber[chamber]} decisions"
                    + (
                        f" ({summary.duplicates[chamber]} repeated keys, "
                        "last record kept)"
                        if summary.duplicates[chamber]
                        else ""
                    )
                )
        if summary.skipped_collections:
            skipped = ", ".join(
                f"{name} ({count})"
                for name, count in sorted(summary.skipped_collections.items())
            )
            self.stdout.write(f"Skipped collections: {skipped}")
        if self.undated:
            self.stderr.write(
                f"{self.undated} decision(s) had dates in an unknown format "
                "and were indexed without them."
            )
        if summary.invalid_lines:
            self.stderr.write(
                f"{len(summary.invalid_lines)} line(s) are not JSON objects "
                f"(first: line {summary.invalid_lines[0]})."
            )
        if summary.missing_key_lines:
            self.stderr.write(
                f"{len(summary.missing_key_lines)} record(s) have no "
                f"cle_fiche (first: line {summary.missing_key_lines[0]})."
            )

    # -- loading ---------------------------------------------------------

    def _prepare(
        self, client: Any, chambers: list[str], replace_concrete: bool
    ) -> dict[str, ChamberLoad]:
        loads: dict[str, ChamberLoad] = {}
        refusals: list[str] = []
        for chamber in chambers:
            state = alias_state(client, chamber)
            refusal = swap_refusal(state, replace_concrete=replace_concrete)
            if refusal:
                if state.concrete:
                    refusal += " Add --migrate-concrete-index to replace it."
                refusals.append(refusal)
                continue
            previous = (
                _body(client.count(index=list(state.indices)))["count"]
                if state.exists
                else 0
            )
            loads[chamber] = ChamberLoad(
                source=chamber,
                new_index=versioned_index_name(chamber),
                previous_count=previous,
            )
            # Keep the field types of the current version (dates, keywords)
            # and add the case-law text analyzer.
            properties: dict[str, Any] = {}
            if state.exists:
                mapping = _body(
                    client.indices.get_mapping(index=list(state.indices))
                )
                for entry in mapping.values():
                    for name, spec in (
                        entry.get("mappings", {}).get("properties", {}).items()
                    ):
                        properties.setdefault(name, spec)
            client.indices.create(
                index=loads[chamber].new_index,
                **case_law_index_body(properties),
            )
        if refusals:
            self._discard(client, loads)
            raise CommandError(" ".join(refusals))
        return loads

    def _actions(
        self,
        lines: Iterator[str],
        loads: dict[str, ChamberLoad],
        summary: ExportSummary,
    ) -> Iterator[dict[str, Any]]:
        for chamber, key, record in iter_chamber_records(
            lines, summary, chambers=loads
        ):
            yield {
                "_op_type": "index",
                "_index": loads[chamber].new_index,
                "_id": key,
                "_source": self._document(record),
            }

    def _load(
        self,
        client: Any,
        path: Path,
        loads: dict[str, ChamberLoad],
        summary: ExportSummary,
    ) -> None:
        from elasticsearch.helpers import streaming_bulk

        by_index = {load.new_index: load for load in loads.values()}
        for ok, item in streaming_bulk(
            client,
            self._actions(self._lines(path), loads, summary),
            chunk_size=BULK_CHUNK_SIZE,
            raise_on_error=False,
            max_retries=3,
        ):
            result = item.get("index", {})
            load = by_index.get(result.get("_index", ""))
            if load is None:
                continue
            if ok:
                continue
            if len(load.errors) < 5:
                load.errors.append(
                    f"{result.get('_id')}: {result.get('error')}"
                )
            else:
                load.errors.append("")
        for load in loads.values():
            client.indices.refresh(index=load.new_index)

    def _check(
        self,
        client: Any,
        loads: dict[str, ChamberLoad],
        summary: ExportSummary,
        min_ratio: float,
    ) -> None:
        problems: list[str] = []
        for chamber, load in loads.items():
            stored = _body(client.count(index=load.new_index))["count"]
            expected = summary.by_chamber[chamber]
            if load.errors:
                shown = "; ".join(error for error in load.errors if error)
                problems.append(
                    f"{chamber}: {len(load.errors)} decision(s) were refused "
                    f"({shown})"
                )
            elif stored != expected:
                problems.append(
                    f"{chamber}: {stored} of {expected} decisions stored"
                )
            elif expected == 0:
                problems.append(f"{chamber}: the export holds no decision")
            elif (
                min_ratio > 0
                and load.previous_count
                and stored < min_ratio * load.previous_count
            ):
                problems.append(
                    f"{chamber}: {stored} decisions would replace "
                    f"{load.previous_count} (below --min-ratio {min_ratio})"
                )
        if problems:
            raise ImportFailed("; ".join(problems))

    def _discard(self, client: Any, loads: dict[str, ChamberLoad]) -> None:
        """Delete the new versions no alias points to yet."""
        for load in loads.values():
            if not load.swapped:
                client.indices.delete(
                    index=load.new_index, ignore_unavailable=True
                )

    # -- entry point -----------------------------------------------------

    def handle(self, *args: Any, **options: Any) -> None:
        path = Path(options["export"])
        if not path.is_file():
            raise CommandError(f"No export at {path}.")
        chambers = self._chambers(options["chamber"])
        self.undated = 0

        if options["dry_run"]:
            summary = ExportSummary()
            for _ in iter_chamber_records(
                self._lines(path), summary, chambers=chambers
            ):
                pass
            self._report(summary)
            return

        client = self._client()
        if not client.ping():
            raise CommandError(
                f"Elasticsearch is not reachable at {settings.ES_HOST_URL}."
            )
        replace_concrete: bool = options["migrate_concrete_index"]
        loads = self._prepare(client, chambers, replace_concrete)
        summary = ExportSummary()
        try:
            self._load(client, path, loads, summary)
            self._report(summary)
            self._check(client, loads, summary, options["min_ratio"])
            # All or nothing: re-check every alias (an import may have
            # changed one meanwhile) before swapping the first.
            late = [
                refusal
                for refusal in (
                    swap_refusal(
                        alias_state(client, chamber),
                        load.new_index,
                        replace_concrete=replace_concrete,
                    )
                    for chamber, load in loads.items()
                )
                if refusal
            ]
            if late:
                raise ImportFailed(" ".join(late))
            for chamber, load in loads.items():
                removed = swap_alias(
                    client,
                    chamber,
                    load.new_index,
                    replace_concrete=replace_concrete,
                )
                load.swapped = True
                self.stdout.write(
                    f"{chamber}: {summary.by_chamber[chamber]} decisions, "
                    f"alias now points to {load.new_index}"
                    + (f" (removed {', '.join(removed)})" if removed else "")
                    + "."
                )
        except BaseException as error:
            self._discard(client, loads)
            if isinstance(error, ImportFailed):
                raise CommandError(
                    f"Import refused, every chamber left unchanged: {error}"
                ) from error
            raise
        self.stdout.write(
            "Done. Rerun es-legal-setup (write block on the chambers) and "
            "take a new snapshot."
        )
