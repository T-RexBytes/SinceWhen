"""The orchestrator and publisher, first live version: a full no-AI build over a pretend web.

T-M1-18, T-M1-19 and as far as it goes T-M1-21. Nothing here reaches the network (tests/conftest.py
blocks sockets): feeds and article pages are served by an `httpx.MockTransport` to the real
`SafeFetcher`, the local models are the fakes, and the data folder is a copy of
`fixtures/stores/empty`.
"""

import io
import json
import os
import shutil
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from typing import Any, Never
from uuid import uuid4

import httpx
import pytest

from pipeline import orchestrator
from pipeline.__main__ import main
from pipeline.agents import a7_writer, a8_auditor
from pipeline.agents.a1_collector import _item_id
from pipeline.agents.a4_verifier import VerifiedCandidate
from pipeline.agents.a8_auditor import FallbackResult
from pipeline.ai.ledger import QuotaLedgerGate
from pipeline.ai.providers import ProviderSet, build_providers
from pipeline.ai.providers.fake import FakeProvider, ok, rate_limited
from pipeline.ai.router import Router, RunOutcome
from pipeline.clock import FrozenClock, edition_key_at
from pipeline.config import SECTION_ORDER, Config, ProvidersConfig, load_config
from pipeline.context import RunContext
from pipeline.errors import DeadlineReached
from pipeline.fetch import SafeFetcher
from pipeline.local_models.fakes import FakeEmbedder, FakeEntityExtractor
from pipeline.log import Logger
from pipeline.orchestrator import BuildDeps, BuildResult, run_build, run_redeploy
from pipeline.schemas import Edition, QuotaLedger, Registry, RunLog, Source
from pipeline.schemas.source import SourceHealth
from pipeline.schemas.story import Story
from pipeline.steward.steward import SetupResult
from pipeline.stores import LedgerStore, StoreFile, Stores

pytestmark = pytest.mark.usefixtures("public_dns")

ROOT = Path(__file__).resolve().parent.parent
CONFIG: Config = load_config()
NOW = datetime(2026, 12, 7, 1, 0, tzinfo=UTC)  # 06:30 IST
KEY = edition_key_at(NOW)
FEEDS = {  # source id -> its feed
    "bbc": "https://feeds.test/bbc.xml",
    "guardian": "https://feeds.test/guardian.xml",
    "npr": "https://feeds.test/npr.xml",
}
SENTINEL = "ZEBRAQUILL"  # a word that only article pages contain


def make_registry(*, added_at: datetime = NOW) -> Registry:
    """The enabled seed sources; only the three world sources have a feed here."""
    sources = [
        Source(
            id=s.id,
            name=s.name,
            homepage=s.homepage,
            feed_url=FEEDS.get(s.id),
            kind=s.kind,
            role=s.role,
            category=s.category,
            sections=s.sections,
            owner_group=s.owner_group,
            tier=s.tier,
            paywalled=s.paywalled,
            language=s.language,
            reason_accepted="fixture",
            added_at=added_at,
            health=SourceHealth(last_ok=None, fail_streak=0, items_7d=0, corroboration_rate=0),
        )
        for s in CONFIG.seed_sources.sources
        if s.enabled
    ]
    return Registry(schema_version=1, sources=sources)


def rss(items: list[tuple[str, str, str]], published: datetime) -> bytes:
    """A feed of (title, link, description) entries, all published at `published`."""
    entries = "".join(
        f"<item><title>{title}</title><link>{link}</link><description>{text}</description>"
        f"<pubDate>{format_datetime(published)}</pubDate></item>"
        for title, link, text in items
    )
    head = "<?xml version='1.0'?><rss version='2.0'><channel><title>T</title>"
    return f"{head}{entries}</channel></rss>".encode()


# Events: (place, hazard, team). Three outlets report each in different words: alike enough to be
# grouped, but not so alike that they count as copies (A2 treats a 0.92 similarity as a copy).
EVENTS = (
    ("Chile", "earthquake", "rescue teams"),
    ("Kenya", "flood", "relief workers"),
    ("Nepal", "landslide", "search crews"),
)
PLACES = {place.lower(): (place, hazard, team) for place, hazard, team in EVENTS}


def event_entry(index: int, source_id: str) -> tuple[str, str, str]:
    """The (title, link, description) of event `index` as `source_id` reports it."""
    place, hazard, team = EVENTS[index]
    if source_id == "bbc":
        title = f"Strong {hazard} hits northern {place}, {team} deployed"
        text = f"A strong {hazard} struck northern {place} and {team} were sent to the region."
    elif source_id == "guardian":
        title = f"Strong {hazard} strikes northern {place}, {team} deployed"
        text = f"A strong {hazard} hit northern {place} and {team} were deployed to coastal towns."
    else:
        title = f"{team.capitalize()} sent after strong {hazard} in northern {place}"
        text = f"A strong {hazard} struck northern {place} on Monday and {team} were sent."
    return title, f"https://{source_id}.test/story/{source_id}-{place.lower()}", text


