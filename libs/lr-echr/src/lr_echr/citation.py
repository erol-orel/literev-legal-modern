"""Case names, dates, Convention articles and citations as lawyers write them.

HUDOC stores case titles in capitals (``AFFAIRE ROUX c. SUISSE``,
``CASE OF ALONSO RADESCA AND OTHERS v. SWITZERLAND``). Citations follow the
Court's own style, in French and in English::

    Roux c. Suisse, n° 45008/22, 12 novembre 2026
    Alonso Radesca and Others v. Switzerland, nos. 38204/19, 30379/21 and
        30786/21, 5 November 2026
    Clavien c. Suisse (déc.), n° 16730/15, 12 septembre 2017
    Neulinger and Shuruk v. Switzerland [GC], no. 41615/07, 6 July 2010
    P.S. c. Suisse, n° 12425/86, décision de la Commission du 2 avril 1990

The proper spelling of the applicant's name comes from the judgment's own
opening line (``In the case of Roux v. Switzerland,``) when the text is
available, and from a careful title-casing of the HUDOC title otherwise.
"""

from __future__ import annotations

import datetime
import re
import unicodedata

from dataclasses import dataclass
from typing import Sequence

from lr_echr.records import HudocRecord

COURT_NAMES: dict[str, str] = {
    "fr": "Cour européenne des droits de l'homme",
    "en": "European Court of Human Rights",
}
COMMISSION_NAMES: dict[str, str] = {
    "fr": "Commission européenne des droits de l'homme",
    "en": "European Commission of Human Rights",
}
_MONTHS_FR = (
    "janvier",
    "février",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "août",
    "septembre",
    "octobre",
    "novembre",
    "décembre",
)
_MONTHS_EN = (
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
)

# Council of Europe member states (and former respondents) by the ISO alpha-3
# code HUDOC uses in ``respondent``: (French, English) as the Court writes
# them after "c." / "v.".
RESPONDENT_NAMES: dict[str, tuple[str, str]] = {
    "ALB": ("Albanie", "Albania"),
    "AND": ("Andorre", "Andorra"),
    "ARM": ("Arménie", "Armenia"),
    "AUT": ("Autriche", "Austria"),
    "AZE": ("Azerbaïdjan", "Azerbaijan"),
    "BEL": ("Belgique", "Belgium"),
    "BGR": ("Bulgarie", "Bulgaria"),
    "BIH": ("Bosnie-Herzégovine", "Bosnia and Herzegovina"),
    "CHE": ("Suisse", "Switzerland"),
    "CYP": ("Chypre", "Cyprus"),
    "CZE": ("République tchèque", "the Czech Republic"),
    "DEU": ("Allemagne", "Germany"),
    "DNK": ("Danemark", "Denmark"),
    "ESP": ("Espagne", "Spain"),
    "EST": ("Estonie", "Estonia"),
    "FIN": ("Finlande", "Finland"),
    "FRA": ("France", "France"),
    "GBR": ("Royaume-Uni", "the United Kingdom"),
    "GEO": ("Géorgie", "Georgia"),
    "GRC": ("Grèce", "Greece"),
    "HRV": ("Croatie", "Croatia"),
    "HUN": ("Hongrie", "Hungary"),
    "IRL": ("Irlande", "Ireland"),
    "ISL": ("Islande", "Iceland"),
    "ITA": ("Italie", "Italy"),
    "LIE": ("Liechtenstein", "Liechtenstein"),
    "LTU": ("Lituanie", "Lithuania"),
    "LUX": ("Luxembourg", "Luxembourg"),
    "LVA": ("Lettonie", "Latvia"),
    "MCO": ("Monaco", "Monaco"),
    "MDA": ("République de Moldova", "the Republic of Moldova"),
    "MKD": ("Macédoine du Nord", "North Macedonia"),
    "MLT": ("Malte", "Malta"),
    "MNE": ("Monténégro", "Montenegro"),
    "NLD": ("Pays-Bas", "the Netherlands"),
    "NOR": ("Norvège", "Norway"),
    "POL": ("Pologne", "Poland"),
    "PRT": ("Portugal", "Portugal"),
    "ROU": ("Roumanie", "Romania"),
    "RUS": ("Russie", "Russia"),
    "SCG": ("Serbie-Monténégro", "Serbia and Montenegro"),
    "SMR": ("Saint-Marin", "San Marino"),
    "SRB": ("Serbie", "Serbia"),
    "SVK": ("Slovaquie", "Slovakia"),
    "SVN": ("Slovénie", "Slovenia"),
    "SWE": ("Suède", "Sweden"),
    "TUR": ("Türkiye", "Türkiye"),
    "UKR": ("Ukraine", "Ukraine"),
}

