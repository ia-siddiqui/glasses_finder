from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

import pytest
import respx

from glasses_finder.cli import main
from glasses_finder.config import load_config
from glasses_finder.crawl.http import PoliteClient
from glasses_finder.enums import Retailer
from glasses_finder.models import RETAILER_HOSTS

if TYPE_CHECKING:
    from tests.conftest import FakeClock

HOST = f"https://{RETAILER_HOSTS[Retailer.ASDA]}"
PRODUCT = f"{HOST}/glasses/details/acme-53-17"
NAMESPACE = "http://www.sitemaps.org/schemas/sitemap/0.9"


@pytest.fixture
def web(clock: FakeClock, monkeypatch: pytest.MonkeyPatch) -> Iterator[respx.MockRouter]:
    def create(retailer: Retailer) -> PoliteClient:
        return PoliteClient(RETAILER_HOSTS[retailer], sleep=clock.sleep, clock=clock)

    monkeypatch.setattr("glasses_finder.cli.default_client_factory", lambda _: create)
    with respx.mock(assert_all_called=False) as router:
        router.get(f"{HOST}/robots.txt").respond(404)
        entries = "".join(
            f"<url><loc>{url}</loc></url>" for url in (PRODUCT, f"{HOST}/stores", "http://bad")
        )
        sitemap = f'<urlset xmlns="{NAMESPACE}">{entries}</urlset>'
        router.get(f"{HOST}/sitemap.xml").respond(text=sitemap)
        router.get(PRODUCT).respond(
            html="""<script type="application/ld+json">{"@type": "Product", "name": "Secret",
            "gtin": "1", "offers": {"price": 50, "priceCurrency": "GBP"}}</script>"""
        )
        yield router


def crawl(data: Path, *extra: str) -> int:
    return main(["crawl", "--retailer", "asda", "--data", str(data), *extra])


def test_crawl_saves_frames_and_prints_only_counts(
    web: respx.MockRouter, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert crawl(tmp_path, "--limit", "5") == 0
    output = capsys.readouterr().out
    assert "asda: finished" in output
    assert "listed 1" in output
    assert "Secret" not in output
    assert "Secret" in (tmp_path / "frames" / "asda.jsonl").read_text(encoding="utf-8")


def test_crawl_fails_when_blocked(
    web: respx.MockRouter, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    web.get(PRODUCT).respond(403)
    assert crawl(tmp_path) == 1
    assert "asda: blocked" in capsys.readouterr().out


def test_blocked_retailer_is_left_alone_until_told_otherwise(
    web: respx.MockRouter, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    product = web.get(PRODUCT).respond(403)
    crawl(tmp_path)
    requests = len(web.calls)

    for _ in range(2):
        assert crawl(tmp_path) == 0
        assert "not contacted, because it blocked the run" in capsys.readouterr().out
    assert len(web.calls) == requests

    product.respond(html="<p>Not a product</p>")
    assert crawl(tmp_path, "--retry-blocked") == 0
    assert crawl(tmp_path) == 0
    assert "asda: finished" in capsys.readouterr().out


def test_retailers_are_listed_for_the_scheduled_job(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    config = load_config()
    asda = config.retailers[Retailer.ASDA].model_copy(update={"access": "local"})
    changed = config.model_copy(update={"retailers": config.retailers | {Retailer.ASDA: asda}})
    monkeypatch.setattr("glasses_finder.cli.load_config", lambda: changed)

    def listed(*arguments: str) -> set[str]:
        assert main(["retailers", *arguments]) == 0
        return set(json.loads(capsys.readouterr().out))

    everyone = {retailer.value for retailer in config.enabled_retailers}
    assert listed() == everyone
    assert listed("--access", "local") == {"asda"}
    assert listed("--access", "github") == everyone - {"asda"}


def test_crawl_refuses_damaged_data(
    web: respx.MockRouter, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    (tmp_path / "state").mkdir()
    (tmp_path / "state" / "asda.jsonl").write_text("{broken\n{broken\n", encoding="utf-8")
    assert crawl(tmp_path) == 1
    assert "unreadable" in capsys.readouterr().err
    assert not web.calls


def test_crawl_refuses_a_retailer_that_is_switched_off(
    web: respx.MockRouter,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    config = load_config()
    asda = config.retailers[Retailer.ASDA].model_copy(update={"enabled": False})
    changed = config.model_copy(update={"retailers": config.retailers | {Retailer.ASDA: asda}})
    monkeypatch.setattr("glasses_finder.cli.load_config", lambda: changed)
    assert crawl(tmp_path) == 1
    assert "switched off" in capsys.readouterr().err
    assert not web.calls


@pytest.mark.parametrize("arguments", [["--limit", "0"], ["--retailer", "selectspecs"]])
def test_crawl_rejects_bad_arguments(tmp_path: Path, arguments: list[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        crawl(tmp_path, *arguments)
    assert exit_info.value.code == 2
