"""Case names, dates, Convention articles and citations as lawyers write them.

HUDOC stores case titles in capitals (``AFFAIRE ROUX c. SUISSE``,
``CASE OF ALONSO RADESCA AND OTHERS v. SWITZERLAND``). Citations follow the
Court's own style, in the document's language::

    Roux c. Suisse, n° 45008/22, 12 novembre 2026
    Alonso Radesca and Others v. Switzerland, nos. 38204/19 and 2 others,
        5 November 2026
    Clavien c. Suisse (déc.), n° 16730/15, 12 septembre 2017
    Neulinger and Shuruk v. Switzerland [GC], no. 41615/07, 6 July 2010,
        ECHR 2010
    Huber v. Switzerland, 23 October 1990, Series A no. 188
    P.S. c. Suisse, n° 12425/86, décision de la Commission du 2 avril 1990
    Schenk v. Switzerland, no. 10862/84, Commission decision of 6 March
        1986, DR 46, p. 123

Judgments of the former Court (before 1 November 1998) are cited, as the
Court does, by date and Series A or Reports volume. The applicant's name is
spelled as in the judgment's opening line (``In the case of Roux v.
Switzerland,``) when the text has one, and title-cased from the HUDOC title
otherwise; the respondent is taken from the title too, in its order and with
the name the Court used at the time (``c. Turquie et Suisse``). German and
Italian documents are third-party translations; they are cited in the same
style with German and Italian terms.
"""

from __future__ import annotations

import datetime
import re
import unicodedata

from dataclasses import dataclass
from typing import Sequence

from lr_echr.records import COURT_REFORM_DATE, HudocRecord

COURT_NAMES: dict[str, str] = {
    "fr": "Cour européenne des droits de l'homme",
    "en": "European Court of Human Rights",
    "de": "Europäischer Gerichtshof für Menschenrechte",
    "it": "Corte europea dei diritti dell'uomo",
}
COMMISSION_NAMES: dict[str, str] = {
    "fr": "Commission européenne des droits de l'homme",
    "en": "European Commission of Human Rights",
    "de": "Europäische Kommission für Menschenrechte",
    "it": "Commissione europea dei diritti dell'uomo",
}
_MONTHS: dict[str, tuple[str, ...]] = {
    "fr": (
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
    ),
    "en": (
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
    ),
    "de": (
        "Januar",
        "Februar",
        "März",
        "April",
        "Mai",
        "Juni",
        "Juli",
        "August",
        "September",
        "Oktober",
        "November",
        "Dezember",
    ),
    "it": (
        "gennaio",
        "febbraio",
        "marzo",
        "aprile",
        "maggio",
        "giugno",
        "luglio",
        "agosto",
        "settembre",
        "ottobre",
        "novembre",
        "dicembre",
    ),
}


@dataclass(frozen=True, slots=True)
class _Terms:
    """Words of a citation in one language."""

    separator: str
    number: str
    numbers: str
    conjunction: str
    and_others_numbers: str  # "{prefix} {first} ... {count} ..."
    others: str  # "X and Others"
    decision: str
    grand_chamber: str
    commission_decision: str
    commission_report: str
    of_date: str
    extracts: str
    application: str
    no_qualifier: str
    article_qualifier: str
    series_a: str
    series_b: str
    old_reports: str
    reports: str
    decisions_and_reports: str


