"""A1 Collector on fixtures (T-M1-07, FR-SRC-02, docs/blocks/a1-collector.md).

No network: every fetch goes through `httpx.MockTransport` and `fixtures/collector/`. The clock
is frozen at 06:30 IST on 2026-12-04, so with no earlier edition the window is
2026-12-03T01:00Z .. 2026-12-04T01:00Z.
"""

import hashlib
import io
import json
import threading
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import partial
from pathlib import Path
from typing import Any

import httpx
import pytest
from ai_stubs import NullRouter

from pipeline.agents import a1_collector
from pipeline.agents.a1_collector import (
    CollectResult,
    SourceReport,
    build_item,
    clip,
    collect,
    collection_window,
    previous_build_start,
    run,
    strip_html,
)
from pipeline.clock import FrozenClock
from pipeline.config import Config, load_config
from pipeline.context import RunContext
from pipeline.errors import SourceFetchError
from pipeline.fetch import FeedEntry, SafeFetcher
from pipeline.log import Logger
from pipeline.schemas import Item, Registry, RunLog
from pipeline.schemas.stores import RunStep, StepAi
from pipeline.stores import Stores

pytestmark = pytest.mark.usefixtures("public_dns")

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures" / "collector"
NOW = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)  # 06:30 IST, the daily build starts
KEY = "2026-12-04-daily"
CONFIG = load_config()
REGISTRY = Registry.model_validate_json((FIXTURES / "registry.json").read_text(encoding="utf-8"))
SOURCES = {s.id: s for s in REGISTRY.sources}

type Handler = Callable[[httpx.Request], httpx.Response]

WIRE = "https://wire.example.com/rss.xml"
SPECIALIST = "https://specialist.example.org/atom.xml"
REDDIT = "https://www.reddit.com/r/example/.rss"
HN = "https://hacker-news.firebaseio.com/v0"
ARXIV = "https://export.arxiv.org/api/query?search_query=cat%3Acs.AI&sortBy=submittedDate"
TRENDING = "https://github.com/trending"


# ---- Fixtures and doubles ---------------------------------------------------------------------


def fixture(name: str, content_type: str = "application/xml") -> httpx.Response:
    return httpx.Response(
        200, content=(FIXTURES / name).read_bytes(), headers={"content-type": content_type}
    )


def default_routes() -> dict[str, Callable[[], httpx.Response]]:
    """What the fixture world serves; a URL not listed (and not a prefix) is a 404."""
    routes: dict[str, Callable[[], httpx.Response]] = {
        WIRE: lambda: fixture("wire.xml"),
        SPECIALIST: lambda: fixture("atom.xml"),
        "https://down.example.net/rss": lambda: httpx.Response(500),
        "https://poisoned.example.net/rss": lambda: fixture("hostile_dtd.xml"),
        REDDIT: lambda: fixture("reddit.xml"),
        f"{HN}/topstories.json": lambda: fixture("hn/topstories.json", "application/json"),
        f"{HN}/showstories.json": lambda: fixture("hn/showstories.json", "application/json"),
        TRENDING: lambda: fixture("trending.html", "text/html"),
    }
    for number in (101, 102, 103, 104):
        name = f"hn/item-{number}.json"
        routes[f"{HN}/item/{number}.json"] = partial(fixture, name, "application/json")
    return routes


class World:
    """A fetcher and a run context over a handler, with a record of what was requested."""

    def __init__(
        self,
        tmp_path: Path,
        handler: Handler | None = None,
        *,
        config: Config = CONFIG,
        at: datetime = NOW,
        budget: timedelta | None = None,
        key: str = KEY,
    ) -> None:
        self.clock = FrozenClock(at)
        self.log_stream = io.StringIO()
        self.requests: list[str] = []
        self._lock = threading.Lock()
        routes = default_routes()
        inner = handler

        def serve(request: httpx.Request) -> httpx.Response:
            url = str(request.url)
            with self._lock:
                self.requests.append(url)
            if inner is not None:
                return inner(request)
            if url in routes:
                return routes[url]()
            if url.startswith(ARXIV):
                return fixture("arxiv.xml")
            if url.endswith("/robots.txt"):
                return httpx.Response(404)
            return httpx.Response(404)

        self.stores = Stores.open(tmp_path, config)
        ctx = RunContext.create(
            key,
            config=config,
            stores=self.stores,
            ai=NullRouter(),
            clock=self.clock,
            environ={},
            log_stream=self.log_stream,
            log_level="debug",
        )
        self.ctx = ctx.for_step("a1_collector", budget) if budget is not None else ctx
        self.fetcher = SafeFetcher(
            config.fetch,
            clock=self.clock,
            log=Logger(self.clock, edition=key, stream=self.log_stream, min_level="debug"),
            client=httpx.Client(transport=httpx.MockTransport(serve)),
            sleep=lambda _seconds: None,
        )

    def collect(self, registry: Registry = REGISTRY) -> CollectResult:
        return collect(self.ctx, registry, fetcher=self.fetcher)

    def events(self) -> list[dict[str, Any]]:
        return [json.loads(line) for line in self.log_stream.getvalue().splitlines()]

    def source_lines(self) -> dict[str, dict[str, Any]]:
        """The `collect.source` log data, by source ID."""
        return {
            str(e["data"]["id"]): e["data"] for e in self.events() if e["event"] == "collect.source"
        }


