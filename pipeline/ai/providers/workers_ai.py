"""Cloudflare Workers AI client (TRD §6.1): `{base_url}/run/{model}` with a messages body.

`base_url` is `.../accounts/<account id>/ai`, with the account id already filled in by the factory.

Envelope: `{"success", "result": {"response": str | object, "usage": {...}}, "errors": [...]}`.
In JSON mode `response` may already be a parsed object, so both forms are handled.
"""

import json
from typing import Any

import httpx
from pydantic import BaseModel

from pipeline.ai.base import InvalidOutput, ProviderResult, Usage, int_or_zero, parse_model_reply
from pipeline.ai.providers._http import post_json

__all__ = ["WorkersAiClient"]


class WorkersAiClient:
    name: str = "workers_ai"

    def __init__(
        self,
        *,
        api_token: str,
        client: httpx.Client,
        base_url: str,
        timeout_s: float = 60.0,
        max_response_bytes: int = 1_000_000,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._token = api_token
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
        # JSON mode with the schema itself (Cloudflare: `response_format` of type
        # `json_schema`, the JSON Schema under `json_schema`), so the model is asked for the
        # exact shape the reply is validated against.
        body: dict[str, Any] = {
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "temperature": temperature,
            "max_tokens": max_output_tokens,
            "response_format": {
                "type": "json_schema",
                "json_schema": schema.model_json_schema(),
            },
        }
        reply = post_json(
            self._client,
            self.name,
            f"{self._base}/run/{model}",
            {"Authorization": f"Bearer {self._token}"},
            body,
            self._timeout_s,
            self._max_bytes,
        )
        status = reply.status
        envelope = reply.body if isinstance(reply.body, dict) else {}
        result = envelope.get("result")
        if envelope.get("success") is False or not isinstance(result, dict):
            raise InvalidOutput(
                f"{self.name}: reply reports failure or has no result", status=status
            )
        raw_usage = result.get("usage")
        usage_map = raw_usage if isinstance(raw_usage, dict) else {}
        neurons = usage_map.get("neurons")
        usage = Usage(
            int_or_zero(usage_map.get("prompt_tokens")),
            int_or_zero(usage_map.get("completion_tokens")),
            reply.latency_ms,
            reply.headers,
            neurons=neurons if type(neurons) is int and neurons >= 0 else None,
        )
        response = result.get("response")
        if isinstance(response, str):
            text = response
        elif isinstance(response, dict | list):
            text = json.dumps(response)
        else:
            raise InvalidOutput(f"{self.name}: reply has no response", "", usage, status=status)
        if not text.strip():
            raise InvalidOutput(f"{self.name}: reply has no text", "", usage, status=status)
        output = parse_model_reply(text, schema, usage, status=status)
        return ProviderResult(output, text, usage, self.name, model)
