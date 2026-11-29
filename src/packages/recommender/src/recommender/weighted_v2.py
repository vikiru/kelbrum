"""Availability-aware weighted content similarity for recommender v2."""

from collections.abc import Mapping, Sequence

import numpy as np

from features.blocks import AvailabilityPolicy, FeatureBlock, FeatureBundle
from recommender._selection import select_top_indices as _select_top_indices
from recommender._selection import validate_limit as _validate_limit
from recommender.metrics import (
    Similarity,
    SimilarityName,
    distance_to_similarity,
    similarity_score,
)
from recommender.properties import SimilarityProperty, default_similarity_properties
from recommender.weighted_v2_blocks import _masked_numeric_distance, _PreparedBlock

V2_WEIGHTS: Mapping[str, float] = {
    'synopsis-semantic': 0.45,
    'tags': 0.25,
    'themes': 0.18,
    'genres': 0.12,
}
V2_METRICS: Mapping[str, Similarity] = {
    'synopsis-semantic': Similarity.COSINE,
    'synopsis-embedding': Similarity.COSINE,
    'tags': Similarity.DICE,
    'genres': Similarity.DICE,
    'themes': Similarity.DICE,
    'demographics': Similarity.DICE,
    'anime_type': Similarity.DICE,
    'rating': Similarity.DICE,
}
SEMANTIC_SYNOPSIS_BLOCKS = ('synopsis-bm25', 'synopsis-embedding')
SYNOPSIS_V2_PROPERTY = 'synopsis-semantic'
CONTENT_BLOCKS = frozenset({SYNOPSIS_V2_PROPERTY, 'tags', 'genres', 'themes'})
MIN_CONTENT_WEIGHT = 0.15


