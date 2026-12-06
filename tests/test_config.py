"""Config files validate, and invalid config fails with a clear message (T-M0-05, NFR-09)."""

import shutil
from collections.abc import Callable
from math import ceil
from pathlib import Path
from typing import Any

import pytest
import yaml

from pipeline.config import (
    CONFIG_DIR,
    CONFIG_FILES,
    SECTION_ORDER,
    Config,
    ConfigError,
    ProvidersConfig,
    StrictModel,
    load_config,
    load_file,
)

ROOT = Path(__file__).resolve().parent.parent
SOURCES_MD = ROOT / "docs" / "SOURCES.md"

# Secret names allowed in providers.yaml: the AI provider secrets of TRD §14 SEC-01.
KNOWN_SECRETS = {
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "CF_AI_TOKEN",
    "CF_ACCOUNT_ID",
}


# ---- The committed config ----------------------------------------------------------------


@pytest.mark.parametrize("field", list(CONFIG_FILES))
def test_every_config_file_loads(field: str) -> None:
    filename, model = CONFIG_FILES[field]
    assert isinstance(load_file(CONFIG_DIR / filename, model), model)


def test_whole_config_loads() -> None:
    assert isinstance(load_config(), Config)


def test_config_dir_holds_exactly_the_known_files() -> None:
    on_disk = {p.name for p in CONFIG_DIR.iterdir()}
    assert on_disk == {filename for filename, _ in CONFIG_FILES.values()}


def test_config_files_cover_every_config_field() -> None:
    assert set(CONFIG_FILES) == set(Config.model_fields)


def test_schedule_matches_trd() -> None:
    schedule = load_config().schedule
    assert schedule.timezone == "Asia/Kolkata"
    assert set(schedule.editions.model_dump()) == {"daily"}
    daily = schedule.editions.daily
    assert [str(t)[:5] for t in (daily.start, daily.cutoff, daily.release)] == [
        "06:30",
        "07:45",
        "08:00",
    ]
    assert daily.build_minutes == 75
    assert (schedule.steward.day, str(schedule.steward.time)[:5]) == ("sun", "09:00")
    assert (schedule.watchdog_offset_min, schedule.retention_days) == (-10, 7)


def test_sections_match_prd() -> None:
    sections = load_config().sections
    assert tuple(s.id for s in sections.sections) == SECTION_ORDER
    assert sections.title("industry_policy") == "Industry & Policy"
    caps = (
        sections.trending_size,
        sections.section_cap,
        sections.forming_cap,
        sections.important_top_n,
    )
    assert caps == (5, 8, 5, 3)


def test_budget_steps_match_trd() -> None:
    budget = load_config().budget
    assert budget.steps_min.total == 70
    assert budget.margin_min == 5
    assert budget.ladder.safety_factor == 0.85


def test_budget_caps_match_design() -> None:
    budget = load_config().budget
    exact = (budget.edition_caps.max_calls, budget.edition_caps.max_tokens)
    batched = (budget.batching.edition_caps.max_calls, budget.batching.edition_caps.max_tokens)
    assert (exact, batched) == ((150, 380_000), (90, 250_000))
    # Batching is adopted only after the eval harness shows no quality loss (TRD §6.8).
    switches = budget.batching
    assert not switches.review_story
    assert not switches.tiebreak_and_new_facts
    assert not switches.short_writer_context
    assert not budget.near_duplicate_paragraphs.enabled
    assert budget.paragraph_dedupe.enabled  # on by default; the eval harness must confirm it
    assert budget.max_facts_per_story == 12
    assert budget.active_caps == budget.edition_caps


def test_batched_caps_apply_only_with_every_switch_on() -> None:
    budget = load_config().budget
    on = {"review_story": True, "tiebreak_and_new_facts": True, "short_writer_context": True}
    all_on = budget.model_copy(update={"batching": budget.batching.model_copy(update=on)})
    assert all_on.active_caps == budget.batching.edition_caps
    one_off = on | {"short_writer_context": False}
    partly = budget.model_copy(update={"batching": budget.batching.model_copy(update=one_off)})
    assert partly.active_caps == budget.edition_caps


def test_providers_hold_secret_names_only() -> None:
    providers = load_config().providers
    for provider in providers.providers.values():
        assert set(provider.secrets) <= KNOWN_SECRETS
    assert set(providers.providers) == {"gemini", "groq", "workers_ai", "openrouter"}


def test_provider_resets_and_edition_shares() -> None:
    providers = load_config().providers.providers
    gemini = providers["gemini"]
    assert (str(gemini.resets_at.time)[:5], gemini.resets_at.tz) == ("00:00", "America/Los_Angeles")
    assert gemini.edition_share == 0.9
    for name in ("groq", "workers_ai", "openrouter"):
        assert (providers[name].resets_at.tz, providers[name].edition_share) == ("UTC", 0.9)


