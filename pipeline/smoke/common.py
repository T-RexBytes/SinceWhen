"""What the smoke stages share: the run's settings, fixture inputs and slot availability."""

import json
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path

from pipeline.ai.router import JobSpec
from pipeline.clock import Clock
from pipeline.config import Chains, Config
from pipeline.errors import ConfigError
from pipeline.log import Logger
from pipeline.smoke.report import Sanitizer, UsageTally

__all__ = [
    "SmokeEnv",
    "availability",
    "chain_of",
    "job_names",
    "load_inputs",
    "model_slots",
]


@dataclass
class SmokeEnv:
    """Everything a stage needs, built once per run (and by tests with fakes)."""

    config: Config
    environ: Mapping[str, str]
    clock: Clock
    sanitizer: Sanitizer
    log: Logger
    jobs: Mapping[str, JobSpec]
    fixtures_dir: Path
    tally: UsageTally = field(default_factory=UsageTally)
    monotonic: Callable[[], float] = time.monotonic
    sleep: Callable[[float], None] = time.sleep
    # When the whole run must be over (UTC).
    run_deadline: datetime | None = None

    def stage_deadline(self, stage: str) -> datetime:
        """When `stage` must stop: its own budget, but never after the run's deadline."""
        minutes: int = getattr(self.config.budget.smoke, f"{stage}_min")
        deadline = self.clock.now() + timedelta(minutes=minutes)
        return min(deadline, self.run_deadline) if self.run_deadline else deadline


def preflight(fixtures_dir: Path, jobs: Mapping[str, JobSpec]) -> list[str]:
    """Problems that make a run pointless: a job without its fixture input or `values` helper.
    Empty when the run can start."""
    problems: list[str] = []
    for job in job_names():
        spec = jobs.get(job)
        if spec is None or spec.values is None:
            problems.append(f"job {job} has no spec or no values helper")
            continue
        try:
            spec.values(**load_inputs(fixtures_dir, job))
        except Exception as exc:
            problems.append(f"job {job}: {type(exc).__name__}: {str(exc)[:160]}")
    return problems


def job_names() -> list[str]:
    """The AI jobs in `providers.yaml` chain order."""
    return list(Chains.model_fields)


def chain_of(config: Config, job: str) -> list[str]:
    chain: list[str] = getattr(config.providers.chains, job)
    return chain


def model_slots(config: Config) -> list[str]:
    return list(config.providers.models)


def load_inputs(fixtures_dir: Path, job: str) -> dict[str, object]:
    """The plain inputs of one job from `fixtures/ai/<job>/input.json` (synthetic text)."""
    path = fixtures_dir / "ai" / job / "input.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise ConfigError(f"smoke input for job {job} is missing or invalid: {path}") from exc
    if not isinstance(data, dict):
        raise ConfigError(f"smoke input for job {job} must be a JSON object: {path}")
    return data


def availability(config: Config, environ: Mapping[str, str], slot: str) -> str | None:
    """Why `slot` cannot be called (None = it can): no model name, or a missing secret (by
    name, never value)."""
    model = config.providers.models[slot]
    if model.name is None or model.maker is None:
        return "model not chosen (no name in providers.yaml)"
    provider = next(p for n, p in config.providers.providers.items() if n == slot.split("/", 1)[0])
    missing = [name for name in provider.secrets if not environ.get(name)]
    if missing:
        return f"missing environment variable {', '.join(missing)}"
    return None
