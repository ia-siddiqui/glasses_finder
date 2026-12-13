from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest

from glasses_finder.crawl.runner import RunReport
from glasses_finder.crawl.scheduler import Outcome
from glasses_finder.enums import Retailer
from glasses_finder.publish.quality import FailureCounts, count_failures, find_problems


def report(
    products: int = 100, failures: dict[str, int] | None = None, **changes: Any
) -> RunReport:
    return RunReport(
        retailer=Retailer.ASDA,
        started_at=datetime(2026, 12, 12, tzinfo=UTC),
        outcomes={Outcome.PRODUCT: products} | changes.pop("outcomes", {}),
        failures=failures or {},
        **changes,
    )


def problems(run: RunReport, *, frames: int = 100, accepted_frames: int = 0) -> list[str]:
    return find_problems(run, frames=frames, accepted_frames=accepted_frames)


def test_a_clean_run_passes() -> None:
    assert problems(report()) == []


def test_failures_are_grouped_by_whose_problem_they_are() -> None:
    reasons = {
        "fetch: HTTP 500": 1,
        "redirect_disallowed": 2,
        "invalid_bridge_mm_raw": 4,
        "size_mismatch": 8,
        "several_sizes": 16,
        "missing_lens": 32,
        "no_longer_a_product": 64,
    }
    assert count_failures(reasons) == FailureCounts(
        not_fetched=3, impossible=4, contradictory=24, unreadable=96
    )


@pytest.mark.parametrize(
    ("reason", "limit", "message"),
    [
        ("missing_lens", 10, "could not be read"),
        ("invalid_lens_mm_raw", 4, "had impossible values"),
        ("size_mismatch", 100, "contradicted themselves"),
    ],
)
def test_failure_limits(reason: str, limit: int, message: str) -> None:
    """Out of 200 product pages, just below, at and just above each limit."""
    for failed in (limit - 1, limit):
        assert problems(report(200 - failed, {reason: failed})) == []
    failed = limit + 1
    assert problems(report(200 - failed, {reason: failed})) == [
        f"{failed} of 200 product pages {message}"
    ]


def test_small_runs_may_have_two_bad_pages() -> None:
    assert problems(report(3, {"missing_lens": 2})) == []
    assert len(problems(report(3, {"missing_lens": 3}))) == 1


def test_unchanged_pages_count_as_good_ones() -> None:
    run = report(0, {"missing_lens": 5}, outcomes={Outcome.NOT_MODIFIED: 95})
    assert problems(run) == []


def test_pages_that_are_not_products_do_not_hide_failures() -> None:
    run = report(50, {"missing_lens": 5}, outcomes={Outcome.NOT_PRODUCT: 1000, Outcome.GONE: 100})
    assert len(problems(run)) == 1


def test_pages_that_never_loaded_are_not_parse_failures() -> None:
    assert problems(report(10, {"fetch: HTTP 500": 50})) == []


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"stopped": "HTTP 403", "blocked": True}, "blocked: HTTP 403"),
        ({"stopped": "discovery failed: x"}, "stopped early: discovery failed: x"),
        ({"shrunk": True}, "the product list shrank by over 20%"),
    ],
)
def test_incomplete_runs_fail(changes: dict[str, Any], message: str) -> None:
    assert problems(report(**changes)) == [message]


@pytest.mark.parametrize(("frames", "passes"), [(81, True), (80, True), (79, False), (0, False)])
def test_frame_drop_limit(frames: int, passes: bool) -> None:
    run = report()
    assert (problems(run, frames=frames, accepted_frames=100) == []) is passes
    assert find_problems(run, frames=frames, accepted_frames=100, accept_drop=True) == []


def test_accepting_a_drop_does_not_excuse_other_problems() -> None:
    run = report(50, {"missing_lens": 50})
    assert len(find_problems(run, frames=1, accepted_frames=100)) == 2
    assert len(find_problems(run, frames=1, accepted_frames=100, accept_drop=True)) == 1