def test_every_writer_has_an_independent_reviewer() -> None:
    providers = load_config().providers
    checked = 0
    for writer in providers.chains.write_story:
        if providers.models[writer].maker is None:
            continue  # not chosen yet: never called
        reviewers = [r for r in providers.chains.review_story if providers.independent(writer, r)]
        assert reviewers, writer
        assert all(r.split("/")[0] != writer.split("/")[0] for r in reviewers)
        checked += 1
    assert checked >= 3


def test_independence_compares_provider_and_maker() -> None:
    providers = load_config().providers
    assert not providers.independent("groq/gpt-oss-120b", "groq/qwen")  # same provider
    assert providers.independent("gemini/flash", "groq/gpt-oss-120b")  # google vs openai
    # Same maker on another host is not independent.
    named = providers.models["openrouter/main"].model_copy(update={"maker": "openai"})
    swapped = providers.model_copy(update={"models": providers.models | {"openrouter/main": named}})
    assert not swapped.independent("groq/gpt-oss-120b", "openrouter/main")
    assert swapped.independent("gemini/flash", "openrouter/main")


def test_unknown_maker_is_not_independent() -> None:
    real = load_config().providers
    unknown = real.models["workers_ai/main"].model_copy(update={"name": None, "maker": None})
    providers = real.model_copy(update={"models": real.models | {"workers_ai/main": unknown}})
    assert providers.models["workers_ai/main"].maker is None
    # An unchosen reviewer, or an unchosen writer, can never be shown to be independent.
    assert not providers.independent("gemini/flash", "workers_ai/main")
    assert not providers.independent("workers_ai/main", "gemini/flash")
    assert not providers.independent("openrouter/main", "workers_ai/main")


def test_unset_models_are_listed() -> None:
    providers = load_config().providers
    unset = [key for key, model in providers.models.items() if model.name is None]
    assert providers.unconfigured_models == sorted(unset)


def test_store_bounds_match_trd() -> None:
    stores = load_config().stores
    assert stores.registry_min_sources == 10
    assert stores.edition_max_bytes == 2_000_000


def test_company_blogs_are_discovery() -> None:
    seeds = load_config().seed_sources.sources
    assert all(s.role == "discovery" for s in seeds if s.category == "company_blog")


# ---- seed_sources.yaml is a faithful copy of SOURCES.md ------------------------------------


def _table_rows(heading: str) -> list[list[str]]:
    text = SOURCES_MD.read_text(encoding="utf-8")
    part = text.split(heading, 1)[1].split("\n## ", 1)[0]
    return [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in part.splitlines()
        if line.startswith("| `")
    ]


def _seeds() -> dict[str, Any]:
    return {s.id: s for s in load_config().seed_sources.sources}


def test_seed_ids_match_sources_md() -> None:
    ids = {row[0].strip("`") for row in _table_rows("## 1.") + _table_rows("## 2.")}
    assert set(_seeds()) == ids


def test_seed_evidence_matches_sources_md() -> None:
    seeds = _seeds()
    rows = _table_rows("## 1.")
    assert len(rows) == 69
    for sid, name, homepage, sections, owner, tier, paywalled in rows:
        seed = seeds[sid.strip("`")]
        assert seed.role == "evidence"
        assert seed.name == name
        assert seed.homepage == f"https://{homepage}"
        expected_sections = list(SECTION_ORDER) if sections == "all five" else sections.split(", ")
        assert seed.sections == expected_sections, sid
        if owner == "*confirm*":
            assert seed.confirm_owner, sid
        elif owner.endswith("(*confirm*)"):
            assert (seed.owner_group, seed.confirm_owner) == (owner.split()[0], True)
        else:
            assert (seed.owner_group, seed.confirm_owner) == (owner, False)
        assert seed.tier == int(tier)
        # "partly" and "yes" both mean facts come only from visible text (FR-SRC-09).
        assert seed.paywalled is (not paywalled.startswith("no")), sid


def test_seed_disabled_matches_sources_md() -> None:
    seeds = _seeds()
    rows = _table_rows("## 5.")
    assert {r[0].strip("`") for r in rows} == {i for i, s in seeds.items() if not s.enabled}
    for sid, reason in rows:
        assert seeds[sid.strip("`")].disabled_reason == reason, sid


def test_every_enabled_world_section_still_has_three_owner_groups() -> None:
    # Reuters, AP and AFP are disabled (no public feed): the rest must carry the sections alone.
    for section in SECTION_ORDER:
        owners = {
            s.owner_group
            for s in _seeds().values()
            if s.enabled and s.role == "evidence" and section in s.sections
        }
        assert len(owners) >= 3, section


