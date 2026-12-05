"""Stage `collect`: the Steward's setup run, then A1 -> A2 -> A3 live on real feeds (T-M2-20).

Everything happens in a throw-away copy of `fixtures/stores/empty`, so nothing is pushed or
committed. The Steward's setup run builds the registry there (`run_setup`); A1 reads it, A2 gates
the items and A3 groups them. This is a dry run with no AI: the context's router raises on any
call and is counted, and what WOULD call AI is reported instead (A2's `gate_unsure` items and
A3's doubtful groups). Every fetch rule holds (`SafeFetcher`: HTTPS only, size cap, per-domain
rate limit, robots.txt).

Each step's wall time is shown against its step budget in `budget.yaml` (A1, A2, A3). The Steward
setup run has no step in `budget.yaml`, so the harness's own limit is used for it.
"""

import io
import json
import re
import shutil
import tempfile
from collections import Counter
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from math import ceil
from pathlib import Path
from typing import Final

from pipeline.agents.a1_collector import CollectResult, collect
from pipeline.agents.a2_gatekeeper import GateResult, gate
from pipeline.agents.a3_grouper import GroupResult, group
from pipeline.ai.router import RunOutcome
from pipeline.clock import edition_key_at
from pipeline.config import Config
from pipeline.context import RunContext
from pipeline.errors import ProviderError
from pipeline.fetch import SafeFetcher
from pipeline.local_models import (
    CachedEmbedder,
    CachedEntityExtractor,
    Embedder,
    EntityExtractor,
    MemoryCache,
    SentenceTransformerEmbedder,
    SpacyEntityExtractor,
    model_cache_dir,
)
from pipeline.log import Logger
from pipeline.schemas import Item, Registry
from pipeline.smoke.common import SmokeEnv
from pipeline.smoke.report import Check, StageReport, title
from pipeline.steward.steward import SetupResult, run_setup
from pipeline.stores import Stores

__all__ = ["CollectDeps", "LogTap", "RaisingRouter", "default_deps", "run_collect_stage"]

SAMPLES: Final = 5  # sample titles per section
DETAIL_CHARS: Final = 160  # a failure detail written to a report


