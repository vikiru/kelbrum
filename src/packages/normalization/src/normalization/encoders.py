"""Reusable categorical and bucket normalization transforms."""

from collections.abc import Iterable, Sequence

import numpy as np
from scipy.sparse import csr_matrix
from sklearn.preprocessing import MultiLabelBinarizer


def one_hot(values: Sequence[str | None]) -> tuple[csr_matrix, tuple[str, ...]]:
    """Encode one categorical value per row, leaving missing/unknown values as all-zero rows."""
    if not values:
        return csr_matrix((0, 0), dtype=np.float32), ()
    cleaned = [_clean_value(value) for value in values]
    vocab = tuple(sorted({value for value in cleaned if value}))
    if not vocab:
        return csr_matrix((len(values), 0), dtype=np.float32), ()
    col_by_label = {label: index for index, label in enumerate(vocab)}
    row_indices: list[int] = []
    col_indices: list[int] = []
    for row_index, label in enumerate(cleaned):
        col = col_by_label.get(label)
        if col is not None:
            row_indices.append(row_index)
            col_indices.append(col)
    data = np.ones(len(row_indices), dtype=np.float32)
    matrix = csr_matrix((data, (row_indices, col_indices)), shape=(len(values), len(vocab)), dtype=np.float32)
    return matrix, vocab


def multi_hot(values: Iterable[Iterable[str | None] | None]) -> tuple[csr_matrix, tuple[str, ...]]:
    """Encode deterministic set membership as a sparse binary matrix."""
    rows = [clean_labels(row) for row in values]
    encoder = MultiLabelBinarizer(sparse_output=True)
    matrix = csr_matrix(encoder.fit_transform(rows), dtype=np.float32)
    return matrix, tuple(str(name) for name in encoder.classes_)


def clean_labels(values: Iterable[str | None] | None) -> tuple[str, ...]:
    """Normalize optional list-valued categorical fields, stripping missing-value sentinels."""
    if values is None:
        return ()
    return tuple(sorted({cleaned for value in values if (cleaned := _clean_value(value))}))


def _clean_value(value: str | None) -> str:
    if not value or value.strip().lower() in {'unknown', 'n/a', 'not available'}:
        return ''
    return value.strip()
