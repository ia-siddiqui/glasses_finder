"""Direct Sight: own-brand frames with the size given twice in the structured data."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from glasses_finder.enums import Retailer, SizeSource
from glasses_finder.extract.jsonld import child, find_product, product_image, properties, text_field
from glasses_finder.normalize import normalise_availability, read_wearer, split_colours
from glasses_finder.retailers.base import SitemapAdapter, is_sunglasses_url
from glasses_finder.retailers.results import (
    NotProduct,
    PageResult,
    Parsed,
    ParseError,
    read_mm,
    read_price,
    read_size,
    required,
)

_PATH = re.compile(r"/glasses/[^/]+/")


class DirectSightAdapter(SitemapAdapter):
    retailer = Retailer.DIRECT_SIGHT

    def is_candidate_url(self, url: str) -> bool:
        # Category pages such as /glasses/mens/ look the same and are sorted out later.
        return _PATH.fullmatch(urlsplit(url).path) is not None and not is_sunglasses_url(url)

    def read_page(self, url: str, soup: BeautifulSoup) -> PageResult:
        product = find_product(soup)
        if product is None:
            return NotProduct()
        details = {name: text_field(entry, "value") for name, entry in properties(product).items()}
        lens = read_mm(details.get("Lens width"), "lens")
        bridge = read_mm(details.get("Bridge width"), "bridge")
        size = read_size(text_field(product, "size"))
        if (size.lens, size.bridge) != (lens, bridge):
            raise ParseError("size_mismatch")
        audience, gender = read_wearer(details.get("Gender"))
        offer = child(product, "offers")
        return Parsed(
            sku=required(text_field(product, "sku"), "sku"),
            name=required(text_field(product, "name"), "name"),
            brand=text_field(child(product, "brand"), "name"),
            colours=split_colours(text_field(product, "color") or ""),
            lens=lens,
            bridge=bridge,
            arm=size.arm,
            size_source=SizeSource.STRUCTURED_DATA,
            price_pence=read_price(text_field(offer, "price"), text_field(offer, "priceCurrency")),
            audience=audience,
            gender=gender,
            availability=normalise_availability(text_field(offer, "availability")),
            image_url=product_image(product, soup),
        )
