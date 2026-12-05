"""Run-only options of the smoke test that come from workflow inputs (T-M2-20, SEC-04, SEC-05).

The manual workflow passes `only` and `openrouter_model` through `env:`; the shell checks them
and `python -m pipeline smoke` checks them again with the same patterns before any use.
`apply_openrouter_model` swaps the model NAME of the `openrouter/main` slot in memory for this
run only: nothing is written to `config/`, and the build pipeline never reads the option. The
free-model rule is the one of `config/providers.yaml` itself (`pipeline.config`).
"""

import re

from pydantic import ValidationError

from pipeline.config import AiModel, Config, ProvidersConfig

__all__ = [
    "ONLY_PATTERN",
    "OPENROUTER_MODEL_PATTERN",
    "OPENROUTER_SLOT",
    "apply_openrouter_model",
    "check_only",
    "check_openrouter_model",
]

OPENROUTER_SLOT = "openrouter/main"
ONLY_PATTERN = re.compile(r"^[a-z0-9_]+/[a-z0-9_-]+$")
OPENROUTER_MODEL_PATTERN = re.compile(r"^[a-z0-9][a-z0-9._-]*/[a-z0-9][a-z0-9._-]*:free$")


def check_only(value: str) -> str | None:
    """Why `value` is no model slot name (None = fine). A trailing newline never matches."""
    if ONLY_PATTERN.fullmatch(value) is None:
        return "--only must look like 'provider/name' (a-z, 0-9, _ and - only)"
    return None


def check_openrouter_model(value: str) -> str | None:
    """Why `value` is no free OpenRouter model id (None = fine)."""
    if OPENROUTER_MODEL_PATTERN.fullmatch(value) is None:
        return "--openrouter-model must be a free OpenRouter id like 'vendor/model:free'"
    return None


def apply_openrouter_model(config: Config, model_id: str) -> tuple[Config, dict[str, str | None]]:
    """A copy of `config` whose `openrouter/main` slot has the name `model_id`, and the record of
    the change (`slot`, `configured`, `override`). Raises ValueError if the id is refused."""
    problem = check_openrouter_model(model_id)
    if problem is not None:
        raise ValueError(problem)
    slot = config.providers.models.get(OPENROUTER_SLOT)
    if slot is None:
        raise ValueError(f"the model slot {OPENROUTER_SLOT} is not in providers.yaml")
    try:
        replacement = AiModel.model_validate({**slot.model_dump(), "name": model_id})
        providers = ProvidersConfig.model_validate(
            {
                "providers": config.providers.providers,
                "models": {**config.providers.models, OPENROUTER_SLOT: replacement},
                "chains": config.providers.chains,
            }
        )
    except ValidationError as exc:
        raise ValueError(f"--openrouter-model is incompatible with slot {OPENROUTER_SLOT}") from exc
    record: dict[str, str | None] = {
        "slot": OPENROUTER_SLOT,
        "configured": slot.name,
        "override": model_id,
    }
    return config.model_copy(update={"providers": providers}), record
