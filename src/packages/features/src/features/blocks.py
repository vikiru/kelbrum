"""Deterministic feature blocks with explicit metadata."""

from collections.abc import Callable

import msgspec
import numpy as np
from numpy.typing import NDArray
from scipy.sparse import csr_matrix

AvailabilityPolicy = Callable[['FeatureBlock'], NDArray[np.bool_]]


class FeatureBlock(msgspec.Struct, frozen=True):
    """Row-aligned feature matrix (dense or sparse) with explicit row/dimension availability masks."""

    name: str
    kind: str
    values: NDArray[np.floating] | csr_matrix
    column_names: tuple[str, ...]
    source_properties: tuple[str, ...]
    row_available: NDArray[np.bool_] | None = None
    dimension_available: NDArray[np.bool_] | None = None

    def availability(self, policy: AvailabilityPolicy | None = None) -> NDArray[np.bool_]:
        """Return explicit row availability, deriving it from non-zero values when absent."""
        available = policy(self) if policy is not None else self._inferred_availability()
        if available.shape != (self.values.shape[0],):
            raise ValueError(f'feature availability does not match block rows: {self.name}')
        return np.asarray(available, dtype=bool)

    def dense_row(self, index: int) -> NDArray[np.float64]:
        """Return one feature row in the dense numeric form used by scalar metrics."""
        value = self.values[index]
        if isinstance(value, csr_matrix):
            return np.asarray(value.toarray(), dtype=np.float64).ravel()
        return np.asarray(value, dtype=np.float64).ravel()

    def _inferred_availability(self) -> NDArray[np.bool_]:
        if self.row_available is not None:
            if self.row_available.shape != (self.values.shape[0],):
                raise ValueError(f'feature availability does not match block rows: {self.name}')
            return self.row_available
        if isinstance(self.values, csr_matrix):
            return np.asarray(self.values.getnnz(axis=1) > 0).ravel()
        dense = np.asarray(self.values)
        if self.dimension_available is not None:
            return np.any(np.isfinite(dense) & (dense != 0), axis=1)
        return np.all(np.isfinite(dense), axis=1) & np.any(dense != 0, axis=1)


class FeatureBundle(msgspec.Struct, frozen=True):
    """Immutable collection of row-aligned FeatureBlocks for one catalogue snapshot."""

    anime_ids: NDArray[np.int64]
    blocks: tuple[FeatureBlock, ...]

    def __post_init__(self) -> None:
        if self.anime_ids.ndim != 1:
            raise ValueError('anime_ids must be one-dimensional')
        if any(block.values.shape[0] != self.anime_ids.shape[0] for block in self.blocks):
            raise ValueError('every feature block must preserve anime-ID alignment')
        if len(np.unique(self.anime_ids)) != self.anime_ids.size:
            raise ValueError('anime_ids must be unique')
        if any(block.values.shape[1] != len(block.column_names) for block in self.blocks):
            raise ValueError('feature column metadata must match matrix width')
        for block in self.blocks:
            if block.row_available is not None and block.row_available.shape != self.anime_ids.shape:
                raise ValueError(f'feature availability must align with anime IDs: {block.name}')
            if block.dimension_available is not None and block.dimension_available.shape != block.values.shape:
                raise ValueError(f'feature dimension availability must align with values: {block.name}')

    def block(self, name: str) -> FeatureBlock | None:
        """Return one named block without exposing the bundle's storage details."""
        return next((block for block in self.blocks if block.name == name), None)
