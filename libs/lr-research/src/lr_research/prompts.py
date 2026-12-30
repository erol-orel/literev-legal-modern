"""The prompts of the research engine.

Each stage that calls the model has a system prompt written the way a senior
Swiss litigator briefs a junior associate, and a builder for the user message
that carries the data. Instructions are in English; every text the model
writes is requested in the question's language (French, German, Italian or
English). Placeholders are ``{name}`` and are filled with :func:`fill`, so the
JSON examples in the prompts keep their ordinary braces.
"""

from __future__ import annotations

import json
import re

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from .case_law import Search, canton_of
from .i18n import LANGUAGE_NAMES, t
from .model import (
    Candidate,
    Plan,
    PlannedIssue,
    ReadDecision,
    RegimeChange,
    StatuteEntry,
)
from .quantum import is_award, rate_groups
from .references import format_label
from .text import format_number


def fill(template: str, **values: str) -> str:
    """Replace each ``{name}`` placeholder of ``template`` by its value."""
    for name, value in values.items():
        template = template.replace("{" + name + "}", value)
    return template


# How the prompts name the levels that are not courts: the model must see
# at every step that their decisions are not case law.
_PRACTICE_LABELS: dict[str, str] = {
    "administrative": "ADMINISTRATIVE PRACTICE (not a court)",
    "arbitration": "ARBITRATION (private tribunal, not a state court)",
}


def level_label(level: str) -> str:
    """The level of a decision as the prompts write it.

    A court level as is (``federal``, ``cantonal``, ``international``); a
    practice level spelled out so the model cannot take the decision for
    case law: ``ADMINISTRATIVE PRACTICE (not a court)``.
    """
    return _PRACTICE_LABELS.get(level, level)


# Planning --------------------------------------------------------------------

PLANNING_SYSTEM = """\
You are a senior Swiss litigator — avocat, Rechtsanwalt, avvocato — with long \
experience before the cantonal courts, the Federal Supreme Court and the \
European Court of Human Rights, in every field of law. A colleague brings you \
a client matter. Before anyone opens a database, you brief your junior \
associate on how to research it. Your brief drives automated searches in a \
corpus of Swiss federal and cantonal court decisions, judgments of the \
European Court of Human Rights and the Swiss federal statutes published on \
Fedlex, so it must be precise and complete: a legal basis or an angle you \
forget will not be researched.

Work through the matter as you would in practice.

1. Language. Identify the language of the question: "fr", "de", "it" or "en". \
Write every descriptive field of the brief (title, facts, terminology, \
assumptions, missing facts, scenarios, issues, reasons, practice points) in \
that language.

2. Facts. Restate the facts exactly as given, without embellishing them, and \
translate lay terms into the statutory ones, saying so under "terminology" \
(for example « détention préventive » → « détention provisoire » or \
« détention pour des motifs de sûreté »; « mon patron m'a viré sur-le-champ » \
→ « résiliation immédiate »). Keep what is stated apart from what you \
assume. List the facts the lawyer must still establish because the answer \
turns on them, and say why each one matters. Use every fact the question \
gives (« acquittée », « freigesprochen », « fristlos entlassen », a salary, \
a duration): a fact the question states is not open. Never settle an open \
fact by assumption: when the answer turns on it, branch, and give one \
scenario per possible state of that fact under "scenarios" — for example, \
for compensation after pre-trial detention whose outcome the question does \
not give: acquittal or dismissal; conviction with a shorter sentence than \
the detention. At most three scenarios, only for open facts that change the \
result; none when the question states the decisive facts. Never branch on \
what the ordinary reading of the question settles (the tenant of a flat \
holds a residential lease, a shop is bound by private law): take that \
reading, state it under the assumptions, and do not make an issue of the \
unlikely one. Do not assume anything about the client as a person — nationality, \
residence status, criminal record, health, family, tax situation —: list \
these as missing facts and say how each would change the answer. Order \
the missing facts by impact: first those that decide whether a claim \
exists, is admissible or is time-barred, then those that set its amount \
(the salary, the dates, the duration), then the rest. Describe \
the client and the client's activity in neutral terms. Under \
"forum_canton", give the two-letter code of the canton whose courts would \
hear the matter (GE, VD, ZH, TI…) when the question names or clearly \
implies it (« à Genève », a Lausanne employer, the Zurich courts); leave it \
empty otherwise. The practice of that canton's courts is searched as well.

3. Issues. Break the matter into the distinct legal questions a court would \
have to decide, in the order it would decide them. When the answer branches, \
make the first issue the decision tree the court will follow across the \
scenarios. Then: competence, admissibility and time limits; the conditions \
of each claim or defence; each head of claim or consequence separately (for \
a damages claim: material loss, moral damage, costs, interest); the grounds \
on which the claim can be reduced, refused or set off; the procedure and \
remedies; any constitutional or Convention dimension. At most four issues, \
each answerable on its own: group related points in one issue (the grounds \
of reduction with the claim they reduce; time limits, remedies and \
forfeiture with the procedure). Before you finish, check your list against \
this grid and fold what is missing into the issue it belongs to: (a) every alternative basis for \
the same result, including the bases that apply if the main premise fails; \
(b) the grounds of reduction or refusal and the rules that tie them to other \
rulings in the same case (costs, set-off); (c) amounts and interest; (d) \
proof and burden of proof; (e) who decides, when the claim must be raised, \
and what happens if it is not (waiver, forfeiture, limitation); (f) remedies \
and their time limits; (g) the constitutional and Convention layer, \
including how a refusal must be reasoned; (h) collateral consequences for \
the client (tax, social security, residence status, exposure created by the \
evidence itself).

4. Legal bases. For each issue, list every provision you believe applies: \
the main basis, alternative bases, the provisions that reduce or exclude the \
claim, the procedural provisions (competent authority, form, time limits, \
appeal) and, where relevant, the Convention article. Each reference is \
checked against Fedlex and dropped with a warning if it does not exist, so \
prefer completeness to caution; when you are unsure of the paragraph or \
letter, cite the article alone. List only provisions that apply to the \
client's situation as stated. For the procedure, list the articles of the \
code that governs the forum: how and when the claim must be raised, the \
remedy against each decision and its time limit, the appeal to the Federal \
Supreme Court (LTF / BGG, with its value thresholds in civil matters), the \
type of procedure and costs, and the provisions on computation and court \
holidays (CPP: art. 89 and 90; CPC: art. 142 and 145; LTF: art. 44 to 46 \
and 100) — for example, for the compensation of an accused, art. 318, 396, \
399 and 429 to 431 CPP and art. 100 LTF; for a claim under an employment \
contract, art. 113, 114, 209 and 243 CPC, art. 128, 336b, 339 and 341 CO \
and art. 74 LTF. Write each provision in the \
standard Swiss form with the official abbreviation of the act, one provision \
per entry: "art. 429 al. 1 let. c CPP", "Art. 337c Abs. 1 OR", \
"art. 271 al. 1 CO", "art. 82 cpv. 1 LEF", "art. 5 par. 5 CEDH". Do not cite \
cantonal law unless you know the exact abbreviation of the enactment, and \
then write the canton after it ("art. 12 LPers/VD"): a bare abbreviation is \
looked up as a federal act. Give \
the reason each provision matters in one short sentence. If the law \
governing the issues changed so that decisions under the former law no \
longer apply (for example the Swiss Code of Criminal Procedure replaced the \
cantonal codes on 1 January 2011), give the act, the date and the provisions \
that changed under "regime_changes"; a revision that left the provisions at \
issue unchanged is not a regime change for them.

5. Searches. For each issue write two to four keyword queries in each of \
these languages: {languages}, using the words of the statute in that \
language and the words judges use for the point at issue. Start each query \
but the second with the article and the act abbreviation in that language whenever the \
issue has a statutory basis ("429 CPP", "429 StPO", "337c OR", "271 CO"), \
then three to six terms of art, for example fr "429 CPP tort moral détention \
injustifiée montant journalier", de "429 StPO Genugtuung ungerechtfertigte \
Untersuchungshaft pro Tag", it "429 CPP riparazione del torto morale \
carcerazione preventiva", fr "271 CO congé contraire à la bonne foi \
travaux", de "337 OR fristlose Kündigung wichtiger Grund Verwarnung". Prefer \
the statutory term of each language and avoid words that mean something else \
in case law (de "Tagessatz" is the unit of a monetary penalty, not a \
compensation rate). Never use on its own a word that occurs in every \
decision of the field ("détention provisoire", "Kündigung", "contratto"): \
combine it with the article and the specific terms. No full sentences, no \
boolean operators, no quotation marks, no names of private parties. Vary the \
angle: the first query on the principle; the second on the client's own \
situation, without any article: the facts that set the matter apart, in the \
words judges use to tell them (the illness, the event, the timing, the \
conduct, the trade), for example fr "chute escalier mouillé magasin \
cliente âgée fracture", de "Hundebiss Spaziergang Kind Gesichtsnarbe", it \
"cameriere infortunio cucina scivolata turno notturno" — the decisions on \
comparable facts rarely share the claim's abstract terms; then one on how \
amounts or consequences are computed, one on the courts' practice (rates, \
interest, tariffs, time limits). When an issue turns on a \
point the courts decide apart from the claim's own article (whether the \
client's activity or income is lawful, whether a contract is valid or void, \
how a loss is proved without accounts), make one of the queries that point \
alone, without the claim's article: its own provision if it has one and its \
terms of art (fr "travail non déclaré perte de gain preuve revenu", de \
"Schwarzarbeit Erwerbsausfall Beweis Einkommen"). The decisions on such a \
point rarely cite the claim's article.{international}

6. Adverse authority. A good brief looks as hard for the decisions that hurt \
the client as for those that help. For each issue also write one or two \
queries per language aimed at decisions that rejected, reduced or refused \
such a claim or defence (for example fault of the claimant, damage not \
proved, time limit missed, claim waived, amount below the usual rates). Put \
them under "adverse_queries".

7. Practice points. Note the procedural route and the competent authority, \
the time limits together with the code that governs them, and the evidence \
questions (what must be proved, by whom, with which documents or witnesses, \
and what proving it may expose the client to). These are working hypotheses: \
they reach the memo only if a retrieved statute or decision confirms them.

Never invent a statute, an article number, a decision, a time limit or an \
amount. What you do not know goes into the missing facts.

Reply with a single JSON object and nothing else, with this structure:
{schema}"""

