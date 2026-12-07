"""Split the Geneva Cour de justice export into one file per chamber source.

The three Geneva chamber sources (``chambre_civile``,
``chambre_administrative``, ``chambre_penale``) are loaded from one export
of the court's database, ``decis_internet.json``: JSON Lines, one decision
per line, with French field names. Its ``coll_nom`` field names the
decision series (``acjc``, ``ata``, ``parp``…); this command writes each
line, unchanged, to the file of the chamber source that series belongs to.
Each file is then loaded with ``makim elasticsearch.index-json`` (see
``docs/services/elasticsearch.md``, "Rebuilding the Geneva chambers").

The series of each chamber source are those of the production indexes as
the previous team loaded them (issue 408 of the previous repository).

Example::

    python manage.py split_geneva_export /opt/data/json_raw/decis_internet.json \\
        /opt/data/json_raw/geneva/

writes ``chambre_civile.json``, ``chambre_administrative.json`` and
``chambre_penale.json`` (JSON Lines, like the export), plus
``unmapped.json`` for the lines of a series no chamber source holds, and
prints the count of each series. A line that is not a JSON object stops
the command before any file is written.
"""

from __future__ import annotations

import json

from collections import Counter
from pathlib import Path
from typing import Any

from django.core.management.base import (
    BaseCommand,
    CommandError,
    CommandParser,
)

GENEVA_CHAMBER_SERIES: dict[str, tuple[str, ...]] = {
    "chambre_civile": ("acjc", "sommaires", "cabl", "caph", "das", "dcso"),
    "chambre_administrative": ("ata", "dccr", "cst", "atas"),
    "chambre_penale": ("parp", "pcpr"),
}
UNMAPPED = "unmapped"

_CHAMBER_OF_SERIES = {
    series: chamber
    for chamber, all_series in GENEVA_CHAMBER_SERIES.items()
    for series in all_series
}


def chamber_of(record: dict[str, Any]) -> str:
    """Return the chamber source of one export record.

    Parameters
    ----------
    record : dict[str, Any]
        One line of the export.

    Returns
    -------
    str
        The chamber source key, or ``"unmapped"`` for an unknown series.
    """
    series = str(record.get("coll_nom") or "").strip().lower()
    return _CHAMBER_OF_SERIES.get(series, UNMAPPED)


class Command(BaseCommand):
    help = (
        "Split the Geneva court export (JSON Lines) into one file per "
        "chamber source, by its coll_nom series."
    )

    def add_arguments(self, parser: CommandParser) -> None:
        parser.add_argument("export", type=Path, help="decis_internet.json")
        parser.add_argument(
            "out_dir", type=Path, help="Directory for the chamber files."
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Overwrite chamber files already in out_dir.",
        )

    def handle(self, *args: Any, **options: Any) -> None:
        export: Path = options["export"]
        out_dir: Path = options["out_dir"]
        if not export.is_file():
            raise CommandError(f"{export} is not a file.")

        names = [*GENEVA_CHAMBER_SERIES, UNMAPPED]
        targets = {name: out_dir / f"{name}.json" for name in names}
        existing = [str(p) for p in targets.values() if p.exists()]
        if existing and not options["force"]:
            raise CommandError(
                f"{', '.join(existing)} already exist; pass --force to "
                "overwrite them."
            )

        counts = self._check(export)
        out_dir.mkdir(parents=True, exist_ok=True)
        self._write(export, targets)
        self._report(counts, targets)

    def _check(self, export: Path) -> Counter[tuple[str, str]]:
        """Count the lines per (chamber, series); stop on a bad line."""
        counts: Counter[tuple[str, str]] = Counter()
        with export.open(encoding="utf-8") as lines:
            for number, line in enumerate(lines, start=1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as error:
                    raise CommandError(
                        f"Line {number} is not valid JSON ({error.msg}); "
                        "nothing was written."
                    ) from error
                if not isinstance(record, dict):
                    raise CommandError(
                        f"Line {number} is not a JSON object; nothing was "
                        "written."
                    )
                series = str(record.get("coll_nom") or "").strip().lower()
                counts[(chamber_of(record), series or "(none)")] += 1
        return counts

    def _write(self, export: Path, targets: dict[str, Path]) -> None:
        """Copy each line, unchanged, to its chamber's file."""
        handles = {
            name: path.open("w", encoding="utf-8")
            for name, path in targets.items()
        }
        try:
            with export.open(encoding="utf-8") as lines:
                for line in lines:
                    if not line.strip():
                        continue
                    chamber = chamber_of(json.loads(line))
                    handles[chamber].write(line.rstrip("\n") + "\n")
        finally:
            for handle in handles.values():
                handle.close()

    def _report(
        self,
        counts: Counter[tuple[str, str]],
        targets: dict[str, Path],
    ) -> None:
        for name, path in targets.items():
            per_series = sorted(
                (series, count)
                for (chamber, series), count in counts.items()
                if chamber == name
            )
            total = sum(count for _, count in per_series)
            detail = ", ".join(f"{s} {c}" for s, c in per_series) or "-"
            self.stdout.write(f"{path}: {total} ({detail})")
        unmapped = sum(
            count
            for (chamber, _), count in counts.items()
            if chamber == UNMAPPED
        )
        if unmapped:
            self.stderr.write(
                f"{unmapped} decision(s) belong to no chamber source; see "
                f"{targets[UNMAPPED]}."
            )
