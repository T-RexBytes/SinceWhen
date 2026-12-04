"""`python -m pipeline record`: record live feeds and articles into `fixtures/` (TRD §15.2, §15.3).

Manual use only (NFR-10: everything else runs offline on what this writes). It goes through
`SafeFetcher`, so it is as polite as the collector: HTTPS only, per-domain rate limit, size cap,
and robots.txt for every article page and homepage. A source that fails or is disallowed is
skipped and reported, never forced.

Layout under the output directory (default `fixtures/`):

    feeds/<source-id>.xml            the feed, trimmed to the newest `max_items` entries
    feeds/<source-id>.json           (HN only) the top-stories listing
    articles/<source-id>-<id>.html   a few article pages, `<id>` = the Item id (a1-collector.md)
    recorded.json                    manifest: where each file came from, when, and what was skipped

Nothing secret or personal is written: scripts, styles and tracking markup are removed from
pages, URL query values that look like credentials are blanked, and a file that still looks like
it carries a secret is refused (`find_secret_like`, also run over all of `fixtures/` by a test).
Request headers and cookies are never stored, and nothing is read from the environment into a
fixture (SEC-06).
"""

import hashlib
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit

from pipeline.config import SeedSource
from pipeline.errors import SourceFetchError
from pipeline.fetch import FetchResponse, SafeFetcher, normalise_url, parse_feed
from pipeline.log import SECRET_NAMES, Logger

__all__ = [
    "MANIFEST_NAME",
    "RecordReport",
    "find_secret_like",
    "record_sources",
    "sanitise_feed",
    "sanitise_html",
]

MANIFEST_NAME = "recorded.json"

# Endpoints for `kind: api` sources (a1-collector.md "Fetch by kind"); the Steward does not
# discover these, they are the documented listings. `gh-trending` (a page) is not recorded here.
_API_FEEDS: dict[str, tuple[str, str]] = {
    "hn": ("https://hacker-news.firebaseio.com/v0/topstories.json", "json"),
    "arxiv-ai": (
        "https://export.arxiv.org/api/query?search_query=cat:cs.AI"
        "&sortBy=submittedDate&sortOrder=descending&max_results=15",
        "xml",
    ),
    "arxiv-cl": (
        "https://export.arxiv.org/api/query?search_query=cat:cs.CL"
        "&sortBy=submittedDate&sortOrder=descending&max_results=15",
        "xml",
    ),
    "arxiv-lg": (
        "https://export.arxiv.org/api/query?search_query=cat:cs.LG"
        "&sortBy=submittedDate&sortOrder=descending&max_results=15",
        "xml",
    ),
}
_FEED_PATHS = ("/feed", "/rss", "/feed.xml", "/rss.xml", "/atom.xml", "/index.xml")
_LINK_TAG = re.compile(r"<link\b[^>]*>", re.IGNORECASE)
_ATTR = re.compile(r"""([a-zA-Z:-]+)\s*=\s*(?:"([^"]*)"|'([^']*)')""")
_FEED_TYPES = ("application/rss+xml", "application/atom+xml")

_ENTRY_BLOCK = re.compile(r"<(item|entry)(?=[\s>/])[\s\S]*?</\1>", re.IGNORECASE)
_XML_DECL_ENCODING = re.compile(r"""(<\?xml[^>]*?encoding\s*=\s*)(["'])[^"']*\2""", re.IGNORECASE)

_STRIP_BLOCKS = re.compile(
    r"<(script|style|svg|noscript|iframe|template|form|button|nav|footer|header)\b[\s\S]*?</\1\s*>"
    r"|<!--[\s\S]*?-->",
    re.IGNORECASE,
)
_STRIP_TAGS = re.compile(
    r"<(?:link|meta)\b[^>]*(?:csrf|token|nonce|nosniff|preload|preconnect|prefetch|"
    r"manifest|stylesheet|icon)[^>]*>",
    re.IGNORECASE,
)
_STRIP_ATTRS = re.compile(
    r"""\s(?:nonce|integrity|on[a-z]+|data-(?:[a-z-]*(?:token|key|csrf|nonce|session|user)[a-z-]*))
    \s*=\s*(?:"[^"]*"|'[^']*')""",
    re.IGNORECASE | re.VERBOSE,
)

# Query parameters whose values are credentials or personal identifiers.
_SENSITIVE_PARAM = (
    r"(?:[a-z_]*token|api[_-]?key|apikey|key|secret|password|passwd|auth|authorization|"
    r"signature|sig|session|sessionid|sid|jwt|code|email|user|uid)"
)
_SENSITIVE_QUERY = re.compile(rf"([?&;]{_SENSITIVE_PARAM}=)([^&\s\"'<>#]+)", re.IGNORECASE)
_BLANKED = "redacted"
_SENSITIVE_PAIR = re.compile(rf"{_SENSITIVE_PARAM}=", re.IGNORECASE)

