"""Decide which URLs a retailer's ``robots.txt`` lets us fetch."""

from __future__ import annotations

from protego import Protego

# The name retailers can use in robots.txt to address this scraper.
ROBOTS_TOKEN = "GlassesFinder"


class RobotsPolicy:
    """The rules of one ``robots.txt`` file, as they apply to this scraper."""

    def __init__(self, rules: str) -> None:
        self._rules = Protego.parse(rules)

    @classmethod
    def allow_all(cls) -> RobotsPolicy:
        """The policy for a site that has no ``robots.txt``."""
        return cls("")

    def can_fetch(self, url: str) -> bool:
        return bool(self._rules.can_fetch(url, ROBOTS_TOKEN))

    @property
    def crawl_delay(self) -> float:
        """Seconds the site asks crawlers to wait between requests, or 0 if unstated."""
        delay = self._rules.crawl_delay(ROBOTS_TOKEN)
        return 0.0 if delay is None else max(0.0, float(delay))
