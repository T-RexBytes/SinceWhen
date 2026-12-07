"""Safe fetching of untrusted feeds and pages (TRD §12, SEC-08, FR-LEG-06).

Everything the pipeline reads from the internet goes through here (docs/blocks/a1-collector.md):

- **HTTPS only.** A plain-`http` URL is refused, and so is a redirect to one. At most
  `max_redirects` redirects are followed, each hop re-checked.
- **Public targets only.** Local names and non-public IP literals are refused. The resolver must
  return only public addresses before each request. HTTPX resolves again when it connects, so
  DNS rebinding between the check and the connection remains possible.
- **Size cap.** The body is streamed and the read is aborted the moment it passes
  `max_response_bytes` (decoded bytes, so a compression bomb is stopped too). `Content-Length`
  is only a shortcut, never trusted.
- **Timeouts** from `fetch.yaml`: connect and read (per chunk), and `total_s`, a wall-clock
  limit for one whole `fetch()` (every redirect hop and the body, not the rate-limit wait). The
  read timeout alone would let a server that drips a byte at a time hold a connection for
  ever. A non-2xx status is an error.
- **Per-domain rate limit**: at least `per_domain_interval_s` between requests to one host,
  across threads. Time and sleeping are injected, so tests run instantly.
- **robots.txt** (`respect_robots=True`, the default) is fetched once per host per run, cached,
  and parsed per RFC 9309 (wildcards, `$`, longest match). A missing robots.txt allows
  everything; an unreachable one (5xx, network error, 401/403) is treated as disallow all.
  Feeds are fetched with `respect_robots=False` (the block doc: article pages need the check).
- **XML** is parsed only after `defusedxml` has refused DTDs, entity declarations and external
  references (`parse_feed`); feeds are then capped at `max_feed_items` entries.
- **URLs** kept from feeds go through `normalise_url`.

Every failure is a `SourceFetchError` (or a subclass), which the collector turns into "skip this
source, log, count it unreachable" (TRD §3.3). Nothing here judges content.
"""

import io
import ipaddress
import math
import re
import socket
import threading
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Self
from urllib.parse import SplitResult, quote, unquote, urljoin, urlsplit, urlunsplit

import feedparser
import httpx
from defusedxml.ElementTree import ParseError, fromstring

from pipeline.clock import Clock
from pipeline.config import FetchConfig
from pipeline.errors import SourceFetchError
from pipeline.log import Logger

if TYPE_CHECKING:  # pipeline.context imports the AI router, which imports this module's users
    from pipeline.context import RunContext

__all__ = [
    "DomainRateLimiter",
    "FeedEntry",
    "FetchDeadlineError",
    "FetchResponse",
    "HttpStatusError",
    "ParsedFeed",
    "RateLimitedFetchError",
    "RobotsDisallowedError",
    "RobotsRules",
    "SafeFetcher",
    "UnsafeXmlError",
    "check_xml_safe",
    "normalise_url",
    "parse_feed",
    "retry_after_seconds",
    "robots_token",
]

_REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
_LOCAL_SUFFIXES = (".localhost", ".local", ".internal", ".localdomain", ".lan", ".home.arpa")
_ACCEPT = "application/atom+xml, application/rss+xml, application/xml, text/xml, */*;q=0.5"


class UnsafeXmlError(SourceFetchError):
    """The XML has a DTD, entity declaration or external reference, or is not well-formed.

    The collector logs this as `unsafe_feed` (a1-collector.md, Failure handling).
    """


class FetchDeadlineError(SourceFetchError):
    """One fetch took longer than `timeouts.total_s` (a slow or dripping server)."""


class HttpStatusError(SourceFetchError):
    """The server answered with a non-2xx status."""

    def __init__(self, url: str, status: int, *, retry_after: str | None = None) -> None:
        super().__init__(f"HTTP {status} from {url}")
        self.status = status
        self.retry_after = retry_after


class RateLimitedFetchError(SourceFetchError):
    """An opted-in 429 retry was declined or also returned 429."""


def _rate_limited(parts: SplitResult) -> RateLimitedFetchError:
    """The reason for a host that answered 429 after our one retry: the host only.

    No path, query or port: a redirect target may carry a signed query string.
    """
    return RateLimitedFetchError(f"rate_limited: HTTP 429 from {parts.hostname or ''}")


