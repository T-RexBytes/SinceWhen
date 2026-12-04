"""One client per free AI provider (TRD §6.1), and the factory that builds them from config."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

import httpx

from pipeline.ai.base import Provider, ProviderNotConfigured
from pipeline.ai.providers.gemini import GeminiClient
from pipeline.ai.providers.groq import GroqClient
from pipeline.ai.providers.workers_ai import WorkersAiClient
from pipeline.config import Provider as ProviderConfig
from pipeline.config import ProvidersConfig

__all__ = ["ProviderSet", "build_providers"]


@dataclass(frozen=True)
class ProviderSet:
    """The clients that could be built, and why each of the others could not."""

    providers: Mapping[str, Provider] = field(default_factory=dict)
    unavailable: Mapping[str, str] = field(default_factory=dict)

    def get(self, name: str) -> Provider:
        if name in self.providers:
            return self.providers[name]
        raise ProviderNotConfigured(self.unavailable.get(name, f"{name}: unknown provider"))


def _gemini(cfg: ProviderConfig, env: Mapping[str, str], http: httpx.Client) -> Provider:
    return GeminiClient(
        api_key=env[cfg.secrets[0]],
        client=http,
        timeout_s=cfg.timeout_s,
        max_response_bytes=cfg.max_response_bytes,
    )


def _groq(cfg: ProviderConfig, env: Mapping[str, str], http: httpx.Client) -> Provider:
    return GroqClient(
        base_url=cfg.base_url,
        api_key=env[cfg.secrets[0]],
        client=http,
        timeout_s=cfg.timeout_s,
        max_response_bytes=cfg.max_response_bytes,
    )


def _workers_ai(cfg: ProviderConfig, env: Mapping[str, str], http: httpx.Client) -> Provider:
    return WorkersAiClient(
        api_token=env[cfg.secrets[0]],
        account_id=env[cfg.secrets[1]],
        client=http,
        timeout_s=cfg.timeout_s,
        max_response_bytes=cfg.max_response_bytes,
    )


# OpenRouter is added by T-M2-14.
_BUILDERS: dict[str, Callable[[ProviderConfig, Mapping[str, str], httpx.Client], Provider]] = {
    "gemini": _gemini,
    "groq": _groq,
    "workers_ai": _workers_ai,
}


def build_providers(
    config: ProvidersConfig, env: Mapping[str, str], http: httpx.Client
) -> ProviderSet:
    """Build a client per configured provider from the environment.

    A provider whose secret is missing or empty is left out and listed in `unavailable` with
    the NAME of the missing variable (never a value).
    """
    built: dict[str, Provider] = {}
    missing: dict[str, str] = {}
    for name, cfg in config.providers.items():
        builder = _BUILDERS.get(name)
        if builder is None:
            missing[name] = f"{name}: no client implemented yet"
            continue
        absent = [s for s in cfg.secrets if not env.get(s)]
        if absent:
            missing[name] = f"{name}: missing environment variable {', '.join(absent)}"
            continue
        built[name] = builder(cfg, env, http)
    return ProviderSet(built, missing)
