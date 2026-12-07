"""`python -m pipeline record` and the recorded fixtures (T-M1-05, NFR-10, TRD §15.2-15.3).

No network: `httpx.MockTransport` stands in for the sites. A second group of tests scans every
file under `fixtures/` for secret-like content (AGENTS.md §3.7).
"""

import html
import io
import json
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from pipeline.__main__ import main
from pipeline.clock import FrozenClock
from pipeline.config import RecordLimits, SeedSource, load_config
from pipeline.fetch import SafeFetcher, parse_feed
from pipeline.log import SECRET_NAMES, Logger
from pipeline.record import (
    MANIFEST_NAME,
    RecordReport,
    excerpt_recorded_file,
    find_secret_like,
    record_sources,
    sanitise_feed,
    sanitise_html,
)

REPO = Path(__file__).resolve().parent.parent
pytestmark = pytest.mark.usefixtures("public_dns")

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
    report = record(tmp_path, [source()], limits=RecordLimits(max_items=3), articles_per_feed=1)
    assert report.recorded == ["guardian"]
    feed = (tmp_path / "feeds" / "guardian.xml").read_text(encoding="utf-8")
    assert feed.count("<item>") == 3  # trimmed to max_items
    assert 'encoding="utf-8"' in feed.lower()
    assert "abcdef123456" not in feed  # query token blanked
    articles = list((tmp_path / "articles").glob("guardian-*.html"))
    assert len(articles) == 1  # a1 is allowed; robots forbids /a2 only
    html = articles[0].read_text(encoding="utf-8")
    assert "Real text." not in html  # shorter than 40 characters: not body text
    assert "<title>Story</title>" in html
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
            limits=RecordLimits(max_items=5),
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


# ---- Excerpts only (copyright) ---------------------------------------------------------------

LIMITS = RecordLimits()
BODY = "The quick brown fox jumps over the lazy dog. " * 40


def feed_of(*items: str, head: str = "") -> bytes:
    body = "".join(items)
    return (
        f'<?xml version="1.0"?><rss version="2.0"><channel><title>T</title>{head}{body}'
        "</channel></rss>"
    ).encode()


def test_feed_with_latin1_bytes_is_decoded() -> None:
    raw = '<?xml version="1.0" encoding="latin-1"?><rss><item><title>caf\xe9</title></item></rss>'
    assert "café" in sanitise_feed(raw.encode("latin-1"), limits=LIMITS)


def test_rss_entries_are_excerpted() -> None:
    item = (
        "<item><title>A &amp; B</title><link>https://n.example/a</link><guid>g1</guid>"
        "<pubDate>Thu, 03 Dec 2026 10:00:00 GMT</pubDate><dc:creator>Ann</dc:creator>"
        "<category>ai</category>"
        f"<description><![CDATA[<p>Lead &amp; <b>bold</b> {BODY}</p>]]></description>"
        f"<content:encoded><![CDATA[<p>{BODY}</p>]]></content:encoded>"
        '<media:thumbnail url="https://n.example/t.jpg"/>'
        f"<media:group><media:description>{BODY}</media:description></media:group></item>"
    )
    head = (
        '<channel xmlns:content="http://purl.org/rss/1.0/modules/content/" '
        'xmlns:media="http://search.yahoo.com/mrss/" xmlns:dc="http://purl.org/dc/elements/1.1/">'
    )
    raw = (
        feed_of(*[item] * 8)
        .replace(b"<channel>", head.encode())
        .replace(b"</channel>", b"</channel>")
    )
    out = sanitise_feed(raw, limits=LIMITS)
    assert out.count("<item>") == LIMITS.max_items
    assert "content:encoded" not in out
    assert "media:group" not in out
    assert len(out) < LIMITS.max_items * 900  # one description each, no bodies
    assert "<media:thumbnail" in out  # a self-closing media tag has no text body
    for kept in ("<title>A &amp; B</title>", "<guid>g1</guid>", "<dc:creator>Ann</dc:creator>"):
        assert kept in out
    description = re.search(r"<description>(.*?)</description>", out)
    assert description is not None
    assert len(html.unescape(description.group(1))) <= LIMITS.summary_chars
    assert description.group(1).startswith("Lead &amp; bold The quick")
    assert description.group(1).endswith("…")
    assert "<" not in description.group(1)
    assert parse_feed(out.encode(), max_items=99, tracking_params=[]).entries


