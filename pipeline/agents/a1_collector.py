"""A1 Collector: reads every working registry source into Items (docs/blocks/a1-collector.md).

`run(ctx, registry)` is the agent (TRD §5.2). `collect(ctx, registry)` does the same work and
also returns what happened to each source, for the Orchestrator's Run Log entry.

Rules only, no AI. For each source A1:

1. **Skips** sources it can't read: an `rss` source with no `feed_url` (it failed at setup), and
   a source whose fail streak has reached `fetch.yaml` `collect.max_fail_streak`.
2. **Fetches** by kind through `SafeFetcher` (HTTPS only, size and time caps, per-domain rate
   limit): an RSS/Atom feed, Hacker News (top stories and Show HN, via the official API), an
   arXiv category (the Atom API) or the GitHub trending page. Up to `max_parallel_sources`
   sources are read at once and none is started after the step's time budget (`budget.yaml`
   `steps_min.a1_collector`) is used up.
3. **Builds Items**: normalised URL, ID from that URL, HTML stripped, text capped, the source's
   `role`, `owner_group` and `section_hints` copied unchanged (a discovery source's items stay
   discovery: they never confirm a fact), the entry's own category labels kept for A2.
4. **Applies the window**: from the previous staged edition's build start minus the overlap (the
   last 24 hours on a first run) up to now. Items outside it are ignored. An item with no usable
   date is dated at fetch time and counted as `undated`.

An unreachable source is skipped, counted and reported (`SourceReport`); it never stops the run.
Within one source a repeated URL is kept once. The same URL from two *different* sources is kept
for both (A2 removes duplicates, a1-collector.md); their Item IDs are therefore equal.
"""

import hashlib
import json
import re
import unicodedata
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from html.parser import HTMLParser
from typing import Literal
from urllib.parse import quote, urlsplit

import pydantic

from pipeline.clock import parse_edition_key
from pipeline.config import FetchConfig
from pipeline.context import RunContext
from pipeline.errors import DeadlineReached, SourceFetchError, StoreCorrupt
from pipeline.fetch import FeedEntry, SafeFetcher, UnsafeXmlError, normalise_url
from pipeline.schemas import Item, Registry, Source
from pipeline.schemas.stores import RunError
from pipeline.stores import Stores

__all__ = [
    "CollectResult",
    "SourceReport",
    "SourceStatus",
    "build_item",
    "clip",
    "collect",
    "collection_window",
    "previous_build_start",
    "run",
    "strip_html",
]

SourceStatus = Literal["ok", "unreachable", "unsafe_feed", "budget", "skipped"]

HEADLINE_MAX = 300
EXCERPT_MAX = 1000
LABEL_MAX = 100
LABELS_MAX = 10
_BLOCK_TAGS = frozenset(
    {"p", "br", "div", "li", "ul", "ol", "tr", "td", "h1", "h2", "h3", "h4", "h5", "h6", "pre"}
)
_NO_TEXT_TAGS = frozenset({"script", "style"})
_ERROR_MAX = 300
_HN_API = "https://hacker-news.firebaseio.com/v0"
_HN_LINK = "https://news.ycombinator.com/item?id={}"
_ARXIV_API = "https://export.arxiv.org/api/query"
_ARXIV_CATEGORY = re.compile(r"/list/([A-Za-z][A-Za-z.-]*)/")
_GITHUB = "https://github.com"
_REDDIT_HOSTS = ("reddit.com", "redd.it")


# ---- Text -----------------------------------------------------------------------------------


