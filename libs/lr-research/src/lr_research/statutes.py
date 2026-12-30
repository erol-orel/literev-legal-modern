"""Statutes stage: resolve the planner's references and search per issue."""

from __future__ import annotations

import logging
import re

from collections.abc import Callable
from dataclasses import dataclass, field

from rapidfuzz import fuzz

from lr_contracts.research import StatuteArticle, StatutePort

from . import planning, procedure
from .i18n import SWISS_LANGUAGES, t
from .mentions import is_queried, issue_queries, named_articles
from .model import Plan, PlannedIssue, StatuteEntry
from .references import (
    ArticleReference,
    act_variants,
    format_label,
    is_fully_parsed,
    parse_references,
)
from .text import fold, sentence_spans

logger = logging.getLogger(__name__)

MAX_STATUTES = 28
SEARCH_RESULTS_PER_ISSUE = 2
STATUTE_SEARCH_SIZE = 5
# The forum canton's articles on its competent court
# (:func:`lr_research.procedure.forum_court_queries`): at most this many,
# from searches this large (federal law fills most of a result list).
FORUM_COURT_ARTICLES = 3
FORUM_COURT_SEARCH_SIZE = 30
# The articles of the canton's general act of administrative procedure kept
# for each of its queries (:func:`lr_research.procedure.forum_act_queries`).
FORUM_ACT_ARTICLES = 2
FORUM_ACT_SEARCH_SIZE = 60
# That act, by its title, whatever the canton: « Verwaltungsrechtspflege-
# gesetz », « Loi sur la procédure administrative », « Code de procédure et
# de juridiction administrative », « Legge sulla procedura amministrativa ».
_ADMINISTRATIVE_ACT_RE = re.compile(
    r"\bprocedure\b.{0,25}\badministratives?\b|\bverwaltungsrechtspflege"
    r"|\bverwaltungsverfahren|\bprocedura\s+amministrativa\b"
)
# What an article on a court's competence says, on folded text: its
# heading (« Compétence », « Zuständigkeit ») or its rule (« Le Tribunal …
# connaît : »).
_COMPETENCE_RE = re.compile(
    r"\bcompeten\w*|\bconnai(?:t|ssent)\b|\bzustandig\w*|\bbeurteil\w*"
    r"|\bjurisdiction\b|\bhears?\b|\bgiudic\w*"
    # The time limit of a remedy before the canton's authorities (its
    # procedure act: « Délai de recours », « Beschwerdefrist »).
    r"|\bdelais?\s+de\s+recours\b|\bbeschwerdefrist\w*|\brekursfrist\w*"
    r"|\btermine\s+di\s+ricorso\b|\btime\s+limit\s+for\s+appeal"
)
# A body that hears claims, on folded text: « L'autorité compétente » of an
# act on lease framework contracts is the Conseil d'Etat, and took the place
# of the article naming the Tribunal des baux (Vaud).
_COURT_RE = re.compile(
    r"\btribuna\w*|gericht|\bchambres?\b|kammer\b|\bcour\b|\bcorte\b"
    r"|\bcamera\b|\bpret(?:or[ei]|ur[ae])\b|\bjuges?\b|richter|\bgiudic[ei]\b"
    r"|\bconciliation\b|schlichtung|\bconciliazione\b|rekurs|\bcourts?\b"
    r"|\bministere\s+public\b|staatsanwalt|\bministero\s+pubblico\b"
)
# The words every court-competence query shares (the court, its competence,
# the remedy), on folded text: what is left of a query names the area of
# law (« prud'hommes », « contrat de travail », « assurances sociales »).
_COURT_WORDS = frozenset(
    """
    competence competent competente competents juridiction juridictions
    tribunal tribunaux chambre chambres connait connaissent litiges litige
    recours contre decisions decision autorite autorites instance premiere
    appel appels juge juges cour cours dans pour leurs leur
    zustandigkeit zustandig zustandige gericht gerichte gerichts beurteilt
    beurteilen streitigkeiten streitigkeit beschwerde beschwerden gegen
    verfugungen verfugung kammer berufung obergericht bezirksgericht instanz
    competenza competente tribunale tribunali giudica giudicano ricorso
    ricorsi contro decisioni decisione camera prima istanza pretura pretore
    controversie appelli
    court courts hears hear appeal appeals against decisions jurisdiction
    """.split()
)
#: Share of a forum-court query's area words an article must contain.
FORUM_COURT_AREA_SHARE = 1 / 3
_WORD_RE = re.compile(r"[a-z]{4,}")


