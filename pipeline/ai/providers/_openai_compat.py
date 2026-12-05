"""OpenAI-compatible chat-completions client, shared by Groq and (T-M2-14) OpenRouter.

Subclasses set `name` and may override `max_tokens_field`. One attempt per call.

`request_fields` maps a model name to the extra top-level body fields configured for it
(`request` in config/providers.yaml, e.g. Groq's `reasoning_effort`). They are sent only for
that model and only when configured; nothing else is added.
"""

from collections.abc import Mapping
from typing import Any

import httpx
from pydantic import BaseModel

from pipeline.ai.base import (
    InvalidOutput,
    OutputTruncated,
    ProviderResult,
    Usage,
    int_or_zero,
    parse_model_reply,
)
from pipeline.ai.providers._http import post_json

__all__ = ["OpenAICompatClient"]


class OpenAICompatClient:
    name: str = "openai_compat"
    max_tokens_field: str = "max_tokens"

    def __init__(
        self,
        *,
        base_url: str,
        api_key: str,
        client: httpx.Client,
        timeout_s: float = 60.0,
        max_response_bytes: int = 1_000_000,
        request_fields: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> None:
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._api_key = api_key
        self._client = client
        self._timeout_s = timeout_s
        self._max_bytes = max_response_bytes
        self._request_fields: dict[str, dict[str, Any]] = {
            model: dict(fields) for model, fields in (request_fields or {}).items()
        }

    def __repr__(self) -> str:
        return f"{type(self).__name__}()"

    def complete[T: BaseModel](
        self,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        temperature: float,
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        body: dict[str, Any] = {
            "model": model,
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            self.max_tokens_field: max_output_tokens,
            "response_format": {"type": "json_object"},
        }
        body.update(self._request_fields.get(model, {}))
        reply = post_json(
            self._client,
            self.name,
            self._url,
            {"Authorization": f"Bearer {self._api_key}"},
            body,
            self._timeout_s,
            self._max_bytes,
        )
        raw_usage = reply.body.get("usage") if isinstance(reply.body, dict) else None
        usage_map = raw_usage if isinstance(raw_usage, dict) else {}
        usage = Usage(
            int_or_zero(usage_map.get("prompt_tokens")),
            int_or_zero(usage_map.get("completion_tokens")),
            reply.latency_ms,
            reply.headers,
        )
        text = self._content(reply.body, usage, reply.status)
        output = parse_model_reply(text, schema, usage, status=reply.status)
        return ProviderResult(output, text, usage, self.name, model)

    def _content(self, envelope: object, usage: Usage, status: int) -> str:
        try:
            choice = envelope["choices"][0]  # type: ignore[index]
            content = choice["message"]["content"]
        except (KeyError, IndexError, TypeError):
            raise InvalidOutput(
                f"{self.name}: malformed reply envelope", "", usage, status=status
            ) from None
        if not isinstance(content, str) or not content.strip():
            # `length`: the output limit ran out before any text (reasoning models do this).
            # Repeating the call would be cut the same way, so it is not repairable.
            if isinstance(choice, dict) and choice.get("finish_reason") == "length":
                raise OutputTruncated(
                    f"{self.name}: output limit reached with no text", usage, status=status
                )
            raise InvalidOutput(f"{self.name}: reply has no text", "", usage, status=status)
        return content
