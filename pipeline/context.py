"""RunContext: everything a block gets for one edition build (TRD §5.1, §3.1).

Agents are called as `run(ctx, inp)` (TRD §5.2) and take all they need from `ctx`: nothing is
global and there are no singletons. The orchestrator builds one context per run with
`RunContext.create()` and a step-scoped copy per step with `ctx.for_step()`:

    ctx = RunContext.create("2026-12-04-morning", config=config, stores=stores, ai=router)
    step = ctx.for_step("a4_verifier")      # step_deadline from budget.yaml, log bound to a4
    step.check_deadline()                   # raises DeadlineReached once time is up
    step.log.info("step.start")

Times are UTC (`ctx.now()`, `deadline`, `step_deadline`); see `pipeline.clock`.
"""

import os
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Protocol, Self, TextIO

from pipeline.ai.router import RunOutcome
from pipeline.clock import Clock, SystemClock, edition_window, parse_edition_key, to_utc
from pipeline.config import Config
from pipeline.errors import DeadlineReached
from pipeline.log import SECRET_NAMES, Level, Logger, Redactor, secret_values
from pipeline.schemas.common import EditionKind
from pipeline.schemas.stores import StepName

__all__ = ["AiRouter", "RunContext", "StoreAccess"]


class StoreAccess(Protocol):
    """The read/write API over the stores (`pipeline/stores/`, TRD §10).

    Its members are defined by the store access layer (T-M1-03).
    """


class AiRouter(Protocol):
    """The AI router (`pipeline/ai/router.py`, TRD §6.4, docs/blocks/ai-layer.md)."""

    def run(
        self,
        job: str,
        vars: Mapping[str, str],
        *,
        exclude_providers: Collection[str] | None = None,
        exclude_makers: Collection[str] | None = None,
    ) -> RunOutcome:
        """Run `job` on the first model of its chain that is allowed and works (FR-AI-01).
        Raises `QuotaExhausted`, `ProviderError` or `DeadlineReached` when none can."""
        ...

    def set_step_deadline(self, deadline: datetime | None) -> None:
        """Called at the start of each step with `ctx.step_deadline`."""
        ...


@dataclass(frozen=True, kw_only=True)
class RunContext:
    """What every block receives (TRD §5.1). Immutable: `for_step()` returns a copy."""

    edition_key: str
    kind: EditionKind
    clock: Clock = field(repr=False)
    # The edition cutoff (schedule.yaml), UTC: the edition must be staged by then.
    deadline: datetime
    # When the current step's time budget ends (UTC); never after `deadline`.
    step_deadline: datetime
    config: Config = field(repr=False)
    stores: StoreAccess = field(repr=False)
    ai: AiRouter = field(repr=False)
    log: Logger = field(repr=False)
    dry_run: bool = False
    no_ai: bool = False
    # The step this context is scoped to (set by `for_step`); None for the run as a whole.
    block: StepName | None = None

    def __post_init__(self) -> None:
        _, kind = parse_edition_key(self.edition_key)
        if kind != self.kind:
            raise ValueError(f"kind {self.kind!r} does not match edition key {self.edition_key!r}")
        deadline = to_utc(self.deadline)
        step_deadline = to_utc(self.step_deadline)
        if step_deadline > deadline:
            raise ValueError("step_deadline must not be after deadline")
        object.__setattr__(self, "deadline", deadline)
        object.__setattr__(self, "step_deadline", step_deadline)

    @classmethod
    def create(
        cls,
        edition_key: str,
        *,
        config: Config,
        stores: StoreAccess,
        ai: AiRouter,
        clock: Clock | None = None,
        deadline: datetime | None = None,
        dry_run: bool = False,
        no_ai: bool = False,
        environ: Mapping[str, str] | None = None,
        log_stream: TextIO | None = None,
        log_level: Level = "info",
    ) -> Self:
        """The context for one build of `edition_key`.

        `deadline` defaults to the edition's cutoff from `schedule.yaml`. `environ` (default
        `os.environ`) is read only for the values of secret variables, so the logger can redact
        them (TRD §3.4).
        """
        clock = clock if clock is not None else SystemClock()
        _, kind = parse_edition_key(edition_key)
        if deadline is None:
            deadline = edition_window(edition_key, config.schedule).cutoff
        names = {*SECRET_NAMES}
        for provider in config.providers.providers.values():
            names.update(provider.secrets)
        secrets = secret_values(sorted(names), os.environ if environ is None else environ)
        log = Logger(
            clock,
            edition=edition_key,
            stream=log_stream,
            min_level=log_level,
            redactor=Redactor(secrets),
        )
        return cls(
            edition_key=edition_key,
            kind=kind,
            clock=clock,
            deadline=deadline,
            step_deadline=deadline,
            config=config,
            stores=stores,
            ai=ai,
            log=log,
            dry_run=dry_run,
            no_ai=no_ai,
        )

    def now(self) -> datetime:
        """The current time, UTC, from the run's clock (the only source of "now")."""
        return self.clock.now()

    def for_step(self, block: StepName, budget: timedelta | None = None) -> Self:
        """A copy scoped to one step: its log lines name `block`, and `step_deadline` is now
        plus the step's budget (`budget.yaml` `steps_min` unless given), capped at `deadline`.
        """
        if budget is None:
            budget = timedelta(minutes=getattr(self.config.budget.steps_min, block))
        if budget <= timedelta(0):
            raise ValueError(f"step budget must be positive, got {budget}")
        return replace(
            self,
            block=block,
            step_deadline=min(self.now() + budget, self.deadline),
            log=self.log.bind(block=block),
        )

    def time_left(self) -> timedelta:
        """Time until the step deadline (negative once it has passed)."""
        return self.step_deadline - self.now()

    def deadline_reached(self) -> bool:
        return self.now() >= self.step_deadline

    def check_deadline(self) -> None:
        """Raise `DeadlineReached` once the step budget or the edition cutoff is used up."""
        now = self.now()
        if now >= self.deadline:
            raise DeadlineReached(
                f"edition cutoff {self.deadline.isoformat()} reached at {now.isoformat()}"
            )
        if now >= self.step_deadline:
            raise DeadlineReached(
                f"time budget of {self.block or 'the run'} ended at "
                f"{self.step_deadline.isoformat()} (now {now.isoformat()})"
            )
