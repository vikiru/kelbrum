"""Unit tests for the low-recall dense fallback in Recommender._present_raw_items."""

from types import SimpleNamespace

import numpy as np
import polars as pl
import pytest

from features.blocks import FeatureBundle
from recommender.inputs import RecommenderInputs
from recommender.pipeline import LOW_RECALL_FALLBACK_TRIGGER, Recommender
from recommender.plan import RecommenderPlan
from recommender.surfacing import RawRecommendation, SurfacingPolicy


def _build_minimal_recommender(
    *,
    anime_ids: tuple[int, ...],
    genres: tuple[tuple[str, ...], ...],
    ratings: tuple[str, ...],
    demographics: tuple[tuple[str, ...], ...],
    ineligible_ids_by_profile: dict[tuple[str, tuple[str, ...]], frozenset[int]],
    cosine_row: np.ndarray,
    source_anime_id: int,
    franchise_id_by_id: dict[int, int] | None = None,
    exclusions_by_id: dict[int, frozenset[int]] | None = None,
    story_line_entrypoint_by_id: dict[int, int] | None = None,
) -> Recommender:
    rec = object.__new__(Recommender)
    rec._surfacing_policy = SurfacingPolicy(maximum_results=20, max_per_franchise=2)
    rec.__dict__['_catalogue_state'] = SimpleNamespace(
        anime_ids=anime_ids,
        index_by_id={aid: idx for idx, aid in enumerate(anime_ids)},
        genres=genres,
        ratings=ratings,
        demographics=demographics,
        ineligible_ids_by_profile=ineligible_ids_by_profile,
    )
    rec.__dict__['_relationship_index'] = SimpleNamespace(
        franchise_by_id={},
        franchise_id_by_id=franchise_id_by_id or {},
        exclusions_by_id=exclusions_by_id or {},
        story_line_entrypoint_by_id=story_line_entrypoint_by_id or {},
    )
    rec._source_dense_cosine_rows = {source_anime_id: cosine_row}
    return rec


def test_low_recall_fallback_recovers_same_genre_and_enforces_guards() -> None:
    anime_ids = (1, 2, 3, 4, 5, 6, 7)
    genres = (
        ('comedy',),
        ('comedy', 'slice_of_life'),  # eligible same-genre match
        ('action',),  # rejected: zero shared genres
        ('comedy',),  # rejected: ineligible profile (e.g. R-rated vs G)
        ('comedy',),  # rejected: same franchise as anchor
        ('comedy',),  # rejected: below min cosine (0.45)
        ('comedy',),  # rejected: same_story_exclusion
    )
    ratings = ('G - All Ages',) * 7
    demographics = ((),) * 7
    cosine_row = np.array([1.0, 0.72, 0.88, 0.85, 0.80, 0.40, 0.78], dtype=np.float32)

    rec = _build_minimal_recommender(
        anime_ids=anime_ids,
        genres=genres,
        ratings=ratings,
        demographics=demographics,
        ineligible_ids_by_profile={('G - All Ages', ()): frozenset({4})},
        cosine_row=cosine_row,
        source_anime_id=1,
        franchise_id_by_id={1: 100, 5: 100},
        exclusions_by_id={1: frozenset({7})},
    )

    items = rec._present_raw_items((), limit=20, source_anime_id=1)
    assert [item.anime_id for item in items] == [2]


def test_low_recall_fallback_skips_when_primary_meets_trigger() -> None:
    anime_ids = tuple(range(1, 15))
    genres = (('comedy',),) * len(anime_ids)
    ratings = ('PG-13',) * len(anime_ids)
    demographics = ((),) * len(anime_ids)
    cosine_row = np.full(len(anime_ids), 0.90, dtype=np.float32)

    rec = _build_minimal_recommender(
        anime_ids=anime_ids,
        genres=genres,
        ratings=ratings,
        demographics=demographics,
        ineligible_ids_by_profile={},
        cosine_row=cosine_row,
        source_anime_id=1,
    )

    primary = tuple(
        RawRecommendation(
            anime_id=aid,
            witness_member_id=aid,
            score=0.90 - idx * 0.01,
            retrieval_paths=('embedding',),
            semantic_available=True,
            categorical_available=True,
        )
        for idx, aid in enumerate(range(2, 2 + LOW_RECALL_FALLBACK_TRIGGER))
    )

    items = rec._present_raw_items(primary, limit=20, source_anime_id=1)
    assert len(items) == LOW_RECALL_FALLBACK_TRIGGER
    assert [item.anime_id for item in items] == list(range(2, 2 + LOW_RECALL_FALLBACK_TRIGGER))


@pytest.mark.parametrize(
    ('policy', 'primary_score', 'exclusions_by_id', 'expected_ids'),
    [
        (SurfacingPolicy(maximum_results=1), 0.90, {}, [2]),
        (SurfacingPolicy(minimum_score=0.08), 0.08, {}, [2]),
        (SurfacingPolicy(), 0.90, {2: frozenset({3})}, [2, 4]),
        (SurfacingPolicy(), 0.90, {3: frozenset({2})}, [2, 4]),
    ],
    ids=['result-cap', 'score-floor', 'selected-excludes-fallback', 'fallback-excludes-selected'],
)
def test_low_recall_fallback_respects_display_rules(
    policy: SurfacingPolicy,
    primary_score: float,
    exclusions_by_id: dict[int, frozenset[int]],
    expected_ids: list[int],
) -> None:
    recommender = _build_minimal_recommender(
        anime_ids=(1, 2, 3, 4),
        genres=(('comedy',),) * 4,
        ratings=('PG',) * 4,
        demographics=((),) * 4,
        ineligible_ids_by_profile={},
        cosine_row=np.array([1.0, 0.9, 0.8, 0.7]),
        source_anime_id=1,
        exclusions_by_id=exclusions_by_id,
    )
    recommender._surfacing_policy = policy
    primary = RawRecommendation(
        anime_id=2,
        witness_member_id=2,
        score=primary_score,
        retrieval_paths=('embedding',),
        semantic_available=True,
        categorical_available=True,
    )

    items = recommender._present_raw_items((primary,), limit=20, source_anime_id=1)

    assert [item.anime_id for item in items] == expected_ids
    assert items[0].score == primary_score
    assert all(item.score >= policy.minimum_score for item in items)


def test_recommend_batch_backfills_a_sparse_slate_with_a_dense_match() -> None:
    ids = np.asarray([1, 2, 3], dtype=np.int64)
    frame = pl.DataFrame(
        {
            'mal_id': ids,
            'title': ['Anchor', 'Dense match', 'Unrelated'],
            'genres': [['Comedy'], ['Comedy'], ['Action']],
            'themes': [[], [], []],
            'demographics': [[], [], []],
            'rating_class': ['PG', 'PG', 'PG'],
            'manual_tags': [[], [], []],
            'synopsis_features': ['A comedy.', 'Another comedy.', 'An action story.'],
        }
    )
    embeddings = np.asarray([[1, 0], [0.8, 0.6], [0.9, 0.4]], dtype=np.float32)
    recommender = Recommender(
        RecommenderInputs(frame, FeatureBundle(ids, ()), synopsis_embedding_matrix=embeddings),
        RecommenderPlan(retrieval_paths=('embedding',), scoring_paths=(), scoring_properties=()),
    )

    items = recommender.recommend_batch((1,), limit=2)[1]

    assert [item.anime_id for item in items] == [2]
    assert items[0].score == pytest.approx(0.40)