class RobotsDisallowedError(SourceFetchError):
    """robots.txt does not allow this URL for our user agent (FR-LEG-06)."""


MAX_RETRY_AFTER_S = 3600.0


def retry_after_seconds(value: str | None) -> float | None:
    """`retry-after` as seconds; None if absent, not finite, negative; capped at 3600."""
    if value is None:
        return None
    try:
        seconds = float(value.strip())
    except ValueError:
        return None
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return min(seconds, MAX_RETRY_AFTER_S)


# ---- URL normalisation (TRD §3.5, §4.2, §12) -----------------------------------------------


def _is_tracking(name: str, patterns: list[str]) -> bool:
    name = name.lower()
    for pattern in patterns:
        pattern = pattern.lower()
        if name.startswith(pattern[:-1]) if pattern.endswith("*") else name == pattern:
            return True
    return False


def _host_is_local(host: str) -> bool:
    """True for hosts that must never be fetched: private IPs and local names (SSRF guard)."""
    host = host.rstrip(".").lower()
    if not host:
        return True
    try:
        return not _is_public_address(host)
    except ValueError:
        pass
    if host == "localhost" or host.endswith(_LOCAL_SUFFIXES) or "." not in host:
        return True
    # "2130706433", "0x7f.1" and the like are IP addresses to the resolver but not to `ipaddress`.
    last = host.rsplit(".", 1)[-1]
    return last.isdigit() or last.startswith("0x")


def _is_public_address(value: str) -> bool:
    address = ipaddress.ip_address(value)
    return (
        address.is_global
        and not address.is_multicast
        and not address.is_reserved
        and not (
            isinstance(address, ipaddress.IPv6Address)
            and (address.ipv4_mapped is not None or address.is_site_local)
        )
    )


def _resolve_addresses(host: str) -> list[str]:
    return [str(info[4][0]) for info in socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)]


def normalise_url(url: str, tracking_params: list[str]) -> str:
    """The canonical form of a link (TRD §4.2, §12; a1-collector.md "Item construction").

    Lowercase scheme and host, `http` upgraded to `https` (default ports dropped), fragment and
    credentials removed, tracking parameters (`fetch.yaml` `tracking_params`, a trailing `*`
    matches any suffix) removed, an empty path made `/`. Other parameters keep their order.

    Raises `ValueError` for anything that is not an `http(s)` link with a host, so callers keep
    only valid links (TRD §12).
    """
    parts = urlsplit(url.strip())
    if parts.scheme.lower() not in ("http", "https"):
        raise ValueError(f"not an http(s) link: {url!r}")
    try:
        host = (parts.hostname or "").rstrip(".").lower()
        port = parts.port
    except ValueError:
        raise ValueError(f"invalid host or port in {url!r}") from None
    if not host:
        raise ValueError(f"link has no host: {url!r}")
    try:
        host = host.encode("idna").decode("ascii")
    except UnicodeError:
        raise ValueError(f"invalid host name in {url!r}") from None
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    if port not in (None, 80, 443):
        host = f"{host}:{port}"
    query = "&".join(
        pair
        for pair in parts.query.split("&")
        if pair and not _is_tracking(unquote(pair.partition("=")[0]), tracking_params)
    )
    return urlunsplit(("https", host, parts.path or "/", query, ""))


# ---- Rate limit ----------------------------------------------------------------------------


class DomainRateLimiter:
    """At least `interval_s` between requests to the same host, even across threads.

    A caller reserves the next free slot for its host under a lock and then sleeps (outside the
    lock) until the slot starts, so threads for one host queue up and other hosts never wait.
    """

    def __init__(
        self, interval_s: float, clock: Clock, sleep: Callable[[float], None] = time.sleep
    ) -> None:
        self._interval = timedelta(seconds=interval_s)
        self._clock = clock
        self._sleep = sleep
        self._next_free: dict[str, datetime] = {}
        self._lock = threading.Lock()

    def wait(self, host: str, *, minimum_delay: float = 0) -> None:
        with self._lock:
            now = self._clock.now()
            start = max(now + timedelta(seconds=minimum_delay), self._next_free.get(host, now))
            self._next_free[host] = start + self._interval
        delay = (start - now).total_seconds()
        if delay > 0:
            self._sleep(delay)


