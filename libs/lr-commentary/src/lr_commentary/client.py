"""Polite HTTP client for the onlinekommentar.ch JSON API.

``GET /api/commentaries?language=<de|fr|it|en>`` lists every commentary in
the version of that language, 50 per page (``links.next`` until ``null``,
``meta.total`` items); ``GET /api/commentaries/<id>`` adds the suggested
citations, the commented provision (``legal_text``) and the commentary
(``content``, HTML). Each commentary exists in the four languages, as four
items with their own id: the language it was written in and three machine
translations made by the platform. The API does not say which is the
original; the commentary page does (``original_language`` in the data the
page embeds), read by :meth:`OnlineKommentarClient.fetch_original_language`.
"""

from __future__ import annotations

import datetime
import email.utils
import logging
import re
import time

from collections.abc import Callable, Iterator
from typing import Any

import requests

logger = logging.getLogger(__name__)

BASE_URL = "https://onlinekommentar.ch"
LIST_PATH = "/api/commentaries"
#: Languages the platform publishes every commentary in.
LANGUAGES: tuple[str, ...] = ("de", "fr", "it", "en")
#: Generic agent naming the application, no personal data.
USER_AGENT = "literev-legal commentary importer (lr-commentary)"
#: The API allows 60 requests a minute (``x-ratelimit-limit``): one request
#: every 1.5 s stays well below it.
MIN_INTERVAL_S = 1.5
RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
_MAX_BACKOFF_S = 120.0
_ORIGINAL_LANGUAGE_RE = re.compile(r"original_language:\s*'([a-z]{2})'")


class OnlineKommentarError(RuntimeError):
    """onlinekommentar.ch could not be reached or answered unusably."""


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


