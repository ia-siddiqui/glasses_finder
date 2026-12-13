from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from glasses_finder.crawl.scheduler import (
    Outcome,
    PageKind,
    UrlState,
    daily_budget,
    is_publishable,
    merge_discovery,
    record_outcome,
    select_urls,
)

NOW = datetime(2026, 12, 12, 3, 0, tzinfo=UTC)


def days(count: float) -> timedelta:
    return timedelta(days=count)


def item(url: str = "a", **changes: Any) -> UrlState:
    """A healthy product that was read yesterday and is next due in five days."""
    values: dict[str, Any] = {
        "url": url,
        "kind": PageKind.PRODUCT,
        "first_seen": NOW - days(30),
        "last_seen": NOW - days(1),
        "last_attempt": NOW - days(1),
        "last_verified": NOW - days(1),
        "next_fetch_at": NOW + days(5),
    }
    return UrlState.model_validate(values | changes)


def states(*items: UrlState) -> dict[str, UrlState]:
    return {entry.url: entry for entry in items}


def listed(count: int) -> dict[str, UrlState]:
    return states(*(item(str(number)) for number in range(count)))


def test_unknown_urls_are_new_and_due_immediately() -> None:
    result = merge_discovery({}, {"a": NOW}, NOW)
    assert result.new_urls == ("a",)
    assert result.state["a"].first_seen == result.state["a"].next_fetch_at == NOW
    assert result.state["a"].sitemap_lastmod is None
    assert not result.shrunk


def test_products_are_removed_after_three_reads_without_them() -> None:
    state = listed(10)
    found = {url: None for url in state if url != "0"}
    for run in (1, 2, 3):
        result = merge_discovery(state, found, NOW + days(run))
        state = result.state
        assert state["0"].missing_runs == run
        assert state["0"].active is (run < 3)
    assert result.deactivated_urls == ("0",)
    assert merge_discovery(state, found, NOW).state["0"] == state["0"]


def test_reappearing_products_are_reactivated_and_rechecked() -> None:
    state = states(item(missing_runs=3, active=False))
    result = merge_discovery(state, {"a": None}, NOW)
    assert result.new_urls == ()
    assert result.state["a"].active
    assert result.state["a"].missing_runs == 0
    assert result.state["a"].next_fetch_at == NOW


@pytest.mark.parametrize(("remaining", "shrunk"), [(80, False), (79, True), (0, True)])
def test_sudden_drop_is_flagged_and_removes_nothing(remaining: int, shrunk: bool) -> None:
    state = listed(100)
    found = dict.fromkeys(list(state)[:remaining])
    result = merge_discovery(state, found, NOW)
    assert result.shrunk is shrunk
    assert result.state["99"].missing_runs == (0 if shrunk else 1)
    assert merge_discovery(state, found, NOW, accept_shrink=True).state["99"].missing_runs == 1


def test_new_urls_cannot_hide_a_mass_disappearance() -> None:
    found = {f"new-{number}": None for number in range(100)}
    assert merge_discovery(listed(100), found, NOW).shrunk


def test_sitemap_dates_only_count_when_trusted() -> None:
    state = states(item(fetched_lastmod=NOW - days(9), sitemap_lastmod=NOW - days(9)))
    found = {"a": NOW - days(1), "b": NOW}
    trusted = merge_discovery(state, found, NOW, trust_lastmod=True).state
    assert trusted["a"].has_changed
    assert trusted["b"].sitemap_lastmod == NOW
    assert not merge_discovery(state, found, NOW).state["a"].has_changed


def test_pages_are_chosen_in_priority_order() -> None:
    pages = [
        item("due-recently", next_fetch_at=NOW - days(1)),
        item("due-longest", next_fetch_at=NOW - days(3)),
        item("not-due"),
        item("inactive", active=False, next_fetch_at=NOW - days(9)),
        item("retry-due", failures=1, next_fetch_at=NOW - days(1)),
        item("retry-later", failures=2, next_fetch_at=NOW + days(1), sitemap_lastmod=NOW),
        item("changed", sitemap_lastmod=NOW, fetched_lastmod=NOW - days(2)),
        item("new", last_attempt=None, next_fetch_at=NOW),
    ]
    expected = ["new", "changed", "retry-due", "due-longest", "due-recently"]
    assert select_urls(pages, NOW, 100) == expected
    assert select_urls(pages, NOW, 2) == expected[:2]
    assert select_urls(pages, NOW, 0) == []


