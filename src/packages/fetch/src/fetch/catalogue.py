"""Resumable catalogue acquisition orchestration."""

from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic
from typing import Protocol

import msgspec

from fetch.checkpoint import FetchCheckpoint, SnapshotManifest, load_checkpoint, save_checkpoint, save_manifest
from fetch.contracts import TenraiAnimeEntry, TenraiListResponse
from fetch.filters import CatalogueFilters
from fetch.progress import FetchProgress
from fetch.quality import CatalogueAcceptancePolicy, FilterDecision, filter_catalogue
from fetch.transport import FetchError
from storage.json_io import read_json, write_json
from storage.jsonl_io import read_jsonl


class CatalogueSource(Protocol):
    """Transport capabilities required by catalogue acquisition."""

    @property
    def route_name(self) -> str: ...

    @property
    def catalogue_url(self) -> str: ...

    def catalogue_page(self, page: int, *, filters: CatalogueFilters) -> TenraiListResponse[TenraiAnimeEntry]: ...

    def wait(self) -> None: ...


class FetchLogger(Protocol):
    """Small logging port used by acquisition orchestration."""

    def info(self, message: str, *args: object) -> None: ...


class FetchSummary(msgspec.Struct, frozen=True):
    requested_pages: int
    completed_pages: int
    record_count: int
    failed_pages: tuple[int, ...]
    total_seconds: float


def acquire_catalogue(
    source: CatalogueSource,
    *,
    last_page: int | None,
    entries_path: Path,
    filters: CatalogueFilters,
    checkpoint_path: Path | None,
    overwrite: bool,
    profile_name: str,
    acceptance_policy: CatalogueAcceptancePolicy,
    log: FetchLogger,
) -> tuple[list[TenraiAnimeEntry], FetchSummary]:
    """Fetch, accept, and persist one deterministic catalogue snapshot."""
    if last_page is not None and last_page < 1:
        raise ValueError('last_page must be positive')
    checkpoint, raw_entries_path, entries = _prepare_snapshot(
        source,
        entries_path=entries_path,
        filters=filters,
        checkpoint_path=checkpoint_path,
        overwrite=overwrite,
        profile_name=profile_name,
    )
    requested_last_page = last_page
    start_page = checkpoint.next_page if checkpoint else 1
    first_response: TenraiListResponse[TenraiAnimeEntry] | None = None
    last_response: TenraiListResponse[TenraiAnimeEntry] | None = None
    total_anime = checkpoint.total_anime if checkpoint and checkpoint.total_anime is not None else 0
    if total_anime == 0 and last_page is not None:
        total_anime = last_page * filters.limit
    if start_page == 1:
        first_response = source.catalogue_page(start_page, filters=filters)
    last_page, total_anime = _resolve_pagination(first_response, checkpoint, last_page, total_anime)
    if last_page < start_page and (checkpoint is None or start_page != last_page + 1):
        raise ValueError('last_page cannot precede the checkpoint page')
    started_at = monotonic()
    log.info('Starting catalogue fetch from page {} through {} into {}.', start_page, last_page, entries_path)
    with FetchProgress(last_page) as progress:
        if start_page > 1:
            progress.complete(start_page - 1)
        for page in range(start_page, last_page + 1):
            response = (
                first_response
                if page == start_page and first_response is not None
                else source.catalogue_page(page, filters=filters)
            )
            last_response = response
            entries.extend(response.data)
            log.info('Fetched page {}/{} with {} entries.', page, last_page, len(response.data))
            progress.update(page=page, anime_count=len(entries), total_anime=total_anime)
            progress.advance()
            if checkpoint_path is not None:
                _append_jsonl_entries(raw_entries_path, response.data)
                save_checkpoint(
                    checkpoint_path,
                    FetchCheckpoint(
                        mode='catalogue',
                        route=source.route_name,
                        profile=profile_name,
                        next_page=page + 1,
                        completed_pages=tuple(range(1, page + 1)),
                        total_pages=last_page,
                        total_anime=total_anime,
                        filter_signature=filters.signature(),
                        output_path=str(raw_entries_path.resolve()),
                    ),
                )
            else:
                _append_jsonl_entries(raw_entries_path, response.data)
            source.wait()
    total_seconds = monotonic() - started_at
    pagination_source = last_response or first_response
    remote_last_page = (
        pagination_source.pagination.last_visible_page
        if pagination_source is not None and pagination_source.pagination is not None
        else None
    )
    is_capped = (remote_last_page is not None and last_page < remote_last_page) or (
        requested_last_page is not None and remote_last_page is None
    )
    _validate_catalogue(entries, total_anime, last_page, start_page, is_capped=is_capped)
    accepted_entries, decisions = filter_catalogue(entries, acceptance_policy)
    write_json(entries_path, accepted_entries)
    write_json(
        entries_path.with_name(f'{entries_path.stem}.filter-audit.json'),
        {'accepted_count': len(accepted_entries), 'decisions': decisions},
    )
    rejection_reasons = _rejection_counts(decisions)
    save_manifest(
        entries_path.with_name(f'{entries_path.stem}.manifest.json'),
        SnapshotManifest(
            source_url=source.catalogue_url,
            mode='sfw' if filters.sfw_strict else 'all',
            filters=filters.signature(),
            completed_pages=last_page,
            record_count=len(accepted_entries),
            fetched_date=datetime.now(UTC).isoformat(),
            route=source.route_name,
            profile=profile_name,
            accepted_count=len(accepted_entries),
            rejected_count=len(entries) - len(accepted_entries),
            rejection_reasons=tuple(sorted(rejection_reasons.items())),
        ),
    )
    summary = FetchSummary(last_page, last_page - start_page + 1, len(accepted_entries), (), total_seconds)
    if checkpoint_path is not None:
        checkpoint_path.unlink(missing_ok=True)
    if raw_entries_path is not None:
        raw_entries_path.unlink(missing_ok=True)
    log.info('Completed catalogue fetch with {:,} accepted entries in {:.2f}s.', len(accepted_entries), total_seconds)
    return list(accepted_entries), summary


