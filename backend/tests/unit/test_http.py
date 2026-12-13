from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from typing import TYPE_CHECKING

import httpx
import pytest
import respx

from glasses_finder import __version__
from glasses_finder.crawl.http import (
    BlockedError,
    FetchStatus,
    PoliteClient,
    RobotsDisallowedError,
    RobotsUnavailableError,
    Throttle,
    TooManyFailuresError,
    user_agent,
)

if TYPE_CHECKING:
    from tests.conftest import FakeClock

BASE = "https://shop.test"
ROBOTS = f"{BASE}/robots.txt"
PAGE = f"{BASE}/glasses/a"


@pytest.fixture
def web() -> Iterator[respx.MockRouter]:
    with respx.mock(assert_all_called=False) as router:
        router.get(ROBOTS).respond(200, text="User-agent: *\nDisallow: /basket")
        yield router


@pytest.fixture
def client(web: respx.MockRouter, clock: FakeClock) -> Iterator[PoliteClient]:
    with PoliteClient("shop.test", sleep=clock.sleep, clock=clock) as polite:
        yield polite


def test_user_agent_is_honest_and_can_include_a_contact_page() -> None:
    assert user_agent() == f"GlassesFinder/{__version__}"
    assert user_agent("https://shop.test/bot").endswith("(+https://shop.test/bot)")


def test_get_reads_robots_first_and_returns_the_page(
    web: respx.MockRouter, client: PoliteClient
) -> None:
    web.get(PAGE).respond(200, html="<h1>£10</h1>", headers={"ETag": '"1"', "Last-Modified": "x"})

    result = client.get(PAGE)

    assert [str(call.request.url) for call in web.calls] == [ROBOTS, PAGE]
    assert all(call.request.headers["user-agent"] == user_agent() for call in web.calls)
    assert (result.status, result.text) == (FetchStatus.OK, "<h1>£10</h1>")
    assert (result.etag, result.last_modified) == ('"1"', "x")


def test_robots_is_only_read_once(web: respx.MockRouter, client: PoliteClient) -> None:
    web.get(PAGE).respond(200)
    client.get(PAGE)
    client.get(PAGE)
    assert client.request_count == 3


@pytest.mark.parametrize("code", [404, 410])
def test_missing_robots_allows_the_site(
    web: respx.MockRouter, client: PoliteClient, code: int
) -> None:
    web.get(ROBOTS).respond(code)
    web.get(f"{BASE}/basket").respond(200)
    assert client.get(f"{BASE}/basket").status is FetchStatus.OK


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(400),
        httpx.Response(200, html="<!DOCTYPE html><title>Shop</title>"),
        httpx.Response(302, headers={"Location": "https://elsewhere.test/"}),
    ],
)
def test_unreadable_robots_stops_the_retailer(
    web: respx.MockRouter, client: PoliteClient, response: httpx.Response
) -> None:
    web.get(ROBOTS).mock(return_value=response)
    page = web.get(PAGE).respond(200)
    for _ in range(2):
        with pytest.raises(RobotsUnavailableError):
            client.get(PAGE)
    assert not page.called


@pytest.mark.parametrize(
    "url", [f"{BASE}/basket/1", "https://other.test/glasses/a", "http://shop.test/glasses/a"]
)
def test_disallowed_urls_are_never_requested(
    web: respx.MockRouter, client: PoliteClient, url: str
) -> None:
    route = web.get(url).respond(200)
    with pytest.raises(RobotsDisallowedError):
        client.get(url)
    assert not route.called


@pytest.mark.parametrize(
    "response",
    [
        *(httpx.Response(code) for code in (401, 403, 405, 406, 429, 451, 247)),
        httpx.Response(503, headers={"cf-mitigated": "challenge"}),
        httpx.Response(200, html="<html><title>Just a moment...</title>"),
        httpx.Response(503, html="<TITLE>Pardon Our Interruption</TITLE>"),
    ],
)
def test_a_refusal_is_never_retried_and_ends_the_run(
    web: respx.MockRouter, client: PoliteClient, response: httpx.Response
) -> None:
    refused = web.get(PAGE).mock(return_value=response)
    other = web.get(f"{BASE}/glasses/b").respond(200)

    with pytest.raises(BlockedError) as error:
        client.get(PAGE)
    with pytest.raises(BlockedError):
        client.get(f"{BASE}/glasses/b")

    assert error.value.status == response.status_code
    assert refused.call_count == 1
    assert not other.called


