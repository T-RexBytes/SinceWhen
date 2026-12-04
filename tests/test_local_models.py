"""Fakes, caching and wiring of the local models; no real model is loaded (T-M1-10).

The real models are exercised in `test_local_models_real.py`.
"""

import math
from pathlib import Path

import pytest

from pipeline.config import ModelsConfig, load_config
from pipeline.errors import ConfigError
from pipeline.local_models import (
    MODEL_CACHE_ENV,
    CachedEmbedder,
    CachedEntityExtractor,
    DiskCache,
    Entity,
    MemoryCache,
    SentenceTransformerEmbedder,
    SpacyEntityExtractor,
    cosine,
    model_cache_dir,
)
from pipeline.local_models import __main__ as cli
from pipeline.local_models.cache import cache_key
from pipeline.local_models.fakes import FakeEmbedder, FakeEntityExtractor

RELEASE_A = "OpenAI releases GPT-5 with a larger context window"
RELEASE_B = "OpenAI launches GPT-5 with a larger context window"
FLOOD = "Heavy rain floods Mumbai railway lines"


@pytest.fixture(scope="module")
def models() -> ModelsConfig:
    return load_config().models


# ---- cosine -----------------------------------------------------------------------------------


def test_cosine_of_identical_and_opposite_vectors() -> None:
    assert cosine((1.0, 0.0), (1.0, 0.0)) == pytest.approx(1.0)
    assert cosine((1.0, 0.0), (-1.0, 0.0)) == pytest.approx(-1.0)
    assert cosine((1.0, 0.0), (0.0, 1.0)) == pytest.approx(0.0)


def test_cosine_ignores_length() -> None:
    assert cosine((3.0, 4.0), (6.0, 8.0)) == pytest.approx(1.0)


def test_cosine_with_a_zero_vector_is_zero() -> None:
    assert cosine((0.0, 0.0), (1.0, 2.0)) == 0.0


def test_cosine_rejects_different_lengths() -> None:
    with pytest.raises(ValueError, match="differ in length"):
        cosine((1.0,), (1.0, 2.0))


# ---- fakes ------------------------------------------------------------------------------------


def test_fake_embedder_is_deterministic_and_unit_length() -> None:
    first = FakeEmbedder().embed([RELEASE_A, FLOOD])
    second = FakeEmbedder().embed([RELEASE_A, FLOOD])
    assert first == second
    for vector in first:
        assert len(vector) == 256
        assert math.sqrt(sum(x * x for x in vector)) == pytest.approx(1.0, abs=1e-5)


def test_fake_embedder_similarity_follows_shared_words() -> None:
    a, b, c = FakeEmbedder().embed([RELEASE_A, RELEASE_B, FLOOD])
    assert cosine(a, b) > 0.7
    assert cosine(a, c) < 0.3


def test_fake_embedder_text_without_words_is_a_zero_vector() -> None:
    (vector,) = FakeEmbedder(dimensions=8).embed(["!!!"])
    assert vector == (0.0,) * 8


def test_fake_entity_extractor_finds_whole_phrases_in_order() -> None:
    extractor = FakeEntityExtractor({"GPT-5": "PRODUCT", "OpenAI": "ORG", "Open": "ORG"})
    (entities,) = extractor.extract(["GPT-5 is made by OpenAI. GPT-5 again."])
    assert entities == (Entity("GPT-5", "PRODUCT"), Entity("OpenAI", "ORG"))


def test_fake_entity_extractor_identity_depends_on_what_it_knows() -> None:
    assert FakeEntityExtractor({"A": "ORG"}).identity != FakeEntityExtractor({"B": "ORG"}).identity


# ---- embedding cache --------------------------------------------------------------------------


def test_embedder_cache_computes_each_text_once() -> None:
    inner = FakeEmbedder()
    cached = CachedEmbedder(inner, MemoryCache())

    first = cached.embed([RELEASE_A, FLOOD])
    second = cached.embed([FLOOD, RELEASE_A])

    assert second == [first[1], first[0]]
    assert inner.calls == [[RELEASE_A, FLOOD]]
    assert (cached.stats.hits, cached.stats.misses) == (2, 2)