# Words kept in lower case inside a name (never as its first word). English
# case names capitalise "Others" ("X and Others v. ..."), French ones do not.
_LOWER_WORDS: dict[str, frozenset[str]] = {
    "fr": frozenset(
        {
            "à",
            "au",
            "aux",
            "autres",
            "d",
            "de",
            "del",
            "della",
            "dem",
            "den",
            "der",
            "des",
            "di",
            "du",
            "en",
            "et",
            "für",
            "gegen",
            "l",
            "la",
            "le",
            "les",
            "pour",
            "sur",
            "und",
            "van",
            "von",
            "zum",
            "zur",
        }
    ),
    "en": frozenset(
        {
            "and",
            "d",
            "de",
            "del",
            "della",
            "dem",
            "den",
            "der",
            "des",
            "di",
            "du",
            "et",
            "for",
            "für",
            "gegen",
            "in",
            "l",
            "la",
            "le",
            "of",
            "on",
            "the",
            "und",
            "van",
            "von",
            "zum",
            "zur",
        }
    ),
}
# Upper-case words with a conventional spelling (company forms).
_FIXED_WORDS = {
    "AG": "AG",
    "SA": "SA",
    "S.A.": "S.A.",
    "SARL": "Sàrl",
    "SÀRL": "Sàrl",
    "GMBH": "GmbH",
    "INC.": "Inc.",
    "INC": "Inc.",
    "LTD": "Ltd",
    "LTD.": "Ltd.",
    "E.V.": "e.V.",
    "KG": "KG",
    "AB": "AB",
    "NV": "NV",
    "BV": "BV",
    "SRL": "SRL",
    "LLC": "LLC",
    "PLC": "PLC",
}
_PREFIX_RE = re.compile(r"^(?:AFFAIRE|CASE\s+OF)\s+", re.IGNORECASE)
_ANNOTATION_RE = re.compile(r"\s*(?:[\u2013-]\s*)?\[[^\]]*\].*$")
_SEPARATOR_RE = re.compile(r"\s(?:c\.|v\.|contre\s+la|contre|against)\s")
_UPPER_SEPARATOR_RE = re.compile(r"\s(?:C\.|V\.|CONTRE\s+LA|CONTRE)\s")
_QUALIFIER_RE = re.compile(r"^(?P<country>.*?)\s*(?P<qual>(?:\([^)]*\)\s*)*)$")
_NUMBER_QUALIFIER_RE = re.compile(
    r"\(\s*n[o°º]?\.?\s*(\d+)\s*\)", re.IGNORECASE
)
_ARTICLE_QUALIFIER_RE = re.compile(r"\(\s*article\s+(\d+)\s*\)", re.IGNORECASE)
# Runs of initials: "A.B.", "J.O.-L.", "M.B.N.", "J.M".
_INITIALS_RE = re.compile(r"(?:[^\W\d_]\.)+(?:-?[^\W\d_]\.?)*")
# A token's leading brackets/quotes, its core and its trailing punctuation.
_TOKEN_RE = re.compile(r"^([(\"\u00ab\u201c]*)(.*?)([)\"\u00bb\u201d,;:]*)$")
_CASE_LINE_RE = {
    "fr": re.compile(
        r"^\s*En\s+l[\u2019']affaire\s+(?P<name>.+?)\s*[,:]?\s*$",
        re.IGNORECASE | re.MULTILINE,
    ),
    "en": re.compile(
        r"^\s*In\s+the\s+case\s+of\s+(?P<name>.+?)\s*[,:]?\s*$",
        re.IGNORECASE | re.MULTILINE,
    ),
}
_ARTICLE_CODE_RE = re.compile(
    r"^(?:P(?P<protocol>\d+)-)?(?P<article>\d+)"
    r"(?:-(?P<paragraph>\d+))?(?:-(?P<letter>[a-z]))?$"
)


@dataclass(frozen=True, slots=True)
class CaseName:
    """A case name split into its parts.

    Attributes
    ----------
    applicants
        Applicant part, properly cased (``Alonso Radesca and Others``).
    respondent
        Respondent part in the citation language (``Switzerland``).
    qualifier
        Trailing qualifier such as ``(no. 2)`` or ``(Article 50)``.
    """

    applicants: str
    respondent: str
    qualifier: str = ""

    def render(self, language: str) -> str:
        """Return ``<applicants> c./v. <respondent> <qualifier>``."""
        separator = "c." if language == "fr" else "v."
        parts = [self.applicants]
        if self.respondent:
            parts += [separator, self.respondent]
        if self.qualifier:
            parts.append(self.qualifier)
        return " ".join(part for part in parts if part)


