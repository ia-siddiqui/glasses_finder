"""Closed sets of values shared by the scraper, the stored data and the catalogue."""

from __future__ import annotations

from enum import StrEnum


class Retailer(StrEnum):
    ASDA = "asda"
    SELECTSPECS = "selectspecs"
    VISION_EXPRESS = "vision_express"
    SCRIVENS = "scrivens"
    DIRECT_SIGHT = "direct_sight"
    GLASSES2YOU = "glasses2you"
    PERFECT_GLASSES = "perfect_glasses"
    FEEL_GOOD_CONTACTS = "feel_good_contacts"


class Audience(StrEnum):
    ADULT = "adult"
    KIDS = "kids"


class Gender(StrEnum):
    MEN = "men"
    WOMEN = "women"
    UNISEX = "unisex"
    UNKNOWN = "unknown"


class CatalogueGroup(StrEnum):
    """The choices on the search page, each backed by its own catalogue files."""

    MEN = "men"
    WOMEN = "women"
    KIDS = "kids"


class Availability(StrEnum):
    IN_STOCK = "in_stock"
    LIMITED = "limited"
    IN_STORE_ONLY = "in_store_only"
    OUT_OF_STOCK = "out_of_stock"
    UNKNOWN = "unknown"


class SizeSource(StrEnum):
    """Where a frame's measurements were read from."""

    STRUCTURED_DATA = "structured_data"
    PAGE = "page"
    LISTING = "listing"
    URL = "url"
