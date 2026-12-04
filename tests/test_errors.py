"""The typed exceptions of TRD §3.3 (T-M1-02)."""

import json

import pydantic
import pytest

from pipeline import config, errors
from pipeline.errors import (
    ConfigError,
    DeadlineReached,
    ProviderError,
    QuotaExhausted,
    SinceWhenError,
    SourceFetchError,
    StoreCorrupt,
    ValidationError,
)
from pipeline.schemas import RunError

# TRD §3.3, in table order.
TRD_ERRORS: list[type[SinceWhenError]] = [
    SourceFetchError,
    ProviderError,
    QuotaExhausted,
    ValidationError,
    DeadlineReached,
    StoreCorrupt,
    ConfigError,
]


def test_module_exports_exactly_the_trd_errors_and_their_base() -> None:
    extra = {"SinceWhenError", "NoIndependentReviewer"}
    assert set(errors.__all__) == {cls.__name__ for cls in TRD_ERRORS} | extra


def test_no_independent_reviewer_is_a_quota_exhausted() -> None:
    # A subclass, so a handler for QuotaExhausted still catches it (FR-AI-02).
    assert issubclass(errors.NoIndependentReviewer, QuotaExhausted)
    with pytest.raises(QuotaExhausted):
        raise errors.NoIndependentReviewer("no independent reviewer")


@pytest.mark.parametrize("cls", TRD_ERRORS)
def test_every_error_is_a_since_when_error(cls: type[SinceWhenError]) -> None:
    exc = cls("what happened")
    assert isinstance(exc, SinceWhenError)
    assert isinstance(exc, Exception)
    assert str(exc) == "what happened"
    with pytest.raises(SinceWhenError, match="what happened"):
        raise exc


def test_errors_are_distinct() -> None:
    # Each has its own handling (TRD §3.3), so none may be caught as another.
    for cls in TRD_ERRORS:
        for other in TRD_ERRORS:
            assert issubclass(cls, other) == (cls is other)


def test_validation_error_is_not_pydantics() -> None:
    assert not issubclass(ValidationError, pydantic.ValidationError)


def test_config_error_is_still_importable_from_config() -> None:
    assert config.ConfigError is ConfigError


@pytest.mark.parametrize("cls", TRD_ERRORS)
def test_run_log_records_the_class_name_as_type(cls: type[SinceWhenError]) -> None:
    # logs/<key>.json `errors[].type` is the exception name (TRD §4.7).
    record = RunError.model_validate_json(
        json.dumps(
            {"at": "2026-12-04T02:00:00+00:00", "block": None, "type": cls.__name__, "msg": "x"}
        )
    )
    assert record.type == cls.__name__
