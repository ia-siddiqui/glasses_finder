"""Publishing several retailers together, from saved runs to catalogue files."""

from __future__ import annotations

import json
from collections.abc import Collection
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest

from glasses_finder.cli import main
from glasses_finder.config import Config, load_config
from glasses_finder.crawl.runner import RunReport
from glasses_finder.crawl.scheduler import Outcome, PageKind, UrlState
from glasses_finder.enums import Retailer
from glasses_finder.models import RETAILER_HOSTS, FrameRecord
from glasses_finder.publish.publisher import (
    PublishReport,
    RetailerResult,
    format_publish_report,
    publish,
)
from glasses_finder.storage.state import RetailerStore

CONFIG = load_config()
START = datetime(2026, 12, 12, 9, tzinfo=UTC)
ASDA, DIRECT = Retailer.ASDA, Retailer.DIRECT_SIGHT


class Desk:
    """Saves pretend runs and publishes them on a chosen day."""

    def __init__(self, root: Path) -> None:
        self.data = root / "data"
        self.output = root / "site"
        self.now = START

    def save_run(
        self,
        retailer: Retailer,
        skus: Collection[str],
        *,
        frame: dict[str, Any] | None = None,
        state: dict[str, Any] | None = None,
        **report: Any,
    ) -> RetailerStore:
        store = RetailerStore(self.data, retailer)
        frames, states = [], []
        for sku in skus:
            url = f"https://{RETAILER_HOSTS[retailer]}/{sku}"
            values: dict[str, Any] = {
                "retailer": retailer,
                "retailer_sku": sku,
                "url": url,
                "name": f"Secret {sku}",
                "audience": "adult",
                "gender": "men",
                "lens_mm_raw": "53",
                "bridge_mm_raw": "17",
                "size_source": "page",
                "price_pence": 5_000,
                "availability": "in_stock",
                "first_seen": self.now,
                "last_seen": self.now,
                "last_verified": self.now,
            }
            frames.append(FrameRecord.model_validate(values | (frame or {})))
            item = UrlState(
                url=url,
                kind=PageKind.PRODUCT,
                first_seen=self.now,
                last_seen=self.now,
                last_verified=self.now,
                next_fetch_at=self.now,
            )
            states.append(item.model_copy(update=state or {}))
        store.save_frames(frames)
        store.save_state(states)
        outcomes = {Outcome.PRODUCT: len(skus)}
        details: dict[str, Any] = {"outcomes": outcomes} | report
        store.save_report(RunReport(retailer=retailer, started_at=self.now, **details))
        return store

    def publish(self, *retailers: Retailer, **options: Any) -> PublishReport:
        chosen = retailers or (ASDA,)
        return publish(CONFIG, chosen, self.data, self.output, self.now, **options)

    @property
    def shown(self) -> set[str]:
        """Product codes a visitor could find, read through the manifest."""
        manifest = json.loads((self.output / "manifest.json").read_text(encoding="utf-8"))
        return {
            item["id"].split(":")[1]
            for group in manifest["groups"].values()
            for file in group["files"]
            for item in json.loads((self.output / file["path"]).read_text(encoding="utf-8"))[
                "frames"
            ]
        }


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path)


def only(report: PublishReport) -> RetailerResult:
    (result,) = report.retailers
    return result


def test_good_runs_are_published_together(desk: Desk) -> None:
    desk.save_run(ASDA, "ab")
    desk.save_run(DIRECT, "cd")
    report = desk.publish(ASDA, DIRECT)
    assert report.published
    assert all(item.accepted for item in report.retailers)
    assert desk.shown == set("abcd")
    saved = (desk.data / "reports" / "publish.json").read_text(encoding="utf-8")
    assert PublishReport.model_validate_json(saved) == report


