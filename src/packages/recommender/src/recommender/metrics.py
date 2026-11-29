"""Typed metric names shared by recommendation calculations."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from enum import StrEnum
from math import sqrt
from typing import NamedTuple

import msgspec
import numpy as np
from numpy.typing import NDArray
from scipy.sparse import csr_matrix


class Similarity(StrEnum):
    """Higher-is-better metrics used by recommendation scoring."""

    COSINE = 'cosine'
    JACCARD = 'jaccard'
    DICE = 'dice'
    TVERSKY = 'tversky'
    MANHATTAN = 'manhattan'

    @property
    def is_binary_set(self) -> bool:
        """Return whether this metric operates on binary set-overlap counts."""
        return self in (Similarity.JACCARD, Similarity.DICE, Similarity.TVERSKY)


class Distance(StrEnum):
    """Lower-is-better counterparts useful for diagnostic calculations."""

    COSINE = 'cosine'
    JACCARD = 'jaccard'
    DICE = 'dice'
    MANHATTAN = 'manhattan'


SimilarityName = Similarity | str
TVERSKY_ALPHA = 0.7
TVERSKY_BETA = 0.3


class SimilarityOperands(msgspec.Struct, frozen=True):
    """Prepared scalar or pairwise operands shared by metric strategies."""

    intersections: np.ndarray | None = None
    left_sizes: np.ndarray | float | None = None
    right_sizes: np.ndarray | float | None = None
    left_norms: np.ndarray | float | None = None
    right_norms: np.ndarray | float | None = None
    differences: np.ndarray | None = None
    shared: np.ndarray | None = None


class SimilarityMetric:
    """Scalar/vectorized implementation and availability metadata for a metric."""

    def __init__(
        self,
        identity: str,
        availability: str,
        scalar: Callable[[NDArray[np.floating], NDArray[np.floating]], float],
        vectorized: Callable[[SimilarityOperands], np.ndarray],
    ) -> None:
        self.identity = identity
        self.availability = availability
        self.scalar = scalar
        self.vectorized = vectorized


def similarity_score(left: NDArray[np.floating], right: NDArray[np.floating], metric: SimilarityName) -> float:
    """Return one higher-is-better score for two dense feature rows."""
    return SIMILARITY_REGISTRY[_coerce_similarity(metric)].scalar(left, right)


def vectorized_similarity(metric: SimilarityName, operands: SimilarityOperands) -> np.ndarray:
    """Apply one registered metric to prepared pairwise operands."""
    return SIMILARITY_REGISTRY[_coerce_similarity(metric)].vectorized(operands)


def distance_to_similarity(distance: float, metric: SimilarityName) -> float:
    """Convert a supported lower-is-better distance into a similarity score."""
    if _coerce_similarity(metric) is not Similarity.MANHATTAN:
        raise ValueError(f'unsupported distance metric: {metric}')
    return 1.0 / (1.0 + distance)


def _cosine_score(left: NDArray[np.floating], right: NDArray[np.floating]) -> float:
    denominator = float(np.linalg.norm(left) * np.linalg.norm(right))
    if denominator == 0.0:
        return 0.0
    return float(np.dot(left, right) / denominator)


def _binary_score(left: NDArray[np.floating], right: NDArray[np.floating], metric: Similarity) -> float:
    left_valid = left > 0
    right_valid = right > 0
    intersection = float(np.count_nonzero(left_valid & right_valid))
    if metric is Similarity.JACCARD:
        denominator = float(np.count_nonzero(left_valid | right_valid))
        return intersection / denominator if denominator else 0.0
    denominator = float(np.count_nonzero(left_valid) + np.count_nonzero(right_valid))
    return 2.0 * intersection / denominator if denominator else 0.0


def _jaccard_score(left: NDArray[np.floating], right: NDArray[np.floating]) -> float:
    """Return binary Jaccard similarity for two feature rows."""
    return _binary_score(left, right, Similarity.JACCARD)


def _dice_score(left: NDArray[np.floating], right: NDArray[np.floating]) -> float:
    """Return binary Dice similarity for two feature rows."""
    return _binary_score(left, right, Similarity.DICE)


def _tversky_score(left: NDArray[np.floating], right: NDArray[np.floating]) -> float:
    left_valid = left > 0
    right_valid = right > 0
    intersection = float(np.count_nonzero(left_valid & right_valid))
    left_only = float(np.count_nonzero(left_valid & ~right_valid))
    right_only = float(np.count_nonzero(right_valid & ~left_valid))
    denominator = intersection + TVERSKY_ALPHA * left_only + TVERSKY_BETA * right_only
    return intersection / denominator if denominator else 0.0


def weighted_tversky(
    source: frozenset[str] | set[str],
    candidate: Sequence[str] | frozenset[str] | set[str] | None,
    *,
    alpha: float = 0.8,
    beta: float = 0.2,
    weight_map: Mapping[str, float] | None = None,
) -> float:
    """Return salience-weighted asymmetric Tversky similarity for categorical labels."""
    if not source or not candidate:
        return 0.0
    candidate_set = candidate if isinstance(candidate, (frozenset, set)) else frozenset(candidate)
    source_set = source if isinstance(source, (frozenset, set)) else frozenset(source)

    intersection = source_set & candidate_set
    if not intersection:
        return 0.0
    if weight_map is None:
        intersection_weight = float(len(intersection))
        source_only_weight = float(len(source_set) - len(intersection))
        candidate_only_weight = float(len(candidate_set) - len(intersection))
    else:
        get_weight = weight_map.get
        intersection_weight = sum(get_weight(term, 1.0) for term in intersection)
        source_only_weight = sum(get_weight(term, 1.0) for term in (source_set - intersection))
        candidate_only_weight = sum(get_weight(term, 1.0) for term in (candidate_set - intersection))
    denominator = intersection_weight + alpha * source_only_weight + beta * candidate_only_weight
    return intersection_weight / denominator if denominator else 0.0


class WeightedCsrIndex(NamedTuple):
    """Row-aligned CSR matrix of sqrt(weight) label entries, vocabulary, and per-row weight totals."""

    matrix: csr_matrix
    vocab: dict[str, int]
    row_totals: NDArray[np.float64]


def build_weighted_csr(
    label_lists: Sequence[Iterable[str]],
    weight_map: Mapping[str, float] | None = None,
) -> WeightedCsrIndex:
    """Build a row-aligned CSR matrix of curated label weights and per-row totals."""
    column_by_label: dict[str, int] = {}
    row_offsets = [0]
    column_indices: list[int] = []
    sqrt_weights: list[float] = []
    row_totals = np.zeros(len(label_lists), dtype=np.float64)
    get_weight = weight_map.get if weight_map is not None else None
    for row_index, labels in enumerate(label_lists):
        seen_columns: set[int] = set()
        row_total = 0.0
        for label in labels:
            label_weight = float(get_weight(label, 1.0)) if get_weight is not None else 1.0
            if label_weight <= 0.0:
                continue
            column_index = column_by_label.get(label)
            if column_index is None:
                column_index = len(column_by_label)
                column_by_label[label] = column_index
            if column_index not in seen_columns:
                seen_columns.add(column_index)
                column_indices.append(column_index)
                # Store sqrt(w) so W @ W.T yields sum(w) rather than sum(w^2).
                sqrt_weights.append(sqrt(label_weight))
                row_total += label_weight
        row_totals[row_index] = row_total
        row_offsets.append(len(column_indices))
    weighted_matrix = csr_matrix(
        (
            np.array(sqrt_weights, dtype=np.float64),
            np.array(column_indices, dtype=np.int32),
            np.array(row_offsets, dtype=np.int32),
        ),
        shape=(len(label_lists), len(column_by_label)),
    )
    return WeightedCsrIndex(weighted_matrix, column_by_label, row_totals)


def _manhattan_score(left: NDArray[np.floating], right: NDArray[np.floating]) -> float:
    """Return Manhattan distance converted to a higher-is-better score."""
    diffs = np.abs(left - right)
    if diffs.size == 0:
        return 0.0
    return distance_to_similarity(float(diffs.mean()), Similarity.MANHATTAN)


def _vectorized_set_similarity(operands: SimilarityOperands, metric: Similarity) -> np.ndarray:
    intersections = _required(operands.intersections, 'intersections')
    left_sizes = _required(operands.left_sizes, 'left_sizes')
    right_sizes = _required(operands.right_sizes, 'right_sizes')
    if metric is Similarity.JACCARD:
        numerator = intersections
        denominator = left_sizes + right_sizes - intersections
    else:
        numerator = 2.0 * intersections
        denominator = left_sizes + right_sizes
    return np.divide(numerator, denominator, out=np.zeros_like(intersections), where=denominator > 0.0)


def _vectorized_jaccard(operands: SimilarityOperands) -> np.ndarray:
    """Return pairwise Jaccard scores from prepared set operands."""
    return _vectorized_set_similarity(operands, Similarity.JACCARD)


def _vectorized_dice(operands: SimilarityOperands) -> np.ndarray:
    """Return pairwise Dice scores from prepared set operands."""
    return _vectorized_set_similarity(operands, Similarity.DICE)


def _vectorized_tversky(operands: SimilarityOperands) -> np.ndarray:
    intersections = _required(operands.intersections, 'intersections')
    left_sizes = _required(operands.left_sizes, 'left_sizes')
    right_sizes = _required(operands.right_sizes, 'right_sizes')
    denominator = (
        intersections + TVERSKY_ALPHA * (left_sizes - intersections) + TVERSKY_BETA * (right_sizes - intersections)
    )
    return np.divide(intersections, denominator, out=np.zeros_like(intersections), where=denominator > 0.0)


def _vectorized_cosine(operands: SimilarityOperands) -> np.ndarray:
    intersections = _required(operands.intersections, 'intersections')
    denominator = _required(operands.left_norms, 'left_norms') * _required(operands.right_norms, 'right_norms')
    return np.divide(intersections, denominator, out=np.zeros_like(intersections), where=denominator > 0.0)


def _vectorized_manhattan(operands: SimilarityOperands) -> np.ndarray:
    differences = _required(operands.differences, 'differences')
    if operands.shared is None:
        return 1.0 / (1.0 + differences.mean(axis=-1))
    counts = operands.shared.sum(axis=-1)
    means = np.divide(
        np.where(operands.shared, differences, 0.0).sum(axis=-1),
        counts,
        out=np.zeros_like(counts, dtype=np.float64),
        where=counts > 0,
    )
    return np.divide(1.0, 1.0 + means, out=np.zeros_like(means), where=counts > 0)


def _required(value: np.ndarray | float | None, name: str) -> np.ndarray:
    if value is None:
        raise ValueError(f'similarity operands require {name}')
    return np.asarray(value)


SIMILARITY_REGISTRY: dict[Similarity, SimilarityMetric] = {
    Similarity.COSINE: SimilarityMetric('cosine-v1', 'row', _cosine_score, _vectorized_cosine),
    Similarity.JACCARD: SimilarityMetric(
        'jaccard-v1',
        'row',
        _jaccard_score,
        _vectorized_jaccard,
    ),
    Similarity.DICE: SimilarityMetric(
        'dice-v1',
        'row',
        _dice_score,
        _vectorized_dice,
    ),
    Similarity.TVERSKY: SimilarityMetric(
        'tversky-v1',
        'row',
        _tversky_score,
        _vectorized_tversky,
    ),
    Similarity.MANHATTAN: SimilarityMetric(
        'manhattan-v1',
        'shared-dimensions',
        _manhattan_score,
        _vectorized_manhattan,
    ),
}


def _coerce_similarity(metric: SimilarityName) -> Similarity:
    try:
        return Similarity(metric)
    except ValueError as error:
        raise ValueError(f'unsupported similarity metric: {metric}') from error
