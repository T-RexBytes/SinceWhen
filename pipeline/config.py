"""Config files in `config/`: strict Pydantic models and a validating loader (TRD §8, NFR-09).

Every tunable value lives in a YAML file in `config/`. Each file is read with PyYAML's safe
loader (after a check that rejects duplicate keys) and validated against a strict model: no
type coercion, unknown keys rejected, values range-checked. Any problem raises `ConfigError`
with a message naming the file and the field, so an invalid config fails the run at start
with a clear message instead of misbehaving later.

`load_config()` loads all files and also checks that they agree with each other (for example,
that the step time budgets fit the build window).
"""

import re
from collections.abc import Iterable
from datetime import time
from pathlib import Path
from typing import Annotated, Literal, Self
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
    ValidationError,
    model_validator,
)

# Defined with the other typed errors (TRD §3.3); re-exported so `pipeline.config.ConfigError`
# keeps working.
from pipeline.errors import ConfigError as ConfigError

CONFIG_DIR = Path(__file__).resolve().parent.parent / "config"

# The one time zone of the schedule, edition keys and `release_at` (TRD §3.2). A contract, not
# a tunable: `pipeline.clock.IST` is built from it.
IST_ZONE_NAME = "Asia/Kolkata"


# ---- Shared types -------------------------------------------------------------------------

SectionId = Literal["world", "tools_agents", "research", "tech", "industry_policy"]

# Fixed section order (FR-SEC-01). A contract, not a tunable: sections.yaml must match it.
SECTION_ORDER: tuple[SectionId, ...] = (
    "world",
    "tools_agents",
    "research",
    "tech",
    "industry_policy",
)

# Every section needs evidence from at least this many owner groups (FR-STW-03).
MIN_EVIDENCE_OWNER_GROUPS = 3

# Categories that can only be discovery: company blogs (FR-SRC-03), community sites and
# forums (FR-SRC-04: never evidence) and preprint listings.
DISCOVERY_ONLY_CATEGORIES = frozenset({"company_blog", "community", "preprint"})


