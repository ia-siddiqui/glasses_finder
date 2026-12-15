"""Feel Good Contacts: one page per frame, colour and size."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from glasses_finder.enums import Retailer, SizeSource
from glasses_finder.extract.html import text_of
from glasses_finder.extract.jsonld import child, find_product, product_image, text_field
from glasses_finder.normalize import normalise_availability, read_wearer, split_colours
from glasses_finder.retailers.base import SitemapAdapter
from glasses_finder.retailers.results import (
    NotProduct,
    PageResult,
    Parsed,
    ParseError,
    read_price,
    read_size,
    required,
)

_PATH = re.compile(r"/glasses/[^/]+")
# "Medium - (51-18-140)"
_LABEL_SIZE = re.compile(r"\(([^()]+)\)")
# Most names end with the lens width, as in "Acme A1 Black 51" or "... 51 Polarised".
_NAME_LENS = re.compile(r" ([0-9]{2})(?: Polarised)?$", re.IGNORECASE)


class FeelGoodContactsAdapter(SitemapAdapter):
    retailer = Retailer.FEEL_GOOD_CONTACTS

    def is_candidate_url(self, url: str) -> bool:
        return _PATH.fullmatch(urlsplit(url).path) is not None

    def read_page(self, url: str, soup: BeautifulSoup) -> PageResult:
        product = find_product(soup)
        if product is None or text_field(product, "category") != "Glasses":
            return NotProduct()
        # Other sizes are links to their own pages. The active one belongs to this page.
        label = _LABEL_SIZE.search(text_of(soup.select_one(".sizes a.lbl.active")) or "")
        size = read_size(label[1] if label else None)
        name = required(text_field(product, "name"), "name")
        lens_in_name = _NAME_LENS.search(name)
        if lens_in_name is not None and int(lens_in_name[1]) != size.lens:
            raise ParseError("size_mismatch")
        details: dict[str, str] = {}
        for row in soup.select("ul.sunglass-features > li"):
            key, value = text_of(row.select_one(".lft")), text_of(row.select_one(".rht"))
            if key and value:
                details.setdefault(key.casefold(), value)
        audience, gender = read_wearer(details.get("gender"))
        offer = child(product, "offers")
        return Parsed(
            sku=required(text_field(product, "sku"), "sku"),
            name=name,
            brand=text_field(child(product, "brand"), "name"),
            colours=split_colours(details.get("colour", "")),
            lens=size.lens,
            bridge=size.bridge,
            arm=size.arm,
            size_source=SizeSource.PAGE,
            price_pence=read_price(text_field(offer, "price"), text_field(offer, "priceCurrency")),
            audience=audience,
            gender=gender,
            availability=normalise_availability(text_field(offer, "availability")),
            image_url=product_image(product, soup),
        )
