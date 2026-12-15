"""Check the website's data just before it is uploaded.

This reads the finished files again instead of trusting how they were built. A private
catalogue copied into the website by mistake is then refused.
"""

from __future__ import annotations

import hashlib
from collections.abc import Collection
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import ValidationError

from glasses_finder.enums import Retailer
from glasses_finder.models import RETAILER_HOSTS, CatalogueFile, Manifest
from glasses_finder.publish.catalogue import MANIFEST_NAME


def find_public_problems(
    directory: Path, allowed: Collection[Retailer], photos: Collection[Retailer] = ()
) -> list[str]:
    """Return every reason not to upload ``directory``. An empty list means it is safe.

    The reasons appear in public logs, so they never quote a frame.
    """
    try:
        manifest = Manifest.model_validate_json((directory / MANIFEST_NAME).read_bytes())
    except (OSError, ValidationError):
        return [f"{MANIFEST_NAME} is missing or damaged"]

    problems = []
    if not manifest.groups:
        problems.append("the catalogue is empty")
    found = {item.id for item in manifest.retailers}
    with_photos: set[Retailer] = set()
    listed = {file.path: file for group in manifest.groups.values() for file in group.files}

    on_disk = {
        path.relative_to(directory).as_posix() for path in directory.rglob("*") if path.is_file()
    }
    unlisted = on_disk - set(listed) - {MANIFEST_NAME}
    if unlisted:
        problems.append(f"{len(unlisted)} unexpected files")

    for name, entry in sorted(listed.items()):
        try:
            contents = (directory / name).read_bytes()
            frames = CatalogueFile.model_validate_json(contents).frames
        except (OSError, ValidationError):
            problems.append(f"{name} is missing or damaged")
            continue
        if hashlib.sha256(contents).hexdigest()[:12] != name.split(".")[1]:
            problems.append(f"{name} does not match its name")
        if len(frames) != entry.count:
            problems.append(f"{name} has {len(frames)} frames, not {entry.count}")
        found.update(frame.retailer for frame in frames)
        with_photos.update(frame.retailer for frame in frames if frame.image_url is not None)
        misplaced = sum(
            urlsplit(frame.url).netloc != RETAILER_HOSTS[frame.retailer] for frame in frames
        )
        if misplaced:
            problems.append(f"{name} has {misplaced} links to the wrong website")

    not_allowed = sorted(found - set(allowed))
    if not_allowed:
        problems.append(f"not approved for publishing: {', '.join(not_allowed)}")
    photos_not_allowed = sorted(with_photos - set(photos))
    if photos_not_allowed:
        problems.append(f"photos not approved for publishing: {', '.join(photos_not_allowed)}")
    return problems
