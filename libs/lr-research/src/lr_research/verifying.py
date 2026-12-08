"""Verifying stage: deterministic checks on the written memo.

Everything the model wrote — the memo's fields and the reader's holdings —
goes through the same checks, and what cannot be traced to a retrieved
source is removed or flagged, never passed through silently:

* Citation markers are normalized (``[S1-S3]``, ``(S2)``, ``[S1, consid.
  3.2]``, links) and every id must name a retrieved source.
* Decisions and articles cited in prose (``ATF 143 IV 339 consid. 3.1``,
  ``6B_1234/2020``, ``art. 429 al. 1 let. c CPP``, ECtHR names and
  application numbers) must match a retrieved decision or statute; a
  sentence citing anything else is removed. A marker placed right after a
  prose citation must be that citation's marker, and a prose pinpoint must
  be a considérant the decision really has.
* Quotations (French, German and English quotation marks, straight and
  single quotes) must be found in the sources cited in their sentence;
  the verified source wording replaces the copy,
  and a sentence with an unfound quotation is removed.
* Issues without a decision state it, and sentences that rely on case law
  or courts there are removed; the memo says so when no decision was found.
* Assertions without any citation are listed; time limits must cite the
  statute whose text contains the figure; CHF/EUR amounts and day counts must
  be grounded in the question or the retrieved sources.
* A sentence that cites only practice (decisions of administrative
  authorities and private tribunals) and names no court does not call it
  case law: « jurisprudence » becomes « pratique administrative ».
"""

from __future__ import annotations

import re

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from lr_contracts.research import PRACTICE_LEVELS, StatuteArticle

from .chaining import read_keys
from .citations import (
    DecisionCitation,
    applicant_of,
    find_decision_citations,
    keys_in_text,
    name_words,
    names_match,
)
from .i18n import t
from .markers import (
    DROPPED,
    MARKER_RE,
    MarkerReport,
    marker_ids,
    normalize_markers,
    tidy_removed,
)
from .model import ReadDecision
from .references import (
    ArticleReference,
    FoundReference,
    find_references,
    same_act,
    same_article,
)
from .statutes import check_subdivision
from .text import (
    MIN_SEGMENT_WORDS,
    QUOTE_MIN_SCORE,
    Figure,
    apply_edits,
    best_quote_match,
    contains_normalized,
    day_values,
    durations_by_unit,
    durations_in_days,
    extract_numbers,
    find_days,
    find_money,
    fold,
    normalize,
    number_values,
    pinpoint_found,
    sentence_spans,
)

_VALID_ID_RE = re.compile(r"^[LS]\d{1,4}$")
_ADJACENT_MARKER_RE = re.compile(r"\s*,?\s*\[([LS]\d{1,4})\]")
_CITED_IN_RE = re.compile(
    r"\s*,?\s*(?:\(?\s*)?(?:cit[ée]e?s?|cited|zitiert|citat[oaie])\s+"
    r"(?:in|dans|par|by|im|in\s+der|nel(?:la)?|da)?\s*\[(S\d{1,4})\]",
    re.IGNORECASE,
)
_MARKDOWN_RE = re.compile(r"[*_`]+")
MIN_STATEMENT_WORDS = 6

_CASE_LAW_RE = re.compile(
    r"\b(?:tribunal\s+f[ée]d[ée]ral|TF|bundesgericht\w*|BGer|tribunale\s+"
    r"federale|federal\s+supreme\s+court|jurisprudence|rechtsprechung|"
    r"giurisprudenza|case[- ]law|cour\s+europ[ée]enne|cour\s?EDH|EGMR|"
    r"ECtHR|corte\s+europea|tribunal\s+cantonal|obergericht|"
    r"kantonsgericht|tribunale\s+cantonale|chambre\s+p[ée]nale|"
    r"cour\s+de\s+justice|cour\s+d'appel)\b",
    re.IGNORECASE,
)
_DEADLINE_RE = re.compile(
    r"\b(?:d[ée]lais?|fristen?|termin[ei]|time[- ]limits?|deadlines?|"
    r"dans\s+les|within|innert|binnen|entro|au\s+plus\s+tard|"
    r"sp[äa]testens)\b",
    re.IGNORECASE,
)
_QUOTATION_RES = (
    re.compile(r"«\s*([^«»\n]{15,}?)\s*»"),
    re.compile(r"„\s*([^„“”\n]{15,}?)\s*[“”]"),
    re.compile(r"“\s*([^“”\n]{15,}?)\s*”"),
    re.compile(
        r"\N{SINGLE LEFT-POINTING ANGLE QUOTATION MARK}\s*([^\n]{15,}?)\s*"
        r"\N{SINGLE RIGHT-POINTING ANGLE QUOTATION MARK}"
    ),
    re.compile(
        r"\N{LEFT SINGLE QUOTATION MARK}([^\n\N{LEFT SINGLE QUOTATION MARK}"
        r"]{15,}?)\N{RIGHT SINGLE QUOTATION MARK}(?!\w)"
    ),
    re.compile(r'"([^"\n]{15,}?)"'),
)
# The words calling decisions case law, in the memo languages; the title of
# the JAAC (« Jurisprudence des autorités administratives de la
# Confédération ») is a publication's name and stays.
_CASE_LAW_WORD_RE = re.compile(
    r"\b(?:jurisprudence|rechtsprechung|giurisprudenza|case[- ]law)\b"
    r"(?!\s+(?:des|delle)\s+autorit)",
    re.IGNORECASE,
)
_CASE_LAW_WORD_LANGUAGE = {
    "jurisprudence": "fr",
    "rechtsprechung": "de",
    "giurisprudenza": "it",
    "case law": "en",
    "case-law": "en",
}
_PRACTICE_TERMS: dict[str, dict[str, str]] = {
    "administrative": {
        "fr": "pratique administrative",
        "de": "Verwaltungspraxis",
        "it": "prassi amministrativa",
        "en": "administrative practice",
    },
    "arbitration": {
        "fr": "pratique arbitrale",
        "de": "Schiedspraxis",
        "it": "prassi arbitrale",
        "en": "arbitral practice",
    },
}
# A sentence naming a court may rightly speak of its case law, even when the
# decision it cites is practice (an authority applying that case law).
_COURT_NAME_RE = re.compile(
    r"\b(?:tribunal\w*|\w*gericht\w*|cour|corte|courts?|TF|BGer|ATF|BGE|"
    r"DTF|CourEDH|EGMR|ECtHR)\b",
    re.IGNORECASE,
)
_GENERIC_CONVENTIONS = {"convention", "konvention", "convenzione"}
_GENERIC_CONSTITUTIONS = {"constitution", "verfassung", "costituzione"}


