"""`python -m pipeline record`: record live feeds and articles into `fixtures/` (TRD §15.2, §15.3).

Excerpts only (copyright): the repository is public, so a recorded fixture never holds more of a
publisher's text than a short excerpt. A feed keeps `record.max_items` entries, each with its
title, link, id, dates, author and categories and a plain-text description of at most
`record.summary_chars` characters; full-text bodies (`content:encoded`, Atom `<content>`,
`<media:...>` blocks) are removed. A page is reduced to a minimal document: its title, first
`<h1>` and at most two paragraphs (400 characters in all). The limits live in `config/fetch.yaml`
(`RecordLimits` caps them), and every file goes through `sanitise_feed` / `sanitise_html`, which
`excerpt_recorded_file` also applies to files recorded earlier.

Manual use only (NFR-10: everything else runs offline on what this writes). It goes through
`SafeFetcher`, so it is as polite as the collector: HTTPS only, per-domain rate limit, size cap,
and robots.txt for every article page and homepage. A source that fails or is disallowed is
skipped and reported, never forced.

Layout under the output directory (default `fixtures/`):

    feeds/<source-id>.xml            the feed: the newest `max_items` entries, as excerpts
    feeds/<source-id>.json           (HN only) the top-stories listing
    articles/<source-id>-<id>.html   a few article excerpts, `<id>` = the Item id (a1-collector.md)
    recorded.json                    manifest: where each file came from, when, and what was skipped

Nothing secret or personal is written: only text is kept from pages (no scripts, styles or
tracking markup), URL query values that look like credentials are blanked, and a file that
still looks like it carries a secret is refused (`find_secret_like`, also run over all of
`fixtures/` by a test). Request headers and cookies are never stored, and nothing is read
from the environment into a fixture (SEC-06).
"""

import hashlib
import html
import json
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Literal, NamedTuple
from urllib.parse import urlsplit, urlunsplit

from pipeline.config import RecordLimits, SeedSource
from pipeline.errors import SourceFetchError
from pipeline.fetch import FetchResponse, SafeFetcher, normalise_url, parse_feed
from pipeline.log import SECRET_NAMES, Logger
from pipeline.steward.steward import discover_feed_links, guess_feed_urls

