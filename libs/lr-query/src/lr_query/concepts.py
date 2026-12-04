"""Concept groups: the bridge between a question and a boolean query.

The natural-language conversion asks a language model for the legal
*concepts* of a question, each with its terms in every language the selected
sources publish in (French, German, Italian). This module, which has no
dependency on any model client, writes that prompt, parses the model's JSON
reply and builds the boolean query deterministically in the app's syntax
(:mod:`lr_query.parsing`)::

    (indemnisation OR Entschädigung OR indennità)
    AND ("détention provisoire" OR Untersuchungshaft OR "carcerazione preventiva")

Concepts are joined by ``AND``; the terms of one concept, in every language,
by ``OR``. A term that is not a single plain word (an expression, a term
with an apostrophe or a hyphen, a statutory reference) is quoted, which the
search turns into a phrase query. The model never writes the query itself,
so a reply cannot produce an invalid or unbalanced expression.
"""

from __future__ import annotations

import json
import re

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any

from .parsing import tokenize_expression, validate_expression

__all__ = [
    "LANGUAGES",
    "MAX_CONCEPTS",
    "MAX_TERMS_PER_LANGUAGE",
    "BooleanQuery",
    "Concept",
    "ConceptQueryError",
    "build_boolean_query",
    "concept_prompt",
    "format_term",
    "normalize_languages",
    "parse_concepts",
]

# Languages of the decisions, in the order their terms appear in a group.
LANGUAGES: tuple[str, ...] = ("fr", "de", "it")
# A concept more is one more AND: past four, the query excludes relevant
# decisions more often than it removes noise.
MAX_CONCEPTS = 4
MAX_TERMS_PER_LANGUAGE = 6
# A longer "term" is a sentence, not something a decision repeats verbatim.
MAX_TERM_CHARS = 80

# How the prompt names each language: "rédigées en …", "autre langue que …".
_LANGUAGE_NAMES: dict[str, tuple[str, str]] = {
    "fr": ("en français", "le français"),
    "de": ("en allemand", "l'allemand"),
    "it": ("en italien", "l'italien"),
}
_OPERATORS = frozenset({"AND", "OR", "NOT"})
# Characters that are query syntax (quotes, grouping, boosts) or that the
# search silently drops ("+"); they never belong in a term.
_SYNTAX = re.compile(r"[\"«»“”„‟()\[\]{}~^\\+!<>=|&]")
# The search has no wildcards: « détent* » would look for the word
# « détent », which no decision contains, so such a term is dropped.
_WILDCARD = re.compile(r"[*?]")
# What separates several terms written as one: « divorce, séparation »,
# « prison OR geôle ». A comma inside a number (« 1,5 ») is kept.
_TERM_SEPARATOR = re.compile(
    r"[,;](?=\s|$)|\s(?:AND|OR|NOT)\s", flags=re.IGNORECASE
)
_SPACES = re.compile(r"\s+")
# A single word of letters and digits needs no quotes.
_PLAIN_WORD = re.compile(r"[^\W_]+")
_HAS_WORD = re.compile(r"[^\W_]")
_FENCE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")


class ConceptQueryError(ValueError):
    """The model's reply cannot be turned into a boolean query."""


@dataclass(frozen=True)
class Concept:
    """One legal concept and its terms per language.

    Parameters
    ----------
    label
        Short name of the concept (French), for display only.
    terms
        Terms per language code (``fr``, ``de``, ``it``), cleaned and
        without duplicates.
    """

    label: str
    terms: Mapping[str, tuple[str, ...]] = field(default_factory=dict)


@dataclass(frozen=True)
class BooleanQuery:
    """A boolean query built from concept groups.

    Parameters
    ----------
    query
        The boolean query, valid for :func:`lr_query.process_search_query`.
    concepts
        The concepts it was built from (those left out by
        :func:`build_boolean_query` are not listed).
    languages
        The languages its terms are in.
    """

    query: str
    concepts: tuple[Concept, ...]
    languages: tuple[str, ...]


def normalize_languages(languages: Iterable[str]) -> tuple[str, ...]:
    """Keep the supported languages, deduplicated, in :data:`LANGUAGES` order.

    Parameters
    ----------
    languages
        Language codes, in any order and case.

    Returns
    -------
    tuple[str, ...]
        The codes of :data:`LANGUAGES` that were given.

    Raises
    ------
    ValueError
        When none of the given codes is supported.
    """
    wanted = {str(language).strip().lower() for language in languages}
    kept = tuple(language for language in LANGUAGES if language in wanted)
    if not kept:
        raise ValueError(
            "At least one of the languages " + ", ".join(LANGUAGES) + " is "
            "required."
        )
    return kept


