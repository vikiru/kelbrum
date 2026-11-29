"""Shared top-k selection and limit validation helpers for retrieval indexes."""

import numpy as np
from numpy.typing import NDArray


def validate_limit(limit: int) -> None:
    """Validate that a retrieval limit is positive."""
    if limit <= 0:
        raise ValueError('limit must be positive')


def select_top_indices(
    candidate_indices: NDArray[np.integer],
    scores: NDArray[np.floating],
    limit: int,
    anime_ids: NDArray[np.integer],
) -> NDArray[np.integer]:
    """Return input positions by descending score and then ascending anime ID.

    Exclude non-positive or non-finite scores and negative candidate indices.
    """
    validate_limit(limit)
    valid = np.isfinite(scores) & (scores > 0.0) & (candidate_indices >= 0)
    positions = np.flatnonzero(valid)
    candidates = candidate_indices[valid]
    if candidates.size == 0:
        return np.empty(0, dtype=np.intp)
    valid_scores = scores[positions]
    if candidates.size <= limit:
        return _lexsort_positions(positions, candidates, valid_scores, anime_ids)

    # Partition finds the cutoff cheaply. Resolve ties by ID before truncation.
    threshold = np.partition(valid_scores, -limit)[-limit]
    above = positions[valid_scores > threshold]
    tied = positions[valid_scores == threshold]
    remaining = limit - above.size
    tied_order = _lexsort_positions(tied, candidate_indices[tied], scores[tied], anime_ids)
    selected = np.concatenate((above, tied_order[:remaining]))
    return _lexsort_positions(selected, candidate_indices[selected], scores[selected], anime_ids)


def _lexsort_positions(
    positions: NDArray[np.intp],
    candidates: NDArray[np.integer],
    scores: NDArray[np.floating],
    anime_ids: NDArray[np.integer],
) -> NDArray[np.intp]:
    return positions[np.lexsort((anime_ids[candidates], -scores))]
