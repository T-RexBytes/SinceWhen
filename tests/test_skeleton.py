"""The repository layout matches TRD §2 and every pipeline module imports (T-M0-02)."""

import importlib
from pathlib import Path

import pytest

from pipeline.__main__ import main

ROOT = Path(__file__).resolve().parent.parent

# TRD §2 pipeline layout, as dotted module names.
PIPELINE_MODULES = [
    "pipeline",
    "pipeline.context",
    "pipeline.clock",
    "pipeline.orchestrator",
    "pipeline.agents",
    *(
        f"pipeline.agents.{name}"
        for name in (
            "a1_collector",
            "a2_gatekeeper",
            "a3_grouper",
            "a4_verifier",
            "a5_historian",
            "a6_editor",
            "a7_writer",
            "a8_auditor",
            "a9_assembler",
        )
    ),
    "pipeline.steward.steward",
    "pipeline.publisher",
    "pipeline.watchdog",
    "pipeline.ai.base",
    *(
        f"pipeline.ai.providers.{name}"
        for name in ("gemini", "groq", "github_models", "workers_ai")
    ),
    "pipeline.ai.router",
    "pipeline.ai.ledger",
    *(
        f"pipeline.rules.{name}"
        for name in (
            "exclusions",
            "independence",
            "numbers",
            "entities",
            "grouping",
            "scoring",
            "headlines",
            "text_limits",
        )
    ),
    *(
        f"pipeline.stores.{name}"
        for name in (
            "registry",
            "memory",
            "archive",
            "logs",
            "ledger_store",
            "recovery",
        )
    ),
    "pipeline.schemas",
    "pipeline.local_models.embed",
    "pipeline.local_models.ner",
]

# TRD §2 and AR §2 top-level and site paths that must exist.
REQUIRED_PATHS = [
    "AGENTS.md",
    "CLAUDE.md",
    "LICENSE",
    "README.md",
    ".env.example",
    "pyproject.toml",
    "uv.lock",
    "config",
    "fixtures/feeds",
    "fixtures/articles",
    "fixtures/ai",
    "fixtures/editions",
    "pipeline/ai/prompts",
    "docs/AGENTS.md",
    "site/package.json",
    "site/package-lock.json",
    "site/index.html",
    "site/public/fonts",
    "site/src/main.ts",
    "site/src/router.ts",
    "site/src/data.ts",
    "site/src/time.ts",
    "site/src/prefs.ts",
    "site/src/sw.ts",
    "site/src/render",
    "site/src/types",
    "site/src/styles",
    "site/tests",
    "worker/trigger/package.json",
    "worker/trigger/package-lock.json",
    "worker/trigger/src/index.ts",
]


@pytest.mark.parametrize("module", PIPELINE_MODULES)
def test_pipeline_module_imports(module: str) -> None:
    assert importlib.import_module(module).__doc__


@pytest.mark.parametrize("rel", REQUIRED_PATHS)
def test_required_path_exists(rel: str) -> None:
    assert (ROOT / rel).exists(), f"missing {rel}"


def test_agents_copy_matches_root() -> None:
    root_copy = (ROOT / "AGENTS.md").read_text(encoding="utf-8")
    docs_copy = (ROOT / "docs" / "AGENTS.md").read_text(encoding="utf-8")
    assert root_copy == docs_copy


def test_license_is_mit() -> None:
    assert (ROOT / "LICENSE").read_text(encoding="utf-8").startswith("MIT License")


def test_cli_runs(capsys: pytest.CaptureFixture[str]) -> None:
    assert main([]) == 0
    assert "Since When pipeline" in capsys.readouterr().out
