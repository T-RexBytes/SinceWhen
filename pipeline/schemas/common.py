"""Shared building blocks for the data contracts (TRD §3.2, §3.5, §4).

Every contract model is strict: no type coercion, unknown keys rejected, no NaN or infinity,
immutable. Stored JSON is read with `Model.model_validate_json(text)` (JSON mode), which is
where dates and times arrive as ISO 8601 strings; Python code builds models from real
`datetime` objects.
"""

import re
from datetime import date, datetime, timedelta
from typing import Annotated, Literal

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    PlainSerializer,
)

# Re-exported so every contract uses the same definitions as the config files.
from pipeline.config import HttpsUrl, SectionId, Slug, Text

__all__ = [
    "SCHEMA_VERSION",
    "Contract",
    "EditionKey",
    "EditionKind",
    "FactId",
    "HttpsUrl",
    "IstDatetime",
    "ItemId",
    "NonNegativeInt",
    "NotBool",
    "QualityLevel",
    "SchemaVersion",
    "SectionId",
    "Slug",
    "SourceRole",
    "StoryId",
    "Text",
    "TsName",
    "UtcDatetime",
    "require_unique",
]

# Every stored JSON file carries this at its top level (TRD §4). A reader accepts only the
# version it was built for: anything else fails validation (StoreCorrupt → recovery, §10.4).
SCHEMA_VERSION = 1


class Contract(BaseModel):
    """Base for every TRD §4 model: no coercion, no unknown keys, finite numbers, immutable."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, allow_inf_nan=False)


class TsName:
    """Annotation marker: the TypeScript alias a constrained string is rendered as."""

    def __init__(self, name: str, doc: str) -> None:
        self.name = name
        self.doc = doc


def _check_schema_version(value: object) -> object:
    # Checked before the Literal: JSON `true` would otherwise pass as 1.
    if type(value) is not int:
        raise ValueError(f"schema_version must be an integer, got {value!r}")
    if value != SCHEMA_VERSION:
        raise ValueError(
            f"unsupported schema_version {value} (this code reads version {SCHEMA_VERSION})"
        )
    return value


SchemaVersion = Annotated[Literal[1], BeforeValidator(_check_schema_version)]


def _not_bool(value: object) -> object:
    # Literal[1, 2] alone would accept JSON `true` as 1.
    if isinstance(value, bool):
        raise ValueError(f"expected a number, got {value!r}")
    return value


NotBool = BeforeValidator(_not_bool)

NonNegativeInt = Annotated[int, Field(ge=0)]
QualityLevel = Annotated[int, Field(ge=0, le=4)]  # quality ladder level (PF §5.2, TRD §6.6)

SourceRole = Literal["discovery", "evidence"]
EditionKind = Literal["morning", "evening"]


# ---- IDs (TRD §3.5) ---------------------------------------------------------------------------

ItemId = Annotated[
    str,
    Field(pattern=r"^[0-9a-f]{12}$"),
    TsName("ItemId", "First 12 hex characters of SHA-256 of the normalised URL (TRD §3.5)."),
]
StoryId = Annotated[
    str,
    Field(pattern=r"^[0-9a-f]{10}$"),
    TsName("StoryId", "10 hex characters, kept for the story's life (TRD §3.5)."),
]
FactId = Annotated[
    str,
    Field(pattern=r"^[A-Za-z0-9_-]{1,64}$"),
    TsName("FactId", "Unique within its story."),
]


def _check_edition_key(value: str) -> str:
    try:
        date.fromisoformat(value[:10])
    except ValueError:
        raise ValueError(f"edition key {value!r} does not start with a real date") from None
    return value


EditionKey = Annotated[
    str,
    Field(pattern=r"^\d{4}-\d{2}-\d{2}-(morning|evening)$"),
    AfterValidator(_check_edition_key),
    TsName("EditionKey", "`YYYY-MM-DD-morning` or `YYYY-MM-DD-evening`, date in IST (TRD §3.5)."),
]


# ---- Time (TRD §3.2) --------------------------------------------------------------------------

_UTC = timedelta(0)
_IST = timedelta(hours=5, minutes=30)
_STAMP = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?"
_UTC_TEXT = re.compile(_STAMP + r"\+00:00")
_IST_TEXT = re.compile(_STAMP + r"\+05:30")


def _text_form(pattern: re.Pattern[str], example: str) -> BeforeValidator:
    def check(value: object) -> object:
        # JSON input is text: accept only the one form we write, so files round-trip exactly,
        # and parse it here (a strict datetime field takes no text once a validator has run).
        if isinstance(value, str):
            if not pattern.fullmatch(value):
                raise ValueError(f"expected an ISO 8601 time like {example!r}, got {value!r}")
            return datetime.fromisoformat(value)
        return value

    return BeforeValidator(check)


def _offset(expected: timedelta, name: str) -> AfterValidator:
    def check(value: datetime) -> datetime:
        if value.utcoffset() != expected:
            raise ValueError(f"must be in {name}, got offset {value.utcoffset()}")
        return value

    return AfterValidator(check)


def _iso(value: datetime) -> str:
    return value.isoformat()


_ISO_JSON = PlainSerializer(_iso, return_type=str, when_used="json")

UtcDatetime = Annotated[
    datetime,
    _text_form(_UTC_TEXT, "2026-12-04T02:30:00+00:00"),
    _offset(_UTC, "UTC (+00:00)"),
    _ISO_JSON,
    TsName("UtcDateTime", "UTC ISO 8601 with offset, e.g. `2026-12-04T02:30:00+00:00` (TRD §3.2)."),
]
IstDatetime = Annotated[
    datetime,
    _text_form(_IST_TEXT, "2026-12-04T08:00:00+05:30"),
    _offset(_IST, "IST (+05:30)"),
    _ISO_JSON,
    TsName("IstDateTime", "IST ISO 8601 with offset, e.g. `2026-12-04T08:00:00+05:30` (TRD §3.2)."),
]


def require_unique(values: list[str], what: str) -> None:
    """Raise if a value appears twice."""
    seen: set[str] = set()
    for value in values:
        if value in seen:
            raise ValueError(f"{what}: {value!r} appears more than once")
        seen.add(value)