class StrictModel(BaseModel):
    """Base for every config model: no coercion, no unknown keys, immutable."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)


Text = Annotated[str, Field(min_length=1, pattern=r"\S")]
Slug = Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")]
Similarity = Annotated[float, Field(ge=0, le=1)]
PositiveInt = Annotated[int, Field(gt=0)]
NonNegativeInt = Annotated[int, Field(ge=0)]

_HHMM = re.compile(r"([01]\d|2[0-3]):([0-5]\d)")


def _parse_clock_time(value: object) -> time:
    if isinstance(value, time) and value.tzinfo is None and not (value.second or value.microsecond):
        return value
    # YAML reads an unquoted 06:30 as the base-60 integer 390, so times must be quoted strings.
    if not isinstance(value, str) or not _HHMM.fullmatch(value):
        raise ValueError(f'expected a quoted 24-hour "HH:MM" time such as "06:30", got {value!r}')
    hours, minutes = value.split(":")
    return time(int(hours), int(minutes))


ClockTime = Annotated[
    time,
    BeforeValidator(_parse_clock_time),
    PlainSerializer(lambda value: value.isoformat(timespec="minutes"), when_used="json"),
]


def _check_time_zone(value: str) -> str:
    try:
        ZoneInfo(value)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError(
            f"unknown time zone {value!r} (use an IANA name such as 'Asia/Kolkata')"
        ) from None
    return value


TimeZoneName = Annotated[str, AfterValidator(_check_time_zone)]


def _check_https_url(value: str) -> str:
    parts = urlsplit(value)
    if parts.scheme != "https" or not parts.netloc or any(c.isspace() for c in value):
        raise ValueError(f"must be an https:// URL with a host, got {value!r}")
    return value


HttpsUrl = Annotated[str, AfterValidator(_check_https_url)]


def _check_regex(value: str) -> str:
    try:
        re.compile(value)
    except re.error as exc:
        raise ValueError(f"invalid regular expression {value!r}: {exc}") from exc
    return value


Regex = Annotated[str, Field(min_length=1), AfterValidator(_check_regex)]


def _minutes(t: time) -> int:
    return t.hour * 60 + t.minute


def _require_unique(values: Iterable[str], what: str) -> None:
    """Raise if two values are equal ignoring case."""
    seen: set[str] = set()
    for value in values:
        key = value.casefold()
        if key in seen:
            raise ValueError(f"{what}: {value!r} appears more than once")
        seen.add(key)


# ---- schedule.yaml (PF §2, AR §4.1) ---------------------------------------------------------


class EditionTimes(StrictModel):
    start: ClockTime
    cutoff: ClockTime
    release: ClockTime

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.start < self.cutoff < self.release:
            raise ValueError("times must be in the order start < cutoff < release")
        return self

    @property
    def build_minutes(self) -> int:
        """Minutes from build start to cutoff (the build window)."""
        return _minutes(self.cutoff) - _minutes(self.start)


class Editions(StrictModel):
    daily: EditionTimes


class StewardSlot(StrictModel):
    day: Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    time: ClockTime


class ScheduleConfig(StrictModel):
    timezone: TimeZoneName
    editions: Editions
    steward: StewardSlot
    watchdog_offset_min: Annotated[int, Field(lt=0)]
    retention_days: PositiveInt
    builds_per_day: Annotated[int, Field(ge=1, le=2)] = 1

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        # TRD §3.2: editions are keyed, cut off and released in IST (`release_at` is written
        # with +05:30), so the schedule's times can only be IST times.
        if self.timezone != IST_ZONE_NAME:
            raise ValueError(
                f"timezone must be {IST_ZONE_NAME!r} (TRD §3.2: edition times are IST), "
                f"got {self.timezone!r}"
            )
        times = self.editions.daily
        watchdog = _minutes(times.release) + self.watchdog_offset_min
        if watchdog < _minutes(times.cutoff):
            raise ValueError(
                f"watchdog_offset_min {self.watchdog_offset_min} puts the watchdog "
                "before the build cutoff; it must run between cutoff and release"
            )
        # FR-SCH-05: the Steward runs outside the daily build window.
        if times.start <= self.steward.time <= times.release:
            raise ValueError("steward.time falls inside the daily build window (FR-SCH-05)")
        return self


# ---- sections.yaml (PF §6.6, TRD §7.7) -------------------------------------------------------


class Section(StrictModel):
    id: SectionId
    title: Text
    # Rule keywords that place a story in this section (A6 Editor). World has no keywords.
    keywords: list[Text] = []


class ScoringWeights(StrictModel):
    independent_count: Annotated[float, Field(ge=0)]
    places_found: Annotated[float, Field(ge=0)]
    recency: Annotated[float, Field(ge=0)]
    update_of_important: Annotated[float, Field(ge=0)]
    confirmed_facts: Annotated[float, Field(ge=0)]
    coverage: Annotated[float, Field(ge=0)]
    soft_news_penalty: Annotated[float, Field(ge=0)]


class Scoring(StrictModel):
    weights: ScoringWeights
    recency_hours: Annotated[float, Field(gt=0)]
    coverage_cap: PositiveInt


UrlPathPattern = Annotated[str, Field(pattern=r"^/[a-z0-9-]+/$")]


class SoftNews(StrictModel):
    url_path_patterns: list[UrlPathPattern]
    headline_patterns: list[Regex]


class SectionsConfig(StrictModel):
    sections: list[Section]
    tech_topics: list[Text]
    trending_size: PositiveInt
    section_cap: PositiveInt
    forming_cap: PositiveInt
    max_per_topic: PositiveInt
    important_top_n: PositiveInt
    soft_news: SoftNews
    scoring: Scoring

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        ids = tuple(section.id for section in self.sections)
        if ids != SECTION_ORDER:
            raise ValueError(
                f"sections must be exactly {', '.join(SECTION_ORDER)} in that order "
                f"(FR-SEC-01), got {', '.join(ids) or 'none'}"
            )
        _require_unique(
            (k for section in self.sections for k in section.keywords),
            "sections keywords (a keyword may belong to one section only)",
        )
        if self.important_top_n > self.section_cap:
            raise ValueError("important_top_n must not exceed section_cap")
        return self

    def title(self, section: SectionId) -> str:
        return next(s.title for s in self.sections if s.id == section)


# ---- providers.yaml (AR §6, TRD §6) ----------------------------------------------------------

ProviderName = Literal["gemini", "groq", "workers_ai", "openrouter"]
# Secret *names* only (TRD §14). The pattern also rejects a pasted key value.
SecretName = Annotated[str, Field(pattern=r"^[A-Z][A-Z0-9_]*$")]
ModelKey = Annotated[str, Field(pattern=r"^[a-z_]+/[A-Za-z0-9._-]+$")]

# Providers whose model names must carry a suffix that marks a free model (TRD §6.1). A contract,
# not a tunable: OpenRouter also serves paid models, and only `:free` ones may ever be called.
FREE_MODEL_SUFFIX: dict[str, str] = {"openrouter": ":free"}


# Documented levels by model ID (docs/blocks/ai-layer.md, Gemini thinking levels).
THINKING_LEVELS: dict[str, frozenset[str]] = {
    "gemini-3.8-flash": frozenset({"low", "medium", "high"}),
    "gemini-3.5-flash-lite": frozenset({"minimal", "low", "medium", "high"}),
    "gemini-3.1-flash-lite": frozenset({"minimal", "low", "medium", "high"}),
}


def _is_free_model(name: str, suffix: str) -> bool:
    """A free model id is a model name followed by the suffix (the bare suffix is no model)."""
    return name.endswith(suffix) and len(name) > len(suffix)


def _provider_of(model_key: str) -> str:
    return model_key.split("/", 1)[0]


def _check_request(key: str, model: "AiModel") -> None:
    """A `request` block may only set the field its provider's API takes: `reasoning_effort`
    for Groq's gpt-oss models, `reasoning` for OpenRouter, `thinking_level` for Gemini 3 and
    later (not Gemma). Anything else is refused at load."""
    request = model.request
    assert request is not None
    provider = _provider_of(key)
    if request.reasoning_effort is not None:
        if provider != "groq":
            raise ValueError(f"models.{key}: request.reasoning_effort is only for Groq models")
        if model.name is not None and not model.name.startswith("openai/gpt-oss-"):
            raise ValueError(
                f"models.{key}: request.reasoning_effort is only for Groq's gpt-oss models, "
                f"got {model.name!r}"
            )
    if request.reasoning is not None and provider != "openrouter":
        raise ValueError(f"models.{key}: request.reasoning is only for OpenRouter models")
    if request.thinking_level is not None:
        if provider != "gemini":
            raise ValueError(f"models.{key}: request.thinking_level is only for Gemini models")
        if model.name is not None:
            match = re.match(r"gemini-(\d+)", model.name)
            if match is None or int(match.group(1)) < 3:
                raise ValueError(
                    f"models.{key}: request.thinking_level is only for Gemini 3 or later models, "
                    f"got {model.name!r}"
                )
            allowed = THINKING_LEVELS.get(model.name, frozenset())
            if request.thinking_level not in allowed:
                raise ValueError(
                    f"models.{key}: request.thinking_level {request.thinking_level!r} is not "
                    f"documented for {model.name!r}; documented levels: {sorted(allowed)}"
                )


class ResetsAt(StrictModel):
    """When a provider's daily limits reset: a clock time in an IANA zone (TRD §6.5)."""

    time: ClockTime
    tz: TimeZoneName


class Provider(StrictModel):
    base_url: HttpsUrl
    # The first secret is the API token; others are extra values such as an account ID.
    secrets: Annotated[list[SecretName], Field(min_length=1)]
    resets_at: ResetsAt
    # The fraction of each model's daily pool one edition may use (TRD §6.5).
    edition_share: Annotated[float, Field(gt=0, le=0.9)] = 0.5
    # Per-call timeout in seconds (TRD §6.4) and the largest reply body a client reads, in bytes:
    # provider replies are untrusted input (TRD §12).
    timeout_s: Annotated[float, Field(gt=0)] = 60.0
    max_response_bytes: PositiveInt = 1_000_000

    @model_validator(mode="after")
    def _placeholders_are_secrets(self) -> Self:
        _require_unique(self.secrets, "secrets")
        for name in re.findall(r"\{([^}]*)\}", self.base_url):
            if name not in self.secrets:
                raise ValueError(
                    f"base_url placeholder {{{name}}} is not one of this provider's secrets"
                )
        return self


