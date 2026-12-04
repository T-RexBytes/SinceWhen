"""The real local models give deterministic outputs on fixtures (T-M1-10, TRD §1.1, §15).

These load the pinned embedding model from the local model cache and the installed spaCy
model. They never download: CI runs `python -m pipeline.local_models download` in a step of its
own first (and sets SINCEWHEN_REQUIRE_MODELS=1, so a missing model fails the run instead of
skipping). Locally, run that command once; without it these tests are skipped.

Outputs are rounded and compared with a tolerance (vectors 1e-4, similarities 2e-3), because
floating point differs slightly between CPUs; entities are compared exactly.
"""

import json
import math
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from pipeline.config import ModelsConfig, load_config
from pipeline.errors import ConfigError
from pipeline.local_models import (
    CachedEmbedder,
    CachedEntityExtractor,
    DiskCache,
    Entity,
    SentenceTransformerEmbedder,
    SpacyEntityExtractor,
    Vector,
    cosine,
    model_cache_dir,
)

pytestmark = pytest.mark.local_models

FIXTURES = Path(__file__).resolve().parent.parent / "fixtures" / "local_models"
VECTOR_TOLERANCE = 1e-4
SIMILARITY_TOLERANCE = 2e-3


@pytest.fixture(scope="module")
def models() -> ModelsConfig:
    return load_config().models


@pytest.fixture(scope="module")
def items() -> list[dict[str, str]]:
    loaded: list[dict[str, str]] = json.loads((FIXTURES / "texts.json").read_text("utf-8"))["items"]
    return loaded


@pytest.fixture(scope="module")
def golden() -> dict[str, Any]:
    loaded: dict[str, Any] = json.loads((FIXTURES / "golden.json").read_text("utf-8"))
    return loaded


@pytest.fixture(scope="module")
def embedder(models: ModelsConfig) -> Iterator[SentenceTransformerEmbedder]:
    try:
        yield SentenceTransformerEmbedder(models, model_cache_dir())
    except ConfigError as exc:
        if os.environ.get("SINCEWHEN_REQUIRE_MODELS") == "1":
            pytest.fail(f"models are required but missing: {exc}")
        pytest.skip(str(exc))


@pytest.fixture(scope="module")
def extractor(models: ModelsConfig) -> SpacyEntityExtractor:
    return SpacyEntityExtractor(models)


@pytest.fixture(scope="module")
def texts(items: list[dict[str, str]]) -> list[str]:
    return [item["text"] for item in items]


@pytest.fixture(scope="module")
def vectors(embedder: SentenceTransformerEmbedder, texts: list[str]) -> list[Vector]:
    return embedder.embed(texts)


def _norm(vector: Vector) -> float:
    return math.sqrt(sum(x * x for x in vector))


def test_golden_matches_the_pinned_models(models: ModelsConfig, golden: dict[str, Any]) -> None:
    assert golden["embedding_model"] == f"{models.embedding.model}@{models.embedding.revision}"
    assert golden["entity_model"] == f"{models.entities.model}=={models.entities.version}"


def test_embeddings_match_the_golden_values(
    models: ModelsConfig, vectors: list[Vector], golden: dict[str, Any]
) -> None:
    assert len(vectors) == len(golden["vector_head"])
    for vector, head in zip(vectors, golden["vector_head"], strict=True):
        assert len(vector) == models.embedding.dimensions
        assert vector[: len(head)] == pytest.approx(head, abs=VECTOR_TOLERANCE)


def test_embeddings_are_normalised_and_rounded(models: ModelsConfig, vectors: list[Vector]) -> None:
    for vector in vectors:
        assert _norm(vector) == pytest.approx(1.0, abs=1e-4)
        assert all(round(x, models.embedding.decimals) == x for x in vector)


def test_similarities_match_the_golden_values(
    vectors: list[Vector], golden: dict[str, Any]
) -> None:
    for i, row in enumerate(golden["similarity"]):
        got = [cosine(vectors[i], other) for other in vectors]
        assert got == pytest.approx(row, abs=SIMILARITY_TOLERANCE), golden["ids"][i]


