"""Typed view of one HUDOC metadata row.

A row's ``columns`` are all strings; list-valued columns use ``;`` as
separator and dates come in two formats (``kpdate``:
``2026-11-12T00:00:00``; ``judgementdate`` / ``decisiondate``:
``12/11/2026 00:00:00``). :class:`HudocRecord` parses them once so the
mapping code works with real types.
"""

from __future__ import annotations

import datetime
import re

from dataclasses import dataclass
from typing import Any, Literal, Mapping

from lr_echr.query import LANGUAGE_CODES, OFFICIAL_LANGUAGES

DocumentKind = Literal["judgment", "decision", "report"]

# The permanent Court started on 1 November 1998 (Protocol No. 11). Before
# that, admissibility decisions were taken by the European Commission of
# Human Rights.
COURT_REFORM_DATE = datetime.date(1998, 11, 1)

_KPDATE_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})")
_DMY_RE = re.compile(r"^(\d{1,2})/(\d{1,2})/(\d{4})")
_APPNO_RE = re.compile(r"^\d+/\d{2,4}$")
# "[Traduction française] par ...", "[German Translation] summary by ...".
_TRANSLATION_NOTE_RE = re.compile(
    r"\[[^\]]*\b(?:translation|traduction|übersetzung|traduzione)\b",
    re.IGNORECASE,
)


def _text(columns: Mapping[str, Any], key: str) -> str:
    value = columns.get(key)
    if value is None:
        return ""
    return str(value).strip()


def _split(value: str) -> tuple[str, ...]:
    seen: list[str] = []
    for item in value.split(";"):
        item = item.strip()
        if item and item not in seen:
            seen.append(item)
    return tuple(seen)


def _parse_kpdate(value: str) -> datetime.date | None:
    match = _KPDATE_RE.match(value)
    if not match:
        return None
    try:
        return datetime.date(*(int(part) for part in match.groups()))
    except ValueError:
        return None


def _parse_dmy(value: str) -> datetime.date | None:
    match = _DMY_RE.match(value)
    if not match:
        return None
    day, month, year = (int(part) for part in match.groups())
    try:
        return datetime.date(year, month, day)
    except ValueError:
        return None


def _parse_importance(value: str) -> int | None:
    try:
        importance = int(value)
    except ValueError:
        return None
    return importance if 1 <= importance <= 4 else None