def _prepare_snapshot(
    source: CatalogueSource,
    *,
    entries_path: Path,
    filters: CatalogueFilters,
    checkpoint_path: Path | None,
    overwrite: bool,
    profile_name: str,
) -> tuple[FetchCheckpoint | None, Path, list[TenraiAnimeEntry]]:
    """Validate resume state and load the raw entries for an acquisition."""
    checkpoint = _load_or_create_checkpoint(checkpoint_path)
    if checkpoint is None and entries_path.is_file() and not overwrite:
        raise FileExistsError(f'snapshot already exists; pass overwrite=True to replace it: {entries_path}')

    raw_entries_path = _raw_path(entries_path)
    if checkpoint is not None:
        _validate_checkpoint(checkpoint, filters, entries_path, source.route_name, profile_name)
        if checkpoint.output_path is not None:
            raw_entries_path = Path(checkpoint.output_path)
        if not raw_entries_path.is_file():
            raise ValueError('checkpoint exists but its snapshot is missing')
    else:
        raw_entries_path.unlink(missing_ok=True)
    entries: list[TenraiAnimeEntry] = _load_entries(raw_entries_path) if checkpoint else []
    if checkpoint is not None:
        if checkpoint.completed_pages != tuple(range(1, checkpoint.next_page)):
            raise ValueError('checkpoint completed pages are inconsistent with its next page')
        ids = [entry.mal_id for entry in entries]
        if len(ids) != len(set(ids)):
            raise ValueError('checkpoint raw snapshot contains duplicate IDs')
    return checkpoint, raw_entries_path, entries


def _resolve_pagination(
    first_response: TenraiListResponse[TenraiAnimeEntry] | None,
    checkpoint: FetchCheckpoint | None,
    last_page: int | None,
    total_anime: int,
) -> tuple[int, int]:
    if last_page is None:
        if checkpoint and checkpoint.total_pages is not None:
            last_page = checkpoint.total_pages
        elif first_response and first_response.pagination:
            last_page = first_response.pagination.last_visible_page
        else:
            raise FetchError('Unable to discover the final page without pagination metadata')
    if first_response and first_response.pagination and first_response.pagination.items:
        total_anime = first_response.pagination.items.total
    return last_page, total_anime


def _load_or_create_checkpoint(path: Path | None) -> FetchCheckpoint | None:
    return load_checkpoint(path) if path is not None and path.is_file() else None


def _raw_path(path: Path) -> Path:
    return path.with_name(f'{path.stem}.raw.jsonl')


def _append_jsonl_entries(path: Path, batch: Sequence[TenraiAnimeEntry]) -> None:
    """Append one page of fetched entries as JSONL lines in O(batch) without rewriting prior pages."""
    if not batch:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    encoder = msgspec.json.Encoder()
    with path.open('ab') as stream:
        for entry in batch:
            stream.write(encoder.encode(entry))
            stream.write(b'\n')


def _load_entries(path: Path) -> list[TenraiAnimeEntry]:
    if not path.is_file():
        return []
    if path.suffix == '.jsonl':
        return list(read_jsonl(path, TenraiAnimeEntry))
    return read_json(path, list[TenraiAnimeEntry])


def _validate_catalogue(
    entries: list[TenraiAnimeEntry],
    total_anime: int,
    last_page: int,
    start_page: int,
    *,
    is_capped: bool = False,
) -> None:
    if start_page == 1 and not is_capped and len(entries) != total_anime:
        raise FetchError(f'Fetched {len(entries)} entries but the API reported {total_anime}')
    if start_page > last_page and not is_capped and len(entries) != total_anime:
        raise FetchError(f'Resumed snapshot contains {len(entries)} entries but the API reported {total_anime}')
    ids = [entry.mal_id for entry in entries]
    if len(ids) != len(set(ids)):
        raise FetchError(f'Fetched duplicate MAL IDs through page {last_page}')


def _validate_checkpoint(
    checkpoint: FetchCheckpoint,
    filters: CatalogueFilters,
    entries_path: Path,
    route_name: str,
    profile_name: str,
) -> None:
    if not checkpoint.filter_signature:
        raise ValueError('checkpoint has no filter metadata; start a fresh fetch')
    if checkpoint.filter_signature != filters.signature():
        raise ValueError('checkpoint filters do not match the requested fetch')
    if checkpoint.route != route_name:
        raise ValueError('checkpoint route does not match the requested route')
    if checkpoint.profile != profile_name:
        raise ValueError('checkpoint profile does not match the requested profile')
    expected_paths = {
        str(_raw_path(entries_path).resolve()),
        str(entries_path.with_name(f'{entries_path.stem}.raw.json').resolve()),
    }
    if checkpoint.output_path not in expected_paths:
        raise ValueError('checkpoint output path does not match the requested output')


def _rejection_counts(decisions: tuple[FilterDecision, ...]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for decision in decisions:
        for reason in decision.reasons:
            counts[reason] = counts.get(reason, 0) + 1
    return counts