@dataclass(slots=True)
class StatuteResult:
    """Outcome of the statutes stage.

    ``cut`` labels the articles found that ``MAX_STATUTES`` left out, the
    planner's first (for the memo's ``search_trace.statutes_cut``).
    """

    entries: list[StatuteEntry]
    considered: int
    warnings: list[str] = field(default_factory=list)
    cut: list[str] = field(default_factory=list)


def statute_languages(memo_language: str, languages: list[str]) -> list[str]:
    """Return the languages to fetch statutes in, best first."""
    ordered = [memo_language, *languages, *SWISS_LANGUAGES]
    result: list[str] = []
    for lang in ordered:
        if lang in SWISS_LANGUAGES and lang not in result:
            result.append(lang)
    return result


class _Lookup:
    """Statute port calls with a per-run cache and failure tracking.

    ``canton`` is the forum's: its law is searched with federal law.
    """

    def __init__(
        self, port: StatutePort, languages: list[str], canton: str = ""
    ) -> None:
        self.port = port
        self.languages = languages
        self.canton = canton
        self.cache: dict[tuple[str, str, str], StatuteArticle | None] = {}
        self.failures = 0

    def get(self, reference: ArticleReference) -> StatuteArticle | None:
        # The statute port falls back across languages itself; only the
        # spelling of the act varies here.
        lang = self.languages[0]
        for act in act_variants(reference, self.canton):
            key = (act, reference.article, lang)
            if key not in self.cache:
                try:
                    self.cache[key] = self.port.get(
                        act, reference.article, lang=lang
                    )
                except Exception:
                    logger.exception("Statute lookup failed: %s", key)
                    self.failures += 1
                    self.cache[key] = None
            found = self.cache[key]
            if found is not None:
                return found
        return None

    def search(
        self, query: str, lang: str, size: int = STATUTE_SEARCH_SIZE
    ) -> list[StatuteArticle]:
        # Only a forum asks for the canton's law: a port knowing none keeps
        # its federal signature.
        options = {"canton": self.canton} if self.canton else {}
        try:
            return list(
                self.port.search(query, lang=lang, size=size, **options)
            )
        except Exception:
            # The query is built from the user's facts: log its size only.
            logger.exception(
                "Statute search failed (%s, %d-character query).",
                lang,
                len(query),
            )
            self.failures += 1
            return []


def _key(article: StatuteArticle) -> tuple[str, str]:
    return (article.sr or article.act_abbr, article.article.strip().lower())


def check_subdivision(
    article: StatuteArticle, paragraph: str, letter: str, item: str = ""
) -> tuple[str, str, bool]:
    """Keep only the paragraph and letter the article really has.

    Parameters
    ----------
    article
        The article as stored.
    paragraph, letter
        The subdivision the reference names.
    item
        The numbered item (ch. / Ziff. / n.) it names without a paragraph.
        It is found as a paragraph of that number (the points of art. 197
        Cst. are stored so: it is then kept as the paragraph), else as a
        list item of the article (art. 128 ch. 3 CO) or one written in the
        letter's text (art. 83 let. c ch. 2 LTF); the item itself is not
        kept.

    Returns
    -------
    tuple[str, str, bool]
        The subdivision to keep and whether part of it was dropped. When the
        article carries no structured paragraphs nothing can be checked and
        the reference is kept as written (without its item).
    """
    if not article.paragraphs or not (paragraph or letter or item):
        return paragraph, letter, False
    paragraphs = {p.number.strip().lower(): p for p in article.paragraphs}
    if item and not paragraph:
        if item in paragraphs:
            return check_subdivision(article, item, letter)
        return _check_item(article, letter, item)
    if paragraph:
        found = paragraphs.get(paragraph)
        if found is None and _counted_by_the_reader(article, paragraph):
            _, kept, dropped = check_subdivision(article, "", letter)
            return paragraph, kept, dropped
        if found is None:
            return "", "", True
        letters = {
            code.strip().lower().rstrip(".") for code, _ in found.letters
        }
        if letter and letter not in letters:
            return paragraph, "", True
        return paragraph, letter, False
    letters = {
        code.strip().lower().rstrip(".")
        for p in article.paragraphs
        for code, _ in p.letters
    }
    if letter not in letters:
        return "", "", True
    return "", letter, False


