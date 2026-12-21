"""Extract and normalise Swiss case-law citations from decision text.

Where ``legal_refs`` resolves *statute* citations (``art. 336c CO`` → Fedlex),
this module handles *case* citations — references from one decision to another.
Building a citation graph over the corpus is the foundation for the feature no
generic RAG has and every litigator needs: surfacing **adverse and
distinguishing authority**, and flagging when a cited decision has itself been
overturned or criticised.

Two Swiss federal citation forms are recognised, in all three languages:

* **Published leading decisions** — ``ATF`` (fr) / ``BGE`` (de) / ``DTF`` (it),
  as ``<collection> <volume> <part> <page>`` e.g. ``ATF 145 III 72``,
  ``BGE 145 III 72``. All three collections denote the same series, so they
  normalise to a single ``ATF`` canonical key.
* **Unpublished Federal Court judgments** — the docket number
  ``<chamber>_<seq>/<year>`` e.g. ``4A_123/2020``, ``6B_1234/2019``, or the
  dotted form of the dockets before 2007, ``6S.317/2006``, ``1P.123/2004``,
  optionally prefixed by ``arrêt``/``Urteil``/``sentenza`` or
  ``TF``/``BGer``.

Pure Python (no Django, no network) so it is unit-testable in isolation and
safe to import from the backend, a management command, or the RAG pipeline.
Deliberately conservative: only well-formed references are matched, because in
a legal tool a wrong citation edge is worse than a missing one.
"""

from __future__ import annotations

import re

from dataclasses import dataclass
from typing import Iterable

__all__ = [
    "Citation",
    "CitationSpan",
    "build_citation_edges",
    "canonical_key",
    "docket_phrase",
    "extract_citations",
    "find_citation_spans",
    "format_citation",
    "search_phrase",
]

# ATF / BGE / DTF <volume> <part> <page>. Part is a Roman numeral (I-V) with an
# optional lowercase suffix (Ia, Ib). Volume 1-999, page 1-9999.
_ATF_RE = re.compile(
    r"\b(?:ATF|BGE|DTF)\s+"
    r"(?P<volume>\d{1,3})\s+"
    r"(?P<part>I[ab]?|II|III|IV|V)\s+"
    r"(?P<page>\d{1,4})\b"
)

# Federal Court docket: <1-2 digits><letter>_<seq>/<year> ("6B_478/2016"),
# or <1-2 digits><letter>.<seq>/<year> for the dockets before 2007
# ("6S.317/2006", "1P.123/2004"). An optional court prefix (arrêt, Urteil,
# sentenza, TF, BGer) is allowed but not required.
_TF_RE = re.compile(
    r"(?<![\w.])(?P<chamber>\d{1,2}[A-Z])(?P<separator>[_.])"
    r"(?P<seq>\d{1,5})/(?P<year>(?:18|19|20)\d{2})(?!\w)"
)

# A leading decision cited after another one without its own collection
# prefix: "ATF 146 IV 231 consid. 2.3.1; 143 IV 339 consid. 3.1",
# "BGE 142 IV 237 S. 242; 117 IV 124 E. 4e", "ATF 145 III 72 consid. 2.1
# et 143 III 10". The pinpoint of the previous citation (considérant,
# Erwägung, page) is skipped first.
# Pinpoints chain ("consid. 1 p. 206", "E. 3.1 S. 344 f."), so all of them
# are skipped before the next item. A second number joined by "et", "und",
# "e" or a dash belongs to the pinpoint ("consid. 2 et 3"), unless a part
# and a page follow it: "consid. 2.1 et 143 III 10" lists another decision.
_ATF_PART = r"(?:I[ab]?|II|III|IV|V)"
_PINPOINT_RE = re.compile(
    r"\s*,?\s*(?:consid(?:érants?)?\.?|cons\.|c\.|E\.|Erw\.|S\.|p\.|pp\.|"
    r"pag\.)\s*\d+(?:\.\d+)*[a-z]?(?:/[a-z]{1,3})?"
    r"(?:\s*(?:et|und|e|-|\u2013)\s*"
    rf"(?!\d{{1,3}}\s+{_ATF_PART}\s+\d)\d+(?:\.\d+)*[a-z]?)?"
    r"(?:\s+(?:ss?|ff?)\.?(?!\w))?"
)
# A later item follows a ";", a "," or "et" / "und" / "e", and has a volume
# of two or three digits: "; 2 III 5" after a pinpoint is a list of
# provisions or numbers, not a leading decision.
_ATF_NEXT_RE = re.compile(
    r"(?:\s*[;,]|\s+(?:et|und|e)(?!\w))\s*(?:(?:ATF|BGE|DTF)\s+)?"
    r"(?P<volume>[1-9]\d{1,2})\s+"
    rf"(?P<part>{_ATF_PART})\s+"
    r"(?P<page>\d{1,4})\b"
)