# -- dates ------------------------------------------------------------------


def format_date(day: datetime.date, language: str) -> str:
    """Return ``day`` written out (``1er juillet 2021`` / ``1 July 2021``).

    Parameters
    ----------
    day
        The date.
    language
        ``fr`` or ``en``.

    Returns
    -------
    str
        The date in words.
    """
    if language == "fr":
        number = "1er" if day.day == 1 else str(day.day)
        return f"{number} {_MONTHS_FR[day.month - 1]} {day.year}"
    return f"{day.day} {_MONTHS_EN[day.month - 1]} {day.year}"


# -- application numbers ----------------------------------------------------


def format_application_numbers(
    numbers: Sequence[str], language: str, *, max_listed: int = 2
) -> str:
    """Return the application numbers as cited (``n° 1/19``, ``nos. ...``).

    Parameters
    ----------
    numbers
        Application numbers, in HUDOC order.
    language
        ``fr`` or ``en``.
    max_listed
        Beyond this many numbers only the first is listed, followed by
        ``et N autres`` / ``and N others``, as the Court does
        (``nos. 55391/13 and 2 others``).

    Returns
    -------
    str
        For example ``n° 45008/22``, ``nos 1/19 et 2/19`` or
        ``nos. 1/19 and 2 others``; empty when there is no number.
    """
    numbers = [number for number in numbers if number]
    if not numbers:
        return ""
    french = language == "fr"
    if len(numbers) == 1:
        return f"{'n°' if french else 'no.'} {numbers[0]}"
    prefix = "nos" if french else "nos."
    conjunction = "et" if french else "and"
    if len(numbers) > max_listed:
        others = len(numbers) - 1
        word = "autres" if french else "others"
        return f"{prefix} {numbers[0]} {conjunction} {others} {word}"
    listed = ", ".join(numbers[:-1])
    return f"{prefix} {listed} {conjunction} {numbers[-1]}"


# -- respondent -------------------------------------------------------------


def respondent_name(codes: Sequence[str], language: str) -> str:
    """Return the respondent state(s) as written after ``c.`` / ``v.``.

    Parameters
    ----------
    codes
        ISO alpha-3 codes, in HUDOC order.
    language
        ``fr`` or ``en``.

    Returns
    -------
    str
        ``Suisse``, ``Switzerland and Italy``, ``Albanie et autres`` (more
        than two states); empty when a code is unknown.
    """
    index = 0 if language == "fr" else 1
    names = []
    for code in codes:
        entry = RESPONDENT_NAMES.get(code.upper())
        if entry is None:
            return ""
        names.append(entry[index])
    if not names:
        return ""
    conjunction = "et" if language == "fr" else "and"
    if len(names) > 2:
        return f"{names[0]} {conjunction} {'autres' if language == 'fr' else 'Others'}"
    return f" {conjunction} ".join(names)


# -- case names -------------------------------------------------------------


def _is_upper(token: str) -> bool:
    letters = [char for char in token if char.isalpha()]
    return bool(letters) and all(char.isupper() for char in letters)


def _capitalise(word: str) -> str:
    if not word:
        return word
    if len(word) > 2 and word[:2].upper() == "MC" and word[2:3].isalpha():
        return "Mc" + word[2].upper() + word[3:].lower()
    return word[0].upper() + word[1:].lower()


def _is_initials(word: str) -> bool:
    """Whether ``word`` is an initial or a run of initials (``A.B.``)."""
    if sum(char.isalpha() for char in word) <= 1:
        return True  # "X", "X.", "B"
    return bool(_INITIALS_RE.fullmatch(word))


