"""Planning stage: the model analyses the question and plans the searches."""

from __future__ import annotations

import re

from typing import Any

from lr_contracts.research import (
    MEMO_MAX_ISSUES,
    MEMO_MAX_SCENARIOS,
    LLMPort,
)

from .i18n import canton_name, normalize_language, t
from .llm import CallTrace, SchemaError, as_text, as_text_list, call_json
from .mentions import Article, is_queried, named_articles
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
# Before the cap of MAX_BASES_PER_ISSUE, and for the statutes' cap, the
# bases an issue's own queries name come first: the planner searched « 321
# CPC » and art. 321 al. 2 CPC was missing from all four G4 memos (audit S7).
# False keeps the reply's order (and the statutes' turns).
KEEP_QUERIED_BASES = True
# The cut provisions a warning names, at most.
MAX_NAMED_CUTS = 8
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
    trace: CallTrace | None = None,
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
    trace
        Filled with the model call's repair retry and truncations, when
        given (:class:`~lr_research.llm.CallTrace`).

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
            matter=question,
        ),
        max_tokens=PLANNING_MAX_TOKENS,
        trace=trace,
    )
    add_procedural_bases(plan)
    return plan


def clean_query(text: str) -> str:
    """Strip boolean operators, quotes and extra spaces from a query."""
    cleaned = _OPERATOR_RE.sub(" ", text)
    return _SPACE_RE.sub(" ", cleaned).strip(" ,;.-")[:200]


# Query languages a reply may use: those it is asked for are kept, the
# others (English under "queries", read as ECHR queries) are left out on
# purpose; any other key is recorded as dropped.
_QUERY_LANGUAGES = frozenset({"fr", "de", "it", "en"})


class _Caps:
    """Records which caps cut the model's plan short, and every part of
    the reply left out (for the memo's ``search_trace``)."""

    def __init__(self) -> None:
        self.cut: set[str] = set()
        self.dropped: list[dict[str, str]] = []
        # The issue whose parts are being read ("": the plan's own).
        self.issue = ""

    def drop(self, kind: str, value: str, reason: str, **extra: str) -> None:
        """Record one part of the reply left out."""
        record = {"kind": kind, "value": value, "reason": reason}
        if self.issue:
            record["issue"] = self.issue
        record.update(extra)
        self.dropped.append(record)


def _queries(
    value: object,
    languages: list[str] | tuple[str, ...],
    limit: int,
    default_language: str,
    caps: _Caps,
    kind: str = "query",
) -> dict[str, list[str]]:
    collected: dict[str, list[str]] = {lang: [] for lang in languages}
    pairs: list[tuple[str, object]] = []
    if isinstance(value, dict):
        pairs = list(value.items())
    elif isinstance(value, list):
        for entry in value:
            if isinstance(entry, dict):
                pairs.append(
                    (
                        entry.get("language") or default_language,
                        entry.get("query") or entry.get("queries"),
                    )
                )
            else:
                pairs.append((default_language, entry))
    elif isinstance(value, str):
        pairs = [(default_language, value)]
    for written, items in pairs:
        lang = str(written).lower()[:2]
        for item in items if isinstance(items, list) else [items]:
            query = clean_query(as_text(item, 300))
            if lang not in collected:
                if query and lang not in _QUERY_LANGUAGES:
                    caps.drop(
                        kind,
                        query,
                        "unknown_language",
                        language=as_text(written, 40),
                    )
                continue
            known = {q.lower() for q in collected[lang]}
            if not query or query.lower() in known:
                continue
            if len(collected[lang]) >= limit:
                caps.cut.add("queries")
                caps.drop(kind, query, "cap", language=lang)
                continue
            collected[lang].append(query)
    return collected


def _forum(value: object, caps: _Caps) -> str:
    """The forum canton's two-letter code, or ``""`` when not a canton."""
    written = as_text(value, 40)
    code = written.upper()
    if code in CANTON_LANGUAGES:
        return code
    if written:
        caps.drop("forum_canton", written, "not_a_canton")
    return ""