def only(*ids: str) -> Registry:
    return Registry(schema_version=1, sources=[SOURCES[i] for i in ids])


def item_id(url: str) -> str:
    return hashlib.sha256(url.encode()).hexdigest()[:12]


def by_source(result: CollectResult) -> dict[str, list[Item]]:
    grouped: dict[str, list[Item]] = {}
    for item in result.items:
        grouped.setdefault(item.source_id, []).append(item)
    return grouped


def report(result: CollectResult, source_id: str) -> SourceReport:
    return next(r for r in result.sources if r.source_id == source_id)


def rss_feed(*entries: str) -> bytes:
    body = "".join(entries)
    head = '<?xml version="1.0"?><rss version="2.0"><channel><title>t</title>'
    return f"{head}{body}</channel></rss>".encode()


def rss_item(
    title: str, link: str, date: str = "Thu, 03 Dec 2026 13:10:00 GMT", **extra: str
) -> str:
    fields = "".join(f"<{tag}>{value}</{tag}>" for tag, value in extra.items())
    return (
        f"<item><title>{title}</title><link>{link}</link><pubDate>{date}</pubDate>{fields}</item>"
    )


def wire_only(tmp_path: Path, feed: bytes, **kwargs: object) -> tuple[World, CollectResult]:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == WIRE:
            return httpx.Response(200, content=feed)
        return httpx.Response(404)

    world = World(tmp_path, handler, **kwargs)  # type: ignore[arg-type]
    return world, world.collect(only("wire"))


# ---- The happy path ---------------------------------------------------------------------------


def test_every_working_source_is_read_into_items(tmp_path: Path) -> None:
    result = World(tmp_path).collect()
    grouped = by_source(result)
    assert sorted(grouped) == [
        "arxiv-ai",
        "gh-trending",
        "hn",
        "r-example",
        "specialist",
        "wire",
    ]
    assert {r.source_id: r.status for r in result.sources} == {
        "wire": "ok",
        "specialist": "ok",
        "down": "unreachable",
        "nofeed": "skipped",
        "tired": "skipped",
        "poisoned": "unsafe_feed",
        "r-example": "ok",
        "hn": "ok",
        "arxiv-ai": "ok",
        "gh-trending": "ok",
    }
    assert result.window_start == datetime(2026, 12, 3, 1, 0, tzinfo=UTC)
    assert result.window_end == NOW
    # The output follows the registry's order, then each source's own order.
    assert [i.source_id for i in result.items] == [i.source_id for i in result.items]
    assert list(dict.fromkeys(i.source_id for i in result.items)) == [
        "wire",
        "specialist",
        "r-example",
        "hn",
        "arxiv-ai",
        "gh-trending",
    ]


def test_wire_items_have_normalised_urls_stable_ids_and_the_sources_fields(tmp_path: Path) -> None:
    items = by_source(World(tmp_path).collect())["wire"]
    atlas = items[0]
    assert atlas.url == "https://wire.example.com/tech/atlas-2?id=7"  # utm and fragment gone
    assert atlas.id == item_id(atlas.url)
    assert atlas.headline == "Acme releases Atlas 2 language model"
    # Tags and the script are gone, entities decoded, whitespace collapsed.
    assert atlas.excerpt == "Acme on Wednesday released Atlas 2. It has 400&B parameters."
    assert atlas.published_at == datetime(2026, 12, 3, 13, 10, tzinfo=UTC)
    assert (atlas.source_id, atlas.role, atlas.owner_group) == ("wire", "evidence", "wire-co")
    assert atlas.section_hints == ["world", "tech"]
    assert atlas.kept is True
    assert atlas.drop_reason is None
    assert atlas.republished_of is None
    assert atlas.labels == ["Technology", "AI"]
    for item in items:  # every item is a valid Item, https, with a 12-hex ID
        assert Item.model_validate(item.model_dump()) == item
        assert item.url.startswith("https://")
        assert item.id == item_id(item.url)


def test_the_item_id_is_the_first_12_hex_of_the_sha256_of_the_normalised_url() -> None:
    assert (
        a1_collector._item_id("https://example.com/a")
        == (hashlib.sha256(b"https://example.com/a").hexdigest()[:12])
    )


def test_atom_entries_use_updated_when_there_is_no_published_date(tmp_path: Path) -> None:
    first, second = by_source(World(tmp_path).collect())["specialist"]
    assert first.headline == "Chipmaker ships new accelerator"
    assert first.excerpt == "The part is faster."
    assert first.published_at == datetime(2026, 12, 3, 18, 0, tzinfo=UTC)
    assert second.published_at == datetime(2026, 12, 3, 16, 0, tzinfo=UTC)  # +05:30 to UTC
    assert (first.role, first.section_hints) == ("evidence", ["tech", "research"])


def test_feed_labels_are_kept_for_the_gatekeeper(tmp_path: Path) -> None:
    items = {i.url.rsplit("/", 1)[-1]: i for i in by_source(World(tmp_path).collect())["wire"]}
    assert items["model-race"].labels == ["Opinion"]
    assert items["edge-start"].labels == []
    specialist = by_source(World(tmp_path).collect())["specialist"]
    assert specialist[0].labels == ["hardware", "analysis"]  # term and label are the same word


# ---- Skipped and failing sources --------------------------------------------------------------


