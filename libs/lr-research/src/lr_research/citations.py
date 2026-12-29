"""Find court-decision citations written in prose and match them to sources.

The model may name a decision in its prose ("l'ATF 143 IV 339 consid. 3.1",
"arrêt 6B_1234/2020", "ACPR/123/2021", "Buzadji c. République de Moldova",
"no 23755/07") with or without a ``[Sx]`` marker. Every such citation is
extracted here, normalized to a key, and compared with the keys of the
decisions actually retrieved, so a decision the engine never saw cannot be
cited.
"""

from __future__ import annotations

import re

from dataclasses import dataclass
from itertools import pairwise

from lr_contracts.research import CaseLawHit

from .dates import WRITTEN_DATE
from .text import fold

_ROMAN = r"(?:Ia|Ib|II|III|IV|VI|V|I)"
_ATF_RE = re.compile(
    rf"\b(?:ATF|BGE|DTF)\s+(?P<vol>\d{{1,3}})\s+(?P<part>{_ROMAN})\s+"
    r"(?P<page>\d{1,4})\b"
)
# What may stand between two ATFs of a list, after the first one's
# pinpoint: its page (« p. 472 », « S. 246 f. », « pag. 284 segg. »), « ss »,
# its references (« mit Hinweisen », « et les références citées », « con
# rinvii »), then « ; », « , » or « et ».
_ATF_GAP = (
    r"(?:\s*,?\s*(?:p|S|pag)\.\s?\d{1,4})?"
    r"(?:\s*(?:ss|s|ff?|segg?)\b\.?)?"
    r"(?:\s*,?\s*(?:(?:mit\s+(?:weiteren\s+)?Hinweis(?:en)?"
    r"|et\s+les\s+r[ée]f[ée]rences(?:\s+cit[ée]es)?|con\s+rinvii"
    r"|e\s+rinvii)\b|m\.\s?w\.\s?H\.))?"
)
_ATF_NEXT_RE = re.compile(
    rf"{_ATF_GAP}\s*(?:[;,]|\b(?:et|und|e)\b)\s*(?:(?:ATF|BGE|DTF)\s+)?"
    rf"(?P<vol>\d{{1,3}})\s+(?P<part>{_ROMAN})\s+(?P<page>\d{{1,4}})\b"
)
# One number of a pinpoint, with the letter and sub-letter of an older
# decision (« 2b », « 3b/aa ») or the end of its range (« 3.1-3.2 », « 3b-c »).
# The end of a range or of a list is no docket (« consid. 1.3 et
# 6B_472/2012 », « consid. 3, 12.2015.178 ») nor the next ATF (« consid. 4.1
# et 142 IV 129 »).
_PIN_NUMBER = r"\d+(?:\.\d+)*[a-z]?(?:/[a-z]{2}\b)?"
_PIN_NEXT = (
    r"\d+(?:\.\d{1,2})*[a-z]?(?:/[a-z]{2}\b)?(?![\w/]|\.\d)"
    rf"(?!\s+{_ROMAN}\s+\d)(?!\s*%)"
)
PINPOINT_ITEM = (
    rf"{_PIN_NUMBER}(?:\s*[-\N{{EN DASH}}]\s*{_PIN_NEXT}"
    r"|(?<=[a-z])[-\N{EN DASH}][a-z]\b)?"
)
# What joins the numbers. After a comma, « à », « a » or « bis », a bare
# number is one only when the list goes on or ends there: « consid. 3, 5 et
# 7 », not « consid. 3, 30 jours ».
_PIN_LIST_GOES_ON = (
    r"(?=\d+(?:\.\d|[a-z]\b)|\d+\s*(?:[,;.)\]\[]|$|(?:et|und|e|and)\b))"
)
PINPOINT_SEPARATOR = (
    r"(?:\s*\b(?:et|und|e|and)\b\s*|\s*,\s*(?:(?:et|und|e|and)\s+)?"
    rf"{_PIN_LIST_GOES_ON}|\s+(?:à|a|bis)\s+{_PIN_LIST_GOES_ON})(?=\d)"
)
# « c. » and « n. » are words (not « inc. », « Fn. »).
PINPOINT_RE = re.compile(
    r"\s*,?\s*(?P<pin>(?:consid(?:érants?)?\.?|cons\.|\bc\.|E\.|Erw\.|§|"
    rf"para\.?|par\.|\bn\.)\s*{PINPOINT_ITEM}"
    rf"(?:{PINPOINT_SEPARATOR}(?={_PIN_NEXT}){PINPOINT_ITEM})*)",
)
_DOCKET_RE = re.compile(
    r"\b(?P<chamber>\d{1,2}[A-Z]{1,2})[_.](?P<num>\d{1,5})/(?P<year>\d{4}|\d{2})\b"
)
# The same written with a space (« 6B 1234/2020 »): its year in full.
_SPACED_DOCKET_RE = re.compile(
    r"(?<![\w.])(?P<chamber>\d[A-Z])\s?_?\s?(?P<num>\d{1,5})\s?/\s?"
    r"(?P<year>(?:19|20)\d{2})\b"
)
# The Federal Administrative Court's dockets, whose letter names the
# division: « A-1234/2019 »; its record keys write « B-2835-2022 ».
_TAF_DOCKET_RE = re.compile(
    r"(?<![\w-])(?P<division>[A-F])[-\N{NON-BREAKING HYPHEN}\N{EN DASH}]"
    r"(?P<num>\d{1,5})/(?P<year>(?:19|20)\d{2})\b"
)
_RECORD_TAF_RE = re.compile(
    r"(?<![A-Za-z0-9])(?P<division>[A-F])-(?P<num>\d{1,5})-(?P<year>\d{4})"
    r"(?!\d)"
)
# The date of a judgment, between its reference and its pinpoint (« 2C_1/2020
# vom 3. März 2021 E. 2.1 », « ATF 143 IV 339 du 8 juin 2017 consid. 3 »).
_JUDGMENT_DATE_RE = re.compile(
    r"\s*,?\s*(?:(?:du|vom|del|dell['\N{RIGHT SINGLE QUOTATION MARK}]|of|dated)"
    rf"\s*)?(?:{WRITTEN_DATE}|[0-3]?\d\.[01]?\d\.(?:19|20)\d{{2}})"
)
_RECORD_DOCKET_RE = re.compile(
    r"(?<![A-Za-z0-9])(?P<chamber>\d{1,2}[A-Z]{1,2})[-_.](?P<num>\d{1,5})"
    r"[-_/](?P<year>\d{4})(?!\d)"
)
# Dockets of the former Federal Insurance Court (until 2006), whose letter
# names the branch of insurance: "U 123/04", "I 106/95".
_EVG_DOCKET_RE = re.compile(
    r"(?<![\w.])(?P<chamber>[BCHIKMPU]) (?P<num>\d{1,5})/(?P<year>\d{2})"
    r"(?![\w/])"
)
# The line of a leading decision's header naming the judgment it was
# published from: "6B_478/2016 du 8 juin 2017", "6B_611/2012 / 6B_693/2012
# vom 19. April 2013", "6B_924/2023 und andere vom …", "U 123/04 vom …".
_SOURCE_DOCKET = (
    r"(?:\d{1,2}[A-Z]{1,2}[_.]\d{1,5}/\d{4}|[BCHIKMPU] \d{1,5}/\d{2})"
)
_SOURCE_LINE_RE = re.compile(
    rf"^[ \t]*({_SOURCE_DOCKET}(?:[ \t]*(?:/|,|et|und|e)[ \t]*"
    rf"{_SOURCE_DOCKET})*)"
    r"(?:[ \t]+(?:et autres|und andere|e altri))?"
    r"[ \t]+(?:du|vom|del|dal|dell['\N{RIGHT SINGLE QUOTATION MARK}])[ \t]*\d",
    re.MULTILINE,
)
_HEADER_END_RE = re.compile(r"\b(?:Regeste|Regesto|Résumé)\b")
HEADER_CHARS = 800
# The docket shapes of the cantonal courts, read from their own numbers
# (entscheidsuche ``citation``): Geneva « ACPR/434/2014 », « ACJC 2020/12 »;
# Vaud, Neuchâtel, Aargau, Basel, St. Gallen « FI.2026.0250 »,
# « CACIV.2026.39 », « FO.2026.32-K2 »; Ticino « 17.2022.295 »; Bern,
# Jura, Fribourg « BK 2026 423 », « 601 2026 175 »; Lucerne, Valais
# « 7H 24 318 », « A1 25 71 »; Zurich « PS260330 » (two letters, the year
# in two digits, the number in four). One key per decision whatever the
# shape the memo writes it in: ``cant:<prefix><year><number>``.
_CANTONAL_RES = (
    re.compile(r"\b(?P<pre>[A-Z]{2,6})/(?P<a>\d{1,5})/(?P<b>\d{4})\b"),
    re.compile(r"\b(?P<pre>[A-Z]{2,6})\s(?P<b>\d{4})/(?P<a>\d{1,5})\b"),
    re.compile(
        r"\b(?P<pre>[A-Z]{2,6}|\d{1,3})\.(?P<b>(?:19|20)\d{2})\."
        r"(?P<a>\d{1,5})\b"
    ),
    re.compile(
        r"(?<![\w.])(?P<pre>[A-Z]{2,6}|\d{3}|\d[A-Z]|[A-Z]\d)\s"
        r"(?P<b>(?:19|20)\d{2})\s(?P<a>\d{1,5})(?![\w.,/])"
    ),
    re.compile(
        r"(?<![\w.])(?P<pre>[A-Z]{2,6}|\d[A-Z]|[A-Z]\d)\s(?P<b>\d{2})\s"
        r"(?P<a>\d{1,5})(?![\w.,/])"
    ),
    re.compile(r"\b(?P<pre>[A-Z]{2})(?P<b>\d{2})(?P<a>\d{4})\b"),
)
_NOT_CANTONAL = {
    "ATF",
    "BGE",
    "DTF",
    "RS",
    "SR",
    "AS",
    "RO",
    "FF",
    "CHF",
    "EUR",
    "LTF",
    "CPP",
    "CP",
    "CC",
    "CO",
    "CPC",
    "CH",
    "ZGB",
    "OR",
    "STGB",
    "STPO",
    "ZPO",
    "BGG",
    "LP",
    "AL",
    "LIT",
    "NR",
    "NO",
    "SR",
    "BV",
    "CST",
}
_APPLICATION_RE = re.compile(
    r"(?:\bnos?\.?|\bn°|\bNr\.?|\breq(?:uête)?s?\.?|\bapplications?"
    r"(?:\s+nos?\.?)?|\bBeschwerde(?:-Nr\.?)?|\bricors[oi](?:\s+n\.?)?)\s*"
    r"(?P<num>\d{1,6})/(?P<yy>\d{2})\b",
    re.IGNORECASE,
)

