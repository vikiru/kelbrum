"""Synopsis retrieval path index (TF-IDF, BM25, char TF-IDF, LSA, and dense embeddings)."""

from collections.abc import Sequence
from functools import lru_cache
from typing import Any, Final, cast

import numpy as np
from numpy.typing import NDArray
from scipy.sparse import csr_matrix

from features.synopsis import LatentConfig, TfidfConfig, bm25, char_tfidf, lsa, tfidf
from recommender._selection import select_top_indices as _select_top_indices
from recommender._selection import validate_limit as _validate_limit
from recommender.synopsis_streaming import (
    merge_cuda_streaming_block,
    merge_sparse_streaming_block,
    merge_topk_row,
)
from recommender.union import RetrievalPath


@lru_cache(maxsize=1)
def _cuda_torch() -> Any | None:
    """Return the torch module when CUDA is available, lazily avoiding import-time driver probes."""
    try:
        import torch  # noqa: PLC0415
    except ImportError:
        return None
    return torch if torch.cuda.is_available() else None


FloatVector = NDArray[np.float32]
_MATRIX_DIMENSIONS = 2
MAX_FULL_MATRIX_SCORE_BYTES = 128 * 1024 * 1024
_EMBEDDING_HUBNESS_ALPHA: Final[float] = 0.35
_EMBEDDING_HUBNESS_QUANTILE: Final[float] = 0.75
_MIN_HUBNESS_CATALOGUE_SIZE: Final[int] = 64


def _compute_excess_hubness_penalty(
    embeddings: FloatVector,
    available_mask: NDArray[np.bool_] | None = None,
) -> FloatVector | None:
    """Return per-candidate penalty for synopses whose mean catalogue cosine exceeds p75."""
    finite_mask = np.isfinite(embeddings).all(axis=1)
    effective_mask = finite_mask if available_mask is None else (available_mask & finite_mask)
    valid_embeddings = embeddings[effective_mask]
    if valid_embeddings.shape[0] < _MIN_HUBNESS_CATALOGUE_SIZE:
        return None
    centroid = valid_embeddings.mean(axis=0, dtype=np.float32)
    valid_mean_cosine = valid_embeddings @ centroid
    threshold = float(np.quantile(valid_mean_cosine, _EMBEDDING_HUBNESS_QUANTILE))
    # Dampen only top-quartile anisotropy hubs so normal candidates and cosine gates stay calibrated.
    mean_catalogue_cosine = embeddings @ centroid
    penalty = (_EMBEDDING_HUBNESS_ALPHA * np.maximum(0.0, mean_catalogue_cosine - threshold)).astype(np.float32)
    return np.where(effective_mask, penalty, np.float32(0.0))


