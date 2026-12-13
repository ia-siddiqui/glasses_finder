"""Read schema.org product data from JSON-LD blocks.

JSON-LD is the machine-readable summary many shops include for search engines. A
block may hold one item, a list, or a list inside ``@graph``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from bs4 import BeautifulSoup

from glasses_finder.retailers.results import ParseError

type JsonObject = dict[str, Any]


def _items(value: Any) -> Iterator[JsonObject]:
    if isinstance(value, list):
        for item in value:
            yield from _items(item)
    elif isinstance(value, dict):
        yield value
        yield from _items(value.get("@graph"))


def _has_type(item: JsonObject, name: str) -> bool:
    kind = item.get("@type")
    return name in kind if isinstance(kind, list) else kind == name


def find_product(soup: BeautifulSoup) -> JsonObject | None:
    """Return the page's product, or ``None`` if the page does not describe one.

    If there is no product but a block could not be read, the product may have been
    in that block, so this is an error and not a "this is not a product" answer.
    """
    unreadable = False
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            # strict=False accepts raw line breaks inside descriptions.
            data = json.loads(script.get_text(), strict=False)
        except json.JSONDecodeError:
            unreadable = True
            continue
        for item in _items(data):
            if _has_type(item, "Product"):
                return item
    if unreadable:
        raise ParseError("unreadable_jsonld")
    return None


def text_field(item: JsonObject, name: str) -> str | None:
    """Return a text or number field as text, or ``None`` if it is missing."""
    value = item.get(name)
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return None
    return str(value).strip() or None


def child(item: JsonObject, name: str) -> JsonObject:
    """Return a nested object, such as ``offers``. Missing ones read as empty."""
    value = item.get(name)
    if isinstance(value, list) and len(value) == 1:
        value = value[0]
    return value if isinstance(value, dict) else {}


def properties(item: JsonObject) -> dict[str, JsonObject]:
    """Index ``additionalProperty`` entries by name."""
    entries = item.get("additionalProperty")
    if not isinstance(entries, list):
        return {}
    return {
        entry["name"]: entry
        for entry in entries
        if isinstance(entry, dict) and isinstance(entry.get("name"), str)
    }