def test_embedder_cache_embeds_only_the_missing_texts() -> None:
    inner = FakeEmbedder()
    cached = CachedEmbedder(inner, MemoryCache())
    cached.embed([RELEASE_A])
    cached.embed([RELEASE_A, FLOOD, FLOOD])

    assert inner.calls == [[RELEASE_A], [FLOOD]]
    assert (cached.stats.hits, cached.stats.misses) == (2, 2)


def test_embedder_cache_matches_uncached_results() -> None:
    texts = [RELEASE_A, RELEASE_B, FLOOD, RELEASE_A]
    assert CachedEmbedder(FakeEmbedder(), MemoryCache()).embed(texts) == FakeEmbedder().embed(texts)


def test_embedder_cache_with_no_texts() -> None:
    inner = FakeEmbedder()
    assert CachedEmbedder(inner, MemoryCache()).embed([]) == []
    assert inner.calls == []


def test_embedder_cache_is_invalidated_by_a_different_model() -> None:
    cache = MemoryCache()
    CachedEmbedder(FakeEmbedder(dimensions=64), cache).embed([RELEASE_A])
    other = FakeEmbedder(dimensions=32)
    cached = CachedEmbedder(other, cache)

    (vector,) = cached.embed([RELEASE_A])

    assert len(vector) == 32
    assert cached.stats.misses == 1
    assert len(cache) == 2


def test_embedder_cache_is_invalidated_by_changed_text() -> None:
    inner = FakeEmbedder()
    cached = CachedEmbedder(inner, MemoryCache())
    cached.embed([RELEASE_A])
    cached.embed([RELEASE_A + " today"])
    assert inner.calls == [[RELEASE_A], [RELEASE_A + " today"]]


def test_embedder_cache_survives_a_new_process_via_disk(tmp_path: Path) -> None:
    first = CachedEmbedder(FakeEmbedder(), DiskCache(tmp_path, namespace="embeddings"))
    expected = first.embed([RELEASE_A, FLOOD])

    inner = FakeEmbedder()
    second = CachedEmbedder(inner, DiskCache(tmp_path, namespace="embeddings"))

    assert second.embed([RELEASE_A, FLOOD]) == expected
    assert inner.calls == []
    assert (second.stats.hits, second.stats.misses) == (2, 0)


@pytest.mark.parametrize(
    "garbage",
    ["not json", "{}", '["a"]', "[true]", "[1, null]", ""],
)
def test_embedder_cache_recomputes_an_unreadable_entry(tmp_path: Path, garbage: str) -> None:
    disk = DiskCache(tmp_path, namespace="embeddings")
    inner = FakeEmbedder()
    disk.put(cache_key(inner.identity, RELEASE_A), garbage)
    cached = CachedEmbedder(inner, disk)

    assert cached.embed([RELEASE_A]) == FakeEmbedder().embed([RELEASE_A])
    assert cached.stats.misses == 1
    # The bad entry was replaced by a good one.
    assert CachedEmbedder(FakeEmbedder(), disk).embed([RELEASE_A]) == inner.embed([RELEASE_A])


def test_embedder_cache_rejects_an_inner_embedder_that_drops_texts() -> None:
    class Dropping(FakeEmbedder):
        def embed(self, texts):  # type: ignore[no-untyped-def]
            return super().embed(texts)[:-1]

    with pytest.raises(ValueError, match="different number"):
        CachedEmbedder(Dropping(), MemoryCache()).embed([RELEASE_A, FLOOD])


# ---- entity cache -----------------------------------------------------------------------------

KNOWN = {"OpenAI": "ORG", "Mumbai": "GPE"}


