"""Geneva cantonal law (rsGE): the acts, their numbers and designations.

The Recueil systématique genevois (rsGE) numbers each act in force with a
letter, a digit and two digits (``E 4 10``, the LaCP), and its implementing
regulations with a suffix (``E 4 10.03``, the RTFMP). silgeneve.ch, the
canton's official publication, serves each act as one HTML page at
``https://silgeneve.ch/legis/data/rsg_<slug>.htm`` (``rsg_e4_10.htm``,
``rsg_e4_10p03.htm``), without article anchors; see
:mod:`lr_fedlex.silgeneve`.

:data:`GENEVA_ACTS` lists the acts the corpus cites most, the default set
of the import; any act can be imported by its rsGE number, its title and
abbreviation read from its page. A Geneva act is designated by its rsGE
number (``E 4 10``, ``rsGE E 4 10``), or by its abbreviation followed by the
canton (``LPA/GE``, ``LPA-GE``, ``LPA GE``, ``LPA genevoise``): a bare
abbreviation is Geneva's only where the canton is known to be Geneva (see
:mod:`lr_fedlex.references`). The documents of the Geneva statute index
(:func:`geneva_article_document`) have the fields of ``fedlex_articles``:
``sr`` holds the rsGE number and ``lang`` is ``fr``.
"""

from __future__ import annotations

import functools
import hashlib
import json
import re

from dataclasses import dataclass
from importlib import resources
from typing import Any, Iterable, Iterator

from .articles import article_sort_key
from .catalogue import CANTONS, normalize_act_key
from .parser import ParsedArticle

__all__ = [
    "CANTON",
    "GENEVA_ACTS",
    "RSGE_INDEX_NAME",
    "SILGENEVE_DATA_URL",
    "SILGENEVE_HOST",
    "GenevaAct",
    "GenevaCatalogue",
    "geneva_act_designation",
    "geneva_act_entry",
    "geneva_article_document",
    "geneva_catalogue",
    "geneva_kind",
    "is_geneva_designation",
    "normalize_rsge_number",
    "rsge_slug",
    "rsge_url",
    "split_canton",
]

#: Two-letter code of the canton.
CANTON = "GE"
#: Default name of the Geneva statute index (an alias over versioned
#: indexes, like ``fedlex_articles``).
RSGE_INDEX_NAME = "rsge_articles"
SILGENEVE_HOST = "silgeneve.ch"
SILGENEVE_DATA_URL = f"https://{SILGENEVE_HOST}/legis/data/"

# "E 4 10", "E4 10", "e 4 10.03", "rsGE E 4 10", "RSG E 4 10".
_NUMBER_RE = re.compile(
    r"^\s*(?:rs\s*ge|rsg)?\s*:?\s*(?P<letter>[A-M])\s*(?P<digit>\d)\s*"
    r"(?P<pair>\d{2})(?:\s*\.\s*(?P<suffix>\d{1,2}))?\s*$",
    re.IGNORECASE,
)
_CANTON_ALTERNATION = "|".join(sorted(CANTONS))
# "LPA/GE", "LPA-GE", "LPA GE", "LPA (GE)", "Cst./GE": a canton code after
# the abbreviation, upper case.
_CODE_SUFFIX_RE = re.compile(
    rf"^(?P<base>.*?[^\s/(\-])\s*(?:[/\-]\s*|\s+|\(\s*)"
    rf"(?P<code>{_CANTON_ALTERNATION})\s*\)?\s*$"
)
# "LPA genevoise", "Cst. gen.", "LPA cant.": a word after the abbreviation.
_WORD_SUFFIX_RE = re.compile(
    r"^(?P<base>.*?\S)\s*(?:/\s*|\s+)(?P<word>[A-Za-zÀ-ÿ]+\.?)\s*$"
)
_CANTON_WORDS = {
    "gen": CANTON,
    "gen.": CANTON,
    "genevois": CANTON,
    "genevoise": CANTON,
    "genf": CANTON,
    "genfer": CANTON,
    "ginevrina": CANTON,
    "vaudois": "VD",
    "vaudoise": "VD",
    "valaisan": "VS",
    "valaisanne": "VS",
    "fribourgeois": "FR",
    "fribourgeoise": "FR",
    "neuchâtelois": "NE",
    "neuchâteloise": "NE",
    "neuchatelois": "NE",
    "neuchateloise": "NE",
    "jurassien": "JU",
    "jurassienne": "JU",
    "bernois": "BE",
    "bernoise": "BE",
    "tessinois": "TI",
    "tessinoise": "TI",
    "ticinese": "TI",
    "zurichois": "ZH",
    "zurichoise": "ZH",
    # Generic: the canton of the text.
    "cant": "",
    "cant.": "",
    "cantonal": "",
    "cantonale": "",
    "kantonal": "",
    "kantonales": "",
    "kantonalen": "",
}


