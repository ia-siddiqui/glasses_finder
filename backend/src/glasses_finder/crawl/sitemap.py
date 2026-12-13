"""Read retailer sitemaps: plain or gzipped, single files or indexes of files."""

from __future__ import annotations

import re
import zlib
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime

from lxml import etree

from glasses_finder.crawl.http import FetchStatus, PoliteClient

# The sitemap standard's own limit for one uncompressed file.
MAX_SITEMAP_BYTES = 50 * 1024 * 1024
MAX_SITEMAP_FILES = 200
_GZIP_MAGIC = b"\x1f\x8b"


class SitemapError(Exception):
    """A sitemap could not be read completely, so it must not be used for removals."""


@dataclass(frozen=True, slots=True)
class SitemapEntry:
    url: str
    lastmod: datetime | None = None


@dataclass(frozen=True, slots=True)
class Sitemap:
    is_index: bool
    entries: tuple[SitemapEntry, ...]


def _decompress(content: bytes) -> bytes:
    if not content.startswith(_GZIP_MAGIC):
        if len(content) > MAX_SITEMAP_BYTES:
            raise SitemapError("sitemap is too large")
        return content
    decoder = zlib.decompressobj(wbits=zlib.MAX_WBITS | 16)
    try:
        data = decoder.decompress(content, MAX_SITEMAP_BYTES)
    except zlib.error as error:
        raise SitemapError(f"invalid gzip data: {error}") from error
    if decoder.unconsumed_tail:
        raise SitemapError("sitemap is too large")
    if not decoder.eof:
        raise SitemapError("gzip data is cut short")
    return data


def _parse_lastmod(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def _child_text(element: etree._Element, name: str) -> str | None:
    # Direct children only, so that <image:loc> is never mistaken for the page's <loc>.
    for child in element:
        if isinstance(child.tag, str) and etree.QName(child).localname == name:
            return (child.text or "").strip() or None
    return None


def parse_sitemap(content: bytes) -> Sitemap:
    """Parse one sitemap file. Repeated URLs keep their newest date."""
    parser = etree.XMLParser(resolve_entities=False, no_network=True, remove_comments=True)
    try:
        root = etree.fromstring(_decompress(content).strip(), parser)
    except etree.XMLSyntaxError as error:
        raise SitemapError(f"invalid XML: {error}") from error
    kind = etree.QName(root).localname
    if kind not in ("urlset", "sitemapindex"):
        raise SitemapError(f"not a sitemap: <{kind}>")

    found: dict[str, datetime | None] = {}
    for element in root:
        url = _child_text(element, "loc")
        if url is None:
            continue
        lastmod = _parse_lastmod(_child_text(element, "lastmod"))
        previous = found.get(url)
        if previous is None or (lastmod is not None and lastmod > previous):
            found[url] = lastmod
    return Sitemap(
        is_index=kind == "sitemapindex",
        entries=tuple(SitemapEntry(url, lastmod) for url, lastmod in found.items()),
    )


def read_sitemaps(
    client: PoliteClient, start_urls: Iterable[str], child_pattern: str | None = None
) -> list[SitemapEntry]:
    """Follow sitemap indexes and return every page entry.

    Any unreadable file raises ``SitemapError``. A partial list would make
    products in the missing file look as though they had been withdrawn.
    """
    queue = list(start_urls)
    seen = set(queue)
    entries: list[SitemapEntry] = []
    position = 0
    while position < len(queue):
        if position >= MAX_SITEMAP_FILES:
            raise SitemapError(f"more than {MAX_SITEMAP_FILES} sitemap files")
        url = queue[position]
        position += 1
        result = client.get(url)
        if result.status is not FetchStatus.OK:
            raise SitemapError(f"could not fetch {url}: {result.reason or result.status.value}")
        sitemap = parse_sitemap(result.content)
        if not sitemap.is_index:
            entries.extend(sitemap.entries)
            continue
        children = [
            entry.url
            for entry in sitemap.entries
            if child_pattern is None or re.search(child_pattern, entry.url)
        ]
        if not children:
            raise SitemapError(f"no matching sitemaps listed in {url}")
        for child in children:
            if child not in seen:
                seen.add(child)
                queue.append(child)
    return entries
