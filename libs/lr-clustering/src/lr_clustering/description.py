"""Prompts and reply parsing for the LLM description of one document cluster.

A cluster of court decisions is described by a single LLM call that returns,
as JSON, a short ``label`` (3 to 6 words) and a ``summary`` paragraph. The
description is written in the language of the cluster's decisions: the TF-IDF
keywords shown next to it come from the same texts, and the project's RAG
answers are written in the decision's language too. The prompts name the courts
the project searched instead of assuming one court or one language.

Replies are parsed leniently (code fences, text around the object, keys
translated into the language of the description, unescaped quotes, a reply cut
off by the token limit); a reply that is not JSON at all is kept whole as the
summary with no label, which is how clusters were described before labels
existed.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata

from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable, Iterator, Sequence

logger = logging.getLogger(__name__)

LANGUAGE_NAMES: dict[str, str] = {
    "fr": "French",
    "de": "German",
    "it": "Italian",
    "en": "English",
}
DEFAULT_LANGUAGE = "fr"
# The prompt asks for 3 to 6 words; longer labels are tolerated up to this
# many words, then cut with an ellipsis.
LABEL_MAX_WORDS = 8
LABEL_MAX_CHARS = 120
# Courts named in a prompt before the rest are only counted.
MAX_NAMED_COURTS = 6

# Keys accepted for the two fields, lower-cased and without accents. The
# prompt asks for "label" and "summary" right after "Write in German:" (or
# French, Italian…), and models without a JSON mode sometimes translate them.
_LABEL_KEYS = frozenset(
    {
        "label",
        "title",
        "titre",
        "libelle",
        "intitule",
        "etiquette",
        "titel",
        "bezeichnung",
        "etikett",
        "uberschrift",
        "titolo",
        "etichetta",
    }
)
_SUMMARY_KEYS = frozenset(
    {
        "summary",
        "description",
        "resume",
        "synthese",
        "zusammenfassung",
        "beschreibung",
        "riassunto",
        "sintesi",
        "sommario",
        "descrizione",
    }
)
_KNOWN_KEYS = _LABEL_KEYS | _SUMMARY_KEYS
# Levels of nested objects searched for the two fields.
_MAX_DEPTH = 3

_FENCE_RE = re.compile(r"^```[a-zA-Z]*\s*|\s*```$")
# A key in almost-JSON text, up to the start of its value.
_KEY_RE = re.compile(r'"([^"\\\n]{1,40})"\s*:\s*')
# What may follow the closing quote of a string value: the next key (checked
# against the known keys, so a quoted '"oui", "non":' inside a summary does not
# end it), or an optional trailing comma and the closing brace, the closing
# bracket or the end of the reply.
_NEXT_KEY_RE = re.compile(r'\s*,\s*"([^"\\\n]{1,40})"\s*:')
_VALUE_CLOSE_RE = re.compile(r"\s*,?\s*(?:[}\]]|$)")
_QUOTE_RE = re.compile(r'(?<!\\)"')
# Quotes, guillemets, dashes and punctuation trimmed from both ends of a
# label (the escapes are guillemets, curly and low quotes, en and em dashes).
_LABEL_STRIP = (
    " \t\"'`.,:;-\u00ab\u00bb\u201e\u201c\u201d\u2039\u203a\u2013\u2014"
)


@dataclass(frozen=True, slots=True)
class ClusterDescription:
    """LLM description of one cluster.

    Parameters
    ----------
    label
        Short title of the cluster (3 to 6 words), or ``""`` when the model
        gave none; the cluster's keywords are shown instead.
    summary
        One paragraph describing the cluster, or ``""`` when the call failed.
    """

    label: str = ""
    summary: str = ""


def dominant_language(
    languages: Iterable[str | None], default: str = DEFAULT_LANGUAGE
) -> str:
    """Return the most frequent supported language code.

    Parameters
    ----------
    languages
        Language codes of the cluster's documents, most representative first
        (``"fr"``, ``"de-CH"``, ``""``, ``None``…). Unknown codes are ignored.
    default
        Code returned when no supported language is found.

    Returns
    -------
    str
        A key of :data:`LANGUAGE_NAMES`. Ties go to the language seen first,
        i.e. the language of the most representative document.
    """
    codes = ((language or "").strip().lower()[:2] for language in languages)
    counts = Counter(code for code in codes if code in LANGUAGE_NAMES)
    if not counts:
        return default
    return counts.most_common(1)[0][0]


def _language_name(language: str) -> str:
    return LANGUAGE_NAMES.get(language, LANGUAGE_NAMES[DEFAULT_LANGUAGE])


def _courts_phrase(courts: Sequence[str]) -> str:
    named = [court.strip() for court in courts if court and court.strip()]
    if not named:
        return "Swiss courts"
    shown = named[:MAX_NAMED_COURTS]
    rest = len(named) - len(shown)
    phrase = "; ".join(shown)
    if rest:
        phrase += f"; and {rest} other court{'s' if rest > 1 else ''}"
    return phrase


def build_query_prompt(
    keywords: str, language: str, courts: Sequence[str]
) -> str:
    """Prompt asking for one search query that finds the cluster's passages.

    Parameters
    ----------
    keywords
        The cluster's TF-IDF keywords, comma-separated.
    language
        Language code of the cluster's decisions (see
        :func:`dominant_language`); the query is written in it.
    courts
        Names of the courts the project searched.
    other_themes
        The keywords of the corpus's other clusters: the label is asked to
        say what sets this one apart from them, so that two themes of one
        corpus do not get the same title.

    Returns
    -------
    str
        The prompt. The expected reply is the query alone.
    """
    return (
        "You are a legal assistant writing search queries for a vector "
        f"database of court decisions from: {_courts_phrase(courts)}.\n"
        "The following keywords describe the topic of a cluster of these "
        f"decisions: {keywords}.\n"
        f"Write one search query in {_language_name(language)} that "
        "retrieves the passages of these decisions most relevant to that "
        "topic. Reply with the query only: no explanation, no commentary."
    )


def build_description_prompt(
    keywords: str,
    excerpts: Sequence[str],
    language: str,
    courts: Sequence[str],
    other_themes: Sequence[str] = (),
) -> str:
    """Prompt asking for the cluster's label and summary as JSON.

    Parameters
    ----------
    keywords
        The cluster's TF-IDF keywords, comma-separated.
    excerpts
        One passage per representative decision, most representative first.
    language
        Language code of the cluster's decisions; label and summary are
        written in it.
    courts
        Names of the courts the project searched.

    Returns
    -------
    str
        The prompt. The expected reply is ``{"label": ..., "summary": ...}``,
        read with :func:`parse_description_reply`.
    """
    documents = "\n".join(
        f"document {index}: {excerpt}"
        for index, excerpt in enumerate(excerpts, start=1)
    )
    others = "\n".join(
        f"- {keywords}" for keywords in other_themes if keywords
    )
    distinct = (
        "The same corpus has other clusters, characterised by:\n"
        f"{others}\n"
        "The label must say what sets this cluster apart from them: leave "
        "out the subject they all share and name the issue, stage or "
        "situation proper to this one.\n\n"
        if others
        else ""
    )
    return (
        "You are a Swiss lawyer analysing a cluster of court decisions from: "
        f"{_courts_phrase(courts)}.\n"
        "The decisions were grouped automatically. The keywords that "
        f"characterise the cluster are: {keywords}.\n\n"
        "Excerpts from the most representative decisions of the cluster:\n"
        f"{documents or '(no excerpt available)'}\n\n"
        f"{distinct}"
        f"Write in {_language_name(language)}:\n"
        '- "label": a title of 3 to 6 words naming the legal issue the '
        "decisions share, without court names, dates, case numbers or final "
        "punctuation;\n"
        '- "summary": one neutral, factual paragraph of 4 to 6 sentences on '
        "the recurring facts, the legal issues examined, the legal principles "
        "applied and the solutions adopted. If the cluster is heterogeneous, "
        "describe its dominant issues.\n"
        "Use only the keywords and excerpts above: add no facts, statutes or "
        "case law they do not contain, and do not name the parties or give "
        "full dates.\n\n"
        "Reply with a JSON object only, nothing before or after it:\n"
        '{"label": "...", "summary": "..."}'
    )


def _json_object(text: str) -> dict[str, Any] | None:
    cleaned = _FENCE_RE.sub("", text)
    try:
        value = json.loads(cleaned)
    except (ValueError, RecursionError):
        start = cleaned.find("{")
        if start < 0:
            return None
        try:
            value, _ = json.JSONDecoder().raw_decode(cleaned[start:])
        except (ValueError, RecursionError):
            return None
    return value if isinstance(value, dict) else None


def _key(name: str) -> str:
    """``name`` lower-cased and without accents (``"Résumé"`` → ``"resume"``)."""
    decomposed = unicodedata.normalize("NFKD", name.strip().lower())
    return "".join(
        char for char in decomposed if not unicodedata.combining(char)
    )


def _field(
    payload: dict[str, Any], keys: frozenset[str], depth: int = 0
) -> Any:
    """Value of the first of ``keys`` in ``payload`` or its nested objects."""
    for name, value in payload.items():
        if isinstance(name, str) and _key(name) in keys:
            return value
    if depth < _MAX_DEPTH:
        for value in payload.values():
            if isinstance(value, dict):
                found = _field(value, keys, depth + 1)
                if found is not None:
                    return found
    return None


def _other_texts(value: Any, depth: int = 0) -> Iterator[str]:
    """Non-empty strings of a parsed reply, except those under a label key."""
    if isinstance(value, str):
        if value.strip():
            yield value.strip()
    elif depth < _MAX_DEPTH and isinstance(value, dict):
        for name, item in value.items():
            if not (isinstance(name, str) and _key(name) in _LABEL_KEYS):
                yield from _other_texts(item, depth + 1)
    elif depth < _MAX_DEPTH and isinstance(value, list):
        for item in value:
            yield from _other_texts(item, depth + 1)


def _value_end(rest: str) -> int | None:
    """Index of the quote closing the string value ``rest`` starts with."""
    for quote in _QUOTE_RE.finditer(rest):
        after = quote.end()
        if _VALUE_CLOSE_RE.match(rest, after):
            return quote.start()
        next_key = _NEXT_KEY_RE.match(rest, after)
        if next_key and _key(next_key.group(1)) in _KNOWN_KEYS:
            return quote.start()
    return None


def _lenient_string(
    text: str, keys: frozenset[str]
) -> tuple[str, bool] | None:
    """String value of the first of ``keys`` in almost-JSON text.

    Reads up to the quote that closes the value (the one followed by another
    known key, the closing brace or the end of the reply), so unescaped quotes
    inside the value and a trailing comma are tolerated.

    Returns
    -------
    tuple[str, bool] | None
        The value and whether its closing quote was found (``False`` when the
        reply was cut off inside it), or ``None`` when no such key has a
        string value.
    """
    for match in _KEY_RE.finditer(text):
        if _key(match.group(1)) not in keys or not text.startswith(
            '"', match.end()
        ):
            continue
        rest = text[match.end() + 1 :]
        end = _value_end(rest)
        raw = rest if end is None else rest[:end]
        value = raw.replace('\\"', '"').replace("\\n", "\n").strip()
        return value, end is not None
    return None


def _as_text(value: Any) -> str:
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, (list, tuple)):
        return " ".join(str(item).strip() for item in value if item).strip()
    return ""


def clean_label(value: Any) -> str:
    """Normalise a model-written label.

    Parameters
    ----------
    value
        The ``label`` the model returned (any JSON value).

    Returns
    -------
    str
        The label on one line, without surrounding quotes or final
        punctuation, cut to :data:`LABEL_MAX_WORDS` words and
        :data:`LABEL_MAX_CHARS` characters; ``""`` for anything but text.
    """
    if not isinstance(value, str):
        return ""
    label = " ".join(value.split()).strip(_LABEL_STRIP)
    words = label.split()
    if len(words) > LABEL_MAX_WORDS:
        label = " ".join(words[:LABEL_MAX_WORDS]).rstrip(_LABEL_STRIP) + "…"
    if len(label) > LABEL_MAX_CHARS:
        label = label[: LABEL_MAX_CHARS - 1].rstrip(_LABEL_STRIP) + "…"
    return label


def parse_description_reply(reply: str | None) -> ClusterDescription:
    """Read the model's reply to :func:`build_description_prompt`.

    Parameters
    ----------
    reply
        Raw model output; may be empty (failed call), wrapped in code fences
        or surrounded by text, or not JSON at all.

    Returns
    -------
    ClusterDescription
        Label and summary from the JSON object, whose keys may be translated
        (``titre``/``résumé``, ``Titel``/``Zusammenfassung``…) or nested; an
        object with no summary key gives its longest other text as the
        summary. Almost-JSON (unescaped quotes, a trailing comma, a reply cut
        off by the token limit) is read field by field; a label whose closing
        quote is missing is dropped rather than kept truncated. Any other
        non-empty reply becomes the summary with no label, as before labels
        existed; an empty reply gives an empty description.
    """
    text = (reply or "").strip()
    if not text:
        return ClusterDescription()

    payload = _json_object(text)
    if payload is not None:
        label = clean_label(_field(payload, _LABEL_KEYS))
        summary = _as_text(_field(payload, _SUMMARY_KEYS))
        if not summary:
            summary = max(_other_texts(payload), key=len, default="")
            if summary:
                logger.warning(
                    "Cluster description has no summary key (keys: %s); "
                    "using its longest text.",
                    ", ".join(str(name) for name in list(payload)[:10]),
                )
        if summary:
            return ClusterDescription(label=label, summary=summary)

    lenient_summary = _lenient_string(text, _SUMMARY_KEYS)
    lenient_label = _lenient_string(text, _LABEL_KEYS)
    if lenient_summary is not None or lenient_label is not None:
        label_text, label_closed = lenient_label or ("", False)
        return ClusterDescription(
            label=clean_label(label_text) if label_closed else "",
            summary=lenient_summary[0] if lenient_summary else "",
        )
    return ClusterDescription(summary=text)