class ModelLimits(StrictModel):
    """Per-model limits; null means the provider sets no limit of that kind (TRD §6.5)."""

    rpm: NonNegativeInt | None
    rpd: NonNegativeInt | None
    tpm: NonNegativeInt | None
    tpd: NonNegativeInt | None
    # Neurons per day (Cloudflare Workers AI counts use in neurons, not tokens).
    npd: NonNegativeInt | None = None

    @model_validator(mode="after")
    def _has_a_daily_limit(self) -> Self:
        # FR-AI-06: every pool is bounded per day, so the ledger can keep under it.
        if self.rpd is None and self.tpd is None and self.npd is None:
            raise ValueError("at least one daily limit (rpd, tpd or npd) must be set (FR-AI-06)")
        return self


ReasoningEffort = Literal["low", "medium", "high"]


class OpenRouterReasoning(StrictModel):
    """OpenRouter's `reasoning` object. `exclude` true makes the model reason without returning
    the reasoning text (the reasoning tokens are still billed to the cap)."""

    effort: ReasoningEffort
    exclude: bool = False


# Gemini's `thinkingLevel` (generationConfig.thinkingConfig). The REST enum is MINIMAL, LOW,
# MEDIUM, HIGH; the config spells them in lower case like the other options.
ThinkingLevel = Literal["minimal", "low", "medium", "high"]


class ModelRequest(StrictModel):
    """Extra request fields for one model (`request` in providers.yaml), sent only when set.

    Only these three exist, and each belongs to one provider (checked by `ProvidersConfig`):
    `reasoning_effort` for Groq's gpt-oss models (top-level field), `reasoning` for OpenRouter
    (top-level object) and `thinking_level` for Gemini 3 and later (sent inside
    `generationConfig`, as `thinkingConfig.thinkingLevel`). Reasoning models spend the output cap
    on reasoning before any text, so these keep the reasoning short (FR-AI-01).
    """

    reasoning_effort: ReasoningEffort | None = None
    reasoning: OpenRouterReasoning | None = None
    thinking_level: ThinkingLevel | None = None

    def body_fields(self) -> dict[str, object]:
        """The request fields this block sets, and nothing for the ones left unset. The Gemini
        `thinkingConfig` belongs inside `generationConfig`; the client merges it there."""
        fields: dict[str, object] = {}
        if self.reasoning_effort is not None:
            fields["reasoning_effort"] = self.reasoning_effort
        if self.reasoning is not None:
            fields["reasoning"] = {
                "effort": self.reasoning.effort,
                "exclude": self.reasoning.exclude,
            }
        if self.thinking_level is not None:
            fields["thinkingConfig"] = {"thinkingLevel": self.thinking_level.upper()}
        return fields


class AiModel(StrictModel):
    # The provider's model name; null until chosen at setup (RUNBOOK §3). A model without a
    # name is never called.
    name: Text | None
    # The company that made the model (not the host): writer independence compares it
    # (FR-AI-02, TRD §6.4). Null only while the model is not chosen.
    maker: Slug | None
    # The daily limit that runs out first: `requests` pools take few, large calls; `tokens`
    # pools (tokens or neurons) take many small ones (TRD §6.4).
    limit_kind: Literal["requests", "tokens"]
    limits: ModelLimits
    # Optional extra request fields for this model (see ModelRequest). Absent = none sent.
    request: ModelRequest | None = None

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.name is not None and self.maker is None:
            raise ValueError("maker must be set once name is set (FR-AI-02)")
        if self.limit_kind == "requests" and self.limits.rpd is None:
            raise ValueError("limit_kind 'requests' needs limits.rpd")
        if self.limit_kind == "tokens" and self.limits.tpd is None and self.limits.npd is None:
            raise ValueError("limit_kind 'tokens' needs limits.tpd or limits.npd")
        return self


Chain = Annotated[list[ModelKey], Field(min_length=1)]


class Chains(StrictModel):
    """Ordered model chain per AI job (AR §6.2, PROMPTS.md)."""

    gate_unsure: Chain
    group_confirm: Chain
    extract_facts: Chain
    new_facts: Chain
    section_tiebreak: Chain
    write_story: Chain
    review_story: Chain
    judge_source: Chain


class CircuitBreaker(StrictModel):
    failures: PositiveInt = 2
    cooldown_s: PositiveInt = 300


class ProvidersConfig(StrictModel):
    providers: dict[ProviderName, Provider]
    models: dict[ModelKey, AiModel]
    chains: Chains
    circuit_breaker: CircuitBreaker = Field(default_factory=CircuitBreaker)

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        for key, model in self.models.items():
            provider = _provider_of(key)
            if provider not in self.providers:
                raise ValueError(f"models.{key}: provider {provider!r} is not defined in providers")
            suffix = FREE_MODEL_SUFFIX.get(provider)
            if suffix and model.name is not None and not _is_free_model(model.name, suffix):
                raise ValueError(
                    f"models.{key}: {provider} model names must end in {suffix!r} "
                    f"(free models only), got {model.name!r}"
                )
        for key, model in self.models.items():
            if model.request is not None:
                _check_request(key, model)
        for job, chain in self.chains:
            for key in chain:
                if key not in self.models:
                    raise ValueError(f"chains.{job}: model {key!r} is not defined in models")
            if len(set(chain)) != len(chain):
                raise ValueError(f"chains.{job}: a model appears more than once")
        # FR-AI-02: the reviewer is never the writer's provider, so the review chain needs at
        # least two providers to always have one left.
        if len({_provider_of(key) for key in self.chains.review_story}) < 2:
            raise ValueError("chains.review_story must include at least two providers (FR-AI-02)")
        # ...and never a model by the writer's maker: every possible writer must leave at
        # least one reviewer from a different company (TRD §6.4). A writer with no maker is
        # not chosen yet (a named model must have one), so it is never called and not checked.
        for writer in self.chains.write_story:
            if self.models[writer].maker is None:
                continue
            if not any(self.independent(writer, r) for r in self.chains.review_story):
                raise ValueError(
                    f"chains.review_story has no model independent of writer {writer!r} "
                    "(a different provider and a different maker, FR-AI-02)"
                )
        return self

    def independent(self, writer: str, reviewer: str) -> bool:
        """True if `reviewer` may review a draft by `writer`: other provider, other maker.

        Conservative: if either maker is unknown (null), independence cannot be shown, so False.
        """
        if _provider_of(writer) == _provider_of(reviewer):
            return False
        writer_maker = self.models[writer].maker
        reviewer_maker = self.models[reviewer].maker
        return (
            writer_maker is not None
            and reviewer_maker is not None
            and writer_maker != reviewer_maker
        )

    @property
    def unconfigured_models(self) -> list[str]:
        """Model keys whose provider model name has not been set yet."""
        return sorted(key for key, model in self.models.items() if model.name is None)


