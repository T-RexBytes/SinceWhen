"""Output handling (TRD §6.3): validate, one repair attempt, decode compact keys.

`run_prompt` makes the call for one prompt on ONE provider and model:

1. call `provider.complete` with the wire schema;
2. on `InvalidOutput`, or if the reply does not decode / does not validate as the full form,
   make exactly one repair call to the same provider and model (the same prompt plus a fixed
   instruction with the field-path error and the previous reply);
3. still invalid: raise `InvalidOutput` (summed usage) so the router moves on.

Any other `ProviderError` (rate limit, 5xx, timeout, request error) propagates untouched, with no
repair. Both calls' usage is returned (`PromptRun.usages`), because repair calls count against
quota (TRD §6.5).

`make_decoder` turns the short-key wire form (PROMPTS.md §0.4) into the full form.
"""

import copy
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Final

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from pipeline.ai.base import InvalidOutput, Provider, Usage, strip_fence
from pipeline.ai.prompt_loader import Prompt
from pipeline.errors import ProviderError

__all__ = [
    "REPAIR_INSTRUCTION",
    "DecodeError",
    "K",
    "KeyMap",
    "PromptRun",
    "make_decoder",
    "run_prompt",
    "sum_usage",
    "usages_of",
]

# Fixed text appended to the user prompt for the repair call.
REPAIR_INSTRUCTION: Final = (
    "Your previous reply was rejected.\n"
    "Problem: {error}\n"
    "Previous reply:\n{reply}\n"
    "Reply again with a single JSON object that fixes the problem and matches the schema. "
    "No markdown, no commentary, no text outside the JSON."
)
_MAX_REPLY_ECHO: Final = 4000
_BREAK: Final = chr(10) * 2


class DecodeError(ValueError):
    """The wire reply does not fit its key map. The message names key paths, never values."""


@dataclass(frozen=True)
class K:
    """One short key: `name` is the full key (dots nest: `brief.what`), `sub` the key map of an
    object (or of each object in a list) under it, `fill` the value used when the key is omitted
    (copied; default null)."""

    name: str
    sub: "KeyMap | None" = None
    fill: object = None


KeyMap = Mapping[str, "str | K"]


def _decode_value(value: object, sub: KeyMap, path: str) -> object:
    if isinstance(value, list):
        return [_decode_object(item, sub, f"{path}[{i}]") for i, item in enumerate(value)]
    return _decode_object(value, sub, path)


def _decode_object(value: object, keys: KeyMap, path: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DecodeError(f"{path or '(root)'}: expected an object")
    out: dict[str, Any] = {}
    for short in value:
        if short not in keys:
            raise DecodeError(f"{path + '.' if path else ''}{short}: unknown key")
    for short, spec in keys.items():
        k = K(spec) if isinstance(spec, str) else spec
        where = f"{path + '.' if path else ''}{short}"
        if short in value:
            raw = value[short]
            nested = k.sub is not None and raw is not None
            item = _decode_value(raw, k.sub, where) if nested and k.sub else raw
        else:
            item = copy.deepcopy(k.fill)
        target = out
        *parents, leaf = k.name.split(".")
        for part in parents:
            target = target.setdefault(part, {})
        target[leaf] = item
    return out


def make_decoder(keys: KeyMap) -> Callable[[object], dict[str, Any]]:
    """A decoder for one job's wire form. Unknown short keys raise `DecodeError`; omitted keys
    are filled with their `fill` (null by default)."""

    def decode(data: object) -> dict[str, Any]:
        return _decode_object(data, keys, "")

    return decode


def sum_usage(usages: tuple[Usage, ...]) -> Usage:
    """Tokens and latency added up; rate-limit headers from the last call."""
    neurons = [u.neurons for u in usages if u.neurons is not None]
    return Usage(
        sum(u.input_tokens for u in usages),
        sum(u.output_tokens for u in usages),
        sum(u.latency_ms for u in usages),
        usages[-1].rate_limit_headers if usages else {},
        neurons=sum(neurons) if neurons else None,
        rate_limited=any(u.rate_limited for u in usages),
    )


@dataclass(frozen=True)
class PromptRun[T: BaseModel]:
    """A validated full-form output plus what it took. `usages` has one entry per provider call
    (two when a repair was needed): add them all to the ledger."""

    output: T
    raw_text: str
    provider: str
    model: str
    usages: tuple[Usage, ...] = field(default_factory=tuple)

    @property
    def repaired(self) -> bool:
        return len(self.usages) > 1

    @property
    def usage(self) -> Usage:
        return sum_usage(self.usages)


def _paths(exc: PydanticValidationError) -> str:
    # Paths and error types only: a custom validator's message could echo reply values.
    return "; ".join(
        f"{'.'.join(str(p) for p in e['loc']) or '(root)'}: {e['type']}" for e in exc.errors()
    )


def usages_of(exc: BaseException) -> tuple[Usage, ...]:
    """Usage of provider calls already made when `run_prompt` raised a non-invalid
    `ProviderError` (for example the first call, when the repair call was rate limited).
    The failed call itself is not included. Empty for any other exception. The router
    (T-M2-03) adds these to the ledger."""
    found = getattr(exc, "usages", ())
    return found if isinstance(found, tuple) else ()


def run_prompt[W: BaseModel, F: BaseModel](
    provider: Provider,
    model: str,
    prompt: Prompt,
    values: Mapping[str, str],
    *,
    wire_schema: type[W],
    full_schema: type[F],
    decode: Callable[[object], object] | None = None,
    repair: bool = True,
) -> PromptRun[F]:
    """Run `prompt` on `provider`/`model` with at most one repair call (module docstring)."""
    rendered = prompt.render(values)
    usages: list[Usage] = []

    def attempt(user: str) -> tuple[F | None, str, str]:
        """(output, raw, "") on success, (None, raw, problem) on invalid output. Other
        `ProviderError`s propagate."""
        try:
            result = provider.complete(
                model,
                rendered.system,
                user,
                wire_schema,
                prompt.temperature,
                prompt.max_output_tokens,
            )
        except InvalidOutput as exc:
            usages.append(exc.usage)
            return None, exc.raw_text, exc.message
        except ProviderError as exc:
            # No repair; hand the router what was already spent (see `usages_of`).
            exc.usages = tuple(usages)  # type: ignore[attr-defined]
            raise
        usages.append(result.usage)
        try:
            data: object = json.loads(strip_fence(result.raw_text))
        except ValueError:
            return None, result.raw_text, "reply is not valid JSON"
        try:
            full = decode(data) if decode is not None else data
            return full_schema.model_validate(full), result.raw_text, ""
        except DecodeError as exc:
            problem = f"reply does not fit the compact format: {exc}"
        except PydanticValidationError as exc:
            problem = f"decoded reply does not match the schema: {_paths(exc)}"
        return None, result.raw_text, problem

    output, raw, problem = attempt(rendered.user)
    if output is None and repair:
        echo = raw[:_MAX_REPLY_ECHO]
        repair_user = (
            f"{rendered.user}{_BREAK}{REPAIR_INSTRUCTION.format(error=problem, reply=echo)}"
        )
        output, raw, problem = attempt(repair_user)
    if output is None:
        prefix = "invalid after one repair attempt" if repair else "invalid trial output"
        raise InvalidOutput(f"{prefix}: {problem}", raw, sum_usage(tuple(usages)))
    return PromptRun(output, raw, provider.name, model, tuple(usages))
