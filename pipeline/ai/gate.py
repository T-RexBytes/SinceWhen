"""The quota gate the router asks before each call and tells after each call (TRD §6.5).

The Quota Ledger (T-M2-04) implements `QuotaGate`. This module only holds the protocol and two
simple implementations: `UnlimitedGate` (no limits, records nothing) and `InMemoryGate` (for
tests and dry runs). Neither knows about resets, shares or stores.
"""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Literal, Protocol, runtime_checkable

from pipeline.ai.base import Usage

__all__ = ["CallKind", "InMemoryGate", "PacingGate", "QuotaGate", "Recorded", "UnlimitedGate"]

# "call": the first call of a job; "retry": a call repeated after a 429, 5xx or timeout;
# "repair": the one repair call after invalid output (TRD §6.3). All count against quota.
CallKind = Literal["call", "retry", "repair"]


class QuotaGate(Protocol):
    """What the router needs from the Quota Ledger. `slot` is the config key, for example
    `groq/gpt-oss-120b` (one pool per slot)."""

    def allows(self, slot: str, est_input_tokens: int, est_output_tokens: int) -> bool:
        """Whether one more call of about this size fits the slot's pool and the edition's
        share of it."""
        ...

    def record(self, slot: str, usage: Usage, *, kind: CallKind) -> None:
        """One provider call was made (also a failed one: then `usage` has zero tokens and,
        for a 429, the rate-limit headers). Count one request plus the tokens."""
        ...


@runtime_checkable
class PacingGate(Protocol):
    """A quota gate that also knows about minute usage from prior runs."""

    def wait_for(self, slot: str, tokens: int) -> float: ...


class UnlimitedGate:
    """Allows everything, records nothing."""

    def allows(self, slot: str, est_input_tokens: int, est_output_tokens: int) -> bool:
        return True

    def record(self, slot: str, usage: Usage, *, kind: CallKind) -> None:
        return None


@dataclass(frozen=True)
class Recorded:
    slot: str
    usage: Usage
    kind: CallKind


class InMemoryGate:
    """Counts calls in memory. `denied` slots never fit; `max_requests` caps requests per slot."""

    def __init__(
        self,
        *,
        denied: Iterable[str] = (),
        max_requests: Mapping[str, int] | None = None,
    ) -> None:
        self.denied: set[str] = set(denied)
        self.max_requests: dict[str, int] = dict(max_requests or {})
        self.recorded: list[Recorded] = []
        self.asked: list[tuple[str, int, int]] = []

    def requests(self, slot: str) -> int:
        return sum(1 for r in self.recorded if r.slot == slot)

    def tokens(self, slot: str) -> int:
        return sum(
            r.usage.input_tokens + r.usage.output_tokens for r in self.recorded if r.slot == slot
        )

    def kinds(self, slot: str) -> Counter[str]:
        return Counter(r.kind for r in self.recorded if r.slot == slot)

    def allows(self, slot: str, est_input_tokens: int, est_output_tokens: int) -> bool:
        self.asked.append((slot, est_input_tokens, est_output_tokens))
        if slot in self.denied:
            return False
        cap = self.max_requests.get(slot)
        return cap is None or self.requests(slot) < cap

    def record(self, slot: str, usage: Usage, *, kind: CallKind) -> None:
        self.recorded.append(Recorded(slot, usage, kind))
