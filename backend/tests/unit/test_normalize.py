from __future__ import annotations

from decimal import Decimal

import pytest
from hypothesis import given
from hypothesis import strategies as st

from glasses_finder.enums import Audience, Availability, Gender
from glasses_finder.normalize import (
    NormalisationError,
    SizeTriple,
    TrailingSlash,
    image_url,
    normalise_availability,
    normalise_gender,
    normalise_text,
    normalise_url,
    parse_mm,
    parse_price_pence,
    parse_size_triple,
    read_wearer,
    round_mm,
    split_colours,
)


def test_normalise_text_collapses_every_kind_of_space() -> None:
    assert normalise_text("\ufeff Lens\u00a0width:\n\t 58mm ") == "Lens width: 58mm"


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("49.1", 49),
        ("49.4", 49),
        ("49.49", 49),
        ("49.5", 50),
        # Python's round() would give 50 here.
        ("50.5", 51),
        ("18.3", 18),
        ("53", 53),
    ],
)
def test_round_mm_sends_halves_up(raw: str, expected: int) -> None:
    assert round_mm(Decimal(raw)) == expected


@given(st.decimals(min_value=0, max_value=200, places=3))
def test_round_mm_never_moves_a_size_by_more_than_half(value: Decimal) -> None:
    difference = round_mm(value) - value
    assert Decimal("-0.5") < difference <= Decimal("0.5")


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("51.0", "51.0"),
        ("51.0 mm", "51.0"),
        ("58mm", "58"),
        (" 145 MM ", "145"),
        (53, "53"),
        (54.9, "54.9"),
        (Decimal("18.3"), "18.3"),
    ],
)
def test_parse_mm_reads_supported_formats(
    value: str | int | float | Decimal, expected: str
) -> None:
    assert parse_mm(value) == Decimal(expected)


@pytest.mark.parametrize(
    "value", ["", "mm", "5.3 cm", "2 in", "-53", "53-17", "53 mm wide", "1e2", "NaN", "٥٣", True]
)
def test_parse_mm_rejects_anything_else(value: str | bool) -> None:
    with pytest.raises(NormalisationError):
        parse_mm(value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("53-17-145", ("53", "17", "145")),
        ("55*16*140", ("55", "16", "140")),
        ("53x15", ("53", "15", None)),
        ("53X15", ("53", "15", None)),
        ("52 □ 17 - 140", ("52", "17", "140")),
        ("54.5×18.2×140", ("54.5", "18.2", "140")),
    ],
)
def test_parse_size_triple_reads_retailer_formats(
    value: str, expected: tuple[str, str, str | None]
) -> None:
    lens, bridge, arm = expected
    assert parse_size_triple(value) == SizeTriple(
        Decimal(lens), Decimal(bridge), None if arm is None else Decimal(arm)
    )


@pytest.mark.parametrize(
    "value", ["", "53", "Medium", "530-17-145", "53-17-145-2", "e.g. 50-18-140", "5-1-1"]
)
def test_parse_size_triple_rejects_text_that_is_not_just_a_size(value: str) -> None:
    with pytest.raises(NormalisationError):
        parse_size_triple(value)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("£159", 15_900),
        ("£ 1,299.00", 129_900),
        ("39.00", 3_900),
        (80, 8_000),
        (93.14, 9_314),
        (Decimal("59.95"), 5_995),
        ("0.5", 50),
    ],
)
def test_parse_price_pence_reads_pounds(value: str | int | float | Decimal, expected: int) -> None:
    assert parse_price_pence(value) == expected


@pytest.mark.parametrize("value", ["", "$159", "€20", "-5", "12,99", "from £24", "free", True])
def test_parse_price_pence_rejects_unclear_prices(value: str | bool) -> None:
    with pytest.raises(NormalisationError):
        parse_price_pence(value)


def test_parse_price_pence_rejects_other_currencies() -> None:
    assert parse_price_pence("20", "gbp") == 2_000
    with pytest.raises(NormalisationError, match="USD"):
        parse_price_pence("20", "USD")


