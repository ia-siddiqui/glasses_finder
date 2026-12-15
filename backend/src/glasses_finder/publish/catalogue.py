"""Build the files the website downloads.

Each search group gets one file, or several split by lens width if it grows too
large. File names contain a hash of the contents, so browsers can keep a file for
ever and still get new data as soon as the manifest points somewhere else.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from glasses_finder.enums import Availability, CatalogueGroup, Retailer
from glasses_finder.models import (
    SCHEMA_VERSION,
    CatalogueFile,
    CatalogueFrame,
    FrameRecord,
    Manifest,
    ManifestFile,
    ManifestGroup,
    ManifestRetailer,
)
from glasses_finder.storage.state import write_atomic

MAX_FILE_BYTES = 10 * 1024 * 1024
MANIFEST_NAME = "manifest.json"
_CATALOGUE_FILE = re.compile(r"(?:men|women|kids)(?:-[0-9]+)?\.[0-9a-f]{12}\.json")


@dataclass(frozen=True, slots=True)
class Catalogue:
    manifest: Manifest
    files: dict[str, str]  # name to contents


def is_searchable(record: FrameRecord) -> bool:
    """Whether any search can show this frame."""
    return record.availability is not Availability.OUT_OF_STOCK and bool(record.catalogue_groups)


def _size(text: str) -> int:
    return len(text.encode("utf-8"))


def _split(
    group: CatalogueGroup, frames: Sequence[CatalogueFrame], max_bytes: int
) -> list[list[CatalogueFrame]]:
    """Divide frames, already ordered by lens width, into parts that fit in a file."""
    room = max_bytes - _size(_render(group, []))
    parts: list[list[CatalogueFrame]] = [[]]
    used = 0
    for frame in frames:
        # One extra byte for the comma between frames.
        size = _size(frame.model_dump_json()) + 1
        if parts[-1] and used + size > room:
            parts.append([])
            used = 0
        parts[-1].append(frame)
        used += size
    return parts


def _render(group: CatalogueGroup, frames: Sequence[CatalogueFrame]) -> str:
    return CatalogueFile(
        schema_version=SCHEMA_VERSION, group=group, frames=tuple(frames)
    ).model_dump_json()


def _limits(values: Iterable[int]) -> tuple[int, int]:
    found = list(values)
    return min(found), max(found)


def build_catalogue(
    records: Mapping[Retailer, Sequence[FrameRecord]],
    names: Mapping[Retailer, str],
    now: datetime,
    *,
    photos: Collection[Retailer] = (),
    max_bytes: int = MAX_FILE_BYTES,
) -> Catalogue:
    """Group frames by who they are for. The same frames always give the same files.

    Photo addresses are only kept for the retailers in ``photos``.
    """
    groups: dict[CatalogueGroup, list[CatalogueFrame]] = {}
    retailers = []
    for retailer in sorted(records):
        searchable = [record for record in records[retailer] if is_searchable(record)]
        if not searchable:
            continue
        retailers.append(
            ManifestRetailer(
                id=retailer,
                name=names[retailer],
                updated_at=max(record.last_verified for record in searchable),
            )
        )
        for record in searchable:
            frame = CatalogueFrame.from_record(record, with_photo=retailer in photos)
            for group in record.catalogue_groups:
                groups.setdefault(group, []).append(frame)

    files: dict[str, str] = {}
    manifest_groups: dict[CatalogueGroup, ManifestGroup] = {}
    for group in CatalogueGroup:
        if group not in groups:
            continue
        frames = sorted(groups[group], key=lambda item: (item.lens_mm, item.bridge_mm, item.id))
        parts = _split(group, frames, max_bytes)
        entries = []
        for number, part in enumerate(parts, start=1):
            contents = _render(group, part)
            digest = hashlib.sha256(contents.encode("utf-8")).hexdigest()[:12]
            suffix = f"-{number}" if len(parts) > 1 else ""
            name = f"{group.value}{suffix}.{digest}.json"
            files[name] = contents
            lens = _limits(frame.lens_mm for frame in part)
            entries.append(ManifestFile(path=name, lens=lens, count=len(part)))
        manifest_groups[group] = ManifestGroup(
            lens=_limits(frame.lens_mm for frame in frames),
            bridge=_limits(frame.bridge_mm for frame in frames),
            files=tuple(entries),
        )
    manifest = Manifest(
        schema_version=SCHEMA_VERSION,
        generated_at=now,
        retailers=tuple(retailers),
        groups=manifest_groups,
    )
    return Catalogue(manifest, files)


def write_catalogue(directory: Path, catalogue: Catalogue) -> None:
    """Save the files, then the manifest that points to them, then remove old files.

    In this order the manifest never names a file that is missing.
    """
    for name, contents in catalogue.files.items():
        if not (directory / name).exists():
            write_atomic(directory / name, contents)
    write_atomic(directory / MANIFEST_NAME, catalogue.manifest.model_dump_json(indent=2) + "\n")
    for path in directory.iterdir():
        if _CATALOGUE_FILE.fullmatch(path.name) and path.name not in catalogue.files:
            path.unlink()
