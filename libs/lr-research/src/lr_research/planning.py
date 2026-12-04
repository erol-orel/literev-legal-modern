"""Planning stage: the model analyses the question and plans the searches."""

from __future__ import annotations

import re

from typing import Any

from lr_contracts.research import LLMPort

from .i18n import normalize_language, t
from .llm import SchemaError, as_text, as_text_list, call_json
from .model import (
    CANTON_LANGUAGES,
    Plan,
    PlannedBasis,
    PlannedIssue,
    RegimeChange,
    Scenario,
)
from .prompts import planning_messages

MAX_ISSUES = 8
MAX_BASES_PER_ISSUE = 12
MAX_QUERIES_PER_LANGUAGE = 4
MAX_ADVERSE_PER_LANGUAGE = 2
MAX_ECHR_PER_LANGUAGE = 3
MAX_SCENARIOS = 6
# A HyDE passage is a long OR query: kept short so it matches the point at
# issue rather than the whole field, in at most two languages per issue.
MAX_HYDE_CHARS = 400
MAX_HYDE_LANGUAGES = 2
ECHR_LANGUAGES: tuple[str, ...] = ("en", "fr")
PLANNING_MAX_TOKENS = 12000

# Boolean operators and quoting. "OR" is kept: it is also the German
# abbreviation of the Code of Obligations ("Art. 41 OR").
_OPERATOR_RE = re.compile(r"\b(?:AND|NOT|ET|OU|UND|ODER)\b|[\"“”«»()+]")
_SPACE_RE = re.compile(r"\s+")
_DATE_RE = re.compile(r"^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?")
_LANGUAGE_NAMES = {
    "french": "fr",
    "français": "fr",
    "francais": "fr",
    "german": "de",
    "deutsch": "de",
    "allemand": "de",
    "italian": "it",
    "italiano": "it",
    "italien": "it",
    "english": "en",
    "anglais": "en",
}


def plan_research(
    question: str,
    llm: LLMPort,
    *,
    languages: list[str],
    include_international: bool,
    parent_context: str,
    fallback_language: str,
) -> Plan:
    """Run the planning stage.

    Parameters
    ----------
    question
        The lawyer's question.
    llm
        Chat-model port.
    languages
        Swiss query languages.
    include_international
        Whether queries for the ECHR are wanted.
    parent_context
        Earlier question and memo summary for a follow-up, or ``""``.
    fallback_language
        Memo language when the model does not give a supported one.

    Returns
    -------
    Plan
        The validated research plan.
    """
    system, user = planning_messages(
        question,
        languages=languages,
        include_international=include_international,
        parent_context=parent_context,
    )
    return call_json(
        llm,
        system=system,
        user=user,
        validate=lambda raw: validate_plan(
            raw,
            query_languages=list(languages),
            fallback_language=fallback_language,
            international=include_international,
        ),
        max_tokens=PLANNING_MAX_TOKENS,
    )


def clean_query(text: str, limit: int = 200) -> str:
    """Strip boolean operators, quotes and extra spaces from a query.

    A query longer than ``limit`` is cut at the last word that fits.
    """
    cleaned = _SPACE_RE.sub(" ", _OPERATOR_RE.sub(" ", text)).strip(" ,;.-")
    if len(cleaned) <= limit:
        return cleaned
    head = cleaned[: limit + 1]
    cut = head.rsplit(" ", 1)[0] if " " in head else head[:limit]
    return cut.strip(" ,;.-")


class _Caps:
    """Records which caps cut the model's plan short."""

    def __init__(self) -> None:
        self.cut: set[str] = set()


def _queries(
    value: object,
    languages: list[str] | tuple[str, ...],
    limit: int,
    default_language: str,
    caps: _Caps,
) -> dict[str, list[str]]:
    collected: dict[str, list[str]] = {lang: [] for lang in languages}
    pairs: list[tuple[str, object]] = []
    if isinstance(value, dict):
        pairs = [
            (str(lang).lower()[:2], items) for lang, items in value.items()
        ]
    elif isinstance(value, list):
        for entry in value:
            if isinstance(entry, dict):
                pairs.append(
                    (
                        str(entry.get("language") or default_language).lower()[
                            :2
                        ],
                        entry.get("query") or entry.get("queries"),
                    )
                )
            else:
                pairs.append((default_language, entry))
    elif isinstance(value, str):
        pairs = [(default_language, value)]
    for lang, items in pairs:
        if lang not in collected:
            continue
        for item in items if isinstance(items, list) else [items]:
            query = clean_query(as_text(item, 300))
            known = {q.lower() for q in collected[lang]}
            if not query or query.lower() in known:
                continue
            if len(collected[lang]) >= limit:
                caps.cut.add("queries")
                continue
            collected[lang].append(query)
    return collected


