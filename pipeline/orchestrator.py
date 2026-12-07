"""Orchestrator: builds and stages one edition (docs/blocks/orchestrator.md).

First live version (2026-12-06). The steps are A1 Collector, A2 Gatekeeper, A3 Grouper, A4
Verifier, A6 Editor, the plain fallback writer (A8) and A9 Assembler, then the Publisher. There
are no checkpoints and no resume: a failed build publishes nothing, leaves the live site as it was
and is simply run again. AI dry runs extract and count facts in A4. Every story is `new` and
the quality level is 4 (plain fallback text everywhere, TRD §6.6).

`run_build()` returns a `BuildResult` and does not raise for a failed build. It deploys nothing:
the workflow deploys the folder it leaves in `deploy_dir`. A dry run works on a scratch copy of
the data folder, so it never touches `data`.
"""

import os
import shutil
import sys
import tempfile
from collections import Counter
from collections.abc import Callable, Collection, Mapping
from contextlib import ExitStack
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Literal, TextIO

import httpx

from pipeline.agents import a4_verifier, a6_editor, a7_writer, a8_auditor, a9_assembler
from pipeline.agents.a1_collector import CollectResult, collect
from pipeline.agents.a2_gatekeeper import gate
from pipeline.agents.a3_grouper import group
from pipeline.agents.a4_extractor import AiFactExtractor
from pipeline.ai.jobs import build_jobs
from pipeline.ai.ladder import select_level
from pipeline.ai.ledger import QuotaLedgerGate
from pipeline.ai.providers import ProviderSet, build_providers
from pipeline.ai.router import Router, RunOutcome
from pipeline.clock import (
    Clock,
    SystemClock,
    edition_key_at,
    edition_window,
    parse_edition_key,
    to_utc,
)
from pipeline.config import SECTION_ORDER, Config, ProvidersConfig, SectionId, load_config
from pipeline.context import AiRouter, RunContext
from pipeline.errors import (
    DeadlineReached,
    ProviderError,
    QuotaExhausted,
    StoreCorrupt,
    ValidationError,
)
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
from pipeline.log import SECRET_NAMES, Logger, Redactor, secret_values
from pipeline.publisher import build_deploy_folder, publish
from pipeline.schemas import Edition, Registry, RunError, RunLog, RunStep, Story
from pipeline.schemas.common import QualityLevel
from pipeline.schemas.edition import EditionStats
from pipeline.schemas.stores import AiUse, StepAi, StepName
from pipeline.schemas.story import FactLabel, TimelineEntry
from pipeline.steward.steward import SetupResult, run_setup
from pipeline.stores import Stores

__all__ = ["BuildDeps", "BuildResult", "NoAiRouter", "live_deps", "run_build", "run_redeploy"]

QUALITY_LEVEL_NO_AI = 4  # plain fallback text for every story (TRD §6.6)
BuildStatus = Literal["staged", "already_staged", "nothing_printed", "failed"]
_LIST_MAX = 25  # lines of one list in the job summary


class NoAiRouter:
    """The router of a build without AI: every job is refused as out of capacity (FR-AI-04)."""

    def run(
        self,
        job: str,
        vars: Mapping[str, str],
        *,
        deadline: datetime | None = None,
        exclude_providers: Collection[str] | None = None,
        exclude_makers: Collection[str] | None = None,
    ) -> RunOutcome:
        raise QuotaExhausted(f"AI is switched off for this build (job {job})")


@dataclass(frozen=True)
class BuildDeps:
    """What a build takes from outside. Tests replace the network and the local models."""

    fetcher: Callable[[Config, Clock, Logger], SafeFetcher]
    embedder: Callable[[Config], Embedder]
    extractor: Callable[[Config], EntityExtractor]
    setup: Callable[..., SetupResult] = run_setup
    providers: Callable[[ProvidersConfig, Mapping[str, str], httpx.Client], ProviderSet] = (
        build_providers
    )


