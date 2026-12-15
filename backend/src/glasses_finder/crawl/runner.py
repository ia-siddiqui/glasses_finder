"""Run one retailer from product discovery to saved frames.

The order matters. Nothing is changed until the product list has been read in
full, one bad page never affects another, and progress is saved as it goes, so a
run that is stopped keeps what it had already learned.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError

from glasses_finder.config import RetailerConfig
from glasses_finder.crawl.http import (
    BlockedError,
    CrawlStoppedError,
    FetchStatus,
    PoliteClient,
    RobotsDisallowedError,
)
from glasses_finder.crawl.scheduler import (
    Outcome,
    PageKind,
    UrlState,
    daily_budget,
    merge_discovery,
    record_outcome,
    select_urls,
)
from glasses_finder.crawl.sitemap import SitemapError
from glasses_finder.enums import Audience, Gender, Retailer
from glasses_finder.models import ARM_MAX_MM, ARM_MIN_MM, FrameRecord
from glasses_finder.retailers.base import Adapter, Discovery, DiscoveryError
from glasses_finder.retailers.results import NotProduct, PageResult, Parsed, ParseFailure
from glasses_finder.storage.state import RetailerStore

SAVE_EVERY = 50
# How many times in a row a known product must stop looking like one before it is
# believed. A site redesign could otherwise wipe out every frame in one run.
NOT_PRODUCT_CONFIRMATIONS = 3


class RunReport(BaseModel):
    """Counts from one run. Contains no product data, so it is safe to log."""

    model_config = ConfigDict(extra="forbid")

    retailer: Retailer
    started_at: AwareDatetime
    finished_at: AwareDatetime | None = None
    # Why the run ended early, or None if it finished.
    stopped: str | None = None
    blocked: bool = False
    shrunk: bool = False
    listed_urls: int = 0
    new_urls: int = 0
    deactivated_urls: int = 0
    selected: int = 0
    requests: int = 0
    outcomes: dict[Outcome, int] = {}
    failures: dict[str, int] = {}
    unreadable_lines: int = 0
    frames: int = 0
    frames_without_gender: int = 0


@dataclass(slots=True)
class _Run:
    """Everything that changes while a retailer is being scraped."""

    state: dict[str, UrlState]
    frames: dict[str, FrameRecord]  # by URL
    outcomes: Counter[Outcome] = field(default_factory=Counter)
    failures: Counter[str] = field(default_factory=Counter)


def build_record(
    parsed: Parsed, retailer: Retailer, url: str, first_seen: datetime, now: datetime
) -> FrameRecord | ParseFailure:
    """Check a parsed frame against the data model and add its dates."""
    arm = parsed.arm
    if arm is not None and not ARM_MIN_MM <= arm <= ARM_MAX_MM:
        # Searches do not use arm length, so a bad one should not lose the frame.
        arm = None
    try:
        return FrameRecord(
            retailer=retailer,
            retailer_sku=parsed.sku,
            url=url,
            name=parsed.name,
            brand=parsed.brand,
            model=parsed.model,
            colours=parsed.colours,
            audience=parsed.audience,
            gender=parsed.gender,
            lens_mm_raw=parsed.lens,
            bridge_mm_raw=parsed.bridge,
            arm_mm_raw=arm,
            size_source=parsed.size_source,
            price_pence=parsed.price_pence,
            availability=parsed.availability,
            image_url=parsed.image_url,
            first_seen=first_seen,
            last_seen=now,
            last_verified=now,
        )
    except ValidationError as error:
        location = error.errors()[0]["loc"]
        return ParseFailure(f"invalid_{location[0] if location else 'record'}")


class _Runner:
    def __init__(
        self,
        adapter: Adapter,
        settings: RetailerConfig,
        client: PoliteClient,
        store: RetailerStore,
        clock: Callable[[], datetime],
    ) -> None:
        self._adapter = adapter
        self._settings = settings
        self._client = client
        self._store = store
        self._clock = clock
        self.report = RunReport(retailer=adapter.retailer, started_at=clock())

    def run(self, limit: int | None, accept_shrink: bool) -> None:
        # Loaded first, so damaged files stop the run before anything is fetched.
        state = self._store.load_state()
        frames = self._store.load_frames()
        self.report.unreadable_lines = len(state.corrupt_lines) + len(frames.corrupt_lines)
        try:
            discovery = self._adapter.discover(self._client, self._settings)
            urls = self._allowed(discovery)
        except (DiscoveryError, SitemapError, RobotsDisallowedError) as error:
            self.report.stopped = f"discovery failed: {error}"
            return
        except CrawlStoppedError as error:
            self._stop(error)
            return

        merged = merge_discovery(
            state.records,
            urls,
            self._clock(),
            trust_lastmod=self._settings.trust_lastmod,
            accept_shrink=accept_shrink,
        )
        self.report.listed_urls = len(urls)
        self.report.new_urls = len(merged.new_urls)
        self.report.deactivated_urls = len(merged.deactivated_urls)
        self.report.shrunk = merged.shrunk
        run = _Run(merged.state, {frame.url: frame for frame in frames.records.values()})
        try:
            if discovery.results is not None:
                self._use_listing(run, discovery.results, limit)
            else:
                self._fetch_pages(run, limit)
        except CrawlStoppedError as error:
            self._stop(error)
        finally:
            self._save(run)
            self.report.outcomes = dict(run.outcomes)
            self.report.failures = dict(run.failures.most_common())

    def _allowed(self, discovery: Discovery) -> dict[str, datetime | None]:
        robots = self._client.load_robots()
        urls = {url: date for url, date in discovery.urls.items() if robots.can_fetch(url)}
        if not urls:
            raise DiscoveryError("no products found")
        return urls

    def _stop(self, error: CrawlStoppedError) -> None:
        self.report.stopped = str(error)
        self.report.blocked = isinstance(error, BlockedError)

    def _use_listing(self, run: _Run, results: Mapping[str, PageResult], limit: int | None) -> None:
        urls = [url for url in results if url in run.state][:limit]
        self.report.selected = len(urls)
        for url in urls:
            self._apply(run, url, results[url])

    def _fetch_pages(self, run: _Run, limit: int | None) -> None:
        active = sum(1 for item in run.state.values() if item.active)
        budget = daily_budget(active, self._settings.refresh_days)
        if limit is not None:
            budget = min(budget, limit)
        urls = select_urls(run.state.values(), self._clock(), budget)
        self.report.selected = len(urls)
        for done, url in enumerate(urls, start=1):
            self._fetch_page(run, url)
            if done % SAVE_EVERY == 0:
                self._save(run)

    def _fetch_page(self, run: _Run, url: str) -> None:
        item = run.state[url]
        # Without a saved frame, "not modified" would leave nothing to show.
        skip_unchanged = self._adapter.can_skip_unchanged and url in run.frames
        try:
            page = self._client.get(
                url,
                etag=item.etag if skip_unchanged else None,
                last_modified=item.last_modified if skip_unchanged else None,
            )
        except RobotsDisallowedError:
            # The page redirects somewhere that robots.txt does not allow.
            self._apply(run, url, ParseFailure("redirect_disallowed"))
            return
        if page.status is FetchStatus.GONE:
            run.frames.pop(url, None)
            self._record(run, url, Outcome.GONE)
        elif page.status is FetchStatus.FAILED:
            self._apply(run, url, ParseFailure(f"fetch: {page.reason}"))
        elif page.status is FetchStatus.NOT_MODIFIED:
            now = self._clock()
            run.frames[url] = run.frames[url].model_copy(
                update={"last_seen": now, "last_verified": now}
            )
            self._record(run, url, Outcome.NOT_MODIFIED)
        else:
            # A withdrawn product often redirects to a category page, or to a
            # different product that has its own entry.
            moved = page.url.rstrip("/").casefold() != url.rstrip("/").casefold()
            result = NotProduct() if moved else self._adapter.parse(url, page.text)
            self._apply(run, url, result, page.etag, page.last_modified)

    def _apply(
        self,
        run: _Run,
        url: str,
        result: PageResult,
        etag: str | None = None,
        last_modified: str | None = None,
    ) -> None:
        """Turn a page result into a saved frame and an updated schedule."""
        item = run.state[url]
        if isinstance(result, Parsed):
            record = build_record(
                result, self._adapter.retailer, url, item.first_seen, self._clock()
            )
            if isinstance(record, FrameRecord):
                run.frames[url] = record
                self._record(run, url, Outcome.PRODUCT, etag, last_modified)
                return
            result = record
        elif isinstance(result, NotProduct):
            was_product = item.kind is PageKind.PRODUCT
            if not was_product or item.failures + 1 >= NOT_PRODUCT_CONFIRMATIONS:
                run.frames.pop(url, None)
                self._record(run, url, Outcome.NOT_PRODUCT, etag, last_modified)
                return
            result = ParseFailure("no_longer_a_product")
        run.failures[result.reason] += 1
        self._record(run, url, Outcome.FAILED, error=result.reason)

    def _record(
        self,
        run: _Run,
        url: str,
        outcome: Outcome,
        etag: str | None = None,
        last_modified: str | None = None,
        error: str | None = None,
    ) -> None:
        run.outcomes[outcome] += 1
        run.state[url] = record_outcome(
            run.state[url],
            outcome,
            self._clock(),
            self._settings.refresh_days,
            etag=etag,
            last_modified=last_modified,
            error=error,
        )

    def _save(self, run: _Run) -> None:
        """Save frames that are still listed. Frames go first.

        If the second write fails, pages are fetched again next time. The other way
        round, a page could be marked as read although its frame was lost.
        """
        frames = {
            frame.id: frame
            for url, frame in sorted(run.frames.items())
            if url in run.state and run.state[url].active
        }
        self._store.save_frames(frames.values())
        self._store.save_state(run.state.values())
        self.report.frames = len(frames)
        self.report.frames_without_gender = sum(
            frame.audience is Audience.ADULT and frame.gender is Gender.UNKNOWN
            for frame in frames.values()
        )


def run_retailer(
    adapter: Adapter,
    settings: RetailerConfig,
    client: PoliteClient,
    store: RetailerStore,
    *,
    clock: Callable[[], datetime],
    limit: int | None = None,
    accept_shrink: bool = False,
) -> RunReport:
    """Scrape one retailer and return what happened. ``limit`` caps the pages read."""
    runner = _Runner(adapter, settings, client, store, clock)
    runner.run(limit, accept_shrink)
    runner.report.requests = client.request_count
    runner.report.finished_at = clock()
    store.save_report(runner.report)
    return runner.report


def format_report(report: RunReport) -> str:
    """Summarise a run in a few lines, using counts and reasons only."""
    result = "blocked" if report.blocked else "stopped early" if report.stopped else "finished"
    outcomes = ", ".join(f"{count} {name}" for name, count in sorted(report.outcomes.items()))
    lines = [
        f"{report.retailer.value}: {result}" + (f" ({report.stopped})" if report.stopped else ""),
        f"  listed {report.listed_urls}, new {report.new_urls}, "
        f"removed {report.deactivated_urls}, requests {report.requests}",
        f"  read {report.selected} pages: {outcomes or 'none'}",
        f"  frames saved {report.frames}, of which {report.frames_without_gender} "
        "have no known gender",
    ]
    if report.shrunk:
        lines.append("  WARNING: the product list shrank by over 20%, so nothing was removed")
    if report.unreadable_lines:
        lines.append(f"  WARNING: skipped {report.unreadable_lines} unreadable stored lines")
    lines += [f"  failed {count}: {reason}" for reason, count in report.failures.items()]
    return "\n".join(lines)