def normalize_rsge_number(value: object) -> str | None:
    """The canonical rsGE number (``E 4 10``, ``E 4 10.03``), or ``None``.

    Accepts the number with or without its spaces and the ``rsGE`` /
    ``RSG`` prefix, in any case. An SR number (digits only) is none.
    """
    if not isinstance(value, str):
        return None
    match = _NUMBER_RE.match(value)
    if match is None:
        return None
    number = (
        f"{match.group('letter').upper()} {match.group('digit')} "
        f"{match.group('pair')}"
    )
    suffix = match.group("suffix")
    return f"{number}.{suffix.zfill(2)}" if suffix else number


def rsge_slug(number: str) -> str:
    """The page name of an act: ``E 4 10.03`` -> ``e4_10p03``."""
    canonical = normalize_rsge_number(number)
    if canonical is None:
        raise ValueError(f"not an rsGE number: {number!r}")
    letter, digit, rest = canonical.split(" ")
    return f"{letter.lower()}{digit}_{rest.replace('.', 'p')}"


def rsge_url(number: str) -> str:
    """URL of an act's page on silgeneve.ch."""
    return f"{SILGENEVE_DATA_URL}rsg_{rsge_slug(number)}.htm"


def geneva_kind(title: str) -> str:
    """Kind of an act from its title, as for the federal index' ``act_kind``.

    ``act`` for the constitution and the laws, ``ordinance`` for the
    Council of State's regulations, ``other`` for the rest (decrees,
    concordats, ...).
    """
    words = (title or "").strip().casefold()
    if words.startswith(("constitution", "loi")):
        return "act"
    if words.startswith(("règlement", "reglement")):
        return "ordinance"
    return "other"


@dataclass(frozen=True, slots=True)
class GenevaAct:
    """One Geneva act: rsGE number, official abbreviation and title.

    ``aliases`` are other abbreviations courts use for it. An act whose
    official abbreviation carries the canton (``Cst-GE``) is also found by
    its bare abbreviation followed by a canton marker (``Cst./GE``,
    ``Cst. genevoise``).
    """

    number: str
    abbreviation: str
    title: str
    aliases: tuple[str, ...] = ()

    @property
    def kind(self) -> str:
        """:func:`geneva_kind` of the title."""
        return geneva_kind(self.title)

    @property
    def url(self) -> str:
        """The act's page on silgeneve.ch."""
        return rsge_url(self.number)

    @property
    def all_abbreviations(self) -> tuple[str, ...]:
        """The official abbreviation, then the aliases."""
        seen: list[str] = []
        for abbreviation in (self.abbreviation, *self.aliases):
            if abbreviation and abbreviation not in seen:
                seen.append(abbreviation)
        return tuple(seen)