# Sources ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class DecisionSource:
    """A retrieved decision as the checks see it.

    ``text`` is the decision's own text (full text, or the excerpts read
    when the full text was unavailable) — never the database summary.
    """

    id: str
    keys: frozenset[str]
    text: str
    haystack: str
    level: str
    days: frozenset[float] = frozenset()


@dataclass(frozen=True, slots=True)
class StatuteSource:
    """A retrieved statute article."""

    id: str
    article: StatuteArticle


class SourceIndex:
    """The retrieved sources, for matching what the memo cites."""

    def __init__(
        self, decisions: list[DecisionSource], statutes: list[StatuteSource]
    ) -> None:
        self.decisions = {source.id: source for source in decisions}
        self.statutes = {source.id: source for source in statutes}
        self._cited_keys: dict[str, set[str]] = {}

    @property
    def known(self) -> set[str]:
        """Ids of every retrieved source."""
        return set(self.decisions) | set(self.statutes)

    def text(self, source_id: str) -> str:
        """The text of a source (decision text or article text)."""
        if source_id in self.decisions:
            return self.decisions[source_id].text
        if source_id in self.statutes:
            return self.statutes[source_id].article.text
        return ""

    def texts(self) -> list[str]:
        """Every source text."""
        return [self.text(source_id) for source_id in sorted(self.known)]

    def match_decision(self, citation: DecisionCitation) -> str | None:
        """Id of the retrieved decision a prose citation designates."""
        for source in self.decisions.values():
            if citation.key in source.keys:
                return source.id
        applicant = applicant_of(citation.key)
        if applicant:
            for source in self.decisions.values():
                if source.level == "international" and names_match(
                    applicant, source.haystack
                ):
                    return source.id
        return None

    def match_statute(
        self, reference: ArticleReference
    ) -> tuple[str | None, bool]:
        """Id of the retrieved article a reference designates.

        Returns ``(id, subdivision_exists)``; ``(None, False)`` when the
        article was not retrieved.
        """
        for source in self.statutes.values():
            article = source.article
            if not same_article(article.article, reference.article):
                continue
            if not _same_act(reference.act, article):
                continue
            _, _, dropped = check_subdivision(
                article, reference.paragraph, reference.letter
            )
            return source.id, not dropped
        return None, False

    def cites_in_text(
        self, source_id: str, citation: DecisionCitation
    ) -> bool:
        """Whether decision ``source_id``'s own text cites ``citation``."""
        if source_id not in self._cited_keys:
            self._cited_keys[source_id] = keys_in_text(self.text(source_id))
        return citation.key in self._cited_keys[source_id]


def _same_act(act: str, article: StatuteArticle) -> bool:
    if same_act(act, article.sr or article.act_abbr) or same_act(
        act, article.act_abbr
    ):
        return True
    generic = fold(act).strip().lower()
    if generic in _GENERIC_CONVENTIONS:
        return article.sr.startswith("0.")
    if generic in _GENERIC_CONSTITUTIONS:
        return article.sr == "101"
    return False


def _statute_support(
    found: FoundReference, index: SourceIndex, own_id: str | None
) -> tuple[list[str], bool]:
    """The retrieved articles a citation names, and whether it names one
    that is neither retrieved nor cited by the reader's own decision."""
    matched: list[str] = []
    unsupported = False
    for reference in found.references:
        source_id, exists = index.match_statute(reference)
        if source_id is not None and exists:
            matched.append(source_id)
        elif reference.implied:
            # "art. 429 à 431 CPP": art. 430 need not be retrieved.
            continue
        elif own_id is None or not _reference_in(
            reference, index.text(own_id)
        ):
            unsupported = True
    return matched, unsupported