# Respondent States of the Council of Europe, in en / fr / de / it.
_STATES: dict[str, str] = {
    "switzerland": "ch",
    "suisse": "ch",
    "schweiz": "ch",
    "svizzera": "ch",
    "france": "fr",
    "frankreich": "fr",
    "francia": "fr",
    "italy": "it",
    "italie": "it",
    "italien": "it",
    "italia": "it",
    "germany": "de",
    "allemagne": "de",
    "deutschland": "de",
    "germania": "de",
    "austria": "at",
    "autriche": "at",
    "österreich": "at",
    "united kingdom": "gb",
    "royaume-uni": "gb",
    "vereinigte königreich": "gb",
    "regno unito": "gb",
    "russia": "ru",
    "russie": "ru",
    "russland": "ru",
    "turkey": "tr",
    "türkiye": "tr",
    "turquie": "tr",
    "türkei": "tr",
    "turchia": "tr",
    "belgium": "be",
    "belgique": "be",
    "belgien": "be",
    "belgio": "be",
    "poland": "pl",
    "pologne": "pl",
    "polen": "pl",
    "polonia": "pl",
    "romania": "ro",
    "roumanie": "ro",
    "rumänien": "ro",
    "spain": "es",
    "espagne": "es",
    "spanien": "es",
    "spagna": "es",
    "portugal": "pt",
    "portogallo": "pt",
    "greece": "gr",
    "grèce": "gr",
    "griechenland": "gr",
    "grecia": "gr",
    "netherlands": "nl",
    "pays-bas": "nl",
    "niederlande": "nl",
    "paesi bassi": "nl",
    "ukraine": "ua",
    "ucraina": "ua",
    "republic of moldova": "md",
    "république de moldova": "md",
    "moldova": "md",
    "moldavie": "md",
    "bulgaria": "bg",
    "bulgarie": "bg",
    "bulgarien": "bg",
    "hungary": "hu",
    "hongrie": "hu",
    "ungarn": "hu",
    "ungheria": "hu",
    "croatia": "hr",
    "croatie": "hr",
    "kroatien": "hr",
    "slovenia": "si",
    "slovénie": "si",
    "slowenien": "si",
    "slovakia": "sk",
    "slovaquie": "sk",
    "slowakei": "sk",
    "czech republic": "cz",
    "république tchèque": "cz",
    "tschechien": "cz",
    "sweden": "se",
    "suède": "se",
    "schweden": "se",
    "norway": "no",
    "norvège": "no",
    "norwegen": "no",
    "denmark": "dk",
    "danemark": "dk",
    "finland": "fi",
    "finlande": "fi",
    "finnland": "fi",
    "ireland": "ie",
    "irlande": "ie",
    "irland": "ie",
    "luxembourg": "lu",
    "luxemburg": "lu",
    "liechtenstein": "li",
    "malta": "mt",
    "malte": "mt",
    "cyprus": "cy",
    "chypre": "cy",
    "zypern": "cy",
    "georgia": "ge",
    "géorgie": "ge",
    "georgien": "ge",
    "armenia": "am",
    "arménie": "am",
    "armenien": "am",
    "azerbaijan": "az",
    "azerbaïdjan": "az",
    "serbia": "rs",
    "serbie": "rs",
    "serbien": "rs",
    "albania": "al",
    "albanie": "al",
    "albanien": "al",
    "lithuania": "lt",
    "lituanie": "lt",
    "litauen": "lt",
    "latvia": "lv",
    "lettonie": "lv",
    "lettland": "lv",
    "estonia": "ee",
    "estonie": "ee",
    "estland": "ee",
    "iceland": "is",
    "islande": "is",
    "island": "is",
    "montenegro": "me",
    "north macedonia": "mk",
    "macédoine du nord": "mk",
    "bosnia and herzegovina": "ba",
    "bosnie-herzégovine": "ba",
    "san marino": "sm",
    "saint-marin": "sm",
    "andorra": "ad",
    "andorre": "ad",
    "monaco": "mc",
}
_STATES_FOLDED = {fold(name): code for name, code in _STATES.items()}
_STATE_ALTERNATION = "|".join(
    re.escape(name).replace(r"\ ", r"\s+")
    for name in sorted(_STATES, key=len, reverse=True)
)
_APPLICANT = (
    r"[A-ZÀ-Ý][\w.'\-]*(?:\s+(?:[A-ZÀ-Ý][\w.'\-]*|et\s+autres|and\s+others"
    r"|und\s+andere|e\s+altri)){0,3}"
)
_CASE_NAME_RE = re.compile(
    rf"(?P<app>{_APPLICANT})\s+(?:v\.|vs\.?|c\.|contre|gegen|contro)\s+"
    r"(?:(?:the|la|le|l'|die|das|il|lo)\s+)?"
    rf"(?P<state>(?i:{_STATE_ALTERNATION}))\b"
)
_CASE_PREFIX_RE = re.compile(
    r"^(?:case\s+of|affaire|affaires|fall|causa|caso)\s+", re.IGNORECASE
)