# ---- budget.yaml (TRD §5.2, §6.6; AR §5.3, §7.1) ---------------------------------------------


class StepBudgets(StrictModel):
    """Time budget per step, in minutes (TRD §5.2)."""

    a1_collector: PositiveInt
    a2_gatekeeper: PositiveInt
    a3_grouper: PositiveInt
    a4_verifier: PositiveInt
    a5_historian: PositiveInt
    a6_editor: PositiveInt
    a7_writer: PositiveInt
    a8_auditor: PositiveInt
    a9_assembler: PositiveInt
    publisher: PositiveInt

    @property
    def total(self) -> int:
        return sum(minutes for _, minutes in self)


class EditionCaps(StrictModel):
    max_calls: PositiveInt
    max_tokens: PositiveInt

    def within(self, other: Self) -> bool:
        return self.max_calls <= other.max_calls and self.max_tokens <= other.max_tokens


class JobEstimate(StrictModel):
    calls: NonNegativeInt
    tokens: NonNegativeInt


class JobEstimates(StrictModel):
    """Default worst-case AI use per edition, until Run Logs give real averages (TRD §6.6)."""

    gate_unsure: JobEstimate
    group_confirm: JobEstimate
    extract_facts: JobEstimate
    new_facts: JobEstimate
    section_tiebreak: JobEstimate
    write_story: JobEstimate
    review_story: JobEstimate
    rewrites: JobEstimate


class Ladder(StrictModel):
    safety_factor: Annotated[float, Field(gt=0, le=1)]
    # Level 2: stories ranked this or lower in a section get a short brief (PF §5.2).
    short_brief_from_rank: PositiveInt
    card_tokens_saved: NonNegativeInt
    short_brief_tokens_saved: NonNegativeInt


class ParagraphDedupe(StrictModel):
    """A4 removal of identical or normalised-identical paragraphs before `extract_facts`
    (TRD §6.7 item 3).

    On by default. It keeps the bar and layout identical but changes what the model sees, so
    the M2 eval harness (T-M2-18) must confirm text quality; turn it off if it does not.
    """

    enabled: bool


class NearDuplicateParagraphs(StrictModel):
    """Optional A4 dedupe of near-identical paragraphs by local embeddings (TRD §6.7 item 3).

    Off by default: adopted only after the eval harness shows no loss of text quality.
    """

    enabled: bool
    similarity: Annotated[float, Field(gt=0.5, le=1)]


class Batching(StrictModel):
    """Batching switches (TRD §6.8). Off by default; each is turned on only after the eval
    harness scores it at or above the baseline."""

    review_story: bool
    review_drafts_per_call: Annotated[int, Field(ge=3, le=4)]
    tiebreak_and_new_facts: bool
    short_writer_context: bool
    writer_context_tokens: PositiveInt
    # The caps that replace `edition_caps` when all three switches are on.
    edition_caps: EditionCaps

    @property
    def all_on(self) -> bool:
        return self.review_story and self.tiebreak_and_new_facts and self.short_writer_context


class SmokeBudget(StrictModel):
    """Minutes the live smoke test (`python -m pipeline smoke`, T-M2-20) may spend. The smoke
    workflow times out at 30 minutes, so `total_min` stays below that."""

    providers_min: PositiveInt
    chains_min: PositiveInt
    collect_min: PositiveInt
    # The Steward's setup run has no step in `steps_min`; this limit stops discovery between
    # seeds, and the seeds not reached are reported as not tried.
    steward_setup_min: PositiveInt
    total_min: Annotated[int, Field(ge=1, le=29)]

    @model_validator(mode="after")
    def _fits(self) -> Self:
        for name in ("providers_min", "chains_min", "collect_min"):
            if getattr(self, name) > self.total_min:
                raise ValueError(f"smoke.{name} must not exceed smoke.total_min")
        if self.steward_setup_min > self.collect_min:
            raise ValueError("smoke.steward_setup_min must not exceed smoke.collect_min")
        return self


class BudgetConfig(StrictModel):
    steps_min: StepBudgets
    margin_min: NonNegativeInt
    fallback_before_cutoff_min: NonNegativeInt
    edition_caps: EditionCaps
    job_estimates: JobEstimates
    ladder: Ladder
    # The Source Steward's weekly `judge_source` use (TRD §6.4), from Sunday's Gemini pool.
    steward_weekly: JobEstimate
    paragraph_token_budget: PositiveInt
    # Most facts A4 keeps from one `extract_facts` call (A4 truncates the output to this many,
    # and the prompt asks for no more). It is also what makes the upper bound of a story's
    # `confirmed_facts` sound when A4 selects which stories can still be shown (TRD §6.7
    # item 5). The cap keeps the answer inside the job's 1,500 output tokens (PROMPTS.md).
    max_facts_per_story: Annotated[int, Field(ge=1, le=25)]
    paragraph_dedupe: ParagraphDedupe
    near_duplicate_paragraphs: NearDuplicateParagraphs
    batching: Batching
    smoke: SmokeBudget

    @property
    def active_caps(self) -> EditionCaps:
        """The per-edition caps in force: the batched caps only when every switch is on."""
        return self.batching.edition_caps if self.batching.all_on else self.edition_caps

    @model_validator(mode="after")
    def _batching_fits(self) -> Self:
        if not self.batching.edition_caps.within(self.edition_caps):
            raise ValueError("batching.edition_caps must not exceed edition_caps")
        if self.batching.writer_context_tokens > self.paragraph_token_budget:
            raise ValueError(
                "batching.writer_context_tokens must not exceed paragraph_token_budget"
            )
        return self

    @model_validator(mode="after")
    def _estimates_fit_caps(self) -> Self:
        calls = sum(estimate.calls for _, estimate in self.job_estimates)
        tokens = sum(estimate.tokens for _, estimate in self.job_estimates)
        if calls > self.edition_caps.max_calls:
            raise ValueError(
                f"job_estimates total {calls} calls, above edition_caps.max_calls "
                f"{self.edition_caps.max_calls}"
            )
        if tokens > self.edition_caps.max_tokens:
            raise ValueError(
                f"job_estimates total {tokens} tokens, above edition_caps.max_tokens "
                f"{self.edition_caps.max_tokens}"
            )
        return self