class WeightedV2Index:
    """Prepared vectorized index for weighted v2 content similarity."""

    def __init__(
        self,
        bundle: FeatureBundle,
        *,
        weights: Mapping[str, float] = V2_WEIGHTS,
        metrics: Mapping[str, SimilarityName] = V2_METRICS,
        properties: Sequence[SimilarityProperty] | None = None,
        availability_policy: AvailabilityPolicy | None = None,
    ) -> None:
        self.anime_ids = bundle.anime_ids.copy()
        self.properties = (
            tuple(properties)
            if properties is not None
            else default_similarity_properties(dict(weights), dict(metrics), CONTENT_BLOCKS)
        )
        _validate_similarity_properties(self.properties)
        self.weights = {property_spec.name: property_spec.weight for property_spec in self.properties}
        self.metrics = {property_spec.name: property_spec.metric for property_spec in self.properties}
        property_names = frozenset(self.weights)
        block_names = property_names | frozenset(SEMANTIC_SYNOPSIS_BLOCKS)
        self.blocks = {
            block.name: _PreparedBlock(block, availability_policy)
            for block in bundle.blocks
            if block.name in block_names
        }

    def rank(
        self,
        source_index: int,
        *,
        limit: int = 10,
        candidate_mask: np.ndarray | None = None,
        require_semantic: bool = False,
        require_content: bool = True,
        renormalize_available: bool = False,
    ) -> tuple[tuple[int, float], ...]:
        """Return top candidates for one source row using vectorized block scoring."""
        _validate_limit(limit)
        _validate_source_indices((source_index,), self.anime_ids.size)
        _validate_candidate_mask(candidate_mask, self.anime_ids.shape)
        scores = np.zeros(self.anime_ids.size, dtype=np.float64)
        weight_totals = np.zeros(self.anime_ids.size, dtype=np.float64)
        content_weights = np.zeros(self.anime_ids.size, dtype=np.float64)
        source_weight_total = sum(property_spec.weight for property_spec in self.properties)
        cached_semantic_available: np.ndarray | None = None
        for property_spec in self.properties:
            name = property_spec.name
            weight = property_spec.weight
            if weight <= 0.0:
                continue
            if name == SYNOPSIS_V2_PROPERTY:
                values, usable = self._semantic_synopsis_similarities(source_index)
                cached_semantic_available = usable
            else:
                block = self.blocks.get(name)
                if block is None or not block.row_available[source_index]:
                    continue
                usable = block.pair_available(source_index)
                values = block.similarities(source_index, property_spec.metric)
            scores[usable] += weight * values[usable]
            weight_totals[usable] += weight
            if property_spec.contributes_to_content:
                content_weights[usable] += weight
        valid = self._valid_candidates(
            source_index,
            weight_totals,
            content_weights,
            candidate_mask,
            require_content=require_content,
            require_semantic=require_semantic,
            semantic_available=cached_semantic_available,
        )
        if valid is None:
            return ()
        denominators = weight_totals if renormalize_available else np.full_like(weight_totals, source_weight_total)
        scores[valid] /= denominators[valid]
        valid &= np.isfinite(scores) & (scores > 0.0)
        indices = np.flatnonzero(valid)
        if indices.size == 0:
            return ()
        selected_positions = _select_top_indices(indices, scores[indices], limit, self.anime_ids)
        selected = indices[selected_positions]
        return tuple((int(self.anime_ids[index]), float(scores[index])) for index in selected)

    def _valid_candidates(
        self,
        source_index: int,
        weight_totals: np.ndarray,
        content_weights: np.ndarray,
        candidate_mask: np.ndarray | None,
        *,
        require_content: bool,
        require_semantic: bool,
        semantic_available: np.ndarray | None = None,
    ) -> np.ndarray | None:
        """Build the candidate mask shared by rank's eligibility rules."""
        valid = weight_totals > 0.0
        if require_content:
            valid &= content_weights >= MIN_CONTENT_WEIGHT
        if require_semantic:
            resolved_semantic = (
                semantic_available
                if semantic_available is not None
                else self._semantic_synopsis_similarities(source_index)[1]
            )
            if not np.any(resolved_semantic):
                return None
            valid &= resolved_semantic
        if candidate_mask is not None:
            valid &= candidate_mask
        valid[source_index] = False
        return valid

    def _semantic_synopsis_similarities(self, source_index: int) -> tuple[np.ndarray, np.ndarray]:
        path_scores: list[np.ndarray] = []
        path_available: list[np.ndarray] = []
        for name in SEMANTIC_SYNOPSIS_BLOCKS:
            block = self.blocks.get(name)
            if block is None:
                path_scores.append(np.zeros(self.anime_ids.size, dtype=np.float64))
                continue
            available = block.pair_available(source_index) & block.row_available[source_index]
            scores = np.maximum(block.similarities(source_index, Similarity.COSINE), 0.0)
            path_scores.append(np.where(available, scores, 0.0))
            path_available.append(available)
        available = (
            np.logical_or.reduce(path_available) if path_available else np.zeros(self.anime_ids.size, dtype=bool)
        )
        usable_count = np.maximum(np.sum(path_available, axis=0), 1) if path_available else 1
        return np.vstack(path_scores).sum(axis=0) / usable_count, available

    def _semantic_synopsis_similarities_many(
        self,
        source_indices: Sequence[int],
        start: int,
        stop: int,
        precomputed_embedding_scores: np.ndarray | None = None,
    ) -> tuple[np.ndarray, np.ndarray]:
        candidate_count = stop - start
        path_scores: list[np.ndarray] = []
        path_available: list[np.ndarray] = []
        for name in SEMANTIC_SYNOPSIS_BLOCKS:
            block = self.blocks.get(name)
            if block is None:
                path_scores.append(np.zeros((len(source_indices), candidate_count), dtype=np.float64))
                continue
            available = block.pair_available_many(source_indices, start, stop).copy()
            available &= block.row_available[list(source_indices), None]
            if precomputed_embedding_scores is not None and name == 'synopsis-embedding':
                if precomputed_embedding_scores.shape != (len(source_indices), self.anime_ids.size):
                    raise ValueError('precomputed_embedding_scores shape must match (len(source_indices), N)')
                raw_scores = np.nan_to_num(precomputed_embedding_scores[:, start:stop], nan=0.0, posinf=0.0, neginf=0.0)
                scores = np.maximum(raw_scores, 0.0)
            else:
                scores = np.maximum(block.similarities_many(source_indices, Similarity.COSINE, start, stop), 0.0)
            path_scores.append(np.where(available, scores, 0.0))
            path_available.append(available)
        available = (
            np.logical_or.reduce(path_available)
            if path_available
            else np.zeros((len(source_indices), candidate_count), dtype=bool)
        )
        usable_count = np.maximum(np.sum(path_available, axis=0), 1) if path_available else 1
        return np.stack(path_scores).sum(axis=0) / usable_count, available

    def rank_many_streaming(
        self,
        source_indices: Sequence[int],
        *,
        limit: int = 300,
        candidate_batch_size: int = 512,
        candidate_mask: np.ndarray | None = None,
        excluded_ids_by_source: Sequence[frozenset[int]] | None = None,
        excluded_row_masks_by_source: Sequence[np.ndarray | None] | None = None,
        precomputed_embedding_scores: np.ndarray | None = None,
        require_semantic: bool = False,
        require_content: bool = True,
        renormalize_available: bool = False,
    ) -> tuple[tuple[tuple[int, float], ...], ...]:
        """Score source batches against bounded candidate blocks."""
        _validate_limit(limit)
        if candidate_batch_size < 1:
            raise ValueError('candidate_batch_size must be positive')
        sources = tuple(source_indices)
        _validate_source_indices(sources, self.anime_ids.size)
        _validate_candidate_mask(candidate_mask, self.anime_ids.shape)
        if excluded_ids_by_source is not None and len(excluded_ids_by_source) != len(sources):
            raise ValueError('exclusion sets must align with source rows')
        if not sources:
            return ()
        source_weights = self._source_weight_totals(sources)
        semantic_candidates = self._semantic_candidates(sources, required=require_semantic)
        source_available_by_block = {name: block.row_available[list(sources)] for name, block in self.blocks.items()}
        top_scores = np.full((len(sources), limit), -np.inf, dtype=np.float32)
        top_indices = np.full((len(sources), limit), -1, dtype=np.int32)
        for start in range(0, self.anime_ids.size, candidate_batch_size):
            stop = min(start + candidate_batch_size, self.anime_ids.size)
            block_scores = self._score_block_many(
                sources,
                start,
                stop,
                candidate_mask,
                semantic_candidates,
                source_weights,
                source_available_by_block,
                require_content=require_content,
                renormalize_available=renormalize_available,
                precomputed_embedding_scores=precomputed_embedding_scores,
            )
            block_indices = np.arange(start, stop, dtype=np.int32)
            for row_number, source_index in enumerate(sources):
                source_offset = source_index - start
                if 0 <= source_offset < block_scores.shape[1]:
                    block_scores[row_number, source_offset] = -np.inf
                if (
                    excluded_row_masks_by_source is not None
                    and (row_mask := excluded_row_masks_by_source[row_number]) is not None
                ):
                    block_scores[row_number, row_mask[start:stop]] = -np.inf
                elif excluded_ids_by_source is not None and excluded_ids_by_source[row_number]:
                    excluded_mask = np.isin(self.anime_ids[start:stop], tuple(excluded_ids_by_source[row_number]))
                    block_scores[row_number, excluded_mask] = -np.inf
            for row_number in range(len(sources)):
                block_selection = _select_top_indices(
                    block_indices,
                    block_scores[row_number],
                    limit,
                    self.anime_ids,
                )
                if block_selection.size == 0:
                    continue
                combined_scores = np.concatenate((top_scores[row_number], block_scores[row_number, block_selection]))
                combined_indices = np.concatenate((top_indices[row_number], block_indices[block_selection]))
                selection = _select_top_indices(combined_indices, combined_scores, limit, self.anime_ids)
                top_scores[row_number] = -np.inf
                top_indices[row_number] = -1
                top_scores[row_number, : len(selection)] = combined_scores[selection]
                top_indices[row_number, : len(selection)] = combined_indices[selection]

        output: list[tuple[tuple[int, float], ...]] = []
        for row_number in range(len(sources)):
            valid = np.isfinite(top_scores[row_number])
            indices = top_indices[row_number, valid]
            scores = top_scores[row_number, valid]
            order = np.lexsort((self.anime_ids[indices], -scores))
            output.append(
                tuple(
                    (int(self.anime_ids[index]), float(scores[position]))
                    for position, index in zip(order, indices[order], strict=True)
                )
            )
        return tuple(output)

    def _source_weight_totals(self, source_indices: Sequence[int]) -> np.ndarray:
        return np.full(
            len(source_indices),
            sum(property_spec.weight for property_spec in self.properties),
            dtype=np.float64,
        )

    def _semantic_candidates(self, source_indices: Sequence[int], *, required: bool) -> np.ndarray | None:
        if not required:
            return None
        semantic_blocks = [self.blocks[name].row_available for name in SEMANTIC_SYNOPSIS_BLOCKS if name in self.blocks]
        if not semantic_blocks:
            return np.zeros(len(source_indices), dtype=bool)
        available = np.logical_or.reduce(semantic_blocks)
        return available[list(source_indices)]

    def _score_block_many(
        self,
        source_indices: Sequence[int],
        start: int,
        stop: int,
        candidate_mask: np.ndarray | None,
        semantic_candidates: np.ndarray | None,
        source_weights: np.ndarray,
        source_available_by_block: dict[str, np.ndarray] | None = None,
        *,
        require_content: bool,
        renormalize_available: bool,
        precomputed_embedding_scores: np.ndarray | None = None,
    ) -> np.ndarray:
        scores = np.zeros((len(source_indices), stop - start), dtype=np.float64)
        totals = np.zeros_like(scores)
        content = np.zeros_like(scores)
        semantic_pair_available: np.ndarray | None = None
        for property_spec in self.properties:
            name = property_spec.name
            weight = property_spec.weight
            if weight <= 0.0:
                continue
            if name == SYNOPSIS_V2_PROPERTY:
                values, usable_values = self._semantic_synopsis_similarities_many(
                    source_indices,
                    start,
                    stop,
                    precomputed_embedding_scores=precomputed_embedding_scores,
                )
                semantic_pair_available = usable_values
                scores[usable_values] += weight * values[usable_values]
                totals[usable_values] += weight
                if property_spec.contributes_to_content:
                    content[usable_values] += weight
                continue
            block = self.blocks.get(name)
            if block is None:
                continue
            source_available = (
                source_available_by_block[name]
                if source_available_by_block is not None
                else block.row_available[list(source_indices)]
            )
            if not np.any(source_available):
                continue
            values = block.similarities_many(source_indices, property_spec.metric, start, stop)
            usable = block.pair_available_many(source_indices, start, stop)
            usable_values = usable & source_available[:, None]
            scores[usable_values] += weight * values[usable_values]
            totals[usable_values] += weight
            if property_spec.contributes_to_content:
                content[usable_values] += weight
        valid = totals > 0.0
        if require_content:
            valid &= content >= MIN_CONTENT_WEIGHT
        if semantic_candidates is not None:
            valid &= semantic_candidates[:, None]
            if semantic_pair_available is None:
                _, semantic_pair_available = self._semantic_synopsis_similarities_many(source_indices, start, stop)
            valid &= semantic_pair_available
        if candidate_mask is not None:
            valid &= candidate_mask[start:stop][None, :]
        valid &= np.isfinite(scores) & (scores > 0.0)
        denominators = totals if renormalize_available else source_weights[:, None]
        return np.divide(scores, denominators, out=np.full_like(scores, -np.inf), where=valid).astype(np.float32)