def test_pages_that_merely_mention_a_captcha_are_not_blocks(
    web: respx.MockRouter, client: PoliteClient
) -> None:
    web.get(PAGE).respond(200, html="<title>Frames</title><script src='/recaptcha.js'></script>")
    assert client.get(PAGE).status is FetchStatus.OK


def test_server_errors_and_timeouts_are_retried_with_growing_waits(
    web: respx.MockRouter, client: PoliteClient, clock: FakeClock
) -> None:
    web.get(PAGE).mock(
        side_effect=[httpx.ReadTimeout("slow"), httpx.Response(502), httpx.Response(200)]
    )
    assert client.get(PAGE).status is FetchStatus.OK
    # One-second gap after robots.txt, then the two retry waits.
    assert clock.sleeps == [1.0, 2.0, 4.0]


def test_giving_up_reports_the_last_reason(web: respx.MockRouter, client: PoliteClient) -> None:
    route = web.get(PAGE).respond(500)
    result = client.get(PAGE)
    assert (result.status, result.reason) == (FetchStatus.FAILED, "HTTP 500")
    assert route.call_count == 4


@pytest.mark.parametrize("as_date", [False, True])
def test_retry_after_is_respected(
    web: respx.MockRouter, client: PoliteClient, clock: FakeClock, as_date: bool
) -> None:
    when = datetime.now(UTC) + timedelta(seconds=60)
    value = format_datetime(when, usegmt=True) if as_date else "30"
    web.get(PAGE).mock(
        side_effect=[httpx.Response(503, headers={"Retry-After": value}), httpx.Response(200)]
    )
    client.get(PAGE)
    assert max(clock.sleeps) >= 30


def test_long_retry_after_means_giving_up_for_now(
    web: respx.MockRouter, client: PoliteClient
) -> None:
    route = web.get(PAGE).respond(503, headers={"Retry-After": "3600"})
    assert client.get(PAGE).reason == "HTTP 503, asked to wait 3600s"
    assert route.call_count == 1


def test_odd_retry_after_values_are_tolerated(web: respx.MockRouter, client: PoliteClient) -> None:
    web.get(PAGE).mock(
        side_effect=[
            httpx.Response(503, headers={"Retry-After": "Wed, 21 Oct 2015 07:28:00 -0000"}),
            httpx.Response(503, headers={"Retry-After": "soon"}),
            httpx.Response(200),
        ]
    )
    assert client.get(PAGE).status is FetchStatus.OK


def test_five_failed_pages_in_a_row_stop_the_retailer(
    web: respx.MockRouter, client: PoliteClient
) -> None:
    web.get(PAGE).respond(400)
    web.get(f"{BASE}/ok").respond(200)
    for _ in range(4):
        assert client.get(PAGE).reason == "HTTP 400"
    client.get(f"{BASE}/ok")  # A success resets the count.
    for _ in range(4):
        client.get(PAGE)
    for _ in range(2):
        with pytest.raises(TooManyFailuresError, match="5 failures in a row, last: HTTP 400"):
            client.get(PAGE)


def test_unchanged_and_missing_pages(web: respx.MockRouter, client: PoliteClient) -> None:
    route = web.get(PAGE).respond(304)
    result = client.get(PAGE, etag='"1"', last_modified="Sat, 12 Dec 2026 09:00:00 GMT")
    assert result.status is FetchStatus.NOT_MODIFIED
    assert route.calls.last.request.headers["if-none-match"] == '"1"'
    assert "if-modified-since" in route.calls.last.request.headers

    web.get(f"{BASE}/old").respond(410)
    assert client.get(f"{BASE}/old").status is FetchStatus.GONE


