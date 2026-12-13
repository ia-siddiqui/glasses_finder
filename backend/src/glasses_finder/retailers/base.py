"""What every retailer adapter provides.

An adapter knows two things about its retailer: where the products are listed and
how to read one page. Delays, robots rules, retries, scheduling and storage are
handled for it. A new adapter object is created for every run, so it may remember
what it saw during discovery.
"""

from __future__ import annotations

import re
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import ClassVar
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from glasses_finder.config import RetailerConfig
from glasses_finder.crawl.http import PoliteClient
from glasses_finder.crawl.sitemap import read_sitemaps
from glasses_finder.enums import Retailer
from glasses_finder.extract.html import parse_html
from glasses_finder.normalize import NormalisationError, normalise_url
from glasses_finder.retailers.results import PageResult, ParseError, ParseFailure

# "acme-sun-53-17", "ed-sun" or "acme-sunglasses", but not "sunny" or "sunderland".
_SUNGLASSES_PATH = re.compile(r"sunglass|[-/]sun(?:[-/]|$)", re.IGNORECASE)


def is_sunglasses_url(url: str) -> bool:
    """Whether the address names the product as sunglasses.

    Some retailers list them beside their glasses with nothing else to tell them apart.
    """
    return _SUNGLASSES_PATH.search(urlsplit(url).path) is not None


class DiscoveryError(Exception):
    """The product list could not be read in full, so nothing may be changed."""


@dataclass(frozen=True, slots=True)
class Discovery:
    """Every product URL found, with its sitemap date where there is one.

    ``results`` is only set when the listing pages already contain everything, so
    the product pages do not need to be fetched.
    """

    urls: Mapping[str, datetime | None]
    results: Mapping[str, PageResult] | None = None


class Adapter(ABC):
    retailer: ClassVar[Retailer]
    # Off when part of a frame's data comes from elsewhere, because an unchanged
    # product page then does not mean that the frame is unchanged.
    can_skip_unchanged: ClassVar[bool] = True

    @abstractmethod
    def discover(self, client: PoliteClient, settings: RetailerConfig) -> Discovery:
        """List every product. Raises if the list is incomplete."""

    @abstractmethod
    def read_page(self, url: str, soup: BeautifulSoup) -> PageResult:
        """Read one product page, raising ``ParseError`` if a value is unusable."""

    def parse(self, url: str, html: str) -> PageResult:
        """Read one page without using the network."""
        try:
            return self.read_page(url, parse_html(html))
        except ParseError as error:
            return ParseFailure(error.reason)


class SitemapAdapter(Adapter):
    """An adapter whose products are all listed in the retailer's sitemap."""

    @abstractmethod
    def is_candidate_url(self, url: str) -> bool:
        """Whether a sitemap URL might be a pair of glasses."""

    def discover(self, client: PoliteClient, settings: RetailerConfig) -> Discovery:
        urls: dict[str, datetime | None] = {}
        for entry in read_sitemaps(client, settings.start_urls, settings.child_sitemap_pattern):
            try:
                url = normalise_url(entry.url, settings.trailing_slash)
            except NormalisationError:
                continue
            if self.is_candidate_url(url):
                urls[url] = entry.lastmod
        return Discovery(urls)
