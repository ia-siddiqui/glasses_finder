from __future__ import annotations

import gzip
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import TYPE_CHECKING

import pytest
import respx

from glasses_finder.crawl import sitemap as sitemap_module
from glasses_finder.crawl.http import PoliteClient
from glasses_finder.crawl.sitemap import (
    SitemapEntry,
    SitemapError,
    parse_sitemap,
    read_sitemaps,
)

if TYPE_CHECKING:
    from tests.conftest import FakeClock

BASE = "https://shop.test"
NS = 'xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"'


def urlset(*urls: str) -> bytes:
    body = "".join(f"<url><loc>{url}</loc></url>" for url in urls)
    return f"<urlset {NS}>{body}</urlset>".encode()


def index(*urls: str) -> bytes:
    body = "".join(f"<sitemap><loc>{url}</loc></sitemap>" for url in urls)
    return f"<sitemapindex {NS}>{body}</sitemapindex>".encode()


def test_reads_locations_dates_cdata_and_ignores_images() -> None:
    content = f"""﻿<?xml version="1.0" encoding="UTF-8"?>
    <?xml-stylesheet href="style.xsl"?>
    <urlset {NS} xmlns:image="http://www.google.com/schemas/sitemap-image/1.1">
      <!-- generated -->
      <url><loc> {BASE}/a?x=1&amp;y=2 </loc><lastmod>2026-12-01</lastmod></url>
      <url><image:image><image:loc>{BASE}/a.jpg</image:loc></image:image>
        <loc><![CDATA[{BASE}/b]]></loc><lastmod>2026-12-01T10:00:00+01:00</lastmod></url>
      <url><loc>{BASE}/c</loc><lastmod>yesterday</lastmod></url>
      <url><loc/></url>
    </urlset>""".encode()

    assert parse_sitemap(content).entries == (
        SitemapEntry(f"{BASE}/a?x=1&y=2", datetime(2026, 12, 1, tzinfo=UTC)),
        SitemapEntry(f"{BASE}/b", datetime(2026, 12, 1, 9, tzinfo=UTC)),
        SitemapEntry(f"{BASE}/c", None),
    )


def test_repeated_urls_keep_the_newest_date() -> None:
    dates = ["2026-12-02", "2026-12-03", "", "2026-12-01"]
    rows = "".join(f"<url><loc>{BASE}/a</loc><lastmod>{date}</lastmod></url>" for date in dates)
    entries = parse_sitemap(f"<urlset>{rows}</urlset>".encode()).entries
    assert entries == (SitemapEntry(f"{BASE}/a", datetime(2026, 12, 3, tzinfo=UTC)),)


def test_gzipped_files_are_recognised_by_content() -> None:
    assert parse_sitemap(gzip.compress(urlset(f"{BASE}/a"))) == parse_sitemap(urlset(f"{BASE}/a"))


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"<html><body>Not found</body></html>",
        urlset(f"{BASE}/a")[:-5],
        gzip.compress(urlset(f"{BASE}/a"))[:-10],
        b"\x1f\x8bnot really gzip",
    ],
)
def test_broken_files_are_rejected(content: bytes) -> None:
    with pytest.raises(SitemapError):
        parse_sitemap(content)


@pytest.mark.parametrize("compress", [False, True])
def test_oversized_files_are_rejected(monkeypatch: pytest.MonkeyPatch, compress: bool) -> None:
    monkeypatch.setattr(sitemap_module, "MAX_SITEMAP_BYTES", 1000)
    content = urlset(*(f"{BASE}/{number}" for number in range(1000)))
    with pytest.raises(SitemapError, match="too large"):
        parse_sitemap(gzip.compress(content) if compress else content)


def test_external_entities_are_not_loaded() -> None:
    content = (
        b'<!DOCTYPE urlset [<!ENTITY x SYSTEM "file:///etc/hosts">]>'
        b"<urlset><url><loc>&x;</loc></url></urlset>"
    )
    assert parse_sitemap(content).entries == ()


@pytest.fixture
def web() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{BASE}/robots.txt").respond(404)
        yield router


@pytest.fixture
def client(web: respx.MockRouter, clock: FakeClock) -> Iterator[PoliteClient]:
    with PoliteClient("shop.test", sleep=clock.sleep, clock=clock) as polite:
        yield polite


def test_index_is_followed_once_per_file(web: respx.MockRouter, client: PoliteClient) -> None:
    web.get(f"{BASE}/index.xml").respond(
        content=index(f"{BASE}/1.xml", f"{BASE}/2.xml.gz", f"{BASE}/index.xml")
    )
    web.get(f"{BASE}/1.xml").respond(content=urlset(f"{BASE}/a"))
    web.get(f"{BASE}/2.xml.gz").respond(content=gzip.compress(urlset(f"{BASE}/b")))

    entries = read_sitemaps(client, [f"{BASE}/index.xml"])

    assert [entry.url for entry in entries] == [f"{BASE}/a", f"{BASE}/b"]
    assert client.request_count == 4


def test_pattern_limits_which_child_files_are_read(
    web: respx.MockRouter, client: PoliteClient
) -> None:
    web.get(f"{BASE}/index.xml").respond(
        content=index(f"{BASE}/post-sitemap.xml", f"{BASE}/product-sitemap.xml")
    )
    web.get(f"{BASE}/product-sitemap.xml").respond(content=urlset(f"{BASE}/a"))
    pattern = r"/product-sitemap[0-9]*\.xml$"
    assert len(read_sitemaps(client, [f"{BASE}/index.xml"], pattern)) == 1

    with pytest.raises(SitemapError, match="no matching sitemaps"):
        read_sitemaps(client, [f"{BASE}/index.xml"], "/frames-")


@pytest.mark.parametrize("code", [404, 400])
def test_one_unreadable_file_fails_the_whole_read(
    web: respx.MockRouter, client: PoliteClient, code: int
) -> None:
    web.get(f"{BASE}/index.xml").respond(content=index(f"{BASE}/1.xml", f"{BASE}/2.xml"))
    web.get(f"{BASE}/1.xml").respond(content=urlset(f"{BASE}/a"))
    web.get(f"{BASE}/2.xml").respond(code)
    with pytest.raises(SitemapError, match="could not fetch"):
        read_sitemaps(client, [f"{BASE}/index.xml"])


def test_file_count_is_limited(
    web: respx.MockRouter, client: PoliteClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sitemap_module, "MAX_SITEMAP_FILES", 1)
    web.get(f"{BASE}/index.xml").respond(content=index(f"{BASE}/1.xml"))
    with pytest.raises(SitemapError, match="more than 1"):
        read_sitemaps(client, [f"{BASE}/index.xml"])