def _counted_by_the_reader(article: StatuteArticle, paragraph: str) -> bool:
    """Whether ``paragraph`` is one of a treaty's article whose paragraphs
    bear no number: « art. 12 al. 2 CLaH80 » counts them, and the text runs
    on in the index. It has as many sentences at least."""
    return (
        article.sr.startswith("0.")
        and all(not p.number.strip() for p in article.paragraphs)
        and paragraph.isdigit()
        and 1 <= int(paragraph) <= len(sentence_spans(article.text))
    )


def _check_item(
    article: StatuteArticle, letter: str, item: str
) -> tuple[str, str, bool]:
    """:func:`check_subdivision` of an item that is not a paragraph: a list
    item of the article, or, with ``letter``, an item written in that
    letter's text (« 1. … 2. … »)."""
    if letter:
        texts = [
            text
            for p in article.paragraphs
            for code, text in p.letters
            if code.strip().lower().rstrip(".") == letter
        ]
        if not texts:
            return "", "", True
        written = re.compile(rf"(?<![\w.]){re.escape(item)}\.(?=\s)")
        return "", letter, not any(written.search(text) for text in texts)
    items = {
        code.strip().lower().rstrip(".")
        for p in article.paragraphs
        for code, _ in p.letters
    }
    return "", "", item not in items


def _issue_query(issue: PlannedIssue, lang: str) -> str:
    queries = issue.queries.get(lang) or []
    return queries[0] if queries else issue.question


