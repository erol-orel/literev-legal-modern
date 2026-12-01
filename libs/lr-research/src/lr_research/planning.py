"""Planning stage: the model analyses the question and plans the searches."""

from __future__ import annotations

import re

from typing import Any

from lr_contracts.research import LLMPort

from .i18n import normalize_language
from .llm import SchemaError, as_text, as_text_list, call_json
from .model import Plan, PlannedBasis, PlannedIssue
from .prompts import planning_messages

MAX_ISSUES = 6
MAX_BASES_PER_ISSUE = 10
MAX_QUERIES_PER_LANGUAGE = 4
MAX_ADVERSE_PER_LANGUAGE = 2
PLANNING_MAX_TOKENS = 9000

# Boolean operators and quoting. "OR" is kept: it is also the German
# abbreviation of the Code of Obligations ("Art. 41 OR").
_OPERATOR_RE = re.compile(r"\b(?:AND|NOT|ET|OU|UND|ODER)\b|[\"“”«»()+]")
_SPACE_RE = re.compile(r"\s+")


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
        Whether English queries for the ECHR are wanted.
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
    query_languages = list(languages) + (
        ["en"] if include_international else []
    )
    return call_json(
        llm,
        system=system,
        user=user,
        validate=lambda raw: validate_plan(
            raw,
            query_languages=query_languages,
            fallback_language=fallback_language,
        ),
        max_tokens=PLANNING_MAX_TOKENS,
    )


def clean_query(text: str) -> str:
    """Strip boolean operators, quotes and extra spaces from a query."""
    cleaned = _OPERATOR_RE.sub(" ", text)
    return _SPACE_RE.sub(" ", cleaned).strip(" ,;.-")[:200]


def _queries(
    value: object, languages: list[str], limit: int, default_language: str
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
    for lang, items in pairs:
        if lang not in collected:
            continue
        for item in items if isinstance(items, list) else [items]:
            query = clean_query(as_text(item, 300))
            known = {q.lower() for q in collected[lang]}
            if query and query.lower() not in known:
                if len(collected[lang]) < limit:
                    collected[lang].append(query)
    return collected


def _bases(value: object) -> list[PlannedBasis]:
    bases: list[PlannedBasis] = []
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
        if reference and reference not in {b.reference for b in bases}:
            bases.append(PlannedBasis(reference, why))
        if len(bases) >= MAX_BASES_PER_ISSUE:
            break
    return bases


def _facts(value: object) -> str:
    if isinstance(value, dict):
        value = value.get("summary") or value.get("facts")
    if isinstance(value, list):
        return "\n".join(as_text_list(value))
    return as_text(value, 3000)


def validate_plan(
    raw: dict[str, Any],
    *,
    query_languages: list[str],
    fallback_language: str,
) -> Plan:
    """Turn the model's planning JSON into a :class:`Plan`.

    Parameters
    ----------
    raw
        The model's JSON object.
    query_languages
        Languages queries are expected in (Swiss languages, plus ``en``
        when the ECHR is searched).
    fallback_language
        Memo language when the reply gives no supported language.

    Returns
    -------
    Plan
        Issues are renumbered ``I1``…; an issue without any query gets one
        built from its own wording.

    Raises
    ------
    SchemaError
        When the reply lists no usable issue or no query at all.
    """
    language = normalize_language(raw.get("language"), fallback_language)
    default_query_language = (
        language if language in query_languages else query_languages[0]
    )
    issues: list[PlannedIssue] = []
    raw_issues = raw.get("issues")
    for entry in raw_issues if isinstance(raw_issues, list) else []:
        if isinstance(entry, str):
            entry = {"question": entry}
        if not isinstance(entry, dict):
            continue
        question = as_text(entry.get("question") or entry.get("issue"), 600)
        if not question:
            continue
        issues.append(
            PlannedIssue(
                id=f"I{len(issues) + 1}",
                question=question,
                bases=_bases(entry.get("legal_bases")),
                queries=_queries(
                    entry.get("queries"),
                    query_languages,
                    MAX_QUERIES_PER_LANGUAGE,
                    default_query_language,
                ),
                adverse_queries=_queries(
                    entry.get("adverse_queries"),
                    query_languages,
                    MAX_ADVERSE_PER_LANGUAGE,
                    default_query_language,
                ),
            )
        )
        if len(issues) >= MAX_ISSUES:
            break
    if not issues:
        raise SchemaError(
            '"issues" must list at least one legal issue with a "question"'
        )
    if not any(any(issue.queries.values()) for issue in issues):
        raise SchemaError(
            'no issue has any search query under "queries"; give two to four '
            "keyword queries per language for each issue"
        )
    for issue in issues:
        if not any(issue.queries.values()):
            issue.queries[default_query_language] = [
                clean_query(issue.question)
            ]
    return Plan(
        language=language,
        title=as_text(raw.get("title"), 200),
        facts=_facts(raw.get("facts")),
        assumptions=as_text_list(raw.get("assumptions")),
        missing_facts=as_text_list(raw.get("missing_facts")),
        issues=issues,
        procedure=as_text_list(raw.get("procedure")),
        evidence=as_text_list(raw.get("evidence")),
    )
