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

Two rules of substance are requested the same way: the rate of interest the
law sets (art. 73 CO) when an issue asks which interest to claim on a sum,
with default interest (art. 104 CO) when it asks about that, and the
Convention articles the plan's searches of the European Court's case law
target (art. 5 § 5 ECHR). Every article requested, procedural or not, is
kept on top of the cap: it takes no place of the planner's other references.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, replace

from lr_fedlex.catalogue import find_act

from .i18n import t
from .model import Plan, PlannedBasis, PlannedIssue
from .references import (
    canonical_act,
    find_references,
    parse_reference,
    same_act,
)
from .text import fold

# Acts in the memo language: (fr, de, it, en).
_ACT_NAMES: dict[str, dict[str, str]] = {
    "CPP": {"fr": "CPP", "de": "StPO", "it": "CPP", "en": "CPP"},
    "LTF": {"fr": "LTF", "de": "BGG", "it": "LTF", "en": "LTF"},
    "CO": {"fr": "CO", "de": "OR", "it": "CO", "en": "CO"},
    "CPC": {"fr": "CPC", "de": "ZPO", "it": "CPC", "en": "CPC"},
    "CEDH": {"fr": "CEDH", "de": "EMRK", "it": "CEDU", "en": "ECHR"},
    "LP": {"fr": "LP", "de": "SchKG", "it": "LEF", "en": "DEBA"},
    "LPGA": {"fr": "LPGA", "de": "ATSG", "it": "LPGA", "en": "ATSG"},
    "PA": {"fr": "PA", "de": "VwVG", "it": "PA", "en": "APA"},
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
    # A plan that must show this (folded text), or the area is not enough;
    # with ``bases_enough``, that many distinct articles of the area the
    # planner listed itself, but for ``weak_articles``, are enough too.
    only_if: re.Pattern[str] | None = None
    bases_enough: int = 0
    weak_articles: frozenset[str] = frozenset()
    # i18n key of the query that finds, in the forum canton's law, the
    # court that hears the area's claims and the remedies against it
    # (:func:`forum_court_queries`).
    court_query: str = ""


# Public-law employment, not heard under the CPC: searched in the folded
# text of the plan.
_PUBLIC_STAFF_RE = re.compile(
    r"\b(?:LPers|BPG|LPAC|personalgesetz\w*"
    r"|personalrecht\w*|personalverordnung|loi sur le personnel"
    r"|statut du personnel|legge sul personale|LORD|fonctionnaires?"
    r"|beamt\w*|staatspersonal|offentlich-rechtlich\w*"
    r"|impiegat\w* pubblic\w*|dipendent\w* pubblic\w*"
    r"|(?:public|civil) servants?)\b",
    re.IGNORECASE,
)
# « § 18 PG », « Art. 12 lit. a PG », « nach dem PG »: the staff act,
# written in capitals, not a company (« PG AG »).
_STAFF_ACT_RE = re.compile(
    r"\bPG\b(?!\s*(?:AG|SA|GmbH|S[aà]rl|Ltd|Inc|KG|Holding|&))"
)
# A dismissal (folded text): « licenciement », « licenciée », « congé
# abusif », « délai de congé », « résiliation immédiate », « Kündigung »,
# « fristlos entlassen », « licenziamento », « disdetta », « dismissal ».
# Not leave (« jours de congé », « congé maternité »), a lease alone (the
# area is the employment contract), nor an appeal dismissed.
_DISMISSAL_RE = re.compile(
    r"\b(?:licenci\w*|renvoi\s+(?:avec\s+effet\s+)?immediat"
    r"|resiliation\s+(?:immediate|avec\s+effet\s+immediat|abusive|ordinaire"
    r"|en\s+temps\s+inopportun|du\s+contrat\s+de\s+travail"
    r"|des\s+rapports\s+de\s+travail)"
    r"|conges?(?:[\s-]+[\w-]+){0,2}?[\s-]+(?:abusifs?|immediats?|ordinaires?"
    r"|donnes?|notifies?|signifies?|represailles|en\s+temps\s+inopportun)"
    r"|(?:contester|opposition\s+au|donner|donne|recevoir|recu|notifier"
    r"|notifie|signifier|signifie)\s+(?:le\s+|son\s+|un\s+|du\s+|au\s+"
    r"|leur\s+)?conge\b|delais?\s+de\s+conge"
    r"|\w*kundigung\w*|gekundigt\w*|kundig(?:t|te|ten|en)\b|entlassung\w*"
    r"|entlassen\w*|fristlos\w*"
    r"|licenzia\w*|disdett\w*"
    r"|dismissal(?!\s+of\s+(?:the\s+|an?\s+|his\s+|her\s+)?(?:appeal|claim"
    r"|action|case|complaint|application|charges?|proceedings|request))"
    r"|unfair(?:ly)?\s+dismiss\w*|fired|laid\s+off|notice\s+of\s+termination"
    r"|termination\s+of\s+(?:the\s+|his\s+|her\s+|their\s+)?employment)"
)
# A claim under an employment contract (folded text): a dismissal, wages
# owed, overtime, holidays, a work certificate, a bonus. Not wages lost to
# an accident (« perte de salaire », « Lohnausfall »: a head of damage), the
# employer's continued pay (art. 324a CO) or its handling of an employee's
# data (art. 328b CO), nor a pending labour dispute named in passing.
_EMPLOYMENT_CLAIM_RE = re.compile(
    _DISMISSAL_RE.pattern
    + r"|\b(?:salaires?\s+(?:impaye|dus?\b|non\s+(?:paye|verse)|arriere"
    r"|en\s+souffrance)\w*|arrieres?\s+de\s+salaires?"
    r"|creances?\s+(?:de\s+salaires?|salariales?)|heures\s+supplementaires"
    r"|travail\s+supplementaire|certificat\s+de\s+travail|gratification\w*"
    r"|indemnite\s+(?:de\s+depart|de\s+vacances|pour\s+(?:licenciement|conge"
    r"|resiliation))|vacances\s+(?:non\s+prises|impayees)"
    r"|lohnforderung\w*|ausstehende[nrms]?\s+(?:lohn|gehalt|salar)\w*"
    r"|lohnruckstand\w*|lohnersatz\w*|uberstunden\w*|uberzeit\w*"
    r"|arbeitszeugnis\w*|ferienlohn\w*|ferienanspruch\w*|gratifikation\w*"
    r"|arbeitsrechtlich\w*\s+(?:forderung|anspruch|anspruche|klage"
    r"|streitigkeit)\w*"
    r"|salari\w*\s+(?:non\s+pagat|arretrat|dovut|impagat)\w*"
    r"|credit\w*\s+salarial\w*|ore\s+straordinarie|lavoro\s+straordinario"
    r"|certificato\s+di\s+lavoro|gratifica\w*"
    r"|unpaid\s+(?:wages?|salary|overtime)|wage\s+claims?|overtime|back\s+pay"
    r"|employment\s+(?:claims?|disputes?)|certificate\s+of\s+employment)"
)
# The employment articles that do not show an employment claim: the
# employer's continued pay (an accident victim's lost wages) and its
# handling of an employee's data.
_EMPLOYMENT_WEAK = frozenset({"324a", "328b"})


SUPPLEMENTS: tuple[Supplement, ...] = (
    # Compensation of the accused (art. 429-431 CPP): the claim is raised
    # before the end of the investigation (art. 318), decided with the
    # judgment or the discontinuance, challenged by appeal (art. 399) or by
    # objection to a discontinuance (art. 393 al. 1 let. a, 396), then
    # before the Federal Court (art. 100 LTF); no court holidays in
    # criminal procedure (art. 89 al. 2), court holidays before the Federal
    # Court (art. 46 LTF).
    Supplement(
        act="CPP",
        articles=range(429, 437),
        provisions=(
            ("CPP", "318"),
            ("CPP", "393"),
            ("CPP", "396"),
            ("CPP", "399"),
            ("CPP", "89"),
            ("CPP", "429"),
            ("CPP", "430"),
            ("CPP", "431"),
            # The claims' own limitation: ten years.
            ("CPP", "435"),
            ("LTF", "100"),
            ("LTF", "46"),
        ),
        why="procedure.why.criminal_compensation",
        court_query="procedure.court.criminal",
    ),
    # The costs decided before the compensation: costs charged to an
    # acquitted accused who caused the proceedings (art. 426 al. 2) in
    # principle exclude compensation (ATF 137 IV 352 consid. 2.4.2), and
    # costs are set off against it (art. 442 al. 4). Research 53 named
    # neither, though they are the claim's main risk.
    Supplement(
        act="CPP",
        articles=range(429, 437),
        provisions=(("CPP", "426"), ("CPP", "442")),
        why="procedure.why.costs",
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
    # Objection to an abusive dismissal and its time limits (art. 336b
    # CO), when the plan speaks of a dismissal: research rep36/G8, a fall
    # on an icy staircase whose plan cited art. 324a OR, stated the
    # objection to a dismissal with its 180-day forfeiture.
    Supplement(
        act="CO",
        articles=range(319, 363),
        provisions=(("CO", "336b"),),
        why="procedure.why.dismissal",
        excluded_by=_PUBLIC_STAFF_RE,
        excluded_by_written=_STAFF_ACT_RE,
        only_if=_DISMISSAL_RE,
    ),
    # Employment contract (art. 319-362 CO), when the plan shows a claim
    # under it (its words, or two articles of the contract the planner
    # listed other than art. 324a and 328b CO): conciliation and
    # simplified procedure, free of costs up to the threshold (art. 113,
    # 114, 209, 243 CPC), limitation (art. 128 CO), claims due at the end
    # of the contract (art. 339 CO), no waiver (art. 341 CO), appeal
    # threshold (art. 74 LTF); court holidays (art. 145 CPC, art. 46 LTF).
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
            ("CO", "339"),
            ("CO", "341"),
            ("LTF", "74"),
            ("LTF", "46"),
        ),
        why="procedure.why.employment",
        excluded_by=_PUBLIC_STAFF_RE,
        excluded_by_written=_STAFF_ACT_RE,
        only_if=_EMPLOYMENT_CLAIM_RE,
        bases_enough=2,
        weak_articles=_EMPLOYMENT_WEAK,
        court_query="procedure.court.employment",
    ),
    # The remedies against the first-instance judgment of an employment
    # claim and their time limits: appeal or objection (art. 308, 319 CPC),
    # 30 days, 10 in summary procedure (art. 311, 321 CPC), then the
    # Federal Court within 30 days (art. 100 LTF). Research 217 (an abusive
    # dismissal) left the cantonal remedies and every time limit after the
    # judgment « à confirmer ».
    Supplement(
        act="CO",
        articles=range(319, 363),
        provisions=(
            ("CPC", "308"),
            ("CPC", "311"),
            ("CPC", "319"),
            ("CPC", "321"),
            ("LTF", "100"),
        ),
        why="procedure.why.civil_remedies",
        excluded_by=_PUBLIC_STAFF_RE,
        excluded_by_written=_STAFF_ACT_RE,
        only_if=_EMPLOYMENT_CLAIM_RE,
        bases_enough=2,
        weak_articles=_EMPLOYMENT_WEAK,
    ),
    # A lease: conciliation comes first and is free of costs (art. 113 al. 2
    # let. c CPC), the authority may propose a judgment (art. 210), the
    # simplified procedure applies (art. 243), and most cantons have a
    # tenancy court of their own (LJB/VD, LOJ/GE), which « tribunal de
    # première instance » does not find.
    Supplement(
        act="CO",
        articles=range(253, 305),
        provisions=(
            ("CPC", "113"),
            ("CPC", "200"),
            ("CPC", "210"),
            ("CPC", "243"),
        ),
        why="procedure.why.tenancy",
        court_query="procedure.court.tenancy",
    ),
)


