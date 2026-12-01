"""Repair words that the Akoma Ntoso file glued together, using the HTML.

Fedlex generates the XML and the HTML manifestation of a version separately,
and the XML occasionally loses the space between two words
(``Étatsque``, ``sil'acte``, ``ordonnancespénales``, ``beiStraftaten``)
where the HTML has it. :func:`repair_articles` compares each parsed article
with the same article (same element id) in the HTML of the same version and
splits a word in two when that word occurs nowhere in the HTML document but
two adjacent words of the HTML article concatenate to it. A one-letter second
part is accepted only for an elision (``sil'acte`` -> ``si l'acte``), so a
plural in brackets (``délai(s)``) never splits ``délais``; a single digit is
accepted (``capoversi1`` -> ``capoversi 1``). Nothing else
changes, so the structure still comes from the XML.
"""

from __future__ import annotations

import re

from dataclasses import replace
from html.parser import HTMLParser
from itertools import pairwise
from typing import Iterable

from lr_contracts import StatuteParagraph

from .parser import ParsedArticle

__all__ = ["html_article_words", "repair_articles"]

_WORD_RE = re.compile(r"\w+")
# Soft hyphens and zero-width characters inside HTML words.
_INVISIBLE_RE = re.compile("[\u00ad\u200b\u200c\u200d\u2060]")
_APOSTROPHES = ("'", "\u2019")
# Block elements: their boundaries separate words.
_BLOCKS = frozenset(
    {
        "p",
        "div",
        "dt",
        "dd",
        "dl",
        "li",
        "td",
        "th",
        "tr",
        "table",
        "br",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
    }
)


