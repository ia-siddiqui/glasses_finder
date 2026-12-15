from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st
from pydantic import ValidationError

from glasses_finder.enums import Audience, Availability, CatalogueGroup, Gender, Retailer
from glasses_finder.models import (
    RETAILER_HOSTS,
    CatalogueFrame,
    FrameRecord,
    Manifest,
)

SEEN = datetime(2026, 12, 12, 9, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)


def frame(**changes: Any) -> FrameRecord:
    values: dict[str, Any] = {
        "retailer": "vision_express",
        "retailer_sku": "889652440156",
        "url": "https://www.visionexpress.com/glasses/gucci-gg-002128/889652440156",
        "name": "Gucci GG 002128",
        "brand": "Gucci",
        "model": "GG 002128",
        "colours": ["Black"],
        "audience": "adult",
        "gender": "men",
        "lens_mm_raw": "54.5",
        "bridge_mm_raw": "16.4",
        "arm_mm_raw": "145",
        "size_source": "structured_data",
        "price_pence": 30_000,
        "availability": "in_stock",
        "first_seen": SEEN,
        "last_seen": SEEN,
        "last_verified": SEEN,
    }
    return FrameRecord.model_validate(values | changes)


def manifest(**changes: Any) -> Manifest:
    values: dict[str, Any] = {
        "schema_version": 1,
        "generated_at": SEEN,
        "retailers": [{"id": "asda", "name": "Asda Opticians", "updated_at": SEEN}],
        "groups": {
            "women": {
                "lens": [44, 60],
                "bridge": [14, 24],
                "files": [{"path": "women-1.0123456789ab.json", "lens": [44, 60], "count": 9}],
            }
        },
    }
    return Manifest.model_validate(values | changes)


def test_frame_keeps_raw_sizes_and_derives_rounded_ones() -> None:
    record = frame()

    assert (record.lens_mm_raw, record.bridge_mm_raw) == (Decimal("54.5"), Decimal("16.4"))
    assert (record.lens_mm, record.bridge_mm, record.arm_mm) == (55, 16, 145)
    assert record.id == "vision_express:889652440156:55-16"


def test_frame_survives_being_saved_and_loaded() -> None:
    record = frame()
    assert FrameRecord.model_validate_json(record.model_dump_json()) == record


def test_optional_details_can_be_missing() -> None:
    record = frame(brand=None, model=None, colours=[], arm_mm_raw=None)
    assert record.arm_mm is None
    assert record.group_key is None


@pytest.mark.parametrize(
    "field",
    [
        "retailer_sku",
        "name",
        "audience",
        "gender",
        "lens_mm_raw",
        "bridge_mm_raw",
        "price_pence",
        "availability",
    ],
)
def test_required_fields_cannot_be_missing(field: str) -> None:
    with pytest.raises(ValidationError, match=field):
        frame(**{field: None})


