"""Sentry never receives client data (config/sentry.py).

Unit tests of the scrubbing hooks, then an end-to-end check with the
installed SDK and the production options: a failing research request whose
body, local variables and log arguments carry client facts produces an error
event (and a transaction) in which none of them appears.
"""

from __future__ import annotations

import json
import logging

from pathlib import Path
from typing import Any, Iterator
from unittest.mock import patch

import pytest
import sentry_sdk

from django.contrib.auth.models import User
from django.urls import reverse
from rest_framework.test import APIClient
from sentry_sdk.envelope import Envelope
from sentry_sdk.transport import Transport

from config.sentry import (
    FILTERED_LOG_MESSAGE,
    OWN_EXCEPTION_PACKAGES,
    env_rate,
    scrub_breadcrumb,
    scrub_event,
    sentry_options,
)

SECRET = "Jean Dupont a vole 4000 francs a son employeur"


def _record(msg: str, *args: Any) -> logging.LogRecord:
    return logging.LogRecord(
        "literev.libs.research.llm",
        logging.ERROR,
        __file__,
        1,
        msg,
        args,
        None,
        func="get_filters",
    )


class TestScrubEvent:
    def test_request_keeps_method_path_and_technical_headers(self) -> None:
        event = {
            "request": {
                "method": "POST",
                "url": "https://literev.example/api/project/research/?q=x",
                "query_string": f"q={SECRET}",
                "data": {"question": SECRET},
                "cookies": {"sessionid": "abc"},
                "headers": {
                    "User-Agent": "Firefox",
                    "Referer": f"https://literev.example/research/?q={SECRET}",
                    "Cookie": "sessionid=abc",
                },
                "env": {"SERVER_NAME": "literev"},
            }
        }

        scrub_event(event, {})

        assert event["request"] == {
            "method": "POST",
            "url": "https://literev.example/api/project/research/",
            "headers": {"User-Agent": "Firefox"},
        }

    def test_log_events_keep_the_format_string_only(self) -> None:
        record = _record("Hactar reply: %s", SECRET)
        event = {
            "logentry": {
                "message": "Hactar reply: %s",
                "formatted": f"Hactar reply: {SECRET}",
                "params": [SECRET],
            },
            "extra": {"question": SECRET, "sys.argv": ["gunicorn"]},
        }

        scrub_event(event, {"log_record": record})

        assert event["logentry"] == {"message": "Hactar reply: %s"}
        assert event["extra"] == {}

    def test_preformatted_log_message_objects_are_not_sent(self) -> None:
        record = _record("%s")
        record.msg = {"answer": SECRET}  # type: ignore[assignment]
        event = {"logentry": {"message": str(record.msg)}}

        scrub_event(event, {"log_record": record})

        assert SECRET not in json.dumps(event)

    def test_messages_logged_without_arguments_are_replaced(self) -> None:
        """An f-string's text already holds the values: send the location."""
        record = _record(f"Invalid JSON data for key filter_x: {SECRET}")
        event = {"logentry": {"message": record.msg}, "logger": record.name}

        scrub_event(event, {"log_record": record})

        assert event["logentry"] == {
            "message": f"{FILTERED_LOG_MESSAGE} test_sentry.py:1 in get_filters"
        }
        assert event["logger"] == "literev.libs.research.llm"

    def test_messages_without_a_record_need_parameters(self) -> None:
        captured = {"logentry": {"message": f"Failed for {SECRET}"}}
        formatted = {
            "logentry": {"message": "Failed for %s", "params": [SECRET]}
        }

        scrub_event(captured, {})
        scrub_event(formatted, {})

        assert captured["logentry"] == {"message": FILTERED_LOG_MESSAGE}
        assert formatted["logentry"] == {"message": "Failed for %s"}

    def test_celery_job_keeps_the_task_name_only(self) -> None:
        event = {
            "extra": {
                "celery-job": {
                    "task_name": "literev.tasks.run_legal_research",
                    "args": [12],
                    "kwargs": {"question": SECRET},
                }
            }
        }

        scrub_event(event, {})

        assert event["extra"] == {
            "celery-job": {"task_name": "literev.tasks.run_legal_research"}
        }

    def test_frame_variables_and_url_queries_are_removed(self) -> None:
        frame = {"function": "post", "vars": {"question": SECRET}}
        event = {
            "exception": {"values": [{"stacktrace": {"frames": [frame]}}]},
            "threads": {"values": [{"stacktrace": {"frames": [dict(frame)]}}]},
            "breadcrumbs": {
                "values": [
                    {
                        "category": "httplib",
                        "data": {"url": "https://x", "http.query": SECRET},
                    }
                ]
            },
            "spans": [{"data": {"http.query": SECRET, "http.fragment": "a"}}],
            "user": {"id": 3, "email": "lawyer@example.com"},
        }

        scrub_event(event, {})

        assert SECRET not in json.dumps(event)
        assert event["exception"]["values"][0]["stacktrace"]["frames"] == [
            {"function": "post"}
        ]
        assert event["user"] == {"id": 3}

    def test_only_application_exceptions_keep_their_message(self) -> None:
        event = {
            "exception": {
                "values": [
                    {
                        "type": "BadRequestError",
                        "module": "elasticsearch",
                        "value": f"failed to create query: [{SECRET}]",
                    },
                    {"type": "ValueError", "value": SECRET},
                    {
                        "type": "CaseLawUnavailable",
                        "module": "literev.libs.research.case_law",
                        "value": "BadRequestError (HTTP 400, parsing_exception)",
                    },
                    {
                        "type": "SchemaError",
                        "module": "lr_research.llm",
                        "value": '"issues" must be a list',
                    },
                ]
            },
            "contexts": {"trace": {"data": {"http.query": SECRET}}},
        }

        scrub_event(event, {})

        assert SECRET not in json.dumps(event)
        assert [v["value"] for v in event["exception"]["values"]] == [
            "[Filtered]",
            "[Filtered]",
            "BadRequestError (HTTP 400, parsing_exception)",
            '"issues" must be a list',
        ]