@dataclass(frozen=True, slots=True)
class DecisionCitation:
    """A decision cited in prose.

    ``key`` identifies the decision (``atf:143:IV:339``,
    ``docket:6B:1234:2020``, ``taf:A:1234:2019``, ``cant:ACPR1232021``,
    ``app:23755/07``, ``echr:buzadji:md``); ``pinpoint`` is the considérant
    that follows it, after its date when one is written.
    """

    key: str
    label: str
    start: int
    end: int
    pinpoint: str = ""
    pin_start: int = -1
    pin_end: int = -1
    # Where the pinpoint's separator begins, after the judgment's date.
    pin_cut: int = -1

    @property
    def stop(self) -> int:
        """End of the citation including its pinpoint."""
        return self.pin_end if self.pin_end >= 0 else self.end


def _year(value: str) -> str:
    if len(value) == 2:
        return ("19" if int(value) >= 50 else "20") + value
    return value


def _with_pinpoint(
    text: str, key: str, start: int, end: int
) -> DecisionCitation:
    match = PINPOINT_RE.match(text, end)
    if match is None:
        # The date is read on folded text, as long as the text itself.
        dated = _JUDGMENT_DATE_RE.match(fold(text[end : end + 40]))
        if dated is not None:
            match = PINPOINT_RE.match(text, end + dated.end())
    if match:
        return DecisionCitation(
            key,
            text[start:end],
            start,
            end,
            match.group("pin"),
            match.start("pin"),
            match.end("pin"),
            match.start(),
        )
    return DecisionCitation(key, text[start:end], start, end)


