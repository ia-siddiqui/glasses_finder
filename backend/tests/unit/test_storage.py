from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from glasses_finder.crawl.scheduler import UrlState
from glasses_finder.enums import Retailer
from glasses_finder.models import FrameRecord
from glasses_finder.storage.state import RetailerStore, StorageError, write_atomic

NOW = datetime(2026, 12, 12, 3, 0, tzinfo=UTC)


def url_state(url: str) -> UrlState:
    return UrlState(url=url, first_seen=NOW, last_seen=NOW, next_fetch_at=NOW)


def frame(sku: str) -> FrameRecord:
    return FrameRecord.model_validate(
        {
            "retailer": "asda",
            "retailer_sku": sku,
            "url": f"https://opticians.asda.com/glasses/details/{sku}",
            # Some tools treat U+2028 as a line break, which would split the record.
            "name": "Frame \u2028 £ name",
            "audience": "adult",
            "gender": "men",
            "lens_mm_raw": "53.5",
            "bridge_mm_raw": "17",
            "size_source": "page",
            "price_pence": 5_000,
            "availability": "in_stock",
            "first_seen": NOW,
            "last_seen": NOW,
            "last_verified": NOW,
        }
    )


@pytest.fixture
def store(tmp_path: Path) -> RetailerStore:
    return RetailerStore(tmp_path, Retailer.ASDA)


def test_a_new_retailer_starts_empty(store: RetailerStore) -> None:
    assert store.load_state().records == {}
    assert store.load_frames().records == {}


def test_saved_records_load_unchanged(store: RetailerStore) -> None:
    store.save_state([url_state("b"), url_state("a")])
    store.save_frames([frame("2"), frame("1")])
    assert store.load_state().records == {"a": url_state("a"), "b": url_state("b")}
    assert list(store.load_frames().records.values()) == [frame("1"), frame("2")]


def test_files_do_not_depend_on_record_order(store: RetailerStore, tmp_path: Path) -> None:
    path = tmp_path / "state" / "asda.jsonl"
    store.save_state([url_state("b"), url_state("a")])
    first = path.read_bytes()
    store.save_state([url_state("a"), url_state("b")])
    assert path.read_bytes() == first
    assert b"\r" not in first


def test_a_few_damaged_lines_are_skipped_and_reported(store: RetailerStore, tmp_path: Path) -> None:
    store.save_state(url_state(str(number)) for number in range(3))
    path = tmp_path / "state" / "asda.jsonl"
    lines = path.read_text(encoding="utf-8").splitlines()
    path.write_text("\n".join([lines[0], lines[1][:20], "", lines[2]]), encoding="utf-8")
    loaded = store.load_state()
    assert list(loaded.records) == ["0", "2"]
    assert loaded.corrupt_lines == (2,)


@pytest.mark.parametrize("contents", ["{}\n", "{}\n{}\n{}\n", "\xff\xfe\n"])
def test_mostly_damaged_files_are_refused(
    store: RetailerStore, tmp_path: Path, contents: str
) -> None:
    path = tmp_path / "state" / "asda.jsonl"
    path.parent.mkdir()
    path.write_text(contents, encoding="latin-1")
    with pytest.raises(StorageError, match=r"asda\.jsonl"):
        store.load_state()


def test_an_interrupted_save_keeps_the_old_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "data.jsonl"
    write_atomic(path, "old")

    def fail(_: int) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("glasses_finder.storage.state.os.fsync", fail)
    with pytest.raises(OSError, match="disk full"):
        write_atomic(path, "new")
    assert path.read_text(encoding="utf-8") == "old"
    assert list(tmp_path.iterdir()) == [path]
