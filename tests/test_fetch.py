"""Safe fetch layer: HTTPS, redirects, size cap, robots.txt, rate limit, hostile XML, URL
normalisation (T-M1-04, FR-LEG-06, SEC-08, TRD §12). No network: `httpx.MockTransport` only."""

import gzip
import io
import json
import socket
import threading
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import feedparser
import httpx
import pytest
from ai_stubs import NullRouter

from pipeline.clock import FrozenClock
from pipeline.config import FetchConfig, load_config
from pipeline.errors import SourceFetchError
from pipeline.fetch import (
    DomainRateLimiter,
    FetchDeadlineError,
    HttpStatusError,
    RobotsDisallowedError,
    RobotsRules,
    SafeFetcher,
    UnsafeXmlError,
    check_xml_safe,
    normalise_url,
    parse_feed,
    robots_token,
)
from pipeline.log import Logger

pytestmark = pytest.mark.usefixtures("public_dns")

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "feeds"
HOSTILE = FIXTURES / "hostile"
START = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)
CONFIG = load_config().fetch
TRACKING = CONFIG.tracking_params

type Handler = Callable[[httpx.Request], httpx.Response]


class Stopwatch:
    """A monotonic clock for the per-fetch deadline: it moves only when a test moves it."""

    def __init__(self) -> None:
        self.at = 1000.0

    def __call__(self) -> float:
        return self.at

    def advance(self, seconds: float) -> None:
        self.at += seconds


class Sleeper:
    """Stands in for `time.sleep`: records the delay and moves the frozen clock."""

    def __init__(self, clock: FrozenClock) -> None:
        self.clock = clock
        self.delays: list[float] = []
        self.watch: Stopwatch | None = None  # when set, a wait also moves this stopwatch

    def __call__(self, seconds: float) -> None:
        self.delays.append(seconds)
        if self.watch is not None:
            self.watch.advance(seconds * 100)
        self.clock.advance(timedelta(seconds=seconds))


class Harness:
    def __init__(
        self,
        handler: Handler,
        config: FetchConfig = CONFIG,
        *,
        monotonic: Callable[[], float] = time.monotonic,
        resolver: Callable[[str], list[str]] | None = None,
    ) -> None:
        self.requests: list[httpx.Request] = []
        self.clock = FrozenClock(START)
        self.sleeper = Sleeper(self.clock)
        self.log_stream = io.StringIO()

        def record(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return handler(request)

        self.fetcher = SafeFetcher(
            config,
            clock=self.clock,
            log=Logger(
                self.clock, edition="2026-12-04-daily", stream=self.log_stream, min_level="debug"
            ),
            client=httpx.Client(transport=httpx.MockTransport(record)),
            sleep=self.sleeper,
            monotonic=monotonic,
            resolver=resolver,
        )

    @property
    def urls(self) -> list[str]:
        return [str(r.url) for r in self.requests]

    def log_events(self) -> list[str]:
        return [json.loads(line)["event"] for line in self.log_stream.getvalue().splitlines()]


def serve(routes: dict[str, httpx.Response | Callable[[], httpx.Response]]) -> Handler:
    """A handler answering by URL; anything not listed is a 404."""

    def handler(request: httpx.Request) -> httpx.Response:
        route = routes.get(str(request.url))
        if route is None:
            return httpx.Response(404)
        return route() if callable(route) else route

    return handler


def small_cap(cap: int) -> FetchConfig:
    return CONFIG.model_copy(update={"max_response_bytes": cap})


# ---- URL normalisation (TRD §12, a1-collector.md) --------------------------------------------


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://example.com/a", "https://example.com/a"),
        ("HTTPS://Example.COM/Path", "https://example.com/Path"),  # only scheme and host fold
        ("http://example.com/a", "https://example.com/a"),  # upgraded to https
        ("https://example.com", "https://example.com/"),
        ("https://example.com/a#section", "https://example.com/a"),
        ("https://example.com/a?utm_source=x&id=7", "https://example.com/a?id=7"),
        ("https://example.com/a?id=7&UTM_Medium=x&utm_campaign=y", "https://example.com/a?id=7"),
        ("https://example.com/a?fbclid=1&gclid=2&ref=3", "https://example.com/a"),
        ("https://example.com/a?q=ref&reference=1", "https://example.com/a?q=ref&reference=1"),
        ("https://example.com/a?b=2&a=1", "https://example.com/a?b=2&a=1"),  # order kept
        ("https://example.com:443/a", "https://example.com/a"),
        ("http://example.com:80/a", "https://example.com/a"),
        ("https://example.com:8443/a", "https://example.com:8443/a"),
        ("https://user:pw@example.com/a", "https://example.com/a"),  # credentials dropped
        ("https://example.com./a", "https://example.com/a"),
        ("https://Bücher.example/a", "https://xn--bcher-kva.example/a"),
        ("https://[2001:db8::1]/a", "https://[2001:db8::1]/a"),
        ("  https://example.com/a?x=1&&y=2  ", "https://example.com/a?x=1&y=2"),
    ],
)
def test_normalise_url(url: str, expected: str) -> None:
    assert normalise_url(url, TRACKING) == expected


