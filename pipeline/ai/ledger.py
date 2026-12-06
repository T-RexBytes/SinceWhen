"""Quota Ledger: per-slot usage and provider reset windows (TRD §6.5)."""

from collections import Counter
from collections.abc import Collection, Mapping
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from pipeline.ai.base import Usage
from pipeline.ai.capacity import INF, Pool
from pipeline.ai.gate import CallKind
from pipeline.ai.pacing import WINDOW_S, Entry, Pacer
from pipeline.clock import Clock
from pipeline.config import Provider, ProvidersConfig, ResetsAt
from pipeline.schemas.common import parse_edition_key
from pipeline.schemas.stores import AiUse, LedgerCall, LedgerHeadroom, LedgerModel, LedgerUsage
from pipeline.stores.ledger_store import LedgerStore

_ZERO = LedgerUsage(requests=0, tokens=0, neurons=0)
_MINUTE = timedelta(seconds=WINDOW_S)
_EDITIONS_KEPT = 8  # a pool serves one daily window, so older editions are never read again


def _window_start(now: datetime, reset: ResetsAt) -> datetime:
    zone = ZoneInfo(reset.tz)
    day = now.astimezone(zone).date()
    today = datetime.combine(day, reset.time, zone).astimezone(UTC)
    if today <= now:
        return today
    return datetime.combine(day - timedelta(days=1), reset.time, zone).astimezone(UTC)


def _add(previous: LedgerUsage, tokens: int, neurons: int) -> LedgerUsage:
    return LedgerUsage(
        requests=previous.requests + 1,
        tokens=previous.tokens + tokens,
        neurons=previous.neurons + neurons,
    )


def _remaining(headers: Mapping[str, str]) -> dict[str, int]:
    """Extract only numeric remaining-quota counts from the provider client's filtered metadata."""
    remaining: dict[str, int] = {}
    for name, value in headers.items():
        parts = name.split("-")
        if len(parts) == 4 and parts[2] == "remaining" and parts[3] in {"requests", "tokens"}:
            try:
                count = int(value)
            except ValueError:
                continue
            if count >= 0:
                remaining[parts[3]] = count
    return remaining


