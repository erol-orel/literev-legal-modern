"""Sentry options for production: errors only, and no client data.

Lawyers type client facts into the research assistant (professional secrecy,
art. 321 CP), and the project workflow takes their questions too, so nothing a
user typed and nothing a model wrote may reach Sentry. The SDK is told not to
collect request bodies, cookies, user data or local variables
(:func:`sentry_options`), and the hooks below remove what an integration
could still attach:

- request data other than the method, the URL path and a few technical
  headers (no body, query string, cookies or referrer);
- the arguments of log messages (only the format string is kept), the whole
  message of records logged without arguments (most likely f-strings, whose
  text already holds the values; the code location is sent instead), and the
  extras of log records;
- the local variables of stack frames;
- the messages of exceptions defined outside the application (libraries and
  builtins): an Elasticsearch error quotes the query, a validation error the
  value it rejected;
- query strings recorded by outgoing-HTTP breadcrumbs and spans.

The exception types, stack traces and the messages of the application's own
exceptions are kept: application code must not put user content in log format
strings or in its exception messages (see docs/legal-research.md,
"Confidentiality").
"""

from __future__ import annotations

import logging
import os

from typing import Any

# Request headers kept on an event; every other header (cookies, referrer,
# forwarding headers, custom ones) is dropped.
SAFE_REQUEST_HEADERS = frozenset(
    {"host", "user-agent", "content-type", "content-length", "accept"}
)
# Keys of breadcrumb and span data that hold a URL's query string or fragment.
URL_QUERY_KEYS = ("http.query", "http.fragment")
# Top-level packages whose exception messages are written by the application
# (and reviewed to hold no user content); other messages are replaced.
OWN_EXCEPTION_PACKAGES = frozenset(
    {
        "config",
        "literev",
        "literev_core",
        "lr_clustering",
        "lr_commentary",
        "lr_contracts",
        "lr_echr",
        "lr_fedlex",
        "lr_legal",
        "lr_preprocessing",
        "lr_query",
        "lr_rag",
        "lr_refinement",
        "lr_research",
        "lr_search",
    }
)
FILTERED = "[Filtered]"
# Sent instead of the message of a log record that has no arguments.
FILTERED_LOG_MESSAGE = "[Filtered log message]"


def env_rate(name: str, default: float) -> float:
    """Read a sample rate between 0 and 1 from the environment.

    Parameters
    ----------
    name
        Environment variable name.
    default
        Value used when the variable is unset, empty or not a number (the
        deployment renders ``.env`` from ``.env.tpl``, so an unset variable
        arrives as an empty string).

    Returns
    -------
    float
        The rate, clamped to ``[0, 1]``.
    """
    raw = os.environ.get(name, "").strip()
    try:
        value = float(raw) if raw else default
    except ValueError:
        value = default
    return min(1.0, max(0.0, value))


def _log_template(record: Any) -> str:
    """The format string of a log record, never the values in it.

    A record logged without arguments was most likely formatted before the
    call (an f-string, ruff G004), so its text may hold user content: it is
    replaced by a constant naming the code location, which also keeps such
    events grouped per call site. The logger name travels separately (the
    event's ``logger``, the breadcrumb's ``category``).
    """
    message = getattr(record, "msg", "")
    if not isinstance(message, str):
        return type(message).__name__
    if getattr(record, "args", None):
        return message
    filename = getattr(record, "filename", "?")
    lineno = getattr(record, "lineno", 0)
    function = getattr(record, "funcName", "?")
    return f"{FILTERED_LOG_MESSAGE} {filename}:{lineno} in {function}"


def _scrub_request(event: dict[str, Any]) -> None:
    request = event.get("request")
    if not isinstance(request, dict):
        return
    kept: dict[str, Any] = {}
    if request.get("method"):
        kept["method"] = request["method"]
    if isinstance(request.get("url"), str):
        kept["url"] = request["url"].split("?", 1)[0].split("#", 1)[0]
    headers = request.get("headers")
    if isinstance(headers, dict):
        safe = {
            key: value
            for key, value in headers.items()
            if str(key).lower() in SAFE_REQUEST_HEADERS
        }
        if safe:
            kept["headers"] = safe
    event["request"] = kept


def _scrub_logentry(event: dict[str, Any], hint: dict[str, Any]) -> None:
    logentry = event.get("logentry")
    if not isinstance(logentry, dict):
        return
    record = hint.get("log_record")
    if record is not None:
        template = _log_template(record)
    else:
        # Without the record (``capture_message``), only a message that came
        # with separate parameters is known to be a format string.
        message = logentry.get("message")
        template = (
            message
            if isinstance(message, str) and logentry.get("params")
            else FILTERED_LOG_MESSAGE
        )
    event["logentry"] = {"message": template}


def _scrub_extra(event: dict[str, Any]) -> None:
    extra = event.get("extra")
    if not isinstance(extra, dict):
        return
    job = extra.get("celery-job")
    task_name = job.get("task_name") if isinstance(job, dict) else None
    event["extra"] = (
        {"celery-job": {"task_name": task_name}} if task_name else {}
    )