def test_a_dead_source_is_skipped_counted_and_reported(tmp_path: Path) -> None:
    world = World(tmp_path)
    result = world.collect()
    down = report(result, "down")
    assert down.status == "unreachable"
    assert down.items == 0
    assert down.error_type == "HttpStatusError"
    assert down.error is not None
    assert "500" in down.error
    assert "down" not in by_source(result)
    assert result.sources_unreachable == 2  # down and poisoned
    assert result.sources_ok == 6
    # The rest of the run is unaffected.
    assert len(by_source(result)["wire"]) == 6
    assert world.source_lines()["down"]["status"] == "unreachable"


def test_a_source_with_no_feed_url_is_skipped_without_a_request(tmp_path: Path) -> None:
    world = World(tmp_path)
    result = world.collect()
    nofeed = report(result, "nofeed")
    assert nofeed.status == "skipped"
    assert nofeed.error is not None
    assert "feed_url" in nofeed.error
    assert not any("nofeed" in url for url in world.requests)
    assert result.sources_skipped == 2  # nofeed and tired
    assert result.sources_unreachable == 2  # skipped sources are not counted as unreachable


def test_a_source_that_failed_too_many_editions_in_a_row_is_not_read(tmp_path: Path) -> None:
    world = World(tmp_path)
    result = world.collect()
    assert report(result, "tired").status == "skipped"
    assert not any("tired.example.net" in url for url in world.requests)
    # A lower streak is still read: hn has fail_streak 2.
    assert report(result, "hn").status == "ok"


def test_a_source_below_the_streak_limit_is_read_again(tmp_path: Path) -> None:
    tired = SOURCES["tired"].model_copy(
        update={"health": SOURCES["tired"].health.model_copy(update={"fail_streak": 5})}
    )
    world = World(tmp_path)
    result = world.collect(Registry(schema_version=1, sources=[tired]))
    assert report(result, "tired").status == "unreachable"  # read, and the fixture 404s
    assert any("tired.example.net" in url for url in world.requests)


def test_unsafe_xml_is_rejected_and_logged_as_unsafe_feed(tmp_path: Path) -> None:
    world = World(tmp_path)
    result = world.collect(only("poisoned", "wire"))
    poisoned = report(result, "poisoned")
    assert poisoned.status == "unsafe_feed"
    assert poisoned.error_type == "UnsafeXmlError"
    assert poisoned.items == 0
    lines = world.source_lines()
    assert lines["poisoned"]["status"] == "unsafe_feed"
    assert report(result, "wire").status == "ok"


def test_a_feed_that_is_not_xml_is_unreachable(tmp_path: Path) -> None:
    world, result = wire_only(tmp_path, b"<html>not a feed")
    assert report(result, "wire").status == "unsafe_feed"  # not well-formed counts as rejected
    assert world.requests == [WIRE]


def test_a_source_that_raises_a_fetch_error_does_not_stop_the_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = SafeFetcher.fetch_feed

    def flaky(self: SafeFetcher, url: str) -> object:
        if url == WIRE:
            raise SourceFetchError("boom")
        return real(self, url)

    monkeypatch.setattr(SafeFetcher, "fetch_feed", flaky)
    result = World(tmp_path).collect(only("wire", "specialist"))
    assert [r.status for r in result.sources] == ["unreachable", "ok"]
    assert len(result.items) == 2


def test_failures_become_run_log_errors_the_steward_can_read(tmp_path: Path) -> None:
    result = World(tmp_path).collect()
    errors = result.run_errors(NOW)
    assert [(e.type, e.msg.split(":")[0]) for e in errors] == [
        ("HttpStatusError", "source down"),
        ("UnsafeXmlError", "source poisoned"),
    ]
    assert all(e.block == "a1_collector" and e.at == NOW for e in errors)
    # They fit a RunLog as it is defined.
    step = RunStep(
        block="a1_collector",
        started_at=NOW,
        ended_at=NOW,
        counts=result.counts(),
        drops=result.drops(),
        ai=StepAi(calls=0, tokens=0, by_provider={}),
    )
    RunLog(
        schema_version=1,
        edition=KEY,
        started_at=NOW,
        staged_at=None,
        steps=[step],
        quality_level=None,
        errors=errors,
    )


def test_counts_and_drops_summarise_the_run(tmp_path: Path) -> None:
    result = World(tmp_path).collect()
    counts = result.counts()
    assert counts["sources_ok"] == 6
    assert counts["sources_unreachable"] == 2
    assert counts["sources_skipped"] == 2
    assert counts["items"] == len(result.items)
    assert counts["undated"] == 2 + 2  # wire: no date, malformed date; trending: no dates
    drops = result.drops()
    assert drops["outside_window"] >= 4
    assert drops["duplicate_url"] == 1
    assert drops["no_link_or_title"] == 3


# ---- The window -------------------------------------------------------------------------------


def test_items_outside_the_window_are_ignored_and_its_edges_are_inclusive(tmp_path: Path) -> None:
    result = World(tmp_path).collect(only("wire"))
    slugs = {i.url.rsplit("/", 1)[-1] for i in result.items}
    assert {"edge-start", "edge-end"} <= slugs  # exactly at the start and at "now"
    assert slugs.isdisjoint({"older", "future", "edge-before", "edge-after"})
    assert report(result, "wire").dropped["outside_window"] == 4