class TestScrubBreadcrumb:
    def test_log_breadcrumbs_keep_the_format_string_only(self) -> None:
        record = _record("Planning research for %s", SECRET)
        crumb = {
            "type": "log",
            "message": f"Planning research for {SECRET}",
            "data": {"question": SECRET},
        }

        scrub_breadcrumb(crumb, {"log_record": record})

        assert crumb["message"] == "Planning research for %s"
        assert crumb["data"] == {}

    def test_log_breadcrumbs_without_arguments_are_replaced(self) -> None:
        record = _record(f"There is no keyword in the matrix: {SECRET}")
        crumb = {"type": "log", "category": record.name, "message": record.msg}

        scrub_breadcrumb(crumb, {"log_record": record})

        assert crumb["message"].startswith(FILTERED_LOG_MESSAGE)
        assert crumb["category"] == "literev.libs.research.llm"
        assert SECRET not in json.dumps(crumb)

    def test_http_breadcrumbs_lose_their_query(self) -> None:
        crumb = {"type": "http", "data": {"url": "u", "http.query": SECRET}}
        scrub_breadcrumb(crumb, {})
        assert crumb["data"] == {"url": "u"}


def test_own_packages_are_matched_exactly() -> None:
    values = [
        {"type": "Error", "module": module, "value": SECRET}
        for module in (
            "configparser",
            "literevil.errors",
            "lr_other",
            "config.sentry",
            "literev_core.preprocessing",
            "lr_research.llm",
        )
    ]
    event = {"exception": {"values": values}}

    scrub_event(event, {})

    kept = [v["value"] == SECRET for v in event["exception"]["values"]]
    assert kept == [False, False, False, True, True, True]


def test_every_framework_free_library_is_an_own_package() -> None:
    libs = Path(__file__).resolve().parents[4] / "libs"
    packages = {
        package.name
        for package in libs.glob("lr-*/src/lr_*")
        if (package / "__init__.py").exists()
    }
    assert packages
    assert packages <= OWN_EXCEPTION_PACKAGES