_TERMS: dict[str, _Terms] = {
    "fr": _Terms(
        separator="c.",
        number="n°",
        numbers="nos",
        conjunction="et",
        and_others_numbers="{prefix} {first} et {count} autres",
        others="autres",
        decision="(déc.)",
        grand_chamber="[GC]",
        commission_decision="décision de la Commission",
        commission_report="rapport de la Commission",
        of_date="du {day}",
        extracts="(extraits)",
        application="Requête n° {number}",
        no_qualifier="(n° {n})",
        article_qualifier="(article {n})",
        series_a="série A n° {n}",
        series_b="série B n° {n}",
        old_reports="Recueil des arrêts et décisions {volume}",
        reports="CEDH {volume}",
        decisions_and_reports="DR {volume}",
    ),
    "en": _Terms(
        separator="v.",
        number="no.",
        numbers="nos.",
        conjunction="and",
        and_others_numbers="{prefix} {first} and {count} others",
        others="Others",
        decision="(dec.)",
        grand_chamber="[GC]",
        commission_decision="Commission decision",
        commission_report="Commission's report",
        of_date="of {day}",
        extracts="(extracts)",
        application="Application no. {number}",
        no_qualifier="(no. {n})",
        article_qualifier="(Article {n})",
        series_a="Series A no. {n}",
        series_b="Series B no. {n}",
        old_reports="Reports of Judgments and Decisions {volume}",
        reports="ECHR {volume}",
        decisions_and_reports="DR {volume}",
    ),
    "de": _Terms(
        separator="gegen",
        number="Nr.",
        numbers="Nrn.",
        conjunction="und",
        and_others_numbers="{prefix} {first} und {count} weitere",
        others="andere",
        decision="(Entsch.)",
        grand_chamber="[GK]",
        commission_decision="Entscheidung der Kommission",
        commission_report="Bericht der Kommission",
        of_date="vom {day}",
        extracts="(Auszüge)",
        application="Beschwerde Nr. {number}",
        no_qualifier="(Nr. {n})",
        article_qualifier="(Artikel {n})",
        series_a="Serie A Nr. {n}",
        series_b="Serie B Nr. {n}",
        old_reports="Reports of Judgments and Decisions {volume}",
        reports="ECHR {volume}",
        decisions_and_reports="DR {volume}",
    ),
    "it": _Terms(
        separator="c.",
        number="n.",
        numbers="nn.",
        conjunction="e",
        and_others_numbers="{prefix} {first} e altri {count}",
        others="altri",
        decision="(dec.)",
        grand_chamber="[GC]",
        commission_decision="decisione della Commissione",
        commission_report="rapporto della Commissione",
        of_date="del {day}",
        extracts="(estratti)",
        application="Ricorso n. {number}",
        no_qualifier="(n. {n})",
        article_qualifier="(articolo {n})",
        series_a="serie A n. {n}",
        series_b="serie B n. {n}",
        old_reports="Reports of Judgments and Decisions {volume}",
        reports="ECHR {volume}",
        decisions_and_reports="DR {volume}",
    ),
}


def _terms(language: str) -> _Terms:
    return _TERMS.get(language, _TERMS["en"])


