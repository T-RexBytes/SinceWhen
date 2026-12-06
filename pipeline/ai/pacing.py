"""Pacing: a sliding 60-second window per model slot under its RPM and TPM (TRD §6.4).

Providers count requests and tokens over the last minute, so the pacer does too: a call is
allowed only if the requests in the last 60 s are below `rpm` AND the tokens in the last 60 s
plus the call's estimate are within `tpm`; otherwise it waits until enough of the oldest
entries are 60 s old. A null (or zero) limit means no limit of that kind. Pure arithmetic over
an injected monotonic clock: the router does the sleeping, so tests never wait.
"""

from collections import deque
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Final

__all__ = ["WINDOW_S", "Entry", "Pacer"]

WINDOW_S: Final = 60.0
# An entry exactly WINDOW_S old is out of the window (floating-point slack).
_EPS: Final = 1e-9


@dataclass
class Entry:
    """One call in the window: when it started and the tokens charged for it."""

    at: float
    tokens: int


class Pacer:
    def __init__(
        self,
        rpm: int | None,
        tpm: int | None,
        monotonic: Callable[[], float],
        *,
        entries: Iterable[Entry] = (),
    ) -> None:
        self._rpm = rpm or None
        self._tpm = tpm or None
        self._mono = monotonic
        self._entries = deque(entries)

    def _prune(self, now: float) -> None:
        while self._entries and now - self._entries[0].at >= WINDOW_S - _EPS:
            self._entries.popleft()

    def wait_for(self, tokens: int) -> float:
        """Seconds until a call of about `tokens` fits (0 if it fits now). An estimate above
        the whole `tpm` is treated as `tpm`, so it is served once the window is empty."""
        now = self._mono()
        self._prune(now)
        if self._rpm is None and self._tpm is None:
            return 0.0
        need = min(tokens, self._tpm) if self._tpm is not None else 0
        entries = list(self._entries)
        used = sum(e.tokens for e in entries)
        for dropped in range(len(entries) + 1):
            count = len(entries) - dropped
            fits_requests = self._rpm is None or count < self._rpm
            fits_tokens = self._tpm is None or used + need <= self._tpm
            if fits_requests and fits_tokens:
                return 0.0 if dropped == 0 else entries[dropped - 1].at + WINDOW_S - now
            if dropped < len(entries):
                used -= entries[dropped].tokens
        return 0.0  # unreachable: an empty window always fits

    def take(self, tokens: int) -> Entry:
        """Charge a call that starts now."""
        now = self._mono()
        self._prune(now)
        entry = Entry(now, tokens)
        self._entries.append(entry)
        return entry

    @staticmethod
    def settle(entry: Entry, actual: int) -> None:
        """Charge the real tokens instead of the estimate (0 = not reported: keep the
        estimate), so an overshoot counts."""
        if actual > 0:
            entry.tokens = actual