def test_entity_cache_extracts_each_text_once() -> None:
    inner = FakeEntityExtractor(KNOWN)
    cached = CachedEntityExtractor(inner, MemoryCache())

    first = cached.extract([RELEASE_A, FLOOD])
    second = cached.extract([FLOOD, RELEASE_A, FLOOD])

    assert first == [(Entity("OpenAI", "ORG"),), (Entity("Mumbai", "GPE"),)]
    assert second == [first[1], first[0], first[1]]
    assert inner.calls == [[RELEASE_A, FLOOD]]
    assert (cached.stats.hits, cached.stats.misses) == (3, 2)


def test_entity_cache_keeps_texts_without_entities() -> None:
    inner = FakeEntityExtractor(KNOWN)
    cached = CachedEntityExtractor(inner, MemoryCache())
    assert cached.extract(["nothing here"]) == [()]
    assert cached.extract(["nothing here"]) == [()]
    assert len(inner.calls) == 1


def test_entity_cache_is_invalidated_by_a_different_model() -> None:
    cache = MemoryCache()
    CachedEntityExtractor(FakeEntityExtractor(KNOWN), cache).extract([RELEASE_A])
    other = CachedEntityExtractor(FakeEntityExtractor({"GPT-5": "PRODUCT"}), cache)
    assert other.extract([RELEASE_A]) == [(Entity("GPT-5", "PRODUCT"),)]
    assert other.stats.misses == 1


def test_entity_cache_survives_a_new_process_via_disk(tmp_path: Path) -> None:
    CachedEntityExtractor(
        FakeEntityExtractor(KNOWN), DiskCache(tmp_path, namespace="entities")
    ).extract([RELEASE_A])

    inner = FakeEntityExtractor(KNOWN)
    second = CachedEntityExtractor(inner, DiskCache(tmp_path, namespace="entities"))

    assert second.extract([RELEASE_A]) == [(Entity("OpenAI", "ORG"),)]
    assert inner.calls == []


@pytest.mark.parametrize(
    "garbage",
    ["not json", "{}", '[["OpenAI"]]', '[["OpenAI", 1]]', '["OpenAI"]'],
)
def test_entity_cache_recomputes_an_unreadable_entry(tmp_path: Path, garbage: str) -> None:
    disk = DiskCache(tmp_path, namespace="entities")
    inner = FakeEntityExtractor(KNOWN)
    disk.put(cache_key(inner.identity, RELEASE_A), garbage)
    cached = CachedEntityExtractor(inner, disk)

    assert cached.extract([RELEASE_A]) == [(Entity("OpenAI", "ORG"),)]
    assert cached.stats.misses == 1


def test_entity_cache_rejects_an_inner_extractor_that_drops_texts() -> None:
    class Dropping(FakeEntityExtractor):
        def extract(self, texts):  # type: ignore[no-untyped-def]
            return super().extract(texts)[:-1]

    with pytest.raises(ValueError, match="different number"):
        CachedEntityExtractor(Dropping(KNOWN), MemoryCache()).extract([RELEASE_A, FLOOD])


# ---- disk cache -------------------------------------------------------------------------------


def test_disk_cache_round_trip_and_miss(tmp_path: Path) -> None:
    disk = DiskCache(tmp_path, namespace="x")
    key = cache_key("model", "text")
    assert disk.get(key) is None
    assert len(disk) == 0
    disk.put(key, '{"a":"é"}')
    assert disk.get(key) == '{"a":"é"}'
    assert len(disk) == 1
    assert list((tmp_path / "x").rglob("*.tmp")) == []


def test_disk_cache_namespaces_are_separate(tmp_path: Path) -> None:
    key = cache_key("model", "text")
    DiskCache(tmp_path, namespace="a").put(key, "1")
    assert DiskCache(tmp_path, namespace="b").get(key) is None


def test_disk_cache_unreadable_file_is_a_miss(tmp_path: Path) -> None:
    disk = DiskCache(tmp_path, namespace="x")
    key = cache_key("model", "text")
    disk.put(key, "ok")
    disk._path(key).write_bytes(b"\xff\xfe")
    assert disk.get(key) is None


