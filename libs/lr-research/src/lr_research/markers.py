"""Normalize the citation markers the model writes.

The frontend links ``[L1]`` and ``[S1]``. The model also writes ``[S1-S3]``,
``[S1, consid. 3.2]``, ``(S2)``, ``[S77 consid. 2]``, ``[S1](https://…)`` or
``[S1234]``. Every bracket or parenthesis holding an id is rewritten here to
canonical markers of retrieved sources only; a pinpoint inside the bracket is
kept only when that decision really has such a considérant; Markdown links
and raw URLs are removed from the model's text (the engine sets the source
URLs itself).
"""

from __future__ import annotations

import re

from collections.abc import Callable
from dataclasses import dataclass, field

# A canonical marker, after normalization.
MARKER_RE = re.compile(r"\[([LS]\d{1,4})\]")

_LINK_RE = re.compile(
    r"\[([^\[\]\n]{1,120})\]\(\s*(?:https?://|www\.)[^)\s]*\s*\)",
    re.IGNORECASE,
)
_URL_RE = re.compile(
    r"<?(?:https?://|www\.)[^\s)\]>]*[^\s)\].,;:!?>]>?", re.IGNORECASE
)
_BRACKET_RE = re.compile(r"[\[(]([^\[\]()\n]{1,80})[\])]")
# An id is no word's end, in any script: « (après 267 jours) » holds none.
_ID_RE = re.compile(r"(?<!\w)([LS])\s*(\d{1,5})(?![\d])", re.I)
_RANGE_RE = re.compile(
    r"(?<!\w)([LS])\s*(\d{1,4})\s*[-\N{EN DASH}\N{EM DASH}]\s*"
    r"(?:([LS])\s*)?(\d{1,4})(?!\d)",
    re.IGNORECASE,
)
_PIN_RE = re.compile(
    r"(?:consid(?:érants?)?\.?|cons\.|c\.|E\.|Erw\.|§|para\.?|par\.)\s*"
    r"\d+(?:\.\d+)*[a-z]?",
    re.IGNORECASE,
)
_FILLER_RE = re.compile(
    r"\b(?:cf|voir|see|vgl|siehe|v|et|and|und|e|ou|also|aussi|notamment"
    r"|insbesondere|inter alia)\b\.?|[,;/:.\s]+",
    re.IGNORECASE,
)
_ANY_ID_RE = re.compile(f"{_RANGE_RE.pattern}|{_ID_RE.pattern}", re.IGNORECASE)
_MAX_RANGE = 20
SENTINEL = "\x00"
# Left where a citation naming only unknown sources was removed.
DROPPED = "\x01"
_CONNECTOR = (
    r"(?:,|;|\bet\b|\band\b|\bund\b|\be\b|\bou\b|\boder\b|\bo\b|"
    r"\bsowie\b|\bainsi\s+que\b|\bas\s+well\s+as\b)"
)


@dataclass(slots=True)
class MarkerReport:
    """What normalizing the markers of one text found."""

    cited: list[str] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)
    bad_pinpoints: list[tuple[str, str]] = field(default_factory=list)
    links_removed: int = 0


def _ids(content: str) -> list[str]:
    ids: list[str] = []
    for match in _RANGE_RE.finditer(content):
        kind = match.group(1).upper()
        low, high = int(match.group(2)), int(match.group(4))
        if match.group(3) and match.group(3).upper() != kind:
            continue
        if low <= high and high - low < _MAX_RANGE:
            ids += [f"{kind}{n}" for n in range(low, high + 1)]
        else:
            ids += [f"{kind}{low}", f"{kind}{high}"]
    rest = _RANGE_RE.sub(" ", content)
    ids += [
        f"{m.group(1).upper()}{int(m.group(2))}" for m in _ID_RE.finditer(rest)
    ]
    unique: list[str] = []
    for source_id in ids:
        if source_id not in unique:
            unique.append(source_id)
    return unique


def tidy_removed(text: str, mark: str = SENTINEL) -> str:
    """Delete ``mark`` and the connector ("et", ",") that led to it."""
    if mark not in text:
        return text
    previous = ""
    while previous != text:
        previous = text
        text = re.sub(rf"[ \t]*{_CONNECTOR}[ \t]*(?={mark})", "", text)
        text = re.sub(rf"{mark}[ \t]*{mark}", mark, text)
    text = re.sub(
        rf"[ \t]*{mark}[ \t]*(?=[.,;:!?)\]]|$)",
        "",
        text,
        flags=re.MULTILINE,
    )
    return re.sub(rf"[ \t]*{mark}[ \t]*", " ", text).strip()


def normalize_markers(
    text: str,
    known: set[str],
    pinpoint_ok: Callable[[str, str], bool],
    report: MarkerReport,
) -> str:
    """Rewrite every citation bracket of ``text`` to canonical markers.

    Parameters
    ----------
    text
        Model-written Markdown.
    known
        Ids of the retrieved sources.
    pinpoint_ok
        ``pinpoint_ok(decision_id, pinpoint)`` tells whether the decision has
        that considérant.
    report
        Collects the ids cited, those dropped, the rejected pinpoints and the
        number of links removed.

    Returns
    -------
    str
        The text with canonical markers only.
    """

    def unlink(match: re.Match[str]) -> str:
        report.links_removed += 1
        label = match.group(1)
        return f"[{label}]" if _ID_RE.search(label) else label

    text = _LINK_RE.sub(unlink, text or "")

    def drop_url(match: re.Match[str]) -> str:
        report.links_removed += 1
        return SENTINEL

    text = _URL_RE.sub(drop_url, text)

    def rewrite(match: re.Match[str]) -> str:
        content = match.group(1)
        if not _ID_RE.search(content):
            return match.group(0)
        ids = _ids(content)
        for source_id in ids:
            if source_id not in report.cited:
                report.cited.append(source_id)
        valid = [i for i in ids if i in known]
        for source_id in ids:
            if source_id not in known and source_id not in report.dropped:
                report.dropped.append(source_id)
        pins = _PIN_RE.findall(content)
        rest = _FILLER_RE.sub(
            "", _PIN_RE.sub("", _ID_RE.sub("", _RANGE_RE.sub("", content)))
        )
        markers = " ".join(f"[{source_id}]" for source_id in valid)
        if rest:
            # Prose inside the parenthesis: keep it, fix the ids in place.
            def canonical(found: re.Match[str]) -> str:
                return " ".join(
                    f"[{i}]" for i in _ids(found.group(0)) if i in known
                )

            inner = _ANY_ID_RE.sub(canonical, content)
            inner = re.sub(r"\s{2,}", " ", inner).strip(" ,;")
            return f"({inner})" if inner else DROPPED
        kept: list[str] = []
        decisions = [i for i in valid if i.startswith("S")]
        for pin in pins:
            if len(decisions) == 1 and pinpoint_ok(decisions[0], pin):
                kept.append(pin)
            else:
                report.bad_pinpoints.append(
                    (decisions[0] if decisions else ids[0], pin)
                )
        if kept and markers:
            markers += f" ({', '.join(kept)})"
        return markers or DROPPED

    return tidy_removed(_BRACKET_RE.sub(rewrite, text))


def marker_ids(text: str) -> list[str]:
    """Ids of the canonical markers in ``text``, in order, once each."""
    ids: list[str] = []
    for match in MARKER_RE.finditer(text or ""):
        if match.group(1) not in ids:
            ids.append(match.group(1))
    return ids