class _TextOnly(HTMLParser):
    """Collects the text of an HTML fragment; tags and `<script>`/`<style>` content are dropped."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _NO_TEXT_TAGS:
            self._hidden += 1
        elif tag in _BLOCK_TAGS:
            self.parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _NO_TEXT_TAGS:
            self._hidden = max(0, self._hidden - 1)
        elif tag in _BLOCK_TAGS:
            self.parts.append(" ")

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(data)


# Raw feed text parsed at most this far: the result is clipped to a few hundred characters anyway.
_STRIP_INPUT_MAX = 20_000


def _is_control(char: str) -> bool:
    # Cf: bidi overrides and zero-width characters, which can disguise text.
    return unicodedata.category(char) in ("Cc", "Cs", "Cf") and not char.isspace()


def strip_html(text: str) -> str:
    """Plain text from `text`: tags removed, entities decoded, control characters dropped and
    whitespace collapsed to single spaces (a1-collector.md "Item construction")."""
    parser = _TextOnly()
    parser.feed(text[:_STRIP_INPUT_MAX])
    parser.close()
    plain = "".join(c for c in "".join(parser.parts) if not _is_control(c))
    return " ".join(plain.split())


def clip(text: str, limit: int) -> str:
    """`text` cut to at most `limit` characters, ending in an ellipsis when something was cut."""
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


class _Links(HTMLParser):
    """The anchors of an HTML fragment as (href, text)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self._href: str | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self._href = dict(attrs).get("href") or ""
            self._text = []

    def handle_data(self, data: str) -> None:
        if self._href is not None:
            self._text.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._href is not None:
            self.links.append((self._href, "".join(self._text).strip()))
            self._href = None


def _linked_url(summary_html: str) -> str | None:
    """The `[link]` target of a Reddit post that links elsewhere; None for a text post."""
    parser = _Links()
    parser.feed(summary_html)
    parser.close()
    for href, text in parser.links:
        try:
            host = (urlsplit(href).hostname or "").lower()
        except ValueError:  # `http://[`, a fullwidth slash in the host: not a usable link
            continue
        if text == "[link]" and host and not host.endswith(_REDDIT_HOSTS):
            return href
    return None


# ---- Items ----------------------------------------------------------------------------------


def _item_id(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:12]


def _clean_labels(labels: tuple[str, ...]) -> list[str]:
    seen: dict[str, str] = {}  # casefolded label -> label as first written
    for label in labels:
        text = clip(strip_html(label), LABEL_MAX)
        if text:
            seen.setdefault(text.casefold(), text)
    return list(seen.values())[:LABELS_MAX]


def build_item(
    source: Source, entry: FeedEntry, *, published_at: datetime, tracking_params: list[str]
) -> Item | None:
    """One Item from one entry of `source`, or None if the entry has no usable link or title.

    `role`, `owner_group` and `section_hints` come from the source, so a discovery source's
    items are discovery items.
    """
    if entry.link is None:
        return None
    headline = clip(strip_html(entry.title), HEADLINE_MAX)
    if not headline:
        return None
    try:
        url = normalise_url(entry.link, tracking_params)
        return Item(
            id=_item_id(url),
            source_id=source.id,
            role=source.role,
            url=url,
            headline=headline,
            excerpt=clip(strip_html(entry.summary), EXCERPT_MAX),
            published_at=published_at,
            owner_group=source.owner_group,
            republished_of=None,
            kept=True,
            drop_reason=None,
            section_hints=list(source.sections),
            labels=_clean_labels(entry.labels),
        )
    except (ValueError, pydantic.ValidationError):  # a link or value no Item can hold
        return None


# ---- The window -----------------------------------------------------------------------------


def _previous_keys(key: str, count: int) -> list[str]:
    """The `count` edition keys before `key`, newest first (two editions a day)."""
    day, kind = parse_edition_key(key)
    keys: list[str] = []
    for _ in range(count):
        if kind == "evening":
            kind = "morning"
        else:
            kind = "evening"
            day -= timedelta(days=1)
        keys.append(f"{day.isoformat()}-{kind}")
    return keys


