"""Source Steward: setup and weekly registry maintenance (docs/blocks/source-steward.md).

This module holds **setup mode** (T-M1-06, FR-STW-01): build the first Source Registry from
`config/seed_sources.yaml`.

1. For each seed source, find its feed: the `<link rel="alternate">` feed links on the homepage
   first, then the common addresses from `steward.yaml` (`/feed`, `/rss`, `/feeds/all`).
2. Test each candidate: fetch (through `SafeFetcher`), parse, count items and recent items. The
   first feed with enough recent items is recorded as `feed_url`; a source with none is recorded
   as failed (`feed_url` null, `health.fail_streak` 1, the reason logged), never guessed.
3. Owner groups marked *confirm* are **not** confirmed here: that needs `judge_source` (AI,
   M2). Each keeps the outlet's own name as its owner group and is logged as a warning.
4. Check the registry (FR-STW-03) and write it through the store access layer
   (validate-then-swap). A rejected registry is not written; a current one stays.

Setup writes the registry with `RegistryStore.write()` and never needs a prior read to succeed,
so it works on a fresh `data` branch where `registry/sources.json` does not exist yet. (A normal
build's `recover_all()` still treats a missing registry as corrupt.)

A source is *working* when its `health.fail_streak` is 0 and, for `kind: rss`, it has a
`feed_url`. Only working evidence sources count towards a section's three owner groups and
towards the shrink limit; failed sources stay in the registry so the weekly Steward can retry or
remove them.
"""

import argparse
import sys
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from typing import Literal
from urllib.parse import urljoin, urlsplit, urlunsplit

from pipeline.clock import Clock, SystemClock
from pipeline.config import (
    MIN_EVIDENCE_OWNER_GROUPS,
    SECTION_ORDER,
    Config,
    SeedSource,
    StewardConfig,
    load_config,
)
from pipeline.errors import ConfigError, SourceFetchError, StoreCorrupt
from pipeline.errors import ValidationError as PipelineValidationError
from pipeline.fetch import SafeFetcher
from pipeline.log import Logger
from pipeline.schemas import Registry, Source, SourceHealth
from pipeline.stores import RegistryStore, Stores

__all__ = [
    "FeedProbe",
    "SetupResult",
    "SourceOutcome",
    "add_parser",
    "build_registry",
    "check_registry",
    "discover_feed_links",
    "guess_feed_urls",
    "is_working",
    "probe_feed",
    "run_cli",
    "run_setup",
    "section_owner_groups",
]

_FEED_TYPES = frozenset({"application/rss+xml", "application/atom+xml", "application/rdf+xml"})
_MAX_PAGE_LINKS = 20
_REASON_MAX = 200  # Source.reason_accepted
_PROBLEM_MAX = 160


# ---- Feed discovery ------------------------------------------------------------------------


