"""Structured logging: JSON lines on stdout, with a guard that keeps secrets out (TRD §3.4).

Each call writes one line:

    {"ts": "...+00:00", "level": "info", "edition": "2026-12-04-morning", "block": "a1_collector",
     "event": "step.end", "msg": "", "data": {"counts": {"items": 412}, "ms": 5310}}

`ts` comes from the run's clock (UTC); levels are `debug`, `info`, `warn`, `error`.

Never logged (TRD §3.4, SEC-06), enforced by `Redactor` on every line:

- **Secrets.** The values of the secret environment variables (TRD §14 names plus each
  provider's `secrets` in `providers.yaml`) are replaced wherever they appear; so are strings
  shaped like API tokens (`Bearer …`, GitHub, Google and Groq key formats) and any value whose
  key names a credential (`api_key`, `token`, `authorization`, `password`, …).
- **Full article text and full AI prompts.** A value under a text-like key (`prompt`, `text`,
  `body`, `content`, `html`, `article_text`) or any string longer than `MAX_VALUE_CHARS` is
  replaced by its length and hash (`text_digest`). Callers should log `text_digest(text)` (or
  counts) themselves; the guard is the safety net.

Logging never raises because of what it is given: values it can't represent become text.
"""

import hashlib
import json
import math
import re
import sys
from collections.abc import Iterable, Mapping
from datetime import date, datetime, timedelta
from enum import Enum
from typing import Final, Literal, TextIO

from pydantic import BaseModel

from pipeline.clock import Clock

__all__ = [
    "LEVELS",
    "MAX_MSG_CHARS",
    "MAX_VALUE_CHARS",
    "REDACTED",
    "SECRET_NAMES",
    "Level",
    "Logger",
    "Redactor",
    "secret_values",
    "text_digest",
]

Level = Literal["debug", "info", "warn", "error"]
LEVELS: Final[dict[Level, int]] = {"debug": 10, "info": 20, "warn": 30, "error": 40}

# Secret names the pipeline may see (TRD §14, SEC-01) plus the workflow's built-in token (used for
# the GitHub API, e.g. checkpoints). Providers' own `secrets` lists are added at run start.
SECRET_NAMES: Final = (
    "GEMINI_API_KEY",
    "GROQ_API_KEY",
    "OPENROUTER_API_KEY",
    "CF_API_TOKEN",
    "CF_AI_TOKEN",
    "CF_ACCOUNT_ID",
    "GH_DISPATCH_TOKEN",
    "GITHUB_TOKEN",
)

REDACTED: Final = "[redacted]"

# Guard limits (not product tunables): a data string longer than this is logged as its length
# and hash, so a stray article or prompt never lands in the log; a longer message is cut.
MAX_VALUE_CHARS: Final = 500
MAX_MSG_CHARS: Final = 2000
# Secret values shorter than this are not matched: replacing very short strings would mangle
# logs without protecting anything real.
_MIN_SECRET_CHARS: Final = 6
_MAX_DEPTH: Final = 8

# Strings shaped like credentials, redacted even when their variable is unknown.
_SECRET_SHAPES: Final = (
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"\bgsk_[A-Za-z0-9]{20,}"),
    re.compile(r"\bsk-or-[A-Za-z0-9_-]{20,}"),
)
# Keys whose values are credentials. `token` only as a whole word (`ai_tokens` is a count).
_SECRET_KEY: Final = re.compile(
    r"(?i)(secret|password|passwd|authorization|api[_-]?key|cookie|credential|(^|_)token$)"
)
# Keys whose values are long text (article bodies, prompts): only their length and hash.
_TEXT_KEY: Final = re.compile(r"(?i)(^|_)(prompt|text|body|content|html)$")


def text_digest(text: str) -> str:
    """Length and short SHA-256 of a text: what is logged instead of the text (TRD §3.4)."""
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]
    return f"[text len={len(text)} sha256={digest}]"


def secret_values(names: Iterable[str], environ: Mapping[str, str]) -> frozenset[str]:
    """The current values of the named secret variables (unset or empty ones skipped)."""
    return frozenset(value for name in names if (value := environ.get(name, "").strip()))


type JsonValue = str | int | float | bool | list[JsonValue] | dict[str, JsonValue] | None