def test_disk_cache_that_cannot_be_written_does_not_fail(tmp_path: Path) -> None:
    blocker = tmp_path / "blocked"
    blocker.write_text("a file where a folder is needed", encoding="utf-8")
    disk = DiskCache(blocker, namespace="x")
    disk.put(cache_key("m", "t"), "value")
    assert disk.get(cache_key("m", "t")) is None


def test_disk_cache_removes_its_temporary_file_when_the_write_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def failing_replace(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr("pipeline.local_models.cache.os.replace", failing_replace)
    disk = DiskCache(tmp_path, namespace="x")
    disk.put(cache_key("m", "t"), "value")
    assert list((tmp_path / "x").rglob("*.tmp")) == []
    assert disk.get(cache_key("m", "t")) is None


def test_cache_key_depends_on_model_and_text() -> None:
    assert cache_key("m", "a") == cache_key("m", "a")
    assert len({cache_key("m", "a"), cache_key("m", "b"), cache_key("n", "a")}) == 3
    # The separator stops ("ab", "c") colliding with ("a", "bc").
    assert cache_key("ab", "c") != cache_key("a", "bc")


# ---- model cache location, loading failures, command line -------------------------------------


def test_model_cache_dir_default_and_override(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv(MODEL_CACHE_ENV, raising=False)
    assert model_cache_dir().parts[-2:] == (".cache", "models")
    monkeypatch.setenv(MODEL_CACHE_ENV, str(tmp_path))
    assert model_cache_dir() == tmp_path


def test_embedding_model_missing_from_the_cache_is_a_clear_error(
    models: ModelsConfig, tmp_path: Path
) -> None:
    with pytest.raises(ConfigError, match=r"not in the model cache.*local_models download"):
        SentenceTransformerEmbedder(models, tmp_path)


def test_spacy_model_version_must_match_models_yaml(models: ModelsConfig) -> None:
    wrong = models.model_copy(
        update={"entities": models.entities.model_copy(update={"version": "3.7.0"})}
    )
    with pytest.raises(ConfigError, match=r"entities\.version is 3\.7\.0"):
        SpacyEntityExtractor(wrong)


def test_spacy_model_not_installed_is_a_clear_error(models: ModelsConfig) -> None:
    missing = models.model_copy(
        update={"entities": models.entities.model_copy(update={"model": "en_core_web_xx"})}
    )
    with pytest.raises(ConfigError, match=r"not installed.*uv sync"):
        SpacyEntityExtractor(missing)


def test_cli_check_reports_a_missing_model(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["check", "--cache-dir", str(tmp_path)]) == 1
    assert "not in the model cache" in capsys.readouterr().out


def test_cli_download_then_check(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    downloaded: list[Path] = []
    monkeypatch.setattr(
        cli, "download_embedding_model", lambda _config, cache_dir: downloaded.append(cache_dir)
    )
    monkeypatch.setattr(cli, "SentenceTransformerEmbedder", lambda _config, _dir: FakeEmbedder())
    monkeypatch.setattr(cli, "SpacyEntityExtractor", lambda _config: FakeEntityExtractor({}))

    assert cli.main(["download", "--cache-dir", str(tmp_path)]) == 0

    assert downloaded == [tmp_path]
    out = capsys.readouterr().out
    assert "embedding: fake-bow" in out
    assert "entities:  fake-ner" in out


def test_cli_uses_the_default_cache_dir(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(MODEL_CACHE_ENV, str(tmp_path))
    seen: list[Path] = []

    def fake_embedder(_config: ModelsConfig, cache_dir: Path) -> FakeEmbedder:
        seen.append(cache_dir)
        return FakeEmbedder()

    monkeypatch.setattr(cli, "SentenceTransformerEmbedder", fake_embedder)
    monkeypatch.setattr(cli, "SpacyEntityExtractor", lambda _config: FakeEntityExtractor({}))

    assert cli.main(["check"]) == 0
    assert seen == [tmp_path]
    capsys.readouterr()