# -- prompt ------------------------------------------------------------------

_EXAMPLES: tuple[tuple[str, list[dict[str, Any]], str], ...] = (
    (
        "Résiliation immédiate du contrat de travail pour justes motifs "
        "selon l'art. 337 CO.",
        [
            {
                "concept": "résiliation immédiate",
                "fr": [
                    "résiliation immédiate",
                    "licenciement immédiat",
                    "congé immédiat",
                ],
                "de": [
                    "fristlose Kündigung",
                    "fristlose Entlassung",
                    "fristlose Auflösung",
                ],
                "it": ["disdetta immediata", "licenziamento immediato"],
            },
            {
                "concept": "justes motifs",
                "fr": ["justes motifs", "juste motif"],
                "de": ["wichtigen Gründen", "wichtiger Grund"],
                "it": ["cause gravi", "causa grave"],
            },
            {
                "concept": "art. 337 CO",
                "fr": ["337 CO"],
                "de": ["337 OR"],
                "it": ["337 CO"],
            },
        ],
        "",
    ),
    (
        "Vice du consentement lors d'un contrat de vente immobilière.",
        [
            {
                "concept": "vice du consentement",
                "fr": [
                    "vice du consentement",
                    "erreur essentielle",
                    "dol",
                    "crainte fondée",
                ],
                "de": [
                    "Willensmangel",
                    "Grundlagenirrtum",
                    "absichtliche Täuschung",
                    "Furchterregung",
                ],
                "it": [
                    "vizio del consenso",
                    "errore essenziale",
                    "dolo",
                    "timore fondato",
                ],
            },
            {
                "concept": "vente immobilière",
                "fr": ["vente immobilière", "vente d'immeubles"],
                "de": ["Grundstückkauf", "Grundstückskauf"],
                "it": ["compravendita immobiliare", "compravendita di fondi"],
            },
        ],
        "",
    ),
    (
        "Divorce avec partage des biens, sans faute grave reconnue.",
        [
            {
                "concept": "divorce",
                "fr": ["divorce"],
                "de": ["Scheidung", "Ehescheidung"],
                "it": ["divorzio"],
            },
            {
                "concept": "liquidation du régime matrimonial",
                "fr": [
                    "liquidation du régime matrimonial",
                    "partage des biens",
                    "régime matrimonial",
                ],
                "de": [
                    "güterrechtliche Auseinandersetzung",
                    "Güterrecht",
                ],
                "it": [
                    "liquidazione del regime dei beni",
                    "regime dei beni",
                ],
            },
        ],
        "« sans faute grave » est une exclusion : elle est ignorée.",
    ),
)

_PROMPT = """\
# Rôle

Tu es un expert en recherche d'information juridique appliquée à la \
jurisprudence suisse. À partir d'une question en langage naturel (en \
français, en allemand ou en italien), tu identifies les concepts juridiques \
qui serviront à construire une requête booléenne pour retrouver les décisions \
pertinentes.

# Langues

Les décisions recherchées sont rédigées {written_in}. Pour chaque concept, \
donne ses termes dans {each_language} : d'abord le terme légal (celui des lois \
fédérales et de la jurisprudence du Tribunal fédéral dans cette langue), puis \
ses synonymes usuels. N'écris jamais de terme en anglais, ni dans une autre \
langue que {languages}.

# Principe directeur

La requête doit refléter le **sens juridique** de la question, pas sa \
formulation littérale : assez large pour capter les variantes terminologiques \
des juges suisses, assez ciblée pour exclure le bruit.

# Règles

1. Identifie **2 à 4 concepts juridiques distincts et indépendants**, chacun \
étant un aspect différent de la question. Les concepts sont combinés par AND : \
un concept de trop exclut des décisions pertinentes.
2. Dans un concept, ne mets que des **synonymes purs et des traductions** du \
même concept (combinés par OR). Ne mélange jamais deux concepts dans un même \
terme ni dans un même concept : « responsabilité médicale faute » est \
interdit, ce sont deux concepts (« responsabilité médicale », « faute »).
3. **2 à 5 termes par langue** : formulations synonymes, variantes nominales \
ou adjectivales, termes techniques du CO, CC, CP, CPP, CPC, LP, LPGA, etc.
4. Un terme est un mot ou une expression figée tel qu'il apparaît dans les \
décisions (« détention provisoire », « Untersuchungshaft », « carcerazione \
preventiva »). Pas d'opérateurs (AND, OR, NOT), de guillemets, de parenthèses \
ni de jokers (* ?) dans les termes.
5. Ignore les détails personnels et factuels (âge, nombre d'enfants, \
profession, nationalité, montants, durées, noms propres), sauf s'ils sont un \
élément constitutif d'une infraction ou un critère juridique.
6. Ignore les exclusions (« sans », « hors », « sauf », « à l'exclusion de ») : \
ne les exprime pas.
7. Évite les termes trop génériques (« droit », « loi », « juge », « affaire », \
« décision ») sauf dans une expression figée (« droit d'auteur », « juge de \
paix »).
8. Références : n'inclus un article de loi que si la question le cite \
expressément, comme un concept à part, avec l'abréviation de la loi dans \
chaque langue (« 429 CPP », « 429 StPO », « 429 CPP »). N'invente aucune \
référence.

# Format de la réponse

Réponds uniquement avec un objet JSON, sans texte autour ni bloc de code, \
avec exactement les clés de langue {keys} pour chaque concept :

{shape}

# Exemples

{examples}
"""