def test_env_rate_defaults_and_clamps(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SENTRY_TEST_RATE", "")
    assert env_rate("SENTRY_TEST_RATE", 0.1) == 0.1
    monkeypatch.setenv("SENTRY_TEST_RATE", "abc")
    assert env_rate("SENTRY_TEST_RATE", 0.1) == 0.1
    monkeypatch.setenv("SENTRY_TEST_RATE", "0.25")
    assert env_rate("SENTRY_TEST_RATE", 0.1) == 0.25
    monkeypatch.setenv("SENTRY_TEST_RATE", "7")
    assert env_rate("SENTRY_TEST_RATE", 0.1) == 1.0


def test_vendor_usage_telemetry_is_off() -> None:
    """ragas and Chroma do not report usage to their vendors."""
    from chromadb.config import Settings as ChromaSettings
    from ragas._analytics import do_not_track

    assert do_not_track() is True
    assert ChromaSettings().anonymized_telemetry is False


class CapturingTransport(Transport):
    """Keeps envelopes in memory instead of sending them."""

    def __init__(self) -> None:
        super().__init__({"dsn": None})
        self.envelopes: list[Envelope] = []

    def capture_envelope(self, envelope: Envelope) -> None:
        self.envelopes.append(envelope)


@pytest.fixture
def sentry_transport() -> Iterator[CapturingTransport]:
    """The production options on a live SDK client, captured in memory."""
    transport = CapturingTransport()
    options = sentry_options(
        "https://public@sentry.invalid/1",
        traces_sample_rate=1.0,
        profiles_sample_rate=0.0,
    )
    sentry_sdk.init(transport=transport, **options)
    try:
        yield transport
    finally:
        sentry_sdk.get_client().close()
        sentry_sdk.get_global_scope().set_client(None)


def test_production_options_are_safe(
    sentry_transport: CapturingTransport,
) -> None:
    """The options as the installed SDK resolves them collect no client data."""
    options = sentry_sdk.get_client().options
    assert sentry_sdk.get_client().should_send_default_pii() is False
    assert options["max_request_body_size"] == "never"
    assert options["include_local_variables"] is False
    assert options["spotlight"] is False
    assert options["event_scrubber"] is not None
    # sentry-sdk >= 2.76 resolves the options into ``data_collection``.
    collection = options.get("data_collection")
    if collection is not None:
        assert collection["user_info"] is False
        assert collection["stack_frame_variables"] is False
        assert collection["gen_ai"] == {"inputs": False, "outputs": False}
        assert collection["database_query_data"] is False
    logging_integration = sentry_sdk.get_client().get_integration("logging")
    assert logging_integration is not None
    assert logging_integration._handler.level == logging.ERROR


def _payloads(transport: CapturingTransport) -> list[tuple[str, str]]:
    return [
        (str(item.headers.get("type")), item.get_bytes().decode("utf-8"))
        for envelope in transport.envelopes
        for item in envelope.items
    ]


@pytest.mark.django_db
def test_failing_research_request_sends_no_client_data(
    sentry_transport: CapturingTransport, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO, logger="literev.libs.research.service")
    user = User.objects.create_user(username="lawyer", password="pw-1234!")
    client = APIClient(raise_request_exception=False)
    client.force_authenticate(user=user)
    research_logger = logging.getLogger("literev.libs.research.service")

    def failing_create(*args: Any, **kwargs: Any) -> None:
        question = kwargs["question"]
        research_logger.info("Creating research for %s", question)
        research_logger.warning("Slow start for %s", question)
        research_logger.error("Could not create research for %s", question)
        research_logger.error(f"Could not store {question}")
        raise RuntimeError(f"database unavailable while storing {question}")

    # The test client bypasses the WSGI handler that opens a request scope
    # and a transaction in production; open both here.
    with (
        sentry_sdk.isolation_scope(),
        sentry_sdk.start_transaction(op="http.server", name="research"),
        patch("literev.api.research.create_research", failing_create),
    ):
        response = client.post(
            reverse("api-research"),
            {"question": f"Mon client {SECRET} : que risque-t-il ?"},
            format="json",
        )

    assert response.status_code == 500
    payloads = _payloads(sentry_transport)
    kinds = [kind for kind, _ in payloads]
    assert "event" in kinds
    assert "transaction" in kinds
    for _, body in payloads:
        assert "Dupont" not in body
        assert '"vars"' not in body

    events = [json.loads(body) for kind, body in payloads if kind == "event"]
    levels = {event.get("level") for event in events}
    assert "warning" not in levels
    assert {"message": "Could not create research for %s"} in [
        event.get("logentry") for event in events
    ]
    assert any(
        str((event.get("logentry") or {}).get("message", "")).startswith(
            FILTERED_LOG_MESSAGE
        )
        for event in events
    )
    exception_event = next(event for event in events if event.get("exception"))
    # The test client bypasses the WSGI middleware that adds the method and
    # URL; the Django integration still attaches (scrubbed) request data.
    request = exception_event.get("request", {})
    assert not {"data", "cookies", "query_string", "env"} & set(request)
    assert exception_event["exception"]["values"][-1]["type"] == "RuntimeError"
    crumbs = exception_event["breadcrumbs"]["values"]
    assert {"Creating research for %s", "Slow start for %s"} <= {
        crumb.get("message") for crumb in crumbs
    }