def _hyde(
    value: object, languages: list[str], default_language: str
) -> dict[str, str]:
    """The issue's decision-style passages, one per query language.

    Operators and quotes are stripped as in a query; each passage is cut to
    ``MAX_HYDE_CHARS`` at a word and at most ``MAX_HYDE_LANGUAGES`` are kept.
    """
    if isinstance(value, str):
        value = {default_language: value}
    passages: dict[str, str] = {}
    for lang, text in value.items() if isinstance(value, dict) else ():
        code = str(lang).strip().lower()
        passage = clean_query(
            as_text(text, 2 * MAX_HYDE_CHARS), MAX_HYDE_CHARS
        )
        if (
            code in languages
            and passage
            and code not in passages
            and len(passages) < MAX_HYDE_LANGUAGES
        ):
            passages[code] = passage
    return passages


def _forum(value: object) -> str:
    """The forum canton's two-letter code, or ``""`` when not a canton."""
    code = as_text(value, 10).upper()
    return code if code in CANTON_LANGUAGES else ""


def _bases(value: object, caps: _Caps) -> list[PlannedBasis]:
    bases: list[PlannedBasis] = []
    if isinstance(value, (dict, str)):
        value = [value]
    if not isinstance(value, list):
        return bases
    for entry in value:
        if isinstance(entry, dict):
            reference = as_text(
                entry.get("reference") or entry.get("article"), 200
            )
            why = as_text(entry.get("why") or entry.get("reason"), 500)
        else:
            reference, why = as_text(entry, 200), ""
        if not reference or reference in {b.reference for b in bases}:
            continue
        if len(bases) >= MAX_BASES_PER_ISSUE:
            caps.cut.add("bases")
            break
        bases.append(PlannedBasis(reference, why))
    return bases


def _facts(value: object) -> str:
    if isinstance(value, dict):
        value = value.get("summary") or value.get("facts")
    if isinstance(value, list):
        return "\n".join(as_text_list(value))
    return as_text(value, 3000)


def _language(value: object, fallback: str) -> str:
    if isinstance(value, str):
        named = _LANGUAGE_NAMES.get(value.strip().lower())
        if named:
            return named
    return normalize_language(value, fallback)


def _scenarios(value: object, caps: _Caps) -> list[Scenario]:
    scenarios: list[Scenario] = []
    for entry in value if isinstance(value, list) else []:
        if isinstance(entry, dict):
            condition = as_text(
                entry.get("condition") or entry.get("label"), 400
            )
            given = as_text(entry.get("id"), 3)
        else:
            condition, given = as_text(entry, 400), ""
        if not condition:
            continue
        if len(scenarios) >= MAX_SCENARIOS:
            caps.cut.add("scenarios")
            break
        ids = {scenario.id for scenario in scenarios}
        scenario_id = (
            given.upper()
            if given.isalnum() and given.upper() not in ids
            else chr(ord("A") + len(scenarios))
        )
        scenarios.append(Scenario(scenario_id, condition))
    return scenarios


def _regime_changes(value: object) -> list[RegimeChange]:
    changes: list[RegimeChange] = []
    for entry in value if isinstance(value, list) else []:
        if not isinstance(entry, dict):
            continue
        act = as_text(entry.get("act"), 40)
        match = _DATE_RE.match(as_text(entry.get("since"), 20))
        if not act or not match:
            continue
        year, month, day = match.groups()
        since = f"{year}-{month or '01'}-{day or '01'}"
        changes.append(RegimeChange(act, since))
    return changes[:4]