def test_feed_hints_are_https_feed_addresses_on_rss_sources_only() -> None:
    hinted = {i: s for i, s in _seeds().items() if s.feed_hint is not None}
    assert {"bbc", "dw", "science", "wired", "cnbc", "ft"} <= set(hinted)
    assert all(s.kind == "rss" and s.feed_hint.startswith("https://") for s in hinted.values())


def test_seed_discovery_matches_sources_md() -> None:
    seeds = _seeds()
    rows = _table_rows("## 2.")
    assert len(rows) == 24
    for sid, name, _where, sections, category, owner in rows:
        seed = seeds[sid.strip("`")]
        assert seed.role == "discovery"
        assert seed.name == name
        assert seed.sections == sections.split(", "), sid
        assert seed.category == category
        assert seed.owner_group == owner


def test_seed_collection_fits_a1_fetch_budget() -> None:
    config = load_config()
    enabled = sum(seed.enabled for seed in config.seed_sources.sources)
    # Reserve one slot for Hacker News, which makes more than one request.
    waves = ceil((enabled - 1) / (config.fetch.max_parallel_sources - 1))
    assert waves * config.fetch.timeouts.total_s < config.budget.steps_min.a1_collector * 60


# ---- Invalid files fail with the file and the field named -----------------------------------


def _original(filename: str) -> dict[str, Any]:
    data = yaml.safe_load((CONFIG_DIR / filename).read_text(encoding="utf-8"))
    assert isinstance(data, dict)
    return data


def _dig(data: Any, path: tuple[Any, ...]) -> Any:
    for key in path:
        data = data[key]
    return data


def set_(path: tuple[Any, ...], value: Any) -> Callable[[dict[str, Any]], None]:
    def apply(data: dict[str, Any]) -> None:
        _dig(data, path[:-1])[path[-1]] = value

    return apply


def del_(path: tuple[Any, ...]) -> Callable[[dict[str, Any]], None]:
    def apply(data: dict[str, Any]) -> None:
        del _dig(data, path[:-1])[path[-1]]

    return apply


def append(path: tuple[Any, ...], value: Any) -> Callable[[dict[str, Any]], None]:
    def apply(data: dict[str, Any]) -> None:
        _dig(data, path).append(value)

    return apply


def _swap_first_sections(data: dict[str, Any]) -> None:
    sections = data["sections"]
    sections[0], sections[1] = sections[1], sections[0]


def _company_blog_as_evidence(data: dict[str, Any]) -> None:
    blog = next(s for s in data["sources"] if s["id"] == "openai-blog")
    blog.update(role="evidence", tier=2)


def _thin_world_coverage(data: dict[str, Any]) -> None:
    keep = {"bbc", "guardian"}
    data["sources"] = [
        s for s in data["sources"] if "world" not in s["sections"] or s["id"] in keep
    ]


def _duplicate_seed_id(data: dict[str, Any]) -> None:
    data["sources"].append(dict(data["sources"][0]))


def _evidence_without_tier(data: dict[str, Any]) -> None:
    del data["sources"][0]["tier"]


def _openrouter_model(name: str) -> Callable[[dict[str, Any]], None]:
    def apply(data: dict[str, Any]) -> None:
        data["models"]["openrouter/main"].update(name=name, maker="meta")

    return apply


def _workers_ai_named_without_maker(data: dict[str, Any]) -> None:
    data["models"]["workers_ai/main"]["maker"] = None


def _requests_model_without_rpd(data: dict[str, Any]) -> None:
    data["models"]["gemini/flash"]["limits"] |= {"rpd": None, "tpd": 1000}


def _review_only_by_openai_makers(data: dict[str, Any]) -> None:
    # Two providers, but both reviewers are made by the company that made the writer.
    data["models"]["openrouter/main"]["maker"] = "openai"
    data["chains"]["write_story"] = ["groq/gpt-oss-120b"]
    data["chains"]["review_story"] = ["groq/qwen", "openrouter/main"]


