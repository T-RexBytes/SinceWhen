"""Local CPU models for embeddings and entities (TRD §1.1).

Blocks use the `Embedder` and `EntityExtractor` interfaces; `fakes` holds deterministic
stand-ins for tests, and `python -m pipeline.local_models download` fetches the real models
once (see `__main__`).
"""

import os
from pathlib import Path

from pipeline.local_models.cache import CacheStats, DiskCache, KeyValueCache, MemoryCache
from pipeline.local_models.embed import (
    CachedEmbedder,
    Embedder,
    SentenceTransformerEmbedder,
    Vector,
    cosine,
)
from pipeline.local_models.ner import (
    CachedEntityExtractor,
    Entity,
    EntityExtractor,
    SpacyEntityExtractor,
)

__all__ = [
    "MODEL_CACHE_ENV",
    "CacheStats",
    "CachedEmbedder",
    "CachedEntityExtractor",
    "DiskCache",
    "Embedder",
    "Entity",
    "EntityExtractor",
    "KeyValueCache",
    "MemoryCache",
    "SentenceTransformerEmbedder",
    "SpacyEntityExtractor",
    "Vector",
    "cosine",
    "model_cache_dir",
]

# Names the directory that holds the downloaded embedding model and the result caches.
MODEL_CACHE_ENV = "SINCEWHEN_MODEL_CACHE"

_DEFAULT_CACHE_DIR = Path(__file__).resolve().parent.parent.parent / ".cache" / "models"


def model_cache_dir() -> Path:
    """Where the embedding model and the per-item result caches live.

    `$SINCEWHEN_MODEL_CACHE` if set, otherwise `.cache/models/` in the repository (git-ignored).
    """
    override = os.environ.get(MODEL_CACHE_ENV)
    return Path(override) if override else _DEFAULT_CACHE_DIR
