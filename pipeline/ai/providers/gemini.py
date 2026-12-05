"""Google Gemini API client (TRD §6.1): native `generateContent`, key in a header.

The key goes in `x-goog-api-key`, never the URL (URLs get logged). Gemma models on this API
have not always accepted `systemInstruction` or JSON mime type, so for model ids that start
with `gemma` the system text is folded into the user turn and JSON mode is left off; the
reply is parsed the same way either way (docs/blocks/ai-layer.md).

`request_fields` maps a model name to the fields configured for it (`request` in
config/providers.yaml). Gemini's `thinkingConfig` goes inside `generationConfig`, where the API
reference puts it (`generationConfig.thinkingConfig.thinkingLevel`). Nothing extra is sent for a
model with no configured fields.
"""

from collections.abc import Mapping
from typing import Any

import httpx
from pydantic import BaseModel

from pipeline.ai.base import (
    InvalidOutput,
    OutputTruncated,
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
        request_fields: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._api_key = api_key
        self._client = client
        self._timeout_s = timeout_s
        self._max_bytes = max_response_bytes
        self._request_fields: dict[str, dict[str, Any]] = {
            model: dict(fields) for model, fields in (request_fields or {}).items()
        }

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
        # Per-model options (thinkingConfig) live inside generationConfig, not at the top level.
        generation.update(self._request_fields.get(model, {}))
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
        text = self._text(envelope, usage, reply.status)
        output = parse_model_reply(text, schema, usage, status=reply.status)
        return ProviderResult(output, text, usage, self.name, model)

    def _text(self, envelope: dict[str, Any], usage: Usage, status: int) -> str:
        try:
            candidate = envelope["candidates"][0]
        except (KeyError, IndexError, TypeError):
            # Blocked (promptFeedback) or no candidates: the same input would be blocked again,
            # so this is not repairable.
            raise ProviderRequestError(
                f"{self.name}: reply blocked or has no candidates", status=status
            ) from None
        # `MAX_TOKENS`: the reply stopped at the output cap, with or without text (the reasoning
        # or the text used the cap). A repeat with the same cap is cut the same way, so it is
        # OutputTruncated and not repairable, whatever partial text it has (FR-AI-01).
        if isinstance(candidate, dict) and candidate.get("finishReason") == "MAX_TOKENS":
            raise OutputTruncated(f"{self.name}: output limit reached", usage, status=status)
        try:
            parts = candidate["content"]["parts"]
            texts = [
                p["text"]
                for p in parts
                if isinstance(p, dict) and isinstance(p.get("text"), str) and not p.get("thought")
            ]
        except (KeyError, IndexError, TypeError):
            raise ProviderRequestError(
                f"{self.name}: reply blocked or has no candidates", status=status
            ) from None
        text = "".join(texts)
        if not text.strip():
            raise InvalidOutput(f"{self.name}: reply has no text", "", usage, status=status)
        return text
