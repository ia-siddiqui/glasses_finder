"""Small helpers for reading values out of retailer pages."""

from __future__ import annotations

from bs4 import BeautifulSoup, Tag

from glasses_finder.normalize import normalise_text


def parse_html(text: str) -> BeautifulSoup:
    return BeautifulSoup(text, "lxml")


def text_of(element: Tag | None) -> str | None:
    """Return an element's tidied text, or ``None`` if it is missing or empty."""
    if element is None:
        return None
    return normalise_text(element.get_text(" ")) or None


def split_label(text: str, separator: str = ":") -> tuple[str, str] | None:
    """Split text such as ``"Lens width: 53mm"`` into a lower-case label and a value."""
    label, _, value = normalise_text(text).partition(separator)
    if not label.strip() or not value.strip():
        return None
    return label.strip().casefold(), value.strip()
