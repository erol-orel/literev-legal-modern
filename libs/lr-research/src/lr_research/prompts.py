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

from dataclasses import dataclass
from typing import Any

from .i18n import LANGUAGE_NAMES, t
from .model import (
    Candidate,
    Plan,
    PlannedIssue,
    ReadDecision,
    RegimeChange,
    StatuteEntry,
)
from .quantum import rate_groups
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
turns on them, and say why each one matters. Never settle such a fact by \
assumption: when the answer depends on it, branch, and give one scenario per \
possible state of the fact under "scenarios" — for example, for compensation \
after pre-trial detention: acquittal or dismissal; conviction with a sentence \
at least as long as the detention; conviction with a shorter sentence; \
detention or conditions of detention unlawful whatever the outcome; for a \
dismissal: notice given in time or not. Keep every scenario the facts leave \
open. Do not assume anything about the client as a person — nationality, \
residence status, criminal record, health, family, tax situation —: list \
these as missing facts and say how each would change the answer. Describe \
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
remedies; any constitutional or Convention dimension. Usually four to eight \
issues, each answerable on its own. Before you finish, check your list \
against this grid and add what is missing: (a) every alternative basis for \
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
letter, cite the article alone. For every procedural step, list both the \
provision that sets its time limit and the provisions on computation and \
court holidays of the code that governs that step (CPP: art. 89 and 90; CPC: \
art. 142 and 145; LTF: art. 44 to 46 and 100). Write each provision in the \
standard Swiss form with the official abbreviation of the act, one provision \
per entry: "art. 429 al. 1 let. c CPP", "Art. 337c Abs. 1 OR", \
"art. 271 al. 1 CO", "art. 82 cpv. 1 LEF", "art. 5 par. 5 CEDH". Do not cite \
cantonal law unless you know the exact abbreviation of the enactment, and \
then write the canton after it ("art. 12 LPers/VD"): a bare abbreviation is \
looked up as a federal act. Give \
the reason each provision matters in one short sentence. If the law \
governing the issues changed so that decisions under the former law no \
longer apply (for example the Swiss Code of Criminal Procedure replaced the \
cantonal codes on 1 January 2011), give the act and the date under \
"regime_changes".

5. Searches. For each issue write two to four keyword queries in each of \
these languages: {languages}, using the words of the statute in that \
language and the words judges use for the point at issue. Start each query \
with the article and the act abbreviation in that language whenever the \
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
angle: one query on the principle, one on how amounts or consequences are \
computed, one on the specific facts of the matter, one on the courts' \
practice (rates, interest, tariffs, time limits).{international}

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
        "title": "Short title of the matter, at most 12 words",
        "facts": "The facts exactly as stated",
        "forum_canton": "GE | VD | ZH | … or empty",
        "terminology": ["Lay term → statutory term (article)"],
        "assumptions": ["An assumption the analysis relies on"],
        "missing_facts": ["A fact the lawyer must establish, and why"],
        "scenarios": [
            {"id": "A", "condition": "One possible state of an open fact"}
        ],
        "issues": [issue],
        "regime_changes": [{"act": "CPP", "since": "2011-01-01"}],
        "procedure": [
            "Step: authority, form, time limit and governing code (hypothesis)"
        ],
        "evidence": ["What must be proved, by whom, and how"],
    }
    return json.dumps(example, ensure_ascii=False, indent=2)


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
    parts = ["CLIENT MATTER", question.strip()]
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
often a precise one on the facts); "forum court" for a court of the forum \
canton; then the issues whose searches found it.

