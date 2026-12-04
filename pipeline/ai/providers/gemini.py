"""Google Gemini API client (TRD §6.1): native `generateContent`, key in a header.

The key goes in `x-goog-api-key`, never the URL (URLs get logged). Gemma models on this API
have not always accepted `systemInstruction` or JSON mime type, so for model ids that start
with `gemma` the system text is folded into the user turn and JSON mode is left off; the
reply is parsed the same way either way (docs/blocks/ai-layer.md).
"""

from typing import Any

import httpx
from pydantic import BaseModel

from pipeline.ai.base import (
    InvalidOutput,
    ProviderRequestError,
    ProviderResult,
    Usage,
    int_or_zero,
    parse_model_reply,
)
from pipeline.ai.providers._http import post_json

__all__ = ["GeminiClient"]

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_PLAIN_MODEL_PREFIXES = ("gemma",)


class GeminiClient:
    name: str = "gemini"

    def __init__(
        self,
        *,
        api_key: str,
        client: httpx.Client,
        base_url: str = DEFAULT_BASE_URL,
        timeout_s: float = 60.0,
        max_response_bytes: int = 1_000_000,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._api_key = api_key
        self._client = client
        self._timeout_s = timeout_s
        self._max_bytes = max_response_bytes

    def __repr__(self) -> str:
        return "GeminiClient()"

    def complete[T: BaseModel](
        self,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        temperature: float,
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        generation: dict[str, Any] = {
            "temperature": temperature,
            "maxOutputTokens": max_output_tokens,
        }
        body: dict[str, Any]
        if model.lower().startswith(_PLAIN_MODEL_PREFIXES):
            body = {"contents": [{"role": "user", "parts": [{"text": f"{system}\n\n{user}"}]}]}
        else:
            generation["responseMimeType"] = "application/json"
            body = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": user}]}],
            }
        body["generationConfig"] = generation
        reply = post_json(
            self._client,
            self.name,
            f"{self._base}/models/{model}:generateContent",
            {"x-goog-api-key": self._api_key},
            body,
            self._timeout_s,
            self._max_bytes,
        )
        envelope = reply.body if isinstance(reply.body, dict) else {}
        meta = envelope.get("usageMetadata")
        meta = meta if isinstance(meta, dict) else {}
        usage = Usage(
            int_or_zero(meta.get("promptTokenCount")),
            int_or_zero(meta.get("candidatesTokenCount"))
            + int_or_zero(meta.get("thoughtsTokenCount")),
            reply.latency_ms,
            reply.headers,
        )
        text = self._text(envelope, usage)
        output = parse_model_reply(text, schema, usage)
        return ProviderResult(output, text, usage, self.name, model)

    def _text(self, envelope: dict[str, Any], usage: Usage) -> str:
        try:
            parts = envelope["candidates"][0]["content"]["parts"]
            texts = [
                p["text"]
                for p in parts
                if isinstance(p, dict) and isinstance(p.get("text"), str) and not p.get("thought")
            ]
        except (KeyError, IndexError, TypeError):
            # Blocked (promptFeedback / finishReason SAFETY) or no candidates: the same input
            # would be blocked again, so this is not repairable.
            raise ProviderRequestError(f"{self.name}: reply blocked or has no candidates") from None
        text = "".join(texts)
        if not text.strip():
            raise InvalidOutput(f"{self.name}: reply has no text", "", usage)
        return text