@pytest.mark.parametrize(
    "changes",
    [
        {"lens_mm_raw": "29.9"},
        {"lens_mm_raw": "75.1"},
        {"lens_mm_raw": "NaN"},
        {"bridge_mm_raw": "9.9"},
        {"bridge_mm_raw": "30.1"},
        # Lens and bridge read the wrong way round.
        {"lens_mm_raw": "16", "bridge_mm_raw": "54"},
        {"arm_mm_raw": "14.5"},
        {"price_pence": 0},
        {"price_pence": 300.0},
        {"price_pence": 500_001},
        {"name": "   "},
        {"retailer": "boots"},
        {"unexpected": "value"},
    ],
)
def test_frame_rejects_implausible_values(changes: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        frame(**changes)


@given(
    lens=st.decimals(min_value=0, max_value=200, places=2),
    bridge=st.decimals(min_value=0, max_value=200, places=2),
)
def test_accepted_frames_always_have_publishable_sizes(lens: Decimal, bridge: Decimal) -> None:
    valid = 30 <= lens <= 75 and 10 <= bridge <= 30
    if valid:
        CatalogueFrame.from_record(frame(lens_mm_raw=lens, bridge_mm_raw=bridge))
    else:
        with pytest.raises(ValidationError):
            frame(lens_mm_raw=lens, bridge_mm_raw=bridge)


@pytest.mark.parametrize(
    "url",
    [
        "http://www.visionexpress.com/glasses/a/1",
        "https://www.visionexpress.com.example.com/glasses/a/1",
        "https://opticians.asda.com/glasses/details/a",
        "https://www.visionexpress.com/glasses/a/1?utm_source=x",
        "https://www.visionexpress.com/glasses/a/1#size",
    ],
)
def test_frame_url_must_be_normalised_and_belong_to_its_retailer(url: str) -> None:
    with pytest.raises(ValidationError):
        frame(url=url)


def test_every_retailer_has_a_host() -> None:
    assert set(RETAILER_HOSTS) == set(Retailer)


@pytest.mark.parametrize("field", ["last_seen", "last_verified"])
def test_first_seen_cannot_be_later_than_other_dates(field: str) -> None:
    dates = {"first_seen": LATER, "last_seen": LATER, "last_verified": LATER, field: SEEN}
    with pytest.raises(ValidationError, match="first_seen is later"):
        frame(**dates)


def test_dates_need_a_time_zone() -> None:
    with pytest.raises(ValidationError, match="timezone"):
        frame(first_seen=datetime(2026, 12, 12))


def test_group_key_matches_the_same_frame_written_differently() -> None:
    assert frame().group_key == "gucci:gg002128:55-16"
    assert frame(brand="GUCCI", model="gg-002128").group_key == frame().group_key
    assert frame(lens_mm_raw="57").group_key != frame().group_key
    assert frame(model="--").group_key is None


@pytest.mark.parametrize(
    ("audience", "gender", "groups"),
    [
        (Audience.ADULT, Gender.MEN, (CatalogueGroup.MEN,)),
        (Audience.ADULT, Gender.WOMEN, (CatalogueGroup.WOMEN,)),
        (Audience.ADULT, Gender.UNISEX, (CatalogueGroup.MEN, CatalogueGroup.WOMEN)),
        (Audience.ADULT, Gender.UNKNOWN, ()),
        (Audience.KIDS, Gender.MEN, (CatalogueGroup.KIDS,)),
        (Audience.KIDS, Gender.UNKNOWN, (CatalogueGroup.KIDS,)),
    ],
)
def test_catalogue_groups(
    audience: Audience, gender: Gender, groups: tuple[CatalogueGroup, ...]
) -> None:
    assert frame(audience=audience, gender=gender).catalogue_groups == groups


def test_public_frame_contains_rounded_sizes_and_no_internal_fields() -> None:
    public = CatalogueFrame.from_record(frame()).model_dump(mode="json")

    assert (public["lens_mm"], public["bridge_mm"], public["arm_mm"]) == (55, 16, 145)
    assert not {"lens_mm_raw", "first_seen", "size_source"} & set(public)


def test_photos_are_only_published_when_asked() -> None:
    record = frame(image_url="https://grandvision-media.imgix.net/a.png")
    assert CatalogueFrame.from_record(record).image_url is None
    assert CatalogueFrame.from_record(record, with_photo=True).image_url == record.image_url


@pytest.mark.parametrize(
    "value", ["http://x.com/a.png", "https://x.com/a b.png", "https://x.com/'"]
)
def test_unsafe_photo_addresses_are_rejected(value: str) -> None:
    with pytest.raises(ValidationError):
        frame(image_url=value)


def test_out_of_stock_frames_cannot_be_published() -> None:
    with pytest.raises(ValueError, match="out of stock"):
        CatalogueFrame.from_record(frame(availability=Availability.OUT_OF_STOCK))


def test_manifest_accepts_a_group_split_into_files() -> None:
    assert manifest().groups[CatalogueGroup.WOMEN].lens == (44, 60)


@pytest.mark.parametrize(
    "change",
    [
        {"lens": [60, 44]},
        {"bridge": [24, 14]},
        {"files": []},
        {"files": [{"path": "men.0123456789ab.json", "lens": [44, 60], "count": 9}]},
        {"files": [{"path": "../women.0123456789ab.json", "lens": [44, 60], "count": 9}]},
        {"files": [{"path": "women.0123456789ab.json", "lens": [44, 60], "count": 0}]},
    ],
)
def test_manifest_rejects_inconsistent_groups(change: dict[str, Any]) -> None:
    group = manifest().model_dump(mode="json")["groups"]["women"] | change
    with pytest.raises(ValidationError):
        manifest(groups={"women": group})