Choose the {count} candidates most worth reading, best first:
- decisions that decide the same legal issue in a comparable situation \
(look closely at those a search put #1), and the leading decisions (ATF / \
BGE / DTF, Grand Chamber, the decisions most cited by the others) on that \
issue;
- for every issue listed, at least one decision on it, when there is one;
- decisions that refused or reduced such claims, so the memo can face the \
other side's authority;
- the decisions of the forum canton's courts on the point, if any.
Leave out decisions that only share a statute or a topic but decide \
another issue, however famous. Do not prefer a decision for its language. \
Candidates marked ADMINISTRATIVE PRACTICE or ARBITRATION were not decided \
by a court: choose them only where they bear on the issue (an authority's \
practice in the same matter), never in place of a court decision on the \
same point, and at most {practice} of them.

Reply with JSON only: {"pick": ["c3", "c0", ...]} with exactly the ids of \
the decisions you chose (at most {count}), best first."""

CHOOSING_PASSAGES = 2
CHOOSING_PASSAGE_CHARS = 300
CHOOSING_TITLE_CHARS = 150


def choosing_signals(candidate: Candidate, *, forum: bool) -> list[str]:
    """What the searches say of ``candidate``, for the chooser.

    ``leading`` for a published leading decision, ``cited by N`` when it
    earned a co-citation bonus, ``#N in a search`` for its best place in a
    keyword or similar search, ``forum court`` when ``forum``, and the
    issues it ranked high for (else those whose searches found it).
    """
    signals: list[str] = []
    if candidate.leading:
        signals.append("leading")
    if candidate.authority:
        signals.append(f"cited by {candidate.cited_by}")
    if candidate.contributions:
        signals.append(f"#{candidate.best_rank + 1} in a search")
    if forum:
        signals.append("forum court")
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
    forum_keys: frozenset[tuple[str, str]] = frozenset(),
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
    forum_keys
        Keys of the candidates decided by a court of the forum canton.

    Returns
    -------
    tuple[str, str]
        ``(system, user)``.
    """
    system = fill(CHOOSING_SYSTEM, count=str(count), practice=str(practice))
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
        signals = choosing_signals(
            candidate, forum=candidate.key in forum_keys
        )
        parts.append(
            f"[c{index}] {candidate.display} ({level}, "
            f"{hit.decision_date or 'no date'}"
            f"{'; ' + ', '.join(signals) if signals else ''}) "
            f"{clip(hit.title or '', CHOOSING_TITLE_CHARS)}"
        )
        if passages:
            parts.append(f"    {passages}")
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
such decisions usually say. If the excerpts do not show what the court \
decided on the issue, say so in "holding".
- When the decision's level is ADMINISTRATIVE PRACTICE or ARBITRATION, no \
court decided it: name the body that did (the Federal Council, the \
department, the commission, the arbitral tribunal) wherever this prompt \
says "the court", and never call its decision case law.
- Write "holding", "relevance", each point's "rule" and each amount's \
"context" in {language}. Keep every "quote" in the original language of the \
decision.
- "holding": one or two sentences stating the rule the court applied and the \
result on that point — not the story of the case.
- "relevance": one sentence on how the decision bears on the client's \
matter, naming the issue id (for example "I2"): it supports the claim, limits \
it (reduction, refusal), fixes the method or rate of computation, or is \
distinguishable on its facts.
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
passage stating it, copied character for character}.
- "cited": the leading decisions (ATF / BGE / DTF, Federal Supreme Court \
judgments, ECtHR judgments) the court relies on for the point that matters \
to our issues, written exactly as in the excerpts, with their considérant \
(for example "ATF 143 IV 339 consid. 3.1", "arrêt 6B_909/2015 consid. \
2.2.1"); empty list if none.
- "amounts": every sum the court awarded, fixed or confirmed in the excerpts \
— compensation, moral damages, daily rates, reductions —, with "amount" as a \
plain number exactly as written (200, 5000, 50), "currency" ("CHF" or "EUR"; \
empty for a percentage), "unit" ("per_day" for a daily rate, "total" for a \
lump sum, "percent" for a rate or a reduction), "days" (the number of days \
the sum compensates — of detention, of the period —, as written in the \
excerpts; null if not stated), "basis" (the provision under which the court \
awarded it, as cited in the excerpts, for example "art. 429 al. 1 let. c \
CPP", "art. 431 al. 2 CPP", "Art. 337c Abs. 3 OR"; empty if not cited) and \
"context" (what the sum compensates and any reduction, e.g. "tort moral pour \
70 jours de détention injustifiée, réduit de moitié pour faute"). Never \
compute, convert or round. A sum a party claimed and the court rejected is \
not an amount awarded. Empty list if none.{former_law}

Never invent a decision, an article, a considérant number, a quotation or an \
amount: every value you return must be read in the excerpts.

