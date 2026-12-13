"""Check whether each retailer can be reached from the current computer.

Reads ``robots.txt`` and one page per retailer. Only status codes are reported, so
the output is safe to show in a public workflow log.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass

from glasses_finder.config import Config
from glasses_finder.crawl.http import (
    BlockedError,
    CrawlStoppedError,
    FetchStatus,
    PoliteClient,
    RobotsDisallowedError,
)
from glasses_finder.enums import Retailer
from glasses_finder.models import RETAILER_HOSTS

type ClientFactory = Callable[[Retailer], PoliteClient]


@dataclass(frozen=True, slots=True)
class ProbeResult:
    retailer: Retailer
    name: str
    verdict: str
    detail: str

    @property
    def reachable(self) -> bool:
        return self.verdict == "reachable"


def default_client_factory(config: Config) -> ClientFactory:
    def create(retailer: Retailer) -> PoliteClient:
        return PoliteClient(
            RETAILER_HOSTS[retailer],
            min_delay=config.retailers[retailer].min_delay_seconds,
            contact_url=config.contact_url,
        )

    return create


def _probe_page(client: PoliteClient, url: str) -> tuple[str, str]:
    stage = "robots.txt"
    try:
        client.load_robots()
        stage = "test page"
        result = client.get(url)
    except BlockedError as error:
        return "blocked", f"{error} on {stage}"
    except RobotsDisallowedError:
        return "disallowed", "robots.txt does not allow the test page"
    except CrawlStoppedError as error:
        return "unreachable", f"{error} on {stage}"
    if result.status is FetchStatus.OK:
        return "reachable", "HTTP 200"
    if result.status is FetchStatus.GONE:
        # The site answered, so access works. Only the test page needs replacing.
        return "reachable", f"HTTP {result.status_code}, update probe_url"
    return "unreachable", result.reason or result.status.value


def probe(
    config: Config, retailers: Iterable[Retailer], create_client: ClientFactory
) -> list[ProbeResult]:
    results = []
    for retailer in retailers:
        settings = config.retailers[retailer]
        with create_client(retailer) as client:
            verdict, detail = _probe_page(client, settings.probe_url)
        results.append(ProbeResult(retailer, settings.name, verdict, detail))
    return results


def format_results(results: Iterable[ProbeResult]) -> str:
    """Render a Markdown table, which GitHub shows as the workflow summary."""
    rows = [f"| {item.name} | {item.verdict} | {item.detail} |" for item in results]
    return "\n".join(["| Retailer | Result | Detail |", "| --- | --- | --- |", *rows])
