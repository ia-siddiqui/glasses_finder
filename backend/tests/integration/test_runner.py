"""Whole retailer runs, from discovery to saved files, against a pretend website."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import TYPE_CHECKING

import httpx
import pytest
import respx
from bs4 import BeautifulSoup

from glasses_finder.config import RetailerConfig, load_config
from glasses_finder.crawl.http import PoliteClient
from glasses_finder.crawl.runner import RunReport, build_record, format_report, run_retailer
from glasses_finder.crawl.scheduler import Outcome, PageKind
from glasses_finder.enums import Audience, Gender, Retailer, SizeSource
from glasses_finder.models import FrameRecord
from glasses_finder.retailers.base import Adapter, Discovery, DiscoveryError
from glasses_finder.retailers.results import (
    NotProduct,
    PageResult,
    Parsed,
    ParseError,
    ParseFailure,
)
from glasses_finder.storage.state import RetailerStore

if TYPE_CHECKING:
    from tests.conftest import FakeClock

HOST = "opticians.asda.com"
START = datetime(2026, 12, 1, 6, tzinfo=UTC)
SETTINGS = load_config().retailers[Retailer.ASDA]


def url(slug: str) -> str:
    return f"https://{HOST}/glasses/details/{slug}"


def frame(sku: str = "a", **changes: object) -> Parsed:
    values: dict[str, object] = {
        "sku": sku,
        "name": f"Frame {sku}",
        "lens": Decimal(53),
        "bridge": Decimal(17),
        "arm": Decimal(145),
        "size_source": SizeSource.PAGE,
        "price_pence": 5000,
        "audience": Audience.ADULT,
        "gender": Gender.WOMEN,
    }
    return Parsed(**(values | changes))  # type: ignore[arg-type]


class FakeAdapter(Adapter):
    """Finds the URLs it is given and understands a one-word page format."""

    retailer = Retailer.ASDA

    def __init__(
        self,
        slugs: str | Exception,
        results: Mapping[str, PageResult] | None = None,
        *,
        skip_unchanged: bool = True,
    ) -> None:
        self._slugs = slugs
        self._results = results
        self.can_skip_unchanged = skip_unchanged  # type: ignore[misc]

    def discover(self, client: PoliteClient, settings: RetailerConfig) -> Discovery:
        if isinstance(self._slugs, Exception):
            raise self._slugs
        client.load_robots()
        return Discovery({url(slug): None for slug in self._slugs}, self._results)

    def read_page(self, url: str, soup: BeautifulSoup) -> PageResult:
        word, *rest = soup.get_text().split()
        if word == "frame":
            return frame(url.rsplit("/", 1)[-1], lens=Decimal(rest[0]) if rest else Decimal(53))
        if word == "category":
            return NotProduct()
        raise ParseError("missing_size")


class Shop:
    """A pretend retailer, its saved data and a calendar."""

    def __init__(self, web: respx.MockRouter, clock: FakeClock, root: Path) -> None:
        self.web = web
        self._clock = clock
        self._root = root
        self.store = RetailerStore(root, Retailer.ASDA)
        self.now = START
        self.settings = SETTINGS
        web.get(f"https://{HOST}/robots.txt").respond(404)

    def page(self, slug: str, text: str = "frame", **options: object) -> respx.Route:
        return self.web.get(url(slug)).mock(
            return_value=httpx.Response(200, text=text, **options)  # type: ignore[arg-type]
        )

    def pages(self, slugs: str, text: str = "frame") -> None:
        for slug in slugs:
            self.page(slug, text)

    def run(self, adapter: Adapter | str, **options: object) -> RunReport:
        if isinstance(adapter, str):
            adapter = FakeAdapter(adapter)
        with PoliteClient(HOST, sleep=self._clock.sleep, clock=self._clock) as client:
            return run_retailer(
                adapter,
                self.settings,
                client,
                self.store,
                clock=lambda: self.now,
                **options,  # type: ignore[arg-type]
            )

    def next_day(self, days: int = 1) -> None:
        self.now += timedelta(days=days)

    @property
    def frames(self) -> dict[str, FrameRecord]:
        records = self.store.load_frames().records.values()
        return {item.url.rsplit("/", 1)[-1]: item for item in records}


@pytest.fixture
def shop(tmp_path: Path, clock: FakeClock) -> Iterator[Shop]:
    with respx.mock(assert_all_called=False) as web:
        yield Shop(web, clock, tmp_path)


def test_first_run_saves_frames_state_and_report(shop: Shop, tmp_path: Path) -> None:
    shop.pages("ab")
    shop.page("c", "category")
    shop.page("d", "broken")
    report = shop.run("abcd")

    assert report.stopped is None
    assert (report.listed_urls, report.new_urls, report.selected) == (4, 4, 4)
    assert report.outcomes == {Outcome.PRODUCT: 2, Outcome.NOT_PRODUCT: 1, Outcome.FAILED: 1}
    assert report.failures == {"missing_size": 1}
    assert report.requests == 5
    assert set(shop.frames) == {"a", "b"}
    state = shop.store.load_state().records
    assert state[url("c")].kind is PageKind.NOT_PRODUCT
    assert state[url("d")].last_error == "missing_size"
    saved = (tmp_path / "reports" / "asda.json").read_text(encoding="utf-8")
    assert RunReport.model_validate_json(saved) == report


def test_first_seen_survives_later_changes(shop: Shop) -> None:
    shop.page("a")
    shop.run("a")
    shop.next_day()
    shop.page("a", "frame 55")
    shop.run("a")

    (saved,) = shop.frames.values()
    assert saved.lens_mm == 55  # the old 53 mm record is gone, not kept beside it
    assert saved.first_seen == START
    assert saved.last_verified == START + timedelta(days=1)


def test_unchanged_pages_are_confirmed_without_a_download(shop: Shop) -> None:
    shop.page("a", headers={"ETag": '"1"'})
    shop.run("a")
    shop.next_day()
    route = shop.web.get(url("a")).respond(304)
    report = shop.run("a")

    assert route.calls.last.request.headers["if-none-match"] == '"1"'
    assert report.outcomes == {Outcome.NOT_MODIFIED: 1}
    assert shop.frames["a"].last_verified == shop.now


@pytest.mark.parametrize("cause", ["adapter", "frame lost"])
def test_full_download_when_unchanged_is_not_enough(shop: Shop, cause: str) -> None:
    route = shop.page("a", headers={"ETag": '"1"'})
    shop.run("a")
    shop.next_day()
    if cause == "frame lost":
        shop.store.save_frames([])
    shop.run(FakeAdapter("a", skip_unchanged=cause != "adapter"))
    assert "if-none-match" not in route.calls.last.request.headers
    assert set(shop.frames) == {"a"}


def test_failed_page_keeps_its_last_good_frame(shop: Shop) -> None:
    shop.pages("ab")
    shop.run("ab")
    shop.next_day()
    shop.page("a", "broken")
    shop.web.get(url("b")).respond(500)
    report = shop.run("ab")
    assert report.failures == {"missing_size": 1, "fetch: HTTP 500": 1}
    assert set(shop.frames) == {"a", "b"}


def test_impossible_size_is_reported_and_not_saved(shop: Shop) -> None:
    shop.page("a", "frame 99")
    assert shop.run("a").failures == {"invalid_lens_mm_raw": 1}
    assert shop.frames == {}


def test_known_product_must_vanish_three_times(shop: Shop) -> None:
    shop.page("a")
    shop.run("a")
    shop.page("a", "category")
    for days in (1, 1):
        shop.next_day(days)
        assert shop.run("a").failures == {"no_longer_a_product": 1}
        assert set(shop.frames) == {"a"}
    shop.next_day(2)
    assert shop.run("a").outcomes == {Outcome.NOT_PRODUCT: 1}
    assert shop.frames == {}


def test_deleted_page_removes_its_frame_at_once(shop: Shop) -> None:
    shop.pages("ab")
    shop.run("ab")
    shop.next_day()
    shop.web.get(url("a")).respond(404)
    assert shop.run("ab").outcomes == {Outcome.GONE: 1, Outcome.PRODUCT: 1}
    assert set(shop.frames) == {"b"}


@pytest.mark.parametrize(
    ("target", "outcome"),
    [
        (url("other"), Outcome.NOT_PRODUCT),
        (url("A/"), Outcome.PRODUCT),
    ],
)
def test_redirects(shop: Shop, target: str, outcome: Outcome) -> None:
    shop.web.get(url("a")).respond(301, headers={"location": target})
    shop.web.get(target).respond(text="frame")
    assert shop.run("a").outcomes == {outcome: 1}


def test_redirect_into_a_forbidden_area(shop: Shop) -> None:
    shop.web.get(f"https://{HOST}/robots.txt").respond(text="User-agent: *\nDisallow: /private")
    shop.web.get(url("a")).respond(302, headers={"location": f"https://{HOST}/private"})
    assert shop.run("a").failures == {"redirect_disallowed": 1}


def test_urls_forbidden_by_robots_are_never_listed(shop: Shop) -> None:
    rules = "User-agent: *\nDisallow: /glasses/details/a"
    shop.web.get(f"https://{HOST}/robots.txt").respond(text=rules)
    shop.page("b")
    assert shop.run("ab").listed_urls == 1


def test_withdrawn_products_disappear_after_three_runs(shop: Shop) -> None:
    shop.pages("abcdef")
    shop.run("abcdef")
    for expected in (6, 6, 5):
        shop.next_day()
        report = shop.run("abcde")
        assert report.frames == expected
    assert report.deactivated_urls == 1


def test_sudden_shrink_removes_nothing_until_confirmed(shop: Shop) -> None:
    shop.pages("abcd")
    shop.run("abcd")
    for _ in range(4):
        shop.next_day()
        report = shop.run("a")
        assert (report.shrunk, report.frames) == (True, 4)
        assert "shrank by over 20%" in format_report(report)
    for _ in range(3):
        shop.next_day()
        report = shop.run("a", accept_shrink=True)
    assert report.frames == 1


def test_block_stops_at_once_and_keeps_progress(shop: Shop) -> None:
    shop.page("a")
    shop.web.get(url("b")).respond(403)
    unreached = shop.page("c")
    report = shop.run("abc")

    assert (report.blocked, report.stopped) == (True, "HTTP 403")
    assert not unreached.called
    assert set(shop.frames) == {"a"}
    assert shop.store.load_state().records[url("b")].last_attempt is None


def test_block_during_discovery_changes_nothing(shop: Shop) -> None:
    shop.page("a")
    shop.run("a")
    shop.next_day()
    shop.web.get(f"https://{HOST}/robots.txt").respond(403)
    report = shop.run("a")
    assert (report.blocked, report.frames) == (True, 0)
    assert set(shop.frames) == {"a"}
    assert "blocked (HTTP 403)" in format_report(report)


@pytest.mark.parametrize("slugs", [DiscoveryError("list incomplete"), ""])
def test_failed_discovery_changes_nothing(shop: Shop, slugs: str | Exception) -> None:
    shop.page("a")
    shop.run("a")
    shop.next_day()
    report = shop.run(FakeAdapter(slugs))
    assert report.stopped is not None
    assert report.stopped.startswith("discovery failed")
    assert not report.blocked
    assert set(shop.frames) == {"a"}


def test_daily_budget_and_limit(shop: Shop) -> None:
    shop.pages("abcdef")
    shop.settings = SETTINGS.model_copy(update={"refresh_days": 2})
    assert shop.run("abcdef", limit=10).selected == 3
    assert shop.run("abcdef", limit=2).selected == 2


def test_progress_is_saved_during_long_runs(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("glasses_finder.crawl.runner.SAVE_EVERY", 2)
    shop.pages("abc")
    saved: list[int] = []

    def check(request: httpx.Request) -> httpx.Response:
        saved.append(len(shop.frames))
        return httpx.Response(200, text="frame")

    shop.web.get(url("c")).mock(side_effect=check)
    shop.run("abc")
    assert saved == [2]


def test_listing_retailers_need_no_product_pages(shop: Shop) -> None:
    results: dict[str, PageResult] = {
        url("a"): frame("a"),
        url("b"): ParseFailure("missing_lens"),
        url("c"): NotProduct(),
    }
    report = shop.run(FakeAdapter("abc", results))
    assert report.requests == 1
    assert report.outcomes == {Outcome.PRODUCT: 1, Outcome.FAILED: 1, Outcome.NOT_PRODUCT: 1}
    assert set(shop.frames) == {"a"}


def test_report_counts_frames_nobody_can_search_for(shop: Shop) -> None:
    results: dict[str, PageResult] = {
        url("a"): frame("a", gender=Gender.UNKNOWN),
        url("b"): frame("b", gender=Gender.UNKNOWN, audience=Audience.KIDS),
    }
    report = shop.run(FakeAdapter("ab", results))
    assert (report.frames, report.frames_without_gender) == (2, 1)


def test_unreadable_lines_are_reported(shop: Shop, tmp_path: Path) -> None:
    shop.pages("abc")
    shop.run("abc")
    path = tmp_path / "frames" / "asda.jsonl"
    path.write_text(path.read_text(encoding="utf-8") + "{broken\n", encoding="utf-8")
    report = shop.run("abc")
    assert report.unreadable_lines == 1
    assert "skipped 1 unreadable" in format_report(report)


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"bridge": Decimal(38)}, "invalid_bridge_mm_raw"),
        ({"lens": Decimal(138)}, "invalid_lens_mm_raw"),
        ({"price_pence": 0}, "invalid_price_pence"),
        ({"name": " "}, "invalid_name"),
    ],
)
def test_impossible_values_are_failures(changes: dict[str, object], reason: str) -> None:
    result = build_record(frame(**changes), Retailer.ASDA, url("a"), START, START)
    assert result == ParseFailure(reason)


def test_record_level_problems_have_a_reason() -> None:
    result = build_record(frame(), Retailer.ASDA, "https://example.com/a", START, START)
    assert result == ParseFailure("invalid_record")


def test_impossible_arm_length_is_dropped() -> None:
    record = build_record(frame(arm=Decimal(14)), Retailer.ASDA, url("a"), START, START)
    assert isinstance(record, FrameRecord)
    assert record.arm_mm is None


def test_report_never_contains_product_data(shop: Shop) -> None:
    shop.page("a")
    text = format_report(shop.run("a"))
    assert "asda: finished" in text
    assert "1 product" in text
    assert "Frame" not in text
