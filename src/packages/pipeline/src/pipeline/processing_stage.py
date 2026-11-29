"""Processing-cache decisions used by the catalogue pipeline."""

from collections.abc import Mapping
from pathlib import Path

import polars as pl

from config import LogEvent, bind_logger, emit_event
from pipeline.curation import CurationSnapshot, audit_curation, load_curation_snapshot
from processing.build import canonical_frame
from processing.cache import processed_cache_matches
from processing.contracts import CanonicalAnime
from processing.eligibility import EligibilityPolicy
from processing.persistence import load_canonical_parquet_with_frame
from processing.workflow import process_snapshot
from storage.errors import CorruptArtifactError

log = bind_logger(package='pipeline')


def load_or_process_records(
    snapshot_path: Path,
    parquet_path: Path,
    audit_path: Path,
    *,
    snapshot_id: str,
    policy: EligibilityPolicy,
    run_id: str = '-',
) -> tuple[CanonicalAnime, ...]:
    """Reuse aligned processed records or rebuild them from the accepted snapshot."""
    records, _frame = load_or_process_records_with_frame(
        snapshot_path,
        parquet_path,
        audit_path,
        snapshot_id=snapshot_id,
        policy=policy,
        run_id=run_id,
    )
    return records


def load_or_process_records_with_frame(
    snapshot_path: Path,
    parquet_path: Path,
    audit_path: Path,
    *,
    snapshot_id: str,
    policy: EligibilityPolicy,
    run_id: str = '-',
) -> tuple[tuple[CanonicalAnime, ...], pl.DataFrame]:
    """Reuse aligned processed records and DataFrame in one read, or rebuild from the snapshot."""
    curation = load_curation_snapshot()
    cached_records = None
    if (
        parquet_path.is_file()
        and audit_path.is_file()
        and _processed_cache_matches(audit_path, snapshot_path, policy, curation)
    ):
        try:
            cached_records = load_canonical_parquet_with_frame(parquet_path)
        except CorruptArtifactError as error:
            if isinstance(error.__cause__, OSError):
                raise
            log.warning('Rebuilding unreadable canonical cache {} ({})', parquet_path, error)

    if cached_records is not None:
        records, frame = cached_records
    else:
        records = process_snapshot(
            snapshot_path,
            parquet_path,
            audit_path,
            snapshot_id=snapshot_id,
            policy=policy,
            theme_additions=dict(curation.theme_additions),
            theme_removals=dict(curation.theme_removals),
            genre_additions=dict(curation.genre_additions),
            tagged_anime_ids=curation.tagged_anime_ids,
            curation_identity=curation.identity,
            run_id=run_id,
        ).records
        frame = canonical_frame(records)
    curation_audit = audit_curation(curation, {record.mal_id for record in records})
    if curation_audit.missing_count:
        log.warning(
            'Curation references {} catalogue IDs outside the active build.',
            curation_audit.missing_count,
        )
    cache_reused = cached_records is not None
    _emit_cache_event(
        run_id,
        'reused' if cache_reused else 'rebuilt',
        'identity-and-alignment-match' if cache_reused else 'missing-or-invalid',
        len(records) if cache_reused else None,
    )
    return records, frame


def _processed_cache_matches(
    audit_path: Path,
    source_path: Path,
    policy: EligibilityPolicy,
    curation: CurationSnapshot | None = None,
) -> bool:
    """Check whether the processing audit proves that the Parquet cache is current."""
    active_curation = curation if curation is not None else load_curation_snapshot()
    return processed_cache_matches(
        audit_path,
        source_path,
        policy,
        theme_additions=active_curation.theme_additions,
        theme_removals=active_curation.theme_removals,
        genre_additions=active_curation.genre_additions,
        tagged_anime_ids=active_curation.tagged_anime_ids,
        curation_identity=active_curation.identity,
    )


def _emit_cache_event(run_id: str, decision: str, reason: str, row_count: int | None) -> None:
    """Record one processing-cache decision with an optional reused row count."""
    emit_event(
        log,
        LogEvent(
            event_name='cache.decision',
            package='pipeline',
            stage='processing',
            run_id=run_id,
            cache_decision=decision,
            cache_reason=reason,
            row_count=row_count,
        ),
    )
    if decision == 'reused' and row_count is not None:
        log.info('Reusing cached canonical Parquet for {:,} records.', row_count)


def audit_count(audit: Mapping[str, object], key: str, default: int) -> int:
    """Read an integer audit count while preserving a safe fallback for old audits."""
    value = audit.get(key)
    return value if isinstance(value, int) else default