__all__ = [
    "MANIFEST_NAME",
    "RecordLimits",
    "RecordReport",
    "excerpt_recorded_file",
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

_XML_DECL_ENCODING = re.compile(r"""(<\?xml[^>]*?encoding\s*=\s*)(["'])[^"']*\2""", re.IGNORECASE)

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
    ("openrouter key", re.compile(r"\bsk-or-[A-Za-z0-9_-]{20,}")),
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


# ---- Excerpts (copyright) -------------------------------------------------------------------
#
# Everything below is linear in the size of its input: feeds are cut up by a scanner that only
# moves forward (`str.find` and anchored regexes with no nested quantifiers), pages by the
# standard library's `html.parser`. Nothing uses a lazy `[\s\S]*?` over untrusted text.

_TAG_NAME = re.compile(r"</?\s*([^\s/>]+)")
_TAG_CHUNK = re.compile(r"""[^>"']*""")
_MARKUP = re.compile(r"<[^<>]*>")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
_ENTRY_NAMES = frozenset({"item", "entry"})
_EXCERPT_NAMES = frozenset({"description", "summary", "subtitle"})
_ELLIPSIS = "…"


class _Token(NamedTuple):
    kind: Literal["text", "cdata", "other", "start", "end", "empty"]
    raw: str
    prefix: str = ""
    local: str = ""

    @property
    def name(self) -> str:
        return f"{self.prefix}:{self.local}" if self.prefix else self.local


def _tag_end(text: str, start: int) -> int:
    """Index just past the `>` of the tag at `start`, skipping quoted attribute values."""
    pos = start + 1
    size = len(text)
    while True:
        pos = _TAG_CHUNK.match(text, pos).end()  # type: ignore[union-attr]
        if pos >= size:
            return size
        if text[pos] == ">":
            return pos + 1
        close = text.find(text[pos], pos + 1)
        if close == -1:
            return size
        pos = close + 1


def _tokenise(text: str) -> list[_Token]:
    tokens: list[_Token] = []
    pos = 0
    size = len(text)
    while pos < size:
        lt = text.find("<", pos)
        if lt == -1:
            tokens.append(_Token("text", text[pos:]))
            break
        if lt > pos:
            tokens.append(_Token("text", text[pos:lt]))
        if text.startswith("<!--", lt):
            end = text.find("-->", lt + 4)
            end = size if end == -1 else end + 3
            tokens.append(_Token("other", text[lt:end]))
        elif text.startswith("<![CDATA[", lt):
            end = text.find("]]>", lt + 9)
            end = size if end == -1 else end + 3
            tokens.append(_Token("cdata", text[lt:end]))
        elif text.startswith("<?", lt):
            end = text.find("?>", lt + 2)
            end = size if end == -1 else end + 2
            tokens.append(_Token("other", text[lt:end]))
        elif text.startswith("<!", lt):
            end = _tag_end(text, lt)
            tokens.append(_Token("other", text[lt:end]))
        else:
            end = _tag_end(text, lt)
            raw = text[lt:end]
            named = _TAG_NAME.match(raw)
            if named is None or not raw.endswith(">"):
                tokens.append(_Token("other", raw))
            else:
                prefix, _, local = named.group(1).lower().rpartition(":")
                kind: Literal["start", "end", "empty"]
                if raw.startswith("</"):
                    kind = "end"
                elif raw.endswith("/>"):
                    kind = "empty"
                else:
                    kind = "start"
                tokens.append(_Token(kind, raw, prefix, local))
        pos = end
    return tokens


def _element_end(tokens: list[_Token], start: int, stop: int) -> int:
    """Index just past the end tag matching the start tag at `start` (`stop` if never closed)."""
    name = tokens[start].name
    depth = 1
    for index in range(start + 1, stop):
        token = tokens[index]
        if token.name != name:
            continue
        if token.kind == "start":
            depth += 1
        elif token.kind == "end":
            depth -= 1
            if depth == 0:
                return index + 1
    return stop


def _cut(text: str, limit: int) -> str:
    """`text` as is when it fits `limit` characters, else cut at a word boundary with `…`."""
    if len(text) <= limit:
        return text
    head = text[: limit - 1]
    space = head.rfind(" ")
    if space > limit // 2:
        head = head[:space]
    return head.rstrip() + _ELLIPSIS


def _plain(markup: str) -> str:
    """Plain text of `markup`: tags dropped, entities decoded, whitespace collapsed. Repeated
    until stable so the result survives being fed through again (idempotent)."""
    text = markup
    for _ in range(8):
        before = text
        text = _MARKUP.sub(" ", text)
        text = html.unescape(text).replace("<", "").replace(">", "")
        text = " ".join(_CONTROL.sub("", text).split())
        if text == before:
            break
    return text


def _xml_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _excerpt_text(inner: list[_Token], limit: int) -> str:
    parts: list[str] = []
    for token in inner:
        if token.kind == "text":
            parts.append(html.unescape(token.raw))
        elif token.kind == "cdata":
            parts.append(token.raw.removeprefix("<![CDATA[").removesuffix("]]>"))
        else:
            parts.append(" ")  # a tag between two pieces of text is a break, not a join
    return _xml_escape(_cut(_plain("".join(parts)), limit))


def _is_body_block(token: _Token) -> bool:
    """`<content:encoded>`, Atom `<content>` and `<media:...>` with a body: full text, dropped."""
    if token.local == "encoded":
        return True
    if token.prefix == "media":
        return token.kind == "start"
    return token.local == "content" and token.kind in {"start", "empty"}


def _excerpt_range(
    tokens: list[_Token], start: int, stop: int, limits: RecordLimits, in_entry: bool
) -> list[str]:
    out: list[str] = []
    index = start
    seen = 0
    while index < stop:
        token = tokens[index]
        if token.kind == "empty" and in_entry and _is_body_block(token):
            index += 1
            continue
        if token.kind != "start":
            out.append(token.raw)
            index += 1
            continue
        is_entry = not in_entry and token.local in _ENTRY_NAMES
        is_body = in_entry and _is_body_block(token)
        if not (is_entry or is_body or token.local in _EXCERPT_NAMES):
            out.append(token.raw)
            index += 1
            continue
        end = _element_end(tokens, index, stop)  # only for the elements handled below
        if is_entry:
            seen += 1
            if seen <= limits.max_items:
                out.extend(_excerpt_range(tokens, index, end, limits, in_entry=True))
        elif not is_body:
            closed = tokens[end - 1].kind == "end" and end - 1 > index
            inner = tokens[index + 1 : end - 1 if closed else end]
            out.append(token.raw)
            out.append(_excerpt_text(inner, limits.summary_chars))
            if closed:
                out.append(tokens[end - 1].raw)
        index = end
    return out


def sanitise_feed(content: bytes, *, limits: RecordLimits) -> str:
    """An excerpt of the feed as UTF-8 text (excerpts only, copyright).

    At most `limits.max_items` entries (RSS `<item>`, Atom and RSS 1.0 `<entry>`/`<item>`); in
    each, full-text blocks (`<content:encoded>`, Atom `<content>`, `<media:...>` with a body)
    are removed and `<description>` / `<summary>` become plain text of at most
    `limits.summary_chars` characters, cut at a word with `…`. Title, link, id, dates, author and
    categories are kept. Credential-like URL parameters are blanked. Deterministic and
    idempotent.
    """
    text = _XML_DECL_ENCODING.sub(r"\1\2utf-8\2", _decode(content))
    tokens = _tokenise(text)
    text = "".join(_excerpt_range(tokens, 0, len(tokens), limits, in_entry=False))
    return _blank_query_secrets(text)


# Elements whose text is never body text.
_SKIP_TEXT = frozenset(
    {"script", "style", "noscript", "template", "svg", "iframe", "nav", "footer", "aside", "button"}
)
_TITLE_CHARS = 200


_RAW_TEXT_START = re.compile(r"<(script|style)[\s>]", re.IGNORECASE)


def _complete(token: _Token) -> bool:
    """Whether `token` is closed. An unterminated tag or comment is dropped, not parsed."""
    if token.kind == "text":
        return True
    if token.raw.startswith("<!--"):
        return token.raw.endswith("-->") and len(token.raw) >= 7
    return token.raw.endswith(">")


def _feed_tokens(parser: HTMLParser, text: str) -> None:
    """Give `parser` the page one complete token at a time.

    `html.parser` re-scans its buffer whenever a tag or comment is left open, which is quadratic
    on a page made of unterminated tags. The scanner above splits the page in linear time first,
    so the parser only ever sees whole tokens; scripts and styles are skipped unread.
    """
    tokens = _tokenise(text)
    index = 0
    while index < len(tokens):
        token = tokens[index]
        index += 1
        if not _complete(token):
            continue
        parser.feed(token.raw)
        raw_text = _RAW_TEXT_START.match(token.raw)
        if raw_text is not None and token.kind == "start":
            closing = re.compile(rf"</{raw_text.group(1)}[\s>]", re.IGNORECASE)
            while index < len(tokens) and not closing.match(tokens[index].raw):
                index += 1  # the body of a script or style is never read


class _PageExcerpt(HTMLParser):
    """Collects the page title, the first `<h1>` and the paragraphs (standard library only)."""

    def __init__(self, limits: RecordLimits) -> None:
        super().__init__(convert_charrefs=True)
        self.limits = limits
        self.title = ""
        self.h1 = ""
        self.paragraphs: list[str] = []
        self._budget = limits.article_chars
        self._skip = 0
        self._target: Literal["title", "h1", "p"] | None = None
        self._parts: list[str] = []
        self._room = 4 * max(limits.article_chars, _TITLE_CHARS)  # bound what one element buffers

    def _close(self) -> None:
        target, self._target = self._target, None
        text = " ".join("".join(self._parts).split())
        self._parts = []
        if target == "title" and not self.title:
            self.title = text
        elif target == "h1" and not self.h1:
            self.h1 = text
        elif target == "p" and self._wants_paragraph(text):
            self.paragraphs.append(_cut(text, self._budget))
            self._budget -= len(self.paragraphs[-1])

    def _wants_paragraph(self, text: str) -> bool:
        if len(self.paragraphs) >= self.limits.article_paragraphs or self._budget <= 0:
            return False
        if len(text) < self.limits.min_paragraph_chars:
            return False
        # A cut paragraph must stay a paragraph when the excerpt is read again.
        return not (self.paragraphs and self._budget < 2 * self.limits.min_paragraph_chars)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in _SKIP_TEXT:
            self._close()
            self._skip += 1
        elif self._skip:
            return
        elif tag == "p":
            self._close()
            self._target = "p"
        elif (tag == "title" and not self.title) or (tag == "h1" and not self.h1):
            self._close()
            self._target = "title" if tag == "title" else "h1"
        elif tag in {"br", "div", "li"} and self._target == "p":
            self._parts.append(" ")

    def handle_endtag(self, tag: str) -> None:
        if tag in _SKIP_TEXT:
            self._skip = max(0, self._skip - 1)
        elif tag in {"p", "title", "h1"} and not self._skip:
            self._close()

    def handle_data(self, data: str) -> None:
        if self._target is None or self._skip or self._room <= 0:
            return
        self._parts.append(data)
        self._room -= len(data)

    def finish(self) -> None:
        self._close()


def sanitise_html(content: bytes, *, limits: RecordLimits) -> str:
    """An article page reduced to a minimal excerpt document (excerpts only, copyright).

    Only the page title, the first `<h1>` and at most `limits.article_paragraphs` paragraphs
    (`<p>` of at least `limits.min_paragraph_chars` characters, `limits.article_chars` in all) are
    kept, as escaped plain text; markup, scripts, styles, forms and attributes never are.
    Deterministic and idempotent.
    """
    parser = _PageExcerpt(limits)
    _feed_tokens(parser, _decode(content))
    parser.close()
    parser.finish()
    heading = _xml_escape(_cut(parser.h1, _TITLE_CHARS))
    body = "".join(f"<p>{_xml_escape(p)}</p>" for p in parser.paragraphs)
    out = (
        '<!doctype html><html><head><meta charset="utf-8">'
        f"<title>{_xml_escape(_cut(parser.title, _TITLE_CHARS))}</title></head><body><article>"
        f"{f'<h1>{heading}</h1>' if heading else ''}{body}</article></body></html>\n"
    )
    return _blank_query_secrets(out)


def excerpt_recorded_file(kind: Literal["feed", "html"], content: bytes) -> str:
    """A recorded feed or page reduced to an excerpt with the configured defaults
    (`record:` in `config/fetch.yaml`). Deterministic, and applying it to its own output gives the
    same text, so it can rewrite files that were recorded before the recorder kept only
    excerpts."""
    limits = RecordLimits()
    if kind == "feed":
        return sanitise_feed(content, limits=limits)
    return sanitise_html(content, limits=limits)


# ---- Recording -----------------------------------------------------------------------------


@dataclass
class RecordReport:
    recorded: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)
    files: list[Path] = field(default_factory=list)


