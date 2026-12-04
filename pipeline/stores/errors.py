"""Exceptions raised by the store access layer (TRD §3.3).

`ValidationError` and `StoreCorrupt` are the TRD §3.3 names. They live here until the shared
error types (T-M1-02) exist; then this module re-exports those so callers keep importing from
`pipeline.stores`.
"""


class ValidationError(Exception):
    """Data failed its schema or size bounds, so a store write was rejected (TRD §10.2).

    The current copy is untouched. Handling: fail the step (resume possible).
    """


class StoreCorrupt(Exception):  # noqa: N818 (the name TRD §3.3 gives)
    """A store file failed validation on read (TRD §10.4).

    `read()` runs recovery first; it raises this only when no step (current, `.lkg`,
    snapshot, rebuild) gave a valid copy. The message names every step and why it failed.
    """
