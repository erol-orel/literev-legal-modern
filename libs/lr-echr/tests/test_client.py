"""Tests for the HUDOC HTTP client (no network: a fake session)."""

from __future__ import annotations

import logging

from typing import Any, Callable

import pytest
import requests

from lr_echr.client import HudocClient, HudocError
from lr_echr.query import (
    HUDOC_PDF_URL,
    HUDOC_RESULTS_URL,
    HUDOC_TEXT_URL,
    HudocQuery,
)


class FakeResponse:
    def __init__(
        self,
        status_code: int = 200,
        *,
        payload: Any = None,
        text: str = "",
        content: bytes = b"",
        headers: dict[str, str] | None = None,
        encoding: str | None = "utf-8",
    ) -> None:
        self.status_code = status_code
        self._payload = payload
        self.text = text
        self.content = content
        self.headers = headers or {}
        self.encoding = encoding

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("not JSON")
        return self._payload


Responder = Callable[[str, dict[str, str]], Any]


class FakeSession:
    """Answer each GET with the next scripted item or a callable's result."""

    def __init__(self, *answers: Any, responder: Responder | None = None):
        self.answers = list(answers)
        self.responder = responder
        self.calls: list[tuple[str, dict[str, str], Any]] = []
        self.headers: dict[str, str] = {}

    def get(
        self, url: str, params: dict[str, str], timeout: Any = None
    ) -> Any:
        self.calls.append((url, dict(params), timeout))
        answer = (
            self.responder(url, params)
            if self.responder is not None
            else self.answers.pop(0)
        )
        if isinstance(answer, Exception):
            raise answer
        return answer


class Clock:
    """A fake monotonic clock advanced by the fake sleep."""

    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds

    def __call__(self) -> float:
        return self.now


def make_client(
    session: FakeSession, **kwargs: Any
) -> tuple[HudocClient, Clock]:
    clock = Clock()
    options: dict[str, Any] = {"min_interval": 0.0, "backoff": 2.0}
    options.update(kwargs)
    client = HudocClient(
        session,  # type: ignore[arg-type]
        sleep=clock.sleep,
        clock=clock,
        **options,
    )
    return client, clock


def paged_responder(
    rows: list[dict[str, Any]], total: int | None = None
) -> Responder:
    """Serve ``rows`` page by page like /app/query/results."""

    def respond(url: str, params: dict[str, str]) -> FakeResponse:
        assert url == HUDOC_RESULTS_URL
        start, length = int(params["start"]), int(params["length"])
        page = rows[start : start + length]
        return FakeResponse(
            payload={
                "resultcount": len(rows) if total is None else total,
                "results": [{"columns": columns} for columns in page],
                "message": None,
            }
        )

    return respond


@pytest.fixture()
def recorded(search_page: dict[str, Any]) -> list[dict[str, Any]]:
    return [entry["columns"] for entry in search_page["results"]]


def test_iter_records_pages_through_all_results(
    recorded: list[dict[str, Any]],
) -> None:
    rows = recorded
    session = FakeSession(responder=paged_responder(rows))
    client, _clock = make_client(session)
    records = list(client.iter_records(HudocQuery(), page_size=3))
    assert [record.itemid for record in records] == [
        row["itemid"] for row in rows
    ]
    starts = [call[1]["start"] for call in session.calls]
    assert starts == ["0", "3", "6"]
    assert all(call[1]["length"] == "3" for call in session.calls)
    assert all(
        call[1]["sort"] == "kpdate Descending,itemid Ascending"
        for call in session.calls
    )


def test_iter_records_deduplicates_and_honours_limit(
    recorded: list[dict[str, Any]],
) -> None:
    rows = recorded
    duplicated = rows[:2] + rows[1:3]
    session = FakeSession(responder=paged_responder(duplicated))
    client, _clock = make_client(session)
    itemids = [r.itemid for r in client.iter_records(HudocQuery())]
    assert itemids == [rows[0]["itemid"], rows[1]["itemid"], rows[2]["itemid"]]

    session = FakeSession(responder=paged_responder(rows))
    client, _clock = make_client(session)
    limited = list(client.iter_records(HudocQuery(), page_size=2, limit=3))
    assert len(limited) == 3
    assert len(session.calls) == 2  # stops without fetching a third page