@pytest.mark.parametrize(
    "url",
    [
        "javascript:alert(1)",
        "ftp://example.com/file",
        "mailto:a@example.com",
        "data:text/html,hi",
        "file:///etc/passwd",
        "//example.com/a",
        "/relative/path",
        "https:///nohost",
        "https://example.com:notaport/a",
        "https://" + "a" * 70 + ".example/",
        "",
    ],
)
def test_normalise_url_rejects_non_http_links(url: str) -> None:
    with pytest.raises(ValueError, match=r"."):
        normalise_url(url, TRACKING)


def test_normalise_url_is_idempotent_and_uses_given_params() -> None:
    once = normalise_url("http://Example.com/a?utm_x=1&keep=2&sid=9#f", ["sid"])
    assert once == "https://example.com/a?utm_x=1&keep=2"
    assert normalise_url(once, ["sid"]) == once


# ---- robots.txt rules (RFC 9309) -------------------------------------------------------------

TOKEN = robots_token(CONFIG.user_agent)


def test_robots_token() -> None:
    assert TOKEN == "sincewhenbot"
    assert robots_token("Other/2.0 (+https://x)") == "other"


def allowed(text: str, path: str) -> bool:
    return RobotsRules.parse(text, TOKEN).allows(f"https://example.com{path}")


def test_robots_basic_disallow_and_allow() -> None:
    text = "User-agent: *\nDisallow: /private/\nAllow: /private/open.html\n"
    assert allowed(text, "/news/a")
    assert not allowed(text, "/private/x")
    assert allowed(text, "/private/open.html")  # the longer Allow wins


def test_robots_wildcards_and_end_anchor() -> None:
    text = "User-agent: *\nDisallow: /*.pdf$\nDisallow: /tmp*/draft\n"
    assert not allowed(text, "/files/report.pdf")
    assert allowed(text, "/files/report.pdf.html")
    assert not allowed(text, "/tmpfoo/draft")
    assert allowed(text, "/other/draft")


def test_robots_query_string_is_matched() -> None:
    text = "User-agent: *\nDisallow: /*?print=\n"
    assert not allowed(text, "/a?print=1")
    assert allowed(text, "/a?page=1")


def test_robots_specific_group_beats_star_and_groups_merge() -> None:
    text = (
        "User-agent: *\nDisallow: /\n\n"
        "User-agent: SinceWhenBot\nDisallow: /a/\n\n"
        "User-agent: sincewhenbot\nDisallow: /b/\n"
    )
    assert allowed(text, "/c")  # the named groups replace `*`
    assert not allowed(text, "/a/x")
    assert not allowed(text, "/b/x")


def test_robots_shared_group_for_several_agents() -> None:
    text = "User-agent: other\nUser-agent: SinceWhenBot\nDisallow: /x\n"
    assert not allowed(text, "/x")


def test_robots_other_agent_only_and_empty_disallow() -> None:
    assert allowed("User-agent: googlebot\nDisallow: /\n", "/a")
    assert allowed("User-agent: *\nDisallow:\n", "/a")
    assert allowed("", "/a")


def test_robots_ignores_comments_junk_and_orphan_rules() -> None:
    text = (
        "Disallow: /orphan\n"  # before any User-agent
        "not a rule\n"
        "Sitemap: https://example.com/sitemap.xml\n"
        "User-agent: * # everyone\n"
        "Disallow: /no # comment\n"
        "Crawl-delay: 10\n"
    )
    assert not allowed(text, "/no")
    assert allowed(text, "/orphan")


def test_robots_percent_encoding_is_compared_decoded() -> None:
    assert not allowed("User-agent: *\nDisallow: /a b\n", "/a%20b")
    assert not allowed("User-agent: *\nDisallow: /a%20b\n", "/a b")


def test_robots_allow_wins_ties_and_disallow_everything() -> None:
    assert allowed("User-agent: *\nDisallow: /a\nAllow: /a\n", "/a")
    assert not RobotsRules.disallow_everything().allows("https://example.com/")
    assert RobotsRules.allow_all().allows("https://example.com/anything")


# ---- Rate limiter ----------------------------------------------------------------------------


def test_rate_limiter_spaces_requests_per_domain() -> None:
    clock = FrozenClock(START)
    sleeper = Sleeper(clock)
    limiter = DomainRateLimiter(2, clock, sleeper)
    limiter.wait("a.example")  # first request: no wait
    limiter.wait("b.example")  # other host: no wait
    assert sleeper.delays == []
    limiter.wait("a.example")  # 2 s after the first
    assert sleeper.delays == [2.0]
    clock.advance(timedelta(seconds=10))
    limiter.wait("a.example")  # long enough since the last
    assert sleeper.delays == [2.0]