# ---- robots.txt (RFC 9309) -----------------------------------------------------------------


def robots_token(user_agent: str) -> str:
    """The product token robots.txt groups are matched against: `SinceWhenBot/1.0 (...)` →
    `sincewhenbot`."""
    return user_agent.split("/", 1)[0].split()[0].lower()


# RFC 9309 §2.5: a crawler parses at least 500 KiB of robots.txt and may ignore the rest. The
# other caps keep a hostile file from costing more than a bounded amount of work.
_ROBOTS_MAX_BYTES = 500 * 1024
_ROBOTS_MAX_RULES_PER_GROUP = 500
_ROBOTS_MAX_PATTERN = 512
_ROBOTS_MAX_PATH = 2048
# Every cap fails closed: it can only make us fetch less, never more.


@dataclass(frozen=True)
class _Rule:
    allow: bool
    pattern: str  # `*` runs collapsed to one; no end anchor
    anchored: bool  # the pattern ended in `$`
    length: int


def _make_rule(allow: bool, path: str) -> _Rule | None:
    """The rule for one Allow/Disallow value. A pattern over the length cap is kept as its
    unanchored prefix if it is a Disallow (which blocks more) and dropped if it is an Allow
    (which would otherwise unblock more)."""
    anchored = path.endswith("$")
    body = path[:-1] if anchored else path
    if len(body) > _ROBOTS_MAX_PATTERN:
        if allow:
            return None
        body, anchored = body[:_ROBOTS_MAX_PATTERN], False
    body = re.sub(r"\*+", "*", body)
    return _Rule(allow, body, anchored, len(path))


def _glob_match(pattern: str, target: str, *, anchored: bool) -> bool:
    """True if `pattern` (`*` = any run of characters) matches the start of `target`, or all of
    it when `anchored`. Iterative two-pointer matching: no regex, so no exponential or
    polynomial-degree backtracking. The work is O(len(pattern) * len(target)); with the caps
    (pattern 512, target 2,048 characters) that is at most about a million steps per rule."""
    p_len, t_len = len(pattern), len(target)
    i = j = 0
    star = -1  # index in `pattern` of the last `*`
    mark = 0  # where in `target` that `*` currently stops absorbing
    while True:
        if i == p_len:
            if not anchored or j == t_len:
                return True
        elif pattern[i] == "*":
            star, mark = i, j
            i += 1
            continue
        elif j < t_len and pattern[i] == target[j]:
            i += 1
            j += 1
            continue
        # Mismatch: let the last `*` absorb one more character.
        if star < 0 or mark >= t_len:
            return False
        mark += 1
        i, j = star + 1, mark