INVALID_CASES = [
    # (file, mutation, fragments the message must contain)
    ("schedule.yaml", del_(("timezone",)), ["timezone", "Field required"]),
    ("schedule.yaml", set_(("retention_days",), "7"), ["retention_days", "valid integer"]),
    ("schedule.yaml", set_(("retention_days",), 0), ["retention_days", "greater than 0"]),
    ("schedule.yaml", set_(("colour",), "red"), ["colour", "Extra inputs are not permitted"]),
    (
        "schedule.yaml",
        set_(("editions", "daily", "start"), 390),
        ["editions.daily.start", "HH:MM"],
    ),
    ("schedule.yaml", set_(("editions", "daily", "cutoff"), "7:45"), ["editions.daily.cutoff"]),
    (
        "schedule.yaml",
        set_(("editions", "daily", "cutoff"), "08:30"),
        ["editions.daily", "start < cutoff < release"],
    ),
    (
        "schedule.yaml",
        set_(("editions", "evening"), {"start": "17:30", "cutoff": "18:45", "release": "19:00"}),
        ["editions.evening", "Extra inputs are not permitted"],
    ),
    ("schedule.yaml", set_(("timezone",), "Mars/Olympus"), ["timezone", "unknown time zone"]),
    ("schedule.yaml", set_(("timezone",), "UTC"), ["timezone must be 'Asia/Kolkata'", "TRD §3.2"]),
    ("schedule.yaml", set_(("watchdog_offset_min",), 5), ["watchdog_offset_min", "less than 0"]),
    ("schedule.yaml", set_(("watchdog_offset_min",), -20), ["watchdog", "before the build cutoff"]),
    ("schedule.yaml", set_(("steward", "time"), "07:00"), ["steward.time", "FR-SCH-05"]),
    ("schedule.yaml", set_(("steward", "day"), "sunday"), ["steward.day"]),
    ("sections.yaml", _swap_first_sections, ["FR-SEC-01"]),
    (
        "sections.yaml",
        append(("sections", 3, "keywords"), "funding"),
        ["'funding' appears more than once"],
    ),
    (
        "sections.yaml",
        set_(("important_top_n",), 9),
        ["important_top_n must not exceed section_cap"],
    ),
    ("sections.yaml", set_(("scoring", "weights", "recency"), -1), ["scoring.weights.recency"]),
    ("sections.yaml", set_(("sections", 0, "id"), "sport"), ["sections[0].id"]),
    (
        "providers.yaml",
        set_(("chains", "write_story"), ["groq/big"]),
        ["chains.write_story", "'groq/big'"],
    ),
    (
        "providers.yaml",
        set_(("chains", "review_story"), ["groq/qwen"]),
        ["chains.review_story", "FR-AI-02"],
    ),
    (
        "providers.yaml",
        set_(("chains", "new_facts"), ["groq/qwen", "groq/qwen"]),
        ["chains.new_facts", "more than once"],
    ),
    ("providers.yaml", del_(("chains", "judge_source")), ["chains.judge_source", "Field required"]),
    (
        "providers.yaml",
        set_(("providers", "groq", "secrets"), ["gsk_live_abc123"]),
        ["providers.groq.secrets[0]"],
    ),
    (
        "providers.yaml",
        set_(("providers", "groq", "base_url"), "http://api.groq.com"),
        ["providers.groq.base_url", "https://"],
    ),
    (
        "providers.yaml",
        set_(("providers", "workers_ai", "secrets"), ["CF_AI_TOKEN"]),
        ["providers.workers_ai", "{CF_ACCOUNT_ID}"],
    ),
    (
        "providers.yaml",
        set_(
            ("providers", "openai"),
            {"base_url": "https://x.example", "secrets": ["OPENAI_API_KEY"]},
        ),
        ["providers.openai (key)"],
    ),
    (
        "providers.yaml",
        set_(
            ("models", "mistral/main"),
            {
                "name": None,
                "maker": "mistral",
                "limit_kind": "requests",
                "limits": {"rpm": 0, "rpd": 0, "tpm": 0, "tpd": 0},
            },
        ),
        ["models.mistral/main", "'mistral'"],
    ),
    (
        "providers.yaml",
        set_(("models", "groq/qwen", "limits", "rpm"), -1),
        ["models.groq/qwen.limits.rpm"],
    ),
    ("providers.yaml", set_(("models", "groq/qwen", "name"), ""), ["models.groq/qwen.name"]),
    (
        "providers.yaml",
        _openrouter_model("meta-llama/llama-3.3-70b-instruct"),
        ["models.openrouter/main", "must end in ':free'", "free models only"],
    ),
    (
        "providers.yaml",
        _openrouter_model(":free"),
        ["models.openrouter/main", "must end in ':free'"],
    ),
    (
        "providers.yaml",
        _openrouter_model("meta-llama/llama-3.3-70b-instruct:FREE"),
        ["models.openrouter/main", "must end in ':free'"],
    ),
    (
        "providers.yaml",
        _openrouter_model("meta-llama/llama-3.3-70b-instruct:free-trial"),
        ["models.openrouter/main", "must end in ':free'"],
    ),
    (
        "providers.yaml",
        _workers_ai_named_without_maker,
        ["models.workers_ai/main", "maker must be set once name is set"],
    ),
    ("providers.yaml", set_(("models", "gemini/flash", "maker"), "Google"), ["gemini/flash.maker"]),
    (
        "providers.yaml",
        _requests_model_without_rpd,
        ["models.gemini/flash", "limit_kind 'requests' needs limits.rpd"],
    ),
    (
        "providers.yaml",
        set_(("models", "groq/qwen", "limits", "tpd"), None),
        ["models.groq/qwen", "limit_kind 'tokens' needs limits.tpd or limits.npd"],
    ),
    (
        "providers.yaml",
        set_(("models", "workers_ai/main", "limits", "npd"), None),
        ["models.workers_ai/main.limits", "at least one daily limit", "FR-AI-06"],
    ),
    (
        "providers.yaml",
        set_(("models", "groq/qwen", "limit_kind"), "neurons"),
        ["models.groq/qwen.limit_kind"],
    ),
    (
        "providers.yaml",
        _review_only_by_openai_makers,
        ["no model independent of writer 'groq/gpt-oss-120b'", "FR-AI-02"],
    ),
    (
        "providers.yaml",
        set_(("providers", "groq", "resets_at", "tz"), "Mars/Base"),
        ["providers.groq.resets_at.tz", "unknown time zone"],
    ),
    (
        "providers.yaml",
        set_(("providers", "groq", "resets_at", "time"), 0),
        ["providers.groq.resets_at.time", "HH:MM"],
    ),
    ("providers.yaml", set_(("providers", "groq", "edition_share"), 0), ["groq.edition_share"]),
    ("providers.yaml", set_(("providers", "groq", "edition_share"), 1.5), ["groq.edition_share"]),
    (
        "providers.yaml",
        set_(("providers", "gemini", "edition_share"), 1.0),
        ["providers.gemini.edition_share", "0.9"],
    ),
    (
        "providers.yaml",
        set_(("providers", "groq", "reset_tz"), "UTC"),
        ["providers.groq.reset_tz", "Extra inputs are not permitted"],
    ),
    ("budget.yaml", set_(("edition_caps", "max_calls"), 100), ["max_calls"]),
    ("budget.yaml", set_(("edition_caps", "max_tokens"), 300_000), ["max_tokens"]),
    (
        "budget.yaml",
        set_(("batching", "edition_caps", "max_calls"), 200),
        ["batching.edition_caps must not exceed edition_caps"],
    ),
    (
        "budget.yaml",
        set_(("batching", "writer_context_tokens"), 3000),
        ["writer_context_tokens must not exceed paragraph_token_budget"],
    ),
    ("budget.yaml", set_(("batching", "review_drafts_per_call"), 5), ["review_drafts_per_call"]),
    ("budget.yaml", set_(("batching", "review_drafts_per_call"), 2), ["review_drafts_per_call"]),
    ("budget.yaml", set_(("batching", "review_story"), "yes"), ["batching.review_story"]),
    ("budget.yaml", del_(("batching", "short_writer_context")), ["short_writer_context"]),
    (
        "budget.yaml",
        set_(("near_duplicate_paragraphs", "similarity"), 0.3),
        ["near_duplicate_paragraphs.similarity"],
    ),
    ("budget.yaml", set_(("max_facts_per_story",), 0), ["max_facts_per_story"]),
    ("budget.yaml", set_(("max_facts_per_story",), 26), ["max_facts_per_story"]),
    ("budget.yaml", del_(("paragraph_dedupe",)), ["paragraph_dedupe", "Field required"]),
    ("budget.yaml", set_(("paragraph_dedupe", "enabled"), "yes"), ["paragraph_dedupe.enabled"]),
    ("budget.yaml", set_(("ladder", "safety_factor"), 1.5), ["ladder.safety_factor"]),
    (
        "budget.yaml",
        del_(("steps_min", "a4_verifier")),
        ["steps_min.a4_verifier", "Field required"],
    ),
    (
        "budget.yaml",
        set_(("steps_min", "a1_collector"), 8.5),
        ["steps_min.a1_collector", "valid integer"],
    ),
    ("grouping.yaml", set_(("uncertain_min",), 0.9), ["uncertain_min must be below same_story"]),
    ("grouping.yaml", set_(("same_story",), 1.2), ["same_story", "less than or equal to 1"]),
    ("grouping.yaml", set_(("wire_credits",), []), ["wire_credits", "at least 1 item"]),
    (
        "grouping.yaml",
        append(("wire_credits",), {"text": "afp", "owner_group": "afp"}),
        ["wire_credits text", "more than once"],
    ),
    (
        "grouping.yaml",
        set_(("wire_credits", 0, "owner_group"), "Thomson Reuters"),
        ["wire_credits[0].owner_group"],
    ),
    ("grouping.yaml", set_(("wire_credits", 0, "text"), " "), ["wire_credits[0].text"]),
    (
        "grouping.yaml",
        set_(("memory_match", "min_shared_entities"), 0),
        ["memory_match.min_shared_entities"],
    ),
    (
        "models.yaml",
        set_(("embedding", "revision"), "main"),
        ["embedding.revision", "String should match pattern"],
    ),
    ("models.yaml", set_(("embedding", "model"), "all-MiniLM-L6-v2"), ["embedding.model"]),
    ("models.yaml", set_(("embedding", "decimals"), 12), ["embedding.decimals"]),
    ("models.yaml", set_(("entities", "labels"), []), ["entities.labels"]),
    (
        "models.yaml",
        set_(("entities", "labels"), ["ORG", "org"]),
        ["entities.labels[1]", "String should match pattern"],
    ),
    (
        "models.yaml",
        set_(("entities", "labels"), ["ORG", "ORG"]),
        ["entities.labels", "appears more than once"],
    ),
    ("models.yaml", set_(("entities", "version"), "3.8"), ["entities.version"]),
    ("models.yaml", set_(("torch_threads",), 0), ["torch_threads"]),
    (
        "exclusions.yaml",
        set_(("headline", "listicle_patterns"), ["(unclosed"]),
        ["headline.listicle_patterns[0]", "invalid regular expression"],
    ),
    ("exclusions.yaml", set_(("url_path_patterns",), ["opinion"]), ["url_path_patterns[0]"]),
    ("exclusions.yaml", append(("labels",), "Opinion"), ["labels", "more than once"]),
    ("exclusions.yaml", set_(("unsure_batch_size",), 0), ["unsure_batch_size"]),
    ("exclusions.yaml", set_(("unsure_batch_size",), 26), ["unsure_batch_size"]),
    ("exclusions.yaml", set_(("max_unsure_per_run",), 0), ["max_unsure_per_run"]),
    (
        "exclusions.yaml",
        append(("headline", "clickbait_phrases"), "Here's why"),
        ["clickbait_phrases"],
    ),
    ("banned_words.yaml", set_(("words",), []), ["words", "at least 1"]),
    ("banned_words.yaml", append(("words",), "   "), ["words[11]"]),
    ("banned_words.yaml", append(("vague_openers",), "this"), ["vague_openers", "more than once"]),
    (
        "aliases.yaml",
        set_(("aliases", "Amazon"), ["AWS"]),
        ["'AWS' already names", "one entity only"],
    ),
    ("aliases.yaml", set_(("aliases", "amazon web services"), ["Amazon AWS"]), ["listed twice"]),
    ("aliases.yaml", set_(("aliases", "Meta"), []), ["aliases.Meta"]),
    ("aliases.yaml", append(("stop_words",), "the"), ["stop_words", "more than once"]),
    (
        "limits.yaml",
        set_(("headline", "words", "min"), 20),
        ["headline.words", "min must not exceed max"],
    ),
    ("limits.yaml", set_(("bullets", "count"), "3"), ["bullets.count", "valid integer"]),
    ("fetch.yaml", set_(("user_agent",), "Mozilla/5.0"), ["user_agent"]),
    ("fetch.yaml", set_(("timeouts", "connect_s"), 0), ["timeouts.connect_s"]),
    ("fetch.yaml", set_(("timeouts", "total_s"), 5), ["timeouts", "total_s must not be less"]),
    ("fetch.yaml", set_(("timeouts", "total_s"), 0), ["timeouts.total_s"]),
    ("fetch.yaml", del_(("timeouts", "total_s")), ["timeouts.total_s"]),
    ("fetch.yaml", set_(("window", "first_run_hours"), 0), ["window.first_run_hours"]),
    ("fetch.yaml", set_(("window", "overlap_hours"), -1), ["window.overlap_hours"]),
    ("fetch.yaml", set_(("collect", "hn_items_per_list"), 0), ["collect.hn_items_per_list"]),
    ("fetch.yaml", set_(("collect", "max_fail_streak"), 0), ["collect.max_fail_streak"]),
    ("fetch.yaml", set_(("record", "max_items"), 11), ["record.max_items"]),
    ("fetch.yaml", set_(("record", "summary_chars"), 301), ["record.summary_chars"]),
    ("fetch.yaml", set_(("record", "article_chars"), 401), ["record.article_chars"]),
    ("fetch.yaml", set_(("record", "article_paragraphs"), 3), ["record.article_paragraphs"]),
    ("fetch.yaml", set_(("tracking_params",), ["UTM_*"]), ["tracking_params[0]"]),
    ("fetch.yaml", append(("tracking_params",), "ref"), ["tracking_params", "more than once"]),
    ("steward.yaml", set_(("feed_paths",), []), ["feed_paths", "at least 1"]),
    ("steward.yaml", set_(("feed_paths",), ["feed"]), ["feed_paths[0]"]),
    ("steward.yaml", append(("feed_paths",), "/feed"), ["feed_paths", "more than once"]),
    ("steward.yaml", set_(("recent_days",), 0), ["recent_days", "greater than 0"]),
    ("steward.yaml", set_(("min_recent_items",), 0), ["min_recent_items"]),
    ("steward.yaml", set_(("max_feed_candidates",), 0), ["max_feed_candidates"]),
    ("steward.yaml", set_(("max_evidence_shrink",), 1), ["max_evidence_shrink"]),
    ("seed_sources.yaml", _duplicate_seed_id, ["'reuters' appears more than once"]),
    ("seed_sources.yaml", _company_blog_as_evidence, ["FR-SRC-03"]),
    ("seed_sources.yaml", _evidence_without_tier, ["sources[0]", "tier"]),
    ("seed_sources.yaml", _thin_world_coverage, ["'world'", "FR-STW-03"]),
    (
        "seed_sources.yaml",
        set_(("sources", 0, "homepage"), "http://reuters.com"),
        ["sources[0].homepage", "https://"],
    ),
    ("seed_sources.yaml", set_(("sources", 0, "language"), "de"), ["sources[0].language"]),
    ("seed_sources.yaml", set_(("sources", 0, "sections"), ["sport"]), ["sources[0].sections[0]"]),
    (
        "seed_sources.yaml",
        set_(("sources", 0, "sections"), ["world", "world"]),
        ["sources[0]", "more than once"],
    ),
    ("seed_sources.yaml", set_(("sources", 0, "id"), "Reuters"), ["sources[0].id"]),
    ("seed_sources.yaml", set_(("sources", 0, "paywalled"), "partly"), ["sources[0].paywalled"]),
    ("seed_sources.yaml", set_(("sources", 0, "tier"), 3), ["sources[0].tier"]),
    (
        "seed_sources.yaml",
        set_(("sources", 0, "feed_hint"), "http://feeds.example.com/rss"),
        ["sources[0].feed_hint", "https://"],
    ),
    (
        "seed_sources.yaml",
        del_(("sources", 0, "disabled_reason")),
        ["sources[0]", "disabled_reason"],
    ),
    ("seed_sources.yaml", set_(("sources", 0, "enabled"), True), ["sources[0]", "enabled: false"]),
    ("seed_sources.yaml", set_(("sources", 0, "enabled"), "no"), ["sources[0].enabled"]),
]


