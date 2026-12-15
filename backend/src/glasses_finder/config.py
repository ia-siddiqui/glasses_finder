"""Load and validate the per-retailer settings in ``config/retailers.yaml``."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from glasses_finder.enums import Retailer
from glasses_finder.models import RETAILER_HOSTS, HttpsUrl, Text
from glasses_finder.normalize import TrailingSlash

# src/glasses_finder/config.py -> backend/, for the editable project install.
DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "retailers.yaml"


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class RetailerConfig(_Model):
    name: Text
    # False keeps a retailer's settings without ever contacting it.
    enabled: bool = True
    start_urls: Annotated[tuple[HttpsUrl, ...], Field(min_length=1)]
    child_sitemap_pattern: str | None = None
    refresh_days: Annotated[int, Field(ge=1, le=30)]
    min_delay_seconds: Annotated[float, Field(ge=1, le=60)] = 1.0
    trust_lastmod: bool = False
    trailing_slash: TrailingSlash = TrailingSlash.KEEP
    approval: Literal["prototype", "approved"] = "prototype"
    # Whether the retailer's photos may appear on the public site. Private builds show them.
    photos: bool = False
    access: Literal["github", "local"] = "github"
    probe_url: HttpsUrl

    @field_validator("child_sitemap_pattern")
    @classmethod
    def _check_pattern(cls, value: str | None) -> str | None:
        if value is not None:
            try:
                re.compile(value)
            except re.error as error:
                raise ValueError(f"invalid pattern: {error}") from error
        return value


class Config(_Model):
    contact_url: HttpsUrl | None = None
    retailers: dict[Retailer, RetailerConfig]

    @model_validator(mode="after")
    def _check_retailers(self) -> Self:
        missing = set(Retailer) - set(self.retailers)
        if missing:
            raise ValueError(f"no settings for {', '.join(sorted(missing))}")
        for retailer, settings in self.retailers.items():
            for url in (*settings.start_urls, settings.probe_url):
                if urlsplit(url).netloc != RETAILER_HOSTS[retailer]:
                    raise ValueError(f"{url} does not belong to {retailer.value}")
        return self

    @property
    def enabled_retailers(self) -> tuple[Retailer, ...]:
        return tuple(item for item in Retailer if self.retailers[item].enabled)

    @property
    def public_retailers(self) -> tuple[Retailer, ...]:
        """Those whose frames may appear on the public website."""
        return tuple(
            item for item in self.enabled_retailers if self.retailers[item].approval == "approved"
        )

    @property
    def public_photo_retailers(self) -> tuple[Retailer, ...]:
        """Those whose photos may appear on the public website."""
        return tuple(item for item in self.public_retailers if self.retailers[item].photos)


def load_config(path: Path = DEFAULT_CONFIG_PATH) -> Config:
    return Config.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