def _case_word(token: str, *, first: bool, language: str) -> str:
    """Title-case one upper-case token of a name."""
    if not _is_upper(token):
        return token
    match = _TOKEN_RE.match(token)
    lead, core, trail = match.groups() if match else ("", token, "")
    if not core:
        return token
    if lead.startswith("(") and trail.startswith(")") and len(core) <= 6:
        return token  # Acronyms in brackets: (SSR), (CGAS).
    fixed = _FIXED_WORDS.get(core.upper())
    if fixed is not None:
        return lead + fixed + trail
    if _is_initials(core):
        return token
    lower_words = _LOWER_WORDS.get(language, _LOWER_WORDS["en"])
    pieces = re.split(r"([-'\u2019/])", core)
    out: list[str] = []
    for position, piece in enumerate(pieces):
        if piece in {"-", "'", "\u2019", "/"} or not piece:
            out.append(piece)
            continue
        followed_by_apostrophe = position + 1 < len(pieces) and pieces[
            position + 1
        ] in {"'", "\u2019"}
        if (
            not (first and position == 0)
            and piece.lower() in lower_words
            and (len(piece) > 1 or followed_by_apostrophe)
        ):
            out.append(piece.lower())
        else:
            out.append(_capitalise(piece))
    return lead + "".join(out) + trail


def title_case_name(text: str, language: str) -> str:
    """Return a HUDOC upper-case name in the case the Court prints it.

    Tokens that already contain lower-case letters are kept as they are, as
    are initials (``A.B.``), bracketed acronyms (``(SSR)``) and company forms
    (``AG``, ``GmbH``). Joining words (``et``, ``and``, ``von``) are lower
    case except at the start.

    Parameters
    ----------
    text
        Name as stored by HUDOC (``ALONSO RADESCA AND OTHERS``).
    language
        ``fr`` or ``en``.

    Returns
    -------
    str
        ``Alonso Radesca and Others``.
    """
    tokens = text.split()
    return " ".join(
        _case_word(token, first=index == 0, language=language)
        for index, token in enumerate(tokens)
    )


def _split_docname(docname: str) -> tuple[str, str]:
    """Return the applicant and respondent parts of a HUDOC title."""
    name = _PREFIX_RE.sub("", docname.strip())
    name = _ANNOTATION_RE.sub("", name).strip()
    parts = re.split(r"\s+;\s+", name)
    with_separator = [
        part
        for part in parts
        if _SEPARATOR_RE.search(f" {part} ")
        or _UPPER_SEPARATOR_RE.search(f" {part} ")
    ]
    if len(with_separator) > 1:
        # Joined cases ("A v. X ; B v. X"): cite the first one.
        name = with_separator[0]
    match = _SEPARATOR_RE.search(name) or _UPPER_SEPARATOR_RE.search(name)
    if not match:
        return name, ""
    return name[: match.start()].strip(), name[match.end() :].strip()


def _normalise_qualifier(qualifier: str, language: str) -> str:
    qualifier = " ".join(qualifier.split())
    if not qualifier:
        return ""
    number = "n°" if language == "fr" else "no."
    qualifier = _NUMBER_QUALIFIER_RE.sub(rf"({number} \1)", qualifier)
    article = "article" if language == "fr" else "Article"
    qualifier = _ARTICLE_QUALIFIER_RE.sub(rf"({article} \1)", qualifier)
    if _is_upper(qualifier):
        qualifier = qualifier.lower()
    return qualifier


def _join_applicants(applicants: str, language: str) -> str:
    conjunction = " et " if language == "fr" else " and "
    applicants = re.sub(
        r"\s*;\s*(?:et\s+|and\s+)?", conjunction, applicants, flags=re.I
    )
    return applicants.strip(" ;,")


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", text)
    text = "".join(char for char in text if not unicodedata.combining(char))
    text = text.replace("\u2019", "'").replace("\u2013", "-")
    return re.sub(r"[^\w]+", " ", text.casefold()).strip()


def _applicants_from_text(
    text: str, applicants: str, language: str
) -> str | None:
    """Return the applicant part as spelled in the judgment's first lines."""
    pattern = _CASE_LINE_RE.get(language)
    if pattern is None or not applicants:
        return None
    match = pattern.search(text[:6000])
    if not match:
        return None
    candidate = match.group("name")
    separator = _SEPARATOR_RE.search(f" {candidate} ")
    if not separator:
        return None
    candidate_applicants = f" {candidate} "[: separator.start()].strip()
    if _fold(candidate_applicants) != _fold(applicants):
        return None
    return candidate_applicants


