"""Retailers whose frames each have their own page.

The pages here are small, made-up examples that copy the structure of the real
ones. They contain no retailer's actual products.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import pytest

from glasses_finder.enums import Audience, Availability, Gender, Retailer, SizeSource
from glasses_finder.retailers.base import SitemapAdapter
from glasses_finder.retailers.registry import ADAPTERS
from glasses_finder.retailers.results import NotProduct, PageResult, Parsed, ParseFailure

ASDA_URL = "https://opticians.asda.com/glasses/details/acme-a1-53-17"
VISION_URL = "https://www.visionexpress.com/glasses/acme-a1/1234567890123"
DIRECT_URL = "https://www.directsight.co.uk/glasses/acme/"
G2Y_URL = "https://www.glasses2you.co.uk/acme-a1"
FEEL_URL = "https://www.feelgoodcontacts.com/glasses/acme-a1-black-51"


def jsonld(value: Any) -> str:
    return f'<script type="application/ld+json">{json.dumps(value)}</script>'


def product(**changes: Any) -> dict[str, Any]:
    """A schema.org product. Passing ``None`` removes a field."""
    values: dict[str, Any] = {
        "@type": "Product",
        "name": "Acme A1",
        "sku": "SKU1",
        "gtin": "123456789012",
        "brand": {"@type": "Brand", "name": "Acme"},
        "offers": {
            "@type": "Offer",
            "price": "49.00",
            "priceCurrency": "GBP",
            "availability": "https://schema.org/InStock",
        },
    } | changes
    return {key: value for key, value in values.items() if value is not None}


def offer(**changes: Any) -> dict[str, Any]:
    return product()["offers"] | changes


def parse(retailer: Retailer, url: str, html: str) -> PageResult:
    return ADAPTERS[retailer]().parse(url, f"<html><body>{html}</body></html>")


def parsed(result: PageResult) -> Parsed:
    assert isinstance(result, Parsed), result
    return result


@pytest.mark.parametrize(
    ("retailer", "url", "expected"),
    [
        (Retailer.ASDA, ASDA_URL, True),
        (Retailer.ASDA, "https://opticians.asda.com/contact-lenses/details/daily-30", False),
        (Retailer.ASDA, "https://opticians.asda.com/glasses/details/a/b", False),
        (Retailer.ASDA, "https://opticians.asda.com/glasses/details/acme-sun-a1-53-17", False),
        (Retailer.ASDA, "https://opticians.asda.com/glasses/details/sunderland-a1-53-17", True),
        (Retailer.VISION_EXPRESS, VISION_URL, True),
        (Retailer.VISION_EXPRESS, "https://www.visionexpress.com/glasses/acme", False),
        (Retailer.VISION_EXPRESS, "https://www.visionexpress.com/sunglasses/acme/123", False),
        (Retailer.DIRECT_SIGHT, DIRECT_URL, True),
        (Retailer.DIRECT_SIGHT, "https://www.directsight.co.uk/glasses/mens/round/", False),
        (Retailer.DIRECT_SIGHT, "https://www.directsight.co.uk/sunglasses/acme/", False),
        (Retailer.DIRECT_SIGHT, "https://www.directsight.co.uk/glasses/ed-sun/", False),
        (Retailer.GLASSES2YOU, G2Y_URL, True),
        (Retailer.GLASSES2YOU, "https://www.glasses2you.co.uk/blog/acme", False),
        (Retailer.GLASSES2YOU, "https://www.glasses2you.co.uk/acme-sunglasses-black", False),
        (Retailer.GLASSES2YOU, "https://www.glasses2you.co.uk/", False),
        (Retailer.FEEL_GOOD_CONTACTS, FEEL_URL, True),
        (Retailer.FEEL_GOOD_CONTACTS, "https://www.feelgoodcontacts.com/sunglasses/a", False),
        (Retailer.FEEL_GOOD_CONTACTS, "https://www.feelgoodcontacts.com/glasses/a/b", False),
    ],
)
def test_candidate_urls(retailer: Retailer, url: str, expected: bool) -> None:
    adapter = ADAPTERS[retailer]()
    assert isinstance(adapter, SitemapAdapter)
    assert adapter.is_candidate_url(url) is expected


# Asda


def asda(
    *, data: str | None = None, sizes: str = "<a>53-17-145</a>", gender: str = "Female"
) -> str:
    return f"""{jsonld(product()) if data is None else data}
    <div>Size options</div><div>{sizes}</div>
    <dt>Model</dt><dd>A1</dd><dt>Color</dt><dd>Grey</dd><dt>Material</dt>
    <dt>Gender</dt><dd>{gender}</dd>"""


def test_asda_reads_every_field() -> None:
    assert parse(Retailer.ASDA, ASDA_URL, asda()) == Parsed(
        sku="123456789012",
        name="Acme A1",
        brand="Acme",
        model="A1",
        colours=("Grey",),
        lens=Decimal(53),
        bridge=Decimal(17),
        arm=Decimal(145),
        size_source=SizeSource.PAGE,
        price_pence=4900,
        audience=Audience.ADULT,
        gender=Gender.WOMEN,
        availability=Availability.IN_STOCK,
    )


@pytest.mark.parametrize(
    ("ending", "sizes", "expected"),
    [
        ("53-17", "", (53, 17, None, SizeSource.URL)),
        ("53x17", "", (53, 17, None, SizeSource.URL)),
        ("53-17-dark-red", "", (53, 17, None, SizeSource.URL)),
        ("53-17", "<a>51-16-140</a><a>53-17-145</a>", (53, 17, 145, SizeSource.PAGE)),
        ("round", "<a>51-16-140</a>", (51, 16, 140, SizeSource.PAGE)),
    ],
)
def test_asda_size_sources(ending: str, sizes: str, expected: tuple[object, ...]) -> None:
    url = f"https://opticians.asda.com/glasses/details/acme-{ending}"
    result = parsed(parse(Retailer.ASDA, url, asda(sizes=sizes)))
    assert (result.lens, result.bridge, result.arm, result.size_source) == expected


@pytest.mark.parametrize(
    ("ending", "sizes", "reason"),
    [
        ("53-17", "<a>51-16-140</a>", "size_mismatch"),
        ("round", "<a>51-16-140</a><a>53-17-145</a>", "several_sizes"),
        ("round", "", "missing_size"),
    ],
)
def test_asda_never_guesses_a_size(ending: str, sizes: str, reason: str) -> None:
    url = f"https://opticians.asda.com/glasses/details/acme-{ending}"
    assert parse(Retailer.ASDA, url, asda(sizes=sizes)) == ParseFailure(reason)


def test_asda_size_without_its_label_is_ignored() -> None:
    html = jsonld(product()) + "<p>Example size:</p><b>50-18-140</b>"
    url = "https://opticians.asda.com/glasses/details/acme-round"
    assert parse(Retailer.ASDA, url, html) == ParseFailure("missing_size")


def test_asda_children() -> None:
    result = parsed(parse(Retailer.ASDA, ASDA_URL, asda(gender="Children")))
    assert (result.audience, result.gender) == (Audience.KIDS, Gender.UNKNOWN)


# Vision Express


def measure(name: str, value: object, unit: str | None = "MMT") -> dict[str, object]:
    return {"@type": "PropertyValue", "name": name, "value": value, "unitCode": unit}


VISION_SIZES = [
    measure("lensWidth", 56),
    measure("bridgeWidth", 18),
    measure("templeArmLength", 150),
    {"name": "brandModelCode", "value": "A1"},
]


def vision(page: str = "", **changes: Any) -> str:
    values = {
        "category": "Optical",
        "color": "Black",
        "audience": {"suggestedGender": "unisex"},
        "additionalProperty": VISION_SIZES,
    }
    item = product(**(values | changes))
    return jsonld({"@graph": [{"@type": "OnlineStore"}, item]}) + page


def test_vision_express_reads_every_field() -> None:
    assert parse(Retailer.VISION_EXPRESS, VISION_URL, vision()) == Parsed(
        sku="SKU1",
        name="Acme A1",
        brand="Acme",
        model="A1",
        colours=("Black",),
        lens=Decimal(56),
        bridge=Decimal(18),
        arm=Decimal(150),
        size_source=SizeSource.STRUCTURED_DATA,
        price_pence=4900,
        audience=Audience.ADULT,
        gender=Gender.UNISEX,
        availability=Availability.IN_STOCK,
    )


def page_genders(*values: list[str]) -> str:
    entries = [{"specificationAttribute": "genderUnlocalized", "value": item} for item in values]
    return f"<script>{json.dumps(entries, separators=(',', ':'))}</script>"


@pytest.mark.parametrize(
    ("page", "name", "expected"),
    [
        (page_genders(["Children"]), "Acme A1", (Audience.KIDS, Gender.UNKNOWN)),
        (page_genders(["Women", "Men"]), "Acme A1", (Audience.ADULT, Gender.UNISEX)),
        (page_genders(["Men"], ["Men"]), "Acme A1", (Audience.ADULT, Gender.MEN)),
        (page_genders(["Men"]).replace('"', '\\"'), "Acme A1", (Audience.ADULT, Gender.MEN)),
        (page_genders(["Men"], ["Women"]), "Acme A1", (Audience.ADULT, Gender.UNKNOWN)),
        ("", "Acme Children's Glasses", (Audience.KIDS, Gender.UNKNOWN)),
        ("", "Acme Juniors A1", (Audience.KIDS, Gender.UNKNOWN)),
        ("", "Acme A1", (Audience.ADULT, Gender.UNKNOWN)),
    ],
)
def test_vision_express_wearer_without_an_audience(
    page: str, name: str, expected: tuple[Audience, Gender]
) -> None:
    html = vision(page, audience=None, name=name)
    result = parsed(parse(Retailer.VISION_EXPRESS, VISION_URL, html))
    assert (result.audience, result.gender) == expected


def test_vision_express_arm_length_is_optional() -> None:
    html = vision(additionalProperty=VISION_SIZES[:2])
    assert parsed(parse(Retailer.VISION_EXPRESS, VISION_URL, html)).arm is None


@pytest.mark.parametrize(
    ("entries", "reason"),
    [
        (None, "missing_lens"),
        (VISION_SIZES[:1], "missing_bridge"),
        ([measure("lensWidth", 5.6, "CMT"), VISION_SIZES[1]], "unexpected_unit_lens"),
        ([measure("lensWidth", "wide"), VISION_SIZES[1]], "unreadable_lens"),
    ],
)
def test_vision_express_size_failures(entries: list[Any] | None, reason: str) -> None:
    html = vision(additionalProperty=entries)
    assert parse(Retailer.VISION_EXPRESS, VISION_URL, html) == ParseFailure(reason)


# Direct Sight


def direct(**changes: Any) -> str:
    values = {
        "color": "BLACK, Tortoise, black",
        "size": "51-17-140",
        "additionalProperty": [
            measure("Lens width", 51),
            measure("Bridge width", 17),
            measure("Gender", "womens", None),
        ],
    }
    return jsonld(product(**(values | changes)))


def test_direct_sight_reads_every_field() -> None:
    assert parse(Retailer.DIRECT_SIGHT, DIRECT_URL, direct()) == Parsed(
        sku="SKU1",
        name="Acme A1",
        brand="Acme",
        colours=("Black", "Tortoise"),
        lens=Decimal(51),
        bridge=Decimal(17),
        arm=Decimal(140),
        size_source=SizeSource.STRUCTURED_DATA,
        price_pence=4900,
        audience=Audience.ADULT,
        gender=Gender.WOMEN,
        availability=Availability.IN_STOCK,
    )


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"size": "52-17-140"}, "size_mismatch"),
        ({"size": None}, "missing_size"),
        ({"size": "medium"}, "unreadable_size"),
        ({"additionalProperty": []}, "missing_lens"),
    ],
)
def test_direct_sight_size_failures(changes: dict[str, Any], reason: str) -> None:
    result = parse(Retailer.DIRECT_SIGHT, DIRECT_URL, direct(**changes))
    assert result == ParseFailure(reason)


# Glasses2You

G2Y_TABLE = """<table>
  <tr><td>Frame Width</td><td>Lens Diameter<br></td><td>Nose Bridge</td><td>Arm length</td></tr>
  <tr><td><img></td><td><img></td><td><img></td><td><img></td></tr>
  <tr><td>135mm</td><td>53mm</td><td>16mm</td><td>145mm</td></tr>
