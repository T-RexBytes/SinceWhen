"""OpenRouter client (T-M2-14; TRD §6.1). No network: httpx.MockTransport."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from pipeline.ai.base import (
    InvalidOutput,
    ProviderRequestError,
    ProviderUnavailable,
    RateLimited,
)
from pipeline.ai.providers.openrouter import OpenRouterClient
from pipeline.config import load_config

KEY = "sk-or-test-key-not-real"
MODEL = "vendor/some-model:free"
Handler = Callable[[httpx.Request], httpx.Response]


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: str


def reply(content: str = '{"verdict": "keep"}') -> dict[str, Any]:
    return {
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 7, "completion_tokens": 3},
    }


def make(handler: Handler) -> tuple[OpenRouterClient, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(wrapped))
    return OpenRouterClient(
        base_url="https://openrouter.ai/api/v1", api_key=KEY, client=client
    ), seen


def respond(payload: Any, status: int = 200, headers: dict[str, str] | None = None) -> Handler:
    return lambda _r: httpx.Response(status, json=payload, headers=headers)


def call(provider: OpenRouterClient, model: str = MODEL) -> Any:
    return provider.complete(model, "SYS", "USR", Verdict, 0.2, 300)


def test_success_request_shape_usage_and_headers() -> None:
    provider, seen = make(
        respond(reply(), headers={"x-ratelimit-remaining": "19", "set-cookie": "no"})
    )
    result = call(provider)
    assert result.output == Verdict(verdict="keep")
    assert (result.provider, result.model) == ("openrouter", MODEL)
    assert (result.usage.input_tokens, result.usage.output_tokens) == (7, 3)
    assert result.usage.rate_limit_headers == {"x-ratelimit-remaining": "19"}
    (request,) = seen
    assert str(request.url) == "https://openrouter.ai/api/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    assert KEY not in str(request.url)
    body = json.loads(request.content)
    assert body["model"] == MODEL
    assert body["response_format"] == {"type": "json_object"}
    assert body["max_tokens"] == 300


def test_repr_and_errors_never_show_the_key() -> None:
    provider, _ = make(respond({"error": {"code": 401, "message": f"bad {KEY}"}}))
    assert KEY not in repr(provider)
    with pytest.raises(ProviderRequestError) as info:
        call(provider)
    assert KEY not in str(info.value)


@pytest.mark.parametrize("model", ["vendor/paid-model", "vendor/m:free-not", "", ":FREE"])
def test_non_free_model_is_refused_before_any_request(model: str) -> None:
    provider, seen = make(respond(reply()))
    with pytest.raises(ProviderRequestError, match="free"):
        call(provider, model)
    assert seen == []


def test_429_is_rate_limited_with_retry_after_and_quota_headers() -> None:
    provider, _ = make(
        respond(
            {"error": {"code": 429}},
            429,
            {"retry-after": "12", "x-ratelimit-reset": "99", "authorization": "x"},
        )
    )
    with pytest.raises(RateLimited) as info:
        call(provider)
    assert info.value.retry_after == 12.0
    assert info.value.headers == {"retry-after": "12", "x-ratelimit-reset": "99"}


def test_402_no_credit_is_a_non_retryable_request_error() -> None:
    provider, _ = make(respond({"error": {"code": 402, "message": "credits"}}, 402))
    with pytest.raises(ProviderRequestError, match="402"):
        call(provider)


def test_5xx_is_unavailable() -> None:
    provider, _ = make(respond({}, 503))
    with pytest.raises(ProviderUnavailable):
        call(provider)


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        ({"code": 429, "message": "slow down"}, RateLimited),
        ({"code": "429"}, RateLimited),
        ({"code": 502}, ProviderUnavailable),
        ({"code": 408}, ProviderUnavailable),
        ({"code": 402}, ProviderRequestError),
        ({"code": 400}, ProviderRequestError),
        ({"message": "no code"}, InvalidOutput),
        ({"code": True}, InvalidOutput),
        ("just text", InvalidOutput),
    ],
)
def test_200_with_error_body(error: Any, expected: type[Exception]) -> None:
    provider, _ = make(respond({"error": error}))
    with pytest.raises(expected):
        call(provider)


def test_200_with_error_inside_the_choice() -> None:
    payload = {"choices": [{"error": {"code": 502}, "finish_reason": "error"}]}
    provider, _ = make(respond(payload))
    with pytest.raises(ProviderUnavailable):
        call(provider)


def test_invalid_json_and_schema_invalid_keep_raw_text() -> None:
    provider, _ = make(respond(reply("not json")))
    with pytest.raises(InvalidOutput) as info:
        call(provider)
    assert info.value.raw_text == "not json"
    provider, _ = make(respond(reply('{"wrong": 1}')))
    with pytest.raises(InvalidOutput):
        call(provider)


def test_malformed_envelope_is_invalid_output() -> None:
    provider, _ = make(respond({"choices": []}))
    with pytest.raises(InvalidOutput):
        call(provider)
    provider, _ = make(respond([1, 2]))
    with pytest.raises(InvalidOutput):
        call(provider)


def test_config_numbers_the_router_will_read() -> None:
    config = load_config().providers
    model = config.models["openrouter/main"]
    assert (model.name or "").endswith(":free")
    assert (model.limits.rpm, model.limits.rpd) == (20, 50)
    assert config.providers["openrouter"].secrets == ["OPENROUTER_API_KEY"]
