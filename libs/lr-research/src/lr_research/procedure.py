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
and the Convention article the plan's searches of the European Court's case
law target (art. 5 § 5 ECHR). Every article requested, procedural or not, is
kept on top of the cap: it takes no place of the planner's other references.
"""

from __future__ import annotations

import re

from dataclasses import dataclass, replace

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
    "CEDH": {"fr": "CEDH", "de": "EMRK", "it": "CEDU", "en": "ECHR"},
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
            ("LTF", "100"),
            ("LTF", "46"),
        ),
        why="procedure.why.criminal_compensation",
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
    """

    sr: str
    article: str
    step: str
    paragraphs: tuple[str, ...]
    topic: re.Pattern[str]
    unless: re.Pattern[str] | None = None
    first: bool = False


_FEDERAL_COURT = re.compile(
    r"tribunal federal|bundesgericht|tribunale federale|federal (?:supreme )?"
    r"court|\b(?:tf|bger)\b"
)
_HOLIDAYS = re.compile(r"\bferies?\b|\bferie\b|gerichtsferien|court holidays?")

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
    RequiredStep(
        "220",
        "336b",
        "procedure.step.dismissal_objection",
        ("1", "2"),
        re.compile(r"opposition|einsprache|opposizione|objection"),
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
    # Whether court holidays suspend the time limits of the code: art. 89
    # CPP (none in criminal procedure), art. 145 CPC and art. 46 LTF (when
    # time limits do not run).
    RequiredStep("312.0", "89", "procedure.holidays", (), _HOLIDAYS),
    RequiredStep("272", "145", "procedure.holidays", (), _HOLIDAYS),
    RequiredStep("173.110", "46", "procedure.holidays", (), _HOLIDAYS),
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
    added += _request_interest_rate(plan)
    added += _request_convention_articles(plan)
    return added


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
# et intérêts ? », « Quel tort moral réclamer, avec quels intérêts ? »,
# « Welche Entschädigung samt Zinsen? »), on folded text. Not the interests
# weighed in public law (« pesée des intérêts », « intérêts prépondérants »,
# « interessi pubblici »), an interest to act or rent (« Mietzins »).
_INTEREST_RE = re.compile(
    r"\b(?:interets?\s+(?:moratoires?|compensatoires?|legaux|de\s+retard)"
    r"|taux\s+d['\N{RIGHT SINGLE QUOTATION MARK}]interet"
    r"|(?<!pesee des )(?<!balance des )(?<!conflit d')(?<!conflits d')"
    r"(?<!ponderation des )interets\b(?!\s+(?:publics?|prives?"
    r"|preponderants?|dignes?|legitimes?|superieurs?|en\s+presence"
    r"|en\s+jeu|de\s+l['\N{RIGHT SINGLE QUOTATION MARK}]enfant"
    r"|des\s+parties|personnels?))"
    r"|zinsen|verzugszins\w*|zinssatz\w*|schadenszins\w*|zinsfuss\w*"
    r"|interessi\s+(?:moratori|di\s+mora|compensativi|legali)"
    r"|tasso\s+d['\N{RIGHT SINGLE QUOTATION MARK}]interesse"
    r"|(?<!ponderazione degli )interessi\b(?!\s+(?:pubblic[io]|privat[io]"
    r"|preponderant[ie]|legittim[io]|degn[io]|in\s+gioco|del\s+minore"
    r"|delle\s+parti))"
    r"|interest\s+(?:rate|on|at|from)|(?:default|moratory|statutory"
    r"|late[- ]payment)\s+interest)\b"
)
# The sum the interest is on, named in the same question.
_SUM_RE = re.compile(
    r"\b(?:montants?|sommes?|indemni\w*|reparation\w*|tort\s+moral"
    r"|dommages?|salaires?|creances?|postes?|chf|francs?|betra\w*|summen?"
    r"|entschadigung\w*|genugtuung\w*|schaden\w*|lohn\w*|forderung\w*"
    r"|import[oi]|somm[ae]|indennit\w*|risarciment\w*|riparazion\w*"
    r"|crediti?|salari[oi]?|amounts?|sums?|compensation|damages|awards?"
    r"|wages?|claims?)\b"
)


def _request_interest_rate(plan: Plan) -> list[str]:
    """Request the interest rate the law sets when no other is fixed
    (art. 73 CO, 5 % a year) for the first issue asking which interest to
    claim on a sum, in place; return the reference when it was added.

    The memos of G1 asked for 5 % interest in every run, citing a decision
    or the claim's article, and listed art. 73 CO in 12 of 22: the planner
    named it late in the issue on the amounts, or not at all, and the cap
    cut it. A planner's own reference is marked requested, so it keeps its
    place; the memo lists it only when it cites it.
    """
    for issue in plan.issues:
        question = fold(issue.question)
        if not (_INTEREST_RE.search(question) and _SUM_RE.search(question)):
            continue
        if _listed(plan, "CO", "73", False):
            return []
        reference = _reference("CO", "73", "", plan.language)
        issue.bases.append(
            PlannedBasis(
                reference,
                t("procedure.why.interest", plan.language),
                added=True,
                requested=True,
            )
        )
        return [reference]
    return []


# A Convention article the plan's searches of the European Court's case law
# name (« Switzerland Article 5 § 5 compensation unlawful detention »,
# « Suisse article 6 paragraphe 2 acquittement »): one of the Convention's
# guarantees (art. 2 to 18), not an article of a Protocol (« Article 1 of
# Protocol No. 1 »).
_CONVENTION_RE = re.compile(
    r"\b(?:article|art\.?)\s*(\d{1,2})(?!\d)(?:\s*(?:§|par(?:agraphe?)?\.?"
    r"|para\.?|ziff\.?|al\.?)\s*(\d)(?!\d))?(?![^,;]{0,30}protoco)",
    re.IGNORECASE,
)
MAX_CONVENTION_ARTICLES = 2


def _request_convention_articles(plan: Plan) -> list[str]:
    """Request the Convention articles the plan's searches of the European
    Court's case law name, at most ``MAX_CONVENTION_ARTICLES``, for the
    issue searching them, in place; return the references added.

    The planner searched the Court's case law on art. 5 § 5 ECHR in every
    G1 run and listed the article in 19 of 22: research 40 and 66 did not
    list it, research 62 only its paragraph 1. A paragraph the planner
    listed apart from the one searched is merged with it when the statutes
    are resolved (the memo cites the article).
    """
    added: list[str] = []
    seen: set[tuple[str, str]] = set()
    for issue in plan.issues:
        for queries in issue.echr_queries.values():
            for query in queries:
                for match in _CONVENTION_RE.finditer(query):
                    article, paragraph = match.group(1), match.group(2) or ""
                    if not 2 <= int(article) <= 18:
                        continue
                    if (article, paragraph) in seen:
                        continue
                    if len(seen) >= MAX_CONVENTION_ARTICLES:
                        return added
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