def _reference_in(reference: ArticleReference, text: str) -> bool:
    for found in find_references(text):
        for cited in found.references:
            if same_article(cited.article, reference.article) and same_act(
                cited.act, reference.act
            ):
                return True
    return False


# Memo traversal ----------------------------------------------------------------


@dataclass(slots=True)
class _Unit:
    """One citable unit of the memo: text fields plus a citations list."""

    container: dict[str, Any]
    fields: tuple[str, ...]
    has_citations: bool


def _units(memo: dict[str, Any]) -> Iterator[_Unit]:
    yield _Unit(memo, ("title", "short_answer"), False)
    yield _Unit(memo["facts"], ("summary",), False)
    for issue in memo["issues"]:
        yield _Unit(issue, ("question", "analysis", "conclusion"), True)
    yield _Unit(memo["amounts"], ("summary",), False)
    for item in memo["amounts"]["items"]:
        yield _Unit(item, ("label", "value"), True)
    for side in ("for", "against"):
        for argument in memo["arguments"][side]:
            yield _Unit(argument, ("text",), True)
    for step in memo["procedure"]:
        yield _Unit(step, ("step", "details", "deadline"), True)
    assessment = memo.get("assessment")
    if assessment:
        for scenario in assessment["scenarios"]:
            yield _Unit(
                scenario, ("condition", "outcome", "amount_range"), True
            )
        yield _Unit(assessment["chances"], ("reason",), False)
        yield _Unit(assessment["next_action"], ("action", "deadline"), True)
    if memo.get("draft"):
        yield _Unit(memo["draft"], ("title",), False)


def _string_lists(memo: dict[str, Any]) -> Iterator[list[str]]:
    yield memo["facts"]["assumptions"]
    yield memo["facts"]["missing_facts"]
    for key in (
        "checklist",
        "evidence",
        "client_questions",
        "pleading_outline",
    ):
        yield memo["court_preparation"][key]
    yield memo["risks"]
    yield memo["follow_up_questions"]
    if memo.get("draft"):
        yield memo["draft"]["outline"]
    if "gaps" in memo:
        yield memo["gaps"]


@dataclass(slots=True)
class _Field:
    """A writable text field: ``container[key]`` (dict key or list index)."""

    container: Any
    key: Any
    unit: _Unit | None = None

    def get(self) -> str:
        value = self.container[self.key]
        return value if isinstance(value, str) else ""

    def set(self, value: str) -> None:
        self.container[self.key] = value


def _fields(memo: dict[str, Any]) -> Iterator[_Field]:
    """Every model-written text field of the memo."""
    for unit in _units(memo):
        for name in unit.fields:
            yield _Field(unit.container, name, unit)
    for entries in _string_lists(memo):
        for index in range(len(entries)):
            yield _Field(entries, index)


def _reader_fields(decision: dict[str, Any]) -> Iterator[_Field]:
    """The texts the reader wrote about one decision."""
    yield _Field(decision, "holding")
    yield _Field(decision, "relevance")
    for point in decision.get("points", []):
        yield _Field(point, "rule")


def _drop_empty_entries(memo: dict[str, Any]) -> None:
    for entries in _string_lists(memo):
        entries[:] = [entry for entry in entries if entry.strip()]
    for side in ("for", "against"):
        memo["arguments"][side] = [
            a for a in memo["arguments"][side] if a["text"].strip()
        ]
    memo["amounts"]["items"] = [
        item
        for item in memo["amounts"]["items"]
        if item["label"].strip() or item["value"].strip()
    ]
    memo["procedure"] = [
        step
        for step in memo["procedure"]
        if any(
            step.get(k, "").strip() for k in ("step", "details", "deadline")
        )
    ]
    if memo.get("assessment"):
        memo["assessment"]["scenarios"] = [
            scenario
            for scenario in memo["assessment"]["scenarios"]
            if scenario["condition"].strip() or scenario["outcome"].strip()
        ]


# Checks ------------------------------------------------------------------------


@dataclass(slots=True)
class _Log:
    """Warnings of the verifying stage, deduplicated, in order."""

    language: str
    warnings: list[str] = field(default_factory=list)

    def add(self, key: str, **values: object) -> None:
        message = t(key, self.language, **values)
        if message not in self.warnings:
            self.warnings.append(message)


def _excerpt(text: str, limit: int = 140) -> str:
    text = _MARKDOWN_RE.sub("", re.sub(r"\s+", " ", text)).strip()
    # A removed marker leaves "mois ." behind: close the gap.
    text = re.sub(r" +([.,])(?=\s|$)", r"\1", text)
    if len(text) <= limit:
        return text
    return text[: limit - 1].rsplit(" ", 1)[0] + "…"


def _span_at(spans: list[tuple[int, int]], position: int) -> tuple[int, int]:
    for start, end in spans:
        if start <= position < end:
            return start, end
    for start, end in spans:
        if position < start:
            return start, end
    return spans[-1] if spans else (0, 0)