class QuotaLedgerGate:
    """A quota gate for one edition. Call save at step boundaries and at run exit."""

    def __init__(
        self,
        config: ProvidersConfig,
        store: LedgerStore,
        edition: str,
        *,
        clock: Clock,
        available_providers: Collection[str] | None = None,
    ) -> None:
        parse_edition_key(edition)
        self._config = config
        self._providers: dict[str, Provider] = dict(config.providers.items())
        self._available = frozenset(
            self._providers if available_providers is None else available_providers
        )
        self._store = store
        self._edition = edition
        self._clock = clock
        self._ledger = store.read()
        # Build-start recovery may already have opened this store.
        self._conservative = bool(store.recoveries)
        self._worker_slots = tuple(slot for slot in config.models if slot.startswith("workers_ai/"))

    def save(self) -> None:
        self._store.write(self._ledger)

    def _limit(self, configured: int | None) -> int | None:
        return configured // 2 if self._conservative and configured is not None else configured

    def _share(self, provider: Provider, limit: int) -> int:
        return int(Decimal(str(provider.edition_share)) * limit)

    def _remaining_limit(
        self, provider: Provider, configured: int | None, daily: int, edition: int
    ) -> float:
        limit = self._limit(configured)
        return INF if limit is None else min(limit - daily, self._share(provider, limit) - edition)

    def _pool(self, slot: str, provider: Provider, now: datetime) -> LedgerModel:
        limits = self._config.models[slot].limits
        start = _window_start(now, provider.resets_at)
        pool = self._ledger.models.get(slot)
        if pool is None:
            return LedgerModel(
                window_start=start,
                requests=0,
                tokens=0,
                neurons=0,
                **limits.model_dump(),
                resets_at=provider.resets_at,
                last_429=None,
                editions={},
                recent=[],
                headroom=None,
            )
        # A reset schedule change preserves the existing charges until its next boundary.
        if pool.resets_at != provider.resets_at:
            pool = pool.model_copy(update={"window_start": start})
        elif pool.window_start < start:
            pool = pool.model_copy(
                update={"window_start": start, "requests": 0, "tokens": 0, "neurons": 0}
            )
        return pool.model_copy(update={**limits.model_dump(), "resets_at": provider.resets_at})

    def remaining(self) -> tuple[dict[str, Pool], AiUse]:
        """Read the daily pools within the edition shares and the edition's total charges.

        Minute pacing stays with the router. Neurons have no conversion to calls or tokens.
        """
        now = self._clock.now()
        pools: dict[str, Pool] = {}
        for slot, model in self._config.models.items():
            name = slot.split("/", 1)[0]
            provider = self._providers[name]
            pool = self._pool(slot, provider, now)
            used = pool.editions.get(self._edition, _ZERO)
            pools[slot] = Pool(0, 0)
            if (
                model.name is None
                or name not in self._available
                or pool.npd is not None
                or (pool.rpd is None and pool.tpd is None)
                or 0 in map(self._limit, (pool.rpd, pool.tpd, pool.rpm, pool.tpm))
            ):
                continue
            requests_left = self._remaining_limit(provider, pool.rpd, pool.requests, used.requests)
            reported = pool.headroom
            if (
                reported is not None
                and reported.window_start == pool.window_start
                and reported.requests_left is not None
            ):
                requests_left = min(requests_left, reported.requests_left)
            tokens_left = self._remaining_limit(provider, pool.tpd, pool.tokens, used.tokens)
            pools[slot] = Pool(max(0, requests_left), max(0, tokens_left))
        charges = self.usage_by_provider().values()
        return pools, AiUse(
            calls=sum(used.calls for used in charges),
            tokens=sum(used.tokens for used in charges),
        )

    def usage_by_provider(self) -> dict[str, AiUse]:
        """This edition's charges across all slots, including failed calls and repairs."""
        calls: Counter[str] = Counter()
        tokens: Counter[str] = Counter()
        for slot, pool in self._ledger.models.items():
            used = pool.editions.get(self._edition)
            if used is not None:
                name = slot.split("/", 1)[0]
                calls[name] += used.requests
                tokens[name] += used.tokens
        return {name: AiUse(calls=count, tokens=tokens[name]) for name, count in calls.items()}

    def allows(self, slot: str, est_input_tokens: int, est_output_tokens: int) -> bool:
        model = self._config.models.get(slot)
        if model is None or model.name is None:
            return False
        now = self._clock.now()
        name = slot.split("/", 1)[0]
        if name not in self._available:
            return False
        provider = self._providers[name]
        pool = self._pool(slot, provider, now)
        if 0 in map(self._limit, (pool.rpd, pool.tpd, pool.npd, pool.rpm, pool.tpm)):
            return False
        reported = pool.headroom
        if (
            reported is not None
            and reported.window_start == pool.window_start
            and reported.requests_left == 0
        ):
            return False
        used = pool.editions.get(self._edition, _ZERO)
        daily_neurons, edition_neurons = pool.neurons, used.neurons
        if name == "workers_ai" and len(self._worker_slots) > 1:
            # Workers AI's neuron ceiling is account-wide, even with several model slots.
            workers = [self._pool(key, provider, now) for key in self._worker_slots]
            daily_neurons = sum(worker.neurons for worker in workers)
            edition_neurons = sum(
                worker.editions.get(self._edition, _ZERO).neurons for worker in workers
            )
        return (
            self._remaining_limit(provider, pool.rpd, pool.requests, used.requests) >= 1
            and self._remaining_limit(provider, pool.tpd, pool.tokens, used.tokens)
            >= est_input_tokens + est_output_tokens
            and self._remaining_limit(provider, pool.npd, daily_neurons, edition_neurons) >= 1
        )

    def wait_for(self, slot: str, tokens: int) -> float:
        now = self._clock.now()
        name = slot.split("/", 1)[0]
        pool = self._pool(slot, self._providers[name], now)
        minute = Pacer(
            self._limit(pool.rpm),
            self._limit(pool.tpm),
            lambda: 0.0,
            entries=(
                Entry((call.at - now).total_seconds(), call.tokens)
                for call in sorted(pool.recent, key=lambda call: call.at)
            ),
        )
        wait = minute.wait_for(tokens)
        reported = pool.headroom
        if (
            reported is not None
            and reported.tokens_left is not None
            and tokens > reported.tokens_left
        ):
            wait = max(wait, (reported.observed_at + _MINUTE - now).total_seconds())
        return wait

    def record(self, slot: str, usage: Usage, *, kind: CallKind) -> None:
        now = self._clock.now()
        name = slot.split("/", 1)[0]
        provider = self._providers[name]
        pool = self._pool(slot, provider, now)
        tokens = usage.input_tokens + usage.output_tokens
        neurons = usage.neurons
        if neurons is None:
            # No token-to-neuron estimate is available. Charge the allowance for an
            # unmetered attempt that was not rejected with a 429.
            limit = self._limit(pool.npd)
            neurons = (
                self._share(provider, limit) if limit is not None and not usage.rate_limited else 0
            )
        daily = _add(pool, tokens, neurons)
        edition = _add(pool.editions.get(self._edition, _ZERO), tokens, neurons)
        editions = sorted((pool.editions | {self._edition: edition}).items())
        recent = [call for call in pool.recent if call.at > now - _MINUTE]
        self._ledger.models[slot] = pool.model_copy(
            update={
                **daily.model_dump(),
                "editions": dict(editions[-_EDITIONS_KEPT:]),
                "recent": [*recent, LedgerCall(at=now, tokens=tokens)],
                "last_429": now if usage.rate_limited else pool.last_429,
                "headroom": _groq_headroom(pool, now, usage) if name == "groq" else None,
            }
        )


def _groq_headroom(pool: LedgerModel, now: datetime, usage: Usage) -> LedgerHeadroom | None:
    # Groq reports daily request and minute token headroom.
    remaining = _remaining(usage.rate_limit_headers)
    previous = pool.headroom
    requests, tokens = remaining.get("requests"), remaining.get("tokens")
    observed_at = now
    if previous is not None:
        if (
            requests is None
            and previous.window_start == pool.window_start
            and previous.requests_left is not None
        ):
            requests = max(0, previous.requests_left - 1)
        if (
            tokens is None
            and now - previous.observed_at < _MINUTE
            and previous.tokens_left is not None
        ):
            tokens = max(0, previous.tokens_left - usage.input_tokens - usage.output_tokens)
            observed_at = previous.observed_at
    if requests is None and tokens is None:
        return None
    return LedgerHeadroom(
        window_start=pool.window_start,
        requests_left=requests,
        tokens_left=tokens,
        observed_at=observed_at,
    )