# Council of Europe member states (and former respondents) by the ISO alpha-3
# code HUDOC uses in ``respondent``, as written after "c." / "v.": used when
# the title does not name the respondent, and for translations, whose titles
# are in English.
RESPONDENT_NAMES: dict[str, dict[str, str]] = {
    code: dict(zip(("fr", "en", "de", "it"), names, strict=True))
    for code, names in {
        "ALB": ("Albanie", "Albania", "Albanien", "Albania"),
        "AND": ("Andorre", "Andorra", "Andorra", "Andorra"),
        "ARM": ("Arménie", "Armenia", "Armenien", "Armenia"),
        "AUT": ("Autriche", "Austria", "Österreich", "Austria"),
        "AZE": ("Azerbaïdjan", "Azerbaijan", "Aserbaidschan", "Azerbaigian"),
        "BEL": ("Belgique", "Belgium", "Belgien", "Belgio"),
        "BGR": ("Bulgarie", "Bulgaria", "Bulgarien", "Bulgaria"),
        "BIH": (
            "Bosnie-Herzégovine",
            "Bosnia and Herzegovina",
            "Bosnien und Herzegowina",
            "Bosnia-Erzegovina",
        ),
        "CHE": ("Suisse", "Switzerland", "Schweiz", "Svizzera"),
        "CYP": ("Chypre", "Cyprus", "Zypern", "Cipro"),
        "CZE": (
            "République tchèque",
            "the Czech Republic",
            "Tschechische Republik",
            "Repubblica ceca",
        ),
        "DEU": ("Allemagne", "Germany", "Deutschland", "Germania"),
        "DNK": ("Danemark", "Denmark", "Dänemark", "Danimarca"),
        "ESP": ("Espagne", "Spain", "Spanien", "Spagna"),
        "EST": ("Estonie", "Estonia", "Estland", "Estonia"),
        "FIN": ("Finlande", "Finland", "Finnland", "Finlandia"),
        "FRA": ("France", "France", "Frankreich", "Francia"),
        "GBR": (
            "Royaume-Uni",
            "the United Kingdom",
            "Vereinigtes Königreich",
            "Regno Unito",
        ),
        "GEO": ("Géorgie", "Georgia", "Georgien", "Georgia"),
        "GRC": ("Grèce", "Greece", "Griechenland", "Grecia"),
        "HRV": ("Croatie", "Croatia", "Kroatien", "Croazia"),
        "HUN": ("Hongrie", "Hungary", "Ungarn", "Ungheria"),
        "IRL": ("Irlande", "Ireland", "Irland", "Irlanda"),
        "ISL": ("Islande", "Iceland", "Island", "Islanda"),
        "ITA": ("Italie", "Italy", "Italien", "Italia"),
        "LIE": (
            "Liechtenstein",
            "Liechtenstein",
            "Liechtenstein",
            "Liechtenstein",
        ),
        "LTU": ("Lituanie", "Lithuania", "Litauen", "Lituania"),
        "LUX": ("Luxembourg", "Luxembourg", "Luxemburg", "Lussemburgo"),
        "LVA": ("Lettonie", "Latvia", "Lettland", "Lettonia"),
        "MCO": ("Monaco", "Monaco", "Monaco", "Monaco"),
        "MDA": (
            "République de Moldova",
            "the Republic of Moldova",
            "Republik Moldau",
            "Repubblica di Moldova",
        ),
        "MKD": (
            "Macédoine du Nord",
            "North Macedonia",
            "Nordmazedonien",
            "Macedonia del Nord",
        ),
        "MLT": ("Malte", "Malta", "Malta", "Malta"),
        "MNE": ("Monténégro", "Montenegro", "Montenegro", "Montenegro"),
        "NLD": ("Pays-Bas", "the Netherlands", "Niederlande", "Paesi Bassi"),
        "NOR": ("Norvège", "Norway", "Norwegen", "Norvegia"),
        "POL": ("Pologne", "Poland", "Polen", "Polonia"),
        "PRT": ("Portugal", "Portugal", "Portugal", "Portogallo"),
        "ROU": ("Roumanie", "Romania", "Rumänien", "Romania"),
        "RUS": ("Russie", "Russia", "Russland", "Russia"),
        "SCG": (
            "Serbie-Monténégro",
            "Serbia and Montenegro",
            "Serbien und Montenegro",
            "Serbia e Montenegro",
        ),
        "SMR": ("Saint-Marin", "San Marino", "San Marino", "San Marino"),
        "SRB": ("Serbie", "Serbia", "Serbien", "Serbia"),
        "SVK": ("Slovaquie", "Slovakia", "Slowakei", "Slovacchia"),
        "SVN": ("Slovénie", "Slovenia", "Slowenien", "Slovenia"),
        "SWE": ("Suède", "Sweden", "Schweden", "Svezia"),
        "TUR": ("Türkiye", "Türkiye", "Türkei", "Turchia"),
        "UKR": ("Ukraine", "Ukraine", "Ukraine", "Ucraina"),
    }.items()
}
# Spellings found in French and English titles, including the names used at
# the time of older cases, mapped to how the Court printed them.
_HISTORICAL_NAMES = (
    "Turquie",
    "Turkey",
    "Fédération de Russie",
    "Russian Federation",
    "l'ex-République yougoslave de Macédoine",
    "the former Yugoslav Republic of Macedonia",
    "Serbie-et-Monténégro",
    "Moldova",
    "Moldavie",
)
_ARTICLE_NAMES = {
    # Titles drop or add the article; the Court always writes it in English.
    "the United Kingdom": ("United Kingdom", "the United Kingdom"),
    "the Netherlands": ("Netherlands", "the Netherlands"),
    "the Czech Republic": ("Czech Republic", "the Czech Republic"),
    "the Republic of Moldova": (
        "Republic of Moldova",
        "the Republic of Moldova",
    ),
}