class SynopsisPathIndex:
    """Prepared synopsis matrices for independent lexical and latent paths."""

    def __init__(self, anime_ids: Sequence[int], texts: Sequence[str | None]) -> None:
        if len(anime_ids) != len(texts) or len(set(anime_ids)) != len(anime_ids):
            raise ValueError('anime IDs and synopsis rows must be aligned and unique')
        self.anime_ids = np.asarray(anime_ids, dtype=np.int64)
        self._texts = tuple(texts)
        self._available = np.asarray(
            [bool(text and text.strip()) for text in texts],
            dtype=bool,
        )
        self._features: dict[str, csr_matrix | FloatVector] = {}
        self._normalized_features: dict[str, FloatVector | csr_matrix] = {}
        self._cuda_tensors: dict[str, Any] = {}
        self._embedding_hubness_penalty: FloatVector | None = None
        self._embedding_hubness_computed: bool = False

    def fit_char_tfidf(
        self,
        *,
        ngram_range: tuple[int, int] = (3, 5),
        min_df: int = 5,
        max_df: float = 0.90,
        sublinear_tf: bool = True,
        max_features: int = 35_000,
    ) -> None:
        """Fit a character 3-5 n-gram TF-IDF sparse matrix."""
        self._features[RetrievalPath.CHAR_3_5G_TFIDF.value] = char_tfidf(
            self._texts,
            ngram_range=ngram_range,
            min_df=min_df,
            max_df=max_df,
            sublinear_tf=sublinear_tf,
            max_features=max_features,
        )
        self._normalized_features.pop(RetrievalPath.CHAR_3_5G_TFIDF, None)

    def fit_char_tfidf_matrix(self, values: csr_matrix) -> None:
        """Fit an already-generated, row-aligned character TF-IDF matrix."""
        if values.shape[0] != self.anime_ids.size:
            raise ValueError('char TF-IDF matrix must align with anime IDs')
        self._features[RetrievalPath.CHAR_3_5G_TFIDF.value] = values
        self._normalized_features.pop(RetrievalPath.CHAR_3_5G_TFIDF, None)

    def fit_tfidf(self, config: TfidfConfig | None = None) -> None:
        self._features['tfidf'] = tfidf(self._texts, config).matrix
        self._normalized_features.pop('tfidf', None)

    def fit_bm25(self) -> None:
        self._features[RetrievalPath.BM25.value] = bm25(self._texts).matrix
        self._normalized_features.pop(RetrievalPath.BM25, None)

    def fit_bm25_matrix(self, values: csr_matrix) -> None:
        """Fit an already-generated, row-aligned BM25 matrix."""
        if values.shape[0] != self.anime_ids.size:
            raise ValueError('BM25 matrix must align with anime IDs')
        self._features[RetrievalPath.BM25.value] = values
        self._normalized_features.pop(RetrievalPath.BM25, None)

    def fit_lsa(
        self,
        tfidf_config: TfidfConfig | None = None,
        latent_config: LatentConfig | None = None,
    ) -> None:
        tfidf_features = tfidf(self._texts, tfidf_config)
        self._features[RetrievalPath.LSA.value] = lsa(tfidf_features, latent_config)
        self._normalized_features.pop(RetrievalPath.LSA, None)
        self._cuda_tensors.pop(RetrievalPath.LSA, None)

    def fit_lsa_matrix(self, values: FloatVector | np.ndarray) -> None:
        """Fit an already-generated, row-aligned LSA matrix."""
        if values.ndim != _MATRIX_DIMENSIONS or values.shape[0] != self.anime_ids.size:
            raise ValueError('LSA matrix must align with anime IDs')
        self._features[RetrievalPath.LSA.value] = np.asarray(values, dtype=np.float32)
        self._normalized_features.pop(RetrievalPath.LSA, None)
        self._cuda_tensors.pop(RetrievalPath.LSA, None)

    def fit_embedding_matrix(self, values: FloatVector) -> None:
        """Fit an already-generated, row-aligned embedding matrix."""
        if values.ndim != _MATRIX_DIMENSIONS or values.shape[0] != self.anime_ids.size:
            raise ValueError('embedding matrix must align with anime IDs')
        self._features[RetrievalPath.EMBEDDING.value] = np.asarray(values, dtype=np.float32)
        self._normalized_features.pop(RetrievalPath.EMBEDDING, None)
        self._cuda_tensors.pop(RetrievalPath.EMBEDDING, None)
        self._embedding_hubness_computed = False
        self._embedding_hubness_penalty = None

    def rank(
        self,
        path: str,
        source_index: int,
        *,
        limit: int = 300,
        excluded_ids: frozenset[int] = frozenset(),
    ) -> tuple[tuple[int, float], ...]:
        """Return one path's ranked IDs without mixing it with other paths."""
        _validate_limit(limit)
        normalized = self._normalized_path(path)
        if not 0 <= source_index < self.anime_ids.size:
            raise IndexError('source row is outside the synopsis index')
        if not self._available[source_index]:
            return ()
        if isinstance(normalized, csr_matrix):
            source_row = cast('csr_matrix', normalized.getrow(source_index))
            product = cast('csr_matrix', source_row @ normalized.T)
            row_indices = product.indices
            row_scores = np.asarray(product.data, dtype=np.float32)
            mask = (
                (row_indices != source_index)
                & self._available[row_indices]
                & np.isfinite(row_scores)
                & (row_scores > 0.0)
            )
            available = row_indices[mask]
            scores_for_available = row_scores[mask]
            if excluded_ids:
                keep = ~np.isin(self.anime_ids[available], tuple(excluded_ids))
                available = available[keep]
                scores_for_available = scores_for_available[keep]
            if available.size == 0:
                return ()
            selected_positions = _select_top_indices(available, scores_for_available, limit, self.anime_ids)
            indices = available[selected_positions]
            return tuple(
                (int(self.anime_ids[index]), float(scores_for_available[pos]))
                for pos, index in zip(selected_positions, indices, strict=True)
            )
        product = normalized @ normalized[source_index]
        scores = np.asarray(product, dtype=np.float32).ravel()
        if (hubness_penalty := self._embedding_hubness_vector(path, normalized)) is not None:
            scores = scores - hubness_penalty
        scores[source_index] = -np.inf
        available_mask = self._available & np.isfinite(scores) & (scores > 0.0)
        if excluded_ids:
            available_mask &= ~np.isin(self.anime_ids, tuple(excluded_ids))
        available = np.flatnonzero(available_mask)
        if available.size == 0:
            return ()
        selected_positions = _select_top_indices(available, scores[available], limit, self.anime_ids)
        indices = available[selected_positions]
        return tuple((int(self.anime_ids[index]), float(scores[index])) for index in indices)

    def _embedding_hubness_vector(
        self,
        path: str,
        normalized: NDArray[np.float32],
    ) -> NDArray[np.float32] | None:
        if path != RetrievalPath.EMBEDDING:
            return None
        if not self._embedding_hubness_computed:
            self._embedding_hubness_penalty = _compute_excess_hubness_penalty(normalized, self._available)
            self._embedding_hubness_computed = True
        return self._embedding_hubness_penalty

    def dense_similarity_block(self, path: str, source_indices: Sequence[int]) -> NDArray[np.float32]:
        """Compute the full B x N dense cosine matrix once for a source batch."""
        normalized = self._normalized_path(path)
        if isinstance(normalized, csr_matrix):
            raise TypeError(f'dense_similarity_block requires a dense path, got sparse path {path!r}')
        indices = self._validate_source_indices(source_indices)
        if not indices:
            return np.empty((0, self.anime_ids.size), dtype=np.float32)
        if (torch := _cuda_torch()) is not None:
            if path not in self._cuda_tensors:
                self._cuda_tensors[path] = torch.from_numpy(normalized).cuda()
            gpu_matrix = self._cuda_tensors[path]
            gpu_source_matrix = gpu_matrix[list(indices)]
            products = np.asarray(torch.matmul(gpu_source_matrix, gpu_matrix.T).cpu().numpy(), dtype=np.float32)
        else:
            products = np.asarray(normalized[list(indices)] @ normalized.T, dtype=np.float32)
        if (hubness_penalty := self._embedding_hubness_vector(path, normalized)) is not None:
            products -= hubness_penalty[None, :]
        if not np.all(self._available):
            products[:, ~self._available] = 0.0
            for row_number, source_index in enumerate(indices):
                if not self._available[source_index]:
                    products[row_number, :] = 0.0
        return products

    def rank_many(
        self,
        path: str,
        source_indices: Sequence[int],
        *,
        limit: int = 300,
        excluded_ids_by_source: Sequence[frozenset[int]] | None = None,
        excluded_row_masks_by_source: Sequence[NDArray[np.bool_] | None] | None = None,
        precomputed_scores: NDArray[np.float32] | None = None,
    ) -> tuple[tuple[tuple[int, float], ...], ...]:
        """Rank a source batch with one sparse matrix multiplication."""
        _validate_limit(limit)
        normalized = self._normalized_path(path)
        indices = self._validate_source_indices(source_indices)
        if not indices:
            return ()
        _validate_excluded_ids(excluded_ids_by_source, len(indices))
        if precomputed_scores is not None:
            products: csr_matrix | NDArray[np.float32] = precomputed_scores
        elif isinstance(normalized, csr_matrix):
            normalized_source_matrix = cast('csr_matrix', normalized[list(indices)])
            products = normalized_source_matrix @ normalized.T
        else:
            products = self.dense_similarity_block(path, indices)
        output: list[tuple[tuple[int, float], ...]] = []
        for row_number, source_index in enumerate(indices):
            if not self._available[source_index]:
                output.append(())
                continue
            if isinstance(products, csr_matrix):
                start = int(products.indptr[row_number])
                end = int(products.indptr[row_number + 1])
                col_indices = products.indices[start:end]
                col_scores = np.asarray(products.data[start:end], dtype=np.float32)
                mask = (
                    (col_indices != source_index)
                    & self._available[col_indices]
                    & np.isfinite(col_scores)
                    & (col_scores > 0.0)
                )
                available = col_indices[mask]
                available_scores = col_scores[mask]
                if (
                    excluded_row_masks_by_source is not None
                    and (row_mask := excluded_row_masks_by_source[row_number]) is not None
                ):
                    keep = ~row_mask[available]
                    available = available[keep]
                    available_scores = available_scores[keep]
                elif excluded_ids_by_source is not None and excluded_ids_by_source[row_number]:
                    keep = ~np.isin(self.anime_ids[available], tuple(excluded_ids_by_source[row_number]))
                    available = available[keep]
                    available_scores = available_scores[keep]
                if available.size == 0:
                    output.append(())
                    continue
                selected_positions = _select_top_indices(available, available_scores, limit, self.anime_ids)
                ranked = available[selected_positions]
                ranked_scores = available_scores[selected_positions]
                output.append(
                    tuple(
                        (int(self.anime_ids[anime_index]), float(similarity_score))
                        for anime_index, similarity_score in zip(ranked, ranked_scores, strict=True)
                    )
                )
                continue
            scores = np.asarray(products[row_number]).ravel().astype(np.float32, copy=False)
            valid_mask = self._available & np.isfinite(scores) & (scores > 0.0)
            valid_mask[source_index] = False
            row_mask = excluded_row_masks_by_source[row_number] if excluded_row_masks_by_source is not None else None
            if row_mask is not None:
                valid_mask &= ~row_mask
            available = np.flatnonzero(valid_mask)
            if row_mask is None and excluded_ids_by_source is not None:
                available = _remove_excluded(self.anime_ids, available, excluded_ids_by_source[row_number])
            if available.size == 0:
                output.append(())
                continue
            selected_positions = _select_top_indices(available, scores[available], limit, self.anime_ids)
            ranked = available[selected_positions]
            output.append(tuple((int(self.anime_ids[index]), float(scores[index])) for index in ranked))
        return tuple(output)

    def rank_many_adaptive(
        self,
        path: str,
        source_indices: Sequence[int],
        *,
        limit: int = 300,
        candidate_batch_size: int = 512,
        excluded_ids_by_source: Sequence[frozenset[int]] | None = None,
        excluded_row_masks_by_source: Sequence[NDArray[np.bool_] | None] | None = None,
        precomputed_scores: NDArray[np.float32] | None = None,
        max_score_bytes: int = MAX_FULL_MATRIX_SCORE_BYTES,
    ) -> tuple[tuple[tuple[int, float], ...], ...]:
        """Bound full-matrix scoring by its dense score buffer and fall back to streaming."""
        if max_score_bytes < 0:
            raise ValueError('maximum score buffer bytes cannot be negative')
        score_buffer_bytes = len(source_indices) * self.anime_ids.size * np.dtype(np.float32).itemsize
        if precomputed_scores is not None or score_buffer_bytes <= max_score_bytes:
            return self.rank_many(
                path,
                source_indices,
                limit=limit,
                excluded_ids_by_source=excluded_ids_by_source,
                excluded_row_masks_by_source=excluded_row_masks_by_source,
                precomputed_scores=precomputed_scores,
            )
        return self.rank_many_streaming(
            path,
            source_indices,
            limit=limit,
            candidate_batch_size=candidate_batch_size,
            excluded_ids_by_source=excluded_ids_by_source,
            excluded_row_masks_by_source=excluded_row_masks_by_source,
        )

    def rank_many_streaming(
        self,
        path: str,
        source_indices: Sequence[int],
        *,
        limit: int = 300,
        candidate_batch_size: int = 512,
        excluded_ids_by_source: Sequence[frozenset[int]] | None = None,
        excluded_row_masks_by_source: Sequence[NDArray[np.bool_] | None] | None = None,
    ) -> tuple[tuple[tuple[int, float], ...], ...]:
        """Rank sources by scanning bounded candidate blocks and retaining top-K state."""
        _validate_limit(limit)
        if candidate_batch_size < 1:
            raise ValueError('candidate_batch_size must be positive')
        normalized = self._normalized_path(path)
        sources = self._validate_source_indices(source_indices)
        _validate_excluded_ids(excluded_ids_by_source, len(sources))
        if not sources:
            return ()
        sub_sources = (
            cast('csr_matrix', normalized[list(sources)])
            if isinstance(normalized, csr_matrix)
            else normalized[list(sources)]
        )
        top_scores = np.full((len(sources), limit), -np.inf, dtype=np.float32)
        top_indices = np.full((len(sources), limit), -1, dtype=np.int32)
        gpu_matrix = None
        gpu_source_matrix = None
        if not isinstance(normalized, csr_matrix) and (torch := _cuda_torch()) is not None:
            if path not in self._cuda_tensors:
                self._cuda_tensors[path] = torch.from_numpy(normalized).cuda()
            gpu_matrix = self._cuda_tensors[path]
            gpu_source_matrix = gpu_matrix[list(sources)]
        excluded_tuples = (
            tuple(tuple(excluded_ids) if excluded_ids else () for excluded_ids in excluded_ids_by_source)
            if excluded_ids_by_source is not None
            else None
        )
        hubness_penalty = (
            None if isinstance(normalized, csr_matrix) else self._embedding_hubness_vector(path, normalized)
        )
        gpu_hubness = (
            torch.from_numpy(hubness_penalty).cuda()
            if hubness_penalty is not None and gpu_matrix is not None and torch is not None
            else None
        )
        gpu_available = (
            torch.from_numpy(self._available).cuda() if gpu_matrix is not None and torch is not None else None
        )
        for start in range(0, self.anime_ids.size, candidate_batch_size):
            stop = min(start + candidate_batch_size, self.anime_ids.size)
            if isinstance(normalized, csr_matrix):
                sub_candidates = cast('csr_matrix', normalized[start:stop])
                sparse_block = cast('csr_matrix', sub_sources @ sub_candidates.T)
                merge_sparse_streaming_block(
                    sparse_block,
                    anime_ids=self.anime_ids,
                    available=self._available,
                    start=start,
                    sources=sources,
                    limit=limit,
                    top_scores=top_scores,
                    top_indices=top_indices,
                    excluded_row_masks_by_source=excluded_row_masks_by_source,
                    excluded_tuples=excluded_tuples,
                )
                continue
            if gpu_matrix is not None and gpu_source_matrix is not None and torch is not None:
                merge_cuda_streaming_block(
                    torch=torch,
                    anime_ids=self.anime_ids,
                    available=self._available,
                    gpu_matrix=gpu_matrix,
                    gpu_source_matrix=gpu_source_matrix,
                    gpu_hubness=gpu_hubness,
                    gpu_available=gpu_available,
                    start=start,
                    stop=stop,
                    sources=sources,
                    limit=limit,
                    top_scores=top_scores,
                    top_indices=top_indices,
                    excluded_row_masks_by_source=excluded_row_masks_by_source,
                    excluded_tuples=excluded_tuples,
                )
                continue
            block = sub_sources @ normalized[start:stop].T
            values = np.asarray(block, dtype=np.float32).copy()
            if hubness_penalty is not None:
                values -= hubness_penalty[None, start:stop]
            block_indices = np.arange(start, stop, dtype=np.int32)
            values[:, ~self._available[start:stop]] = -np.inf
            for row_number, source_index in enumerate(sources):
                source_offset = source_index - start
                if 0 <= source_offset < values.shape[1]:
                    values[row_number, source_offset] = -np.inf
                if not self._available[source_index]:
                    values[row_number, :] = -np.inf
                if (
                    excluded_row_masks_by_source is not None
                    and (row_mask := excluded_row_masks_by_source[row_number]) is not None
                ):
                    values[row_number, row_mask[start:stop]] = -np.inf
                elif excluded_tuples is not None and excluded_tuples[row_number]:
                    excluded_mask = np.isin(self.anime_ids[start:stop], excluded_tuples[row_number])
                    values[row_number, excluded_mask] = -np.inf
            values[values <= 0.0] = -np.inf
            for row_number in range(len(sources)):
                row_similarities = values[row_number]
                positive_similarity_mask = np.isfinite(row_similarities) & (row_similarities > 0.0)
                if not positive_similarity_mask.any():
                    continue
                merge_topk_row(
                    self.anime_ids,
                    top_scores,
                    top_indices,
                    row_number,
                    block_indices[positive_similarity_mask],
                    row_similarities[positive_similarity_mask],
                    limit,
                )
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

    def pairwise_dense_similarities(
        self,
        path: str,
        source_index: int,
        target_indices: Sequence[int],
    ) -> np.ndarray:
        """Compute pairwise cosine similarities between a source index and multiple target indices."""
        if isinstance(target_indices, np.ndarray):
            target_array = (
                target_indices if target_indices.dtype == np.intp else target_indices.astype(np.intp, copy=False)
            )
        elif isinstance(target_indices, range) and target_indices == range(self.anime_ids.size):
            target_array = None
        else:
            targets = list(target_indices)
            if not targets:
                return np.zeros(0, dtype=np.float32)
            target_array = np.asarray(targets, dtype=np.intp)
        if target_array is not None and target_array.size == 0:
            return np.zeros(0, dtype=np.float32)
        if not 0 <= source_index < self.anime_ids.size:
            raise IndexError('source row is outside the synopsis index')
        if not self._available[source_index]:
            out_len = self.anime_ids.size if target_array is None else target_array.size
            return np.zeros(out_len, dtype=np.float32)
        normalized = self._normalized_path(path)
        if isinstance(normalized, csr_matrix):
            source_row = cast('csr_matrix', normalized.getrow(source_index))
            target_rows = normalized if target_array is None else cast('csr_matrix', normalized[target_array])
            sims = np.asarray((target_rows @ source_row.T).toarray(), dtype=np.float32).ravel()
        else:
            target_rows = normalized if target_array is None else normalized[target_array]
            sims = np.dot(target_rows, normalized[source_index])
            if not isinstance(sims, np.ndarray):
                sims = np.asarray(sims, dtype=np.float32)
            elif sims.dtype != np.float32:
                sims = sims.astype(np.float32, copy=False)
            if (hubness_penalty := self._embedding_hubness_vector(path, normalized)) is not None:
                sims = sims - (hubness_penalty if target_array is None else hubness_penalty[target_array])
        available = self._available if target_array is None else self._available[target_array]
        sims[~available] = 0.0
        np.maximum(sims, 0.0, out=sims)
        return sims

    @property
    def fitted_paths(self) -> tuple[str, ...]:
        """Return names of all currently fitted synopsis paths."""
        return tuple(self._features)

    def _normalized_path(self, path: str) -> FloatVector | csr_matrix:
        """Return a cached L2-normalized matrix for a fitted path."""
        values = self._features.get(path)
        if values is None:
            raise KeyError(f'synopsis path is not fitted: {path}')
        normalized = self._normalized_features.get(path)
        if normalized is None:
            normalized = _l2_normalize_rows(values)
            self._normalized_features[path] = normalized
        return normalized

    def _validate_source_indices(self, source_indices: Sequence[int]) -> tuple[int, ...]:
        """Normalize and validate source rows shared by batch ranking methods."""
        indices = tuple(source_indices)
        if any(index < 0 or index >= self.anime_ids.size for index in indices):
            raise IndexError('source row is outside the synopsis index')
        return indices