def live_deps() -> BuildDeps:
    """The real network and the local models (embedding model and spaCy, from the cache)."""

    def fetcher(config: Config, clock: Clock, log: Logger) -> SafeFetcher:
        return SafeFetcher(config.fetch, clock=clock, log=log)

    def embedder(config: Config) -> Embedder:
        return CachedEmbedder(
            SentenceTransformerEmbedder(config.models, model_cache_dir()), MemoryCache()
        )

    def extractor(config: Config) -> EntityExtractor:
        return CachedEntityExtractor(SpacyEntityExtractor(config.models), MemoryCache())

    return BuildDeps(fetcher, embedder, extractor)


@dataclass(frozen=True)
class _Dropped:
    reason: str  # the class of the reason, such as `headline`
    bar: str
    title: str  # the feed headline of the story's first item


@dataclass
class _State:
    """What the Run Log and the job summary need, filled in as the build goes on."""

    steps: list[RunStep] = field(default_factory=list)
    timings: list[tuple[str, float]] = field(default_factory=list)
    collected: CollectResult | None = None
    dropped: list[_Dropped] = field(default_factory=list)
    edition: Edition | None = None
    registry_rebuilt: bool = False
    ai_requested: bool = False
    stories_with_facts: int = 0
    ai_written: int = 0
    facts: Counter[FactLabel] = field(default_factory=Counter)


@dataclass
class BuildResult:
    """How a build ended. `exit_code` is 0 for `staged` and `already_staged`, else 1."""

    status: BuildStatus
    key: str
    dry_run: bool
    error: str | None = None  # the exception class and message of a failed build
    edition: Edition | None = None
    deploy_dir: Path | None = None
    summary: str = ""

    @property
    def exit_code(self) -> int:
        return 0 if self.status in ("staged", "already_staged") else 1

    @property
    def staged(self) -> bool:
        return self.status == "staged"


def _already_staged(stores: Stores, key: str) -> bool:
    """True if the index lists `key` and its edition file is valid."""
    try:
        if not any(entry.key == key for entry in stores.archive.read_index().editions):
            return False
        return stores.archive.read_edition(key).key == key
    except StoreCorrupt:
        return False


def _registry(ctx: RunContext, deps: BuildDeps, fetcher: SafeFetcher, state: _State) -> Registry:
    """Use a recent registry that includes every enabled seed, or run setup again.

    A rejected setup falls back to an older registry; with none at all the build fails.
    """
    config = ctx.config
    stores = ctx.stores
    assert isinstance(stores, Stores)
    current: Registry | None
    try:
        current = stores.registry.read()
    except StoreCorrupt:
        current = None
    reason = "missing"
    if current is not None:
        # Setup keeps failed sources in the registry, so their IDs count as present.
        source_ids = {s.id for s in current.sources}
        if any(seed.enabled and seed.id not in source_ids for seed in config.seed_sources.sources):
            reason = "missing enabled seeds"
        else:
            max_age = timedelta(days=config.steward.registry_max_age_days)
            if ctx.now() - max(s.added_at for s in current.sources) <= max_age:
                return current
            reason = "too old"
    ctx.log.info("registry.setup", reason=reason)
    # Setup reads the same feeds as A1, so it gets A1's time budget.
    deadline = ctx.now() + timedelta(minutes=config.budget.steps_min.a1_collector)
    result = deps.setup(
        config, stores.registry, fetcher, clock=ctx.clock, log=ctx.log, deadline=deadline
    )
    if result.accepted:
        state.registry_rebuilt = True
        return result.registry
    ctx.log.error("registry.setup_rejected", problems=list(result.problems))
    if current is not None:
        ctx.log.warn("registry.old_kept", sources=len(current.sources))
        return current
    raise ValidationError("no registry and setup was rejected: " + "; ".join(result.problems))


def _sections_unreachable(
    registry: Registry, collected: CollectResult, with_stories: set[SectionId]
) -> list[SectionId]:
    """Sections whose evidence sources were all unreachable (FR-SEC-06); never one with stories."""
    status = {report.source_id: report.status for report in collected.sources}
    out: list[SectionId] = []
    for section in SECTION_ORDER:
        tried = [
            status[s.id]
            for s in registry.sources
            if s.role == "evidence"
            and section in s.sections
            and status.get(s.id, "skipped") != "skipped"
        ]
        if tried and all(s != "ok" for s in tried) and section not in with_stories:
            out.append(section)
    return out


