"""Turn the different formats retailers use into one consistent form.

Every function is pure. Values that cannot be read with confidence raise
``NormalisationError`` rather than being guessed, so that a retailer changing
its format shows up as a parse failure and not as wrong data.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from decimal import ROUND_HALF_UP, Decimal
from enum import Enum
from typing import NamedTuple
from urllib.parse import urlsplit, urlunsplit

from glasses_finder.enums import Audience, Availability, Gender


class NormalisationError(ValueError):
    """Raised when a retailer value is not in a recognised format."""


class SizeTriple(NamedTuple):
    lens: Decimal
    bridge: Decimal
    arm: Decimal | None


class TrailingSlash(Enum):
    KEEP = "keep"
    ADD = "add"
    STRIP = "strip"


_MM = re.compile(r"([0-9]{1,3}(?:\.[0-9]+)?)\s*(?:mm)?", re.IGNORECASE)
_SEPARATOR = r"\s*[-*xX×□▫/]\s*"
_SIZE_TRIPLE = re.compile(
    rf"([0-9]{{2}}(?:\.[0-9]+)?){_SEPARATOR}([0-9]{{2}}(?:\.[0-9]+)?)"
    rf"(?:{_SEPARATOR}([0-9]{{2,3}}(?:\.[0-9]+)?))?"
)
_PRICE = re.compile(r"£?\s*((?:[0-9]{1,3}(?:,[0-9]{3})+|[0-9]+)(?:\.[0-9]+)?)")
_SCHEMA_ORG = re.compile(r"^https?://schema\.org/", re.IGNORECASE)
_LIST_SEPARATOR = re.compile(r"\s*(?:,|/|&|\band\b)\s*")
_TRACKING_PARAMETER = re.compile(
    r"(?:utm_[^=]*|gclid|fbclid|msclkid|srsltid)(?:=.*)?", re.IGNORECASE
)

_GENDERS = {
    "men": Gender.MEN,
    "mens": Gender.MEN,
    "man": Gender.MEN,
    "male": Gender.MEN,
    "gents": Gender.MEN,
    "women": Gender.WOMEN,
    "womens": Gender.WOMEN,
    "woman": Gender.WOMEN,
    "female": Gender.WOMEN,
    "ladies": Gender.WOMEN,
    "unisex": Gender.UNISEX,
}

_KIDS_LABELS = {
    "child",
    "children",
    "childrens",
    "kid",
    "kids",
    "teen",
    "teens",
    "junior",
    "juniors",
    "boys",
    "girls",
}

_AVAILABILITY = {
    "instock": Availability.IN_STOCK,
    "onlineonly": Availability.IN_STOCK,
    "limitedavailability": Availability.LIMITED,
    "instoreonly": Availability.IN_STORE_ONLY,
    "outofstock": Availability.OUT_OF_STOCK,
    "soldout": Availability.OUT_OF_STOCK,
    "discontinued": Availability.OUT_OF_STOCK,
}


def normalise_text(value: str) -> str:
    """Collapse all whitespace, including non-breaking spaces and byte-order marks."""
    return " ".join(value.replace("\ufeff", " ").split())


def round_mm(value: Decimal) -> int:
    """Round to the nearest whole millimetre, with exact halves going up.

    Python's built-in ``round`` sends halves to the nearest even number, which
    would turn 50.5 into 50.
    """
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_UP))


def parse_mm(value: str | int | float | Decimal) -> Decimal:
    """Read one measurement in millimetres, such as ``"49.1 mm"``, ``"53"`` or ``53``."""
    if isinstance(value, bool):
        raise NormalisationError(f"Not a measurement: {value!r}")
    match = _MM.fullmatch(normalise_text(str(value)))
    if match is None:
        raise NormalisationError(f"Not a millimetre measurement: {value!r}")
    return Decimal(match.group(1))


def parse_size_triple(value: str) -> SizeTriple:
    """Read ``lens-bridge-arm`` text such as ``53-17-145``, ``55*16*140`` or ``53x15``.

    The whole string must be a size. Searching inside longer text is left to the
    retailer parsers, because guides on product pages often contain example sizes.
    """
    match = _SIZE_TRIPLE.fullmatch(normalise_text(value))
    if match is None:
        raise NormalisationError(f"Not a lens-bridge-arm size: {value!r}")
    lens, bridge, arm = match.groups()
    return SizeTriple(Decimal(lens), Decimal(bridge), Decimal(arm) if arm else None)


def parse_price_pence(value: str | int | float | Decimal, currency: str = "GBP") -> int:
    """Convert a pound amount such as ``"£1,299.00"`` or ``93.14`` to whole pence."""
    if currency.strip().upper() != "GBP":
        raise NormalisationError(f"Unsupported currency: {currency!r}")
    if isinstance(value, bool):
        raise NormalisationError(f"Not a price: {value!r}")
    match = _PRICE.fullmatch(normalise_text(str(value)))
    if match is None:
        raise NormalisationError(f"Not a price in pounds: {value!r}")
    pounds = Decimal(match.group(1).replace(",", ""))
    return int((pounds * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def combine_genders(genders: Iterable[Gender]) -> Gender:
    """Merge several labels for one frame. Men's and women's together mean unisex."""
    found = set(genders)
    if not found or Gender.UNKNOWN in found:
        return Gender.UNKNOWN
    return found.pop() if len(found) == 1 else Gender.UNISEX


def _label_tokens(value: str) -> list[str]:
    text = _SCHEMA_ORG.sub("", normalise_text(value)).casefold()
    return _LIST_SEPARATOR.split(text.replace("'", "").replace("’", ""))


def normalise_gender(value: str | None) -> Gender:
    """Map a retailer's gender label, returning ``UNKNOWN`` for anything unrecognised."""
    if value is None:
        return Gender.UNKNOWN
    return combine_genders(_GENDERS.get(token, Gender.UNKNOWN) for token in _label_tokens(value))