def test_rate_limiter_queues_concurrent_callers() -> None:
    clock = FrozenClock(START)
    delays: list[float] = []
    lock = threading.Lock()

    def sleep(seconds: float) -> None:
        with lock:
            delays.append(seconds)

    limiter = DomainRateLimiter(2, clock, sleep)
    threads = [threading.Thread(target=limiter.wait, args=("a.example",)) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert sorted(delays) == [2.0, 4.0, 6.0]  # four callers get four distinct slots


def test_fetcher_rate_limits_each_domain() -> None:
    h = Harness(lambda _r: httpx.Response(200, content=b"ok"))
    h.fetcher.fetch("https://a.example/1", respect_robots=False)
    h.fetcher.fetch("https://b.example/1", respect_robots=False)
    assert h.sleeper.delays == []
    h.fetcher.fetch("https://a.example/2", respect_robots=False)
    assert h.sleeper.delays == [CONFIG.per_domain_interval_s]


# ---- Fetching: success and plain failures ----------------------------------------------------


def test_fetch_returns_body_and_sends_user_agent() -> None:
    h = Harness(
        lambda _r: httpx.Response(200, content=b"<rss/>", headers={"content-type": "text/xml"})
    )
    response = h.fetcher.fetch("https://feeds.example.com/rss", respect_robots=False)
    assert response.content == b"<rss/>"
    assert response.status == 200
    assert response.content_type == "text/xml"
    assert response.redirects == 0
    assert h.requests[0].headers["user-agent"] == CONFIG.user_agent
    assert h.requests[0].headers["user-agent"].startswith("SinceWhenBot/1.0 (+https://")


@pytest.mark.parametrize("status", [404, 410, 429, 500, 503])
def test_http_error_status_is_a_source_fetch_error(status: int) -> None:
    h = Harness(lambda _r: httpx.Response(status))
    with pytest.raises(HttpStatusError) as info:
        h.fetcher.fetch("https://feeds.example.com/rss", respect_robots=False)
    assert info.value.status == status
    assert isinstance(info.value, SourceFetchError)


@pytest.mark.parametrize(
    "error",
    [
        httpx.ConnectTimeout("connect"),
        httpx.ReadTimeout("read"),
        httpx.ConnectError("refused"),
        httpx.RemoteProtocolError("bad"),
    ],
)
def test_network_errors_are_source_fetch_errors(error: httpx.HTTPError) -> None:
    def handler(_r: httpx.Request) -> httpx.Response:
        raise error

    with pytest.raises(SourceFetchError, match=type(error).__name__):
        Harness(handler).fetcher.fetch("https://feeds.example.com/rss", respect_robots=False)


def test_body_that_fails_mid_stream_is_a_source_fetch_error() -> None:
    def body() -> Iterator[bytes]:
        yield b"<rss>"
        raise httpx.ReadError("connection reset")

    h = Harness(lambda _r: httpx.Response(200, content=body()))
    with pytest.raises(SourceFetchError, match="ReadError"):
        h.fetcher.fetch("https://feeds.example.com/rss", respect_robots=False)


def test_default_client_uses_configured_timeouts_and_http2() -> None:
    clock = FrozenClock(START)
    with SafeFetcher(CONFIG, clock=clock, log=Logger(clock, stream=io.StringIO())) as fetcher:
        client = fetcher._client
        assert client.timeout.connect == CONFIG.timeouts.connect_s
        assert client.timeout.read == CONFIG.timeouts.read_s
        assert not client.follow_redirects


def test_from_context_and_close_leaves_injected_client_open() -> None:
    from pipeline.context import RunContext

    clock = FrozenClock(START)
    ctx = RunContext.create(
        "2026-12-04-daily",
        config=load_config(),
        stores=object(),
        ai=NullRouter(),
        clock=clock,
        environ={},
        log_stream=io.StringIO(),
    )
    client = httpx.Client(transport=httpx.MockTransport(lambda _r: httpx.Response(200)))
    fetcher = SafeFetcher.from_context(ctx, client=client, sleep=Sleeper(clock))
    fetcher.close()
    assert not client.is_closed  # the caller owns an injected client
    client.close()


# ---- The per-fetch deadline (a1-collector.md; read_s alone does not stop a slow drip) ----------


def dripping(watch: Stopwatch, chunks: int, seconds_each: float) -> Iterator[bytes]:
    """A body that keeps sending, one small chunk at a time, each taking `seconds_each`."""
    for _ in range(chunks):
        watch.advance(seconds_each)
        yield b"<!-- drip -->"


def test_a_server_that_drips_its_body_is_cut_off_at_the_total_deadline() -> None:
    watch = Stopwatch()
    # Every chunk arrives within read_s (20 s) so no per-chunk timeout fires, but 10 x 10 s
    # is far beyond total_s.
    h = Harness(lambda _r: httpx.Response(200, content=dripping(watch, 10, 10)), monotonic=watch)
    assert 10 < CONFIG.timeouts.read_s <= CONFIG.timeouts.total_s
    with pytest.raises(FetchDeadlineError, match="took longer than"):
        h.fetcher.fetch("https://feeds.example.com/rss", respect_robots=False)
    assert watch.at - 1000.0 < CONFIG.timeouts.total_s + 10 + 1e-9  # stopped, not drained


def test_a_fetch_inside_the_deadline_succeeds() -> None:
    watch = Stopwatch()
    h = Harness(lambda _r: httpx.Response(200, content=dripping(watch, 3, 5)), monotonic=watch)
    response = h.fetcher.fetch("https://feeds.example.com/rss", respect_robots=False)
    assert response.content == b"<!-- drip -->" * 3


def test_the_deadline_covers_every_redirect_hop_not_each_hop() -> None:
    watch = Stopwatch()

    def handler(request: httpx.Request) -> httpx.Response:
        watch.advance(CONFIG.timeouts.total_s / 3 + 1)  # each hop alone is quick enough
        step = int(request.url.path.strip("/") or 0)
        return httpx.Response(302, headers={"location": f"/{step + 1}"})

    h = Harness(handler, monotonic=watch)
    with pytest.raises(FetchDeadlineError):
        h.fetcher.fetch("https://a.example/0", respect_robots=False)
    assert len(h.requests) == 3  # a fourth hop never starts


def test_the_deadline_is_a_source_fetch_error() -> None:
    assert issubclass(FetchDeadlineError, SourceFetchError)


def test_waiting_for_the_rate_limit_does_not_use_up_the_deadline() -> None:
    watch = Stopwatch()
    h = Harness(lambda _r: httpx.Response(200, content=b"ok"), monotonic=watch)
    h.sleeper.watch = watch  # a politeness wait of 2 s now costs 200 s on the stopwatch
    h.fetcher.fetch("https://feeds.example.com/a", respect_robots=False)
    h.fetcher.fetch("https://feeds.example.com/b", respect_robots=False)
    assert h.sleeper.delays == [2.0]
    assert watch.at - 1000.0 >= 200
    assert len(h.requests) == 2


def test_each_request_gets_no_more_time_than_is_left() -> None:
    watch = Stopwatch()
    seen: list[httpx.Timeout] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(httpx.Timeout(**request.extensions["timeout"]))
        if request.url.path == "/0":
            watch.advance(40)  # the first hop leaves only total_s - 40 s
            return httpx.Response(302, headers={"location": "/1"})
        return httpx.Response(200, content=b"ok")

    h = Harness(handler, monotonic=watch)
    h.fetcher.fetch("https://a.example/0", respect_robots=False)
    first, second = seen
    assert first.read == CONFIG.timeouts.read_s
    assert second.read == pytest.approx(CONFIG.timeouts.total_s - 40)
    assert second.connect == pytest.approx(CONFIG.timeouts.total_s - 40)


# ---- Hostile: HTTPS only, redirects, private targets -----------------------------------------


def test_plain_http_url_is_refused_without_a_request() -> None:
    h = Harness(lambda _r: httpx.Response(200))
    with pytest.raises(SourceFetchError, match="non-HTTPS"):
        h.fetcher.fetch("http://feeds.example.com/rss", respect_robots=False)
    assert h.requests == []


def test_redirect_to_http_is_refused() -> None:
    h = Harness(
        serve(
            {"https://a.example/f": httpx.Response(301, headers={"location": "http://a.example/f"})}
        )
    )
    with pytest.raises(SourceFetchError, match="redirect to non-HTTPS"):
        h.fetcher.fetch("https://a.example/f", respect_robots=False)
    assert h.urls == ["https://a.example/f"]  # the http URL was never requested


def test_redirect_to_other_scheme_is_refused() -> None:
    h = Harness(
        serve(
            {"https://a.example/f": httpx.Response(302, headers={"location": "file:///etc/hosts"})}
        )
    )
    with pytest.raises(SourceFetchError, match="non-HTTPS"):
        h.fetcher.fetch("https://a.example/f", respect_robots=False)


def test_redirects_are_followed_and_relative_locations_resolved() -> None:
    h = Harness(
        serve(
            {
                "https://a.example/old": httpx.Response(301, headers={"location": "/new"}),
                "https://a.example/new": httpx.Response(
                    307, headers={"location": "https://b.example/x"}
                ),
                "https://b.example/x": httpx.Response(200, content=b"done"),
            }
        )
    )
    response = h.fetcher.fetch("https://a.example/old", respect_robots=False)
    assert response.content == b"done"
    assert response.url == "https://b.example/x"
    assert response.redirects == 2


def redirect_chain(length: int) -> Handler:
    """/0 → /1 → … → /length (200)."""

    def handler(request: httpx.Request) -> httpx.Response:
        step = int(request.url.path.strip("/") or 0)
        if step >= length:
            return httpx.Response(200, content=b"end")
        return httpx.Response(302, headers={"location": f"/{step + 1}"})

    return handler


def test_five_redirects_are_allowed_six_are_not() -> None:
    assert CONFIG.max_redirects == 5
    ok = Harness(redirect_chain(5)).fetcher.fetch("https://a.example/0", respect_robots=False)
    assert ok.redirects == 5
    with pytest.raises(SourceFetchError, match="more than 5 redirects"):
        Harness(redirect_chain(6)).fetcher.fetch("https://a.example/0", respect_robots=False)


def test_redirect_loop_stops() -> None:
    h = Harness(lambda _r: httpx.Response(302, headers={"location": "/again"}))
    with pytest.raises(SourceFetchError, match="redirects"):
        h.fetcher.fetch("https://a.example/again", respect_robots=False)
    assert len(h.requests) == CONFIG.max_redirects + 1


def test_redirect_without_location_fails() -> None:
    h = Harness(lambda _r: httpx.Response(302))
    with pytest.raises(SourceFetchError, match="without Location"):
        h.fetcher.fetch("https://a.example/f", respect_robots=False)


@pytest.mark.parametrize(
    "url",
    [
        "https://localhost/feed",
        "https://LOCALHOST./feed",
        "https://feeds.localhost/feed",
        "https://printer.local/feed",
        "https://db.internal/feed",
        "https://intranet/feed",  # single-label name
        "https://127.0.0.1/feed",
        "https://10.1.2.3/feed",
        "https://172.16.0.9/feed",
        "https://192.168.1.1/feed",
        "https://169.254.169.254/latest/meta-data/",
        "https://0.0.0.0/feed",
        "https://[::1]/feed",
        "https://[fd00::1]/feed",
        "https://[::ffff:127.0.0.1]/feed",
        "https://2130706433/feed",  # 127.0.0.1 as one number
        "https://0x7f.0.0.1/feed",
    ],
)
def test_private_and_local_targets_are_refused(url: str) -> None:
    h = Harness(lambda _r: httpx.Response(200))
    with pytest.raises(SourceFetchError, match="private or local"):
        h.fetcher.fetch(url, respect_robots=False)
    assert h.requests == []


def test_redirect_to_private_address_is_refused() -> None:
    h = Harness(
        serve(
            {
                "https://a.example/f": httpx.Response(
                    302, headers={"location": "https://169.254.169.254/latest/"}
                )
            }
        )
    )
    with pytest.raises(SourceFetchError, match="private or local"):
        h.fetcher.fetch("https://a.example/f", respect_robots=False)
    assert h.urls == ["https://a.example/f"]


@pytest.mark.parametrize(
    "address",
    [
        "10.0.0.1",
        "127.0.0.1",
        "169.254.0.1",
        "240.0.0.1",
        "224.0.0.1",
        "::",
        "ff02::1",
        "fec0::1",
        "::ffff:1.1.1.1",
    ],
)
def test_dns_rejects_any_non_public_address_before_the_first_request(address: str) -> None:
    h = Harness(lambda _r: httpx.Response(200), resolver=lambda _host: ["1.1.1.1", address])
    with pytest.raises(SourceFetchError, match="non-public"):
        h.fetcher.fetch("https://a.example/f", respect_robots=False)
    assert h.requests == []


def test_dns_checks_each_redirect_even_for_the_same_hostname() -> None:
    addresses = iter([["1.1.1.1", "2606:4700:4700::1111"], ["127.0.0.1"]])
    h = Harness(
        lambda _r: httpx.Response(302, headers={"location": "/next"}),
        resolver=lambda _host: next(addresses),
    )
    with pytest.raises(SourceFetchError, match="non-public"):
        h.fetcher.fetch("https://a.example/f", respect_robots=False)
    assert h.urls == ["https://a.example/f"]


@pytest.mark.parametrize("empty", [False, True])
def test_dns_failure_is_a_source_fetch_error(empty: bool) -> None:
    def resolve(_host: str) -> list[str]:
        if empty:
            return []
        raise socket.gaierror("fixture DNS failure")

    h = Harness(lambda _r: httpx.Response(200), resolver=resolve)
    with pytest.raises(SourceFetchError, match="DNS resolution failed"):
        h.fetcher.fetch("https://a.example/f", respect_robots=False)
    assert h.requests == []


@pytest.mark.parametrize(
    "url",
    ["https://user:pw@a.example/f", "https:///nohost", "https://a.example:bad/f"],
)
def test_malformed_urls_are_refused(url: str) -> None:
    h = Harness(lambda _r: httpx.Response(200))
    with pytest.raises(SourceFetchError, match="refused"):
        h.fetcher.fetch(url, respect_robots=False)
    assert h.requests == []


# ---- Hostile: oversize -----------------------------------------------------------------------


def test_response_at_the_cap_is_accepted_and_one_over_is_not() -> None:
    cap = 1000
    ok = Harness(lambda _r: httpx.Response(200, content=b"x" * cap), small_cap(cap))
    assert len(ok.fetcher.fetch("https://a.example/f", respect_robots=False).content) == cap
    big = Harness(lambda _r: httpx.Response(200, content=iter([b"x" * (cap + 1)])), small_cap(cap))
    with pytest.raises(SourceFetchError, match="over the 1000-byte cap"):
        big.fetcher.fetch("https://a.example/f", respect_robots=False)


def test_endless_body_is_aborted_without_reading_it_all() -> None:
    cap = CONFIG.max_response_bytes
    chunk = b"x" * 65536
    chunks_read = 0

    def endless() -> Iterator[bytes]:
        nonlocal chunks_read
        while True:  # a server that never stops; no Content-Length
            chunks_read += 1
            yield chunk

    h = Harness(lambda _r: httpx.Response(200, content=endless()))
    with pytest.raises(SourceFetchError, match="byte cap"):
        h.fetcher.fetch("https://a.example/f", respect_robots=False)
    assert chunks_read * len(chunk) <= cap + 2 * len(chunk)


def test_content_length_over_cap_is_refused_early() -> None:
    reads: list[int] = []

    def never_read() -> Iterator[bytes]:
        reads.append(1)
        yield b""

    h = Harness(
        lambda _r: httpx.Response(
            200,
            headers={"content-length": str(CONFIG.max_response_bytes + 1)},
            content=never_read(),
        )
    )
    with pytest.raises(SourceFetchError, match="declares"):
        h.fetcher.fetch("https://a.example/f", respect_robots=False)
    assert reads == []  # the body was never read


def test_lying_content_length_does_not_bypass_the_cap() -> None:
    cap = 1000
    h = Harness(
        lambda _r: httpx.Response(
            200, headers={"content-length": "10"}, content=iter([b"x" * 600, b"x" * 600])
        ),
        small_cap(cap),
    )
    with pytest.raises(SourceFetchError, match="byte cap"):
        h.fetcher.fetch("https://a.example/f", respect_robots=False)


def test_compression_bomb_is_capped_after_decoding() -> None:
    cap = 10_000
    bomb = gzip.compress(b"\0" * 5_000_000)
    assert len(bomb) < cap  # small on the wire, huge once decoded
    h = Harness(
        lambda _r: httpx.Response(200, headers={"content-encoding": "gzip"}, content=bomb),
        small_cap(cap),
    )
    with pytest.raises(SourceFetchError, match="byte cap"):
        h.fetcher.fetch("https://a.example/f", respect_robots=False)


# ---- Hostile: XML ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name",
    ["billion_laughs.xml", "xxe_file.xml", "xxe_http.xml", "dtd_only.xml"],
)
def test_hostile_xml_is_rejected(name: str) -> None:
    content = (HOSTILE / name).read_bytes()
    with pytest.raises(UnsafeXmlError, match="unsafe XML rejected"):
        check_xml_safe(content)
    with pytest.raises(UnsafeXmlError):
        parse_feed(content, max_items=300, tracking_params=TRACKING)