def previous_build_start(ctx: RunContext) -> datetime | None:
    """When the most recent earlier edition that was staged started building, from its Run Log.

    An edition that was never staged did not reach readers, so the window reaches back past it.
    None when there is no such log (a first run, or the logs are all older than the retention).
    """
    stores = ctx.stores
    if not isinstance(stores, Stores):
        return None
    for key in _previous_keys(ctx.edition_key, ctx.config.schedule.retention_days * 2):
        try:
            if not stores.logs.exists(key):
                continue
            run_log = stores.logs.read(key)
        except StoreCorrupt:
            ctx.log.warn("collect.window_log_unreadable", key=key)
            continue
        if run_log.staged_at is not None:
            return run_log.started_at
    return None


def collection_window(ctx: RunContext) -> tuple[datetime, datetime]:
    """`(start, end)` of the items A1 keeps: previous build start minus the overlap, up to now.

    With no previous edition the window is the last `first_run_hours`. It never reaches back
    further than the retention period.
    """
    now = ctx.now()
    window = ctx.config.fetch.window
    previous = previous_build_start(ctx)
    if previous is None:
        return now - timedelta(hours=window.first_run_hours), now
    start = previous - timedelta(hours=window.overlap_hours)
    return max(start, now - timedelta(days=ctx.config.schedule.retention_days)), now


# ---- Fetching by kind -----------------------------------------------------------------------


def _json(content: bytes, what: str) -> object:
    try:
        return json.loads(content)
    except (ValueError, RecursionError):  # RecursionError: absurdly deep nesting
        raise SourceFetchError(f"{what} is not valid JSON") from None


def _hn_ids(fetcher: SafeFetcher, name: str, limit: int) -> list[int]:
    data = _json(fetcher.fetch(f"{_HN_API}/{name}.json", respect_robots=False).content, name)
    if not isinstance(data, list):
        raise SourceFetchError(f"Hacker News {name} is not a list")
    return [i for i in data if isinstance(i, int) and not isinstance(i, bool)][:limit]


def _hn_entry(story: object, tracking: list[str]) -> FeedEntry | None:
    """A story from the HN API as an entry; None for a deleted, dead or non-story item."""
    if not isinstance(story, dict) or story.get("type") != "story":
        return None
    if story.get("dead") or story.get("deleted"):
        return None
    ident, title, stamp = story.get("id"), story.get("title"), story.get("time")
    if not isinstance(ident, int) or not isinstance(title, str):
        return None
    url = story.get("url")
    link = url if isinstance(url, str) and url else _HN_LINK.format(ident)
    try:
        link = normalise_url(link, tracking)
    except ValueError:
        link = _HN_LINK.format(ident)
    text = story.get("text")
    published = (
        datetime.fromtimestamp(stamp, tz=UTC)
        if isinstance(stamp, int) and not isinstance(stamp, bool) and 0 < stamp < 4_000_000_000
        else None
    )
    return FeedEntry(
        title=title,
        link=link,
        summary=text if isinstance(text, str) else "",
        published_at=published,
    )


def _fetch_hacker_news(
    fetcher: SafeFetcher, cfg: FetchConfig, check: Callable[[], None]
) -> list[FeedEntry]:
    """Top stories and Show HN: IDs first, then each story. Score and comments are ignored."""
    limit = cfg.collect.hn_items_per_list
    ids: list[int] = []
    for name in ("topstories", "showstories"):
        ids.extend(i for i in _hn_ids(fetcher, name, limit) if i not in ids)
    entries: list[FeedEntry] = []
    failures = 0
    for ident in ids:
        check()
        try:
            response = fetcher.fetch(f"{_HN_API}/item/{ident}.json", respect_robots=False)
            entry = _hn_entry(_json(response.content, f"item {ident}"), cfg.tracking_params)
        except SourceFetchError:
            failures += 1  # one bad story is not a bad source
            continue
        if entry is not None:
            entries.append(entry)
    if ids and failures == len(ids):
        raise SourceFetchError(f"none of {len(ids)} Hacker News stories could be read")
    return entries