# What `find_secret_like` looks for. Not a general scanner: the shapes a recorded page or feed
# could plausibly carry, plus the variable names of TRD §14.
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("secret name", re.compile("|".join(re.escape(n) for n in (*SECRET_NAMES, "CF_API_TOKEN")))),
    ("authorization header", re.compile(r"(?im)^\s*authorization\s*:")),
    ("cookie header", re.compile(r"(?im)^\s*(?:set-)?cookie\s*:")),
    ("bearer token", re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}")),
    ("github token", re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}|\bgithub_pat_[A-Za-z0-9_]{20,}")),
    ("google key", re.compile(r"\bAIza[0-9A-Za-z_-]{30,}")),
    ("groq key", re.compile(r"\bgsk_[A-Za-z0-9]{20,}")),
    ("private key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    (
        "credential in query string",
        re.compile(
            rf"(?i)[?&;]{_SENSITIVE_PARAM}=(?!{_BLANKED}\b)(?!&|\s|\"|'|<|#|$)[^&\s\"'<>#]{{6,}}"
        ),
    ),
    ("url with credentials", re.compile(r"https?://[^/\s\"'<>@]+:[^/\s\"'<>@]+@")),
)


def find_secret_like(text: str) -> list[str]:
    """The kinds of secret-like content in `text` (empty when it looks clean)."""
    return [label for label, pattern in _SECRET_PATTERNS if pattern.search(text)]


# ---- Sanitising ----------------------------------------------------------------------------


def _decode(content: bytes) -> str:
    try:
        return content.decode("utf-8")
    except UnicodeDecodeError:
        return content.decode("latin-1")


def _blank_query_secrets(text: str) -> str:
    return _SENSITIVE_QUERY.sub(lambda m: f"{m.group(1)}{_BLANKED}", text)


def _drop_secret_params(url: str) -> str:
    """`url` without credential-like query parameters (they are never fetched or stored)."""
    parts = urlsplit(url)
    keep = [p for p in parts.query.split("&") if p and not _SENSITIVE_PAIR.match(p)]
    return urlunsplit(parts._replace(query="&".join(keep)))


def sanitise_feed(content: bytes, *, max_items: int) -> str:
    """The feed as UTF-8 text with only its first `max_items` entries and no URL credentials."""
    text = _XML_DECL_ENCODING.sub(r"\1\2utf-8\2", _decode(content))
    count = 0

    def keep(match: re.Match[str]) -> str:
        nonlocal count
        count += 1
        return match.group(0) if count <= max_items else ""

    text = _ENTRY_BLOCK.sub(keep, text)
    return _blank_query_secrets(text)


def sanitise_html(content: bytes, *, max_bytes: int) -> str:
    """An article page reduced to its markup and text: no scripts, styles, forms, tracking tags,
    event handlers or credential-like URL parameters; cut to `max_bytes` (UTF-8) at a tag edge."""
    text = _decode(content)
    text = _STRIP_BLOCKS.sub("", text)
    text = _STRIP_TAGS.sub("", text)
    text = _STRIP_ATTRS.sub("", text)
    text = _blank_query_secrets(text)
    text = re.sub(r"\n\s*\n+", "\n", text).strip()
    encoded = text.encode("utf-8")
    if len(encoded) > max_bytes:
        text = encoded[:max_bytes].decode("utf-8", errors="ignore")
        text = text[: text.rfind(">") + 1] if ">" in text else text
        text += "\n</body></html>\n"
    return text + ("\n" if not text.endswith("\n") else "")


# ---- Recording -----------------------------------------------------------------------------


@dataclass
class RecordReport:
    recorded: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    files: list[Path] = field(default_factory=list)


def _discover_feed(fetcher: SafeFetcher, source: SeedSource, max_items: int) -> str:
    """The feed URL of `source`: `<link rel=alternate>` tags on its homepages (robots.txt
    respected), then common paths. Raises `SourceFetchError` when none parses."""
    homepages = [str(source.homepage), *(str(h) for h in source.extra_homepages)]
    candidates: list[str] = []
    for home in homepages:
        try:
            page = fetcher.fetch(home, respect_robots=True)
        except SourceFetchError:
            continue
        for tag in _LINK_TAG.findall(_decode(page.content)):
            attrs = {
                m.group(1).lower(): (m.group(2) or m.group(3) or "") for m in _ATTR.finditer(tag)
            }
            href = attrs.get("href", "")
            if (
                "alternate" in attrs.get("rel", "").lower()
                and attrs.get("type", "").lower() in _FEED_TYPES
                and href
                and "comment" not in href.lower()
            ):
                candidates.append(urljoin(page.url, href))
    for home in homepages[:1]:
        origin = "{0.scheme}://{0.netloc}".format(urlsplit(home))
        candidates.extend(origin + path for path in _FEED_PATHS)
    last: SourceFetchError | None = None
    for url in dict.fromkeys(candidates):
        try:
            if parse_feed(
                fetcher.fetch(url, respect_robots=False).content,
                max_items=max_items,
                tracking_params=[],
            ).entries:
                return url
        except SourceFetchError as exc:
            last = exc
    raise SourceFetchError(f"no readable feed found from {homepages[0]}") from last


