"""Decide which pages to fetch today.

Everything here is pure: state goes in, new state comes out, and the current time
is always passed in. That keeps the rules testable without waiting for real days.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from pydantic import AwareDatetime, BaseModel, ConfigDict, NonNegativeInt

MISSING_RUNS_LIMIT = 3
SHRINK_LIMIT = 0.2
RETRY_DAYS = (1, 2, 4)
NON_PRODUCT_RECHECK_DAYS = 30
UNCHANGED_RECHECK_DAYS = 14
EXPIRY_PERIODS = 3
# Scheduled jobs start at slightly different times each day. Without this slack, a
# page due "in one day" would be a few minutes early and wait until the day after.
DUE_SLACK = timedelta(hours=6)


class PageKind(StrEnum):
    UNKNOWN = "unknown"
    PRODUCT = "product"
    NOT_PRODUCT = "not_product"
    GONE = "gone"


class Outcome(StrEnum):
    """The result of one attempt to fetch and read a page."""

    PRODUCT = "product"
    NOT_PRODUCT = "not_product"
    NOT_MODIFIED = "not_modified"
    GONE = "gone"
    FAILED = "failed"


class UrlState(BaseModel):
    """What is remembered about one URL between runs."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    url: str
    kind: PageKind = PageKind.UNKNOWN
    active: bool = True
    first_seen: AwareDatetime
    last_seen: AwareDatetime
    missing_runs: NonNegativeInt = 0
    # Only stored for retailers whose sitemap dates have proved trustworthy.
    sitemap_lastmod: AwareDatetime | None = None
    fetched_lastmod: AwareDatetime | None = None
    last_attempt: AwareDatetime | None = None
    last_verified: AwareDatetime | None = None
    next_fetch_at: AwareDatetime
    failures: NonNegativeInt = 0
    last_error: str | None = None
    etag: str | None = None
    last_modified: str | None = None

    @property
    def has_changed(self) -> bool:
        """Whether the sitemap shows a newer date than the version last read."""
        if self.sitemap_lastmod is None:
            return False
        return self.fetched_lastmod is None or self.sitemap_lastmod > self.fetched_lastmod


@dataclass(frozen=True, slots=True)
class DiscoveryResult:
    state: dict[str, UrlState]
    new_urls: tuple[str, ...]
    deactivated_urls: tuple[str, ...]
    shrunk: bool


def merge_discovery(
    state: Mapping[str, UrlState],
    found: Mapping[str, datetime | None],
    now: datetime,
    *,
    trust_lastmod: bool = False,
    accept_shrink: bool = False,
) -> DiscoveryResult:
    """Combine a complete sitemap read with what was already known.

    If the list is over 20% shorter than last time, nothing is counted as missing
    and the result is flagged, because a broken sitemap is likelier than a mass
    withdrawal. ``accept_shrink`` confirms that a drop is genuine.
    """
    listed_before = sum(1 for item in state.values() if item.active and item.missing_runs == 0)
    still_listed = sum(
        1 for item in state.values() if item.active and item.missing_runs == 0 and item.url in found
    )
    shrunk = still_listed < listed_before * (1 - SHRINK_LIMIT)
    count_missing = accept_shrink or not shrunk

    merged: dict[str, UrlState] = {}
    new_urls: list[str] = []
    deactivated: list[str] = []
    for url, known in state.items():
        if url in found:
            changes: dict[str, object] = {"last_seen": now, "missing_runs": 0, "active": True}
            if trust_lastmod:
                changes["sitemap_lastmod"] = found[url]
            if not known.active:
                changes["next_fetch_at"] = now
            merged[url] = known.model_copy(update=changes)
        elif known.active and count_missing:
            missing = known.missing_runs + 1
            active = missing < MISSING_RUNS_LIMIT
            if not active:
                deactivated.append(url)
            merged[url] = known.model_copy(update={"missing_runs": missing, "active": active})
        else:
            merged[url] = known
    for url, lastmod in found.items():
        if url in state:
            continue
        new_urls.append(url)
        merged[url] = UrlState(
            url=url,
            first_seen=now,
            last_seen=now,
            sitemap_lastmod=lastmod if trust_lastmod else None,
            next_fetch_at=now,
        )
    return DiscoveryResult(merged, tuple(new_urls), tuple(deactivated), shrunk)