def test_malformed_xml_is_rejected() -> None:
    with pytest.raises(UnsafeXmlError, match="not well-formed"):
        parse_feed(
            (HOSTILE / "malformed.xml").read_bytes(), max_items=300, tracking_params=TRACKING
        )


@pytest.mark.parametrize(
    "name",
    ["billion_laughs.xml", "xxe_file.xml", "xxe_http.xml", "dtd_only.xml", "malformed.xml"],
)
def test_hostile_feed_never_reaches_feedparser(name: str, monkeypatch: pytest.MonkeyPatch) -> None:
    def forbidden(*_a: object, **_k: object) -> None:
        raise AssertionError("feedparser must only see XML that passed defusedxml")

    monkeypatch.setattr(feedparser, "parse", forbidden)
    body = (HOSTILE / name).read_bytes()
    h = Harness(lambda _r: httpx.Response(200, content=body))
    with pytest.raises(UnsafeXmlError):
        h.fetcher.fetch_feed("https://feeds.example.com/rss")
    assert h.urls == ["https://feeds.example.com/rss"]  # no robots.txt request for a feed


def test_unsafe_xml_error_is_a_source_fetch_error() -> None:
    assert issubclass(UnsafeXmlError, SourceFetchError)
    assert issubclass(RobotsDisallowedError, SourceFetchError)


