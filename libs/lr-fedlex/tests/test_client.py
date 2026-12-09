"""Fedlex client tests with a fake HTTP session and a real SPARQL answer."""

from __future__ import annotations

import datetime as dt
import json

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import requests

from lr_fedlex import (
    SPARQL_URL,
    FedlexClient,
    FedlexError,
    build_versions_query,
    select_current,
)

FIXTURES = Path(__file__).parent / "fixtures"
SPARQL_ANSWER = (FIXTURES / "sparql_cpp.json").read_bytes()
XML_URL = (
    "https://fedlex.data.admin.ch/filestore/fedlex.data.admin.ch/eli/cc/"
    "2010/267/20250401/fr/xml/fedlex-data-admin-ch-eli-cc-2010-267-"
    "20250401-fr-xml-4.xml"
)


@dataclass
class FakeResponse:
    status_code: int
    content: bytes = b""


class FakeSession:
    """Returns queued responses (or raises queued exceptions) in order."""

    def __init__(self, *responses: FakeResponse | Exception) -> None:
        self.responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        response = self.responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def _client(
    session: FakeSession, **kwargs: Any
) -> tuple[FedlexClient, list[float]]:
    sleeps: list[float] = []
    client = FedlexClient(
        session=session,  # type: ignore[arg-type]
        sleep=sleeps.append,
        **kwargs,
    )
    return client, sleeps


def test_build_versions_query() -> None:
    query = build_versions_query("312.0", dt.date(2026, 11, 30))
    assert 'FILTER(STR(?notation) = "312.0")' in query
    assert '"2026-11-30"^^xsd:date' in query
    # Only a repeal effective on the reference date excludes an act: one
    # repealed later is in force (its successor has no version yet).
    assert (
        "FILTER NOT EXISTS { ?act jolux:dateNoLongerInForce ?repealed . "
        'FILTER(?repealed <= "2026-11-30"^^xsd:date) }'
    ) in " ".join(query.split())
    assert "language/FRA" in query and "language/ITA" in query
    assert "GROUP BY" in query and "SAMPLE(?file)" in query
    with pytest.raises(ValueError):
        build_versions_query('312.0" } DROP', dt.date(2026, 1, 1))


def test_select_current_picks_the_latest_version_per_language() -> None:
    rows = [
        {key: value["value"] for key, value in binding.items()}
        for binding in json.loads(SPARQL_ANSWER)["results"]["bindings"]
    ]
    current = select_current("312.0", rows)
    assert set(current) == {"fr", "de", "it"}
    french = current["fr"]
    assert french.version_date == "2025-04-01"
    assert french.format == "xml"
    assert french.url == XML_URL
    assert french.eli == "eli/cc/2010/267"
    html = select_current("312.0", rows, file_format="html")
    assert html["de"].url.endswith("-de-html-4.html")


def test_select_current_falls_back_when_a_language_lags() -> None:
    rows = [
        {
            "act": "a",
            "lang": "FRA",
            "validFrom": "2026-01-01",
            "format": "xml",
            "url": "fr-new",
        },
        {
            "act": "a",
            "lang": "ITA",
            "validFrom": "2025-01-01",
            "format": "xml",
            "url": "it-old",
        },
        {
            "act": "a",
            "lang": "FRA",
            "validFrom": "2025-01-01",
            "format": "xml",
            "url": "fr-old",
        },
        {
            "act": "a",
            "lang": "ENG",
            "validFrom": "2026-01-01",
            "format": "xml",
            "url": "en",
        },
        {
            "act": "a",
            "lang": "FRA",
            "validFrom": "",
            "format": "xml",
            "url": "bad",
        },
    ]
    current = select_current("1", rows)
    assert current["fr"].url == "fr-new"
    assert current["it"].url == "it-old"
    assert "de" not in current


def test_current_versions_posts_the_query() -> None:
    session = FakeSession(FakeResponse(200, SPARQL_ANSWER))
    client, _ = _client(session)
    versions = client.current_versions("312.0", on=dt.date(2026, 11, 30))
    assert list(versions) == ["fr", "de", "it"]
    call = session.calls[0]
    assert call["method"] == "POST"
    assert call["url"] == SPARQL_URL
    assert call["headers"]["Accept"] == "application/sparql-results+json"
    assert '"312.0"' in call["data"]["query"]
    assert call["timeout"] == client.timeout


def test_retries_on_server_errors_and_network_failures() -> None:
    session = FakeSession(
        FakeResponse(503),
        requests.ConnectionError("reset"),
        FakeResponse(200, b"<xml/>"),
    )
    client, sleeps = _client(session, retries=3, backoff=1.5)
    assert client.download(XML_URL) == b"<xml/>"
    assert sleeps == [1.5, 3.0]
    assert len(session.calls) == 3


def test_gives_up_after_the_last_attempt() -> None:
    session = FakeSession(requests.Timeout("slow"), requests.Timeout("slow"))
    client, sleeps = _client(session, retries=2)
    with pytest.raises(FedlexError, match="Timeout"):
        client.download(XML_URL)
    assert sleeps == [2.0]


def test_client_errors_are_not_retried() -> None:
    session = FakeSession(FakeResponse(404))
    client, sleeps = _client(session)
    with pytest.raises(FedlexError, match="HTTP 404"):
        client.download(XML_URL)
    assert sleeps == []


def test_invalid_sparql_answer() -> None:
    client, _ = _client(FakeSession(FakeResponse(200, b"<html>busy</html>")))
    with pytest.raises(FedlexError, match="not JSON"):
        client.sparql("SELECT * WHERE {}")
    client, _ = _client(FakeSession(FakeResponse(200, b"[]")))
    with pytest.raises(FedlexError, match="JSON object"):
        client.sparql("SELECT * WHERE {}")
    client, _ = _client(FakeSession(FakeResponse(200, b'{"results": {}}')))
    assert client.sparql("SELECT * WHERE {}") == []


@pytest.mark.parametrize(
    "url",
    [
        "http://fedlex.data.admin.ch/filestore/x.xml",
        "https://example.org/x.xml",
        "https://intranet.fedlex.admin.ch/casematesbo/filestore/x.xml",
    ],
)
def test_download_only_from_the_public_filestore(url: str) -> None:
    client, _ = _client(FakeSession())
    with pytest.raises(FedlexError, match="not a Fedlex filestore URL"):
        client.download(url)


def test_empty_download_is_an_error() -> None:
    client, _ = _client(FakeSession(FakeResponse(200, b"")))
    with pytest.raises(FedlexError, match="empty file"):
        client.download(XML_URL)


def test_current_files_pairs_xml_and_html_with_valid_until() -> None:
    session = FakeSession(FakeResponse(200, SPARQL_ANSWER))
    client, _ = _client(session)
    files = client.current_files("312.0", on=dt.date(2026, 11, 30))
    assert list(files) == ["fr", "de", "it"]
    french = files["fr"]
    assert sorted(french) == ["html", "xml"]
    assert french["xml"].url == XML_URL
    assert french["html"].url.endswith("-20250401-fr-html-4.html")
    assert {
        (found.version_date, found.valid_until)
        for formats in files.values()
        for found in formats.values()
    } == {("2025-04-01", "2026-12-31")}
    assert len(session.calls) == 1
    assert "dateEndApplicability" in session.calls[0]["data"]["query"]
