"""Perfect Glasses: listing pages already show every frame's size and price."""

from __future__ import annotations

import re
from dataclasses import replace
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from glasses_finder.config import RetailerConfig
from glasses_finder.crawl.http import FetchStatus, PoliteClient
from glasses_finder.enums import Audience, Gender, Retailer, SizeSource
from glasses_finder.extract.html import parse_html, split_label, text_of
from glasses_finder.normalize import combine_genders, image_url, normalise_url, read_wearer
from glasses_finder.retailers.base import Adapter, Discovery, DiscoveryError
from glasses_finder.retailers.results import (
    NotProduct,
    PageResult,
    Parsed,
    ParseError,
    ParseFailure,
    read_mm,
    read_price,
    required,
)

_CARD_ID = re.compile(r"^ShortlistIcon([0-9]+)$")
_TOTAL = re.compile(r"^\s*([0-9]+)\s+RESULTS?\s*$", re.IGNORECASE)
_PAGE_LINK = re.compile(r"([?&]PgNo=)[0-9]+$")
_CATEGORY = re.compile(r"/(mens|womens|kids)-glasses$")


def _card_id(card: Tag) -> str:
    icon = card.find(id=_CARD_ID)
    match = _CARD_ID.match(str(icon["id"])) if icon is not None else None
    if match is None:
        raise DiscoveryError("a product card has no ID")
    return match[1]


def _photo(card: Tag) -> str | None:
    """The frame's photo. Cards also show a measuring diagram, which is skipped."""
    for image in card.find_all("img"):
        found = image_url(image.get("src"))
        if found is not None and "measurement" not in str(image.get("alt", "")).casefold():
            return found
    return None


def _read_card(card: Tag, sku: str, wearer: tuple[Audience, Gender]) -> PageResult:
    name = text_of(card.select_one("h4 > a"))
    if name is not None and "sunglasses" in name.casefold():
        return NotProduct()
    details = dict(
        pair
        for item in card.find_all("li")
        if (pair := split_label(item.get_text(" "), " - ")) is not None
    )
    try:
        return Parsed(
            sku=sku,
            name=required(name, "name"),
            # Called "diameter" here, but it is the lens width.
            lens=read_mm(details.get("lens diameter"), "lens"),
            bridge=read_mm(details.get("nose bridge"), "bridge"),
            arm=read_mm(details.get("arm length"), "arm"),
            size_source=SizeSource.LISTING,
            # The lower price beside it needs a discount code.
            price_pence=read_price(text_of(card.select_one("h3 .line-through"))),
            audience=wearer[0],
            gender=wearer[1],
            image_url=_photo(card),
        )
    except ParseError as error:
        return ParseFailure(error.reason)


def _merge(first: PageResult, second: PageResult) -> PageResult:
    """Combine a frame's entries in two lists. Men's and women's means unisex."""
    if not isinstance(first, Parsed) or not isinstance(second, Parsed):
        return first
    if second.audience is Audience.KIDS:
        return first
    if first.audience is Audience.KIDS:
        return second
    return replace(first, gender=combine_genders([first.gender, second.gender]))


def _cards(client: PoliteClient, url: str) -> tuple[BeautifulSoup, dict[str, Tag]]:
    result = client.get(url)
    if result.status is not FetchStatus.OK:
        raise DiscoveryError("a listing page could not be fetched")
    page = parse_html(result.text)
    return page, {_card_id(card): card for card in page.select(".product-box")}


def _read_listing(client: PoliteClient, url: str) -> dict[str, Tag]:
    """Return every card in a listing, and fail if any are missing."""
    page, cards = _cards(client, url)
    total = _TOTAL.match(str(page.find(string=_TOTAL)))
    if total is None:
        raise DiscoveryError("a listing page has no result count")
    expected = int(total[1])
    link = page.find("a", href=_PAGE_LINK)
    number = 1
    while link is not None and len(cards) < expected:
        number += 1
        address = _PAGE_LINK.sub(rf"\g<1>{number}", urljoin(url, str(link["href"])))
        _, found = _cards(client, address)
        if found.keys() <= cards.keys():
            break
        cards |= found
    if len(cards) != expected:
        raise DiscoveryError(f"a listing has {len(cards)} cards but says {expected}")
    return cards


class PerfectGlassesAdapter(Adapter):
    retailer = Retailer.PERFECT_GLASSES

    def discover(self, client: PoliteClient, settings: RetailerConfig) -> Discovery:
        urls: dict[str, str] = {}
        results: dict[str, PageResult] = {}
        for start_url in settings.start_urls:
            category = _CATEGORY.search(start_url)
            wearer = read_wearer(category[1] if category else None)
            for sku, card in _read_listing(client, start_url).items():
                result = _read_card(card, sku, wearer)
                if sku in results:
                    results[sku] = _merge(results[sku], result)
                    continue
                link = card.select_one("h4 > a")
                if link is None:
                    raise DiscoveryError("a product card has no link")
                urls[sku] = normalise_url(urljoin(start_url, str(link.get("href"))))
                results[sku] = result
        by_url = {urls[sku]: result for sku, result in results.items()}
        return Discovery(dict.fromkeys(by_url), by_url)

    def read_page(self, url: str, soup: BeautifulSoup) -> PageResult:
        raise NotImplementedError("frames are read from the listing pages")