# ---- Feeds -----------------------------------------------------------------------------------


def test_rss_fixture_parses_with_normalised_links_and_dates() -> None:
    feed = parse_feed(
        (FIXTURES / "rss_basic.xml").read_bytes(), max_items=300, tracking_params=TRACKING
    )
    assert [e.title for e in feed.entries] == [
        "Central bank holds rates",
        "Bridge opens",
        "Mail link entry",
    ]
    assert feed.dropped == 0
    first, second, third = feed.entries
    assert first.link == "https://news.example.com/a/1?id=7"
    assert first.published_at == datetime(2026, 12, 4, 2, 30, tzinfo=UTC)
    assert first.summary == "The bank kept its rate unchanged."
    assert second.link == "https://news.example.com/a/2"  # http upgraded, ref= removed
    assert second.published_at is None  # malformed date
    assert third.link is None  # not an http(s) link


def test_atom_fixture_dates_are_utc() -> None:
    feed = parse_feed(
        (FIXTURES / "atom_basic.xml").read_bytes(), max_items=300, tracking_params=TRACKING
    )
    (entry,) = feed.entries
    assert entry.link == "https://atom.example.com/p/1"
    assert entry.published_at == datetime(2026, 12, 3, 21, 30, tzinfo=UTC)
    assert entry.published_at is not None
    assert entry.published_at.utcoffset() == timedelta(0)