class _ArticleText(HTMLParser):
    """Text of each ``<article id=...>`` and of the container headings
    (``<div class="heading">`` outside articles), without footnotes."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.texts: dict[str, list[str]] = {}
        self.headings: list[list[str]] = []
        self.current: str | None = None
        self.div_depth = 0
        self.heading_depth: int | None = None
        self.footnotes_depth: int | None = None
        self.sup: list[str] | None = None
        self.sup_is_note = False

    def _target(self) -> list[str] | None:
        if self.footnotes_depth is not None:
            return None
        if self.sup is not None:
            return self.sup
        if self.current is not None:
            return self.texts[self.current]
        if self.heading_depth is not None:
            return self.headings[-1]
        return None

    def handle_starttag(
        self, tag: str, attrs: list[tuple[str, str | None]]
    ) -> None:
        values = dict(attrs)
        if tag == "article":
            self.current = values.get("id") or None
            if self.current is not None:
                self.texts.setdefault(self.current, [])
            return
        if tag == "div":
            self.div_depth += 1
            classes = (values.get("class") or "").split()
            if "footnotes" in classes and self.footnotes_depth is None:
                self.footnotes_depth = self.div_depth
            elif (
                "heading" in classes
                and self.current is None
                and self.heading_depth is None
            ):
                self.heading_depth = self.div_depth
                self.headings.append([])
        if tag == "sup":
            self.sup, self.sup_is_note = [], False
        if tag == "a" and self.sup is not None:
            if (values.get("href") or "").startswith("#fn"):
                self.sup_is_note = True
        if tag in _BLOCKS:
            target = self._target()
            if target is not None:
                target.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag == "article":
            self.current = None
            return
        if tag == "sup" and self.sup is not None:
            kept, self.sup = self.sup, None
            if not self.sup_is_note:
                target = self._target()
                if target is not None:
                    target.extend(kept)
            return
        if tag in _BLOCKS:
            target = self._target()
            if target is not None:
                target.append(" ")
        if tag == "div":
            if self.footnotes_depth == self.div_depth:
                self.footnotes_depth = None
            if self.heading_depth == self.div_depth:
                self.heading_depth = None
            self.div_depth = max(0, self.div_depth - 1)

    def handle_data(self, data: str) -> None:
        target = self._target()
        if target is not None:
            target.append(data)


def _html_texts(html: bytes | str) -> tuple[dict[str, str], list[str]]:
    """Article texts by id and container heading texts."""
    text = html.decode("utf-8", "replace") if isinstance(html, bytes) else html
    parser = _ArticleText()
    parser.feed(text)
    parser.close()
    articles = {
        eid: _INVISIBLE_RE.sub("", "".join(parts))
        for eid, parts in parser.texts.items()
    }
    headings = [
        _INVISIBLE_RE.sub("", "".join(parts)) for parts in parser.headings
    ]
    return articles, headings


def _article_texts(html: bytes | str) -> dict[str, str]:
    return _html_texts(html)[0]


def html_article_words(html: bytes | str) -> dict[str, list[str]]:
    """Lower-case words of each article of a Fedlex HTML file, by id."""
    return {
        eid: [word.lower() for word in _WORD_RE.findall(text)]
        for eid, text in _article_texts(html).items()
    }


class _Splitter:
    """Splits the glued words of one article."""

    def __init__(self, html_texts: Iterable[str], document: set[str]) -> None:
        self.known = document
        # glued form -> (length of the first word, separator to insert)
        self.pairs: dict[str, tuple[int, str]] = {}
        for html_text in html_texts:
            words = list(_WORD_RE.finditer(html_text))
            for first, second in pairwise(words):
                between = html_text[first.end() : second.start()]
                separator = "-" if "-" in between else " "
                self.pairs.setdefault(
                    (first.group(0) + second.group(0)).lower(),
                    (len(first.group(0)), separator),
                )
        self.repairs: list[tuple[str, str]] = []

    def fix(self, text: str) -> str:
        def split(match: re.Match[str]) -> str:
            word = match.group(0)
            lower = word.lower()
            if lower in self.known or lower not in self.pairs:
                return word
            cut, separator = self.pairs[lower]
            if len(word) - cut < 2 and not word[cut:].isdigit():
                following = match.string[match.end() : match.end() + 1]
                if following not in _APOSTROPHES:
                    return word
            fixed = f"{word[:cut]}{separator}{word[cut:]}"
            self.repairs.append((word, fixed))
            return fixed

        return _WORD_RE.sub(split, text) if text else text


def repair_articles(
    articles: tuple[ParsedArticle, ...], html: bytes | str
) -> tuple[tuple[ParsedArticle, ...], list[str]]:
    """Split the glued words of ``articles`` using the HTML of the version.

    The article text and heading are checked against the same article of
    the HTML; the marginal notes and section titles taken from the
    containers above it against the container headings of the HTML.
    Returns the repaired articles and one ``"<eid>: <glued> -> <split>"``
    line per repair.
    """
    texts, headings = _html_texts(html)
    document = {
        word.lower()
        for text in (*texts.values(), *headings)
        for word in _WORD_RE.findall(text)
    }
    titles = _Splitter(headings, document)
    repaired: list[ParsedArticle] = []
    report: list[str] = []
    for article in articles:
        titles.repairs = []
        notes = tuple(titles.fix(note) for note in article.notes)
        section_path = tuple(
            titles.fix(title) for title in article.section_path
        )
        splitter = _Splitter([texts.get(article.eid, "")], document)
        # A heading taken from a container is fixed like the container.
        heading = titles.fix(splitter.fix(article.heading))
        paragraphs = tuple(
            StatuteParagraph(
                number=paragraph.number,
                text=splitter.fix(paragraph.text),
                letters=tuple(
                    (label, splitter.fix(text))
                    for label, text in paragraph.letters
                ),
            )
            for paragraph in article.paragraphs
        )
        found = dict(splitter.repairs + titles.repairs)
        if found:
            article = replace(
                article,
                heading=heading,
                paragraphs=paragraphs,
                notes=notes,
                section_path=section_path,
            )
            report.extend(
                f"{article.eid}: {glued} -> {split}"
                for glued, split in found.items()
            )
        repaired.append(article)
    return tuple(repaired), report