@pytest.mark.parametrize(
    "name",
    ["meta-llama/llama-3.3-70b-instruct:free", "mistralai/mistral-7b-instruct:free", "x:free"],
)
def test_openrouter_accepts_free_model_ids(tmp_path: Path, name: str) -> None:
    data = _original("providers.yaml")
    _openrouter_model(name)(data)
    path = tmp_path / "providers.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")

    loaded = load_file(path, ProvidersConfig)

    assert loaded.models["openrouter/main"].name == name


def test_free_suffix_is_checked_for_openrouter_only(tmp_path: Path) -> None:
    # Other providers' model names have no such suffix (a Groq model is not named ":free").
    data = _original("providers.yaml")
    data["models"]["groq/qwen"]["name"] = "qwen/qwen3-32b"
    path = tmp_path / "providers.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")

    assert load_file(path, ProvidersConfig).models["groq/qwen"].name == "qwen/qwen3-32b"


@pytest.mark.parametrize(("filename", "mutate", "fragments"), INVALID_CASES)
def test_invalid_file_fails_naming_file_and_field(
    tmp_path: Path,
    filename: str,
    mutate: Callable[[dict[str, Any]], None],
    fragments: list[str],
) -> None:
    data = _original(filename)
    mutate(data)
    path = tmp_path / filename
    path.write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")
    model = next(model for name, model in CONFIG_FILES.values() if name == filename)

    with pytest.raises(ConfigError) as caught:
        load_file(path, model)

    message = str(caught.value)
    assert str(path) in message
    for fragment in fragments:
        assert fragment in message


