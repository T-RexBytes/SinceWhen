"""The pipeline's typed exceptions (TRD §3.3).

Code raises only these (TRD §3.1). Each has one meaning and one handling:

- `SourceFetchError`: a source couldn't be fetched or parsed → skip the source, log, continue.
- `ProviderError`: an AI call failed (network, 5xx, invalid output) → next provider in chain.
- `QuotaExhausted`: the ledger says no capacity → next provider; then the quality ladder.
- `ValidationError`: data failed its schema → fail the step (a resume is possible).
- `DeadlineReached`: step time budget or cutoff hit → the orchestrator moves to assembly.
- `StoreCorrupt`: a store failed validation on read → recovery (TRD §10.4).
- `ConfigError`: a config file is missing, unreadable or invalid → fail the run at start.

The names are fixed by TRD §3.3 (hence no `Error` suffix on some of them).

All of them derive from `SinceWhenError`, so a caller can tell the pipeline's own failures from
unexpected bugs. The Run Log records an error's `type` as the class name (TRD §4.7).

`ValidationError` here is the pipeline's error, not `pydantic.ValidationError`: code that
validates data with Pydantic catches Pydantic's error and raises this one (with the message) so
the orchestrator handles every schema failure the same way.
"""

__all__ = [
    "ConfigError",
    "DeadlineReached",
    "NoIndependentReviewer",
    "ProviderError",
    "QuotaExhausted",
    "SinceWhenError",
    "SourceFetchError",
    "StoreCorrupt",
    "ValidationError",
]


class SinceWhenError(Exception):
    """Base of every typed pipeline exception (TRD §3.3)."""


class SourceFetchError(SinceWhenError):
    """A source couldn't be fetched or parsed: skip the source, log, continue."""


class ProviderError(SinceWhenError):
    """An AI call failed (network, 5xx, invalid output): try the next provider in the chain.

    `status` is the HTTP status of the reply that caused the error (for an OpenRouter error
    carried inside a 200 reply, the error's own code). None for timeouts and connection
    failures. Never carries body text.
    """

    def __init__(self, message: str = "", *, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


class QuotaExhausted(SinceWhenError):  # noqa: N818 (TRD §3.3 name)
    """The Quota Ledger says there is no capacity: next provider, then the quality ladder."""


class NoIndependentReviewer(QuotaExhausted):
    """Every model left in the chain was skipped for a provider or maker exclusion (FR-AI-02):
    no independent reviewer exists. A `QuotaExhausted`, so existing handlers still work; A8
    logs it as "no independent reviewer"."""


class ValidationError(SinceWhenError):
    """Data failed its schema: the step fails (a resume is possible)."""


class DeadlineReached(SinceWhenError):  # noqa: N818 (TRD §3.3 name)
    """A step's time budget or the edition cutoff was hit: the orchestrator moves to assembly.

    Never an error exit (docs/blocks/orchestrator.md).
    """


class StoreCorrupt(SinceWhenError):  # noqa: N818 (TRD §3.3 name)
    """A store failed validation on read: recovery runs (TRD §10.4)."""


class ConfigError(SinceWhenError):
    """A config file is missing, unreadable or invalid; the run stops (TRD §3.3, §8)."""