def test_feed_items_are_capped() -> None:
    items = "".join(
        f"<item><title>t{i}</title><link>https://a.example/{i}</link></item>" for i in range(50)
    )
    xml = (
        f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{items}</channel></rss>'
    )
    feed = parse_feed(xml.encode(), max_items=10, tracking_params=TRACKING)
    assert [e.title for e in feed.entries] == [f"t{i}" for i in range(10)]
    assert feed.dropped == 40


def test_default_item_cap_is_300() -> None:
    assert CONFIG.max_feed_items == 300
    items = "".join(f"<item><title>t{i}</title></item>" for i in range(305))
    xml = (
        f'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title>{items}</channel></rss>'
    )
    h = Harness(lambda _r: httpx.Response(200, content=xml.encode()))
    feed = h.fetcher.fetch_feed("https://feeds.example.com/rss")
    assert len(feed.entries) == 300
    assert feed.dropped == 5


def test_out_of_range_date_becomes_none() -> None:
    xml = (
        b'<?xml version="1.0"?><rss version="2.0"><channel><title>x</title><item><title>t</title>'
        b"<pubDate>Thu, 04 Dec 0000 02:30:00 GMT</pubDate></item></channel></rss>"
    )
    (entry,) = parse_feed(xml, max_items=5, tracking_params=TRACKING).entries
    assert entry.published_at is None


def test_fetch_feed_end_to_end_makes_one_request() -> None:
    body = (FIXTURES / "rss_basic.xml").read_bytes()
    h = Harness(serve({"https://wire.example.com/feed": httpx.Response(200, content=body)}))
    feed = h.fetcher.fetch_feed("https://wire.example.com/feed")
    assert len(feed.entries) == 3
    assert h.urls == ["https://wire.example.com/feed"]