def resolve_statutes(
    plan: Plan,
    port: StatutePort,
    *,
    languages: list[str],
    on_step: Callable[[int, int], None],
) -> StatuteResult:
    """Run the statutes stage.

    Every reference the planner gave is parsed and fetched (memo language
    first); each issue is then searched for up to
    ``SEARCH_RESULTS_PER_ISSUE`` further articles of the acts the planner's
    references belong to (any act when none was found): a keyword match in
    an unrelated act (road traffic, unemployment insurance for a detention
    claim) is noise. Articles are deduplicated by ``(sr, article)``, ordered
    planner references first, and numbered ``L1``…. The articles the
    engine requests (:mod:`lr_research.procedure`: the forum's procedural
    articles, the claim's own, the interest rate, the Convention article
    searched), whoever listed them, are kept first and on top of
    ``MAX_STATUTES``; the issues then take turns for the ``MAX_STATUTES``
    places left (:func:`_within_cap`), so each keeps its first references.
    With a Geneva forum (``plan.forum_canton`` ``GE``), the references are
    read in Geneva (« art. 4 LREC » is the Geneva act) and the searches
    take in Geneva law.

    Parameters
    ----------
    plan
        The research plan.
    port
        Statute port.
    languages
        Swiss query languages of the run.
    on_step
        Called with ``(done, total)`` after each lookup.

    Returns
    -------
    StatuteResult
        Numbered entries, the number of distinct articles retrieved, and
        warnings in the memo language.
    """
    language = plan.language
    forum = plan.forum_canton
    lookup = _Lookup(port, statute_languages(language, languages), forum)
    entries: dict[tuple[str, str], StatuteEntry] = {}
    # Each issue's provisions in the order the planner gave them, and those
    # its own queries name.
    planned: dict[str, list[tuple[str, str]]] = {}
    queried: dict[str, set[tuple[str, str]]] = {}
    # The articles the engine requests (:mod:`lr_research.procedure`),
    # added by it or listed by the planner: the forum's procedural articles,
    # the claim's own, the interest rate, the Convention article searched.
    requested: list[tuple[str, str]] = []
    warnings: list[str] = []
    total = sum(len(issue.bases) for issue in plan.issues) + len(plan.issues)
    done = 0

    def warn(message: str) -> None:
        if message not in warnings:
            warnings.append(message)

    for issue in plan.issues:
        searched = named_articles(issue_queries(issue))
        for basis in issue.bases:
            # With a Geneva forum, « art. 4 LREC » is the Geneva act.
            references = parse_references(basis.reference, forum)
            if not references:
                warn(
                    t(
                        "warn.reference_unparsed",
                        language,
                        reference=basis.reference,
                    )
                )
            elif not is_fully_parsed(basis.reference):
                warn(
                    t(
                        "warn.reference_partial",
                        language,
                        reference=basis.reference,
                    )
                )
            for reference in references:
                article = lookup.get(reference)
                if article is None and basis.added:
                    continue
                if article is None:
                    warn(
                        t(
                            "warn.statute_not_found",
                            language,
                            reference=basis.reference,
                        )
                    )
                    continue
                paragraph, letter, dropped = check_subdivision(
                    article,
                    reference.paragraph,
                    reference.letter,
                    reference.item,
                )
                if dropped:
                    warn(
                        t(
                            "warn.subdivision_not_found",
                            language,
                            reference=basis.reference,
                            label=format_label(article, paragraph, letter),
                        )
                    )
                _add(entries, article, paragraph, letter, basis.why, issue.id)
                key = _key(article)
                keys = planned.setdefault(issue.id, [])
                if key not in keys:
                    keys.append(key)
                if is_queried(basis.reference, searched):
                    queried.setdefault(issue.id, set()).add(key)
                if (basis.requested or basis.procedural) and (
                    key not in requested
                ):
                    requested.append(key)
                if basis.procedural:
                    entries[key].procedural = True
            done += 1
            on_step(done, total)

    search_language = lookup.languages[0]
    planned_acts = {entry.article.sr for entry in entries.values()}
    for issue in plan.issues:
        added = 0
        query = _issue_query(issue, search_language)
        for article in lookup.search(query, search_language):
            key = _key(article)
            if planned_acts and article.sr not in planned_acts:
                continue
            if key in entries:
                # A keyword hit is too weak to tie a provision the planner
                # chose for another issue to this one.
                continue
            if added >= SEARCH_RESULTS_PER_ISSUE:
                break
            entries[key] = StatuteEntry(
                article=article,
                paragraph="",
                letter="",
                relevance=t(
                    "statute.found_by_search", language, issue=issue.id
                ),
                issues=[issue.id],
                from_plan=False,
            )
            added += 1
        done += 1
        on_step(done, total)

    for key in _forum_court_articles(plan, lookup, entries, language):
        if key not in requested:
            requested.append(key)
    for key in _forum_act_articles(plan, lookup, entries, language):
        if key not in requested:
            requested.append(key)

    if lookup.failures:
        warn(t("warn.statutes_unavailable", language))
    ordered = sorted(entries.values(), key=lambda e: not e.from_plan)
    kept = _within_cap(
        ordered,
        [
            _issue_turns(planned.get(i.id, []), queried.get(i.id, set()))
            for i in plan.issues
        ],
        requested,
        MAX_STATUTES + len(requested),
    )
    chosen = {_key(entry.article) for entry in kept}
    cut = [
        format_label(entry.article, entry.paragraph, entry.letter)
        for entry in ordered
        if _key(entry.article) not in chosen
    ]
    if cut:
        warn(
            t(
                "warn.statutes_truncated",
                language,
                kept=len(kept),
                total=len(ordered),
                cut=planning.named_cuts(cut),
            )
        )
    for number, entry in enumerate(kept, start=1):
        entry.id = f"L{number}"
    return StatuteResult(
        entries=kept, considered=len(entries), warnings=warnings, cut=cut
    )


