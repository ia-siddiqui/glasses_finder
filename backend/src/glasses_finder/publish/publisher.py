"""Turn every retailer's saved frames into one catalogue.

Each retailer is judged on its own. Good runs become its new accepted frames. After
a bad run, the frames accepted earlier are used instead.
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from datetime import datetime
from pathlib import Path

from pydantic import AwareDatetime, BaseModel, ConfigDict

from glasses_finder.config import Config, RetailerConfig
from glasses_finder.crawl.runner import RunReport
from glasses_finder.crawl.scheduler import is_fresh, is_publishable
from glasses_finder.enums import Availability, Retailer
from glasses_finder.models import FrameRecord
from glasses_finder.publish.catalogue import build_catalogue, is_searchable, write_catalogue
from glasses_finder.publish.quality import find_problems
from glasses_finder.storage.state import RetailerStore, StorageError, write_atomic


class RetailerResult(BaseModel):
    """What was published for one retailer. Counts and reasons only."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    retailer: Retailer
    accepted: bool
    problems: tuple[str, ...] = ()
    frames: int = 0
    searchable: int = 0
    out_of_stock: int = 0
    unknown_gender: int = 0


class PublishReport(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    generated_at: AwareDatetime
    # Whether the catalogue was replaced. It is kept if there is nothing to show.
    published: bool
    files: int
    retailers: tuple[RetailerResult, ...]


def _current_frames(
    store: RetailerStore, settings: RetailerConfig, now: datetime
) -> list[FrameRecord]:
    """Frames from the latest run that are still listed and recently checked."""
    state = store.load_state().records
    return [
        frame
        for frame in store.load_frames().records.values()
        if frame.url in state and is_publishable(state[frame.url], now, settings.refresh_days)
    ]


def _judge(
    store: RetailerStore, settings: RetailerConfig, now: datetime, accept_drop: bool
) -> tuple[list[FrameRecord], list[str]]:
    """Return the frames to show for a retailer and any problems with its latest run."""
    previous = [
        frame
        for frame in store.load_accepted().records.values()
        if is_fresh(
            frame.last_verified, now, settings.refresh_days, trust_lastmod=settings.trust_lastmod
        )
    ]
    try:
        report = store.load_report(RunReport)
        if report is None:
            return previous, ["no run yet"]
        current = _current_frames(store, settings, now)
    except StorageError as error:
        return previous, [str(error)]
    problems = find_problems(
        report, frames=len(current), accepted_frames=len(previous), accept_drop=accept_drop
    )
    if problems:
        return previous, problems
    store.save_accepted(current)
    return current, []


def _result(
    retailer: Retailer, frames: Collection[FrameRecord], problems: Iterable[str]
) -> RetailerResult:
    in_stock = [frame for frame in frames if frame.availability is not Availability.OUT_OF_STOCK]
    searchable = sum(map(is_searchable, in_stock))
    return RetailerResult(
        retailer=retailer,
        accepted=not problems,
        problems=tuple(problems),
        frames=len(frames),
        searchable=searchable,
        out_of_stock=len(frames) - len(in_stock),
        unknown_gender=len(in_stock) - searchable,
    )


def publish(
    config: Config,
    retailers: Iterable[Retailer],
    data: Path,
    output: Path,
    now: datetime,
    *,
    accept_drop: Collection[Retailer] = (),
    photos: Collection[Retailer] = (),
) -> PublishReport:
    """Check each retailer, then write the catalogue and a report.

    Photos are left out unless the retailer is in ``photos``.
    """
    shown: dict[Retailer, list[FrameRecord]] = {}
    results = []
    for retailer in retailers:
        store = RetailerStore(data, retailer)
        try:
            frames, problems = _judge(
                store, config.retailers[retailer], now, retailer in accept_drop
            )
        except StorageError as error:
            # Its accepted frames are damaged too. The others can still be published.
            frames, problems = [], [str(error)]
        shown[retailer] = frames
        results.append(_result(retailer, frames, problems))

    names = {retailer: config.retailers[retailer].name for retailer in shown}
    catalogue = build_catalogue(shown, names, now, photos=photos)
    published = bool(catalogue.files)
    if published:
        write_catalogue(output, catalogue)
    report = PublishReport(
        generated_at=now,
        published=published,
        files=len(catalogue.files),
        retailers=tuple(results),
    )
    write_atomic(data / "reports" / "publish.json", report.model_dump_json(indent=2) + "\n")
    return report


def format_publish_report(report: PublishReport) -> str:
    lines = []
    for item in report.retailers:
        status = (
            "accepted" if item.accepted else "kept earlier frames" if item.frames else "left out"
        )
        lines.append(
            f"{item.retailer.value}: {status}, {item.searchable} of {item.frames} frames "
            f"searchable ({item.out_of_stock} out of stock, {item.unknown_gender} unknown gender)"
        )
        lines += [f"  {problem}" for problem in item.problems]
    lines.append(
        f"Catalogue written: {report.files} files"
        if report.published
        else "Nothing to show, so the existing catalogue was left as it was"
    )
    return "\n".join(lines)