def _discover_feed(
    fetcher: SafeFetcher, source: SeedSource, limits: RecordLimits, feed_paths: Sequence[str]
) -> str:
    """The feed URL of `source`: `<link rel=alternate>` tags on its homepages (robots.txt
    respected), then common paths. Raises `SourceFetchError` when none parses."""
    homepages = [str(source.homepage), *(str(h) for h in source.extra_homepages)]
    candidates: list[str] = []
    for home in homepages:
        try:
            page = fetcher.fetch(home, respect_robots=True)
        except SourceFetchError:
            continue
        candidates.extend(discover_feed_links(page.content, page.url))
    candidates.extend(guess_feed_urls(homepages[0], [*feed_paths, *_FEED_PATHS]))
    last: SourceFetchError | None = None
    for url in dict.fromkeys(candidates):
        try:
            if parse_feed(
                fetcher.fetch(url, respect_robots=False).content,
                max_items=limits.max_items,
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
    fetcher: SafeFetcher, feed_url: str, ext: str, limits: RecordLimits
) -> tuple[FetchResponse, str]:
    response = fetcher.fetch(feed_url, respect_robots=False)
    if ext == "json":
        ids = json.loads(_decode(response.content))[: limits.max_items]
        return response, json.dumps(ids) + "\n"
    parse_feed(response.content, max_items=limits.max_items, tracking_params=[])  # safe + parseable
    return response, sanitise_feed(response.content, limits=limits)