def read_wearer(value: str | None) -> tuple[Audience, Gender]:
    """Read who a frame is for, such as ``"Female"``, ``"Men, Women"`` or ``"Children"``.

    Retailers rarely say whether children's frames are for boys or girls, so a
    children's label always gives an unknown gender.
    """
    if value is not None and not _KIDS_LABELS.isdisjoint(_label_tokens(value)):
        return Audience.KIDS, Gender.UNKNOWN
    return Audience.ADULT, normalise_gender(value)


def normalise_availability(value: str | None) -> Availability:
    """Map a schema.org availability value, with or without its URL prefix."""
    if value is None:
        return Availability.UNKNOWN
    key = _SCHEMA_ORG.sub("", normalise_text(value)).casefold()
    return _AVAILABILITY.get(key, Availability.UNKNOWN)


def split_colours(value: str) -> tuple[str, ...]:
    """Split a comma-separated colour list, tidying case and removing repeats."""
    colours: dict[str, str] = {}
    for part in value.split(","):
        colour = normalise_text(part)
        if not colour:
            continue
        if colour.isupper() or colour.islower():
            colour = colour.title()
        colours.setdefault(colour.casefold(), colour)
    return tuple(colours.values())


def normalise_url(url: str, trailing_slash: TrailingSlash = TrailingSlash.KEEP) -> str:
    """Return one canonical form of an HTTPS URL so the same page is stored once.

    Fragments and tracking parameters are removed. Other query parameters keep
    their order and encoding.
    """
    try:
        parts = urlsplit(url.strip())
        host, port = parts.hostname, parts.port
    except ValueError as error:
        raise NormalisationError(f"Invalid URL: {url!r}") from error
    if parts.scheme != "https" or not host or parts.username is not None:
        raise NormalisationError(f"Not a plain HTTPS URL: {url!r}")

    netloc = host if port in (None, 443) else f"{host}:{port}"
    path = parts.path or "/"
    if trailing_slash is TrailingSlash.STRIP:
        path = path.rstrip("/") or "/"
    elif trailing_slash is TrailingSlash.ADD and "." not in path.rsplit("/", 1)[-1]:
        path = path.rstrip("/") + "/"
    query = "&".join(
        parameter
        for parameter in parts.query.split("&")
        if parameter and not _TRACKING_PARAMETER.fullmatch(parameter)
    )
    return urlunsplit(("https", netloc, path, query, ""))


# A plain https address, short enough to store, with nothing that could break out of an
# HTML attribute.
_IMAGE_URL = re.compile(r"https://[^\s\"'<>\\]{1,990}")


def image_url(value: object) -> str | None:
    """Return a photo address that is safe to show, or ``None``."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value if _IMAGE_URL.fullmatch(value) else None