class _Build:
    def __init__(
        self,
        ctx: RunContext,
        deps: BuildDeps,
        state: _State,
        site_dir: Path,
        deploy_dir: Path,
        ledger: QuotaLedgerGate | None,
    ) -> None:
        self.ctx = ctx
        self.deps = deps
        self.state = state
        self.site_dir = site_dir
        self.deploy_dir = deploy_dir
        stores = ctx.stores
        assert isinstance(stores, Stores)
        self.stores = stores
        self.ledger = ledger
        self.ai_usage = ledger.usage_by_provider() if ledger is not None else {}

    def _step_ai(self) -> StepAi:
        by_provider: dict[str, AiUse] = {}
        if self.ledger is not None:
            usage = self.ledger.usage_by_provider()
            for provider, used in usage.items():
                previous = self.ai_usage.get(provider)
                calls = used.calls - (previous.calls if previous is not None else 0)
                if calls:
                    tokens = used.tokens - (previous.tokens if previous is not None else 0)
                    by_provider[provider] = AiUse(calls=calls, tokens=tokens)
            self.ai_usage = usage
            if by_provider:
                self.ledger.save()
        return StepAi(
            calls=sum(use.calls for use in by_provider.values()),
            tokens=sum(use.tokens for use in by_provider.values()),
            by_provider=by_provider,
        )

    def record(
        self,
        block: StepName,
        started: datetime,
        counts: Mapping[str, int],
        drops: Mapping[str, int] | None = None,
    ) -> None:
        ended = self.ctx.now()
        self.state.steps.append(
            RunStep(
                block=block,
                started_at=started,
                ended_at=ended,
                counts=dict(counts),
                drops={reason: n for reason, n in (drops or {}).items() if n > 0},
                ai=self._step_ai(),
            )
        )
        seconds = (ended - started).total_seconds()
        self.state.timings.append((block, seconds))
        self.ctx.log.info("step.end", block=block, counts=dict(counts), seconds=round(seconds, 1))

    def run(self) -> Edition:
        """A1 to A9: the edition, valid but not yet staged."""
        ctx, state, config = self.ctx, self.state, self.ctx.config
        embedder = self.deps.embedder(config)
        extractor = self.deps.extractor(config)
        with self.deps.fetcher(config, ctx.clock, ctx.log) as fetcher:
            registry = _registry(ctx, self.deps, fetcher, state)

            started = ctx.now()
            collected = collect(ctx.for_step("a1_collector"), registry, fetcher=fetcher)
            state.collected = collected
            self.record("a1_collector", started, collected.counts(), collected.drops())

            started = ctx.now()
            step = ctx.for_step("a2_gatekeeper")
            gated = gate(step, collected.items, registry, embedder=embedder)
            self.record("a2_gatekeeper", started, gated.counts(), gated.drops())

            started = ctx.now()
            step = ctx.for_step("a3_grouper")
            grouped = group(
                gated.kept, config, embedder, extractor, on_before_model=step.check_deadline
            )
            self.record("a3_grouper", started, {"candidates": len(grouped.candidates)})

            started = ctx.now()
            step = ctx.for_step("a4_verifier")
            verified = a4_verifier.run(
                step,
                grouped.candidates,
                gated.items,
                registry,
                fetcher=fetcher,
                extractor=AiFactExtractor(step) if not step.no_ai else None,
            )
            self.record("a4_verifier", started, dict(Counter(v.bar for v in verified)))
            if state.ai_requested:
                state.stories_with_facts = sum(bool(v.facts) for v in verified)
                state.facts.update(fact.label for v in verified for fact in v.facts)

        # The plain writer runs BEFORE the layout, so a story with no usable text never holds a
        # slot that another confirmed story could have had. A first pass of the Editor only ranks.
        # Keep AI-extracted text out of the plain path until A8 can audit it.
        plain_candidates = [
            replace(v, facts=(), extracted=False) if v.extracted else v for v in verified
        ]
        started = ctx.now()
        by_candidate = {v.candidate_id: v for v in plain_candidates}
        with_facts = {v.candidate_id: v for v in verified}
        by_item = {item.id: item for item in gated.items}
        rules = a8_auditor.FallbackRules.from_config(config)
        doubtful_groups = grouped.grouping.doubtful
        ranked = a6_editor.run(
            ctx, plain_candidates, gated.items, registry=registry, doubtful_groups=doubtful_groups
        ).stories
        order = sorted(ranked, key=lambda c: (-ranked[c].rank_score, ranked[c].first_seen, c))
        texts: dict[str, a8_auditor.PlainText] = {}

        def write(cid: str) -> bool:
            found = by_candidate[cid]
            plain = a8_auditor.write_plain(
                found, gated.items, registry, rules, card_only=found.bar == "forming"
            )
            if plain.text is None:
                reason = plain.reasons[0].split(":")[0] if plain.reasons else "unwritten"
                title = by_item[found.item_ids[0]].headline[:100]
                state.dropped.append(_Dropped(reason, found.bar, title))
                return False
            texts[cid] = plain.text
            return True

        for cid in order:
            if by_candidate[cid].bar == "print":
                write(cid)

        layout_started = ctx.now()
        layout = a6_editor.run(
            ctx,
            [v for v in plain_candidates if v.bar == "forming" or v.candidate_id in texts],
            gated.items,
            registry=registry,
            doubtful_groups=doubtful_groups,
            accept_forming=write,
        )
        reasons = Counter(d.reason for d in state.dropped)
        self.record("a8_auditor", started, {"written": len(texts)}, reasons)
        sectioned = [cid for ids in layout.sections.values() for cid in ids]
        self.record(
            "a6_editor",
            layout_started,
            {
                "trending": len(layout.trending),
                "printed": len(layout.trending) + len(sectioned),
                "forming": len(layout.forming),
            },
        )
        level: QualityLevel = QUALITY_LEVEL_NO_AI
        drafts: dict[str, a7_writer.Draft] = {}
        if self.ledger is not None:
            level = select_level(config, self.ledger, layout)
            pools, used = self.ledger.remaining()
            caps = config.budget.active_caps
            ctx.log.info(
                "ladder.level",
                selected_level=level,
                remaining={
                    slot: {"calls": p.calls, "tokens": p.tokens} for slot, p in pools.items()
                },
                edition_calls_left=max(0, caps.max_calls - used.calls),
                edition_tokens_left=max(0, caps.max_tokens - used.tokens),
            )
            if level < QUALITY_LEVEL_NO_AI:
                drafts = self._write_with_ai(
                    a7_writer.WriterInput(
                        layout=layout,
                        candidates=with_facts,
                        items=gated.items,
                        quality_level=level,
                        registry=registry,
                    )
                )
        state.ai_written = len(drafts)

        built_at = ctx.now()
        stories: list[Story] = []
        for cid in dict.fromkeys([*layout.trending, *sectioned, *layout.forming]):
            found, edited = by_candidate[cid], layout.stories[cid]
            # Audited AI copy with the facts it was checked against, else the plain text.
            draft = drafts.get(cid)
            text: a7_writer.Draft | a8_auditor.PlainText = draft or texts[cid]
            stories.append(
                Story(
                    id=cid[:10],
                    section=edited.section,
                    status="new",
                    important=edited.important,
                    first_seen=edited.first_seen,
                    updated=max(by_item[i].published_at for i in found.item_ids),
                    item_ids=list(found.item_ids),
                    independent_count=found.independent_count,
                    places_found=found.places_found,
                    verified=found.verified,
                    bar=found.bar,
                    facts=list((with_facts[cid] if draft else found).facts),
                    timeline=[TimelineEntry(at=built_at, text=text.headline)],
                    headline=text.headline,
                    bullets=list(text.bullets),
                    sources=list(text.sources),
                    written_by=text.written_by,
                    ai_provider=draft.ai_provider if draft else None,
                    rank_score=edited.rank_score,
                    previous_edition=None,
                    brief=text.brief,
                )
            )

        started = ctx.now()
        edition = a9_assembler.run(
            ctx,
            a9_assembler.AssemblyInput(
                layout=a9_assembler.Layout(
                    trending=[cid[:10] for cid in layout.trending],
                    sections={s: [cid[:10] for cid in ids] for s, ids in layout.sections.items()},
                    forming=[cid[:10] for cid in layout.forming],
                ),
                stories=stories,
                stats=EditionStats(
                    items_collected=len(collected.items),
                    items_kept=len(gated.kept),
                    stories_found=len(grouped.candidates),
                    printed=0,  # A9 counts the printed and Forming stories itself
                    forming=0,
                    sources_ok=collected.sources_ok,
                    sources_unreachable=collected.sources_unreachable,
                    ai_calls=sum(step.ai.calls for step in state.steps),
                    ai_tokens=sum(step.ai.tokens for step in state.steps),
                ),
                quality_level=level if drafts else QUALITY_LEVEL_NO_AI,
                sections_unreachable=_sections_unreachable(
                    registry, collected, {story.section for story in stories}
                ),
                evidence_urls={i.id: str(i.url) for i in gated.items if i.role == "evidence"},
                built_at=built_at,
            ),
        )
        state.edition = edition
        self.record("a9_assembler", started, {"printed": edition.stats.printed})
        return edition

    def _write_with_ai(self, inp: a7_writer.WriterInput) -> dict[str, a7_writer.Draft]:
        """The drafts A8 approved. Every other story keeps the plain text it already has."""
        ctx = self.ctx
        try:
            started = ctx.now()
            written = a7_writer.run(ctx.for_step("a7_writer"), inp)
            self.record("a7_writer", started, {"drafts": len(written.drafts)})
            started = ctx.now()
            audit = a8_auditor.run(ctx.for_step("a8_auditor"), a8_auditor.AuditInput(inp, written))
        except (DeadlineReached, ProviderError, QuotaExhausted) as error:
            ctx.log.warn("ai.writing_stopped", "plain text used", error=type(error).__name__)
            return {}
        approved = {k: t for k, t in audit.approved.items() if isinstance(t, a7_writer.Draft)}
        self.record("a8_auditor", started, {"approved": len(approved)})
        return approved

    def stage(self, edition: Edition, started_at: datetime) -> None:
        """The Publisher: stores, deploy folder, then the Run Log with `staged_at`."""
        ctx, state = self.ctx, self.state
        started = ctx.now()
        result = publish(self.stores, edition, now=started)
        keys = build_deploy_folder(self.stores, self.site_dir, self.deploy_dir)
        self.record("publisher", started, {"editions": len(keys), "pruned": result.pruned})
        errors: list[RunError] = []
        if state.collected is not None:
            errors = state.collected.run_errors(started)
        self.stores.logs.write(
            RunLog(
                schema_version=1,
                edition=edition.key,
                started_at=started_at,
                staged_at=ctx.now(),
                steps=state.steps,
                quality_level=edition.quality_level,
                errors=errors,
            )
        )
        self.stores.prune(ctx.now())


