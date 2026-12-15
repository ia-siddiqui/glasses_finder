"""Glasses2You: sizes are in a small table on each product page."""

from __future__ import annotations

import re
from decimal import Decimal
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag

from glasses_finder.enums import Availability, Retailer, SizeSource
from glasses_finder.extract.html import split_label, text_of
from glasses_finder.extract.jsonld import child, find_product, product_image, text_field
from glasses_finder.normalize import (
    normalise_availability,
    normalise_text,
    read_wearer,
    split_colours,
)
from glasses_finder.retailers.base import SitemapAdapter, is_sunglasses_url
from glasses_finder.retailers.results import (
    NotProduct,
    PageResult,
    Parsed,
    ParseError,
    read_mm,
    read_price,
    required,
)

_PATH = re.compile(r"/[^/]+")
# Some sunglasses are only recognisable by their polarised lenses.
_SUNGLASSES = re.compile(r"\b(?:sunglass(?:es)?|polari[sz]ed)\b", re.IGNORECASE)
# The same measurement is labelled differently in the table and in the bullet list.
_SIZE_LABELS = {
    "lens diameter": "lens",
    "lens width": "lens",
    "nose bridge": "bridge",
    "bridge width": "bridge",
    "arm length": "arm",
    "temple length": "arm",
}


def _labelled_values(container: Tag) -> list[tuple[str, str]]:
    """Read the measurement table and the bullet list as label and value pairs."""
    pairs: list[tuple[str, str]] = []
    for table in container.find_all("table"):
        # Labels are in the first row, pictures in the second and values in the last.
        rows = [[text_of(cell) for cell in row.find_all("td")] for row in table.find_all("tr")]
        if len(rows) > 1:
            cells = zip(rows[0], rows[-1], strict=False)
            pairs += [(label.casefold(), value) for label, value in cells if label and value]
    for item in container.find_all("li"):
        pair = split_label(item.get_text(" "))
        if pair is not None:
            pairs.append(pair)
    return pairs


def _sizes(pairs: list[tuple[str, str]]) -> dict[str, Decimal]:
    """Pick out the measurements, all in millimetres even where "mm" is left off.

    The table and the bullet list sometimes disagree, and either one could be wrong.
    That makes the frame unusable, unless it is only the arm length, which no search
    depends on.
    """
    sizes: dict[str, Decimal] = {}
    conflicts: set[str] = set()
    for label, value in pairs:
        field = _SIZE_LABELS.get(label)
        if field is None:
            continue
        size = read_mm(value, field)
        if sizes.setdefault(field, size) != size:
            conflicts.add(field)
    if conflicts - {"arm"}:
        raise ParseError("size_mismatch")
    return {field: size for field, size in sizes.items() if field not in conflicts}


def _wearer_label(container: Tag) -> str | None:
    for heading in container.find_all("h6"):
        if text_of(heading) == "Gender":
            return text_of(heading.find_next_sibling("h3"))
    return None


class Glasses2YouAdapter(SitemapAdapter):
    retailer = Retailer.GLASSES2YOU

    def is_candidate_url(self, url: str) -> bool:
        return _PATH.fullmatch(urlsplit(url).path) is not None and not is_sunglasses_url(url)

    def read_page(self, url: str, soup: BeautifulSoup) -> PageResult:
        product = find_product(soup)
        # Everything is read from this block, because the rest of the page shows
        # other products.
        container = soup.find(id="product-container")
        if product is None or container is None:
            return NotProduct()
        name = normalise_text(required(text_field(product, "name"), "name"))
        if _SUNGLASSES.search(name):
            return NotProduct()
        label = _wearer_label(container)
        pairs = _labelled_values(container)
        sizes = _sizes(pairs)
        # Cases and cloths are also products, but with no gender and no sizes.
        if not sizes and label in (None, "N/A"):
            return NotProduct()
        audience, gender = read_wearer(label)
        colour = text_of(container.select_one(".product-option strong")) or next(
            (value for key, value in pairs if key in ("colour", "frame colour")), ""
        )
        offer = child(product, "offers")
        # "In stock" here has been seen on frames the shop lists as sold out, so only
        # "out of stock" is believed.
        stock = normalise_availability(text_field(offer, "availability"))
        sold_out = stock is Availability.OUT_OF_STOCK
        return Parsed(
            sku=text_field(product, "sku") or urlsplit(url).path.strip("/"),
            # The brand in the structured data is always the shop's own name.
            brand=None,
            name=name,
            colours=split_colours(colour),
            lens=required(sizes.get("lens"), "lens"),
            bridge=required(sizes.get("bridge"), "bridge"),
            arm=sizes.get("arm"),
            size_source=SizeSource.PAGE,
            price_pence=read_price(text_field(offer, "price"), text_field(offer, "priceCurrency")),
            audience=audience,
            gender=gender,
            availability=stock if sold_out else Availability.UNKNOWN,
            image_url=product_image(product, soup),
        )