def test_iter_records_skips_unparseable_rows(
    recorded: list[dict[str, Any]],
) -> None:
    rows = recorded
    bad = [{**rows[0], "languageisocode": "GER"}, {"docname": "no id"}]
    session = FakeSession(responder=paged_responder(bad + rows[1:2]))
    client, _clock = make_client(session)
    records = list(client.iter_records(HudocQuery()))
    assert [record.itemid for record in records] == [rows[1]["itemid"]]


def test_iter_records_stops_on_an_empty_page_even_if_count_is_higher(
    recorded: list[dict[str, Any]],
) -> None:
    rows = recorded[:2]
    session = FakeSession(responder=paged_responder(rows, total=10))
    client, _clock = make_client(session)
    assert len(list(client.iter_records(HudocQuery(), page_size=2))) == 2
    assert len(session.calls) == 2


def test_missing_documents_are_reported(
    recorded: list[dict[str, Any]], caplog: pytest.LogCaptureFixture
) -> None:
    # What HUDOC did with an unstable sort: a document repeated across a
    # page boundary while another one never came back.
    rows = recorded[:3] + recorded[2:3] + recorded[4:6]
    session = FakeSession(responder=paged_responder(rows, total=len(rows)))
    client, _clock = make_client(session)
    with caplog.at_level(logging.WARNING, logger="lr_echr.client"):
        itemids = [r.itemid for r in client.iter_records(HudocQuery())]
    assert len(itemids) == len(set(itemids)) == 5
    assert "HUDOC reported 6 matches but paging returned 5" in caplog.text


def test_complete_paging_logs_no_warning(
    recorded: list[dict[str, Any]], caplog: pytest.LogCaptureFixture
) -> None:
    session = FakeSession(responder=paged_responder(recorded))
    client, _clock = make_client(session)
    with caplog.at_level(logging.WARNING, logger="lr_echr.client"):
        assert (
            len(list(client.iter_records(HudocQuery(), page_size=2)))
            == len(recorded)
            == 8
        )
    assert caplog.text == ""


def test_page_size_is_clamped(recorded: list[dict[str, Any]]) -> None:
    session = FakeSession(responder=paged_responder(recorded))
    client, _clock = make_client(session)
    list(client.iter_records(HudocQuery(), page_size=50_000))
    assert session.calls[0][1]["length"] == "1000"


def test_count_reads_resultcount() -> None:
    session = FakeSession(
        FakeResponse(payload={"resultcount": 1426, "results": []})
    )
    client, _clock = make_client(session)
    assert client.count(HudocQuery()) == 1426
    assert session.calls[0][1]["length"] == "1"


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse(404, text="<html>not found</html>"),
        FakeResponse(200, payload=None, text="<html></html>"),
        FakeResponse(200, payload={"message": "error"}),
    ],
)
def test_search_errors_raise(response: FakeResponse) -> None:
    client, _clock = make_client(FakeSession(response))
    with pytest.raises(HudocError):
        client.count(HudocQuery())


def test_transient_errors_are_retried_with_backoff() -> None:
    ok = FakeResponse(payload={"resultcount": 3, "results": []})
    session = FakeSession(
        FakeResponse(503),
        requests.ConnectionError("reset"),
        FakeResponse(429, headers={"Retry-After": "7"}),
        ok,
    )
    client, clock = make_client(session, max_retries=4, backoff=2.0)
    assert client.count(HudocQuery()) == 3
    assert len(session.calls) == 4
    # 2 s, 4 s, then the server's Retry-After.
    assert clock.sleeps == [2.0, 4.0, 7.0]
    assert session.calls[0][2] == (10.0, 120.0)


def test_retries_give_up_with_hudoc_error() -> None:
    session = FakeSession(
        requests.Timeout("slow"), FakeResponse(502), FakeResponse(502)
    )
    client, clock = make_client(session, max_retries=2, backoff=1.0)
    with pytest.raises(HudocError, match="3 attempts: HTTP 502"):
        client.count(HudocQuery())
    assert clock.sleeps == [1.0, 2.0]


