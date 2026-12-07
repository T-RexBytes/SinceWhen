"""Source Steward setup mode (T-M1-06, FR-STW-01, FR-SRC-01/03/06, FR-STW-03). No network:
every fetch goes through `httpx.MockTransport` and the fixtures in `fixtures/steward/`."""

import io
import json
import shutil
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from itertools import combinations
from pathlib import Path
from typing import Any

import httpx
import pytest

from pipeline.__main__ import main
from pipeline.agents.a1_collector import build_item
from pipeline.clock import FrozenClock
from pipeline.config import (
    SECTION_ORDER,
    Config,
    SeedSource,
    SeedSourcesConfig,
    StewardConfig,
    load_config,
)
from pipeline.errors import SinceWhenError, StoreCorrupt
from pipeline.fetch import FeedEntry, RateLimitedFetchError, SafeFetcher
from pipeline.log import Logger
from pipeline.rules.independence import compile_wire_credits, independent_count, places_found
from pipeline.schemas import Registry
from pipeline.steward import steward
from pipeline.steward.steward import (
    check_registry,
    discover_feed_links,
    guess_feed_urls,
    is_working,
    probe_feed,
    run_setup,
    section_owner_groups,
)
from pipeline.stores import RegistryStore, Stores, recover_all

pytestmark = pytest.mark.usefixtures("public_dns")

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures" / "steward"
EMPTY_STORES = ROOT / "fixtures" / "stores" / "empty"
START = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)
CONFIG = load_config()
ENABLED = [s for s in CONFIG.seed_sources.sources if s.enabled]

type Handler = Callable[[httpx.Request], httpx.Response]


# ---- Test doubles ----------------------------------------------------------------------------


def html(name: str) -> httpx.Response:
    return httpx.Response(
        200, content=(FIXTURES / name).read_bytes(), headers={"content-type": "text/html"}
    )


def feed(name: str) -> httpx.Response:
    return httpx.Response(
        200, content=(FIXTURES / name).read_bytes(), headers={"content-type": "application/rss+xml"}
    )


def gone() -> httpx.Response:
    return httpx.Response(404)