def build_synopsis_path_index(anime_ids: Sequence[int], texts: Sequence[str | None]) -> SynopsisPathIndex:
    """Create a synopsis index for later independent path fitting."""
    return SynopsisPathIndex(anime_ids, texts)


def _l2_normalize_rows(values: FloatVector | csr_matrix) -> FloatVector | csr_matrix:
    """L2-normalize each row of a dense or sparse matrix, leaving zero rows unchanged."""
    if isinstance(values, csr_matrix):
        row_norms = np.sqrt(values.multiply(values).sum(axis=1)).A1
        safe_norms = np.where(row_norms > 0.0, row_norms, 1.0)
        inv_norms = (1.0 / safe_norms).astype(values.dtype, copy=False)
        return values.multiply(inv_norms[:, None]).tocsr()
    dense = np.asarray(values, dtype=np.float32)
    row_norms = np.linalg.norm(dense, axis=1, keepdims=True)
    safe_norms = np.where(row_norms > 0.0, row_norms, 1.0)
    return (dense / safe_norms).astype(np.float32, copy=False)


def _validate_excluded_ids(excluded_ids_by_source: Sequence[frozenset[int]] | None, source_count: int) -> None:
    if excluded_ids_by_source is not None and len(excluded_ids_by_source) != source_count:
        raise ValueError('exclusion sets must align with source rows')


def _remove_excluded(
    anime_ids: NDArray[np.integer], candidate_indices: NDArray[np.integer], excluded_ids: frozenset[int]
) -> NDArray[np.integer]:
    if not excluded_ids:
        return candidate_indices
    return candidate_indices[~np.isin(anime_ids[candidate_indices], tuple(excluded_ids))]
