"""Grounding the memo's sentences that cite no source.

The verifier lists the legal assertions of the memo that carry no marker
(:func:`~lr_research.verifying.unsupported_statements`): on production G1
runs 93 to 95, 5, 1 and 6 by the scorer's count, most of them glue between
sourced sentences (« Ces montants ne sont pas interchangeables entre
fondements. », « Ces adaptations ne sont pas automatiques. ») and some a
correct rule whose statute the memo lists (« Après condamnation, l'art. 431
al. 2 CPP vise la détention excédant la durée autorisée… »). The writing
prompt already asks for a marker after every statement.

After the verification, one model call (:func:`ground_sentences`) is shown
those sentences, at most :data:`GROUNDING_MAX_SENTENCES`, with the sources
the memo already has (each decision's citation, holding and rules, each
statute's text) and answers, per sentence, ``cite`` with the ids of the
sources that state it, ``drop`` or ``keep``. :func:`apply_grounding` then
edits the written memo: a cited sentence gets the markers before its final
punctuation, a dropped one is removed, a kept one stays, and the pipeline
verifies the memo again, so a marker the verifier refuses is removed as any
other. Only ids of the memo's own sources are accepted, never a new one;
the words of a sentence are never changed. The sentences are those of the
texts the verifier reads sentence by sentence (the short answer, the
analyses, the amounts summary, the risks) and of the assessment's reasons;
an argument, an amount item, a procedure step or a scenario without
citations is listed as a whole and left as it is. The pass fails open: a
failed or unusable reply leaves the memo as verified, and
``search_trace.grounding`` says so.
"""

from __future__ import annotations

import copy
import logging
import re

from dataclasses import dataclass, field
from typing import Any

from lr_contracts.research import LLMPort

from .llm import CallTrace, SchemaError, call_json
from .markers import MARKER_RE
from .prompts import grounding_messages
from .text import normalize, sentence_spans
from .verifying import assessment_statements, plain_sentence

logger = logging.getLogger(__name__)

# Sentences shown to the model at most; 0 turns the pass off.
GROUNDING_MAX_SENTENCES = 12
# Ids a sentence may be given at most.
GROUNDING_MAX_IDS = 3
GROUNDING_MAX_TOKENS = 2000
# What the brief shows of each source.
SOURCE_HOLDING_CHARS = 400
SOURCE_RULES = 4
SOURCE_RULE_CHARS = 220
STATUTE_TEXT_CHARS = 500

_ACTIONS = ("cite", "drop", "keep")
_ID_RE = re.compile(r"^[LS]\d+$")
# The end of a sentence a marker goes before: its final punctuation, and
# the closing quotes or brackets before it.
_END_RE = re.compile(r"[\s.;:!?…»\"')\]]*$")


@dataclass(slots=True)
class Grounding:
    """What the pass decided: per sentence (its plain text), ``cite`` with
    the ids to add, ``drop`` or ``keep``; and how it went."""

    outcome: str
    sentences: list[str] = field(default_factory=list)
    cite: dict[str, list[str]] = field(default_factory=dict)
    drop: set[str] = field(default_factory=set)
    call: CallTrace | None = None

    def record(self) -> dict[str, Any]:
        """The pass as the memo's ``search_trace.grounding`` holds it (no
        sentence text: it restates the client's facts)."""
        return {
            "outcome": self.outcome,
            "sentences": len(self.sentences),
            "cited": len(self.cite),
            "dropped": len(self.drop),
            "kept": len(self.sentences) - len(self.cite) - len(self.drop),
        }


def sentences_to_ground(memo: dict[str, Any]) -> list[str]:
    """The verified memo's unsupported statements that are sentences,
    the assessment's included, first :data:`GROUNDING_MAX_SENTENCES`."""
    texts = _texts(memo)
    found: list[str] = []
    for statement in [
        *memo.get("verification", {}).get("unsupported_statements", []),
        *assessment_statements(memo),
    ]:
        if statement in found:
            continue
        if any(statement in sentences for sentences in texts):
            found.append(statement)
    return found[:GROUNDING_MAX_SENTENCES]


