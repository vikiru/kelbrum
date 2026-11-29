"""Atomic dense numerical persistence."""

from pathlib import Path

import numpy as np
from numpy.typing import NDArray

from storage.atomic import write_atomic
from storage.errors import CorruptArtifactError, require_artifact


def write_array(path: Path, values: NDArray[np.generic]) -> None:
    """Atomically write a NumPy array."""

    def write_values(temporary_path: Path) -> None:
        with temporary_path.open('wb') as stream:
            np.save(stream, values, allow_pickle=False)

    write_atomic(path, write_values)


def read_array(path: Path) -> NDArray[np.generic]:
    """Read a dense NumPy array and normalize missing or corrupt storage errors."""
    require_artifact(path, 'Array')
    try:
        return np.load(path, allow_pickle=False)
    except (OSError, ValueError, EOFError) as error:
        raise CorruptArtifactError(f'Could not read array artifact: {path}') from error
