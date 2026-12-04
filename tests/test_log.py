"""Structured JSON logging and its secret guard (T-M1-02, TRD §3.4, SEC-06)."""

import io
import json
from datetime import UTC, date, datetime, timedelta
from enum import Enum
from typing import Any

import pytest

from pipeline.clock import FrozenClock
from pipeline.errors import ProviderError
from pipeline.log import (
    MAX_MSG_CHARS,
    MAX_VALUE_CHARS,
    REDACTED,
    SECRET_NAMES,
    Logger,
    Redactor,
    secret_values,
    text_digest,
)
from pipeline.schemas import AiUse

NOW = datetime(2026, 12, 4, 1, 0, tzinfo=UTC)
FAKE_KEY = "fake-key-0123456789abcdef"  # not a real secret: a stand-in value for the guard


def make_logger(**kwargs: Any) -> tuple[Logger, io.StringIO]:
    stream = io.StringIO()
    kwargs.setdefault("edition", "2026-12-04-morning")
    kwargs.setdefault("min_level", "debug")
    return Logger(FrozenClock(NOW), stream=stream, **kwargs), stream


def lines(stream: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in stream.getvalue().splitlines()]


# ---- Line format ------------------------------------------------------------------------------


def test_line_has_exactly_the_trd_fields() -> None:
    log, stream = make_logger()
    log.info("build.start", "starting", resume=False)
    assert stream.getvalue().endswith("\n")
    assert lines(stream) == [
        {
            "ts": "2026-12-04T01:00:00+00:00",
            "level": "info",
            "edition": "2026-12-04-morning",
            "block": None,
            "event": "build.start",
            "msg": "starting",
            "data": {"resume": False},
        }
    ]


def test_each_call_is_one_line_of_json() -> None:
    log, stream = make_logger()
    log.debug("a")
    log.info("b", "two\nlines")
    log.warn("c")
    log.error("d")
    out = lines(stream)
    assert [line["level"] for line in out] == ["debug", "info", "warn", "error"]
    assert out[1]["msg"] == "two\nlines"
    assert len(stream.getvalue().splitlines()) == 4


def test_ts_comes_from_the_clock() -> None:
    clock = FrozenClock(NOW)
    stream = io.StringIO()
    log = Logger(clock, stream=stream)
    log.info("one")
    clock.advance(timedelta(seconds=90))
    log.info("two")
    assert [line["ts"] for line in lines(stream)] == [
        "2026-12-04T01:00:00+00:00",
        "2026-12-04T01:01:30+00:00",
    ]


def test_bind_sets_the_block_and_keeps_the_rest() -> None:
    log, stream = make_logger()
    step = log.bind(block="a4_verifier")
    step.info("step.start")
    log.info("build.end")
    first, second = lines(stream)
    assert (first["block"], first["edition"]) == ("a4_verifier", "2026-12-04-morning")
    assert second["block"] is None
    assert step.block == "a4_verifier"
    assert log.block is None


def test_min_level_filters() -> None:
    log, stream = make_logger(min_level="warn")
    log.debug("x")
    log.info("x")
    log.warn("x")
    log.error("x")
    assert [line["level"] for line in lines(stream)] == ["warn", "error"]
    assert not log.enabled("info")
    assert log.enabled("error")


def test_default_level_is_info_and_default_stream_is_stdout(
    capsys: pytest.CaptureFixture[str],
) -> None:
    log = Logger(FrozenClock(NOW))
    log.debug("hidden")
    log.info("shown")
    out = capsys.readouterr().out.splitlines()
    assert len(out) == 1
    assert json.loads(out[0])["event"] == "shown"
    assert json.loads(out[0])["edition"] is None


def test_unknown_min_level_is_rejected() -> None:
    with pytest.raises(ValueError, match="min_level"):
        Logger(FrozenClock(NOW), min_level="warning")  # type: ignore[arg-type]


def test_exception_logs_type_and_message() -> None:
    log, stream = make_logger()
    try:
        raise ProviderError("groq returned 503")
    except ProviderError as exc:
        log.exception("ai.fail", exc, level="warn", job="write_story")
    (line,) = lines(stream)
    assert line["level"] == "warn"
    assert line["msg"] == "groq returned 503"
    assert line["data"] == {"error_type": "ProviderError", "job": "write_story"}


def test_exception_defaults_to_error_level() -> None:
    log, stream = make_logger()
    log.exception("x", ValueError("bad"))
    assert lines(stream)[0]["level"] == "error"


# ---- Values -----------------------------------------------------------------------------------


class Colour(Enum):
    RED = "red"


def test_values_become_json() -> None:
    log, stream = make_logger()
    log.info(
        "values",
        when=datetime(2026, 12, 4, 8, 0, tzinfo=UTC),
        day=date(2026, 12, 4),
        took=timedelta(milliseconds=1500),
        colour=Colour.RED,
        counts={"items": 3, "dropped": 0},
        ids=("a", "b"),
        tags={"b", "a"},
        ratio=0.5,
        nan=float("nan"),
        model=AiUse(calls=2, tokens=900),
        error=ValueError("oops"),
        other=object.__new__(type("Thing", (), {"__str__": lambda self: "thing"})),
        nothing=None,
    )
    data = lines(stream)[0]["data"]
    assert data == {
        "when": "2026-12-04T08:00:00+00:00",
        "day": "2026-12-04",
        "took": 1.5,
        "colour": "red",
        "counts": {"items": 3, "dropped": 0},
        "ids": ["a", "b"],
        "tags": ["a", "b"],
        "ratio": 0.5,
        "nan": "nan",
        "model": {"calls": 2, "tokens": 900},
        "error": {"type": "ValueError", "msg": "oops"},
        "other": "thing",
        "nothing": None,
    }