def find_quotations(text: str) -> list[tuple[int, int, str]]:
    """Quoted passages of 15 characters or more: ``(start, end, content)``."""
    found: list[tuple[int, int, str]] = []
    for pattern in _QUOTATION_RES:
        for match in pattern.finditer(text or ""):
            start, end = match.start(), match.end()
            if any(start < e and s < end for s, e, _ in found):
                continue
            found.append((match.start(1), match.end(1), match.group(1)))
    return sorted(found)


def quotation_found(content: str, texts: list[str]) -> tuple[bool, str]:
    """Whether a quoted passage is in ``texts``; with the source wording."""
    if len(content.split()) < MIN_SEGMENT_WORDS:
        return any(
            contains_normalized(content, text) for text in texts
        ), content
    match = best_quote_match(content, texts)
    if match.score >= QUOTE_MIN_SCORE:
        return True, match.text
    return False, ""


def check_text(
    text: str,
    index: SourceIndex,
    log: _Log,
    *,
    own_id: str | None = None,
) -> str:
    """Remove or repair what ``text`` cites without support.

    Parameters
    ----------
    text
        Model-written Markdown, markers already normalized.
    index
        The retrieved sources.
    log
        Collects the warnings.
    own_id
        For a reader field (holding, relevance), the decision it describes:
        citations and quotations found in that decision's own text are
        allowed, and quotations are checked against it.

    Returns
    -------
    str
        The checked text.
    """
    if not text.strip():
        return text
    spans = sentence_spans(text)
    removed: set[tuple[int, int]] = set()
    edits: list[tuple[int, int, str]] = []

    # A sentence whose only citations named unknown sources goes: its claim
    # was attributed to a source that does not exist.
    for start, end in spans:
        sentence = text[start:end]
        if DROPPED in sentence and not MARKER_RE.search(sentence):
            removed.add((start, end))
            log.add(
                "warn.unsupported_removed",
                excerpt=_excerpt(sentence.replace(DROPPED, "")),
            )

    def remove(position: int, key: str, **values: object) -> None:
        span = _span_at(spans, position)
        if span not in removed:
            removed.add(span)
        log.add(key, **values)

    def retarget(start: int, right: str, label: str) -> None:
        match = _ADJACENT_MARKER_RE.match(text, start)
        if match and match.group(1)[0] == right[0] and match.group(1) != right:
            edits.append((match.start(1), match.end(1), right))
            log.add(
                "warn.marker_corrected",
                citation=label,
                right=right,
                wrong=match.group(1),
            )

    for citation in find_decision_citations(text):
        found = index.match_decision(citation)
        if found is None:
            if own_id is not None and index.cites_in_text(own_id, citation):
                continue
            # "ATF 146 IV 231 consid. 2.3.2, cité in [S1]": allowed when S1's
            # own text cites that decision.
            relay = _CITED_IN_RE.match(text, citation.stop)
            if relay and index.cites_in_text(relay.group(1), citation):
                continue
            remove(
                citation.start,
                "warn.citation_removed",
                citation=citation.label,
            )
            continue
        if citation.pinpoint and not pinpoint_found(
            citation.pinpoint, index.text(found)
        ):
            edits.append((citation.end, citation.pin_end, ""))
            log.add(
                "warn.pinpoint_dropped",
                pinpoint=citation.pinpoint,
                decision=citation.label,
            )
        retarget(citation.stop, found, citation.label)

    for found_ref in find_references(text):
        matched, unsupported = _statute_support(found_ref, index, own_id)
        if unsupported:
            remove(
                found_ref.start,
                "warn.citation_removed",
                citation=found_ref.text,
            )
        elif len(set(matched)) == 1:
            retarget(found_ref.end, matched[0], found_ref.text)

    for start, end, content in find_quotations(text):
        span = _span_at(spans, start)
        if span in removed:
            continue
        if own_id is not None:
            texts = [index.text(own_id)]
        else:
            cited = [
                i
                for i in marker_ids(text[span[0] : span[1]])
                if i in index.known
            ]
            texts = [index.text(i) for i in cited] or index.texts()
        ok, wording = quotation_found(content, texts)
        if not ok:
            remove(start, "warn.quotation_removed", excerpt=_excerpt(content))
        elif wording and wording != content.strip():
            edits.append((start, end, wording))

    all_edits = [(s, e, "") for s, e in removed] + [
        edit for edit in edits if not any(s <= edit[0] < e for s, e in removed)
    ]
    return tidy_removed(apply_edits(text, all_edits), DROPPED)


def remove_case_law_sentences(text: str, log: _Log) -> str:
    """Drop sentences that rely on courts or case law (none was found)."""
    spans = sentence_spans(text)
    doomed = [
        (start, end)
        for start, end in spans
        if _CASE_LAW_RE.search(text[start:end])
        and not MARKER_RE.search(text[start:end])
    ]
    for start, end in doomed:
        log.add("warn.case_law_from_memory", excerpt=_excerpt(text[start:end]))
    return apply_edits(text, [(s, e, "") for s, e in doomed])