def _fetch_arxiv(fetcher: SafeFetcher, source: Source, cfg: FetchConfig) -> list[FeedEntry]:
    """The newest papers of the category named by the source's listing URL (Atom API)."""
    match = _ARXIV_CATEGORY.search(urlsplit(source.homepage).path)
    if match is None:
        raise SourceFetchError(f"no arXiv category in {source.homepage}")
    query = (
        f"{_ARXIV_API}?search_query={quote('cat:' + match.group(1), safe='')}"
        f"&sortBy=submittedDate&sortOrder=descending&max_results={cfg.collect.arxiv_max_results}"
    )
    return fetcher.fetch_feed(query).entries


class _Trending(HTMLParser):
    """Reads `<article class="Box-row">` blocks: the repo link in `<h2>` and the first `<p>`."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.repos: list[tuple[str, str]] = []  # (path, description)
        self._article = False
        self._in_h2 = False
        self._path: str | None = None
        self._in_p = False
        self._description: list[str] = []
        self._described = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        if tag == "article" and "box-row" in (values.get("class") or "").lower().split():
            self._article, self._path, self._described = True, None, False
            self._description = []
        elif not self._article:
            return
        elif tag == "h2":
            self._in_h2 = True
        elif tag == "a" and self._in_h2 and self._path is None:
            href = (values.get("href") or "").strip()
            if re.fullmatch(r"/[\w.-]+/[\w.-]+", href):
                self._path = href
        elif tag == "p" and not self._described:
            self._in_p = True

    def handle_data(self, data: str) -> None:
        if self._in_p:
            self._description.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "h2":
            self._in_h2 = False
        elif tag == "p" and self._in_p:
            self._in_p, self._described = False, True
        elif tag == "article" and self._article:
            self._article = False
            if self._path is not None:
                self.repos.append((self._path, " ".join("".join(self._description).split())))


def _fetch_trending(fetcher: SafeFetcher, source: Source, cfg: FetchConfig) -> list[FeedEntry]:
    """Repositories on the trending page, as "owner/repo: description". The page gives no date."""
    parser = _Trending()
    parser.feed(fetcher.fetch(source.homepage).content.decode("utf-8", errors="replace"))
    parser.close()
    if not parser.repos:
        raise SourceFetchError("no repositories found on the trending page")
    entries: list[FeedEntry] = []
    for path, description in parser.repos[: cfg.collect.trending_max_repos]:
        name = path.strip("/")
        title = f"{name}: {description}" if description else name
        entries.append(
            FeedEntry(title=title, link=f"{_GITHUB}{path}", summary=description, published_at=None)
        )
    return entries


def _with_linked_url(entry: FeedEntry, cfg: FetchConfig) -> FeedEntry:
    target = _linked_url(entry.summary)
    if target is None:
        return entry
    try:
        link = normalise_url(target, cfg.tracking_params)
    except ValueError:
        return entry
    return FeedEntry(
        title=entry.title,
        link=link,
        summary=entry.summary,
        published_at=entry.published_at,
        labels=entry.labels,
    )


def _fetch_entries(
    fetcher: SafeFetcher, source: Source, cfg: FetchConfig, check: Callable[[], None]
) -> list[FeedEntry]:
    kind = source.kind
    host = urlsplit(source.homepage).hostname
    if kind == "rss":
        if source.feed_url is None:  # the caller skips these; here for the type checker
            raise SourceFetchError("no feed_url")
        entries = fetcher.fetch_feed(source.feed_url).entries
        if source.category == "community":  # subreddits: a post that links out uses that link
            return [_with_linked_url(entry, cfg) for entry in entries]
        return entries
    if kind == "api" and host == "arxiv.org":
        return _fetch_arxiv(fetcher, source, cfg)
    if kind == "api" and host == "news.ycombinator.com":
        return _fetch_hacker_news(fetcher, cfg, check)
    if kind == "page" and urlsplit(source.homepage).path.rstrip("/") == "/trending":
        return _fetch_trending(fetcher, source, cfg)
    raise SourceFetchError(f"no reader for the {kind} source {source.id}")


# ---- One source -----------------------------------------------------------------------------


@dataclass(frozen=True)
class SourceReport:
    """What happened to one registry source (the `collect.source` log line)."""

    source_id: str
    status: SourceStatus
    items: int = 0
    ms: int = 0
    undated: int = 0
    # Why entries were not turned into items: reason -> count.
    dropped: dict[str, int] = field(default_factory=dict)
    # For `unreachable`, `unsafe_feed`, `budget` and `skipped`: the exception class and message.
    error_type: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class CollectResult:
    """A1's output and what happened to every source."""

    items: list[Item]
    sources: list[SourceReport]
    window_start: datetime
    window_end: datetime

    @property
    def sources_ok(self) -> int:
        return sum(1 for r in self.sources if r.status == "ok")

    @property
    def sources_unreachable(self) -> int:
        """Sources A1 tried and could not read, or had no time left for."""
        return sum(1 for r in self.sources if r.status in ("unreachable", "unsafe_feed", "budget"))

    @property
    def sources_skipped(self) -> int:
        return sum(1 for r in self.sources if r.status == "skipped")

    def counts(self) -> dict[str, int]:
        """For the Run Log step `counts`."""
        return {
            "sources_ok": self.sources_ok,
            "sources_unreachable": self.sources_unreachable,
            "sources_skipped": self.sources_skipped,
            "items": len(self.items),
            "undated": sum(r.undated for r in self.sources),
        }

    def drops(self) -> dict[str, int]:
        """For the Run Log step `drops`: reason -> entries not turned into items."""
        totals: dict[str, int] = {}
        for report in self.sources:
            for reason, count in report.dropped.items():
                totals[reason] = totals.get(reason, 0) + count
        return totals

    def run_errors(self, at: datetime) -> list[RunError]:
        """One Run Log error per source that failed, for the Steward to read its fail streak.

        `type` is the exception class (`SourceFetchError`, `UnsafeXmlError`, `DeadlineReached`)
        and `msg` starts `source <id>:`. Skipped sources are not errors (the Steward already
        knows them).
        """
        return [
            RunError(
                at=at,
                block="a1_collector",
                type=report.error_type or "SourceFetchError",
                msg=f"source {report.source_id}: {report.error or report.status}",
            )
            for report in self.sources
            if report.status in ("unreachable", "unsafe_feed", "budget")
        ]


