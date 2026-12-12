"""Elasticsearch documents of a commentary: one per margin paragraph.

Every language version of a commentary is indexed, paragraph by paragraph,
with the work it belongs to (``work_key``), the id of the version in the
original language (``original_id``) and whether the version is the
platform's machine translation (``translated``). Search reads the version
in the reader's language; what is cited and quoted is the original's
paragraph of the same number (see :mod:`lr_commentary.store`).

Every document carries the attribution the licence requires: the authors,
the editors, the suggested citations, the link to the paragraph, the
licence and its link (:data:`LICENCE`, :data:`LICENCE_URL`).
"""

from __future__ import annotations

import re

from collections.abc import Mapping, Sequence
from typing import Any

from lr_commentary.content import MarginParagraph
from lr_commentary.works import Listed

#: The source key of the commentaries of onlinekommentar.ch.
SOURCE = "onlinekommentar"
#: The site, as attributions name it.
PUBLISHER = "Onlinekommentar.ch"
#: The licence of every commentary (https://onlinekommentar.ch/de/creative-commons-license).
LICENCE = "CC BY 4.0"
LICENCE_URL = "https://creativecommons.org/licenses/by/4.0/"

_PLACEHOLDER_RE = re.compile(r"\bX{2,}\b")


def _surname(name: str) -> str:
    return name.split()[-1] if name.split() else name


def short_citation(
    template: str, number: str, *, title: str = "", authors: Sequence[str] = ()
) -> str:
    """The commentary's suggested short citation for margin ``number``.

    Parameters
    ----------
    template
        ``suggested_citation_short``: ``OK-Bentele/Hongler, Art. 14 DBG N.
        XXX.``, its placeholder standing for the margin number.
    number
        The margin number.
    title, authors
        Build ``OK-<surnames>, <title> N. <number>`` when the commentary
        suggests no citation.

    Returns
    -------
    str
        ``OK-Bentele/Hongler, Art. 14 DBG N. 12``, without a final full
        stop, so a sentence can go on after it.
    """
    template = re.sub(r"\s+", " ", template or "").strip()
    if not template:
        surnames = "/".join(_surname(name) for name in authors)
        template = f"OK-{surnames}, {title} N. XXX" if surnames else ""
    if not template:
        return ""
    if _PLACEHOLDER_RE.search(template):
        text = _PLACEHOLDER_RE.sub(number, template, count=1)
    else:
        text = f"{template.rstrip(' .')} N. {number}"
    return text.rstrip(" .")


def citation_stem(template: str) -> str:
    """The suggested short citation without its margin number
    (``OK-Bentele/Hongler, Art. 14 DBG``), for a commentary as a whole."""
    text = re.sub(r"\s+", " ", template or "").strip()
    text = re.sub(r"[,\s]*\b(?:N|n|Rz|nota|no)\.?\s*X{2,}\.?\s*$", "", text)
    return _PLACEHOLDER_RE.sub("", text).rstrip(" .,")


def paragraph_documents(
    listed: Listed,
    detail: Mapping[str, Any],
    paragraphs: Sequence[MarginParagraph],
    *,
    work_key: str,
    original_id: str,
    original_language: str,
    sr: str,
    act_abbrs: Sequence[str],
) -> list[dict[str, Any]]:
    """The index documents of one language version of a commentary.

    Parameters
    ----------
    listed
        The version as the list gave it (title, language, authors, links).
    detail
        Its API detail (suggested citations, date).
    paragraphs
        Its margin paragraphs (:func:`lr_commentary.content.parse_content`).
    work_key
        The key its language versions share (:attr:`Listed.work_key`).
    original_id
        The id of the version in the original language (when that language
        is unknown, of the version standing for it); this version's own id
        when it is that version.
    original_language
        The language the commentary was written in, empty when unknown.
    sr
        The SR number of the act commented, empty when unmapped.
    act_abbrs
        The act's abbreviations in every language version's title.

    Returns
    -------
    list[dict[str, Any]]
        One document per paragraph, ``_id`` included
        (``<version id>:<number>``).
    """
    template = str(detail.get("suggested_citation_short") or "")
    citation_long = re.sub(
        r"\s+", " ", str(detail.get("suggested_citation_long") or "")
    ).strip()
    date = str(detail.get("date") or listed.date or "")[:10]
    parts = listed.parts
    base = listed.html_link
    documents: list[dict[str, Any]] = []
    for position, paragraph in enumerate(paragraphs, start=1):
        documents.append(
            {
                "_id": f"{listed.id}:{paragraph.number}",
                "source": SOURCE,
                "commentary_id": listed.id,
                "work_key": work_key,
                "original_id": original_id or listed.id,
                "original": (original_id or listed.id) == listed.id,
                "language": listed.language,
                "original_language": original_language,
                "translated": bool(
                    original_language and listed.language != original_language
                ),
                "title": listed.title,
                "kind": parts.kind,
                "articles": list(parts.articles),
                "subdivision": parts.subdivision,
                "act_abbr": parts.act_abbr,
                "act_abbrs": sorted(set(act_abbrs)),
                "sr": sr,
                "act_id": listed.act_id,
                "act_title": listed.act_title,
                "number": paragraph.number,
                "position": position,
                "paragraphs": len(paragraphs),
                "text": paragraph.text,
                "headings": list(paragraph.headings),
                "footnotes": paragraph.footnotes,
                "authors": list(listed.authors),
                "editors": list(listed.editors),
                "citation": short_citation(
                    template,
                    paragraph.number,
                    title=listed.title,
                    authors=listed.authors,
                ),
                "citation_stem": citation_stem(template),
                "citation_long": citation_long,
                "date": date,
                "url": f"{base}#{paragraph.anchor}" if base else "",
                "commentary_url": base,
                "pdf_url": listed.pdf_link,
                "licence": LICENCE,
                "licence_url": LICENCE_URL,
            }
        )
    return documents
