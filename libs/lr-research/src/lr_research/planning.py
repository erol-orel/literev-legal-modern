"""Planning stage: the model analyses the question and plans the searches."""

from __future__ import annotations

import re

from typing import Any

from lr_contracts.research import (
    MEMO_MAX_ISSUES,
    MEMO_MAX_SCENARIOS,
    LLMPort,
)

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
from .procedure import add_procedural_bases
from .prompts import planning_messages
from .text import fold

MAX_ISSUES = MEMO_MAX_ISSUES
MAX_BASES_PER_ISSUE = 12
MAX_QUERIES_PER_LANGUAGE = 4
MAX_ADVERSE_PER_LANGUAGE = 2
MAX_ECHR_PER_LANGUAGE = 3
MAX_SCENARIOS = MEMO_MAX_SCENARIOS
# The issue the planner's extra issues are folded into keeps their provisions
# and searches, up to this many times the caps of one issue.
FOLDED_FACTOR = 2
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
        The validated research plan, with the forum's procedural provisions
        added (:func:`~lr_research.procedure.add_procedural_bases`).
    """
    system, user = planning_messages(
        question,
        languages=languages,
        include_international=include_international,
        parent_context=parent_context,
    )
    plan: Plan = call_json(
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
    add_procedural_bases(plan)
    return plan


def clean_query(text: str) -> str:
    """Strip boolean operators, quotes and extra spaces from a query."""
    cleaned = _OPERATOR_RE.sub(" ", text)
    return _SPACE_RE.sub(" ", cleaned).strip(" ,;.-")[:200]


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
        provisions = tuple(as_text_list(entry.get("provisions"), limit=8))
        changes.append(RegimeChange(act, since, provisions))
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
        issue = PlannedIssue(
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
        )
        if len(issues) >= MAX_ISSUES:
            caps.cut.add("issues")
            fold_issue(issues[-1], issue)
            continue
        issues.append(issue)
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
                "warn.plan_issues_folded",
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
        forum_canton=_forum(raw.get("forum_canton")) or canton_in(question),
    )


def fold_issue(into: PlannedIssue, extra: PlannedIssue) -> None:
    """Fold an issue beyond the cap into the last one kept.

    Its provisions and searches are kept (up to ``FOLDED_FACTOR`` times the
    caps of one issue), so the research still covers it; the memo analyses
    it within that issue.
    """
    known = {basis.reference for basis in into.bases}
    for basis in extra.bases:
        if len(into.bases) >= MAX_BASES_PER_ISSUE * FOLDED_FACTOR:
            break
        if basis.reference not in known:
            into.bases.append(basis)
            known.add(basis.reference)
    for mine, theirs, limit in (
        (into.queries, extra.queries, MAX_QUERIES_PER_LANGUAGE),
        (
            into.adverse_queries,
            extra.adverse_queries,
            MAX_ADVERSE_PER_LANGUAGE,
        ),
        (into.echr_queries, extra.echr_queries, MAX_ECHR_PER_LANGUAGE),
    ):
        for language, queries in theirs.items():
            kept = mine.setdefault(language, [])
            for query in queries:
                if len(kept) >= limit * FOLDED_FACTOR:
                    break
                if query.lower() not in {q.lower() for q in kept}:
                    kept.append(query)


# Names of a canton and of its main towns in the four languages, folded
# (lower case, no accents): what makes a question name its forum.
_CANTON_NAMES: dict[str, tuple[str, ...]] = {
    "GE": ("geneve", "genf", "ginevra", "geneva", "genevois", "genevoise"),
    "VD": ("vaud", "waadt", "lausanne", "vaudois", "vaudoise"),
    "NE": ("neuchatel", "neuenburg"),
    "JU": ("delemont",),
    "FR": ("fribourg", "freiburg", "friburgo"),
    "VS": ("valais", "wallis", "vallese", "sion", "sitten"),
    "BE": ("berne", "bern", "berna", "bernois", "bienne", "biel"),
    "TI": ("tessin", "ticino", "lugano", "bellinzona", "locarno"),
    "ZH": ("zurich", "zurigo", "zurcher", "winterthur"),
    "BS": ("bale", "basel", "basilea", "basler"),
    "LU": ("lucerne", "luzern", "lucerna", "luzerner"),
    "SG": ("st. gallen", "st gallen", "saint-gall", "san gallo"),
    "AG": ("aargau", "argovie", "argovia", "aarau"),
    "GR": ("graubunden", "grisons", "grigioni", "chur", "coire"),
}
_CANTON_RES = {
    code: re.compile(r"\b(?:" + "|".join(map(re.escape, names)) + r")\b")
    for code, names in _CANTON_NAMES.items()
}


# The seats of the federal courts name no forum when they stand for the
# court: « Tribunal fédéral à Lausanne », « Bundesstrafgericht in
# Bellinzona », « recourir à Lausanne » (the Federal Court), « aller à
# Bellinzone ». Folded text.
_SEATS = (
    r"(?:lausanne|bellinzon[ae]|st\.? gallen|saint-gall|san gallo|luzern"
    r"|lucerne)"
)
_FEDERAL_SEAT_RE = re.compile(
    r"\b(?:(?:tribunal|tribunale|court|gericht)\w*[^.;\n]{0,30}?"
    r"(?:federa\w*|supreme)|bundes\w*gericht\w*|tf|bger|tpf|taf|bstger"
    r"|bvger)\b[^.;\n]{0,25}?\b" + _SEATS + r"\b"
    r"|\b(?:recour\w*|recours|aller|monter|weiterzieh\w*|gelangen|gehen"
    r"|ricorrere|ricorso|appeal\w*)\s+(?:jusqu'\s*)?(?:a|au|nach|in|fino a"
    r"|to)\s+" + _SEATS + r"\b"
)


def canton_in(question: str) -> str:
    """The canton the question names (« à Genève », « Zürcher
    Arbeitsgericht »), when it names exactly one; ``""`` otherwise.

    A federal court's seat does not name a forum: « recours au Tribunal
    fédéral à Lausanne » leaves the canton unknown.
    """
    folded = _FEDERAL_SEAT_RE.sub(" ", fold(question or ""))
    found = [code for code, name in _CANTON_RES.items() if name.search(folded)]
    return found[0] if len(found) == 1 else ""