@dataclass(frozen=True, slots=True)
class Family:
    """The procedure of one branch of law: how a claim is brought, the
    remedies and their time limits, the court holidays, the appeal to the
    Federal Court. ``cantonal_provisions``: those requested instead when
    the forum is a canton whose own procedure act governs before its
    authorities (an administrative decision of a canton is challenged
    under the canton's act, not the PA); its articles on the competent
    authority and the time limit are searched in the canton's law
    (:func:`forum_court_queries`)."""

    name: str
    provisions: tuple[tuple[str, str], ...]
    why: str
    court_query: str
    cantonal_provisions: tuple[tuple[str, str], ...] | None = None


# Every claim falls under one of the procedures of Swiss law, which the
# classified compilation (RS) orders by branch: civil law and civil
# procedure (RS 2), debt enforcement (RS 281), criminal law (RS 3), social
# insurance (RS 83), the rest of public law. Each family's provisions are
# the ones every claim of the branch meets, whatever its area: research 217
# (a dismissal) lacked art. 62 CPC (the claim is brought when conciliation
# is requested, which meets the 180 days of art. 336b CO), and areas without
# a supplement (a lease, a family, a debt, an administrative decision) got
# no remedy and no time limit at all.
FAMILIES: dict[str, Family] = {
    "civil": Family(
        "civil",
        (
            ("CPC", "62"),
            ("CPC", "197"),
            ("CPC", "209"),
            ("CPC", "308"),
            ("CPC", "311"),
            ("CPC", "319"),
            ("CPC", "321"),
            ("CPC", "145"),
            ("LTF", "72"),
            ("LTF", "74"),
            ("LTF", "100"),
            ("LTF", "46"),
        ),
        "procedure.why.family.civil",
        "procedure.court.civil",
    ),
    "enforcement": Family(
        "enforcement",
        (
            ("LP", "17"),
            ("LP", "56"),
            ("LP", "74"),
            ("LP", "80"),
            ("LP", "82"),
            ("CPC", "251"),
            ("CPC", "319"),
            ("CPC", "321"),
            ("LTF", "72"),
            ("LTF", "100"),
        ),
        "procedure.why.family.enforcement",
        "procedure.court.enforcement",
    ),
    "criminal": Family(
        "criminal",
        (
            ("CPP", "382"),
            ("CPP", "393"),
            ("CPP", "396"),
            ("CPP", "398"),
            ("CPP", "399"),
            ("CPP", "89"),
            ("LTF", "78"),
            ("LTF", "100"),
            ("LTF", "46"),
        ),
        "procedure.why.family.criminal",
        "procedure.court.criminal",
    ),
    "social": Family(
        "social",
        (
            ("LPGA", "52"),
            ("LPGA", "56"),
            ("LPGA", "60"),
            ("LPGA", "38"),
            ("LTF", "82"),
            ("LTF", "100"),
            ("LTF", "46"),
        ),
        "procedure.why.family.social",
        "procedure.court.social",
    ),
    "administrative": Family(
        "administrative",
        (
            ("PA", "44"),
            ("PA", "48"),
            ("PA", "50"),
            ("PA", "22a"),
            ("LTF", "82"),
            ("LTF", "86"),
            ("LTF", "89"),
            ("LTF", "100"),
            ("LTF", "46"),
        ),
        "procedure.why.family.administrative",
        "procedure.court.administrative",
        cantonal_provisions=(
            ("LTF", "82"),
            ("LTF", "86"),
            ("LTF", "89"),
            ("LTF", "100"),
            ("LTF", "46"),
        ),
    ),
}
# Ties between families go to the one first here: a criminal case cites
# the civil law of damages (art. 41, 49 CO) for its compensation.
_FAMILY_ORDER = (
    "criminal",
    "social",
    "enforcement",
    "administrative",
    "civil",
)
# Acts every branch cites: the Constitution, the Federal Court act, the
# Convention.
_CROSS_CUTTING_SR = frozenset({"101", "173.110", "0.101"})


