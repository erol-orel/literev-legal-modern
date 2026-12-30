"""Taking the page breaks out of a decision's text.

A decision read from a PDF, and every published one (ATF), carries the marks
of its pages in the middle of its sentences: « umfassenden fremdenpolizeilichen
Interessenabwägung BGE 122 II 433 S. 436 ebenfalls Rechnung zu tragen », « au
tarif horaire de 180 - 11 - francs ». A quotation or a sum across two pages was
then not found in the text and dropped as invented.

:func:`without_page_breaks` writes spaces in their place, one for each
character: positions in the text do not move. It takes out only what is
recognisably a page mark:

- the running header of a published decision, « BGE 122 II 433 S. 436 » with
  the decision's own reference (another one is a citation);
- a line holding « - 11 - » or « Seite 2 von 8 », « Page 4 », « Pagina 3 »;
- lines « 2/9 », « 3/9 »…: the same total, two pages at least;
- bare numbers alone on a line inside a sentence, when they count up through
  the text (:data:`COUNTED_PAGES` of them at least): « m\\n2\\n » or a date's day
  do not;
- the line above these marks when it is the same each time (the docket number).

Inside a sentence the line breaks around the mark go too; elsewhere they stay,
so that a heading still opens its line.
"""

from __future__ import annotations

import re

from collections import Counter

from .citations import find_decision_citations

# Bare page numbers that must follow each other, by steps of
# PAGE_STEP at most, to be read as such.
COUNTED_PAGES = 3
PAGE_STEP = 3
# Times the line above a mark must be the same to be a running header.
REPEATED_HEADER = 3

_BLANK = r"[ \t\N{NO-BREAK SPACE}]*"
_DASHED_RE = re.compile(
    rf"^{_BLANK}[-\N{{EN DASH}}\N{{EM DASH}}]{_BLANK}\d{{1,3}}{_BLANK}[-\N{{EN DASH}}\N{{EM DASH}}]{_BLANK}$",
    re.MULTILINE,
)
_NAMED_RE = re.compile(
    rf"^{_BLANK}(?:Page|Seite|Pagina){_BLANK}\d{{1,3}}"
    rf"(?:{_BLANK}(?:/|sur|von|di|of){_BLANK}\d{{1,3}})?{_BLANK}$",
    re.MULTILINE | re.IGNORECASE,
)
_TOTAL_RE = re.compile(
    rf"^{_BLANK}(?P<page>\d{{1,3}}){_BLANK}/{_BLANK}(?P<total>\d{{1,3}}){_BLANK}$",
    re.MULTILINE,
)
_BARE_RE = re.compile(
    rf"(?<=[^\W\d_]|[,-]){_BLANK}\n\s*?^{_BLANK}(?P<page>\d{{1,3}}){_BLANK}$"
    r"(?=\s*[^\W\d_])",
    re.MULTILINE,
)
_UNIT_BEFORE_RE = re.compile(r"(?:\b|\d)[cdk]?m$")
_SENTENCE_END = ".:;!?»)]”"
_HYPHENS = "-\N{SOFT HYPHEN}"

Span = tuple[int, int]


def _headers(text: str, citation: str) -> list[Span]:
    """The running headers of a published decision: its own reference and a
    page."""
    own = next(
        (
            c
            for c in find_decision_citations(citation or "")
            if c.key.startswith("atf:")
        ),
        None,
    )
    if own is None:
        return []
    _, volume, part, page = own.key.split(":")
    return [
        match.span()
        for match in re.finditer(
            rf"\b(?:BGE|ATF|DTF)\s+{volume}\s+{part}\s+{page}\s+S\.\s*\d{{1,4}}\b",
            text,
            re.IGNORECASE,
        )
    ]


def _numbered(text: str) -> list[Span]:
    """Lines « 2/9 », « 3/9 »: pages of one total."""
    pages: dict[str, set[str]] = {}
    lines = [
        match
        for match in _TOTAL_RE.finditer(text)
        if 1 <= int(match["page"]) <= int(match["total"])
    ]
    for match in lines:
        pages.setdefault(match["total"], set()).add(match["page"])
    return [m.span() for m in lines if len(pages[m["total"]]) > 1]


def _counted(text: str) -> list[Span]:
    """Bare numbers inside sentences that count the pages."""
    runs: list[list[re.Match[str]]] = []
    for match in _BARE_RE.finditer(text):
        before = text[max(0, match.start() - 6) : match.start()]
        if _UNIT_BEFORE_RE.search(before):
            continue
        page = int(match["page"])
        for run in runs:
            if 0 < page - int(run[-1]["page"]) <= PAGE_STEP:
                run.append(match)
                break
        else:
            runs.append([match])
    best = max(runs, key=len, default=[])
    if len(best) < COUNTED_PAGES:
        return []
    return [match.span("page") for match in best]


def _with_headers(text: str, spans: list[Span]) -> list[Span]:
    """``spans`` with the line above each when the same line stands there
    ``REPEATED_HEADER`` times."""
    above: list[Span | None] = []
    for start, _ in spans:
        end = len(text[:start].rstrip())
        begin = text.rfind("\n", 0, end) + 1
        above.append((begin, end) if text[begin:end].strip() else None)
    count = Counter(
        text[line[0] : line[1]].strip() for line in above if line is not None
    )
    return [
        (line[0], span[1])
        if line is not None
        and count[text[line[0] : line[1]].strip()] >= REPEATED_HEADER
        else span
        for span, line in zip(spans, above, strict=True)
    ]


def without_page_breaks(text: str, citation: str = "") -> str:
    """``text`` with spaces in the place of its page marks.

    Parameters
    ----------
    text
        A decision's text.
    citation
        The decision's reference (« BGE 122 II 433 »), whose running headers
        are taken out.

    Returns
    -------
    str
        The text, of the same length.
    """
    lines = sorted(
        {
            *(m.span() for m in _DASHED_RE.finditer(text)),
            *(m.span() for m in _NAMED_RE.finditer(text)),
            *_numbered(text),
            *_counted(text),
        }
    )
    spans = sorted([*_headers(text, citation), *_with_headers(text, lines)])
    parts: list[str] = []
    done = 0
    for start, end in spans:
        if start < done:
            continue
        before = text[done:start].rstrip()
        after = end + len(text[end:]) - len(text[end:].lstrip())
        last = before[-1:]
        if last and (
            last in _HYPHENS
            or (
                last not in _SENTENCE_END and text[after : after + 1].islower()
            )
        ):
            # Inside a sentence: its two halves meet again. A word cut by a
            # hyphen keeps one line break, which joins it.
            cut = done + len(before)
            joint = "\n" if last in _HYPHENS else " "
            parts += [before, joint, " " * (after - cut - 1)]
            done = after
        else:
            parts += [text[done:start], " " * (end - start)]
            done = end
    parts.append(text[done:])
    return "".join(parts)
