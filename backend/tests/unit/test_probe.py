from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING

import httpx
import pytest
import respx

from glasses_finder.cli import main
from glasses_finder.config import load_config
from glasses_finder.crawl.http import PoliteClient
from glasses_finder.crawl.probe import default_client_factory, format_results, probe
from glasses_finder.enums import Retailer
from glasses_finder.models import RETAILER_HOSTS

if TYPE_CHECKING:
    from tests.conftest import FakeClock

CONFIG = load_config()
ASDA = CONFIG.retailers[Retailer.ASDA].probe_url
ASDA_ROBOTS = f"https://{RETAILER_HOSTS[Retailer.ASDA]}/robots.txt"


@pytest.fixture
def web() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as router:
        router.get(ASDA_ROBOTS).respond(404)
        yield router


@pytest.fixture
def create(clock: FakeClock) -> Callable[[Retailer], PoliteClient]:
    def create_client(retailer: Retailer) -> PoliteClient:
        return PoliteClient(RETAILER_HOSTS[retailer], sleep=clock.sleep, clock=clock)

    return create_client


@pytest.mark.parametrize(
    ("robots", "page", "verdict", "detail"),
    [
        (httpx.Response(404), httpx.Response(200), "reachable", "HTTP 200"),
        (httpx.Response(404), httpx.Response(404), "reachable", "HTTP 404, update probe_url"),
        (httpx.Response(404), httpx.Response(403), "blocked", "HTTP 403 on test page"),
        (httpx.Response(403), httpx.Response(200), "blocked", "HTTP 403 on robots.txt"),
        (httpx.Response(404), httpx.Response(500), "unreachable", "HTTP 500"),
        (httpx.Response(500), httpx.Response(200), "unreachable", "HTTP 500 on robots.txt"),
        (
            httpx.Response(200, text="User-agent: *\nDisallow: /"),
            httpx.Response(200),
            "disallowed",
            "robots.txt does not allow the test page",
        ),
    ],
)
def test_verdicts(
    web: respx.MockRouter,
    create: Callable[[Retailer], PoliteClient],
    robots: httpx.Response,
    page: httpx.Response,
    verdict: str,
    detail: str,
) -> None:
    web.get(ASDA_ROBOTS).mock(return_value=robots)
    web.get(ASDA).mock(return_value=page)

    (result,) = probe(CONFIG, [Retailer.ASDA], create)

    assert (result.verdict, result.detail) == (verdict, detail)
    assert f"| Asda Opticians | {verdict} | {detail} |" in format_results([result])


def test_clients_use_each_retailers_own_gap() -> None:
    with default_client_factory(CONFIG)(Retailer.GLASSES2YOU) as client:
        assert client.delay == 10


@pytest.mark.parametrize(("status", "exit_code"), [(200, 0), (403, 1)])
def test_command_reports_status_codes_only(
    web: respx.MockRouter,
    create: Callable[[Retailer], PoliteClient],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    status: int,
    exit_code: int,
) -> None:
    monkeypatch.setattr("glasses_finder.cli.default_client_factory", lambda _: create)
    web.get(ASDA).respond(status, html="<h1>Secret product</h1>")
    assert main(["probe", "--retailer", "asda"]) == exit_code
    output = capsys.readouterr().out
    assert f"HTTP {status}" in output
    assert "Secret" not in output
