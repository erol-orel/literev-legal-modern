"""The key questions asked before a research (« Préciser les faits »).

A lawyer may start a research from one sentence, or first ask the model for
the three to five facts whose answers change the analysis
(:func:`lr_research.key_questions`), answer them, and start the research
with those answers (``LegalResearch.facts``).

The call runs inside the web request (a gunicorn sync worker), so it has
tighter limits than a research job (:data:`INTAKE_LIMITS`), and each user
may ask at most :data:`INTAKE_PER_HOUR` times an hour. The question is never
logged.
"""

from __future__ import annotations

import logging

from django.contrib.auth.models import User
from django.core.cache import cache

from literev.libs.research.llm import LLMLimits, build_research_llm

logger = logging.getLogger(__name__)

# One request of at most a minute, the whole call (repair retry included)
# at most a minute and a half: a web worker is held that long at worst.
INTAKE_LIMITS = LLMLimits(
    request_timeout_s=60.0,
    deadline_s=90.0,
    max_output_tokens=4000,
    max_retries=1,
)
INTAKE_PER_HOUR = 30
_WINDOW_S = 3600

UNAVAILABLE_ERROR = (
    "The key questions could not be prepared. Start the research from your "
    "question, or try again in a moment."
)


class IntakeUnavailable(Exception):
    """The model could not give the key questions (HTTP 502)."""


class IntakeLimitExceeded(Exception):
    """The user asked for key questions too often (HTTP 429)."""


def _count_call(user: User) -> int:
    """Count one call in the user's hourly window and return the count."""
    key = f"research-intake:{user.pk}"
    cache.add(key, 0, _WINDOW_S)
    try:
        return int(cache.incr(key))
    except ValueError:
        # The key expired between add and incr: this call opens a window.
        cache.set(key, 1, _WINDOW_S)
        return 1


def suggest_key_questions(user: User, question: str) -> list[dict[str, str]]:
    """The key facts to ask before researching ``question``.

    Parameters
    ----------
    user
        The lawyer asking (for the hourly limit).
    question
        The normalized question.

    Returns
    -------
    list[dict[str, str]]
        Three to five ``{"question", "why"}``, in the question's language.

    Raises
    ------
    IntakeLimitExceeded
        When the user asked more than ``INTAKE_PER_HOUR`` times this hour.
    IntakeUnavailable
        When the model is not configured, cannot be reached or gives an
        unusable reply.
    """
    from lr_research import key_questions

    if _count_call(user) > INTAKE_PER_HOUR:
        raise IntakeLimitExceeded(
            "You asked for key questions too often. Start the research from "
            "your question, or try again later."
        )
    try:
        return key_questions(question, build_research_llm(INTAKE_LIMITS))
    except Exception as exc:  # any failure: the lawyer starts without them
        logger.warning("Key questions unavailable (%s).", type(exc).__name__)
        raise IntakeUnavailable(UNAVAILABLE_ERROR) from exc
