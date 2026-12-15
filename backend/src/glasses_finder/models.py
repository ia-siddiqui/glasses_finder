"""Validated data shapes.

``FrameRecord`` is what retailer parsers produce and what is stored privately.
``CatalogueFile`` and ``Manifest`` are what the website downloads, and their JSON
schemas in ``contracts/`` are generated from these classes.
"""

from __future__ import annotations

import re
from decimal import Decimal
from typing import Annotated, Final, Literal, Self
from urllib.parse import urlsplit

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from glasses_finder.enums import (
    Audience,
    Availability,
    CatalogueGroup,
    Gender,
    Retailer,
    SizeSource,
)
from glasses_finder.normalize import normalise_url, round_mm

SCHEMA_VERSION: Final = 1

LENS_MIN_MM, LENS_MAX_MM = 30, 75
BRIDGE_MIN_MM, BRIDGE_MAX_MM = 10, 30
ARM_MIN_MM, ARM_MAX_MM = 90, 170
# Catches pounds and pence being mixed up, not expensive frames.
MAX_PRICE_PENCE = 500_000

RETAILER_HOSTS: dict[Retailer, str] = {
    Retailer.ASDA: "opticians.asda.com",
    Retailer.SELECTSPECS: "www.selectspecs.com",
    Retailer.VISION_EXPRESS: "www.visionexpress.com",
    Retailer.SCRIVENS: "scrivens.com",
    Retailer.DIRECT_SIGHT: "www.directsight.co.uk",
    Retailer.GLASSES2YOU: "www.glasses2you.co.uk",
    Retailer.PERFECT_GLASSES: "www.perfectglasses.co.uk",
    Retailer.FEEL_GOOD_CONTACTS: "www.feelgoodcontacts.com",
}


def _ordered(value: tuple[int, int]) -> tuple[int, int]:
    if value[0] > value[1]:
        raise ValueError("range minimum is greater than its maximum")
    return value