def _example_concepts(
    concepts: list[dict[str, Any]], languages: Sequence[str]
) -> dict[str, Any]:
    return {
        "concepts": [
            {"concept": concept["concept"]}
            | {language: concept[language] for language in languages}
            for concept in concepts
        ]
    }


def _enumerate(items: Iterable[str]) -> str:
    names = list(items)
    return (
        names[0]
        if len(names) == 1
        else ", ".join(names[:-1]) + " et " + names[-1]
    )


def concept_prompt(languages: Iterable[str]) -> str:
    """The system prompt asking for concept groups in ``languages``.

    Parameters
    ----------
    languages
        Languages of the decisions to find (see :func:`normalize_languages`).

    Returns
    -------
    str
        The prompt; its JSON shape and examples carry exactly these
        languages.
    """
    codes = normalize_languages(languages)
    each_language = (
        "cette langue" if len(codes) == 1 else "chacune de ces langues"
    )
    shape = json.dumps(
        {
            "concepts": [
                {"concept": "<nom court du concept, en français>"}
                | {code: [f"<terme {code}>", "..."] for code in codes}
            ]
        },
        ensure_ascii=False,
    )
    examples = "\n\n".join(
        f"Question : {question}\nRéponse : "
        + json.dumps(_example_concepts(concepts, codes), ensure_ascii=False)
        + (f"\nNote : {note}" if note else "")
        for question, concepts, note in _EXAMPLES
    )
    return _PROMPT.format(
        written_in=_enumerate(_LANGUAGE_NAMES[code][0] for code in codes),
        languages=_enumerate(_LANGUAGE_NAMES[code][1] for code in codes),
        each_language=each_language,
        keys=", ".join(f'"{code}"' for code in codes),
        shape=shape,
        examples=examples,
    )


# -- reply -------------------------------------------------------------------


def _clean_term(value: str) -> str:
    """A term without query syntax, typographic apostrophes or extra spaces.

    ``""`` when nothing usable is left, or when the term has a wildcard.
    """
    if _WILDCARD.search(value):
        return ""
    term = _SYNTAX.sub(" ", value.replace("\u2019", "'"))
    term = _SPACES.sub(" ", term).strip(" ,;:-'")
    if len(term) > MAX_TERM_CHARS or len(term) < 2:
        return ""
    return term if _HAS_WORD.search(term) else ""


def _terms(value: Any) -> list[str]:
    values = [value] if isinstance(value, str) else value
    if not isinstance(values, list):
        return []
    terms: list[str] = []
    seen: set[str] = set()
    for item in values:
        if not isinstance(item, str):
            continue
        for part in _TERM_SEPARATOR.split(item):
            term = _clean_term(part)
            if term and term.casefold() not in seen:
                seen.add(term.casefold())
                terms.append(term)
    return terms


def _concept_items(reply: str) -> list[Any]:
    """The list of concepts in a reply: ``{"concepts": [...]}`` or ``[...]``.

    The reply may be fenced or surrounded by text; the whole text, then
    its outermost ``{...}`` and ``[...]`` are tried in turn.
    """
    text = _FENCE.sub("", reply.strip())
    candidates = [text]
    for opening, closing in (("{", "}"), ("[", "]")):
        start, end = text.find(opening), text.rfind(closing)
        if 0 <= start < end:
            candidates.append(text[start : end + 1])
    is_json = False
    for candidate in candidates:
        try:
            data = json.loads(candidate)
        except (json.JSONDecodeError, RecursionError):
            continue
        is_json = True
        items = data.get("concepts") if isinstance(data, dict) else data
        if isinstance(items, list):
            return items
    if not is_json:
        raise ConceptQueryError("The model's reply is not valid JSON.")
    raise ConceptQueryError("The model's reply has no list of concepts.")