def _bases(
    value: object, caps: _Caps, queried: frozenset[Article] = frozenset()
) -> list[PlannedBasis]:
    """The issue's legal bases, at most ``MAX_BASES_PER_ISSUE``.

    With ``KEEP_QUERIED_BASES``, those that ``queried`` (the articles the
    issue's queries name) holds are kept first; the kept ones stay in the
    reply's order. Each basis cut is recorded in ``caps``.
    """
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
        bases.append(PlannedBasis(reference, why))
    if len(bases) <= MAX_BASES_PER_ISSUE:
        return bases
    caps.cut.add("bases")
    first = (
        [b.reference for b in bases if is_queried(b.reference, queried)]
        if KEEP_QUERIED_BASES
        else []
    )[:MAX_BASES_PER_ISSUE]
    others = [b.reference for b in bases if b.reference not in first]
    keep = {*first, *others[: MAX_BASES_PER_ISSUE - len(first)]}
    for basis in bases:
        if basis.reference not in keep:
            caps.drop("basis", basis.reference, "cap")
    return [basis for basis in bases if basis.reference in keep]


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
            caps.drop("scenario", condition, "cap")
            continue
        ids = {scenario.id for scenario in scenarios}
        scenario_id = (
            given.upper()
            if given.isalnum() and given.upper() not in ids
            else chr(ord("A") + len(scenarios))
        )
        scenarios.append(Scenario(scenario_id, condition))
    return scenarios


MAX_REGIME_CHANGES = 4


def _regime_changes(value: object, caps: _Caps) -> list[RegimeChange]:
    changes: list[RegimeChange] = []
    for entry in value if isinstance(value, list) else []:
        if not isinstance(entry, dict):
            continue
        act = as_text(entry.get("act"), 40)
        written = as_text(entry.get("since"), 20)
        match = _DATE_RE.match(written)
        if not act or not match:
            caps.drop("regime_change", f"{act} {written}".strip(), "invalid")
            continue
        year, month, day = match.groups()
        since = f"{year}-{month or '01'}-{day or '01'}"
        if len(changes) >= MAX_REGIME_CHANGES:
            caps.drop("regime_change", f"{act} {since}", "cap")
            continue
        provisions = tuple(as_text_list(entry.get("provisions"), limit=8))
        changes.append(RegimeChange(act, since, provisions))
    return changes


