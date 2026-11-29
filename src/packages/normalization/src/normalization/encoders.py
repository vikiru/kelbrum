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
    labels = tuple(sorted({value for value in cleaned if value}))
    if not labels:
        return csr_matrix((len(values), 0), dtype=np.float32), ()
    column_by_label = {label: index for index, label in enumerate(labels)}
    row_indices: list[int] = []
    column_indices: list[int] = []
    for row_index, label in enumerate(cleaned):
        column_index = column_by_label.get(label)
        if column_index is not None:
            row_indices.append(row_index)
            column_indices.append(column_index)
    indicator_values = np.ones(len(row_indices), dtype=np.float32)
    matrix = csr_matrix(
        (indicator_values, (row_indices, column_indices)), shape=(len(values), len(labels)), dtype=np.float32
    )
    return matrix, labels


def multi_hot(values: Iterable[Iterable[str | None] | None]) -> tuple[csr_matrix, tuple[str, ...]]:
    """Encode set membership with one row per input and columns in sorted label order."""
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
    label = (value or '').strip()
    if label.lower() in {'unknown', 'n/a', 'not available'}:
        return ''
    return label