def test_an_item_with_no_usable_date_is_dated_at_fetch_time_and_counted(tmp_path: Path) -> None:
    world = World(tmp_path)
    result = world.collect(only("wire"))
    undated = {i.url.rsplit("/", 1)[-1]: i for i in result.items}
    assert undated["undated"].published_at == NOW
    assert undated["bad-date"].published_at == NOW
    assert report(result, "wire").undated == 2
    assert world.source_lines()["wire"]["undated"] == 2


def test_first_run_window_is_the_last_24_hours(tmp_path: Path) -> None:
    ctx = World(tmp_path).ctx
    assert previous_build_start(ctx) is None
    assert collection_window(ctx) == (NOW - timedelta(hours=24), NOW)


def make_log(key: str, started_at: datetime, staged_at: datetime | None = None) -> RunLog:
    return RunLog(
        schema_version=1,
        edition=key,
        started_at=started_at,
        staged_at=staged_at,
        steps=[],
        quality_level=None,
        errors=[],
    )


def test_window_starts_two_hours_before_the_previous_editions_build_start(
    tmp_path: Path,
) -> None:
    world = World(tmp_path)
    started = datetime(2026, 12, 3, 1, 0, tzinfo=UTC)  # 06:30 IST
    world.stores.logs.write(make_log("2026-12-03-daily", started, started + timedelta(hours=1)))
    assert previous_build_start(world.ctx) == started
    assert collection_window(world.ctx) == (started - timedelta(hours=2), NOW)
    result = world.collect(only("wire"))
    assert result.window_start == datetime(2026, 12, 2, 23, 0, tzinfo=UTC)
    slugs = {i.url.rsplit("/", 1)[-1] for i in result.items}
    assert {"edge-start", "edge-before"} <= slugs
    assert "older" not in slugs
    assert {"atlas-2?id=7", "model-race", "edge-end"} <= slugs


def test_the_overlap_comes_from_config(tmp_path: Path) -> None:
    config = CONFIG.model_copy(
        update={
            "fetch": CONFIG.fetch.model_copy(
                update={"window": CONFIG.fetch.window.model_copy(update={"overlap_hours": 0.5})}
            )
        }
    )
    world = World(tmp_path, config=config)
    started = datetime(2026, 12, 3, 1, 0, tzinfo=UTC)
    world.stores.logs.write(make_log("2026-12-03-daily", started, started))
    assert collection_window(world.ctx)[0] == started - timedelta(minutes=30)


def test_monday_window_keeps_the_overlap_from_sundays_weekly(tmp_path: Path) -> None:
    monday = datetime(2026, 12, 7, 1, 0, tzinfo=UTC)
    sunday = monday - timedelta(days=1)
    saturday = monday - timedelta(days=2)
    world = World(tmp_path, at=monday, key="2026-12-07-daily")
    world.stores.logs.write(make_log("2026-12-06-weekly", sunday, sunday + timedelta(hours=1)))
    world.stores.logs.write(make_log("2026-12-05-daily", saturday, saturday))
    world.stores.logs.write(make_log("2026-12-07-daily", monday, monday))

    assert previous_build_start(world.ctx) == sunday
    assert collection_window(world.ctx) == (sunday - timedelta(hours=2), monday)


def test_a_build_soon_after_another_still_covers_a_full_day(tmp_path: Path) -> None:
    monday = datetime(2026, 12, 7, 1, 0, tzinfo=UTC)
    late = monday - timedelta(hours=6)  # Sunday's paper was published after midnight IST
    world = World(tmp_path, at=monday, key="2026-12-07-daily")
    world.stores.logs.write(make_log("2026-12-06-weekly", late, late))
    assert collection_window(world.ctx) == (monday - timedelta(hours=24), monday)


def test_an_edition_that_was_never_staged_does_not_move_the_window(tmp_path: Path) -> None:
    world = World(tmp_path)
    staged = datetime(2026, 12, 1, 1, 0, tzinfo=UTC)
    world.stores.logs.write(make_log("2026-12-01-daily", staged, staged))
    world.stores.logs.write(make_log("2026-12-02-daily", datetime(2026, 12, 2, 1, 0, tzinfo=UTC)))
    world.stores.logs.write(make_log("2026-12-03-daily", datetime(2026, 12, 3, 1, 0, tzinfo=UTC)))
    assert previous_build_start(world.ctx) == staged  # the two later ones failed to stage


def test_an_unreadable_log_is_passed_over(tmp_path: Path) -> None:
    world = World(tmp_path)
    earlier = datetime(2026, 12, 2, 1, 0, tzinfo=UTC)
    world.stores.logs.write(make_log("2026-12-02-daily", earlier, earlier))
    (tmp_path / "logs" / "2026-12-03-daily.json").write_text("{not json", encoding="utf-8")
    assert previous_build_start(world.ctx) == earlier
    assert any(e["event"] == "collect.window_log_unreadable" for e in world.events())


def test_the_window_never_reaches_back_past_the_retention(tmp_path: Path) -> None:
    world = World(tmp_path)
    very_old = NOW - timedelta(days=6, hours=23)  # 7 days minus an hour, less the 2 h overlap
    world.stores.logs.write(make_log("2026-11-27-daily", very_old, very_old))
    start, _ = collection_window(world.ctx)
    assert start == NOW - timedelta(days=7)