def _require_ai_preview(*, ai: bool, dry_run: bool) -> None:
    if ai and not dry_run:
        raise ValueError("--ai requires --dry-run until the owner approves a sample (T-M2-12)")


def run_build(
    *,
    data_dir: Path,
    site_dir: Path,
    deploy_dir: Path,
    key: str | None = None,
    dry_run: bool = False,
    ai: bool = False,
    deps: BuildDeps | None = None,
    clock: Clock | None = None,
    config: Config | None = None,
    log_stream: TextIO | None = None,
    environ: Mapping[str, str] | None = None,
) -> BuildResult:
    """Build and stage the edition `key` and lay it out in `deploy_dir`. See the module doc.

    `key` defaults to the edition of the moment the build starts (IST date and kind). A dry run
    reads `data_dir` but writes only to a scratch copy, which is removed at the end. Raises
    `ValueError` for invalid arguments, including AI outside a dry run. Other failures
    return a result with status `failed`.
    """
    _require_ai_preview(ai=ai, dry_run=dry_run)
    clock = clock if clock is not None else SystemClock()
    config = config if config is not None else load_config()
    started_at = clock.now()
    key = key if key is not None else edition_key_at(started_at)
    parse_edition_key(key)  # a malformed key stops here, before anything is touched
    if not data_dir.is_dir():
        raise ValueError(f"the data folder {data_dir} does not exist (check out the data branch)")
    scratch: Path | None = None
    work = data_dir
    if dry_run:
        scratch = Path(tempfile.mkdtemp(prefix="since-when-dry-run-"))
        work = scratch / "data"
        shutil.copytree(data_dir, work, ignore=shutil.ignore_patterns(".git"))
    try:
        return _run(
            data_dir=work,
            site_dir=site_dir,
            deploy_dir=deploy_dir,
            key=key,
            dry_run=dry_run,
            ai=ai,
            deps=deps if deps is not None else live_deps(),
            clock=clock,
            config=config,
            stream=log_stream if log_stream is not None else sys.stderr,
            env=os.environ if environ is None else environ,
            started_at=started_at,
        )
    finally:
        if scratch is not None:
            shutil.rmtree(scratch, ignore_errors=True)


