#!/usr/bin/env python3
"""List every act of the Geneva systematic collection (rsGE) into the
packaged acts file.

Reads silgeneve's systematic table of contents (one polite request, or a
saved copy with ``--table``) and writes
``libs/lr-fedlex/src/lr_fedlex/rsge_acts.json``: rsGE number, abbreviation
and title of each act in force, one act per line. The Geneva catalogue
(``lr_fedlex.geneva_catalogue``) reads it, so the citation parser and the
statute API know every Geneva act, not only the curated ones. Run it when
the Grand Council adds or repeals acts (the weekly ``import_silgeneve``
already imports every act of the table).

It refuses to write fewer than ``--min-acts`` acts (a partial table).

Usage::

    python scripts/build_rsge_catalogue.py
    python scripts/build_rsge_catalogue.py --table /tmp/toc.htm
"""

from __future__ import annotations

import argparse
import sys

from pathlib import Path

from lr_fedlex import (
    SILGENEVE_TABLE_URL,
    SilgeneveClient,
    rsge_acts_json,
    rsge_table_acts,
)

OUTPUT = (
    Path(__file__).resolve().parent.parent
    / "libs/lr-fedlex/src/lr_fedlex/rsge_acts.json"
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--table", type=Path, help="A saved table page.")
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--min-acts", type=int, default=500)
    args = parser.parse_args()
    page = (
        args.table.read_bytes()
        if args.table
        else SilgeneveClient().fetch_table()
    )
    acts = rsge_table_acts(page)
    if len(acts) < args.min_acts:
        print(f"only {len(acts)} acts: not written", file=sys.stderr)
        return 1
    args.output.write_text(
        rsge_acts_json(acts, SILGENEVE_TABLE_URL), encoding="utf-8"
    )
    print(f"{len(acts)} acts written to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
