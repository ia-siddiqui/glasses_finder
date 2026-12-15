"""Vision Express: one page per frame, colour and size, with full structured data."""

from __future__ import annotations

import json
import re
from decimal import Decimal
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from glasses_finder.enums import Retailer, SizeSource
from glasses_finder.extract.jsonld import (
    JsonObject,
    child,
    find_product,
    product_image,
    properties,
    text_field,
)
from glasses_finder.normalize import normalise_availability, read_wearer, split_colours
from glasses_finder.retailers.base import SitemapAdapter
from glasses_finder.retailers.results import (
    NotProduct,
    PageResult,
    Parsed,
    ParseError,
    read_mm,
    read_price,
    required,
)

_PATH = re.compile(r"/glasses/[^/]+/[0-9]+")
_PAGE_GENDER = re.compile(r'"genderUnlocalized","value":(\["[^\]]*\])')
_KIDS_NAME = re.compile(r"\b(?:child(?:ren)?|kids|juniors?)\b", re.IGNORECASE)


def _millimetres(entries: dict[str, JsonObject], name: str, field: str) -> Decimal:
    entry = entries.get(name)
    if entry is None:
        raise ParseError(f"missing_{field}")
    if entry.get("unitCode") != "MMT":
        raise ParseError(f"unexpected_unit_{field}")
    return read_mm(text_field(entry, "value"), field)


def _wearer_label(product: JsonObject, soup: BeautifulSoup) -> str | None:
    label = text_field(child(product, "audience"), "suggestedGender")
    if label is not None:
        return label
    # Children's frames have no audience there, so use the page's own data. It can
    # describe several products, and is only trusted when they all agree.
    values = {
        match
        for script in soup.find_all("script")
        for match in _PAGE_GENDER.findall(script.get_text().replace('\\"', '"'))
    }
    if len(values) == 1:
        return ",".join(json.loads(values.pop()))
    return "kids" if _KIDS_NAME.search(text_field(product, "name") or "") else None


class VisionExpressAdapter(SitemapAdapter):
    retailer = Retailer.VISION_EXPRESS

    def is_candidate_url(self, url: str) -> bool:
        return _PATH.fullmatch(urlsplit(url).path) is not None

    def read_page(self, url: str, soup: BeautifulSoup) -> PageResult:
        product = find_product(soup)
        if product is None or text_field(product, "category") != "Optical":
            return NotProduct()
        details = properties(product)
        offer = child(product, "offers")
        audience, gender = read_wearer(_wearer_label(product, soup))
        has_arm = "templeArmLength" in details
        return Parsed(
            sku=required(text_field(product, "sku"), "sku"),
            name=required(text_field(product, "name"), "name"),
            brand=text_field(child(product, "brand"), "name"),
            model=text_field(details.get("brandModelCode", {}), "value"),
            colours=split_colours(text_field(product, "color") or ""),
            lens=_millimetres(details, "lensWidth", "lens"),
            bridge=_millimetres(details, "bridgeWidth", "bridge"),
            arm=_millimetres(details, "templeArmLength", "arm") if has_arm else None,
            size_source=SizeSource.STRUCTURED_DATA,
            price_pence=read_price(text_field(offer, "price"), text_field(offer, "priceCurrency")),
            audience=audience,
            gender=gender,
            availability=normalise_availability(text_field(offer, "availability")),
            image_url=product_image(product, soup),
        )
