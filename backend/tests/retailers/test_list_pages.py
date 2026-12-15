"""Retailers whose shop lists supply some or all of a frame's details.

Example pages are made up and copy only the structure of the real ones.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from decimal import Decimal
from typing import TYPE_CHECKING
from urllib.parse import parse_qs

import httpx
import pytest
import respx

from glasses_finder.config import load_config
from glasses_finder.crawl.http import PoliteClient
from glasses_finder.enums import Audience, Availability, Gender, Retailer, SizeSource
from glasses_finder.models import RETAILER_HOSTS
from glasses_finder.retailers.base import Discovery, DiscoveryError
from glasses_finder.retailers.perfect_glasses import PerfectGlassesAdapter
from glasses_finder.retailers.results import NotProduct, Parsed, ParseFailure
from glasses_finder.retailers.scrivens import LOAD_MORE_URL, SUNGLASSES_URL, ScrivensAdapter

if TYPE_CHECKING:
    from tests.conftest import FakeClock

CONFIG = load_config()


@pytest.fixture
def web() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as router:
        router.get(path="/robots.txt").respond(404)
        yield router


# Scrivens

SCRIVENS = CONFIG.retailers[Retailer.SCRIVENS]
MENS, WOMENS, UNISEX, CHILDRENS = SCRIVENS.start_urls


def tile(slug: str) -> str:
    return f"""<li class="product-tile"><a href="https://scrivens.com/product/{slug}/">
    <span class="brand-name"><strong>Acme</strong></span>
    <span class="product-colour">Blue</span></a></li>"""


def shop_list(*slugs: str, last_page: str | None = None, name: str = "x") -> str:
    button = f'<a class="loadmore" data-max-page="{last_page}">More</a>' if last_page else ""
    return f"""<nav><li class="product-tile"><a href="/product/in-the-menu/">x</a></li></nav>
    <div id="mainCategoryFilter">glasses</div><div id="activeFilters">{name}</div>
    <div id="priceFilters">0||400</div>
    <div class="products-listing">{"".join(map(tile, slugs))}</div>{button}"""


def product_page(size: str = "55*16*145", price: str = "£140") -> str:
    return f"""<p class="product-price">£999</p><div class="wysiwyg"><h1>ACM A1</h1>
    <p class="product-price">{price}</p>
    <p>Code: 1234567890 <br/>Measurements: {size}</p></div>"""


def scrivens_lists(web: respx.MockRouter, lists: dict[str, str]) -> None:
    for url in (SUNGLASSES_URL, MENS, WOMENS, UNISEX, CHILDRENS):
        web.get(url).respond(html=lists.get(url, shop_list()))


def discover_scrivens(clock: FakeClock) -> tuple[ScrivensAdapter, Discovery]:
    adapter = ScrivensAdapter()
    with PoliteClient("scrivens.com", sleep=clock.sleep, clock=clock) as client:
        return adapter, adapter.discover(client, SCRIVENS)


def scrivens_url(slug: str) -> str:
    return f"https://scrivens.com/product/{slug}/"


def test_scrivens_gets_wearers_from_lists(web: respx.MockRouter, clock: FakeClock) -> None:
    scrivens_lists(
        web,
        {
            SUNGLASSES_URL: shop_list("sunny"),
            MENS: shop_list("him", "both", "sunny", "any-age"),
            WOMENS: shop_list("her", "both"),
            UNISEX: shop_list("everyone"),
            CHILDRENS: shop_list("small", "any-age"),
        },
    )
    adapter, found = discover_scrivens(clock)

    expected = {
        "him": (Audience.ADULT, Gender.MEN),
        "her": (Audience.ADULT, Gender.WOMEN),
        "both": (Audience.ADULT, Gender.UNISEX),
        "everyone": (Audience.ADULT, Gender.UNISEX),
        "small": (Audience.KIDS, Gender.UNKNOWN),
        "any-age": (Audience.ADULT, Gender.MEN),
    }
    assert set(found.urls) == {scrivens_url(slug) for slug in expected}
    for slug, wearer in expected.items():
        result = adapter.parse(scrivens_url(slug), product_page())
        assert isinstance(result, Parsed)
        assert (result.audience, result.gender) == wearer


def test_scrivens_reads_every_field(web: respx.MockRouter, clock: FakeClock) -> None:
    scrivens_lists(web, {MENS: shop_list("him")})
    adapter, _ = discover_scrivens(clock)
    assert adapter.parse(scrivens_url("him"), product_page()) == Parsed(
        sku="1234567890",
        name="ACM A1",
        brand="Acme",
        model="ACM A1",
        colours=("Blue",),
        lens=Decimal(55),
        bridge=Decimal(16),
        arm=Decimal(145),
        size_source=SizeSource.PAGE,
        price_pence=14000,
        audience=Audience.ADULT,
        gender=Gender.MEN,
        availability=Availability.UNKNOWN,
    )


def test_scrivens_blank_code(web: respx.MockRouter, clock: FakeClock) -> None:
    scrivens_lists(web, {MENS: shop_list("him")})
    adapter, _ = discover_scrivens(clock)
    result = adapter.parse(scrivens_url("him"), product_page().replace("1234567890", " "))
    assert isinstance(result, Parsed)
    assert result.sku == "him"


def test_scrivens_page_failures(web: respx.MockRouter, clock: FakeClock) -> None:
    scrivens_lists(web, {MENS: shop_list("him")})
    adapter, _ = discover_scrivens(clock)
    url = scrivens_url("him")
    assert adapter.parse(url, "<h1>Hearing test</h1>") == NotProduct()
    assert adapter.parse(url, product_page(size="large")) == ParseFailure("unreadable_size")
    assert adapter.parse(url, product_page(price="POA")) == ParseFailure("unreadable_price")
    assert adapter.parse(scrivens_url("gone"), product_page()) == ParseFailure("not_in_shop_lists")


def test_scrivens_follows_load_more(web: respx.MockRouter, clock: FakeClock) -> None:
    scrivens_lists(web, {MENS: shop_list("a", last_page="3", name="mens")})
    more = web.post(LOAD_MORE_URL).mock(
        side_effect=[httpx.Response(200, html=tile("b")), httpx.Response(200, html=tile("c"))]
    )
    _, found = discover_scrivens(clock)

    assert set(found.urls) == {scrivens_url(slug) for slug in "abc"}
    forms = [parse_qs(call.request.content.decode()) for call in more.calls]
    assert [form["page"] for form in forms] == [["2"], ["3"]]
    assert forms[0]["activeFilters"] == ["mens"]


@pytest.mark.parametrize(
    ("page", "more", "message"),
    [
        (httpx.Response(404), None, "could not be fetched"),
        (httpx.Response(200, html="<p>New design</p>"), None, "has changed"),
        (httpx.Response(200, html=shop_list("a", last_page="2")), "", "ended early"),
        (httpx.Response(200, html=shop_list("a", last_page="9999")), None, "unexpected length"),
        (httpx.Response(200, html=shop_list("a", last_page="many")), None, "unexpected length"),
        (
            httpx.Response(
                200,
                html=shop_list().replace(
                    'listing">', 'listing">' + "<li class='product-tile'>x</li>"
                ),
            ),
            None,
            "has no link",
        ),
    ],
)
def test_scrivens_rejects_incomplete_lists(
    web: respx.MockRouter,
    clock: FakeClock,
    page: httpx.Response,
    more: str | None,
    message: str,
) -> None:
    scrivens_lists(web, {})
    web.get(MENS).mock(return_value=page)
    web.post(LOAD_MORE_URL).respond(html=more or "")
    with pytest.raises(DiscoveryError, match=message):
        discover_scrivens(clock)


# Perfect Glasses

PERFECT = CONFIG.retailers[Retailer.PERFECT_GLASSES]
MEN_LIST, WOMEN_LIST, KIDS_LIST = PERFECT.start_urls
PERFECT_SIZES = "<li>Lens Diameter - 49</li><li>Nose Bridge - 16</li><li>Arm Length - 142</li>"


def card(
    sku: int,
    category: str = "mens",
    *,
    name: str = "Acme",
    sizes: str = PERFECT_SIZES,
    price: str = '<span class="line-through">£46</span> £23',
    photos: str = "",
) -> str:
    return f"""<div class="product-box">{photos}<h4>
    <span id="ShortlistIcon{sku}"><a><i></i></a></span>
    <span id="ShortlistIconMbl{sku}"><a><i></i></a></span>
    <a href="/{category}-glasses/acme-{sku}.htm">{name} {sku}</a></h4>
    <h3>{price}</h3><ul>{sizes}</ul></div>"""


def listing(cards: Sequence[str], total: int | None = None, category: str = "mens") -> str:
    link = f"/cart/products.asp?CatName={category}-glasses&amp;PerPage=2&amp;PgNo=1"
    count = len(cards) if total is None else total
    return f'<p> {count} RESULTS </p>{"".join(cards)}<a href="{link}">1</a>'


def listing_page(number: int) -> str:
    host = RETAILER_HOSTS[Retailer.PERFECT_GLASSES]
    return f"https://{host}/cart/products.asp?CatName=mens-glasses&PerPage=2&PgNo={number}"


def perfect_lists(web: respx.MockRouter, lists: dict[str, str]) -> None:
    for url in (MEN_LIST, WOMEN_LIST, KIDS_LIST):
        web.get(url).respond(html=lists.get(url, listing([])))


def discover_perfect(clock: FakeClock) -> Discovery:
    host = RETAILER_HOSTS[Retailer.PERFECT_GLASSES]
    with PoliteClient(host, sleep=clock.sleep, clock=clock) as client:
        return PerfectGlassesAdapter().discover(client, PERFECT)


def perfect_url(sku: int, category: str = "mens") -> str:
    return f"https://www.perfectglasses.co.uk/{category}-glasses/acme-{sku}.htm"


def test_perfect_glasses_reads_every_field(web: respx.MockRouter, clock: FakeClock) -> None:
    perfect_lists(web, {MEN_LIST: listing([card(1)])})
    found = discover_perfect(clock)
    assert found.urls == {perfect_url(1): None}
    assert found.results == {
        perfect_url(1): Parsed(
            sku="1",
            name="Acme 1",
            lens=Decimal(49),
            bridge=Decimal(16),
            arm=Decimal(142),
            size_source=SizeSource.LISTING,
            price_pence=4600,  # not the £23 that needs a discount code
            audience=Audience.ADULT,
            gender=Gender.MEN,
            availability=Availability.UNKNOWN,
        )
    }


@pytest.mark.parametrize(
    ("photos", "expected"),
    [
        (
            '<img src="https://cdn.example.com/a.jpg" alt="Acme">'
            '<img src="/images/hover-image.gif" alt="Frame Measurement">',
            "https://cdn.example.com/a.jpg",
        ),
        ('<img src="https://cdn.example.com/m.gif" alt="Frame Measurement">', None),
        ('<img src="/images/a.jpg" alt="Acme">', None),
        ("", None),
    ],
)
def test_perfect_glasses_photo(
    web: respx.MockRouter, clock: FakeClock, photos: str, expected: str | None
) -> None:
    perfect_lists(web, {MEN_LIST: listing([card(1, photos=photos)])})
    result = (discover_perfect(clock).results or {})[perfect_url(1)]
    assert isinstance(result, Parsed)
    assert result.image_url == expected


def test_perfect_glasses_merges_lists(web: respx.MockRouter, clock: FakeClock) -> None:
    perfect_lists(
        web,
        {
            MEN_LIST: listing([card(1), card(2), card(3), card(4, sizes="")]),
            WOMEN_LIST: listing([card(2, "womens"), card(4, "womens"), card(5, "womens")]),
            KIDS_LIST: listing([card(3, "kids"), card(6, "kids")]),
        },
    )
    results = discover_perfect(clock).results
    assert results is not None
    wearers = {
        url: (result.audience, result.gender)
        for url, result in results.items()
        if isinstance(result, Parsed)
    }
    assert wearers == {
        perfect_url(1): (Audience.ADULT, Gender.MEN),
        perfect_url(2): (Audience.ADULT, Gender.UNISEX),
        perfect_url(3): (Audience.ADULT, Gender.MEN),
        perfect_url(5, "womens"): (Audience.ADULT, Gender.WOMEN),
        perfect_url(6, "kids"): (Audience.KIDS, Gender.UNKNOWN),
    }
    assert results[perfect_url(4)] == ParseFailure("missing_lens")


def test_perfect_glasses_adult_list_wins_over_kids(web: respx.MockRouter, clock: FakeClock) -> None:
    perfect_lists(
        web,
        {WOMEN_LIST: listing([card(1, "womens")]), KIDS_LIST: listing([card(1, "kids")])},
    )
    kids_first = PERFECT.model_copy(update={"start_urls": (KIDS_LIST, WOMEN_LIST)})
    with PoliteClient("www.perfectglasses.co.uk", sleep=clock.sleep, clock=clock) as client:
        results = PerfectGlassesAdapter().discover(client, kids_first).results
    assert results is not None
    (result,) = results.values()
    assert isinstance(result, Parsed)
    assert (result.audience, result.gender) == (Audience.ADULT, Gender.WOMEN)


def test_perfect_glasses_follows_pages(web: respx.MockRouter, clock: FakeClock) -> None:
    perfect_lists(web, {MEN_LIST: listing([card(1), card(2)], total=5)})
    web.get(listing_page(2)).respond(html=listing([card(3), card(4)], total=5))
    web.get(listing_page(3)).respond(html=listing([card(5)], total=5))
    assert set(discover_perfect(clock).urls) == {perfect_url(sku) for sku in range(1, 6)}


@pytest.mark.parametrize(
    ("html", "expected"),
    [
        (card(1, name="Acme Sunglasses"), NotProduct()),
        (card(1, price="£23"), ParseFailure("missing_price")),
        (card(1, sizes="<li>Lens Diameter - big</li>"), ParseFailure("unreadable_lens")),
    ],
)
def test_perfect_glasses_unusable_cards(
    web: respx.MockRouter, clock: FakeClock, html: str, expected: object
) -> None:
    perfect_lists(web, {MEN_LIST: listing([html])})
    assert discover_perfect(clock).results == {perfect_url(1): expected}


@pytest.mark.parametrize(
    ("page", "message"),
    [
        (httpx.Response(404), "could not be fetched"),
        (httpx.Response(200, html=card(1)), "no result count"),
        (httpx.Response(200, html=listing([card(1)], total=3)), "1 cards but says 3"),
        (httpx.Response(200, html=listing([card(1), card(2)], total=1)), "2 cards but says 1"),
        (httpx.Response(200, html=listing(['<div class="product-box"></div>'])), "has no ID"),
        (
            httpx.Response(200, html=listing([card(1).replace("<a href=", "<b href=")])),
            "has no link",
        ),
    ],
)
def test_perfect_glasses_rejects_incomplete_lists(
    web: respx.MockRouter, clock: FakeClock, page: httpx.Response, message: str
) -> None:
    perfect_lists(web, {})
    web.get(MEN_LIST).mock(return_value=page)
    # The shop repeats the first page when asked for one that does not exist.
    web.get(listing_page(2)).respond(html=listing([card(1)], total=3))
    with pytest.raises(DiscoveryError, match=message):
        discover_perfect(clock)
