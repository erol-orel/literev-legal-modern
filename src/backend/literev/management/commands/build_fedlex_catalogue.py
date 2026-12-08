"""List the federal acts in force from Fedlex into the catalogue file.

Queries the Fedlex SPARQL endpoint (one query per first digit of the SR
number, or per first two digits with ``--fine``) for every act of the
internal Classified Compilation in force, and writes the catalogue file
``settings.FEDLEX_CATALOGUE_PATH`` (by default
``LITEREV_CACHE_DIR/fedlex/catalogue_acts.json``, a volume the web and
Celery containers share) atomically: readers see the previous file or the
new one. Every process reads it instead of the packaged placeholder, and
again when it changes (``lr_fedlex.use_catalogue_file``); then
``import_fedlex`` imports the acts it lists.

Nothing is written when a query fails or fewer than ``--min-acts`` acts are
listed. A summary (acts per kind, abbreviations, the abbreviations several
acts share, curated acts missing from the list) and the file's SHA-256 are
printed.

Examples
--------
::

    python manage.py build_fedlex_catalogue
    python manage.py build_fedlex_catalogue --fine          # 90 smaller queries
    python manage.py build_fedlex_catalogue --on 2027-01-01 --output /tmp/acts.json
"""

from __future__ import annotations

import datetime as dt

from pathlib import Path
from typing import Any

from django.conf import settings
from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)

from lr_fedlex import (
    CATALOGUE_RECHECK_S,
    FedlexClient,
    FedlexError,
    build_catalogue,
    write_catalogue_file,
)
from lr_fedlex.inventory import FINE_SR_PREFIXES, MIN_ACTS, SR_PREFIXES


class Command(BaseCommand):
    help = (
        "List the federal acts in force from Fedlex into the catalogue file "
        "(settings.FEDLEX_CATALOGUE_PATH)."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument(
            "--on",
            type=dt.date.fromisoformat,
            default=None,
            help="Date the acts must be in force on (YYYY-MM-DD, default "
            "today).",
        )
        parser.add_argument(
            "--min-acts",
            type=int,
            default=MIN_ACTS,
            help=f"Refuse to write fewer acts than this (default {MIN_ACTS}).",
        )
        parser.add_argument(
            "--fine",
            action="store_true",
            help="One query per first two digits of the SR number (90 "
            "queries instead of 9), when Fedlex times out.",
        )
        parser.add_argument(
            "--output",
            default="",
            help="File to write (default settings.FEDLEX_CATALOGUE_PATH).",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        output = Path(options["output"] or settings.FEDLEX_CATALOGUE_PATH)
        on = options["on"] or dt.date.today()

        def progress(prefix: str, rows: int) -> None:
            self.stdout.write(f"SR {prefix}*: {rows} rows")

        try:
            built = build_catalogue(
                FedlexClient(),
                on=on,
                prefixes=FINE_SR_PREFIXES if options["fine"] else SR_PREFIXES,
                min_acts=options["min_acts"],
                progress=progress,
            )
        except (FedlexError, ValueError) as exc:
            raise CommandError(
                f"Nothing written: {exc}. The catalogue in use is unchanged."
            ) from exc
        try:
            write_catalogue_file(output, built.content)
        except OSError as exc:
            raise CommandError(f"Cannot write {output}: {exc}") from exc
        for line in built.summary:
            self.stdout.write(line)
        size = len(built.content.encode("utf-8"))
        self.stdout.write(
            self.style.SUCCESS(
                f"Wrote {output} ({size} bytes, {built.acts} acts in force "
                f"on {on.isoformat()})."
            )
        )
        self.stdout.write(f"SHA-256 {built.sha256}")
        self.stdout.write(
            "Running processes switch to it on their next statute lookup "
            f"(they check the file every {CATALOGUE_RECHECK_S:.0f} seconds); "
            "then run `manage.py import_fedlex`."
        )
