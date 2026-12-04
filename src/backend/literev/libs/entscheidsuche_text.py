"""Decision text helpers for the entscheidsuche.ch importer.

entscheidsuche stores the text it extracted from each original document in
``attachment.content``, capped at :data:`CONTENT_CAP` characters. For the
decisions that hit the cap the importer downloads the original
(``attachment.content_url``, HTML or PDF) and extracts the full text with
:func:`document_to_text`.

The cleaning helpers remove what is not part of the decision, all verified
against the live data (November-December 2026):

* :func:`strip_site_chrome` — the Thurgau Obergericht publishes through a
  Confluence site; its navigation menu ("Skip to main content … Entscheide
  RBOG …") opens the text and its footer ("Copyright Kanton Thurgau / Powered
  by Scroll Sites & Atlassian Confluence") closes it.
* :func:`strip_pdf_settings` — some Valais PDFs carry their Acrobat
  distiller settings (``/PDFXTrapped /False``, ``<FEFF0627…>``) in the text.
* :func:`repair_mojibake` — some old Thurgau texts are UTF-8 decoded as
  Latin-1 (``TÃ¤tlichkeit``, ``Â§ 49``).
* :func:`trim_numbered_entry` — the ARGVP collection (Appenzell
  Ausserrhoden) numbers its entries; a record is cut to its own number.
* :func:`trim_collection_entry` — decisions of printed collections (TPF, ATF
  before 1954) are page slices: the text may open with the end of the
  previous decision and close with the start of the next one. The entry is
  kept from its own heading (``21. Extrait de l'arrêt … du 1er juillet
  2008``) to the next decision's heading.
* :func:`trim_zurich_digest` — Zurich Obergericht records end with a
  tab-indented digest of the operative part (``\tBeschluss vom 8. Januar
  2013``, ``\tErwägungen:``, ``\t1. In teilweiser Gutheissung …``) after the
  signatures, cut off mid-sentence; 217 of 300 records carried it.
* :func:`trim_neuchatel_appendix` — Neuchâtel Tribunal cantonal decisions
  (``ne_tc`` only) end, after their place and date (``Neuchâtel, le 29 juin
  2021``), with the text of the statute articles applied (``Art. 429 CPP
  …``); 40 of 50 records carried it. A tail holding words of an operative
  part or of a notice of appeal is never cut.

Everything here is pure; the downloads live in the management command.
"""

from __future__ import annotations

import io
import re

from html.parser import HTMLParser

# entscheidsuche cuts ``attachment.content`` at this many characters.
CONTENT_CAP = 100_000
# Records whose text has fewer letters than this are placeholders (scanned PDF
# without OCR, "RÉPUBLIQUE ET CANTON DE GENÈVE POUVOIR JUDICIAIRE", "[...]").
MIN_TEXT_LETTERS = 200

_BLOCK_TAGS = frozenset(
    "p div br li tr td th h1 h2 h3 h4 h5 h6 table section article "
    "blockquote pre ul ol dd dt header footer".split()
)
_SKIPPED_TAGS = frozenset({"script", "style", "head", "title", "noscript"})
_CHARSET_RE = re.compile(rb"""<meta[^>]+charset=["']?([\w-]+)""", re.I)

_CONFLUENCE_FOOTER = "Powered by Scroll"
_CONFLUENCE_HEAD = "Skip to main content"
_CONFLUENCE_NAV_LINES = frozenset(
    {"obergericht", "verwaltungsgericht", "copyright kanton thurgau"}
)

_HEX_RUN_RE = re.compile(r"<?[0-9A-Fa-f]{40,}>?")
_PS_KEY_LINE_RE = re.compile(r"^\s*/[A-Z][A-Za-z0-9]*\b.*$", re.M)
_PS_SYNTAX_LINE_RE = re.compile(
    r"^\s*(?:<<|>>(?:\s*[a-z]+)?|\]|\[|[\d.\s]+)\s*$", re.M
)

