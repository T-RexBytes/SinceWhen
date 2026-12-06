"""The clock and the IST/UTC and edition-key helpers (T-M1-02, TRD §3.2, §3.5)."""

import time as time_module
from datetime import UTC, date, datetime, timedelta, timezone

import pytest

from pipeline.clock import (
    IST,
    Clock,
    EditionWindow,
    FrozenClock,
    SystemClock,
    edition_key,
    edition_key_at,
    edition_kind_at,
    edition_window,
    ist_date,
    parse_edition_key,
    to_ist,
    to_utc,
)
from pipeline.config import load_config
from pipeline.schemas import ArchiveEntry
from pipeline.schemas.common import EditionKind

IST_OFFSET = timezone(timedelta(hours=5, minutes=30))


def utc(
    year: int, month: int, day: int, hour: int = 0, minute: int = 0, second: int = 0
) -> datetime:
    return datetime(year, month, day, hour, minute, second, tzinfo=UTC)


# ---- Clocks -----------------------------------------------------------------------------------


def test_frozen_clock_stands_still() -> None:
    clock = FrozenClock(utc(2026, 12, 4, 1, 0))
    first = clock.now()
    time_module.sleep(0.01)
    assert clock.now() == first == utc(2026, 12, 4, 1, 0)


def test_frozen_clock_returns_utc_whatever_offset_it_was_given() -> None:
    clock = FrozenClock(datetime(2026, 12, 4, 6, 30, tzinfo=IST))
    assert clock.now() == utc(2026, 12, 4, 1, 0)
    assert clock.now().isoformat() == "2026-12-04T01:00:00+00:00"


def test_frozen_clock_advance_and_set() -> None:
    clock = FrozenClock(utc(2026, 12, 4, 1, 0))
    assert clock.advance(timedelta(minutes=75)) == utc(2026, 12, 4, 2, 15)
    assert clock.now() == utc(2026, 12, 4, 2, 15)
    clock.set(datetime(2026, 12, 4, 19, 0, tzinfo=IST_OFFSET))
    assert clock.now() == utc(2026, 12, 4, 13, 30)
    assert clock.now().utcoffset() == timedelta(0)


def test_frozen_clock_never_moves_backwards() -> None:
    clock = FrozenClock(utc(2026, 12, 4, 1, 0))
    with pytest.raises(ValueError, match="backwards"):
        clock.advance(timedelta(seconds=-1))
    assert clock.now() == utc(2026, 12, 4, 1, 0)


def test_frozen_clock_rejects_naive_time() -> None:
    with pytest.raises(ValueError, match="naive"):
        FrozenClock(datetime(2026, 12, 4, 1, 0))  # noqa: DTZ001 (the case under test)


def test_system_clock_is_aware_utc_and_current() -> None:
    clock: Clock = SystemClock()
    before = datetime.now(UTC)
    now = clock.now()
    after = datetime.now(UTC)
    assert now.utcoffset() == timedelta(0)
    assert now.isoformat().endswith("+00:00")
    assert before <= now <= after


def test_both_clocks_satisfy_the_protocol() -> None:
    clocks: list[Clock] = [SystemClock(), FrozenClock(utc(2026, 1, 1))]
    assert all(c.now().tzinfo is not None for c in clocks)


# ---- UTC / IST --------------------------------------------------------------------------------


def test_to_ist_and_back() -> None:
    moment = utc(2026, 12, 4, 2, 30)
    ist = to_ist(moment)
    assert ist.isoformat() == "2026-12-04T08:00:00+05:30"
    assert to_utc(ist).isoformat() == "2026-12-04T02:30:00+00:00"
    assert to_utc(ist) == moment


def test_naive_datetimes_are_rejected_not_guessed() -> None:
    naive = datetime(2026, 12, 4, 2, 30)  # noqa: DTZ001 (the case under test)
    for convert in (to_utc, to_ist, ist_date, edition_key_at):
        with pytest.raises(ValueError, match="naive"):
            convert(naive)


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        # 18:29 UTC is 23:59 IST: still the same IST day.
        (utc(2026, 12, 3, 18, 29), date(2026, 12, 3)),
        # 18:30 UTC is midnight IST: the next IST day.
        (utc(2026, 12, 3, 18, 30), date(2026, 12, 4)),
        # 23:59 UTC is 05:29 IST the next day.
        (utc(2026, 12, 3, 23, 59), date(2026, 12, 4)),
        # 00:00 UTC is 05:30 IST the same day.
        (utc(2026, 12, 4, 0, 0), date(2026, 12, 4)),
        # Year boundary.
        (utc(2026, 12, 31, 18, 30), date(2027, 1, 1)),
    ],
)
def test_ist_date_at_the_day_boundary(moment: datetime, expected: date) -> None:
    assert ist_date(moment) == expected


# ---- Edition keys -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("moment", "key"),
    [
        (utc(2026, 12, 5, 18, 29, 59), "2026-12-05-daily"),
        (utc(2026, 12, 5, 18, 30), "2026-12-06-weekly"),
        (utc(2026, 12, 6, 18, 29, 59), "2026-12-06-weekly"),
        (utc(2026, 12, 6, 18, 30), "2026-12-07-daily"),
    ],
)
def test_edition_key_at_the_ist_sunday_boundaries(moment: datetime, key: str) -> None:
    assert edition_key_at(moment) == key


