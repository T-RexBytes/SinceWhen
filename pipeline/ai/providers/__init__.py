"""One client per free AI provider (TRD §6.1), and the factory that builds them from config."""

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

import httpx

from pipeline.ai.base import Provider, ProviderNotConfigured
from pipeline.ai.providers.gemini import GeminiClient
from pipeline.ai.providers.groq import GroqClient
from pipeline.ai.providers.openrouter import OpenRouterClient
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


def _fill(base_url: str, env: Mapping[str, str]) -> str:
    """Fill `{SECRET_NAME}` placeholders from the environment (config checks the names)."""
    return re.sub(r"\{([^}]*)\}", lambda m: env[m.group(1)], base_url)


def _gemini(cfg: ProviderConfig, env: Mapping[str, str], http: httpx.Client) -> Provider:
    return GeminiClient(
        base_url=cfg.base_url,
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


def _openrouter(cfg: ProviderConfig, env: Mapping[str, str], http: httpx.Client) -> Provider:
    return OpenRouterClient(
        base_url=cfg.base_url,
        api_key=env[cfg.secrets[0]],
        client=http,
        timeout_s=cfg.timeout_s,
        max_response_bytes=cfg.max_response_bytes,
    )


def _workers_ai(cfg: ProviderConfig, env: Mapping[str, str], http: httpx.Client) -> Provider:
    return WorkersAiClient(
        base_url=_fill(cfg.base_url, env),
        api_token=env[cfg.secrets[0]],
        client=http,
        timeout_s=cfg.timeout_s,
        max_response_bytes=cfg.max_response_bytes,
    )


_BUILDERS: dict[str, Callable[[ProviderConfig, Mapping[str, str], httpx.Client], Provider]] = {
    "gemini": _gemini,
    "groq": _groq,
    "openrouter": _openrouter,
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
