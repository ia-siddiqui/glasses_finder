"""Asda Opticians: one page per frame and size, listed in the sitemap."""

from __future__ import annotations

import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from glasses_finder.enums import Retailer, SizeSource
from glasses_finder.extract.html import text_of
from glasses_finder.extract.jsonld import child, find_product, product_image, text_field
from glasses_finder.normalize import (
    SizeTriple,
    normalise_availability,
    parse_size_triple,
    read_wearer,
    split_colours,
)
from glasses_finder.retailers.base import SitemapAdapter, is_sunglasses_url
from glasses_finder.retailers.results import (
    NotProduct,
    PageResult,
    Parsed,
    ParseError,
    read_price,
    required,
)

_PATH = re.compile(r"/glasses/details/[^/]+")
# "...-53x15", "...-53-17" or "...-51-22-red".
_URL_SIZE = re.compile(r"-([0-9]{2})[-x]([0-9]{2})(?:-[a-z-]+)?$")
_SIZE_LABEL = re.compile(r"^\s*Size options\s*$")
_PAGE_SIZE = re.compile(r"^\s*[0-9]{2}-[0-9]{2}-[0-9]{2,3}\s*$")


def _size_from_url(url: str) -> SizeTriple | None:
    match = _URL_SIZE.search(urlsplit(url).path)
    return parse_size_triple(f"{match[1]}-{match[2]}") if match else None


def _sizes_on_page(soup: BeautifulSoup) -> list[SizeTriple]:
    label = soup.find(string=_SIZE_LABEL)
    if label is None:
        return []
    return [parse_size_triple(str(text)) for text in label.find_all_next(string=_PAGE_SIZE)]


def _choose_size(url: str, soup: BeautifulSoup) -> tuple[SizeTriple, SizeSource]:
    """Use the page's size, and the URL to confirm it or to pick between several."""
    from_url = _size_from_url(url)
    on_page = _sizes_on_page(soup)
    if not on_page:
        return required(from_url, "size"), SizeSource.URL
    if from_url is None:
        if len(set(on_page)) > 1:
            raise ParseError("several_sizes")
        return on_page[0], SizeSource.PAGE
    for size in on_page:
        if size[:2] == from_url[:2]:
            return size, SizeSource.PAGE
    raise ParseError("size_mismatch")


class AsdaAdapter(SitemapAdapter):
    retailer = Retailer.ASDA

    def is_candidate_url(self, url: str) -> bool:
        return _PATH.fullmatch(urlsplit(url).path) is not None and not is_sunglasses_url(url)

    def read_page(self, url: str, soup: BeautifulSoup) -> PageResult:
        product = find_product(soup)
        if product is None:
            return NotProduct()
        size, source = _choose_size(url, soup)
        details: dict[str, str] = {}
        for term in soup.find_all("dt"):
            following = term.find_next(["dt", "dd"])
            if following is None or following.name != "dd":
                continue
            label, value = text_of(term), text_of(following)
            if label and value:
                details.setdefault(label.casefold(), value)
        audience, gender = read_wearer(details.get("gender"))
        offer = child(product, "offers")
        return Parsed(
            sku=required(text_field(product, "gtin"), "sku"),
            name=required(text_field(product, "name"), "name"),
            brand=text_field(child(product, "brand"), "name"),
            model=details.get("model"),
            colours=split_colours(details.get("color", "")),
            lens=size.lens,
            bridge=size.bridge,
            arm=size.arm,
            size_source=source,
            price_pence=read_price(text_field(offer, "price"), text_field(offer, "priceCurrency")),
            audience=audience,
            gender=gender,
            availability=normalise_availability(text_field(offer, "availability")),
            image_url=product_image(product, soup),
        )