# ---- robots.txt through the fetcher (FR-LEG-06) ----------------------------------------------

ROBOTS = "https://news.example.com/robots.txt"
ROBOTS_TXT = b"User-agent: *\nDisallow: /private/\n"


def test_disallowed_page_is_never_fetched() -> None:
    h = Harness(
        serve(
            {
                ROBOTS: httpx.Response(200, content=ROBOTS_TXT),
                "https://news.example.com/private/a": httpx.Response(200, content=b"secret"),
            }
        )
    )
    with pytest.raises(RobotsDisallowedError):
        h.fetcher.fetch("https://news.example.com/private/a")
    assert h.urls == [ROBOTS]


def test_allowed_page_is_fetched_and_robots_cached_per_host() -> None:
    h = Harness(
        serve(
            {
                ROBOTS: httpx.Response(200, content=ROBOTS_TXT),
                "https://news.example.com/a": httpx.Response(200, content=b"A"),
                "https://news.example.com/b": httpx.Response(200, content=b"B"),
            }
        )
    )
    assert h.fetcher.fetch("https://news.example.com/a").content == b"A"
    assert h.fetcher.fetch("https://news.example.com/b").content == b"B"
    with pytest.raises(RobotsDisallowedError):
        h.fetcher.fetch("https://news.example.com/private/c")
    assert h.urls.count(ROBOTS) == 1  # fetched once, then cached for the run
    robots_request = h.requests[0]
    assert robots_request.headers["user-agent"] == CONFIG.user_agent


def test_robots_is_per_host() -> None:
    h = Harness(
        serve(
            {
                ROBOTS: httpx.Response(200, content=b"User-agent: *\nDisallow: /\n"),
                "https://other.example.org/robots.txt": httpx.Response(200, content=b""),
                "https://other.example.org/a": httpx.Response(200, content=b"A"),
            }
        )
    )
    with pytest.raises(RobotsDisallowedError):
        h.fetcher.fetch("https://news.example.com/a")
    assert h.fetcher.fetch("https://other.example.org/a").content == b"A"


def test_missing_robots_txt_allows_everything() -> None:
    h = Harness(
        serve({"https://news.example.com/a": httpx.Response(200, content=b"A")})  # robots: 404
    )
    assert h.fetcher.fetch("https://news.example.com/a").content == b"A"
    assert "fetch.robots" in h.log_events()


@pytest.mark.parametrize("status", [401, 403, 429, 500, 503])
def test_unavailable_robots_txt_disallows_everything(status: int) -> None:
    h = Harness(
        serve(
            {
                ROBOTS: httpx.Response(status),
                "https://news.example.com/a": httpx.Response(200, content=b"A"),
            }
        )
    )
    with pytest.raises(RobotsDisallowedError):
        h.fetcher.fetch("https://news.example.com/a")
    assert h.urls == [ROBOTS]
    assert "fetch.robots_unavailable" in h.log_events()


def test_unreachable_robots_txt_disallows_everything() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            raise httpx.ConnectTimeout("slow")
        return httpx.Response(200, content=b"A")

    h = Harness(handler)
    with pytest.raises(RobotsDisallowedError):
        h.fetcher.fetch("https://news.example.com/a")
    assert "fetch.robots_unavailable" in h.log_events()


def test_oversize_robots_txt_disallows_everything() -> None:
    h = Harness(
        serve(
            {
                ROBOTS: httpx.Response(200, content=b"#" * 2000),
                "https://news.example.com/a": httpx.Response(200, content=b"A"),
            }
        ),
        small_cap(1000),
    )
    with pytest.raises(RobotsDisallowedError):
        h.fetcher.fetch("https://news.example.com/a")


def test_robots_is_checked_on_every_redirect_hop() -> None:
    h = Harness(
        serve(
            {
                ROBOTS: httpx.Response(200, content=b""),
                "https://news.example.com/a": httpx.Response(
                    301, headers={"location": "https://blocked.example.org/x"}
                ),
                "https://blocked.example.org/robots.txt": httpx.Response(
                    200, content=b"User-agent: *\nDisallow: /\n"
                ),
                "https://blocked.example.org/x": httpx.Response(200, content=b"never"),
            }
        )
    )
    with pytest.raises(RobotsDisallowedError):
        h.fetcher.fetch("https://news.example.com/a")
    assert "https://blocked.example.org/x" not in h.urls


def test_robots_txt_redirect_to_http_disallows_everything() -> None:
    h = Harness(
        serve(
            {
                ROBOTS: httpx.Response(
                    301, headers={"location": "http://news.example.com/robots.txt"}
                ),
                "https://news.example.com/a": httpx.Response(200, content=b"A"),
            }
        )
    )
    with pytest.raises(RobotsDisallowedError):
        h.fetcher.fetch("https://news.example.com/a")


def test_robots_requests_are_rate_limited_like_any_other() -> None:
    h = Harness(
        serve(
            {
                ROBOTS: httpx.Response(200, content=b""),
                "https://news.example.com/a": httpx.Response(200, content=b"A"),
            }
        )
    )
    h.fetcher.fetch("https://news.example.com/a")
    assert h.sleeper.delays == [CONFIG.per_domain_interval_s]  # robots.txt, then the page


# ---- Hostile: malformed URLs, robots patterns, ports (security review) ------------------------