def test_bad_run_keeps_earlier_frames_without_affecting_others(desk: Desk) -> None:
    desk.save_run(ASDA, "ab")
    desk.save_run(DIRECT, "c")
    desk.publish(ASDA, DIRECT)

    desk.now += timedelta(days=1)
    desk.save_run(ASDA, "xy", stopped="HTTP 403", blocked=True)
    desk.save_run(DIRECT, "cd")
    report = desk.publish(ASDA, DIRECT)

    assert [item.accepted for item in report.retailers] == [False, True]
    assert desk.shown == set("abcd")
    text = format_publish_report(report)
    assert "asda: kept earlier frames" in text
    assert "blocked: HTTP 403" in text


def test_earlier_frames_are_dropped_once_too_old(desk: Desk) -> None:
    """Asda is refreshed daily, so its frames are trusted for three days."""
    desk.save_run(ASDA, "a")
    desk.save_run(DIRECT, "b")
    desk.publish(ASDA, DIRECT)
    desk.save_run(ASDA, "a", stopped="HTTP 403", blocked=True)

    desk.now += timedelta(days=3)
    desk.publish(ASDA, DIRECT)
    assert desk.shown == {"a", "b"}
    desk.now += timedelta(seconds=1)
    report = desk.publish(ASDA, DIRECT)
    # Direct Sight's dates are trusted, so its unchanged pages are checked less often.
    assert desk.shown == {"b"}
    assert "asda: left out" in format_publish_report(report)


def test_site_redesign_cannot_empty_a_retailer(desk: Desk) -> None:
    """Every page quietly stops being a product, with no failures to notice."""
    desk.save_run(ASDA, "abcde")
    desk.publish()
    desk.now += timedelta(days=1)
    desk.save_run(ASDA, "", outcomes={Outcome.NOT_PRODUCT: 5})

    assert only(desk.publish()).problems == ("frames fell from 5 to 0",)
    assert desk.shown == set("abcde")


def test_genuine_drop_can_be_confirmed_for_one_retailer(desk: Desk) -> None:
    desk.save_run(ASDA, "abcde")
    desk.save_run(DIRECT, "vwxyz")
    desk.publish(ASDA, DIRECT)
    desk.save_run(ASDA, "a")
    desk.save_run(DIRECT, "v")
    desk.publish(ASDA, DIRECT, accept_drop=[ASDA])
    assert desk.shown == {"a", *"vwxyz"}


@pytest.mark.parametrize(
    "state",
    [
        {"active": False},
        {"kind": PageKind.GONE},
        {"last_verified": START - timedelta(days=4)},
    ],
    ids=["withdrawn", "deleted", "not checked recently"],
)
def test_unavailable_frames_are_not_published(desk: Desk, state: dict[str, Any]) -> None:
    desk.save_run(ASDA, "a", state=state)
    report = desk.publish()
    assert only(report).frames == 0
    assert not report.published


def test_frames_without_state_are_not_published(desk: Desk) -> None:
    desk.save_run(ASDA, "a").save_state([])
    assert only(desk.publish()).frames == 0


def test_hidden_frames_are_counted(desk: Desk) -> None:
    desk.save_run(ASDA, "ab", frame={"gender": "unknown"})
    desk.save_run(DIRECT, "c", frame={"availability": "out_of_stock"})
    asda, direct = desk.publish(ASDA, DIRECT).retailers
    assert (asda.frames, asda.searchable, asda.unknown_gender) == (2, 0, 2)
    assert (direct.frames, direct.searchable, direct.out_of_stock) == (1, 0, 1)


def test_an_empty_result_never_replaces_the_catalogue(desk: Desk) -> None:
    desk.save_run(ASDA, "a")
    desk.publish()
    desk.now += timedelta(days=30)
    report = desk.publish()
    assert not report.published
    assert desk.shown == {"a"}
    assert "left as it was" in format_publish_report(report)


def test_retailer_that_has_never_run(desk: Desk) -> None:
    assert only(desk.publish()).problems == ("no run yet",)


