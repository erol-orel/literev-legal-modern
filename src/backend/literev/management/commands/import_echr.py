"""Import European Court of Human Rights case law from HUDOC into ES.

Pages through HUDOC (https://hudoc.echr.coe.int) for the judgments and
decisions against a respondent state (default Switzerland, ``CHE``), in
French and English, downloads each document's text, maps it with
``lr_echr.map_record`` and bulk-indexes it into the ``echr`` case-law index.
French and English versions of a case are separate HUDOC documents and are
both imported.

Examples
--------
Preview five documents concerning Article 5 without writing anything::

    python manage.py import_echr --article 5 --limit 5 --dry-run

Import every Swiss judgment and decision in French and English::

    python manage.py import_echr

Add what HUDOC published since the last run, without re-downloading the
documents already indexed::

    python manage.py import_echr --since 2026-01-01 --skip-existing

Documents are indexed under their HUDOC ``itemid`` (the ``record_key``), so a
re-run overwrites instead of duplicating. Older decisions that HUDOC only has
as scans are read from the OCR text layer of their PDF rendition and flagged
``ocr: true``. HUDOC lists a placeholder for the other official language of
a judgment until its translation is published; placeholders are skipped
without a download. A document whose text HUDOC does not serve (HTTP 204) or
that fails to download is skipped too; all are counted in the summary and
the import goes on.

ECHR documents may be reproduced for private use and for information and
education purposes with the credit « © ECHR-CEDH » (stored in the ``credit``
field); commercial use needs the Court's prior written permission. See
``docs/echr-integration.md``.
"""

from __future__ import annotations

import datetime
import json
import logging

from typing import Any, Iterator

from django.conf import settings
from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)

from lr_echr import (
    COLLECTIONS,
    SOURCE_KEY,
    HudocClient,
    HudocError,
    HudocQuery,
    map_record,
)
from lr_search.indexing import bulk_index_action

logger = logging.getLogger(__name__)

_DEFAULT_BULK_SIZE = 100
_PREVIEW_DOCUMENTS = 3
_PREVIEW_TEXT_CHARS = 600
_REPORTED_FAILURES = 20


def _csv(value: str) -> tuple[str, ...]:
    return tuple(item.strip() for item in value.split(",") if item.strip())


def _date(value: str | None, option: str) -> datetime.date | None:
    if not value:
        return None
    try:
        return datetime.date.fromisoformat(value)
    except ValueError as exc:
        raise CommandError(
            f"{option} must be an ISO date (YYYY-MM-DD), got {value!r}."
        ) from exc


def build_query(options: dict[str, Any]) -> HudocQuery:
    """Return the HUDOC query described by the command ``options``.

    Raises
    ------
    CommandError
        When an option value is invalid.
    """
    try:
        return HudocQuery(
            respondents=tuple(
                code.upper() for code in _csv(options["respondent"])
            ),
            collections=tuple(
                name.upper() for name in _csv(options["collections"])
            ),
            languages=tuple(
                code.upper() for code in _csv(options["languages"])
            ),
            since=_date(options["since"], "--since"),
            until=_date(options["until"], "--until"),
            articles=_csv(options["article"] or ""),
        )
    except ValueError as exc:
        raise CommandError(str(exc)) from exc