# ---- Unreadable or malformed YAML ------------------------------------------------------------

YAML_CASES = [
    ("timezone: [Asia/Kolkata\n", ["invalid YAML", "line 2"]),
    ("timezone: Asia/Kolkata\ntimezone: UTC\n", ["duplicate key 'timezone'", "line 2, column 1"]),
    ("steward:\n  day: sun\n  day: mon\n", ["duplicate key 'day'", "line 3"]),
    ("sources:\n  - id: a\n    id: b\n", ["duplicate key 'id'", "line 3"]),
    ("", ["file is empty"]),
    ("# only a comment\n", ["file is empty"]),
    ("- a\n- b\n", ["top level must be a mapping", "list"]),
    ("just text\n", ["top level must be a mapping", "str"]),
    ("a: !!python/object/apply:os.system ['echo hi']\n", ["invalid YAML"]),
    ("? [a, b]\n: 1\n", ["invalid YAML", "unhashable"]),
]


@pytest.mark.parametrize(("text", "fragments"), YAML_CASES)
def test_bad_yaml_fails_naming_file(tmp_path: Path, text: str, fragments: list[str]) -> None:
    path = tmp_path / "schedule.yaml"
    path.write_text(text, encoding="utf-8")

    with pytest.raises(ConfigError) as caught:
        load_file(path, StrictModel)

    message = str(caught.value)
    assert message.startswith(str(path))
    for fragment in fragments:
        assert fragment in message