# Words kept in lower case inside a name (never as its first word). English
# case names capitalise "Others" ("X and Others v. ..."), French ones do not.
_COMMON_LOWER = frozenset(
    {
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
        "für",
        "gegen",
        "l",
        "la",
        "le",
        "und",
        "van",
        "von",
        "zum",
        "zur",
    }
)
_LOWER_WORDS: dict[str, frozenset[str]] = {
    "fr": _COMMON_LOWER
    | {
        "à",
        "au",
        "aux",
        "autres",
        "en",
        "et",
        "les",
        "membres",
        "pour",
        "sur",
    },
    "en": _COMMON_LOWER
    | {"and", "et", "for", "in", "member", "of", "on", "the"},
}
# Upper-case words with a conventional spelling (company forms, accents).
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
    "MC": "Mc",
    "ETATS": "États",
    "ETAT": "État",
}
_VOWELS = frozenset("AEIOUYÀÁÂÃÄÅÆÈÉÊËÌÍÎÏÒÓÔÕÖØÙÚÛÜÝ")
_PREFIX_RE = re.compile(r"^(?:AFFAIRE\.?|CASE\s+OF)\s+", re.IGNORECASE)
# "[Extracts]", "- [Traduction française] par O. Bleicker",
# "- [German Translation] summary by ...".
_ANNOTATION_RE = re.compile(r"\s*(?:[\u2013-]\s*)?\[[^\]]*\].*$")
_SEPARATOR_RE = re.compile(r"\s(?:c\.|v\.|contre\s+la|contre|against)\s")
_UPPER_SEPARATOR_RE = re.compile(r"\s(?:C\.|V\.|CONTRE\s+LA|CONTRE)\s")
# "c. CHE", "v. SWITZERLAND": a title without the applicant's name.
_LEADING_SEPARATOR_RE = re.compile(
    r"^(?:c\.|v\.|contre(?:\s+la)?|against)\s+", re.IGNORECASE
)
_QUALIFIER_RE = re.compile(r"^(?P<country>.*?)\s*(?P<qual>(?:\([^)]*\)\s*)*)$")
_NUMBER_QUALIFIER_RE = re.compile(
    r"\(\s*n[o°º]?\.?\s*(\d+)\s*\)", re.IGNORECASE
)
_ARTICLE_QUALIFIER_RE = re.compile(r"\(\s*article\s+(\d+)\s*\)", re.IGNORECASE)
# Runs of initials: "A.B.", "J.O.-L.", "M.B.N.", "J.M".
_INITIALS_RE = re.compile(r"(?:[^\W\d_]\.)+(?:-?[^\W\d_]\.?)*")
# "K. W." / "M. Z." -> "K.W." / "M.Z." (the Court writes initials joined).
_SPACED_INITIALS_RE = re.compile(r"(?<![\w.])([^\W\d_])\.\s+(?=[^\W\d_]\.)")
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
# Headers of Commission decisions: "K . c/SUISSE" (scans), "by H. M.\n
# against Switzerland", "présentée par P.S.\n\ncontre la Suisse".
_HEADER_SLASH_RE = re.compile(
    r"^\s*(?P<name>[^\n/]{1,60}?)\s+[cv]\s*/\s*[^\W\d_]", re.MULTILINE
)
_HEADER_BY_RE = re.compile(
    r"\b(?:by|présentée\s+par|introduite\s+par)\s+(?P<name>[^\n]{1,80}?)"
    r"\s*\n\s*(?:against|contre)\b",
    re.IGNORECASE,
)
_ARTICLE_CODE_RE = re.compile(
    r"^(?:P(?P<protocol>\d+)-)?(?P<article>\d+)"
    r"(?:-(?P<paragraph>\d+))?(?:-(?P<letter>[a-z]))?$"
)
# HUDOC ``publishedby`` forms (verified on the Swiss documents, 2026).
_SERIES_A_RE = re.compile(r"^A\s*(?P<n>\d+(?:-[A-Z])?)$")
_SERIES_B_RE = re.compile(r"^S[ée]rie\s+B,?\s*n[o°]\.?\s*(?P<n>\d+)$", re.I)
_REPORTS_RE = re.compile(
    r"^(?:Reports|Recueil)(?:\s+of\s+judgments\s+and\s+decisions"
    r"|\s+des\s+arr[êe]ts\s+et\s+d[ée]cisions)?\s*"
    r"(?P<year>\d{4})(?:\s*-\s*(?P<part>[IVXL]+))?"
    r"\s*(?P<extracts>\((?:extracts|extraits)\))?$",
    re.IGNORECASE,
)
_DR_RE = re.compile(
    r"^(?:D\.\s*R\.|Decisions\s+and\s+Reports|D[ée]cisions\s+et\s+rapports)"
    r"\s*(?:no\.?|n°)?\s*(?P<volume>\d+(?:-[A-Z])?)"
    r"(?:\s*,\s*p\.\s*(?P<page>\d+))?",
    re.IGNORECASE,
)
_EXTRACTS_RE = re.compile(r"\[\s*(?:extracts|extraits)\s*\]", re.IGNORECASE)


