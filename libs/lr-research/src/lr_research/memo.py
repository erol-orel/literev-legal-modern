"""Assemble the memo dict (docs/legal-research.md, "Memo (result)").

The analytical fields come from the writing stage; the records of statutes
and decisions, the search trace and the disclaimer come from the engine's own
data, so the model never writes a source record.
"""

from __future__ import annotations

import re

from collections.abc import Callable, Sequence
from typing import Any

from lr_contracts.research import COURT_LEVELS, MEMO_MAX_ISSUES

from .case_law import (
    CaseLawResult,
    canton_of,
    forum_decisions,
    search_record,
)
from .i18n import canton_name, t
from .markers import MARKER_RE
from .mentions import is_queried, issue_queries, named_articles
from .model import LEVELS, Candidate, Plan, ReadDecision, StatuteEntry
from .procedure import REQUIRED_STEPS, RequiredStep
from .quantum import build_comparables
from .references import format_label
from .text import fold, sentence_spans


def _number(value: float) -> int | float:
    return int(value) if float(value).is_integer() else value


def legal_basis_record(entry: StatuteEntry) -> dict[str, Any]:
    """The memo record of one statute article."""
    article = entry.article
    return {
        "id": entry.id,
        "label": format_label(article, entry.paragraph, entry.letter),
        "sr": article.sr,
        "act": article.act_abbr,
        "article": article.article,
        "paragraph": entry.paragraph,
        "letter": entry.letter,
        "heading": article.heading,
        "text": article.text,
        "url": article.url,
        "canton": article.canton,
        "relevance": entry.relevance,
    }


def decision_identity(candidate: Candidate) -> dict[str, Any]:
    """Where a decision comes from and how it is cited (no reading yet)."""
    hit = candidate.hit
    return {
        "source": hit.source,
        "record_key": hit.record_key,
        "court": hit.court,
        "level": hit.level,
        "canton": canton_of(hit),
        "citation": hit.citation,
        "decision_date": hit.decision_date or "",
        "language": hit.language,
        "url": hit.url,
    }


def decision_assessment(decision: ReadDecision) -> dict[str, Any]:
    """The reading stage's assessment of a decision, as recorded.

    ``stance``, ``relevance_level``, ``former_law`` and ``former_law_note``
    come from the model's reading and are left out when the decision could not be read (their
    values would be defaults, not an assessment); ``issues`` and ``leading``
    are always known.
    """
    assessment: dict[str, Any] = {
        "issues": list(decision.issues),
        "leading": decision.candidate.leading,
    }
    if decision.ok:
        assessment.update(
            relevance_level=decision.relevance_level,
            stance=decision.stance,
            former_law=decision.former_law,
            former_law_note=decision.former_law_note,
        )
    return assessment


def case_law_record(decision: ReadDecision) -> dict[str, Any]:
    """The memo record of one decision."""
    return {
        "id": decision.id,
        **decision_identity(decision.candidate),
        "holding": decision.holding,
        "relevance": decision.relevance,
        "facts": decision.facts,
        **decision_assessment(decision),
        "pinpoint": decision.pinpoint,
        "quote": decision.quote,
        "quote_verified": decision.quote_verified,
        "points": [
            {
                "rule": point.rule,
                "quote": point.quote,
                "pinpoint": point.pinpoint,
                "quote_verified": True,
            }
            for point in decision.points
        ],
        "cited": list(decision.cited),
        "outcome": decision.outcome,
        "amounts": [
            {
                "amount": _number(amount.amount),
                "currency": amount.currency,
                "unit": amount.unit,
                "kind": amount.kind,
                "context": amount.context,
                "days": _number(amount.days) if amount.days else None,
                "months": _number(amount.months) if amount.months else None,
                "basis": amount.basis,
            }
            for amount in decision.amounts
        ],
    }