class RobotsRules:
    """The rules of one robots.txt that apply to one user agent."""

    def __init__(
        self, rules: list[_Rule], *, disallow_all: bool = False, too_complex: bool = False
    ) -> None:
        self._rules = rules
        self._disallow_all = disallow_all
        # A group of ours had more than the rule cap: it is treated as `Disallow: /`.
        self.too_complex = too_complex

    @classmethod
    def allow_all(cls) -> Self:
        return cls([])

    @classmethod
    def disallow_everything(cls) -> Self:
        return cls([], disallow_all=True)

    @classmethod
    def parse(cls, text: str, token: str) -> Self:
        """The rules for `token` (a lowercase product token) from robots.txt `text`.

        Groups naming the token are used if any exist (several are merged), else the `*` group.
        """
        text = text[:_ROBOTS_MAX_BYTES]  # characters never outnumber bytes
        groups: list[tuple[list[str], list[_Rule]]] = []
        agents: list[str] = []
        rules: list[_Rule] = []
        overflowed: set[int] = set()  # id() of the rule lists of groups over the cap
        collecting_agents = False
        for raw in text.splitlines():
            line = raw.split("#", 1)[0].strip()
            key, sep, value = line.partition(":")
            if not sep:
                continue
            key, value = key.strip().lower(), value.strip()
            if key == "user-agent":
                if not collecting_agents:
                    agents, rules = [], []
                    groups.append((agents, rules))
                agents.append(value.lower())
                collecting_agents = True
            elif key in ("allow", "disallow"):
                collecting_agents = False
                # "Disallow:" with no value allows everything.
                if agents and value and id(rules) not in overflowed:
                    if len(rules) >= _ROBOTS_MAX_RULES_PER_GROUP:
                        # Too complex to trust: fetch nothing for this group.
                        overflowed.add(id(rules))
                        rules[:] = [_Rule(False, "/", False, 1)]
                        continue
                    path = quote(unquote(value), safe="/*$?&=:@!~'()+,;%-._")
                    rule = _make_rule(key == "allow", path)
                    if rule is not None:
                        rules.append(rule)
            else:
                collecting_agents = False
        named = [r for names, r in groups if token in names]
        chosen = named or [r for names, r in groups if "*" in names]
        return cls(
            [rule for group in chosen for rule in group],
            too_complex=any(id(group) in overflowed for group in chosen),
        )

    def allows(self, url: str) -> bool:
        if self._disallow_all:
            return False
        parts = urlsplit(url)
        target = quote(unquote(parts.path or "/"), safe="/*$?&=:@!~'()+,;%-._")
        if parts.query:
            target = f"{target}?{parts.query}"
        too_long = len(target) > _ROBOTS_MAX_PATH
        if too_long:  # bound the matching cost: look at the start only
            target = target[:_ROBOTS_MAX_PATH]
        best: _Rule | None = None
        for rule in self._rules:
            if too_long and rule.anchored:
                continue  # an end anchor cannot be decided from a prefix
            if _glob_match(rule.pattern, target, anchored=rule.anchored) and (
                best is None
                or rule.length > best.length
                or (rule.length == best.length and rule.allow)
            ):
                best = rule
        if best is None:
            return not too_long  # no decision within the prefix of a long path: disallowed
        return best.allow


# ---- Feeds ---------------------------------------------------------------------------------


@dataclass(frozen=True)
class FeedEntry:
    """One feed entry as read, not yet an Item: the collector normalises, strips HTML and caps
    lengths (a1-collector.md "Item construction")."""

    title: str
    link: str | None
    summary: str
    published_at: datetime | None
    # The entry's own category/section labels (`<category>`, `dc:subject`, Atom `category`).
    labels: tuple[str, ...] = ()


@dataclass(frozen=True)
class ParsedFeed:
    entries: list[FeedEntry]
    # Entries in the document beyond `max_feed_items` that were dropped.
    dropped: int = 0


def check_xml_safe(content: bytes) -> None:
    """Raise `UnsafeXmlError` unless `content` is well-formed XML without a DTD, entity
    declaration or external reference (TRD §12). Nothing is expanded: defusedxml refuses first.
    """
    try:
        fromstring(content, forbid_dtd=True)
    except ParseError as exc:
        raise UnsafeXmlError(f"feed is not well-formed XML: {exc}") from None
    except Exception as exc:  # defusedxml's DTD/entity/external-reference exceptions
        # These all derive from ValueError; anything else from the parser is also a rejection.
        raise UnsafeXmlError(f"unsafe XML rejected ({type(exc).__name__})") from None


def _entry_time(entry: feedparser.FeedParserDict) -> datetime | None:
    for key in ("published_parsed", "updated_parsed"):
        # Raw dict lookup: FeedParserDict.get() maps one key onto the other with a warning.
        parsed = dict.get(entry, key)
        if parsed:
            try:
                year, month, day, hour, minute, second = (int(v) for v in parsed[:6])
                return datetime(year, month, day, hour, minute, second, tzinfo=UTC)
            except (TypeError, ValueError, OverflowError):
                return None
    return None


def _entry_labels(entry: feedparser.FeedParserDict) -> tuple[str, ...]:
    labels: list[str] = []
    for tag in entry.get("tags") or []:
        for key in ("term", "label"):
            value = dict.get(tag, key)
            if isinstance(value, str) and value.strip() and value.strip() not in labels:
                labels.append(value.strip())
    return tuple(labels)