def _family_of_sr(sr: str) -> str:
    """The branch of law of an act by its RS number (``""``: none)."""
    if not sr or sr in _CROSS_CUTTING_SR or sr.startswith("0."):
        return ""
    if sr.startswith(("31", "32")):
        return "criminal"
    if sr.startswith("281"):
        return "enforcement"
    if sr.startswith("83"):
        return "social"
    if sr.startswith("2"):
        return "civil"
    return "administrative"


def plan_families(plan: Plan) -> list[str]:
    """The procedures the plan's claims fall under: the branch most of the
    planner's own federal bases belong to (ties: :data:`_FAMILY_ORDER`),
    and debt enforcement beside it when the planner cites the LP. Private
    law relied on by public staff (« LPers », « fonctionnaire ») is public
    law."""
    counts: dict[str, int] = {}
    told = " ".join(
        [plan.facts, *(i.question for i in plan.issues)]
        + [b.reference for i in plan.issues for b in i.bases]
    )
    public_staff = bool(
        _PUBLIC_STAFF_RE.search(fold(told)) or _STAFF_ACT_RE.search(told)
    )
    for issue in plan.issues:
        for basis in issue.bases:
            if basis.added:
                continue
            reference = parse_reference(basis.reference)
            if reference is None or reference.canton:
                continue
            act = find_act(reference.act)
            family = _family_of_sr(act.sr) if act is not None else ""
            if family == "civil" and public_staff:
                family = "administrative"
            if family:
                counts[family] = counts.get(family, 0) + 1
    if not counts:
        return []
    best = max(
        _FAMILY_ORDER,
        key=lambda name: (counts.get(name, 0), -_FAMILY_ORDER.index(name)),
    )
    families = [best]
    if best != "enforcement" and counts.get("enforcement"):
        families.append("enforcement")
    return families