def _build_redactor(config: Config, env: Mapping[str, str]) -> Redactor:
    names = {*SECRET_NAMES}
    for provider in config.providers.providers.values():
        names.update(provider.secrets)
    return Redactor(secret_values(sorted(names), env))


def run_redeploy(
    *,
    data_dir: Path,
    site_dir: Path,
    deploy_dir: Path,
    config: Config | None = None,
    clock: Clock | None = None,
    log_stream: TextIO | None = None,
) -> BuildResult:
    """Lay out the stored editions again, without building anything.

    For after the data branch was changed by hand (a story or an edition taken down): the deploy
    folder is made from the data folder as it is. Nothing is written to the data folder. An index
    with no editions is allowed: the site then shows that no edition is out yet.
    """
    clock = clock if clock is not None else SystemClock()
    config = config if config is not None else load_config()
    redactor = _build_redactor(config, os.environ)
    log = Logger(
        clock, stream=log_stream if log_stream is not None else sys.stderr, redactor=redactor
    )
    try:
        keys = build_deploy_folder(Stores.open(data_dir, config), site_dir, deploy_dir)
    except Exception as exc:
        log.exception("redeploy.failed", exc)
        error = redactor.scrub(f"{type(exc).__name__}: {exc}")[:300]
        failure = redactor.scrub(f"Redeploy failed: {error}\n")
        return BuildResult("failed", "", False, error=error, summary=failure)
    log.info("redeploy.end", editions=keys)
    listed = ", ".join(keys) if keys else "none"
    summary = f"## Since When redeploy\n\nEditions placed in the deploy folder: {listed}\n"
    key = keys[0] if keys else ""
    return BuildResult("staged", key, False, deploy_dir=deploy_dir, summary=redactor.scrub(summary))