#: The Geneva acts the import covers by default: the procedure and courts
#: acts, costs and legal aid tariffs, State liability, police, public
#: administration and staff, construction and housing, tax, social aid.
GENEVA_ACTS: tuple[GenevaAct, ...] = (
    GenevaAct(
        "A 2 00", "Cst-GE", "Constitution de la République et canton de Genève"
    ),
    GenevaAct(
        "A 2 08",
        "LIPAD",
        "Loi sur l'information du public, l'accès aux documents et la "
        "protection des données personnelles",
    ),
    GenevaAct(
        "A 2 40", "LREC", "Loi sur la responsabilité de l'Etat et des communes"
    ),
    GenevaAct(
        "B 1 01",
        "LRGC",
        "Loi portant règlement du Grand Conseil de la République et canton "
        "de Genève",
    ),
    GenevaAct(
        "B 5 05",
        "LPAC",
        "Loi générale relative au personnel de l'administration cantonale, "
        "du pouvoir judiciaire et des établissements publics médicaux",
    ),
    GenevaAct(
        "B 5 05.01",
        "RPAC",
        "Règlement d'application de la loi générale relative au personnel de "
        "l'administration cantonale, du pouvoir judiciaire et des "
        "établissements publics médicaux",
    ),
    GenevaAct("B 6 05", "LAC", "Loi sur l'administration des communes"),
    GenevaAct("C 1 10", "LIP", "Loi sur l'instruction publique"),
    GenevaAct("D 3 05", "LCP", "Loi générale sur les contributions publiques"),
    GenevaAct(
        "D 3 08", "LIPP", "Loi sur l'imposition des personnes physiques"
    ),
    GenevaAct("D 3 17", "LPFisc", "Loi de procédure fiscale"),
    GenevaAct(
        "E 1 05",
        "LaCC",
        "Loi d'application du code civil suisse et d'autres lois fédérales "
        "en matière civile",
    ),
    GenevaAct(
        "E 1 05.10",
        "RTFMC",
        "Règlement fixant le tarif des frais en matière civile",
    ),
    GenevaAct("E 2 05", "LOJ", "Loi sur l'organisation judiciaire"),
    GenevaAct(
        "E 2 05.04",
        "RAJ",
        "Règlement sur l'assistance juridique et l'indemnisation des "
        "conseils juridiques et défenseurs d'office en matière civile, "
        "administrative et pénale",
    ),
    GenevaAct(
        "E 3 60",
        "LaLP",
        "Loi d'application de la loi fédérale sur la poursuite pour dettes "
        "et la faillite",
    ),
    GenevaAct("E 4 05", "LPG", "Loi pénale genevoise"),
    GenevaAct(
        "E 4 10",
        "LaCP",
        "Loi d'application du code pénal suisse et d'autres lois fédérales "
        "en matière pénale",
    ),
    GenevaAct(
        "E 4 10.03",
        "RTFMP",
        "Règlement fixant le tarif des frais en matière pénale",
    ),
    GenevaAct("E 5 10", "LPA", "Loi sur la procédure administrative"),
    GenevaAct(
        "E 5 10.03",
        "RFPA",
        "Règlement sur les frais, émoluments et indemnités en procédure "
        "administrative",
    ),
    GenevaAct("E 6 10", "LPAv", "Loi sur la profession d'avocat"),
    GenevaAct("F 1 05", "LPol", "Loi sur la police"),
    GenevaAct(
        "F 1 50.04",
        "RRIP",
        "Règlement sur le régime intérieur de la prison et le statut des "
        "personnes incarcérées",
    ),
    GenevaAct(
        "F 2 10",
        "LaLEtr",
        "Loi d'application de la loi fédérale sur les étrangers",
        aliases=("LaLEI",),
    ),
    GenevaAct(
        "H 1 05",
        "LaLCR",
        "Loi d'application de la législation fédérale sur la circulation "
        "routière",
    ),
    GenevaAct(
        "I 4 05",
        "LGL",
        "Loi générale sur le logement et la protection des locataires",
    ),
    GenevaAct(
        "J 4 04",
        "LASLP",
        "Loi sur l'aide sociale et la lutte contre la précarité",
    ),
    GenevaAct(
        "J 4 10",
        "LaLAVI",
        "Loi d'application de la loi fédérale sur l'aide aux victimes "
        "d'infractions",
    ),
    GenevaAct(
        "J 4 25", "LPCC", "Loi sur les prestations complémentaires cantonales"
    ),
    GenevaAct(
        "L 1 30",
        "LaLAT",
        "Loi d'application de la loi fédérale sur l'aménagement du territoire",
    ),
    GenevaAct(
        "L 5 05",
        "LCI",
        "Loi sur les constructions et les installations diverses",
    ),
    GenevaAct(
        "L 5 20",
        "LDTR",
        "Loi sur les démolitions, transformations et rénovations de maisons "
        "d'habitation (mesures de soutien en faveur des locataires et de "
        "l'emploi)",
    ),
)