class Fetching:
    """A fetcher over a handler, the clock it runs on, and the requests it made."""

    def __init__(self, handler: Handler) -> None:
        self.clock = FrozenClock(START)
        self.requests: list[httpx.Request] = []
        self.sleeps: list[float] = []
        # One ordered list of ("request", path, status) and ("sleep", seconds) events.
        self.timeline: list[tuple[Any, ...]] = []
        self.log_stream = io.StringIO()
        self.log = Logger(self.clock, stream=self.log_stream, min_level="debug")

        def record(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            response = handler(request)
            self.timeline.append(("request", request.url.path, response.status_code))
            return response

        self.fetcher = self._make(CONFIG, record)

    def _make(self, config: Config, handler: Handler) -> SafeFetcher:
        return SafeFetcher(
            config.fetch,
            clock=self.clock,
            log=self.log,
            client=httpx.Client(transport=httpx.MockTransport(handler)),
            sleep=self._sleep,
        )

    def _sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.timeline.append(("sleep", seconds))
        self.clock.advance(timedelta(seconds=seconds))

    @property
    def urls(self) -> list[str]:
        return [str(r.url) for r in self.requests]

    def events(self, name: str) -> list[dict[str, Any]]:
        lines = [json.loads(line) for line in self.log_stream.getvalue().splitlines()]
        return [line for line in lines if line["event"] == name]


def routes(table: dict[str, Callable[[], httpx.Response]]) -> Handler:
    """Answer by `host/path` (a leading `www.` is ignored); anything else is 404."""

    def handler(request: httpx.Request) -> httpx.Response:
        key = f"{request.url.host.removeprefix('www.')}{request.url.path}"
        return table.get(key, gone)()

    return handler


def seed(
    id_: str = "daily",
    *,
    homepage: str = "https://news.example.com",
    extra: tuple[str, ...] = (),
    kind: str = "rss",
    role: str = "evidence",
    category: str = "general",
    sections: tuple[str, ...] = ("world",),
    owner: str | None = None,
    confirm: bool = False,
    hint: str | None = None,
    enabled: bool = True,
) -> SeedSource:
    return SeedSource.model_validate(
        {
            "id": id_,
            "name": id_.title(),
            "homepage": homepage,
            "extra_homepages": list(extra),
            "kind": kind,
            "role": role,
            "category": category,
            "sections": list(sections),
            "owner_group": owner or id_,
            "confirm_owner": confirm,
            "tier": 1 if role == "evidence" else None,
            "paywalled": False,
            "language": "en",
            "feed_hint": hint,
            "enabled": enabled,
            "disabled_reason": None if enabled else "Test: switched off.",
        }
    )


def config_with(seeds: list[SeedSource], **steward_overrides: Any) -> Config:
    """The real config with a small seed list (the per-section rule is not applied to it)."""
    seed_config = SeedSourcesConfig.model_construct(sources=seeds)
    steward_config = CONFIG.steward.model_copy(update=steward_overrides)
    return CONFIG.model_copy(update={"seed_sources": seed_config, "steward": steward_config})


def setup(
    config: Config,
    handler: Handler,
    data_dir: Path,
    *,
    min_sources: int = 1,
) -> tuple[steward.SetupResult, Fetching, RegistryStore]:
    fetching = Fetching(handler)
    store = RegistryStore(data_dir, min_sources=min_sources)
    result = run_setup(config, store, fetching.fetcher, clock=fetching.clock, log=fetching.log)
    return result, fetching, store


def one(
    handler: Handler, tmp_path: Path, seed_: SeedSource | None = None, **overrides: Any
) -> tuple[steward.SourceOutcome, Fetching]:
    seed_ = seed_ or seed()
    result, fetching, _ = setup(config_with([seed_], **overrides), handler, tmp_path / "data")
    (outcome,) = result.outcomes
    return outcome, fetching


# ---- Feed discovery on fixture homepages -----------------------------------------------------


def test_feed_links_are_found_in_page_order_with_comment_feeds_last() -> None:
    page = (FIXTURES / "homepage_alternates.html").read_bytes()

    links = discover_feed_links(page, "https://news.example.com/")

    assert links == [
        "https://news.example.com/feed.xml",  # relative link resolved
        "https://news.example.com/atom.xml",  # http upgraded, fragment dropped
        "https://news.example.com/comments/feed.xml",  # comments last
    ]


def test_feed_links_resolve_against_the_final_url() -> None:
    page = b'<link rel="alternate" type="application/atom+xml" href="feed.atom">'

    assert discover_feed_links(page, "https://blog.example.com/news/") == [
        "https://blog.example.com/news/feed.atom"
    ]


def test_a_page_without_feed_links_gives_none() -> None:
    assert (
        discover_feed_links((FIXTURES / "homepage_plain.html").read_bytes(), "https://x.test/")
        == []
    )


def test_garbage_html_does_not_raise() -> None:
    assert (
        discover_feed_links(
            b"<link rel=alternate type=application/rss+xml href=", "https://x.test/"
        )
        == []
    )
    assert discover_feed_links(b"\xff\xfe<<<>>>", "https://x.test/") == []


def test_guessed_addresses_try_the_homepage_path_before_the_root() -> None:
    paths = ["/feed", "/rss"]

    assert guess_feed_urls("https://www.reddit.com/r/opencode", paths) == [
        "https://www.reddit.com/r/opencode/feed",
        "https://www.reddit.com/r/opencode/rss",
        "https://www.reddit.com/feed",
        "https://www.reddit.com/rss",
    ]
    assert guess_feed_urls("https://news.example.com/", paths) == [
        "https://news.example.com/feed",
        "https://news.example.com/rss",
    ]


# ---- Testing a feed --------------------------------------------------------------------------


def test_probe_counts_items_and_recent_items() -> None:
    fetching = Fetching(routes({"news.example.com/feed.xml": lambda: feed("feed_good.xml")}))

    probe = probe_feed(
        fetching.fetcher, "https://news.example.com/feed.xml", now=START, recent_days=7
    )

    assert (probe.items, probe.recent) == (3, 2)
    assert probe.newest == datetime(2026, 12, 3, 9, 0, tzinfo=UTC)


def test_probe_of_a_quiet_feed_has_no_recent_items() -> None:
    fetching = Fetching(routes({"quiet.example.com/f": lambda: feed("feed_stale.xml")}))

    probe = probe_feed(fetching.fetcher, "https://quiet.example.com/f", now=START, recent_days=7)

    assert (probe.items, probe.recent) == (2, 0)


# ---- One source: found, recorded, or failed (never fatal) ------------------------------------


def test_feed_from_a_homepage_link_is_recorded(tmp_path: Path) -> None:
    handler = routes(
        {
            "news.example.com/": lambda: html("homepage_alternates.html"),
            "news.example.com/feed.xml": lambda: feed("feed_good.xml"),
        }
    )

    outcome, _ = one(handler, tmp_path)

    assert outcome.status == "ok"
    assert outcome.feed is not None
    assert outcome.feed.url == "https://news.example.com/feed.xml"
    assert outcome.tried == ("https://news.example.com/feed.xml",)


@pytest.mark.parametrize(
    ("kind", "path"), [("page", "/"), ("rss", "/"), ("rss", "/feed.xml"), ("page", "/robots.txt")]
)
def test_rate_limited_request_retries_once_after_retry_after(
    tmp_path: Path, kind: str, path: str
) -> None:
    attempts = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        if request.url.path == path:
            attempts += 1
            if attempts == 1:
                return httpx.Response(429, headers={"Retry-After": "7"})
            if path == "/robots.txt":
                return httpx.Response(200, text="")  # an empty robots.txt allows everything
        if request.url.path == "/":
            return html("homepage_alternates.html")
        if request.url.path == "/feed.xml":
            return feed("feed_good.xml")
        return gone()

    outcome, fetching = one(handler, tmp_path, seed(kind=kind))

    assert outcome.status == "ok"
    assert attempts == 2
    index = fetching.timeline.index(("request", path, 429))
    assert fetching.timeline[index : index + 3] == [
        ("request", path, 429),
        ("sleep", 7.0),
        ("request", path, 200),
    ]


def test_second_429_fails_source(tmp_path: Path) -> None:
    url = "https://feeds.example.com/feed.xml"
    handler = routes(
        {
            "feeds.example.com/feed.xml": lambda: httpx.Response(429, headers={"Retry-After": "7"}),
            "news.example.com/feed": lambda: feed("feed_good.xml"),
        }
    )

    result, fetching, _ = setup(config_with([seed(hint=url)]), handler, tmp_path / "data")

    (outcome,) = result.failed
    assert "rate_limited" in outcome.reason
    (source,) = result.registry.sources
    assert source.feed_url is None
    assert source.health.fail_streak == 1
    assert "rate_limited" in source.reason_accepted
    assert fetching.urls == [url, url]
    assert fetching.sleeps == [7]


def test_retry_after_above_cap_fails_without_waiting(tmp_path: Path) -> None:
    url = "https://feeds.example.com/feed.xml"
    handler = routes(
        {"feeds.example.com/feed.xml": lambda: httpx.Response(429, headers={"Retry-After": "31"})}
    )

    outcome, fetching = one(handler, tmp_path, seed(hint=url))

    assert outcome.status == "failed"
    assert "rate_limited" in outcome.reason
    assert fetching.urls == [url]
    assert fetching.sleeps == []


def test_retry_after_http_date_uses_the_clock(tmp_path: Path) -> None:
    url = "https://feeds.example.com/feed.xml"
    retry_at = format_datetime(START + timedelta(seconds=11), usegmt=True)
    replies = iter([httpx.Response(429, headers={"Retry-After": retry_at}), feed("feed_good.xml")])

    outcome, fetching = one(
        routes({"feeds.example.com/feed.xml": lambda: next(replies)}), tmp_path, seed(hint=url)
    )

    assert outcome.status == "ok"
    assert fetching.urls == [url, url]
    assert fetching.sleeps == [11]


@pytest.mark.parametrize(
    "retry_after", [None, "invalid", "-1", "-5", "1e2", "nan", "inf", "5.5", ""]
)
def test_missing_or_invalid_retry_after_uses_default(
    tmp_path: Path, retry_after: str | None
) -> None:
    url = "https://feeds.example.com/feed.xml"
    headers = {} if retry_after is None else {"Retry-After": retry_after}
    replies = iter([httpx.Response(429, headers=headers), feed("feed_good.xml")])

    outcome, fetching = one(
        routes({"feeds.example.com/feed.xml": lambda: next(replies)}), tmp_path, seed(hint=url)
    )

    assert outcome.status == "ok"
    assert fetching.urls == [url, url]
    assert fetching.sleeps == [5]


def test_rate_limit_reasons_leave_out_the_redirect_query(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(302, headers={"Location": "/rules?signature=SECRET"})
        if request.url.path == "/rules":
            return httpx.Response(429, headers={"Retry-After": "7"})
        return gone()

    with pytest.raises(RateLimitedFetchError) as caught:
        Fetching(handler).fetcher.fetch("https://news.example.com/", retry_429=lambda _: 7.0)
    assert "rate_limited" in str(caught.value)
    assert "SECRET" not in str(caught.value)

    result, fetching, _ = setup(config_with([seed(kind="page")]), handler, tmp_path / "data")

    (outcome,) = result.failed
    assert "rate_limited" in outcome.reason
    assert not any("SECRET" in problem for problem in outcome.problems)
    assert "SECRET" not in result.registry.model_dump_json()
    assert "SECRET" not in fetching.log_stream.getvalue()


def test_two_seeds_on_one_host_make_one_robots_request_and_retry(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(429, headers={"Retry-After": "7"})
        return gone()

    sources = [seed("first", kind="page"), seed("second", kind="page")]
    result, fetching, _ = setup(config_with(sources), handler, tmp_path / "data")

    robots = [url for url in fetching.urls if url.endswith("/robots.txt")]
    assert len(robots) == 2  # the first request and its one retry, shared by both seeds
    assert fetching.sleeps == [7.0]
    assert len(result.failed) == 2
    assert all("rate_limited" in outcome.reason for outcome in result.failed)


@pytest.mark.parametrize("redirected", [False, True])
def test_cross_domain_discovered_feed_is_held_for_review(tmp_path: Path, redirected: bool) -> None:
    url = "https://feeds.other.co.uk/feed.xml"
    link = "/feed.xml" if redirected else url
    page = f'<link rel="alternate" type="application/rss+xml" href="{link}">'
    handler = routes(
        {
            "example.co.uk/": lambda: httpx.Response(200, text=page),
            "example.co.uk/feed.xml": lambda: httpx.Response(302, headers={"Location": url}),
            "feeds.other.co.uk/feed.xml": lambda: feed("feed_good.xml"),
        }
    )

    source = seed(homepage="https://www.example.co.uk")
    result, fetching, _ = setup(config_with([source]), handler, tmp_path / "data")

    assert result.failed == list(result.outcomes)
    assert result.registry.sources[0].feed_url is None
    assert url not in fetching.urls
    (event,) = fetching.events("steward.source")
    assert any(
        url in problem and "held for review" in problem for problem in event["data"]["problems"]
    )


def test_same_registrable_domain_discovered_feed_is_accepted(tmp_path: Path) -> None:
    url = "https://feeds.example.co.uk/feed.xml"
    held = "https://other.co.uk/feed.xml"
    page = (
        f'<link rel="alternate" type="application/rss+xml" href="{url}">'
        f'<link rel="alternate" type="application/rss+xml" href="{held}">'
    )
    handler = routes(
        {
            "example.co.uk/": lambda: httpx.Response(200, text=page),
            "feeds.example.co.uk/feed.xml": lambda: feed("feed_good.xml"),
        }
    )

    outcome, fetching = one(handler, tmp_path, seed(homepage="https://www.example.co.uk"))

    assert outcome.status == "ok"
    assert outcome.feed is not None
    assert outcome.feed.url == url
    assert fetching.urls.count(url) == 1
    assert held not in fetching.urls
    assert any(held in p and "held for review" in p for p in outcome.problems)


def test_www_homepage_accepts_feed_on_its_subdomain(tmp_path: Path) -> None:
    url = "https://feeds.x.com/feed.xml"
    page = f'<link rel="alternate" type="application/rss+xml" href="{url}">'
    handler = routes(
        {
            "x.com/": lambda: httpx.Response(200, text=page),
            "feeds.x.com/feed.xml": lambda: feed("feed_good.xml"),
        }
    )

    outcome, fetching = one(handler, tmp_path, seed(homepage="https://www.x.com"))

    assert outcome.status == "ok"
    assert outcome.feed is not None
    assert outcome.feed.url == url
    assert fetching.urls.count(url) == 1


def test_bbc_homepage_holds_feed_on_a_different_registrable_domain(tmp_path: Path) -> None:
    url = "https://feeds.bbci.co.uk/feed.xml"
    page = f'<link rel="alternate" type="application/rss+xml" href="{url}">'
    handler = routes(
        {
            "bbc.co.uk/": lambda: httpx.Response(200, text=page),
            "feeds.bbci.co.uk/feed.xml": lambda: feed("feed_good.xml"),
        }
    )

    outcome, fetching = one(handler, tmp_path, seed(homepage="https://www.bbc.co.uk"))

    assert outcome.status == "failed"
    assert url not in fetching.urls
    assert any(url in p and "held for review" in p for p in outcome.problems)


def test_feed_hint_is_tried_first_and_discovery_is_skipped(tmp_path: Path) -> None:
    handler = routes({"feeds.example.org/all.xml": lambda: feed("feed_good.xml")})

    outcome, fetching = one(handler, tmp_path, seed(hint="https://feeds.example.org/all.xml"))

    assert outcome.status == "ok"
    assert outcome.feed is not None
    assert outcome.feed.url == "https://feeds.example.org/all.xml"
    assert outcome.tried == ("https://feeds.example.org/all.xml",)
    assert not any("news.example.com" in url for url in fetching.urls)


def test_feed_hint_in_rdf_format_is_accepted(tmp_path: Path) -> None:
    handler = routes({"rss.example.org/rdf": lambda: feed("feed_rdf.xml")})

    outcome, _ = one(handler, tmp_path, seed(hint="https://rss.example.org/rdf"))

    assert outcome.status == "ok"
    assert outcome.feed is not None
    assert (outcome.feed.items, outcome.feed.recent) == (2, 2)


def test_discovery_recognises_an_rdf_alternate(tmp_path: Path) -> None:
    page = b'<link rel="alternate" type="application/rdf+xml" href="/rdf">'
    handler = routes(
        {
            "news.example.com/": lambda: httpx.Response(200, content=page),
            "news.example.com/rdf": lambda: feed("feed_rdf.xml"),
        }
    )
    outcome, _ = one(handler, tmp_path)
    assert outcome.feed is not None
    assert outcome.feed.recent == 2


def test_a_dead_feed_hint_falls_back_to_discovery(tmp_path: Path) -> None:
    handler = routes(
        {
            "news.example.com/": lambda: html("homepage_alternates.html"),
            "news.example.com/feed.xml": lambda: feed("feed_good.xml"),
        }
    )

    outcome, _ = one(handler, tmp_path, seed(hint="https://feeds.example.org/moved.xml"))

    assert outcome.feed is not None
    assert outcome.feed.url == "https://news.example.com/feed.xml"
    assert outcome.tried == (
        "https://feeds.example.org/moved.xml",
        "https://news.example.com/feed.xml",
    )
    assert any("feeds.example.org/moved.xml" in problem for problem in outcome.problems)


def test_a_disabled_seed_is_not_fetched_or_recorded(tmp_path: Path) -> None:
    handler = routes({"news.example.com/feed": lambda: feed("feed_good.xml")})
    seeds = [seed("daily"), seed("blocked", homepage="https://blocked.example.com", enabled=False)]

    result, fetching, _ = setup(config_with(seeds), handler, tmp_path / "data")

    assert [o.seed.id for o in result.outcomes] == ["daily"]
    assert [s.id for s in result.registry.sources] == ["daily"]
    assert not any("blocked.example.com" in url for url in fetching.urls)
    (event,) = fetching.events("steward.source_disabled")
    assert event["data"] == {"id": "blocked", "reason": "Test: switched off."}


def test_next_homepage_link_is_tried_when_the_first_is_dead(tmp_path: Path) -> None:
    handler = routes(
        {
            "news.example.com/": lambda: html("homepage_alternates.html"),
            "news.example.com/atom.xml": lambda: feed("feed_atom_good.xml"),
        }
    )

    outcome, _ = one(handler, tmp_path)

    assert outcome.feed is not None
    assert outcome.feed.url == "https://news.example.com/atom.xml"
    assert outcome.tried == (
        "https://news.example.com/feed.xml",
        "https://news.example.com/atom.xml",
    )


def test_common_path_is_used_when_the_homepage_has_no_feed_link(tmp_path: Path) -> None:
    handler = routes(
        {
            "news.example.com/": lambda: html("homepage_plain.html"),
            "news.example.com/rss": lambda: feed("feed_good.xml"),
        }
    )

    outcome, _ = one(handler, tmp_path)

    assert outcome.feed is not None
    assert outcome.feed.url == "https://news.example.com/rss"
    assert outcome.tried == ("https://news.example.com/feed", "https://news.example.com/rss")


def test_common_paths_are_tried_when_the_homepage_is_down(tmp_path: Path) -> None:
    handler = routes(
        {
            "news.example.com/": lambda: httpx.Response(500),
            "news.example.com/feeds/all": lambda: feed("feed_good.xml"),
        }
    )

    outcome, _ = one(handler, tmp_path)

    assert outcome.feed is not None
    assert outcome.feed.url == "https://news.example.com/feeds/all"


def test_a_page_robots_disallows_is_not_read_but_its_feed_is_still_tried(tmp_path: Path) -> None:
    handler = routes(
        {
            "news.example.com/robots.txt": lambda: httpx.Response(
                200, content=b"User-agent: *\nDisallow: /\n"
            ),
            "news.example.com/": lambda: html("homepage_alternates.html"),
            "news.example.com/feed": lambda: feed("feed_good.xml"),
        }
    )

    outcome, fetching = one(handler, tmp_path)

    assert outcome.feed is not None
    assert outcome.feed.url == "https://news.example.com/feed"
    assert "https://news.example.com/" not in fetching.urls  # FR-LEG-06
    assert "robots.txt disallows" in fetching.log_stream.getvalue()


def test_path_under_the_homepage_is_guessed(tmp_path: Path) -> None:
    handler = routes({"reddit.com/r/opencode/.rss": lambda: feed("feed_good.xml")})
    reddit = seed("r-opencode", homepage="https://www.reddit.com/r/opencode", owner="reddit")

    outcome, _ = one(handler, tmp_path, reddit)

    assert outcome.feed is not None
    assert outcome.feed.url == "https://www.reddit.com/r/opencode/.rss"


def test_extra_homepages_are_searched_too(tmp_path: Path) -> None:
    handler = routes(
        {
            "other.example.com/": lambda: html("homepage_alternates.html"),
            "other.example.com/feed.xml": lambda: feed("feed_good.xml"),
        }
    )
    two = seed(homepage="https://news.example.com", extra=("https://other.example.com",))

    outcome, _ = one(handler, tmp_path, two)

    assert outcome.feed is not None
    assert outcome.feed.url == "https://other.example.com/feed.xml"


def test_a_dead_feed_is_recorded_as_failed(tmp_path: Path) -> None:
    result, _, _ = setup(config_with([seed()]), routes({}), tmp_path / "data")

    (outcome,) = result.outcomes
    assert outcome.status == "failed"
    assert outcome.feed is None
    assert len(outcome.tried) == len(CONFIG.steward.feed_paths)
    assert "HTTP 404" in outcome.reason
    (source,) = result.registry.sources
    assert source.feed_url is None
    assert (source.health.last_ok, source.health.fail_streak) == (None, 1)
    assert "No working feed at setup" in source.reason_accepted
    assert not is_working(source)


def test_a_feed_with_no_recent_items_is_failed(tmp_path: Path) -> None:
    handler = routes({"news.example.com/feed": lambda: feed("feed_stale.xml")})

    outcome, _ = one(handler, tmp_path)

    assert outcome.status == "failed"
    assert "2 items, 0 in the last 7 days" in outcome.reason


def test_recent_window_and_minimum_come_from_config(tmp_path: Path) -> None:
    handler = routes({"news.example.com/feed": lambda: feed("feed_good.xml")})

    wide, _ = one(handler, tmp_path / "a", recent_days=60)
    strict, _ = one(handler, tmp_path / "b", min_recent_items=3)

    assert wide.feed is not None
    assert wide.feed.recent == 3
    assert strict.status == "failed"


def test_a_feed_with_a_dtd_is_rejected_as_unsafe(tmp_path: Path) -> None:
    handler = routes({"news.example.com/feed": lambda: feed("feed_dtd.xml")})

    outcome, _ = one(handler, tmp_path)

    assert outcome.status == "failed"
    assert "unsafe XML rejected" in outcome.reason


def test_candidates_are_capped(tmp_path: Path) -> None:
    outcome, fetching = one(routes({}), tmp_path, max_feed_candidates=2)

    assert outcome.status == "failed"
    assert len(outcome.tried) == 2
    assert len([u for u in fetching.urls if u.endswith(("/feed", "/rss"))]) == 2


def test_api_source_needs_only_a_homepage_that_answers(tmp_path: Path) -> None:
    hn = seed("hn", homepage="https://news.ycombinator.com", kind="api", role="discovery")
    handler = routes({"news.ycombinator.com/": lambda: html("homepage_plain.html")})

    result, fetching, _ = setup(config_with([hn]), handler, tmp_path / "data")

    (source,) = result.registry.sources
    assert (source.feed_url, source.health.fail_streak) == (None, 0)
    assert is_working(source)
    assert "not a feed" in source.reason_accepted
    assert fetching.urls == [
        "https://news.ycombinator.com/robots.txt",
        "https://news.ycombinator.com",
    ]


def test_api_source_with_a_dead_homepage_is_failed(tmp_path: Path) -> None:
    hn = seed("hn", homepage="https://news.ycombinator.com", kind="api", role="discovery")

    result, _, _ = setup(config_with([hn]), routes({}), tmp_path / "data")

    assert result.failed[0].seed.id == "hn"
    assert not is_working(result.registry.sources[0])


def test_an_unexpected_pipeline_error_fails_one_source_only(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> steward.FeedProbe:
        raise SinceWhenError("boom")

    monkeypatch.setattr(steward, "probe_feed", boom)
    handler = routes({"news.example.com/feed": lambda: feed("feed_good.xml")})

    outcome, fetching = one(handler, tmp_path)

    assert outcome.status == "failed"
    assert "SinceWhenError: boom" in outcome.reason
    assert fetching.events("steward.source_error")


# ---- The whole seed list ---------------------------------------------------------------------


def good_site(
    *, dead: frozenset[str] = frozenset(), stale: frozenset[str] = frozenset()
) -> Handler:
    """Every host serves a homepage that links to /feed.xml; `dead` hosts are down and `stale`
    hosts serve a feed with no recent items. Hosts are given without `www.`."""

    def handler(request: httpx.Request) -> httpx.Response:
        host = request.url.host.removeprefix("www.")
        if request.url.path == "/robots.txt":
            return gone()
        if host in dead:
            return httpx.Response(503)
        if request.url.path == "/feed.xml":
            return feed("feed_stale.xml" if host in stale else "feed_good.xml")
        return html("homepage_alternates.html")

    return handler


def seed_hosts(*, role: str | None = None, section: str | None = None) -> frozenset[str]:
    return frozenset(
        s.homepage.split("//")[1].removeprefix("www.").split("/")[0]
        for s in CONFIG.seed_sources.sources
        if (role is None or s.role == role) and (section is None or section in s.sections)
    )


def test_setup_builds_a_valid_registry_from_the_seed_list(tmp_path: Path) -> None:
    result, fetching, store = setup(CONFIG, good_site(), tmp_path / "data")

    assert result.accepted
    assert result.failed == []
    written = store.read()
    assert written == result.registry
    seeds = ENABLED
    assert [s.id for s in written.sources] == [s.id for s in seeds]
    # FR-STW-01: every section has evidence from at least three owner groups.
    assert all(n >= 3 for n in result.evidence_by_section.values())
    assert list(result.evidence_by_section) == list(SECTION_ORDER)
    # FR-SRC-01/03/06: one role each, company blogs and other community sources are discovery,
    # English only.
    for source in written.sources:
        assert source.role in ("discovery", "evidence")
        assert source.language == "en"
        if source.category in ("company_blog", "community", "preprint"):
            assert source.role == "discovery"
        if source.kind == "rss":
            assert (
                source.feed_url
                == f"https://{source.homepage.split('//')[1].split('/')[0]}/feed.xml"
            )
    assert check_registry(written, None, CONFIG.steward) == []
    end = fetching.events("steward.end")[0]["data"]
    assert end["registry_accepted"] is True
    assert (end["added"], end["removed"], end["demoted"], end["rejected_candidates"]) == (
        len(seeds),
        0,
        0,
        0,
    )


def test_owner_groups_marked_confirm_are_logged_not_guessed(tmp_path: Path) -> None:
    result, fetching, _ = setup(CONFIG, good_site(), tmp_path / "data")

    warned = {e["data"]["id"] for e in fetching.events("steward.owner_unconfirmed")}
    pending = {s.id for s in ENABLED if s.confirm_owner}
    assert warned == pending
    assert pending  # the seed list has some
    by_id = {s.id: s for s in result.registry.sources}
    for seed_ in ENABLED:
        assert by_id[seed_.id].owner_group == seed_.owner_group


def test_failed_sources_are_recorded_and_do_not_stop_setup(tmp_path: Path) -> None:
    dead = frozenset({"bbc.com", "techcrunch.com"})
    stale = frozenset({"npr.org"})

    result, fetching, store = setup(CONFIG, good_site(dead=dead, stale=stale), tmp_path / "data")

    assert result.accepted
    failed = ["bbc", "npr", "techcrunch", "bbc-tech", "bbc-science", "npr-tech", "npr-science"]
    assert [o.seed.id for o in result.failed] == failed
    by_id = {s.id: s for s in store.read().sources}
    assert by_id["bbc"].feed_url is None
    assert by_id["bbc"].health.fail_streak == 1
    assert by_id["guardian"].feed_url is not None
    assert [e["data"]["id"] for e in fetching.events("steward.source")].count("bbc") == 1
    assert fetching.events("steward.end")[0]["data"]["failed"] == failed


def test_failed_sources_do_not_count_as_evidence(tmp_path: Path) -> None:
    research = seed_hosts(role="evidence", section="research")

    result, _, store = setup(CONFIG, good_site(dead=research), tmp_path / "data")

    assert not result.accepted
    assert any(
        "section 'research' has evidence from 0 owner group(s)" in p for p in result.problems
    )
    assert not store.exists()


def test_a_registry_that_fails_the_checks_leaves_the_current_one(tmp_path: Path) -> None:
    data = tmp_path / "data"
    first, _, store = setup(CONFIG, good_site(), data)
    before = store.path.read_bytes()
    everything = seed_hosts()

    second, fetching, _ = setup(CONFIG, good_site(dead=everything), data)

    assert first.accepted
    assert not second.accepted
    assert store.path.read_bytes() == before
    assert not store.new_path.exists()
    assert fetching.events("steward.end")[0]["data"]["registry_accepted"] is False


def test_a_store_that_refuses_the_registry_is_a_rejection_not_a_crash(tmp_path: Path) -> None:
    result, _, store = setup(CONFIG, good_site(), tmp_path / "data", min_sources=1000)

    assert not result.accepted
    assert any("write rejected" in p and "at least 1000" in p for p in result.problems)
    assert not store.exists()


def test_setup_replaces_a_valid_registry_and_keeps_the_old_as_lkg(tmp_path: Path) -> None:
    data = tmp_path / "data"
    first, _, store = setup(CONFIG, good_site(), data)

    second, _, _ = setup(CONFIG, good_site(), data)

    assert first.accepted
    assert second.accepted
    assert store.lkg_path.is_file()


def test_an_unreadable_registry_does_not_block_setup(tmp_path: Path) -> None:
    data = tmp_path / "data"
    (data / "registry").mkdir(parents=True)
    (data / "registry" / "sources.json").write_text("{not json", encoding="utf-8")

    result, fetching, store = setup(CONFIG, good_site(), data)

    assert result.accepted
    assert len(store.read().sources) == len(ENABLED)
    assert fetching.events("steward.registry_unreadable")


# ---- First run: the registry does not exist yet ----------------------------------------------


def test_setup_works_on_a_data_folder_without_a_registry(tmp_path: Path) -> None:
    data = tmp_path / "data"
    shutil.copytree(EMPTY_STORES, data)  # a fresh data branch (RUNBOOK §2.1)
    stores = Stores.open(data, CONFIG)

    # A normal build cannot start on it: a missing registry is corrupt, not a first run.
    with pytest.raises(StoreCorrupt, match=r"registry/sources\.json"):
        recover_all(stores)

    result, _, _ = setup(CONFIG, good_site(), data)

    assert result.accepted
    assert recover_all(Stores.open(data, CONFIG)) == []  # now the build can start


def test_setup_works_when_the_data_folder_does_not_exist(tmp_path: Path) -> None:
    result, _, store = setup(CONFIG, good_site(), tmp_path / "not" / "yet")

    assert result.accepted
    assert store.path.is_file()


def test_a_missing_registry_is_still_corrupt_for_a_build(tmp_path: Path) -> None:
    data = tmp_path / "data"
    shutil.copytree(EMPTY_STORES, data)
    setup(CONFIG, good_site(), data)
    (data / "registry" / "sources.json").unlink()

    with pytest.raises(StoreCorrupt, match=r"registry/sources\.json"):
        recover_all(Stores.open(data, CONFIG))


# ---- Registry checks (FR-STW-03) -------------------------------------------------------------


@pytest.fixture(scope="module")
def good_registry(tmp_path_factory: pytest.TempPathFactory) -> Registry:
    result, _, store = setup(CONFIG, good_site(), tmp_path_factory.mktemp("good") / "data")
    assert result.accepted
    return store.read()


def test_same_company_seed_pairs_share_one_place_after_setup(good_registry: Registry) -> None:
    sources = {source.id: source for source in good_registry.sources}
    evidence_owners = {
        source.owner_group for source in sources.values() if source.role == "evidence"
    }
    wire_credits = compile_wire_credits(CONFIG.grouping.wire_credits)
    pairs = {
        (left.id, right.id)
        for left, right in combinations(sorted(ENABLED, key=lambda seed: seed.id), 2)
        if (
            left.owner_group == right.owner_group
            or left.name == right.name
            or right.id in (f"{left.id}-tech", f"{left.id}-science")
        )
    }
    # Include known relationships even if a seed's owner key or display name changes.
    for company in (
        ("arstechnica", "wired"),
        ("nature", "sciam"),
        ("hindustantimes", "hindustantimes-tech", "mint", "mint-tech"),
        ("techcrunch", "engadget"),
        ("tomshardware", "livescience", "space"),
        ("google-blog", "deepmind-blog", "google-research"),
        ("microsoft-blog", "gh-trending", "github-blog", "github-changelog"),
        ("aws-blog", "aws-news"),
    ):
        pairs.update(combinations(sorted(company), 2))

    for left, right in sorted(pairs):
        # Different headlines and URLs ensure only ownership can merge these items.
        items = []
        for sid, headline in (
            (left, "Observatory spots a distant comet"),
            (right, "Astronomers confirm a new object"),
        ):
            entry = FeedEntry(headline, f"https://example.com/{sid}", "", START)
            item = build_item(sources[sid], entry, published_at=START, tracking_params=[])
            assert item is not None
            items.append(item)
        assert places_found(items, wire_credits=wire_credits) == 1, (left, right)
        expected = int(any(item.role == "evidence" for item in items))
        assert (
            independent_count(items, wire_credits=wire_credits, evidence_owners=evidence_owners)
            == expected
        ), (left, right)


def fail(registry: Registry, ids: set[str]) -> Registry:
    """`registry` with the sources `ids` failed (no feed, one failure)."""
    sources = [
        s.model_copy(
            update={
                "feed_url": None,
                "health": s.health.model_copy(update={"fail_streak": 1, "last_ok": None}),
            }
        )
        if s.id in ids
        else s
        for s in registry.sources
    ]
    return registry.model_copy(update={"sources": sources})


def test_a_section_with_fewer_than_three_owner_groups_is_rejected(good_registry: Registry) -> None:
    world = {
        s.id
        for s in good_registry.sources
        if s.role == "evidence" and "world" in s.sections and s.owner_group != "bbc"
    }
    # Leave two owner groups in the world section.
    keep = {"bbc", "npr"} & {s.id for s in good_registry.sources}
    thin = fail(good_registry, world - keep)

    problems = check_registry(thin, None, CONFIG.steward)

    assert any("section 'world' has evidence from 2 owner group(s)" in p for p in problems)


def test_shrinking_the_evidence_by_more_than_the_limit_is_rejected(good_registry: Registry) -> None:
    evidence = [s for s in good_registry.sources if s.role == "evidence"]
    # Single-section sources: losing one cannot touch the other sections.
    spare = [s for s in evidence if len(s.sections) == 1]
    limit = CONFIG.steward.max_evidence_shrink
    allowed = int(len(evidence) * limit)
    assert len(spare) + 3 > allowed  # the fixture list is big enough for this test

    within = fail(good_registry, {s.id for s in evidence[-allowed:]})
    beyond = fail(good_registry, {s.id for s in evidence[-(allowed + 1) :]})

    assert not any("shrank" in p for p in check_registry(within, good_registry, CONFIG.steward))
    assert any("shrank" in p for p in check_registry(beyond, good_registry, CONFIG.steward))
    # No current registry (first run): nothing to shrink from.
    assert not any("shrank" in p for p in check_registry(beyond, None, CONFIG.steward))


def test_the_shrink_limit_is_configurable(good_registry: Registry) -> None:
    evidence = [s for s in good_registry.sources if s.role == "evidence"]
    new = fail(good_registry, {evidence[-1].id})
    strict = StewardConfig.model_validate(
        {**CONFIG.steward.model_dump(), "max_evidence_shrink": 0.001}
    )

    assert any("shrank" in p for p in check_registry(new, good_registry, strict))
    assert not any("shrank" in p for p in check_registry(new, good_registry, CONFIG.steward))


def test_only_working_evidence_counts_towards_a_section(good_registry: Registry) -> None:
    groups = section_owner_groups(good_registry)
    failed_all = fail(good_registry, {s.id for s in good_registry.sources})

    assert all(len(g) >= 3 for g in groups.values())
    assert all(not g for g in section_owner_groups(failed_all).values())


# ---- Command line ----------------------------------------------------------------------------


@pytest.fixture
def mocked_fetcher(monkeypatch: pytest.MonkeyPatch) -> Callable[[Handler], None]:
    def install(handler: Handler) -> None:
        def make(config: Any, *, clock: FrozenClock, log: Logger) -> SafeFetcher:
            return SafeFetcher(
                config,
                clock=clock,
                log=log,
                client=httpx.Client(transport=httpx.MockTransport(handler)),
                sleep=lambda _seconds: None,
            )

        monkeypatch.setattr(steward, "SafeFetcher", make)

    return install


def test_cli_setup_writes_the_registry(
    tmp_path: Path,
    mocked_fetcher: Callable[[Handler], None],
    capsys: pytest.CaptureFixture[str],
) -> None:
    mocked_fetcher(good_site())
    data = tmp_path / "data"

    code = main(["steward", "--mode", "setup", "--data-dir", str(data)])

    assert code == 0
    out = capsys.readouterr()
    assert "registry written" in out.out
    assert "evidence owner groups, world:" in out.out
    assert '"event":"steward.end"' in out.err
    registry = Registry.model_validate_json((data / "registry" / "sources.json").read_text("utf-8"))
    assert len(registry.sources) == len(ENABLED)


def test_cli_setup_exits_1_and_writes_nothing_when_rejected(
    tmp_path: Path,
    mocked_fetcher: Callable[[Handler], None],
    capsys: pytest.CaptureFixture[str],
) -> None:
    mocked_fetcher(good_site(dead=seed_hosts()))
    data = tmp_path / "data"

    code = main(["steward", "--mode", "setup", "--data-dir", str(data)])

    assert code == 1
    out = capsys.readouterr().out
    assert "REJECTED" in out
    assert "failed bbc:" in out
    assert not (data / "registry" / "sources.json").exists()


def test_cli_weekly_mode_is_not_available_yet(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["steward", "--mode", "weekly"]) == 2
    assert "T-M5-04" in capsys.readouterr().err


def test_cli_needs_a_mode() -> None:
    with pytest.raises(SystemExit) as caught:
        main(["steward"])
    assert caught.value.code == 2


def test_cli_reports_a_bad_config(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from pipeline.errors import ConfigError

    def broken() -> Config:
        raise ConfigError("config/steward.yaml: broken")

    monkeypatch.setattr(steward, "load_config", broken)

    assert main(["steward", "--mode", "setup"]) == 2
    assert "config/steward.yaml: broken" in capsys.readouterr().err


def test_a_malformed_redirect_marks_the_source_failed_and_setup_continues(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url).startswith("https://news.example.com"):
            return httpx.Response(302, headers={"location": "https://[x"})
        return httpx.Response(404)

    outcome, _ = one(handler, tmp_path)
    assert outcome.status == "failed"


def test_an_unexpected_exception_marks_the_source_failed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise ValueError("Invalid IPv6 URL")

    monkeypatch.setattr(steward, "_discover", boom)
    outcome, _ = one(lambda _r: httpx.Response(404), tmp_path)
    assert outcome.status == "failed"
    assert "ValueError" in outcome.problems[0]