def reconcile_issues(
    plan: Plan, written: list[dict[str, Any]], warnings: list[str]
) -> list[dict[str, Any]]:
    """Align the written issues with the planned ones.

    Written issues are matched by id; issues with an unknown or duplicate id
    fill the planned issues the writer skipped, in order, and any left over
    are appended with new ids, up to ``MEMO_MAX_ISSUES``; beyond it, their
    analysis is appended to the last issue. A planned issue nobody wrote is
    kept with an explicit "not analysed" statement and a warning.
    """
    language = plan.language
    planned_ids = [issue.id for issue in plan.issues]
    by_id: dict[str, dict[str, Any]] = {}
    spare: list[dict[str, Any]] = []
    for issue in written:
        if issue["id"] in planned_ids and issue["id"] not in by_id:
            by_id[issue["id"]] = issue
        else:
            spare.append(issue)
    result: list[dict[str, Any]] = []
    for planned in plan.issues:
        found = by_id.get(planned.id) or (spare.pop(0) if spare else None)
        if found is None:
            warnings.append(
                t("warn.issue_not_written", language, id=planned.id)
            )
            found = {
                "question": planned.question,
                "analysis": t("statement.issue_not_analysed", language),
                "conclusion": "",
                "confidence": "low",
                "citations": [],
            }
        issue = {**found, "id": planned.id}
        issue["question"] = issue["question"] or planned.question
        result.append(issue)
    for extra in spare:
        if not (extra["analysis"] or extra["conclusion"]):
            continue
        if len(result) < MEMO_MAX_ISSUES:
            result.append({**extra, "id": f"I{len(result) + 1}"})
            continue
        last = result[-1]
        text = " ".join(
            part for part in (extra["analysis"], extra["conclusion"]) if part
        )
        heading = f"**{extra['question']}** " if extra["question"] else ""
        last["analysis"] = f"{last['analysis']}\n\n{heading}{text}".strip()
        last["citations"] = [
            *last["citations"],
            *(i for i in extra["citations"] if i not in last["citations"]),
        ]
    return result


def _copied(queries: dict[str, list[str]]) -> dict[str, list[str]]:
    return {language: list(texts) for language, texts in queries.items()}


def plan_record(plan: Plan) -> dict[str, Any]:
    """The validated plan as the memo's ``search_trace.plan`` holds it.

    Each issue's ``bases`` say whether its own queries name the provision
    (``queried``: :mod:`lr_research.mentions`) and whether the engine
    added or requested it (:class:`~lr_research.model.PlannedBasis`);
    ``dropped`` lists what the validation left out of the model's reply
    (:func:`lr_research.planning.validate_plan`).
    """
    issues = []
    for issue in plan.issues:
        queried = named_articles(issue_queries(issue))
        issues.append(
            {
                "id": issue.id,
                "question": issue.question,
                "bases": [
                    {
                        "reference": basis.reference,
                        "queried": is_queried(basis.reference, queried),
                        "added": basis.added,
                        "procedural": basis.procedural,
                        "requested": basis.requested,
                    }
                    for basis in issue.bases
                ],
                "queries": _copied(issue.queries),
                "adverse_queries": _copied(issue.adverse_queries),
                "echr_queries": _copied(issue.echr_queries),
            }
        )
    return {"issues": issues, "dropped": list(plan.dropped)}


def reader_amounts(decisions: list[ReadDecision]) -> list[dict[str, Any]]:
    """Per decision read with amounts: how many the reader gave (``found``,
    before the reading stage's cap) and how many the memo kept."""
    rows = []
    for decision in decisions:
        kept = len(decision.amounts)
        found = max(kept, int(getattr(decision, "amounts_found", 0) or 0))
        if found:
            rows.append(
                {
                    "decision": decision.id,
                    "citation": decision.candidate.hit.citation,
                    "found": found,
                    "kept": kept,
                }
            )
    return rows


# The decisions found the trace lists with their place: the first
# TRACE_RANKED by fused rank, and the forum canton's first TRACE_FORUM by
# their forum score, so why a decision found was or was not read can be
# told from the memo (G1: AARP/605/2013, first of the forum's search on the
# daily rate, not read in runs 76 and 77).
TRACE_RANKED = 60
TRACE_FORUM = 20


def candidate_records(
    case_law: CaseLawResult, forum: str
) -> dict[str, list[dict[str, Any]]]:
    """The trace's ``candidates``: ``ranked``, the first
    :data:`TRACE_RANKED` decisions found, best first, and ``forum``, the
    forum canton's first :data:`TRACE_FORUM` by forum score
    (:func:`~lr_research.case_law.forum_decisions`), each with its
    ``citation``, ``source``, ``record_key``, ``level``, ``rank`` (its
    place among all decisions found, from 1) and whether it was ``read``;
    a forum decision also with its ``forum_rank``."""
    read = {candidate.key for candidate in case_law.selected}
    places = {
        candidate.key: index
        for index, candidate in enumerate(case_law.ranked, start=1)
    }

    def record(candidate: Candidate) -> dict[str, Any]:
        return {
            "citation": candidate.hit.citation,
            "source": candidate.hit.source,
            "record_key": candidate.hit.record_key,
            "level": candidate.hit.level,
            "rank": places.get(candidate.key),
            "read": candidate.key in read,
        }

    return {
        "ranked": [record(c) for c in case_law.ranked[:TRACE_RANKED]],
        "forum": [
            {**record(candidate), "forum_rank": index}
            for index, candidate in enumerate(
                forum_decisions(case_law.ranked, forum, skip=set())[
                    :TRACE_FORUM
                ],
                start=1,
            )
        ],
    }