def parse_feed(content: bytes, *, max_items: int, tracking_params: list[str]) -> ParsedFeed:
    """Parse an RSS/Atom document that has passed `check_xml_safe`, keeping `max_items` entries.

    Links that are not `http(s)` are dropped (`link=None`); the rest are normalised.
    """
    check_xml_safe(content)
    # A file-like object, so feedparser never mistakes the content for a URL to download.
    document = feedparser.parse(io.BytesIO(content))
    raw_entries = list(document.entries)
    entries: list[FeedEntry] = []
    for entry in raw_entries[:max_items]:
        link: str | None = None
        if entry.get("link"):
            try:
                link = normalise_url(str(entry["link"]), tracking_params)
            except ValueError:
                link = None
        entries.append(
            FeedEntry(
                title=str(entry.get("title", "")),
                link=link,
                summary=str(entry.get("summary", "")),
                published_at=_entry_time(entry),
                labels=_entry_labels(entry),
            )
        )
    return ParsedFeed(entries=entries, dropped=max(0, len(raw_entries) - max_items))


# ---- The fetcher ---------------------------------------------------------------------------


@dataclass(frozen=True)
class FetchResponse:
    url: str  # the final URL, after redirects
    status: int
    content: bytes
    content_type: str | None
    redirects: int


def _split(url: str) -> SplitResult:
    """`urlsplit`, with a URL it cannot parse (`https://[x`, a fullwidth slash in the host) turned
    into a `SourceFetchError`: a publisher must not be able to raise anything else."""
    try:
        return urlsplit(url)
    except ValueError:
        raise SourceFetchError(f"refused malformed URL {url[:200]!r}") from None


def _require_safe_url(url: str) -> SplitResult:
    parts = _split(url)
    if parts.scheme.lower() != "https":
        raise SourceFetchError(f"refused non-HTTPS URL {url!r}")
    try:
        host = parts.hostname
        port = parts.port
    except ValueError:
        raise SourceFetchError(f"refused malformed URL {url!r}") from None
    if port not in (None, 443):
        raise SourceFetchError(f"refused URL with non-default port {port} {url!r}")
    if not host:
        raise SourceFetchError(f"refused URL without a host {url!r}")
    if parts.username is not None or parts.password is not None:
        raise SourceFetchError(f"refused URL with credentials {url!r}")
    if _host_is_local(host):
        raise SourceFetchError(f"refused private or local host {host!r}")
    return parts


