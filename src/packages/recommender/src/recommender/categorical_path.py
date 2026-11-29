"""Categorical retrieval path index with Tversky and salience support."""

from collections.abc import Mapping, Sequence

import numpy as np
from numpy.typing import NDArray
from scipy.sparse import csr_matrix

from recommender._selection import select_top_indices as _select_top_indices
from recommender._selection import validate_limit as _validate_limit
from recommender.synopsis_path import _validate_excluded_ids


class CategoricalPathIndex:
    """Reusable inverted index for one categorical retrieval path with Tversky and salience support."""

    def __init__(
        self,
        anime_ids: Sequence[int],
        values: Sequence[Sequence[str]],
        *,
        alpha: float | None = None,
        beta: float | None = None,
        weights: Mapping[str, float] | None = None,
    ) -> None:
        if len(anime_ids) != len(values):
            raise ValueError('categorical IDs and values must be aligned')
        if (alpha is None) != (beta is None):
            raise ValueError('alpha and beta must either both be provided or both be None')
        if alpha is not None and beta is not None and (alpha < 0.0 or beta < 0.0):
            raise ValueError('alpha and beta must be non-negative')
        self._anime_ids = np.asarray(anime_ids, dtype=np.int64)
        self._values = tuple(frozenset(row) for row in values)
        self._value_sizes = tuple(len(row) for row in self._values)
        self._alpha = alpha
        self._beta = beta
        self._weights = weights

        if weights is not None:
            self._row_weights = np.asarray(
                [sum(max(0.0, weights.get(label, 1.0)) for label in row) for row in self._values],
                dtype=np.float32,
            )
        else:
            self._row_weights = np.asarray(self._value_sizes, dtype=np.float32)

        unique_labels = sorted(
            {label for row in self._values for label in row if weights is None or weights.get(label, 1.0) > 0.0}
        )
        self._label_to_col = {label: column_index for column_index, label in enumerate(unique_labels)}
        num_rows = len(self._values)
        num_cols = len(unique_labels)

        if num_cols > 0:
            row_indices: list[int] = []
            col_indices: list[int] = []
            data_values: list[float] = []

            for row_index, row in enumerate(self._values):
                for label in row:
                    column_index = self._label_to_col.get(label)
                    if column_index is None:
                        continue
                    row_indices.append(row_index)
                    col_indices.append(column_index)
                    weight = weights.get(label, 1.0) if weights is not None else 1.0
                    data_values.append(weight)

            self._indicator_matrix = csr_matrix(
                (data_values, (row_indices, col_indices)),
                shape=(num_rows, num_cols),
                dtype=np.float32,
            )
            binary_values = np.ones(len(row_indices), dtype=np.float32)
            self._binary_matrix_t = csr_matrix(
                (binary_values, (row_indices, col_indices)),
                shape=(num_rows, num_cols),
                dtype=np.float32,
            ).T.tocsr()
        else:
            self._indicator_matrix = csr_matrix((num_rows, 0), dtype=np.float32)
            self._binary_matrix_t = csr_matrix((0, num_rows), dtype=np.float32)

    def rank_many(
        self,
        source_indices: Sequence[int],
        *,
        limit: int,
        excluded_ids_by_source: Sequence[frozenset[int]] | None = None,
        excluded_row_masks_by_source: Sequence[NDArray[np.bool_] | None] | None = None,
    ) -> tuple[tuple[tuple[int, float], ...], ...]:
        _validate_limit(limit)
        if any(index < 0 or index >= len(self._values) for index in source_indices):
            raise ValueError('categorical source indices must be aligned')
        _validate_excluded_ids(excluded_ids_by_source, len(source_indices))

        use_tversky = self._alpha is not None and self._beta is not None
        alpha = self._alpha if self._alpha is not None else 0.7
        beta = self._beta if self._beta is not None else 0.3

        if self._indicator_matrix.shape[1] == 0:
            return tuple(() for _ in source_indices)

        source_indices_arr = np.asarray(source_indices, dtype=np.int32)
        source_block = self._indicator_matrix[source_indices_arr]

        intersections_matrix = (source_block @ self._binary_matrix_t).tocsr()

        output: list[tuple[tuple[int, float], ...]] = []
        for row_number, source_index in enumerate(source_indices):
            row_start = intersections_matrix.indptr[row_number]
            row_end = intersections_matrix.indptr[row_number + 1]

            if row_start == row_end:
                output.append(())
                continue

            candidate_indices = intersections_matrix.indices[row_start:row_end]
            intersections = intersections_matrix.data[row_start:row_end]

            valid_mask = candidate_indices != source_index
            if not np.any(valid_mask):
                output.append(())
                continue

            valid_candidates = candidate_indices[valid_mask]
            intersections = intersections[valid_mask]

            if (
                excluded_row_masks_by_source is not None
                and (row_mask := excluded_row_masks_by_source[row_number]) is not None
            ):
                non_excluded_mask = ~row_mask[valid_candidates]
                if not np.any(non_excluded_mask):
                    output.append(())
                    continue
                valid_candidates = valid_candidates[non_excluded_mask]
                intersections = intersections[non_excluded_mask]
            elif excluded_ids_by_source is not None and excluded_ids_by_source[row_number]:
                excluded = excluded_ids_by_source[row_number]
                non_excluded_mask = ~np.isin(self._anime_ids[valid_candidates], tuple(excluded))
                if not np.any(non_excluded_mask):
                    output.append(())
                    continue
                valid_candidates = valid_candidates[non_excluded_mask]
                intersections = intersections[non_excluded_mask]

            source_total_weight = self._row_weights[source_index]
            candidate_total_weights = self._row_weights[valid_candidates]

            if use_tversky:
                left_diff = np.maximum(0.0, source_total_weight - intersections)
                right_diff = np.maximum(0.0, candidate_total_weights - intersections)
                denominator = intersections + alpha * left_diff + beta * right_diff
                scores = np.divide(intersections, denominator, out=np.zeros_like(intersections), where=denominator > 0)
            else:
                denominator = source_total_weight + candidate_total_weights
                scores = np.divide(
                    2.0 * intersections, denominator, out=np.zeros_like(intersections), where=denominator > 0
                )

            valid_scores_mask = scores > 0.0
            if not np.any(valid_scores_mask):
                output.append(())
                continue

            positive_candidates = valid_candidates[valid_scores_mask]
            positive_scores = scores[valid_scores_mask]

            selected_positions = _select_top_indices(positive_candidates, positive_scores, limit, self._anime_ids)
            ranked_indices = positive_candidates[selected_positions]
            output.append(
                tuple(
                    (int(self._anime_ids[candidate_index]), float(positive_scores[score_position]))
                    for score_position, candidate_index in zip(selected_positions, ranked_indices, strict=True)
                )
            )

        return tuple(output)