# A docket number searched as a phrase must be distinctive: letters and
# digits ("ARMP.2023.167", "UH110338", "CREP 30 septembre 2021/924") or at
# least three groups of digits ("501 2017 35"). "2020/12" alone would match
# far too many texts.
_DOCKET_MIN_CHARS = 6
_DOCKET_MAX_CHARS = 40
_LETTER_RE = re.compile(r"[A-Za-zÀ-ÿ]")
_DIGIT_GROUP_RE = re.compile(r"\d+")


@dataclass(frozen=True)
class Citation:
    """A single recognised reference to another decision.

    ``kind`` is ``"ATF"`` (published leading decision) or ``"TF"`` (docket
    number). ``key`` is the normalised, language-independent identifier used as
    a graph node; ``text`` is the canonical human-readable form.
    """

    kind: str
    key: str
    text: str


def _atf(volume: str, part: str, page: str) -> Citation:
    key = f"ATF_{volume}_{part}_{page}"
    return Citation(kind="ATF", key=key, text=f"ATF {volume} {part} {page}")


def _tf(match: re.Match[str]) -> Citation:
    docket = (
        f"{match['chamber']}{match['separator']}{match['seq']}/{match['year']}"
    )
    return Citation(kind="TF", key=f"TF_{docket}", text=f"TF {docket}")


def extract_citations(text: str) -> list[Citation]:
    """Return the distinct decision citations found in ``text``, in order.

    Deduplicates by canonical key while preserving first-seen order, so a
    decision that references ``ATF 145 III 72`` three times yields one edge.
    """
    if not text:
        return []

    found: list[Citation] = []
    seen: set[str] = set()

    def _add(citation: Citation) -> None:
        if citation.key not in seen:
            seen.add(citation.key)
            found.append(citation)

    matches: list[tuple[int, Citation]] = []
    for match in _ATF_RE.finditer(text):
        matches.append(
            (
                match.start(),
                _atf(
                    match.group("volume"),
                    match.group("part"),
                    match.group("page"),
                ),
            )
        )
    for match in _TF_RE.finditer(text):
        matches.append((match.start(), _tf(match)))

    for _, citation in sorted(matches, key=lambda item: item[0]):
        _add(citation)
    return found


def canonical_key(citation: Citation) -> str:
    """The normalised graph-node identifier for a citation."""
    return citation.key


def format_citation(citation: Citation) -> str:
    """The canonical human-readable form (``ATF 145 III 72`` / ``TF 4A_123/2020``)."""
    return citation.text


@dataclass(frozen=True)
class CitationSpan:
    """One occurrence of a citation in a text: ``text[start:end]``."""

    start: int
    end: int
    citation: Citation