def relabel_practice(text: str, index: SourceIndex, log: _Log) -> str:
    """Call practice what ``text`` calls case law when only practice backs it.

    In a sentence whose cited decisions are all practice (levels
    :data:`~lr_contracts.research.PRACTICE_LEVELS`: the Federal Council,
    administrative authorities, private tribunals) and that names no court,
    « jurisprudence », « Rechtsprechung », « giurisprudenza » and « case
    law » become « pratique administrative », « Verwaltungspraxis »,
    « prassi amministrativa » and « administrative practice » (« pratique
    arbitrale »… for an arbitral tribunal), each in the language of the
    word it replaces.
    """
    edits: list[tuple[int, int, str]] = []
    for start, end in sentence_spans(text):
        sentence = text[start:end]
        cited = [i for i in marker_ids(sentence) if i in index.decisions]
        levels = [index.decisions[i].level for i in cited]
        if (
            not levels
            or any(level not in PRACTICE_LEVELS for level in levels)
            or _COURT_NAME_RE.search(sentence)
        ):
            continue
        terms = _PRACTICE_TERMS[levels[0]]
        for match in _CASE_LAW_WORD_RE.finditer(sentence):
            word = match.group(0)
            term = terms[_CASE_LAW_WORD_LANGUAGE[word.lower()]]
            if word[0].isupper():
                term = term[0].upper() + term[1:]
            edits.append((start + match.start(), start + match.end(), term))
    if edits:
        log.add("warn.practice_relabelled", count=len(edits))
    return apply_edits(text, edits)


def ensure_statement(text: str, statement: str) -> str:
    """Prefix ``text`` with ``statement`` unless it already contains it."""
    if normalize(statement) in normalize(text):
        return text
    return f"{statement}\n\n{text}".strip()


def _plain(sentence: str) -> str:
    return _MARKDOWN_RE.sub("", sentence).strip()


def _assertions(text: str, ignored: set[str]) -> list[str]:
    found: list[str] = []
    for start, end in sentence_spans(text):
        sentence = text[start:end]
        if MARKER_RE.search(sentence):
            continue
        plain = _plain(sentence)
        if (
            plain.endswith((":", "?"))
            or len(plain.split()) < MIN_STATEMENT_WORDS
            or normalize(plain) in ignored
        ):
            continue
        found.append(plain)
    return found


def unsupported_statements(
    memo: dict[str, Any], statements: list[str]
) -> list[str]:
    """List the memo's legal assertions that cite no source.

    Sentences of the short answer, issue analyses, the amounts summary and
    the risks are checked one by one; an issue's conclusion when the issue
    cites nothing at all; arguments, amount items and procedure steps as a
    whole, and each scenario outcome without citations. Facts, preparation
    lists, the outline of the draft filing and follow-up questions are not
    legal assertions and are not listed. Short sentences, questions, sentences
    ending with a colon and the engine's own statements are ignored.
    """
    ignored = {normalize(statement) for statement in statements}
    found: list[str] = []

    def add(items: list[str]) -> None:
        for item in items:
            if item and item not in found:
                found.append(item)

    add(_assertions(memo["short_answer"], ignored))
    for issue in memo["issues"]:
        add(_assertions(issue["analysis"], ignored))
        if not issue["citations"]:
            add(_assertions(issue["conclusion"], ignored))
    add(_assertions(memo["amounts"]["summary"], ignored))
    for risk in memo["risks"]:
        add(_assertions(risk, ignored))
    for side in ("for", "against"):
        for argument in memo["arguments"][side]:
            if not argument["citations"]:
                add([_plain(argument["text"])])
    for item in memo["amounts"]["items"]:
        if not item["citations"]:
            add([_plain(f"{item['label']} : {item['value']}".strip(" :"))])
    for step in memo["procedure"]:
        if not step["citations"]:
            text = " — ".join(
                part for part in (step["step"], step["details"]) if part
            )
            add([_plain(text)])
    assessment = memo.get("assessment")
    if assessment:
        for scenario in assessment["scenarios"]:
            if not scenario["citations"] and scenario["outcome"]:
                add([_plain(scenario["outcome"])])
    return found


# Figures -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Grounds:
    """What may ground a figure written in the memo.

    ``money`` holds the amounts extracted from the decisions read, the sums
    written next to a currency in the retrieved texts and every number of
    the question; ``days`` the durations of the question (in days) and the
    numbers of days in the retrieved statutes; ``estimates`` the products of
    a duration of the question and a daily rate the decisions awarded, so an
    estimated range ("CHF 13'500 - 27'000") is grounded even when its
    computation is not written out.
    """

    money: frozenset[float]
    days: frozenset[float]
    question: frozenset[float]
    estimates: frozenset[float] = frozenset()


def _is_estimate(value: float, estimates: frozenset[float]) -> bool:
    tolerance = max(0.5, 0.01 * value)
    return any(abs(estimate - value) <= tolerance for estimate in estimates)


def _is_product(value: float, money: set[float], factors: set[float]) -> bool:
    tolerance = max(0.5, 0.01 * value)
    return any(
        abs(a * b - value) <= tolerance
        for a in money
        for b in factors
        if a > 0 and b > 0
    )


