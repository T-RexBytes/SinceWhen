"""Shared HTTP step for the provider clients: one POST, bounded body, errors mapped (TRD §6.4, §12).

Provider replies are untrusted input: the body is read in chunks and refused past a size cap.
"""

import json
import math
import time
from collections.abc import Mapping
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
) -> HttpReply:
    """POST `body` as JSON once. Returns the decoded JSON body or raises a typed error.

    `timeout_s` is httpx's per-phase timeout (connect, write, each read), not total wall time.
    """
    started = time.monotonic()
    chunks: list[bytes] = []
    size = 0
    try:
        with client.stream(
            "POST", url, headers=dict(headers), json=body, timeout=timeout_s
        ) as response:
            status = response.status_code
            reply_headers = {k.lower(): v for k, v in response.headers.items()}
            if status == 429:
                raise RateLimited(
                    f"{provider}: rate limited (HTTP 429)",
                    retry_after_seconds(reply_headers.get("retry-after")),
                    keep_rate_limit_headers(reply_headers),
                )
            if status >= 500:
                raise ProviderUnavailable(f"{provider}: server error (HTTP {status})")
            if status >= 400:
                raise ProviderRequestError(f"{provider}: request refused (HTTP {status})")
            declared = reply_headers.get("content-length", "")
            if declared.isdigit() and int(declared) > max_bytes:
                raise ResponseTooLarge(f"{provider}: reply larger than {max_bytes} bytes")
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > max_bytes:
                    raise ResponseTooLarge(f"{provider}: reply larger than {max_bytes} bytes")
                chunks.append(chunk)
    except httpx.TimeoutException:
        raise ProviderTimeout(f"{provider}: call timed out after {timeout_s:g}s") from None
    except httpx.HTTPError:
        raise ProviderUnavailable(f"{provider}: connection failed") from None
    latency_ms = int((time.monotonic() - started) * 1000)
    raw = b"".join(chunks)
    try:
        decoded = json.loads(raw)
    except ValueError:
        raise InvalidOutput(f"{provider}: reply envelope is not JSON") from None
    return HttpReply(decoded, keep_rate_limit_headers(reply_headers), latency_ms)