def _applicant_key(applicant: str) -> str:
    name = _CASE_PREFIX_RE.sub("", applicant.strip())
    name = re.sub(
        r"\s+(?:et\s+autres|and\s+others|und\s+andere|e\s+altri)$",
        "",
        name,
        flags=re.IGNORECASE,
    )
    return re.sub(r"[^a-z0-9]", "", fold(name))


def _state_key(state: str) -> str:
    return _STATES_FOLDED.get(re.sub(r"\s+", " ", fold(state)).strip(), "")


def find_decision_citations(text: str) -> list[DecisionCitation]:
    """Find every decision citation in ``text``, in order of appearance."""
    text = text or ""
    found: list[DecisionCitation] = []
    for match in _ATF_RE.finditer(text):
        citation = _with_pinpoint(
            text,
            f"atf:{int(match['vol'])}:{match['part']}:{int(match['page'])}",
            match.start(),
            match.end(),
        )
        found.append(citation)
        position = citation.stop
        while True:
            nxt = _ATF_NEXT_RE.match(text, position)
            if not nxt:
                break
            citation = _with_pinpoint(
                text,
                f"atf:{int(nxt['vol'])}:{nxt['part']}:{int(nxt['page'])}",
                nxt.start("vol"),
                nxt.end(),
            )
            found.append(citation)
            position = citation.stop
    for pattern in (_DOCKET_RE, _EVG_DOCKET_RE):
        for match in pattern.finditer(text):
            key = (
                f"docket:{match['chamber'].upper()}:{int(match['num'])}:"
                f"{_year(match['year'])}"
            )
            found.append(_with_pinpoint(text, key, match.start(), match.end()))
    for match in _SPACED_DOCKET_RE.finditer(text):
        key = f"docket:{match['chamber']}:{int(match['num'])}:{match['year']}"
        found.append(_with_pinpoint(text, key, match.start(), match.end()))
    for match in _TAF_DOCKET_RE.finditer(text):
        key = f"taf:{match['division']}:{int(match['num'])}:{match['year']}"
        found.append(_with_pinpoint(text, key, match.start(), match.end()))
    for pattern in _CANTONAL_RES:
        for match in pattern.finditer(text):
            if match["pre"] in _NOT_CANTONAL:
                continue
            key = f"cant:{match['pre']}{_year(match['b'])}{int(match['a'])}"
            found.append(_with_pinpoint(text, key, match.start(), match.end()))
    for match in _APPLICATION_RE.finditer(text):
        key = f"app:{int(match['num'])}/{match['yy']}"
        found.append(
            _with_pinpoint(text, key, match.start("num"), match.end())
        )
    for match in _CASE_NAME_RE.finditer(text):
        applicant, state = (
            _applicant_key(match["app"]),
            _state_key(match["state"]),
        )
        if applicant and state:
            found.append(
                _with_pinpoint(
                    text,
                    f"echr:{applicant}:{state}",
                    match.start(),
                    match.end(),
                )
            )
    found.sort(key=lambda citation: citation.start)
    deduped: list[DecisionCitation] = []
    for citation in found:
        if deduped and citation.start < deduped[-1].end:
            continue
        deduped.append(citation)
    return deduped