# "21. Extrait de l'arrêt … dans la cause", "64. Urtheil vom 18. Juni 1892 in
# Sachen", "23. Auszug aus dem Entscheid der II. Beschwerdekammer in Sachen".
_ENTRY_HEADING_RE = re.compile(
    r"(?m)^[ \t]*\d{1,3}\.[ \t]+"
    r"(?:Extrait\s+de\s+l['\u2019](?:arrêt|ordonnance)|Extrait\s+de\s+la\s+décision"
    r"|Auszug\s+aus\s+dem\s+\w*(?i:urteil|entscheid|beschluss)"
    r"|Estratto\s+della\s+(?:sentenza|decisione)"
    r"|Urt(?:h)?eil|Arrêt|Sentenza|Entscheid|Beschluss)"
    r"\b[^\n]{0,200}?"
    r"\b(?:vom|du|del|dans\s+la\s+cause|in\s+Sachen|nella\s+causa)\b"
)
_ENTRY_MAX_PREFIX = 3000
# UTF-8 read as Latin-1: "Ã¼" for "ü", "Â§" for "§" (old Thurgau texts).
_MOJIBAKE_RE = re.compile("[\u00c2\u00c3][\u0080-\u00bf]")
_MOJIBAKE_MIN = 3
# The Zurich digest: three line breaks, then only tab-indented lines, the
# first naming the decision ("Urteil vom 8. Januar 2013", "Beschluss und
# Urteil vom …", "Verfügung vom …"). It starts after the signatures, never
# in the first half of a record.
_ZURICH_DIGEST_RE = re.compile(
    r"\n\n\n(?=\t(?:Urteil|Beschluss|Verfügung)"
    r"(?: und (?:Urteil|Beschluss|Verfügung))? vom \d{1,2}\.\s*\w+\s+\d{4})"
)
# The closing place and date of a Neuchâtel decision, alone on its line.
_NEUCHATEL_CLOSING_RE = re.compile(
    r"(?m)^[ \t\xa0]*(?:Neuchâtel|La Chaux-de-Fonds)\s*,\s*(?:le\s+)?"
    r"\d{1,2}(?:er)?[\s\xa0]+\w+[\s\xa0]+\d{4}[ \t\xa0\r]*$"
)
_NEUCHATEL_APPENDIX_RE = re.compile(r"[\s\xa0]*Art\.?[\s\xa0]*\d")
# Words of an operative part or of a notice of appeal: a tail holding one
# is part of the decision, not an appended statute.
_DECISION_WORDS_RE = re.compile(
    r"(?i:par ces motifs|dispositif|voies? de (?:droit|recours)|"
    r"recours en matière|tribunal fédéral|\bLTF\b)|"
    r"\b(?:Rejette|Admet|Annule|Confirme|Notifie|Renvoie|Condamne)\b"
)
# What is cut is a tail: at most this share of the text.
_APPENDIX_MAX_SHARE = 0.5


class _TextExtractor(HTMLParser):
    """Collect the visible text of an HTML page, one line per block."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        if tag in _SKIPPED_TAGS:
            self._skip += 1
        elif tag == "br":
            self.parts.append("\n")
        elif tag in _BLOCK_TAGS and self.parts and self.parts[-1] != "\n":
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIPPED_TAGS:
            self._skip = max(0, self._skip - 1)
        elif tag in _BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def _tidy_lines(text: str) -> str:
    """Collapse spaces inside lines and runs of blank lines."""
    lines = [" ".join(line.split()) for line in text.splitlines()]
    tidy: list[str] = []
    for line in lines:
        if line or (tidy and tidy[-1]):
            tidy.append(line)
    return "\n".join(tidy).strip()


def _decode_html(raw: bytes, content_type: str) -> str:
    match = re.search(r"charset=([\w-]+)", content_type, re.I)
    charset = match.group(1) if match else ""
    if not charset:
        meta = _CHARSET_RE.search(raw[:4096])
        charset = meta.group(1).decode("ascii", "ignore") if meta else "utf-8"
    try:
        return raw.decode(charset, "replace")
    except LookupError:
        return raw.decode("utf-8", "replace")


def html_to_text(raw: bytes, content_type: str = "") -> str:
    """Extract the visible text of an HTML document, one line per block."""
    parser = _TextExtractor()
    parser.feed(_decode_html(raw, content_type))
    parser.close()
    return _tidy_lines("".join(parser.parts))


def pdf_to_text(raw: bytes) -> str:
    """Extract the text layer of a PDF document (empty for scans)."""
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw))
    pages = [page.extract_text() or "" for page in reader.pages]
    return _tidy_lines("\n".join(pages))


def document_to_text(raw: bytes, content_type: str = "") -> str:
    """Extract the text of an original decision document (HTML or PDF).

    Raises
    ------
    ValueError
        When the document is neither HTML nor PDF.
    """
    if raw[:5] == b"%PDF-" or "pdf" in content_type.lower():
        return pdf_to_text(raw)
    lowered = content_type.lower()
    if "html" in lowered or "xml" in lowered or raw.lstrip()[:1] == b"<":
        return html_to_text(raw, content_type)
    raise ValueError(f"unsupported document type: {content_type or '?'}")


def is_truncated(content: str, content_length: object) -> bool:
    """Whether entscheidsuche cut this text at :data:`CONTENT_CAP`."""
    if isinstance(content_length, (int, float)) and content_length >= (
        CONTENT_CAP
    ):
        return True
    return len(content) >= CONTENT_CAP - 10


def has_usable_text(text: str) -> bool:
    """Whether ``text`` holds at least :data:`MIN_TEXT_LETTERS` letters."""
    letters = 0
    for char in text:
        if char.isalpha():
            letters += 1
            if letters >= MIN_TEXT_LETTERS:
                return True
    return False


def strip_site_chrome(text: str, references: list[str]) -> str:
    """Remove the Confluence navigation and footer of Thurgau decisions.

    The decision starts after the breadcrumb trail, whose last item is the
    record's reference (``RBOG 2005 Nr. 09``); the footer starts at the last
    "Copyright" line.
    """
    if _CONFLUENCE_FOOTER not in text[-600:] and not text.lstrip().startswith(
        _CONFLUENCE_HEAD
    ):
        return text
    body = text
    crumbs = body.find("Breadcrumbs")
    if crumbs != -1:
        start = crumbs
        for reference in references:
            position = body.find(reference, crumbs)
            if position != -1:
                start = position + len(reference)
                break
        body = body[start:]
    copyright_at = body.rfind("Copyright")
    if copyright_at != -1 and _CONFLUENCE_FOOTER in body[copyright_at:]:
        body = body[:copyright_at]
    lines = body.rstrip().splitlines()
    while lines and (
        not lines[-1].strip()
        or " ".join(lines[-1].split()).lower() in _CONFLUENCE_NAV_LINES
    ):
        lines.pop()
    return "\n".join(lines).strip()


def strip_pdf_settings(text: str) -> str:
    """Remove Acrobat distiller settings that leaked into a PDF's text."""
    if not _HEX_RUN_RE.search(text):
        return text
    cleaned = _HEX_RUN_RE.sub(" ", text)
    cleaned = _PS_KEY_LINE_RE.sub("", cleaned)
    cleaned = _PS_SYNTAX_LINE_RE.sub("", cleaned)
    return _tidy_lines(cleaned)


