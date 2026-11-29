"""Recommendation and frontend export stage for a completed pipeline run."""

import shutil
from collections.abc import Sequence
from pathlib import Path

import msgspec

from config import bind_logger, derive_payload_identity
from export.catalogue import write_catalogue_projections
from export.contracts import FrontendProvenance
from export.frontend import write_featured_artifacts
from export.publication import create_staging_directory, publish_staged_directory, validate_staged_artifacts
from fetch.contracts import TenraiAnimeEntry
from graph import RelationshipIndex
from pipeline.build import PipelineRun
from pipeline.recommendation_chunks import DEFAULT_BATCH_SIZE, RecommendationChunkRequest, write_recommendation_chunks
from pipeline.recommendation_export import export_catalogue_stage
from processing.contracts import CanonicalAnime
from recommender.contracts import RecommendationConfig

DEFAULT_RECOMMENDATION_BATCH_SIZE = DEFAULT_BATCH_SIZE
log = bind_logger(package='pipeline', stage='export')


class RecommendationExportRequest(msgspec.Struct, frozen=True):
    """Frontend and recommendation destinations for one export stage."""

    frontend_output_dir: Path
    recommendation_path: Path
    recommendation_config: RecommendationConfig
    provenance: FrontendProvenance
    relationship_index: RelationshipIndex | None = None
    recommendation_batch_size: int = DEFAULT_RECOMMENDATION_BATCH_SIZE
    run_id: str = '-'


def write_recommendation_artifacts(
    run: PipelineRun,
    records: Sequence[CanonicalAnime],
    full_entries: Sequence[TenraiAnimeEntry],
    request: RecommendationExportRequest,
) -> None:
    """Rank the processed catalogue and write frontend-owned artifacts."""
    ordered_records = tuple(sorted(records, key=lambda record: record.mal_id))
    log.info('Exporting recommendations and frontend artifacts for {:,} records.', len(ordered_records))
    resolved_provenance = msgspec.structs.replace(
        request.provenance,
        catalogue_fingerprint=derive_payload_identity(ordered_records),
        relationship_graph_fingerprint=run.recommender.relationship_fingerprint,
    )

    staging = create_staging_directory(request.frontend_output_dir)
    try:
        featured_paths = write_featured_artifacts(
            ordered_records,
            output_dir=staging,
            relationship_index=request.relationship_index,
        )
        projections = write_catalogue_projections(ordered_records, output_dir=staging)
        log.info(
            'Wrote featured, filter-index, metadata, and search projections for {:,} records.',
            len(ordered_records),
        )
        write_recommendation_chunks(
            run.recommender,
            ordered_records,
            RecommendationChunkRequest(
                output_path=request.recommendation_path,
                recommendation_config=request.recommendation_config,
                source_identity=derive_payload_identity(resolved_provenance),
                batch_size=request.recommendation_batch_size,
                run_id=request.run_id,
            ),
        )
        log.info('Writing full detail artifacts and publishing frontend data.')
        export_catalogue_stage(
            ordered_records,
            full_entries,
            recommendation_path=request.recommendation_path,
            output_dir=staging,
            provenance=resolved_provenance,
            featured_paths=featured_paths,
            projections=projections,
        )
        validate_staged_artifacts(staging, len(ordered_records))
        publish_staged_directory(staging, request.frontend_output_dir)
    except BaseException:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)
        raise
    log.info('Exported recommendation chunks, homepage, Top 100, and catalogue artifacts.')