def daily_budget(active_urls: int, refresh_days: int) -> int:
    """Pages per day needed to revisit everything once per refresh period."""
    return math.ceil(active_urls / refresh_days)


def _priority(item: UrlState, now: datetime) -> int | None:
    due = item.next_fetch_at <= now + DUE_SLACK
    if not item.active:
        return None
    if item.last_attempt is None:
        return 0
    if item.failures:
        return 2 if due else None
    if item.has_changed:
        return 1
    return 3 if due else None


def select_urls(state: Iterable[UrlState], now: datetime, budget: int) -> list[str]:
    """Choose today's pages: new, then changed, then retries, then due refreshes."""
    queue: list[tuple[int, datetime, str]] = []
    for item in state:
        priority = _priority(item, now)
        if priority is not None:
            queue.append((priority, item.next_fetch_at, item.url))
    queue.sort()
    return [url for _, _, url in queue[: max(0, budget)]]


def _refresh_days(item: UrlState, refresh_days: int) -> int:
    """With a trusted sitemap date, unchanged pages only need an occasional check."""
    if item.sitemap_lastmod is None:
        return refresh_days
    return max(refresh_days, UNCHANGED_RECHECK_DAYS)


def record_outcome(
    item: UrlState,
    outcome: Outcome,
    now: datetime,
    refresh_days: int,
    *,
    etag: str | None = None,
    last_modified: str | None = None,
    error: str | None = None,
) -> UrlState:
    """Update a URL after an attempt, including when to look at it next."""
    if outcome is Outcome.FAILED:
        failures = item.failures + 1
        wait = RETRY_DAYS[min(failures, len(RETRY_DAYS)) - 1]
        return item.model_copy(
            update={
                "last_attempt": now,
                "next_fetch_at": now + timedelta(days=wait),
                "failures": failures,
                "last_error": error,
                # Forgotten so the retry downloads the page in full. Otherwise a
                # "not modified" reply would hide a page that was never read.
                "etag": None,
                "last_modified": None,
            }
        )

    changes: dict[str, object] = {
        "last_attempt": now,
        "fetched_lastmod": item.sitemap_lastmod,
        "failures": 0,
        "last_error": None,
    }
    if outcome is Outcome.NOT_MODIFIED:
        kind = item.kind
    else:
        kind = PageKind(outcome.value)
        changes |= {"kind": kind, "etag": etag, "last_modified": last_modified}
    if kind is PageKind.PRODUCT:
        changes["last_verified"] = now
        wait = _refresh_days(item, refresh_days)
    else:
        wait = NON_PRODUCT_RECHECK_DAYS
    changes["next_fetch_at"] = now + timedelta(days=wait)
    return item.model_copy(update=changes)


def is_fresh(
    last_verified: datetime, now: datetime, refresh_days: int, *, trust_lastmod: bool
) -> bool:
    """Whether a frame was checked recently enough to show."""
    days = max(refresh_days, UNCHANGED_RECHECK_DAYS) if trust_lastmod else refresh_days
    return now - last_verified <= timedelta(days=EXPIRY_PERIODS * days)


def is_publishable(item: UrlState, now: datetime, refresh_days: int) -> bool:
    """Whether a product is still listed and was checked recently enough to show."""
    if not item.active or item.kind is not PageKind.PRODUCT or item.last_verified is None:
        return False
    trusted = item.sitemap_lastmod is not None
    return is_fresh(item.last_verified, now, refresh_days, trust_lastmod=trusted)
