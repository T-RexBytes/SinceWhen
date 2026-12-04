"""Local spaCy entity extraction with caching (TRD §1.1, §7.5).

This module returns the *model's* entities: names, organisations, products, places, events and
works of art from `en_core_web_sm`, limited to the labels in `config/models.yaml`. Adding the
capitalised tokens, matching case-insensitively and applying the alias map is
`pipeline/rules/entities.py` (pure functions over these results).

    extractor = CachedEntityExtractor(
        SpacyEntityExtractor(config.models),
        DiskCache(model_cache_dir(), namespace="entities"),
    )
    entities = extractor.extract([f"{item.headline} {item.excerpt}" for item in items])

`en_core_web_sm` is a locked dependency (pinned URL in `pyproject.toml`, hash in `uv.lock`), so
`uv sync` installs it and loading never touches the network. Entities come out in order of
appearance, de-duplicated, which makes the output deterministic.
"""

import json
import re
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from pipeline.config import ModelsConfig
from pipeline.errors import ConfigError
from pipeline.local_models.cache import CacheStats, KeyValueCache, cache_key, encode_json

__all__ = ["CachedEntityExtractor", "Entity", "EntityExtractor", "SpacyEntityExtractor"]

_WHITESPACE = re.compile(r"\s+")


@dataclass(frozen=True, slots=True)
class Entity:
    """One entity mention: its text as written (whitespace collapsed) and its spaCy label."""

    text: str
    label: str


class EntityExtractor(Protocol):
    """Finds entities in texts. Same text and same `identity` → same entities, same order."""

    @property
    def identity(self) -> str:
        """What the entities depend on (model, version, labels); keys the cache."""
        ...

    def extract(self, texts: Sequence[str]) -> list[tuple[Entity, ...]]:
        """The entities of each text, in order of appearance, without duplicates."""
        ...


def _identity(config: ModelsConfig) -> str:
    ent = config.entities
    return f"spacy:{ent.model}=={ent.version}:{','.join(ent.labels)}"


def _dedupe(found: Sequence[tuple[str, str]]) -> tuple[Entity, ...]:
    entities: dict[Entity, None] = {}
    for text, label in found:
        clean = _WHITESPACE.sub(" ", text).strip()
        if clean:
            entities[Entity(clean, label)] = None
    return tuple(entities)


class SpacyEntityExtractor:
    """`en_core_web_sm` (installed by `uv sync`) with the parser and lemmatizer switched off."""

    def __init__(self, config: ModelsConfig) -> None:
        import spacy

        self._config = config
        ent = config.entities
        try:
            self._nlp: Any = spacy.load(ent.model, exclude=["parser", "lemmatizer"])
        except OSError as exc:
            raise ConfigError(
                f"spaCy model {ent.model} is not installed; run `uv sync` "
                "(it is pinned in pyproject.toml)"
            ) from exc
        version = self._nlp.meta["version"]
        if version != ent.version:
            raise ConfigError(
                f"models.yaml: entities.version is {ent.version} but {ent.model} {version} "
                "is installed"
            )
        self._labels = frozenset(ent.labels)

    @property
    def identity(self) -> str:
        return _identity(self._config)

    def extract(self, texts: Sequence[str]) -> list[tuple[Entity, ...]]:
        results: list[tuple[Entity, ...]] = []
        for doc in self._nlp.pipe(list(texts), batch_size=64):
            results.append(
                _dedupe([(ent.text, ent.label_) for ent in doc.ents if ent.label_ in self._labels])
            )
        return results


class CachedEntityExtractor:
    """Wraps an `EntityExtractor` with a per-text cache: each distinct text is run once."""

    def __init__(self, inner: EntityExtractor, cache: KeyValueCache) -> None:
        self._inner = inner
        self._cache = cache
        self.stats = CacheStats()

    @property
    def identity(self) -> str:
        return self._inner.identity

    def extract(self, texts: Sequence[str]) -> list[tuple[Entity, ...]]:
        found: dict[str, tuple[Entity, ...]] = {}
        missing: list[str] = []
        for text in dict.fromkeys(texts):
            entities = self._read(text)
            if entities is None:
                missing.append(text)
            else:
                found[text] = entities
        if missing:
            computed = self._inner.extract(missing)
            if len(computed) != len(missing):
                raise ValueError("extractor returned a different number of results than texts")
            for text, entities in zip(missing, computed, strict=True):
                found[text] = entities
                payload = [[e.text, e.label] for e in entities]
                self._cache.put(cache_key(self.identity, text), encode_json(payload))
        self.stats.misses += len(missing)
        self.stats.hits += len(texts) - len(missing)
        return [found[text] for text in texts]

    def _read(self, text: str) -> tuple[Entity, ...] | None:
        raw = self._cache.get(cache_key(self.identity, text))
        if raw is None:
            return None
        try:
            pairs = json.loads(raw)
        except ValueError:
            return None
        if not isinstance(pairs, list):
            return None
        entities: list[Entity] = []
        for pair in pairs:
            if (
                not isinstance(pair, list)
                or len(pair) != 2
                or not all(isinstance(part, str) for part in pair)
            ):
                return None
            entities.append(Entity(pair[0], pair[1]))
        return tuple(entities)