def _forum_court_articles(
    plan: Plan,
    lookup: _Lookup,
    entries: dict[tuple[str, str], StatuteEntry],
    language: str,
) -> list[tuple[str, str]]:
    """Add the forum canton's articles on the court that hears the claim
    (:func:`lr_research.procedure.forum_court_queries`) to ``entries`` and
    return their keys, to be kept on top of the cap.

    Searched in each statute language of the run; only the canton's law is
    kept (federal law is the supplements'), and only an article on a
    court's competence (:data:`_COMPETENCE_RE` in its heading or opening
    words), at most :data:`FORUM_COURT_ARTICLES`. Without a forum, or a
    canton the port has no law of, nothing is added.
    """
    if not lookup.canton:
        return []
    keys: list[tuple[str, str]] = []
    for lang in dict.fromkeys(lookup.languages):
        for query in procedure.forum_court_queries(plan, lang):
            for article in lookup.search(query, lang, FORUM_COURT_SEARCH_SIZE):
                if len(keys) >= FORUM_COURT_ARTICLES:
                    return keys
                key = _key(article)
                opening = f"{article.heading} {article.text[:200]}"
                if (
                    key in keys
                    or not article.canton
                    or not _COMPETENCE_RE.search(fold(opening))
                    or not _COURT_RE.search(
                        fold(f"{article.heading} {article.text}")
                    )
                    or not _covers_area(article, query)
                ):
                    continue
                _add_forum_article(plan, entries, article, language)
                keys.append(key)
    return keys


def _add_forum_article(
    plan: Plan,
    entries: dict[tuple[str, str], StatuteEntry],
    article: StatuteArticle,
    language: str,
) -> None:
    """Add an article of the forum canton to ``entries``, for the procedure
    issue, unless it is there already."""
    entries.setdefault(
        _key(article),
        StatuteEntry(
            article=article,
            paragraph="",
            letter="",
            relevance=t("statute.forum_court", language),
            issues=[procedure.court_issue(plan)],
            from_plan=False,
        ),
    )


def _forum_act_articles(
    plan: Plan,
    lookup: _Lookup,
    entries: dict[tuple[str, str], StatuteEntry],
    language: str,
) -> list[tuple[str, str]]:
    """Add the time limit, the authority and the suspensive effect of the
    remedy under the forum canton's general act of administrative procedure
    (:func:`lr_research.procedure.forum_act_queries`) to ``entries`` and
    return their keys, kept on top of the cap: at most
    :data:`FORUM_ACT_ARTICLES` per query, special acts (public procurement,
    tax) left out by the act's title."""
    if not lookup.canton:
        return []
    keys: list[tuple[str, str]] = []
    for lang in dict.fromkeys(lookup.languages):
        for query in procedure.forum_act_queries(plan, lang):
            found = [
                article
                for article in lookup.search(
                    query, lang, FORUM_ACT_SEARCH_SIZE
                )
                if article.canton
                and _ADMINISTRATIVE_ACT_RE.search(fold(article.act_title))
            ]
            for article in found[:FORUM_ACT_ARTICLES]:
                key = _key(article)
                _add_forum_article(plan, entries, article, language)
                if key not in keys:
                    keys.append(key)
        if keys:
            break
    return keys


def _covers_area(article: StatuteArticle, query: str) -> bool:
    """Whether ``article`` names the area of law of a forum-court query.

    A competence article of the canton matches « compétence tribunal …
    litiges » whatever court it is about: the tenancy court's for a claim
    under an employment contract. The query's words other than the court
    vocabulary (:data:`_COURT_WORDS`) name the area; at least
    :data:`FORUM_COURT_AREA_SHARE` of them (by their first five letters)
    must be in the act's title (« Loi sur la juridiction en matière de
    bail »), the article's heading or its text: the appeals chamber's article
    naming « prud'hommes » stays, the tenancy court's naming only
    « contrat » goes. A query of court words only
    keeps every article.
    """
    area = {
        word[:5]
        for word in _WORD_RE.findall(fold(query))
        if word not in _COURT_WORDS
    }
    if not area:
        return True
    present = {
        word[:5]
        for word in _WORD_RE.findall(
            fold(f"{article.act_title} {article.heading} {article.text}")
        )
    }
    return len(area & present) >= FORUM_COURT_AREA_SHARE * len(area)


def _issue_turns(
    keys: list[tuple[str, str]], queried: set[tuple[str, str]]
) -> list[tuple[str, str]]:
    """An issue's references in the order they take the cap's places:
    with ``planning.KEEP_QUERIED_BASES``, those its queries name first,
    each group's acts taking turns (:func:`_act_turns`)."""
    if not planning.KEEP_QUERIED_BASES:
        return _act_turns(keys)
    return _act_turns([key for key in keys if key in queried]) + _act_turns(
        [key for key in keys if key not in queried]
    )