# ---- grouping.yaml (TRD §7.2, §7.3; A3, A5) --------------------------------------------------


class MemoryMatch(StrictModel):
    """A5 Historian: same story as one in Story Memory."""

    similarity: Similarity
    min_shared_entities: PositiveInt
    # Or: this share of today's evidence articles was already printed with the stored story.
    same_articles: Annotated[float, Field(gt=0, le=1)]


class WireCreditConfig(StrictModel):
    """A credit line that marks an item as a copy of a wire's story (TRD §7.2)."""

    # Matched literally (case-sensitive), never inside a longer word.
    text: Text
    owner_group: Slug


class AgencyConfig(StrictModel):
    """A news agency whose copies must count once: the owner group they merge into, and the
    names it is credited under in an article page."""

    owner_group: Slug
    names: Annotated[list[Text], Field(min_length=1)]


class AgencyCopiesConfig(StrictModel):
    """A4: detecting agency copies in downloaded article pages (TRD §7.2; rules/copies.py)."""

    agencies: Annotated[list[AgencyConfig], Field(min_length=1)]
    head_chars: PositiveInt
    tail_chars: PositiveInt
    max_credit_line_chars: PositiveInt
    shingle_words: Annotated[int, Field(ge=3)]
    min_words: PositiveInt
    same_text_containment: Annotated[float, Field(gt=0, le=1)]

    @model_validator(mode="after")
    def _unique(self) -> Self:
        _require_unique((a.owner_group for a in self.agencies), "agencies owner_group")
        _require_unique((n for a in self.agencies for n in a.names), "agencies names")
        if self.min_words < self.shingle_words:
            raise ValueError("min_words must be at least shingle_words")
        return self


class DoubtfulMatch(StrictModel):
    headline_min: Similarity
    min_items: Annotated[int, Field(ge=2)]
    window_hours: PositiveInt


class GroupingConfig(StrictModel):
    same_story: Similarity
    uncertain_min: Similarity
    min_shared_entities: PositiveInt
    window_hours: PositiveInt
    max_span_hours: PositiveInt
    republished_similarity: Similarity
    wire_credits: Annotated[list[WireCreditConfig], Field(min_length=1)]
    agency_copies: AgencyCopiesConfig
    memory_match: MemoryMatch
    doubtful_match: DoubtfulMatch | None = None

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if not self.uncertain_min < self.same_story:
            raise ValueError("uncertain_min must be below same_story")
        _require_unique((credit.text for credit in self.wire_credits), "wire_credits text")
        return self


# ---- models.yaml (TRD §1.1, §7.3, §7.5; A3 local models) ------------------------------------

EntityLabel = Annotated[str, Field(pattern=r"^[A-Z][A-Z_]*$")]
GitRevision = Annotated[str, Field(pattern=r"^[0-9a-f]{40}$")]


class EmbeddingModel(StrictModel):
    model: Annotated[str, Field(pattern=r"^[\w.-]+/[\w.-]+$")]
    revision: GitRevision
    dimensions: PositiveInt
    batch_size: PositiveInt
    decimals: Annotated[int, Field(ge=3, le=9)]


class EntityModel(StrictModel):
    model: Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
    version: Annotated[str, Field(pattern=r"^\d+\.\d+\.\d+$")]
    labels: Annotated[list[EntityLabel], Field(min_length=1)]

    @model_validator(mode="after")
    def _unique(self) -> Self:
        _require_unique(self.labels, "entities.labels")
        return self


class ModelsConfig(StrictModel):
    embedding: EmbeddingModel
    entities: EntityModel
    torch_threads: PositiveInt
    seed: NonNegativeInt


# ---- exclusions.yaml (TRD §7.1) --------------------------------------------------------------


class HeadlineExclusions(StrictModel):
    listicle_patterns: list[Regex]
    clickbait_phrases: list[Text]

    @model_validator(mode="after")
    def _unique(self) -> Self:
        _require_unique(self.clickbait_phrases, "clickbait_phrases")
        return self


class ExclusionsConfig(StrictModel):
    url_path_patterns: Annotated[list[UrlPathPattern], Field(min_length=1)]
    labels: Annotated[list[Text], Field(min_length=1)]
    headline: HeadlineExclusions
    # Unsure items per `gate_unsure` AI call (PROMPTS.md §1).
    unsure_batch_size: Annotated[int, Field(ge=1, le=25)]
    # Most unsure items sent to the gate per run; the rest are dropped (`unsure_over_cap`).
    max_unsure_per_run: PositiveInt

    @model_validator(mode="after")
    def _unique(self) -> Self:
        _require_unique(self.url_path_patterns, "url_path_patterns")
        _require_unique(self.labels, "labels")
        return self


# ---- banned_words.yaml (TRD §7.8) ------------------------------------------------------------


class BannedWordsConfig(StrictModel):
    words: Annotated[list[Text], Field(min_length=1)]
    # Headline rule 7: a headline starts with a concrete subject, never one of these.
    vague_openers: Annotated[list[Text], Field(min_length=1)]
    # The plain fallback never prints a sentence with one of these as a bullet or in a brief
    # (TRD §7.9): site notices ("you must enable advertisement tracking") and staff bios.
    site_notices: Annotated[list[Text], Field(min_length=1)]
    # A bio phrase alone marks a staff bio ("has covered", "years of experience").
    bio_phrases: Annotated[list[Text], Field(min_length=1)]
    # A journalism role beside an outlet's name, or beside "is a" / "joined", marks one too.
    bio_roles: Annotated[list[Text], Field(min_length=1)]

    @model_validator(mode="after")
    def _unique(self) -> Self:
        _require_unique(self.words, "words")
        _require_unique(self.vague_openers, "vague_openers")
        _require_unique(self.site_notices, "site_notices")
        _require_unique(self.bio_phrases, "bio_phrases")
        _require_unique(self.bio_roles, "bio_roles")
        return self


