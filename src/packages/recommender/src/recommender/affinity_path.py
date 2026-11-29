"""Structured affinity retrieval path index with optional asymmetric compatibility."""

from collections.abc import Iterable, Mapping, Sequence
from heapq import nsmallest

import numpy as np
from scipy.sparse import csr_matrix

from recommender._selection import validate_limit as _validate_limit
from recommender.synopsis_path import _validate_excluded_ids


class AffinityPathIndex:
    """Bounded structured retrieval with optional asymmetric value compatibility."""

    def __init__(
        self,
        anime_ids: Sequence[int],
        values: Sequence[Sequence[str]],
        compatibility: Mapping[str, Mapping[str, float]] | None = None,
    ) -> None:
        if len(anime_ids) != len(values):
            raise ValueError('affinity IDs and values must be aligned')
        self._anime_ids = tuple(anime_ids)
        self._anime_ids_array = np.asarray(self._anime_ids, dtype=np.int64)
        self._values = tuple(frozenset(row) for row in values)
        self._compatibility = compatibility or {}
        self._postings: dict[str, frozenset[int]] = {}
        postings: dict[str, set[int]] = {}
        for index, row in enumerate(self._values):
            for value in row:
                postings.setdefault(value, set()).add(index)
        self._postings = {value: frozenset(indices) for value, indices in postings.items()}
        self._matrix: csr_matrix | None = None
        self._row_sizes: np.ndarray | None = None
        self._compatibility_one_hot: np.ndarray | None = None
        self._compatibility_matrix: np.ndarray | None = None
        if not self._compatibility and postings:
            vocab = {value: column_index for column_index, value in enumerate(postings)}
            row_indices: list[int] = []
            column_indices: list[int] = []
            for row_index, row in enumerate(self._values):
                for value in row:
                    row_indices.append(row_index)
                    column_indices.append(vocab[value])
            data = np.ones(len(row_indices), dtype=np.float32)
            self._matrix = csr_matrix((data, (row_indices, column_indices)), shape=(len(self._values), len(vocab)))
            self._row_sizes = np.asarray(self._matrix.getnnz(axis=1), dtype=np.float64)
        elif self._compatibility and postings:
            vocabulary = tuple(sorted(set(postings) | set(self._compatibility)))
            value_to_column = {value: column for column, value in enumerate(vocabulary)}
            one_hot = np.zeros((len(self._values), len(vocabulary)), dtype=np.float32)
            for row_index, row in enumerate(self._values):
                for value in row:
                    one_hot[row_index, value_to_column[value]] = 1.0
            compatibility_matrix = np.zeros((len(vocabulary), len(vocabulary)), dtype=np.float32)
            for source_value, source_column in value_to_column.items():
                targets = self._compatibility.get(source_value, {})
                for target_value, weight in targets.items():
                    target_column = value_to_column.get(target_value)
                    if target_column is not None:
                        compatibility_matrix[source_column, target_column] = float(weight)
            self._compatibility_one_hot = one_hot
            self._compatibility_matrix = compatibility_matrix

    def rank_many(
        self,
        source_indices: Sequence[int],
        *,
        limit: int,
        excluded_ids_by_source: Sequence[frozenset[int]] | None = None,
    ) -> tuple[tuple[tuple[int, float], ...], ...]:
        _validate_limit(limit)
        if any(index < 0 or index >= len(self._values) for index in source_indices):
            raise ValueError('affinity source indices must be aligned')
        _validate_excluded_ids(excluded_ids_by_source, len(source_indices))
        if self._matrix is not None and self._row_sizes is not None and source_indices:
            return self._rank_many_sparse(source_indices, limit=limit, excluded_ids_by_source=excluded_ids_by_source)
        if self._compatibility_one_hot is not None and self._compatibility_matrix is not None and source_indices:
            return self._rank_many_compatible(
                source_indices, limit=limit, excluded_ids_by_source=excluded_ids_by_source
            )
        output: list[tuple[tuple[int, float], ...]] = []
        for source_index in source_indices:
            source = self._values[source_index]
            if not source:
                output.append(())
                continue
            compatible = {candidate for value in source for candidate in self._compatible_values(value)}
            candidates = set().union(*(self._postings.get(value, frozenset()) for value in compatible))
            candidates.discard(source_index)
            scored: list[tuple[int, float]] = []
            for index in candidates:
                if excluded_ids_by_source is not None and self._anime_ids[index] in excluded_ids_by_source[len(output)]:
                    continue
                score = self._candidate_score(source, self._values[index])
                if score > 0.0:
                    scored.append((index, score))

            def sort_key(item: tuple[int, float]) -> tuple[float, int]:
                return -item[1], self._anime_ids[item[0]]

            top_scored = nsmallest(limit, scored, key=sort_key)
            output.append(tuple((self._anime_ids[index], score) for index, score in top_scored))
        return tuple(output)

    def _rank_many_sparse(
        self,
        source_indices: Sequence[int],
        *,
        limit: int,
        excluded_ids_by_source: Sequence[frozenset[int]] | None,
    ) -> tuple[tuple[tuple[int, float], ...], ...]:
        if self._matrix is None or self._row_sizes is None:
            raise RuntimeError('Sparse matrix and row sizes must be initialized')
        intersections_matrix = self._matrix[list(source_indices)] @ self._matrix.T
        output: list[tuple[tuple[int, float], ...]] = []
        for pos, source_index in enumerate(source_indices):
            source_size = self._row_sizes[source_index]
            if source_size == 0.0:
                output.append(())
                continue
            row = intersections_matrix.getrow(pos)
            candidate_indices = row.indices
            if candidate_indices.size == 0:
                output.append(())
                continue
            intersections = row.data.astype(np.float64, copy=False)
            denominators = source_size + self._row_sizes[candidate_indices]
            scores = (2.0 * intersections) / denominators
            valid_mask = (candidate_indices != source_index) & (scores > 0.0)
            if excluded_ids_by_source is not None and excluded_ids_by_source[pos]:
                excluded = excluded_ids_by_source[pos]
                valid_mask &= ~np.isin(self._anime_ids_array[candidate_indices], list(excluded))
            valid_indices = candidate_indices[valid_mask]
            valid_scores = scores[valid_mask]
            if valid_indices.size == 0:
                output.append(())
                continue
            valid_ids = self._anime_ids_array[valid_indices]
            order = np.lexsort((valid_ids, -valid_scores))[:limit]
            output.append(tuple((int(valid_ids[position]), float(valid_scores[position])) for position in order))
        return tuple(output)

    def _rank_many_compatible(
        self,
        source_indices: Sequence[int],
        *,
        limit: int,
        excluded_ids_by_source: Sequence[frozenset[int]] | None,
    ) -> tuple[tuple[tuple[int, float], ...], ...]:
        if self._compatibility_one_hot is None or self._compatibility_matrix is None:
            raise RuntimeError('Compatibility matrices must be initialized')
        scores_matrix = (
            self._compatibility_one_hot[list(source_indices)] @ self._compatibility_matrix
        ) @ self._compatibility_one_hot.T
        output: list[tuple[tuple[int, float], ...]] = []
        for pos, source_index in enumerate(source_indices):
            row_scores = scores_matrix[pos]
            valid_mask = row_scores > 0.0
            valid_mask[source_index] = False
            if excluded_ids_by_source is not None and excluded_ids_by_source[pos]:
                valid_mask &= ~np.isin(self._anime_ids_array, list(excluded_ids_by_source[pos]))
            valid_indices = np.flatnonzero(valid_mask)
            if valid_indices.size == 0:
                output.append(())
                continue
            valid_scores = row_scores[valid_indices]
            valid_ids = self._anime_ids_array[valid_indices]
            order = np.lexsort((valid_ids, -valid_scores))[:limit]
            output.append(tuple((int(valid_ids[position]), float(valid_scores[position])) for position in order))
        return tuple(output)

    def _compatible_values(self, source_value: str) -> Iterable[str]:
        compatibility = self._compatibility.get(source_value)
        return (source_value,) if compatibility is None else compatibility.keys()

    def _candidate_score(self, source: frozenset[str], candidate: frozenset[str]) -> float:
        scores: list[float] = []
        for source_value in source:
            compatibility = self._compatibility.get(source_value)
            if compatibility is not None:
                scores.extend(compatibility.get(candidate_value, 0.0) for candidate_value in candidate)
        if scores:
            return max(scores)
        inter = len(source & candidate)
        denominator = len(source) + len(candidate)
        return (2.0 * inter / denominator) if denominator > 0 else 0.0