class Redactor:
    """Removes secrets and long text from log values (TRD §3.4, SEC-06)."""

    def __init__(self, secrets: Iterable[str] = ()) -> None:
        # Longest first, so a secret that contains another is replaced whole.
        self._secrets = sorted(
            {s for s in secrets if len(s) >= _MIN_SECRET_CHARS}, key=len, reverse=True
        )

    def scrub(self, text: str) -> str:
        """Replace secret values and credential-shaped strings in `text`."""
        for secret in self._secrets:
            text = text.replace(secret, REDACTED)
        for shape in _SECRET_SHAPES:
            text = shape.sub(REDACTED, text)
        return text

    def message(self, msg: str) -> str:
        """A log message: scrubbed, and cut to `MAX_MSG_CHARS` with the full text's digest."""
        msg = self.scrub(msg)
        if len(msg) > MAX_MSG_CHARS:
            msg = f"{msg[:MAX_MSG_CHARS]} … {text_digest(msg)}"
        return msg

    def value(self, value: object, key: str | None = None, depth: int = 0) -> JsonValue:
        """`value` as JSON-ready data, with secrets and long text removed."""
        if key is not None:
            if _SECRET_KEY.search(key) and value is not None:
                return REDACTED
            if _TEXT_KEY.search(key) and isinstance(value, str):
                return text_digest(value)
        if value is None or isinstance(value, bool | int):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else str(value)
        if isinstance(value, str):
            return self._string(value)
        if isinstance(value, Enum):
            return self.value(value.value, key, depth)
        if isinstance(value, datetime | date):
            return value.isoformat()
        if isinstance(value, timedelta):
            return value.total_seconds()
        if isinstance(value, BaseException):
            return {"type": type(value).__name__, "msg": self.message(str(value))}
        if depth >= _MAX_DEPTH:
            return "[...]"
        if isinstance(value, BaseModel):
            return self.value(value.model_dump(mode="json"), key, depth + 1)
        if isinstance(value, Mapping):
            return {self.scrub(str(k)): self.value(v, str(k), depth + 1) for k, v in value.items()}
        if isinstance(value, set | frozenset):
            return [self.value(v, key, depth + 1) for v in sorted(value, key=repr)]
        if isinstance(value, list | tuple):
            return [self.value(v, key, depth + 1) for v in value]
        return self._string(str(value))

    def _string(self, text: str) -> str:
        text = self.scrub(text)
        return text_digest(text) if len(text) > MAX_VALUE_CHARS else text


class Logger:
    """Writes JSON log lines for one edition (and, once bound, one block)."""

    def __init__(
        self,
        clock: Clock,
        *,
        edition: str | None = None,
        block: str | None = None,
        stream: TextIO | None = None,
        min_level: Level = "info",
        redactor: Redactor | None = None,
    ) -> None:
        if min_level not in LEVELS:
            raise ValueError(f"min_level must be one of {list(LEVELS)}, got {min_level!r}")
        self._clock = clock
        self.edition = edition
        self.block = block
        self._stream = stream
        self._min_level = min_level
        self._redactor = redactor if redactor is not None else Redactor()

    def bind(self, *, block: str | None) -> "Logger":
        """The same logger, writing lines for `block`."""
        return Logger(
            self._clock,
            edition=self.edition,
            block=block,
            stream=self._stream,
            min_level=self._min_level,
            redactor=self._redactor,
        )

    def enabled(self, level: Level) -> bool:
        return LEVELS[level] >= LEVELS[self._min_level]

    def log(self, level: Level, event: str, msg: str = "", **data: object) -> None:
        """Write one line (if `level` is at or above the logger's minimum level)."""
        if not self.enabled(level):
            return
        redact = self._redactor
        line = {
            "ts": self._clock.now().isoformat(),
            "level": level,
            "edition": self.edition,
            "block": self.block,
            "event": redact.scrub(event),
            "msg": redact.message(msg),
            "data": redact.value(data),
        }
        stream = self._stream if self._stream is not None else sys.stdout
        stream.write(json.dumps(line, ensure_ascii=False, separators=(",", ":")) + "\n")
        stream.flush()

    def debug(self, event: str, msg: str = "", **data: object) -> None:
        self.log("debug", event, msg, **data)

    def info(self, event: str, msg: str = "", **data: object) -> None:
        self.log("info", event, msg, **data)

    def warn(self, event: str, msg: str = "", **data: object) -> None:
        self.log("warn", event, msg, **data)

    def error(self, event: str, msg: str = "", **data: object) -> None:
        self.log("error", event, msg, **data)

    def exception(
        self, event: str, exc: BaseException, *, level: Level = "error", **data: object
    ) -> None:
        """Log a caught exception: `msg` is its text, `data.error_type` its class name.

        TRD §3.1: an exception is never swallowed without logging it.
        """
        self.log(level, event, str(exc), error_type=type(exc).__name__, **data)