def trim_collection_entry(text: str) -> str:
    """Keep one entry of a printed collection (TPF, ATF before 1954).

    The text is cut before the entry's own numbered heading when it is
    preceded by the tail of the previous decision, and before the next
    decision's heading.
    """
    headings = list(_ENTRY_HEADING_RE.finditer(text))
    if not headings:
        return text
    start = 0
    first = headings[0]
    if 0 < first.start() <= _ENTRY_MAX_PREFIX:
        start = first.start()
    following = [h for h in headings if h.start() > start]
    end = len(text)
    if following:
        end = following[0].start()
        # Drop the running header ("TPF 2008 88") printed above the next
        # decision's heading.
        tail = text[start:end].rstrip()
        last_line = tail.rsplit("\n", 1)[-1].strip()
        if re.fullmatch(
            r"(?:TPF|BGE|ATF|DTF)\s+\d{1,4}(?:\s+[IV]+[ab]?)?\s+\d+", last_line
        ):
            end = start + len(tail) - len(last_line)
    return text[start:end].strip()


def repair_mojibake(text: str) -> str:
    """Re-decode UTF-8 that was read as Latin-1 (``Ã¤`` → ``ä``)."""
    if len(_MOJIBAKE_RE.findall(text[:20000])) < _MOJIBAKE_MIN:
        return text

    def _decode(match: re.Match[str]) -> str:
        try:
            return match.group().encode("latin-1").decode("utf-8")
        except UnicodeError:
            return match.group()

    return _MOJIBAKE_RE.sub(_decode, text)


def trim_numbered_entry(text: str, number: str) -> str:
    """Keep one entry of a numbered collection (ARGVP: ``3009``).

    The entry starts at the line holding only its number and ends before
    the line holding one of the next numbers; what precedes it is the end of
    the previous entry on the same page.
    """
    own = re.search(rf"(?m)^[ \t]*{re.escape(number)}[ \t]*$", text)
    if not own:
        return text
    end = len(text)
    for line in re.finditer(r"(?m)^[ \t]*(\d{3,5})[ \t]*$", text[own.end() :]):
        if int(number) < int(line.group(1)) <= int(number) + 20:
            end = own.end() + line.start()
            break
    return text[own.start() : end].strip()


def trim_zurich_digest(text: str) -> str:
    """Cut the digest a Zurich Obergericht record appends to the decision.

    Only a block in the second half of the text whose every non-blank line
    is tab-indented, the first one naming the decision with its date
    (``\tBeschluss vom 8. Januar 2013``), is cut; the decision itself never
    indents its lines with tabs.
    """
    for match in _ZURICH_DIGEST_RE.finditer(text):
        if match.start() < len(text) * (1 - _APPENDIX_MAX_SHARE):
            continue
        block = text[match.end() :]
        if all(
            line.startswith("\t") for line in block.split("\n") if line.strip()
        ):
            return text[: match.start()].rstrip()
    return text


def trim_neuchatel_appendix(text: str) -> str:
    """Cut the statute articles appended to a Neuchâtel decision.

    The decision ends with its place and date (``Neuchâtel, le 29 juin
    2021``, ``La Chaux-de-Fonds, le …``); the rest is cut only when it
    starts with an article heading (``Art. 429 CPP``), is at most half of
    the text and holds no word of an operative part or of a notice of
    appeal (``Par ces motifs``, ``Rejette``, ``voies de droit``,
    ``recours en matière pénale``, ``LTF``).
    """
    closings = list(_NEUCHATEL_CLOSING_RE.finditer(text))
    if not closings:
        return text
    end = closings[-1].end()
    if len(text) - end > len(text) * _APPENDIX_MAX_SHARE:
        return text
    if not _NEUCHATEL_APPENDIX_RE.match(text, end):
        return text
    if _DECISION_WORDS_RE.search(text, end):
        return text
    return text[:end].rstrip()
