"""The polite onlinekommentar.ch client, over a fake session."""

from __future__ import annotations

import json

from typing import Any, Callable

import pytest
import requests

from lr_commentary.client import (
    USER_AGENT,
    OnlineKommentarClient,
    OnlineKommentarError,
)


class FakeResponse:
    def __init__(
        self,
        status: int = 200,
        payload: Any = None,
        text: str = "",
        headers: dict[str, str] | None = None,
    ) -> None:
        self.status_code = status
        self._payload = payload
        self.text = text if payload is None else json.dumps(payload)
        self.headers = headers or {}

    def json(self) -> Any:
        if self._payload is None:
            raise ValueError("not JSON")
        return self._payload


class FakeSession:
    """Answers in order; records each request."""

    def __init__(self, responses: list[Any]) -> None:
        self.responses = list(responses)
        self.calls: list[
            tuple[str, dict[str, str] | None, dict[str, str]]
        ] = []
        self.headers: dict[str, str] = {}

    def get(
        self,
        url: str,
        params: dict[str, str] | None = None,
        timeout: Any = None,
        headers: dict[str, str] | None = None,
    ) -> FakeResponse:
        self.calls.append((url, params, headers or {}))
        answer = self.responses.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.slept: list[float] = []

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.slept.append(seconds)
        self.now += seconds


def _client(
    session: FakeSession, clock: Clock, **options: Any
) -> OnlineKommentarClient:
    return OnlineKommentarClient(
        session,  # type: ignore[arg-type]
        sleep=clock.sleep,
        clock=clock,
        **options,
    )


def test_requests_are_spaced_and_name_the_application() -> None:
    clock = Clock()
    session = FakeSession([FakeResponse(payload={}), FakeResponse(payload={})])
    client = _client(session, clock, min_interval=1.5)

    client.get("/api/commentaries")
    clock.now += 0.5
    client.get("/api/commentaries")

    assert session.headers["User-Agent"] == USER_AGENT
    assert session.calls[0][0] == "https://onlinekommentar.ch/api/commentaries"
    assert session.calls[0][2] == {"Accept": "application/json"}
    assert clock.slept == [1.0]
    assert client.requests == 2


def test_transient_failures_are_retried_honouring_retry_after() -> None:
    clock = Clock()
    session = FakeSession(
        [
            requests.ConnectionError("reset"),
            FakeResponse(429, headers={"Retry-After": "7"}),
            FakeResponse(payload={"ok": True}),
        ]
    )
    client = _client(session, clock, min_interval=0, backoff=2.0)

    response = client.get("/api/commentaries")

    assert response.status_code == 200
    assert clock.slept == [2.0, 7.0]


def test_too_long_retry_after_or_repeated_failures_raise() -> None:
    clock = Clock()
    session = FakeSession([FakeResponse(503, headers={"Retry-After": "3600"})])
    client = _client(session, clock, min_interval=0)
    with pytest.raises(OnlineKommentarError, match="wait 3600 s"):
        client.get("/api/commentaries")

    session = FakeSession([FakeResponse(502)] * 3)
    client = _client(session, clock, min_interval=0, max_retries=2)
    with pytest.raises(
        OnlineKommentarError, match="after 3 attempts: HTTP 502"
    ):
        client.get("/api/commentaries")


def test_listing_follows_next_links_once(
    load_json: Callable[[str], Any],
) -> None:
    page = load_json("list_de.json")
    first = {
        "data": page["data"][:1],
        "links": {
            "next": "https://onlinekommentar.ch/api/commentaries?page=2"
        },
    }
    second = {
        "data": page["data"],
        # A next link already followed must not loop.
        "links": {
            "next": "https://onlinekommentar.ch/api/commentaries?page=2"
        },
    }
    session = FakeSession(
        [FakeResponse(payload=first), FakeResponse(payload=second)]
    )
    client = _client(session, Clock(), min_interval=0)

    items = list(client.iter_listing("de"))

    assert [item["title"] for item in items] == ["Art. 14 DBG", "Art. 68 StPO"]
    assert session.calls[0][1] == {"language": "de"}
    assert session.calls[1] == (
        "https://onlinekommentar.ch/api/commentaries?page=2",
        None,
        {"Accept": "application/json"},
    )
    with pytest.raises(ValueError):
        list(client.iter_listing("rm"))


def test_listing_without_data_raises() -> None:
    session = FakeSession([FakeResponse(payload={"message": "Server Error"})])
    client = _client(session, Clock(), min_interval=0)

    with pytest.raises(OnlineKommentarError, match="no 'data' list"):
        list(client.iter_listing("fr"))


def test_detail_is_read_from_the_item_link(
    load_json: Callable[[str], Any],
) -> None:
    payload = load_json("detail_de_dbg14.json")
    session = FakeSession(
        [FakeResponse(payload=payload), FakeResponse(404, text="Not Found")]
    )
    client = _client(session, Clock(), min_interval=0)
    item = {"id": payload["data"]["id"], "link": payload["data"]["link"]}

    detail = client.fetch_detail(item)

    assert (
        detail["suggested_citation_short"]
        == "OK-Bentele/Hongler, Art. 14 DBG N. XXX."
    )
    assert session.calls[0][0] == payload["data"]["link"]
    with pytest.raises(OnlineKommentarError, match="HTTP 404"):
        client.fetch_detail(item)


def test_original_language_is_read_from_the_page(
    load_text: Callable[[str], str],
) -> None:
    session = FakeSession(
        [
            FakeResponse(text=load_text("page_fr_dbg14.html.txt")),
            FakeResponse(404, text="Not Found"),
        ]
    )
    client = _client(session, Clock(), min_interval=0)
    url = "https://onlinekommentar.ch/fr/kommentare/dbg14"

    assert client.fetch_original_language(url) == "de"
    assert session.calls[0][2] == {"Accept": "text/html"}
    assert client.fetch_original_language(url) is None