@dataclass(frozen=True, slots=True)
class CaseName:
    """A case name split into its parts.

    Attributes
    ----------
    applicants
        Applicant part, properly cased (``Alonso Radesca and Others``); empty
        when neither the title nor the text names the applicant.
    respondent
        Respondent part in the citation language (``Switzerland``).
    qualifier
        Trailing qualifier such as ``(no. 2)`` or ``(Article 50)``.
    """

    applicants: str
    respondent: str
    qualifier: str = ""

    def render(self, language: str, application_number: str = "") -> str:
        """Return ``<applicants> c./v. <respondent> <qualifier>``.

        Without an applicant name the application stands in for it
        (``Requête n° 14090/88 c. Suisse``).
        """
        terms = _terms(language)
        applicants = self.applicants
        if not applicants and application_number:
            applicants = terms.application.format(number=application_number)
        parts = [applicants]
        if self.respondent:
            parts += [terms.separator, self.respondent]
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
        ``fr``, ``en``, ``de`` or ``it``.

    Returns
    -------
    str
        The date in words (``1. Juli 2021``, ``1° luglio 2021``).
    """
    month = _MONTHS.get(language, _MONTHS["en"])[day.month - 1]
    if language == "fr":
        number = "1er" if day.day == 1 else str(day.day)
        return f"{number} {month} {day.year}"
    if language == "de":
        return f"{day.day}. {month} {day.year}"
    if language == "it":
        number = "1°" if day.day == 1 else str(day.day)
        return f"{number} {month} {day.year}"
    return f"{day.day} {month} {day.year}"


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
        ``fr``, ``en``, ``de`` or ``it``.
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
    terms = _terms(language)
    if len(numbers) == 1:
        return f"{terms.number} {numbers[0]}"
    if len(numbers) > max_listed:
        return terms.and_others_numbers.format(
            prefix=terms.numbers, first=numbers[0], count=len(numbers) - 1
        )
    listed = ", ".join(numbers[:-1])
    return f"{terms.numbers} {listed} {terms.conjunction} {numbers[-1]}"


# -- respondent -------------------------------------------------------------


def respondent_name(codes: Sequence[str], language: str) -> str:
    """Return the respondent state(s) named by ISO codes.

    Parameters
    ----------
    codes
        ISO alpha-3 codes, in HUDOC order.
    language
        ``fr``, ``en``, ``de`` or ``it``.

    Returns
    -------
    str
        ``Suisse``, ``Switzerland and Italy``, ``Albanie et autres`` (more
        than two states); empty when a code is unknown.
    """
    names = []
    for code in codes:
        entry = RESPONDENT_NAMES.get(code.upper())
        if entry is None:
            return ""
        names.append(entry.get(language, entry["en"]))
    if not names:
        return ""
    terms = _terms(language)
    if len(names) > 2:
        return f"{names[0]} {terms.conjunction} {terms.others}"
    return f" {terms.conjunction} ".join(names)


def _fold_upper(text: str) -> str:
    """Upper-case ``text`` without accents, keeping its length."""
    return "".join(
        unicodedata.normalize("NFKD", char)[:1].upper()[:1] or char
        for char in text
    )


def _country_spellings() -> dict[str, dict[str, str]]:
    """Folded spelling -> {language: printed name} for title matching.

    The ``code`` entry, when present, is the ISO code of the State, used to
    print a name found in a title of the other language (a scan filed under
    the wrong language keeps the title of its label).
    """
    spellings: dict[str, dict[str, str]] = {}
    codes = {names["en"]: code for code, names in RESPONDENT_NAMES.items()}
    for code, names in RESPONDENT_NAMES.items():
        for language in ("fr", "en"):
            name = names[language]
            entry = spellings.setdefault(_fold_upper(name), {})
            entry[language] = name
            entry["code"] = code
    for name in _HISTORICAL_NAMES:
        spellings.setdefault(_fold_upper(name), {})["any"] = name
    for printed, variants in _ARTICLE_NAMES.items():
        for variant in variants:
            entry = spellings.setdefault(_fold_upper(variant), {})
            entry["en"] = printed
            if printed in codes:
                entry["code"] = codes[printed]
    return spellings


_COUNTRY_SPELLINGS = _country_spellings()
_COUNTRY_RE = re.compile(
    r"(?<![A-Z])(?:"
    + "|".join(
        re.escape(key)
        for key in sorted(_COUNTRY_SPELLINGS, key=len, reverse=True)
    )
    + r")(?![A-Z])"
)


def respondent_from_title(text: str, language: str) -> str:
    """Return the respondent part of a HUDOC title as the Court printed it.

    States keep the title's order and the name used at the time
    (``TURQUIE ET SUISSE`` -> ``Turquie et Suisse``, ``THE UNITED
    KINGDOM`` -> ``the United Kingdom``); French articles before a State
    are dropped (``la FRANCE, CHYPRE et la SUISSE`` -> ``France, Chypre et
    Suisse``) and other words are title-cased (``34 member States of the
    Council of Europe``).

    Parameters
    ----------
    text
        Respondent part of the title (after ``c.`` / ``v.``).
    language
        ``fr`` or ``en``.

    Returns
    -------
    str
        The respondent as printed.
    """
    text = " ".join(text.replace("`", "'").replace("\u2019", "'").split())
    folded = _fold_upper(text)
    pieces: list[str] = []
    position = 0
    for match in _COUNTRY_RE.finditer(folded):
        before = text[position : match.start()]
        if language == "fr":
            before = re.sub(r"(?i)(?:^|(?<=\s))(?:la|le|l')\s*$", "", before)
        pieces.append(_title_respondent_words(before, language))
        names = _COUNTRY_SPELLINGS[match.group(0)]
        translated = (
            RESPONDENT_NAMES[names["code"]][language]
            if "code" in names
            else ""
        )
        pieces.append(
            names.get(language)
            or translated
            or names.get("any")
            or match.group(0)
        )
        position = match.end()
    pieces.append(_title_respondent_words(text[position:], language))
    joined = "".join(pieces)
    joined = re.sub(r"\s*&\s*", f" {_terms(language).conjunction} ", joined)
    return " ".join(joined.split()).strip(" ,")


def _title_respondent_words(text: str, language: str) -> str:
    if not text.strip():
        return text
    lead = text[: len(text) - len(text.lstrip())]
    trail = text[len(text.rstrip()) :]
    words = [
        _case_word(token, first=False, language=language)
        for token in text.split()
    ]
    return lead + " ".join(words) + trail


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


def _is_acronym(word: str, lower_words: frozenset[str]) -> bool:
    """Whether an upper-case ``word`` is an acronym to keep (``NML``, ``EM``).

    Words without vowels are acronyms, as are two-letter words other than
    joining words (``EM Limited``).
    """
    letters = [char for char in word if char.isalpha()]
    if len(letters) < 2 or len(letters) != len(word):
        return False
    if not any(char in _VOWELS for char in word):
        return True
    return len(word) == 2 and word.lower() not in lower_words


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
    if _is_acronym(core, lower_words):
        return token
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
    are initials (``A.B.``), acronyms (``NML``, ``(SSR)``) and company forms
    (``AG``, ``GmbH``). Joining words (``et``, ``and``, ``von``) are lower
    case except at the start.

    Parameters
    ----------
    text
        Name as stored by HUDOC (``ALONSO RADESCA AND OTHERS``).
    language
        ``fr`` or ``en`` (titles of translations are in English).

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
    leading = _LEADING_SEPARATOR_RE.match(name)
    if leading:
        return "", name[leading.end() :].strip()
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
    terms = _terms(language)
    qualifier = _NUMBER_QUALIFIER_RE.sub(
        lambda m: terms.no_qualifier.format(n=m.group(1)), qualifier
    )
    qualifier = _ARTICLE_QUALIFIER_RE.sub(
        lambda m: terms.article_qualifier.format(n=m.group(1)), qualifier
    )
    if _is_upper(qualifier):
        qualifier = qualifier.lower()
    return qualifier


def _prepare_applicants(applicants: str, language: str) -> str:
    """Normalise joiners and initials of a raw applicant part."""
    terms = _terms("fr" if language == "fr" else "en")
    applicants = re.sub(
        r"\s*;\s*(?:et\s+|and\s+)?",
        f" {terms.conjunction} ",
        applicants,
        flags=re.IGNORECASE,
    )
    applicants = re.sub(r"\s*&\s*", f" {terms.conjunction} ", applicants)
    applicants = re.sub(
        r"\b(?:et|and)?\s*\bet\s+al\b\.?",
        f" {terms.conjunction} {terms.others}",
        applicants,
        flags=re.IGNORECASE,
    )
    applicants = _SPACED_INITIALS_RE.sub(r"\1.", applicants)
    return " ".join(applicants.split()).strip(" ;,")


def _normalise_others(name: str, language: str) -> str:
    """Write "and Others" / "et autres" the Court's way."""
    if language == "fr":
        return re.sub(r"\bet\s+autres\b", "et autres", name, flags=re.I)
    return re.sub(r"\band\s+others\b", "and Others", name, flags=re.I)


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