def _validate_source_indices(source_indices: Sequence[int], catalogue_size: int) -> None:
    if any(index < 0 or index >= catalogue_size for index in source_indices):
        raise IndexError('source row is outside the index')


def _validate_candidate_mask(candidate_mask: np.ndarray | None, expected_shape: tuple[int, ...]) -> None:
    if candidate_mask is not None and candidate_mask.shape != expected_shape:
        raise ValueError('candidate mask must align with the weighted index')


def weighted_similarity(
    bundle: FeatureBundle,
    left_index: int,
    right_index: int,
    *,
    weights: Mapping[str, float] = V2_WEIGHTS,
    metrics: Mapping[str, SimilarityName] = V2_METRICS,
    properties: Sequence[SimilarityProperty] | None = None,
    availability_policy: AvailabilityPolicy | None = None,
) -> float:
    """Return pairwise weighted similarity with missing properties scored as zero."""
    if left_index < 0 or right_index < 0 or left_index >= bundle.anime_ids.size or right_index >= bundle.anime_ids.size:
        raise IndexError('feature row is outside the bundle')
    active_properties = (
        tuple(properties)
        if properties is not None
        else default_similarity_properties(dict(weights), dict(metrics), CONTENT_BLOCKS)
    )
    _validate_similarity_properties(active_properties)
    blocks = {block.name: block for block in bundle.blocks}
    available: list[tuple[float, float]] = []
    content_weight = 0.0
    for property_spec in active_properties:
        weight = property_spec.weight
        block = blocks.get(property_spec.name)
        if weight == 0.0:
            continue
        if property_spec.name == SYNOPSIS_V2_PROPERTY:
            similarity = _semantic_synopsis_pair_similarity(blocks, left_index, right_index, availability_policy)
        elif block is not None:
            similarity = _property_similarity(block, left_index, right_index, property_spec, availability_policy)
        else:
            similarity = None
        if similarity is None:
            continue
        if property_spec.contributes_to_content:
            content_weight += weight
        available.append((weight, similarity))
    total_weight = sum(property_spec.weight for property_spec in active_properties)
    if total_weight == 0.0 or content_weight < MIN_CONTENT_WEIGHT:
        raise ValueError('anime pair has no comparable feature families')
    return sum(weight * similarity for weight, similarity in available) / total_weight