class SafeFetcher:
    """GET over HTTPS with the safety rules in the module docstring. Thread-safe.

    Build one per run (`from_context`) so the robots.txt cache lives for the run (TRD §12).
    Tests can pass a `client` over `httpx.MockTransport`, a fake `resolver`, and a `sleep`
    that advances a `FrozenClock`.
    """

    def __init__(
        self,
        config: FetchConfig,
        *,
        clock: Clock,
        log: Logger,
        client: httpx.Client | None = None,
        resolver: Callable[[str], list[str]] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        self._config = config
        self._log = log
        self._monotonic = monotonic
        self._resolver = resolver if resolver is not None else _resolve_addresses
        self._token = robots_token(config.user_agent)
        self._limiter = DomainRateLimiter(config.per_domain_interval_s, clock, sleep)
        self._owns_client = client is None
        self._client = client if client is not None else self._make_client(config)
        self._robots: dict[str, RobotsRules] = {}
        self._robots_host_locks: dict[str, threading.Lock] = {}  # one robots load per host
        self._limited_hosts: set[str] = set()  # robots.txt ended 429 this run: fail fast
        self._robots_lock = threading.Lock()

    @classmethod
    def from_context(
        cls,
        ctx: "RunContext",
        *,
        client: httpx.Client | None = None,
        resolver: Callable[[str], list[str]] | None = None,
        sleep: Callable[[float], None] = time.sleep,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> Self:
        return cls(
            ctx.config.fetch,
            clock=ctx.clock,
            log=ctx.log,
            client=client,
            resolver=resolver,
            sleep=sleep,
            monotonic=monotonic,
        )

    @staticmethod
    def _make_client(config: FetchConfig) -> httpx.Client:
        timeouts = config.timeouts
        return httpx.Client(
            http2=True,
            follow_redirects=False,  # redirects are followed by hand, one checked hop at a time
            timeout=httpx.Timeout(
                connect=timeouts.connect_s,
                read=timeouts.read_s,
                write=timeouts.read_s,
                pool=timeouts.connect_s,
            ),
        )

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # -- public API --

    def fetch(
        self,
        url: str,
        *,
        respect_robots: bool = True,
        retry_429: Callable[[str | None], float | None] | None = None,
        check_redirect: Callable[[str], None] | None = None,
    ) -> FetchResponse:
        """GET `url` and return the capped body of the final 2xx response.

        With `respect_robots` (article pages), every hop must be allowed by its host's
        robots.txt, else `RobotsDisallowedError`. The whole call (all hops and the body) must end
        within `timeouts.total_s`, else `FetchDeadlineError`. Any other problem is a
        `SourceFetchError`. If supplied, `retry_429` gets Retry-After and returns a delay for
        one retry of that request, or None to fail. `check_redirect` may reject a redirect.
        """
        current = url
        deadline = self._monotonic() + self._config.timeouts.total_s
        for hop in range(self._config.max_redirects + 1):
            parts = _require_safe_url(current)
            self._raise_if_limited(parts)
            if respect_robots and not self._robots_for(parts, retry_429).allows(current):
                self._log.info("fetch.robots_disallowed", host=parts.netloc.lower())
                raise RobotsDisallowedError(f"robots.txt disallows {current}")
            delay: float | None = None
            while True:
                waiting_from = self._monotonic()
                self._limiter.wait(parts.netloc.lower(), minimum_delay=delay or 0)
                # Our own politeness is not the server's time.
                deadline += self._monotonic() - waiting_from
                try:
                    target = self._request(current, hop, deadline)
                    break
                except HttpStatusError as exc:
                    if exc.status != 429 or retry_429 is None:
                        raise
                    delay = retry_429(exc.retry_after) if delay is None else None
                    if delay is None:
                        raise _rate_limited(parts) from None
            if isinstance(target, FetchResponse):
                return target
            if check_redirect is not None:
                check_redirect(target)
            current = target
        raise SourceFetchError(f"more than {self._config.max_redirects} redirects from {url}")

    def fetch_feed(
        self,
        url: str,
        *,
        retry_429: Callable[[str | None], float | None] | None = None,
        check_redirect: Callable[[str], None] | None = None,
    ) -> ParsedFeed:
        """Fetch and parse an RSS/Atom feed (no robots check: feeds are for machines)."""
        response = self.fetch(
            url, respect_robots=False, retry_429=retry_429, check_redirect=check_redirect
        )
        return parse_feed(
            response.content,
            max_items=self._config.max_feed_items,
            tracking_params=self._config.tracking_params,
        )

    # -- internals --

    def _remaining(self, url: str, deadline: float) -> float:
        remaining = deadline - self._monotonic()
        if remaining <= 0:
            raise FetchDeadlineError(
                f"fetching {url} took longer than {self._config.timeouts.total_s:g} s"
            )
        return remaining

    def _request(self, url: str, hop: int, deadline: float) -> "FetchResponse | str":
        """One request: the response, or the absolute URL to redirect to."""
        self._remaining(url, deadline)
        try:
            target = httpx.URL(url)
        except (httpx.InvalidURL, ValueError):
            raise SourceFetchError(f"refused malformed URL {url!r}") from None
        host = target.raw_host.decode("ascii")
        try:
            addresses = self._resolver(host)
            public = all(_is_public_address(address) for address in addresses)
        except (OSError, ValueError):
            raise SourceFetchError(f"DNS resolution failed for {host!r}") from None
        if not addresses:
            raise SourceFetchError(f"DNS resolution failed for {host!r}")
        if not public:
            raise SourceFetchError(f"refused non-public DNS address for {host!r}")
        headers = {"User-Agent": self._config.user_agent, "Accept": _ACCEPT}
        # No single wait may outlast what is left of the whole fetch's time.
        remaining = self._remaining(url, deadline)
        timeouts = self._config.timeouts
        timeout = httpx.Timeout(
            connect=min(timeouts.connect_s, remaining),
            read=min(timeouts.read_s, remaining),
            write=min(timeouts.read_s, remaining),
            pool=min(timeouts.connect_s, remaining),
        )
        try:
            with self._client.stream(
                "GET", target, headers=headers, timeout=timeout, follow_redirects=False
            ) as response:
                if response.status_code in _REDIRECT_STATUSES:
                    return self._redirect_target(url, response)
                if not response.is_success:
                    raise HttpStatusError(
                        url, response.status_code, retry_after=response.headers.get("retry-after")
                    )
                declared = response.headers.get("content-length", "")
                if declared.isdigit() and int(declared) > self._config.max_response_bytes:
                    raise SourceFetchError(f"response from {url} declares {declared} bytes")
                return FetchResponse(
                    url=url,
                    status=response.status_code,
                    content=self._read_capped(url, response.iter_bytes(), deadline),
                    content_type=response.headers.get("content-type"),
                    redirects=hop,
                )
        except httpx.HTTPError as exc:
            # Timeouts, connection and protocol errors, and bodies that fail mid-stream.
            raise SourceFetchError(f"{type(exc).__name__} fetching {url}") from exc

    def _redirect_target(self, url: str, response: httpx.Response) -> str:
        location = response.headers.get("location")
        if not location:
            raise SourceFetchError(f"redirect without Location from {url}")
        try:
            target: str = urljoin(url, location)
        except ValueError:
            raise SourceFetchError(f"refused malformed redirect from {url}") from None
        if _split(target).scheme.lower() != "https":
            raise SourceFetchError(f"refused redirect to non-HTTPS URL {target!r} from {url}")
        return target

    def _read_capped(self, url: str, chunks: Iterator[bytes], deadline: float) -> bytes:
        cap = self._config.max_response_bytes
        body = bytearray()
        for chunk in chunks:
            body += chunk
            if len(body) > cap:
                raise SourceFetchError(f"response from {url} is over the {cap}-byte cap")
            self._remaining(url, deadline)
        return bytes(body)

    def _raise_if_limited(self, parts: SplitResult) -> None:
        """Fail at once, with no request and no wait, for a host whose robots.txt was 429'd."""
        with self._robots_lock:
            limited = parts.netloc.lower() in self._limited_hosts
        if limited:
            raise _rate_limited(parts)

    def _robots_for(
        self, parts: SplitResult, retry_429: Callable[[str | None], float | None] | None
    ) -> RobotsRules:
        """The cached robots.txt rules for a host, fetched once per run (per-host lock)."""
        host = parts.netloc.lower()
        with self._robots_lock:
            host_lock = self._robots_host_locks.setdefault(host, threading.Lock())
        with host_lock:  # a second seed on this host waits here, then reads the result
            with self._robots_lock:
                cached = self._robots.get(host)
            if cached is not None:
                return cached
            self._raise_if_limited(parts)
            rules = self._load_robots(host, retry_429)
            with self._robots_lock:
                return self._robots.setdefault(host, rules)

    def _load_robots(
        self, host: str, retry_429: Callable[[str | None], float | None] | None
    ) -> RobotsRules:
        try:
            response = self.fetch(
                f"https://{host}/robots.txt", respect_robots=False, retry_429=retry_429
            )
        except RateLimitedFetchError:
            with self._robots_lock:
                self._limited_hosts.add(host)
            raise
        except HttpStatusError as exc:
            if 400 <= exc.status < 500 and exc.status not in (401, 403, 429):
                # No robots.txt: the site sets no rules (RFC 9309 §2.3.1.3).
                self._log.debug("fetch.robots", host=host, status=exc.status, rules="none")
                return RobotsRules.allow_all()
            return self._robots_unavailable(host, exc)
        except SourceFetchError as exc:
            return self._robots_unavailable(host, exc)
        self._log.debug("fetch.robots", host=host, status=response.status)
        rules = RobotsRules.parse(
            response.content[:_ROBOTS_MAX_BYTES].decode("utf-8", errors="replace"), self._token
        )
        if rules.too_complex:
            self._log.warn(
                "fetch.robots_too_complex",
                f"robots.txt has more than {_ROBOTS_MAX_RULES_PER_GROUP} rules in a group; "
                "treating that group as Disallow: /",
                host=host,
            )
        return rules

    def _robots_unavailable(self, host: str, exc: SourceFetchError) -> RobotsRules:
        # Unreachable or forbidden: assume the worst and fetch nothing from this host.
        self._log.warn("fetch.robots_unavailable", str(exc), host=host)
        return RobotsRules.disallow_everything()
