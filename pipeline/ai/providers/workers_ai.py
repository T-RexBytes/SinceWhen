"""Cloudflare Workers AI client (TRD §6.1): `ai/run/{model}` with a messages body.

Envelope: `{"success", "result": {"response": str | object, "usage": {...}}, "errors": [...]}`.
In JSON mode `response` may already be a parsed object, so both forms are handled.
"""

import json
from typing import Any

import httpx
from pydantic import BaseModel

from pipeline.ai.base import InvalidOutput, ProviderResult, Usage, parse_model_reply
from pipeline.ai.providers._http import post_json
from pipeline.ai.providers._openai_compat import int_or_zero

__all__ = ["WorkersAiClient"]

DEFAULT_BASE_URL = "https://api.cloudflare.com/client/v4"


class WorkersAiClient:
    name: str = "workers_ai"

    def __init__(
        self,
        *,
        api_token: str,
        account_id: str,
        client: httpx.Client,
        base_url: str = DEFAULT_BASE_URL,
        timeout_s: float = 60.0,
        max_response_bytes: int = 1_000_000,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._token = api_token
        self._account = account_id
        self._client = client
        self._timeout_s = timeout_s
        self._max_bytes = max_response_bytes

    def __repr__(self) -> str:
        return "WorkersAiClient()"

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
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_output_tokens,
            "response_format": {"type": "json_object"},
        }
        reply = post_json(
            self._client,
            self.name,
            f"{self._base}/accounts/{self._account}/ai/run/{model}",
            {"Authorization": f"Bearer {self._token}"},
            body,
            self._timeout_s,
            self._max_bytes,
        )
        envelope = reply.body if isinstance(reply.body, dict) else {}
        result = envelope.get("result")
        if envelope.get("success") is False or not isinstance(result, dict):
            raise InvalidOutput(f"{self.name}: reply reports failure or has no result")
        raw_usage = result.get("usage")
        usage_map = raw_usage if isinstance(raw_usage, dict) else {}
        usage = Usage(
            int_or_zero(usage_map.get("prompt_tokens")),
            int_or_zero(usage_map.get("completion_tokens")),
            reply.latency_ms,
            reply.headers,
        )
        response = result.get("response")
        if isinstance(response, str):
            text = response
        elif isinstance(response, dict | list):
            text = json.dumps(response)
        else:
            raise InvalidOutput(f"{self.name}: reply has no response", "", usage)
        if not text.strip():
            raise InvalidOutput(f"{self.name}: reply has no text", "", usage)
        output = parse_model_reply(text, schema, usage)
        return ProviderResult(output, text, usage, self.name, model)
