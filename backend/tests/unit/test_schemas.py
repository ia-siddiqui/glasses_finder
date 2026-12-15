from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator

from glasses_finder.cli import main
from glasses_finder.models import CatalogueFile, Manifest
from glasses_finder.schemas import DEFAULT_CONTRACTS_DIR, outdated_schemas, render_schemas

CATALOGUE: dict[str, Any] = {
    "schema_version": 1,
    "group": "men",
    "frames": [
        {
            "id": "asda:889214485762:53-17",
            "retailer": "asda",
            "name": "Adidas Sport SP5072",
            "brand": None,
            "colours": ["Black"],
            "gender": "men",
            "lens_mm": 53,
            "bridge_mm": 17,
            "arm_mm": 145,
            "price_pence": 13_000,
            "availability": "in_store_only",
            "url": "https://opticians.asda.com/glasses/details/adidas-sport-sp5072-black-53-17",
            "image_url": "https://images.example.com/frame.jpg?w=400",
        }
    ],
}
MANIFEST: dict[str, Any] = {
    "schema_version": 1,
    "generated_at": "2026-12-12T09:00:00Z",
    "retailers": [
        {"id": "asda", "name": "Asda Opticians", "updated_at": "2026-12-12T09:00:00Z"},
    ],
    "groups": {
        "men": {
            "lens": [44, 60],
            "bridge": [14, 24],
            "files": [{"path": "men.0123456789ab.json", "lens": [44, 60], "count": 1}],
        }
    },
}


def validator(name: str) -> Draft202012Validator:
    schema = json.loads(render_schemas()[name])
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def test_committed_schemas_match_the_models() -> None:
    assert outdated_schemas(DEFAULT_CONTRACTS_DIR) == []


def test_model_output_satisfies_the_schemas() -> None:
    catalogue = CatalogueFile.model_validate(CATALOGUE).model_dump(mode="json")
    manifest = Manifest.model_validate(MANIFEST).model_dump(mode="json")

    assert catalogue == CATALOGUE
    validator("catalogue.schema.json").validate(catalogue)
    validator("manifest.schema.json").validate(manifest)


@pytest.mark.parametrize(
    "change",
    [
        {"lens_mm": 53.5},
        {"lens_mm": 90},
        {"availability": "out_of_stock"},
        {"url": "http://opticians.asda.com/"},
        {"lens_mm_raw": "53.2"},
    ],
)
def test_catalogue_schema_rejects_invalid_frames(change: dict[str, Any]) -> None:
    broken = CATALOGUE | {"frames": [CATALOGUE["frames"][0] | change]}
    assert not validator("catalogue.schema.json").is_valid(broken)


def test_schemas_command_writes_then_detects_changes(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    directory = tmp_path / "contracts"
    check = ["schemas", "--check", "--directory", str(directory)]

    assert main(check) == 1
    assert "catalogue.schema.json, manifest.schema.json" in capsys.readouterr().err

    assert main(["schemas", "--directory", str(directory)]) == 0
    assert main(check) == 0

    (directory / "manifest.schema.json").write_text("{}", encoding="utf-8")
    assert main(check) == 1
    assert "catalogue" not in capsys.readouterr().err