class OnlineKommentarClient:
    """Read the commentaries one request at a time, spaced and retried.

    Requests are sequential and spaced by at least ``min_interval``
    seconds. Connection errors, timeouts and the statuses in
    :data:`RETRY_STATUSES` are retried up to ``max_retries`` times with
    exponential backoff, honouring ``Retry-After`` up to
    ``max_retry_after`` seconds.

    Parameters
    ----------
    session
        HTTP session to use; a new one is created when omitted.
    base_url
        Site root, without a trailing slash.
    min_interval
        Minimum delay between two requests, in seconds.
    max_retries
        Retries per request after the first attempt.
    backoff
        Base delay of the exponential backoff, in seconds.
    timeout
        ``(connect, read)`` timeout per request, in seconds.
    max_retry_after
        Longest ``Retry-After`` wait honoured, in seconds.
    user_agent
        ``User-Agent`` sent when the session has none of its own.
    sleep, clock
        Injection points for tests.
    """

    def __init__(
        self,
        session: requests.Session | None = None,
        *,
        base_url: str = BASE_URL,
        min_interval: float = MIN_INTERVAL_S,
        max_retries: int = 4,
        backoff: float = 2.0,
        timeout: tuple[float, float] = (10.0, 60.0),
        max_retry_after: float = 600.0,
        user_agent: str = USER_AGENT,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.session = session or requests.Session()
        current = str(self.session.headers.get("User-Agent", ""))
        if not current or current.startswith("python-requests"):
            self.session.headers["User-Agent"] = user_agent
        self.base_url = base_url.rstrip("/")
        self.min_interval = max(0.0, min_interval)
        self.max_retries = max(0, max_retries)
        self.backoff = max(0.0, backoff)
        self.timeout = timeout
        self.max_retry_after = max(0.0, max_retry_after)
        self.requests = 0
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
            retry_after = _retry_after_seconds(
                response.headers.get("Retry-After", "")
            )
            if retry_after is not None:
                if retry_after > self.max_retry_after:
                    raise OnlineKommentarError(
                        f"onlinekommentar.ch asks to wait {retry_after:.0f} s "
                        f"(HTTP {response.status_code}); try again later."
                    )
                return retry_after
        return min(self.backoff * (2**attempt), _MAX_BACKOFF_S)

    def get(
        self,
        url: str,
        params: dict[str, str] | None = None,
        *,
        accept: str = "application/json",
    ) -> requests.Response:
        """Send a throttled ``GET`` and retry transient failures.

        Parameters
        ----------
        url
            Absolute URL, or a path under :attr:`base_url`.
        params
            Query-string parameters.
        accept
            ``Accept`` header.

        Returns
        -------
        requests.Response
            The first response whose status is not retryable.

        Raises
        ------
        OnlineKommentarError
            When every attempt failed, or the site asks to wait too long.
        """
        if url.startswith("/"):
            url = self.base_url + url
        last_error = ""
        for attempt in range(self.max_retries + 1):
            self._throttle()
            self.requests += 1
            response: requests.Response | None = None
            try:
                response = self.session.get(
                    url,
                    params=params,
                    timeout=self.timeout,
                    headers={"Accept": accept},
                )
            except (requests.ConnectionError, requests.Timeout) as exc:
                last_error = type(exc).__name__
            else:
                if response.status_code not in RETRY_STATUSES:
                    return response
                last_error = f"HTTP {response.status_code}"
            if attempt < self.max_retries:
                delay = self._retry_delay(attempt, response)
                logger.warning(
                    "onlinekommentar.ch request failed (%s); retrying in "
                    "%.0f s (attempt %d of %d).",
                    last_error,
                    delay,
                    attempt + 1,
                    self.max_retries,
                )
                self._sleep(delay)
        raise OnlineKommentarError(
            f"Request to {url} failed after {self.max_retries + 1} "
            f"attempts: {last_error}"
        )

    def _json(self, url: str, params: dict[str, str] | None = None) -> Any:
        response = self.get(url, params)
        if response.status_code != 200:
            raise OnlineKommentarError(
                f"{url} answered HTTP {response.status_code}"
            )
        try:
            return response.json()
        except ValueError as exc:
            raise OnlineKommentarError(f"{url} returned invalid JSON") from exc

    # -- API ---------------------------------------------------------------

    def iter_listing(self, language: str) -> Iterator[dict[str, Any]]:
        """Every commentary of the list in ``language``, page by page.

        Parameters
        ----------
        language
            One of :data:`LANGUAGES`.

        Yields
        ------
        dict[str, Any]
            The list items (``id``, ``title``, ``date``, ``language``,
            ``authors``, ``editors``, ``legislative_act``, ``link``,
            ``html_link``, ``pdf_link``).

        Raises
        ------
        OnlineKommentarError
            On a failed page, or a page without a ``data`` list.
        """
        if language not in LANGUAGES:
            raise ValueError(f"unknown language {language!r}")
        url: str | None = LIST_PATH
        params: dict[str, str] | None = {"language": language}
        ids: set[str] = set()
        pages: set[str] = set()
        while url:
            payload = self._json(url, params)
            data = payload.get("data") if isinstance(payload, dict) else None
            if not isinstance(data, list):
                raise OnlineKommentarError(f"{url} returned no 'data' list")
            for item in data:
                if isinstance(item, dict) and str(item.get("id")) not in ids:
                    ids.add(str(item.get("id")))
                    yield item
            links = payload.get("links") or {}
            following = links.get("next") if isinstance(links, dict) else None
            # The next link carries every parameter; a link already
            # followed would loop.
            url = str(following) if following else None
            params = None
            if url in pages:
                break
            if url:
                pages.add(url)

    def fetch_detail(self, item: dict[str, Any]) -> dict[str, Any]:
        """The full commentary of a list item (its ``link``).

        Raises
        ------
        OnlineKommentarError
            On a failed request or a payload without ``data``.
        """
        url = str(item.get("link") or f"{LIST_PATH}/{item.get('id')}")
        payload = self._json(url)
        data = payload.get("data") if isinstance(payload, dict) else None
        if not isinstance(data, dict) or not data.get("content"):
            raise OnlineKommentarError(f"{url} returned no commentary")
        return data

    def fetch_original_language(self, html_link: str) -> str | None:
        """The language a commentary was written in, from its page.

        The page embeds the commentary's data for its viewer, including
        ``original_language: 'de'``; the API leaves it out.

        Returns
        -------
        str | None
            ``de``, ``fr``, ``it`` or ``en``; ``None`` when the page is
            missing or does not say.

        Raises
        ------
        OnlineKommentarError
            When every attempt failed.
        """
        response = self.get(html_link, accept="text/html")
        if response.status_code != 200:
            return None
        match = _ORIGINAL_LANGUAGE_RE.search(response.text)
        return match.group(1) if match else None