def test_redirects_report_the_final_address(web: respx.MockRouter, client: PoliteClient) -> None:
    web.get(PAGE).respond(301, headers={"Location": "/glasses/a/"})
    web.get(f"{PAGE}/").respond(200)
    assert client.get(PAGE).url == f"{PAGE}/"


def test_redirects_cannot_lead_somewhere_disallowed(
    web: respx.MockRouter, client: PoliteClient
) -> None:
    basket = web.get(f"{BASE}/basket").respond(200)
    web.get(PAGE).respond(302, headers={"Location": "/basket"})
    with pytest.raises(RobotsDisallowedError):
        client.get(PAGE)
    assert not basket.called


@pytest.mark.parametrize(
    ("location", "reason"),
    [
        ("https://other.test/", "redirected to another site"),
        ("http://shop.test/glasses/a", "redirected to another site"),
        (PAGE, "too many redirects"),
    ],
)
def test_bad_redirects_fail(
    web: respx.MockRouter, client: PoliteClient, location: str, reason: str
) -> None:
    web.get(PAGE).respond(302, headers={"Location": location})
    assert client.get(PAGE).reason == reason


def test_requests_are_spaced_by_the_longer_of_our_gap_and_theirs(
    web: respx.MockRouter, client: PoliteClient, clock: FakeClock
) -> None:
    web.get(ROBOTS).respond(200, text="User-agent: *\nCrawl-delay: 12")
    web.get(PAGE).respond(200)
    client.get(PAGE)
    client.get(PAGE)
    assert client.delay == 12
    assert clock.sleeps == [12, 12]


def test_throttle_only_waits_for_time_not_already_spent(clock: FakeClock) -> None:
    throttle = Throttle(2, sleep=clock.sleep, clock=clock)
    throttle.wait()
    throttle.record(0.5, healthy=True)
    clock.now += 1.5
    throttle.wait()
    clock.now += 5
    throttle.wait()
    assert clock.sleeps == [0.5]


def test_throttle_backs_off_when_the_site_struggles_then_recovers(clock: FakeClock) -> None:
    throttle = Throttle(1, sleep=clock.sleep, clock=clock)
    for _ in range(5):
        throttle.record(0.6, healthy=True)
    throttle.record(0.9, healthy=True)
    assert throttle.delay == 1
    throttle.record(1.5, healthy=True)
    assert throttle.delay == 2
    for _ in range(5):
        throttle.record(0.6, healthy=False)
    assert throttle.delay == 10
    throttle.record(0.6, healthy=True)
    assert throttle.delay == 8
    for _ in range(20):
        throttle.record(0.6, healthy=True)
    assert throttle.delay == 1


def test_throttle_never_drops_below_a_long_crawl_delay(clock: FakeClock) -> None:
    throttle = Throttle(1, sleep=clock.sleep, clock=clock)
    throttle.raise_base(20)
    throttle.record(1, healthy=False)
    assert throttle.delay == 20


def test_post_sends_the_form_and_obeys_robots(web: respx.MockRouter, client: PoliteClient) -> None:
    route = web.post(PAGE).mock(side_effect=[httpx.Response(503), httpx.Response(200, text="more")])
    result = client.post(PAGE, {"page": "2", "filter": '["mens"]'})
    assert (result.status, result.text) == (FetchStatus.OK, "more")
    assert route.calls.last.request.content == b"page=2&filter=%5B%22mens%22%5D"
    with pytest.raises(RobotsDisallowedError):
        client.post(f"{BASE}/basket", {"add": "1"})


def test_redirected_post_is_not_sent_again(web: respx.MockRouter, client: PoliteClient) -> None:
    web.post(PAGE).respond(302, headers={"Location": f"{BASE}/glasses/b"})
    result = client.post(PAGE, {"page": "2"})
    assert (result.status, result.reason) == (FetchStatus.FAILED, "form was redirected")


def test_refused_post_stops_the_client(web: respx.MockRouter, client: PoliteClient) -> None:
    web.post(PAGE).respond(403)
    with pytest.raises(BlockedError):
        client.post(PAGE, {"page": "2"})
    with pytest.raises(BlockedError):
        client.get(PAGE)