_GE_SUFFIX_RE = re.compile(r"[\s./\-]+GE$", re.IGNORECASE)


class GenevaCatalogue:
    """Geneva acts by rsGE number and by abbreviation.

    Abbreviations are looked up case-, dot-, space- and hyphen-insensitively
    (``lacp``, ``LaCP``). ``find(..., marked=True)`` also reads an
    abbreviation written without the canton its official form carries
    (``Cst.`` for ``Cst-GE``), for a designation the caller found followed
    by a Geneva marker.
    """

    def __init__(self, acts: Iterable[GenevaAct]) -> None:
        self.acts: tuple[GenevaAct, ...] = tuple(acts)
        self._by_number: dict[str, GenevaAct] = {}
        self._by_key: dict[str, GenevaAct] = {}
        self._marked: dict[str, GenevaAct] = {}
        for act in self.acts:
            self._by_number.setdefault(act.number, act)
            for abbreviation in act.all_abbreviations:
                self._by_key.setdefault(normalize_act_key(abbreviation), act)
                bare = _GE_SUFFIX_RE.sub("", abbreviation)
                if bare != abbreviation and bare:
                    self._marked.setdefault(normalize_act_key(bare), act)

    def __iter__(self) -> Iterator[GenevaAct]:
        return iter(self.acts)

    def __len__(self) -> int:
        return len(self.acts)

    def by_number(self, number: str) -> GenevaAct | None:
        """The act of an rsGE number, in any accepted spelling."""
        canonical = normalize_rsge_number(number)
        return self._by_number.get(canonical) if canonical else None

    def find(
        self, designation: str, *, marked: bool = False
    ) -> GenevaAct | None:
        """The act an rsGE number or an abbreviation (without canton) names."""
        if not designation or not designation.strip():
            return None
        by_number = self.by_number(designation)
        if by_number is not None:
            return by_number
        key = normalize_act_key(designation)
        found = self._by_key.get(key)
        if found is None and marked:
            found = self._marked.get(key)
        return found


#: The packaged list of every act of the rsGE table (number, abbreviation,
#: title), written by ``scripts/build_rsge_catalogue.py``.
RSGE_ACTS_FILE = "rsge_acts.json"


def rsge_acts_json(acts: Iterable[GenevaAct], source: str) -> str:
    """The text of an rsGE acts file: one act per line, by rsGE number."""
    lines = [
        json.dumps(
            {
                "number": act.number,
                "abbreviation": act.abbreviation,
                "title": act.title,
            },
            ensure_ascii=False,
        )
        for act in sorted(acts, key=lambda act: act.number)
    ]
    body = ",\n    ".join(lines)
    return (
        "{\n"
        f'  "source": {json.dumps(source)},\n'
        f'  "acts": [\n    {body}\n  ]\n'
        "}\n"
    )


def load_rsge_acts(text: str | None = None) -> tuple[GenevaAct, ...]:
    """The acts of an rsGE acts file's ``text`` (default: the packaged
    :data:`RSGE_ACTS_FILE`).

    Raises
    ------
    ValueError
        When the text is not such a file or an act has no rsGE number.
    """
    if text is None:
        text = (
            resources.files("lr_fedlex")
            .joinpath(RSGE_ACTS_FILE)
            .read_text(encoding="utf-8")
        )
    payload = json.loads(text)
    acts = []
    for record in payload.get("acts", []) if isinstance(payload, dict) else []:
        number = normalize_rsge_number(record.get("number"))
        if number is None:
            raise ValueError(f"invalid rsGE act record: {record!r}")
        acts.append(
            GenevaAct(
                number,
                str(record.get("abbreviation") or ""),
                str(record.get("title") or ""),
            )
        )
    return tuple(acts)


def merge_geneva_acts(
    curated: Iterable[GenevaAct], table: Iterable[GenevaAct]
) -> tuple[GenevaAct, ...]:
    """The curated acts (with the table's abbreviation as an alias when it
    differs), then every other act of the table."""
    by_number = {act.number: act for act in table}
    merged = []
    for act in curated:
        listed = by_number.pop(act.number, None)
        if listed and listed.abbreviation not in act.all_abbreviations:
            act = GenevaAct(
                act.number,
                act.abbreviation,
                act.title,
                (*act.aliases, listed.abbreviation),
            )
        merged.append(act)
    return (*merged, *by_number.values())