TEMPLATES = (
    "{a} rescue crews reached the mountain villages of northern {p} early on Monday.",
    "Local radio said the {h} blocked several roads near the {a} coast of {p}.",
    "Hospitals in northern {p} said they were treating people hurt in the {h}.",
    "Officials said the {a} government would send tents and food to the {h} zone in {p}.",
    "Schools in the {h} zone of {p} will stay closed until engineers check them.",
    "Residents of northern {p} spent the night outside as small {h} tremors went on.",
    "The {a} navy said {p} issued no warning after the strong {h}.",
    "Power returned to most homes in northern {p} by the afternoon after the {h}.",
    "Mining companies in the {a} desert of {p} paused work after the {h}.",
    "Volunteers in northern {p} handed out water and bread to families after the {h}.",
    "Engineers will study a bridge damaged by the {h} in {p} before it reopens.",
    "{p} announced a day of support for the families hit by the {h} this weekend.",
    "The {a} weather office said northern {p} would stay dry while crews work.",
    f"This last paragraph about the {{p}} {{h}} holds the marker word {SENTINEL}.",
)
OUTLET_WORD = {"bbc": "Chilean", "guardian": "Andean", "npr": "regional"}


def body(source_id: str, slug: str) -> str:
    place, hazard, _team = PLACES[slug]
    word = OUTLET_WORD[source_id]
    # Each outlet has its own paragraphs: the same text at two outlets is one copy (TRD §7.2).
    own = TEMPLATES[:-1][list(OUTLET_WORD).index(source_id) :: len(OUTLET_WORD)]
    lines = (*own, TEMPLATES[-1])
    return "".join(f"<p>{line.format(a=word, p=place, h=hazard)}</p>" for line in lines)


@dataclass
class Web:
    """The pretend internet: feeds and article pages, and every request made."""

    feeds: dict[str, bytes] = field(default_factory=dict)
    requests: list[str] = field(default_factory=list)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        self.requests.append(url)
        if url in self.feeds:
            return httpx.Response(200, content=self.feeds[url])
        if request.url.path.startswith("/story/"):
            source_id, _, slug = request.url.path.removeprefix("/story/").partition("-")
            if slug in PLACES:
                article = body(source_id, slug)
                html = f"<html><body><article>{article}</article></body></html>"
                return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        return httpx.Response(404)


def event_web(*, events: int = 1) -> Web:
    """Three outlets, three owner groups: each reports every event, plus one unrelated item."""
    web = Web()
    for source_id, url in FEEDS.items():
        entries = [
            (
                f"Local council opens {source_id} library branch",
                f"https://{source_id}.test/story/{source_id}-library",
                f"The {source_id} branch opens on Tuesday.",
            ),
            *(event_entry(i, source_id) for i in range(events)),
        ]
        web.feeds[url] = rss(entries, NOW - timedelta(hours=1))
    return web


def make_deps(
    web: Callable[[httpx.Request], httpx.Response],
    *,
    setup: Callable[..., SetupResult] | None = None,
    embedder: Callable[[Config], FakeEmbedder] | None = None,
) -> BuildDeps:
    def fetcher(config: Config, clock: FrozenClock, log: Logger) -> SafeFetcher:
        client = httpx.Client(transport=httpx.MockTransport(web))
        return SafeFetcher(config.fetch, clock=clock, log=log, client=client, sleep=lambda _s: None)

    def extractor(config: Config) -> FakeEntityExtractor:
        return FakeEntityExtractor({place: "GPE" for place, _h, _t in EVENTS})

    def no_setup(*args: object, **kwargs: object) -> SetupResult:
        raise AssertionError("setup must not run: the registry is fresh")

    return BuildDeps(
        fetcher=fetcher,  # type: ignore[arg-type]
        embedder=embedder if embedder is not None else (lambda config: FakeEmbedder()),
        extractor=extractor,
        setup=setup if setup is not None else no_setup,
    )


@dataclass
class Workspace:
    root: Path
    web: Web
    clock: FrozenClock
    log: io.StringIO = field(default_factory=io.StringIO)

    @property
    def data(self) -> Path:
        return self.root / "data"

    @property
    def site(self) -> Path:
        return self.root / "site-dist"

    @property
    def deploy(self) -> Path:
        return self.root / "deploy"

    def stores(self) -> Stores:
        return Stores.open(self.data, CONFIG)

    def build(
        self,
        *,
        dry_run: bool = False,
        ai: bool = False,
        deps: BuildDeps | None = None,
        key: str | None = None,
        config: Config = CONFIG,
        environ: Mapping[str, str] | None = None,
    ) -> BuildResult:
        return run_build(
            data_dir=self.data,
            site_dir=self.site,
            deploy_dir=self.deploy,
            key=key,
            dry_run=dry_run,
            ai=ai,
            deps=deps if deps is not None else make_deps(self.web),
            clock=self.clock,
            config=config,
            log_stream=self.log,
            environ={} if environ is None else environ,
        )

    def snapshot(self) -> dict[str, bytes]:
        """Every file under the data folder, by relative path."""
        return {
            str(p.relative_to(self.data)): p.read_bytes()
            for p in sorted(self.data.rglob("*"))
            if p.is_file()
        }


