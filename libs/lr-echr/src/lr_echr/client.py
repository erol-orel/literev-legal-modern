"""Polite HTTP client for the HUDOC search and full-text endpoints."""

from __future__ import annotations

import datetime
import email.utils
import logging
import time

from dataclasses import dataclass
from typing import Any, Callable, Iterator, Sequence

import requests

from lr_echr.query import (
    DEFAULT_SORT,
    HUDOC_PDF_URL,
    HUDOC_RESULTS_URL,
    HUDOC_TEXT_URL,
    SELECT_COLUMNS,
    HudocQuery,
    build_itemid_query,
    build_params,
)
from lr_echr.records import HudocRecord
from lr_echr.text import html_to_text, pdf_to_text

logger = logging.getLogger(__name__)

USER_AGENT = "lr-echr (HUDOC importer; +https://hudoc.echr.coe.int)"
# Statuses worth retrying: rate limiting, server and Cloudflare edge errors.
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504, 520, 521, 522, 524})
# Statuses with which HUDOC (or Cloudflare in front of it) refuses service;
# retrying at once does not help.
BLOCKED_STATUSES = frozenset({403})
MAX_PAGE_SIZE = 1000
_MAX_BACKOFF_S = 120.0
_IDS_PER_QUERY = 50


class HudocError(RuntimeError):
    """HUDOC could not be reached or answered with an unusable response."""


class HudocUnavailable(HudocError):
    """HUDOC keeps refusing requests: stop rather than try every document."""