class Command(BaseCommand):
    help = (
        "Import ECtHR judgments and decisions from HUDOC into the echr "
        "Elasticsearch index."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--respondent",
            default="CHE",
            help=(
                "Respondent state(s), ISO alpha-3 codes separated by commas "
                "(default CHE)."
            ),
        )
        parser.add_argument(
            "--languages",
            default="fre,eng",
            help="HUDOC languages separated by commas: fre, eng.",
        )
        collections = ", ".join(sorted(name.lower() for name in COLLECTIONS))
        parser.add_argument(
            "--collections",
            default="judgments,decisions",
            help=(
                "HUDOC collections separated by commas (default "
                f"judgments,decisions; one of {collections})."
            ),
        )
        parser.add_argument(
            "--since",
            default=None,
            help="Only documents dated on or after this ISO date.",
        )
        parser.add_argument(
            "--until",
            default=None,
            help="Only documents dated on or before this ISO date.",
        )
        parser.add_argument(
            "--article",
            default="",
            help=(
                "Convention article(s) in HUDOC notation separated by "
                "commas, e.g. 5 or 5-5,P1-1 (default: all)."
            ),
        )
        parser.add_argument(
            "--limit",
            type=int,
            default=0,
            help="Stop after N imported documents (0 = no limit).",
        )
        parser.add_argument(
            "--index",
            default=SOURCE_KEY,
            help=f"Target Elasticsearch index (default {SOURCE_KEY}).",
        )
        parser.add_argument(
            "--skip-existing",
            action="store_true",
            help="Skip documents already in the index (no re-download).",
        )
        parser.add_argument(
            "--bulk-size",
            type=int,
            default=_DEFAULT_BULK_SIZE,
            help="Documents per Elasticsearch _bulk request.",
        )
        parser.add_argument(
            "--min-interval",
            type=float,
            default=1.0,
            help="Minimum seconds between two HUDOC requests (default 1).",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Fetch and map documents and print a preview; write nothing.",
        )

    # -- Elasticsearch ----------------------------------------------------

    def _client(self) -> Any:
        from elasticsearch import Elasticsearch

        return Elasticsearch(
            [getattr(settings, "ES_HOST_URL", "")],
            basic_auth=(
                getattr(settings, "ES_USERNAME", ""),
                getattr(settings, "ES_PASSWORD", ""),
            ),
            verify_certs=bool(getattr(settings, "ES_SSL_CERTS", False)),
        )

    def _hudoc(self, min_interval: float) -> HudocClient:
        return HudocClient(min_interval=min_interval)

    @staticmethod
    def _existing_ids(client: Any, index: str) -> set[str]:
        """Return the ids already stored in ``index`` (empty if absent)."""
        from elasticsearch.helpers import scan

        if not client.indices.exists(index=index):
            return set()
        return {
            hit["_id"]
            for hit in scan(
                client,
                index=index,
                query={"query": {"match_all": {}}},
                _source=False,
            )
        }

    def _bulk_index(
        self,
        client: Any,
        index: str,
        documents: Iterator[dict[str, Any]],
        bulk_size: int,
        failures: list[str],
    ) -> int:
        """Index ``documents`` with the ``_bulk`` helper; return the count.

        Failed actions are recorded in ``failures`` instead of aborting.
        """
        from elasticsearch.helpers import streaming_bulk

        actions = (
            bulk_index_action(index, document["record_key"], document)
            for document in documents
        )
        indexed = 0
        for ok, item in streaming_bulk(
            client,
            actions,
            chunk_size=max(1, bulk_size),
            raise_on_error=False,
            max_retries=3,
            initial_backoff=2,
            request_timeout=120,
        ):
            if ok:
                indexed += 1
                continue
            info = item.get("index", item)
            failures.append(
                f"{info.get('_id', '?')}: indexing failed: "
                f"{info.get('error', info)}"
            )
            logger.warning("Bulk index action failed: %s", item)
        return indexed

    # -- entry point ------------------------------------------------------

    def handle(self, *args: Any, **options: Any) -> None:
        query = build_query(options)
        index: str = options["index"]
        limit: int = max(0, options["limit"])
        dry_run: bool = options["dry_run"]
        skip_existing: bool = options["skip_existing"]
        hudoc = self._hudoc(options["min_interval"])
        # Only a dry run without --skip-existing leaves Elasticsearch alone.
        client: Any = self._client() if skip_existing or not dry_run else None
        if client is not None:
            # Fail before downloading anything rather than at the first bulk.
            try:
                client.info()
            except Exception as exc:
                raise CommandError(
                    f"Elasticsearch is unavailable: {exc}"
                ) from exc

        try:
            total = hudoc.count(query)
        except HudocError as exc:
            raise CommandError(f"HUDOC is unavailable: {exc}") from exc
        self.stdout.write(f"HUDOC: {total} documents match.")

        existing: set[str] = set()
        if skip_existing:
            existing = self._existing_ids(client, index)
            self.stdout.write(
                f"{len(existing)} documents already in '{index}'."
            )

        stats = {
            "read": 0,
            "mapped": 0,
            "existing": 0,
            "placeholders": 0,
            "no_text": 0,
            "ocr": 0,
        }
        failures: list[str] = []
        no_text: list[str] = []

        def documents() -> Iterator[dict[str, Any]]:
            records = hudoc.iter_records(query)
            while True:
                try:
                    record = next(records)
                except StopIteration:
                    return
                except HudocError as exc:
                    failures.append(f"search stopped early: {exc}")
                    return
                stats["read"] += 1
                if record.itemid in existing:
                    stats["existing"] += 1
                    continue
                if record.placeholder:
                    # Announced translation without text: nothing to fetch.
                    stats["placeholders"] += 1
                    continue
                try:
                    content = hudoc.fetch_text(record.itemid)
                    document = map_record(
                        record,
                        content.text,
                        collector_name=index,
                        ocr=content.ocr,
                    )
                except Exception as exc:  # one bad document must not stop
                    failures.append(f"{record.itemid}: {exc}")
                    logger.warning(
                        "Skipping %s: %s", record.itemid, exc, exc_info=True
                    )
                    continue
                if document is None:
                    stats["no_text"] += 1
                    no_text.append(record.itemid)
                    continue
                stats["mapped"] += 1
                if content.ocr:
                    stats["ocr"] += 1
                if stats["mapped"] % 100 == 0:
                    self.stdout.write(
                        f"  {stats['mapped']} documents fetched "
                        f"({stats['read']} of {total} read)…"
                    )
                yield document
                if limit and stats["mapped"] >= limit:
                    return

        if dry_run:
            for document in documents():
                if stats["mapped"] <= _PREVIEW_DOCUMENTS:
                    preview = {
                        **document,
                        "document_text": document["document_text"][
                            :_PREVIEW_TEXT_CHARS
                        ],
                    }
                    self.stdout.write(
                        json.dumps(preview, ensure_ascii=False, indent=2)
                    )
            indexed = 0
        else:
            indexed = self._bulk_index(
                client,
                index,
                documents(),
                options["bulk_size"],
                failures,
            )
            if indexed:
                client.indices.refresh(index=index)

        self._report(index, dry_run, stats, indexed, no_text, failures)

    def _report(
        self,
        index: str,
        dry_run: bool,
        stats: dict[str, int],
        indexed: int,
        no_text: list[str],
        failures: list[str],
    ) -> None:
        if dry_run:
            summary = (
                f"Dry run: {stats['mapped']} documents would be imported "
                f"into '{index}'"
            )
        else:
            summary = f"Imported {indexed} documents into '{index}'"
        summary += (
            f" ({stats['ocr']} of them OCR text of scans; "
            f"{stats['read']} read from HUDOC, "
            f"{stats['existing']} already indexed, "
            f"{stats['placeholders']} untranslated placeholders, "
            f"{stats['no_text']} without text, {len(failures)} failed)."
        )
        style = self.style.WARNING if failures else self.style.SUCCESS
        self.stdout.write(style(summary))
        if no_text:
            self.stdout.write(
                "No text on HUDOC yet (re-run later): " + ", ".join(no_text)
            )
        for failure in failures[:_REPORTED_FAILURES]:
            self.stdout.write(self.style.WARNING(f"  failed: {failure}"))
        if len(failures) > _REPORTED_FAILURES:
            self.stdout.write(
                self.style.WARNING(
                    f"  … and {len(failures) - _REPORTED_FAILURES} more."
                )
            )
