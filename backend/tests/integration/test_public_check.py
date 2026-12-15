"""The last check before upload, run on catalogues built by the real code."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from glasses_finder.cli import main
from glasses_finder.config import Config, load_config
from glasses_finder.enums import Retailer
from glasses_finder.models import RETAILER_HOSTS, FrameRecord
from glasses_finder.publish.catalogue import build_catalogue, write_catalogue
from glasses_finder.publish.public_check import find_public_problems

NOW = datetime(2026, 12, 14, tzinfo=UTC)
ASDA, DIRECT = Retailer.ASDA, Retailer.DIRECT_SIGHT


PHOTO = "https://images.example.com/1.jpg"


def record(retailer: Retailer) -> FrameRecord:
    return FrameRecord.model_validate(
        {
            "retailer": retailer,
            "retailer_sku": "1",
            "url": f"https://{RETAILER_HOSTS[retailer]}/1",
            "name": "Secret",
            "audience": "adult",
            "gender": "men",
            "lens_mm_raw": "53",
            "bridge_mm_raw": "17",
            "size_source": "page",
            "price_pence": 5_000,
            "availability": "in_stock",
            "image_url": PHOTO,
            "first_seen": NOW,
            "last_seen": NOW,
            "last_verified": NOW,
        }
    )


def build(directory: Path, *retailers: Retailer, photos: tuple[Retailer, ...] = ()) -> Path:
    names = {retailer: retailer.value for retailer in retailers}
    records = {item: [record(item)] for item in retailers}
    catalogue = build_catalogue(records, names, NOW, photos=photos)
    write_catalogue(directory, catalogue)
    return directory


@pytest.fixture
def site(tmp_path: Path) -> Path:
    return build(tmp_path / "data", DIRECT)


def frames_file(site: Path) -> Path:
    return next(site.glob("men.*.json"))


def edit_manifest(site: Path, **changes: Any) -> None:
    path = site / "manifest.json"
    path.write_text(json.dumps(json.loads(path.read_text("utf-8")) | changes), "utf-8")


def replace_frames(site: Path, **changes: Any) -> None:
    """Swap in a file whose name and contents agree, so only the frames are wrong."""
    old = frames_file(site)
    values = json.loads(old.read_text("utf-8"))
    values["frames"][0] |= changes
    contents = json.dumps(values).encode()
    name = f"men.{hashlib.sha256(contents).hexdigest()[:12]}.json"
    manifest = site / "manifest.json"
    manifest.write_text(manifest.read_text("utf-8").replace(old.name, name), "utf-8")
    old.unlink()
    (site / name).write_bytes(contents)


def test_approved_data_passes(site: Path) -> None:
    assert find_public_problems(site, [DIRECT, ASDA]) == []


def test_unapproved_retailer_is_refused(tmp_path: Path) -> None:
    site = build(tmp_path, ASDA, DIRECT)
    assert find_public_problems(site, [DIRECT]) == ["not approved for publishing: asda"]


def test_frames_are_checked_even_if_the_manifest_hides_the_retailer(site: Path) -> None:
    replace_frames(site, retailer="asda", url=f"https://{RETAILER_HOSTS[ASDA]}/1")
    assert find_public_problems(site, [DIRECT]) == ["not approved for publishing: asda"]


def test_photos_need_their_own_approval(tmp_path: Path) -> None:
    site = build(tmp_path, DIRECT, photos=(DIRECT,))
    assert find_public_problems(site, [DIRECT]) == [
        "photos not approved for publishing: direct_sight"
    ]
    assert find_public_problems(site, [DIRECT], [DIRECT]) == []


def test_links_must_match_the_retailer(site: Path) -> None:
    replace_frames(site, url="https://example.com/1")
    (problem,) = find_public_problems(site, [DIRECT])
    assert "1 links to the wrong website" in problem


@pytest.mark.parametrize("name", ["men.000000000000.json", "nested/asda.jsonl"])
def test_leftover_files_are_refused(site: Path, name: str) -> None:
    (site / name).parent.mkdir(exist_ok=True)
    (site / name).write_text("{}", "utf-8")
    assert find_public_problems(site, [DIRECT]) == ["1 unexpected files"]


def test_changed_file_is_refused(site: Path) -> None:
    path = frames_file(site)
    path.write_bytes(path.read_bytes() + b"\n")
    (problem,) = find_public_problems(site, [DIRECT])
    assert "does not match its name" in problem


def test_wrong_count_is_refused(site: Path) -> None:
    groups = json.loads((site / "manifest.json").read_text("utf-8"))["groups"]
    groups["men"]["files"][0]["count"] = 2
    edit_manifest(site, groups=groups)
    (problem,) = find_public_problems(site, [DIRECT])
    assert "has 1 frames, not 2" in problem


def test_missing_file_is_refused(site: Path) -> None:
    frames_file(site).unlink()
    (problem,) = find_public_problems(site, [DIRECT])
    assert "is missing or damaged" in problem


def test_empty_catalogue_is_refused(site: Path) -> None:
    frames_file(site).unlink()
    edit_manifest(site, groups={})
    assert find_public_problems(site, [DIRECT]) == ["the catalogue is empty"]


@pytest.mark.parametrize("contents", [None, "{"])
def test_unreadable_manifest_is_refused(site: Path, contents: str | None) -> None:
    (site / "manifest.json").unlink()
    if contents is not None:
        (site / "manifest.json").write_text(contents, "utf-8")
    assert find_public_problems(site, [DIRECT]) == ["manifest.json is missing or damaged"]


def test_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    retailers = {
        name: item.model_copy(update={"approval": "approved" if name is DIRECT else "prototype"})
        for name, item in load_config().retailers.items()
    }
    monkeypatch.setattr("glasses_finder.cli.load_config", lambda: Config(retailers=retailers))
    assert main(["check-public", str(build(tmp_path / "public", DIRECT))]) == 0
    assert "Safe to publish" in capsys.readouterr().out
    assert main(["check-public", str(build(tmp_path / "private", ASDA, DIRECT))]) == 1
    captured = capsys.readouterr()
    assert "not approved for publishing: asda" in captured.err
    assert "Secret" not in captured.out + captured.err


def test_no_retailer_photos_are_public_yet() -> None:
    assert load_config().public_photo_retailers == ()


def test_switched_off_retailers_are_never_public() -> None:
    public = set(load_config().public_retailers)
    assert public == {
        Retailer.VISION_EXPRESS,
        Retailer.DIRECT_SIGHT,
        Retailer.FEEL_GOOD_CONTACTS,
    }