@given(st.integers(min_value=0, max_value=10_000_000))
def test_parse_price_pence_is_exact_for_whole_pence(pence: int) -> None:
    assert parse_price_pence(f"£{pence // 100:,}.{pence % 100:02}") == pence


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("Male", Gender.MEN),
        ("Mens", Gender.MEN),
        ("Men's", Gender.MEN),
        ("Gents", Gender.MEN),
        ("female", Gender.WOMEN),
        ("Women’s", Gender.WOMEN),
        ("Ladies", Gender.WOMEN),
        ("Unisex", Gender.UNISEX),
        ("https://schema.org/Female", Gender.WOMEN),
        ("http://schema.org/Unisex", Gender.UNISEX),
        ("Men,Women", Gender.UNISEX),
        ("men and women", Gender.UNISEX),
        ("Men,Women,Unisex", Gender.UNISEX),
        ("Men, Aliens", Gender.UNKNOWN),
        ("Kids", Gender.UNKNOWN),
        ("", Gender.UNKNOWN),
        (None, Gender.UNKNOWN),
    ],
)
def test_normalise_gender(value: str | None, expected: Gender) -> None:
    assert normalise_gender(value) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://schema.org/InStock", Availability.IN_STOCK),
        ("http://schema.org/InStock", Availability.IN_STOCK),
        ("LimitedAvailability", Availability.LIMITED),
        ("https://schema.org/InStoreOnly", Availability.IN_STORE_ONLY),
        ("https://schema.org/OutOfStock", Availability.OUT_OF_STOCK),
        ("https://schema.org/PreOrder", Availability.UNKNOWN),
        (None, Availability.UNKNOWN),
    ],
)
def test_normalise_availability(value: str | None, expected: Availability) -> None:
    assert normalise_availability(value) is expected


def test_split_colours_tidies_case_and_removes_repeats() -> None:
    assert split_colours("GOLD, silver,, Dark Havana , Gold") == ("Gold", "Silver", "Dark Havana")
    assert split_colours(" ") == ()


@pytest.mark.parametrize(
    ("url", "mode", "expected"),
    [
        ("https://Example.COM", TrailingSlash.KEEP, "https://example.com/"),
        ("https://example.com:443/a#top", TrailingSlash.KEEP, "https://example.com/a"),
        ("https://example.com:8443/a", TrailingSlash.KEEP, "https://example.com:8443/a"),
        ("https://example.com/a/", TrailingSlash.KEEP, "https://example.com/a/"),
        ("https://example.com/a//", TrailingSlash.STRIP, "https://example.com/a"),
        ("https://example.com/", TrailingSlash.STRIP, "https://example.com/"),
        ("https://example.com/a", TrailingSlash.ADD, "https://example.com/a/"),
        ("https://example.com/a.html", TrailingSlash.ADD, "https://example.com/a.html"),
        (
            "https://example.com/a?utm_source=x&sku=34%2B1&gclid=9&b",
            TrailingSlash.KEEP,
            "https://example.com/a?sku=34%2B1&b",
        ),
    ],
)
def test_normalise_url(url: str, mode: TrailingSlash, expected: str) -> None:
    assert normalise_url(url, mode) == expected


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/a",
        "/glasses/a",
        "https://",
        "https://user:secret@example.com/",
        "https://example.com:port/",
        "https://[broken/",
    ],
)
def test_normalise_url_rejects_unsuitable_urls(url: str) -> None:
    with pytest.raises(NormalisationError):
        normalise_url(url)


@given(
    path=st.text(alphabet="ab/.-%2", max_size=20),
    query=st.text(alphabet="ab=&utm_", max_size=20),
    mode=st.sampled_from(TrailingSlash),
)
def test_normalise_url_is_idempotent(path: str, query: str, mode: TrailingSlash) -> None:
    once = normalise_url(f"https://example.com/{path}?{query}", mode)
    assert normalise_url(once, mode) == once


@pytest.mark.parametrize(
    ("label", "expected"),
    [
        ("Female", (Audience.ADULT, Gender.WOMEN)),
        ("Unisex,Women,Men", (Audience.ADULT, Gender.UNISEX)),
        ("Children", (Audience.KIDS, Gender.UNKNOWN)),
        ("Children's", (Audience.KIDS, Gender.UNKNOWN)),
        ("Boys, Girls", (Audience.KIDS, Gender.UNKNOWN)),
        ("N/A", (Audience.ADULT, Gender.UNKNOWN)),
        (None, (Audience.ADULT, Gender.UNKNOWN)),
    ],
)
def test_read_wearer(label: str | None, expected: tuple[Audience, Gender]) -> None:
    assert read_wearer(label) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("https://cdn.example.com/a.jpg?w=400&h=300", "https://cdn.example.com/a.jpg?w=400&h=300"),
        ("  https://cdn.example.com/a.jpg ", "https://cdn.example.com/a.jpg"),
        ("http://cdn.example.com/a.jpg", None),
        ("//cdn.example.com/a.jpg", None),
        ("javascript:alert(1)", None),
        ('https://cdn.example.com/a.jpg" onerror="x', None),
        ("https://cdn.example.com/a b.jpg", None),
        ("https://", None),
        ("https://cdn.example.com/" + "a" * 1000, None),
        (None, None),
        (42, None),
    ],
)
def test_image_url_only_accepts_safe_addresses(value: object, expected: str | None) -> None:
    assert image_url(value) == expected