def _property_similarity(
    block: FeatureBlock,
    left_index: int,
    right_index: int,
    property_spec: SimilarityProperty,
    availability_policy: AvailabilityPolicy | None,
) -> float | None:
    """Return one comparable feature-family score, or ``None`` when unavailable."""
    row_available = block.availability(availability_policy)
    if not row_available[left_index] or not row_available[right_index]:
        return None

    left = block.dense_row(left_index)
    right = block.dense_row(right_index)
    if property_spec.name == 'numeric' and block.dimension_available is not None:
        shared_dimensions = block.dimension_available[left_index] & block.dimension_available[right_index]
        numeric_distance = _masked_numeric_distance(left, right, shared_dimensions)
        return distance_to_similarity(numeric_distance, property_spec.metric) if numeric_distance is not None else None
    if _is_unavailable(left) or _is_unavailable(right):
        return None
    return similarity_score(left, right, property_spec.metric)


def _semantic_synopsis_pair_similarity(
    blocks: Mapping[str, FeatureBlock],
    left_index: int,
    right_index: int,
    availability_policy: AvailabilityPolicy | None,
) -> float | None:
    scores: list[float] = []
    usable_count = 0
    for name in SEMANTIC_SYNOPSIS_BLOCKS:
        block = blocks.get(name)
        if block is None:
            scores.append(0.0)
            continue
        row_available = block.availability(availability_policy)
        if not row_available[left_index] or not row_available[right_index]:
            scores.append(0.0)
            continue
        usable_count += 1
        scores.append(
            max(
                similarity_score(block.dense_row(left_index), block.dense_row(right_index), Similarity.COSINE),
                0.0,
            )
        )
    return sum(scores) / usable_count if usable_count > 0 else None


def _validate_similarity_properties(properties: Sequence[SimilarityProperty]) -> None:
    """Reject ambiguous or unusable weighted similarity configurations."""
    names = tuple(property_spec.name for property_spec in properties)
    if len(set(names)) != len(names):
        raise ValueError('similarity property names must be unique')
    if not any(property_spec.weight > 0.0 for property_spec in properties):
        raise ValueError('weights must contain at least one positive, non-negative value')


def _is_unavailable(value: np.ndarray) -> bool:
    return value.size == 0 or not np.any(value)
