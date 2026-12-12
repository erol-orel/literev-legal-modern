"""Commentaries as works: one per text, whatever the language.

The platform publishes every commentary in German, French, Italian and
English: the language its authors wrote it in and machine translations,
four list items with their own id, title (``Art. 14 DBG`` / ``Art. 14
LIFD`` / ``Art. 14 FDTA``), sometimes their own date and page slug. A
:class:`Work` gathers them, keyed by what does not change with the
language: the legislative act's id, what the title comments (kind,
articles, the numbers and letters of the subdivision) and the authors.

Which version is the original is not in the API; the commentary page says
(``OnlineKommentarClient.fetch_original_language``). When it does not,
the original is the only version with footnotes: the machine
translations carry none (:func:`original_by_footnotes`).
"""

from __future__ import annotations

import hashlib

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from lr_commentary.titles import TitleParts, parse_title


def _names(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(
        str(person.get("name") or "").strip()
        for person in value
        if isinstance(person, dict) and str(person.get("name") or "").strip()
    )


def _ids(value: Any) -> tuple[str, ...]:
    if not isinstance(value, list):
        return ()
    return tuple(
        sorted(
            str(person.get("id") or person.get("name") or "")
            for person in value
            if isinstance(person, dict)
        )
    )


@dataclass(frozen=True, slots=True)
class Listed:
    """One language version of a commentary, as the list gives it."""

    id: str
    language: str
    title: str
    parts: TitleParts
    date: str
    authors: tuple[str, ...]
    editors: tuple[str, ...]
    author_ids: tuple[str, ...]
    act_id: str
    act_title: str
    link: str
    html_link: str
    pdf_link: str

    @classmethod
    def from_item(cls, item: Mapping[str, Any]) -> Listed:
        """Read a list (or detail) item of the API."""
        act = item.get("legislative_act")
        act = act if isinstance(act, dict) else {}
        title = str(item.get("title") or "").strip()
        return cls(
            id=str(item.get("id") or ""),
            language=str(item.get("language") or "").lower()[:2],
            title=title,
            parts=parse_title(title),
            date=str(item.get("date") or "")[:10],
            authors=_names(item.get("authors")),
            editors=_names(item.get("editors")),
            author_ids=_ids(item.get("authors")),
            act_id=str(act.get("id") or ""),
            act_title=str(act.get("title") or "").strip(),
            link=str(item.get("link") or ""),
            html_link=str(item.get("html_link") or ""),
            pdf_link=str(item.get("pdf_link") or ""),
        )

    @property
    def work_key(self) -> str:
        """The key the language versions of one commentary share."""
        parts = self.parts
        if parts.kind == "other":
            # Untitled by an article: the act and the authors (and, for
            # an act without id, the page slug of this version).
            subject = self.html_link.rstrip("/").rsplit("/", 1)[-1]
            subject = "" if self.act_id else subject
        else:
            subject = ",".join(parts.articles) + "|" + parts.subdivision_key
        raw = "|".join(
            (self.act_id, parts.kind, subject, ",".join(self.author_ids))
        )
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


@dataclass(slots=True)
class Work:
    """The language versions of one commentary."""

    key: str
    versions: dict[str, Listed] = field(default_factory=dict)
    original_language: str = ""

    @property
    def original(self) -> Listed | None:
        """The version in the original language, when known and listed."""
        return self.versions.get(self.original_language)

    def first(self) -> Listed:
        """A version to stand for the work (the original when known)."""
        return self.original or next(iter(self.versions.values()))


def group_works(items: Iterable[Listed]) -> list[Work]:
    """Gather the language versions of each commentary.

    Two versions in the same language with the same key (the platform
    listing a commentary twice) keep the most recent.
    """
    works: dict[str, Work] = {}
    for listed in items:
        work = works.setdefault(listed.work_key, Work(key=listed.work_key))
        current = work.versions.get(listed.language)
        if current is None or listed.date > current.date:
            work.versions[listed.language] = listed
    return list(works.values())


def original_by_footnotes(footnotes: Mapping[str, int]) -> str:
    """The original language of a work from its versions' footnotes.

    Parameters
    ----------
    footnotes
        Footnotes counted in each language version's content.

    Returns
    -------
    str
        The one language whose version has footnotes; empty when none or
        several have (the machine translations have none).
    """
    with_notes = [lang for lang, count in footnotes.items() if count > 0]
    return with_notes[0] if len(with_notes) == 1 else ""
