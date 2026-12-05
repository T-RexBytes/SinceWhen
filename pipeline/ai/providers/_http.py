"""Shared HTTP step for the provider clients: one POST, bounded body, errors mapped (TRD §6.4, §12).

Provider replies are untrusted input: the body is read in chunks and refused past a size cap.
Each call has a TOTAL wall-time budget of `timeout_s` (TRD §6.4): httpx's own timeouts are per
phase, so the budget is also checked when the reply headers arrive and after every body chunk.
"""

import json
import math
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx

from pipeline.ai.base import (
    InvalidOutput,
    ProviderRequestError,
    ProviderTimeout,
    ProviderUnavailable,
    RateLimited,
    ResponseTooLarge,
    keep_rate_limit_headers,
)

MAX_RETRY_AFTER_S = 3600.0

__all__ = ["HttpReply", "post_json", "retry_after_seconds"]


@dataclass(frozen=True)
class HttpReply:
    body: Any
    headers: Mapping[str, str]
    latency_ms: int
    # HTTP status of the reply (always 2xx here: other statuses raise).
    status: int = 200


def retry_after_seconds(value: str | None) -> float | None:
    """`retry-after` as seconds; None if absent, not finite, negative; capped at 3600."""
    if value is None:
        return None
    try:
        seconds = float(value.strip())
    except ValueError:
        return None
    if not math.isfinite(seconds) or seconds < 0:
        return None
    return min(seconds, MAX_RETRY_AFTER_S)


def post_json(
    client: httpx.Client,
    provider: str,
    url: str,
    headers: Mapping[str, str],
    body: Mapping[str, Any],
    timeout_s: float,
    max_bytes: int,
    *,
    clock: Callable[[], float] = time.monotonic,
) -> HttpReply:
    """POST `body` as JSON once. Returns the decoded JSON body or raises a typed error.

    `timeout_s` is the total wall time of the call: connect, send and the whole streamed reply.
    httpx enforces each phase with `timeout_s` too, and this function raises `ProviderTimeout`
    as soon as the clock passes the deadline, at the reply headers and after each chunk. The
    clock is injectable for tests.
    """
    started = clock()
    deadline = started + timeout_s
    chunks: list[bytes] = []
    size = 0

    def over_budget() -> None:
        if clock() > deadline:
            raise ProviderTimeout(f"{provider}: call timed out after {timeout_s:g}s")

    try:
        with client.stream(
            "POST", url, headers=dict(headers), json=body, timeout=timeout_s
        ) as response:
            over_budget()
            status = response.status_code
            reply_headers = {k.lower(): v for k, v in response.headers.items()}
            if status == 429:
                raise RateLimited(
                    f"{provider}: rate limited (HTTP 429)",
                    retry_after_seconds(reply_headers.get("retry-after")),
                    keep_rate_limit_headers(reply_headers),
                    status=status,
                )
            if status >= 500:
                raise ProviderUnavailable(
                    f"{provider}: server error (HTTP {status})", status=status
                )
            if status >= 400:
                raise ProviderRequestError(
                    f"{provider}: request refused (HTTP {status})", status=status
                )
            declared = reply_headers.get("content-length", "")
            if declared.isdigit() and int(declared) > max_bytes:
                raise ResponseTooLarge(
                    f"{provider}: reply larger than {max_bytes} bytes", status=status
                )
            for chunk in response.iter_bytes():
                over_budget()
                size += len(chunk)
                if size > max_bytes:
                    raise ResponseTooLarge(
                        f"{provider}: reply larger than {max_bytes} bytes", status=status
                    )
                chunks.append(chunk)
            over_budget()
    except httpx.TimeoutException:
        raise ProviderTimeout(f"{provider}: call timed out after {timeout_s:g}s") from None
    except httpx.HTTPError:
        raise ProviderUnavailable(f"{provider}: connection failed") from None
    latency_ms = int((clock() - started) * 1000)
    raw = b"".join(chunks)
    try:
        decoded = json.loads(raw)
    except ValueError:
        raise InvalidOutput(f"{provider}: reply envelope is not JSON", status=status) from None
    return HttpReply(decoded, keep_rate_limit_headers(reply_headers), latency_ms, status)
