"""Polite HTTP client for the HUDOC search and full-text endpoints."""

from __future__ import annotations

import logging
import time

from dataclasses import dataclass
from typing import Any, Callable, Iterator

import requests

from lr_echr.query import (
    HUDOC_PDF_URL,
    HUDOC_RESULTS_URL,
    HUDOC_TEXT_URL,
    HudocQuery,
    build_params,
)
from lr_echr.records import HudocRecord
from lr_echr.text import html_to_text, pdf_to_text

logger = logging.getLogger(__name__)

USER_AGENT = "lr-echr (HUDOC importer; +https://hudoc.echr.coe.int)"
# Statuses worth retrying: rate limiting, server and Cloudflare edge errors.
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504, 520, 521, 522, 524})
MAX_PAGE_SIZE = 1000
_MAX_BACKOFF_S = 120.0


class HudocError(RuntimeError):
    """HUDOC could not be reached or answered with an unusable response."""


@dataclass(frozen=True, slots=True)
class DocumentText:
    """The plain text of a HUDOC document and where it came from.

    Attributes
    ----------
    text
        The text; empty when HUDOC has none.
    ocr
        Whether the text is the OCR layer of a scanned document (it may then
        contain recognition errors).
    """

    text: str
    ocr: bool = False


class HudocClient:
    """Read HUDOC metadata and document text without hammering the service.

    Requests are spaced by at least ``min_interval`` seconds. Connection
    errors, timeouts and the statuses in :data:`RETRY_STATUSES` are retried up
    to ``max_retries`` times with exponential backoff (honouring
    ``Retry-After``); anything else raises :class:`HudocError`.

    Parameters
    ----------
    session
        HTTP session to use; a new one is created when omitted.
    min_interval
        Minimum delay between two requests, in seconds.
    max_retries
        Retries per request after the first attempt.
    backoff
        Base delay of the exponential backoff, in seconds.
    timeout
        ``(connect, read)`` timeout per request, in seconds.
    results_url, text_url, pdf_url
        HUDOC search, HTML body and PDF endpoints.
    sleep, clock
        Injection points for tests.
    """

    def __init__(
        self,
        session: requests.Session | None = None,
        *,
        min_interval: float = 1.0,
        max_retries: int = 4,
        backoff: float = 2.0,
        timeout: tuple[float, float] = (10.0, 120.0),
        results_url: str = HUDOC_RESULTS_URL,
        text_url: str = HUDOC_TEXT_URL,
        pdf_url: str = HUDOC_PDF_URL,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.session = session or requests.Session()
        user_agent = str(self.session.headers.get("User-Agent", ""))
        if not user_agent or user_agent.startswith("python-requests"):
            # Identify the importer instead of the generic requests agent.
            self.session.headers["User-Agent"] = USER_AGENT
        self.min_interval = max(0.0, min_interval)
        self.max_retries = max(0, max_retries)
        self.backoff = max(0.0, backoff)
        self.timeout = timeout
        self.results_url = results_url
        self.text_url = text_url
        self.pdf_url = pdf_url
        self._sleep = sleep
        self._clock = clock
        self._last_request: float | None = None

    # -- transport -------------------------------------------------------

    def _throttle(self) -> None:
        if self._last_request is not None and self.min_interval:
            wait = self.min_interval - (self._clock() - self._last_request)
            if wait > 0:
                self._sleep(wait)
        self._last_request = self._clock()

    def _retry_delay(
        self, attempt: int, response: requests.Response | None
    ) -> float:
        if response is not None:
            retry_after = response.headers.get("Retry-After", "")
            if retry_after.strip().isdigit():
                return min(float(retry_after), _MAX_BACKOFF_S)
        return min(self.backoff * (2**attempt), _MAX_BACKOFF_S)

    def get(self, url: str, params: dict[str, str]) -> requests.Response:
        """Send a throttled ``GET`` and retry transient failures.

        Parameters
        ----------
        url
            Endpoint URL.
        params
            Query-string parameters.

        Returns
        -------
        requests.Response
            The first response whose status is not retryable.

        Raises
        ------
        HudocError
            When every attempt failed with a retryable error.
        """
        last_error = ""
        for attempt in range(self.max_retries + 1):
            self._throttle()
            response: requests.Response | None = None
            try:
                response = self.session.get(
                    url, params=params, timeout=self.timeout
                )
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_error = f"{type(exc).__name__}: {exc}"
            else:
                if response.status_code not in RETRY_STATUSES:
                    return response
                last_error = f"HTTP {response.status_code}"
            if attempt < self.max_retries:
                delay = self._retry_delay(attempt, response)
                logger.warning(
                    "HUDOC request failed (%s); retrying in %.0f s "
                    "(attempt %d of %d).",
                    last_error,
                    delay,
                    attempt + 1,
                    self.max_retries,
                )
                self._sleep(delay)
        raise HudocError(
            f"HUDOC request to {url} failed after "
            f"{self.max_retries + 1} attempts: {last_error}"
        )

    # -- search ----------------------------------------------------------

    def search_page(
        self, query: HudocQuery, *, start: int, length: int
    ) -> tuple[int, list[dict[str, Any]]]:
        """Return ``(resultcount, rows)`` for one page of results.

        Parameters
        ----------
        query
            Filters to apply.
        start
            Zero-based offset of the first row.
        length
            Page size (at most :data:`MAX_PAGE_SIZE`).

        Returns
        -------
        tuple[int, list[dict[str, Any]]]
            Total number of matches and the ``columns`` of each row.

        Raises
        ------
        HudocError
            On a non-200 answer or a payload without ``results``.
        """
        response = self.get(
            self.results_url,
            build_params(query, start=start, length=length),
        )
        if response.status_code != 200:
            raise HudocError(
                f"HUDOC search answered HTTP {response.status_code}"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise HudocError("HUDOC search returned invalid JSON") from exc
        if not isinstance(payload, dict) or not isinstance(
            payload.get("results"), list
        ):
            raise HudocError("HUDOC search returned no 'results' list")
        try:
            total = int(payload.get("resultcount") or 0)
        except (TypeError, ValueError):
            total = 0
        rows = [
            entry["columns"]
            for entry in payload["results"]
            if isinstance(entry, dict)
            and isinstance(entry.get("columns"), dict)
        ]
        return total, rows

    def count(self, query: HudocQuery) -> int:
        """Return the number of documents matching ``query``."""
        total, _rows = self.search_page(query, start=0, length=1)
        return total

    def iter_records(
        self,
        query: HudocQuery,
        *,
        page_size: int = 500,
        limit: int = 0,
    ) -> Iterator[HudocRecord]:
        """Yield every record matching ``query``, page by page.

        Rows are de-duplicated by ``itemid``; rows that cannot be parsed are
        logged and skipped.

        Parameters
        ----------
        query
            Filters to apply.
        page_size
            Rows per request (1 to :data:`MAX_PAGE_SIZE`).
        limit
            Stop after this many records (0 means no limit).

        Yields
        ------
        HudocRecord
            One record per HUDOC document.
        """
        page_size = min(max(1, page_size), MAX_PAGE_SIZE)
        seen: set[str] = set()
        yielded = 0
        start = 0
        total: int | None = None
        while total is None or start < total:
            total, rows = self.search_page(
                query, start=start, length=page_size
            )
            if not rows:
                break
            start += len(rows)
            for columns in rows:
                itemid = str(columns.get("itemid") or "")
                if itemid and itemid in seen:
                    continue
                seen.add(itemid)
                try:
                    record = HudocRecord.from_columns(columns)
                except ValueError as exc:
                    logger.warning("Skipping HUDOC row: %s", exc)
                    continue
                yield record
                yielded += 1
                if limit and yielded >= limit:
                    return
        seen.discard("")
        if total is not None and len(seen) < total:
            logger.warning(
                "HUDOC reported %d matches but paging returned %d distinct "
                "documents; some may be missing (re-run to pick them up).",
                total,
                len(seen),
            )

    # -- full text -------------------------------------------------------

    def fetch_html(self, itemid: str) -> str:
        """Return the HTML body of document ``itemid``.

        HUDOC answers 204 (no content) for documents whose text is not
        published yet, typically very recent ones, and 404 for unknown ids;
        both yield an empty string.

        Parameters
        ----------
        itemid
            HUDOC document id.

        Returns
        -------
        str
            The HTML, or ``""`` when HUDOC has no text for the document.

        Raises
        ------
        HudocError
            On any other non-200 answer.
        """
        response = self.get(self.text_url, {"library": "ECHR", "id": itemid})
        if response.status_code in (204, 404):
            return ""
        if response.status_code != 200:
            raise HudocError(
                f"HUDOC text for {itemid} answered HTTP {response.status_code}"
            )
        if not response.encoding or response.encoding.lower() == "iso-8859-1":
            # HUDOC declares UTF-8; never let requests guess Latin-1.
            response.encoding = "utf-8"
        return response.text

    def fetch_pdf(self, itemid: str) -> bytes:
        """Return the PDF rendition of document ``itemid``.

        Parameters
        ----------
        itemid
            HUDOC document id.

        Returns
        -------
        bytes
            The PDF, or ``b""`` when HUDOC has none (204, 404, or an answer
            that is not a PDF).

        Raises
        ------
        HudocError
            On any other non-200 answer.
        """
        response = self.get(
            self.pdf_url,
            {"library": "ECHR", "id": itemid, "filename": f"{itemid}.pdf"},
        )
        if response.status_code in (204, 404):
            return b""
        if response.status_code != 200:
            raise HudocError(
                f"HUDOC PDF for {itemid} answered HTTP {response.status_code}"
            )
        content = response.content or b""
        return content if content.startswith(b"%PDF") else b""

    def fetch_text(self, itemid: str) -> DocumentText:
        """Return the plain text of document ``itemid``.

        The HTML body is converted first. Scanned documents have only page
        images in their HTML; their text then comes from the OCR layer of
        the PDF rendition (one more request).

        Parameters
        ----------
        itemid
            HUDOC document id.

        Returns
        -------
        DocumentText
            The text (empty when HUDOC has none) and whether it is OCR text.

        Raises
        ------
        HudocError
            When HUDOC fails to answer.
        ValueError
            When the PDF rendition cannot be read.
        """
        text = html_to_text(self.fetch_html(itemid))
        if text:
            return DocumentText(text, ocr=False)
        text = pdf_to_text(self.fetch_pdf(itemid))
        return DocumentText(text, ocr=bool(text))
