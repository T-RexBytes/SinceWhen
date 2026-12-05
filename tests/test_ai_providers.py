"""Provider clients, the factory and FakeProvider (T-M2-01; TRD §6.1, §15.4). No network."""

import json
from collections.abc import Callable
from typing import Any

import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from pipeline.ai.base import (
    InvalidOutput,
    ProviderNotConfigured,
    ProviderRequestError,
    ProviderTimeout,
    ProviderUnavailable,
    RateLimited,
    ResponseTooLarge,
    Usage,
    keep_rate_limit_headers,
    parse_model_reply,
)
from pipeline.ai.providers import build_providers
from pipeline.ai.providers._http import retry_after_seconds
from pipeline.ai.providers.fake import (
    FakeProvider,
    fixture_key,
    invalid_json,
    ok,
    rate_limited,
    schema_invalid,
    timeout,
    unavailable,
)
from pipeline.ai.providers.gemini import GeminiClient
from pipeline.ai.providers.groq import GroqClient
from pipeline.ai.providers.openrouter import OpenRouterClient
from pipeline.ai.providers.workers_ai import WorkersAiClient
from pipeline.config import ConfigError, load_config

KEY = "test-key-not-real"


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: str


GOOD = '{"verdict": "keep"}'
Handler = Callable[[httpx.Request], httpx.Response]


def http(handler: Handler) -> tuple[httpx.Client, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return httpx.Client(transport=httpx.MockTransport(wrapped)), seen


def groq_reply(content: Any = GOOD) -> dict[str, Any]:
    return {
        "choices": [{"message": {"content": content}}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 5},
    }


def gemini_reply(text: str = GOOD) -> dict[str, Any]:
    return {
        "candidates": [
            {"content": {"parts": [{"text": "hidden", "thought": True}, {"text": text}]}}
        ],
        "usageMetadata": {
            "promptTokenCount": 9,
            "candidatesTokenCount": 4,
            "thoughtsTokenCount": 3,
        },
    }


def workers_reply(response: Any = GOOD) -> dict[str, Any]:
    return {
        "success": True,
        "errors": [],
        "result": {"response": response, "usage": {"prompt_tokens": 7, "completion_tokens": 2}},
    }


def make_groq(handler: Handler, **kw: Any) -> tuple[GroqClient, list[httpx.Request]]:
    client, seen = http(handler)
    return GroqClient(
        base_url="https://api.groq.com/openai/v1", api_key=KEY, client=client, **kw
    ), seen


def make_gemini(handler: Handler, **kw: Any) -> tuple[GeminiClient, list[httpx.Request]]:
    client, seen = http(handler)
    return GeminiClient(api_key=KEY, client=client, **kw), seen


def make_workers(handler: Handler, **kw: Any) -> tuple[WorkersAiClient, list[httpx.Request]]:
    client, seen = http(handler)
    return WorkersAiClient(
        api_token=KEY,
        base_url="https://api.cloudflare.com/client/v4/accounts/acct123/ai",
        client=client,
        **kw,
    ), seen


Maker = Callable[..., tuple[Any, list[httpx.Request]]]
MAKERS: dict[str, tuple[Maker, Callable[..., dict[str, Any]]]] = {
    "groq": (make_groq, groq_reply),
    "gemini": (make_gemini, gemini_reply),
    "workers_ai": (make_workers, workers_reply),
}
EACH = pytest.mark.parametrize("which", sorted(MAKERS))


def call(provider: Any, model: str = "some-model") -> Any:
    return provider.complete(model, "SYSTEM-TEXT", "USER-TEXT", Verdict, 0.2, 300)


def json_response(
    payload: Any, status: int = 200, headers: dict[str, str] | None = None
) -> Handler:
    return lambda _r: httpx.Response(status, json=payload, headers=headers)


# ---- shared behaviour, every client ----------------------------------------------------------


@EACH
def test_success_parses_and_validates(which: str) -> None:
    make, reply = MAKERS[which]
    provider, _ = make(json_response(reply()))
    result = call(provider)
    assert result.output == Verdict(verdict="keep")
    assert result.raw_text == GOOD
    assert (result.provider, result.model) == (which, "some-model")
    assert result.usage.input_tokens > 0
    assert result.usage.output_tokens > 0
    assert result.usage.latency_ms >= 0


@EACH
def test_fenced_json_is_accepted(which: str) -> None:
    make, reply = MAKERS[which]
    provider, _ = make(json_response(reply("```json\n" + GOOD + "\n```")))
    assert call(provider).output.verdict == "keep"


@EACH
@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"retry-after": "7"}, 7.0),
        ({"Retry-After": "2.5"}, 2.5),
        ({}, None),
        ({"retry-after": "soon"}, None),
    ],
)
def test_429_maps_to_rate_limited(
    which: str, headers: dict[str, str], expected: float | None
) -> None:
    make, _ = MAKERS[which]
    provider, _ = make(json_response({"error": "slow down"}, 429, headers))
    with pytest.raises(RateLimited) as caught:
        call(provider)
    assert caught.value.retry_after == expected
    assert dict(caught.value.headers) == {k.lower(): v for k, v in headers.items()}


