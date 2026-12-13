"""A deliberately polite HTTP client for one retailer.

It makes one request at a time, waits between requests, obeys ``robots.txt`` and
stops for good at the first sign that the retailer does not want it there. It
never retries a refusal, changes identity or tries to get around a block.
"""

from __future__ import annotations

import re
import time
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from enum import Enum
from statistics import median
from types import TracebackType
from typing import Self
from urllib.parse import urljoin, urlsplit

import httpx

from glasses_finder import __version__
from glasses_finder.crawl.robots import ROBOTS_TOKEN, RobotsPolicy

MAX_DELAY_SECONDS = 10.0
MAX_ATTEMPTS = 4
MAX_RETRY_WAIT_SECONDS = 120.0
MAX_REDIRECTS = 5
MAX_CONSECUTIVE_FAILURES = 5

_TIMEOUT = httpx.Timeout(30.0, connect=15.0)
_REDIRECTS = {301, 302, 303, 307, 308}
_REFUSALS = {401, 403, 405, 406, 429, 451}
_CHALLENGE_TITLE = re.compile(
    rb"<title[^>]*>\s*(?:just a moment|attention required|access denied|"
    rb"pardon our interruption|robot or human|are you a robot)",
    re.IGNORECASE,
)


class CrawlStoppedError(Exception):
    """This retailer must not be contacted again during this run."""


class BlockedError(CrawlStoppedError):
    """The retailer refused a request or showed a bot challenge."""

    def __init__(self, reason: str, status: int | None = None) -> None:
        super().__init__(reason)
        self.status = status


class RobotsUnavailableError(CrawlStoppedError):
    """The rules could not be read, so nothing may be assumed to be allowed."""


class TooManyFailuresError(CrawlStoppedError):
    """Several requests in a row failed."""


class RobotsDisallowedError(Exception):
    """``robots.txt`` does not allow this URL. Other URLs may still be fetched."""


class FetchStatus(Enum):
    OK = "ok"
    NOT_MODIFIED = "not_modified"
    GONE = "gone"
    FAILED = "failed"


@dataclass(frozen=True, slots=True)
class FetchResult:
    """What came back for one URL. ``url`` is the final address after redirects."""

    url: str
    status: FetchStatus
    status_code: int | None = None
    content: bytes = b""
    encoding: str = "utf-8"
    etag: str | None = None
    last_modified: str | None = None
    reason: str | None = None

    @property
    def text(self) -> str:
        return self.content.decode(self.encoding, errors="replace")


