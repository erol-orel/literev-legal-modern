"""Calling the LLM port for JSON, with one repair retry.

``LLMPort.complete_json`` raises ``ValueError`` when the reply is not a JSON
object. A reply that parses but does not have the required structure is
treated the same way. Either failure triggers exactly one retry with the
problem spelled out; a second failure propagates as ``ValueError``. Any other
exception (network, quota, authentication) propagates unchanged. A
:class:`CallTrace` passed to :func:`call_json` records the repair retry and
whether the reply was cut off at the output limit, for the memo's
``search_trace``.
"""

from __future__ import annotations

import json
import logging
import re

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, TypeVar

from lr_contracts.research import LLMPort, ReplyTruncated

logger = logging.getLogger(__name__)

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


@dataclass(slots=True)
class CallTrace:
    """What one :func:`call_json` call went through.

    ``max_tokens`` and ``retry_max_tokens`` are the output caps asked for
    (0: none), ``retries`` the repair retries (0 or 1), ``truncated`` how
    many replies were cut off at the output limit
    (:class:`~lr_contracts.research.ReplyTruncated`), ``error`` the type of
    the first reply's problem (``""`` when it was usable) and
    ``reply_chars`` the length of the JSON reply kept. No reply text is
    kept: it restates the client's facts.
    """

    max_tokens: int = 0
    retry_max_tokens: int = 0
    retries: int = 0
    truncated: int = 0
    error: str = ""
    reply_chars: int = 0

    def record(self) -> dict[str, Any]:
        """The trace as the memo's ``search_trace.llm_calls`` holds it."""
        return {
            "max_tokens": self.max_tokens,
            "retry_max_tokens": self.retry_max_tokens,
            "retries": self.retries,
            "truncated": self.truncated,
            "error": self.error,
            "reply_chars": self.reply_chars,
        }


def call_json(
    llm: LLMPort,
    *,
    system: str,
    user: str,
    validate: Callable[[dict[str, Any]], T],
    max_tokens: int | None = None,
    retry_max_tokens: int | None = None,
    trace: CallTrace | None = None,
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
    trace
        Filled with the caps, the repair retry and the truncations, when
        given.

    Returns
    -------
    T
        The validated value.

    Raises
    ------
    ValueError
        When the reply is still not usable after the repair retry.
    """
    trace = trace if trace is not None else CallTrace()
    trace.max_tokens = max_tokens or 0
    try:
        return validate(_ask(llm, system, user, max_tokens, trace))
    except ValueError as exc:
        problem = str(exc) or exc.__class__.__name__
        trace.error = type(exc).__name__
    repaired = user + REPAIR_INSTRUCTION.format(problem=problem[:500])
    retry_tokens = retry_max_tokens
    if retry_tokens is None and max_tokens is not None:
        retry_tokens = int(max_tokens * RETRY_TOKEN_FACTOR)
    trace.retries += 1
    trace.retry_max_tokens = retry_tokens or 0
    # The error's type only: its text can quote the reply.
    logger.warning(
        "Model reply unusable (%s%s); retrying once with %s output tokens.",
        trace.error,
        ", cut off at the output limit" if trace.truncated else "",
        retry_tokens,
    )
    return validate(_ask(llm, system, repaired, retry_tokens, trace))


def _ask(
    llm: LLMPort,
    system: str,
    user: str,
    max_tokens: int | None,
    trace: CallTrace,
) -> dict[str, Any]:
    try:
        reply = llm.complete_json(
            system=system, user=user, temperature=0.0, max_tokens=max_tokens
        )
    except ReplyTruncated:
        trace.truncated += 1
        raise
    if not isinstance(reply, dict):
        raise SchemaError("the reply is not a JSON object")
    trace.reply_chars = len(json.dumps(reply, ensure_ascii=False, default=str))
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