# Provisions a supplement requests for the area that are rules of
# substance, not of procedure: listed when the memo cites them, like the
# planner's own.
_SUBSTANTIVE: frozenset[tuple[str, str]] = frozenset(
    {
        ("CPP", "429"),
        ("CPP", "430"),
        ("CPP", "431"),
        ("CO", "339"),
        ("CO", "341"),
    }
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


def _planned_articles(plan: Plan, supplement: Supplement) -> set[str]:
    """The distinct articles of the supplement's area the planner listed
    itself (none the engine added), but its ``weak_articles``."""
    found: set[str] = set()
    for issue in plan.issues:
        for basis in issue.bases:
            reference = parse_reference(basis.reference)
            if (
                basis.added
                or reference is None
                or not same_act(reference.act, supplement.act)
            ):
                continue
            article = reference.article.lower()
            number = _article_number(article)
            if (
                number is not None
                and number in supplement.articles
                and article not in supplement.weak_articles
            ):
                found.add(article)
    return found


def _listed(
    plan: Plan, act: str, article: str, procedural: bool, paragraph: str = ""
) -> bool:
    """Whether the planner's own bases cite ``article`` of ``act`` (with
    ``paragraph``, that paragraph or the whole article); they are marked
    requested, and procedural with ``procedural``, in place."""
    found = False
    for issue in plan.issues:
        for index, basis in enumerate(issue.bases):
            reference = parse_reference(basis.reference)
            if (
                reference is not None
                and same_act(reference.act, act)
                and reference.article.lower() == article.lower()
                and (not paragraph or reference.paragraph in ("", paragraph))
            ):
                issue.bases[index] = replace(
                    basis,
                    requested=True,
                    procedural=basis.procedural or procedural,
                )
                found = True
    return found


def _target(plan: Plan) -> PlannedIssue:
    """The issue on the procedure, else the last one."""
    for issue in plan.issues:
        if _PROCEDURE_WORDS.search(issue.question):
            return issue
    return plan.issues[-1]


@dataclass(frozen=True, slots=True)
class RequiredStep:
    """A procedure step the memo states whenever it lists the article that
    governs it (:func:`lr_research.memo.state_required_steps`).

    ``sr`` and ``article`` name the article, ``step`` is the i18n key of
    the step's title, ``paragraphs`` the paragraphs quoted (none: the one
    stating the court holidays). ``topic`` finds the writer's own step on
    it in a step's title (folded), unless ``unless`` finds another
    remedy's there. ``first`` puts a new step before the writer's.
    ``only_if``, when set, must be found in the lawyer's question (folded),
    or the step is not stated.
    """

    sr: str
    article: str
    step: str
    paragraphs: tuple[str, ...]
    topic: re.Pattern[str]
    unless: re.Pattern[str] | None = None
    first: bool = False
    only_if: re.Pattern[str] | None = None


_FEDERAL_COURT = re.compile(
    r"tribunal federal|bundesgericht|tribunale federale|federal (?:supreme )?"
    r"court|\b(?:tf|bger)\b"
)
_HOLIDAYS = re.compile(r"\bferies?\b|\bferie\b|gerichtsferien|court holidays?")
_OBJECTION = re.compile(
    r"\brecours\b|beschwerde|reclamo|\bricorso\b|objection|\bappeal\b"
)

# The steps of the procedures :data:`SUPPLEMENTS` requests: the claim,
# each remedy and its time limit, the court holidays. Research 46 and 47
# listed art. 396 CPP or 46 LTF and still wrote that the sources give no
# time limit, or nothing on the court holidays.
REQUIRED_STEPS: tuple[RequiredStep, ...] = (
    RequiredStep(
        "312.0",
        "429",
        "procedure.step.claim",
        ("2",),
        re.compile(
            r"pretentions?|indemni|entschadigung|genugtuung|anspruch|pretes"
            r"|risarciment|compensation|claim"
        ),
        unless=re.compile(
            r"\brecours\b|\bappel|beschwerde|berufung|ricors"
            r"|reclamo|appello|appeal|objection"
        ),
        first=True,
    ),
    RequiredStep(
        "312.0",
        "396",
        "procedure.step.objection",
        ("1",),
        re.compile(r"\brecours\b|beschwerde|reclamo|objection"),
        unless=_FEDERAL_COURT,
    ),
    RequiredStep(
        "312.0",
        "399",
        "procedure.step.appeal",
        ("1", "3"),
        re.compile(r"\bappel\b|berufung|appello|\bappeal\b"),
        unless=_FEDERAL_COURT,
    ),
    RequiredStep(
        "173.110",
        "100",
        "procedure.step.federal_court",
        ("1",),
        _FEDERAL_COURT,
    ),
    # The objection to a dismissal only when the question speaks of one:
    # rep36/G8 (a fall on an icy staircase) stated it, art. 336b CO listed.
    RequiredStep(
        "220",
        "336b",
        "procedure.step.dismissal_objection",
        ("1", "2"),
        re.compile(r"opposition|einsprache|opposizione|objection"),
        only_if=_DISMISSAL_RE,
    ),
    RequiredStep(
        "272",
        "209",
        "procedure.step.leave_to_sue",
        ("3",),
        re.compile(
            r"autorisation de proceder|klagebewilligung|autorizzazione ad"
            r" agire|leave to sue"
        ),
    ),
    # The steps of every branch's procedure (:data:`FAMILIES`): when the
    # action is pending (art. 62 CPC: a forfeiture time limit such as art.
    # 336b CO is met by the conciliation request), the civil appeal and
    # objection, the complaint and the objection of debt enforcement, the
    # objection and appeal against an administrative or a social-insurance
    # decision.
    RequiredStep(
        "272",
        "62",
        "procedure.step.lis_pendens",
        ("1",),
        re.compile(
            r"litispendance|rechtshangigkeit|litispendenza|lis pendens"
            r"|requete de conciliation|schlichtungsgesuch"
            r"|istanza di conciliazione|conciliation request"
        ),
        first=True,
    ),
    RequiredStep(
        "272",
        "311",
        "procedure.step.appeal",
        ("1",),
        re.compile(r"\bappel\b|berufung|appello|\bappeal\b"),
        unless=_FEDERAL_COURT,
    ),
    RequiredStep(
        "272",
        "321",
        "procedure.step.decision_objection",
        ("1", "2"),
        _OBJECTION,
        unless=_FEDERAL_COURT,
    ),
    RequiredStep(
        "281.1",
        "17",
        "procedure.step.enforcement_complaint",
        ("2",),
        re.compile(r"\bplainte\b|beschwerde|reclamo|complaint"),
        unless=_FEDERAL_COURT,
    ),
    RequiredStep(
        "281.1",
        "74",
        "procedure.step.payment_order_objection",
        ("1",),
        re.compile(r"opposition|rechtsvorschlag|opposizione|objection"),
    ),
    RequiredStep(
        "830.1",
        "52",
        "procedure.step.insurer_objection",
        ("1",),
        re.compile(r"opposition|einsprache|opposizione|objection"),
    ),
    RequiredStep(
        "830.1",
        "60",
        "procedure.step.decision_appeal",
        ("1",),
        _OBJECTION,
        unless=_FEDERAL_COURT,
    ),
    RequiredStep(
        "172.021",
        "50",
        "procedure.step.decision_appeal",
        ("1",),
        _OBJECTION,
        unless=_FEDERAL_COURT,
    ),
    # Whether court holidays suspend the time limits of the code: art. 89
    # CPP (none in criminal procedure), art. 145 CPC and art. 46 LTF (when
    # time limits do not run), art. 56 LP, 38 LPGA and 22a PA.
    RequiredStep("312.0", "89", "procedure.holidays", (), _HOLIDAYS),
    RequiredStep("272", "145", "procedure.holidays", (), _HOLIDAYS),
    RequiredStep("173.110", "46", "procedure.holidays", (), _HOLIDAYS),
    RequiredStep("281.1", "56", "procedure.holidays", (), _HOLIDAYS),
    RequiredStep("830.1", "38", "procedure.holidays", (), _HOLIDAYS),
    RequiredStep("172.021", "22a", "procedure.holidays", (), _HOLIDAYS),
)


def add_procedural_bases(plan: Plan) -> list[str]:
    """Add the forum's procedural articles to ``plan``, in place, with the
    interest rate an issue asks about (:func:`_request_interest_rate`) and
    the Convention articles the plan's searches of the European Court
    target (:func:`_request_convention_articles`).

    Every provision the engine requests is marked ``requested``, added or
    listed by the planner: it is kept on top of the statutes' cap.

    Returns the references added (``art. 396 CPP``…), in the memo
    language's form.
    """
    if not plan.issues:
        return []
    language = plan.language
    added: list[str] = []
    for supplement in applicable_supplements(plan):
        target = _target(plan)
        why = t(supplement.why, language)
        for act, article in supplement.provisions:
            procedural = (act, article) not in _SUBSTANTIVE
            # The planner's own art. 399 CPP is as procedural as the one
            # added: research 47 lost it, uncited, with the rest.
            if _listed(plan, act, article, procedural):
                continue
            reference = _reference(act, article, "", language)
            target.bases.append(
                PlannedBasis(
                    reference,
                    why,
                    added=True,
                    procedural=procedural,
                    requested=True,
                )
            )
            added.append(reference)
    for name in plan_families(plan):
        family = FAMILIES[name]
        provisions = (
            family.cantonal_provisions
            if plan.forum_canton and family.cantonal_provisions is not None
            else family.provisions
        )
        target = _target(plan)
        why = t(family.why, language)
        for act, article in provisions:
            if _listed(plan, act, article, True):
                continue
            reference = _reference(act, article, "", language)
            if any(b.reference == reference for b in target.bases):
                continue
            target.bases.append(
                PlannedBasis(
                    reference,
                    why,
                    added=True,
                    procedural=True,
                    requested=True,
                )
            )
            added.append(reference)
    added += _request_interest_rate(plan)
    added += _request_convention_articles(plan)
    return added


def applicable_supplements(plan: Plan) -> list[Supplement]:
    """The :data:`SUPPLEMENTS` whose area the plan shows: an article of the
    area among its bases, what ``only_if`` asks for (or enough articles of
    the area), nothing that ``excluded_by`` forbids."""
    if not plan.issues:
        return []
    told = " ".join(
        [
            plan.facts,
            *(i.question for i in plan.issues),
            *(b.reference for i in plan.issues for b in i.bases),
        ]
    )
    found: list[Supplement] = []
    for supplement in SUPPLEMENTS:
        if not any(_shows_area(i, supplement) for i in plan.issues):
            continue
        if (
            supplement.only_if
            and not supplement.only_if.search(fold(told))
            and not (
                supplement.bases_enough
                and len(_planned_articles(plan, supplement))
                >= supplement.bases_enough
            )
        ):
            continue
        if (
            supplement.excluded_by
            and supplement.excluded_by.search(fold(told))
        ) or (
            supplement.excluded_by_written
            and supplement.excluded_by_written.search(told)
        ):
            continue
        found.append(supplement)
    return found


def forum_court_queries(plan: Plan, language: str) -> list[str]:
    """Queries, in ``language``, for the forum canton's articles naming the
    court that hears the claim and the remedies against its judgment.

    A memo that says « autorité compétente à déterminer » leaves the
    lawyer the first question of the procedure; the planner seldom lists
    the canton's court organisation act, whose number differs from canton
    to canton. Each applicable supplement's ``court_query`` (the area's
    words: « prud'hommes », « contrat de travail »), else one query from
    the procedure issue's own question. Searched in the forum's law by
    :func:`lr_research.statutes.resolve_statutes`.
    """
    if not plan.issues:
        return []
    queries = [
        t(supplement.court_query, language)
        for supplement in applicable_supplements(plan)
        if supplement.court_query
    ]
    queries += [
        t(FAMILIES[name].court_query, language) for name in plan_families(plan)
    ]
    if not queries:
        queries = [
            t(
                "procedure.court.generic",
                language,
                question=_target(plan).question,
            )
        ]
    return list(dict.fromkeys(queries))


def forum_act_queries(plan: Plan, language: str) -> list[str]:
    """Queries, in ``language``, for the forum canton's general act of
    administrative procedure: the time limit of the remedy, the authority
    that hears it, its suspensive effect.

    For a plan of the administrative branch only: the canton's authorities
    decide under the canton's own act, which the planner cannot name with
    certainty, and one query on the competent court found the article that
    refers to the time limit (§ 53 VRG/ZH: « gilt § 22 sinngemäss »), not
    the one that states it.
    """
    if "administrative" not in plan_families(plan):
        return []
    return [
        t(f"procedure.act.{name}", language)
        for name in ("time_limit", "authority", "suspensive_effect")
    ]


def court_issue(plan: Plan) -> str:
    """The id of the issue the forum's court articles go to: the procedure
    issue, else the last one."""
    return _target(plan).id if plan.issues else ""


_PARAGRAPH_WORD = {
    "CEDH": {"fr": "par.", "de": "Ziff.", "it": "par.", "en": "para."},
}


def _reference(act: str, article: str, paragraph: str, language: str) -> str:
    """``art. 73 CO``, ``Art. 5 Ziff. 5 EMRK``: a reference in the memo
    language's form."""
    name = _ACT_NAMES[act].get(language, act)
    parts = [_ARTICLE_WORD.get(language, "art."), article]
    if paragraph:
        words = _PARAGRAPH_WORD.get(act, {})
        parts += [words.get(language, "al."), paragraph]
    return " ".join([*parts, name])


# An issue asking which interest to claim on a sum (« Quels postes, montants
# et intérêts ? », « Quels postes, montants, intérêts et réductions ? »,
# « Quel tort moral réclamer, avec quels intérêts ? », « Quel intérêt
# réclamer sur l'indemnité ? », « Welche Entschädigung samt Zinsen? »), on
# folded text: interest as money, a rate, interest on a sum or running from
# a date, or interest claimed beside the sum (after « et », or listed after
# a money item: « montants, intérêts »). Not damages
# (« dommages-intérêts », « dommages et intérêts »), the interests weighed
# in public law (« pesée des intérêts », « intérêts prépondérants »,
# « intérêts protégés », « interessi pubblici », « public interest »), a
# conflict of interest (« conflit d'intérêts », either apostrophe), an
# interest to act or rent (« Mietzins »).
_APOSTROPHE = "['\N{RIGHT SINGLE QUOTATION MARK}]"
_NOT_DAMAGES = (
    r"(?<!dommages-)(?<!dommage-)(?<!dommages et )(?<!dommage et )"
    r"(?<!dommages-et-)"
)
_NOT_WEIGHED_FR = (
    r"(?!\s+(?:publics?|prives?|preponderants?|dignes?|legitimes?"
    r"|superieurs?|proteges?|juridiques?|economiques?|en\s+presence"
    rf"|en\s+jeu|en\s+cause|de\s+l{_APOSTROPHE}enfant|des\s+parties|personnels?))"
)
_NOT_WEIGHED_IT = (
    r"(?!\s+(?:pubblic[io]|privat[io]|preponderant[ie]|legittim[io]|degn[io]"
    r"|protett[io]|giuridic[io]|economic[io]|in\s+gioco|del\s+minore"
    r"|delle\s+parti))"
)
_MONEY_FR = (
    r"(?:indemni|montant|somme|capital|creance|salaire|tort|dommage"
    r"|reparation|prix|dette|solde|prestation|loyer)\w*"
)
_MONEY_IT = (
    r"(?:indennit|import|somm|capital|credit|salari|risarciment|riparazion"
    r"|tort)\w*"
)
# A money item a list names just before the interest (« postes, montants,
# intérêts et réductions », « frais, intérêts »).
_MONEY_ITEM_FR = (
    r"(?:postes?|montants?|sommes?|frais|indemnites?|pertes?\s+de\s+gains?"
    r"|tort\s+moral|salaires?|creances?|capital|reparations?|prestations?)"
)
_MONEY_ITEM_IT = (
    r"(?:voci|import[oi]|somm[ae]|spese|indennita|risarciment[oi]"
    r"|riparazion[ei]|credit[oi]|salari[oi]?|perdit[ae]\s+di\s+guadagno)"
)
_MONEY_ITEM_EN = (
    r"(?:heads|items|amounts?|sums?|costs|expenses|compensation|damages"
    r"|wages?|lost\s+earnings)"
)
_INTEREST_RE = re.compile(
    r"\b(?:"
    # fr
    r"interets?\s+(?:moratoires?|compensatoires?|legaux|legal|de\s+retard"
    r"|conventionnels?|remuneratoires?)"
    rf"|taux\s+(?:d{_APOSTROPHE}\s*|de\s+l{_APOSTROPHE}\s*)interets?"
    rf"|{_NOT_DAMAGES}interets?\s+(?:a\s+\d|au\s+taux|de\s+\d"
    rf"|(?:\w+\s+){{0,2}}?sur\s+(?:l{_APOSTROPHE}\s*|les?\s+|la\s+|ce\s+|cette\s+"
    rf"|ces\s+|chaque\s+)?{_MONEY_FR}|des\s+(?:le|la|l{_APOSTROPHE}|leur|son|sa)\b"
    r"|depuis|a\s+compter|courant|dus?\b|echus)"
    r"|quels?\s+interets?\s+(?:reclam\w*|demand\w*|exig\w*|allou\w*"
    r"|faire\s+valoir|sont\s+dus|courent)"
    r"|(?:avec|plus|et|ainsi\s+que|compris)\s+(?:les\s+|des\s+|quels\s+"
    rf"|leurs\s+|ses\s+)?{_NOT_DAMAGES}interets\b{_NOT_WEIGHED_FR}"
    rf"|{_MONEY_ITEM_FR}\s*,\s*(?:les\s+|des\s+|leurs\s+)?interets\b"
    rf"{_NOT_WEIGHED_FR}"
    # de
    r"|zinsen|zins|verzugszins\w*|zinssatz\w*|schadenszins\w*|zinsfuss\w*"
    r"|zinslauf\w*|verzinsung\w*|zu\s+verzinsen"
    # it
    r"|interessi\s+(?:moratori|di\s+mora|compensativi|legali|di\s+ritardo"
    r"|corrispettivi|convenzionali)"
    r"|interesse\s+(?:moratorio|di\s+mora|compensativo|legale|di\s+ritardo)"
    rf"|(?:tass[oi]|saggi[oi])\s+d{_APOSTROPHE}\s*interess[ei]"
    rf"|interess[ei]\s+(?:al\s+\d|del\s+\d|(?:\w+\s+){{0,2}}?su(?:ll{_APOSTROPHE}"
    rf"|l|lla|gli|i|lle)?\s*{_MONEY_IT}|dal(?:la|l{_APOSTROPHE})?\s|a\s+(?:partire"
    r"|decorrere)|decorr\w*|dovuti)"
    r"|quali\s+interessi\s+(?:chiedere|richiedere|pretendere|sono\s+dovuti)"
    r"|(?:e|con|piu|oltre\s+agli?|nonche)\s+(?:gli\s+|quali\s+|i\s+"
    rf"|relativi\s+)?interessi\b{_NOT_WEIGHED_IT}"
    rf"|{_MONEY_ITEM_IT}\s*,\s*(?:gli\s+|i\s+)?interessi\b{_NOT_WEIGHED_IT}"
    # en
    r"|(?<!conflict of )(?<!conflicts of )interest\s+(?:rate|on\s+(?:the\s+"
    r"|any\s+|this\s+|that\s+|each\s+|its\s+|their\s+)?(?:sums?|amounts?"
    r"|compensation|awards?|damages|claims?|wages?|salar\w*|principal"
    r"|debts?|capital|balance|indemnit\w*)|at\s+(?:\d|the\s+(?:statutory"
    r"|legal|default)|a\s+rate)|of\s+\d|from\s+(?:the\s+date|\d)|accru\w*"
    r"|runs?|running)"
    r"|(?:default|moratory|compensatory|statutory|late[- ]payment|penalty)"
    r"\s+interest|rates?\s+of\s+interest"
    r"|(?:with|plus|and)\s+(?:what\s+|which\s+)?interest(?!\s+(?:groups?"
    r"|of\s+justice))"
    rf"|{_MONEY_ITEM_EN}\s*,\s*interest\b(?!\s+(?:groups?|of\s+justice))"
    r")\b"
)
# Default interest (« intérêts moratoires », « Verzugszins », « interessi
# di mora », « default interest »): art. 104 CO, requested with art. 73 CO.
_DEFAULT_INTEREST_RE = re.compile(
    r"\b(?:interets?\s+(?:moratoires?|de\s+retard)|verzugszins\w*"
    r"|interess[ei]\s+(?:moratori\w*|di\s+mora|di\s+ritardo)"
    r"|interesse\s+moratorio|(?:default|moratory|late[- ]payment)\s+interest"
    r"|interest\s+for\s+late\s+payment)\b"
)
# The sum the interest is on, named in the same question: an amount, a head
# of claim (« postes », « frais », « pertes de gain », « Erwerbsausfall »,
# « spese »), a wage or a claim.
_SUM_RE = re.compile(
    r"\b(?:montants?|sommes?|indemni\w*|reparation\w*|tort\s+moral"
    r"|dommages?|salaires?|creances?|postes?|frais|pertes?\s+de\s+gains?"
    r"|chf|francs?|betra\w*|summen?"
    r"|entschadigung\w*|genugtuung\w*|schaden\w*|lohn\w*|forderung\w*"
    r"|erwerbsausfall\w*|\w*kosten"
    r"|import[oi]|somm[ae]|indennit\w*|risarciment\w*|riparazion\w*"
    r"|crediti?|salari[oi]?|spese|perdit[ae]\s+di\s+guadagno"
    r"|amounts?|sums?|compensation|damages|awards?|wages?|claims?|costs"
    r"|expenses|lost\s+earnings)\b"
)


def _request_interest_rate(plan: Plan) -> list[str]:
    """Request the interest rate the law sets when no other is fixed
    (art. 73 CO, 5 % a year) for the first issue asking which interest to
    claim on a sum, with the rate and start of default interest (art. 104
    CO) when it asks about default interest, in place; return the
    references added.

    The memos of G1 asked for 5 % interest in every run, citing a decision
    or the claim's article, and listed art. 73 CO in 12 of 22: the planner
    named it late in the issue on the amounts, or not at all, and the cap
    cut it. A planner's own reference is marked requested, so it keeps its
    place; the memo lists it only when it cites it. Art. 104 CO is in the
    statute index as art. 73 CO is (the whole Code of obligations is), and
    an article requested that is not found takes no place.
    """
    for issue in plan.issues:
        question = fold(issue.question)
        if not (_INTEREST_RE.search(question) and _SUM_RE.search(question)):
            continue
        wanted = [("73", "procedure.why.interest")]
        if _DEFAULT_INTEREST_RE.search(question):
            wanted.append(("104", "procedure.why.default_interest"))
        added: list[str] = []
        for article, why in wanted:
            if _listed(plan, "CO", article, False):
                continue
            reference = _reference("CO", article, "", plan.language)
            issue.bases.append(
                PlannedBasis(
                    reference,
                    t(why, plan.language),
                    added=True,
                    requested=True,
                )
            )
            added.append(reference)
        return added
    return []


# A Convention article the plan's searches of the European Court's case law
# name (« Switzerland Article 5 § 5 compensation unlawful detention »,
# « Suisse article 6 paragraphe 2 acquittement »): one of the Convention's
# guarantees (art. 2 to 18).
_CONVENTION_RE = re.compile(
    r"\b(?:article|artikel|articolo|art\.?)\s*(\d{1,2})(?!\d)(?:\s*(?:§"
    r"|par(?:agraphe?)?\.?|para\.?|ziff\.?|abs\.?|al\.?|cpv\.?)\s*(\d)"
    r"(?!\d))?",
    re.IGNORECASE,
)
# Not an article of a Protocol: the Protocol named right after it
# (« Article 1 of Protocol No. 1 », « article 4 du Protocole n° 7 »,
# « Art. 1 des 1. Zusatzprotokolls », « Art. 1 ZP 1 ») or right before it
# (« Protocol No. 7 Article 4 »). A Protocol named further on (« Article
# 6 § 1 and Article 1 of Protocol No. 1 ») is another article's.
_PROTOCOL_AFTER_RE = re.compile(
    r"\s*(?:(?:of|du|de|des|del|dello|zum|zu)\s+(?:the\s+|l[ae]\s+"
    rf"|l{_APOSTROPHE}\s*)?(?:(?:\d{{1,2}}\S*|first|second|fourth|sixth|seventh"
    r"|twelfth|thirteenth|premier|additionnel|additional|addizionale)\s+)"
    r"{0,2})?(?:protoco|protokol|zusatzprotokol|prot\.|zp\b)",
    re.IGNORECASE,
)
_PROTOCOL_BEFORE_RE = re.compile(
    r"(?:protoco\w*|protokoll\w*|zusatzprotokoll\w*|prot\.|\bzp)\s*"
    r"(?:no\.?|n[°o]\.?|nr\.?|n\.)?\s*\d{1,2}\s*[,:]?\s*$",
    re.IGNORECASE,
)
MAX_CONVENTION_ARTICLES = 2


def _is_convention(act: str) -> bool:
    """Whether the act a reference names is the Convention (« CEDH »,
    « EMRK », « ECHR », « Convention »)."""
    return canonical_act(act) == "CEDH" or fold(act).startswith(
        ("convention", "konvention", "convenzione")
    )


def _convention_articles(query: str) -> list[tuple[str, str]]:
    """The Convention articles a search of the European Court's case law
    names, ``(article, paragraph)`` in order: not an article of a Protocol,
    nor one of another act (« art. 13 Cst. »)."""
    acts = find_references(query)
    found: list[tuple[str, str]] = []
    previous = 0
    # Whether the Protocol after the article before is that article's.
    attached = False
    for match in _CONVENTION_RE.finditer(query):
        article, paragraph = match.group(1), match.group(2) or ""
        before = query[previous : match.start()]
        previous = match.end()
        after = bool(_PROTOCOL_AFTER_RE.match(query, match.end()))
        protocol = after or (
            not attached and bool(_PROTOCOL_BEFORE_RE.search(before))
        )
        attached = after
        if protocol:
            continue
        cited = next(
            (r for r in acts if r.start <= match.start() < r.end), None
        )
        if cited is not None and not any(
            _is_convention(reference.act) and reference.article == article
            for reference in cited.references
        ):
            continue
        if 2 <= int(article) <= 18:
            found.append((article, paragraph))
    return found


def _request_convention_articles(plan: Plan) -> list[str]:
    """Request the Convention articles the plan's searches of the European
    Court's case law name, at most ``MAX_CONVENTION_ARTICLES`` articles
    (each with the paragraphs named), for the issue searching them, in
    place; return the references added.

    The planner searched the Court's case law on art. 5 § 5 ECHR in every
    G1 run and listed the article in 19 of 22: research 40 and 66 did not
    list it, research 62 only its paragraph 1. A paragraph the planner
    listed apart from the one searched is merged with it when the statutes
    are resolved (the memo cites the article), so two paragraphs of one
    article count once. The plan has ECtHR searches only when the run
    searches the Court's case law (``lr_research.pipeline``).

    The articles kept are those the most searches name, the first named
    breaking a tie: keeping the first two named would leave out the article
    most searches are on when the first ones name two others.
    """
    searches: dict[str, int] = {}
    for issue in plan.issues:
        for queries in issue.echr_queries.values():
            for query in queries:
                for article in dict.fromkeys(
                    article for article, _ in _convention_articles(query)
                ):
                    searches[article] = searches.get(article, 0) + 1
    order = list(searches)
    articles = sorted(
        searches,
        key=lambda article: (-searches[article], order.index(article)),
    )[:MAX_CONVENTION_ARTICLES]
    added: list[str] = []
    seen: set[tuple[str, str]] = set()
    for issue in plan.issues:
        for queries in issue.echr_queries.values():
            for query in queries:
                for article, paragraph in _convention_articles(query):
                    if (article, paragraph) in seen or article not in articles:
                        continue
                    seen.add((article, paragraph))
                    if _listed(plan, "CEDH", article, False, paragraph):
                        continue
                    reference = _reference(
                        "CEDH", article, paragraph, plan.language
                    )
                    issue.bases.append(
                        PlannedBasis(
                            reference,
                            t("procedure.why.convention", plan.language),
                            added=True,
                            requested=True,
                        )
                    )
                    added.append(reference)
    return added