def _drop_frame_variables(event: dict[str, Any]) -> None:
    for key in ("exception", "threads"):
        container = event.get(key)
        values = (
            container.get("values") if isinstance(container, dict) else None
        )
        for value in values or []:
            stacktrace = (
                value.get("stacktrace") if isinstance(value, dict) else None
            )
            frames = (
                stacktrace.get("frames")
                if isinstance(stacktrace, dict)
                else None
            )
            for frame in frames or []:
                if isinstance(frame, dict):
                    frame.pop("vars", None)


def _filter_foreign_exception_messages(event: dict[str, Any]) -> None:
    container = event.get("exception")
    values = container.get("values") if isinstance(container, dict) else None
    for value in values or []:
        if not isinstance(value, dict) or not value.get("value"):
            continue
        module = value.get("module")
        package = module.split(".", 1)[0] if isinstance(module, str) else ""
        if package not in OWN_EXCEPTION_PACKAGES:
            value["value"] = FILTERED


def _drop_url_queries(data: Any) -> None:
    if isinstance(data, dict):
        for key in URL_QUERY_KEYS:
            data.pop(key, None)


def scrub_event(event: dict[str, Any], hint: dict[str, Any]) -> dict[str, Any]:
    """Remove user content from an error or transaction event.

    Used as both ``before_send`` and ``before_send_transaction``. An exception
    raised here makes the SDK drop the event, never send it unscrubbed.

    Parameters
    ----------
    event
        The serialized event.
    hint
        The SDK hint; ``log_record`` is the record of a logging event.

    Returns
    -------
    dict
        The same event, scrubbed in place.
    """
    _scrub_request(event)
    _scrub_logentry(event, hint or {})
    _scrub_extra(event)
    _drop_frame_variables(event)
    _filter_foreign_exception_messages(event)
    user = event.get("user")
    if isinstance(user, dict):
        event["user"] = {"id": user["id"]} if user.get("id") else {}
    breadcrumbs = event.get("breadcrumbs")
    crumbs = (
        breadcrumbs.get("values") if isinstance(breadcrumbs, dict) else None
    )
    for crumb in crumbs or []:
        if isinstance(crumb, dict):
            _drop_url_queries(crumb.get("data"))
    for span in event.get("spans") or []:
        if isinstance(span, dict):
            _drop_url_queries(span.get("data"))
    contexts = event.get("contexts")
    trace = contexts.get("trace") if isinstance(contexts, dict) else None
    if isinstance(trace, dict):
        _drop_url_queries(trace.get("data"))
    return event


def scrub_breadcrumb(
    crumb: dict[str, Any], hint: dict[str, Any]
) -> dict[str, Any]:
    """Keep only the format string of log breadcrumbs, and no URL queries.

    Parameters
    ----------
    crumb
        The breadcrumb.
    hint
        The SDK hint; ``log_record`` is set for logging breadcrumbs.

    Returns
    -------
    dict
        The same breadcrumb, scrubbed in place.
    """
    record = (hint or {}).get("log_record")
    if record is not None:
        crumb["message"] = _log_template(record)
        crumb["data"] = {}
    else:
        _drop_url_queries(crumb.get("data"))
    return crumb


def sentry_options(
    dsn: str, *, traces_sample_rate: float, profiles_sample_rate: float
) -> dict[str, Any]:
    """Keyword arguments of ``sentry_sdk.init`` for production.

    Events come from errors only (log records at ERROR and above, unhandled
    exceptions); INFO and WARNING records become breadcrumbs.

    Parameters
    ----------
    dsn
        ``SENTRY_DSN``; empty disables Sentry.
    traces_sample_rate
        Share of requests and tasks traced (``SENTRY_TRACES_SAMPLE_RATE``).
    profiles_sample_rate
        Share of traced transactions profiled
        (``SENTRY_PROFILES_SAMPLE_RATE``).

    Returns
    -------
    dict
        The options.
    """
    from sentry_sdk.integrations.django import DjangoIntegration
    from sentry_sdk.integrations.logging import LoggingIntegration

    # ``send_default_pii`` is left unset: sentry-sdk 2.77 deprecates it in
    # favour of ``data_collection``, and unset means False (no cookies, user
    # names, IP addresses, request bodies or LLM prompts). Setting
    # ``data_collection`` instead would drop the SDK's default EventScrubber.
    # Spotlight is pinned off: with SENTRY_SPOTLIGHT set and no DSN, the SDK
    # turns PII collection on.
    return {
        "dsn": dsn,
        "spotlight": False,
        "max_request_body_size": "never",
        "include_local_variables": False,
        "before_send": scrub_event,
        "before_send_transaction": scrub_event,
        "before_breadcrumb": scrub_breadcrumb,
        "traces_sample_rate": traces_sample_rate,
        "profiles_sample_rate": profiles_sample_rate,
        "integrations": [
            LoggingIntegration(level=logging.INFO, event_level=logging.ERROR),
            DjangoIntegration(),
        ],
    }