@pytest.fixture
def ws(tmp_path: Path) -> Workspace:
    work = Workspace(tmp_path, event_web(), FrozenClock(NOW))
    shutil.copytree(ROOT / "fixtures" / "stores" / "empty", work.data)
    work.stores().registry.write(make_registry())
    work.site.mkdir()
    (work.site / "index.html").write_text("<!doctype html><title>Since When</title>")
    (work.site / "_headers").write_text("/*\n  X-Content-Type-Options: nosniff\n")
    return work


def files(folder: Path) -> list[str]:
    return sorted(
        str(p.relative_to(folder)).replace("\\", "/") for p in folder.rglob("*") if p.is_file()
    )


# ---- AI previews ----------------------------------------------------------------------------


def reply_for_chile() -> str:
    place, hazard, _team = EVENTS[0]
    quote = TEMPLATES[-1].format(p=place, h=hazard)
    return json.dumps(
        {
            "f": [
                {
                    "t": quote,
                    "e": [place],
                    "s": [
                        {"i": _item_id(event_entry(0, source)[1]), "q": quote} for source in FEEDS
                    ],
                }
            ]
        }
    )


def test_ai_preview_preserves_bar_and_plain_edition(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    gemini, groq = FakeProvider("gemini"), FakeProvider("groq")
    gemini.script(rate_limited(), rate_limited())
    groq.script(ok(reply_for_chile()))
    deps = replace(
        make_deps(ws.web), providers=lambda *_: ProviderSet({"gemini": gemini, "groq": groq})
    )
    models = {
        slot: model.model_copy(update={"limits": model.limits.model_copy(update={"rpm": 0})})
        for slot, model in CONFIG.providers.models.items()
    }
    no_quota = CONFIG.model_copy(
        update={"providers": CONFIG.providers.model_copy(update={"models": models})}
    )

    def build(*, ai: bool, config: Config = CONFIG) -> tuple[BuildResult, list[dict[str, Any]]]:
        ws.log.seek(0)
        ws.log.truncate()
        result = ws.build(dry_run=True, ai=ai, deps=deps, config=config, environ={})
        assert result.staged, result.summary
        events = [json.loads(line) for line in ws.log.getvalue().splitlines()]
        return result, events

    off, off_events = build(ai=False)
    on, on_events = build(ai=True)
    failed, failed_events = build(ai=True)  # no scripted replies remain
    exhausted, exhausted_events = build(ai=True, config=no_quota)

    def wait_would_cross_deadline(*args: object, **kwargs: object) -> Never:
        raise DeadlineReached("next provider wait would cross the deadline")

    monkeypatch.setattr(Router, "run", wait_would_cross_deadline)
    timed, timed_events = build(ai=True)

    bar = [e["data"] for e in off_events if e["event"] == "verify.story"]
    assert {decision["bar"] for decision in bar} == {"print", "forming"}
    assert off.edition is not None
    for result, events in (
        (on, on_events),
        (failed, failed_events),
        (exhausted, exhausted_events),
        (timed, timed_events),
    ):
        assert [e["data"] for e in events if e["event"] == "verify.story"] == bar
        edition = result.edition
        assert edition is not None
        assert edition.model_copy(update={"stats": off.edition.stats}) == off.edition
        assert edition.quality_level == 4
    assert on.edition is not None
    assert on.edition.stats.ai_calls >= 3  # A4's three, and the writer that then fails
    assert on.edition.stats.ai_tokens > 0
    assert "| a4_verifier | All providers | 3 |" in on.summary
    assert "| a4_verifier | gemini | 2 | 0 |" in on.summary
    assert "| a4_verifier | groq | 1 |" in on.summary
    assert "Stories with facts 1. Confirmed 1, figures differ 0, claim 0." in on.summary
    assert "Stories with facts 0." in failed.summary
    assert failed.edition is not None
    assert failed.edition.stats.ai_calls == 3
    assert "Stories with facts 0." in exhausted.summary
    assert exhausted.edition is not None
    assert exhausted.edition.stats.ai_calls == 0
    assert "All providers" not in off.summary
    assert SENTINEL not in on.summary
    ladder = next(e["data"] for e in on_events if e["event"] == "ladder.level")
    assert ladder["selected_level"] in range(5)
    assert ladder["remaining"]["openrouter/main"] == {"calls": 0, "tokens": 0}


def all_stories(edition: Edition) -> list[Story]:
    sections = [story for name in SECTION_ORDER for story in edition.sections.get(name)]
    return [*edition.trending, *sections, *edition.forming]


def test_ai_preview_prints_only_audited_drafts(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    gemini = FakeProvider("gemini")
    gemini.script(ok(reply_for_chile()))
    deps = replace(make_deps(ws.web), providers=lambda *_: ProviderSet({"gemini": gemini}))
    plain = ws.build(dry_run=True, deps=deps, environ={}).edition
    assert plain is not None

    def approve_one(ctx: RunContext, inp: a8_auditor.AuditInput) -> a8_auditor.AuditResult:
        key = next(k for k, v in inp.writer.candidates.items() if v.facts)
        story = next(s for s in all_stories(plain) if key.startswith(s.id))
        draft = a7_writer.Draft(
            headline="An audited headline",
            bullets=("One audited point.", "Two audited points.", "Three audited points."),
            brief=None,
            sources=tuple(story.sources),
            ai_provider="gemini",
            writer_slot="gemini/main",
            writer_maker="google",
        )
        return a8_auditor.AuditResult({key: draft}, ())

    monkeypatch.setattr(a8_auditor, "run", approve_one)
    result = ws.build(dry_run=True, ai=True, deps=deps, environ={})
    assert result.edition is not None, result.summary
    stories = all_stories(result.edition)
    (written,) = [s for s in stories if s.written_by == "ai"]
    assert written.headline == "An audited headline"
    assert written.ai_provider == "gemini"
    assert [fact.label for fact in written.facts] == ["confirmed"]
    others = [s for s in stories if s.id != written.id]
    assert others == [s for s in all_stories(plain) if s.id != written.id]
    assert "Stories written by AI and approved: 1." in result.summary


def test_ai_off_never_builds_providers_or_opens_the_ledger(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    def unexpected(*args: object) -> Never:
        pytest.fail("the AI-off build touched the AI dependencies")

    monkeypatch.setattr(LedgerStore, "read", unexpected)
    monkeypatch.setattr(LedgerStore, "write", unexpected)
    assert ws.build(deps=replace(make_deps(ws.web), providers=unexpected)).staged


def test_ai_preview_without_keys_falls_back(ws: Workspace) -> None:
    before = ws.snapshot()
    result = ws.build(dry_run=True, ai=True, environ={})
    assert result.staged
    assert "ai.unavailable" in ws.log.getvalue()
    assert result.edition is not None
    assert result.edition.stats.ai_calls == 0
    assert "Stories with facts 0." in result.summary
    assert ws.snapshot() == before


def test_ai_ledger_saves_at_step_end_and_after_later_failure(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeProvider("gemini")
    fake.script(ok(reply_for_chile()))
    clients: list[httpx.Client] = []

    def providers(
        config: ProvidersConfig, env: Mapping[str, str], http: httpx.Client
    ) -> ProviderSet:
        clients.append(http)
        return ProviderSet({"gemini": fake})

    charges: list[int] = []
    original_save = QuotaLedgerGate.save
    ledger_reads: list[Path] = []
    original_read = LedgerStore.read

    def read(store: LedgerStore) -> QuotaLedger:
        ledger_reads.append(store.path)
        return original_read(store)

    def save(gate: QuotaLedgerGate) -> None:
        original_save(gate)
        saved = QuotaLedger.model_validate_json(ledger_reads[0].read_bytes())
        charges.append(sum(pool.requests for pool in saved.models.values()))

    def later_failure(*args: object, **kwargs: object) -> Never:
        assert charges == [1]
        raise RuntimeError("plain writer failure")

    monkeypatch.setattr(QuotaLedgerGate, "save", save)
    monkeypatch.setattr(LedgerStore, "read", read)
    monkeypatch.setattr(a8_auditor, "write_plain", later_failure)
    before = ws.snapshot()
    result = ws.build(
        ai=True, dry_run=True, deps=replace(make_deps(ws.web), providers=providers), environ={}
    )
    assert result.status == "failed", result.summary
    assert "plain writer failure" in result.summary
    assert charges == [1, 1]
    assert clients[0].is_closed
    assert ws.snapshot() == before


def test_ai_preview_keeps_secrets_out_of_logs_summary_and_stores(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    credential = uuid4().hex
    monkeypatch.setenv("GEMINI_API_KEY", credential)
    fake = FakeProvider("gemini")
    reply = json.loads(reply_for_chile())
    reply["f"][0]["a"] = credential
    fake.script(ok(json.dumps(reply)))

    def providers(
        config: ProvidersConfig, env: Mapping[str, str], http: httpx.Client
    ) -> ProviderSet:
        real = build_providers(config, env, http)
        assert "gemini" in real.providers
        assert env["GEMINI_API_KEY"] == credential
        return ProviderSet({"gemini": fake})

    writes: list[bytes] = []
    run_logs: list[RunLog] = []
    original_write = StoreFile.write

    def write(store: StoreFile[Any], model: Any) -> None:
        original_write(store, model)
        writes.append(store.path.read_bytes())
        if isinstance(model, RunLog):
            run_logs.append(RunLog.model_validate_json(writes[-1]))

    observed_deadlines: list[datetime | None] = []
    original_run = Router.run

    def run(router: Router, job: str, vars: Mapping[str, str], **kwargs: Any) -> RunOutcome:
        observed_deadlines.append(kwargs.get("deadline"))
        return original_run(router, job, vars, **kwargs)

    monkeypatch.setattr(StoreFile, "write", write)
    monkeypatch.setattr(Router, "run", run)
    result = ws.build(
        ai=True,
        dry_run=True,
        deps=replace(make_deps(ws.web), providers=providers),
        environ=os.environ,
    )
    assert result.staged, result.summary
    a4_deadline = NOW + timedelta(minutes=CONFIG.budget.steps_min.a4_verifier)
    assert observed_deadlines[0] == a4_deadline
    assert "Stories with facts 1. Confirmed 0, figures differ 0, claim 1." in result.summary
    assert credential not in ws.log.getvalue()
    assert credential not in result.summary
    assert writes
    assert all(credential.encode() not in raw for raw in writes)
    assert all(credential.encode() not in (ws.deploy / f).read_bytes() for f in files(ws.deploy))
    a4 = next(step for step in run_logs[0].steps if step.block == "a4_verifier")
    assert a4.ai.calls == a4.ai.by_provider["gemini"].calls == 1
    assert a4.ai.tokens == a4.ai.by_provider["gemini"].tokens > 0


# ---- A full build ----------------------------------------------------------------------------


def test_a_full_build_stages_the_edition_and_lays_out_the_deploy_folder(ws: Workspace) -> None:
    result = ws.build()
    assert result.status == "staged", result.summary
    assert result.exit_code == 0
    edition = result.edition
    assert edition is not None
    assert edition.key == KEY
    assert edition.quality_level == 4
    assert edition.stats.printed >= 1
    stories = [
        *edition.trending,
        *(s for sec in edition.sections.model_dump().values() for s in sec),
    ]
    assert stories or edition.trending
    stored = ws.stores()
    assert stored.archive.read_edition(KEY).stats.printed == edition.stats.printed
    index = stored.archive.read_index()
    assert [e.key for e in index.editions] == [KEY]
    assert index.editions[0].printed == edition.stats.printed
    assert stored.status.read().state == "live"
    run_log = stored.logs.read(KEY)
    assert run_log.staged_at is not None
    assert run_log.quality_level == 4
    assert [s.block for s in run_log.steps] == [
        "a1_collector",
        "a2_gatekeeper",
        "a3_grouper",
        "a4_verifier",
        "a8_auditor",
        "a6_editor",
        "a9_assembler",
        "publisher",
    ]
    assert all(s.ai.calls == 0 and s.ai.tokens == 0 for s in run_log.steps)
    deployed = files(ws.deploy)
    assert "index.html" in deployed
    assert "_headers" in deployed
    assert sorted(f for f in deployed if f.startswith("data/")) == [
        "data/editions/" + KEY + ".json",
        "data/index.json",
        "data/status.json",
    ]
    assert (
        ws.deploy / "data" / "index.json"
    ).read_bytes() == stored.archive.index.path.read_bytes()


def test_every_story_is_new_and_written_by_the_plain_writer(ws: Workspace) -> None:
    edition = ws.build().edition
    assert edition is not None
    placed = [
        *edition.trending,
        *(s for name in SECTION_ORDER for s in edition.sections.get(name)),
        *edition.forming,
    ]
    assert placed
    assert all(
        s.status == "new" and s.written_by == "plain" and s.ai_provider is None for s in placed
    )
    assert all(len(s.timeline) == 1 and s.previous_edition is None for s in placed)


def test_the_summary_has_counts_timings_and_failed_sources_and_no_article_text(
    ws: Workspace,
) -> None:
    result = ws.build()
    assert "## Since When build " + KEY in result.summary
    assert "| Trending |" in result.summary
    assert "Items collected" in result.summary
    assert "Failed sources" in result.summary  # the seed sources with no feed in this world
    assert "Timings (seconds)" in result.summary
    assert SENTINEL not in result.summary


def test_no_ai_build_scrubs_the_success_summary(ws: Workspace) -> None:
    first = ws.build(environ={"GEMINI_API_KEY": "Result: staged"})
    assert first.staged
    assert "[redacted]" in first.summary
    assert "Result: staged" not in first.summary

    again = ws.build(environ={"GEMINI_API_KEY": "already staged"})
    assert again.status == "already_staged"
    assert "Result: [redacted]" in again.summary
    assert "already staged" not in again.summary


@pytest.mark.parametrize("redeploy", [False, True])
def test_failed_build_and_redeploy_scrub_error_and_summary(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch, redeploy: bool
) -> None:
    sentinel = uuid4().hex
    monkeypatch.setenv("GEMINI_API_KEY", sentinel)

    def fail(*_args: object) -> Never:
        raise RuntimeError(f"fixture failure {sentinel}")

    monkeypatch.setattr(orchestrator, "build_deploy_folder", fail)
    if redeploy:
        result = run_redeploy(
            data_dir=ws.data,
            site_dir=ws.site,
            deploy_dir=ws.deploy,
            config=CONFIG,
            clock=ws.clock,
            log_stream=ws.log,
        )
    else:
        result = ws.build(environ=os.environ)
    assert result.status == "failed"
    assert result.error == "RuntimeError: fixture failure [redacted]"
    assert "fixture failure [redacted]" in result.summary
    assert sentinel not in result.summary
    assert sentinel not in ws.log.getvalue()


def test_no_article_text_reaches_a_store_a_log_or_the_summary(ws: Workspace) -> None:
    result = ws.build()
    assert result.staged
    assert any("/story/" in r for r in ws.web.requests)  # and A4 did read them
    for rel, raw in ws.snapshot().items():
        assert SENTINEL.encode() not in raw, rel
    for path in ws.deploy.rglob("*"):
        if path.is_file():
            assert SENTINEL.encode() not in path.read_bytes(), path
    assert SENTINEL not in ws.log.getvalue()


def test_the_default_key_is_the_edition_of_the_moment(ws: Workspace) -> None:
    assert ws.build(key=None).key == KEY


def test_a_build_after_the_cutoff_still_publishes(ws: Workspace) -> None:
    ws.clock.set(datetime(2026, 12, 7, 3, 30, tzinfo=UTC))  # 09:00 IST, an hour after release
    for source_id, url in FEEDS.items():
        entry = event_entry(0, source_id)
        ws.web.feeds[url] = rss([entry], ws.clock.now() - timedelta(hours=1))
    result = ws.build(key=KEY)
    assert result.staged, result.summary


# ---- The writer runs before the layout --------------------------------------------------------


def tight_config() -> Config:
    """One Trending slot and one slot per section, so three confirmed stories cannot all fit."""
    sections = CONFIG.sections.model_copy(update={"trending_size": 1, "section_cap": 1})
    return CONFIG.model_copy(update={"sections": sections})


def printed_places(edition: Edition) -> list[str]:
    """The place each printed story is about (every event headline names one)."""
    stories = [
        *edition.trending,
        *(s for name in SECTION_ORDER for s in edition.sections.get(name)),
    ]
    return sorted(p for s in stories for p, _h, _t in EVENTS if p in s.headline)


def test_a_story_the_writer_drops_does_not_cost_another_confirmed_story_its_slot(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws.web = event_web(events=3)
    config = tight_config()
    first = ws.build(config=config, dry_run=True).edition
    assert first is not None
    assert len(printed_places(first)) == 2  # three confirmed stories, room for two
    top = first.trending[0].headline
    place = next(p for p, _h, _t in EVENTS if p in top)

    real = a8_auditor.write_plain

    def fails_for_the_top_story(candidate: VerifiedCandidate, *args: Any, **kwargs: Any) -> Any:
        if place in candidate.event_hint:
            return FallbackResult(None, ("headline: forced by the test",))
        return real(candidate, *args, **kwargs)

    monkeypatch.setattr(a8_auditor, "write_plain", fails_for_the_top_story)
    result = ws.build(config=config, dry_run=True)
    assert result.edition is not None
    assert result.edition.stats.printed == 2  # the dropped story's slot went to the next one
    assert place not in " ".join(printed_places(result.edition))
    assert sorted(printed_places(result.edition)) == sorted(p for p, _h, _t in EVENTS if p != place)
    assert "headline (print)" in result.summary


def test_the_writer_stops_after_the_forming_cap_instead_of_writing_every_forming_story(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws.web = event_web(events=1)
    calls: list[str] = []
    real = a8_auditor.write_plain

    def counting(candidate: VerifiedCandidate, *args: Any, **kwargs: Any) -> Any:
        calls.append(candidate.bar)
        return real(candidate, *args, **kwargs)

    monkeypatch.setattr(a8_auditor, "write_plain", counting)
    assert ws.build(dry_run=True).staged
    # One printed story and three one-outlet stories that stay Forming: all written, none extra.
    assert calls.count("print") == 1
    assert calls.count("forming") <= CONFIG.sections.forming_cap


# ---- Already staged, nothing printed, failures -----------------------------------------------


def test_a_staged_edition_is_not_built_again(ws: Workspace) -> None:
    assert ws.build().staged
    before = ws.snapshot()
    ws.web.requests.clear()
    shutil.rmtree(ws.deploy)
    again = ws.build()
    assert again.status == "already_staged"
    assert again.exit_code == 0
    assert ws.web.requests == []
    assert ws.snapshot() == before
    assert not ws.deploy.exists()


def test_a_build_with_no_printed_story_publishes_nothing_and_fails(ws: Workspace) -> None:
    ws.web = event_web(events=0)
    before = ws.snapshot()
    result = ws.build()
    assert result.status == "nothing_printed"
    assert result.exit_code == 1
    assert ws.snapshot() == before
    assert not ws.deploy.exists()


def test_a_failed_build_publishes_nothing_and_leaves_the_stores_as_they_were(
    ws: Workspace,
) -> None:
    def broken(config: Config) -> FakeEmbedder:
        raise RuntimeError("the embedding model is gone")

    before = ws.snapshot()
    result = ws.build(deps=make_deps(ws.web, embedder=broken))
    assert result.status == "failed"
    assert result.exit_code == 1
    assert result.error is not None
    assert "RuntimeError" in result.error
    assert ws.snapshot() == before
    assert not ws.deploy.exists()


def test_a_missing_site_fails_before_anything_is_fetched(ws: Workspace) -> None:
    (ws.site / "index.html").unlink()
    result = ws.build()
    assert result.status == "failed"
    assert ws.web.requests == []
    assert not ws.deploy.exists()


def test_a_malformed_key_is_refused(ws: Workspace) -> None:
    with pytest.raises(ValueError, match="edition key"):
        ws.build(key="tomorrow")


# ---- The registry ----------------------------------------------------------------------------


@dataclass
class FakeSetup:
    calls: int = 0
    accept: bool = True

    def __call__(
        self, config: Config, store: object, fetcher: object, **kwargs: object
    ) -> SetupResult:
        self.calls += 1
        registry = make_registry()
        problems = () if self.accept else ("section world has too few owner groups",)
        if self.accept:
            store.write(registry)  # type: ignore[attr-defined]
        return SetupResult(registry, (), problems)


def test_a_registry_older_than_the_limit_is_rebuilt_first(ws: Workspace) -> None:
    ws.stores().registry.write(make_registry(added_at=NOW - timedelta(days=8)))
    setup = FakeSetup()
    result = ws.build(deps=make_deps(ws.web, setup=setup))
    assert result.staged
    assert setup.calls == 1
    assert "registry was rebuilt" in result.summary


def test_a_missing_registry_is_built_by_setup(ws: Workspace) -> None:
    for path in ws.data.glob("registry/*"):
        path.unlink()
    setup = FakeSetup()
    assert ws.build(deps=make_deps(ws.web, setup=setup)).staged
    assert setup.calls == 1
    assert (ws.data / "registry" / "sources.json").is_file()


def test_a_fresh_registry_missing_an_enabled_seed_is_rebuilt_once(ws: Workspace) -> None:
    store = ws.stores().registry
    registry = store.read()
    store.write(
        registry.model_copy(update={"sources": [s for s in registry.sources if s.id != "science"]})
    )
    setup = FakeSetup()
    deps = make_deps(ws.web, setup=setup)

    assert ws.build(deps=deps).staged
    assert setup.calls == 1
    assert next(s for s in store.read().sources if s.id == "science").feed_url is None

    ws.clock.advance(timedelta(days=1))
    assert ws.build(deps=deps, dry_run=True).staged
    assert setup.calls == 1


def test_a_rejected_refresh_for_a_missing_seed_keeps_the_old_registry(ws: Workspace) -> None:
    store = ws.stores().registry
    registry = store.read()
    old = registry.model_copy(
        update={"sources": [s for s in registry.sources if s.id != "science"]}
    )
    store.write(old)
    setup = FakeSetup(accept=False)

    assert ws.build(deps=make_deps(ws.web, setup=setup)).staged
    assert setup.calls == 1
    assert store.read() == old


def test_a_rejected_setup_keeps_the_old_registry(ws: Workspace) -> None:
    ws.stores().registry.write(make_registry(added_at=NOW - timedelta(days=30)))
    setup = FakeSetup(accept=False)
    assert ws.build(deps=make_deps(ws.web, setup=setup)).staged
    assert setup.calls == 1


def test_a_rejected_setup_with_no_registry_fails_the_build(ws: Workspace) -> None:
    for path in ws.data.glob("registry/*"):
        path.unlink()
    before = ws.snapshot()
    result = ws.build(deps=make_deps(ws.web, setup=FakeSetup(accept=False)))
    assert result.status == "failed"
    assert ws.snapshot() == before


# ---- Dry run ---------------------------------------------------------------------------------


def test_a_dry_run_never_touches_the_data_folder(ws: Workspace) -> None:
    before = ws.snapshot()
    result = ws.build(dry_run=True)
    assert result.staged
    assert result.dry_run
    assert ws.snapshot() == before  # not even a Run Log or a .lkg copy
    assert "(dry run)" in result.summary
    assert f"data/editions/{KEY}.json" in files(ws.deploy)  # the preview still has the edition


def test_a_dry_run_builds_even_when_the_edition_is_already_staged(ws: Workspace) -> None:
    assert ws.build().staged
    assert ws.build(dry_run=True).staged


def test_a_missing_data_folder_is_refused(ws: Workspace) -> None:
    shutil.rmtree(ws.data)
    with pytest.raises(ValueError, match="data folder"):
        ws.build(dry_run=True)


def test_a_preview_with_yesterdays_key_collects_up_to_now_and_shows_as_released(
    ws: Workspace,
) -> None:
    yesterday = edition_key_at(NOW - timedelta(days=1))
    result = ws.build(key=yesterday, dry_run=True)
    assert result.staged, result.summary
    assert result.edition is not None
    assert result.edition.key == yesterday
    assert result.edition.release_at < NOW  # the site shows it at once
    assert result.edition.stats.items_collected >= 6  # the feeds' items from the last hour
    assert (ws.deploy / "data" / "editions" / f"{yesterday}.json").is_file()


# ---- Redeploy: lay out the stored editions again, after a hand edit of the data branch -------


def test_a_redeploy_lays_out_what_is_in_the_data_folder_and_builds_nothing(ws: Workspace) -> None:
    assert ws.build().staged
    edition_file = ws.data / "archive" / "editions" / f"{KEY}.json"
    document = json.loads(edition_file.read_text("utf-8"))
    taken_down = document["trending"].pop(0)["headline"]  # the owner removed a story by hand
    edition_file.write_text(json.dumps(document), encoding="utf-8")
    before = ws.snapshot()
    ws.web.requests.clear()
    shutil.rmtree(ws.deploy)
    result = run_redeploy(
        data_dir=ws.data, site_dir=ws.site, deploy_dir=ws.deploy, config=CONFIG, clock=ws.clock
    )
    assert result.staged
    assert result.key == KEY
    assert ws.web.requests == []
    assert ws.snapshot() == before  # nothing written to the data folder
    placed = (ws.deploy / "data" / "editions" / f"{KEY}.json").read_text("utf-8")
    assert taken_down not in placed


def test_a_redeploy_with_no_editions_gives_a_site_with_an_empty_index(ws: Workspace) -> None:
    result = run_redeploy(
        data_dir=ws.data, site_dir=ws.site, deploy_dir=ws.deploy, config=CONFIG, clock=ws.clock
    )
    assert result.staged
    assert result.key == ""
    assert json.loads((ws.deploy / "data" / "index.json").read_text("utf-8"))["editions"] == []


def test_a_redeploy_refuses_a_broken_edition_file_and_never_brings_the_story_back(
    ws: Workspace,
) -> None:
    assert ws.build().staged
    edition_file = ws.data / "archive" / "editions" / f"{KEY}.json"
    document = json.loads(edition_file.read_text("utf-8"))
    taken_down = document["trending"][0]["headline"]
    # An earlier valid copy that still holds the story, as the last-known-good file would.
    edition_file.with_name(edition_file.name + ".lkg").write_text(json.dumps(document), "utf-8")
    edition_file.write_text("{ not json", encoding="utf-8")
    shutil.rmtree(ws.deploy)
    result = run_redeploy(
        data_dir=ws.data, site_dir=ws.site, deploy_dir=ws.deploy, config=CONFIG, clock=ws.clock
    )
    assert result.status == "failed"
    assert not ws.deploy.exists()
    assert edition_file.read_text("utf-8") == "{ not json"  # not repaired from the old copy
    assert taken_down in edition_file.with_name(edition_file.name + ".lkg").read_text("utf-8")


def test_the_redeploy_command_takes_no_edition(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["build", "--redeploy", "--edition", KEY]) == 2
    assert "--redeploy" in capsys.readouterr().err


# ---- The command line ------------------------------------------------------------------------


def test_build_requires_an_ai_mode(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["build", "--edition", KEY]) == 2
    assert "--no-ai" in capsys.readouterr().err
    with pytest.raises(SystemExit) as raised:
        main(["build", "--no-ai", "--ai", "--dry-run"])
    assert raised.value.code == 2


def test_ai_requires_dry_run(ws: Workspace, capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["build", "--ai"]) == 2
    assert "--ai requires --dry-run" in capsys.readouterr().err
    with pytest.raises(ValueError, match="--ai requires --dry-run"):
        ws.build(ai=True)


def test_build_with_a_bad_key_exits_2(capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
    code = main(["build", "--no-ai", "--edition", "tomorrow", "--data-dir", str(tmp_path)])
    assert code == 2
    assert "edition key" in capsys.readouterr().err


def test_ci_outputs_are_written_for_the_workflow(
    ws: Workspace, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from pipeline.__main__ import _write_ci_outputs

    summary, outputs = tmp_path / "summary.md", tmp_path / "output.txt"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    monkeypatch.setenv("GITHUB_OUTPUT", str(outputs))
    result = ws.build()
    _write_ci_outputs(result)
    assert outputs.read_text() == f"staged=true\nedition={KEY}\n"
    assert KEY in summary.read_text()
    json.loads((ws.data / "status.json").read_text())  # still valid JSON