def test_rate_limited_keeps_only_quota_headers() -> None:
    provider, _ = make_groq(
        json_response(
            {},
            429,
            {"retry-after": "5", "x-ratelimit-reset-tokens": "1s", "set-cookie": "a=b"},
        )
    )
    with pytest.raises(RateLimited) as caught:
        call(provider)
    assert dict(caught.value.headers) == {"retry-after": "5", "x-ratelimit-reset-tokens": "1s"}
    assert dict(RateLimited("x").headers) == {}


@EACH
@pytest.mark.parametrize("status", [500, 503])
def test_5xx_maps_to_unavailable(which: str, status: int) -> None:
    make, _ = MAKERS[which]
    provider, _ = make(json_response({}, status))
    with pytest.raises(ProviderUnavailable):
        call(provider)


@EACH
@pytest.mark.parametrize("status", [400, 401, 403, 404])
def test_other_4xx_is_a_request_error(which: str, status: int) -> None:
    make, _ = MAKERS[which]
    provider, _ = make(json_response({"error": "no"}, status))
    with pytest.raises(ProviderRequestError):
        call(provider)


@EACH
def test_timeout_maps_to_provider_timeout(which: str) -> None:
    make, _ = MAKERS[which]

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    provider, _ = make(boom)
    with pytest.raises(ProviderTimeout):
        call(provider)


