"""The other stores and the checkpoint (TRD §4.7)."""

from typing import Annotated, Literal, Self

from pydantic import BeforeValidator, Field, JsonValue, model_validator

from pipeline.config import ModelKey, ResetsAt
from pipeline.schemas.common import (
    EDITION_KEY_PATTERN,
    Contract,
    EditionKey,
    EditionKind,
    IstDatetime,
    NonNegativeInt,
    QualityLevel,
    SchemaVersion,
    Text,
    UtcDatetime,
    _check_schema_version,
    require_unique,
)
from pipeline.schemas.story import MemoryStory

# ---- archive/index.json ---------------------------------------------------------------------


class ArchiveEntry(Contract):
    """One staged edition. `path` is relative to the index file's folder."""

    key: EditionKey
    kind: EditionKind
    release_at: IstDatetime
    path: Annotated[str, Field(pattern=rf"^editions/{EDITION_KEY_PATTERN}\.json$")]
    printed: NonNegativeInt

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        if self.key != f"{self.release_at.date().isoformat()}-{self.kind}":
            raise ValueError(f"key {self.key!r} does not match kind and the IST release date")
        if self.path != f"editions/{self.key}.json":
            raise ValueError(f"path must be 'editions/{self.key}.json', got {self.path!r}")
        return self


class ArchiveIndex(Contract):
    """`archive/index.json`: the editions the site can show, newest first (TRD §4.7)."""

    schema_version: SchemaVersion
    editions: list[ArchiveEntry]

    @model_validator(mode="after")
    def _newest_first(self) -> Self:
        require_unique([entry.key for entry in self.editions], "editions key")
        times = [entry.release_at for entry in self.editions]
        if times != sorted(times, reverse=True):
            raise ValueError("editions must be newest first (by release_at)")
        return self


# ---- status.json ----------------------------------------------------------------------------

StatusState = Literal["live", "delayed"]


class Status(Contract):
    """`status.json`: live, or the expected edition is delayed (TRD §4.7, AR §12)."""

    schema_version: SchemaVersion
    state: StatusState
    edition_expected: EditionKey | None
    message: Text | None
    updated_at: UtcDatetime

    @model_validator(mode="after")
    def _delayed_names_edition(self) -> Self:
        if self.state == "delayed" and self.edition_expected is None:
            raise ValueError("a delayed status must name edition_expected")
        return self


# ---- memory/stories.json --------------------------------------------------------------------


class StoryMemory(Contract):
    """`memory/stories.json`: stories of the last 7 days, without brief text (TRD §4.7)."""

    schema_version: SchemaVersion
    stories: list[MemoryStory]

    @model_validator(mode="after")
    def _unique_ids(self) -> Self:
        require_unique([story.id for story in self.stories], "stories id")
        return self


# ---- quota/ledger.json ----------------------------------------------------------------------


class LedgerUsage(Contract):
    """Requests, tokens and neurons charged to a daily window or an edition."""

    requests: NonNegativeInt
    tokens: NonNegativeInt
    neurons: NonNegativeInt


class LedgerCall(Contract):
    """A call charge in the sliding minute window."""

    at: UtcDatetime
    tokens: NonNegativeInt


class LedgerHeadroom(Contract):
    """Provider-reported slot headroom, stored as counts and timestamps."""

    window_start: UtcDatetime
    requests_left: NonNegativeInt | None
    tokens_left: NonNegativeInt | None
    observed_at: UtcDatetime


class LedgerModel(LedgerUsage):
    """Usage in the current day window and the limits in force, for one model (TRD §6.5)."""

    window_start: UtcDatetime
    rpd: NonNegativeInt | None
    tpd: NonNegativeInt | None
    npd: NonNegativeInt | None
    rpm: NonNegativeInt | None
    tpm: NonNegativeInt | None
    resets_at: ResetsAt
    last_429: UtcDatetime | None
    editions: dict[EditionKey, LedgerUsage]
    recent: list[LedgerCall]
    headroom: LedgerHeadroom | None


class QuotaLedger(Contract):
    """`quota/ledger.json`, keyed by `provider/model` as in `providers.yaml` (TRD §4.7)."""

    schema_version: Annotated[
        Literal[2], BeforeValidator(lambda value: _check_schema_version(value, expected=2))
    ]
    models: dict[ModelKey, LedgerModel]


# ---- logs/<key>.json ------------------------------------------------------------------------

# The steps of a build, named as in budget.yaml `steps_min` (TRD §5.2).
StepName = Literal[
    "a1_collector",
    "a2_gatekeeper",
    "a3_grouper",
    "a4_verifier",
    "a5_historian",
    "a6_editor",
    "a7_writer",
    "a8_auditor",
    "a9_assembler",
    "publisher",
]
ProviderKey = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_]*$")]
Counts = dict[Annotated[str, Field(min_length=1)], NonNegativeInt]


class AiUse(Contract):
    calls: NonNegativeInt
    tokens: NonNegativeInt


class StepAi(Contract):
    calls: NonNegativeInt
    tokens: NonNegativeInt
    by_provider: dict[ProviderKey, AiUse]


class RunStep(Contract):
    block: StepName
    started_at: UtcDatetime
    ended_at: UtcDatetime
    counts: Counts
    drops: Counts  # drop reason -> number of items or stories dropped
    ai: StepAi

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.ended_at < self.started_at:
            raise ValueError("ended_at must not be before started_at")
        return self


class RunError(Contract):
    """An error the run recorded (TRD §3.3 exception name in `type`)."""

    at: UtcDatetime
    block: StepName | None
    type: Annotated[str, Field(pattern=r"^[A-Za-z][A-Za-z0-9_]*$")]
    msg: Text


class RunLog(Contract):
    """`logs/<key>.json`: what one build did, step by step (TRD §4.7, §13)."""

    schema_version: SchemaVersion
    edition: EditionKey
    started_at: UtcDatetime
    staged_at: UtcDatetime | None  # null until the edition is staged
    steps: list[RunStep]
    quality_level: QualityLevel | None  # null until chosen after A6
    errors: list[RunError]

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.staged_at is not None and self.staged_at < self.started_at:
            raise ValueError("staged_at must not be before started_at")
        return self


# ---- Checkpoint (workflow artifact, not a store) ----------------------------------------------

CheckpointStep = Literal["a1", "a2", "a3", "a4", "a5", "a6", "a7", "a8", "a9"]


class Checkpoint(Contract):
    """Artifact `ckpt-<key>-<step>`: one step's output, for resume and replay (AR §5.2).

    `payload` is the step's output model as JSON; the Orchestrator validates it against that
    step's output model on load (TRD §5.2).
    """

    schema_version: SchemaVersion
    edition: EditionKey
    step: CheckpointStep
    created_at: UtcDatetime
    payload: JsonValue