def _retry_after_seconds(value: str) -> float | None:
    """Parse a ``Retry-After`` header (seconds or HTTP date)."""
    value = value.strip()
    if not value:
        return None
    if value.isdigit():
        return float(value)
    try:
        when = email.utils.parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=datetime.timezone.utc)
    now = datetime.datetime.now(datetime.timezone.utc)
    return max(0.0, (when - now).total_seconds())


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
    unreadable_scan
        Whether HUDOC has the document only as a scan without a usable text
        layer (page images, or glyphs without a Unicode map): it will not
        have text unless someone runs OCR on it.
    """

    text: str
    ocr: bool = False
    unreadable_scan: bool = False


class HudocClient:
    """Read HUDOC metadata and document text without hammering the service.

    Requests are spaced by at least ``min_interval`` seconds. Connection
    errors, timeouts and the statuses in :data:`RETRY_STATUSES` are retried up
    to ``max_retries`` times with exponential backoff, honouring
    ``Retry-After`` up to ``max_retry_after`` seconds. When HUDOC keeps
    refusing (``max_consecutive_failures`` requests in a row end in a
    retryable error or a :data:`BLOCKED_STATUSES` answer), or asks to wait
    longer than ``max_retry_after``, :class:`HudocUnavailable` is raised so
    the caller stops instead of trying every remaining document; from then
    on the client sends no request at all (every call raises it again).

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
    max_consecutive_failures
        Failed requests in a row after which HUDOC counts as unavailable.
    max_retry_after
        Longest ``Retry-After`` wait honoured, in seconds.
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
        max_consecutive_failures: int = 5,
        max_retry_after: float = 600.0,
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
        self.max_consecutive_failures = max(1, max_consecutive_failures)
        self.max_retry_after = max(0.0, max_retry_after)
        self.consecutive_failures = 0
        # Why HUDOC counts as unavailable; set once, never cleared.
        self.unavailable = ""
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

    def _give_up(self, reason: str) -> HudocUnavailable:
        """Open the circuit: this and every later request fails at once."""
        self.unavailable = reason
        return HudocUnavailable(reason)

    def _retry_delay(
        self, attempt: int, response: requests.Response | None
    ) -> float:
        if response is not None:
            retry_after = _retry_after_seconds(
                response.headers.get("Retry-After", "")
            )
            if retry_after is not None:
                if retry_after > self.max_retry_after:
                    raise self._give_up(
                        f"HUDOC asks to wait {retry_after:.0f} s before the "
                        "next request (HTTP "
                        f"{response.status_code}); stopping. Try again "
                        "later."
                    )
                return retry_after
        return min(self.backoff * (2**attempt), _MAX_BACKOFF_S)

    def _record_failure(self, reason: str) -> None:
        self.consecutive_failures += 1
        if self.consecutive_failures >= self.max_consecutive_failures:
            raise self._give_up(
                f"HUDOC refused {self.consecutive_failures} requests in a "
                f"row (last: {reason}); stopping. Try again later or with a "
                "larger --min-interval."
            )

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
            The first response whose status is not retryable (a
            :data:`BLOCKED_STATUSES` answer included).

        Raises
        ------
        HudocError
            When every attempt failed with a retryable error.
        HudocUnavailable
            When HUDOC keeps refusing requests or asks to wait too long, and
            for every request after that (no request is sent).
        """
        if self.unavailable:
            raise HudocUnavailable(self.unavailable)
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
                if response.status_code in BLOCKED_STATUSES:
                    self._record_failure(f"HTTP {response.status_code}")
                    return response
                if response.status_code not in RETRY_STATUSES:
                    self.consecutive_failures = 0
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
        self._record_failure(last_error)
        raise HudocError(
            f"HUDOC request to {url} failed after "
            f"{self.max_retries + 1} attempts: {last_error}"
        )

    # -- search ----------------------------------------------------------

    def search_page(
        self,
        query: HudocQuery,
        *,
        start: int,
        length: int,
        select: Sequence[str] = SELECT_COLUMNS,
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
        select
            Columns to return.

        Returns
        -------
        tuple[int, list[dict[str, Any]]]
            Total number of matches and the ``columns`` of each row.

        Raises
        ------
        HudocError
            On a non-200 answer or a payload without ``results``.
        """
        return self._results(
            build_params(query, start=start, length=length, select=select)
        )

    def _results(
        self, params: dict[str, str]
    ) -> tuple[int, list[dict[str, Any]]]:
        response = self.get(self.results_url, params)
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

    def list_itemids(self, query: HudocQuery) -> set[str]:
        """Return the ids of every document matching ``query``.

        Cheap (one request per 1,000 documents): used after an import to
        check that paging returned every document HUDOC holds.

        Parameters
        ----------
        query
            Filters to apply.

        Returns
        -------
        set[str]
            HUDOC ``itemid`` values.
        """
        itemids: set[str] = set()
        start = 0
        total: int | None = None
        while total is None or start < total:
            total, rows = self.search_page(
                query, start=start, length=MAX_PAGE_SIZE, select=("itemid",)
            )
            if not rows:
                break
            start += len(rows)
            itemids.update(
                str(row["itemid"]) for row in rows if row.get("itemid")
            )
        return itemids

    def iter_records_by_ids(
        self, itemids: Sequence[str]
    ) -> Iterator[HudocRecord]:
        """Yield the records of the given documents.

        Parameters
        ----------
        itemids
            HUDOC document ids.

        Yields
        ------
        HudocRecord
            One record per id HUDOC still has (unparseable rows are logged
            and skipped).
        """
        ids = sorted(set(itemids))
        for index in range(0, len(ids), _IDS_PER_QUERY):
            chunk = ids[index : index + _IDS_PER_QUERY]
            query = build_itemid_query(chunk)
            start = 0
            total = len(chunk)
            while start < total:
                total, rows = self._results(
                    {
                        "query": query,
                        "select": ",".join(SELECT_COLUMNS),
                        "sort": DEFAULT_SORT,
                        "start": str(start),
                        "length": str(len(chunk)),
                    }
                )
                if not rows:
                    break
                start += len(rows)
                for columns in rows:
                    try:
                        yield HudocRecord.from_columns(columns)
                    except ValueError as exc:
                        logger.warning("Skipping HUDOC row: %s", exc)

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
        # The largest count HUDOC reported: a document withdrawn during the
        # run lowers the count and shifts the pages.
        reported = 0
        while total is None or start < total:
            total, rows = self.search_page(
                query, start=start, length=page_size
            )
            reported = max(reported, total)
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
        if len(seen) < reported:
            logger.warning(
                "HUDOC reported %d matches but paging returned %d distinct "
                "documents; some may be missing (compare with "
                "list_itemids()).",
                reported,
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
        html = self.fetch_html(itemid)
        text = html_to_text(html)
        if text:
            return DocumentText(text, ocr=False)
        pdf = self.fetch_pdf(itemid)
        text = pdf_to_text(pdf)
        if text:
            return DocumentText(text, ocr=True)
        return DocumentText("", unreadable_scan=bool(pdf or html.strip()))