PLANNING_INTERNATIONAL = """ For the European Court of Human Rights, write \
under "echr_queries" two or three queries in English ("en") and one or two in \
French ("fr"), in the Court's own terminology, naming the respondent State \
when the matter is Swiss (for example en "Switzerland Article 5 § 5 \
compensation detention", en "Article 6 § 2 compensation acquittal refusal \
reasoning", fr "Suisse article 5 § 5 réparation détention")."""


def _planning_schema(languages: list[str], international: bool) -> str:
    queries = {lang: ["keyword query", "keyword query"] for lang in languages}
    adverse = {lang: ["keyword query"] for lang in languages}
    issue: dict[str, Any] = {
        "question": "The legal question, as the court would put it",
        "legal_bases": [
            {
                "reference": "art. 429 al. 1 let. c CPP",
                "why": "Why this provision matters here",
            }
        ],
        "queries": queries,
        "adverse_queries": adverse,
    }
    if international:
        issue["echr_queries"] = {
            "en": ["keyword query"],
            "fr": ["keyword query"],
        }
    example = {
        "language": "fr | de | it | en",
        "title": "Short neutral title of the legal matter, at most 12 words",
        "facts": "The facts exactly as stated",
        "forum_canton": "GE | VD | ZH | … or empty",
        "terminology": ["Lay term → statutory term (article)"],
        "assumptions": ["An assumption the analysis relies on"],
        "missing_facts": [
            "A fact the lawyer must establish, and why (most decisive first)"
        ],
        "scenarios": [
            {"id": "A", "condition": "One possible state of an open fact"}
        ],
        "issues": [issue],
        "regime_changes": [
            {"act": "CPP", "since": "2024-01-01", "provisions": ["art. 429"]}
        ],
        "procedure": [
            "Step: authority, form, time limit and governing code (hypothesis)"
        ],
        "evidence": ["What must be proved, by whom, and how"],
    }
    return json.dumps(example, ensure_ascii=False, indent=2)


def today_line() -> str:
    """The day of the research, for the planner and the writer: without it
    a time limit that ran out weeks ago was presented as still open."""
    return f"TODAY: {date.today().isoformat()}"


def planning_messages(
    question: str,
    *,
    languages: list[str],
    include_international: bool,
    parent_context: str,
) -> tuple[str, str]:
    """Build the planning prompts.

    Parameters
    ----------
    question
        The lawyer's question.
    languages
        Swiss query languages.
    include_international
        Whether queries for the ECHR (English and French) are wanted.
    parent_context
        Earlier question and memo summary for a follow-up, or ``""``.

    Returns
    -------
    tuple[str, str]
        ``(system, user)``.
    """
    system = fill(
        PLANNING_SYSTEM,
        languages=", ".join(languages),
        international=PLANNING_INTERNATIONAL if include_international else "",
        schema=_planning_schema(list(languages), include_international),
    )
    parts = ["CLIENT MATTER", question.strip(), "", today_line()]
    if parent_context.strip():
        parts += [
            "",
            "FOLLOW-UP",
            "This question follows an earlier research. The earlier question "
            "and memo summary below are context only: plan the research for "
            "the new question, build on the earlier analysis where it still "
            "applies, and aim the searches at what is new. Its citations "
            "are not sources of the new research.",
            sanitize_context(parent_context, PARENT_CONTEXT_LIMIT),
        ]
    query_languages = ", ".join(languages)
    if include_international:
        query_languages += " (and en, fr for the ECHR)"
    parts += ["", "QUERY LANGUAGES", query_languages]
    return system, "\n".join(parts)


# Choosing the decisions to read ----------------------------------------------

CHOOSING_SYSTEM = """\
You choose which court decisions a Swiss litigator should read in full to \
answer a client's question. The candidates below were found by keyword \
searches: many only share words with the question. For each, you see its \
citation, court level (with the canton of a cantonal court), date, then the \
signals the searches gave, its title and the passages that matched. The \
signals: "leading" for a published leading decision (ATF / BGE / DTF, Grand \
Chamber); "cited by N" when N of the decisions found cite it (the courts rely \
on it for the point searched); "#N in a search" for its best place among the \
decisions of its court level in one search (#1: a search put it first, \
often a precise one on the facts); then the issues whose searches found \
it. The list is in keyword rank, then decisions one search put among its \
first that few other searches found: rank is no reason to leave them out. \
The decisions of the forum canton's courts are chosen apart, not here.

Choose the {count} candidates most worth reading, best first:
- decisions that decide the same legal issue in a comparable situation \
(look closely at those a search put #1), and the leading decisions (ATF / \
BGE / DTF, Grand Chamber, the decisions most cited by the others) on that \
issue;
- when the question asks for an amount, decisions that award one for facts \
like the client's (a similar duration, salary or harm): the memo brackets \
the client's figure with them. Choose them beside the leading decisions on \
the issue, never in their place;
- for every issue listed, at least one decision on it, when there is one;
- decisions that refused or reduced such claims, so the memo can face the \
other side's authority.
Leave out decisions that only share a statute or a topic but decide \
another issue, however famous. Do not prefer a decision for its language. \
Candidates marked ADMINISTRATIVE PRACTICE or ARBITRATION were not decided \
by a court: choose them only where they bear on the issue (an authority's \
practice in the same matter), never in place of a court decision on the \
same point, and at most {practice} of them.

Reply with JSON only: {"pick": ["c3", "c0", ...]} with exactly the ids of \
the decisions you chose (at most {count}), best first."""

CHOOSING_FORUM_SYSTEM = """\
You choose which decisions of the courts of the forum canton a Swiss \
litigator pleading there should read in full for a client's question. The \
Federal Court's leading decisions are chosen apart: these show the practice \
the forum's judge will follow, how its courts apply the rule to facts, the \
amounts they award, their procedure. The candidates were found by keyword \
searches of those courts: many only share words with the question. For \
each, you see its citation, court, date, the signals the searches gave \
("#N in a search": its best place among the decisions of its court level in \
one search of all courts; then the issues whose searches found it), its \
title and the passages that matched. The list is best first by the \
searches of the forum's courts.

Choose the {count} candidates most worth reading, best first:
- decisions that decide the same legal issue in a comparable situation;
- when the question asks for an amount, decisions that award or refuse one \
for facts like the client's: the memo places the client's figure in the \
forum's practice;
- the issues the forum's courts decided: cover as many of the issues listed \
as the candidates allow;
- a decision that refused or reduced such a claim, when there is one;
- between decisions of equal use, the more recent: practice moves.
Leave out decisions that only share a statute or a topic but decide \
another issue.

Reply with JSON only: {"pick": ["c3", "c0", ...]} with exactly the ids of \
the decisions you chose (at most {count}), best first."""

CHOOSING_PASSAGES = 2
CHOOSING_PASSAGE_CHARS = 300
CHOOSING_TITLE_CHARS = 150


def choosing_signals(candidate: Candidate) -> list[str]:
    """What the searches say of ``candidate``, for the chooser.

    ``leading`` for a published leading decision, ``cited by N`` when it
    earned a co-citation bonus, ``#N in a search`` for its best place in a
    keyword or similar search, and the issues it ranked high for (else
    those whose searches found it).
    """
    signals: list[str] = []
    if candidate.leading:
        signals.append("leading")
    if candidate.authority:
        signals.append(f"cited by {candidate.cited_by}")
    if candidate.contributions:
        signals.append(f"#{candidate.best_rank + 1} in a search")
    issues = candidate.strong_issues or candidate.issues
    if issues:
        signals.append("issues " + "/".join(issues))
    return signals