# ---- aliases.yaml (TRD §7.5) -----------------------------------------------------------------


class AliasesConfig(StrictModel):
    # Canonical name -> other names for the same entity.
    aliases: dict[Text, Annotated[list[Text], Field(min_length=1)]]
    # Capitalised words that are not entity names (articles, months, ...): rules/entities.py
    # ignores them when it picks key entities out of capitalised tokens.
    stop_words: list[Text]

    @model_validator(mode="after")
    def _unambiguous(self) -> Self:
        _require_unique(self.stop_words, "stop_words")
        owner: dict[str, str] = {}
        for canonical in self.aliases:
            key = canonical.casefold()
            if key in owner:
                raise ValueError(f"aliases: {canonical!r} is listed twice")
            owner[key] = canonical
        for canonical, variants in self.aliases.items():
            for variant in variants:
                key = variant.casefold()
                if key in owner:
                    raise ValueError(
                        f"aliases.{canonical}: {variant!r} already names {owner[key]!r}; "
                        "a name may map to one entity only"
                    )
                owner[key] = canonical
        return self


# ---- limits.yaml (PRD §7, TRD §4.5, §7.9) ----------------------------------------------------


class WordRange(StrictModel):
    min: PositiveInt
    max: PositiveInt

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.min > self.max:
            raise ValueError("min must not exceed max")
        return self


class HeadlineLimits(StrictModel):
    words: WordRange
    max_chars: PositiveInt


class BulletLimits(StrictModel):
    count: PositiveInt
    max_sentences: PositiveInt
    max_chars: PositiveInt
    # The plain fallback takes bullets and the brief only from the first this-many sentences of
    # an article: the opening of a news story carries the news.
    eligible_sentences: PositiveInt


class BriefLimits(StrictModel):
    what: WordRange
    why: WordRange


class ShortBriefLimits(StrictModel):
    """Quality level 2 (TRD §4.5): shorter What, no Why."""

    what: WordRange


class AiDraftLimits(StrictModel):
    few_facts_threshold: PositiveInt = 4
    few_facts_what_min_words: PositiveInt = 1
    trimmed_min_bullets: PositiveInt = 1
    trimmed_what_min_words: PositiveInt = 1


class LimitsConfig(StrictModel):
    headline: HeadlineLimits
    bullets: BulletLimits
    brief: BriefLimits
    short_brief: ShortBriefLimits
    source_reason_max_chars: PositiveInt
    ai_draft: AiDraftLimits = Field(default_factory=AiDraftLimits)

    @model_validator(mode="after")
    def _ai_draft_minimums(self) -> Self:
        draft = self.ai_draft
        if draft.trimmed_min_bullets > self.bullets.count:
            raise ValueError("ai_draft.trimmed_min_bullets exceeds bullets.count")
        if max(draft.few_facts_what_min_words, draft.trimmed_what_min_words) > min(
            self.short_brief.what.min, self.brief.what.min
        ):
            raise ValueError("ai_draft What minimums exceed the brief minimums")
        return self


# ---- fetch.yaml (TRD §12, A1) ----------------------------------------------------------------


class Timeouts(StrictModel):
    connect_s: Annotated[float, Field(gt=0)]
    read_s: Annotated[float, Field(gt=0)]
    # Wall-clock limit for one `fetch()` (redirects and body included). `read_s` only limits the
    # wait for each chunk, so a server dripping bytes could otherwise hold a connection open.
    total_s: Annotated[float, Field(gt=0)]

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.total_s < self.read_s:
            raise ValueError("total_s must not be less than read_s")
        return self


class CollectWindow(StrictModel):
    """Which items A1 reads (docs/blocks/a1-collector.md "Window")."""

    # Added before the previous edition's build start so nothing falls in a gap.
    overlap_hours: Annotated[float, Field(ge=0)]
    # Window length when there is no previous edition to measure from.
    first_run_hours: Annotated[float, Field(gt=0)]


class CollectLimits(StrictModel):
    """How much A1 reads, and which sources it still reads."""

    # A source whose fail streak has reached this is no longer read (the weekly Steward removes
    # it at the same number, source-steward.md).
    max_fail_streak: PositiveInt
    hn_items_per_list: PositiveInt  # Hacker News: top stories and Show HN each
    arxiv_max_results: PositiveInt  # newest papers per arXiv category
    trending_max_repos: PositiveInt  # repositories read from the GitHub trending page


class RecordLimits(StrictModel):
    """How much of a third party's text `python -m pipeline record` may write (TRD §15.2).

    Excerpts only (copyright): the ceilings below are checked here, so no setting, flag or call
    can make the recorder store more. The field defaults equal `config/fetch.yaml`.
    """

    max_items: Annotated[int, Field(ge=1, le=10)] = 5  # entries kept per feed
    summary_chars: Annotated[int, Field(ge=40, le=300)] = 280  # description/summary text
    article_paragraphs: Annotated[int, Field(ge=0, le=2)] = 2  # body paragraphs per page
    article_chars: Annotated[int, Field(ge=0, le=400)] = 400  # characters of paragraph text
    min_paragraph_chars: Annotated[int, Field(ge=40, le=400)] = 40  # shorter <p> are not body


class FetchConfig(StrictModel):
    user_agent: Annotated[str, Field(pattern=r"^SinceWhenBot/\S+ \(\+https://\S+\)$")]
    per_domain_interval_s: Annotated[float, Field(gt=0)]
    timeouts: Timeouts
    max_response_bytes: PositiveInt
    max_feed_items: PositiveInt
    max_redirects: NonNegativeInt
    max_parallel_sources: PositiveInt
    window: CollectWindow
    collect: CollectLimits
    record: RecordLimits
    # Query parameters removed from URLs; a trailing * matches any suffix (utm_*).
    tracking_params: list[Annotated[str, Field(pattern=r"^[a-z0-9_]+\*?$")]]

    @model_validator(mode="after")
    def _unique(self) -> Self:
        _require_unique(self.tracking_params, "tracking_params")
        return self