def test_a_context_without_stores_gets_the_first_run_window(tmp_path: Path) -> None:
    ctx = replace(World(tmp_path).ctx, stores=object())
    assert previous_build_start(ctx) is None


# ---- Dedupe -----------------------------------------------------------------------------------


def test_a_url_repeated_within_a_source_is_kept_once(tmp_path: Path) -> None:
    result = World(tmp_path).collect(only("wire"))
    atlas = [i for i in result.items if i.url.endswith("/atlas-2?id=7")]
    assert [i.headline for i in atlas] == ["Acme releases Atlas 2 language model"]  # the first
    assert report(result, "wire").dropped["duplicate_url"] == 1


def test_the_same_url_from_different_sources_is_kept_for_each(tmp_path: Path) -> None:
    result = World(tmp_path).collect()
    atlas = [i for i in result.items if i.url == "https://wire.example.com/tech/atlas-2?id=7"]
    assert sorted(i.source_id for i in atlas) == ["hn", "r-example", "wire"]
    assert len({i.id for i in atlas}) == 1  # one URL, one ID: A2 removes the duplicates


# ---- Caps and HTML ----------------------------------------------------------------------------


def test_headline_and_excerpt_are_capped_and_html_stripped(tmp_path: Path) -> None:
    title = "<b>" + "word " * 200 + "</b>"
    body = "&lt;p&gt;" + "sentence one. " * 300 + "&lt;/p&gt;"
    feed = rss_feed(rss_item(title, "https://wire.example.com/long", description=body))
    _, result = wire_only(tmp_path, feed)
    (item,) = result.items
    assert len(item.headline) == 300
    assert item.headline.endswith("…")
    assert "<" not in item.headline
    assert len(item.excerpt) == 1000
    assert item.excerpt.endswith("…")
    assert "<" not in item.excerpt
    assert "  " not in item.excerpt


def test_text_at_the_limit_is_not_cut(tmp_path: Path) -> None:
    feed = rss_feed(rss_item("x" * 300, "https://wire.example.com/exact", description="y" * 1000))
    _, result = wire_only(tmp_path, feed)
    (item,) = result.items
    assert (len(item.headline), len(item.excerpt)) == (300, 1000)
    assert "…" not in item.headline + item.excerpt


def test_labels_are_capped_in_number_length_and_repetition(tmp_path: Path) -> None:
    tags = "".join(f"<category>label {n}</category>" for n in range(15))
    tags += "<category>LABEL 0</category>" + f"<category>{'z' * 150}</category>"
    feed = rss_feed(
        rss_item("T", "https://wire.example.com/labels").replace("</item>", f"{tags}</item>")
    )
    _, result = wire_only(tmp_path, feed)
    (item,) = result.items
    assert len(item.labels) == 10
    assert item.labels[0] == "label 0"  # "LABEL 0" is the same label
    assert len({label.casefold() for label in item.labels}) == 10


def test_a_feed_over_the_item_cap_is_cut_to_it(tmp_path: Path) -> None:
    limit = CONFIG.fetch.max_feed_items
    entries = [rss_item(f"Story {n}", f"https://wire.example.com/s/{n}") for n in range(limit + 20)]
    _, result = wire_only(tmp_path, rss_feed(*entries))
    assert len(result.items) == limit


@pytest.mark.parametrize(
    ("html", "text"),
    [
        ("plain", "plain"),
        ("<p>one</p><p>two</p>", "one two"),
        ("a<br>b<br/>c", "a b c"),
        ("<b>bold</b> and <i>it</i>alic", "bold and italic"),
        ("fish &amp; chips &lt;3 &#233;", "fish & chips <3 é"),
        ("  lots \n\t of   space  ", "lots of space"),
        ("<script>alert(1)</script>safe<style>p{}</style>", "safe"),
        ("ctrl\x00\x07chars\u200b", "ctrlchars"),  # control and format characters go
        ("<a href='x'>link</a>", "link"),
        ("", ""),
    ],
)
def test_strip_html(html: str, text: str) -> None:
    assert strip_html(html) == text


def test_clip() -> None:
    assert clip("abc", 3) == "abc"
    assert clip("abcd", 3) == "ab…"
    assert clip("ab cd", 4) == "ab…"  # trailing space does not survive the cut
    assert clip("", 5) == ""


def test_build_item_returns_none_without_a_link_or_a_title() -> None:
    source = SOURCES["wire"]
    when = NOW

    def build(entry: FeedEntry) -> Item | None:
        return build_item(
            source, entry, published_at=when, tracking_params=CONFIG.fetch.tracking_params
        )

    assert build(FeedEntry("T", None, "", None)) is None
    assert build(FeedEntry("  ", "https://a.example.com/x", "", None)) is None
    assert build(FeedEntry("<p></p>", "https://a.example.com/x", "", None)) is None
    assert build(FeedEntry("T", "ftp://a.example.com/x", "", None)) is None
    item = build(FeedEntry("T", "http://A.example.com/x?utm_x=1", "", None))
    assert item is not None
    assert item.url == "https://a.example.com/x"


# ---- Discovery stays discovery ----------------------------------------------------------------