def test_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match=r"schedule\.yaml: file not found"):
        load_file(tmp_path / "schedule.yaml", StrictModel)


def test_file_not_utf8(tmp_path: Path) -> None:
    path = tmp_path / "aliases.yaml"
    path.write_bytes(b"aliases: {\xff: [x]}\n")
    with pytest.raises(ConfigError, match=r"aliases\.yaml: not valid UTF-8"):
        load_file(path, StrictModel)


def test_unreadable_file(tmp_path: Path) -> None:
    path = tmp_path / "fetch.yaml"
    path.mkdir()
    with pytest.raises(ConfigError, match=r"fetch\.yaml: cannot read file"):
        load_file(path, StrictModel)


def test_errors_at_top_level_are_labelled(tmp_path: Path) -> None:
    path = tmp_path / "x.yaml"
    path.write_text("a: 1\n", encoding="utf-8")
    with pytest.raises(ConfigError) as caught:
        load_file(path, StrictModel)
    assert "a: Extra inputs are not permitted" in str(caught.value)


# ---- The whole config directory ---------------------------------------------------------------


@pytest.fixture
def config_copy(tmp_path: Path) -> Path:
    target = tmp_path / "config"
    shutil.copytree(CONFIG_DIR, target)
    return target


def _rewrite(config_dir: Path, filename: str, mutate: Callable[[dict[str, Any]], None]) -> None:
    data = _original(filename)
    mutate(data)
    (config_dir / filename).write_text(yaml.safe_dump(data, allow_unicode=True), encoding="utf-8")


