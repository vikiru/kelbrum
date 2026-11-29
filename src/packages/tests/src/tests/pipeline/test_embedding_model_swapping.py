import pytest

from features.config import EmbeddingModel, EmbeddingSource, FeatureConfig
from features.constants import default_embedding_gate
from pipeline.build import _default_recommender_plan
from recommender.plan import RecommenderPlan
from recommender.scoring import sigmoid_embedding_gate


def test_default_embedding_gate_calibrations() -> None:
    assert default_embedding_gate('sentence-transformers/all-mpnet-base-v2') == (0.42, 0.54)
    assert default_embedding_gate('sentence-transformers/all-MiniLM-L6-v2') == (0.30, 0.375)
    assert default_embedding_gate('BAAI/bge-base-en-v1.5') == (0.6534, 0.7179)
    assert default_embedding_gate(None) == (0.42, 0.54)
    assert default_embedding_gate('unknown-model') == (0.42, 0.54)


def test_recommender_plan_embedding_gate_validation() -> None:
    # Valid plan
    plan = RecommenderPlan(embedding_gate_low=0.30, embedding_gate_high=0.45)
    assert plan.embedding_gate_low == 0.30
    assert plan.embedding_gate_high == 0.45

    # Identity changes when thresholds change
    plan_mpnet = RecommenderPlan(embedding_gate_low=0.42, embedding_gate_high=0.54)
    plan_minilm = RecommenderPlan(embedding_gate_low=0.30, embedding_gate_high=0.375)
    assert plan_mpnet.identity != plan_minilm.identity

    # Rejection of invalid thresholds
    with pytest.raises(ValueError, match='embedding_gate_low must be non-negative and strictly less'):
        RecommenderPlan(embedding_gate_low=0.60, embedding_gate_high=0.40)

    with pytest.raises(ValueError, match='embedding_gate_low must be non-negative and strictly less'):
        RecommenderPlan(embedding_gate_low=0.50, embedding_gate_high=0.50)

    with pytest.raises(ValueError, match='embedding_gate_low must be non-negative and strictly less'):
        RecommenderPlan(embedding_gate_low=-0.1, embedding_gate_high=0.50)


def test_default_recommender_plan_calibrates_from_feature_config() -> None:
    # MPNet feature config
    cfg_mpnet = FeatureConfig(
        embedding=EmbeddingModel(
            source=EmbeddingSource.REMOTE,
            identifier='sentence-transformers/all-mpnet-base-v2',
        )
    )
    plan_mpnet = _default_recommender_plan(cfg_mpnet)
    assert plan_mpnet.embedding_gate_low == 0.42
    assert plan_mpnet.embedding_gate_high == 0.54

    # MiniLM feature config
    cfg_minilm = FeatureConfig(
        embedding=EmbeddingModel(
            source=EmbeddingSource.REMOTE,
            identifier='sentence-transformers/all-MiniLM-L6-v2',
        )
    )
    plan_minilm = _default_recommender_plan(cfg_minilm)
    assert plan_minilm.embedding_gate_low == 0.30
    assert plan_minilm.embedding_gate_high == 0.375

    # BGE feature config
    cfg_bge = FeatureConfig(
        embedding=EmbeddingModel(
            source=EmbeddingSource.REMOTE,
            identifier='BAAI/bge-base-en-v1.5',
        )
    )
    plan_bge = _default_recommender_plan(cfg_bge)
    assert plan_bge.embedding_gate_low == 0.6534
    assert plan_bge.embedding_gate_high == 0.7179


def test_sigmoid_embedding_gate_swapped_cutoffs() -> None:
    low, high = 0.56, 0.68
    center = 0.5 * (low + high)
    slope = 4.0 / (high - low)
    assert sigmoid_embedding_gate(0.50, slope=slope, center=center) < sigmoid_embedding_gate(
        0.62, slope=slope, center=center
    )
    assert sigmoid_embedding_gate(0.62, slope=slope, center=center) == pytest.approx(0.62 * 0.50)
    assert sigmoid_embedding_gate(0.70, slope=slope, center=center) > sigmoid_embedding_gate(
        0.62, slope=slope, center=center
    )
