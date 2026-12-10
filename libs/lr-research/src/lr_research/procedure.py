"""The forum's procedural provisions, requested whatever the planner listed.

A memo that names the claim but not how and when to raise it, or the remedy
and its time limit, is of little use to a litigator, and the planner often
forgets the procedural articles. When the plan's provisions show the area of
law, the articles that govern raising the claim, the remedies, their time
limits, limitation and waiver in that area are added to the issue that deals
with the procedure (or the last one). They are retrieved like the planner's
own, and keep their place when the statutes are capped
(:func:`lr_research.statutes.resolve_statutes`): the planner's references of
the procedure issue come last in the round, and the cap cut the remedies'
time limits. The memo drops every article it does not cite, so an article
added here and not used costs nothing.
"""

from __future__ import annotations

import re

from dataclasses import dataclass

from .i18n import t
from .model import Plan, PlannedBasis, PlannedIssue
from .references import parse_reference, same_act
from .text import fold

# Acts in the memo language: (fr, de, it, en).
_ACT_NAMES: dict[str, dict[str, str]] = {
    "CPP": {"fr": "CPP", "de": "StPO", "it": "CPP", "en": "CPP"},
    "LTF": {"fr": "LTF", "de": "BGG", "it": "LTF", "en": "LTF"},
    "CO": {"fr": "CO", "de": "OR", "it": "CO", "en": "CO"},
    "CPC": {"fr": "CPC", "de": "ZPO", "it": "CPC", "en": "CPC"},
}
_ARTICLE_WORD = {"fr": "art.", "de": "Art.", "it": "art.", "en": "art."}


@dataclass(frozen=True, slots=True)
class Supplement:
    """The procedural articles of one area, and what shows the area: a
    provision of ``act`` whose article number is in ``articles``."""

    act: str
    articles: range
    provisions: tuple[tuple[str, str], ...]
    why: str  # i18n key: the articles' relevance in the memo
    # A plan showing that these provisions do not govern (public-law
    # employment is not heard under the CPC): searched in the folded text,
    # and ``excluded_by_written`` in the text as written (case kept).
    excluded_by: re.Pattern[str] | None = None
    excluded_by_written: re.Pattern[str] | None = None
    # A plan that must show this (folded text), or the area is not enough.
    only_if: re.Pattern[str] | None = None


SUPPLEMENTS: tuple[Supplement, ...] = (
    # Compensation of the accused (art. 429-431 CPP): the claim is raised
    # before the end of the investigation (art. 318), decided with the
    # judgment or the discontinuance, challenged by appeal (art. 399) or
    # objection (art. 396), then before the Federal Court (art. 100 LTF);
    # no court holidays in criminal procedure (art. 89 al. 2), court
    # holidays before the Federal Court (art. 46 LTF).
    Supplement(
        act="CPP",
        articles=range(429, 437),
        provisions=(
            ("CPP", "318"),
            ("CPP", "396"),
            ("CPP", "399"),
            ("CPP", "89"),
            ("CPP", "429"),
            ("CPP", "430"),
            ("CPP", "431"),
            ("LTF", "100"),
            ("LTF", "46"),
        ),
        why="procedure.why.criminal_compensation",
    ),
    # Compensation for detention: when it begins and ends (art. 220 CPP)
    # sets the days to count.
    Supplement(
        act="CPP",
        articles=range(429, 437),
        provisions=(("CPP", "220"),),
        why="procedure.why.detention",
        only_if=re.compile(
            r"\b(?:detentions?|detenu\w*|incarcer\w*|emprisonn\w*|haft"
            r"|(?:untersuchungs|sicherheits|ausschaffungs)haft"
            r"|haftentschadigung\w*|inhaftier\w*|detenzione|carcerazione"
            r"|custody|remand)\b"
        ),
    ),
    # Employment contract (art. 319-362 CO): conciliation and simplified
    # procedure, free of costs up to the threshold (art. 113, 114, 209, 243
    # CPC), limitation (art. 128 CO), objection to an abusive dismissal
    # (art. 336b CO), claims due at the end of the contract (art. 339 CO),
    # no waiver (art. 341 CO), appeal threshold (art. 74 LTF); court
    # holidays (art. 145 CPC, art. 46 LTF).
    Supplement(
        act="CO",
        articles=range(319, 363),
        provisions=(
            ("CPC", "113"),
            ("CPC", "114"),
            ("CPC", "209"),
            ("CPC", "243"),
            ("CPC", "145"),
            ("CO", "128"),
            ("CO", "336b"),
            ("CO", "339"),
            ("CO", "341"),
            ("LTF", "74"),
            ("LTF", "46"),
        ),
        why="procedure.why.employment",
        excluded_by=re.compile(
            r"\b(?:LPers|BPG|LPAC|personalgesetz\w*"
            r"|personalrecht\w*|personalverordnung|loi sur le personnel"
            r"|statut du personnel|legge sul personale|LORD|fonctionnaires?"
            r"|beamt\w*|staatspersonal|offentlich-rechtlich\w*"
            r"|impiegat\w* pubblic\w*|dipendent\w* pubblic\w*"
            r"|(?:public|civil) servants?)\b",
            re.IGNORECASE,
        ),
        # « § 18 PG », « Art. 12 lit. a PG », « nach dem PG »: the staff
        # act, written in capitals, not a company (« PG AG »).
        excluded_by_written=re.compile(
            r"\bPG\b(?!\s*(?:AG|SA|GmbH|S[aà]rl|Ltd|Inc|KG|Holding|&))"
        ),
    ),
)