def validate_plan(
    raw: dict[str, Any],
    *,
    query_languages: list[str],
    fallback_language: str,
    international: bool = True,
    matter: str = "",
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
    matter
        The lawyer's question, read for the forum's canton
        (:func:`canton_in`) when the reply names none.

    Returns
    -------
    Plan
        Issues are renumbered ``I1``…; an issue without any query gets one
        built from its own wording; every cap that cut the plan short is
        recorded in ``warnings``, and every part of the reply left out in
        ``dropped``: a ``basis``, ``query``, ``adverse_query`` or
        ``echr_query`` beyond its cap (``reason`` ``cap``) or under a key
        that is no language (``unknown_language``, with the key as
        ``language``), an ``issue`` folded into the last one kept
        (``folded``, with ``into``), a ``scenario`` beyond the cap, a
        ``regime_change`` without an act or a date read as ISO
        (``invalid``) or beyond ``MAX_REGIME_CHANGES``, and a
        ``forum_canton`` that is no canton code (``not_a_canton``).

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
        # Parts of an issue beyond the cap are folded into the last kept.
        caps.issue = (
            issues[-1].id
            if len(issues) >= MAX_ISSUES
            else f"I{len(issues) + 1}"
        )
        echr: dict[str, list[str]] = {}
        if international:
            echr = _queries(
                entry.get("echr_queries"),
                ECHR_LANGUAGES,
                MAX_ECHR_PER_LANGUAGE,
                "en",
                caps,
                "echr_query",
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
        queries = _queries(
            entry.get("queries"),
            query_languages,
            MAX_QUERIES_PER_LANGUAGE,
            default_query_language,
            caps,
        )
        adverse = _queries(
            entry.get("adverse_queries"),
            query_languages,
            MAX_ADVERSE_PER_LANGUAGE,
            default_query_language,
            caps,
            "adverse_query",
        )
        searched = named_articles(
            query
            for pool in (queries, adverse, echr)
            for texts in pool.values()
            for query in texts
        )
        issue = PlannedIssue(
            id=f"I{len(issues) + 1}",
            question=question,
            bases=_bases(entry.get("legal_bases"), caps, searched),
            queries=queries,
            adverse_queries=adverse,
            echr_queries=echr,
        )
        if len(issues) >= MAX_ISSUES:
            caps.cut.add("issues")
            caps.drop("issue", question, "folded", into=issues[-1].id)
            fold_issue(issues[-1], issue, caps)
            continue
        issues.append(issue)
    caps.issue = ""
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
            t(
                "warn.plan_bases_truncated",
                language,
                kept=MAX_BASES_PER_ISSUE,
                cut=named_cuts(
                    [
                        record["value"]
                        for record in caps.dropped
                        if record["kind"] == "basis"
                    ]
                ),
            )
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
        regime_changes=_regime_changes(raw.get("regime_changes"), caps),
        warnings=warnings,
        forum_canton=_forum(raw.get("forum_canton"), caps)
        or canton_in(matter),
        dropped=caps.dropped,
    )


def named_cuts(names: list[str]) -> str:
    """``names`` for a warning: the first ``MAX_NAMED_CUTS``, then how many
    more (« art. 13 CO, art. 14 CO (+3) »)."""
    unique = list(dict.fromkeys(names))
    shown = ", ".join(unique[:MAX_NAMED_CUTS])
    more = len(unique) - MAX_NAMED_CUTS
    return f"{shown} (+{more})" if more > 0 else shown


def fold_issue(
    into: PlannedIssue, extra: PlannedIssue, caps: _Caps | None = None
) -> None:
    """Fold an issue beyond the cap into the last one kept.

    Its provisions and searches are kept (up to ``FOLDED_FACTOR`` times the
    caps of one issue), so the research still covers it; the memo analyses
    it within that issue. What is left out is recorded in ``caps``.
    """
    caps = caps if caps is not None else _Caps()
    known = {basis.reference for basis in into.bases}
    for basis in extra.bases:
        if basis.reference in known:
            continue
        if len(into.bases) >= MAX_BASES_PER_ISSUE * FOLDED_FACTOR:
            caps.drop("basis", basis.reference, "cap")
            continue
        into.bases.append(basis)
        known.add(basis.reference)
    for mine, theirs, limit, kind in (
        (into.queries, extra.queries, MAX_QUERIES_PER_LANGUAGE, "query"),
        (
            into.adverse_queries,
            extra.adverse_queries,
            MAX_ADVERSE_PER_LANGUAGE,
            "adverse_query",
        ),
        (
            into.echr_queries,
            extra.echr_queries,
            MAX_ECHR_PER_LANGUAGE,
            "echr_query",
        ),
    ):
        for language, queries in theirs.items():
            kept = mine.setdefault(language, [])
            for query in queries:
                if query.lower() in {q.lower() for q in kept}:
                    continue
                if len(kept) >= limit * FOLDED_FACTOR:
                    caps.drop(kind, query, "cap", language=language)
                    continue
                kept.append(query)


# The main towns and adjectives of each canton, folded (lower case, no
# accents); with the canton's names in the four languages
# (:func:`~lr_research.i18n.canton_name`), what makes a question name its
# forum. Every canton of :data:`~lr_research.model.CANTON_LANGUAGES`.
_CANTON_TOWNS: dict[str, tuple[str, ...]] = {
    "AG": ("aarau", "aargauer", "argovien", "argovienne"),
    "AI": ("innerrhoden", "rhodes-interieures"),
    "AR": ("ausserrhoden", "rhodes-exterieures", "herisau"),
    "BE": (
        "bernois",
        "bernoise",
        "bienne",
        "biel",
        "thun",
        "thoune",
        "berner",
    ),
    "BL": ("liestal", "baselland", "basel-land", "bale-campagne"),
    "BS": ("bale", "basel", "basilea", "basler", "bale-ville"),
    "FR": ("fribourgeois", "fribourgeoise", "freiburger"),
    "GE": ("genevois", "genevoise", "genfer"),
    "GL": ("glarner",),
    "GR": ("chur", "coire", "davos", "bundner"),
    "JU": ("delemont", "porrentruy", "jurassien", "jurassienne"),
    "LU": ("luzerner", "lucernois", "lucernoise"),
    "NE": ("neuchatelois", "neuchateloise", "la chaux-de-fonds"),
    "NW": ("stans", "nidwaldner"),
    "OW": ("sarnen", "obwaldner"),
    "SG": (
        "st. gallen",
        "st gallen",
        "saint-gall",
        "san gallo",
        "st. galler",
        "saint-gallois",
    ),
    "SH": ("schaffhauser",),
    "SO": ("solothurner", "olten", "soleurois"),
    "SZ": ("schwyzer",),
    "TG": ("frauenfeld", "thurgauer", "thurgovien"),
    "TI": (
        "lugano",
        "bellinzona",
        "locarno",
        "mendrisio",
        "tessinois",
        "ticinese",
    ),
    "UR": ("altdorf", "urner"),
    "VD": (
        "lausanne",
        "vaudois",
        "vaudoise",
        "yverdon",
        "montreux",
        "nyon",
        "vevey",
    ),
    "VS": (
        "sion",
        "sitten",
        "valaisan",
        "valaisanne",
        "walliser",
        "martigny",
        "brig",
        "brigue",
        "visp",
        "monthey",
        "sierre",
    ),
    "ZG": ("zuger",),
    "ZH": ("zurcher", "zuricher", "zurichois", "winterthur"),
}


def _canton_names(code: str) -> tuple[str, ...]:
    names = {
        fold(canton_name(code, language))
        for language in ("fr", "de", "it", "en")
    }
    return tuple(sorted(names | set(_CANTON_TOWNS.get(code, ()))))


_CANTON_RES = {
    code: re.compile(
        r"\b(?:"
        + "|".join(
            map(re.escape, sorted(_canton_names(code), key=len, reverse=True))
        )
        + r")\b"
    )
    for code in CANTON_LANGUAGES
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


# Canton names that are also common words: German « Zug » (a train),
# « Jura » (law, the subject studied). Such a name is the canton only
# after a word placing something there (« in Zug », « Kanton Zug »,
# « canton du Jura », « dans le Jura ») or a court or authority
# (« Obergericht Zug », « Kantonsgerichts Zug », « Stadt Zug »), never in
# « im Zug », « mit dem Zug » or « studiert Jura ». Folded text.
_COMMON_WORD_NAMES = frozenset({"zug", "jura"})
_PLACED_RE = re.compile(
    r"\b(?:kanton|kantons|canton|cantone|\w*gerichts?|\w*gerichtes"
    r"|\w*behorde|staatsanwaltschaft|regierungsrat(?:es|s)?|stadt|gemeinde"
    r"|tribunal|tribunale|in|nach|aus|bei|von|du|de|le|a|au|en|di|del|nel"
    r"|da|of)\s+$"
)
# How far before a common-word name its placing word is looked for.
_PLACED_WINDOW = 40
# Places abroad sharing a canton's name: Freiburg im Breisgau (Germany).
_ABROAD_RE = re.compile(r"\s+(?:im|in)\s+breisgau\b|\s+i\.\s?br\b")


def _names_canton(folded: str, start: int, end: int) -> bool:
    """Whether the canton name at ``folded[start:end]`` names the canton:
    a common word must be placed (:data:`_PLACED_RE`), a homonym abroad
    (:data:`_ABROAD_RE`) is not."""
    if _ABROAD_RE.match(folded, end):
        return False
    if folded[start:end] in _COMMON_WORD_NAMES:
        return bool(
            _PLACED_RE.search(folded[max(0, start - _PLACED_WINDOW) : start])
        )
    return True


def canton_in(question: str) -> str:
    """The canton the question names (« à Genève », « Zürcher
    Arbeitsgericht »), when it names exactly one; ``""`` otherwise.

    A federal court's seat does not name a forum: « recours au Tribunal
    fédéral à Lausanne » leaves the canton unknown; nor does a name that is
    a common word used as one (« im Zug », « studiert Jura ») or a place
    abroad (« Freiburg im Breisgau »).
    """
    folded = _FEDERAL_SEAT_RE.sub(" ", fold(question or ""))
    spans = {
        code: [
            match.span()
            for match in pattern.finditer(folded)
            if _names_canton(folded, *match.span())
        ]
        for code, pattern in _CANTON_RES.items()
    }
    # A name inside another canton's longer name is not that canton:
    # « Bâle » in « Bâle-Campagne », « Appenzell » in « Appenzell
    # Rhodes-Intérieures ».
    found = [
        code
        for code, own in spans.items()
        if any(
            not any(
                other != code
                and a <= start
                and end <= b
                and (a, b) != (start, end)
                for other, theirs in spans.items()
                for a, b in theirs
            )
            for start, end in own
        )
    ]
    return found[0] if len(found) == 1 else ""
