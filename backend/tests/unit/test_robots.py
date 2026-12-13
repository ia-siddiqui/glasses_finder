from __future__ import annotations

import pytest

from glasses_finder.crawl.robots import RobotsPolicy

BASE = "https://example.com"


@pytest.mark.parametrize(
    ("rules", "path", "allowed"),
    [
        ("Disallow: /basket", "/basket/1", False),
        ("Disallow: /basket", "/glasses/a", True),
        ("Disallow: /*?", "/glasses?page=2", False),
        ("Disallow: /*?", "/glasses", True),
        ("Disallow: /*.pdf$", "/guide.pdf", False),
        ("Disallow: /*.pdf$", "/guide.pdf.html", True),
        ("Disallow: /glasses\nAllow: /glasses/details", "/glasses/details/a", True),
        ("Disallow: *%20*", "/a%20b", False),
        ("Disallow:", "/anything", True),
    ],
)
def test_rules_for_all_crawlers(rules: str, path: str, allowed: bool) -> None:
    assert RobotsPolicy(f"User-agent: *\n{rules}").can_fetch(BASE + path) is allowed


def test_rules_naming_this_bot_replace_the_general_ones() -> None:
    policy = RobotsPolicy(
        "User-agent: *\nDisallow:\n\nUser-agent: GlassesFinder\nDisallow: /\nCrawl-delay: 5"
    )
    assert not policy.can_fetch(f"{BASE}/glasses")
    assert policy.crawl_delay == 5


def test_rules_for_other_bots_do_not_apply() -> None:
    policy = RobotsPolicy("User-agent: AhrefsBot\nDisallow: /\nCrawl-delay: 30")
    assert policy.can_fetch(f"{BASE}/glasses")
    assert policy.crawl_delay == 0


def test_missing_robots_file_allows_everything() -> None:
    policy = RobotsPolicy.allow_all()
    assert policy.can_fetch(f"{BASE}/glasses")
    assert policy.crawl_delay == 0