def published_from(text: str) -> list[DecisionCitation]:
    """The dockets a leading decision's header names as its source judgment.

    An ATF is an extract of a Federal Court judgment, named on its own line
    of the header, above the abstract: ``6B_478/2016 du 8 juin 2017``. Any
    other docket of the header (a judgment a revision request concerns, a
    reference) is another judgment and is not returned.

    Parameters
    ----------
    text
        The leading decision's text; only its first ``HEADER_CHARS``
        characters before the abstract (``Regeste``) are read.

    Returns
    -------
    list[DecisionCitation]
        The dockets of that line, in order; empty when there is none.
    """
    head = text[:HEADER_CHARS]
    end = _HEADER_END_RE.search(head)
    if end is not None:
        head = head[: end.start()]
    line = _SOURCE_LINE_RE.search(head)
    if line is None:
        return []
    return [
        citation
        for citation in find_decision_citations(line.group(1))
        if citation.key.startswith("docket:")
    ]


def alias_keys(hit: CaseLawHit) -> set[str]:
    """The keys of the other citations of the same judgment (its docket)."""
    return {
        citation.key
        for citation in find_decision_citations("\n".join(hit.aliases))
    }


def decision_keys(hit: CaseLawHit) -> set[str]:
    """The keys under which a retrieved decision may be cited.

    They include the keys of its ``aliases``: an ATF can be cited by the
    docket it was published from.
    """
    keys = {
        citation.key
        for citation in find_decision_citations(
            f"{hit.citation}\n{hit.title if hit.level == 'international' else ''}"
        )
    } | alias_keys(hit)
    for match in _RECORD_DOCKET_RE.finditer(hit.record_key):
        keys.add(
            f"docket:{match['chamber'].upper()}:{int(match['num'])}:"
            f"{match['year']}"
        )
    for match in _RECORD_TAF_RE.finditer(hit.record_key):
        keys.add(
            f"taf:{match['division']}:{int(match['num'])}:{match['year']}"
        )
    return keys


def applicant_of(key: str) -> str:
    """The applicant part of an ``echr:`` key, else ``""``."""
    parts = key.split(":")
    return parts[1] if key.startswith("echr:") and len(parts) == 3 else ""


def keys_in_text(text: str) -> set[str]:
    """Keys of every decision cited in ``text`` (a decision's own text)."""
    return {citation.key for citation in find_decision_citations(text)}


def name_words(text: str) -> str:
    """Folded words of a case name, punctuation removed: ``a.b. v. X`` ->
    ``ab v x``."""
    return " ".join(
        word
        for word in (re.sub(r"[^a-z0-9]", "", w) for w in fold(text).split())
        if word
    )


def names_match(applicant: str, haystack: str) -> bool:
    """Whether an applicant key is a word, or two adjacent words, of
    ``haystack`` (see :func:`name_words`)."""
    words = haystack.split()
    candidates = set(words) | {a + b for a, b in pairwise(words)}
    return applicant in candidates
