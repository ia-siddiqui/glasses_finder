from __future__ import annotations

import pytest

from glasses_finder.extract.html import parse_html, split_label, text_of
from glasses_finder.extract.jsonld import child, find_product, properties, text_field
from glasses_finder.retailers.results import ParseError


def scripts(*blocks: str) -> str:
    return "".join(f'<script type="application/ld+json">{block}</script>' for block in blocks)


@pytest.mark.parametrize(
    "blocks",
    [
        ('{"@type": "Product", "name": "A"}',),
        ('[{"@type": "Organization"}, {"@type": "Product", "name": "A"}]',),
        ('{"@graph": [{"@type": "WebSite"}, {"@type": ["Thing", "Product"], "name": "A"}]}',),
        ("{broken", '{"@type": "Product", "name": "A"}'),
        ('{"@type": "Product", "description": "two\nlines", "name": "A"}',),
    ],
    ids=["single", "list", "graph", "beside a broken block", "raw line break"],
)
def test_find_product(blocks: tuple[str, ...]) -> None:
    product = find_product(parse_html(scripts(*blocks)))
    assert product is not None
    assert product["name"] == "A"


def test_no_product_is_different_from_unreadable_data() -> None:
    assert find_product(parse_html(scripts('{"@type": "WebSite"}', "null", "3"))) is None
    with pytest.raises(ParseError, match="unreadable_jsonld"):
        find_product(parse_html(scripts('{"@type": "WebSite"}', "{broken")))


@pytest.mark.parametrize(
    ("value", "expected"),
    [("a ", "a"), (" ", None), (80, "80"), (49.5, "49.5"), (True, None), (None, None), ([], None)],
)
def test_text_field(value: object, expected: str | None) -> None:
    assert text_field({"x": value}, "x") == expected


def test_child_accepts_one_item_lists() -> None:
    assert child({"offers": [{"price": 1}]}, "offers") == {"price": 1}
    assert child({"offers": [{"price": 1}, {"price": 2}]}, "offers") == {}
    assert child({"offers": "none"}, "offers") == {}


def test_properties_skips_malformed_entries() -> None:
    good = {"name": "Lens", "value": 1}
    assert properties({"additionalProperty": [good, "x", {"value": 2}]}) == {"Lens": good}


def test_text_helpers() -> None:
    soup = parse_html("<p> Lens\u00a0<b>53</b> </p><i> </i>")
    assert text_of(soup.p) == "Lens 53"
    assert text_of(soup.i) is None
    assert split_label("Lens width : 53mm") == ("lens width", "53mm")
    assert split_label("No separator") is None
    assert split_label("Empty:") is None
