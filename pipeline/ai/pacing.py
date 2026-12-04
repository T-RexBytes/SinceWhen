"""Pacing: a token bucket per model slot under its RPM and TPM (TRD §6.4).

Pure arithmetic over an injected monotonic clock. The router does the sleeping, so tests run
with a fake clock and never wait. A bucket starts full (a burst of up to one minute's limit is
allowed) and refills continuously at `limit / 60` per second. A null (or zero) limit means no
bucket for that dimension.
"""

from collections.abc import Callable

__all__ = ["Pacer", "TokenBucket"]


class TokenBucket:
    def __init__(self, per_minute: int, monotonic: Callable[[], float]) -> None:
        if per_minute <= 0:
            raise ValueError("per_minute must be positive")
        self.capacity = float(per_minute)
        self._rate = per_minute / 60.0
        self._mono = monotonic
        self._level = self.capacity
        self._last = monotonic()

    def _refill(self) -> None:
        now = self._mono()
        self._level = min(self.capacity, self._level + (now - self._last) * self._rate)
        self._last = now

    def wait_for(self, amount: float) -> float:
        """Seconds to wait before `amount` can be taken (an amount above the capacity is
        treated as the capacity, so it can always be served eventually)."""
        self._refill()
        need = min(amount, self.capacity)
        return max(0.0, (need - self._level) / self._rate)

    def take(self, amount: float) -> None:
        self._refill()
        self._level -= min(amount, self.capacity)

    def give_back(self, amount: float) -> None:
        self._refill()
        self._level = min(self.capacity, self._level + amount)


class Pacer:
    """The request and token buckets of one model slot."""

    def __init__(self, rpm: int | None, tpm: int | None, monotonic: Callable[[], float]) -> None:
        self._requests = TokenBucket(rpm, monotonic) if rpm else None
        self._tokens = TokenBucket(tpm, monotonic) if tpm else None

    def wait_for(self, tokens: int) -> float:
        waits = [0.0]
        if self._requests is not None:
            waits.append(self._requests.wait_for(1))
        if self._tokens is not None:
            waits.append(self._tokens.wait_for(tokens))
        return max(waits)

    def take(self, tokens: int) -> None:
        if self._requests is not None:
            self._requests.take(1)
        if self._tokens is not None:
            self._tokens.take(tokens)

    def settle(self, estimated: int, actual: int) -> None:
        """Correct the token bucket once the real usage is known (0 = not reported: keep the
        estimate)."""
        if self._tokens is not None and 0 < actual < estimated:
            self._tokens.give_back(estimated - actual)
