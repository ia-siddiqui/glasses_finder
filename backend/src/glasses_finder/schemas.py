"""Generate the JSON schemas that define the catalogue format for the website."""

from __future__ import annotations

import json
from pathlib import Path

from pydantic import BaseModel

from glasses_finder.models import CatalogueFile, Manifest

# src/glasses_finder/schemas.py -> repository root, for the editable project install.
DEFAULT_CONTRACTS_DIR = Path(__file__).resolve().parents[3] / "contracts"

_CONTRACTS: dict[str, type[BaseModel]] = {
    "catalogue.schema.json": CatalogueFile,
    "manifest.schema.json": Manifest,
}


def render_schemas() -> dict[str, str]:
    """Return each contract's file name and exact expected contents."""
    return {
        name: json.dumps(
            {
                "$schema": "https://json-schema.org/draft/2020-12/schema",
                **model.model_json_schema(mode="serialization"),
            },
            indent=2,
            ensure_ascii=False,
        )
        + "\n"
        for name, model in _CONTRACTS.items()
    }


def write_schemas(directory: Path) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    for name, contents in render_schemas().items():
        (directory / name).write_text(contents, encoding="utf-8", newline="\n")


def outdated_schemas(directory: Path) -> list[str]:
    """Name the contracts that are missing or differ from the current models."""
    return [
        name
        for name, contents in render_schemas().items()
        if not (directory / name).is_file()
        or (directory / name).read_text(encoding="utf-8") != contents
    ]