@EACH
def test_connection_failure_maps_to_unavailable(which: str) -> None:
    make, _ = MAKERS[which]

    def boom(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    provider, _ = make(boom)
    with pytest.raises(ProviderUnavailable):
        call(provider)


@EACH
@pytest.mark.parametrize("body", [b"<html>nope</html>", b"[]", b'{"unexpected": 1}', b"null"])
def test_envelope_garbage_is_invalid_output(which: str, body: bytes) -> None:
    make, _ = MAKERS[which]
    provider, _ = make(lambda _r: httpx.Response(200, content=body))
    # Gemini without candidates is "blocked or empty", which is not repairable.
    expected = (
        ProviderRequestError
        if which == "gemini" and body != b"<html>nope</html>"
        else InvalidOutput
    )
    with pytest.raises(expected):
        call(provider)


@EACH
def test_invalid_json_keeps_raw_text_and_usage(which: str) -> None:
    make, reply = MAKERS[which]
    provider, _ = make(json_response(reply("not json at all")))
    with pytest.raises(InvalidOutput) as caught:
        call(provider)
    assert caught.value.raw_text == "not json at all"
    assert caught.value.usage.input_tokens > 0
    assert "not valid JSON" in caught.value.message


@EACH
def test_schema_invalid_json(which: str) -> None:
    make, reply = MAKERS[which]
    provider, _ = make(json_response(reply('{"verdict": "keep", "extra": "SECRET-VALUE"}')))
    with pytest.raises(InvalidOutput) as caught:
        call(provider)
    assert "extra" in caught.value.message
    assert "SECRET-VALUE" not in caught.value.message  # field paths only, never reply values


@EACH
def test_oversize_body_is_rejected(which: str) -> None:
    make, reply = MAKERS[which]
    provider, _ = make(json_response(reply("x" * 5000)), max_response_bytes=1000)
    with pytest.raises(ResponseTooLarge, match="larger than 1000") as caught:
        call(provider)
    assert isinstance(caught.value, ProviderUnavailable)
    assert not isinstance(caught.value, InvalidOutput)  # the repair step must not retry it


@EACH
def test_oversize_content_length_is_rejected_early(which: str) -> None:
    make, reply = MAKERS[which]
    provider, _ = make(
        json_response(reply(), headers={"content-length": "999999"}), max_response_bytes=1000
    )
    with pytest.raises(ResponseTooLarge):
        call(provider)


@EACH
def test_per_call_timeout_is_passed(which: str) -> None:
    make, reply = MAKERS[which]
    provider, seen = make(json_response(reply()), timeout_s=12.5)
    call(provider)
    assert seen[0].extensions["timeout"]["read"] == 12.5


@EACH
def test_errors_and_repr_never_show_the_key_or_prompt(which: str) -> None:
    make, reply = MAKERS[which]
    seen_text: list[str] = [repr(make(json_response(reply()))[0])]
    for handler in (json_response({}, 401), json_response({}, 429), json_response({}, 503)):
        provider, _ = make(handler)
        with pytest.raises(Exception) as caught:  # noqa: PT011
            call(provider)
        seen_text += [str(caught.value), repr(caught.value)]
    for text in seen_text:
        assert KEY not in text
        assert "Bearer" not in text
        assert "SYSTEM-TEXT" not in text
        assert "USER-TEXT" not in text


# ---- Groq ------------------------------------------------------------------------------------


def test_groq_request_shape_and_headers_captured() -> None:
    provider, seen = make_groq(
        json_response(
            groq_reply(),
            headers={
                "x-ratelimit-remaining-requests": "99",
                "X-RateLimit-Limit-Tokens": "8000",
                "set-cookie": "a=b",
                "authorization": "leak",
            },
        )
    )
    result = call(provider, "openai/gpt-oss-20b")
    request = seen[0]
    assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
    assert request.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(request.content)
    assert body["model"] == "openai/gpt-oss-20b"
    assert body["response_format"] == {"type": "json_object"}
    assert body["messages"] == [
        {"role": "system", "content": "SYSTEM-TEXT"},
        {"role": "user", "content": "USER-TEXT"},
    ]
    assert body["temperature"] == 0.2
    assert body["max_completion_tokens"] == 300
    assert dict(result.usage.rate_limit_headers) == {
        "x-ratelimit-remaining-requests": "99",
        "x-ratelimit-limit-tokens": "8000",
    }
    assert (result.usage.input_tokens, result.usage.output_tokens) == (11, 5)


@pytest.mark.parametrize("content", [None, "  ", ["part"]])
def test_openai_compat_reply_without_text(content: Any) -> None:
    provider, _ = make_groq(json_response(groq_reply(content)))
    with pytest.raises(InvalidOutput, match="no text"):
        call(provider)


# ---- Gemini ----------------------------------------------------------------------------------


def test_gemini_key_in_header_not_url_and_body_shape() -> None:
    provider, seen = make_gemini(json_response(gemini_reply()))
    result = call(provider, "gemini-3.5-flash-lite")
    request = seen[0]
    assert request.url.path == "/v1beta/models/gemini-3.5-flash-lite:generateContent"
    assert KEY not in str(request.url)
    assert not request.url.query
    assert request.headers["x-goog-api-key"] == KEY
    body = json.loads(request.content)
    assert body["systemInstruction"] == {"parts": [{"text": "SYSTEM-TEXT"}]}
    assert body["contents"] == [{"role": "user", "parts": [{"text": "USER-TEXT"}]}]
    assert body["generationConfig"] == {
        "temperature": 0.2,
        "maxOutputTokens": 300,
        "responseMimeType": "application/json",
    }
    # Thought parts are dropped; thinking tokens count as output.
    assert result.raw_text == GOOD
    assert (result.usage.input_tokens, result.usage.output_tokens) == (9, 7)


def test_gemma_folds_system_into_user_and_skips_json_mode() -> None:
    provider, seen = make_gemini(json_response(gemini_reply()))
    assert call(provider, "gemma-4-31b-it").output.verdict == "keep"
    body = json.loads(seen[0].content)
    assert "systemInstruction" not in body
    assert body["contents"][0]["parts"][0]["text"] == "SYSTEM-TEXT\n\nUSER-TEXT"
    assert "responseMimeType" not in body["generationConfig"]


@pytest.mark.parametrize(
    "payload",
    [
        {"candidates": []},
        {"promptFeedback": {"blockReason": "SAFETY"}},
        {"candidates": [{"finishReason": "SAFETY"}]},
    ],
)
def test_gemini_blocked_reply_is_not_repairable(payload: dict[str, Any]) -> None:
    provider, _ = make_gemini(json_response(payload))
    with pytest.raises(ProviderRequestError, match="blocked") as caught:
        call(provider)
    assert not isinstance(caught.value, InvalidOutput)


def test_gemini_empty_text_is_invalid_output() -> None:
    provider, _ = make_gemini(
        json_response({"candidates": [{"content": {"parts": [{"text": " "}]}}]})
    )
    with pytest.raises(InvalidOutput, match="no text"):
        call(provider)


# ---- Workers AI ------------------------------------------------------------------------------


def test_workers_ai_request_shape() -> None:
    provider, seen = make_workers(json_response(workers_reply()))
    result = call(provider, "@cf/meta/llama-3.3-70b-instruct-fp8-fast")
    request = seen[0]
    assert request.url.path == (
        "/client/v4/accounts/acct123/ai/run/@cf/meta/llama-3.3-70b-instruct-fp8-fast"
    )
    assert request.headers["authorization"] == f"Bearer {KEY}"
    body = json.loads(request.content)
    assert body["messages"][0] == {"role": "system", "content": "SYSTEM-TEXT"}
    assert body["max_tokens"] == 300
    # JSON mode with the reply schema itself (Cloudflare `json_schema` response format).
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": Verdict.model_json_schema(),
    }
    assert (result.usage.input_tokens, result.usage.output_tokens) == (7, 2)