# ---- stores.yaml (TRD §10.2) -------------------------------------------------------------------


class StoresConfig(StrictModel):
    """Size bounds every store write (and read) must meet (TRD §10.2, FR-BAK-01)."""

    registry_min_sources: PositiveInt
    edition_max_bytes: PositiveInt


# ---- steward.yaml (docs/blocks/source-steward.md) ---------------------------------------------


class StewardConfig(StrictModel):
    """How the Source Steward finds and tests feeds and checks a new registry."""

    # Tried, in this order, after the feed links on the homepage: first under the homepage's own
    # path (so `/r/x` gives `/r/x/.rss`), then at the site root (source-steward.md, setup step 2).
    feed_paths: Annotated[
        list[Annotated[str, Field(pattern=r"^/[A-Za-z0-9._/-]+$")]], Field(min_length=1)
    ]
    # A feed with fewer than `min_recent_items` items dated in the last `recent_days` is not a
    # working feed for an evidence source ("posting at least weekly").
    recent_days: PositiveInt
    min_recent_items: PositiveInt
    # At most this many feed addresses are tried per source, so one dead site is not hammered.
    max_feed_candidates: PositiveInt
    # A new registry may hold at most this share fewer evidence sources than the current one
    # (FR-STW-03: "shrinks > 20% is rejected").
    max_evidence_shrink: Annotated[float, Field(gt=0, lt=1)]
    # A build runs setup again when the registry is missing or its newest entry is older than this.
    registry_max_age_days: PositiveInt

    @model_validator(mode="after")
    def _unique(self) -> Self:
        _require_unique(self.feed_paths, "feed_paths")
        return self


# ---- seed_sources.yaml (SOURCES.md, PF §14, TRD §4.1) ----------------------------------------


class SeedSource(StrictModel):
    id: Slug
    name: Text
    homepage: HttpsUrl
    extra_homepages: list[HttpsUrl] = []
    kind: Literal["rss", "api", "page"]
    role: Literal["discovery", "evidence"]
    category: Literal[
        "wire",
        "general",
        "tech_press",
        "business",
        "science",
        "company_blog",
        "community",
        "preprint",
    ]
    sections: Annotated[list[SectionId], Field(min_length=1)]
    owner_group: Slug
    # True where SOURCES.md marks the owner group *confirm*: the Steward checks it at setup.
    confirm_owner: bool = False
    tier: Literal[1, 2] | None = None
    paywalled: bool
    language: Literal["en"]
    notes: Annotated[str, Field(min_length=1, max_length=200)] | None = None
    # A feed address checked by hand: the Steward tries it first, before any discovery.
    feed_hint: HttpsUrl | None = None
    # False keeps a source in this file but out of the registry (not deletion), with the reason.
    enabled: bool = True
    disabled_reason: Annotated[str, Field(min_length=1, max_length=200)] | None = None

    @model_validator(mode="after")
    def _role_rules(self) -> Self:
        if self.enabled and self.disabled_reason is not None:
            raise ValueError("disabled_reason is only for a source with enabled: false")
        if not self.enabled and self.disabled_reason is None:
            raise ValueError("a source with enabled: false needs a disabled_reason")
        if self.feed_hint is not None and self.kind != "rss":
            raise ValueError("feed_hint is only for kind rss")
        if self.category in DISCOVERY_ONLY_CATEGORIES and self.role != "discovery":
            raise ValueError(
                f"category {self.category!r} must have role discovery (FR-SRC-03, FR-SRC-04)"
            )
        if self.role == "evidence" and self.tier is None:
            raise ValueError("evidence sources need a tier (1 or 2)")
        if len(set(self.sections)) != len(self.sections):
            raise ValueError("sections: a section appears more than once")
        return self


class SeedSourcesConfig(StrictModel):
    sources: Annotated[list[SeedSource], Field(min_length=1)]

    @model_validator(mode="after")
    def _registry_rules(self) -> Self:
        _require_unique((source.id for source in self.sources), "sources id")
        for section in SECTION_ORDER:
            owners = {
                source.owner_group
                for source in self.sources
                if source.enabled and source.role == "evidence" and section in source.sections
            }
            if len(owners) < MIN_EVIDENCE_OWNER_GROUPS:
                raise ValueError(
                    f"section {section!r} has evidence from {len(owners)} owner group(s); "
                    f"at least {MIN_EVIDENCE_OWNER_GROUPS} are required (FR-STW-03)"
                )
        return self


# ---- All files together ----------------------------------------------------------------------


class Config(StrictModel):
    """Every config file, validated, plus the checks that span files (RunContext.config)."""

    schedule: ScheduleConfig
    sections: SectionsConfig
    providers: ProvidersConfig
    budget: BudgetConfig
    grouping: GroupingConfig
    models: ModelsConfig
    exclusions: ExclusionsConfig
    banned_words: BannedWordsConfig
    aliases: AliasesConfig
    limits: LimitsConfig
    seed_sources: SeedSourcesConfig
    fetch: FetchConfig
    stores: StoresConfig
    steward: StewardConfig

    @model_validator(mode="after")
    def _files_agree(self) -> Self:
        if self.schedule.builds_per_day == 2:
            for name, provider in self.providers.providers.items():
                if provider.edition_share > 0.5:
                    raise ValueError(
                        f"providers.{name}: edition_share {provider.edition_share} is above 0.5 "
                        "with two builds per day (TRD §6.5)"
                    )
        needed = self.budget.steps_min.total + self.budget.margin_min
        window = self.schedule.editions.daily.build_minutes
        if needed > window:
            raise ValueError(
                f"budget.yaml steps_min total ({self.budget.steps_min.total} min) plus "
                f"margin_min ({self.budget.margin_min} min) exceeds the daily build window "
                f"in schedule.yaml ({window} min)"
            )
        if self.budget.fallback_before_cutoff_min >= window:
            raise ValueError(
                "budget.yaml fallback_before_cutoff_min must be shorter than the daily "
                f"build window in schedule.yaml ({window} min)"
            )
        if self.budget.ladder.short_brief_from_rank > self.sections.section_cap:
            raise ValueError(
                "budget.yaml ladder.short_brief_from_rank must not exceed section_cap in "
                "sections.yaml"
            )
        if self.stores.registry_min_sources > len(self.seed_sources.sources):
            raise ValueError(
                f"stores.yaml registry_min_sources ({self.stores.registry_min_sources}) exceeds "
                f"the {len(self.seed_sources.sources)} sources in seed_sources.yaml, so the "
                "first registry could never be written"
            )
        # A wire credit makes a copy count for the wire, so it may only name an owner group
        # with evidence sources: discovery owners never count as evidence (FR-SRC-02).
        seed_owners = {source.owner_group for source in self.seed_sources.sources}
        evidence_owners = {
            source.owner_group for source in self.seed_sources.sources if source.role == "evidence"
        }
        for credit in self.grouping.wire_credits:
            if credit.owner_group not in seed_owners:
                raise ValueError(
                    f"grouping.yaml wire_credits: owner_group {credit.owner_group!r} "
                    f"({credit.text!r}) is not an owner group in seed_sources.yaml"
                )
            if credit.owner_group not in evidence_owners:
                raise ValueError(
                    f"grouping.yaml wire_credits: owner_group {credit.owner_group!r} "
                    f"({credit.text!r}) has only discovery sources in seed_sources.yaml"
                )
        # A credited wire is also an agency whose page copies count once (TRD §7.2).
        agencies = {agency.owner_group for agency in self.grouping.agency_copies.agencies}
        for credit in self.grouping.wire_credits:
            if credit.owner_group not in agencies:
                raise ValueError(
                    f"grouping.yaml wire_credits: owner_group {credit.owner_group!r} "
                    f"({credit.text!r}) is not in agency_copies.agencies"
                )
        return self


