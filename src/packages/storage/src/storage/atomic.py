"""Shared atomic file replacement primitive."""

import logging
import os
import tempfile
from collections.abc import Callable
from pathlib import Path

_log = logging.getLogger(__name__)


def write_atomic(path: Path, writer: Callable[[Path], object]) -> None:
    """Write a temporary sibling, flush it, then replace the destination."""
    path.parent.mkdir(parents=True, exist_ok=True)
    # Leave room for the random portion of the temporary name.
    descriptor, temporary_name = tempfile.mkstemp(prefix=f'.{path.name[:48]}.', suffix=path.suffix, dir=path.parent)
    os.close(descriptor)
    temporary_path = Path(temporary_name)
    try:
        writer(temporary_path)
        temporary_path.chmod(0o644)
        with temporary_path.open('rb') as stream:
            os.fsync(stream.fileno())
        temporary_path.replace(path)
        _fsync_directory(path.parent)
    except BaseException:
        try:
            temporary_path.unlink(missing_ok=True)
        except OSError as cleanup_error:
            _log.warning('Failed to clean up temporary file %s: %s', temporary_path, cleanup_error)
        raise


def _fsync_directory(directory: Path) -> None:
    """Flush the replacement directory entry where directory fsync is supported."""
    try:
        dir_fd = os.open(directory, os.O_RDONLY)
    except OSError as error:
        _log.debug('Directory fsync open skipped for %s: %s', directory, error)
        return
    try:
        os.fsync(dir_fd)
    except OSError as error:
        _log.debug('Directory fsync skipped for %s: %s', directory, error)
    finally:
        os.close(dir_fd)