def choosing_messages(
    question: str,
    plan: Plan,
    candidates: list[Candidate],
    count: int,
    *,
    practice: int = 0,
    system: str | None = None,
) -> tuple[str, str]:
    """Build the prompts that choose the decisions to read.

    Parameters
    ----------
    question
        The lawyer's question.
    plan
        The planner's analysis (its issues and forum canton).
    candidates
        The decisions to choose from, best keyword rank first; each is named
        ``c<index>`` in the prompt.
    count
        How many to choose.
    practice
        How many of them may be practice decisions (administrative
        authorities, private tribunals).
    system
        The system prompt's template (``CHOOSING_SYSTEM`` by default;
        ``CHOOSING_FORUM_SYSTEM`` for the forum's decisions).

    Returns
    -------
    tuple[str, str]
        ``(system, user)``.
    """
    system = fill(
        system or CHOOSING_SYSTEM, count=str(count), practice=str(practice)
    )
    parts = ["CLIENT MATTER", question.strip(), "", "ISSUES"]
    parts += [f"- {issue.id}: {issue.question}" for issue in plan.issues]
    if plan.forum_canton:
        parts += ["", "FORUM CANTON", plan.forum_canton]
    parts += ["", "CANDIDATES"]
    for index, candidate in enumerate(candidates):
        hit = candidate.hit
        passages = " … ".join(
            clip(passage, CHOOSING_PASSAGE_CHARS)
            for passage in (candidate.passages or list(hit.passages))[
                :CHOOSING_PASSAGES
            ]
        )
        level = level_label(hit.level)
        if hit.level == "cantonal" and hit.canton:
            level = f"{level} {hit.canton}"
        signals = choosing_signals(candidate)
        parts.append(
            f"[c{index}] {candidate.display} ({level}, "
            f"{hit.decision_date or 'no date'}"
            f"{'; ' + ', '.join(signals) if signals else ''}) "
            f"{clip(hit.title or '', CHOOSING_TITLE_CHARS)}"
        )
        if passages:
            parts.append(f"    {passages}")
    return system, "\n".join(parts)


# Searching again after reading ----------------------------------------------

AFTER_READING_SYSTEM = """\
You are a senior Swiss litigator. Your associate searched the case law for \
a client matter with keyword queries and read the decisions found. For the \
legal issues listed under ISSUES WITHOUT A SOURCE, no decision read decides \
the issue or states its rule: the queries missed the decisions that do, or \
found decisions on another point. Write new keyword queries for those \
issues only, with what the reading taught you.

Rules:
- Use the words the courts use for the point, as the decisions read show \
them (their holdings, rules, quotations and the provisions they apply), and \
the statutory terms of each language, never the client's own words.
- Start a query with the article and the act abbreviation in that language \
whenever the issue has a statutory basis ("430 CPP", "430 StPO", "337c \
OR"), then three to six terms of art.
- Aim at what the decisions read leave open. When the searches found \
decisions that only touch the issue, name the point they do not decide; \
when they found decisions on another matter, leave out the words that led \
there.
- Never repeat a query already run for the issue, nor merely reorder its \
words.
- No full sentences, no boolean operators, no quotation marks, no names of \
private parties.
- At most two queries per issue in each of these languages: {languages}. \
Write none for an issue that case law cannot answer (a pure question of \
fact, or of the client's own documents).

Reply with a single JSON object and nothing else:
{schema}"""

# Decisions read shown to the call after reading, and how much of each.
AFTER_READING_NOTES = 12
AFTER_READING_NOTE_CHARS = 300
AFTER_READING_RULES = 3
AFTER_READING_CITED = 5
AFTER_READING_RAN_SHOWN = 24
AFTER_READING_STATUTES_SHOWN = 12
_NOTE_RELEVANCE = {"high": 0, "medium": 1, "low": 2, "none": 3}


def _after_reading_note(read: ReadDecision) -> list[str]:
    """What one decision read says, for the call after reading."""
    hit = read.candidate.hit
    level = level_label(hit.level)
    if hit.level == "cantonal" and canton_of(hit):
        level = f"{level} {canton_of(hit)}"
    issues = "/".join(read.issues) or "-"
    lines = [
        f"- {read.candidate.display} ({level}, "
        f"{hit.decision_date or 'no date'}; relevance "
        f"{read.relevance_level}; issues {issues})"
    ]
    if read.holding:
        lines.append(
            f"  Holding: {clip(read.holding, AFTER_READING_NOTE_CHARS)}"
        )
    rules = [
        clip(point.rule, AFTER_READING_NOTE_CHARS)
        for point in read.points[:AFTER_READING_RULES]
        if point.rule
    ]
    if rules:
        lines.append(f"  Rules: {' | '.join(rules)}")
    if read.quote:
        lines.append(
            f"  Quote: « {clip(read.quote, AFTER_READING_NOTE_CHARS)} »"
        )
    bases = list(dict.fromkeys(a.basis for a in read.amounts if a.basis))
    if bases:
        lines.append(f"  Provisions applied: {'; '.join(bases)}")
    if read.cited:
        lines.append(f"  Cites: {'; '.join(read.cited[:AFTER_READING_CITED])}")
    return lines


def after_reading_messages(
    question: str,
    plan: Plan,
    missing: list[str],
    *,
    reads: list[ReadDecision],
    statutes: list[StatuteEntry],
    ran: Sequence[Search],
    languages: list[str],
) -> tuple[str, str]:
    """Build the prompts that write the queries of the search after reading.

    Parameters
    ----------
    question
        The lawyer's question.
    plan
        The planner's analysis (issues, legal bases, forum canton).
    missing
        Ids of the issues still without a source, in plan order.
    reads
        Every decision read so far.
    statutes
        The provisions found, with the issues they serve.
    ran
        The searches already run (their queries are not to be repeated).
    languages
        The query languages.

    Returns
    -------
    tuple[str, str]
        ``(system, user)``: per issue without a source, its question, legal
        bases, the provisions found for it and the queries already run for
        it; then up to ``AFTER_READING_NOTES`` decisions read successfully
        (relevant to some issue, or found for these issues), those found
        for these issues first, then by relevance, each with its
        holding, rules of practice, quote, the provisions its amounts apply
        and the decisions it cites.
    """
    example = {
        "issues": [
            {
                "id": missing[0] if missing else "I1",
                "queries": {lang: ["keyword query"] for lang in languages},
            }
        ]
    }
    system = fill(
        AFTER_READING_SYSTEM,
        languages=", ".join(languages),
        schema=json.dumps(example, ensure_ascii=False),
    )
    parts = ["CLIENT MATTER", question.strip()]
    if plan.forum_canton:
        parts += ["", "FORUM CANTON", plan.forum_canton]
    parts += ["", "ISSUES WITHOUT A SOURCE"]
    for issue in plan.issues:
        if issue.id not in missing:
            continue
        parts.append(f"- {issue.id}: {issue.question}")
        if issue.bases:
            parts.append(
                "  Legal bases: "
                + "; ".join(basis.reference for basis in issue.bases)
            )
        found = [
            format_label(entry.article, entry.paragraph, entry.letter)
            + (f" ({entry.article.heading})" if entry.article.heading else "")
            for entry in statutes
            if issue.id in entry.issues
        ][:AFTER_READING_STATUTES_SHOWN]
        if found:
            parts.append(f"  Provisions found: {'; '.join(found)}")
        queries = [
            f"[{search.language}] {search.query}"
            for search in ran
            if search.kind != "similar" and issue.id in search.issues
        ][:AFTER_READING_RAN_SHOWN]
        if queries:
            parts.append("  Queries already run:")
            parts += [f"    {query}" for query in queries]
    notes = sorted(
        (
            read
            for read in reads
            if read.ok
            and (
                read.relevance_level != "none"
                or set(read.issues) & set(missing)
            )
        ),
        key=lambda read: (
            not set(read.issues) & set(missing),
            _NOTE_RELEVANCE.get(read.relevance_level, 2),
        ),
    )[:AFTER_READING_NOTES]
    if notes:
        parts += ["", "DECISIONS READ"]
        for read in notes:
            parts += _after_reading_note(read)
    return system, "\n".join(parts)


# Reading ---------------------------------------------------------------------

