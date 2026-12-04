"""`python -m pipeline record` and the recorded fixtures (T-M1-05, NFR-10, TRD §15.2-15.3).

No network: `httpx.MockTransport` stands in for the sites. A second group of tests scans every
file under `fixtures/` for secret-like content (AGENTS.md §3.7).
"""

import io
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from pipeline.__main__ import main
from pipeline.clock import FrozenClock
from pipeline.config import SeedSource, load_config
from pipeline.fetch import SafeFetcher
from pipeline.log import SECRET_NAMES, Logger
from pipeline.record import (
    MANIFEST_NAME,
    RecordReport,
    find_secret_like,
    record_sources,
    sanitise_feed,
    sanitise_html,
)

REPO = Path(__file__).resolve().parent.parent
FIXTURES = REPO / "fixtures"
NOW = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)
CONFIG = load_config()
SOURCES = {s.id: s for s in CONFIG.seed_sources.sources}

FEED = """<?xml version="1.0" encoding="ISO-8859-1"?>
<rss version="2.0"><channel><title>T</title>
{items}
</channel></rss>"""
ITEM = (
    "<item><title>Story {n}</title><link>https://news.example/a{n}?utm_source=x&amp;token=abcdef123456"
    "</link><pubDate>Thu, 03 Dec 2026 10:00:00 GMT</pubDate><description>d</description></item>"
)
PAGE = (
    "<html><head><title>Story</title><script>var key='AIza" + "x" * 35 + "'</script>"
    '<meta name="csrf-token" content="abc"><style>p{}</style></head>'
    '<body onload="x()"><p>Real text.</p><form><input name=a></form>'
    '<a href="https://a.example/x?api_key=SECRETVALUE99">l</a></body></html>'
)


def make_fetcher(handler: Callable[[httpx.Request], httpx.Response]) -> SafeFetcher:
    clock = FrozenClock(NOW)

    def sleep(seconds: float) -> None:
        clock.advance(timedelta(seconds=seconds))

    return SafeFetcher(
        CONFIG.fetch,
        clock=clock,
        log=Logger(clock, stream=io.StringIO()),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        sleep=sleep,
    )


def site(request: httpx.Request) -> httpx.Response:
    url = str(request.url)
    if url == "https://news.example/robots.txt":
        return httpx.Response(200, text="User-agent: *\nDisallow: /a2")
    if url == "https://news.example/":
        return httpx.Response(
            200,
            text='<html><head><link rel="alternate" type="application/rss+xml" '
            'href="/feed/comments"><link rel="alternate" type="application/rss+xml" '
            'href="/main.rss"></head></html>',
        )
    if url == "https://news.example/main.rss":
        items = "".join(ITEM.format(n=n) for n in range(1, 6))
        return httpx.Response(200, content=FEED.format(items=items).encode("latin-1"))
    if url == "https://news.example/a1":
        return httpx.Response(200, text=PAGE)
    return httpx.Response(404)


def source(source_id: str = "guardian", **update: object) -> SeedSource:
    return SOURCES[source_id].model_copy(update={"homepage": "https://news.example/", **update})


def record(tmp_path: Path, sources: list[SeedSource], **kwargs: object) -> RecordReport:
    with make_fetcher(site) as fetcher:
        return record_sources(
            fetcher,
            sources,
            tmp_path,
            now=NOW,
            log=Logger(FrozenClock(NOW), stream=io.StringIO()),
            tracking_params=CONFIG.fetch.tracking_params,
            **kwargs,  # type: ignore[arg-type]
        )


def test_record_writes_feed_article_and_manifest(tmp_path: Path) -> None:
    report = record(tmp_path, [source()], max_items=3, articles_per_feed=1)
    assert report.recorded == ["guardian"]
    feed = (tmp_path / "feeds" / "guardian.xml").read_text(encoding="utf-8")
    assert feed.count("<item>") == 3  # trimmed to max_items
    assert 'encoding="utf-8"' in feed.lower()
    assert "abcdef123456" not in feed  # query token blanked
    articles = list((tmp_path / "articles").glob("guardian-*.html"))
    assert len(articles) == 1  # a1 is allowed; robots forbids /a2 only
    html = articles[0].read_text(encoding="utf-8")
    assert "Real text." in html
    for gone in ("<script", "<style", "csrf", "onload", "<form", "SECRETVALUE99", "AIza"):
        assert gone not in html
    manifest = json.loads((tmp_path / MANIFEST_NAME).read_text(encoding="utf-8"))
    entry = manifest["sources"]["guardian"]
    assert entry["feed_url"] == "https://news.example/main.rss"  # not the comments feed
    assert entry["articles"][0]["url"] == "https://news.example/a1"
    assert entry["recorded_at"] == NOW.isoformat()
    assert manifest["skipped"] == {}