def _write(path: Path, text: str, report: RecordReport) -> None:
    problems = find_secret_like(text)
    if problems:
        raise SourceFetchError(f"refused to write {path.name}: looks like it holds {problems}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")
    report.files.append(path)


def _record_feed(
    fetcher: SafeFetcher, feed_url: str, ext: str, max_items: int
) -> tuple[FetchResponse, str]:
    response = fetcher.fetch(feed_url, respect_robots=False)
    if ext == "json":
        ids = json.loads(_decode(response.content))[:max_items]
        return response, json.dumps(ids) + "\n"
    parse_feed(response.content, max_items=max_items, tracking_params=[])  # safe + parseable
    return response, sanitise_feed(response.content, max_items=max_items)


def record_sources(
    fetcher: SafeFetcher,
    sources: Sequence[SeedSource],
    out_dir: Path,
    *,
    now: datetime,
    log: Logger,
    tracking_params: list[str],
    feed_urls: dict[str, str] | None = None,
    max_items: int = 15,
    articles_per_feed: int = 1,
    max_article_bytes: int = 120_000,
) -> RecordReport:
    """Record each source's feed and a few of its articles under `out_dir`, and update the
    manifest. A failing or disallowed source is skipped with its reason (TRD §3.3)."""
    report = RecordReport()
    manifest_path = out_dir / MANIFEST_NAME
    manifest: dict[str, object] = (
        json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    )
    entries: dict[str, dict[str, object]] = manifest.get("sources", {})  # type: ignore[assignment]
    skipped: dict[str, str] = manifest.get("skipped", {})  # type: ignore[assignment]
    for source in sources:
        try:
            entry = _record_source(
                fetcher, source, out_dir, report, feed_urls or {}, max_items,
                articles_per_feed, max_article_bytes, tracking_params, now,
            )  # fmt: skip
        except (SourceFetchError, ValueError) as exc:
            report.skipped[source.id] = f"{type(exc).__name__}: {exc}"
            skipped[source.id] = report.skipped[source.id]
            entries.pop(source.id, None)
            log.warn("record.skip", source=source.id, reason=report.skipped[source.id])
            continue
        entries[source.id] = entry
        skipped.pop(source.id, None)
        report.recorded.append(source.id)
        log.info("record.source", source=source.id, files=len(report.files))
    manifest = {
        "note": "Written by `python -m pipeline record` (TRD §15.2). Third-party content, "
        "recorded for offline tests only.",
        "sources": dict(sorted(entries.items())),
        "skipped": dict(sorted(skipped.items())),
    }
    _write(manifest_path, json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", report)
    return report


def _record_source(
    fetcher: SafeFetcher,
    source: SeedSource,
    out_dir: Path,
    report: RecordReport,
    feed_urls: dict[str, str],
    max_items: int,
    articles_per_feed: int,
    max_article_bytes: int,
    tracking_params: list[str],
    now: datetime,
) -> dict[str, object]:
    if source.id in _API_FEEDS:
        feed_url, ext = _API_FEEDS[source.id]
    elif source.kind == "rss":
        feed_url = feed_urls.get(source.id) or _discover_feed(fetcher, source, max_items)
        ext = "xml"
    else:
        raise SourceFetchError(f"kind {source.kind!r} is not recorded yet")
    response, text = _record_feed(fetcher, feed_url, ext, max_items)
    feed_file = out_dir / "feeds" / f"{source.id}.{ext}"
    _write(feed_file, text, report)
    articles: list[dict[str, object]] = []
    if ext == "xml" and articles_per_feed > 0:
        parsed = parse_feed(
            text.encode("utf-8"), max_items=max_items, tracking_params=tracking_params
        )
        for item in parsed.entries:
            if len(articles) >= articles_per_feed:
                break
            if not item.link:
                continue
            try:
                url = _drop_secret_params(normalise_url(item.link, tracking_params))
                page = fetcher.fetch(url, respect_robots=True)
                html = sanitise_html(page.content, max_bytes=max_article_bytes)
                name = f"{source.id}-{hashlib.sha256(url.encode()).hexdigest()[:12]}.html"
                _write(out_dir / "articles" / name, html, report)
            except (SourceFetchError, ValueError):
                continue  # robots disallow, paywall or error: try the next entry
            articles.append({"url": url, "file": f"articles/{name}"})
    return {
        "feed_url": response.url,
        "feed_file": f"feeds/{feed_file.name}",
        "recorded_at": now.isoformat(),
        "articles": articles,
    }