def test_copied_config_loads(config_copy: Path) -> None:
    assert isinstance(load_config(config_copy), Config)


def test_two_builds_cap_edition_share_at_half(config_copy: Path) -> None:
    _rewrite(config_copy, "schedule.yaml", set_(("builds_per_day",), 2))
    with pytest.raises(ConfigError, match=r"providers\.gemini.*above 0\.5"):
        load_config(config_copy)

    def use_half(data: dict[str, Any]) -> None:
        for provider in data["providers"].values():
            provider["edition_share"] = 0.5

    _rewrite(config_copy, "providers.yaml", use_half)
    assert load_config(config_copy).schedule.builds_per_day == 2


def test_every_invalid_file_is_reported(config_copy: Path) -> None:
    _rewrite(config_copy, "limits.yaml", del_(("bullets",)))
    (config_copy / "fetch.yaml").unlink()

    with pytest.raises(ConfigError) as caught:
        load_config(config_copy)

    message = str(caught.value)
    assert "limits.yaml" in message
    assert "bullets: Field required" in message
    assert "fetch.yaml: file not found" in message


CROSS_FILE_CASES = [
    (
        "budget.yaml",
        set_(("steps_min", "a4_verifier"), 30),
        ["budget.yaml steps_min total", "build window in schedule.yaml (75 min)"],
    ),
    (
        "schedule.yaml",
        set_(("editions", "daily", "cutoff"), "07:30"),
        ["exceeds the daily build window", "(60 min)"],
    ),
    (
        "budget.yaml",
        set_(("fallback_before_cutoff_min",), 75),
        ["fallback_before_cutoff_min must be shorter than the daily build window"],
    ),
    (
        "sections.yaml",
        set_(("section_cap",), 5),
        ["short_brief_from_rank must not exceed section_cap"],
    ),
    (
        "stores.yaml",
        set_(("registry_min_sources",), 10_000),
        ["registry_min_sources (10000) exceeds", "seed_sources.yaml"],
    ),
    (
        "grouping.yaml",
        set_(("wire_credits", 2, "owner_group"), "agence-france-presse"),
        ["owner_group 'agence-france-presse'", "not an owner group in seed_sources.yaml"],
    ),
    (
        "grouping.yaml",
        set_(("wire_credits", 2, "owner_group"), "google"),
        ["owner_group 'google'", "has only discovery sources"],
    ),
    (
        "grouping.yaml",
        set_(("agency_copies", "agencies", 2, "owner_group"), "agence-france-presse"),
        ["wire_credits: owner_group 'afp'", "is not in agency_copies.agencies"],
    ),
]


@pytest.mark.parametrize(("filename", "mutate", "fragments"), CROSS_FILE_CASES)
def test_files_that_disagree_fail(
    config_copy: Path,
    filename: str,
    mutate: Callable[[dict[str, Any]], None],
    fragments: list[str],
) -> None:
    _rewrite(config_copy, filename, mutate)

    with pytest.raises(ConfigError) as caught:
        load_config(config_copy)

    message = str(caught.value)
    assert str(config_copy) in message
    for fragment in fragments:
        assert fragment in message
