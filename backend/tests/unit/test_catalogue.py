from __future__ import annotations

import hashlib
import itertools
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from glasses_finder.enums import CatalogueGroup, Retailer
from glasses_finder.models import RETAILER_HOSTS, FrameRecord
from glasses_finder.publish.catalogue import (
    MAX_FILE_BYTES,
    Catalogue,
    build_catalogue,
    write_catalogue,
)
from glasses_finder.schemas import render_schemas

NOW = datetime(2026, 12, 12, 9, tzinfo=UTC)
NAMES = {Retailer.ASDA: "Asda Opticians", Retailer.SCRIVENS: "Scrivens"}


def frame(sku: str, **changes: Any) -> FrameRecord:
    values: dict[str, Any] = {
        "retailer": "asda",
        "retailer_sku": sku,
        "name": f"Frame {sku} £",
        "audience": "adult",
        "gender": "men",
        "lens_mm_raw": "53",
        "bridge_mm_raw": "17",
        "size_source": "page",
        "price_pence": 5_000,
        "availability": "in_stock",
        "first_seen": NOW,
        "last_seen": NOW,
        "last_verified": NOW,
    } | changes
    host = RETAILER_HOSTS[Retailer(values["retailer"])]
    return FrameRecord.model_validate({"url": f"https://{host}/{sku}"} | values)


def build(*records: FrameRecord, max_bytes: int = MAX_FILE_BYTES) -> Catalogue:
    by_retailer: dict[Retailer, list[FrameRecord]] = {}
    for record in records:
        by_retailer.setdefault(record.retailer, []).append(record)
    return build_catalogue(by_retailer, NAMES, NOW, max_bytes=max_bytes)


def ids(catalogue: Catalogue, group: CatalogueGroup) -> list[str]:
    """Frame names in the order a browser would read them, checking each file."""
    found = []
    for entry in catalogue.manifest.groups[group].files:
        contents = json.loads(catalogue.files[entry.path])
        assert contents["group"] == group
        assert entry.count == len(contents["frames"])
        lenses = [item["lens_mm"] for item in contents["frames"]]
        assert entry.lens == (min(lenses), max(lenses))
        found += [item["id"].split(":")[1] for item in contents["frames"]]
    return found


def test_frames_go_to_the_right_groups() -> None:
    catalogue = build(
        frame("him"),
        frame("her", gender="women"),
        frame("both", gender="unisex"),
        frame("child", audience="kids", gender="unknown"),
        frame("unclear", gender="unknown"),
        frame("sold", availability="out_of_stock"),
        frame("branch", availability="in_store_only"),
    )
    assert ids(catalogue, CatalogueGroup.MEN) == ["both", "branch", "him"]
    assert ids(catalogue, CatalogueGroup.WOMEN) == ["both", "her"]
    assert ids(catalogue, CatalogueGroup.KIDS) == ["child"]


def test_limits_cover_the_rounded_sizes() -> None:
    catalogue = build(
        frame("a", lens_mm_raw="49.5", bridge_mm_raw="21"),
        frame("b", lens_mm_raw="57.4", bridge_mm_raw="15.5"),
    )
    group = catalogue.manifest.groups[CatalogueGroup.MEN]
    assert (group.lens, group.bridge) == ((50, 57), (16, 21))
    assert set(catalogue.manifest.groups) == {CatalogueGroup.MEN}


def test_frames_are_ordered_by_size() -> None:
    catalogue = build(
        frame("c", lens_mm_raw="55"),
        frame("b", lens_mm_raw="52", bridge_mm_raw="18"),
        frame("a", lens_mm_raw="52", bridge_mm_raw="16"),
    )
    assert ids(catalogue, CatalogueGroup.MEN) == ["a", "b", "c"]


def test_the_same_frames_give_the_same_files_in_any_order() -> None:
    records = [frame(str(number), lens_mm_raw=str(45 + number)) for number in range(9)]
    first, second = build(*records), build(*reversed(records))
    assert first == second
    changed = build(*records[:-1], frame("8", lens_mm_raw="53", price_pence=1))
    assert set(changed.files).isdisjoint(first.files)


def test_file_names_contain_the_hash_of_the_saved_bytes(tmp_path: Path) -> None:
    write_catalogue(tmp_path, build(frame("a")))
    (path,) = tmp_path.glob("men.*.json")
    assert path.name.split(".")[1] == hashlib.sha256(path.read_bytes()).hexdigest()[:12]


