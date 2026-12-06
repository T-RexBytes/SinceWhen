"""Provider interface, results and typed provider errors (TRD §6.1, §3.3).

A client makes ONE attempt per `complete()` call. Retries, backoff, pacing, the repair call and
the move to the next provider belong to the router (T-M2-03) and the prompt layer (T-M2-02).

Error messages never carry an API key, an auth header, a URL or any part of the prompt.
"""

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Final, Protocol

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from pipeline.errors import ProviderError

__all__ = [
    "InvalidOutput",
    "OutputTruncated",
    "Provider",
    "ProviderNotConfigured",
    "ProviderRequestError",
    "ProviderResult",
    "ProviderTimeout",
    "ProviderUnavailable",
    "RateLimited",
    "ResponseTooLarge",
    "Usage",
    "int_or_zero",
    "keep_rate_limit_headers",
    "parse_model_reply",
    "strip_fence",
]

_EMPTY: Final[Mapping[str, str]] = MappingProxyType({})


@dataclass(frozen=True)
class Usage:
    """What one call used. `rate_limit_headers` holds lower-cased `retry-after` and
    `x-ratelimit-*` headers only (never an auth header)."""

    input_tokens: int = 0
    output_tokens: int = 0
    latency_ms: int = 0
    rate_limit_headers: Mapping[str, str] = field(default_factory=lambda: _EMPTY)
    neurons: int | None = None
    rate_limited: bool = False


@dataclass(frozen=True)
class ProviderResult[T: BaseModel]:
    """A validated reply: the parsed model plus the raw text and the usage."""

    output: T
    raw_text: str
    usage: Usage
    provider: str
    model: str


class Provider(Protocol):
    """One AI provider (TRD §6.1)."""

    name: str

    def complete[T: BaseModel](
        self,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        temperature: float,
        max_output_tokens: int,
    ) -> ProviderResult[T]: ...


class RateLimited(ProviderError):  # noqa: N818 (TRD §3.3 style)
    """HTTP 429. `retry_after` is the provider's `retry-after` in seconds, if it sent one."""

    def __init__(
        self,
        message: str,
        retry_after: float | None = None,
        headers: Mapping[str, str] | None = None,
        *,
        status: int | None = None,
    ) -> None:
        super().__init__(message, status=status)
        self.retry_after = retry_after
        # Lower-cased `retry-after` / `x-ratelimit-*` headers of the 429 reply (quota, reset).
        self.headers: Mapping[str, str] = headers if headers is not None else _EMPTY


class ProviderUnavailable(ProviderError):  # noqa: N818 (TRD §3.3 style)
    """HTTP 5xx or a connection failure: retry, then the next provider."""


class ResponseTooLarge(ProviderUnavailable):
    """The reply body passed the size cap. Not repairable: a repeat would be as large."""


class OutputTruncated(ProviderUnavailable):
    """The reply stopped at the output-token limit (`length` in OpenAI-compatible replies,
    `MAX_TOKENS` in Gemini), whether or not it has text: the model spent the cap on reasoning or
    on text that was cut off. Not repairable, and no retry either: a repeat with the same cap
    would be cut the same way, so the router moves to the next slot at once. This is a rule
    change from PR #21, which kept a non-empty cut-off reply repairable (FR-AI-01). `usage` is
    what the call spent, so the Quota Ledger can count it."""

    def __init__(
        self, message: str, usage: Usage | None = None, *, status: int | None = None
    ) -> None:
        super().__init__(message, status=status)
        self.usage = usage if usage is not None else Usage()


class ProviderTimeout(ProviderError):  # noqa: N818 (TRD §3.3 style)
    """The call exceeded its timeout: the total wall time of the call (TRD §6.4)."""


class ProviderRequestError(ProviderError):
    """HTTP 4xx other than 429 (bad key, bad request): not retryable."""


class ProviderNotConfigured(ProviderError):  # noqa: N818 (TRD §3.3 style)
    """The provider has no client: a secret is missing or its client is not built yet."""


class InvalidOutput(ProviderError):  # noqa: N818 (TRD §3.3 style)
    """The reply was not valid JSON for the schema (or the envelope was malformed).

    Carries the raw text and the usage so the repair call and the Quota Ledger can use them.
    `message` says what was wrong, without echoing the model's values.
    """

    def __init__(
        self,
        message: str,
        raw_text: str = "",
        usage: Usage | None = None,
        *,
        status: int | None = None,
    ) -> None:
        super().__init__(message, status=status)
        self.message = message
        self.raw_text = raw_text
        self.usage = usage if usage is not None else Usage()


def int_or_zero(value: object) -> int:
    """A positive int from a provider's usage field; 0 for anything else."""
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


def keep_rate_limit_headers(headers: Mapping[str, str]) -> Mapping[str, str]:
    """Only `retry-after` and `x-ratelimit-*` headers, names lower-cased."""
    kept = {
        k.lower(): v
        for k, v in headers.items()
        if k.lower() == "retry-after" or k.lower().startswith("x-ratelimit")
    }
    return MappingProxyType(kept)


_FENCE = re.compile(r"^\s*```(?:json)?[ \t]*\n?(.*?)\n?```\s*$", re.DOTALL | re.IGNORECASE)


def strip_fence(raw_text: str) -> str:
    """The reply without an optional ```json fence around it."""
    fenced = _FENCE.match(raw_text)
    return fenced.group(1) if fenced else raw_text


def parse_model_reply[T: BaseModel](
    raw_text: str,
    schema: type[T],
    usage: Usage | None = None,
    *,
    status: int | None = None,
) -> T:
    """Strip an optional ```json fence, parse JSON, validate against `schema`.

    Raises `InvalidOutput` on any failure; the message names the problem and the failing field
    paths only, never the reply's values. `status` is the HTTP status of the reply, if any.
    """
    used = usage if usage is not None else Usage()
    text = strip_fence(raw_text)
    try:
        data = json.loads(text)
    except ValueError:
        raise InvalidOutput("reply is not valid JSON", raw_text, used, status=status) from None
    try:
        return schema.model_validate(data)
    except PydanticValidationError as exc:
        problems = "; ".join(
            f"{'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['msg']}" for e in exc.errors()
        )
        raise InvalidOutput(
            f"reply does not match the schema: {problems}", raw_text, used, status=status
        ) from None