@dataclass(frozen=True, slots=True)
class HudocRecord:
    """Metadata of one HUDOC judgment or decision in one language.

    Attributes
    ----------
    itemid
        HUDOC document id (``001-253455``); each language version of a case
        has its own.
    docname
        Title as stored by HUDOC (``CASE OF ROUX v. SWITZERLAND``).
    language
        App language code (``fr`` / ``en``, or ``de`` / ``it`` for
        translations).
    application_numbers
        Application numbers (``45008/22``), in HUDOC order.
    decision_date
        Date of the judgment, decision or report.
    kind
        ``judgment``, ``decision`` or ``report`` (Commission report on the
        merits).
    branch
        HUDOC formation (``GRANDCHAMBER``, ``CHAMBER``, ``COMMITTEE``,
        ``ADMISSIBILITY``, ``ADMISSIBILITYCOM``, ``DECCOMMISSION``,
        ``SCREENINGPANEL``).
    respondents
        Respondent states as ISO alpha-3 codes.
    articles
        Convention articles in HUDOC notation (``5``, ``5-1``, ``P1-1``).
    conclusion
        HUDOC conclusion string (outcome per article).
    importance
        HUDOC importance level, 1 (key case) to 4, when known.
    ecli
        European Case Law Identifier, when assigned.
    separate_opinion
        Whether separate opinions are annexed.
    placeholder
        Whether HUDOC only announces this language version: the judgment
        exists in the other official language and its translation is not
        published (no text can be downloaded).
    published_in
        HUDOC ``publishedby``: where the text was officially published
        (``A188``, ``Reports 1997-V``, ``D.R. 46, p. 123``), as stored.
    extracted_application_numbers
        HUDOC ``extractedappno``: the application numbers found in the text,
        the document's own first, then the cases it cites.
    """

    itemid: str
    docname: str
    language: str
    application_numbers: tuple[str, ...]
    decision_date: datetime.date | None
    kind: DocumentKind
    branch: str
    respondents: tuple[str, ...]
    articles: tuple[str, ...]
    conclusion: str
    importance: int | None
    ecli: str
    separate_opinion: bool
    placeholder: bool
    published_in: str = ""
    extracted_application_numbers: tuple[str, ...] = ()

    @property
    def is_grand_chamber(self) -> bool:
        """Whether the Grand Chamber delivered the judgment or decision."""
        return self.branch == "GRANDCHAMBER"

    @property
    def is_commission(self) -> bool:
        """Whether this is a decision or report of the former Commission."""
        if self.branch == "DECCOMMISSION" or self.kind == "report":
            return True
        return (
            self.kind == "decision"
            and self.branch != "SCREENINGPANEL"
            and self.decision_date is not None
            and self.decision_date < COURT_REFORM_DATE
        )

    @property
    def unofficial_translation(self) -> bool:
        """Whether the text is not the Court's own (a third-party version).

        German and Italian documents are translations or summaries made by
        governments or institutes; a few French and English ones are too,
        marked in their title (``- [Traduction française] par O. Bleicker``).
        """
        return self.language not in OFFICIAL_LANGUAGES or bool(
            _TRANSLATION_NOTE_RE.search(self.docname)
        )

    @classmethod
    def from_columns(cls, columns: Mapping[str, Any]) -> HudocRecord:
        """Parse a HUDOC result row.

        Parameters
        ----------
        columns
            The ``columns`` object of one entry of ``results``.

        Returns
        -------
        HudocRecord
            The parsed record.

        Raises
        ------
        ValueError
            When the row has no ``itemid`` or its language is not one of
            :data:`lr_echr.query.LANGUAGE_CODES`.
        """
        itemid = _text(columns, "itemid")
        if not itemid:
            raise ValueError("HUDOC row without itemid")
        language_code = _text(columns, "languageisocode").upper()
        language = LANGUAGE_CODES.get(language_code)
        if language is None:
            raise ValueError(
                f"HUDOC row {itemid} has unsupported language "
                f"{language_code!r}"
            )
        collections = set(_split(_text(columns, "documentcollectionid2")))
        doctype = _text(columns, "doctype").upper()
        kind: DocumentKind
        if "REPORTS" in collections or doctype.endswith("REP"):
            kind = "report"
        elif "DECISIONS" in collections or doctype.endswith("DEC"):
            kind = "decision"
        else:
            kind = "judgment"
        decision_date = (
            _parse_kpdate(_text(columns, "kpdate"))
            or _parse_dmy(_text(columns, "judgementdate"))
            or _parse_dmy(_text(columns, "decisiondate"))
        )
        application_numbers = tuple(
            number
            for number in _split(_text(columns, "appno"))
            if _APPNO_RE.match(number)
        )
        return cls(
            itemid=itemid,
            docname=" ".join(_text(columns, "docname").split()),
            language=language,
            application_numbers=application_numbers,
            decision_date=decision_date,
            kind=kind,
            branch=_text(columns, "doctypebranch").upper(),
            respondents=tuple(
                code.upper() for code in _split(_text(columns, "respondent"))
            ),
            articles=_split(_text(columns, "article")),
            conclusion=_text(columns, "conclusion"),
            importance=_parse_importance(_text(columns, "importance")),
            ecli=_text(columns, "ecli"),
            separate_opinion=_text(columns, "separateopinion").upper()
            == "TRUE",
            placeholder=_text(columns, "isplaceholder").upper() == "TRUE",
            published_in=_text(columns, "publishedby"),
            extracted_application_numbers=tuple(
                number
                for number in _split(_text(columns, "extractedappno"))
                if _APPNO_RE.match(number)
            ),
        )