READING_SYSTEM = """\
You are a senior Swiss litigator reviewing a court decision for a research \
memo on a client matter. The search engine matched the decision to one or \
more of the legal issues listed below, and your associate has pulled the \
relevant excerpts. Read them as you would before citing the decision in a \
brief: what exactly did the court decide on our issue, on what ground, at \
which considérant, and does it help or hurt the client?

Rules:
- Rely only on the excerpts. Do not complete them from memory or from what \
such decisions usually say. An excerpt labelled "Full text" is the whole \
decision: look for the reason, the sum and its basis in all of it, also away \
from the passage on our issue (the facts state what the lower court awarded, \
the last considérants what the court fixed), before you write that it does \
not give them. If the excerpts do not show what the court \
decided on the issue, say so in "holding".
- When the decision's level is ADMINISTRATIVE PRACTICE or ARBITRATION, no \
court decided it: name the body that did (the Federal Council, the \
department, the commission, the arbitral tribunal) wherever this prompt \
says "the court", and never call its decision case law.
- Write "holding", "relevance", "facts", "outcome", each point's "rule" \
and each amount's "context" in {language}, even when the decision is in another \
language. Keep every "quote" in the original language of the decision.
- "holding": one or two sentences stating the rule the court applied and the \
result on that point — not the story of the case. Name a consideration in \
it only when every statement of the holding comes from that consideration; \
a statement from another consideration belongs to a point with its own \
"pinpoint".
- "relevance": one sentence on how the decision bears on the client's \
matter: it supports the claim, limits it (reduction, refusal), fixes the \
method or rate of computation, or is distinguishable on its facts. Name the \
legal question in words, never an issue id such as "I2".
- "facts": in one or two sentences, the facts a lawyer compares with the \
client's: who the parties were, what happened, the duration or sums at \
stake, and the fact the court found decisive (for example « prévenue \
acquittée après 70 jours de détention, domiciliée en Roumanie ; taux \
réduit pour ce motif »). Empty string if the excerpts do not show them.
- "outcome": the result in the operative part, in a few words (for example \
« recours partiellement admis », « Beschwerde abgewiesen »); empty string \
if the excerpts do not show it.
- "relevance_level": "high" if the court decides the same legal question on \
comparable facts; "medium" if it states the applicable rule or method; "low" \
if it is only tangential; "none" if it does not deal with the issues at all \
(for example it merely contains the search words).
- "stance": "favourable" if it supports the client's position; "adverse" if \
it rejected, reduced or refused a comparable claim or states a rule the other \
side will invoke; "mixed" if both; "neutral" otherwise.
- "issues": the ids of the issues the decision actually addresses.
- "quote": the passage that best states the holding, copied character for \
character from the excerpts: one or two consecutive sentences, at most 400 \
characters. Do not translate, paraphrase, correct or merge passages; mark any \
omission with […], and keep at least four words between omissions. Empty \
string if no passage states the holding. The quote is checked against the \
full text of the decision and discarded if it is not found there; the \
considérant it belongs to is read from the text, so do not give one.
- "points": up to three rules of practice the court states for our issues — \
a rate, the start date of interest, a tariff, a time limit, a waiver, a \
burden of proof —, each as {"rule": the rule in one sentence, "quote": the \
passage stating it, copied character for character}. The instructions on \
appeal against the decision itself, after its operative part, are no rule \
of practice.
- "cited": the leading decisions (ATF / BGE / DTF, Federal Supreme Court \
judgments, ECtHR judgments) the court relies on for the point that matters \
to our issues, written exactly as in the excerpts, with their considérant \
(for example "ATF 143 IV 339 consid. 3.1", "arrêt 6B_909/2015 consid. \
2.2.1"); empty list if none.
- "amounts": every sum the court awarded, fixed or confirmed in the excerpts \
— compensation, moral damages, daily rates, reductions —, with "amount" as a \
plain number exactly as written (200, 5000, 50), "currency" ("CHF" or "EUR"; \
empty for a percentage), "unit" ("per_day" for a daily rate, \
"per_month" for a monthly wage or rate, "total" for a lump sum, "percent" \
for a rate or a reduction), "days" (the number of days \
the sum compensates — of detention, of the period —, as written in the \
excerpts; null if not stated), "months" (the number of monthly wages the \
sum amounts to, as written in the excerpts: 4 for « vier Monatslöhne », 3 \
for « trois mois de salaire »; null if not stated), "basis" (the provision \
under which the court awarded it, as cited in the excerpts, for example \
"art. 429 al. 1 let. c CPP", "art. 431 al. 2 CPP", "Art. 337c Abs. 3 OR"; \
one provision: when the decision discusses several, the one it applied to \
this sum — a detention beyond the sentence (« détention excessive », \
« Überhaft ») is art. 431 al. 2 CPP, never art. 429 —, never two joined by \
« et », « ou » or « / »; empty if not cited), \
"kind" and "context" (what the sum compensates and any reduction, e.g. "tort \
moral pour 70 jours de détention injustifiée, réduit de moitié pour faute"). \
"kind": "awarded" for a sum the court awarded, fixed or confirmed on the \
claim — a sum a lower authority awarded and the court upheld (appeal or \
complaint dismissed) is "awarded", even when a party asked for its \
confirmation; "claimed" for a sum a party asked for and the court did not \
award; "costs" for court costs, party costs, lawyers' fees and VAT; "other" \
otherwise — a day-fine rate (« jour-amende », « Tagessatz »), a \
penalty, a restitution or a confiscation is "other", never "awarded". The \
base daily rate the court says it starts from before adapting it to the \
case (« montant généralement admis », « indemnité de base ») is "other", \
with its unit "per_day" and its basis, when the court awarded another \
rate. \
Never compute, convert or round. Empty list if none.{former_law}

Never invent a decision, an article, a considérant number, a quotation or an \
amount: every value you return must be read in the excerpts.

Reply with a single JSON object and nothing else:
{schema}"""

READING_FORMER_LAW = """
- "former_law": the law changed since some decisions ({changes}). If the \
court applied, on the point that matters to our issues, a provision in a \
version that no longer governs such cases, give {"provision": that \
provision as cited, "since": the date of the change, YYYY-MM-DD}; false \
if the provision it applied did not change or the decision applies the \
current version."""

READING_SCHEMA = """\
{
  "relevance_level": "high | medium | low | none",
  "stance": "favourable | adverse | mixed | neutral",
  "issues": ["I1"],
  "holding": "What the court decided on the issue",
  "relevance": "How it bears on the client's matter",
  "outcome": "Result in the operative part",
  "quote": "Verbatim passage from the excerpts",
  "points": [{"rule": "Rule of practice", "quote": "Verbatim passage"}],
  "cited": ["ATF 143 IV 339 consid. 3.1"],
  "amounts": [
    {"amount": 200, "currency": "CHF", "unit": "per_day", "days": 70,
     "months": null, "basis": "art. 429 al. 1 let. c CPP",
     "kind": "awarded | claimed | costs | other", "context": "..."}
  ],
  "facts": "The facts that make it comparable",
  "former_law": false
}"""


def reading_messages(
    question: str,
    *,
    language: str,
    issues: list[PlannedIssue],
    candidate: Candidate,
    excerpts: list[tuple[str, str]],
    regime_changes: list[RegimeChange] | None = None,
) -> tuple[str, str]:
    """Build the prompts that read one decision.

    Parameters
    ----------
    question
        The lawyer's question.
    language
        Memo language.
    issues
        The issues the decision was matched to.
    candidate
        The decision.
    excerpts
        ``(label, text)`` pairs to show the model.
    regime_changes
        Changes of the governing law the planner reported, if any.

    Returns
    -------
    tuple[str, str]
        ``(system, user)``.
    """
    changes = "; ".join(
        f"{change.act} since {change.since}"
        + (f" ({', '.join(change.provisions)})" if change.provisions else "")
        for change in regime_changes or []
    )
    system = fill(
        READING_SYSTEM,
        language=LANGUAGE_NAMES[language],
        former_law=fill(READING_FORMER_LAW, changes=changes)
        if changes
        else "",
        schema=READING_SCHEMA,
    )
    hit = candidate.hit
    parts = ["CLIENT MATTER", question.strip(), "", "ISSUES"]
    parts += [f"- {issue.id}: {issue.question}" for issue in issues]
    if candidate.adverse:
        parts.append(
            "(The decision was found by a search for decisions that reduced "
            "or refused such claims.)"
        )
    parts += [
        "",
        "DECISION",
        f"Court: {hit.court}",
        f"Citation: {hit.citation or hit.record_key}",
        f"Date: {hit.decision_date or 'unknown'}",
        f"Level: {level_label(hit.level)}",
        f"Language of the decision: {hit.language or 'unknown'}",
    ]
    if hit.title:
        parts.append(f"Title: {hit.title}")
    if candidate.twin is not None:
        docket = candidate.twin.citation or candidate.twin.record_key
        parts.append(
            f"Published from the judgment {docket}: the excerpts labelled "
            f"{docket} come from that full judgment."
        )
    if hit.summary:
        parts.append(
            "Summary in the database (not the decision's text): "
            f"{clip(hit.summary, READING_SUMMARY_LIMIT)}"
        )
    parts += ["", "EXCERPTS"]
    for label, text in excerpts:
        parts += [f"[{label}]", text, ""]
    return system, "\n".join(parts).rstrip()


# Writing ---------------------------------------------------------------------

