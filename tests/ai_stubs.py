"""Typed test stubs for the AI router protocol."""

from collections.abc import Collection, Mapping
from datetime import datetime

from pipeline.ai.router import RunOutcome


class NullRouter:
    """An `AiRouter` for tests that must never reach AI: any call raises."""

    def run(
        self,
        job: str,
        vars: Mapping[str, str],
        *,
        deadline: datetime | None = None,
        exclude_providers: Collection[str] | None = None,
        exclude_makers: Collection[str] | None = None,
    ) -> RunOutcome:
        raise AssertionError(f"unexpected AI call: {job}")
