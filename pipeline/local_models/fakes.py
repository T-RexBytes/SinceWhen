"""Deterministic stand-ins for the local models, for tests and offline fixture runs (TRD §15.4).

They load nothing and need no cache or network, and give the same output for the same input on
every machine:

- `FakeEmbedder`: a hashed bag of words. Texts that share words have a high cosine similarity;
  texts that share none have about zero.
- `FakeEntityExtractor`: finds the phrases it was given, in order of appearance.
"""

import hashlib
import math
import re
from collections.abc import Mapping, Sequence

from pipeline.local_models.embed import Vector
from pipeline.local_models.ner import Entity

__all__ = ["FakeEmbedder", "FakeEntityExtractor"]

_WORD = re.compile(r"[a-z0-9]+")


class FakeEmbedder:
    """Hashed bag-of-words vectors of unit length. Counts `calls` and the texts it was given."""

    def __init__(self, dimensions: int = 256) -> None:
        self._dimensions = dimensions
        self.calls: list[list[str]] = []

    @property
    def identity(self) -> str:
        return f"fake-bow:d{self._dimensions}"

    def embed(self, texts: Sequence[str]) -> list[Vector]:
        self.calls.append(list(texts))
        return [self._vector(text) for text in texts]

    def _vector(self, text: str) -> Vector:
        values = [0.0] * self._dimensions
        for word in _WORD.findall(text.lower()):
            digest = hashlib.sha256(word.encode("utf-8")).digest()
            index = int.from_bytes(digest[:4], "big") % self._dimensions
            values[index] += 1.0 if digest[4] % 2 == 0 else -1.0
        norm = math.sqrt(sum(v * v for v in values))
        if norm == 0.0:
            return tuple(values)
        return tuple(round(v / norm, 6) for v in values)


class FakeEntityExtractor:
    """Finds the given `phrase -> label` entries (case-sensitive, whole words) in each text."""

    def __init__(self, known: Mapping[str, str]) -> None:
        self._patterns = [
            (re.compile(rf"(?<!\w){re.escape(phrase)}(?!\w)"), phrase, label)
            for phrase, label in known.items()
        ]
        self._known = dict(known)
        self.calls: list[list[str]] = []

    @property
    def identity(self) -> str:
        pairs = ",".join(f"{p}={label}" for p, label in sorted(self._known.items()))
        return f"fake-ner:{pairs}"

    def extract(self, texts: Sequence[str]) -> list[tuple[Entity, ...]]:
        self.calls.append(list(texts))
        return [self._find(text) for text in texts]

    def _find(self, text: str) -> tuple[Entity, ...]:
        hits: list[tuple[int, Entity]] = []
        for pattern, phrase, label in self._patterns:
            match = pattern.search(text)
            if match:
                hits.append((match.start(), Entity(phrase, label)))
        return tuple(entity for _, entity in sorted(hits, key=lambda hit: hit[0]))