class RaisingRouter:
    """The router of this dry run: any AI call is counted and refused."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def run(
        self,
        job: str,
        vars: Mapping[str, str],
        *,
        deadline: datetime | None = None,
        exclude_providers: Collection[str] | None = None,
        exclude_makers: Collection[str] | None = None,
    ) -> RunOutcome:
        self.calls.append(job)
        raise ProviderError(f"AI is not available in the smoke collect stage (job {job})")


class LogTap(io.StringIO):
    """A log stream that counts events by name and keeps nothing else (lines are not stored)."""

    def __init__(self) -> None:
        super().__init__()
        self.events: Counter[str] = Counter()

    def write(self, text: str, /) -> int:
        for line in text.splitlines():
            try:
                event = json.loads(line).get("event")
            except ValueError:
                continue
            if isinstance(event, str):
                self.events[event] += 1
        return len(text)


@dataclass
class CollectDeps:
    """What the stage builds its inputs from; tests replace the network and the models."""

    fetcher: Callable[[Config, SmokeEnv, Logger], SafeFetcher]
    embedder: Callable[[Config], Embedder]
    extractor: Callable[[Config], EntityExtractor]
    empty_stores: Path
    setup: Callable[..., SetupResult] = run_setup
    workdir: Path | None = None


def default_deps(empty_stores: Path) -> CollectDeps:
    def fetcher(config: Config, env: SmokeEnv, log: Logger) -> SafeFetcher:
        return SafeFetcher(config.fetch, clock=env.clock, log=log)

    def embedder(config: Config) -> Embedder:
        cache_dir = model_cache_dir()
        return CachedEmbedder(SentenceTransformerEmbedder(config.models, cache_dir), MemoryCache())

    def extractor(config: Config) -> EntityExtractor:
        return CachedEntityExtractor(SpacyEntityExtractor(config.models), MemoryCache())

    return CollectDeps(fetcher, embedder, extractor, empty_stores)


# The Steward's note for a feed that was fetched and parsed but had too few recent items:
# "<url>: 10 items, 0 in the last 7 days" (steward._discover). That feed is reachable, so it is
# `no_recent_items` even when other candidate addresses of the same source gave a 404.
_NO_RECENT: Final = re.compile(r"\b\d+ items?, \d+ in the last \d+ days?\b")


def classify_reason(text: str) -> str:
    """A short class for a failure message, so failures can be counted by reason."""
    lowered = text.lower()
    if _NO_RECENT.search(lowered):
        return "no_recent_items"
    for needle, label in (
        ("not tried", "not_tried"),
        ("robots", "robots"),
        ("timed out", "timeout"),
        ("timeout", "timeout"),
        ("deadline", "timeout"),
        ("unsafe", "unsafe_xml"),
        ("dtd", "unsafe_xml"),
        ("not well-formed", "parse_error"),
        ("no recent", "no_recent_items"),
        ("no feed", "no_feed_found"),
        ("over the", "too_large"),
    ):
        if needle in lowered:
            return label
    http = [w for w in lowered.replace(",", " ").split() if w.isdigit() and len(w) == 3]
    if "http" in lowered and http:
        return f"http_{http[0]}"
    return "other"


def _sections_of(item: Item, registry: Registry) -> list[str]:
    if item.section_hints:
        return list(item.section_hints)
    for source in registry.sources:
        if source.id == item.source_id:
            return list(source.sections)
    return []


def _per_section(items: list[Item], registry: Registry) -> dict[str, int]:
    count: Counter[str] = Counter()
    for item in items:
        for section in _sections_of(item, registry):
            count[section] += 1
    return dict(count)


@dataclass
class _Timing:
    name: str
    seconds: float
    budget_s: float

    @property
    def over(self) -> bool:
        return self.seconds > self.budget_s

    def text(self) -> str:
        return f"{self.seconds:.1f} s of {self.budget_s:.0f} s budget"


@dataclass
class _State:
    env: SmokeEnv
    report: StageReport
    timings: list[_Timing] = field(default_factory=list)

    def add(self, check: Check) -> None:
        self.report.checks.append(check)


def _fail(name: str, exc: BaseException, env: SmokeEnv) -> Check:
    return Check(name, "FAIL", f"{type(exc).__name__}: {env.sanitizer.text(str(exc))[:300]}")


def run_collect_stage(env: SmokeEnv, deps: CollectDeps, *, deadline: datetime) -> StageReport:
    started = env.monotonic()
    report = StageReport("collect", 0.0)
    state = _State(env, report)
    tap = LogTap()
    log = Logger(env.clock, block="smoke", stream=tap, redactor=env.sanitizer.redactor)
    router = RaisingRouter()
    config = env.config
    base = Path(tempfile.mkdtemp(prefix="smoke-", dir=deps.workdir))
    try:
        data = base / "data"
        shutil.copytree(deps.empty_stores, data)
        stores = Stores.open(data, config)
        key = edition_key_at(env.clock.now())
        ctx = RunContext.create(
            key,
            config=config,
            stores=stores,
            ai=router,
            clock=env.clock,
            deadline=deadline,
            dry_run=True,
            no_ai=True,
            environ=env.environ,
            log_stream=tap,
        )
        report.data["edition_key"] = key
        with deps.fetcher(config, env, log) as fetcher:
            registry = _steward(state, deps, stores, fetcher, log)
            if registry is None:
                registry = Registry(schema_version=1, sources=[])
            collected = _a1(state, ctx, registry, fetcher)
        gated = _a2(state, deps, ctx, registry, collected)
        _a3(state, deps, ctx, registry, gated)
        calls = router.calls
        state.add(
            Check(
                "no AI call made",
                "PASS" if not calls else "FAIL",
                "the dry run made no AI call" if not calls else f"AI was called for {calls}",
            )
        )
        report.data["log_events"] = {
            k: v for k, v in sorted(tap.events.items()) if k.startswith(("fetch.", "collect.s"))
        }
        report.data["robots_refusals"] = _robots(report.data, tap)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    report.data["timings"] = [
        {"step": t.name, "seconds": round(t.seconds, 2), "budget_s": t.budget_s, "over": t.over}
        for t in state.timings
    ]
    report.notes = _notes(report)
    report.seconds = env.monotonic() - started
    return report


# ---- steps ----------------------------------------------------------------------------------


def _steward(
    state: _State, deps: CollectDeps, stores: Stores, fetcher: SafeFetcher, log: Logger
) -> Registry | None:
    env = state.env
    config = env.config
    name = "steward setup: registry built from the seed list"
    budget_s = config.budget.smoke.steward_setup_min * 60
    deadline = env.clock.now() + timedelta(seconds=budget_s)
    started = env.monotonic()
    try:
        result: SetupResult = deps.setup(
            config, stores.registry, fetcher, clock=env.clock, log=log, deadline=deadline
        )
    except Exception as exc:
        state.timings.append(_Timing("steward_setup", env.monotonic() - started, budget_s))
        state.add(_fail(name, exc, env))
        return None
    timing = _Timing("steward_setup", env.monotonic() - started, budget_s)
    state.timings.append(timing)
    seeds = [s for s in config.seed_sources.sources if s.enabled]
    failed_ids = {o.seed.id for o in result.failed}
    kinds: dict[str, dict[str, int]] = {}
    for seed in seeds:
        row = kinds.setdefault(seed.kind, {"tried": 0, "working": 0})
        row["tried"] += 1
        row["working"] += seed.id not in failed_ids
    reasons = Counter(classify_reason(o.reason) for o in result.failed)
    problems = [env.sanitizer.text(p)[:DETAIL_CHARS] for p in result.problems]
    rss = kinds.get("rss", {"tried": 0, "working": 0})
    state.report.data["steward"] = {
        "seeds_tried": len(seeds) - reasons.get("not_tried", 0),
        "seeds_not_tried": reasons.get("not_tried", 0),
        "rss_feeds": rss,
        "other_sources": {k: v for k, v in kinds.items() if k != "rss"},
        "failures_by_reason": dict(reasons),
        # Allowlisted: the seed id, a reason class and a short detail (URL credentials and
        # credential-like query values are removed by the sanitiser).
        "failed": [
            {
                "id": o.seed.id,
                "reason_class": classify_reason(o.reason),
                "detail": env.sanitizer.text(o.reason)[:DETAIL_CHARS],
            }
            for o in result.failed
        ],
        "registry_accepted": result.accepted,
        "problems": problems,
        "evidence_owner_groups_by_section": result.evidence_by_section,
    }
    ok = result.accepted and not timing.over
    detail = (
        f"{rss['working']} of {rss['tried']} RSS/Atom feeds working "
        f"({len(seeds) - rss['tried']} API or page sources counted separately); "
        f"{timing.text()}"
    )
    if reasons.get("not_tried"):
        detail += f"; {reasons['not_tried']} seeds not tried (time budget)"
    if not result.accepted:
        detail += f"; registry rejected: {'; '.join(problems)[:200]}"
    state.add(Check(name, "PASS" if ok else "FAIL", detail))
    return result.registry


def _a1(
    state: _State, ctx: RunContext, registry: Registry, fetcher: SafeFetcher
) -> CollectResult | None:
    env = state.env
    name = "a1_collector: items read from the registry"
    step = ctx.for_step("a1_collector")
    budget = env.config.budget.steps_min.a1_collector * 60
    started = env.monotonic()
    try:
        result = collect(step, registry, fetcher=fetcher)
    except Exception as exc:
        state.timings.append(_Timing("a1_collector", env.monotonic() - started, budget))
        state.add(_fail(name, exc, env))
        return None
    timing = _Timing("a1_collector", env.monotonic() - started, budget)
    state.timings.append(timing)
    by_source = [
        {
            "id": r.source_id,
            "status": r.status,
            "items": r.items,
            "ms": r.ms,
            "error_type": r.error_type,
            "dropped": r.dropped,
        }
        for r in result.sources
    ]
    failures = Counter(
        f"{r.status}:{classify_reason(r.error or '')}" for r in result.sources if r.status != "ok"
    )
    robots = sum(1 for r in result.sources if "robots" in (r.error or "").lower())
    state.report.data["a1"] = {
        "counts": result.counts(),
        "items_per_source": by_source,
        "items_per_section": _per_section(result.items, registry),
        "drops": result.drops(),
        "failures_by_reason": dict(failures),
        "robots_refusals": robots,
    }
    working = result.sources_ok
    ok = working > 0 and bool(result.items) and not timing.over
    state.add(
        Check(
            name,
            "PASS" if ok else "FAIL",
            f"{working} sources read, {result.sources_unreachable} unreachable, "
            f"{result.sources_skipped} skipped, {len(result.items)} items; {timing.text()}",
        )
    )
    return result


def _a2(
    state: _State,
    deps: CollectDeps,
    ctx: RunContext,
    registry: Registry,
    collected: CollectResult | None,
) -> GateResult | None:
    env = state.env
    name = "a2_gatekeeper: items gated"
    if collected is None:
        state.add(Check(name, "BLOCKED", "a1_collector did not run"))
        return None
    step = ctx.for_step("a2_gatekeeper")
    budget = env.config.budget.steps_min.a2_gatekeeper * 60
    started = env.monotonic()
    try:
        result = gate(step, collected.items, registry, embedder=deps.embedder(env.config))
    except Exception as exc:
        state.timings.append(_Timing("a2_gatekeeper", env.monotonic() - started, budget))
        state.add(_fail(name, exc, env))
        return None
    timing = _Timing("a2_gatekeeper", env.monotonic() - started, budget)
    state.timings.append(timing)
    cfg = env.config.exclusions
    asked = min(result.unsure, cfg.max_unsure_per_run)
    state.report.data["a2"] = {
        "counts": result.counts(),
        "drops_by_reason": result.drops(),
        "would_call_ai": {
            "job": "gate_unsure",
            "unsure_items": result.unsure,
            "items_sent": asked,
            "calls": ceil(asked / cfg.unsure_batch_size),
        },
    }
    state.add(
        Check(
            name,
            "PASS" if not timing.over else "FAIL",
            f"{result.items_in} in, {len(result.kept)} kept, {result.unsure} unsure "
            f"(would call AI); {timing.text()}",
        )
    )
    return result


def _a3(
    state: _State,
    deps: CollectDeps,
    ctx: RunContext,
    registry: Registry,
    gated: GateResult | None,
) -> None:
    env = state.env
    name = "a3_grouper: kept items grouped into candidates"
    if gated is None:
        state.add(Check(name, "BLOCKED", "a2_gatekeeper did not run"))
        return
    step = ctx.for_step("a3_grouper")
    budget = env.config.budget.steps_min.a3_grouper * 60
    started = env.monotonic()
    try:
        grouped = group(
            gated.kept,
            env.config,
            deps.embedder(env.config),
            deps.extractor(env.config),
            on_before_model=step.check_deadline,
        )
    except Exception as exc:
        state.timings.append(_Timing("a3_grouper", env.monotonic() - started, budget))
        state.add(_fail(name, exc, env))
        return
    timing = _Timing("a3_grouper", env.monotonic() - started, budget)
    state.timings.append(timing)
    state.report.data["a3"] = _a3_data(grouped, gated.kept, registry)
    state.add(
        Check(
            name,
            "PASS" if not timing.over else "FAIL",
            f"{len(grouped.candidates)} candidates, {len(grouped.grouping.doubtful)} doubtful "
            f"groups (would call AI); {timing.text()}",
        )
    )


def _a3_data(grouped: GroupResult, kept: list[Item], registry: Registry) -> dict[str, object]:
    by_id = {item.id: item for item in kept}
    samples: dict[str, list[dict[str, object]]] = {}
    for cand in grouped.candidates:
        first = by_id[cand.item_ids[0]]
        for section in _sections_of(first, registry):
            bucket = samples.setdefault(section, [])
            if len(bucket) < SAMPLES:
                bucket.append(
                    {
                        "candidate": cand.candidate_id,
                        "title": title(cand.event_hint),
                        "items": len(cand.item_ids),
                        "owner_groups": len({by_id[i].owner_group for i in cand.item_ids}),
                    }
                )
    doubtful: dict[str, list[list[str]]] = {}
    for group_ in grouped.grouping.doubtful:
        first = by_id[group_.item_ids[0]]
        for section in _sections_of(first, registry):
            bucket_d = doubtful.setdefault(section, [])
            if len(bucket_d) < SAMPLES:
                bucket_d.append([title(by_id[c[0]].headline) for c in group_.clusters])
    return {
        "kept_items": len(kept),
        "candidates": len(grouped.candidates),
        "doubtful_groups": len(grouped.grouping.doubtful),
        "would_call_ai": {
            "job": "group_confirm",
            "doubtful_groups": len(grouped.grouping.doubtful),
        },
        "candidate_titles_per_section": samples,
        "doubtful_titles_per_section": doubtful,
    }


def _robots(data: Mapping[str, object], tap: LogTap) -> dict[str, int]:
    """robots.txt refusals: sources that failed for it (Steward, A1) and hosts whose robots.txt
    could not be read, which counts as disallowing everything."""
    steward = data.get("steward")
    a1 = data.get("a1")
    by_steward = steward.get("failures_by_reason", {}) if isinstance(steward, dict) else {}
    return {
        "steward_sources": int(by_steward.get("robots", 0)),
        "a1_sources": int(a1.get("robots_refusals", 0)) if isinstance(a1, dict) else 0,
        "fetches_refused": tap.events["fetch.robots_disallowed"],
        "hosts_with_unreadable_robots": tap.events["fetch.robots_unavailable"],
    }


def _notes(report: StageReport) -> list[str]:
    lines = ["## Timings", "", "| Step | Seconds | Budget (s) | Over |", "|---|---|---|---|"]
    timings = report.data.get("timings")
    if isinstance(timings, list):
        for t in timings:
            lines.append(f"| {t['step']} | {t['seconds']} | {t['budget_s']} | {t['over']} |")
    steward = report.data.get("steward")
    if isinstance(steward, dict):
        lines += [
            "",
            "## Steward setup",
            "",
            f"Seeds tried {steward['seeds_tried']} (not tried: {steward['seeds_not_tried']}), "
            f"RSS/Atom feeds {steward['rss_feeds']}, other sources {steward['other_sources']}, "
            f"failures by reason: {steward['failures_by_reason']}",
        ]
    robots = report.data.get("robots_refusals")
    if isinstance(robots, dict):
        lines += ["", f"robots.txt refusals: {robots}"]
    a1 = report.data.get("a1")
    if isinstance(a1, dict):
        lines += [
            "",
            "## A1",
            "",
            f"Counts {a1['counts']}; items per section {a1['items_per_section']}; "
            f"drops {a1['drops']}; failures by reason {a1['failures_by_reason']}; "
            f"robots refusals {a1['robots_refusals']}",
        ]
    a2 = report.data.get("a2")
    if isinstance(a2, dict):
        lines += [
            "",
            "## A2",
            "",
            f"Counts {a2['counts']}; drops {a2['drops_by_reason']}; "
            f"would call AI {a2['would_call_ai']}",
        ]
    a3 = report.data.get("a3")
    if isinstance(a3, dict):
        lines += [
            "",
            "## A3",
            "",
            f"Candidates {a3['candidates']}, doubtful groups "
            f"{a3['doubtful_groups']} (would call AI)",
        ]
        samples = a3["candidate_titles_per_section"]
        if isinstance(samples, dict):
            for section, rows in samples.items():
                lines += ["", f"### {section}", ""]
                lines += [f"- {r['title']} ({r['items']} items)" for r in rows]
    return lines