def applicants_from_header(text: str, language: str) -> str:
    """Return the applicant named in the header of a Commission decision.

    Used when the HUDOC title has no applicant (``c. CHE``): scans start
    with ``K . c/SUISSE``, other decisions with ``Application no. ... by H. M.
    against Switzerland`` or ``présentée par P.S. contre la Suisse``.

    Parameters
    ----------
    text
        Plain text of the document.
    language
        Language of the citation.

    Returns
    -------
    str
        The applicant (``K.``, ``H.M.``), or ``""`` when none is found.
    """
    head = text[:2500]
    for pattern in (_HEADER_BY_RE, _HEADER_SLASH_RE):
        match = pattern.search(head)
        if not match:
            continue
        name = re.sub(r"\s+\.", ".", match.group("name"))
        name = _prepare_applicants(name.strip(" ,:"), language)
        if name and len(name) <= 60 and any(c.isalpha() for c in name):
            return title_case_name(name, "fr" if language == "fr" else "en")
    return ""


def case_name(record: HudocRecord, text: str = "") -> CaseName:
    """Return the case name of ``record`` in its own language.

    Parameters
    ----------
    record
        The HUDOC record.
    text
        Full text of the document, used to recover the exact spelling of the
        applicant's name from the opening line of a judgment, or the
        applicant of a decision whose title omits it.

    Returns
    -------
    CaseName
        The applicant part, the respondent part and any qualifier.
    """
    language = record.language
    # Titles of translations are in English.
    title_language = language if language in ("fr", "en") else "en"
    raw_applicants, raw_respondent = _split_docname(record.docname)
    match = _QUALIFIER_RE.match(raw_respondent)
    country = match.group("country") if match else raw_respondent
    qualifier = match.group("qual") if match else ""
    if not country and qualifier:
        country, qualifier = qualifier, ""
    country = re.sub(r"^(?:la|le|the)\s+", "", country, flags=re.IGNORECASE)

    applicants = _prepare_applicants(raw_applicants, title_language)
    from_text = _applicants_from_text(text, applicants, language)
    if from_text:
        applicants = from_text
    elif applicants:
        applicants = title_case_name(applicants, title_language)
    else:
        applicants = applicants_from_header(text, language)
    applicants = _normalise_others(applicants, title_language)
    if language not in ("fr", "en"):
        terms = _terms(language)
        applicants = re.sub(
            r"\band\s+Others\b",
            f"{terms.conjunction} {terms.others}",
            applicants,
        )
        applicants = re.sub(r"\band\b", terms.conjunction, applicants)

    respondent = ""
    if (
        language in ("fr", "en")
        and country
        and country.upper() not in record.respondents
    ):
        respondent = respondent_from_title(country, language)
    if not respondent:
        respondent = respondent_name(record.respondents, language)
    if not respondent and country:
        respondent = title_case_name(country, title_language)
    return CaseName(
        applicants=applicants,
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
        ``fr``, ``en``, ``de`` or ``it``.

    Returns
    -------
    str
        ``art. 5 § 1 let. c CEDH``, ``Art. 5 § 1 (c) ECHR``,
        ``art. 1 Prot. n° 1 CEDH``, ``Art. 1 of Protocol No. 1 to the
        ECHR``, ``art. 13 en relation avec l'art. 5 § 4 CEDH``,
        ``Art. 5 Abs. 1 lit. e EMRK``, ``art. 5 par. 1 lett. e CEDU``; the
        code itself when it is not in HUDOC notation.
    """
    parts = [part for part in code.split("+") if part]
    labels = []
    protocol = ""
    for part in parts:
        match = _ARTICLE_CODE_RE.match(part)
        if not match:
            return code
        label = match.group("article")
        paragraph = match.group("paragraph")
        letter = match.group("letter")
        protocol = match.group("protocol") or ""
        if language == "de":
            label += f" Abs. {paragraph}" if paragraph else ""
            label += f" lit. {letter}" if letter else ""
            label += f" Prot. Nr. {protocol}" if protocol else ""
        elif language == "it":
            label += f" par. {paragraph}" if paragraph else ""
            label += f" lett. {letter}" if letter else ""
            label += f" Prot. n. {protocol}" if protocol else ""
        elif language == "fr":
            label += f" § {paragraph}" if paragraph else ""
            label += f" let. {letter}" if letter else ""
            label += f" Prot. n° {protocol}" if protocol else ""
        else:
            label += f" § {paragraph}" if paragraph else ""
            label += f" ({letter})" if letter else ""
            label += f" of Protocol No. {protocol}" if protocol else ""
        labels.append(label)
    if not labels:
        return code
    if language == "fr":
        joined = " en relation avec l'art. ".join(labels)
        return f"art. {joined} CEDH"
    if language == "de":
        joined = " in Verbindung mit Art. ".join(labels)
        return f"Art. {joined} EMRK"
    if language == "it":
        joined = " in combinato disposto con l'art. ".join(labels)
        return f"art. {joined} CEDU"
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


# -- publication ------------------------------------------------------------


def publication_reference(raw: str, language: str) -> str:
    """Return HUDOC's ``publishedby`` as the Court cites it.

    Parameters
    ----------
    raw
        ``A188``, ``A177-B``, ``Reports 1997-V``, ``Recueil 1997-V``,
        ``Reports of Judgments and Decisions 2010 (extracts)``,
        ``D.R. 46, p. 123``, ``Série B, no 90``.
    language
        Citation language.

    Returns
    -------
    str
        ``Series A no. 188``, ``Reports of Judgments and Decisions
        1997-V``, ``ECHR 2010 (extracts)``, ``DR 46, p. 123``,
        ``série B n° 90``; empty for forms that are not references.
    """
    raw = " ".join(raw.split())
    terms = _terms(language)
    match = _SERIES_A_RE.match(raw)
    if match:
        return terms.series_a.format(n=match.group("n"))
    match = _SERIES_B_RE.match(raw)
    if match:
        return terms.series_b.format(n=match.group("n"))
    match = _REPORTS_RE.match(raw)
    if match:
        volume = match.group("year")
        if match.group("part"):
            volume += f"-{match.group('part').upper()}"
        template = (
            terms.old_reports
            if int(match.group("year")) < 1999
            else terms.reports
        )
        reference = template.format(volume=volume)
        if match.group("extracts"):
            reference += f" {terms.extracts}"
        return reference
    match = _DR_RE.match(raw)
    if match:
        volume = match.group("volume")
        if match.group("page"):
            volume += f", p. {match.group('page')}"
        return terms.decisions_and_reports.format(volume=volume)
    return ""


def is_extracts(record: HudocRecord) -> bool:
    """Whether HUDOC holds only extracts of the judgment or decision."""
    return bool(
        _EXTRACTS_RE.search(record.docname)
        or re.search(r"\((?:extracts|extraits)\)", record.published_in, re.I)
    )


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
        ``(déc.)`` / ``(dec.)``, the Grand Chamber ``[GC]``; judgments of the
        former Court read ``Huber v. Switzerland, 23 October 1990, Series A
        no. 188``; Commission decisions and reports end with ``décision de
        la Commission du ...`` / ``Commission's report of ...`` and their
        Decisions and Reports volume; published judgments add their
        ``ECHR`` volume; extracts are marked ``(extracts)``.
    """
    language = record.language
    terms = _terms(language)
    numbers = record.application_numbers
    title = name.render(language, numbers[0] if numbers else "")
    listed = (
        format_application_numbers(numbers, language)
        if name.applicants
        else ""
    )
    day = (
        format_date(record.decision_date, language)
        if record.decision_date
        else ""
    )
    reference = publication_reference(record.published_in, language)
    extracts = is_extracts(record) and terms.extracts not in reference
    if record.is_commission:
        what = (
            terms.commission_report
            if record.kind == "report"
            else terms.commission_decision
        )
        dated = f"{what} {terms.of_date.format(day=day)}" if day else what
        parts = [title, listed, dated, reference]
    elif (
        record.kind == "judgment"
        and record.decision_date is not None
        and record.decision_date < COURT_REFORM_DATE
        and reference
    ):
        # The former Court's judgments: date and Series A / Reports volume.
        parts = [title, day, reference]
    else:
        markers = ""
        if record.kind == "decision":
            markers += f" {terms.decision}"
        if record.is_grand_chamber:
            markers += f" {terms.grand_chamber}"
        parts = [title + markers, listed, day, reference]
    citation = ", ".join(part for part in parts if part)
    return f"{citation} {terms.extracts}" if extracts else citation