def _figure_texts(
    memo: dict[str, Any],
) -> Iterator[tuple[_Field, list[str], str]]:
    """Every model-written text, with its unit's citations and, for a
    ``deadline`` field (procedure step, next action), the step's name."""
    for item in _fields(memo):
        citations = (
            item.unit.container.get("citations", []) if item.unit else []
        )
        step = ""
        if item.key == "deadline" and item.unit is not None:
            container = item.unit.container
            step = (
                container.get("step", "") or container.get("action", "")
            ) or item.get()
        yield item, citations, step
    for decision in memo["case_law"]:
        for item in _reader_fields(decision):
            yield item, [decision["id"]], ""


def _figure_end(sentence: str, figure: Figure) -> int:
    """Where the figure ends in ``sentence``, trailing spaces excluded."""
    return figure.start + len(sentence[figure.start : figure.end].rstrip())


def _insert_marks(
    text: str, marks: list[tuple[int, str]], language: str
) -> str:
    """Put each ``(position, key)`` mark right after its figure, once."""
    for position, key in sorted(set(marks), reverse=True):
        flag = t(key, language)
        if text[position:].lstrip().startswith(flag):
            continue
        text = f"{text[:position]} {flag}{text[position:]}"
    return text


def _check_deadline(
    sentence: str,
    statute_ids: list[str],
    index: SourceIndex,
    log: _Log,
    label: str,
) -> bool:
    """A time limit must cite the statute whose text states it.

    Returns whether it does; a warning is logged when not.
    """
    if not statute_ids:
        log.add("warn.deadline_unsourced", step=label)
        return False
    allowed: dict[str, set[float]] = {}
    for source_id in statute_ids:
        for unit, values in durations_by_unit(index.text(source_id)).items():
            allowed.setdefault(unit, set()).update(values)
    for unit, values in durations_by_unit(sentence).items():
        if not values & allowed.get(unit, set()):
            log.add(
                "warn.deadline_figure",
                excerpt=label,
                ids=", ".join(statute_ids),
            )
            return False
    return True


def check_figures(
    memo: dict[str, Any], index: SourceIndex, grounds: Grounds, log: _Log
) -> None:
    """Flag time limits without their statute and ungrounded figures.

    A ``deadline`` field whose time limit is not stated by the statute it
    cites is also marked "to be verified" in the memo itself, and so is
    every ungrounded sum of money or number of days, right after the figure:
    "CHF 7'777 (montant non vérifié)".
    """
    for item, unit_citations, step in _figure_texts(memo):
        _check_field_figures(item, unit_citations, step, index, grounds, log)


def _check_field_figures(
    item: _Field,
    unit_citations: list[str],
    step: str,
    index: SourceIndex,
    grounds: Grounds,
    log: _Log,
) -> None:
    """:func:`check_figures` on one text field."""
    text = item.get()
    doubtful = False
    marks: list[tuple[int, str]] = []
    for start, end in sentence_spans(text):
        sentence = text[start:end]
        ids = marker_ids(sentence) or [
            i for i in unit_citations if _VALID_ID_RE.match(i)
        ]
        statute_ids = [i for i in ids if i in index.statutes]
        deadline = bool(durations_by_unit(sentence)) and bool(
            step or _DEADLINE_RE.search(sentence)
        )
        if deadline and not _check_deadline(
            sentence,
            statute_ids,
            index,
            log,
            _excerpt(f"{step} : {sentence}" if step else sentence),
        ):
            doubtful = True
        cited_days: set[float] = set()
        for source_id in ids:
            if source_id in index.decisions:
                cited_days |= index.decisions[source_id].days
        # An explicit computation ("135 x 200 = CHF 27'000") is accepted
        # when both operands are written in the sentence and grounded.
        written = extract_numbers(MARKER_RE.sub(" ", sentence))
        operands = written & grounds.money
        factors = written & (grounds.days | cited_days | grounds.question)
        for figure in find_money(sentence):
            if all(
                values & grounds.money
                or any(_is_product(v, operands, factors) for v in values)
                or any(_is_estimate(v, grounds.estimates) for v in values)
                for values in figure.values
            ):
                continue
            log.add("warn.number_unsourced", value=figure.label)
            marks.append(
                (
                    start + _figure_end(sentence, figure),
                    "figure.unverified",
                )
            )
        if deadline:
            continue
        for figure in find_days(sentence):
            if all(
                values & (grounds.days | cited_days)
                for values in figure.values
            ):
                continue
            log.add("warn.number_unsourced", value=figure.label)
            marks.append(
                (
                    start + _figure_end(sentence, figure),
                    "figure.unverified_days",
                )
            )
    if marks:
        text = _insert_marks(text, marks, log.language)
        item.set(text)
    if doubtful and item.key == "deadline":
        flag = t("deadline.to_verify", log.language)
        if not text.rstrip().endswith(flag):
            item.set(f"{text.rstrip()} {flag}")


# Orchestration -----------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class VerificationInput:
    """What the verifying stage checks the memo against.

    ``issue_status`` gives, per issue id, ``retained`` (decisions read and
    kept), ``not_read`` (decisions found but none read) or ``none``.
    """

    language: str
    index: SourceIndex
    issue_status: dict[str, str]
    grounds: Grounds
    warnings: list[str]
    statements: list[str] = field(default_factory=list)


