"""Command line for the local models.

    uv run python -m pipeline.local_models download   # fetch the pinned models (needs network)
    uv run python -m pipeline.local_models check      # load both offline and print what loaded

`download` is the only step that uses the network: run it once on a new machine, and in CI
before the tests (the model cache directory is restored between runs). The spaCy model is
installed by `uv sync` and is only verified here. The cache directory is
`$SINCEWHEN_MODEL_CACHE` or `.cache/models/`.
"""

import argparse
from collections.abc import Sequence
from pathlib import Path

from pipeline.config import CONFIG_DIR, ModelsConfig, load_file
from pipeline.errors import SinceWhenError
from pipeline.local_models import model_cache_dir
from pipeline.local_models.embed import (
    SentenceTransformerEmbedder,
    download_embedding_model,
)
from pipeline.local_models.ner import SpacyEntityExtractor


def _check(config: ModelsConfig, cache_dir: Path) -> None:
    embedder = SentenceTransformerEmbedder(config, cache_dir)
    extractor = SpacyEntityExtractor(config)
    print(f"embedding: {embedder.identity}")
    print(f"entities:  {extractor.identity}")


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m pipeline.local_models", description=__doc__)
    parser.add_argument("command", choices=["download", "check"])
    parser.add_argument("--cache-dir", type=Path, default=None, help="model cache directory")
    args = parser.parse_args(argv)

    cache_dir: Path = args.cache_dir or model_cache_dir()
    config = load_file(CONFIG_DIR / "models.yaml", ModelsConfig)
    try:
        if args.command == "download":
            download_embedding_model(config, cache_dir)
            print(f"embedding model cached in {cache_dir}")
        _check(config, cache_dir)
    except SinceWhenError as exc:
        print(f"error: {exc}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