def test_discovery_items_stay_marked_as_discovery(tmp_path: Path) -> None:
    result = World(tmp_path).collect()
    discovery = {s.id for s in REGISTRY.sources if s.role == "discovery"}
    for item in result.items:
        expected = "discovery" if item.source_id in discovery else "evidence"
        assert item.role == expected, item.source_id
    assert {i.source_id for i in result.items if i.role == "discovery"} == discovery
    assert all(i.kept for i in result.items)


def test_a_discovery_item_that_links_to_an_evidence_outlet_is_still_discovery(
    tmp_path: Path,
) -> None:
    result = World(tmp_path).collect(only("hn", "r-example"))
    for item in result.items:
        if item.url == "https://wire.example.com/tech/atlas-2?id=7":
            assert item.role == "discovery"
            assert item.owner_group in {"y-combinator", "reddit"}  # not the wire's owner group
            assert item.source_id in {"hn", "r-example"}


# ---- Per kind: Reddit, Hacker News, arXiv, GitHub trending -------------------------------------


def test_a_subreddit_post_that_links_elsewhere_uses_the_linked_url(tmp_path: Path) -> None:
    link_post, text_post = by_source(World(tmp_path).collect(only("r-example")))["r-example"]
    assert link_post.url == "https://wire.example.com/tech/atlas-2?id=7"
    assert link_post.headline == "Acme releases Atlas 2"
    assert link_post.labels == ["news", "r/news"]
    assert text_post.url == "https://www.reddit.com/r/example/comments/bbb/what_do_you_use/"
    assert text_post.excerpt == "Looking for suggestions. [link]"


def test_hacker_news_reads_top_and_show_stories(tmp_path: Path) -> None:
    world = World(tmp_path)
    result = world.collect(only("hn"))
    story, ask = result.items
    assert story.headline == "Acme releases Atlas 2"
    assert story.url == "https://wire.example.com/tech/atlas-2?id=7"
    assert story.published_at == datetime(2026, 12, 3, 13, 0, tzinfo=UTC)
    assert story.excerpt == ""  # score and comments are ignored
    assert ask.url == "https://news.ycombinator.com/item?id=102"  # a text post: the HN page
    assert ask.excerpt == "Tell us & share."
    assert (story.role, ask.role, story.section_hints) == (
        "discovery",
        "discovery",
        ["tools_agents", "tech", "research"],
    )
    requested = [u.rsplit("/", 1)[-1] for u in world.requests]
    # 103 is in both lists but fetched once; 105 does not exist and is just skipped.
    assert requested.count("103.json") == 1
    assert "105.json" in requested
    assert report(result, "hn").status == "ok"
    assert report(result, "hn").dropped == {}  # dead, job and missing stories are not entries


def test_hacker_news_respects_the_per_list_limit(tmp_path: Path) -> None:
    fetch = CONFIG.fetch.model_copy(
        update={"collect": CONFIG.fetch.collect.model_copy(update={"hn_items_per_list": 1})}
    )
    world = World(tmp_path, config=CONFIG.model_copy(update={"fetch": fetch}))
    result = world.collect(only("hn"))
    assert [i.headline for i in result.items] == ["Acme releases Atlas 2"]
    assert not any(u.endswith("/item/102.json") for u in world.requests)
    assert any(u.endswith("/item/103.json") for u in world.requests)  # top of "show"


@pytest.mark.parametrize(
    ("top", "message"),
    [
        (b'{"not": "a list"}', "not a list"),
        (b"<html>", "not valid JSON"),
    ],
)
def test_hacker_news_with_a_bad_story_list_is_unreachable(
    tmp_path: Path, top: bytes, message: str
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=top)

    result = World(tmp_path, handler).collect(only("hn"))
    hn = report(result, "hn")
    assert hn.status == "unreachable"
    assert hn.error is not None
    assert message in hn.error


