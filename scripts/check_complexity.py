"""Fail when a function is too complex (a pre-commit hook).

``python -m mccabe`` reads only its first file argument and always exits 0,
so it can neither check every file nor block a commit. This script measures
each file it is given with mccabe's own visitor and exits 1 when a function
or method reaches the threshold.

Usage: ``python scripts/check_complexity.py --min 25 FILE [FILE ...]``.
"""

from __future__ import annotations

import argparse
import ast
import sys

from pathlib import Path

from mccabe import PathGraphingAstVisitor


def complex_functions(path: Path, threshold: int) -> list[str]:
    """Return the functions of ``path`` whose complexity reaches ``threshold``.

    Parameters
    ----------
    path : Path
        A Python source file.
    threshold : int
        The lowest complexity reported.

    Returns
    -------
    list[str]
        One ``path:line: name complexity N`` line per function.
    """
    tree = compile(
        path.read_text(encoding="utf-8"), str(path), "exec", ast.PyCF_ONLY_AST
    )
    visitor = PathGraphingAstVisitor()
    visitor.preorder(tree, visitor)
    return [
        f"{path}:{graph.lineno}: {graph.entity} complexity {graph.complexity()}"
        for graph in visitor.graphs.values()
        if graph.complexity() >= threshold
    ]


def main(argv: list[str] | None = None) -> int:
    """Check every file given and print the functions over the threshold.

    Parameters
    ----------
    argv : list[str] or None
        Command-line arguments (``sys.argv[1:]`` when ``None``).

    Returns
    -------
    int
        1 when a function reaches the threshold, else 0.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--min", type=int, default=25, dest="threshold")
    parser.add_argument("files", nargs="*", type=Path)
    args = parser.parse_args(argv)
    found = [
        line
        for path in args.files
        for line in complex_functions(path, args.threshold)
    ]
    for line in found:
        print(line)
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