def _normalize_all_markers(
    memo: dict[str, Any],
    index: SourceIndex,
    report: MarkerReport,
) -> tuple[int, int]:
    """Make every citation marker canonical; count the citations.

    Returns ``(total, verified)``: the citations the model made and those
    naming a retrieved source.
    """
    known = index.known
    total = verified = 0

    def pinpoint_ok(source_id: str, pinpoint: str) -> bool:
        return source_id in index.decisions and pinpoint_found(
            pinpoint, index.text(source_id)
        )

    for unit in _units(memo):
        ids: list[str] = []
        for name in unit.fields:
            local = MarkerReport()
            unit.container[name] = normalize_markers(
                unit.container.get(name, ""), known, pinpoint_ok, local
            )
            _merge(report, local)
            ids += [i for i in local.cited if i not in ids]
        if unit.has_citations:
            for source_id in unit.container.get("citations", []):
                if not _VALID_ID_RE.match(source_id):
                    continue
                if source_id not in ids:
                    ids.append(source_id)
                if source_id not in known and source_id not in report.dropped:
                    report.dropped.append(source_id)
        total += len(ids)
        verified += sum(1 for i in ids if i in known)
    for entries in _string_lists(memo):
        for position, entry in enumerate(entries):
            local = MarkerReport()
            entries[position] = normalize_markers(
                entry, known, pinpoint_ok, local
            )
            _merge(report, local)
            total += len(local.cited)
            verified += sum(1 for i in local.cited if i in known)
    for decision in memo["case_law"]:
        _strip_reader_markers(decision)
    return total, verified


def _no_pinpoint(source_id: str, pinpoint: str) -> bool:
    return False


def _strip_reader_markers(decision: dict[str, Any]) -> None:
    """Remove every citation marker and link from the reader's texts of a
    decision: they describe that decision and cite no other source."""
    for field_ in _reader_fields(decision):
        field_.set(
            tidy_removed(
                normalize_markers(
                    field_.get(), set(), _no_pinpoint, MarkerReport()
                ),
                DROPPED,
            )
        )


def _state_gaps(
    memo: dict[str, Any],
    data: VerificationInput,
    log: _Log,
    normalized: dict[str, tuple[str, str]],
) -> list[str]:
    """Open issues without decisions (and a memo without any) with the
    engine's statement; remove case law cited from memory there.

    Returns the statements the engine inserted.
    """
    language = data.language
    known = data.index.known
    no_decision = t("statement.no_decision_issue", language)
    not_read = t("statement.decisions_not_read", language)
    statements = [*data.statements, no_decision, not_read]
    if not memo["case_law"]:
        for item in _fields(memo):
            item.set(remove_case_law_sentences(item.get(), log))
    for issue in memo["issues"]:
        status = data.issue_status.get(issue["id"], "none")
        cites_decision = any(
            i.startswith("S") for i in marker_ids(issue["analysis"])
        ) or any(i.startswith("S") and i in known for i in issue["citations"])
        if status == "retained" or cites_decision:
            continue
        issue["analysis"] = remove_case_law_sentences(issue["analysis"], log)
        issue["conclusion"] = remove_case_law_sentences(
            issue["conclusion"], log
        )
        # Something was deleted from an issue without decisions: what
        # remains was not enough for the model's own confidence.
        if (issue["analysis"], issue["conclusion"]) != normalized.get(
            issue["id"]
        ):
            issue["confidence"] = "low"
        elif issue["confidence"] == "high":
            issue["confidence"] = "medium"
        statement = not_read if status == "not_read" else no_decision
        issue["analysis"] = ensure_statement(issue["analysis"], statement)
    if not memo["case_law"]:
        key = (
            "statement.no_decision_memo"
            if data.index.statutes
            else "statement.no_sources"
        )
        statement = t(key, language)
        statements.append(statement)
        memo["short_answer"] = ensure_statement(
            memo["short_answer"], statement
        )
    return statements


def _sync_citations(memo: dict[str, Any], known: set[str]) -> None:
    """Each ``citations`` list: the markers of its texts, then the rest of
    the model's list, retrieved sources only. An issue citing nothing has
    low confidence."""
    for unit in _units(memo):
        if not unit.has_citations:
            continue
        ids: list[str] = []
        for name in unit.fields:
            ids += [
                i
                for i in marker_ids(unit.container.get(name, ""))
                if i in known and i not in ids
            ]
        for source_id in unit.container.get("citations", []):
            if source_id in known and source_id not in ids:
                ids.append(source_id)
        unit.container["citations"] = ids
    for issue in memo["issues"]:
        if not issue["citations"]:
            issue["confidence"] = "low"