def test_hacker_news_where_no_story_can_be_read_is_unreachable(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("stories.json"):
            return httpx.Response(200, content=b"[1, 2, true]")
        return httpx.Response(500)

    result = World(tmp_path, handler).collect(only("hn"))
    hn = report(result, "hn")
    assert hn.status == "unreachable"
    assert hn.error is not None
    assert "none of 2" in hn.error


def test_hacker_news_skips_a_story_it_cannot_make_sense_of(tmp_path: Path) -> None:
    stories = {
        "1": {"id": 1, "type": "story", "title": "Good", "time": 1796302800, "url": "ftp://x/y"},
        "2": {"id": 2, "type": "story", "title": 5, "time": 1796302800},
        "3": {"id": 3, "type": "story", "title": "Bad time", "time": -1},
        "4": ["not", "a", "story"],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        name = request.url.path.rsplit("/", 1)[-1]
        if name == "topstories.json":
            return httpx.Response(200, content=b"[1, 2, 3, 4]")
        if name == "showstories.json":
            return httpx.Response(200, content=b"[]")
        return httpx.Response(200, content=json.dumps(stories[name.split(".")[0]]).encode())

    result = World(tmp_path, handler).collect(only("hn"))
    good, undated = result.items
    assert good.url == "https://news.ycombinator.com/item?id=1"  # the bad link falls back
    assert good.published_at == datetime(2026, 12, 3, 13, 0, tzinfo=UTC)
    assert undated.headline == "Bad time"
    assert undated.published_at == NOW
    assert report(result, "hn").undated == 1


def test_arxiv_reads_the_category_from_the_listing_url(tmp_path: Path) -> None:
    world = World(tmp_path)
    result = world.collect(only("arxiv-ai"))
    (paper,) = result.items
    assert paper.headline == "Scaling Laws for Tiny Models"
    assert paper.url == "https://arxiv.org/abs/2612.00001v1"  # the abstract page, over https
    assert paper.excerpt == "We study how loss falls with parameters in small models."
    assert paper.published_at == datetime(2026, 12, 3, 17, 0, tzinfo=UTC)
    assert (paper.role, paper.owner_group, paper.section_hints) == (
        "discovery",
        "arxiv",
        ["research"],
    )
    assert report(result, "arxiv-ai").dropped == {"outside_window": 1}
    (query,) = [u for u in world.requests if "export.arxiv.org" in u]
    assert "search_query=cat%3Acs.AI" in query
    assert "max_results=100" in query


def test_arxiv_without_a_category_in_its_homepage_is_unreachable(tmp_path: Path) -> None:
    odd = SOURCES["arxiv-ai"].model_copy(update={"homepage": "https://arxiv.org/"})
    result = World(tmp_path).collect(Registry(schema_version=1, sources=[odd]))
    assert report(result, "arxiv-ai").status == "unreachable"


def test_an_api_or_page_source_with_no_reader_is_unreachable(tmp_path: Path) -> None:
    odd_api = SOURCES["hn"].model_copy(
        update={"id": "odd-api", "homepage": "https://odd.example.com"}
    )
    odd_page = SOURCES["gh-trending"].model_copy(
        update={"id": "odd-page", "homepage": "https://odd.example.com/news"}
    )
    result = World(tmp_path).collect(Registry(schema_version=1, sources=[odd_api, odd_page]))
    assert [r.status for r in result.sources] == ["unreachable", "unreachable"]
    assert "no reader" in (report(result, "odd-api").error or "")


def test_github_trending_reads_repositories_from_the_page(tmp_path: Path) -> None:
    world = World(tmp_path)
    result = world.collect(only("gh-trending"))
    first, second = result.items
    assert first.headline == "acme/atlas-runtime: Fast inference runtime for Atlas models"
    assert first.url == "https://github.com/acme/atlas-runtime"
    assert first.excerpt == "Fast inference runtime for Atlas models"
    assert second.headline == "someone/tool.rs"  # no description: just the name
    assert second.url == "https://github.com/someone/tool.rs"
    assert {first.published_at, second.published_at} == {NOW}  # the page has no dates
    assert report(result, "gh-trending").undated == 2
    assert (first.role, first.owner_group) == ("discovery", "microsoft")
    assert "https://github.com/robots.txt" in world.requests  # a page: robots.txt is checked


def test_github_trending_respects_robots_txt(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, content=b"User-agent: *\nDisallow: /trending\n")
        return fixture("trending.html", "text/html")

    world = World(tmp_path, handler)
    result = world.collect(only("gh-trending"))
    assert report(result, "gh-trending").status == "unreachable"
    assert report(result, "gh-trending").error_type == "RobotsDisallowedError"
    assert world.requests == ["https://github.com/robots.txt"]


def test_github_trending_limits_repositories_and_rejects_an_empty_page(tmp_path: Path) -> None:
    fetch = CONFIG.fetch.model_copy(
        update={"collect": CONFIG.fetch.collect.model_copy(update={"trending_max_repos": 1})}
    )
    world = World(tmp_path, config=CONFIG.model_copy(update={"fetch": fetch}))
    assert len(world.collect(only("gh-trending")).items) == 1

    def empty(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html><body>Rate limited</body></html>")

    result = World(tmp_path / "empty", empty).collect(only("gh-trending"))
    assert report(result, "gh-trending").status == "unreachable"
    assert "no repositories" in (report(result, "gh-trending").error or "")


# ---- Time budget and parallelism --------------------------------------------------------------


def test_no_source_starts_once_the_step_budget_is_used_up(tmp_path: Path) -> None:
    config = CONFIG.model_copy(
        update={"fetch": CONFIG.fetch.model_copy(update={"max_parallel_sources": 1})}
    )
    clock_box: list[FrozenClock] = []

    def handler(request: httpx.Request) -> httpx.Response:
        clock_box[0].advance(timedelta(seconds=40))  # every request takes 40 s
        return fixture("wire.xml") if str(request.url) == WIRE else fixture("atom.xml")

    world = World(tmp_path, handler, config=config, budget=timedelta(seconds=60))
    clock_box.append(world.clock)
    result = world.collect(only("wire", "specialist", "r-example"))
    assert [r.status for r in result.sources] == [
        "ok",
        "ok",
        "budget",
    ]  # started at 0 s, 40 s, 80 s
    over = report(result, "r-example")
    assert over.error_type == "DeadlineReached"
    assert world.requests == [WIRE, SPECIALIST]  # nothing was fetched for the third
    assert result.sources_unreachable == 1
    assert [e.type for e in result.run_errors(NOW)] == ["DeadlineReached"]
    assert len(result.items) == 6 + 2  # what was read is kept


def test_hacker_news_stops_between_stories_when_the_budget_ends(tmp_path: Path) -> None:
    clock_box: list[FrozenClock] = []

    def handler(request: httpx.Request) -> httpx.Response:
        clock_box[0].advance(timedelta(seconds=20))
        name = request.url.path.rsplit("/", 1)[-1]
        if name == "topstories.json":
            return httpx.Response(200, content=b"[101, 102]")
        if name == "showstories.json":
            return httpx.Response(200, content=b"[]")
        return fixture(f"hn/item-{name}", "application/json")

    world = World(tmp_path, handler, budget=timedelta(seconds=50))
    clock_box.append(world.clock)
    result = world.collect(only("hn"))
    assert report(result, "hn").status == "budget"
    assert result.items == []
    assert sum("/item/" in u for u in world.requests) == 1  # one story, then the time was up


def test_a_step_context_is_made_when_the_orchestrator_passes_the_run_context(
    tmp_path: Path,
) -> None:
    world = World(tmp_path)
    assert world.ctx.block is None
    world.collect(only("wire"))
    assert {e["block"] for e in world.events() if e["event"].startswith("collect.")} == {
        "a1_collector"
    }


def test_sources_are_read_in_parallel_up_to_the_configured_number(tmp_path: Path) -> None:
    config = CONFIG.model_copy(
        update={"fetch": CONFIG.fetch.model_copy(update={"max_parallel_sources": 3})}
    )
    both = threading.Barrier(2, timeout=5)

    def handler(request: httpx.Request) -> httpx.Response:
        both.wait()  # two sources must be in flight together for this to pass
        return fixture("wire.xml") if str(request.url) == WIRE else fixture("atom.xml")

    result = World(tmp_path, handler, config=config).collect(only("wire", "specialist"))
    assert [r.status for r in result.sources] == ["ok", "ok"]


# ---- The agent and its log --------------------------------------------------------------------


def test_run_is_the_agent_entry_point(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    world = World(tmp_path)
    monkeypatch.setattr(SafeFetcher, "from_context", classmethod(lambda cls, ctx: world.fetcher))
    items = run(world.ctx, REGISTRY)
    assert items == world.collect().items
    assert all(isinstance(i, Item) for i in items)


def test_the_documented_log_lines_are_written(tmp_path: Path) -> None:
    world = World(tmp_path)
    result = world.collect()
    events = world.events()
    lines = world.source_lines()
    assert set(lines) == {s.id for s in REGISTRY.sources}
    for source_id, data in lines.items():
        assert {"id", "status"} <= set(data), source_id
    assert lines["wire"]["items"] == 6
    assert lines["nofeed"]["status"] == "skipped"
    (end,) = [e for e in events if e["event"] == "collect.end"]
    assert end["data"] == {
        "sources_ok": 6,
        "sources_unreachable": 2,
        "sources_skipped": 2,
        "items": len(result.items),
    }
    assert any(e["event"] == "collect.start" for e in events)
    # Nothing logged carries an article body.
    assert "alert(1)" not in world.log_stream.getvalue()


# ---- Hostile feeds: malformed URLs and unexpected errors must not stop the run -----------------


FULLWIDTH_SLASH = chr(0xFF0F)  # NFKC-normalises to "/", which urlsplit refuses in a host


def test_a_redirect_to_a_malformed_url_makes_the_source_unreachable_not_the_run_fail(
    tmp_path: Path,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if str(request.url) == WIRE:
            return httpx.Response(302, headers=[(b"location", b"https://[x")])
        return fixture("atom.xml") if str(request.url) == SPECIALIST else httpx.Response(404)

    result = World(tmp_path, handler).collect(only("wire", "specialist"))
    assert report(result, "wire").status == "unreachable"
    assert report(result, "specialist").status == "ok"
    assert len(result.run_errors(NOW)) == 1


def test_an_unexpected_exception_in_one_source_is_recorded_and_the_rest_continue(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = SafeFetcher.fetch_feed

    def broken(self: SafeFetcher, url: str) -> object:
        if url == WIRE:
            raise ValueError("Invalid IPv6 URL")
        return real(self, url)

    monkeypatch.setattr(SafeFetcher, "fetch_feed", broken)
    result = World(tmp_path).collect(only("wire", "specialist"))
    assert [r.status for r in result.sources] == ["unreachable", "ok"]
    assert report(result, "wire").error_type == "ValueError"
    assert len(result.run_errors(NOW)) == 1


def test_a_feed_link_with_a_malformed_href_is_skipped() -> None:
    assert a1_collector._linked_url('<a href="http://[">[link]</a>') is None
    bad = f'<a href="https://exam{FULLWIDTH_SLASH}ple.com/">[link]</a>'
    assert a1_collector._linked_url(bad) is None
    good = '<a href="http://[">[link]</a> <a href="https://wire.example.com/x">[link]</a>'
    assert a1_collector._linked_url(good) == "https://wire.example.com/x"


def test_format_characters_are_stripped_from_feed_text() -> None:
    assert strip_html("pay‮txt.exe​ now⁦") == "paytxt.exe now"


def test_the_summary_is_capped_before_it_is_parsed(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[int] = []
    real = a1_collector._TextOnly.feed

    def spy(self: a1_collector._TextOnly, data: str) -> None:
        seen.append(len(data))
        real(self, data)

    monkeypatch.setattr(a1_collector._TextOnly, "feed", spy)
    strip_html("<b>x</b>" * 100_000)
    assert seen == [20_000]


def test_deeply_nested_json_is_a_source_fetch_error() -> None:
    with pytest.raises(SourceFetchError):
        a1_collector._json(b"[" * 200_000, "list")