def _run(
    *,
    data_dir: Path,
    site_dir: Path,
    deploy_dir: Path,
    key: str,
    dry_run: bool,
    ai: bool,
    deps: BuildDeps,
    clock: Clock,
    config: Config,
    stream: TextIO,
    env: Mapping[str, str],
    started_at: datetime,
) -> BuildResult:
    state = _State(ai_requested=ai)
    stores = Stores.open(data_dir, config)
    redactor = _build_redactor(config, env)
    log = Logger(clock, edition=key, stream=stream, redactor=redactor)

    def summary(outcome: str) -> str:
        return redactor.scrub(_summary(key, dry_run, outcome, state))

    log.info("build.start", dry_run=dry_run, no_ai=not ai)
    if not dry_run and _already_staged(stores, key):
        log.info("build.already_staged")
        return BuildResult("already_staged", key, dry_run, summary=summary("already staged"))
    # A build that starts after the cutoff still publishes: late is better than missing.
    cutoff = edition_window(key, config.schedule).cutoff
    minutes = sum(config.budget.steps_min.model_dump().values()) + config.budget.margin_min
    deadline = max(cutoff, to_utc(started_at) + timedelta(minutes=minutes))

    try:
        with ExitStack() as resources:
            if not (site_dir / "index.html").is_file():  # fail before fetching anything
                raise ValidationError(f"{site_dir} has no index.html: build the site first")
            router: AiRouter = NoAiRouter()
            ledger = None
            if ai:
                http = resources.enter_context(httpx.Client())
                providers = deps.providers(config.providers, env, http)
                if providers.unavailable:
                    log.warn("ai.providers_unavailable", providers=sorted(providers.unavailable))
                if any(
                    config.providers.models[slot].name is not None
                    and slot.split("/", 1)[0] in providers.providers
                    for slot in config.providers.chains.extract_facts
                ):
                    ledger = QuotaLedgerGate(
                        config.providers,
                        stores.ledger,
                        key,
                        clock=clock,
                        available_providers=providers.providers,
                    )
                    resources.callback(ledger.save)
                    router = Router(
                        config.providers, providers, build_jobs(), gate=ledger, clock=clock, log=log
                    )
                else:
                    log.warn("ai.unavailable", "no usable extraction provider")
            ctx = RunContext.create(
                key,
                config=config,
                stores=stores,
                ai=router,
                clock=clock,
                deadline=deadline,
                dry_run=dry_run,
                no_ai=ledger is None,
                environ=env,
                log_stream=stream,
            )
            build = _Build(ctx, deps, state, site_dir, deploy_dir, ledger)
            edition = build.run()
            if edition.stats.printed < 1:
                log.error("build.nothing_printed", forming=edition.stats.forming)
                return BuildResult(
                    "nothing_printed",
                    key,
                    dry_run,
                    edition=edition,
                    summary=summary("nothing printed, nothing published"),
                )
            build.stage(edition, started_at)
    except Exception as exc:
        log.exception("build.failed", exc)
        error = redactor.scrub(f"{type(exc).__name__}: {exc}")[:300]
        return BuildResult(
            "failed",
            key,
            dry_run,
            error=error,
            summary=summary(f"failed, nothing published ({error})"),
        )
    log.info("build.end", printed=edition.stats.printed, forming=edition.stats.forming)
    return BuildResult(
        "staged",
        key,
        dry_run,
        edition=edition,
        deploy_dir=deploy_dir,
        summary=summary("staged"),
    )