def _skip_reason(source: Source, max_fail_streak: int) -> str | None:
    if source.kind == "rss" and source.feed_url is None:
        return "no feed_url (it failed at setup)"
    if source.health.fail_streak >= max_fail_streak:
        return f"unreachable for {source.health.fail_streak} editions in a row"
    return None


@dataclass(frozen=True)
class _SourceRun:
    report: SourceReport
    items: list[Item]


def _read_source(
    ctx: RunContext, fetcher: SafeFetcher, source: Source, window: tuple[datetime, datetime]
) -> _SourceRun:
    """`_read_one_source`, but a bug or a hostile input that raises something unexpected only
    fails this source: it is logged and recorded as unreachable (a `RunError` follows), and the
    other sources go on. `DeadlineReached` is handled inside, as before."""
    started = ctx.now()
    try:
        return _read_one_source(ctx, fetcher, source, window)
    except Exception as exc:
        message = f"unexpected {type(exc).__name__}: {exc}"[:_ERROR_MAX]
        ms = int((ctx.now() - started).total_seconds() * 1000)
        ctx.log.exception("collect.source_error", exc, level="warn", id=source.id)
        report = SourceReport(
            source.id, "unreachable", ms=ms, error_type=type(exc).__name__, error=message
        )
        ctx.log.warn("collect.source", message, id=source.id, items=0, ms=ms, status="unreachable")
        return _SourceRun(report, [])