@pytest.mark.parametrize(
    ("day", "kind"), [(date(2026, 12, 6), "daily"), (date(2026, 12, 7), "weekly")]
)
def test_edition_key_rejects_the_wrong_kind_for_the_date(day: date, kind: EditionKind) -> None:
    with pytest.raises(ValueError, match="scheduled kind"):
        edition_key(day, kind)


@pytest.mark.parametrize(
    ("moment", "key"),
    [
        # Primary at 06:30 IST and backup 15 minutes later.
        (utc(2026, 12, 4, 1, 0), "2026-12-04-daily"),
        (utc(2026, 12, 4, 1, 15), "2026-12-04-daily"),
        # The key stays the same throughout the IST day.
        (utc(2026, 12, 4, 0, 30), "2026-12-04-daily"),
        (utc(2026, 12, 4, 6, 29), "2026-12-04-daily"),
        (utc(2026, 12, 4, 6, 30), "2026-12-04-daily"),
        (utc(2026, 12, 4, 18, 29), "2026-12-04-daily"),
        (utc(2026, 12, 4, 18, 30), "2026-12-05-daily"),
        (utc(2026, 12, 4, 23, 59), "2026-12-05-daily"),
        # Given in IST directly.
        (datetime(2026, 12, 4, 11, 59, 59, tzinfo=IST), "2026-12-04-daily"),
        (datetime(2026, 12, 6, 12, 0, tzinfo=IST), "2026-12-06-weekly"),
    ],
)
def test_edition_key_at_uses_the_ist_date(moment: datetime, key: str) -> None:
    assert edition_key_at(moment) == key


def test_edition_kind_at() -> None:
    assert edition_kind_at(utc(2026, 12, 5, 18, 29, 59)) == "daily"
    assert edition_kind_at(utc(2026, 12, 5, 18, 30)) == "weekly"


def test_edition_key_from_date_and_kind() -> None:
    assert edition_key(date(2026, 12, 4), "daily") == "2026-12-04-daily"
    assert edition_key(date(2026, 12, 6), "weekly") == "2026-12-06-weekly"


def test_edition_key_refuses_a_datetime() -> None:
    with pytest.raises(TypeError, match="edition_key_at"):
        edition_key(utc(2026, 12, 4, 20, 0), "daily")


@pytest.mark.parametrize(
    ("key", "day", "kind"),
    [
        ("2026-12-06-weekly", date(2026, 12, 6), "weekly"),
        ("2028-02-29-daily", date(2028, 2, 29), "daily"),
    ],
)
def test_parse_edition_key(key: str, day: date, kind: EditionKind) -> None:
    assert parse_edition_key(key) == (day, kind)
    assert edition_key(*parse_edition_key(key)) == key


@pytest.mark.parametrize(
    ("key", "message"),
    [
        ("2026-12-04-noon", "is not YYYY-MM-DD"),
        ("2026-12-04", "is not YYYY-MM-DD"),
        ("2026-12-4-daily", "is not YYYY-MM-DD"),
        ("2026-12-04-daily ", "is not YYYY-MM-DD"),
        ("2026-12-04-Daily", "is not YYYY-MM-DD"),
        ("2026-12-04-morning", "is not YYYY-MM-DD"),
        ("2026-12-04-evening", "is not YYYY-MM-DD"),
        ("2026-02-30-daily", "real date"),
        ("2027-02-29-weekly", "real date"),
        ("2026-12-06-daily", "scheduled kind"),
        ("2026-12-07-weekly", "scheduled kind"),
    ],
)
def test_parse_edition_key_rejects_bad_keys(key: str, message: str) -> None:
    with pytest.raises(ValueError, match=message):
        parse_edition_key(key)


# ---- Edition windows (schedule.yaml) ----------------------------------------------------------


def test_daily_window_from_schedule() -> None:
    window = edition_window("2026-12-04-daily", load_config().schedule)
    assert window == EditionWindow(
        key="2026-12-04-daily",
        kind="daily",
        date=date(2026, 12, 4),
        start=utc(2026, 12, 4, 1, 0),  # 06:30 IST
        cutoff=utc(2026, 12, 4, 2, 15),  # 07:45 IST
        release=utc(2026, 12, 4, 2, 30),  # 08:00 IST
    )
    assert window.release_at.isoformat() == "2026-12-04T08:00:00+05:30"
    assert window.cutoff.isoformat() == "2026-12-04T02:15:00+00:00"


def test_weekly_window_uses_the_daily_slot() -> None:
    window = edition_window("2026-12-06-weekly", load_config().schedule)
    assert window.start == utc(2026, 12, 6, 1, 0)  # 06:30 IST
    assert window.cutoff == utc(2026, 12, 6, 2, 15)  # 07:45 IST
    assert window.release_at.isoformat() == "2026-12-06T08:00:00+05:30"


def test_window_release_at_fits_the_archive_schema() -> None:
    # release_at must be IST on the key's date (TRD §4.7): the window gives exactly that.
    window = edition_window("2026-12-31-daily", load_config().schedule)
    entry = ArchiveEntry(
        key=window.key,
        kind=window.kind,
        release_at=window.release_at,
        path=f"editions/{window.key}.json",
        printed=3,
    )
    assert entry.model_dump(mode="json")["release_at"] == "2026-12-31T08:00:00+05:30"


def test_key_of_the_build_start_matches_its_window() -> None:
    schedule = load_config().schedule
    for key in ("2026-12-04-daily", "2026-12-06-weekly"):
        window = edition_window(key, schedule)
        assert edition_key_at(window.start) == key
        assert edition_key_at(window.cutoff) == key
        assert edition_key_at(window.release) == key
