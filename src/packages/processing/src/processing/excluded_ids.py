"""Curated catalogue exclusion IDs loaded from the manual JSONL registry."""

from enum import StrEnum
from functools import lru_cache
from pathlib import Path

import msgspec

from config.manual_data import manual_excluded_ids_jsonl_path
from storage.errors import StorageError
from storage.jsonl_io import read_jsonl


class ExclusionReason(StrEnum):
    """Canonical reason why an anime ID is excluded from the active catalogue."""

    NON_NARRATIVE = 'non-narrative'
    EXCLUDED_ECCHI = 'excluded-ecchi'


class ExclusionRecord(msgspec.Struct, frozen=True):
    """Single curated exclusion entry from ``anime_excluded_ids.jsonl``."""

    id: int
    reason: ExclusionReason


@lru_cache(maxsize=8)
def _cached_load_excluded_ids(resolved_path: Path, mtime_ns: int, size: int) -> frozenset[int]:
    del mtime_ns, size
    try:
        records = read_jsonl(resolved_path, ExclusionRecord)
    except StorageError as error:
        raise ValueError(str(error)) from error
    return frozenset(r.id for r in records)


def get_excluded_ids(path: Path | None = None) -> frozenset[int]:
    """Return the union of all curated excluded anime IDs."""
    registry_path = path if path is not None else manual_excluded_ids_jsonl_path()
    if not registry_path.is_file():
        return frozenset()
    resolved = registry_path.resolve()
    stat = resolved.stat()
    return _cached_load_excluded_ids(resolved, stat.st_mtime_ns, stat.st_size)


__all__ = [
    'ExclusionReason',
    'ExclusionRecord',
    'get_excluded_ids',
]