def parse_concepts(reply: str, languages: Iterable[str]) -> list[Concept]:
    """Read the concept groups of a model reply.

    Accepts the JSON object the prompt asks for, also wrapped in a code
    fence or surrounded by text, or a bare list of concepts. Terms in other
    languages, non-string terms and concepts without any term in
    ``languages`` are dropped; terms are cleaned of query syntax and
    deduplicated (case-insensitively) per language.

    Parameters
    ----------
    reply
        The model's reply.
    languages
        Languages to keep (see :func:`normalize_languages`).

    Returns
    -------
    list[Concept]
        The concepts, in the reply's order.

    Raises
    ------
    ConceptQueryError
        When the reply is not JSON, has no list of concepts, or no concept
        has a term in ``languages``.
    """
    codes = normalize_languages(languages)
    concepts: list[Concept] = []
    for item in _concept_items(reply):
        if not isinstance(item, dict):
            continue
        terms = {
            code: tuple(found)
            for code in codes
            if (found := _terms(item.get(code)))
        }
        if terms:
            label = item.get("concept")
            concepts.append(
                Concept(
                    label=label.strip() if isinstance(label, str) else "",
                    terms=terms,
                )
            )
    if not concepts:
        raise ConceptQueryError(
            "The model's reply has no concept with terms in "
            + ", ".join(codes)
            + "."
        )
    return concepts


# -- query -------------------------------------------------------------------


def format_term(term: str) -> str:
    """A term as a query subject: bare when a plain word, else quoted.

    Parameters
    ----------
    term
        A cleaned term (no double quotes).

    Returns
    -------
    str
        ``term`` unchanged when it is a single word of letters and digits
        and not an operator, otherwise ``"term"`` (a phrase).
    """
    if _PLAIN_WORD.fullmatch(term) and term.upper() not in _OPERATORS:
        return term
    return f'"{term}"'


def build_boolean_query(
    concepts: Sequence[Concept], languages: Iterable[str]
) -> BooleanQuery:
    """Build the boolean query of ``concepts``.

    Concepts are joined by ``AND`` (at most :data:`MAX_CONCEPTS`, in their
    order), the terms of each concept by ``OR``, language by language in
    :data:`LANGUAGES` order (at most :data:`MAX_TERMS_PER_LANGUAGE` per
    language). A term already in the group (in any language) and a group
    with the same terms as an earlier one are left out.

    Parameters
    ----------
    concepts
        Concepts with cleaned terms (see :func:`parse_concepts`).
    languages
        Languages whose terms are used.

    Returns
    -------
    BooleanQuery
        The query, e.g. ``(a OR "b c") AND d``, with the concepts it kept
        and its languages.

    Raises
    ------
    ConceptQueryError
        When no concept has a term in ``languages``, or the query does not
        pass :func:`lr_query.validate_expression`.
    """
    codes = normalize_languages(languages)
    groups: list[str] = []
    kept: list[Concept] = []
    seen_groups: set[frozenset[str]] = set()
    for concept in concepts:
        if len(groups) == MAX_CONCEPTS:
            break
        subjects: list[str] = []
        seen: set[str] = set()
        for code in codes:
            for term in concept.terms.get(code, ())[:MAX_TERMS_PER_LANGUAGE]:
                if term.casefold() not in seen:
                    seen.add(term.casefold())
                    subjects.append(format_term(term))
        if not subjects or frozenset(seen) in seen_groups:
            continue
        seen_groups.add(frozenset(seen))
        kept.append(concept)
        groups.append(
            subjects[0]
            if len(subjects) == 1
            else "(" + " OR ".join(subjects) + ")"
        )
    if not groups:
        raise ConceptQueryError(
            "No concept has a term in " + ", ".join(codes) + "."
        )
    query = " AND ".join(groups)
    valid, error = validate_expression(tokenize_expression(query))
    if not valid:
        raise ConceptQueryError(f"The generated query is invalid: {error}")
    return BooleanQuery(query=query, concepts=tuple(kept), languages=codes)
