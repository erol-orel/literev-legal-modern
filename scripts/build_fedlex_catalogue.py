#!/usr/bin/env python3
"""List the federal acts in force from Fedlex into the generated catalogue.

Queries the Fedlex SPARQL endpoint (one query per first digit of the SR
number, :func:`lr_fedlex.inventory.list_acts`) and writes
``libs/lr-fedlex/src/lr_fedlex/catalogue_acts.json``: every act of the
internal Classified Compilation in force, sorted by SR number, one act per
line. The hand-curated acts of ``lr_fedlex.catalogue.CATALOGUE`` keep their
entries; see docs/statutes.md.

It needs Fedlex (``fedlex.data.admin.ch``), nothing else: no Django, no
Elasticsearch. It refuses to write a list shorter than ``--min-acts`` (a
failing or truncated query would otherwise drop acts from the catalogue).
After writing, it prints a summary (acts per kind, abbreviations, the
abbreviations several acts share) and the file's SHA-256.

Usage::

    python scripts/build_fedlex_catalogue.py
    python scripts/build_fedlex_catalogue.py --on 2027-01-01 --output /tmp/acts.json
    python scripts/build_fedlex_catalogue.py --fine   # 90 smaller queries
"""

from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import os
import sys
import tempfile

from pathlib import Path

from lr_fedlex import CATALOGUE, ActCatalogue, FedlexClient, FedlexError
from lr_fedlex.catalogue import normalize_act_key
from lr_fedlex.inventory import (
    FINE_SR_PREFIXES,
    SR_PREFIXES,
    catalogue_json,
    list_acts,
)

DEFAULT_OUTPUT = (
    Path(__file__).resolve().parents[1]
    / "libs/lr-fedlex/src/lr_fedlex/catalogue_acts.json"
)


def _write(path: Path, content: str) -> None:
    """Replace ``path`` atomically."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as file:
            file.write(content)
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def _summary(catalogue: ActCatalogue, listed: int) -> list[str]:
    kinds = collections.Counter(act.kind for act in catalogue.generated)
    lines = [
        f"{listed} acts in force listed; {len(catalogue.generated)} generated "
        f"entries beside {len(catalogue.curated)} curated acts.",
        "Kinds: "
        + ", ".join(
            f"{kind} {count}" for kind, count in sorted(kinds.items())
        ),
    ]
    for lang in ("fr", "de", "it"):
        with_abbreviation = sum(
            1
            for act in catalogue.generated
            if any(code == lang for code, _ in act.abbreviations)
        )
        lines.append(f"Abbreviation in {lang}: {with_abbreviation} acts.")
    lines.append(
        f"Abbreviations resolved in citations: "
        f"{len(catalogue.generated_abbreviations)}."
    )
    owners: dict[str, set[str]] = collections.defaultdict(set)
    for act in catalogue.generated:
        for abbreviation in act.all_abbreviations:
            owners[normalize_act_key(abbreviation)].add(act.sr)
    shared = sorted(key for key, srs in owners.items() if len(srs) > 1)
    if shared:
        lines.append(
            f"Abbreviations of several acts, not resolved ({len(shared)}): "
            + ", ".join(
                f"{key} ({'/'.join(sorted(owners[key]))})" for key in shared
            )
        )
    return lines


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
        default=1000,
        help="Refuse to write fewer acts than this (default 1000).",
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
        acts = list_acts(
            FedlexClient(),
            on=args.on,
            prefixes=FINE_SR_PREFIXES if args.fine else SR_PREFIXES,
            progress=progress,
        )
    except FedlexError as exc:
        print(f"Fedlex query failed: {exc}", file=sys.stderr)
        return 1
    if len(acts) < args.min_acts:
        print(
            f"Only {len(acts)} acts listed (--min-acts {args.min_acts}); "
            "nothing written.",
            file=sys.stderr,
        )
        return 1
    # Raises on an inconsistent list (duplicate SR numbers).
    catalogue = ActCatalogue(CATALOGUE, acts)
    listed_srs = {act.sr for act in acts}
    unlisted = [
        act.sr
        for act in CATALOGUE
        if not act.is_treaty and act.sr not in listed_srs
    ]
    content = catalogue_json(acts, on=args.on)
    _write(args.output, content)
    for line in _summary(catalogue, len(acts)):
        print(line)
    if unlisted:
        print(
            "Warning: curated acts missing from the list (check the query "
            "or the act's status on Fedlex): SR " + ", ".join(unlisted)
        )
    digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
    print(f"Wrote {args.output} ({len(content.encode('utf-8'))} bytes).")
    print(f"SHA-256 {digest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