def test_requests_are_spaced_by_min_interval() -> None:
    session = FakeSession(
        FakeResponse(payload={"resultcount": 1, "results": []}),
        FakeResponse(payload={"resultcount": 1, "results": []}),
    )
    client, clock = make_client(session, min_interval=1.5)
    client.count(HudocQuery())
    client.count(HudocQuery())
    assert clock.sleeps == [1.5]


def test_fetch_text_converts_the_html_body(
    load_html: Callable[[str], str],
) -> None:
    html = load_html("001-253455_roux_eng.html.txt")
    session = FakeSession(FakeResponse(text=html))
    client, _clock = make_client(session)
    content = client.fetch_text("001-253455")
    assert content.text.startswith(
        "FIFTH SECTION\n\nCASE OF ROUX v. SWITZERLAND"
    )
    assert not content.ocr
    url, params, _timeout = session.calls[0]
    assert url == HUDOC_TEXT_URL
    assert params == {"library": "ECHR", "id": "001-253455"}
    assert len(session.calls) == 1  # no PDF request when HTML has text


def test_scanned_document_text_comes_from_the_pdf(
    load_html: Callable[[str], str], load_pdf: Callable[[str], bytes]
) -> None:
    # 001-87911 (K.W. c. Suisse, 1997) is a scan: page images in HTML.
    session = FakeSession(
        FakeResponse(
            text=load_html("001-87911_kw_commission_scan_fre.html.txt")
        ),
        FakeResponse(
            content=load_pdf("001-87911_kw_commission_scan_fre.pdf"),
            headers={"Content-Type": "application/pdf"},
        ),
    )
    client, _clock = make_client(session)
    content = client.fetch_text("001-87911")
    assert content.ocr
    assert content.text.startswith("REQUETE N° 26382/95")
    url, params, _timeout = session.calls[1]
    assert url == HUDOC_PDF_URL
    assert params == {
        "library": "ECHR",
        "id": "001-87911",
        "filename": "001-87911.pdf",
    }


@pytest.mark.parametrize(
    "pdf_answer",
    [
        FakeResponse(204),
        FakeResponse(404),
        FakeResponse(200, content=b"<html>error page</html>"),
    ],
)
def test_no_text_anywhere_is_empty(pdf_answer: FakeResponse) -> None:
    # 001-253732 (Roux c. Suisse, FRE) answered 204 to both when recorded.
    client, _clock = make_client(FakeSession(FakeResponse(204), pdf_answer))
    content = client.fetch_text("001-253732")
    assert content.text == ""
    assert not content.ocr


def test_pdf_errors_raise() -> None:
    client, _clock = make_client(
        FakeSession(FakeResponse(204), FakeResponse(403))
    )
    with pytest.raises(HudocError, match="PDF for 001-1 answered HTTP 403"):
        client.fetch_text("001-1")
    client, _clock = make_client(
        FakeSession(FakeResponse(204), FakeResponse(content=b"%PDF-1.4 junk"))
    )
    with pytest.raises(ValueError, match="unreadable PDF"):
        client.fetch_text("001-1")


def test_fetch_html_forces_utf8_when_undeclared() -> None:
    response = FakeResponse(text="<p>é</p>", encoding="ISO-8859-1")
    client, _clock = make_client(FakeSession(response))
    client.fetch_html("001-1")
    assert response.encoding == "utf-8"


@pytest.mark.parametrize("status", [204, 404])
def test_missing_html_is_empty(status: int) -> None:
    client, _clock = make_client(FakeSession(FakeResponse(status)))
    assert client.fetch_html("001-253732") == ""


def test_other_text_errors_raise() -> None:
    client, _clock = make_client(FakeSession(FakeResponse(403)))
    with pytest.raises(HudocError, match="403"):
        client.fetch_html("001-1")


def test_default_session_sends_a_user_agent() -> None:
    client = HudocClient()
    assert "lr-echr" in client.session.headers["User-Agent"]