# An issue about the procedure: « Quelle procédure suivre ? », « Welche
# Rechtsmittel und Fristen gelten? », « Wo ist zu klagen? ». Not « fristlose
# Entlassung », not the end of a contract (« termine »), not a notice period
# (« délai de congé »), not a claim on the merits (« Ist die Klage auf
# Lohnersatz begründet? »), a liability (« für den Schaden zuständig ») or a
# phone call (« appel téléphonique »).
_PROCEDURE_WORDS = re.compile(
    r"\b(?:proc[ée]dures?|recours|appel(?!\s+t[ée]l[ée]phonique)"
    r"|voies? de droit"
    r"|d[ée]lais?(?! de (?:cong[ée]|r[ée]siliation|pr[ée]avis|carence"
    r"|protection)| d'attente)|prescription|verfahren\w*|rechtsmittel\w*"
    r"|frist(?:en)?|zu\s+klagen|geklagt\w*|einklag\w*|klage(?:frist|weg)\w*"
    r"|verj[äa]hrung|zust[äa]ndigkeit\w*|(?:gericht|beh[öo]rde|instanz)\w*\s+"
    r"(?:ist\s+)?zust[äa]ndig\w*|zust[äa]ndig\w*\s+(?:gericht|beh[öo]rde|instanz)\w*"
    r"|procedura|ricors[oi]"
    r"|rimedi|termini(?! di (?:disdetta|preavviso))|termine (?:di|per) "
    r"(?:ricorso|ricorrere|impugnazione|appello)|prescrizione|procedures?"
    r"|remed(?:y|ies)|appeals?|time[- ]limits?|limitation)\b",
    re.IGNORECASE,
)
_NUMBER_RE = re.compile(r"^(\d+)")


def _article_number(article: str) -> int | None:
    match = _NUMBER_RE.match(article or "")
    return int(match.group(1)) if match else None


def _shows_area(issue: PlannedIssue, supplement: Supplement) -> bool:
    for basis in issue.bases:
        reference = parse_reference(basis.reference)
        if reference is None or not same_act(reference.act, supplement.act):
            continue
        number = _article_number(reference.article)
        if number is not None and number in supplement.articles:
            return True
    return False


def _listed(plan: Plan, act: str, article: str) -> bool:
    for issue in plan.issues:
        for basis in issue.bases:
            reference = parse_reference(basis.reference)
            if (
                reference is not None
                and same_act(reference.act, act)
                and reference.article.lower() == article.lower()
            ):
                return True
    return False


def _target(plan: Plan) -> PlannedIssue:
    """The issue on the procedure, else the last one."""
    for issue in plan.issues:
        if _PROCEDURE_WORDS.search(issue.question):
            return issue
    return plan.issues[-1]


# The articles saying whether court holidays suspend the time limits of
# their code, by SR number: art. 89 CPP (none in criminal procedure), art.
# 145 CPC and art. 46 LTF (when time limits do not run).
HOLIDAY_ARTICLES: frozenset[tuple[str, str]] = frozenset(
    {("312.0", "89"), ("272", "145"), ("173.110", "46")}
)


def add_procedural_bases(plan: Plan) -> list[str]:
    """Add the forum's procedural articles to ``plan``, in place.

    Returns the references added (``art. 396 CPP``…), in the memo
    language's form.
    """
    if not plan.issues:
        return []
    language = plan.language
    added: list[str] = []
    told = " ".join(
        [
            plan.facts,
            *(i.question for i in plan.issues),
            *(b.reference for i in plan.issues for b in i.bases),
        ]
    )
    for supplement in SUPPLEMENTS:
        if not any(_shows_area(i, supplement) for i in plan.issues):
            continue
        if supplement.only_if and not supplement.only_if.search(fold(told)):
            continue
        if (
            supplement.excluded_by
            and supplement.excluded_by.search(fold(told))
        ) or (
            supplement.excluded_by_written
            and supplement.excluded_by_written.search(told)
        ):
            continue
        target = _target(plan)
        why = t(supplement.why, language)
        for act, article in supplement.provisions:
            if _listed(plan, act, article):
                continue
            name = _ACT_NAMES[act].get(language, act)
            reference = (
                f"{_ARTICLE_WORD.get(language, 'art.')} {article} {name}"
            )
            target.bases.append(PlannedBasis(reference, why, added=True))
            added.append(reference)
    return added