def test_atom_content_is_removed_and_summary_trimmed() -> None:
    entry = (
        "<entry><id>i1</id><title>T</title><link href='https://n.example/a'/>"
        f"<updated>2026-12-03T10:00:00Z</updated><summary type='html'>&lt;p&gt;{BODY}&lt;/p&gt;"
        f"</summary><content type='html'>&lt;p&gt;{BODY}&lt;/p&gt;</content>"
        "<content src='https://n.example/x'/><author><name>Ann</name></author></entry>"
    )
    raw = f'<feed xmlns="http://www.w3.org/2005/Atom">{entry * 7}</feed>'.encode()
    out = sanitise_feed(raw, limits=LIMITS)
    assert out.count("<entry>") == LIMITS.max_items
    assert "<content" not in out
    assert "<name>Ann</name>" in out
    parsed = parse_feed(out.encode(), max_items=99, tracking_params=[])
    assert len(parsed.entries) == LIMITS.max_items
    assert all(len(e.summary) <= LIMITS.summary_chars for e in parsed.entries)


def test_rdf_feed_keeps_items_and_parses() -> None:
    item = (
        '<item rdf:about="https://n.example/{n}"><title>T{n}</title><link>https://n.example/{n}'
        f"</link><description>{BODY}</description></item>"
    )
    items = "".join(item.format(n=n) for n in range(9))
    raw = (
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
        'xmlns="http://purl.org/rss/1.0/"><channel rdf:about="https://n.example/">'
        f"<title>N</title></channel>{items}</rdf:RDF>"
    ).encode()
    out = sanitise_feed(raw, limits=LIMITS)
    assert out.count("<item ") == LIMITS.max_items
    assert len(parse_feed(out.encode(), max_items=99, tracking_params=[]).entries) == 5


def test_feed_excerpt_blanks_secrets_and_survives_odd_markup() -> None:
    raw = feed_of(
        "<item><title>x</title><link>https://n.example/a?token=abcdef123456</link>"
        "<description><![CDATA[a < b > c &amp;lt; <script>x</script>]]></description></item>",
        "<item><title>unterminated",
        head="<!-- c --><?pi x?>",
    )
    out = sanitise_feed(raw, limits=LIMITS)
    assert "abcdef123456" not in out
    assert sanitise_feed(out.encode(), limits=LIMITS) == out


def test_feed_scanner_is_linear() -> None:
    hostile = "<item><a " * 20000 + "<description>" * 20000 + '<x a="' * 20000
    start = time.perf_counter()
    sanitise_feed(feed_of(hostile), limits=LIMITS)
    assert time.perf_counter() - start < 5


def test_html_is_reduced_to_a_minimal_document() -> None:
    page = (
        "<html><head><title>The &amp; Title</title><script>var a = 1;</script></head><body>"
        "<nav><p>Navigation paragraph that is long enough to count as text.</p></nav>"
        '<h1 class="x">Headline</h1><h1>Second</h1><p>Too short.</p>'
        f"<p>{BODY}</p><p>Another paragraph that is long enough to be a real paragraph, but "
        "the budget is gone.</p><footer><p>Footer paragraph long enough to count as text, too."
        "</p></footer></body></html>"
    )
    out = sanitise_html(page.encode(), limits=LIMITS)
    assert out.startswith('<!doctype html><html><head><meta charset="utf-8"><title>The &amp; Title')
    assert "<h1>Headline</h1>" in out
    assert "Second" not in out
    paragraphs = re.findall(r"<p>(.*?)</p>", out)
    assert len(paragraphs) == 1  # the 400 characters are spent on the first
    assert 300 <= len(paragraphs[0]) <= 400
    assert paragraphs[0].endswith("…")
    for gone in ("Navigation", "Too short", "Footer", "script", "class"):
        assert gone not in out
    assert len(out.encode()) < 2048