class Throttle:
    """Keep a gap between requests, widening it when the site appears to struggle."""

    _MIN_SAMPLES = 5
    _SLOW_FLOOR_SECONDS = 1.0

    def __init__(
        self,
        base_delay: float,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._base = base_delay
        self._sleep = sleep
        self._clock = clock
        self._last_finished: float | None = None
        self._healthy: deque[float] = deque(maxlen=20)
        self.delay = base_delay

    def raise_base(self, delay: float) -> None:
        self._base = max(self._base, delay)
        self.delay = max(self.delay, self._base)

    def wait(self) -> None:
        if self._last_finished is None:
            return
        remaining = self._last_finished + self.delay - self._clock()
        if remaining > 0:
            self._sleep(remaining)

    def record(self, seconds: float, *, healthy: bool) -> None:
        """Note how a request went, and adjust the gap before the next one."""
        self._last_finished = self._clock()
        slow = (
            len(self._healthy) >= self._MIN_SAMPLES
            and seconds > self._SLOW_FLOOR_SECONDS
            and seconds > 2 * median(self._healthy)
        )
        if slow or not healthy:
            self.delay = max(self._base, min(self.delay * 2, MAX_DELAY_SECONDS))
            return
        self._healthy.append(seconds)
        self.delay = max(self._base, self.delay * 0.8)


def user_agent(contact_url: str | None = None) -> str:
    contact = f" (+{contact_url})" if contact_url else ""
    return f"{ROBOTS_TOKEN}/{__version__}{contact}"


def _retry_after(response: httpx.Response) -> float | None:
    value = response.headers.get("retry-after", "").strip()
    if value.isascii() and value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
    except ValueError:
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(0.0, (when - datetime.now(UTC)).total_seconds())


def _refusal(response: httpx.Response) -> str | None:
    """Explain why a response means "go away", or return ``None`` if it does not."""
    code = response.status_code
    if response.headers.get("cf-mitigated", "").casefold() == "challenge":
        return f"bot challenge (HTTP {code})"
    if code in _REFUSALS:
        return f"HTTP {code}"
    # Some bot protection answers with made-up success codes such as 247.
    if 200 < code < 300:
        return f"unexpected HTTP {code}"
    if _CHALLENGE_TITLE.search(response.content[:20_000]):
        return f"bot challenge (HTTP {code})"
    return None


class PoliteClient:
    """Fetch pages from a single retailer host. Use as a context manager."""

    def __init__(
        self,
        host: str,
        *,
        min_delay: float = 1.0,
        contact_url: str | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._host = host
        self._sleep = sleep
        self._clock = clock
        self._throttle = Throttle(min_delay, sleep=sleep, clock=clock)
        self._robots: RobotsPolicy | None = None
        self._stopped: CrawlStoppedError | None = None
        self._failures = 0
        self.request_count = 0
        self._http = httpx.Client(
            http2=True,
            timeout=_TIMEOUT,
            headers={
                "User-Agent": user_agent(contact_url),
                "Accept-Language": "en-GB,en;q=0.8",
            },
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self._http.close()

    @property
    def delay(self) -> float:
        """The current gap between requests, in seconds."""
        return self._throttle.delay

    def load_robots(self) -> RobotsPolicy:
        """Read ``robots.txt`` once. Nothing else is fetched until this succeeds."""
        if self._robots is not None:
            return self._robots
        self._check_not_stopped()
        result = self._request(f"https://{self._host}/robots.txt", {}, None, check_robots=False)
        if result.status is FetchStatus.GONE:
            policy = RobotsPolicy.allow_all()
        elif result.status is FetchStatus.OK and not _looks_like_html(result.content):
            policy = RobotsPolicy(result.content.decode("utf-8-sig", errors="replace"))
        else:
            reason = result.reason or "robots.txt is a web page, not rules"
            raise self._stop(RobotsUnavailableError(reason))
        self._throttle.raise_base(policy.crawl_delay)
        self._robots = policy
        return policy

    def post(self, url: str, form: Mapping[str, str]) -> FetchResult:
        """Send a form that only reads data, such as a shop's "load more" button."""
        return self._fetch(url, {}, form)

    def get(
        self, url: str, *, etag: str | None = None, last_modified: str | None = None
    ) -> FetchResult:
        """Fetch one page.

        Passing the validators from an earlier fetch lets the retailer answer
        "not modified" without sending the page again.
        """
        headers = {}
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified
        return self._fetch(url, headers, None)

    def _fetch(
        self, url: str, headers: dict[str, str], form: Mapping[str, str] | None
    ) -> FetchResult:
        self.load_robots()
        self._check_not_stopped()
        result = self._request(url, headers, form, check_robots=True)
        if result.status is not FetchStatus.FAILED:
            self._failures = 0
            return result
        self._failures += 1
        if self._failures >= MAX_CONSECUTIVE_FAILURES:
            raise self._stop(
                TooManyFailuresError(f"{self._failures} failures in a row, last: {result.reason}")
            )
        return result

    def _check_not_stopped(self) -> None:
        if self._stopped is not None:
            raise self._stopped

    def _stop(self, error: CrawlStoppedError) -> CrawlStoppedError:
        self._stopped = error
        return error

    def _check_allowed(self, url: str) -> None:
        parts = urlsplit(url)
        if parts.scheme != "https" or parts.netloc != self._host:
            raise RobotsDisallowedError(f"{url} is outside https://{self._host}")
        if self._robots is None or not self._robots.can_fetch(url):
            raise RobotsDisallowedError(f"robots.txt disallows {url}")

    def _request(
        self,
        url: str,
        headers: dict[str, str],
        form: Mapping[str, str] | None,
        *,
        check_robots: bool,
    ) -> FetchResult:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            if check_robots:
                self._check_allowed(current)
            response = self._send_with_retries(current, headers, form)
            if isinstance(response, str):
                return FetchResult(current, FetchStatus.FAILED, reason=response)
            location = response.headers.get("location")
            if response.status_code not in _REDIRECTS or not location:
                return self._to_result(current, response)
            if form is not None:
                return FetchResult(
                    current,
                    FetchStatus.FAILED,
                    response.status_code,
                    reason="form was redirected",
                )
            current = urljoin(current, location)
            parts = urlsplit(current)
            if parts.scheme != "https" or parts.netloc != self._host:
                return FetchResult(
                    current,
                    FetchStatus.FAILED,
                    response.status_code,
                    reason="redirected to another site",
                )
        return FetchResult(current, FetchStatus.FAILED, reason="too many redirects")

    def _send_with_retries(
        self, url: str, headers: dict[str, str], form: Mapping[str, str] | None
    ) -> httpx.Response | str:
        """Return a response, or the reason every attempt failed."""
        reason = ""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            self._throttle.wait()
            self.request_count += 1
            started = self._clock()
            wait: float | None = None
            try:
                if form is None:
                    response = self._http.get(url, headers=headers)
                else:
                    response = self._http.post(url, headers=headers, data=dict(form))
            except httpx.TransportError as error:
                self._throttle.record(self._clock() - started, healthy=False)
                reason = type(error).__name__
            else:
                healthy = response.status_code < 500
                self._throttle.record(self._clock() - started, healthy=healthy)
                refusal = _refusal(response)
                if refusal is not None:
                    raise self._stop(BlockedError(refusal, response.status_code))
                if healthy:
                    return response
                reason = f"HTTP {response.status_code}"
                wait = _retry_after(response)
                if wait is not None and wait > MAX_RETRY_WAIT_SECONDS:
                    return f"{reason}, asked to wait {wait:.0f}s"
            if attempt < MAX_ATTEMPTS:
                self._sleep(max(wait or 0.0, 2.0**attempt))
        return reason

    @staticmethod
    def _to_result(url: str, response: httpx.Response) -> FetchResult:
        code = response.status_code
        if code == 200:
            return FetchResult(
                url,
                FetchStatus.OK,
                code,
                response.content,
                response.encoding or "utf-8",
                response.headers.get("etag"),
                response.headers.get("last-modified"),
            )
        if code == 304:
            return FetchResult(url, FetchStatus.NOT_MODIFIED, code)
        if code in (404, 410):
            return FetchResult(url, FetchStatus.GONE, code)
        return FetchResult(url, FetchStatus.FAILED, code, reason=f"HTTP {code}")


def _looks_like_html(content: bytes) -> bool:
    start = content[:500].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return start.startswith((b"<!doctype", b"<html", b"<head", b"<!--"))