FULLWIDTH_SLASH = chr(0xFF0F)  # NFKC-normalises to "/", which urlsplit refuses in a host


@pytest.mark.parametrize(
    "location", ["https://[x", "https://exam" + FULLWIDTH_SLASH + "ple.com/", "https://[::1"]
)
def test_a_malformed_redirect_location_is_a_source_fetch_error(location: str) -> None:
    h = Harness(
        serve(
            {"https://a.example/f": httpx.Response(302, headers=[(b"location", location.encode())])}
        )
    )
    with pytest.raises(SourceFetchError):
        h.fetcher.fetch("https://a.example/f", respect_robots=False)


@pytest.mark.parametrize(
    "url", ["https://[x/feed", "https://exam" + FULLWIDTH_SLASH + "ple.com/feed"]
)
def test_a_malformed_initial_url_is_a_source_fetch_error(url: str) -> None:
    h = Harness(lambda _r: httpx.Response(200))
    with pytest.raises(SourceFetchError):
        h.fetcher.fetch(url, respect_robots=False)
    assert h.requests == []


@pytest.mark.parametrize("url", ["https://a.example:8443/f", "https://a.example:80/f"])
def test_only_the_default_https_port_is_allowed(url: str) -> None:
    h = Harness(lambda _r: httpx.Response(200))
    with pytest.raises(SourceFetchError, match="port"):
        h.fetcher.fetch(url, respect_robots=False)
    assert h.requests == []


def test_the_default_port_written_out_is_allowed() -> None:
    h = Harness(lambda _r: httpx.Response(200, content=b"ok"))
    assert h.fetcher.fetch("https://a.example:443/f", respect_robots=False).content == b"ok"


def test_a_pathological_robots_wildcard_rule_matches_in_bounded_time() -> None:
    text = "User-agent: *\nDisallow: /*a*a*a*a*a*a*a*a*a*a*b\n"
    rules = RobotsRules.parse(text, TOKEN)
    started = time.perf_counter()
    assert rules.allows("https://example.com/" + "a" * 2_000)
    assert not rules.allows("https://example.com/" + "a" * 2_000 + "b")
    assert not rules.allows("https://example.com/" + "a" * 10_000)  # past the window: closed
    assert not rules.allows("https://example.com/" + "a" * 10_000 + "b")
    assert time.perf_counter() - started < 1.0


def test_robots_repeated_stars_collapse_and_anchors_still_work() -> None:
    text = "User-agent: *\nDisallow: /a***b$\n"
    assert not allowed(text, "/aXXb")
    assert allowed(text, "/aXXbc")
    assert not allowed(text, "/ab")


def test_robots_parsing_is_capped_in_size_and_rules_per_group() -> None:
    filler = "# " + "x" * 998 + "\n"
    late = "User-agent: *\nDisallow: /late\n"
    assert allowed(filler * 600 + late, "/late")  # past 500 KiB: not read
    many = "User-agent: *\n" + "".join(f"Disallow: /p{i}/\n" for i in range(5_000))
    assert not allowed(many, "/p0/")
    assert not allowed(many, "/p4999/")


def test_an_overlong_disallow_is_kept_as_its_unanchored_prefix() -> None:
    text = "User-agent: *\n" + "Disallow: /" + "a" * 2_000 + "$\n"
    assert not allowed(text, "/" + "a" * 600)  # the 512-character prefix blocks it
    assert allowed(text, "/b")


def test_an_overlong_allow_is_dropped() -> None:
    text = "User-agent: *\nDisallow: /p/\nAllow: /p/" + "a" * 2_000 + "\n"
    assert not allowed(text, "/p/" + "a" * 2_000)  # the Allow does not unblock anything


def test_a_group_over_the_rule_cap_is_disallow_all_and_is_logged() -> None:
    many = "User-agent: *\n" + "".join(f"Allow: /p{i}/\n" for i in range(501))
    assert not allowed(many, "/p0/")
    assert not allowed(many, "/elsewhere")
    assert RobotsRules.parse(many, TOKEN).too_complex
    exactly = "User-agent: *\n" + "".join(f"Disallow: /p{i}/\n" for i in range(500))
    assert not RobotsRules.parse(exactly, TOKEN).too_complex
    assert allowed(exactly, "/elsewhere")
    other = many + "\nUser-agent: sincewhenbot\nDisallow: /x\n"
    assert allowed(other, "/p0/")  # only the group that applies to us counts

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, content=many.encode())
        return httpx.Response(200, content=b"page")

    h = Harness(handler)
    with pytest.raises(RobotsDisallowedError):
        h.fetcher.fetch("https://a.example/news")
    assert "fetch.robots_too_complex" in h.log_events()


def test_a_path_longer_than_the_match_window_is_decided_on_its_start_or_disallowed() -> None:
    long = "a" * 3_000
    assert not allowed("User-agent: *\nDisallow: /a\n", "/" + long)  # decided in the window
    assert not allowed("User-agent: *\nDisallow: /b\n", "/b")
    assert not allowed("User-agent: *\nDisallow: /b\n", "/" + long)  # no decision: disallowed
    assert not allowed("User-agent: *\nDisallow: /*.pdf$\n", "/" + long)  # anchors undecidable
    assert allowed("User-agent: *\nDisallow: /b\n", "/" + "a" * 2_000)  # inside the window
