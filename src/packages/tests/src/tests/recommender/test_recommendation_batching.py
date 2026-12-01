from collections.abc import Mapping, Sequence

import numpy as np
import polars as pl
import pytest
from numpy.typing import NDArray

from features.blocks import FeatureBundle
from recommender import retrieval
from recommender.contracts import RawRecommendation, RecommendationItem
from recommender.inputs import RecommenderInputs
from recommender.paths import RetrievalPath, SynopsisPathIndex
from recommender.pipeline import Recommender
from recommender.plan import RecommenderPlan
from recommender.ranking import ScoredCandidate
from recommender.retrieval import RetrievalBatch
from recommender.surfacing import SurfacingPolicy


def test_recommend_batch_preserves_embedding_scores_across_cosine_paths(monkeypatch: pytest.MonkeyPatch) -> None:
    anime_ids = np.asarray([1, 2, 3], dtype=np.int64)
    frame = pl.DataFrame(
        {
            'mal_id': anime_ids,
            'title': ['Source', 'Closer match', 'Weaker match'],
            'genres': [['Comedy']] * 3,
            'themes': [[], [], []],
            'demographics': [[], [], []],
            'rating_class': ['PG'] * 3,
            'manual_tags': [[], [], []],
            'synopsis_features': ['Comedy.'] * 3,
        }
    )
    embeddings = np.asarray([[1, 0], [0.96, 0.28], [0.8, 0.6]], dtype=np.float32)
    used_precomputed_cosines: list[bool] = []
    observed_cosines: list[dict[tuple[int, int], float]] = []

    def recommend() -> tuple[RecommendationItem, ...]:
        recommender = Recommender(
            RecommenderInputs(frame, FeatureBundle(anime_ids, ()), synopsis_embedding_matrix=embeddings),
            RecommenderPlan(retrieval_paths=('embedding',), scoring_paths=('embedding',)),
        )
        retrieve = recommender._retrieval.retrieve
        post_ranking = recommender._apply_metadata_post_ranking

        def capture_retrieval(
            source_indices: Sequence[int],
            *,
            ineligible_ids_by_source: Sequence[frozenset[int]] | None = None,
            ineligible_masks_by_source: Sequence[NDArray[np.bool_] | None] | None = None,
        ) -> RetrievalBatch:
            batch = retrieve(
                source_indices,
                ineligible_ids_by_source=ineligible_ids_by_source,
                ineligible_masks_by_source=ineligible_masks_by_source,
            )
            used_precomputed_cosines.append(batch.embedding_cosines is not None)
            return batch

        def capture_post_ranking(source_id: int, candidates: Sequence[ScoredCandidate]) -> tuple[ScoredCandidate, ...]:
            observed_cosines.append(dict(recommender._pairwise_dense_cosine_cache))
            return post_ranking(source_id, candidates)

        monkeypatch.setattr(recommender._retrieval, 'retrieve', capture_retrieval)
        monkeypatch.setattr(recommender, '_apply_metadata_post_ranking', capture_post_ranking)
        return recommender.recommend_batch((1,), limit=2)[1]

    precomputed = recommend()
    monkeypatch.setattr(retrieval, 'MAX_FULL_MATRIX_SCORE_BYTES', 0)
    on_demand = recommend()

    assert [item.anime_id for item in precomputed] == [2, 3]
    assert [item.anime_id for item in on_demand] == [2, 3]
    assert [item.score for item in on_demand] == pytest.approx([item.score for item in precomputed])
    assert used_precomputed_cosines == [True, False]
    assert len(observed_cosines) == 2
    for cosines in observed_cosines:
        assert cosines == pytest.approx({(1, 2): 0.96, (1, 3): 0.8})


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


def test_embedding_hubness_penalty_agrees_across_retrieval_modes() -> None:
    anime_ids = tuple(range(1, 65))
    # The eight identical hubs exceed the catalogue's 75th-percentile mean cosine.
    embeddings = np.asarray([[1, 0]] * 8 + [[0, 1]] * 28 + [[0, -1]] * 28, dtype=np.float32)
    index = SynopsisPathIndex(anime_ids, texts=('a',) * len(anime_ids))
    index.fit_embedding_matrix(embeddings)

    direct = index.rank(RetrievalPath.EMBEDDING, 0, limit=5)
    batched = index.rank_many(RetrievalPath.EMBEDDING, (0,), limit=5)[0]
    streaming = index.rank_many_streaming(RetrievalPath.EMBEDDING, (0,), limit=5, candidate_batch_size=9)[0]
    block_scores = index.dense_similarity_block(RetrievalPath.EMBEDDING, (0,))[0]
    pairwise_scores = index.pairwise_dense_similarities(RetrievalPath.EMBEDDING, 0, range(len(anime_ids)))

    assert direct[0][0] == 2
    assert 0.0 < direct[0][1] < float(embeddings[0] @ embeddings[1])
    assert tuple(anime_id for anime_id, _ in batched) == tuple(anime_id for anime_id, _ in direct)
    assert tuple(score for _, score in batched) == pytest.approx(tuple(score for _, score in direct))
    assert tuple(anime_id for anime_id, _ in streaming) == tuple(anime_id for anime_id, _ in direct)
    assert tuple(score for _, score in streaming) == pytest.approx(tuple(score for _, score in direct))
    assert pairwise_scores == pytest.approx(np.maximum(block_scores, 0.0))
    for anime_id, score in direct:
        row = anime_ids.index(anime_id)
        assert score == pytest.approx(float(block_scores[row]))