</table>"""
G2Y_LIST = """<ul><li>Colour: Red</li><li>Lens width: 53mm</li><li>Nose bridge: 16 mm</li>
<li>Arm length: 145mm</li><li>Lightweight</li></ul>"""


def g2y(
    sizes: str = G2Y_TABLE,
    gender: str = "Ladies",
    option: str = "<div class='product-option'><strong>Black &amp; Blue</strong></div>",
    **changes: Any,
) -> str:
    return f"""{jsonld(product(**changes))}
    <div id="product-container">{option}
      <h6>Sprung hinge?</h6><h3>Yes</h3>
      <h6>Gender</h6> <h3><span>{gender}</span></h3>{sizes}
    </div>
    <div>Recently viewed <ul><li>Lens width: 40mm</li></ul></div>"""


def test_glasses2you_reads_every_field() -> None:
    assert parse(Retailer.GLASSES2YOU, G2Y_URL, g2y()) == Parsed(
        sku="SKU1",
        name="Acme A1",
        brand=None,  # its structured data always names the shop
        colours=("Black & Blue",),
        lens=Decimal(53),
        bridge=Decimal(16),
        arm=Decimal(145),
        size_source=SizeSource.PAGE,
        price_pence=4900,
        audience=Audience.ADULT,
        gender=Gender.WOMEN,
        availability=Availability.UNKNOWN,  # its "in stock" is unreliable
    )


def test_glasses2you_table_and_list_agree() -> None:
    result = parsed(parse(Retailer.GLASSES2YOU, G2Y_URL, g2y(G2Y_TABLE + G2Y_LIST)))
    assert (result.lens, result.bridge, result.arm) == (53, 16, 145)


def test_glasses2you_sizes_without_a_unit() -> None:
    result = parsed(parse(Retailer.GLASSES2YOU, G2Y_URL, g2y(G2Y_TABLE.replace("mm", ""))))
    assert (result.lens, result.bridge, result.arm) == (53, 16, 145)


def test_glasses2you_drops_a_disputed_arm_length() -> None:
    html = g2y(G2Y_TABLE + "<ul><li>Temple Length: 140 mm</li></ul>")
    result = parsed(parse(Retailer.GLASSES2YOU, G2Y_URL, html))
    assert (result.lens, result.bridge, result.arm) == (53, 16, None)


def test_glasses2you_list_alone_is_enough() -> None:
    result = parsed(parse(Retailer.GLASSES2YOU, G2Y_URL, g2y(G2Y_LIST, option="", sku=None)))
    assert (result.lens, result.colours, result.sku) == (53, ("Red",), "acme-a1")


def test_glasses2you_believes_out_of_stock() -> None:
    html = g2y(offers=offer(availability="https://schema.org/OutOfStock"))
    result = parsed(parse(Retailer.GLASSES2YOU, G2Y_URL, html))
    assert result.availability is Availability.OUT_OF_STOCK


@pytest.mark.parametrize(
    ("sizes", "reason"),
    [
        (G2Y_TABLE + "<ul><li>Lens width: 58mm</li></ul>", "size_mismatch"),
        (G2Y_TABLE + "<ul><li>Bridge Width: 18 mm</li></ul>", "size_mismatch"),
        ("<ul><li>Lens width: 5.3cm</li></ul>", "unreadable_lens"),
        ("<ul><li>Lens width: 53mm</li></ul>", "missing_bridge"),
        ("<table><tr><td>Lens Diameter</td></tr></table>", "missing_lens"),
    ],
)
def test_glasses2you_size_failures(sizes: str, reason: str) -> None:
    assert parse(Retailer.GLASSES2YOU, G2Y_URL, g2y(sizes)) == ParseFailure(reason)


@pytest.mark.parametrize(
    "html",
    [
        g2y("", gender="N/A"),
        g2y("<ul><li>Lens width: n/a</li></ul>", name="Acme Prescription Sunglasses"),
        g2y(name="Acme A1 - Polarised"),
        jsonld(product()),
        jsonld(product()) + "<div id='product-container'></div>",
    ],
    ids=["glasses case", "sunglasses", "polarised", "no product block", "no details"],
)
def test_glasses2you_rejects_other_products(html: str) -> None:
    assert parse(Retailer.GLASSES2YOU, G2Y_URL, html) == NotProduct()


# Feel Good Contacts


def feel(
    sizes: str = "<a class='lbl active'><b>Medium</b> - (51-18-140)</a>",
    gender: str = "<li><div class='lft'>Gender</div><div class='rht'><a>Men</a></div></li>",
    **changes: Any,
) -> str:
    return f"""{jsonld(product(**({"category": "Glasses"} | changes)))}
    <div class="fltrTitle">Gender</div><div class="sizes">{sizes}</div>
    <ul class="sunglass-features">{gender}<li><div class="lft">Type</div></li>
    <li><div class="lft">Colour</div><div class="rht">Purple/Havana</div></li></ul>"""


def test_feel_good_contacts_reads_every_field() -> None:
    assert parse(Retailer.FEEL_GOOD_CONTACTS, FEEL_URL, feel()) == Parsed(
        sku="SKU1",
        name="Acme A1",
        brand="Acme",
        colours=("Purple/Havana",),
        lens=Decimal(51),
        bridge=Decimal(18),
        arm=Decimal(140),
        size_source=SizeSource.PAGE,
        price_pence=4900,
        audience=Audience.ADULT,
        gender=Gender.MEN,
        availability=Availability.IN_STOCK,
    )


def test_feel_good_contacts_uses_the_active_size() -> None:
    sizes = "<a class='lbl'>S - (49-18-140)</a><a class='lbl active'>M - (52-18-145)</a>"
    result = parsed(parse(Retailer.FEEL_GOOD_CONTACTS, FEEL_URL, feel(sizes)))
    assert result.lens == 52


@pytest.mark.parametrize(
    ("sizes", "reason"),
    [
        ("", "missing_size"),
        ("<a class='lbl'>S - (49-18-140)</a>", "missing_size"),
        ("<a class='lbl active'>Medium</a>", "missing_size"),
        ("<a class='lbl active'>Medium (one size)</a>", "unreadable_size"),
    ],
)
def test_feel_good_contacts_size_failures(sizes: str, reason: str) -> None:
    result = parse(Retailer.FEEL_GOOD_CONTACTS, FEEL_URL, feel(sizes))
    assert result == ParseFailure(reason)


@pytest.mark.parametrize(
    ("name", "agrees"),
    [
        ("Acme A1 Black 51", True),
        ("Acme A1 Black 51 Polarised", True),
        ("Acme A1 Black 59", False),
        ("Acme A1 Black 59 Polarised", False),
        ("Acme A1 Black", True),
        ("Acme 1059", True),
    ],
)
def test_feel_good_contacts_checks_the_size_in_the_name(name: str, agrees: bool) -> None:
    result = parse(Retailer.FEEL_GOOD_CONTACTS, FEEL_URL, feel(name=name))
    assert isinstance(result, Parsed) if agrees else result == ParseFailure("size_mismatch")


# Behaviour shared by all of them

PAGES = [
    pytest.param(Retailer.VISION_EXPRESS, VISION_URL, vision, id="vision_express"),
    pytest.param(Retailer.DIRECT_SIGHT, DIRECT_URL, direct, id="direct_sight"),
    pytest.param(Retailer.GLASSES2YOU, G2Y_URL, g2y, id="glasses2you"),
    pytest.param(Retailer.FEEL_GOOD_CONTACTS, FEEL_URL, feel, id="feel_good_contacts"),
    pytest.param(
        Retailer.ASDA,
        ASDA_URL,
        lambda **changes: asda(data=jsonld(product(**changes))),
        id="asda",
    ),
]


@pytest.mark.parametrize(("retailer", "url", "page"), PAGES)
@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"name": None}, "missing_name"),
        ({"offers": None}, "missing_price"),
        ({"offers": offer(price="free")}, "unreadable_price"),
        ({"offers": offer(priceCurrency="EUR")}, "unreadable_price"),
        ({"offers": offer(priceCurrency=None)}, "missing_currency"),
    ],
)
def test_missing_or_unusable_fields(
    retailer: Retailer, url: str, page: Any, changes: dict[str, Any], reason: str
) -> None:
    assert parse(retailer, url, page(**changes)) == ParseFailure(reason)


@pytest.mark.parametrize(("retailer", "url", "page"), PAGES)
@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://schema.org/OutOfStock", Availability.OUT_OF_STOCK),
        (None, Availability.UNKNOWN),
    ],
)
def test_availability(
    retailer: Retailer, url: str, page: Any, value: str | None, expected: Availability
) -> None:
    html = page(offers=offer(availability=value))
    assert parsed(parse(retailer, url, html)).availability is expected


@pytest.mark.parametrize(("retailer", "url", "page"), PAGES)
def test_pages_without_a_product(retailer: Retailer, url: str, page: Any) -> None:
    category = jsonld([{"@type": "ItemList"}, {"@type": "FAQPage"}])
    assert parse(retailer, url, category) == NotProduct()
    assert parse(retailer, url, "") == NotProduct()


@pytest.mark.parametrize(("retailer", "url", "page"), PAGES)
def test_broken_structured_data_is_a_failure(retailer: Retailer, url: str, page: Any) -> None:
    html = '<script type="application/ld+json">{"@type": "Product", </script>'
    assert parse(retailer, url, html) == ParseFailure("unreadable_jsonld")


@pytest.mark.parametrize(
    ("retailer", "url", "html"),
    [
        (Retailer.VISION_EXPRESS, VISION_URL, vision(category="Sun")),
        (Retailer.FEEL_GOOD_CONTACTS, FEEL_URL, feel(category="Sunglasses")),
    ],
)
def test_other_categories_are_not_products(retailer: Retailer, url: str, html: str) -> None:
    assert parse(retailer, url, html) == NotProduct()


@pytest.mark.parametrize(("retailer", "url", "page"), PAGES)
def test_size_guides_are_never_read_as_the_product_size(
    retailer: Retailer, url: str, page: Any
) -> None:
    guide = "<aside><h2>Size guide</h2><p>For example 50-18-140</p><b>50-18-140</b></aside>"
    with_guide = parsed(parse(retailer, url, guide + page()))
    assert with_guide == parsed(parse(retailer, url, page()))


PHOTO = "https://images.example.com/acme-a1.jpg"


@pytest.mark.parametrize(
    ("retailer", "url", "page"),
    [
        (Retailer.ASDA, ASDA_URL, asda(data=jsonld(product(image=PHOTO)))),
        (
            Retailer.VISION_EXPRESS,
            VISION_URL,
            vision(image=[{"@type": "ImageObject", "url": PHOTO}]),
        ),
        (Retailer.DIRECT_SIGHT, DIRECT_URL, direct(image=[PHOTO])),
        (Retailer.GLASSES2YOU, G2Y_URL, g2y(image=[PHOTO, "https://images.example.com/2.jpg"])),
        (Retailer.FEEL_GOOD_CONTACTS, FEEL_URL, feel(image=[PHOTO])),
        (
            Retailer.FEEL_GOOD_CONTACTS,
            FEEL_URL,
            f'<meta property="og:image" content="{PHOTO}">' + feel(),
        ),
    ],
)
def test_photo_address_is_read(retailer: Retailer, url: str, page: str) -> None:
    assert parsed(parse(retailer, url, page)).image_url == PHOTO


@pytest.mark.parametrize("image", [None, "/relative.jpg", "javascript:alert(1)"])
def test_a_missing_or_unsafe_photo_does_not_lose_the_frame(image: str | None) -> None:
    assert parsed(parse(Retailer.DIRECT_SIGHT, DIRECT_URL, direct(image=image))).image_url is None
