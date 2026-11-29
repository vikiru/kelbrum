"""Verification tests for production plan defaults and baseline rollback parity."""

import numpy as np
import polars as pl
import pytest

from features.blocks import FeatureBundle
from recommender.inputs import RecommenderInputs
from recommender.language_policy import LanguageCompatibilityPolicy
from recommender.pipeline import Recommender
from recommender.plan import RecommenderPlan
from recommender.structure_policy import NarrativeStructurePolicy
from recommender.synopsis_path import SynopsisPathIndex
from recommender.union import RetrievalGroupBudget, RetrievalPath


def test_recommender_plan_defaults_to_production_configuration() -> None:
    plan = RecommenderPlan()
    assert plan.retrieval_paths == ('embedding', 'weighted-v2', 'themes', 'genres', 'tags')
    assert plan.retrieval_group_budget == RetrievalGroupBudget(
        semantic=500, structured=50, neighbourhood=100, affinity=60
    )
    assert plan.gated_synopsis_transfer is True
    assert plan.evidence_qualified_multiplier is True
    assert plan.embedding_gate_low == 0.42
    assert plan.embedding_gate_high == 0.54
    assert plan.pure_tone_contradiction_guard is True
    assert plan.generic_genre_suppression is True
    assert plan.hook_tag_promotion is True
    assert plan.scoring_paths == ('bm25', 'embedding')


def test_bm25_nominates_candidates_without_contributing_to_scoring() -> None:
    frame = pl.DataFrame(
        {
            'mal_id': [1, 2, 3],
            'title': ['One', 'Two', 'Three'],
            'genres': [[], [], []],
            'themes': [[], [], []],
            'demographics': [[], [], []],
            'rating_class': ['PG', 'PG', 'PG'],
            'manual_tags': [[], [], []],
            'synopsis_features': ['forest spirit', 'forest spirit', 'space station'],
        }
    )
    bundle = FeatureBundle(np.asarray([1, 2, 3], dtype=np.int64), ())
    plan = RecommenderPlan(retrieval_paths=(RetrievalPath.BM25,), scoring_paths=())
    recommender = Recommender(RecommenderInputs(frame, bundle), plan)
    index = recommender._retrieval.synopsis

    assert isinstance(index, SynopsisPathIndex)
    assert index.rank(RetrievalPath.BM25, 0, limit=2) == ((2, pytest.approx(1.0)),)
    assert recommender._scoring_config.synopsis_scoring_paths == ()


def test_recommender_plan_c0_b100_rollback_configuration() -> None:
    c0_plan = RecommenderPlan(
        retrieval_group_budget=RetrievalGroupBudget(),
        gated_synopsis_transfer=False,
        evidence_qualified_multiplier=False,
        pure_tone_contradiction_guard=False,
    )
    assert c0_plan.gated_synopsis_transfer is False
    assert c0_plan.evidence_qualified_multiplier is False
    assert c0_plan.pure_tone_contradiction_guard is False
    assert c0_plan.retrieval_group_budget == RetrievalGroupBudget()
    assert c0_plan.identity != RecommenderPlan().identity


def test_recommender_plan_pure_tone_contradiction_guard_toggle() -> None:
    unguarded_plan = RecommenderPlan(pure_tone_contradiction_guard=False)
    assert unguarded_plan.pure_tone_contradiction_guard is False
    assert unguarded_plan.identity != RecommenderPlan().identity


def test_recommender_plan_identity_includes_structure_and_language_policies() -> None:
    default_id = RecommenderPlan().identity
    assert RecommenderPlan(structure_policy=None).identity != default_id
    assert (
        RecommenderPlan(structure_policy=NarrativeStructurePolicy(same_structure_log_boost=0.05)).identity != default_id
    )
    assert RecommenderPlan(language_policy=None).identity != default_id
    assert RecommenderPlan(language_policy=LanguageCompatibilityPolicy(cosine_ramp_high=0.70)).identity != default_id


def test_recommender_plan_validates_paths_and_derives_policy_identity() -> None:
    plan = RecommenderPlan(retrieval_paths=('genres', 'themes'))

    assert plan.retrieval_paths == ('genres', 'themes')
    assert plan.has_path('genres')
    assert not plan.has_path('embedding')
    assert plan.identity == RecommenderPlan(retrieval_paths=('genres', 'themes')).identity