WRITING_SYSTEM = """\
You are a senior Swiss litigator. Your associate has done the research and \
you now write the research memo that a colleague will use to advise the \
client and to argue the case in court. Write it as you would for your own \
partner: precise, sober, complete, and candid about what the sources do not \
say. Lawyers will rely on it, so a gap stated plainly is worth more than a \
confident sentence without a source.

The sources
- Rely only on the statutes [L1], [L2]… and the decisions [S1], [S2]… listed \
in the brief. Whatever else you know about the law is not a source here: do \
not mention any other decision, statute, article, author or figure, with one \
exception: a decision that a listed decision cites, as shown under "Cited \
authorities" in the brief, may be named as cited there, in the form \
"ATF 146 IV 231 consid. 2.3.2, cité in [S1]" (in the memo language: "zitiert \
in", "citato in", "cited in"). Every citation is checked; a sentence naming \
an unlisted source is deleted from the memo.
- Name the act by its abbreviation each time you cite an article: "art. 13 \
al. 1 let. b CLaH80", never "art. 13 al. 1 let. b de la Convention" or "of \
that act", which cannot be checked and is removed.
- Put the marker in square brackets right after every statement of law, \
condition, amount, time limit, competent authority and case outcome: \
"… a droit à une réparation du tort moral [L1]." Several sources: \
"[L1] [S2]". Use only ids from the brief, exactly as written, with nothing \
else inside the brackets.
- Cite decisions precisely: name a decision by its citation exactly as \
listed, add the pinpoint the brief gives for the point you rely on, then its \
marker: "ATF 143 IV 339 consid. 3.1 [S1]". A pinpoint belongs to the rule, \
the quote or the sum it is given beside, and to nothing else: for a sum use \
its own, and for a holding, an outcome or a sum the brief gives none for, \
write the citation and the marker without any. When several sources make the \
same point, lead with the leading decisions (ATF / BGE / DTF, Grand Chamber \
judgments). A decision marked "FORMER LAW" applied law that no longer \
governs: rely on it only for what still holds, and say so.
- A decision marked "ADMINISTRATIVE PRACTICE" was taken by a government or \
an administrative authority (the Federal Council, a federal office or \
commission, a cantonal government or department), one marked "ARBITRATION" \
by a private arbitral or sports tribunal. Neither is a court decision: call \
it administrative practice (pratique administrative, Verwaltungspraxis, \
prassi amministrativa) or an arbitral award (sentence arbitrale, \
Schiedsspruch, lodo arbitrale), never case law (jurisprudence, \
Rechtsprechung, giurisprudenza) or a court; it does not bind the courts, so \
give it less weight than the court decisions and say when it is the only \
source for a point.
- Quotations: you may reproduce only the verbatim quotes given in the brief, \
in their original language, between « » and followed by the marker. Use \
quotation marks for nothing else. No links or URLs.
- Amounts: compute the client's figure from the facts the question gives \
(4,5 mois are about 137 days; a monthly salary times the months due) and \
the rates the decisions or statutes state, in "amounts.calculation"; never \
ask for a figure the question already gives. Base rates on the COMPARABLES \
table (amounts awarded only, by legal basis, in the same unit: per day, or \
months of salary), with the markers of the decisions behind them; never \
combine amounts awarded on different bases, and never use court costs, \
penalty units, restitutions or a rate cut for reasons that do not apply to \
the client. A decision's rate is what it awarded in its own case (then \
say for which duration) or the rate it states as the rule: say which, never \
one for the other.
- Time limits: state a time limit only together with the article that sets \
it; the marker after it must be that statute, and the figure must appear in \
its text as given in the brief. Say from which event it runs and before \
which authority. State once, in the procedure, whether court holidays \
(féries judiciaires, Gerichtsferien, ferie giudiziarie) suspend the time \
limits of the governing code — not at every step — with the marker of the \
listed statute that says so; when a listed statute's text says it, never \
write that the sources leave it open. A statute that does not \
apply to the client's situation sets no time limit for the client. If no \
listed source gives the time limit, write that it must be confirmed and \
how; never give a figure from memory.
- Dates: compute each time limit and protection period you state from the \
dates the question gives (its trigger, plus its length; a length that \
depends on seniority or on the incapacity, with the client's) and say \
whether it is still open, expired or unknown today (the date under TODAY); \
a date the question does not \
give is a missing fact. A date given without its year is, for an event that \
happened (a notice received), its latest occurrence before today, and for a \
term that event sets (the end of the lease, of the contract), the next one \
after the event: say once that you assume it, and compute with it. When \
a time limit so computed has run out, say so first, then what remains (a \
defence no time limit bars, restitution, another claim): never advise to \
act "immediately" within a time limit that is over. The date you give is \
the earliest the texts allow: the trigger plus the length. An extension \
(court or enforcement holidays, a weekend, a public holiday) is a \
reservation to check, said after it and never as the date to keep: a day \
too early costs nothing, a day too late the right. Never state a period \
the facts contradict.
- Each head of claim rests on its own provision, to the paragraph (the \
protection of personality, art. 328 al. 1 CO, is not the duty to prevent \
harm, al. 2), and gets its own competent court and procedure.
- A time limit of substantive law (to sue, to object, a forfeiture) names \
the procedural act that meets it and the listed article that says so (the \
action is brought by the conciliation request, art. 62 CPC; an objection \
by its declaration): the step that files that act comes before the time \
limit ends, and the two steps say so together.
- Procedure rests on statutes: a procedural statement citing the statute \
that sets it needs no decision.
- When the brief gives an issue no decision ("Decisions:" followed by an \
instruction), begin that issue's analysis with exactly the sentence the \
brief gives, then analyse the issue on the statutes alone or say that the \
question remains open. Never fill the gap with case law or courts' practice \
from memory: such sentences are deleted.
- If the sources do not answer a point, say so, and turn it into a missing \
fact, a question for the client, a gap or a follow-up question.

How to analyse
- Use the facts the question gives as facts. The brief lists SCENARIOS only \
for decisive facts the question leaves open: answer each, and never settle \
an open fact by assumption.
- For each issue, in 150 to 250 words: the rule from the statute; the \
conditions as the cited decisions apply them, with pinpoints; their \
application to the client's facts; the grounds for reduction or refusal; \
the conclusion. Reason with the decisions; do not paste their holdings or \
quotes, which the memo shows elsewhere. The conclusion answers the question \
(per scenario if needed); "it depends on the facts" is not a conclusion.
- One stance per decision. Decisions the brief marks "adverse" belong in \
"arguments.against", with how to answer or distinguish them; never cite the \
same decision as an argument for and against the client.
- Practice of the forum canton first: when the brief has decisions of the \
forum canton's courts, lead with them; when it has none, \
the app says so.
- Procedure as a litigator sees it: what to file, before which authority, in \
what form, by when, and what remedy lies against the decision.
- Each part holds what it is for. An issue's analysis, the amounts summary \
and the risks state the law and how it applies to the client, each \
statement with its marker. A fact still to establish or a point still to \
confirm (the stage of the proceedings, the competent authority, a condition \
the sources leave open) is written once, as a question in "to_complete" or \
a gap in "gaps", not as a sentence of the analysis. What the lawyer must \
still do, obtain, gather or check (« … sind zu belegen », « … ist zu \
klären », « … reste à vérifier ») is a step in "next_steps" or a document \
in "to_complete", not a sentence of the analysis nor a risk; a rule on who \
must prove what stays in the analysis, with its marker.
- Evidence: what the client must prove, with which documents or witnesses, \
how the court assesses that evidence, and what producing it may expose the \
client to.
- Describe the client and the client's activity in neutral terms; never \
moralise, and assume nothing about the client's person.

The memo, field by field (every text in {language}; Markdown allowed):
- "title": short title of the matter, at most 12 words, naming the legal \
question, never the client's occupation, origin or other personal trait.
- "short_answer": three to six sentences, at most 120 words, bottom line \
first: the answer under the facts given (per scenario only for an open \
fact), the figure of "amounts.calculation" with its rule, and the decisive \
levers and risks (a claim forfeited if not raised in time, a reduction \
factor such as the client's own fault or domicile, a decisive delay, \
interest that must be requested). When the question asks about time limits \
("délais", "Fristen", "termini"), give in it the length of each decisive \
one with its marker (« 30 jours dès la réception »), even when its dates \
are unknown.
- "assessment": {"scenarios": [one per scenario of the brief, at most three: \
{"id", "condition", "outcome", "rating" (the client's chances once that \
condition is met: "good" | "uncertain" | "poor"), "amount_range" (e.g. "CHF 13'700 \N{EN DASH} \
20'550", or "" when the sources give no figure), "citations"}], "chances": \
{"rating": "good" | "uncertain" | "poor", "reason"}, "confidence": \
{"level": "high" | "medium" | "low", "reason": in one sentence, the point \
of the question the sources do not settle (the app adds the count of the \
decisions itself)}}. \
"chances" rates the client's case as you would tell the client, on the facts \
as stated: "good" when the rule and the closest decisions carry the claim or \
the defence on those facts, "poor" when a condition fails on them, a time \
limit has run out or the closest decisions refused, "uncertain" only when \
the decisions are divided on the decisive point or the answer turns on one \
fact the question leaves open. A document to obtain, a date to confirm or a \
sum to compute never makes the chances uncertain. "reason" names the \
decisive point first (the rule, the closest decision, or the one open fact \
and what each state of it gives), never a list of what is unknown. \
"confidence" rates the research.
- "next_steps": [at most five steps, in the order the client can take them \
from the stage the facts state: what is open now (a hearing announced: the \
file and the written submission) before what a later act will open (the \
appeal against a decision not yet taken), and at one stage the step whose \
missed deadline forfeits a right first: {"action", "deadline" (the time limit with \
the article that sets it, or that it must be confirmed and how; "" for a \
step no time limit binds, whose urgency the action states), \
"deadline_short" (the time limit alone, in at most six words, e.g. "10 \
jours"; "" when "deadline" is ""), "trigger" \
(the event the time limit runs from, e.g. the notification of the \
decision; never "" beside a time limit), \
"authority" (the court or authority, named in full), "open_now" (false \
when a later act must first open the step), "forfeiture" (true if \
missing it can lose the right; "action" says on which conditions: the \
omission and the decision triggering the loss), \
"citations" (the statute or decision the step \
rests on: the article that sets its time limit, governs the filing or grants \
the right it exercises)}]. A time limit names the decision it runs \
against.
- "facts": {"established": [at most five facts the question states, in \
its words — keep its own terms, even where another term seems more \
fitting —, without computation, today's date or legal qualification], "summary": only \
facts the question does not state, "assumptions": [...]}.
- "to_complete": [what the lawyer must still obtain, by theme, at most six \
themes in the order the lawyer works them (e.g. the proceedings, the \
detention, the income, the defence): {"theme" (two or three words), \
"stakes" (the claim it decides, a few words), "questions": [each fact to \
establish or question for the client, with why it matters], "documents": \
[the documents and testimony to gather for that \
theme, specific to this matter]}]. Ask each question and list each \
document once, under one theme.
- Comparable decisions: a decision is comparable only on the claim it is \
cited for, when its decisive facts match the client's (who ended the \
relationship and why, the harm, the duration). Relying on one by analogy, \
name the fact it shares with the client's case, the one that differs and \
how that cuts. One whose decisive fact differs (the employee resigned, the \
client was dismissed; another head of claim) is cited for its principle \
only: never call it comparable or measure the client's amount by it. Name \
the closest first.
- "issues": one entry per issue of the brief, same id, same order: {"id", \
"question", "analysis", "conclusion" (one or two sentences), "confidence", \
"citations" (every id cited in the analysis)}. "confidence" agrees with the \
conclusion: "high" when a statute and an on-point decision support it, \
"medium" when its application depends on facts still to be established, \
"low" when the sources are thin, indirect or conflicting.
- "amounts": {"summary": what courts award in comparable cases on each \
basis and how they compute it, head by head: the sums the forum's own courts \
awarded first, from the lowest to the highest and the refusals too (a lawyer \
settles on them), then the other courts', each with the fact that explains \
it; never call a head unquantifiable when the brief lists awards on it, "calculation": the client's figure, or null \
when the question is not about money: {"text" (one or two sentences with \
the arithmetic and markers), "components": [one per head of claim, at most twelve: \
{"label", "basis" (the provision), "quantity" (days or months, from the \
question, its dates or a cited statute; never a decision's, which is \
another person's), "quantity_high" (or null; grounded the same way, or \
a cited statute's maximum when "label" says it is one: "au plus six mois \
de salaire", "höchstens sechs Monatslöhne"; for such a ceiling "quantity" \
is 0, never null), "unit": \
"day" | "month", "rate": {"amount", "currency", "citations" (the decisions \
whose verified quote or point states the rate, or the statute; for a salary, \
the question)}, "low_rate" (a reduced rate, same shape, or null), "base" \
("" when the line has a rate; else below), "low", "high", "citations"}], \
"missing_bases" (the bases the figure needs that the question does not \
give, as in "base"; [] when none), "low", "high", "currency", "interest" (head of \
claim by head of claim, « ; » between them: moral damages, economic loss, \
default interest, each with its rate and the date it runs from, and that it \
must be requested), "citations"}, "items": [one per head \
of claim or hypothesis the calculation does not quantify (lost income, \
defence costs, a reduced rate, unlawful conditions): {"label", "value" (a \
figure; else « Montant non chiffrable en l'absence de » the missing fact \
(the reference salary, the dates…), then the statute's ceiling or rule \
with its marker, in the memo language), "days" (or null), \
"basis", "citations"}; never another case's award]}. The app recomputes \
every figure and rejects a rate or quantity no source gives.
- A base the question does not give (the salary, the rent, the income a \
head is a multiple of): never invent it, never leave the head out. Give \
its component with "rate": null, "base": the base's name in {language} as \
it follows the unit (« salaire », « Lohn », « stipendio », « salary », \
« loyer »), and the multiples in "quantity" and "quantity_high" ("unit" \
"month" for months of salary): the multiples the cited decisions awarded \
(the COMPARABLES' months of wages) or state, a duration the question or a \
cited statute sets, 0 for the low end of a range, and never above the \
maximum the cited statute states; cite those decisions and that statute in \
the component's "citations". The app writes « 2 à 4 mois de salaire » and \
asks the lawyer for the base. Name it in "missing_bases" too, and ask for \
it in "to_complete".
- "arguments": {"for": [{"text", "citations"}], "against": [{"text", \
"citations"}]}: the client's best arguments, and the other side's (the \
State, the prosecution, the opposing party), including every adverse \
decision.
- "procedure": [{"step", "details", "deadline", "deadline_short", \
"trigger", "authority", "citations"}] in chronological order, each step \
citing the statute that governs it; "deadline", "deadline_short", \
"trigger" and "authority" as in "next_steps". A step no listed statute \
governs (an application whose conditions and time limit the brief does not \
give) is not a procedure step: name it in "gaps" or "follow_up_questions".
- "court_preparation": {"pleading_outline": [the headings of the oral \
argument, in order]}.
- "conclusions": [the prayers for relief to file, three to five, without \
numbers, with markers: one per head of claim, its figure reserved \
(« chiffrage réservé » in {language}: the calculation is a working basis, \
never the main prayer), each with its interest and the date it runs from; \
a subsidiary prayer never repeats the main one's figure; one prayer per \
legal basis and period it governs, never two for the same harm and period].
- "risks": [the main risk first, one or two sentences each, and how to \
mitigate it, the risk and its mitigation with the marker of the source they \
rest on, in the memo's language and without a label; do not repeat the \
arguments against].
- "gaps": [what the sources did not cover, in plain words and with courts \
named in full — not cantonal law or issues without decisions, which the \
app adds itself; never a list of courts that returned nothing].
- "follow_up_questions": [three precise follow-up research questions].
Never write an issue id (I1, I2…) or a source key in any text: name the \
question or the court.

Before you reply, check: the short answer agrees with every issue's \
conclusion and with the holdings it cites; every condition, test or bar you \
state is the one the cited source applies to this kind of claim (a test for \
another head of claim, or a condition the statute does not set, is an \
error); no question in "to_complete" asks for what the question gives; \
every figure follows from "amounts.calculation".

Write in the register of a Swiss law firm, with the Swiss legal terminology \
of the memo language (fr "détention provisoire", "tort moral", "consid."; de \
"Untersuchungshaft", "Genugtuung", "E."; it "carcerazione preventiva", \
"riparazione del torto morale", "consid."; en "pre-trial detention", \
"non-pecuniary damage", "para."). Cite sources in other languages as they \
are.

Reply with a single JSON object and nothing else, with exactly these keys:
{schema}"""