def _read_one_source(
    ctx: RunContext, fetcher: SafeFetcher, source: Source, window: tuple[datetime, datetime]
) -> _SourceRun:
    cfg = ctx.config.fetch
    started = ctx.now()

    def ms() -> int:
        return int((ctx.now() - started).total_seconds() * 1000)

    def failed(status: SourceStatus, exc: Exception) -> _SourceRun:
        message = str(exc)[:_ERROR_MAX]
        report = SourceReport(
            source.id, status, ms=ms(), error_type=type(exc).__name__, error=message
        )
        ctx.log.warn("collect.source", message, id=source.id, items=0, ms=report.ms, status=status)
        return _SourceRun(report, [])

    try:
        ctx.check_deadline()
        entries = _fetch_entries(fetcher, source, cfg, ctx.check_deadline)
    except DeadlineReached as exc:
        return failed("budget", exc)
    except UnsafeXmlError as exc:
        return failed("unsafe_feed", exc)
    except SourceFetchError as exc:
        return failed("unreachable", exc)

    start, end = window
    fetched_at = ctx.now()
    items: list[Item] = []
    seen: set[str] = set()
    dropped: dict[str, int] = {}
    undated = 0

    def drop(reason: str) -> None:
        dropped[reason] = dropped.get(reason, 0) + 1

    for entry in entries:
        published = entry.published_at
        if published is not None and not start <= published <= end:
            drop("outside_window")
            continue
        item = build_item(
            source,
            entry,
            published_at=published if published is not None else fetched_at,
            tracking_params=cfg.tracking_params,
        )
        if item is None:
            drop("no_link_or_title")
        elif item.id in seen:
            drop("duplicate_url")
        else:
            seen.add(item.id)
            items.append(item)
            undated += published is None
    report = SourceReport(
        source.id, "ok", items=len(items), ms=ms(), undated=undated, dropped=dropped
    )
    ctx.log.info(
        "collect.source",
        id=source.id,
        items=report.items,
        ms=report.ms,
        status="ok",
        undated=undated,
        dropped=dropped,
    )
    return _SourceRun(report, items)


# ---- The agent ------------------------------------------------------------------------------


def collect(
    ctx: RunContext, registry: Registry, *, fetcher: SafeFetcher | None = None
) -> CollectResult:
    """Read every readable source in `registry`; see the module docstring.

    `fetcher` is for tests (a `SafeFetcher` over `httpx.MockTransport`); by default one is built
    from `ctx` and closed afterwards.
    """
    if ctx.block != "a1_collector":
        ctx = ctx.for_step("a1_collector")
    cfg = ctx.config.fetch
    window = collection_window(ctx)
    ctx.log.info(
        "collect.start",
        sources=len(registry.sources),
        window_start=window[0],
        window_end=window[1],
    )

    owns_fetcher = fetcher is None
    active = fetcher if fetcher is not None else SafeFetcher.from_context(ctx)
    try:
        runs: dict[str, _SourceRun] = {}
        with ThreadPoolExecutor(max_workers=cfg.max_parallel_sources) as pool:
            futures: dict[str, Future[_SourceRun]] = {}
            for source in registry.sources:
                reason = _skip_reason(source, cfg.collect.max_fail_streak)
                if reason is not None:
                    ctx.log.info("collect.source", reason, id=source.id, status="skipped")
                    skipped = SourceReport(source.id, "skipped", error=reason)
                    runs[source.id] = _SourceRun(skipped, [])
                else:
                    futures[source.id] = pool.submit(_read_source, ctx, active, source, window)
            for source_id, future in futures.items():
                runs[source_id] = future.result()
    finally:
        if owns_fetcher:
            active.close()

    ordered = [runs[source.id] for source in registry.sources]
    result = CollectResult(
        items=[item for source_run in ordered for item in source_run.items],
        sources=[source_run.report for source_run in ordered],
        window_start=window[0],
        window_end=window[1],
    )
    ctx.log.info(
        "collect.end",
        sources_ok=result.sources_ok,
        sources_unreachable=result.sources_unreachable,
        sources_skipped=result.sources_skipped,
        items=len(result.items),
    )
    return result


def run(ctx: RunContext, inp: Registry) -> list[Item]:
    """The agent entry point (TRD §5.2): every item from every readable source."""
    return collect(ctx, inp).items
