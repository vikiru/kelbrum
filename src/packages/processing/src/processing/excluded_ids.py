"""Curated catalogue exclusion IDs loaded from the manual JSONL registry."""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import TYPE_CHECKING

import msgspec

from config.manual_data import manual_excluded_ids_jsonl_path

if TYPE_CHECKING:
    from pathlib import Path


class ExclusionReason(StrEnum):
    """Canonical reason why an anime ID is excluded from the active catalogue."""

    NON_NARRATIVE = 'non-narrative'
    EXCLUDED_ECCHI = 'excluded-ecchi'


class ExclusionRecord(msgspec.Struct, frozen=True):
    """Single curated exclusion entry from ``anime_excluded_ids.jsonl``."""

    id: int
    reason: ExclusionReason


_RECORD_DECODER = msgspec.json.Decoder(ExclusionRecord)


@lru_cache(maxsize=4)
def load_excluded_ids_by_reason(path: Path | None = None) -> tuple[frozenset[int], frozenset[int]]:
    """Load curated excluded anime IDs grouped into ``(non_narrative_ids, ecchi_ids)``."""
    registry_path = path if path is not None else manual_excluded_ids_jsonl_path()
    if not registry_path.is_file():
        return frozenset(), frozenset()

    non_narrative_ids: set[int] = set()
    ecchi_ids: set[int] = set()
    with registry_path.open('rb') as handle:
        for line_number, raw_line in enumerate(handle, start=1):
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                record = _RECORD_DECODER.decode(stripped)
            except msgspec.DecodeError as error:
                raise ValueError(f'Invalid exclusion record at {registry_path}:{line_number}') from error
            if record.reason is ExclusionReason.NON_NARRATIVE:
                non_narrative_ids.add(record.id)
            elif record.reason is ExclusionReason.EXCLUDED_ECCHI:
                ecchi_ids.add(record.id)

    return frozenset(non_narrative_ids), frozenset(ecchi_ids)


EXCLUDED_MEDIA_IDS, EXCLUDED_ECCHI_IDS = load_excluded_ids_by_reason()
EXCLUDED_IDS: frozenset[int] = EXCLUDED_MEDIA_IDS | EXCLUDED_ECCHI_IDS

__all__ = [
    'EXCLUDED_ECCHI_IDS',
    'EXCLUDED_IDS',
    'EXCLUDED_MEDIA_IDS',
    'ExclusionReason',
    'ExclusionRecord',
    'load_excluded_ids_by_reason',
]
