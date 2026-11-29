"""Synopsis channel fusion and calibrated embedding confidence gating."""

from collections.abc import Mapping, Sequence
from math import exp, isfinite
from typing import Final

import numpy as np

from recommender.union import RetrievalPath

EMBEDDING_GATE_LOW = 0.42
EMBEDDING_GATE_HIGH = 0.54
SIGMOID_GATE_SLOPE = 12.0
SIGMOID_GATE_CENTER = 0.45
SYNOPSIS_FUSION_EPSILON = 0.02
GEOMETRIC_FUSION_WEIGHT = 0.0
ARITHMETIC_FUSION_WEIGHT = 1.0
SYNOPSIS_SCORING_PATHS = (RetrievalPath.BM25.value, RetrievalPath.LSA.value, RetrievalPath.EMBEDDING.value)
DEFAULT_SYNOPSIS_SCORING_PATHS = (RetrievalPath.BM25.value, RetrievalPath.EMBEDDING.value)
DEFAULT_SYNOPSIS_PATH_WEIGHTS: Final[Mapping[str, float]] = {
    RetrievalPath.EMBEDDING: 0.95,
    RetrievalPath.BM25: 0.05,
}
BM25_SCALE_FACTOR: Final[float] = 2.0


def resolve_sigmoid_gate_params(low: float, high: float) -> tuple[float, float]:
    """Return continuous (center, slope) sigmoid gate parameters for a [low, high] calibration window."""
    width = max(1e-6, high - low)
    center = low + 0.25 * width
    slope = 1.44 / width
    return center, slope


def sigmoid_embedding_gate(
    similarity: float,
    slope: float = SIGMOID_GATE_SLOPE,
    center: float = SIGMOID_GATE_CENTER,
) -> float:
    """Attenuate raw dense cosine similarity via a continuous sigmoid confidence curve."""
    if not isfinite(similarity) or similarity <= 0.0:
        return 0.0
    exponent = max(-60.0, min(60.0, -slope * (similarity - center)))
    return (1.0 / (1.0 + exp(exponent))) * similarity


def sigmoid_embedding_gate_array(
    similarities: np.ndarray,
    *,
    slope: float = SIGMOID_GATE_SLOPE,
    center: float = SIGMOID_GATE_CENTER,
) -> np.ndarray:
    """Vectorized sigmoid confidence attenuation for dense cosine similarity arrays."""
    clipped = np.clip(-slope * (similarities - center), -60.0, 60.0)
    weights = 1.0 / (1.0 + np.exp(clipped))
    return np.where(
        np.isfinite(similarities) & (similarities > 0.0),
        weights * similarities,
        0.0,
    ).astype(np.float32)


def fuse_synopsis_scores(
    bm25: float,
    lsa: float,
    embedding: float,
    *,
    eps: float = SYNOPSIS_FUSION_EPSILON,
    geom_weight: float = GEOMETRIC_FUSION_WEIGHT,
    arith_weight: float = ARITHMETIC_FUSION_WEIGHT,
    active_paths: Sequence[str] = DEFAULT_SYNOPSIS_SCORING_PATHS,
    path_weights: Mapping[str, float] = DEFAULT_SYNOPSIS_PATH_WEIGHTS,
    bm25_scale_factor: float = BM25_SCALE_FACTOR,
) -> float:
    """Fuse active synopsis similarities using configured arithmetic and smoothed geometric weights."""
    scaled_bm25 = min(1.0, max(0.0, bm25 if isfinite(bm25) else 0.0) * bm25_scale_factor)
    values: dict[str, float] = {
        RetrievalPath.BM25: scaled_bm25,
        RetrievalPath.LSA: max(0.0, lsa if isfinite(lsa) else 0.0),
        RetrievalPath.EMBEDDING: max(0.0, embedding if isfinite(embedding) else 0.0),
    }
    selected_paths = [path for path in active_paths if path in values]
    if not selected_paths or not any(values[path] > 0.0 for path in selected_paths):
        return 0.0

    raw_weights = [path_weights.get(path, 1.0 / len(selected_paths)) for path in selected_paths]
    total_weight = sum(raw_weights)
    if total_weight <= 0.0:
        return 0.0
    normalized_weights = [weight / total_weight for weight in raw_weights]

    arithmetic_score = sum(
        weight * values[path] for weight, path in zip(normalized_weights, selected_paths, strict=True)
    )
    if geom_weight == 0.0:
        return arith_weight * arithmetic_score
    product = 1.0
    for weight, path in zip(normalized_weights, selected_paths, strict=True):
        product *= (values[path] + eps) ** weight
    geometric_score = max(0.0, product - eps)
    return geom_weight * geometric_score + arith_weight * arithmetic_score


def fuse_synopsis_vectors(
    bm25: np.ndarray,
    lsa: np.ndarray,
    embedding: np.ndarray,
    *,
    eps: float = SYNOPSIS_FUSION_EPSILON,
    geom_weight: float = GEOMETRIC_FUSION_WEIGHT,
    arith_weight: float = ARITHMETIC_FUSION_WEIGHT,
    active_paths: Sequence[str] = DEFAULT_SYNOPSIS_SCORING_PATHS,
    path_weights: Mapping[str, float] = DEFAULT_SYNOPSIS_PATH_WEIGHTS,
    bm25_scale_factor: float = BM25_SCALE_FACTOR,
) -> np.ndarray:
    """Vectorized synopsis fusion using configured arithmetic and smoothed geometric weights."""
    raw_arrays: dict[str, np.ndarray] = {
        RetrievalPath.BM25: bm25,
        RetrievalPath.LSA: lsa,
        RetrievalPath.EMBEDDING: embedding,
    }
    selected_paths = [path for path in active_paths if path in raw_arrays]
    if not selected_paths:
        return np.zeros_like(bm25, dtype=np.float64)

    raw_weights = [path_weights.get(path, 1.0 / len(selected_paths)) for path in selected_paths]
    total_weight = sum(raw_weights)
    if total_weight <= 0.0:
        return np.zeros_like(bm25, dtype=np.float64)
    normalized_weights = [weight / total_weight for weight in raw_weights]

    values: dict[str, np.ndarray] = {}
    for path in selected_paths:
        cleaned = np.maximum(0.0, np.nan_to_num(raw_arrays[path], nan=0.0, posinf=0.0, neginf=0.0))
        if path == RetrievalPath.BM25:
            cleaned = np.minimum(1.0, cleaned * bm25_scale_factor)
        values[path] = cleaned

    arithmetic_similarities = sum(
        weight * values[path] for weight, path in zip(normalized_weights, selected_paths, strict=True)
    )
    all_zero_mask = np.logical_and.reduce([values[path] == 0.0 for path in selected_paths])
    if geom_weight == 0.0:
        return np.where(all_zero_mask, 0.0, arith_weight * arithmetic_similarities)

    product = np.ones_like(values[selected_paths[0]])
    for weight, path in zip(normalized_weights, selected_paths, strict=True):
        product *= (values[path] + eps) ** weight
    geometric_similarities = np.maximum(0.0, product - eps)

    return np.where(
        all_zero_mask,
        0.0,
        geom_weight * geometric_similarities + arith_weight * arithmetic_similarities,
    )