def case_name(record: HudocRecord, text: str = "") -> CaseName:
    """Return the case name of ``record`` in its own language.

    Parameters
    ----------
    record
        The HUDOC record.
    text
        Full text of the document, used to recover the exact spelling of the
        applicant's name from the opening line of a judgment.

    Returns
    -------
    CaseName
        The applicant part, the respondent part and any qualifier.
    """
    language = record.language
    raw_applicants, raw_respondent = _split_docname(record.docname)
    match = _QUALIFIER_RE.match(raw_respondent)
    country = match.group("country") if match else raw_respondent
    qualifier = match.group("qual") if match else ""
    if not country and qualifier:
        # "X c. (N° 2)" never happens; keep the text as the country.
        country, qualifier = qualifier, ""
    country = re.sub(r"^(?:la|the)\s+", "", country, flags=re.IGNORECASE)

    applicants = _join_applicants(raw_applicants, language)
    from_text = _applicants_from_text(text, applicants, language)
    if from_text:
        applicants = from_text
    else:
        applicants = title_case_name(applicants, language)

    respondent = respondent_name(record.respondents, language)
    if not respondent and country:
        respondent = title_case_name(country, language)
    return CaseName(
        applicants=applicants or record.docname,
        respondent=respondent,
        qualifier=_normalise_qualifier(qualifier, language),
    )


# -- Convention articles ----------------------------------------------------


def article_label(code: str, language: str) -> str:
    """Return a Convention article in HUDOC notation as lawyers write it.

    Parameters
    ----------
    code
        HUDOC article code: ``5``, ``5-1-c``, ``P1-1``, ``13+5-4``.
    language
        ``fr`` or ``en``.

    Returns
    -------
    str
        ``art. 5 § 1 let. c CEDH``, ``Art. 5 § 1 (c) ECHR``,
        ``art. 1 Prot. n° 1 CEDH``, ``Art. 1 of Protocol No. 1 to the
        ECHR``, ``art. 13 en relation avec l'art. 5 § 4 CEDH``; the code
        itself when it is not in HUDOC notation.
    """
    french = language == "fr"
    parts = [part for part in code.split("+") if part]
    labels = []
    protocol = ""
    for part in parts:
        match = _ARTICLE_CODE_RE.match(part)
        if not match:
            return code
        label = match.group("article")
        if match.group("paragraph"):
            label += f" § {match.group('paragraph')}"
        if match.group("letter"):
            letter = match.group("letter")
            label += f" let. {letter}" if french else f" ({letter})"
        protocol = match.group("protocol") or ""
        if protocol:
            label += (
                f" Prot. n° {protocol}"
                if french
                else f" of Protocol No. {protocol}"
            )
        labels.append(label)
    if not labels:
        return code
    if french:
        joined = " en relation avec l'art. ".join(labels)
        return f"art. {joined} CEDH"
    joined = " in conjunction with Art. ".join(labels)
    suffix = "to the ECHR" if protocol else "ECHR"
    return f"Art. {joined} {suffix}"


def most_specific_articles(codes: Sequence[str]) -> list[str]:
    """Drop article codes that a more specific code in ``codes`` refines.

    HUDOC lists every level (``5``, ``5-1``, ``5-1-c``); citing the most
    specific ones is enough (``5-1-c``).

    Parameters
    ----------
    codes
        HUDOC article codes, in HUDOC order.

    Returns
    -------
    list[str]
        The codes no other code extends, in their original order.
    """
    unique = list(dict.fromkeys(code for code in codes if code))
    return [
        code
        for code in unique
        if not any(
            other != code and other.startswith(f"{code}-") for other in unique
        )
    ]


# -- citation ---------------------------------------------------------------


def format_citation(record: HudocRecord, name: CaseName) -> str:
    """Return the citation of ``record`` in its language.

    Parameters
    ----------
    record
        The HUDOC record.
    name
        Its case name (see :func:`case_name`).

    Returns
    -------
    str
        ``Roux c. Suisse, n° 45008/22, 12 novembre 2026``; decisions carry
        ``(déc.)`` / ``(dec.)``, the Grand Chamber ``[GC]``, and Commission
        decisions end with ``décision de la Commission du ...`` /
        ``Commission decision of ...``.
    """
    language = record.language
    french = language == "fr"
    title = name.render(language)
    numbers = format_application_numbers(record.application_numbers, language)
    day = (
        format_date(record.decision_date, language)
        if record.decision_date
        else ""
    )
    if record.is_commission:
        parts = [title, numbers]
        if day:
            parts.append(
                f"décision de la Commission du {day}"
                if french
                else f"Commission decision of {day}"
            )
        else:
            parts.append(
                "décision de la Commission"
                if french
                else "Commission decision"
            )
        return ", ".join(part for part in parts if part)
    markers = ""
    if record.kind == "decision":
        markers += " (déc.)" if french else " (dec.)"
    if record.is_grand_chamber:
        markers += " [GC]"
    return ", ".join(part for part in (title + markers, numbers, day) if part)