def test_workers_ai_accepts_an_already_parsed_object() -> None:
    provider, _ = make_workers(json_response(workers_reply({"verdict": "keep"})))
    result = call(provider)
    assert result.output.verdict == "keep"
    assert json.loads(result.raw_text) == {"verdict": "keep"}


@pytest.mark.parametrize(
    "payload",
    [
        {"success": False, "errors": [{"code": 1, "message": "bad"}], "result": None},
        {"success": True, "result": {"response": None}},
        {"success": True, "result": {"response": "  "}},
    ],
)
def test_workers_ai_bad_envelope(payload: dict[str, Any]) -> None:
    provider, _ = make_workers(json_response(payload))
    with pytest.raises(InvalidOutput):
        call(provider)


# ---- shared helpers --------------------------------------------------------------------------


def test_parse_model_reply_fences_and_root_errors() -> None:
    assert parse_model_reply('```\n{"verdict": "a"}\n```', Verdict).verdict == "a"
    assert parse_model_reply('```JSON {"verdict": "a"}```', Verdict).verdict == "a"
    with pytest.raises(InvalidOutput, match=r"\(root\)"):
        parse_model_reply("[1]", Verdict, Usage(1, 2, 3))


def test_header_filter_and_retry_after() -> None:
    kept = keep_rate_limit_headers({"Retry-After": "3", "X-RateLimit-A": "1", "Authorization": "x"})
    assert dict(kept) == {"retry-after": "3", "x-ratelimit-a": "1"}
    assert retry_after_seconds("-4") is None
    for bad in ("inf", "-inf", "nan", "-5", "", "soon", None):
        assert retry_after_seconds(bad) is None
    assert retry_after_seconds("99999999999") == 3600.0
    assert retry_after_seconds("3600") == 3600.0
    assert retry_after_seconds(" 4 ") == 4.0


# ---- config and factory ----------------------------------------------------------------------


def test_factory_passes_configured_native_base_urls() -> None:
    config = load_config().providers
    assert config.providers["gemini"].base_url == "https://generativelanguage.googleapis.com/v1beta"
    assert config.providers["workers_ai"].base_url == (
        "https://api.cloudflare.com/client/v4/accounts/{CF_ACCOUNT_ID}/ai"
    )
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=gemini_reply())

    env = {"GEMINI_API_KEY": KEY}
    built = build_providers(config, env, httpx.Client(transport=httpx.MockTransport(handler)))
    built.get("gemini").complete("gemini-x", "s", "u", Verdict, 0.0, 10)
    assert seen[0].url.host == "generativelanguage.googleapis.com"
    seen.clear()
    full = {"GEMINI_API_KEY": KEY, "CF_AI_TOKEN": KEY, "CF_ACCOUNT_ID": "acct9"}
    workers = build_providers(config, full, httpx.Client(transport=httpx.MockTransport(handler)))
    with pytest.raises(InvalidOutput):  # the Gemini-shaped reply is not a Workers AI envelope
        workers.get("workers_ai").complete("@cf/m", "s", "u", Verdict, 0.0, 10)
    assert seen[0].url.path == "/client/v4/accounts/acct9/ai/run/@cf/m"