def _check_retailer_url(url: str, retailer: Retailer) -> None:
    if normalise_url(url) != url:
        raise ValueError("url is not in its normalised form")
    if urlsplit(url).netloc != RETAILER_HOSTS[retailer]:
        raise ValueError(f"url does not belong to {retailer.value}")


Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
HttpsUrl = Annotated[
    str, StringConstraints(pattern=r"^https://"), Field(json_schema_extra={"format": "uri"})
]
ImageUrl = Annotated[
    str,
    StringConstraints(pattern=r"^https://[^\s\"'<>\\]+$", max_length=1000),
    Field(json_schema_extra={"format": "uri"}),
]
PricePence = Annotated[int, Field(strict=True, gt=0, le=MAX_PRICE_PENCE)]
LensMm = Annotated[int, Field(ge=LENS_MIN_MM, le=LENS_MAX_MM)]
BridgeMm = Annotated[int, Field(ge=BRIDGE_MIN_MM, le=BRIDGE_MAX_MM)]
ArmMm = Annotated[int, Field(ge=ARM_MIN_MM, le=ARM_MAX_MM)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class FrameRecord(_Model):
    """One retailer product at one size.

    Only the retailer's original measurements are stored. Rounded values are
    derived from them, so the two can never disagree.
    """

    retailer: Retailer
    retailer_sku: Text
    url: HttpsUrl
    name: Text
    brand: Text | None = None
    model: Text | None = None
    colours: tuple[Text, ...] = ()
    audience: Audience
    gender: Gender
    lens_mm_raw: Annotated[Decimal, Field(ge=LENS_MIN_MM, le=LENS_MAX_MM)]
    bridge_mm_raw: Annotated[Decimal, Field(ge=BRIDGE_MIN_MM, le=BRIDGE_MAX_MM)]
    arm_mm_raw: Annotated[Decimal, Field(ge=ARM_MIN_MM, le=ARM_MAX_MM)] | None = None
    size_source: SizeSource
    price_pence: PricePence
    availability: Availability
    # Where the retailer's own site serves its photo. The photo itself is never stored.
    image_url: ImageUrl | None = None
    first_seen: AwareDatetime
    last_seen: AwareDatetime
    last_verified: AwareDatetime

    @model_validator(mode="after")
    def _check_consistency(self) -> Self:
        _check_retailer_url(self.url, self.retailer)
        if self.first_seen > min(self.last_seen, self.last_verified):
            raise ValueError("first_seen is later than last_seen or last_verified")
        return self

    @property
    def lens_mm(self) -> int:
        return round_mm(self.lens_mm_raw)

    @property
    def bridge_mm(self) -> int:
        return round_mm(self.bridge_mm_raw)

    @property
    def arm_mm(self) -> int | None:
        return None if self.arm_mm_raw is None else round_mm(self.arm_mm_raw)

    @property
    def id(self) -> str:
        return f"{self.retailer.value}:{self.retailer_sku}:{self.lens_mm}-{self.bridge_mm}"

    @property
    def group_key(self) -> str | None:
        """Identify the same frame across retailers, when brand and model are both known."""
        if self.brand is None or self.model is None:
            return None
        parts = [re.sub(r"[\W_]+", "", part.casefold()) for part in (self.brand, self.model)]
        if not all(parts):
            return None
        return f"{parts[0]}:{parts[1]}:{self.lens_mm}-{self.bridge_mm}"

    @property
    def catalogue_groups(self) -> tuple[CatalogueGroup, ...]:
        """Search groups this frame belongs in. Adult frames of unknown gender have none."""
        if self.audience is Audience.KIDS:
            return (CatalogueGroup.KIDS,)
        return {
            Gender.MEN: (CatalogueGroup.MEN,),
            Gender.WOMEN: (CatalogueGroup.WOMEN,),
            Gender.UNISEX: (CatalogueGroup.MEN, CatalogueGroup.WOMEN),
            Gender.UNKNOWN: (),
        }[self.gender]


class CatalogueFrame(_Model):
    """The public facts shown on a search result card."""

    id: Text
    retailer: Retailer
    name: Text
    brand: Text | None
    colours: tuple[Text, ...]
    gender: Gender
    lens_mm: LensMm
    bridge_mm: BridgeMm
    arm_mm: ArmMm | None
    price_pence: PricePence
    availability: Literal[
        Availability.IN_STOCK,
        Availability.LIMITED,
        Availability.IN_STORE_ONLY,
        Availability.UNKNOWN,
    ]
    url: HttpsUrl
    # Only for retailers whose photos may be shown in this catalogue.
    image_url: ImageUrl | None = None

    @classmethod
    def from_record(cls, record: FrameRecord, *, with_photo: bool = False) -> Self:
        """Build the public view of a record. Out-of-stock frames are not publishable."""
        if record.availability is Availability.OUT_OF_STOCK:
            raise ValueError(f"{record.id} is out of stock")
        return cls(
            id=record.id,
            retailer=record.retailer,
            name=record.name,
            brand=record.brand,
            colours=record.colours,
            gender=record.gender,
            lens_mm=record.lens_mm,
            bridge_mm=record.bridge_mm,
            arm_mm=record.arm_mm,
            price_pence=record.price_pence,
            availability=record.availability,
            url=record.url,
            image_url=record.image_url if with_photo else None,
        )


class CatalogueFile(_Model):
    """One downloadable file of frames for a search group."""

    schema_version: Literal[1]
    group: CatalogueGroup
    frames: tuple[CatalogueFrame, ...]


class ManifestFile(_Model):
    """A catalogue file and the lens widths it covers."""

    path: Annotated[
        str, StringConstraints(pattern=r"^(men|women|kids)(-[0-9]+)?\.[0-9a-f]{12}\.json$")
    ]
    lens: Annotated[tuple[LensMm, LensMm], AfterValidator(_ordered)]
    count: Annotated[int, Field(gt=0)]


class ManifestGroup(_Model):
    """Size limits for a search group and the files that hold its frames."""

    lens: Annotated[tuple[LensMm, LensMm], AfterValidator(_ordered)]
    bridge: Annotated[tuple[BridgeMm, BridgeMm], AfterValidator(_ordered)]
    files: Annotated[tuple[ManifestFile, ...], Field(min_length=1)]


class ManifestRetailer(_Model):
    id: Retailer
    name: Text
    updated_at: AwareDatetime


class Manifest(_Model):
    """The small file the website reads first. Groups without frames are left out."""

    schema_version: Literal[1]
    generated_at: AwareDatetime
    retailers: tuple[ManifestRetailer, ...]
    groups: dict[CatalogueGroup, ManifestGroup]

    @model_validator(mode="after")
    def _check_file_groups(self) -> Self:
        for group, entry in self.groups.items():
            for file in entry.files:
                if re.split(r"[-.]", file.path, maxsplit=1)[0] != group.value:
                    raise ValueError(f"{file.path} is listed under {group.value}")
        return self