class _FeedLinks(HTMLParser):
    """Collects `<link rel="alternate" type="application/rss+xml|atom+xml|rdf+xml" href=...>`."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []  # (href, title)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "link" or len(self.links) >= _MAX_PAGE_LINKS:
            return
        values = {name.lower(): (value or "") for name, value in attrs}
        kind = values.get("type", "").split(";")[0].strip().lower()
        if "alternate" in values.get("rel", "").lower().split() and kind in _FEED_TYPES:
            href = values.get("href", "").strip()
            if href:
                self.links.append((href, values.get("title", "")))


def _https(url: str) -> str | None:
    """`url` as an https URL without a fragment, or None if it cannot be one."""
    if any(c.isspace() for c in url):
        return None
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return None
    return urlunsplit(("https", parts.netloc, parts.path, parts.query, ""))


def discover_feed_links(html: bytes, base_url: str) -> list[str]:
    """Feed addresses a page advertises, in page order, comment feeds last, no duplicates.

    Relative links resolve against `base_url`; `http` links are upgraded to https (the fetcher
    refuses plain http) and a link that is not a web address is ignored.
    """
    parser = _FeedLinks()
    parser.feed(html.decode("utf-8", errors="replace"))
    parser.close()
    found: list[tuple[bool, int, str]] = []
    seen: set[str] = set()
    for position, (href, title) in enumerate(parser.links):
        url = _https(urljoin(base_url, href))
        if url is None or url in seen:
            continue
        seen.add(url)
        is_comments = "comment" in url.lower() or "comment" in title.lower()
        found.append((is_comments, position, url))
    return [url for _, _, url in sorted(found)]


def guess_feed_urls(homepage: str, paths: Sequence[str]) -> list[str]:
    """The common feed addresses for a homepage: under its own path, then at the site root."""
    parts = urlsplit(homepage)
    prefix = parts.path.rstrip("/")
    bases = [prefix, ""] if prefix else [""]
    urls: list[str] = []
    for base in bases:
        for path in paths:
            urls.append(urlunsplit(("https", parts.netloc, base + path, "", "")))
    return urls


# ---- Testing a feed ------------------------------------------------------------------------


@dataclass(frozen=True)
class FeedProbe:
    """The result of fetching and parsing one feed."""

    url: str
    items: int
    recent: int
    newest: datetime | None


def probe_feed(fetcher: SafeFetcher, url: str, *, now: datetime, recent_days: int) -> FeedProbe:
    """Fetch and parse one feed; count its items and those dated in the last `recent_days`.

    Raises `SourceFetchError` (including `UnsafeXmlError`) when it cannot be fetched or parsed.
    """
    parsed = fetcher.fetch_feed(url)
    since = now - timedelta(days=recent_days)
    dates = [e.published_at for e in parsed.entries if e.published_at is not None]
    return FeedProbe(
        url=url,
        items=len(parsed.entries),
        recent=sum(1 for d in dates if d >= since),
        newest=max(dates, default=None),
    )


@dataclass(frozen=True)
class SourceOutcome:
    """What setup found for one seed source."""

    seed: SeedSource
    status: Literal["ok", "failed"]
    feed: FeedProbe | None = None
    # Why attempts failed (kept when a later one worked), one short line each: a log value
    # over 500 characters is replaced by a digest.
    problems: tuple[str, ...] = ()
    tried: tuple[str, ...] = ()

    @property
    def reason(self) -> str:
        return "; ".join(self.problems)


def _discover(
    fetcher: SafeFetcher, seed: SeedSource, cfg: StewardConfig, now: datetime
) -> SourceOutcome:
    """Find a working feed for an `rss` seed: its `feed_hint`, homepage links, the common paths."""
    homepages = [seed.homepage, *seed.extra_homepages]
    tried: list[str] = []
    problems: list[str] = []

    def note(text: str) -> None:
        problems.append(_clip(text, _PROBLEM_MAX))

    def attempt(url: str) -> FeedProbe | None:
        if url in tried or len(tried) >= cfg.max_feed_candidates:
            return None
        tried.append(url)
        try:
            probe = probe_feed(fetcher, url, now=now, recent_days=cfg.recent_days)
        except SourceFetchError as exc:
            note(f"{url}: {exc}")
            return None
        if probe.recent < cfg.min_recent_items:
            note(f"{url}: {probe.items} items, {probe.recent} in the last {cfg.recent_days} days")
            return None
        return probe

    def found(probe: FeedProbe) -> SourceOutcome:
        return SourceOutcome(seed, "ok", probe, problems=tuple(problems), tried=tuple(tried))

    # Stage 0: the feed address the seed list already knows (checked by hand).
    if seed.feed_hint is not None and (probe := attempt(seed.feed_hint)) is not None:
        return found(probe)
    # Stage 1: feed links the homepage advertises.
    for homepage in homepages:
        try:
            page = fetcher.fetch(homepage)  # robots.txt is respected for pages
        except SourceFetchError as exc:
            note(f"homepage {homepage}: {exc}")
            continue
        for url in discover_feed_links(page.content, page.url):
            if (probe := attempt(url)) is not None:
                return found(probe)
    # Stage 2: the common feed addresses.
    for homepage in homepages:
        for url in guess_feed_urls(homepage, cfg.feed_paths):
            if (probe := attempt(url)) is not None:
                return found(probe)
    return SourceOutcome(
        seed, "failed", problems=tuple(problems) or ("no feed address found",), tried=tuple(tried)
    )


def _check_listing(fetcher: SafeFetcher, seed: SeedSource) -> SourceOutcome:
    """`api` and `page` sources have no feed: only check that their homepage answers."""
    try:
        fetcher.fetch(seed.homepage)
    except SourceFetchError as exc:
        problem = _clip(f"homepage {seed.homepage}: {exc}", _PROBLEM_MAX)
        return SourceOutcome(seed, "failed", problems=(problem,))
    return SourceOutcome(seed, "ok")


def _outcome(
    fetcher: SafeFetcher,
    seed: SeedSource,
    cfg: StewardConfig,
    now: datetime,
    log: Logger,
    stop: Callable[[], bool] = lambda: False,
) -> SourceOutcome:
    if stop():
        return SourceOutcome(seed, "failed", problems=("not tried: setup time budget used up",))
    try:
        if seed.kind == "rss":
            outcome = _discover(fetcher, seed, cfg, now)
        else:
            outcome = _check_listing(fetcher, seed)
    except Exception as exc:  # never fatal: the source is recorded as failed (TRD §3.1)
        # SinceWhenError is the expected case; anything else (a hostile URL that trips the
        # standard library, say) must not stop the other sources either.
        log.exception("steward.source_error", exc, level="warn", id=seed.id)
        problem = _clip(f"{type(exc).__name__}: {exc}", _PROBLEM_MAX)
        outcome = SourceOutcome(seed, "failed", problems=(problem,))
    feed = outcome.feed
    log.log(
        "info" if outcome.status == "ok" else "warn",
        "steward.source",
        id=seed.id,
        status=outcome.status,
        feed_url=feed.url if feed else None,
        items=feed.items if feed else 0,
        recent=feed.recent if feed else 0,
        tried=list(outcome.tried),
        problems=list(outcome.problems),
    )
    return outcome


# ---- The registry --------------------------------------------------------------------------


def _clip(text: str, limit: int = _REASON_MAX) -> str:
    return text if len(text) <= limit else text[: limit - 3] + "..."


def _source(outcome: SourceOutcome, now: datetime) -> Source:
    seed = outcome.seed
    ok = outcome.status == "ok"
    feed = outcome.feed
    tier = f", tier {seed.tier}" if seed.tier is not None else ""
    head = f"Starting list: {seed.role} {seed.category}{tier}."
    if not ok:
        reason = f"{head} No working feed at setup: {outcome.reason}"
    elif feed is not None:
        reason = f"{head} Feed tested at setup: {feed.recent} recent items."
    else:
        reason = f"{head} Read as {seed.kind}, not a feed; homepage reachable at setup."
    return Source(
        id=seed.id,
        name=seed.name,
        homepage=seed.homepage,
        feed_url=feed.url if feed is not None else None,
        kind=seed.kind,
        role=seed.role,
        category=seed.category,
        sections=list(seed.sections),
        owner_group=seed.owner_group,
        tier=seed.tier,
        paywalled=seed.paywalled,
        language=seed.language,
        reason_accepted=_clip(reason),
        added_at=now,
        health=SourceHealth(
            last_ok=now if ok else None,
            fail_streak=0 if ok else 1,
            items_7d=feed.recent if feed is not None else 0,
            corroboration_rate=0,
        ),
    )


def build_registry(outcomes: Sequence[SourceOutcome], now: datetime) -> Registry:
    """The registry for these outcomes, in seed order."""
    return Registry(schema_version=1, sources=[_source(outcome, now) for outcome in outcomes])


def is_working(source: Source) -> bool:
    """Not failing and, for a feed source, with a feed to read."""
    return source.health.fail_streak == 0 and (source.kind != "rss" or source.feed_url is not None)


def section_owner_groups(registry: Registry) -> dict[str, set[str]]:
    """Per section, the owner groups of its working evidence sources."""
    groups: dict[str, set[str]] = {section: set() for section in SECTION_ORDER}
    for source in registry.sources:
        if source.role == "evidence" and is_working(source):
            for section in source.sections:
                groups[section].add(source.owner_group)
    return groups


def _evidence_count(registry: Registry) -> int:
    return sum(1 for s in registry.sources if s.role == "evidence" and is_working(s))


def check_registry(new: Registry, current: Registry | None, cfg: StewardConfig) -> list[str]:
    """The reasons to reject `new` (FR-STW-03); empty when it is acceptable.

    The schema (one role, an evidence tier, company blogs never evidence, English only:
    FR-SRC-01/03/06) holds for any `Registry` that exists. Checked here: every section has
    working evidence from at least three owner groups, and the evidence count has not shrunk
    by more than `max_evidence_shrink` against `current`.
    """
    problems = [
        f"section {section!r} has evidence from {len(groups)} owner group(s); "
        f"at least {MIN_EVIDENCE_OWNER_GROUPS} are required"
        for section, groups in section_owner_groups(new).items()
        if len(groups) < MIN_EVIDENCE_OWNER_GROUPS
    ]
    if current is not None:
        before, after = _evidence_count(current), _evidence_count(new)
        if before and after < before * (1 - cfg.max_evidence_shrink):
            problems.append(
                f"evidence sources shrank from {before} to {after}, more than "
                f"{cfg.max_evidence_shrink:.0%}"
            )
    return problems


# ---- Setup mode ----------------------------------------------------------------------------


@dataclass(frozen=True)
class SetupResult:
    registry: Registry
    outcomes: tuple[SourceOutcome, ...]
    problems: tuple[str, ...] = ()

    @property
    def accepted(self) -> bool:
        return not self.problems

    @property
    def failed(self) -> list[SourceOutcome]:
        return [o for o in self.outcomes if o.status == "failed"]

    @property
    def evidence_by_section(self) -> dict[str, int]:
        return {s: len(g) for s, g in section_owner_groups(self.registry).items()}


def run_setup(
    config: Config,
    store: RegistryStore,
    fetcher: SafeFetcher,
    *,
    clock: Clock,
    log: Logger,
    deadline: datetime | None = None,
) -> SetupResult:
    """Build the registry from the seed list and write it if it passes the checks (FR-STW-01).

    Never raises for a source that cannot be fetched. Works when no registry exists yet. A
    registry that fails a check, or that the store refuses, is not written and the current one
    (if any) stays in use; the reasons are in `SetupResult.problems`.
    """
    log = log.bind(block="steward")
    now = clock.now()
    cfg = config.steward
    seeds = [seed for seed in config.seed_sources.sources if seed.enabled]
    for seed in config.seed_sources.sources:
        if not seed.enabled:
            log.info("steward.source_disabled", id=seed.id, reason=seed.disabled_reason)
    log.info("steward.start", mode="setup", sources=len(seeds))

    try:
        current: Registry | None = store.read()
    except StoreCorrupt as exc:
        # First run (nothing there) or an unrecoverable registry: nothing to compare with.
        current = None
        if store.exists():
            log.warn("steward.registry_unreadable", str(exc))

    with ThreadPoolExecutor(max_workers=config.fetch.max_parallel_sources) as pool:

        def over() -> bool:
            return deadline is not None and clock.now() >= deadline

        outcomes = tuple(pool.map(lambda seed: _outcome(fetcher, seed, cfg, now, log, over), seeds))

    for seed in seeds:
        if seed.confirm_owner:
            log.warn(
                "steward.owner_unconfirmed",
                f"owner group of {seed.id} not confirmed (judge_source needs AI, M2); "
                f"keeping {seed.owner_group!r}",
                id=seed.id,
                owner_group=seed.owner_group,
            )

    registry = build_registry(outcomes, now)
    problems = check_registry(registry, current, cfg)
    if not problems:
        try:
            store.write(registry)
        except PipelineValidationError as exc:
            problems.append(str(exc))
    result = SetupResult(registry, outcomes, tuple(problems))
    log.log(
        "info" if result.accepted else "error",
        "steward.end",
        mode="setup",
        added=len(registry.sources),
        removed=0,
        demoted=0,
        rejected_candidates=0,
        registry_accepted=result.accepted,
        failed=[o.seed.id for o in result.failed],
        evidence_by_section=result.evidence_by_section,
        problems=problems,
    )
    return result


# ---- CLI -----------------------------------------------------------------------------------


def add_parser(commands: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    parser = commands.add_parser(
        "steward", help="maintain the Source Registry (setup builds the first one)"
    )
    parser.add_argument("--mode", choices=["setup", "weekly"], required=True)
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data"),
        help="folder holding the stores (the data branch checkout); default ./data",
    )


def _summary(result: SetupResult) -> str:
    lines = [
        f"registry {'written' if result.accepted else 'REJECTED, nothing written'}: "
        f"{len(result.registry.sources)} sources, {len(result.failed)} failed"
    ]
    lines += [f"  evidence owner groups, {s}: {n}" for s, n in result.evidence_by_section.items()]
    lines += [f"  failed {o.seed.id}: {o.reason}" for o in result.failed]
    lines += [f"  problem: {p}" for p in result.problems]
    return "\n".join(lines)


def run_cli(args: argparse.Namespace) -> int:
    """`python -m pipeline steward --mode setup`. Exit 0 if the registry was written."""
    if args.mode != "setup":
        print("steward weekly mode is not implemented yet (T-M5-04)", file=sys.stderr)
        return 2
    try:
        config = load_config()
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    clock = SystemClock()
    log = Logger(clock, stream=sys.stderr)
    stores = Stores.open(args.data_dir, config)
    with SafeFetcher(config.fetch, clock=clock, log=log) as fetcher:
        result = run_setup(config, stores.registry, fetcher, clock=clock, log=log)
    print(_summary(result))
    return 0 if result.accepted else 1
