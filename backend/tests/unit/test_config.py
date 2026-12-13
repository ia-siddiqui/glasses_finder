from __future__ import annotations

from typing import Any

import pytest
import yaml
from pydantic import ValidationError

from glasses_finder.config import DEFAULT_CONFIG_PATH, Config, load_config
from glasses_finder.enums import Retailer
from glasses_finder.retailers.registry import ADAPTERS


def settings() -> dict[str, Any]:
    loaded: dict[str, Any] = yaml.safe_load(DEFAULT_CONFIG_PATH.read_text(encoding="utf-8"))
    return loaded


def test_committed_settings_cover_every_retailer() -> None:
    assert set(load_config().retailers) == set(Retailer)


def test_only_retailers_that_gave_permission_are_approved() -> None:
    approved = {
        name for name, item in load_config().retailers.items() if item.approval == "approved"
    }
    assert approved == {
        Retailer.VISION_EXPRESS,
        Retailer.DIRECT_SIGHT,
        Retailer.FEEL_GOOD_CONTACTS,
        Retailer.SCRIVENS,
        Retailer.SELECTSPECS,
    }


def test_glasses2you_keeps_its_ten_second_gap() -> None:
    assert load_config().retailers[Retailer.GLASSES2YOU].min_delay_seconds == 10


def test_every_retailer_needs_settings() -> None:
    values = settings()
    del values["retailers"]["asda"]
    with pytest.raises(ValidationError, match="no settings for asda"):
        Config.model_validate(values)


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"probe_url": "https://example.com/a"}, "does not belong to asda"),
        ({"start_urls": ["https://example.com/sitemap.xml"]}, "does not belong to asda"),
        ({"start_urls": []}, "start_urls"),
        ({"min_delay_seconds": 0.5}, "min_delay_seconds"),
        ({"child_sitemap_pattern": "["}, "invalid pattern"),
        ({"approval": "yes"}, "approval"),
        ({"typo": 1}, "typo"),
    ],
)
def test_unsafe_settings_are_rejected(change: dict[str, Any], message: str) -> None:
    values = settings()
    values["retailers"]["asda"] |= change
    with pytest.raises(ValidationError, match=message):
        Config.model_validate(values)


def test_retailers_that_blocked_the_scraper_are_switched_off() -> None:
    config = load_config()
    assert set(Retailer) - set(config.enabled_retailers) == {
        Retailer.SELECTSPECS,
        Retailer.SCRIVENS,
    }


def test_every_enabled_retailer_has_an_adapter() -> None:
    assert set(ADAPTERS) >= set(load_config().enabled_retailers)