# Every decision found, for the dossier's « Jurisprudence » tab: the first
# TRACE_FOUND by fused rank (a search finds a few hundred at most), each
# with what the tab shows and filters on. The title is cut to TITLE_CHARS.
TRACE_FOUND = 300
TITLE_CHARS = 200


def found_records(case_law: CaseLawResult) -> list[dict[str, Any]]:
    """The trace's ``found``: the first :data:`TRACE_FOUND` decisions the
    searches found, best first, each with its ``citation``, ``source``,
    ``record_key``, ``court``, ``level``, ``canton``, ``decision_date``
    (``""`` when undated), ``language``, ``title`` (at most
    :data:`TITLE_CHARS` characters), ``rank`` (from 1), the ``issues`` it
    was found for and whether it was ``read`` in depth."""
    read = {candidate.key for candidate in case_law.selected}
    return [
        {
            "citation": candidate.hit.citation,
            "source": candidate.hit.source,
            "record_key": candidate.hit.record_key,
            "court": candidate.hit.court,
            "level": candidate.hit.level,
            "canton": candidate.hit.canton,
            "decision_date": candidate.hit.decision_date or "",
            "language": candidate.hit.language,
            "title": candidate.hit.title[:TITLE_CHARS],
            "rank": rank,
            "issues": list(dict.fromkeys(candidate.issues)),
            "read": candidate.key in read,
        }
        for rank, candidate in enumerate(
            case_law.ranked[:TRACE_FOUND], start=1
        )
    ]