def test_deep_nesting_is_cut_off() -> None:
    nested: dict[str, object] = {"leaf": 1}
    for _ in range(20):
        nested = {"n": nested}
    log, stream = make_logger()
    log.info("deep", nested=nested)
    text = stream.getvalue()
    assert "[...]" in text
    assert "leaf" not in text


def test_counts_named_tokens_are_not_redacted() -> None:
    log, stream = make_logger()
    log.info("ai", ai_tokens=1200, tokens=900, max_tokens=4000, by_provider={"groq": {"tokens": 1}})
    assert lines(stream)[0]["data"] == {
        "ai_tokens": 1200,
        "tokens": 900,
        "max_tokens": 4000,
        "by_provider": {"groq": {"tokens": 1}},
    }


# ---- Redaction (TRD §3.4, SEC-06) -------------------------------------------------------------


def test_known_secret_values_are_redacted_everywhere() -> None:
    log, stream = make_logger(redactor=Redactor({FAKE_KEY}))
    log.error(
        f"event-{FAKE_KEY}",
        f"call failed with key {FAKE_KEY}",
        url=f"https://example.invalid/v1?key={FAKE_KEY}",
        nested={"headers": [f"x-key: {FAKE_KEY}"]},
        **{f"k{FAKE_KEY}": 1},
    )
    text = stream.getvalue()
    assert FAKE_KEY not in text
    line = lines(stream)[0]
    assert line["msg"] == f"call failed with key {REDACTED}"
    assert line["data"]["url"] == f"https://example.invalid/v1?key={REDACTED}"


def test_secret_containing_another_is_redacted_whole() -> None:
    short, long = "abcdef123", "abcdef123-and-more"
    redactor = Redactor({short, long})
    assert redactor.scrub(f"x {long} y {short}") == f"x {REDACTED} y {REDACTED}"


def test_very_short_secret_values_are_ignored() -> None:
    assert Redactor({"1", "ab"}).scrub("a1b ab") == "a1b ab"


@pytest.mark.parametrize(
    "secret",
    [
        "Bearer abcdefghijklmnopqrstuvwxyz012345",
        "ghp_" + "a" * 36,
        "github_pat_" + "b" * 40,
        "AIza" + "c" * 35,
        "gsk_" + "d" * 40,
        "sk-or-v1-" + "e" * 64,
    ],
)
def test_credential_shaped_strings_are_redacted(secret: str) -> None:
    log, stream = make_logger()
    log.warn("x", f"header {secret} sent", value=secret)
    text = stream.getvalue()
    assert secret not in text
    assert REDACTED in lines(stream)[0]["msg"]
    assert lines(stream)[0]["data"]["value"] == REDACTED


@pytest.mark.parametrize(
    "key",
    ["api_key", "apiKey", "GEMINI_API_KEY", "token", "gh_token", "Authorization", "password"],
)
def test_values_under_credential_keys_are_redacted(key: str) -> None:
    log, stream = make_logger()
    data: dict[str, object] = {key: "anything", "nested": {key: 12345}}
    log.info("x", **data)  # type: ignore[arg-type]
    assert lines(stream)[0]["data"] == {key: REDACTED, "nested": {key: REDACTED}}


def test_none_under_a_credential_key_stays_none() -> None:
    log, stream = make_logger()
    log.info("x", api_key=None)
    assert lines(stream)[0]["data"] == {"api_key": None}


def test_ordinary_prose_is_not_redacted() -> None:
    text = "token estimate exceeded; bearer of bad news; basic checks passed"
    assert Redactor().scrub(text) == text


@pytest.mark.parametrize("key", ["prompt", "text", "article_text", "body", "html", "content"])
def test_text_keys_log_only_length_and_hash(key: str) -> None:
    secret_text = "The full article text that must never reach the log."
    log, stream = make_logger()
    log.info("x", **{key: secret_text})
    value = lines(stream)[0]["data"][key]
    assert value == text_digest(secret_text)
    assert "article" not in value


def test_long_strings_log_only_length_and_hash() -> None:
    long_text = "word " * MAX_VALUE_CHARS
    log, stream = make_logger()
    log.info("x", page=long_text, short="fine")
    data = lines(stream)[0]["data"]
    assert data["page"] == text_digest(long_text.strip() + " ")
    assert data["short"] == "fine"


def test_long_messages_are_cut_with_a_digest() -> None:
    log, stream = make_logger()
    log.error("x", "e" * (MAX_MSG_CHARS + 50))
    msg = lines(stream)[0]["msg"]
    assert msg.startswith("e" * MAX_MSG_CHARS + " … [text len=")
    assert len(msg) < MAX_MSG_CHARS + 60


def test_text_digest_is_length_and_hash() -> None:
    assert text_digest("abc") == "[text len=3 sha256=ba7816bf8f01]"


def test_secret_values_reads_only_set_variables() -> None:
    environ = {"GEMINI_API_KEY": FAKE_KEY, "GROQ_API_KEY": "", "PATH": "/usr/bin"}
    assert secret_values(SECRET_NAMES, environ) == frozenset({FAKE_KEY})


def test_secret_names_cover_trd_section_14() -> None:
    assert set(SECRET_NAMES) >= {
        "GEMINI_API_KEY",
        "GROQ_API_KEY",
        "OPENROUTER_API_KEY",
        "CF_API_TOKEN",
        "CF_AI_TOKEN",
        "CF_ACCOUNT_ID",
        "GH_DISPATCH_TOKEN",
        "GITHUB_TOKEN",
    }