def verify_memo(memo: dict[str, Any], data: VerificationInput) -> None:
    """Run every check, edit the memo in place, fill ``verification``."""
    index = data.index
    log = _Log(data.language, list(data.warnings))
    report = MarkerReport()
    total, verified = _normalize_all_markers(memo, index, report)

    normalized = {
        issue["id"]: (issue["analysis"], issue["conclusion"])
        for issue in memo["issues"]
    }
    for item in _fields(memo):
        checked = check_text(item.get(), index, log)
        item.set(relabel_practice(checked, index, log))
    for decision in memo["case_law"]:
        for field_ in _reader_fields(decision):
            field_.set(
                check_text(field_.get(), index, log, own_id=decision["id"])
            )
    statements = _state_gaps(memo, data, log, normalized)

    _drop_empty_entries(memo)
    _sync_citations(memo, index.known)

    for source_id in report.dropped:
        log.add("warn.citation_dropped", id=source_id)
    for source_id, pinpoint in report.bad_pinpoints:
        log.add("warn.pinpoint_dropped", pinpoint=pinpoint, decision=source_id)
    if report.links_removed:
        log.add("warn.links_removed", count=report.links_removed)
    check_figures(memo, index, data.grounds, log)
    quotes = [d for d in memo["case_law"] if d["quote"]]
    memo["verification"] = {
        "citations_total": total,
        "citations_verified": verified,
        "quotes_total": len(quotes),
        "quotes_verified": sum(1 for d in quotes if d["quote_verified"]),
        "unsupported_statements": unsupported_statements(memo, statements),
        "warnings": log.warnings,
    }


def _merge(report: MarkerReport, local: MarkerReport) -> None:
    for source_id in local.dropped:
        if source_id not in report.dropped:
            report.dropped.append(source_id)
    report.bad_pinpoints += [
        pin for pin in local.bad_pinpoints if pin not in report.bad_pinpoints
    ]
    report.links_removed += local.links_removed


def money_grounds(texts: list[str]) -> set[float]:
    """Every sum of money written next to a currency in ``texts``."""
    values: set[float] = set()
    for text in texts:
        for figure in find_money(text):
            for end in figure.values:
                values |= end
    return values


def question_numbers(question: str) -> set[float]:
    """Every number the lawyer wrote in the question."""
    values: set[float] = set()
    for token in re.findall(
        r"\d+(?:['\N{RIGHT SINGLE QUOTATION MARK}]\d{3})*(?:[.,]\d+)?",
        question,
    ):
        values |= number_values(token)
    return values


# What the checks are run against -----------------------------------------------


def decision_source(source_id: str, decision: ReadDecision) -> DecisionSource:
    """A decision read, as the checks see it under ``source_id``."""
    hit = decision.candidate.hit
    return DecisionSource(
        id=source_id,
        keys=frozenset(read_keys(decision)),
        text=decision.source_text,
        haystack=name_words(f"{hit.citation} {hit.title}"),
        level=hit.level,
        days=frozenset(day_values(decision.source_text)),
    )


def figure_grounds(
    question: str,
    statutes: list[StatuteArticle],
    decisions: list[ReadDecision],
    comparables: list[dict[str, Any]],
) -> Grounds:
    """What grounds the figures written about these sources.

    Parameters
    ----------
    question
        The lawyer's question.
    statutes
        The articles retrieved.
    decisions
        The decisions read.
    comparables
        The comparable awards built from ``decisions``
        (:func:`~lr_research.quantum.build_comparables`).

    Returns
    -------
    Grounds
        Money: the sums written next to a currency in the sources, the
        amounts the reader extracted, the comparables' implied daily rates
        (the engine's own computation) and the numbers of the question.
        Days: the durations of the question and the days in the statutes.
        Estimates: a duration of the question times a daily rate awarded
        ("135 jours x 200 fr.").
    """
    statute_texts = [article.text for article in statutes]
    asked = question_numbers(question)
    money = (
        money_grounds(
            statute_texts + [decision.source_text for decision in decisions]
        )
        | asked
    )
    for decision in decisions:
        money |= {
            round(a.amount, 2) for a in decision.amounts if a.unit != "percent"
        }
    rates = {
        float(row["daily_rate"])
        for row in comparables
        if row["daily_rate"] is not None
    }
    money |= {round(rate, 2) for rate in rates}
    asked_days = durations_in_days(question)
    days = set(asked_days)
    for statute_text in statute_texts:
        days |= day_values(statute_text)
    return Grounds(
        money=frozenset(money),
        days=frozenset(days),
        question=frozenset(asked),
        estimates=frozenset(
            round(duration * rate, 2)
            for duration in asked_days
            for rate in rates
        ),
    )


def check_reader_fields(
    decision: dict[str, Any],
    index: SourceIndex,
    grounds: Grounds,
    language: str,
) -> None:
    """Check one decision's reader texts the way the memo's are, in place.

    The holding, relevance and rules of ``decision`` (a case-law record
    whose ``id`` is in ``index``) go through what :func:`verify_memo` does
    to them: markers and links removed; sentences citing a decision or an
    article that neither ``index`` nor the decision's own text contains,
    and sentences with a quotation not found in the decision, removed;
    ungrounded sums and day counts marked. For the partial results, before
    the memo exists; the warnings are not kept.
    """
    log = _Log(language)
    _strip_reader_markers(decision)
    for field_ in _reader_fields(decision):
        field_.set(check_text(field_.get(), index, log, own_id=decision["id"]))
    for field_ in _reader_fields(decision):
        _check_field_figures(field_, [decision["id"]], "", index, grounds, log)
