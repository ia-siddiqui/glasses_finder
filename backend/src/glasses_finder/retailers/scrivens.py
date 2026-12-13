"""Scrivens: the shop's lists say who a frame is for, and product pages give its size."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from bs4 import BeautifulSoup, Tag

from glasses_finder.config import RetailerConfig
from glasses_finder.crawl.http import FetchResult, FetchStatus, PoliteClient
from glasses_finder.enums import Audience, Gender, Retailer, SizeSource
from glasses_finder.extract.html import parse_html, split_label, text_of
from glasses_finder.normalize import combine_genders, normalise_url, read_wearer, split_colours
from glasses_finder.retailers.base import Adapter, Discovery, DiscoveryError
from glasses_finder.retailers.results import (
    NotProduct,
    PageResult,
    Parsed,
    ParseError,
    read_price,
    read_size,
    required,
)

# Sunglasses also appear in the men's and women's lists.
SUNGLASSES_URL = "https://scrivens.com/product-category/glasses/?styles[]=sunglasses"
# Where the shop's own "Load more" button gets the rest of a list.
LOAD_MORE_URL = "https://scrivens.com/wp-content/themes/scrivens/ajax/product_list.php"
MAX_LIST_PAGES = 100
_CATEGORY = re.compile(r"categories\[\]=([a-z]+)")


@dataclass(slots=True)
class _Tile:
    """What a product's entry in the shop lists says about it."""

    brand: str | None
    colour: str
    wearers: list[tuple[Audience, Gender]] = field(default_factory=list)


def _list_page(result: FetchResult) -> BeautifulSoup:
    if result.status is not FetchStatus.OK:
        raise DiscoveryError("a product list could not be fetched")
    return parse_html(result.text)


def _hidden_filter(page: BeautifulSoup, element_id: str) -> str:
    value = text_of(page.find(id=element_id))
    if value is None:
        raise DiscoveryError("the product list page has changed")
    return value


def _last_page(page: BeautifulSoup) -> int:
    button = page.select_one(".loadmore")
    if button is None:
        return 1
    value = str(button.get("data-max-page"))
    if not value.isascii() or not value.isdigit() or int(value) > MAX_LIST_PAGES:
        raise DiscoveryError("a product list has an unexpected length")
    return int(value)


def _read_list(client: PoliteClient, url: str) -> dict[str, Tag]:
    """Return every product tile in a list, following its "Load more" button."""
    page = _list_page(client.get(url))
    filters = {
        "activeCategory": _hidden_filter(page, "mainCategoryFilter"),
        "activeFilters": _hidden_filter(page, "activeFilters"),
        "price": _hidden_filter(page, "priceFilters"),
        "order": "date||DESC",
    }
    # Only the list itself, because the menu also shows a few products.
    tiles = page.select(".products-listing li.product-tile")
    for number in range(2, _last_page(page) + 1):
        more = _list_page(client.post(LOAD_MORE_URL, {"page": str(number), **filters}))
        found = more.select("li.product-tile")
        if not found:
            raise DiscoveryError("a product list ended early")
        tiles.extend(found)
    products = {}
    for tile in tiles:
        link = tile.select_one("a[href*='/product/']")
        if link is None:
            raise DiscoveryError("a product in a list has no link")
        products[str(link["href"])] = tile
    return products


def _combine(wearers: list[tuple[Audience, Gender]]) -> tuple[Audience, Gender]:
    adult = [gender for audience, gender in wearers if audience is Audience.ADULT]
    return (Audience.ADULT, combine_genders(adult)) if adult else wearers[0]


class ScrivensAdapter(Adapter):
    retailer = Retailer.SCRIVENS
    can_skip_unchanged = False

    def __init__(self) -> None:
        self._tiles: dict[str, _Tile] = {}

    def discover(self, client: PoliteClient, settings: RetailerConfig) -> Discovery:
        slash = settings.trailing_slash
        sunglasses = {normalise_url(url, slash) for url in _read_list(client, SUNGLASSES_URL)}
        for start_url in settings.start_urls:
            category = _CATEGORY.search(start_url)
            wearer = read_wearer(category[1] if category else None)
            for link, tile in _read_list(client, start_url).items():
                url = normalise_url(link, slash)
                if url in sunglasses:
                    continue
                brand = text_of(tile.select_one(".brand-name"))
                colour = text_of(tile.select_one(".product-colour")) or ""
                self._tiles.setdefault(url, _Tile(brand, colour)).wearers.append(wearer)
        return Discovery(dict.fromkeys(self._tiles))

    def read_page(self, url: str, soup: BeautifulSoup) -> PageResult:
        block = soup.select_one(".wysiwyg")
        if block is None or block.select_one(".product-price") is None:
            return NotProduct()
        tile = self._tiles.get(url)
        if tile is None:
            # A product that has just left the shop lists.
            raise ParseError("not_in_shop_lists")
        details = dict(
            pair for text in block.stripped_strings if (pair := split_label(text)) is not None
        )
        size = read_size(details.get("measurements"))
        audience, gender = _combine(tile.wearers)
        name = required(text_of(block.find("h1")), "name")
        return Parsed(
            # A few products have a blank code.
            sku=details.get("code") or urlsplit(url).path.strip("/").rsplit("/", 1)[-1],
            name=name,
            brand=tile.brand,
            model=name,
            colours=split_colours(tile.colour),
            lens=size.lens,
            bridge=size.bridge,
            arm=size.arm,
            size_source=SizeSource.PAGE,
            price_pence=read_price(text_of(block.select_one(".product-price"))),
            audience=audience,
            gender=gender,
        )