def test_html_takes_two_short_paragraphs_and_stays_text_only() -> None:
    page = (
        "<title>T</title><p>First paragraph, long enough to be body text for the page.</p>"
        "<p>Second <b>paragraph</b> &lt;script&gt; is also long enough to be kept as text.</p>"
        "<p>Third paragraph that is long enough but is one too many for the excerpt.</p>"
    )
    out = sanitise_html(page.encode(), limits=LIMITS)
    assert len(re.findall(r"<p>", out)) == 2
    assert "&lt;script&gt;" in out
    assert "<script" not in out
    assert "Third" not in out
    assert "<h1>" not in out


def test_html_scanner_is_linear() -> None:
    start = time.perf_counter()
    sanitise_html(("<p>" * 30000 + "<a " * 30000 + "<!--" * 30000).encode(), limits=LIMITS)
    assert time.perf_counter() - start < 5


@pytest.mark.parametrize(
    ("kind", "content"),
    [
        ("feed", feed_of(f"<item><title>t</title><description>{BODY}</description></item>")),
        ("html", f"<title>t</title><h1>h</h1><p>{BODY}</p><p>{BODY}</p>".encode()),
    ],
)
def test_excerpt_recorded_file_is_idempotent(kind: str, content: bytes) -> None:
    once = excerpt_recorded_file(kind, content)  # type: ignore[arg-type]
    assert excerpt_recorded_file(kind, once.encode()) == once  # type: ignore[arg-type]
    assert excerpt_recorded_file(kind, content) == once  # type: ignore[arg-type]


def test_defaults_match_config_and_are_conservative() -> None:
    assert CONFIG.fetch.record == RecordLimits()
    assert (LIMITS.max_items, LIMITS.summary_chars) == (5, 280)
    assert (LIMITS.article_paragraphs, LIMITS.article_chars) == (2, 400)
    with pytest.raises(ValueError, match="RecordLimits"):
        RecordLimits(max_items=11)
    with pytest.raises(ValueError, match="RecordLimits"):
        RecordLimits(summary_chars=301)
    with pytest.raises(ValueError, match="RecordLimits"):
        RecordLimits(article_chars=401)
    with pytest.raises(ValueError, match="RecordLimits"):
        RecordLimits(article_paragraphs=3)


# ---- Regression guard: the published fixtures hold excerpts only -------------------------------

MAX_HTML_BYTES = 2048
MAX_PARAGRAPH_CHARS = 400
MAX_DESCRIPTION_CHARS = 300


def recorded_feed_files() -> list[Path]:
    manifest = json.loads((FIXTURES / MANIFEST_NAME).read_text(encoding="utf-8"))
    names = {entry["feed_file"] for entry in manifest["sources"].values()}
    return [FIXTURES / name for name in sorted(names) if name.endswith(".xml")]


@pytest.mark.parametrize(
    "path", sorted((FIXTURES / "articles").glob("*.html")), ids=lambda p: p.name
)
def test_recorded_articles_are_excerpts(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert len(text.encode()) <= MAX_HTML_BYTES
    paragraphs = re.findall(r"<p>(.*?)</p>", text)
    assert len(paragraphs) <= 2
    assert sum(len(p) for p in paragraphs) <= MAX_PARAGRAPH_CHARS
    assert excerpt_recorded_file("html", text.encode()) == text  # nothing more would be kept


@pytest.mark.parametrize("path", recorded_feed_files(), ids=lambda p: p.name)
def test_recorded_feeds_are_excerpts(path: Path) -> None:
    text = path.read_text(encoding="utf-8")
    assert len(re.findall(r"<(?:item|entry)[\s>]", text)) <= LIMITS.max_items
    assert "content:encoded" not in text
    assert not re.search(r"<(?:\w+:)?content[\s>/]", text.replace("<media:content", ""))
    for body in re.findall(r"<(?:description|summary)\b[^>]*>([^<]*)<", text):
        assert len(body) <= MAX_DESCRIPTION_CHARS
    assert excerpt_recorded_file("feed", text.encode()) == text
    assert parse_feed(text.encode(), max_items=99, tracking_params=[]).entries


def test_guard_covers_the_recorded_fixtures() -> None:
    assert len(recorded_feed_files()) >= 20
    assert len(list((FIXTURES / "articles").glob("*.html"))) >= 20