def test_article_disallowed_by_robots_is_skipped_for_next_entry(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/robots.txt":
            return httpx.Response(200, text="User-agent: *\nDisallow: /a1")
        return site(request)

    with make_fetcher(handler) as fetcher:
        report = record_sources(
            fetcher,
            [source()],
            tmp_path,
            now=NOW,
            log=Logger(FrozenClock(NOW), stream=io.StringIO()),
            tracking_params=CONFIG.fetch.tracking_params,
            articles_per_feed=1,
            feed_urls={"guardian": "https://news.example/main.rss"},
        )
    assert report.recorded == ["guardian"]
    assert not (tmp_path / "articles").exists()  # a1 disallowed, a2..a5 404


def test_failing_source_is_skipped_with_reason_and_others_continue(tmp_path: Path) -> None:
    report = record(tmp_path, [source("bbc", homepage="https://down.example/"), source()])
    assert report.recorded == ["guardian"]
    assert "no readable feed" in report.skipped["bbc"]
    manifest = json.loads((tmp_path / MANIFEST_NAME).read_text(encoding="utf-8"))
    assert set(manifest["skipped"]) == {"bbc"}


def test_rerun_merges_manifest_and_clears_fixed_skip(tmp_path: Path) -> None:
    record(tmp_path, [source("bbc", homepage="https://down.example/")])
    record(tmp_path, [source()], articles_per_feed=0)
    record(tmp_path, [source("bbc")], articles_per_feed=0)
    manifest = json.loads((tmp_path / MANIFEST_NAME).read_text(encoding="utf-8"))
    assert set(manifest["sources"]) == {"bbc", "guardian"}
    assert manifest["skipped"] == {}


def test_explicit_feed_url_and_unsupported_kind(tmp_path: Path) -> None:
    report = record(
        tmp_path,
        [source("gh-trending"), source("npr")],
        feed_urls={"npr": "https://news.example/main.rss"},
        articles_per_feed=0,
    )
    assert report.recorded == ["npr"]
    assert "not recorded yet" in report.skipped["gh-trending"]


def test_hacker_news_listing_is_trimmed(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=list(range(100)))

    with make_fetcher(handler) as fetcher:
        record_sources(
            fetcher,
            [SOURCES["hn"]],
            tmp_path,
            now=NOW,
            log=Logger(FrozenClock(NOW), stream=io.StringIO()),
            tracking_params=[],
            max_items=5,
        )
    assert json.loads((tmp_path / "feeds" / "hn.json").read_text()) == [0, 1, 2, 3, 4]


def test_secret_like_feed_is_refused(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        feed = FEED.format(
            items="<item><title>GEMINI_API_KEY</title><link>https://x.example/</link></item>"
        )
        return httpx.Response(200, text=feed)

    with make_fetcher(handler) as fetcher:
        report = record_sources(
            fetcher,
            [SOURCES["npr"]],
            tmp_path,
            now=NOW,
            log=Logger(FrozenClock(NOW), stream=io.StringIO()),
            tracking_params=[],
            feed_urls={"npr": "https://x.example/f.xml"},
        )
    assert "looks like it holds" in report.skipped["npr"]
    assert not (tmp_path / "feeds").exists()


def test_html_is_cut_at_a_tag_edge() -> None:
    html = sanitise_html(("<p>" + "word " * 500 + "</p>").encode(), max_bytes=100)
    assert len(html.encode()) < 200
    assert html.rstrip().endswith("</body></html>")


def test_feed_with_latin1_bytes_is_decoded() -> None:
    raw = '<?xml version="1.0" encoding="latin-1"?><rss><item><title>caf\xe9</title></item></rss>'
    assert "café" in sanitise_feed(raw.encode("latin-1"), max_items=5)


def test_main_runs_record_with_the_cli(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fake_make_client(_config: object) -> httpx.Client:
        return httpx.Client(transport=httpx.MockTransport(site))

    monkeypatch.setattr(SafeFetcher, "_make_client", staticmethod(fake_make_client))
    monkeypatch.setattr("time.sleep", lambda _s: None)
    code = main(
        ["record", "--sources", "npr,nonesuch", "--out", str(tmp_path)],
    )
    assert code == 2  # unknown id: nothing fetched
    assert "unknown source ids: nonesuch" in capsys.readouterr().err
    code = main(
        ["record", "--sources", "npr", "--out", str(tmp_path), "--articles", "0",
         "--feed-url", "npr=https://news.example/main.rss"],
    )  # fmt: skip
    assert code == 0
    assert (tmp_path / "feeds" / "npr.xml").exists()
    code = main(["record", "--sources", "bbc", "--out", str(tmp_path / "x")])
    assert code == 1  # every source failed (404 everywhere)


def test_main_without_command_prints_help(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "record" in capsys.readouterr().out


# ---- The fixtures themselves -----------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        "Authorization: Bearer abcdefghijklmnop12345",
        "Set-Cookie: sid=1",
        "x " + SECRET_NAMES[0] + "=1",
        "https://a.example/?access_token=abcdef1234",
        "https://a.example/?api_key=abcdef1234",
        "ghp_" + "a" * 30,
        "https://user:pass@a.example/",
        "-----BEGIN PRIVATE KEY-----",
    ],
)
def test_secret_scanner_flags(text: str) -> None:
    assert find_secret_like(text)


@pytest.mark.parametrize(
    "text", ["https://a.example/?id=7&token=redacted", "plain text about a cookie jar", "ok"]
)
def test_secret_scanner_passes_clean_text(text: str) -> None:
    assert find_secret_like(text) == []


def test_no_secrets_anywhere_in_fixtures() -> None:
    checked = 0
    for path in sorted(FIXTURES.rglob("*")):
        if not path.is_file():
            continue
        checked += 1
        found = find_secret_like(path.read_text(encoding="utf-8", errors="replace"))
        assert found == [], f"{path.relative_to(REPO)} looks like it holds: {found}"
    assert checked > 0


def test_recorded_manifest_matches_the_files() -> None:
    manifest = json.loads((FIXTURES / MANIFEST_NAME).read_text(encoding="utf-8"))
    assert manifest["sources"], "no recorded sources"
    for source_id, entry in manifest["sources"].items():
        assert source_id in SOURCES
        assert (FIXTURES / entry["feed_file"]).is_file()
        for article in entry["articles"]:
            assert (FIXTURES / article["file"]).is_file()
            assert article["url"].startswith("https://")