def _summary(key: str, dry_run: bool, outcome: str, state: _State) -> str:
    """The job summary, in Markdown: counts, dropped stories, failed sources and timings.

    No article text: only counts, source ids and the feed headlines of dropped stories.
    """
    title = f"## Since When build {key}" + (" (dry run)" if dry_run else "")
    lines = [title, "", f"Result: {outcome}", ""]
    edition = state.edition
    if edition is not None:
        lines += ["| Section | Stories |", "|---|---|", f"| Trending | {len(edition.trending)} |"]
        lines += [f"| {name} | {len(edition.sections.get(name))} |" for name in SECTION_ORDER]
        lines += [f"| Still forming | {len(edition.forming)} |", ""]
        stats = edition.stats
        lines += [
            f"Items collected {stats.items_collected}, kept {stats.items_kept}; stories found "
            f"{stats.stories_found}; sources ok {stats.sources_ok}, unreachable "
            f"{stats.sources_unreachable}; quality level {edition.quality_level}.",
            "",
        ]
    if state.registry_rebuilt:
        lines += ["The source registry was rebuilt for this run.", ""]
    if state.dropped:
        lines.append(f"Dropped stories ({len(state.dropped)}):")
        lines += [f"- {d.reason} ({d.bar}): {d.title}" for d in state.dropped[:_LIST_MAX]]
        lines.append("")
    if state.collected is not None:
        bad = [r for r in state.collected.sources if r.status not in ("ok", "skipped")]
        if bad:
            lines.append(f"Failed sources ({len(bad)}):")
            lines += [f"- {r.source_id}: {r.status} {r.error_type or ''}".rstrip() for r in bad]
            lines.append("")
    if state.timings:
        lines.append("Timings (seconds): " + ", ".join(f"{n} {t:.0f}" for n, t in state.timings))
    if state.ai_requested:
        lines += ["", "| Step | Provider | AI calls | AI tokens |", "|---|---|---|---|"]
        for step in state.steps:
            lines.append(f"| {step.block} | All providers | {step.ai.calls} | {step.ai.tokens} |")
            lines.extend(
                f"| {step.block} | {name} | {use.calls} | {use.tokens} |"
                for name, use in sorted(step.ai.by_provider.items())
            )
        lines += [
            "",
            f"Stories with facts {state.stories_with_facts}. Confirmed {state.facts['confirmed']}, "
            f"figures differ {state.facts['figures_differ']}, claim {state.facts['claim']}.",
            f"Stories written by AI and approved: {state.ai_written}.",
        ]
    return "\n".join(lines) + "\n"