def _act_turns(keys: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """An issue's references, its acts taking turns in the order the
    planner first cited them.

    The issue on the procedure lists a dozen articles of the code of
    procedure, then the appeal to the Federal Supreme Court (art. 100 LTF);
    cut in the planner's order, the cap kept the code's tenth article and
    lost the federal time limit. Each act's first references now come
    before any act's later ones.
    """
    queues: dict[str, list[tuple[str, str]]] = {}
    for key in keys:
        queues.setdefault(key[0], []).append(key)
    turns: list[tuple[str, str]] = []
    rank = 0
    while len(turns) < len(keys):
        turns.extend(
            queue[rank] for queue in queues.values() if rank < len(queue)
        )
        rank += 1
    return turns


def _within_cap(
    ordered: list[StatuteEntry],
    planned: list[list[tuple[str, str]]],
    requested: list[tuple[str, str]],
    cap: int,
) -> list[StatuteEntry]:
    """Return the ``cap`` entries to keep, in their order.

    The articles the engine requests come first, whoever listed them: the
    forum's procedural articles, added after the procedure issue's own
    references, lost every turn (G1: the time limits of the objection and
    the appeal, art. 396 and 399 CPP, and the court holidays). Then the
    issues take turns, in plan order, each adding its next planner
    reference not yet kept (each issue's acts taking turns among its
    references: :func:`_act_turns`): a plan with more references than the
    cap keeps the first references of every issue, not every reference of
    the first issues (the last issue, often the remedies and their
    deadlines, lost them all). Search hits fill the places left.

    ``cap`` is ``MAX_STATUTES`` plus the articles requested, so they take
    no place of the planner's other references. Kept first within 28, they
    did: G1 research 64 lost art. 430 and 431 CPP (the reduction and the
    excessive detention), which the memo cited and verification removed,
    once the costs articles 393, 426 and 442 CPP, listed by the planner
    itself, were requested too and moved ahead of the planner's turns.

    Parameters
    ----------
    ordered
        The entries, planner references first.
    planned
        Each issue's ``(sr, article)`` keys, in plan and planner order.
    requested
        The keys of the articles the engine requests
        (:mod:`lr_research.procedure`), in their order.
    cap
        How many entries to keep.

    Returns
    -------
    list[StatuteEntry]
        At most ``cap`` entries, in the order of ``ordered``.
    """
    chosen: set[tuple[str, str]] = set(requested[:cap])
    rank = 0
    while len(chosen) < cap and any(rank < len(keys) for keys in planned):
        for keys in planned:
            if len(chosen) >= cap:
                break
            if rank < len(keys):
                chosen.add(keys[rank])
        rank += 1
    for entry in ordered:
        if len(chosen) >= cap:
            break
        chosen.add(_key(entry.article))
    return [entry for entry in ordered if _key(entry.article) in chosen]


# How alike two reasons may be before the second one says nothing new.
SAME_REASON_SCORE = 80


def said_already(reason: str, relevance: str) -> bool:
    """Whether ``relevance`` already gives ``reason`` (the planner often
    repeats one reason in other words for each issue citing an article)."""
    if not relevance:
        return False
    return (
        fuzz.token_set_ratio(fold(reason), fold(relevance))
        >= SAME_REASON_SCORE
    )


def _add(
    entries: dict[tuple[str, str], StatuteEntry],
    article: StatuteArticle,
    paragraph: str,
    letter: str,
    why: str,
    issue_id: str,
) -> None:
    key = _key(article)
    entry = entries.get(key)
    if entry is None:
        entries[key] = StatuteEntry(
            article=article,
            paragraph=paragraph,
            letter=letter,
            relevance=why,
            issues=[issue_id],
            from_plan=True,
        )
        return
    if not entry.from_plan:
        entry.from_plan = True
        entry.relevance = why
        entry.paragraph, entry.letter = paragraph, letter
    elif (entry.paragraph, entry.letter) != (paragraph, letter):
        # Two subdivisions of one article: cite what they have in common.
        if entry.paragraph != paragraph:
            entry.paragraph, entry.letter = "", ""
        else:
            entry.letter = ""
    if why and not said_already(why, entry.relevance):
        entry.relevance = f"{entry.relevance} {why}".strip()[:600]
    if issue_id not in entry.issues:
        entry.issues.append(issue_id)
