"""What reading a retailer page can produce."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from glasses_finder.enums import Audience, Availability, Gender, SizeSource
from glasses_finder.normalize import (
    NormalisationError,
    SizeTriple,
    parse_mm,
    parse_price_pence,
    parse_size_triple,
)


class ParseError(Exception):
    """A product page could not be read. ``reason`` is a short fixed code.

    Reasons appear in public logs, so they must never contain page content.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class Parsed:
    """One frame, as read from the page. The runner adds dates and validates it."""

    sku: str
    name: str
    lens: Decimal
    bridge: Decimal
    arm: Decimal | None
    size_source: SizeSource
    price_pence: int
    audience: Audience
    gender: Gender
    availability: Availability = Availability.UNKNOWN
    brand: str | None = None
    model: str | None = None
    colours: tuple[str, ...] = ()
    image_url: str | None = None


@dataclass(frozen=True, slots=True)
class NotProduct:
    """The page is fine, but it is not a pair of glasses."""


@dataclass(frozen=True, slots=True)
class ParseFailure:
    reason: str


type PageResult = Parsed | NotProduct | ParseFailure


def required[T](value: T | None, field: str) -> T:
    if value is None:
        raise ParseError(f"missing_{field}")
    return value


def read_mm(value: str | None, field: str) -> Decimal:
    try:
        return parse_mm(required(value, field))
    except NormalisationError as error:
        raise ParseError(f"unreadable_{field}") from error


def read_size(value: str | None) -> SizeTriple:
    try:
        return parse_size_triple(required(value, "size"))
    except NormalisationError as error:
        raise ParseError("unreadable_size") from error


def read_price(value: str | None, currency: str | None = "GBP") -> int:
    try:
        return parse_price_pence(required(value, "price"), required(currency, "currency"))
    except NormalisationError as error:
        raise ParseError("unreadable_price") from error
