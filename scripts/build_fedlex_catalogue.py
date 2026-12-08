#!/usr/bin/env python3
"""List the federal acts in force from Fedlex into a catalogue file.

The local counterpart of ``manage.py build_fedlex_catalogue`` (which
production runs in the app container): the same listing and safeguards
(:func:`lr_fedlex.build_catalogue`), without Django or Elasticsearch. By
default it writes the packaged catalogue,
``libs/lr-fedlex/src/lr_fedlex/catalogue_acts.json``, which the app reads
when no catalogue file was built (see docs/statutes.md).

It refuses to write fewer than ``--min-acts`` acts, or anything after a
failed query, and prints a summary (acts per kind, abbreviations, the
abbreviations several acts share) and the file's SHA-256.

Usage::

    python scripts/build_fedlex_catalogue.py
    python scripts/build_fedlex_catalogue.py --on 2027-01-01 --output /tmp/acts.json
    python scripts/build_fedlex_catalogue.py --fine   # 90 smaller queries
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys

from pathlib import Path

from lr_fedlex import (
    FedlexClient,
    FedlexError,
    build_catalogue,
    write_catalogue_file,
)
from lr_fedlex.inventory import FINE_SR_PREFIXES, MIN_ACTS, SR_PREFIXES

DEFAULT_OUTPUT = (
    Path(__file__).resolve().parents[1]
    / "libs/lr-fedlex/src/lr_fedlex/catalogue_acts.json"
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument(
        "--on",
        type=dt.date.fromisoformat,
        default=dt.date.today(),
        help="Reference date (YYYY-MM-DD, default today).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT,
        help=f"File to write (default {DEFAULT_OUTPUT}).",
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
        help=(
            "One query per first two digits of the SR number (90 queries "
            "instead of 9), when Fedlex times out on the larger ones."
        ),
    )
    args = parser.parse_args(argv)

    def progress(prefix: str, rows: int) -> None:
        print(f"SR {prefix}*: {rows} rows", file=sys.stderr)

    try:
        built = build_catalogue(
            FedlexClient(),
            on=args.on,
            prefixes=FINE_SR_PREFIXES if args.fine else SR_PREFIXES,
            min_acts=args.min_acts,
            progress=progress,
        )
    except (FedlexError, ValueError) as exc:
        print(f"Nothing written: {exc}", file=sys.stderr)
        return 1
    write_catalogue_file(args.output, built.content)
    for line in built.summary:
        print(line)
    size = len(built.content.encode("utf-8"))
    print(f"Wrote {args.output} ({size} bytes).")
    print(f"SHA-256 {built.sha256}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