def test_large_groups_are_split_by_lens_width() -> None:
    records = [frame(f"{number:02}", lens_mm_raw=str(40 + number)) for number in range(20)]
    limit = 1_500
    catalogue = build(*records, max_bytes=limit)
    entries = catalogue.manifest.groups[CatalogueGroup.MEN].files

    assert len(entries) > 2
    assert [entry.path.split(".")[0] for entry in entries] == [
        f"men-{number}" for number in range(1, len(entries) + 1)
    ]
    assert all(len(contents.encode()) <= limit for contents in catalogue.files.values())
    assert ids(catalogue, CatalogueGroup.MEN) == [record.retailer_sku for record in records]
    assert all(left.lens[1] < right.lens[0] for left, right in itertools.pairwise(entries))


def test_split_happens_only_past_the_limit() -> None:
    records = [frame("a"), frame("b")]
    (contents,) = build(*records).files.values()
    # The size estimate counts one comma that is not written.
    exact = len(contents.encode()) + 1
    assert len(build(*records, max_bytes=exact).files) == 1
    assert len(build(*records, max_bytes=exact - 1).files) == 2


def test_manifest_lists_only_retailers_with_something_to_show() -> None:
    older = NOW - timedelta(days=2)
    catalogue = build(
        frame("a", first_seen=older, last_verified=older),
        frame("b"),
        frame("c", retailer="scrivens", gender="unknown"),
    )
    (retailer,) = catalogue.manifest.retailers
    assert (retailer.id, retailer.name, retailer.updated_at) == (
        Retailer.ASDA,
        "Asda Opticians",
        NOW,
    )


def test_no_frames_give_no_files() -> None:
    assert build().files == {}
    assert build(frame("a", availability="out_of_stock")).files == {}


def test_output_matches_the_published_contracts(tmp_path: Path) -> None:
    catalogue = build(frame("a"), frame("b", audience="kids", gender="unknown"))
    write_catalogue(tmp_path, catalogue)
    schemas = {name: json.loads(text) for name, text in render_schemas().items()}
    for path in tmp_path.iterdir():
        kind = "manifest" if path.name == "manifest.json" else "catalogue"
        contents = json.loads(path.read_text(encoding="utf-8"))
        jsonschema.validate(contents, schemas[f"{kind}.schema.json"])


def test_writing_replaces_old_files_and_leaves_others(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("keep", encoding="utf-8")
    write_catalogue(tmp_path, build(frame("a"), frame("w", gender="women")))
    women = next(tmp_path.glob("women.*"))
    unchanged_since = women.stat().st_mtime_ns

    catalogue = build(frame("b"), frame("w", gender="women"))
    write_catalogue(tmp_path, catalogue)
    assert {path.name for path in tmp_path.iterdir()} == {
        "notes.txt",
        "manifest.json",
        *catalogue.files,
    }
    assert women.stat().st_mtime_ns == unchanged_since


def test_interrupted_write_keeps_the_old_catalogue_usable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = build(frame("a"))
    write_catalogue(tmp_path, old)

    def fail(path: Path, contents: str) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("glasses_finder.publish.catalogue.write_atomic", fail)
    with pytest.raises(OSError, match="disk full"):
        write_catalogue(tmp_path, build(frame("b")))
    manifest = json.loads((tmp_path / "manifest.json").read_text(encoding="utf-8"))
    assert (tmp_path / manifest["groups"]["men"]["files"][0]["path"]).exists()


def test_photos_are_kept_only_for_the_chosen_retailers() -> None:
    photo = "https://images.example.com/a.jpg"
    records = {
        Retailer.ASDA: [frame("a", image_url=photo)],
        Retailer.SCRIVENS: [frame("s", retailer="scrivens", image_url=photo)],
    }
    shown = build_catalogue(records, NAMES, NOW, photos=[Retailer.ASDA])
    (contents,) = (json.loads(text) for text in shown.files.values())
    photos = {item["retailer"]: item["image_url"] for item in contents["frames"]}
    assert photos == {"asda": photo, "scrivens": None}
    hidden = build_catalogue(records, NAMES, NOW)
    assert photo not in "".join(hidden.files.values())