def _texts(memo: dict[str, Any]) -> list[set[str]]:
    """The plain sentences of each text the pass may edit."""
    texts: list[set[str]] = []
    for text in _strings(memo):
        texts.append(
            {
                plain_sentence(text[start:end])
                for start, end in sentence_spans(text)
            }
        )
    return texts


def _strings(memo: dict[str, Any]) -> list[str]:
    """The texts the verifier reads sentence by sentence, and the
    assessment's reasons."""
    texts = [memo.get("short_answer") or ""]
    for issue in memo.get("issues") or []:
        texts += [issue.get("analysis") or "", issue.get("conclusion") or ""]
    texts.append((memo.get("amounts") or {}).get("summary") or "")
    texts += [
        risk for risk in memo.get("risks") or [] if isinstance(risk, str)
    ]
    assessment = memo.get("assessment") or {}
    for name in ("chances", "confidence"):
        part = assessment.get(name) or {}
        if isinstance(part, dict):
            texts.append(part.get("reason") or "")
    return [text for text in texts if isinstance(text, str) and text]


def source_brief(memo: dict[str, Any]) -> str:
    """The memo's sources as the model is shown them: each statute's id,
    label and text, each decision's id, citation, holding and rules."""
    lines: list[str] = []
    for basis in memo.get("legal_bases") or []:
        text = " ".join((basis.get("text") or "").split())
        lines.append(
            f"[{basis.get('id')}] {basis.get('label') or ''}: "
            f"{text[:STATUTE_TEXT_CHARS]}"
        )
    for decision in memo.get("case_law") or []:
        holding = " ".join((decision.get("holding") or "").split())
        lines.append(
            f"[{decision.get('id')}] {decision.get('citation') or ''}: "
            f"{holding[:SOURCE_HOLDING_CHARS]}"
        )
        for point in (decision.get("points") or [])[:SOURCE_RULES]:
            rule = " ".join((point.get("rule") or "").split())
            if rule:
                lines.append(f"  - {rule[:SOURCE_RULE_CHARS]}")
    return "\n".join(lines)


def _source_ids(memo: dict[str, Any]) -> set[str]:
    return {
        str(entry.get("id"))
        for entry in [
            *(memo.get("legal_bases") or []),
            *(memo.get("case_law") or []),
        ]
        if entry.get("id")
    }


def parse_grounding(
    value: dict[str, Any], sentences: list[str], known: set[str]
) -> tuple[dict[str, list[str]], set[str]]:
    """The model's reply as ``(cite, drop)``.

    ``value["sentences"]`` lists ``{"n": 1, "action": "cite", "ids":
    ["S3"]}``. Unknown numbers and ids are ignored; ``cite`` without a
    known id keeps the sentence. A reply without the list is a
    :class:`~lr_research.llm.SchemaError`.
    """
    items = value.get("sentences")
    if not isinstance(items, list):
        raise SchemaError('"sentences" must be a list')
    cite: dict[str, list[str]] = {}
    drop: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        number = item.get("n")
        if isinstance(number, str) and number.strip().isdigit():
            number = int(number)
        if not isinstance(number, int) or not 1 <= number <= len(sentences):
            continue
        sentence = sentences[number - 1]
        action = str(item.get("action") or "").strip().lower()
        if action not in _ACTIONS or sentence in cite or sentence in drop:
            continue
        if action == "drop":
            drop.add(sentence)
        elif action == "cite":
            ids = [
                str(source_id).strip().strip("[]")
                for source_id in item.get("ids") or []
                if isinstance(source_id, str)
            ]
            ids = [
                source_id
                for source_id in dict.fromkeys(ids)
                if _ID_RE.match(source_id) and source_id in known
            ][:GROUNDING_MAX_IDS]
            if ids:
                cite[sentence] = ids
    return cite, drop


