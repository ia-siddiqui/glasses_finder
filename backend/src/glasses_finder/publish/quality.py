"""Decide whether a retailer's latest run is good enough to replace what is shown.

A failed check never removes a retailer from the website. Its last accepted frames
stay until they are too old to trust.
"""

from __future__ import annotations

from dataclasses import dataclass

from glasses_finder.crawl.runner import RunReport
from glasses_finder.crawl.scheduler import Outcome

UNREADABLE_LIMIT = 0.05
IMPOSSIBLE_LIMIT = 0.02
# Looser, because it is the retailer's own pages that contradict themselves. Above
# this, it is likelier that the scraper is reading the wrong part of the page.
CONTRADICTORY_LIMIT = 0.5
FRAME_DROP_LIMIT = 0.2
# A run can be very small, and one bad page in ten is not a broken scraper.
SMALL_RUN_ALLOWANCE = 2


@dataclass(frozen=True, slots=True)
class FailureCounts:
    """A run's failed pages, grouped by whose problem they are."""

    not_fetched: int = 0
    # The page gave a size or price that no real frame has.
    impossible: int = 0
    # The page gave two different sizes.
    contradictory: int = 0
    # Anything else: a missing or unrecognised value, so the scraper may be broken.
    unreadable: int = 0


def count_failures(reasons: dict[str, int]) -> FailureCounts:
    not_fetched = impossible = contradictory = unreadable = 0
    for reason, count in reasons.items():
        if reason.startswith("fetch: ") or reason == "redirect_disallowed":
            not_fetched += count
        elif reason.startswith("invalid_"):
            impossible += count
        elif reason in ("size_mismatch", "several_sizes"):
            contradictory += count
        else:
            unreadable += count
    return FailureCounts(not_fetched, impossible, contradictory, unreadable)


def _too_many(failed: int, pages: int, limit: float) -> bool:
    return failed > SMALL_RUN_ALLOWANCE and failed > pages * limit


def find_problems(
    report: RunReport, *, frames: int, accepted_frames: int, accept_drop: bool = False
) -> list[str]:
    """Return every reason to reject a run. An empty list means it passed.

    ``frames`` is how many frames would be accepted now, and ``accepted_frames`` how
    many of the previously accepted ones are still recent enough to show. Missing lens
    and bridge sizes count as unreadable, because no frame is saved without them.
    """
    if report.stopped is not None:
        # The run's other numbers are incomplete, so they would only mislead.
        return [f"{'blocked' if report.blocked else 'stopped early'}: {report.stopped}"]

    problems = []
    if report.shrunk:
        problems.append("the product list shrank by over 20%")
    failures = count_failures(report.failures)
    # Only product pages count. Categories and pages that never loaded say nothing
    # about how well products are being read.
    pages = (
        report.outcomes.get(Outcome.PRODUCT, 0)
        + report.outcomes.get(Outcome.NOT_MODIFIED, 0)
        + failures.impossible
        + failures.contradictory
        + failures.unreadable
    )
    for failed, limit, description in (
        (failures.unreadable, UNREADABLE_LIMIT, "could not be read"),
        (failures.impossible, IMPOSSIBLE_LIMIT, "had impossible values"),
        (failures.contradictory, CONTRADICTORY_LIMIT, "contradicted themselves"),
    ):
        if _too_many(failed, pages, limit):
            problems.append(f"{failed} of {pages} product pages {description}")
    if not accept_drop and frames < accepted_frames * (1 - FRAME_DROP_LIMIT):
        problems.append(f"frames fell from {accepted_frames} to {frames}")
    return problems
