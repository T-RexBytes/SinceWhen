"""FakeProvider for tests (TRD §15.4): fixture replies plus scripted failures.

Fixtures live at `fixtures/ai/<job>/<key>.json` as `{"text": "<the model's reply>"}` where `key`
is `fixture_key(system, user)`. A scripted queue (`script(...)`) is used first, one outcome per
call; once empty, the fixture lookup answers. Every call is recorded in `calls`.
"""

import hashlib
import json
from collections import deque
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from pydantic import BaseModel

from pipeline.ai.base import (
    ProviderRequestError,
    ProviderResult,
    ProviderTimeout,
    ProviderUnavailable,
    RateLimited,
    Usage,
    parse_model_reply,
)

__all__ = ["Call", "FakeProvider", "Outcome", "fixture_key"]

Kind = Literal["ok", "rate_limited", "unavailable", "timeout", "invalid_json", "schema_invalid"]


@dataclass(frozen=True)
class Outcome:
    kind: Kind
    text: str = ""
    retry_after: float | None = None


def ok(text: str) -> Outcome:
    return Outcome("ok", text)


def rate_limited(retry_after: float | None = None) -> Outcome:
    return Outcome("rate_limited", retry_after=retry_after)


def unavailable() -> Outcome:
    return Outcome("unavailable")


def timeout() -> Outcome:
    return Outcome("timeout")


def invalid_json() -> Outcome:
    return Outcome("invalid_json", "this is not json")


def schema_invalid(text: str = '{"unexpected_field": true}') -> Outcome:
    return Outcome("schema_invalid", text)


@dataclass(frozen=True)
class Call:
    model: str
    system: str
    user: str


def fixture_key(system: str, user: str) -> str:
    """The input hash a fixture file is named by: first 16 hex chars of sha256(system, user)."""
    digest = hashlib.sha256(f"{system}\n\x00\n{user}".encode()).hexdigest()
    return digest[:16]


class FakeProvider:
    def __init__(
        self,
        name: str = "fake",
        maker: str = "fake",
        *,
        job: str | None = None,
        fixtures_dir: Path | None = None,
    ) -> None:
        self.name = name
        self.maker = maker
        self.job = job
        self._fixtures = fixtures_dir if fixtures_dir is not None else Path("fixtures/ai")
        self._queue: deque[Outcome] = deque()
        self.calls: list[Call] = []

    def script(self, *outcomes: Outcome) -> None:
        """Queue outcomes; each `complete()` call consumes one."""
        self._queue.extend(outcomes)

    def complete[T: BaseModel](
        self,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        temperature: float,
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        self.calls.append(Call(model, system, user))
        outcome = self._queue.popleft() if self._queue else self._from_fixture(system, user)
        if outcome.kind == "rate_limited":
            raise RateLimited(f"{self.name}: rate limited (fake)", outcome.retry_after)
        if outcome.kind == "unavailable":
            raise ProviderUnavailable(f"{self.name}: server error (fake)")
        if outcome.kind == "timeout":
            raise ProviderTimeout(f"{self.name}: call timed out (fake)")
        usage = Usage(len(system + user) // 4, len(outcome.text) // 4, 0, {})
        output = parse_model_reply(outcome.text, schema, usage)
        return ProviderResult(output, outcome.text, usage, self.name, model)

    def _from_fixture(self, system: str, user: str) -> Outcome:
        if self.job is None:
            raise ProviderRequestError(f"{self.name}: no scripted outcome and no job set (fake)")
        path = self._fixtures / self.job / f"{fixture_key(system, user)}.json"
        if not path.is_file():
            raise ProviderRequestError(
                f"{self.name}: no fixture for job {self.job!r} key {fixture_key(system, user)}"
            )
        return Outcome("ok", json.loads(path.read_text(encoding="utf-8"))["text"])