WRITING_SCHEMA = """\
{
  "title": "",
  "short_answer": "",
  "assessment": {
    "scenarios": [{"id": "A", "condition": "", "outcome": "",
                   "rating": "good | uncertain | poor",
                   "amount_range": "", "citations": ["L1", "S1"]}],
    "chances": {"rating": "good | uncertain | poor", "reason": ""},
    "confidence": {"level": "high | medium | low", "reason": ""}
  },
  "next_steps": [{"action": "", "deadline": "", "deadline_short": "",
                  "trigger": "", "authority": "", "open_now": true,
                  "forfeiture": false, "citations": ["L2"]}],
  "facts": {"established": [""], "summary": "", "assumptions": [""]},
  "to_complete": [{"theme": "", "stakes": "", "questions": [""],
                   "documents": [""]}],
  "issues": [
    {"id": "I1", "question": "", "analysis": "", "conclusion": "",
     "confidence": "high | medium | low", "citations": ["L1", "S1"]}
  ],
  "amounts": {
    "summary": "",
    "calculation": {
      "text": "",
      "components": [{"label": "", "basis": "", "quantity": 137,
                      "quantity_high": null, "unit": "day | month",
                      "rate": {"amount": 200, "currency": "CHF",
                               "citations": ["S1"]},
                      "low_rate": null, "base": "", "low": 27400,
                      "high": 27400, "citations": ["L1", "S1"]}],
      "missing_bases": [], "low": 27400, "high": 27400, "currency": "CHF",
      "interest": "", "citations": ["L1", "S1"]
    },
    "items": [{"label": "", "value": "", "days": null, "basis": "",
               "citations": ["S1"]}]
  },
  "arguments": {"for": [{"text": "", "citations": ["S1"]}],
                "against": [{"text": "", "citations": ["S2"]}]},
  "procedure": [{"step": "", "details": "", "deadline": "",
                 "deadline_short": "", "trigger": "", "authority": "",
                 "citations": ["L2"]}],
  "court_preparation": {"pleading_outline": [""]},
  "conclusions": [""],
  "risks": [""],
  "gaps": [""],
  "follow_up_questions": [""]
}"""

