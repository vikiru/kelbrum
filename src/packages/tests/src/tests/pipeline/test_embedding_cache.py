from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
import pytest
from numpy.typing import NDArray

from features.config import EmbeddingModel, EmbeddingSource, FeatureConfig
from pipeline import embedding_cache
from pipeline.embedding_cache import prepare_embedding_cache


@pytest.fixture
def encoded_batches(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    batches: list[tuple[str, ...]] = []

    def encode(texts: Sequence[str], **_options: object) -> NDArray[np.float32]:
        batches.append(tuple(texts))
        return np.asarray([(len(text), 1.0) for text in texts], dtype=np.float32)

    monkeypatch.setattr(embedding_cache, 'encode_synopsis_embeddings', encode)
    return batches


@pytest.fixture
def cache_embeddings(tmp_path: Path) -> Callable[[Sequence[str], Sequence[int]], NDArray[np.float32]]:
    config = FeatureConfig(embedding=EmbeddingModel(source=EmbeddingSource.REMOTE, identifier='fixture-model'))

    def load(texts: Sequence[str], ids: Sequence[int]) -> NDArray[np.float32]:
        values = prepare_embedding_cache(
            texts,
            ids,
            config=config,
            cache_path=tmp_path / 'embeddings.npy',
            source_artifact_sha256=None,
        )
        assert values is not None
        return values

    return load


def test_embedding_cache_reuses_and_realigns_unchanged_rows(
    cache_embeddings: Callable[[Sequence[str], Sequence[int]], NDArray[np.float32]],
    encoded_batches: list[tuple[str, ...]],
) -> None:
    original = cache_embeddings(('forest', 'sea'), (10, 20))

    np.testing.assert_array_equal(cache_embeddings(('forest', 'sea'), (10, 20)), original)
    np.testing.assert_array_equal(cache_embeddings(('sea', 'forest'), (20, 10)), original[::-1])
    assert encoded_batches == [('forest', 'sea')]

    changed = cache_embeddings(('ocean', 'forest'), (20, 10))
    np.testing.assert_array_equal(changed[1], original[0])
    assert changed[0, 0] == len('ocean')
    assert encoded_batches == [('forest', 'sea'), ('ocean',)]


def test_embedding_cache_rebuilds_unreadable_array(
    tmp_path: Path,
    cache_embeddings: Callable[[Sequence[str], Sequence[int]], NDArray[np.float32]],
    encoded_batches: list[tuple[str, ...]],
) -> None:
    original = cache_embeddings(('forest',), (10,))
    (tmp_path / 'embeddings.npy').write_bytes(b'unreadable array')

    np.testing.assert_array_equal(cache_embeddings(('forest',), (10,)), original)
    np.testing.assert_array_equal(cache_embeddings(('forest',), (10,)), original)
    assert encoded_batches == [('forest',), ('forest',)]
