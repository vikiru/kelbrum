from collections.abc import Mapping, Sequence

import numpy as np
import pytest

from recommender.contracts import RawRecommendation
from recommender.paths import RetrievalPath, SynopsisPathIndex
from recommender.pipeline import Recommender
from recommender.surfacing import SurfacingPolicy


def test_recommend_batch_processes_bounded_batches_and_releases_pairwise_cache(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    recommender = object.__new__(Recommender)
    recommender._relationship_index = None
    recommender._surfacing_policy = SurfacingPolicy()
    recommender._pairwise_dense_cosine_cache = {}
    batch_ids: list[tuple[int, ...]] = []
    cache_sizes_at_batch_start: list[int] = []

    def post_rank_batch(source_ids: Sequence[int]) -> Mapping[int, tuple[RawRecommendation, ...]]:
        cache_sizes_at_batch_start.append(len(recommender._pairwise_dense_cosine_cache))
        batch_ids.append(tuple(source_ids))
        recommender._pairwise_dense_cosine_cache[(source_ids[0], source_ids[0])] = 1.0
        return {
            source_id: (
                RawRecommendation(
                    source_id,
                    source_id,
                    1.0,
                    (),
                    semantic_available=True,
                    categorical_available=True,
                ),
            )
            for source_id in source_ids
        }

    monkeypatch.setattr(recommender, '_post_rank_batch', post_rank_batch)

    recommendations = recommender.recommend_batch((1, 2, 3, 4, 5), limit=10, source_batch_size=2)

    assert batch_ids == [(1, 2), (3, 4), (5,)]
    assert cache_sizes_at_batch_start == [0, 0, 0]
    assert {k: tuple(item.anime_id for item in v) for k, v in recommendations.items()} == {
        anime_id: (anime_id,) for anime_id in range(1, 6)
    }
    assert recommender._pairwise_dense_cosine_cache == {(5, 5): 1.0}


def test_recommend_batch_rejects_non_positive_source_batch_size() -> None:
    recommender = object.__new__(Recommender)

    with pytest.raises(ValueError, match='source_batch_size must be positive'):
        recommender.recommend_batch((), limit=10, source_batch_size=0)


def test_embedding_hubness_penalty_is_invariant_across_all_synopsis_paths() -> None:
    anime_ids = (10, 20, 30, 40, 50, 60)
    embeddings = np.asarray(
        [
            [1.0, 0.0, 0.0, 0.0],
            [0.9, 0.4, 0.0, 0.0],
            [0.0, 1.0, 0.0, 0.0],
            [0.0, 0.0, 1.0, 0.0],
            [0.0, 0.0, 0.0, 1.0],
            [0.6, 0.6, 0.4, 0.4],
        ],
        dtype=np.float32,
    )
    index = SynopsisPathIndex(anime_ids, texts=('a',) * len(anime_ids))
    index.fit_embedding_matrix(embeddings)

    direct = index.rank(RetrievalPath.EMBEDDING, 0, limit=5)
    batched = index.rank_many(RetrievalPath.EMBEDDING, (0,), limit=5)[0]
    streaming = index.rank_many_streaming(RetrievalPath.EMBEDDING, (0,), limit=5, candidate_batch_size=2)[0]
    block_scores = index.dense_similarity_block(RetrievalPath.EMBEDDING, (0,))[0]
    pairwise_scores = index.pairwise_dense_similarities(RetrievalPath.EMBEDDING, 0, range(len(anime_ids)))

    assert tuple(anime_id for anime_id, _ in batched) == tuple(anime_id for anime_id, _ in direct)
    assert tuple(score for _, score in batched) == pytest.approx(tuple(score for _, score in direct))
    assert tuple(anime_id for anime_id, _ in streaming) == tuple(anime_id for anime_id, _ in direct)
    assert tuple(score for _, score in streaming) == pytest.approx(tuple(score for _, score in direct))
    assert pairwise_scores == pytest.approx(np.maximum(block_scores, 0.0))
    for anime_id, score in direct:
        row = anime_ids.index(anime_id)
        assert score == pytest.approx(float(block_scores[row]))