@pytest.mark.parametrize("folder", ["state", "frames", "reports"])
def test_damaged_run_files_fall_back_to_accepted_frames(desk: Desk, folder: str) -> None:
    desk.save_run(ASDA, "a")
    desk.publish()
    (path,) = (desk.data / folder).glob("asda.*")
    path.write_text("{broken\n{broken\n", encoding="utf-8")
    result = only(desk.publish())
    assert not result.accepted
    assert "unreadable" in result.problems[0]
    assert desk.shown == {"a"}


def test_damaged_accepted_frames_do_not_stop_other_retailers(desk: Desk) -> None:
    desk.save_run(ASDA, "a")
    desk.save_run(DIRECT, "b")
    desk.publish(ASDA, DIRECT)
    path = desk.data / "accepted" / "asda.jsonl"
    path.write_text("{broken\n{broken\n", encoding="utf-8")
    asda, direct = desk.publish(ASDA, DIRECT).retailers
    assert (asda.accepted, direct.accepted) == (False, True)
    assert desk.shown == {"b"}


# The command


@pytest.fixture
def recent(desk: Desk) -> Desk:
    desk.now = datetime.now(UTC)
    desk.save_run(ASDA, "a")
    desk.save_run(DIRECT, "b")
    return desk


def approve_only(
    monkeypatch: pytest.MonkeyPatch, *approved: Retailer, photos: Collection[Retailer] = ()
) -> None:
    """Replace the committed approvals, so these tests do not change with them."""
    retailers = {
        name: item.model_copy(
            update={
                "approval": "approved" if name in approved else "prototype",
                "photos": name in photos,
            }
        )
        for name, item in CONFIG.retailers.items()
    }
    monkeypatch.setattr("glasses_finder.cli.load_config", lambda: Config(retailers=retailers))


def test_command_refuses_unapproved_retailers(
    recent: Desk, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    approve_only(monkeypatch)
    assert main(["publish", "--data", str(recent.data)]) == 1
    assert "No retailer is approved" in capsys.readouterr().err
    assert not (recent.data / "catalogue").exists()


def test_private_build_is_kept_apart(recent: Desk, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["publish", "--data", str(recent.data), "--include-prototypes"]) == 0
    output = capsys.readouterr().out
    assert "asda: accepted, 1 of 1 frames searchable" in output
    assert "Secret" not in output
    assert (recent.data / "catalogue-private" / "manifest.json").exists()
    assert not (recent.data / "catalogue").exists()


def test_command_publishes_only_approved_retailers(
    recent: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    approve_only(monkeypatch, ASDA)
    assert main(["publish", "--data", str(recent.data), "--output", str(recent.output)]) == 0
    assert recent.shown == {"a"}


def test_command_fails_when_there_is_nothing_to_show(tmp_path: Path) -> None:
    assert main(["publish", "--data", str(tmp_path), "--include-prototypes"]) == 1


def photos_in(folder: Path) -> dict[str, str | None]:
    return {
        frame["id"].split(":")[0]: frame["image_url"]
        for path in folder.glob("*.*.json")
        for frame in json.loads(path.read_text(encoding="utf-8"))["frames"]
    }


def test_photos_appear_privately_but_publicly_only_when_allowed(
    desk: Desk, monkeypatch: pytest.MonkeyPatch
) -> None:
    desk.now = datetime.now(UTC)
    photo = "https://images.example.com/a.jpg"
    desk.save_run(ASDA, "a", frame={"image_url": photo})
    desk.save_run(DIRECT, "b", frame={"image_url": photo})
    data = str(desk.data)

    approve_only(monkeypatch, ASDA, DIRECT)
    assert main(["publish", "--data", data, "--include-prototypes"]) == 0
    assert photos_in(desk.data / "catalogue-private") == {"asda": photo, "direct_sight": photo}
    assert main(["publish", "--data", data]) == 0
    assert photos_in(desk.data / "catalogue") == {"asda": None, "direct_sight": None}

    approve_only(monkeypatch, ASDA, DIRECT, photos=[DIRECT])
    assert main(["publish", "--data", data]) == 0
    assert photos_in(desk.data / "catalogue") == {"asda": None, "direct_sight": photo}
