"""Save and load one retailer's crawl state and frames as JSON Lines files.

One record per line, in a fixed order, keeps the daily Git changes small.
"""

from __future__ import annotations

import os
import tempfile
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ValidationError

from glasses_finder.crawl.scheduler import UrlState
from glasses_finder.enums import Retailer
from glasses_finder.models import FrameRecord

# A few damaged lines are skipped. More than this share means something is wrong
# with the file or the code, and saving over it would destroy good data.
MAX_CORRUPT_SHARE = 0.05


class StorageError(Exception):
    """Stored data is too damaged to use safely."""


@dataclass(frozen=True, slots=True)
class Loaded[T]:
    records: dict[str, T]
    corrupt_lines: tuple[int, ...]


def write_atomic(path: Path, contents: str) -> None:
    """Replace a file in one step, so a crash leaves the old or the new version."""
    path.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    temporary = Path(name)
    try:
        with os.fdopen(handle, "w", encoding="utf-8", newline="\n") as file:
            file.write(contents)
            file.flush()
            os.fsync(file.fileno())
        temporary.replace(path)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise


def _load[T: BaseModel](path: Path, model: type[T], key: Callable[[T], str]) -> Loaded[T]:
    if not path.exists():
        return Loaded({}, ())
    records: dict[str, T] = {}
    corrupt: list[int] = []
    lines = path.read_bytes().split(b"\n")
    total = 0
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        total += 1
        try:
            record = model.model_validate_json(line)
        except ValidationError:
            corrupt.append(number)
            continue
        records[key(record)] = record
    if len(corrupt) > max(1, total * MAX_CORRUPT_SHARE) or (total and not records):
        raise StorageError(f"{path.name}: {len(corrupt)} of {total} lines are unreadable")
    return Loaded(records, tuple(corrupt))


def _save[T: BaseModel](path: Path, records: Iterable[T], key: Callable[[T], str]) -> None:
    ordered = sorted(records, key=key)
    write_atomic(path, "".join(f"{record.model_dump_json()}\n" for record in ordered))


def _state_key(item: UrlState) -> str:
    return item.url


def _frame_key(frame: FrameRecord) -> str:
    return frame.id


class RetailerStore:
    """The stored files of one retailer, inside the private data directory."""

    def __init__(self, root: Path, retailer: Retailer) -> None:
        self._state_path = root / "state" / f"{retailer.value}.jsonl"
        self._frames_path = root / "frames" / f"{retailer.value}.jsonl"
        self._accepted_path = root / "accepted" / f"{retailer.value}.jsonl"
        self._report_path = root / "reports" / f"{retailer.value}.json"

    def load_state(self) -> Loaded[UrlState]:
        return _load(self._state_path, UrlState, _state_key)

    def save_state(self, items: Iterable[UrlState]) -> None:
        _save(self._state_path, items, _state_key)

    def load_frames(self) -> Loaded[FrameRecord]:
        return _load(self._frames_path, FrameRecord, _frame_key)

    def save_frames(self, frames: Iterable[FrameRecord]) -> None:
        _save(self._frames_path, frames, _frame_key)

    def load_accepted(self) -> Loaded[FrameRecord]:
        """Frames from the last run that passed the quality checks."""
        return _load(self._accepted_path, FrameRecord, _frame_key)

    def save_accepted(self, frames: Iterable[FrameRecord]) -> None:
        _save(self._accepted_path, frames, _frame_key)

    def load_report[T: BaseModel](self, model: type[T]) -> T | None:
        if not self._report_path.exists():
            return None
        try:
            return model.model_validate_json(self._report_path.read_bytes())
        except ValidationError as error:
            raise StorageError(f"{self._report_path.name}: unreadable report") from error

    def save_report(self, report: BaseModel) -> None:
        write_atomic(self._report_path, report.model_dump_json(indent=2) + "\n")
