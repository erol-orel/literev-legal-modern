"""Calling the LLM port for JSON, with one repair retry.

``LLMPort.complete_json`` raises ``ValueError`` when the reply is not a JSON
object. A reply that parses but does not have the required structure is
treated the same way. Either failure triggers exactly one retry with the
problem spelled out; a second failure propagates as ``ValueError``. Any other
exception (network, quota, authentication) propagates unchanged.
"""

from __future__ import annotations

import re

from collections.abc import Callable
from typing import Any, TypeVar

from lr_contracts.research import LLMPort

T = TypeVar("T")


class SchemaError(ValueError):
    """The model's JSON does not have the structure a stage needs."""


REPAIR_INSTRUCTION = (
    "\n\n---\nYour previous reply could not be used: {problem}\n"
    "Reply again with the complete JSON object described above and nothing "
    "else: no comment, no Markdown fence, no text before or after it. Keep "
    "the same content rules. If your previous reply was cut off, be more "
    "concise — shorter sentences, no repetition, fewer list entries — but "
    "keep every required key."
)
# The repair retry may write this much more than the first attempt.
RETRY_TOKEN_FACTOR = 1.5


def call_json(
    llm: LLMPort,
    *,
    system: str,
    user: str,
    validate: Callable[[dict[str, Any]], T],
    max_tokens: int | None = None,
    retry_max_tokens: int | None = None,
) -> T:
    """Ask the model for a JSON object and validate it.

    Parameters
    ----------
    llm
        The chat-model port.
    system, user
        Prompts.
    validate
        Turns the raw object into the stage's value; raises
        :class:`SchemaError` when the structure is unusable.
    max_tokens
        Optional output cap passed to the port.
    retry_max_tokens
        Output cap of the repair retry; defaults to ``max_tokens`` times
        ``RETRY_TOKEN_FACTOR`` (a cut-off reply needs more room).

    Returns
    -------
    T
        The validated value.

    Raises
    ------
    ValueError
        When the reply is still not usable after the repair retry.
    """
    try:
        return validate(_ask(llm, system, user, max_tokens))
    except ValueError as exc:
        problem = str(exc) or exc.__class__.__name__
    repaired = user + REPAIR_INSTRUCTION.format(problem=problem[:500])
    retry_tokens = retry_max_tokens
    if retry_tokens is None and max_tokens is not None:
        retry_tokens = int(max_tokens * RETRY_TOKEN_FACTOR)
    return validate(_ask(llm, system, repaired, retry_tokens))


def _ask(
    llm: LLMPort, system: str, user: str, max_tokens: int | None
) -> dict[str, Any]:
    reply = llm.complete_json(
        system=system, user=user, temperature=0.0, max_tokens=max_tokens
    )
    if not isinstance(reply, dict):
        raise SchemaError("the reply is not a JSON object")
    return reply


# Coercion helpers shared by the stage validators ------------------------------


# What a cut leaves of a source marker or a link at the end of a text:
# « … la demeure [L12 », « … [S3](https://… ».
_CUT_MARKER_RE = re.compile(r"\s*\[[^\[\]]{0,12}$|\s*\[[^\[\]]*\]\([^()]*$")


def as_text(value: object, limit: int = 4000) -> str:
    """Return ``value`` as stripped text (numbers allowed), capped.

    A text cut at ``limit`` loses the marker the cut went through
    (« [L12 »), so no half marker reaches the memo.
    """
    if isinstance(value, str):
        text = value.strip()
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        text = str(value)
    else:
        return ""
    if len(text) <= limit:
        return text
    return _CUT_MARKER_RE.sub("", text[:limit]).rstrip()


def as_text_list(
    value: object, limit: int = 20, size: int = 1500
) -> list[str]:
    """Return ``value`` as a list of non-empty strings.

    Accepts a list of strings, a list of objects with a ``text`` field, or a
    single string.
    """
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        return []
    items: list[str] = []
    for entry in value:
        if isinstance(entry, dict):
            entry = entry.get("text") or entry.get("question") or ""
        text = as_text(entry, size)
        if text and text not in items:
            items.append(text)
        if len(items) >= limit:
            break
    return items