def search_trace(
    plan: Plan,
    case_law: CaseLawResult,
    decisions: list[ReadDecision],
    statutes_considered: int,
    *,
    statutes_cut: Sequence[str] = (),
    llm_calls: dict[str, dict[str, Any]] | None = None,
    after_reading: dict[str, Any] | None = None,
    forum_rates: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """The memo's ``search_trace``, with per-level coverage.

    ``levels`` counts, per court level, how many decisions the searches
    ``found``, how many were ``read`` and how many were ``retained`` in the
    memo; a practice level (administrative authorities, private tribunals)
    is listed only when the searches found decisions of it.
    ``sources_without_results`` lists the searched sources that returned
    nothing. ``queries`` (the keyword searches run, with their kind and
    issues: ``after_reading`` for those written after the reading), ``dropped``
    (those a cap left out), ``similar`` (the semantic searches of the dense
    leg, empty without it), ``forum_canton`` and ``regime_changes`` let the
    retrieval be replayed without the model
    (``scripts/replay_retrieval.py``, which leaves the ``after_reading``
    searches out). ``after_reading`` records the search after reading
    (:meth:`lr_research.after_reading.AfterReading.record`), when given,
    and ``forum_rates`` the reading of the forum's practice on a daily rate
    (:func:`lr_research.forum_rates.forum_rate_record`).

    What failed open is recorded too: ``plan`` (:func:`plan_record`),
    ``statutes_cut`` (the articles the statutes' cap left out),
    ``search_outcomes`` (one per entry of ``queries`` then ``similar``:
    :func:`lr_research.case_law.search_outcome`), ``chooser`` (who chose
    the decisions read), ``llm_calls`` (per stage, the model call's caps,
    repair retry and truncations: :class:`lr_research.llm.CallTrace`) and
    ``reader_amounts`` (:func:`reader_amounts`). ``candidates`` places the
    first decisions found and the forum's (:func:`candidate_records`);
    ``found`` lists every decision found (:func:`found_records`).
    """
    levels = {
        level: {
            "found": sum(1 for c in case_law.ranked if c.hit.level == level),
            "read": sum(1 for c in case_law.selected if c.hit.level == level),
            "retained": sum(
                1 for d in decisions if d.candidate.hit.level == level
            ),
        }
        for level in LEVELS
    }
    levels = {
        level: counts
        for level, counts in levels.items()
        if level in COURT_LEVELS or counts["found"]
    }
    trace: dict[str, Any] = {
        "forum_canton": plan.forum_canton,
        "regime_changes": [
            {"act": change.act, "since": change.since}
            for change in plan.regime_changes
        ],
        "queries": [
            search_record(search)
            for search in case_law.searches
            if search.kind != "similar"
        ],
        "dropped": [search_record(search) for search in case_law.dropped],
        "similar": [
            search_record(search)
            for search in case_law.searches
            if search.kind == "similar"
        ],
        "sources_searched": list(case_law.sources_searched),
        "decisions_considered": len(case_law.ranked),
        "statutes_considered": statutes_considered,
        "levels": levels,
        "sources_without_results": list(case_law.sources_without_results),
        "plan": plan_record(plan),
        "statutes_cut": list(statutes_cut),
        "search_outcomes": list(case_law.outcomes),
        "chooser": case_law.chooser,
        "forum_chooser": case_law.forum_chooser,
        "llm_calls": dict(llm_calls or {}),
        "reader_amounts": reader_amounts(decisions),
        "candidates": candidate_records(case_law, plan.forum_canton),
        "found": found_records(case_law),
    }
    if case_law.lawyer:
        trace["lawyer"] = dict(case_law.lawyer)
    if case_law.known:
        trace["known"] = dict(case_law.known)
    if after_reading is not None:
        trace["after_reading"] = dict(after_reading)
    if forum_rates is not None:
        trace["forum_rates"] = dict(forum_rates)
    return trace


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [s for item in value.values() for s in _strings(item)]
    if isinstance(value, list):
        return [s for item in value for s in _strings(item)]
    return []


def cited_ids(memo: dict[str, Any], skip: frozenset[str]) -> set[str]:
    """The source ids the memo cites outside the keys in ``skip``: its
    markers and its ``citations`` entries."""
    cited: set[str] = set()
    for key, value in memo.items():
        if key in skip:
            continue
        for text in _strings(value):
            cited.update(MARKER_RE.findall(text))
            if MARKER_RE.fullmatch(f"[{text}]"):
                cited.add(text)
    return cited


_NOT_TEXT = frozenset({"legal_bases", "verification", "search_trace"})
# What a lawyer reads as the memo's text: not the source records, the
# engine's reports, the gaps or the follow-up questions.
_NOT_BODY = frozenset(
    {
        "legal_bases",
        "case_law",
        "verification",
        "search_trace",
        "gaps",
        "follow_up_questions",
        "facts",
        "language",
        "disclaimer",
    }
)


def drop_uncited_statutes(
    memo: dict[str, Any], statutes: list[StatuteEntry], plan: Plan
) -> None:
    """Remove the articles the memo never cites, and say why the others
    found by keyword search are there.

    Whether the planner or a search found it, an article no text of the
    memo cites is not listed, but for the forum's procedural articles the
    engine requests (``StatuteEntry.procedural``: remedies, time limits,
    court holidays), which the lawyer needs whether the writer cited them or
    not.
    A cited article that only a search found gets the question of the first
    issue citing it as its relevance, in place of « pertinence à
    confirmer ». Run after verification, when every citation is a
    canonical ``[L1]`` marker or a ``citations`` entry.
    """
    cited = cited_ids(memo, _NOT_TEXT)
    cited |= {entry.id for entry in statutes if entry.procedural}
    searched = {entry.id for entry in statutes if not entry.from_plan}
    questions = {issue.id: issue.question for issue in plan.issues}
    kept = []
    for basis in memo["legal_bases"]:
        if basis["id"] not in cited:
            continue
        if basis["id"] in searched:
            citing = [
                issue
                for issue in memo["issues"]
                if basis["id"] in issue.get("citations", [])
                or f"[{basis['id']}]" in issue.get("analysis", "")
            ]
            question = (
                citing[0]["question"]
                if citing
                else next(
                    (
                        questions[i]
                        for entry in statutes
                        if entry.id == basis["id"]
                        for i in entry.issues
                        if i in questions
                    ),
                    "",
                )
            )
            basis["relevance"] = (
                t("statute.cited_for", plan.language, question=question)
                if question
                else ""
            )
        kept.append(basis)
    memo["legal_bases"] = kept


# Court holidays, on folded text (« féries », « Gerichtsferien », « ferie
# giudiziarie », « court holidays »).
_HOLIDAYS_RE = re.compile(
    r"\bferies?\b|\bferie\b|gerichtsferien|court holidays?"
)
# A sentence saying the sources leave a point open (« les sources fournies
# ne permettent pas de déterminer », « les textes fournis ne déterminent
# pas », « die Quellen regeln nicht », « i testi non precisano », « the
# sources do not say »), on folded text; never a rule stated (« les délais
# ne courent pas »).
_SOURCE_WORDS = (
    r"\b(?:sources?|textes?|extraits?|dispositions?|documents?|quellen|"
    r"bestimmungen|unterlagen|fonti|testi|disposizioni|texts?|provisions?)\b"
)
_LEFT_OPEN_RE = re.compile(
    _SOURCE_WORDS + r".{0,60}?(?:"
    r"\bne\s+(?:permett\w*|determin\w*|precis\w*|indiqu\w*|regl\w*|"
    r"tranch\w*|dis(?:ent)?|enonc\w*|mentionn\w*|prevoi\w*|contien\w*|"
    r"etabl\w*|repond\w*|donn\w*|fourn\w*|fix\w*)\s+pas\b"
    r"|\b(?:regeln|bestimmen|nennen|sagen|enthalten|beantworten|klaren"
    r"|geben|liefern)\b.{0,30}?\bnicht\b|\bnicht\s+(?:geregelt|bestimmt"
    r"|ersichtlich|beantwortet|geklart)\b"
    r"|\bnon\s+(?:precis\w*|indic\w*|determin\w*|regol\w*|permett\w*|"
    r"dicono|stabil\w*|chiar\w*|danno|forniscono|fissano)"
    r"|\bdo(?:es)?\s+not\s+(?:say|state|settle|determine|specify|show|"
    r"address|indicate|give|provide|set)\b)"
    # « ne figure pas dans les sources », « steht nicht in den Quellen »,
    # « non figura nelle fonti », « is not in the sources ».
    r"|(?:\bne\s+(?:figur\w*|ressort\w*|apparai\w*|se trouv\w*)\s+pas"
    r"|\b(?:steht|stehen|ergibt sich|ergeben sich)\s+nicht"
    r"|\bnon\s+(?:figura\w*|risulta\w*|compar\w*)"
    r"|\b(?:is|are)\s+not\s+(?:in|given|stated))\b.{0,40}?" + _SOURCE_WORDS
)
# Keys whose text is a source's, not the memo's.
_SOURCE_KEYS = frozenset(
    {
        "case_law",
        "legal_bases",
        "search_trace",
        "verification",
        "question",
        "facts",
        "disclaimer",
        "comparables",
    }
)


def _holiday_paragraph(article: Any) -> tuple[str, str]:
    """The number and text of the paragraph of a court-holidays article
    that states the rule, with its letters (« La procédure pénale ne
    connaît pas de féries judiciaires. », « Les délais … ne courent pas: a.
    du 7e jour avant Pâques … »); else no number and the article's text."""
    for paragraph in article.paragraphs:
        text = " ".join(
            [
                paragraph.text,
                *(f"{key}. {value}" for key, value in paragraph.letters),
            ]
        ).strip()
        folded = fold(text)
        if _HOLIDAYS_RE.search(folded) or re.search(
            r"ne courent pas|stillstehen|stehen still|non decorrono"
            r"|do not run",
            folded,
        ):
            return paragraph.number, text
    return "", article.text.strip()


def _left_open(sentence: str) -> bool:
    folded = fold(sentence)
    return bool(_HOLIDAYS_RE.search(folded) and _LEFT_OPEN_RE.search(folded))


def _says_left_open(sentence: str) -> bool:
    return bool(_LEFT_OPEN_RE.search(fold(sentence)))


def _drop_left_open(
    text: str, test: Callable[[str], bool] = _left_open
) -> str:
    """``text`` without its sentences ``test`` finds (by default, those
    saying the sources leave court holidays open); the rest as written."""
    parts: list[str] = []
    last = 0
    for start, end in sentence_spans(text):
        if not test(text[start:end]):
            continue
        parts.append(text[last:start])
        last = end
        while last < len(text) and text[last] in " \t":
            last += 1
    parts.append(text[last:])
    return "".join(parts).strip()


def _scrub_left_open(value: Any) -> Any:
    if isinstance(value, str):
        return _drop_left_open(value) if _left_open(value) else value
    if isinstance(value, list):
        items = [_scrub_left_open(item) for item in value]
        return [
            item
            for item, before in zip(items, value)
            if not (isinstance(before, str) and before and not item)
        ]
    if isinstance(value, dict):
        return {
            key: item if key in _SOURCE_KEYS else _scrub_left_open(item)
            for key, item in value.items()
        }
    return value


# A deadline the writer left to confirm (« à confirmer », « zu bestätigen »,
# « da confermare », « to be confirmed »), on folded text.
_TO_CONFIRM_RE = re.compile(r"confirm|bestatig|conferm|verifi|prufen")


def _paragraph_text(paragraph: Any) -> str:
    return " ".join(
        [
            paragraph.text,
            *(f"{key}. {value}" for key, value in paragraph.letters),
        ]
    ).strip()


def _quoted(article: Any, paragraphs: tuple[str, ...]) -> str:
    """« art. 399 al. 1 CPP : « … » ; art. 399 al. 3 CPP : « … » »: the
    paragraphs quoted, or the court-holidays one when none is named; the
    article's whole text when none is found."""
    if not paragraphs:
        number, text = _holiday_paragraph(article)
        return f"{format_label(article, number)} : « {text} »"
    by_number = {
        paragraph.number: paragraph for paragraph in article.paragraphs
    }
    parts = [
        f"{format_label(article, number)} : « "
        f"{_paragraph_text(by_number[number])} »"
        for number in paragraphs
        if number in by_number
    ]
    if not parts:
        return f"{format_label(article, '')} : « {article.text.strip()} »"
    return " ; ".join(parts)


def _procedure_cites(memo: dict[str, Any]) -> set[str]:
    cited: set[str] = set()
    for step in memo["procedure"]:
        cited.update(step.get("citations") or [])
        for field_ in ("step", "details", "deadline"):
            cited.update(MARKER_RE.findall(step.get(field_) or ""))
    return cited


def _writers_step(
    steps: list[dict[str, Any]], required: RequiredStep
) -> dict[str, Any] | None:
    """The writer's step on ``required``'s topic, found in its title."""
    for step in steps:
        title = fold(step.get("step") or "")
        if required.topic.search(title) and not (
            required.unless and required.unless.search(title)
        ):
            return step
    return None


def _settle(step: dict[str, Any], quote: str, entry_id: str) -> None:
    """Complete the writer's step with the article it lacked, in place: its
    sentences saying the sources leave the point open go, a deadline left
    to confirm without a figure goes, the quote and its marker follow the
    details."""
    for field_ in ("details", "deadline", "trigger"):
        text = step.get(field_) or ""
        if _says_left_open(text):
            step[field_] = _drop_left_open(text, _says_left_open)
    deadline = step.get("deadline") or ""
    if (
        deadline
        and not re.search(r"\d", deadline)
        and _TO_CONFIRM_RE.search(fold(deadline))
    ):
        step["deadline"] = ""
    details = (step.get("details") or "").strip()
    step["details"] = f"{details} {quote} [{entry_id}]".strip()
    step["citations"] = [*(step.get("citations") or []), entry_id]


def state_required_steps(
    memo: dict[str, Any],
    statutes: list[StatuteEntry],
    language: str,
    *,
    question: str = "",
) -> None:
    """State each procedure step the memo's articles govern, in place.

    For each article of :data:`~lr_research.procedure.REQUIRED_STEPS` the
    memo lists (the claim, art. 429 al. 2 CPP; the objection and the
    appeal, art. 396 and 399 CPP; the Federal Court, art. 100 LTF; the
    court holidays, art. 89 CPP, 145 CPC, 46 LTF…) and no procedure step
    cites, the writer's step on it (found by its title) gets the quoted
    paragraphs and the article's marker, its sentences saying the sources
    leave the point open going; without such a step, a step quoting them is
    added (the claim first, the others last). Research 46 and 47 listed art.
    396 CPP or 46 LTF and wrote that the sources give no time limit, or
    nothing on the court holidays. The memo's sentences saying the sources
    leave court holidays open go too when it lists such an article. A step
    with ``only_if`` is stated only when the lawyer's ``question`` shows it
    (the objection to a dismissal, art. 336b CO, only when the question
    speaks of a dismissal: rep36/G8, a fall on an icy staircase, got
    one). Run after :func:`drop_uncited_statutes`.
    """
    listed = {basis["id"] for basis in memo["legal_bases"]}
    by_key = {
        (entry.article.sr, entry.article.article): entry
        for entry in statutes
        if entry.id in listed
    }
    asked = fold(question)
    required = [
        (step, by_key[(step.sr, step.article)])
        for step in REQUIRED_STEPS
        if (step.sr, step.article) in by_key
        and (step.only_if is None or step.only_if.search(asked))
    ]
    if any(step.step == "procedure.holidays" for step, _ in required):
        for key in list(memo):
            if key not in _SOURCE_KEYS:
                memo[key] = _scrub_left_open(memo[key])
    for step, entry in required:
        if entry.id in _procedure_cites(memo):
            continue
        quote = _quoted(entry.article, step.paragraphs)
        own = _writers_step(memo["procedure"], step)
        if own is not None:
            _settle(own, quote, entry.id)
            continue
        new = {
            "step": t(step.step, language),
            "details": f"{quote} [{entry.id}]",
            "deadline": "",
            "deadline_short": "",
            "trigger": "",
            "authority": "",
            "citations": [entry.id],
        }
        if step.first:
            memo["procedure"].insert(0, new)
        else:
            memo["procedure"].append(new)


def mark_cited_in_body(memo: dict[str, Any]) -> None:
    """Set each decision's ``cited_in_body``: whether the memo's text (short
    answer, assessment, next steps, issues, amounts, arguments, procedure,
    risks, conclusions) cites it. The comparables table does not count."""
    amounts = memo.get("amounts", {})
    body = {key: value for key, value in memo.items() if key not in _NOT_BODY}
    body["amounts"] = {
        key: value for key, value in amounts.items() if key != "comparables"
    }
    cited = cited_ids(body, frozenset())
    for decision in memo["case_law"]:
        decision["cited_in_body"] = decision["id"] in cited


_CANTONAL_LAW_WORDS = ("cantonal", "kantonal")


def engine_gaps(
    plan: Plan,
    issue_status: dict[str, str],
    case_law: CaseLawResult,
    *,
    decisions: Sequence[ReadDecision] = (),
    written: Sequence[str] = (),
    statutes: Sequence[StatuteEntry] = (),
) -> list[str]:
    """What the research could not cover, stated by the engine itself.

    In lawyer language: issues by their question, the forum by its canton's
    name, never an issue id or a source key. The courts whose search found
    nothing are not listed (most sources answer nothing on most questions;
    ``search_trace.sources_without_results`` keeps them). The gap on
    cantonal law is left out when the writer already stated one
    (``written``) or the forum's own acts were read (``statutes``); a forum canton none of whose courts' decisions was read
    gets its own gap.
    """
    language = plan.language
    gaps: list[str] = []
    forum = plan.forum_canton
    if not any(
        word in fold(gap) for gap in written for word in _CANTONAL_LAW_WORDS
    ) and not any(s.article.canton for s in statutes):
        gaps.append(t("gap.cantonal_law", language))
    if forum and not any(
        d.candidate.hit.level == "cantonal"
        and canton_of(d.candidate.hit) == forum
        for d in decisions
    ):
        gaps.append(
            t(
                "gap.no_forum_practice",
                language,
                canton=canton_name(forum, language),
            )
        )
    for issue in plan.issues:
        status = issue_status.get(issue.id, "none")
        if status in {"none", "not_read"}:
            key = "gap.no_decision" if status == "none" else "gap.not_read"
            question = issue.question.rstrip(" ?.")
            gaps.append(t(key, language, question=question))
    return gaps


def assemble_memo(
    *,
    question: str,
    plan: Plan,
    written: dict[str, Any],
    statutes: list[StatuteEntry],
    decisions: list[ReadDecision],
    case_law: CaseLawResult,
    statutes_considered: int,
    warnings: list[str],
    issue_status: dict[str, str] | None = None,
    statutes_cut: Sequence[str] = (),
    llm_calls: dict[str, dict[str, Any]] | None = None,
    after_reading: dict[str, Any] | None = None,
    forum_rates: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build the memo dict; ``verification`` is filled by the verifying stage.

    Parameters
    ----------
    question
        The lawyer's question.
    plan
        The research plan.
    written
        Output of the writing stage.
    statutes, decisions
        Numbered sources.
    case_law
        Outcome of the case-law stage.
    statutes_considered
        Distinct statute articles retrieved.
    warnings
        Collects warnings raised while assembling.
    issue_status
        Per issue: ``retained``, ``not_read`` or ``none`` (for the gaps).
    statutes_cut, llm_calls, after_reading, forum_rates
        For the ``search_trace`` (:func:`search_trace`).

    Returns
    -------
    dict[str, Any]
        The memo, with every key of the schema (``amounts.calculation`` and
        ``draft`` only when the writer gave them).
    """
    language = plan.language
    facts = written["facts"]
    preparation = written["court_preparation"]
    gaps = list(written["gaps"])
    for gap in engine_gaps(
        plan,
        issue_status or {},
        case_law,
        decisions=decisions,
        written=gaps,
        statutes=statutes,
    ):
        if gap not in gaps:
            gaps.append(gap)
    amounts = {
        key: value
        for key, value in written["amounts"].items()
        if key != "calculation" or value is not None
    }
    assessment = written["assessment"]
    steps = written.get("next_steps", [])
    if steps and not assessment["next_action"]["action"]:
        first = steps[0]
        deadline = first["deadline"]
        if deadline and first["trigger"]:
            deadline = f"{deadline} ({first['trigger']})"
        assessment["next_action"] = {
            "action": first["action"],
            "deadline": deadline,
            "citations": list(first["citations"]),
        }
    memo = {
        "language": language,
        "title": written["title"] or plan.title or question.strip()[:120],
        "short_answer": written["short_answer"],
        "assessment": assessment,
        "next_steps": steps,
        "facts": {
            "established": list(facts.get("established", [])),
            "summary": facts["summary"] or plan.facts,
            "assumptions": facts["assumptions"] or list(plan.assumptions),
            "missing_facts": merged(
                to_complete_lists(written, "questions")
                or facts["missing_facts"]
                or list(plan.missing_facts),
                preparation.get("client_questions", []),
            ),
        },
        "issues": reconcile_issues(plan, written["issues"], warnings),
        "legal_bases": [legal_basis_record(entry) for entry in statutes],
        "case_law": [case_law_record(decision) for decision in decisions],
        "amounts": {
            **amounts,
            "comparables": build_comparables(decisions, plan.forum_canton),
        },
        "arguments": written["arguments"],
        "procedure": written["procedure"],
        "court_preparation": {
            "evidence": merged(
                to_complete_lists(written, "documents")
                or preparation.get("evidence", []),
                preparation.get("checklist", []),
            ),
            "pleading_outline": preparation.get("pleading_outline", []),
        },
        "to_complete": written.get("to_complete", []),
        "conclusions": written.get("conclusions", []),
        "risks": [
            localized_labels(risk, plan.language) for risk in written["risks"]
        ],
        "gaps": gaps,
        "follow_up_questions": written["follow_up_questions"],
        "verification": {
            "citations_total": 0,
            "citations_verified": 0,
            "quotes_total": 0,
            "quotes_verified": 0,
            "unsupported_statements": [],
            "warnings": [],
        },
        "search_trace": search_trace(
            plan,
            case_law,
            decisions,
            statutes_considered,
            statutes_cut=statutes_cut,
            llm_calls=llm_calls,
            after_reading=after_reading,
            forum_rates=forum_rates,
        ),
        "disclaimer": t("disclaimer", language),
    }
    draft = written.get("draft") or {}
    if draft.get("title") or draft.get("outline"):
        memo["draft"] = draft
    return memo


def to_complete_lists(written: dict[str, Any], key: str) -> list[str]:
    """Every question (``key`` ``questions``) or document (``documents``)
    of the writer's ``to_complete``, in its order, each once."""
    return merged(
        [],
        [
            text
            for theme in written.get("to_complete", [])
            for text in theme[key]
        ],
    )


# The writer, asked for each risk « and how to mitigate it », sometimes
# labels the remedy in English inside a memo in another language (G1
# research 63: « … [S6]. Mitigation: déposer un décompte … », in every
# risk).
_MITIGATION_RE = re.compile(
    r"\bMitigations?(?: strategy| measures?)?\s*:\s*", re.IGNORECASE
)


def localized_labels(text: str, language: str) -> str:
    """``text`` with the English label of a risk's remedy in ``language``
    (« Mitigation: » → « Pour y parer : »)."""
    if language == "en":
        return text
    return _MITIGATION_RE.sub(
        lambda _: t("risk.mitigation", language) + " ", text
    )


def merged(first: list[str], second: list[str]) -> list[str]:
    """``first`` then the items of ``second`` it does not already hold
    (compared without case, accents and punctuation)."""

    def key(text: str) -> str:
        return " ".join(fold(text).replace("?", " ").replace(".", " ").split())

    seen = {key(item) for item in first}
    result = list(first)
    for item in second:
        if key(item) not in seen:
            seen.add(key(item))
            result.append(item)
    return result
