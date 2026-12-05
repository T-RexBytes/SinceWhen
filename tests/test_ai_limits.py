"""Live smoke fixes (run 47530733617): per-model request options, OutputTruncated, the total
wall-time cap per call, HTTP status on provider errors, and the `request` config block.

No network: httpx.MockTransport, a fake clock and a slow byte stream (TRD §6.1, §6.4, §15.4).
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml
from pydantic import BaseModel, ConfigDict, ValidationError

from pipeline.ai.base import (
    InvalidOutput,
    OutputTruncated,
    ProviderRequestError,
    ProviderTimeout,
    ProviderUnavailable,
    RateLimited,
    ResponseTooLarge,
)
from pipeline.ai.output import run_prompt
from pipeline.ai.prompt_loader import Prompt
from pipeline.ai.providers import build_providers
from pipeline.ai.providers._http import post_json
from pipeline.ai.providers.gemini import GeminiClient
from pipeline.ai.providers.groq import GroqClient
from pipeline.ai.providers.openrouter import OpenRouterClient
from pipeline.ai.providers.workers_ai import WorkersAiClient
from pipeline.config import (
    CONFIG_DIR,
    ModelRequest,
    OpenRouterReasoning,
    ProvidersConfig,
    load_config,
    load_file,
)
from pipeline.errors import ConfigError, ProviderError

KEY = "test-key-not-real"
GROQ_GPT_OSS = "openai/gpt-oss-20b"
OR_MODEL = "vendor/some-model:free"
GOOD = '{"verdict": "keep"}'


class Verdict(BaseModel):
    model_config = ConfigDict(extra="forbid")
    verdict: str


Handler = Callable[[httpx.Request], httpx.Response]


def capture(handler: Handler) -> tuple[httpx.Client, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return httpx.Client(transport=httpx.MockTransport(wrapped)), seen


def json_reply(payload: Any, status: int = 200) -> Handler:
    return lambda _r: httpx.Response(status, json=payload)


def groq_choice(content: Any, finish_reason: str | None) -> dict[str, Any]:
    return {
        "choices": [{"message": {"content": content}, "finish_reason": finish_reason}],
        "usage": {"prompt_tokens": 11, "completion_tokens": 300},
    }


def gemini_candidate(candidate: dict[str, Any]) -> dict[str, Any]:
    return {
        "candidates": [candidate],
        "usageMetadata": {"promptTokenCount": 9, "candidatesTokenCount": 0},
    }


# ---- per-model request options (reasoning limits) ------------------------------------------


def test_groq_sends_reasoning_effort_for_its_model_only() -> None:
    client, seen = capture(json_reply(groq_choice(GOOD, "stop")))
    provider = GroqClient(
        base_url="https://api.groq.com/openai/v1",
        api_key=KEY,
        client=client,
        request_fields={GROQ_GPT_OSS: {"reasoning_effort": "low"}},
    )
    provider.complete(GROQ_GPT_OSS, "S", "U", Verdict, 0.2, 400)
    provider.complete("qwen/other", "S", "U", Verdict, 0.2, 400)
    sent, other = (json.loads(r.content) for r in seen)
    assert sent["reasoning_effort"] == "low"
    assert "reasoning_effort" not in other


def test_no_request_options_means_no_extra_fields() -> None:
    client, seen = capture(json_reply(groq_choice(GOOD, "stop")))
    GroqClient(base_url="https://api.groq.com/openai/v1", api_key=KEY, client=client).complete(
        GROQ_GPT_OSS, "S", "U", Verdict, 0.2, 400
    )
    assert set(json.loads(seen[0].content)) == {
        "model",
        "messages",
        "temperature",
        "max_completion_tokens",
        "response_format",
    }


def test_openrouter_sends_the_reasoning_object_when_set() -> None:
    reply = {"choices": [{"message": {"content": GOOD}}], "usage": {}}
    client, seen = capture(json_reply(reply))
    provider = OpenRouterClient(
        base_url="https://openrouter.ai/api/v1",
        api_key=KEY,
        client=client,
        request_fields={OR_MODEL: {"reasoning": {"effort": "low", "exclude": True}}},
    )
    provider.complete(OR_MODEL, "S", "U", Verdict, 0.2, 1500)
    provider.complete("vendor/other:free", "S", "U", Verdict, 0.2, 1500)
    sent, other = (json.loads(r.content) for r in seen)
    assert sent["reasoning"] == {"effort": "low", "exclude": True}
    assert "reasoning" not in other


def test_build_providers_wires_the_configured_options_to_each_model() -> None:
    config = load_config()
    env = {
        "GEMINI_API_KEY": KEY,
        "GROQ_API_KEY": KEY,
        "OPENROUTER_API_KEY": KEY,
        "CF_AI_TOKEN": KEY,
        "CF_ACCOUNT_ID": "acct123",
    }
    client, seen = capture(json_reply(groq_choice(GOOD, "stop")))
    providers = build_providers(config.providers, env, client)
    providers.get("groq").complete("openai/gpt-oss-120b", "S", "U", Verdict, 0.2, 400)
    providers.get("groq").complete("qwen/qwen3.8-27b", "S", "U", Verdict, 0.2, 400)
    providers.get("openrouter").complete(
        "nvidia/nemotron-3-ultra-550b-a55b:free", "S", "U", Verdict, 0.2, 1500
    )
    bodies = [json.loads(r.content) for r in seen]
    assert bodies[0]["reasoning_effort"] == "low"
    assert "reasoning_effort" not in bodies[1]
    assert bodies[2]["reasoning"] == {"effort": "low", "exclude": True}


# ---- request block: validated at config load --------------------------------------------------


def _with_request(tmp_path: Path, key: str, request: Any) -> Path:
    data = yaml.safe_load((CONFIG_DIR / "providers.yaml").read_text(encoding="utf-8"))
    data["models"][key]["request"] = request
    path = tmp_path / "providers.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    return path


def test_review_chain_has_no_workers_ai_and_every_writer_has_a_reviewer() -> None:
    # Smoke run 2: Workers AI approved a draft with planted defects, so it is not a reviewer.
    config = load_config().providers
    assert "workers_ai/main" not in config.chains.review_story
    for writer in config.chains.write_story:
        assert any(config.independent(writer, r) for r in config.chains.review_story), writer


def test_shipped_request_blocks_are_the_tuned_ones() -> None:
    models = load_config().providers.models
    assert models["groq/gpt-oss-120b"].request == ModelRequest(reasoning_effort="low")
    assert models["groq/gpt-oss-20b"].request == ModelRequest(reasoning_effort="low")
    assert models["openrouter/main"].request == ModelRequest(
        reasoning=OpenRouterReasoning(effort="low", exclude=True)
    )
    # Gemini 3 models: the lowest thinking level each documents (docs/blocks/ai-layer.md).
    assert models["gemini/flash"].request == ModelRequest(thinking_level="low")
    assert models["gemini/flash-lite"].request == ModelRequest(thinking_level="minimal")
    assert models["gemini/flash-lite-2"].request == ModelRequest(thinking_level="minimal")
    # Gemma: no documented thinking control, so nothing is configured or sent.
    assert models["gemini/gemma"].request is None
    assert models["groq/qwen"].request is None


def test_body_fields_name_only_what_is_set() -> None:
    assert ModelRequest().body_fields() == {}
    assert ModelRequest(reasoning_effort="high").body_fields() == {"reasoning_effort": "high"}
    assert ModelRequest(reasoning=OpenRouterReasoning(effort="low")).body_fields() == {
        "reasoning": {"effort": "low", "exclude": False}
    }
    # Gemini's field sits inside generationConfig; the client merges it there.
    assert ModelRequest(thinking_level="minimal").body_fields() == {
        "thinkingConfig": {"thinkingLevel": "MINIMAL"}
    }
    assert ModelRequest(thinking_level="high").body_fields() == {
        "thinkingConfig": {"thinkingLevel": "HIGH"}
    }


@pytest.mark.parametrize(
    ("key", "options", "message"),
    [
        ("groq/gpt-oss-20b", {"temperature": 0.2}, "temperature"),  # unknown key
        ("groq/gpt-oss-20b", {"reasoning_effort": "max"}, "reasoning_effort"),  # bad value
        ("groq/gpt-oss-20b", {"reasoning": {"effort": "low"}}, "only for OpenRouter"),
        ("openrouter/main", {"reasoning_effort": "low"}, "only for Groq"),
        ("groq/qwen", {"reasoning_effort": "low"}, "gpt-oss"),  # Groq, but not gpt-oss
        ("gemini/flash", {"reasoning_effort": "low"}, "only for Groq"),
        ("openrouter/main", {"reasoning": {"exclude": True}}, "effort"),  # effort is required
        ("gemini/flash", {"thinking_level": "max"}, "thinking_level"),  # not a level
        ("gemini/flash", {"thinking_level": None, "budget": 0}, "budget"),  # unknown key
        ("groq/gpt-oss-20b", {"thinking_level": "low"}, "only for Gemini"),
        ("openrouter/main", {"thinking_level": "low"}, "only for Gemini"),
        ("gemini/gemma", {"thinking_level": "low"}, "Gemini 3 or later"),  # Gemma, not 3+
        ("gemini/flash", {"thinking_level": "minimal"}, "not documented"),  # 3.8 Flash: no minimal
    ],
)
def test_config_rejects_request_options_it_cannot_send(
    tmp_path: Path, key: str, options: Any, message: str
) -> None:
    path = _with_request(tmp_path, key, options)
    with pytest.raises((ConfigError, ValidationError), match=message):
        load_file(path, ProvidersConfig)


@pytest.mark.parametrize("slot", ["gemini/flash-lite", "gemini/flash-lite-2"])
def test_config_accepts_minimal_on_flash_lite(tmp_path: Path, slot: str) -> None:
    accepted = load_file(
        _with_request(tmp_path, slot, {"thinking_level": "minimal"}), ProvidersConfig
    )
    assert accepted.models[slot].request == ModelRequest(thinking_level="minimal")


# ---- OutputTruncated: empty and cut off by the limit ------------------------------------------


def test_openai_compat_length_with_no_text_is_truncated_and_not_repairable() -> None:
    client, _ = capture(json_reply(groq_choice(None, "length")))
    provider = GroqClient(base_url="https://api.groq.com/openai/v1", api_key=KEY, client=client)
    with pytest.raises(OutputTruncated) as caught:
        provider.complete(GROQ_GPT_OSS, "S", "U", Verdict, 0.2, 400)
    assert not isinstance(caught.value, InvalidOutput)
    assert isinstance(caught.value, ProviderUnavailable)  # what the router's retry rule sees
    assert (caught.value.usage.input_tokens, caught.value.usage.output_tokens) == (11, 300)
    assert caught.value.status == 200


@pytest.mark.parametrize(
    "choice",
    [
        {"message": {}, "finish_reason": "length"},  # no `content` key at all
        {"finish_reason": "length"},  # no `message` either
    ],
)
def test_openai_compat_length_with_no_content_skips_repair(
    choice: dict[str, Any],
) -> None:
    body = {"choices": [choice], "usage": {"prompt_tokens": 11, "completion_tokens": 300}}
    client, seen = capture(json_reply(body))
    provider = GroqClient(base_url="https://api.groq.com/openai/v1", api_key=KEY, client=client)
    prompt = Prompt(
        job="test",
        version=1,
        output_schema=Verdict,
        schema_name="Verdict",
        temperature=0.2,
        max_output_tokens=400,
        system_template="S",
        user_template="U",
    )
    with pytest.raises(OutputTruncated) as caught:
        run_prompt(provider, GROQ_GPT_OSS, prompt, {}, wire_schema=Verdict, full_schema=Verdict)
    assert (caught.value.usage.input_tokens, caught.value.usage.output_tokens) == (11, 300)
    assert caught.value.status == 200
    assert len(seen) == 1


def test_openai_compat_empty_string_at_length_is_truncated() -> None:
    client, _ = capture(json_reply(groq_choice("", "length")))
    provider = GroqClient(base_url="https://api.groq.com/openai/v1", api_key=KEY, client=client)
    with pytest.raises(OutputTruncated):
        provider.complete(GROQ_GPT_OSS, "S", "U", Verdict, 0.2, 400)


@pytest.mark.parametrize("finish_reason", ["stop", None])
def test_openai_compat_no_text_without_length_stays_invalid_output(
    finish_reason: str | None,
) -> None:
    client, _ = capture(json_reply(groq_choice(None, finish_reason)))
    provider = GroqClient(base_url="https://api.groq.com/openai/v1", api_key=KEY, client=client)
    with pytest.raises(InvalidOutput) as caught:
        provider.complete(GROQ_GPT_OSS, "S", "U", Verdict, 0.2, 400)
    assert not isinstance(caught.value, OutputTruncated)


def test_openai_compat_cut_off_json_with_text_is_truncated_not_repairable() -> None:
    # Rule change (FR-AI-01): a reply cut at the output limit is never repaired, text or not. A
    # repair with the same cap would be cut the same way (PR #21 had kept this repairable).
    client, _ = capture(json_reply(groq_choice('{"verdict": "ke', "length")))
    provider = GroqClient(base_url="https://api.groq.com/openai/v1", api_key=KEY, client=client)
    with pytest.raises(OutputTruncated) as caught:
        provider.complete(GROQ_GPT_OSS, "S", "U", Verdict, 0.2, 400)
    assert not isinstance(caught.value, InvalidOutput)
    assert (caught.value.usage.input_tokens, caught.value.usage.output_tokens) == (11, 300)


@pytest.mark.parametrize(
    "candidate",
    [
        {"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": "hidden", "thought": True}]}},
        {"finishReason": "MAX_TOKENS"},  # no content at all when the cap ran out
    ],
)
def test_gemini_max_tokens_with_no_text_is_truncated(candidate: dict[str, Any]) -> None:
    client, _ = capture(json_reply(gemini_candidate(candidate)))
    provider = GeminiClient(api_key=KEY, client=client)
    with pytest.raises(OutputTruncated) as caught:
        provider.complete("gemini-3.1-flash-lite", "S", "U", Verdict, 0.2, 1200)
    assert caught.value.usage.input_tokens == 9
    assert caught.value.status == 200


def test_gemini_blank_text_without_max_tokens_stays_invalid_output() -> None:
    candidate = {"finishReason": "STOP", "content": {"parts": [{"text": "  "}]}}
    client, _ = capture(json_reply(gemini_candidate(candidate)))
    with pytest.raises(InvalidOutput) as caught:
        GeminiClient(api_key=KEY, client=client).complete("m", "S", "U", Verdict, 0.2, 1200)
    assert not isinstance(caught.value, OutputTruncated)


def test_gemini_cut_off_json_with_text_is_truncated_not_repairable() -> None:
    # Rule change (FR-AI-01), as for the OpenAI-compatible clients.
    candidate = {"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": '{"verdict": '}]}}
    client, _ = capture(json_reply(gemini_candidate(candidate)))
    with pytest.raises(OutputTruncated) as caught:
        GeminiClient(api_key=KEY, client=client).complete("m", "S", "U", Verdict, 0.2, 1200)
    assert not isinstance(caught.value, InvalidOutput)
    assert caught.value.usage.input_tokens == 9


# ---- Gemini thinking level (generationConfig.thinkingConfig) ------------------------------------


def test_gemini_thinking_level_is_sent_inside_generation_config_when_set() -> None:
    client, seen = capture(json_reply(gemini_candidate({"content": {"parts": [{"text": GOOD}]}})))
    provider = GeminiClient(
        api_key=KEY,
        client=client,
        request_fields={"gemini-3.5-flash-lite": {"thinkingConfig": {"thinkingLevel": "MINIMAL"}}},
    )
    provider.complete("gemini-3.5-flash-lite", "S", "U", Verdict, 0.2, 300)
    provider.complete("gemini-3.8-flash", "S", "U", Verdict, 0.2, 300)
    sent, other = (json.loads(r.content) for r in seen)
    assert sent["generationConfig"] == {
        "temperature": 0.2,
        "maxOutputTokens": 300,
        "responseMimeType": "application/json",
        "thinkingConfig": {"thinkingLevel": "MINIMAL"},
    }
    # Only at generationConfig: never a top-level field.
    assert "thinkingConfig" not in sent
    assert "thinkingConfig" not in other["generationConfig"]


def test_gemini_thinking_level_is_not_sent_to_gemma() -> None:
    client, seen = capture(json_reply(gemini_candidate({"content": {"parts": [{"text": GOOD}]}})))
    provider = GeminiClient(api_key=KEY, client=client)  # gemma has no configured fields
    provider.complete("gemma-4-31b-it", "S", "U", Verdict, 0.2, 300)
    body = json.loads(seen[0].content)
    assert "thinkingConfig" not in body["generationConfig"]


def test_build_providers_sends_each_gemini_model_its_configured_thinking_level() -> None:
    config = load_config()
    env = {"GEMINI_API_KEY": KEY}
    client, seen = capture(json_reply(gemini_candidate({"content": {"parts": [{"text": GOOD}]}})))
    providers = build_providers(config.providers, env, client)
    gemini = providers.get("gemini")
    for model in ("gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-3.1-flash-lite"):
        gemini.complete(model, "S", "U", Verdict, 0.2, 300)
    gemini.complete("gemma-4-31b-it", "S", "U", Verdict, 0.2, 300)
    levels = [json.loads(r.content)["generationConfig"].get("thinkingConfig") for r in seen]
    assert levels == [
        {"thinkingLevel": "LOW"},
        {"thinkingLevel": "MINIMAL"},
        {"thinkingLevel": "MINIMAL"},
        None,
    ]


# ---- HTTP status on errors --------------------------------------------------------------------


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        (429, RateLimited),
        (500, ProviderUnavailable),
        (503, ProviderUnavailable),
        (400, ProviderRequestError),
        (401, ProviderRequestError),
    ],
)
def test_http_errors_carry_their_status(status: int, expected: type[ProviderError]) -> None:
    client, _ = capture(json_reply({"error": "no"}, status))
    provider = GroqClient(base_url="https://api.groq.com/openai/v1", api_key=KEY, client=client)
    with pytest.raises(expected) as caught:
        provider.complete(GROQ_GPT_OSS, "S", "U", Verdict, 0.2, 400)
    assert caught.value.status == status


def test_timeouts_and_connection_failures_have_no_status() -> None:
    def slow(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("slow", request=request)

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    for handler, expected in ((slow, ProviderTimeout), (down, ProviderUnavailable)):
        client, _ = capture(handler)
        provider = GroqClient(base_url="https://api.groq.com/openai/v1", api_key=KEY, client=client)
        with pytest.raises(expected) as caught:
            provider.complete(GROQ_GPT_OSS, "S", "U", Verdict, 0.2, 400)
        assert caught.value.status is None


def test_a_reply_that_is_not_json_carries_its_200_status() -> None:
    client, _ = capture(lambda _r: httpx.Response(200, content=b"<html>nope</html>"))
    provider = GroqClient(base_url="https://api.groq.com/openai/v1", api_key=KEY, client=client)
    with pytest.raises(InvalidOutput) as caught:
        provider.complete(GROQ_GPT_OSS, "S", "U", Verdict, 0.2, 400)
    assert caught.value.status == 200


def test_oversize_reply_carries_its_status() -> None:
    client, _ = capture(lambda _r: httpx.Response(200, content=b"x" * 50))
    provider = GroqClient(
        base_url="https://api.groq.com/openai/v1",
        api_key=KEY,
        client=client,
        max_response_bytes=10,
    )
    with pytest.raises(ResponseTooLarge) as caught:
        provider.complete(GROQ_GPT_OSS, "S", "U", Verdict, 0.2, 400)
    assert caught.value.status == 200


def test_openrouter_error_inside_a_200_reply_carries_its_code() -> None:
    client, _ = capture(json_reply({"error": {"code": 429, "message": "x"}}))
    provider = OpenRouterClient(base_url="https://openrouter.ai/api/v1", api_key=KEY, client=client)
    with pytest.raises(RateLimited) as caught:
        provider.complete(OR_MODEL, "S", "U", Verdict, 0.2, 400)
    assert caught.value.status == 429


# ---- total wall-time cap per call ----------------------------------------------------------------


class FakeClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


class SlowStream(httpx.SyncByteStream):
    """A reply body that takes `step` fake seconds to produce each chunk."""

    def __init__(self, chunks: list[bytes], clock: FakeClock, step: float) -> None:
        self._chunks = chunks
        self._clock = clock
        self._step = step

    def __iter__(self) -> Any:
        for chunk in self._chunks:
            self._clock.now += self._step
            yield chunk


def _post(client: httpx.Client, clock: FakeClock, timeout_s: float = 60.0) -> Any:
    return post_json(
        client, "groq", "https://api.example/v1", {}, {}, timeout_s, 1_000, clock=clock
    )


def test_a_slow_stream_past_the_total_budget_is_a_timeout() -> None:
    clock = FakeClock()
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, stream=SlowStream([b'{"a":', b"1}"], clock, 40.0))
        )
    )
    # Chunk one arrives at 40 s (inside 60 s); chunk two at 80 s (past it): timeout.
    with pytest.raises(ProviderTimeout) as caught:
        _post(client, clock)
    assert "60s" in str(caught.value)
    assert caught.value.status is None


def test_a_slow_stream_inside_the_total_budget_is_served() -> None:
    clock = FakeClock()
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, stream=SlowStream([b'{"a":', b"1}"], clock, 10.0))
        )
    )
    reply = _post(client, clock)
    assert reply.body == {"a": 1}
    assert reply.status == 200
    assert clock.now == 20.0


def test_a_reply_that_stalls_before_its_headers_is_a_timeout() -> None:
    clock = FakeClock()

    def stalled(_request: httpx.Request) -> httpx.Response:
        clock.now += 61.0  # the connect and the wait for the headers used up the budget
        return httpx.Response(200, json={"a": 1})

    with pytest.raises(ProviderTimeout):
        _post(httpx.Client(transport=httpx.MockTransport(stalled)), clock)


def test_the_budget_is_read_from_the_timeout_argument() -> None:
    clock = FakeClock()
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, stream=SlowStream([b"{}"], clock, 5.0))
        )
    )
    # Five fake seconds is over a 4 s budget and inside a 6 s one.
    with pytest.raises(ProviderTimeout):
        _post(client, clock, timeout_s=4.0)
    clock.now = 0.0
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, stream=SlowStream([b"{}"], clock, 5.0))
        )
    )
    assert _post(client, clock, timeout_s=6.0).body == {}


# ---- Workers AI: the schema is sent as the response format --------------------------------------


def test_workers_ai_keeps_the_envelope_when_the_schema_is_sent() -> None:
    envelope = {
        "success": True,
        "errors": [],
        "result": {"response": {"verdict": "keep"}, "usage": {"prompt_tokens": 4}},
    }
    client, seen = capture(json_reply(envelope))
    provider = WorkersAiClient(
        api_token=KEY,
        base_url="https://api.cloudflare.com/client/v4/accounts/acct123/ai",
        client=client,
    )
    result = provider.complete("@cf/m", "S", "U", Verdict, 0.2, 300)
    assert result.output == Verdict(verdict="keep")
    body = json.loads(seen[0].content)
    assert body["response_format"]["json_schema"]["properties"] == {
        "verdict": {"title": "Verdict", "type": "string"}
    }