def test_daily_pages_are_not_skipped_when_a_job_starts_slightly_early() -> None:
    read = record_outcome(item(), Outcome.PRODUCT, NOW, refresh_days=1)
    assert select_urls([read], NOW + timedelta(hours=23, minutes=40), 1) == ["a"]
    assert select_urls([read], NOW + timedelta(hours=12), 1) == []


@pytest.mark.parametrize(
    ("active", "refresh_days", "expected"),
    [(0, 7, 0), (668, 1, 668), (13_980, 7, 1_998), (1_635, 2, 818)],
)
def test_daily_budget(active: int, refresh_days: int, expected: int) -> None:
    assert daily_budget(active, refresh_days) == expected


@given(st.integers(1, 300), st.integers(1, 30))
def test_budget_is_enough_to_visit_everything_each_period(count: int, refresh_days: int) -> None:
    assert daily_budget(count, refresh_days) * refresh_days >= count


def test_reading_a_product_schedules_its_next_refresh() -> None:
    before = item(failures=2, last_error="HTTP 500")
    after = record_outcome(before, Outcome.PRODUCT, NOW, 3, etag='"1"', last_modified="x")
    assert (after.last_attempt, after.last_verified) == (NOW, NOW)
    assert after.next_fetch_at == NOW + days(3)
    assert (after.failures, after.last_error) == (0, None)
    assert (after.etag, after.last_modified) == ('"1"', "x")


def test_trusted_dates_stretch_the_refresh_to_fourteen_days() -> None:
    before = item(sitemap_lastmod=NOW - days(1), fetched_lastmod=NOW - days(9))
    after = record_outcome(before, Outcome.PRODUCT, NOW, 2)
    assert not after.has_changed
    assert after.next_fetch_at == NOW + days(14)


def test_unchanged_pages_count_as_verified_and_keep_their_validators() -> None:
    after = record_outcome(item(etag='"1"'), Outcome.NOT_MODIFIED, NOW, 3)
    assert (after.kind, after.last_verified, after.etag) == (PageKind.PRODUCT, NOW, '"1"')


@pytest.mark.parametrize("outcome", [Outcome.NOT_PRODUCT, Outcome.GONE])
def test_non_products_are_rechecked_monthly(outcome: Outcome) -> None:
    after = record_outcome(item(), outcome, NOW, 1)
    assert after.kind == outcome.value
    assert after.next_fetch_at == NOW + days(30)
    assert not is_publishable(after, NOW, 1)
    unchanged = record_outcome(after, Outcome.NOT_MODIFIED, NOW, 1)
    assert unchanged.last_verified == item().last_verified


def test_failures_wait_one_two_then_four_days_and_force_a_full_download() -> None:
    current = item(etag='"1"', last_modified="x")
    for expected in (1, 2, 4, 4):
        current = record_outcome(current, Outcome.FAILED, NOW, 7, error="HTTP 500")
        assert current.next_fetch_at == NOW + days(expected)
    assert (current.failures, current.last_error) == (4, "HTTP 500")
    assert (current.etag, current.last_modified) == (None, None)
    assert current.last_verified == NOW - days(1)


@pytest.mark.parametrize(
    ("changes", "age", "expected"),
    [
        ({}, 6, True),
        ({}, 6.1, False),
        ({"sitemap_lastmod": NOW}, 42, True),
        ({"active": False}, 0, False),
        ({"last_verified": None}, 0, False),
        ({"failures": 3}, 1, True),
    ],
)
def test_products_are_hidden_after_three_missed_refreshes(
    changes: dict[str, Any], age: float, expected: bool
) -> None:
    page = item(**({"last_verified": NOW} | changes))
    assert is_publishable(page, NOW + days(age), refresh_days=2) is expected