def find_citation_spans(text: str) -> list[CitationSpan]:
    """Every occurrence of a decision citation in ``text``, in order.

    Unlike :func:`extract_citations`, repeated citations are all returned,
    and leading decisions listed after another one without their own
    prefix count too: in ``ATF 146 IV 231 consid. 2.3.1; 143 IV 339`` both
    are found, the second spanning ``143 IV 339``. Spans never overlap.

    Parameters
    ----------
    text
        A decision's text.

    Returns
    -------
    list[CitationSpan]
        Sorted by position.
    """
    if not text:
        return []
    spans: list[CitationSpan] = []
    for match in _ATF_RE.finditer(text):
        spans.append(
            CitationSpan(
                match.start(),
                match.end(),
                _atf(match["volume"], match["part"], match["page"]),
            )
        )
        position = match.end()
        while True:
            while pinpoint := _PINPOINT_RE.match(text, position):
                position = pinpoint.end()
            following = _ATF_NEXT_RE.match(text, position)
            if following is None:
                break
            spans.append(
                CitationSpan(
                    following.start("volume"),
                    following.end(),
                    _atf(
                        following["volume"],
                        following["part"],
                        following["page"],
                    ),
                )
            )
            position = following.end()
    for match in _TF_RE.finditer(text):
        spans.append(CitationSpan(match.start(), match.end(), _tf(match)))
    spans.sort(key=lambda span: (span.start, -span.end))
    kept: list[CitationSpan] = []
    for span in spans:
        if kept and span.start < kept[-1].end:
            continue
        kept.append(span)
    return kept


def search_phrase(citation: Citation) -> str:
    """The phrase that finds the decisions citing ``citation``.

    A leading decision is searched without its collection prefix
    (``143 IV 339``), which matches ``ATF``, ``BGE`` and ``DTF`` alike and
    the later items of a list (``ATF 146 IV 231; 143 IV 339``); a Federal
    Court judgment by its docket number (``6B_1374/2021``).
    """
    if citation.kind == "ATF":
        _, volume, part, page = citation.key.split("_")
        return f"{volume} {part} {page}"
    return citation.key.removeprefix("TF_")


def docket_phrase(reference: str) -> str | None:
    """A court's own case number, if it is distinctive enough to search.

    Parameters
    ----------
    reference
        The decision's case number as the court writes it
        (``ARMP.2023.167``, ``SB170195``, ``501 2017 35``).

    Returns
    -------
    str | None
        The reference with its whitespace collapsed, or ``None`` when it
        is too short or too long, or neither mixes letters with digits nor
        has three groups of digits: such a phrase would match unrelated
        numbers in other decisions.
    """
    phrase = " ".join((reference or "").split())
    if not _DOCKET_MIN_CHARS <= len(phrase) <= _DOCKET_MAX_CHARS:
        return None
    digit_groups = len(_DIGIT_GROUP_RE.findall(phrase))
    has_letter = bool(_LETTER_RE.search(phrase))
    if (has_letter and digit_groups) or digit_groups >= 3:
        return phrase
    return None


def build_citation_edges(
    records: Iterable[tuple[str, str]],
    *,
    with_treatment: bool = False,
) -> list[dict[str, str]]:
    """Build a citation edge list from ``(record_key, text)`` decision records.

    Each edge is ``{"source": <citing record_key>, "target": <cited key>,
    "kind": "ATF"|"TF"}``, one per cited decision in first-cited order.
    Self-citations (a decision that cites its own normalised key) are
    dropped.

    With ``with_treatment=True`` each edge also carries a ``"treatment"``
    label (overruled / criticized / distinguished / cited): the most severe
    treatment of the decision's citations of the target, each classified
    from its sentence (``lr_legal.classify_treatment``).
    """
    edges: list[dict[str, str]] = []
    for record_key, text in records:
        if not with_treatment:
            edges.extend(
                {"source": record_key, "target": c.key, "kind": c.kind}
                for c in extract_citations(text)
                if c.key != record_key
            )
            continue
        # Imported lazily: the treatment rules use this module's spans.
        from .case_treatment import classify_treatment, most_severe

        by_key: dict[str, list[CitationSpan]] = {}
        for span in find_citation_spans(text):
            if span.citation.key != record_key:
                by_key.setdefault(span.citation.key, []).append(span)
        for key, spans in by_key.items():
            treatment = most_severe(
                classify_treatment(text, span.start, span.end)
                for span in spans
            )
            edges.append(
                {
                    "source": record_key,
                    "target": key,
                    "kind": spans[0].citation.kind,
                    "treatment": treatment.value,
                }
            )
    return edges