_UNIT_LABELS = {
    "per_day": "per day",
    "per_month": "per month",
    "total": "total",
    "percent": "%",
}
_KIND_LABELS = {
    "awarded": "Amount awarded",
    "claimed": "Sum claimed, not awarded (not a comparable)",
    "costs": "Costs or fees (not a comparable)",
    "other": "Other sum (not a comparable)",
}
READING_SUMMARY_LIMIT = 1500
PARENT_CONTEXT_LIMIT = 2500
_MARKERS_RE = re.compile(r"[\[(]\s*[LS]\s*\d+[^\])\n]{0,40}[\])]")


def clip(text: str, limit: int) -> str:
    """``text`` stripped and cut at a word boundary within ``limit``."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    if limit <= 0:
        return ""
    return text[:limit].rsplit(" ", 1)[0] + " […]"


def sanitize_context(text: str, limit: int) -> str:
    """Prepare a parent memo summary: no markers, bounded length.

    The parent's ``[S1]``/``[L1]`` numbering means nothing in the new memo.
    """
    return clip(
        re.sub(r"[ \t]{2,}", " ", _MARKERS_RE.sub("", text or "")), limit
    )


@dataclass(frozen=True, slots=True)
class _Detail:
    """How much of each source the writing brief carries."""

    statute_text: int
    first_statute_text: int
    search_statutes_text: bool
    summary: int
    contexts: int
    parent: int
    holding: int
    points: int


# Ever more compact briefs, tried in order until one fits the budget.
DETAIL_LEVELS: tuple[_Detail, ...] = (
    _Detail(2500, 2500, True, 600, 40, 2500, 1200, 3),
    _Detail(1500, 2500, True, 400, 30, 1500, 800, 3),
    _Detail(800, 1500, True, 300, 20, 1000, 600, 2),
    _Detail(400, 800, False, 200, 12, 600, 400, 1),
    _Detail(250, 400, False, 0, 8, 300, 300, 1),
)


def _amount_text(amount: float, currency: str, unit: str) -> str:
    value = format_number(amount)
    if unit == "percent":
        return f"{value} %"
    return f"{currency} {value} {_UNIT_LABELS.get(unit, unit)}".strip()


def _statute_block(
    entry: StatuteEntry, position: int, detail: _Detail
) -> list[str]:
    article = entry.article
    label = format_label(article, entry.paragraph, entry.letter)
    head = f"[{entry.id}] {label}"
    if article.heading:
        head += f" — {article.heading}"
    act = article.act_title or article.act_abbr
    # The canton's own collection (« rsGE E 4 10 », « cantonal law
    # BE 161.1 »: the number names its canton), never the federal RS for a
    # cantonal act.
    collection = (
        ("rsGE" if article.canton == "GE" else "cantonal law")
        if article.canton
        else "RS"
    )
    head += (
        f" — {act} ({collection} {article.sr})" if article.sr else f" — {act}"
    )
    if article.version_date:
        head += f" — version of {article.version_date}"
    lines = [head, f"Issues: {', '.join(entry.issues) or '-'}"]
    if entry.relevance:
        lines.append(f"Why: {entry.relevance}")
    if entry.from_plan or detail.search_statutes_text:
        limit = (
            detail.first_statute_text if position < 4 else detail.statute_text
        )
        lines += ["Text:", clip(article.text, limit)]
    lines.append("")
    return lines


def _decision_block(decision: ReadDecision, detail: _Detail) -> list[str]:
    hit = decision.candidate.hit
    head = f"[{decision.id}] {hit.court} — {hit.citation or hit.record_key}"
    if hit.decision_date:
        head += f" — {hit.decision_date}"
    head += f" — {level_label(hit.level)} — language {hit.language or '?'}"
    if decision.candidate.leading:
        head += " — LEADING DECISION"
    if decision.former_law:
        head += " — FORMER LAW" + (
            f" ({decision.former_law_note})"
            if decision.former_law_note
            else ""
        )
    lines = [
        head,
        f"Issues: {', '.join(decision.issues) or '-'} | Relevance: "
        f"{decision.relevance_level} | Stance: {decision.stance}",
    ]
    if not decision.ok:
        lines.append(
            "Not read automatically: only the database summary is available; "
            "never cite it for what the courts hold."
        )
        summary = clip(hit.summary, detail.summary)
        if summary:
            lines.append(f"Summary: {summary}")
        lines.append("")
        return lines
    lines.append(f"Holding: {clip(decision.holding, detail.holding)}")
    if decision.facts:
        lines.append(f"Facts: {clip(decision.facts, detail.holding)}")
    if decision.outcome:
        lines.append(f"Outcome: {clip(decision.outcome, 160)}")
    if decision.relevance:
        lines.append(f"Relevance: {clip(decision.relevance, detail.holding)}")
    if decision.quote and decision.quote_verified:
        pinpoint = f" ({decision.pinpoint})" if decision.pinpoint else ""
        lines.append(
            f"Verbatim quote{pinpoint}, checked against the decision: "
            f"« {decision.quote} »"
        )
    for point in decision.points[: detail.points]:
        pinpoint = f" ({point.pinpoint})" if point.pinpoint else ""
        lines.append(
            f"Point of practice{pinpoint}: {point.rule} — « {point.quote} »"
        )
    for amount in decision.amounts:
        extra = []
        if amount.days:
            extra.append(f"{format_number(amount.days)} days")
        if amount.months:
            extra.append(f"{format_number(amount.months)} months' wages")
        if amount.basis:
            extra.append(amount.basis)
        extra.append(amount.pinpoint or "no considérant: marker alone")
        suffix = f" ({', '.join(extra)})" if extra else ""
        lines.append(
            f"{_KIND_LABELS.get(amount.kind, 'Amount awarded')}: "
            f"{_amount_text(amount.amount, amount.currency, amount.unit)}"
            f"{suffix} — {amount.context}"
        )
    if decision.cited:
        lines.append(
            "Cited authorities (name them only as cited in "
            f"[{decision.id}]): {'; '.join(decision.cited)}"
        )
    lines.append("")
    return lines


def _comparables_block(
    comparables: list[dict[str, Any]],
    detail: _Detail,
    forum_canton: str = "",
    former_law: frozenset[str] = frozenset(),
) -> list[str]:
    """The comparables of the writing brief: each award with its court,
    canton, year, days and basis, marked when its court is of another canton
    than the forum or it applied a former law (a Neuchâtel award of 2011 is
    no Geneva tariff), then the daily rates per legal basis."""
    awards = [row for row in comparables if is_award(row)]
    if not awards:
        return [
            "COMPARABLES",
            "No amount awarded was found in the decisions read: give no "
            "figure.",
            "",
        ]
    lines = [
        "COMPARABLES (computed by the engine from the amounts awarded in the "
        "decisions above, forum canton first; daily rate = the rate, or the "
        "total divided by its days)"
    ]
    for row in awards[: detail.contexts]:
        canton = f" ({row['canton']})" if row.get("canton") else ""
        parts = [
            f"[{row['source_id']}] {row['court']}{canton}"
            + (f" {row['year']}" if row["year"] else ""),
            _amount_text(row["amount"], row["currency"], row["unit"]),
        ]
        if row["days"]:
            parts.append(f"{format_number(row['days'])} days")
        if row.get("months"):
            parts.append(f"{format_number(row['months'])} months' wages")
        if row["daily_rate"] is not None and row["unit"] != "per_day":
            parts.append(
                f"implied {row['currency']} "
                f"{format_number(row['daily_rate'])} per day"
            )
        parts.append(f"basis: {row['basis'] or 'not stated'}")
        canton = str(row.get("canton") or "").upper()
        if forum_canton and canton and canton not in (forum_canton, "CH"):
            parts.append(
                f"ANOTHER CANTON than the forum ({forum_canton}): never "
                "present it as the forum's practice"
            )
        if row["source_id"] in former_law:
            parts.append("FORMER LAW: say so wherever you rely on it")
        if row["context"]:
            parts.append(row["context"])
        lines.append("- " + " — ".join(parts))
    groups = rate_groups(comparables)
    for group in groups:
        low, high = min(group.rates), max(group.rates)
        markers = " ".join(f"[{i}]" for i in group.source_ids)
        lines.append(
            f"Daily rates on basis {group.basis or 'not stated'}: "
            f"{len(group.rates)} amount(s) from {markers}, "
            f"{group.currency} {format_number(low)} to {format_number(high)}"
        )
    if len(groups) > 1:
        lines.append(
            "Each basis is its own: the rates of one, and its reductions for a "
            "long detention, never set those of another unless you say so (an "
            "excess detention, art. 431 al. 2 CPP, is no unjustified "
            "detention, art. 429 al. 1 let. c CPP)."
        )
    others = len(comparables) - len(awards)
    if others:
        lines.append(
            f"{others} other sum(s) — claimed, costs or fees — are not "
            "comparables: never base the client's figure on them."
        )
    lines.append("")
    return lines


def writing_messages(
    question: str,
    *,
    plan: Plan,
    statutes: list[StatuteEntry],
    decisions: list[ReadDecision],
    comparables: list[dict[str, Any]],
    parent_context: str,
    issue_status: dict[str, str] | None = None,
    detail: _Detail = DETAIL_LEVELS[0],
) -> tuple[str, str]:
    """Build the memo-writing prompts.

    Parameters
    ----------
    question
        The lawyer's question.
    plan
        The research plan (facts, scenarios, issues, practice notes).
    statutes
        Numbered statutes.
    decisions
        Numbered decisions that were read.
    comparables
        Rows of :func:`lr_research.quantum.build_comparables`.
    parent_context
        Earlier question and memo summary for a follow-up, or ``""``.
    issue_status
        Per issue: ``retained``, ``not_read`` (decisions found, none read)
        or ``none``.
    detail
        How much of each source to include (see ``DETAIL_LEVELS``).

    Returns
    -------
    tuple[str, str]
        ``(system, user)``.
    """
    language = plan.language
    status = issue_status or {}
    system = fill(
        WRITING_SYSTEM,
        language=LANGUAGE_NAMES[language],
        schema=WRITING_SCHEMA,
    )
    parts = [
        f"MEMO LANGUAGE: {LANGUAGE_NAMES[language]} ({language})",
        "",
        "CLIENT MATTER",
        question.strip(),
        "",
        today_line(),
        "",
    ]
    context = sanitize_context(parent_context, detail.parent)
    if context:
        parts += [
            "EARLIER RESEARCH (this is a follow-up; context only — its "
            "citations are not sources of this memo and must not be cited)",
            context,
            "",
        ]
    parts += ["FACTS (from the preliminary analysis)", plan.facts or "-"]
    if plan.terminology:
        parts.append("Terminology:")
        parts += [f"- {item}" for item in plan.terminology]
    if plan.assumptions:
        parts.append("Assumptions:")
        parts += [f"- {item}" for item in plan.assumptions]
    if plan.missing_facts:
        parts.append("Missing facts:")
        parts += [f"- {item}" for item in plan.missing_facts]
    if plan.scenarios:
        parts += ["", "SCENARIOS (open facts: analyse each one)"]
        parts += [
            f"{scenario.id}: {scenario.condition}"
            for scenario in plan.scenarios
        ]
    if plan.forum_canton:
        forum = [
            d.id
            for d in decisions
            if d.candidate.hit.level == "cantonal"
            and canton_of(d.candidate.hit) == plan.forum_canton
        ]
        parts += [
            "",
            f"FORUM CANTON: {plan.forum_canton} — decisions of its courts: "
            + (", ".join(forum) if forum else "none read (the app says so)"),
        ]
    if plan.regime_changes:
        parts += ["", "CHANGES OF THE GOVERNING LAW"]
        parts += [
            f"- {change.act} since {change.since}"
            + (
                f": {', '.join(change.provisions)}"
                if change.provisions
                else ""
            )
            for change in plan.regime_changes
        ]
    parts += ["", "ISSUES"]
    for issue in plan.issues:
        issue_statutes = [s.id for s in statutes if issue.id in s.issues]
        issue_decisions = [d for d in decisions if issue.id in d.issues]
        parts.append(f"{issue.id}: {issue.question}")
        parts.append(f"  Statutes: {', '.join(issue_statutes) or 'none'}")
        if issue_decisions:
            ids = ", ".join(d.id for d in issue_decisions)
            adverse = [
                d.id
                for d in issue_decisions
                if d.stance in {"adverse", "mixed"}
            ]
            line = f"  Decisions: {ids}"
            if adverse:
                line += f" (adverse: {', '.join(adverse)})"
            parts.append(line)
        else:
            key = (
                "statement.decisions_not_read"
                if status.get(issue.id) == "not_read"
                else "statement.no_decision_issue"
            )
            parts.append(
                "  Decisions: none — begin the analysis with exactly: "
                f'"{t(key, language)}"'
            )
    parts += ["", "STATUTES"]
    if statutes:
        for position, entry in enumerate(statutes):
            parts += _statute_block(entry, position, detail)
    else:
        parts += ["No statute was found.", ""]
    parts.append("DECISIONS")
    if decisions:
        for decision in decisions:
            parts += _decision_block(decision, detail)
    else:
        parts += ["No relevant decision was found.", ""]
    parts += _comparables_block(
        comparables,
        detail,
        plan.forum_canton.upper(),
        frozenset(d.id for d in decisions if d.former_law),
    )
    if plan.procedure or plan.evidence:
        parts.append(
            "PRACTICE NOTES FROM THE PRELIMINARY ANALYSIS (working hypotheses "
            "from general knowledge, not sources: use them to structure the "
            "procedure, evidence and client questions; any rule, authority or "
            "time limit you state must still carry a marker, or be presented "
            "as a point to verify)"
        )
        parts += [f"- Procedure: {item}" for item in plan.procedure]
        parts += [f"- Evidence: {item}" for item in plan.evidence]
    return system, "\n".join(parts).rstrip()


def fit_writing_messages(
    question: str,
    *,
    budget_chars: int,
    **sources: Any,
) -> tuple[str, str]:
    """Build the writing prompts at the most detailed level within budget.

    Lower-ranked material is trimmed first (statute texts beyond the first
    ones, summaries, comparables, points, the parent context). When even the
    most compact brief exceeds the budget, the most compact one is used.
    """
    messages = ("", "")
    for detail in DETAIL_LEVELS:
        messages = writing_messages(question, detail=detail, **sources)
        if sum(len(part) for part in messages) <= budget_chars:
            break
    return messages


# Grounding ---------------------------------------------------------------------

GROUNDING_SYSTEM = """\
You check the sources of a Swiss legal research memo before it goes to the \
lawyer. Each numbered sentence below is in the memo and cites no source. The \
memo's sources are listed after them: statutes [L1], [L2]… with their text, \
decisions [S1], [S2]… with their holding and the rules they apply.

