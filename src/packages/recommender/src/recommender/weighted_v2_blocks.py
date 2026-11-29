"""Prepared feature-block similarity adapters for WeightedV2Index."""

from collections.abc import Sequence
from typing import cast

import numpy as np
from scipy.sparse import csr_matrix

from features.blocks import AvailabilityPolicy, FeatureBlock
from recommender.metrics import (
    Similarity,
    SimilarityName,
    SimilarityOperands,
    similarity_score,
    vectorized_similarity,
)


def _coerce_similarity(metric: SimilarityName) -> Similarity:
    """Normalize public string configuration to the typed similarity enum."""
    try:
        return Similarity(metric)
    except ValueError as error:
        raise ValueError(f'unsupported v2 similarity metric: {metric}') from error


def _masked_numeric_distance(left: np.ndarray, right: np.ndarray, shared: np.ndarray) -> float | None:
    if not shared.any():
        return None
    return float(np.abs(left[shared] - right[shared]).mean())


class _PreparedBlock:
    def __init__(self, block: FeatureBlock, availability_policy: AvailabilityPolicy | None = None) -> None:
        self.values: csr_matrix | np.ndarray = (
            block.values if isinstance(block.values, csr_matrix) else np.asarray(block.values, dtype=np.float32)
        )
        stored_values = self.values.data if isinstance(self.values, csr_matrix) else self.values
        self._is_binary = bool(
            np.isfinite(stored_values).all() and ((stored_values == 0.0) | (stored_values == 1.0)).all()
        )
        self.row_available = np.asarray(block.availability(availability_policy), dtype=bool).ravel()
        self.dimension_available = (
            np.asarray(block.dimension_available, dtype=bool) if block.dimension_available is not None else None
        )
        self.row_sizes = np.asarray(
            self.values.getnnz(axis=1)
            if isinstance(self.values, csr_matrix)
            else np.count_nonzero(self.values, axis=1),
            dtype=np.float64,
        ).ravel()
        self.row_norms = (
            np.asarray(np.sqrt(self.values.multiply(self.values).sum(axis=1))).ravel()
            if isinstance(self.values, csr_matrix)
            else np.linalg.norm(self.values, axis=1)
        )

    def pair_available(self, source_index: int, start: int = 0, stop: int | None = None) -> np.ndarray:
        stop = self.values.shape[0] if stop is None else stop
        if self.dimension_available is None:
            return self.row_available[start:stop]
        shared = self.dimension_available[start:stop] & self.dimension_available[source_index]
        return shared.any(axis=1)

    def pair_available_many(self, source_indices: Sequence[int], start: int, stop: int) -> np.ndarray:
        if self.dimension_available is None:
            return np.broadcast_to(self.row_available[start:stop], (len(source_indices), stop - start))
        shared = self.dimension_available[list(source_indices), None, :] & self.dimension_available[None, start:stop, :]
        return shared.any(axis=2)

    def similarities(
        self, source_index: int, metric: SimilarityName, start: int = 0, stop: int | None = None
    ) -> np.ndarray:
        metric = _coerce_similarity(metric)
        if metric.is_binary_set and not self._is_binary:
            raise ValueError(f'{metric.value} requires finite binary feature values')
        stop = self.values.shape[0] if stop is None else stop
        candidate_values = self.values[start:stop]
        candidate_sizes = self.row_sizes[start:stop]
        source = self.values.getrow(source_index) if isinstance(self.values, csr_matrix) else self.values[source_index]
        if metric is Similarity.MANHATTAN:
            if isinstance(self.values, csr_matrix):
                differences = np.abs(
                    cast('csr_matrix', candidate_values).toarray() - cast('csr_matrix', source).toarray().ravel()
                )
            else:
                differences = np.abs(candidate_values - source)
            if self.dimension_available is not None:
                shared = self.dimension_available[start:stop] & self.dimension_available[source_index]
                return vectorized_similarity(metric, SimilarityOperands(differences=differences, shared=shared))
            return vectorized_similarity(metric, SimilarityOperands(differences=differences))
        if isinstance(self.values, csr_matrix):
            candidate_matrix = cast('csr_matrix', candidate_values)
            source_matrix = cast('csr_matrix', source)
            intersections = np.asarray((candidate_matrix @ source_matrix.T).toarray()).ravel()
        else:
            intersections = candidate_values @ source
        if metric.is_binary_set:
            return vectorized_similarity(
                metric,
                SimilarityOperands(
                    intersections=intersections,
                    left_sizes=self.row_sizes[source_index],
                    right_sizes=candidate_sizes,
                ),
            )
        if metric is Similarity.COSINE:
            source_vector_norm = self.row_norms[source_index]
            return vectorized_similarity(
                metric,
                SimilarityOperands(
                    intersections=intersections,
                    left_norms=self.row_norms[start:stop],
                    right_norms=source_vector_norm,
                ),
            ).ravel()
        raise ValueError(f'unsupported v2 similarity metric: {metric}')

    def similarities_many(
        self, source_indices: Sequence[int], metric: SimilarityName, start: int = 0, stop: int | None = None
    ) -> np.ndarray:
        metric = _coerce_similarity(metric)
        if metric.is_binary_set and not self._is_binary:
            raise ValueError(f'{metric.value} requires finite binary feature values')
        stop = self.values.shape[0] if stop is None else stop
        sources = self.values[list(source_indices)]
        candidates = self.values[start:stop]
        if metric is Similarity.MANHATTAN:
            if isinstance(self.values, csr_matrix):
                dense_sources = cast('csr_matrix', sources).toarray()
                dense_candidates = cast('csr_matrix', candidates).toarray()
            else:
                dense_sources = np.asarray(sources)
                dense_candidates = np.asarray(candidates)
            num_sources = dense_sources.shape[0]
            num_candidates = dense_candidates.shape[0]
            similarity_scores = np.zeros((num_sources, num_candidates), dtype=np.float32)
            if self.dimension_available is not None:
                source_availability = self.dimension_available[list(source_indices)]
                candidate_availability = self.dimension_available[start:stop]
                for source_row_index in range(num_sources):
                    differences = np.abs(dense_candidates - dense_sources[source_row_index])
                    shared_dimensions = candidate_availability & source_availability[source_row_index]
                    similarity_scores[source_row_index] = vectorized_similarity(
                        metric, SimilarityOperands(differences=differences, shared=shared_dimensions)
                    )
            else:
                for source_row_index in range(num_sources):
                    differences = np.abs(dense_candidates - dense_sources[source_row_index])
                    similarity_scores[source_row_index] = vectorized_similarity(
                        metric, SimilarityOperands(differences=differences)
                    )
            return similarity_scores
        if isinstance(self.values, csr_matrix):
            candidate_matrix = cast('csr_matrix', candidates)
            source_matrix = cast('csr_matrix', sources)
            intersections = np.asarray((source_matrix @ candidate_matrix.T).toarray())
        else:
            dense_source_matrix = cast('np.ndarray', sources)
            dense_candidate_matrix = cast('np.ndarray', candidates)
            intersections = np.asarray(dense_source_matrix @ dense_candidate_matrix.T)
        candidate_sizes = self.row_sizes[start:stop]
        source_sizes = self.row_sizes[list(source_indices)]
        if metric.is_binary_set:
            return vectorized_similarity(
                metric,
                SimilarityOperands(
                    intersections=intersections,
                    left_sizes=source_sizes[:, None],
                    right_sizes=candidate_sizes[None, :],
                ),
            )
        if metric is Similarity.COSINE:
            source_norms = self.row_norms[list(source_indices)]
            candidate_norms = self.row_norms[start:stop]
            return vectorized_similarity(
                metric,
                SimilarityOperands(
                    intersections=intersections,
                    left_norms=source_norms[:, None],
                    right_norms=candidate_norms[None, :],
                ),
            )
        raise ValueError(f'unsupported v2 similarity metric: {metric}')

    def similarity(self, left_index: int, right_index: int, metric: SimilarityName) -> float:
        """Calculate one pair score without materializing catalogue-wide scores."""
        metric = _coerce_similarity(metric)
        left = self.values.getrow(left_index) if isinstance(self.values, csr_matrix) else self.values[left_index]
        right = self.values.getrow(right_index) if isinstance(self.values, csr_matrix) else self.values[right_index]
        left_values = left.toarray().ravel() if isinstance(left, csr_matrix) else left
        right_values = right.toarray().ravel() if isinstance(right, csr_matrix) else right
        if metric is Similarity.COSINE:
            denominator = self.row_norms[left_index] * self.row_norms[right_index]
            return float(np.dot(left_values, right_values) / denominator) if denominator else 0.0
        if metric.is_binary_set:
            return similarity_score(left_values, right_values, metric)
        if metric is Similarity.MANHATTAN:
            differences = np.abs(left_values - right_values)
            if self.dimension_available is not None:
                shared = self.dimension_available[left_index] & self.dimension_available[right_index]
                distance = _masked_numeric_distance(left_values, right_values, shared)
                return 1.0 / (1.0 + distance) if distance is not None else 0.0
            return float(1.0 / (1.0 + differences.mean()))
        raise ValueError(f'unsupported v2 similarity metric: {metric}')