# Config field -> (file name, model). Every file in config/ appears here.
CONFIG_FILES: dict[str, tuple[str, type[StrictModel]]] = {
    "schedule": ("schedule.yaml", ScheduleConfig),
    "sections": ("sections.yaml", SectionsConfig),
    "providers": ("providers.yaml", ProvidersConfig),
    "budget": ("budget.yaml", BudgetConfig),
    "grouping": ("grouping.yaml", GroupingConfig),
    "models": ("models.yaml", ModelsConfig),
    "exclusions": ("exclusions.yaml", ExclusionsConfig),
    "banned_words": ("banned_words.yaml", BannedWordsConfig),
    "aliases": ("aliases.yaml", AliasesConfig),
    "limits": ("limits.yaml", LimitsConfig),
    "seed_sources": ("seed_sources.yaml", SeedSourcesConfig),
    "fetch": ("fetch.yaml", FetchConfig),
    "stores": ("stores.yaml", StoresConfig),
    "steward": ("steward.yaml", StewardConfig),
}


# ---- Loader ----------------------------------------------------------------------------------


def _find_duplicate_key(node: yaml.Node) -> yaml.Node | None:
    """Return the first repeated mapping key node (PyYAML would silently keep the last)."""
    if isinstance(node, yaml.MappingNode):
        seen: set[tuple[str, str]] = set()
        for key_node, value_node in node.value:
            if isinstance(key_node, yaml.ScalarNode):
                key = (key_node.tag, key_node.value)
                if key in seen:
                    return key_node
                seen.add(key)
            found = _find_duplicate_key(value_node)
            if found is not None:
                return found
    elif isinstance(node, yaml.SequenceNode):
        for item in node.value:
            found = _find_duplicate_key(item)
            if found is not None:
                return found
    return None


def _read_yaml(path: Path) -> object:
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise ConfigError(f"{path}: file not found") from None
    except UnicodeDecodeError:
        raise ConfigError(f"{path}: not valid UTF-8 text") from None
    except OSError as exc:
        raise ConfigError(f"{path}: cannot read file ({exc.strerror})") from None
    try:
        # Composing builds only the node tree (no objects), so keys can be checked for
        # duplicates first; safe_load then builds plain data.
        root = yaml.compose(text, Loader=yaml.SafeLoader)
        duplicate = None if root is None else _find_duplicate_key(root)
        if duplicate is not None:
            mark = duplicate.start_mark
            raise ConfigError(
                f"{path}: duplicate key {duplicate.value!r} at line {mark.line + 1}, "
                f"column {mark.column + 1}"
            )
        data = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" at line {mark.line + 1}, column {mark.column + 1}" if mark else ""
        problem = getattr(exc, "problem", None) or str(exc)
        raise ConfigError(f"{path}: invalid YAML{where}: {problem}") from None
    if data is None:
        raise ConfigError(f"{path}: file is empty")
    if not isinstance(data, dict):
        raise ConfigError(
            f"{path}: the top level must be a mapping of keys to values, got {type(data).__name__}"
        )
    return data


def _field_path(loc: tuple[int | str, ...]) -> str:
    out = ""
    for part in loc:
        if isinstance(part, int):
            out += f"[{part}]"
        elif part == "[key]":
            out += " (key)"
        else:
            out += f".{part}" if out else str(part)
    return out or "(top level)"


def _format_errors(source: str, exc: ValidationError) -> str:
    lines = [f"{source}: {exc.error_count()} invalid field(s):"]
    for error in exc.errors(include_url=False, include_input=False):
        message = error["msg"].removeprefix("Value error, ")
        lines.append(f"  - {_field_path(error['loc'])}: {message}")
    return "\n".join(lines)


def load_file[M: StrictModel](path: Path, model: type[M]) -> M:
    """Read one config file and validate it; raise `ConfigError` naming the file and field."""
    data = _read_yaml(path)
    try:
        return model.model_validate(data)
    except ValidationError as exc:
        raise ConfigError(_format_errors(str(path), exc)) from None


def load_config(config_dir: Path = CONFIG_DIR) -> Config:
    """Load and validate every config file; report all invalid files at once."""
    loaded: dict[str, StrictModel] = {}
    errors: list[str] = []
    for field, (filename, model) in CONFIG_FILES.items():
        try:
            loaded[field] = load_file(config_dir / filename, model)
        except ConfigError as exc:
            errors.append(str(exc))
    if errors:
        raise ConfigError("\n".join(errors))
    try:
        return Config.model_validate(loaded)
    except ValidationError as exc:
        raise ConfigError(_format_errors(f"{config_dir} (files disagree)", exc)) from None