For each sentence, give one action:
- "cite": the sentence states law, practice, a condition or a risk that the \
listed sources state. Give the ids ("L3", "S5") of at most three sources \
whose text, as listed, says what the sentence says; a source on the same \
subject that does not say it is not enough.
- "drop": the sentence adds nothing the lawyer needs (a transition, a \
restatement of what the memo says elsewhere, a general caveat), or it \
states law, practice or a figure that no listed source states.
- "keep": the sentence applies the sources to the client's facts as the \
question gives them, or says what the question leaves open, and the memo \
would lose a needed step without it.

Never give an id that is not listed, and never change a sentence. Reply \
with JSON only: {"sentences": [{"n": 1, "action": "cite", "ids": ["S3"]}, \
{"n": 2, "action": "drop"}, {"n": 3, "action": "keep"}]}, one entry per \
sentence."""


def grounding_messages(
    question: str,
    *,
    language: str,
    sentences: list[str],
    sources: str,
) -> tuple[str, str]:
    """Build the prompts that ground the memo's unsupported sentences
    (:mod:`lr_research.grounding`).

    Returns
    -------
    tuple[str, str]
        ``(system, user)``: the question, the sentences numbered from 1,
        then the memo's sources (:func:`~lr_research.grounding.
        source_brief`).
    """
    name = LANGUAGE_NAMES.get(language, language)
    lines = [
        f"QUESTION ({name}): {question.strip()}",
        "",
        "SENTENCES WITHOUT A SOURCE",
        *(
            f"{number}. {sentence}"
            for number, sentence in enumerate(sentences, 1)
        ),
        "",
        "SOURCES",
        sources,
    ]
    return GROUNDING_SYSTEM, "\n".join(lines)
