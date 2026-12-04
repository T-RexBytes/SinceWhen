"""Local sentence embeddings with caching (TRD §1.1, §7.3).

A3 compares `headline + " " + excerpt` of items by cosine similarity. Blocks depend on the
`Embedder` interface, not on the model: tests and fixture runs use `fakes.FakeEmbedder`, the
build uses `SentenceTransformerEmbedder` wrapped in `CachedEmbedder`:

    embedder = CachedEmbedder(
        SentenceTransformerEmbedder(config.models, model_cache_dir()),
        DiskCache(model_cache_dir(), namespace="embeddings"),
    )
    vectors = embedder.embed([f"{item.headline} {item.excerpt}" for item in items])

The model is the pinned one from `config/models.yaml`, runs on the CPU, and is loaded from the
local model cache only: nothing is ever downloaded while the pipeline or the tests run (the
separate `python -m pipeline.local_models download` step does that). Vectors are L2-normalised
and rounded to `embedding.decimals`, so results agree across reruns, batches and machines to
within rounding.
"""

import json
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any, Protocol

from pipeline.config import ModelsConfig
from pipeline.errors import ConfigError
from pipeline.local_models.cache import CacheStats, KeyValueCache, cache_key, encode_json

__all__ = [
    "CachedEmbedder",
    "Embedder",
    "SentenceTransformerEmbedder",
    "Vector",
    "cosine",
    "download_embedding_model",
]

Vector = tuple[float, ...]


class Embedder(Protocol):
    """Turns texts into unit-length vectors. Same text and same `identity` → same vector."""

    @property
    def identity(self) -> str:
        """What the vectors depend on (model, revision, size, rounding); keys the cache."""
        ...

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        """One vector per text, in order."""
        ...


def cosine(a: Vector, b: Vector) -> float:
    """Cosine similarity of two vectors of equal length, in [-1, 1]. 0.0 if either is zero."""
    if len(a) != len(b):
        raise ValueError(f"vectors differ in length: {len(a)} and {len(b)}")
    norm = math.sqrt(math.sumprod(a, a)) * math.sqrt(math.sumprod(b, b))
    if norm == 0.0:
        return 0.0
    return max(-1.0, min(1.0, math.sumprod(a, b) / norm))


def _identity(config: ModelsConfig) -> str:
    emb = config.embedding
    return f"{emb.model}@{emb.revision}:d{emb.dimensions}:r{emb.decimals}"


def _load_model(config: ModelsConfig, cache_dir: Path, *, offline: bool) -> Any:
    # Imported here: torch is heavy and fakes-only runs never need it.
    import torch
    from sentence_transformers import SentenceTransformer

    torch.set_num_threads(config.torch_threads)
    torch.manual_seed(config.seed)
    emb = config.embedding
    model = SentenceTransformer(
        emb.model,
        revision=emb.revision,
        cache_folder=str(cache_dir),
        device="cpu",
        local_files_only=offline,
    )
    model.eval()
    dimensions = model.get_embedding_dimension()
    if dimensions != emb.dimensions:
        raise ConfigError(
            f"models.yaml: embedding.dimensions is {emb.dimensions} but {emb.model} "
            f"produces {dimensions}-dimensional vectors"
        )
    return model


def download_embedding_model(config: ModelsConfig, cache_dir: Path) -> None:
    """Fetch the pinned embedding model into `cache_dir` (the only code that uses the network)."""
    _load_model(config, cache_dir, offline=False)


class SentenceTransformerEmbedder:
    """The pinned sentence-transformers model on the CPU, loaded from the local cache only."""

    def __init__(self, config: ModelsConfig, cache_dir: Path) -> None:
        self._config = config
        try:
            self._model = _load_model(config, cache_dir, offline=True)
        except ConfigError:
            raise
        except Exception as exc:
            raise ConfigError(
                f"embedding model {config.embedding.model}@{config.embedding.revision[:12]} "
                f"is not in the model cache {cache_dir} ({type(exc).__name__}); "
                "run `uv run python -m pipeline.local_models download`"
            ) from exc

    @property
    def identity(self) -> str:
        return _identity(self._config)

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        if not texts:
            return []
        emb = self._config.embedding
        matrix = self._model.encode(
            list(texts),
            batch_size=emb.batch_size,
            normalize_embeddings=True,
            convert_to_numpy=True,
            show_progress_bar=False,
        )
        return [tuple(round(float(x), emb.decimals) for x in row) for row in matrix]


class CachedEmbedder:
    """Wraps an `Embedder` with a per-text cache: each distinct text is embedded once."""

    def __init__(self, inner: Embedder, cache: KeyValueCache) -> None:
        self._inner = inner
        self._cache = cache
        self.stats = CacheStats()

    @property
    def identity(self) -> str:
        return self._inner.identity

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        found: dict[str, Vector] = {}
        missing: list[str] = []
        for text in dict.fromkeys(texts):
            vector = self._read(text)
            if vector is None:
                missing.append(text)
            else:
                found[text] = vector
        if missing:
            computed = self._inner.embed(missing)
            if len(computed) != len(missing):
                raise ValueError("embedder returned a different number of vectors than texts")
            for text, vector in zip(missing, computed, strict=True):
                found[text] = vector
                self._cache.put(cache_key(self.identity, text), encode_json(vector))
        # Each occurrence of a text in the request counts: a repeat is a hit.
        self.stats.misses += len(missing)
        self.stats.hits += len(texts) - len(missing)
        return [found[text] for text in texts]

    def _read(self, text: str) -> Vector | None:
        raw = self._cache.get(cache_key(self.identity, text))
        if raw is None:
            return None
        try:
            values = json.loads(raw)
        except ValueError:
            return None
        if not isinstance(values, list) or not all(
            isinstance(v, int | float) and not isinstance(v, bool) for v in values
        ):
            return None
        return tuple(float(v) for v in values)
