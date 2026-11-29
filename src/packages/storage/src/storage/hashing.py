"""Streaming file hashing primitives."""

from functools import lru_cache
from hashlib import file_digest
from pathlib import Path

from storage.errors import StorageError, require_artifact

DEFAULT_HASH_CHUNK_SIZE = 1024 * 1024


@lru_cache(maxsize=2048)
def _cached_sha256_file(resolved_path: Path, mtime_ns: int, size: int) -> str:
    # Both stat values belong to the cache key even though hashing only needs the path.
    del mtime_ns, size
    try:
        with resolved_path.open('rb') as stream:
            return file_digest(stream, 'sha256').hexdigest()
    except OSError as error:
        raise StorageError(f'failed to hash artifact: {resolved_path}') from error


def sha256_file(path: Path, *, chunk_size: int = DEFAULT_HASH_CHUNK_SIZE) -> str:
    """Return a SHA-256 digest without materializing the file in memory (cached by path, mtime, and size)."""
    # Keep validating the public argument. file_digest chooses its own buffer size.
    if chunk_size < 1:
        raise ValueError('chunk_size must be positive')
    resolved = path.resolve()
    require_artifact(resolved, 'File')
    try:
        stat = resolved.stat()
    except OSError as error:
        raise StorageError(f'failed to stat artifact: {resolved}') from error
    return _cached_sha256_file(resolved, stat.st_mtime_ns, stat.st_size)
