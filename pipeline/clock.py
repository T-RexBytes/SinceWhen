"""Single source of "now", plus the IST/UTC and edition-key helpers (TRD §3.2, §3.5).

Rules (AGENTS.md §7):

- **"Now" comes only from a `Clock`.** Code never calls `datetime.now()` itself: blocks use
  `ctx.now()` (TRD §5.1), which asks the run's clock. Production uses `SystemClock`; tests pass
  a `FrozenClock`, so every timestamp is fixed and repeatable.
- **Store UTC.** `Clock.now()` returns an aware UTC `datetime` (`+00:00`), the form every
  stored timestamp uses (TRD §3.2, §4).
- **Show IST.** IST (`Asia/Kolkata`, `+05:30`) appears only in `release_at` and display text:
  use `to_ist()` for those.
- **Edition keys use the IST date** (TRD §3.5): `YYYY-MM-DD-morning|evening`. A moment's kind
  is `morning` before 12:00 IST and `evening` from 12:00 IST (docs/blocks/scheduler.md), so
  18:30 UTC is already the next IST day's morning edition.

Everything except `SystemClock.now()` is pure: no I/O and no hidden clock.
"""

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Final, Protocol
from zoneinfo import ZoneInfo

from pipeline.config import IST_ZONE_NAME, ScheduleConfig
from pipeline.schemas.common import EditionKind

__all__ = [
    "IST",
    "UTC",
    "Clock",
    "EditionWindow",
    "FrozenClock",
    "SystemClock",
    "edition_key",
    "edition_key_at",
    "edition_kind_at",
    "edition_window",
    "ist_date",
    "parse_edition_key",
    "to_ist",
    "to_utc",
]

IST: Final = ZoneInfo(IST_ZONE_NAME)

# A moment at or after this IST hour belongs to the evening edition (scheduler.md step 3).
_EVENING_FROM_IST_HOUR: Final = 12
_KEY: Final = re.compile(r"(\d{4}-\d{2}-\d{2})-(morning|evening)")


# ---- Clocks ---------------------------------------------------------------------------------


class Clock(Protocol):
    """Where "now" comes from. `now()` returns an aware UTC datetime."""

    def now(self) -> datetime: ...


class SystemClock:
    """The real clock: the system time, in UTC."""

    def now(self) -> datetime:
        return datetime.now(UTC)


class FrozenClock:
    """A clock that stands still until told to move (tests, replays, fixture builds)."""

    def __init__(self, at: datetime) -> None:
        self._now = to_utc(at)

    def now(self) -> datetime:
        return self._now

    def set(self, at: datetime) -> None:
        """Jump to `at` (any offset; kept as UTC)."""
        self._now = to_utc(at)

    def advance(self, delta: timedelta) -> datetime:
        """Move forward by `delta` and return the new time. It never moves backwards."""
        if delta < timedelta(0):
            raise ValueError(f"a clock cannot move backwards (delta {delta})")
        self._now += delta
        return self._now


# ---- UTC / IST ------------------------------------------------------------------------------


def _require_aware(value: datetime) -> None:
    if value.utcoffset() is None:
        raise ValueError(f"naive datetime {value.isoformat()} has no offset (TRD §3.2)")


def to_utc(value: datetime) -> datetime:
    """The same moment in UTC (`+00:00`). A naive datetime is rejected, never guessed."""
    _require_aware(value)
    return value.astimezone(UTC)


def to_ist(value: datetime) -> datetime:
    """The same moment in IST (`+05:30`), for `release_at` and display only."""
    _require_aware(value)
    return value.astimezone(IST)


def ist_date(value: datetime) -> date:
    """The IST calendar date of a moment: the date edition keys use."""
    return to_ist(value).date()


# ---- Edition keys (TRD §3.5) ------------------------------------------------------------------


def edition_key(day: date, kind: EditionKind) -> str:
    """`YYYY-MM-DD-<kind>` for an IST date."""
    if isinstance(day, datetime):
        raise TypeError("edition_key takes an IST date; use edition_key_at() for a moment")
    return f"{day.isoformat()}-{kind}"


def edition_kind_at(moment: datetime) -> EditionKind:
    """`morning` before 12:00 IST, `evening` from 12:00 IST."""
    return "morning" if to_ist(moment).hour < _EVENING_FROM_IST_HOUR else "evening"


def edition_key_at(moment: datetime) -> str:
    """The key of the edition a build started at `moment` is for (IST date and kind)."""
    return edition_key(ist_date(moment), edition_kind_at(moment))


def parse_edition_key(key: str) -> tuple[date, EditionKind]:
    """Split a key into its IST date and kind; `ValueError` if it is not a valid key."""
    match = _KEY.fullmatch(key)
    if match is None:
        raise ValueError(f"edition key {key!r} is not YYYY-MM-DD-morning or YYYY-MM-DD-evening")
    try:
        day = date.fromisoformat(match.group(1))
    except ValueError:
        raise ValueError(f"edition key {key!r} does not start with a real date") from None
    kind: EditionKind = "morning" if match.group(2) == "morning" else "evening"
    return day, kind


# ---- Edition times (schedule.yaml) ------------------------------------------------------------


@dataclass(frozen=True)
class EditionWindow:
    """When one edition's build starts, is cut off and is released, as UTC moments."""

    key: str
    kind: EditionKind
    date: date
    start: datetime
    cutoff: datetime
    release: datetime

    @property
    def release_at(self) -> datetime:
        """The release moment in IST, as written in `release_at` (TRD §3.2, §4.6)."""
        return to_ist(self.release)


def _ist_moment(day: date, at: time) -> datetime:
    return datetime.combine(day, at, tzinfo=IST).astimezone(UTC)


def edition_window(key: str, schedule: ScheduleConfig) -> EditionWindow:
    """The start, cutoff and release of edition `key`; `schedule.yaml` times are IST."""
    day, kind = parse_edition_key(key)
    times = schedule.editions.morning if kind == "morning" else schedule.editions.evening
    return EditionWindow(
        key=key,
        kind=kind,
        date=day,
        start=_ist_moment(day, times.start),
        cutoff=_ist_moment(day, times.cutoff),
        release=_ist_moment(day, times.release),
    )
