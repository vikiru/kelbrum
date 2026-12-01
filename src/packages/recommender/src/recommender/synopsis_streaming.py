"""Streaming top-k merge helpers for sparse CSR and CUDA dense synopsis retrieval."""

from collections.abc import Sequence
from typing import Any

import numpy as np
from numpy.typing import NDArray
from scipy.sparse import csr_matrix

from recommender._selection import select_top_indices as _select_top_indices


def merge_topk_row(
    anime_ids: NDArray[np.int64],
    top_scores: NDArray[np.float32],
    top_indices: NDArray[np.int32],
    row_number: int,
    candidate_indices: NDArray[np.int32],
    candidate_scores: NDArray[np.float32],
    limit: int,
) -> None:
    """Merge a block's candidate scores into one source row's running top-k buffer."""
    combined_scores = np.concatenate((top_scores[row_number], candidate_scores))
    combined_indices = np.concatenate((top_indices[row_number], candidate_indices))
    selection = _select_top_indices(combined_indices, combined_scores, limit, anime_ids)
    top_scores[row_number] = -np.inf
    top_indices[row_number] = -1
    top_scores[row_number, : len(selection)] = combined_scores[selection]
    top_indices[row_number, : len(selection)] = combined_indices[selection]


def merge_sparse_streaming_block(
    sparse_block: csr_matrix,
    *,
    anime_ids: NDArray[np.int64],
    available: NDArray[np.bool_],
    start: int,
    sources: tuple[int, ...],
    limit: int,
    top_scores: NDArray[np.float32],
    top_indices: NDArray[np.int32],
    excluded_row_masks_by_source: Sequence[NDArray[np.bool_] | None] | None,
    excluded_tuples: tuple[tuple[int, ...], ...] | None,
) -> None:
    """Merge a sparse CSR similarity block without densifying."""
    for row_number, source_index in enumerate(sources):
        if not available[source_index]:
            continue
        row_start = int(sparse_block.indptr[row_number])
        row_end = int(sparse_block.indptr[row_number + 1])
        if row_start == row_end:
            continue
        candidate_indices = np.asarray(sparse_block.indices[row_start:row_end], dtype=np.int32) + start
        row_scores = np.asarray(sparse_block.data[row_start:row_end], dtype=np.float32)
        valid = (
            np.isfinite(row_scores)
            & (row_scores > 0.0)
            & available[candidate_indices]
            & (candidate_indices != source_index)
        )
        if (
            excluded_row_masks_by_source is not None
            and (row_mask := excluded_row_masks_by_source[row_number]) is not None
        ):
            valid &= ~row_mask[candidate_indices]
        elif excluded_tuples is not None and excluded_tuples[row_number]:
            valid &= ~np.isin(anime_ids[candidate_indices], excluded_tuples[row_number])
        if valid.any():
            merge_topk_row(
                anime_ids,
                top_scores,
                top_indices,
                row_number,
                candidate_indices[valid],
                row_scores[valid],
                limit,
            )


def merge_cuda_streaming_block(
    *,
    torch: Any,
    anime_ids: NDArray[np.int64],
    available: NDArray[np.bool_],
    gpu_matrix: Any,
    gpu_source_matrix: Any,
    gpu_hubness: Any,
    gpu_available: Any,
    start: int,
    stop: int,
    sources: tuple[int, ...],
    limit: int,
    top_scores: NDArray[np.float32],
    top_indices: NDArray[np.int32],
    excluded_row_masks_by_source: Sequence[NDArray[np.bool_] | None] | None,
    excluded_tuples: tuple[tuple[int, ...], ...] | None,
) -> None:
    """Compute a dense CUDA similarity block and pull only top-k candidates to CPU."""
    gpu_scores = torch.matmul(gpu_source_matrix, gpu_matrix[start:stop].T)
    if gpu_hubness is not None:
        gpu_scores = gpu_scores - gpu_hubness[None, start:stop]
    if gpu_available is not None:
        gpu_scores[:, ~gpu_available[start:stop]] = float('-inf')
    for row_number, source_index in enumerate(sources):
        source_offset = source_index - start
        if 0 <= source_offset < (stop - start):
            gpu_scores[row_number, source_offset] = float('-inf')
        if not available[source_index]:
            gpu_scores[row_number, :] = float('-inf')
        if (
            excluded_row_masks_by_source is not None
            and (row_mask := excluded_row_masks_by_source[row_number]) is not None
        ):
            gpu_scores[row_number, torch.from_numpy(row_mask[start:stop]).cuda()] = float('-inf')
        elif excluded_tuples is not None and excluded_tuples[row_number]:
            excluded_mask = np.isin(anime_ids[start:stop], excluded_tuples[row_number])
            gpu_scores[row_number, torch.from_numpy(excluded_mask).cuda()] = float('-inf')
    gpu_scores = torch.where(gpu_scores > 0.0, gpu_scores, float('-inf'))
    top_vals, top_cols = torch.topk(gpu_scores, k=min(limit, stop - start), dim=1)
    block_top_scores = np.asarray(top_vals.cpu().numpy(), dtype=np.float32)
    block_top_indices = np.asarray(top_cols.cpu().numpy(), dtype=np.int32) + start
    for row_number in range(len(sources)):
        row_scores = block_top_scores[row_number]
        valid = np.isfinite(row_scores) & (row_scores > 0.0)
        if valid.any():
            merge_topk_row(
                anime_ids,
                top_scores,
                top_indices,
                row_number,
                block_top_indices[row_number, valid],
                row_scores[valid],
                limit,
            )