def test_providers_config_has_timeout_default_and_body_cap() -> None:
    for provider in load_config().providers.providers.values():
        assert provider.timeout_s == 60.0  # TRD §6.4
        assert provider.max_response_bytes == 1_000_000


def test_factory_builds_available_and_names_missing_variables() -> None:
    config = load_config().providers
    client, _ = http(json_response({}))
    built = build_providers(
        config, {"GEMINI_API_KEY": KEY, "CF_AI_TOKEN": KEY, "GROQ_API_KEY": ""}, client
    )
    assert set(built.providers) == {"gemini"}
    assert "GROQ_API_KEY" in built.unavailable["groq"]
    assert "CF_ACCOUNT_ID" in built.unavailable["workers_ai"]
    assert KEY not in "".join(built.unavailable.values())
    assert "OPENROUTER_API_KEY" in built.unavailable["openrouter"]
    assert built.get("gemini").name == "gemini"
    with pytest.raises(ProviderNotConfigured, match="GROQ_API_KEY"):
        built.get("groq")
    with pytest.raises(ProviderNotConfigured, match="unknown"):
        built.get("nope")


def test_factory_builds_every_client_with_all_secrets() -> None:
    config = load_config().providers
    env = {
        "GEMINI_API_KEY": KEY,
        "GROQ_API_KEY": KEY,
        "OPENROUTER_API_KEY": KEY,
        "CF_AI_TOKEN": KEY,
        "CF_ACCOUNT_ID": "a",
    }
    built = build_providers(config, env, http(json_response({}))[0])
    assert set(built.providers) == {"gemini", "groq", "openrouter", "workers_ai"}
    assert isinstance(built.providers["openrouter"], OpenRouterClient)
    assert isinstance(built.providers["groq"], GroqClient)


def test_config_error_still_importable() -> None:
    assert issubclass(ConfigError, Exception)


# ---- FakeProvider ----------------------------------------------------------------------------


def test_fake_fixture_lookup_by_job_and_hash() -> None:
    fake = FakeProvider("fake-a", "acme", job="gate_unsure")
    result = fake.complete("m1", "You are a gate.", "Item: hello", Verdict, 0.0, 50)
    assert result.output.verdict == "keep"
    assert result.provider == "fake-a"
    assert (fake.name, fake.maker) == ("fake-a", "acme")
    assert fixture_key("a", "b") != fixture_key("a", "c")
    assert len(fake.calls) == 1
    assert fake.calls[0].model == "m1"
    assert fake.calls[0].system == "You are a gate."
    assert fake.calls[0].user == "Item: hello"


def test_fake_missing_fixture_or_job_is_loud() -> None:
    with pytest.raises(ProviderRequestError, match="no fixture"):
        FakeProvider(job="gate_unsure").complete("m", "s", "other", Verdict, 0, 1)
    with pytest.raises(ProviderRequestError, match="no job"):
        FakeProvider().complete("m", "s", "u", Verdict, 0, 1)


def test_fake_scripted_outcomes_in_order_then_fixtures() -> None:
    fake = FakeProvider(job="gate_unsure")
    fake.script(
        ok(GOOD),
        rate_limited(4),
        rate_limited(),
        unavailable(),
        timeout(),
        invalid_json(),
        schema_invalid(),
    )

    def run() -> Any:
        return fake.complete("m", "You are a gate.", "Item: hello", Verdict, 0, 1)

    assert run().output.verdict == "keep"
    with pytest.raises(RateLimited) as first:
        run()
    assert first.value.retry_after == 4
    with pytest.raises(RateLimited) as second:
        run()
    assert second.value.retry_after is None
    for error in (ProviderUnavailable, ProviderTimeout):
        with pytest.raises(error):
            run()
    with pytest.raises(InvalidOutput, match="not valid JSON"):
        run()
    with pytest.raises(InvalidOutput, match="schema"):
        run()
    assert run().output.verdict == "keep"  # queue empty: fixture answers
    assert len(fake.calls) == 8