def ground_sentences(
    llm: LLMPort, memo: dict[str, Any], *, question: str
) -> Grounding:
    """Ask the model how to ground the verified memo's unsupported
    sentences (:func:`sentences_to_ground`).

    Returns
    -------
    Grounding
        ``outcome`` is ``off``, ``none`` (nothing to ground), ``ran`` or
        ``failed:<error type>``.
    """
    if GROUNDING_MAX_SENTENCES <= 0:
        return Grounding("off")
    sentences = sentences_to_ground(memo)
    if not sentences:
        return Grounding("none")
    known = _source_ids(memo)
    system, user = grounding_messages(
        question,
        language=memo.get("language") or "fr",
        sentences=sentences,
        sources=source_brief(memo),
    )
    trace = CallTrace()
    try:
        cite, drop = call_json(
            llm,
            system=system,
            user=user,
            validate=lambda value: parse_grounding(value, sentences, known),
            max_tokens=GROUNDING_MAX_TOKENS,
            trace=trace,
        )
    except Exception as exc:  # the pass must never fail the research
        logger.warning("Grounding the unsupported sentences failed: %s", exc)
        return Grounding(f"failed:{type(exc).__name__}", sentences, call=trace)
    return Grounding("ran", sentences, cite, drop, call=trace)


def _with_markers(sentence: str, ids: list[str]) -> str:
    """``sentence`` with ``ids``' markers before its final punctuation."""
    end = _END_RE.search(sentence)
    cut = end.start() if end else len(sentence)
    markers = " ".join(f"[{source_id}]" for source_id in ids)
    return f"{sentence[:cut]} {markers}{sentence[cut:]}"


def _edit(text: str, grounding: Grounding) -> str:
    """``text`` with its sentences cited or dropped as decided."""
    pieces: list[str] = []
    last = 0
    for start, end in sentence_spans(text):
        sentence = text[start:end]
        plain = plain_sentence(sentence)
        if MARKER_RE.search(sentence):
            continue
        if plain in grounding.drop:
            pieces.append(text[last:start])
            last = end
            # The space after a dropped sentence goes with it.
            while last < len(text) and text[last] in " \t":
                last += 1
        elif plain in grounding.cite:
            pieces.append(text[last:start])
            pieces.append(_with_markers(sentence, grounding.cite[plain]))
            last = end
    pieces.append(text[last:])
    edited = "".join(pieces).strip()
    # A text the pass would leave empty keeps its sentences.
    return edited if normalize(edited) else text


def apply_grounding(
    written: dict[str, Any], grounding: Grounding
) -> dict[str, Any]:
    """A copy of the written memo with the pass's decisions applied to the
    texts :func:`sentences_to_ground` reads; ``written`` is not changed."""
    edited = copy.deepcopy(written)
    if not grounding.cite and not grounding.drop:
        return edited
    if isinstance(edited.get("short_answer"), str):
        edited["short_answer"] = _edit(edited["short_answer"], grounding)
    for issue in edited.get("issues") or []:
        if not isinstance(issue, dict):
            continue
        for name in ("analysis", "conclusion"):
            if isinstance(issue.get(name), str):
                issue[name] = _edit(issue[name], grounding)
    amounts = edited.get("amounts")
    if isinstance(amounts, dict) and isinstance(amounts.get("summary"), str):
        amounts["summary"] = _edit(amounts["summary"], grounding)
    risks = edited.get("risks")
    if isinstance(risks, list):
        edited["risks"] = [
            _edit(risk, grounding) if isinstance(risk, str) else risk
            for risk in risks
        ]
    assessment = edited.get("assessment")
    if isinstance(assessment, dict):
        for name in ("chances", "confidence"):
            part = assessment.get(name)
            if isinstance(part, dict) and isinstance(part.get("reason"), str):
                part["reason"] = _edit(part["reason"], grounding)
    return edited