def record_sources(
    fetcher: SafeFetcher,
    sources: Sequence[SeedSource],
    out_dir: Path,
    *,
    now: datetime,
    log: Logger,
    tracking_params: list[str],
    feed_urls: dict[str, str] | None = None,
    feed_paths: Sequence[str] = (),
    articles_per_feed: int = 1,
    limits: RecordLimits | None = None,
) -> RecordReport:
    """Record each source's feed and a few of its articles under `out_dir`, as excerpts (never
    more than `limits` allows), and update the manifest. A failing or disallowed source is
    skipped with its reason (TRD §3.3)."""
    limits = limits or RecordLimits()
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
                fetcher, source, out_dir, report, feed_urls or {}, limits,
                articles_per_feed, tracking_params, now, feed_paths,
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
        "note": "Written by `python -m pipeline record` (TRD §15.2). Short excerpts of third-party "
        "content (copyright), recorded for offline tests only.",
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
    limits: RecordLimits,
    articles_per_feed: int,
    tracking_params: list[str],
    now: datetime,
    feed_paths: Sequence[str],
) -> dict[str, object]:
    if source.id in _API_FEEDS:
        feed_url, ext = _API_FEEDS[source.id]
    elif source.kind == "rss":
        feed_url = feed_urls.get(source.id) or _discover_feed(fetcher, source, limits, feed_paths)
        ext = "xml"
    else:
        raise SourceFetchError(f"kind {source.kind!r} is not recorded yet")
    response, text = _record_feed(fetcher, feed_url, ext, limits)
    feed_file = out_dir / "feeds" / f"{source.id}.{ext}"
    _write(feed_file, text, report)
    articles: list[dict[str, object]] = []
    if ext == "xml" and articles_per_feed > 0:
        parsed = parse_feed(
            text.encode("utf-8"), max_items=limits.max_items, tracking_params=tracking_params
        )
        for item in parsed.entries:
            if len(articles) >= articles_per_feed:
                break
            if not item.link:
                continue
            try:
                url = _drop_secret_params(normalise_url(item.link, tracking_params))
                page = fetcher.fetch(url, respect_robots=True)
                html = sanitise_html(page.content, limits=limits)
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