def test_same_event_is_closer_than_related_which_is_closer_than_unrelated(
    vectors: list[Vector], items: list[dict[str, str]]
) -> None:
    def pair_similarities(group_a: str, group_b: str) -> list[float]:
        return [
            cosine(vectors[i], vectors[j])
            for i, a in enumerate(items)
            for j, b in enumerate(items)
            if i < j and {a["group"], b["group"]} == {group_a, group_b} and a != b
        ]

    same_event = pair_similarities("release", "release")
    related = pair_similarities("release", "lawsuit")
    unrelated = pair_similarities("release", "unrelated")
    assert min(same_event) > max(related) > 0.4
    assert max(unrelated) < min(related)


def test_embedding_is_repeatable(embedder: SentenceTransformerEmbedder, texts: list[str]) -> None:
    assert embedder.embed(texts) == embedder.embed(texts)


def test_embedding_does_not_depend_on_batching(
    embedder: SentenceTransformerEmbedder, texts: list[str], vectors: list[Vector]
) -> None:
    alone = [embedder.embed([text])[0] for text in texts]
    for single, together in zip(alone, vectors, strict=True):
        assert cosine(single, together) == pytest.approx(1.0, abs=1e-5)
        assert single == pytest.approx(together, abs=VECTOR_TOLERANCE)


def test_embedding_nothing(embedder: SentenceTransformerEmbedder) -> None:
    assert embedder.embed([]) == []


def test_wrong_dimension_in_models_yaml_is_rejected(models: ModelsConfig, embedder: object) -> None:
    del embedder  # only to skip when the model is not downloaded
    wrong = models.model_copy(
        update={"embedding": models.embedding.model_copy(update={"dimensions": 768})}
    )
    with pytest.raises(ConfigError, match=r"embedding\.dimensions is 768.*384"):
        SentenceTransformerEmbedder(wrong, model_cache_dir())


def test_entities_match_the_golden_values(
    extractor: SpacyEntityExtractor, texts: list[str], golden: dict[str, Any]
) -> None:
    got = [[[e.text, e.label] for e in entities] for entities in extractor.extract(texts)]
    assert got == golden["entities"]


def test_entities_are_repeatable_and_batch_independent(
    extractor: SpacyEntityExtractor, texts: list[str]
) -> None:
    together = extractor.extract(texts)
    assert extractor.extract(texts) == together
    assert [extractor.extract([text])[0] for text in texts] == together


def test_entities_keep_only_configured_labels_in_order_without_duplicates(
    models: ModelsConfig, extractor: SpacyEntityExtractor
) -> None:
    (entities,) = extractor.extract(
        ["Apple said on Monday that Tim Cook will visit Mumbai. Apple will pay $5 billion."]
    )
    assert entities == (
        Entity("Apple", "ORG"),
        Entity("Tim Cook", "PERSON"),
        Entity("Mumbai", "GPE"),
    )
    assert {e.label for e in entities} <= set(models.entities.labels)


def test_real_models_reuse_cached_results(
    embedder: SentenceTransformerEmbedder,
    extractor: SpacyEntityExtractor,
    texts: list[str],
    tmp_path: Path,
) -> None:
    first_embeddings = CachedEmbedder(embedder, DiskCache(tmp_path, namespace="embeddings"))
    first_entities = CachedEntityExtractor(extractor, DiskCache(tmp_path, namespace="entities"))
    expected_vectors = first_embeddings.embed(texts)
    expected_entities = first_entities.extract(texts)
    assert first_embeddings.stats.misses == len(texts)

    # A fresh process would build new wrappers over the same directory; the models must not run.
    class MustNotRun:
        identity = embedder.identity

        def embed(self, texts: object) -> list[Vector]:
            raise AssertionError("embedded again instead of using the cache")

    class MustNotExtract:
        identity = extractor.identity

        def extract(self, texts: object) -> list[tuple[Entity, ...]]:
            raise AssertionError("extracted again instead of using the cache")

    second_embeddings = CachedEmbedder(MustNotRun(), DiskCache(tmp_path, namespace="embeddings"))
    second_entities = CachedEntityExtractor(
        MustNotExtract(), DiskCache(tmp_path, namespace="entities")
    )
    assert second_embeddings.embed(texts) == expected_vectors
    assert second_entities.extract(texts) == expected_entities
    assert second_embeddings.stats.hits == len(texts)