def validate_plan(
    raw: dict[str, Any],
    *,
    query_languages: list[str],
    fallback_language: str,
    international: bool = True,
) -> Plan:
    """Turn the model's planning JSON into a :class:`Plan`.

    Parameters
    ----------
    raw
        The model's JSON object.
    query_languages
        Swiss languages queries are expected in.
    fallback_language
        Memo language when the reply gives no supported language.
    international
        Whether ECHR queries are kept (``echr_queries``; English queries
        under ``queries`` are read as ECHR queries too).

    Returns
    -------
    Plan
        Issues are renumbered ``I1``…; an issue without any query gets one
        built from its own wording; every cap that cut the plan short is
        recorded in ``warnings``.

    Raises
    ------
    SchemaError
        When the reply lists no usable issue or no query at all.
    """
    language = _language(raw.get("language"), fallback_language)
    default_query_language = (
        language if language in query_languages else query_languages[0]
    )
    caps = _Caps()
    issues: list[PlannedIssue] = []
    raw_issues = raw.get("issues")
    entries = raw_issues if isinstance(raw_issues, list) else []
    for entry in entries:
        if isinstance(entry, str):
            entry = {"question": entry}
        if not isinstance(entry, dict):
            continue
        question = as_text(entry.get("question") or entry.get("issue"), 600)
        if not question:
            continue
        if len(issues) >= MAX_ISSUES:
            caps.cut.add("issues")
            break
        echr: dict[str, list[str]] = {}
        if international:
            echr = _queries(
                entry.get("echr_queries"),
                ECHR_LANGUAGES,
                MAX_ECHR_PER_LANGUAGE,
                "en",
                caps,
            )
            legacy = _queries(
                entry.get("queries"),
                ("en",),
                MAX_ECHR_PER_LANGUAGE,
                default_query_language,
                _Caps(),
            )
            for query in legacy["en"]:
                if query not in echr["en"]:
                    echr["en"].append(query)
        issues.append(
            PlannedIssue(
                id=f"I{len(issues) + 1}",
                question=question,
                bases=_bases(entry.get("legal_bases"), caps),
                queries=_queries(
                    entry.get("queries"),
                    query_languages,
                    MAX_QUERIES_PER_LANGUAGE,
                    default_query_language,
                    caps,
                ),
                adverse_queries=_queries(
                    entry.get("adverse_queries"),
                    query_languages,
                    MAX_ADVERSE_PER_LANGUAGE,
                    default_query_language,
                    caps,
                ),
                echr_queries=echr,
                hyde=_hyde(
                    entry.get("hyde"), query_languages, default_query_language
                ),
            )
        )
    if not issues:
        raise SchemaError(
            '"issues" must list at least one legal issue with a "question"'
        )
    if not any(
        any(issue.queries.values()) or any(issue.echr_queries.values())
        for issue in issues
    ):
        raise SchemaError(
            'no issue has any search query under "queries"; give two to four '
            "keyword queries per language for each issue"
        )
    for issue in issues:
        if not any(issue.queries.values()):
            issue.queries[default_query_language] = [
                clean_query(issue.question)
            ]
    scenarios = _scenarios(raw.get("scenarios"), caps)
    warnings = []
    if "issues" in caps.cut:
        warnings.append(
            t(
                "warn.plan_issues_truncated",
                language,
                kept=MAX_ISSUES,
                total=sum(1 for e in entries if e),
            )
        )
    if "bases" in caps.cut:
        warnings.append(
            t("warn.plan_bases_truncated", language, kept=MAX_BASES_PER_ISSUE)
        )
    if "queries" in caps.cut:
        warnings.append(t("warn.plan_queries_truncated", language))
    if "scenarios" in caps.cut:
        warnings.append(
            t("warn.plan_scenarios_truncated", language, kept=MAX_SCENARIOS)
        )
    return Plan(
        language=language,
        title=as_text(raw.get("title"), 200),
        facts=_facts(raw.get("facts")),
        assumptions=as_text_list(raw.get("assumptions")),
        missing_facts=as_text_list(raw.get("missing_facts")),
        issues=issues,
        procedure=as_text_list(raw.get("procedure")),
        evidence=as_text_list(raw.get("evidence")),
        terminology=as_text_list(raw.get("terminology")),
        scenarios=scenarios,
        regime_changes=_regime_changes(raw.get("regime_changes")),
        warnings=warnings,
        forum_canton=_forum(raw.get("forum_canton")),
    )


def plan_record(plan: Plan) -> dict[str, Any]:
    """The searches of a plan, in the planner's own JSON shape.

    Stored in the memo's ``search_trace.plan`` so that
    :func:`validate_plan` can rebuild the plan and the retrieval be replayed
    without the model.
    """
    return {
        "language": plan.language,
        "forum_canton": plan.forum_canton,
        "regime_changes": [
            {"act": change.act, "since": change.since}
            for change in plan.regime_changes
        ],
        "issues": [
            {
                "id": issue.id,
                "question": issue.question,
                "queries": issue.queries,
                "adverse_queries": issue.adverse_queries,
                "echr_queries": issue.echr_queries,
                "hyde": issue.hyde,
            }
            for issue in plan.issues
        ],
    }
