"""OpenRouter client, free models only (TRD §6.1).

OpenAI-compatible, so it reuses `OpenAICompatClient`. Two OpenRouter specifics:

- Only model ids ending in `:free` may be called. Config already refuses other ids; the client
  refuses them again before any request, so a paid model can never be reached by mistake.
- OpenRouter can answer HTTP 200 with `{"error": {"code": ...}}` (top level, or inside the first
  choice). The code is mapped like an HTTP status, and it is the `status` of the error. Only the
  code is kept, never the message.

No attribution headers (`HTTP-Referer`, `X-Title`) are sent; they are optional.
"""

from pydantic import BaseModel

from pipeline.ai.base import (
    InvalidOutput,
    ProviderRequestError,
    ProviderResult,
    ProviderUnavailable,
    RateLimited,
    Usage,
)
from pipeline.ai.providers._openai_compat import OpenAICompatClient

__all__ = ["OpenRouterClient"]


class OpenRouterClient(OpenAICompatClient):
    name: str = "openrouter"

    def complete[T: BaseModel](
        self,
        model: str,
        system: str,
        user: str,
        schema: type[T],
        temperature: float,
        max_output_tokens: int,
    ) -> ProviderResult[T]:
        if not model.endswith(":free"):
            raise ProviderRequestError("openrouter: only ':free' models may be called")
        return super().complete(model, system, user, schema, temperature, max_output_tokens)

    def _content(self, envelope: object, usage: Usage, status: int) -> str:
        if isinstance(envelope, dict):
            error = envelope.get("error")
            if error is None:
                choices = envelope.get("choices")
                if isinstance(choices, list) and choices and isinstance(choices[0], dict):
                    error = choices[0].get("error")
            if error is not None:
                raise self._embedded_error(error, usage, status)
        return super()._content(envelope, usage, status)

    def _embedded_error(
        self, error: object, usage: Usage, status: int
    ) -> RateLimited | ProviderUnavailable | ProviderRequestError | InvalidOutput:
        code = error.get("code") if isinstance(error, dict) else None
        if isinstance(code, str) and code.isdigit():
            code = int(code)
        if not isinstance(code, int) or isinstance(code, bool):
            return InvalidOutput("openrouter: reply carried an error", "", usage, status=status)
        if code == 429:
            return RateLimited("openrouter: rate limited (error in reply, code 429)", status=code)
        if code >= 500 or code == 408:
            return ProviderUnavailable(
                f"openrouter: server error (error in reply, code {code})", status=code
            )
        return ProviderRequestError(
            f"openrouter: request refused (error in reply, code {code})", status=code
        )
