"""Groq client (TRD §6.1): OpenAI-compatible chat completions with Bearer auth."""

from pipeline.ai.providers._openai_compat import OpenAICompatClient

__all__ = ["GroqClient"]


class GroqClient(OpenAICompatClient):
    name: str = "groq"
    # Groq deprecated `max_tokens` in favour of this field.
    max_tokens_field: str = "max_completion_tokens"