@functools.lru_cache(maxsize=1)
def geneva_catalogue() -> GenevaCatalogue:
    """Every Geneva act: :data:`GENEVA_ACTS` (with the aliases courts use)
    and every act of the rsGE table (:data:`RSGE_ACTS_FILE`)."""
    return GenevaCatalogue(merge_geneva_acts(GENEVA_ACTS, load_rsge_acts()))


def split_canton(designation: str) -> tuple[str, str | None]:
    """Split a canton marker off an act designation.

    Returns ``(base, canton)``: ``("LPA", "GE")`` for ``LPA/GE``,
    ``LPA-GE``, ``LPA GE``, ``LPA (GE)`` and ``LPA genevoise``;
    ``("LPA", "")`` for a generic marker (``LPA cant.``: the canton of the
    text); ``(designation, None)`` without a marker. Canton codes are read in
    upper case only.
    """
    text = (designation or "").strip()
    code = _CODE_SUFFIX_RE.match(text)
    if code is not None:
        return code.group("base").strip(), code.group("code")
    word = _WORD_SUFFIX_RE.match(text)
    if word is not None:
        canton = _CANTON_WORDS.get(word.group("word").casefold())
        if canton is not None:
            return word.group("base").strip(), canton
    return text, None


def geneva_act_designation(
    designation: str, catalogue: GenevaCatalogue | None = None
) -> GenevaAct | None:
    """The Geneva act a designation names on its own, or ``None``.

    An rsGE number, or an abbreviation of the catalogue followed by a
    Geneva marker (``LPA/GE``, ``Cst./GE``, ``LaCP genevoise``). A bare
    abbreviation names no Geneva act here: only the canton of the text
    makes it one.
    """
    acts = catalogue or geneva_catalogue()
    by_number = acts.by_number(designation)
    if by_number is not None:
        return by_number
    base, canton = split_canton(designation)
    if canton != CANTON:
        return None
    return acts.find(base, marked=True)


def is_geneva_designation(designation: str) -> bool:
    """Whether ``designation`` is an rsGE number or carries a Geneva marker,
    whether or not the catalogue knows the act."""
    if normalize_rsge_number(designation) is not None:
        return True
    _, canton = split_canton(designation)
    return canton == CANTON


def geneva_act_entry(act: GenevaAct) -> str:
    """Fingerprint of what an act's documents copy from its entry.

    Like :func:`lr_fedlex.act_entry`: a new title, abbreviation or alias
    changes it, so the import writes the act again although its text did
    not change.
    """
    payload = json.dumps(
        [act.number, act.abbreviation, act.title, act.aliases, act.url],
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def geneva_article_document(
    act: GenevaAct,
    article: ParsedArticle,
    *,
    version_date: str,
    version_articles: int = 0,
) -> dict[str, Any]:
    """The ``_source`` of one article of a Geneva act.

    The fields of :func:`lr_fedlex.article_document`: ``sr`` is the rsGE
    number, ``lang`` ``fr``, ``url`` the act's page (silgeneve has no
    article anchors) and ``valid_until`` empty (silgeneve publishes the text
    in force only).
    """
    return {
        "sr": act.number,
        "act_abbr": act.abbreviation,
        "act_abbrs": list(act.all_abbreviations),
        "act_title": act.title,
        "act_kind": act.kind,
        "lang": "fr",
        "article": article.article,
        "article_sort": article_sort_key(article.article),
        "heading": article.heading,
        "heading_full": article.heading_full,
        "text": article.text,
        "paragraphs": [
            {
                "number": paragraph.number,
                "text": paragraph.text,
                "letters": [list(letter) for letter in paragraph.letters],
            }
            for paragraph in article.paragraphs
        ],
        "section_path": list(article.section_path),
        "url": act.url,
        "version_date": version_date,
        "valid_until": "",
        "version_articles": version_articles,
        "act_entry": geneva_act_entry(act),
    }
