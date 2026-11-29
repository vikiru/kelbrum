"""Atomic resumable fetch state and immutable snapshot manifests."""

from datetime import UTC, datetime
from pathlib import Path

import msgspec

from storage.json_io import read_json, write_json


class FetchCheckpoint(msgspec.Struct, frozen=True):
    """Resume state for paginated catalogue fetches, including pages that need retrying."""

    mode: str
    route: str = 'tenrai-anime'
    profile: str = '-'
    next_page: int = 1
    completed_pages: tuple[int, ...] = ()
    failed_pages: tuple[int, ...] = ()
    total_pages: int | None = None
    total_anime: int | None = None
    filter_signature: tuple[tuple[str, str], ...] = ()
    output_path: str | None = None
    updated_at: str = msgspec.field(default_factory=lambda: datetime.now(UTC).isoformat())


class EnrichmentCheckpoint(msgspec.Struct, frozen=True):
    """Resume state for per-title enrichment and its partial output."""

    requested_ids: tuple[int, ...]
    completed_ids: tuple[int, ...] = ()
    failed_ids: tuple[int, ...] = ()
    partial_output_path: str | None = None
    route: str = 'tenrai-anime'
    profile: str = '-'
    schema_version: str = ''
    updated_at: str = msgspec.field(default_factory=lambda: datetime.now(UTC).isoformat())


class SnapshotManifest(msgspec.Struct, frozen=True):
    """Provenance and coverage of a persisted catalogue snapshot."""

    source_url: str
    mode: str
    filters: tuple[tuple[str, str], ...]
    completed_pages: int
    record_count: int
    fetched_date: str
    schema_version: str = 'tenrai-v1'
    route: str = 'tenrai-anime'
    profile: str = '-'
    accepted_count: int | None = None
    rejected_count: int | None = None
    rejection_reasons: tuple[tuple[str, int], ...] = ()


def save_checkpoint(path: Path, checkpoint: FetchCheckpoint) -> None:
    """Persist resumable catalogue-fetch state atomically as JSON."""
    write_json(path, checkpoint)


def load_checkpoint(path: Path) -> FetchCheckpoint:
    """Load and validate resumable catalogue-fetch state from JSON."""
    return read_json(path, FetchCheckpoint)


def save_enrichment_checkpoint(path: Path, checkpoint: EnrichmentCheckpoint) -> None:
    """Persist resumable enrichment state atomically as JSON."""
    write_json(path, checkpoint)


def load_enrichment_checkpoint(path: Path) -> EnrichmentCheckpoint:
    """Load and validate resumable enrichment state from JSON."""
    return read_json(path, EnrichmentCheckpoint)


def save_manifest(path: Path, manifest: SnapshotManifest) -> None:
    """Persist the completed snapshot manifest atomically as JSON."""
    write_json(path, manifest)


def load_manifest(path: Path) -> SnapshotManifest:
    """Load and validate completed snapshot manifest from JSON."""
    return read_json(path, SnapshotManifest)