Reply with a single JSON object and nothing else:
{schema}"""

READING_FORMER_LAW = """
- "former_law": true if the court applied law that no longer governs such \
cases ({changes}), false otherwise."""

READING_SCHEMA = """\
{
  "relevance_level": "high | medium | low | none",
  "stance": "favourable | adverse | mixed | neutral",
  "issues": ["I1"],
  "holding": "What the court decided on the issue",
  "relevance": "How it bears on the client's matter (I1)",
  "quote": "Verbatim passage from the excerpts",
  "points": [{"rule": "Rule of practice", "quote": "Verbatim passage"}],
  "cited": ["ATF 143 IV 339 consid. 3.1"],
  "amounts": [
    {"amount": 200, "currency": "CHF", "unit": "per_day", "days": 70,
     "basis": "art. 429 al. 1 let. c CPP", "context": "..."}
  ],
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
        f"{change.act} since {change.since}" for change in regime_changes or []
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
- Put the marker in square brackets right after every statement of law, \
condition, amount, time limit, competent authority and case outcome: \
"… a droit à une réparation du tort moral [L1]." Several sources: \
"[L1] [S2]". Use only ids from the brief, exactly as written, with nothing \
else inside the brackets.
- Cite decisions precisely: name a decision by its citation exactly as \
listed, add the pinpoint the brief gives for the point you rely on, then its \
marker: "ATF 143 IV 339 consid. 3.1 [S1]". When several sources make the \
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
- Amounts: state only figures that appear in the brief. Base the amounts on \
the COMPARABLES table, which is computed from the decisions themselves: give \
the ranges it shows for each legal basis, with the markers of the decisions \
behind them, and never combine amounts awarded on different bases. When you \
estimate the client's claim (for example days of detention times a daily \
rate), write the computation out with its inputs and their markers, and \
call it an estimate.
- Time limits: state a time limit only together with the article that sets \
it, and say which procedural code governs it and whether court holidays \
(féries judiciaires, Gerichtsferien, ferie giudiziarie) suspend it under that \
code — the CPP, the CPC and the LTF differ on this. The marker after a time \
limit must be the statute that sets that time limit, and the figure must \
appear in that statute's text as given in the brief. Say from which event it \
runs (for example the notification of the reasoned decision) and how it is \
computed. If no listed source gives the time limit, write that it must be \
verified; never give a figure from memory.
- When the brief gives an issue no decision ("Decisions:" followed by an \
instruction), begin that issue's analysis with exactly the sentence the \
brief gives, then analyse the issue on the statutes alone or say that the \
question remains open. Never fill the gap with case law or courts' practice \
from memory: such sentences are deleted.
- If the sources do not answer a point, say so, and turn it into a missing \
fact, a question for the client, a gap or a follow-up question.

How to analyse
- When the answer depends on a fact the question leaves open, the brief \
lists SCENARIOS: analyse each one the facts leave open, and never settle the \
fact by assumption.
- For each issue: the rule from the statute; the conditions as the cited \
decisions apply them; their application to the client's facts; the contrary \
arguments and the grounds for reduction or refusal; the conclusion. Separate \
what is established from what depends on facts still to be proved.
- Face the adverse authority. Decisions the brief marks "adverse" — those \
that rejected, reduced or refused a comparable claim — belong in \
"arguments.against" with their markers, and the analysis must say how to \
answer or distinguish them.
- Procedure as a litigator sees it: what to file, before which authority, in \
what form, by when, and what remedy lies against the decision.
- Evidence: what the client must prove, with which documents or witnesses, \
how the court assesses that evidence, and what producing it may expose the \
client to.
- Describe the client and the client's activity in neutral terms; never \
moralise, and assume nothing about the client's person.

The memo, field by field (every text in {language}; Markdown allowed):
- "title": short title of the matter, at most 12 words.
- "short_answer": three to eight sentences, bottom line first. When the \
answer depends on an open fact, give it per scenario. For each: whether a \
claim exists, on what basis, a range in CHF with its computation, what it \
depends on, the main risk. Then the next action and its time limit, and your \
assessment of the chances (good, uncertain or poor) with the reason in one \
clause.
- "assessment": {"scenarios": [one per scenario of the brief: {"id", \
"condition", "outcome", "amount_range" (e.g. "CHF 13'700 \N{EN DASH} 20'550", or "" \
when the sources give no figure), "citations"}], "chances": {"rating": \
"good" | "uncertain" | "poor", "reason"}, "next_action": {"action", \
"deadline" (with its article), "citations"}}.
- "facts": {"summary": the facts as understood, "assumptions": [...], \
"missing_facts": [each fact still to establish, with why it matters]}.
- "issues": one entry per issue of the brief, same id, same order: {"id", \
"question", "analysis", "conclusion" (one or two sentences), "confidence", \
"citations" (every id cited in the analysis)}. "confidence" is "high" when a \
statute and an on-point decision support the conclusion, "medium" when the \
rule is clear but its application depends on facts still to be established, \
"low" when the sources are thin, indirect or conflicting.
- "amounts": {"summary": what courts award in comparable cases on each \
basis and how they compute it, "items": [{"label", "value" (e.g. "CHF 200 \
par jour"), "days" (the days the item covers, or null), "basis" (the \
provision), "citations"}]}. Leave "items" empty when the brief contains no \
figure.
- "arguments": {"for": [{"text", "citations"}], "against": [{"text", \
"citations"}]}: the client's best arguments, and the other side's (the \
State, the prosecution, the opposing party), including every adverse \
decision.
- "procedure": [{"step", "details", "deadline", "citations"}] in \
chronological order; "deadline" gives the time limit with its article and \
code, or says that it must be verified.
- "court_preparation": {"checklist": [what to do before the hearing], \
"evidence": [documents and testimony to gather, specific to this matter], \
"client_questions": [questions to put to the client], "pleading_outline": \
[the headings of the oral argument, in order]}.
- "draft": {"title": the filing to make (for example « Requête en \
indemnisation (art. 429 ss CPP) »), "outline": [one part of the filing per \
entry, in order and without numbers (the app numbers them) — conclusions in \
figures, facts, law, evidence offered — with markers]}.
- "risks": [strategic and procedural risks, and how to mitigate them; do not \
repeat the arguments against].
- "gaps": [what the sources did not cover or could not be checked — for \
example cantonal law, tariffs, a scenario without decisions].
- "follow_up_questions": [three precise follow-up research questions].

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
                   "amount_range": "", "citations": ["L1", "S1"]}],
    "chances": {"rating": "good | uncertain | poor", "reason": ""},
    "next_action": {"action": "", "deadline": "", "citations": ["L2"]}
  },
  "facts": {"summary": "", "assumptions": [""], "missing_facts": [""]},
  "issues": [
    {"id": "I1", "question": "", "analysis": "", "conclusion": "",
     "confidence": "high | medium | low", "citations": ["L1", "S1"]}
  ],
  "amounts": {"summary": "", "items": [{"label": "", "value": "",
              "days": null, "basis": "", "citations": ["S1"]}]},
  "arguments": {"for": [{"text": "", "citations": ["S1"]}],
                "against": [{"text": "", "citations": ["S2"]}]},
  "procedure": [{"step": "", "details": "", "deadline": "",
                 "citations": ["L2"]}],
  "court_preparation": {"checklist": [""], "evidence": [""],
                        "client_questions": [""], "pleading_outline": [""]},
  "draft": {"title": "", "outline": [""]},
  "risks": [""],
  "gaps": [""],
  "follow_up_questions": [""]
}"""

_UNIT_LABELS = {"per_day": "per day", "total": "total", "percent": "%"}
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
    head += f" — {act} (RS {article.sr})" if article.sr else f" — {act}"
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
        head += " — FORMER LAW"
    lines = [
        head,
        f"Issues: {', '.join(decision.issues) or '-'} | Relevance: "
        f"{decision.relevance_level} | Stance: {decision.stance}",
    ]
    if not decision.ok:
        lines.append(
            "Not read automatically: only the database summary is available."
        )
        summary = clip(hit.summary, detail.summary)
        if summary:
            lines.append(f"Summary: {summary}")
        lines.append("")
        return lines
    lines.append(f"Holding: {clip(decision.holding, detail.holding)}")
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
        if amount.basis:
            extra.append(amount.basis)
        suffix = f" ({', '.join(extra)})" if extra else ""
        lines.append(
            "Amount awarded: "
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
    comparables: list[dict[str, Any]], detail: _Detail
) -> list[str]:
    if not comparables:
        return [
            "COMPARABLES",
            "No amount was found in the decisions read: give no figure.",
            "",
        ]
    lines = [
        "COMPARABLES (computed by the engine from the amounts awarded in the "
        "decisions above; daily rate = the rate, or the total divided by its "
        "days)"
    ]
    for row in comparables[: detail.contexts]:
        parts = [
            f"[{row['source_id']}] {row['court']}"
            + (f" {row['year']}" if row["year"] else ""),
            _amount_text(row["amount"], row["currency"], row["unit"]),
        ]
        if row["days"]:
            parts.append(f"{format_number(row['days'])} days")
        if row["daily_rate"] is not None and row["unit"] != "per_day":
            parts.append(
                f"implied {row['currency']} "
                f"{format_number(row['daily_rate'])} per day"
            )
        parts.append(f"basis: {row['basis'] or 'not stated'}")
        if row["context"]:
            parts.append(row["context"])
        lines.append("- " + " — ".join(parts))
    for group in rate_groups(comparables):
        low, high = min(group.rates), max(group.rates)
        markers = " ".join(f"[{i}]" for i in group.source_ids)
        lines.append(
            f"Daily rates on basis {group.basis or 'not stated'}: "
            f"{len(group.rates)} amount(s) from {markers}, "
            f"{group.currency} {format_number(low)} to {format_number(high)}"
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
    if plan.regime_changes:
        parts += ["", "CHANGES OF THE GOVERNING LAW"]
        parts += [
            f"- {change.act} since {change.since}"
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
    parts += _comparables_block(comparables, detail)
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
