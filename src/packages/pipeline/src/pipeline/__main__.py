"""Run the offline Kelbrum catalogue pipeline."""

import argparse
from collections.abc import Sequence
from pathlib import Path

from msgspec.structs import replace

from config import (
    Settings,
    bind_logger,
    canonical_dir,
    embedding_cache_dir,
    frontend_data_dir,
    huggingface_model_path,
    intermediate_dir,
    model_cache_dir,
    results_dir,
    setup_logging,
    tenrai_checkpoint_path,
    tenrai_full_path,
    tenrai_profile_checkpoint_path,
    tenrai_profile_full_path,
    tenrai_profile_snapshot_path,
    tenrai_r_plus_checkpoint_path,
    tenrai_r_plus_full_path,
    tenrai_r_plus_snapshot_path,
    tenrai_snapshot_path,
)
from features.config import EmbeddingModel, EmbeddingSource, FeatureConfig
from features.constants import (
    DEFAULT_EMBEDDING_MODEL,
    EMBEDDING_MODEL_ALIASES,
    default_embedding_batch_size,
    default_embedding_gate,
    resolve_embedding_model_id,
)
from fetch.client import TenraiClient
from fetch.filters import CatalogueFilters
from fetch.profiles import CatalogueProfile
from fetch.transport import FetchError
from pipeline.contracts import CatalogueProfilePaths, PipelineRunRequest
from pipeline.plan import PipelinePlan
from pipeline.run import run_catalogue_pipeline
from recommender.contracts import RecommendationConfig
from recommender.plan import RecommenderPlan
from storage.errors import StorageError


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser for catalogue pipeline runs."""
    parser = argparse.ArgumentParser(
        prog='python -m pipeline',
        description=(
            'Run the end-to-end Kelbrum offline pipeline (fetch -> process -> features -> recommender -> export).'
        ),
    )

    fetch_group = parser.add_argument_group('catalogue & fetch')
    fetch_group.add_argument(
        '--profile',
        choices=('default', 'r-plus', 'sfw', 'all'),
        default='r-plus',
        help='Catalogue profile (default: %(default)s). default and all use the same filters with separate snapshots.',
    )
    fetch_mode = fetch_group.add_mutually_exclusive_group()
    fetch_mode.add_argument(
        '--overwrite-fetch',
        action='store_true',
        help='Re-fetch the catalogue snapshot and full entry details from scratch.',
    )
    fetch_mode.add_argument(
        '--update',
        action='store_true',
        help='Refresh existing entries from catalogue pages and fetch /full for newly discovered entries.',
    )
    fetch_mode.add_argument(
        '--update-ids',
        type=int,
        nargs='+',
        metavar='MAL_ID',
        help='Fetch /full for one or more MAL IDs and insert or update those records in the snapshot.',
    )

    emb_group = parser.add_argument_group('embeddings', 'Model and gate options apply when embeddings are enabled.')
    default_tau_min, default_tau_max = default_embedding_gate()
    default_batch_size = default_embedding_batch_size()
    emb_toggle = emb_group.add_mutually_exclusive_group()
    emb_toggle.add_argument(
        '--with-embeddings',
        dest='with_embeddings',
        action='store_true',
        default=True,
        help='Enable synopsis embeddings (default).',
    )
    emb_toggle.add_argument(
        '--without-embeddings',
        dest='with_embeddings',
        action='store_false',
        help='Disable synopsis embeddings.',
    )
    aliases = ', '.join(alias.value for alias in EMBEDDING_MODEL_ALIASES)
    emb_group.add_argument(
        '--embedding-model',
        type=str,
        default=DEFAULT_EMBEDDING_MODEL,
        help=f'Model alias ({aliases}), Hugging Face repository ID, or local model directory (default: %(default)s).',
    )
    emb_group.add_argument(
        '--embedding-tau-min',
        type=float,
        default=None,
        help=f'Lower embedding gate threshold (default: model-calibrated, {default_tau_min:g} for the default model).',
    )
    emb_group.add_argument(
        '--embedding-tau-max',
        type=float,
        default=None,
        help=f'Upper embedding gate threshold (default: model-calibrated, {default_tau_max:g} for the default model).',
    )
    emb_group.add_argument(
        '--embedding-batch-size',
        type=int,
        default=None,
        help=f'Texts per inference batch (default: model-specific, {default_batch_size} for the default model).',
    )

    output_group = parser.add_argument_group('output paths')
    output_group.add_argument(
        '--output-dir',
        type=Path,
        help='Directory for canonical Parquet and processing artifacts (default: <data>/pipeline/results/<profile>).',
    )
    output_group.add_argument(
        '--frontend-output-dir',
        type=Path,
        help='Directory for exported frontend JSON datasets (default: src/frontend/src/data).',
    )
    output_group.add_argument(
        '--recommendation-path',
        type=Path,
        help=(
            'Directory for recommendation ID chunks (default: <data>/pipeline/intermediate/'
            '<output-directory-name>-recommendations).'
        ),
    )
    output_group.add_argument(
        '--relationship-graph-path',
        type=Path,
        help=(
            'Path for the relationship graph artifact (default: <data>/pipeline/derived/canonical/'
            'tenrai-anime-<profile>-relationship-graph.json).'
        ),
    )
    temporal_group = parser.add_argument_group(
        'incremental update filters',
        'Apply only with --update. Existing catalogue entries are preserved. All bounds are unset by default.',
    )
    temporal_group.add_argument(
        '--min-year', type=int, metavar='YYYY', default=None, help='Minimum release year (e.g. 2025).'
    )
    temporal_group.add_argument(
        '--max-year', type=int, metavar='YYYY', default=None, help='Maximum release year (e.g. 2026).'
    )
    temporal_group.add_argument(
        '--start-date',
        type=str,
        metavar='YYYY-MM-DD',
        default=None,
        help='Earliest aired start date (e.g. 2025-01-01).',
    )
    temporal_group.add_argument(
        '--end-date',
        type=str,
        metavar='YYYY-MM-DD',
        default=None,
        help='Latest aired end date (e.g. 2026-12-31).',
    )
    temporal_group.add_argument(
        '--added-after',
        type=str,
        metavar='YYYY-MM-DD',
        default=None,
        help='Only entries added after date (e.g. 2026-01-01).',
    )
    temporal_group.add_argument(
        '--added-before',
        type=str,
        metavar='YYYY-MM-DD',
        default=None,
        help='Only entries added before date (e.g. 2026-12-31).',
    )
    parser.formatter_class = argparse.RawDescriptionHelpFormatter
    parser.epilog = (
        'By default, reuse existing inputs when possible and fetch or enrich as needed.\n'
        '<data> is src/packages/data unless KELBRUM_DATA_DIR is set.\n'
        '\nexamples:\n'
        '  python -m pipeline --update --min-year 2026\n'
        '  python -m pipeline --update --added-after 2026-01-01\n'
        '  python -m pipeline --update-ids 1 5114\n'
        '  python -m pipeline --profile sfw --without-embeddings'
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Parse pipeline options and execute one configured catalogue run."""
    args = build_parser().parse_args(argv)

    setup_logging(level=Settings().log_level)
    log = bind_logger(package='pipeline', stage='pipeline')

    try:
        output_dir = args.output_dir or results_dir() / args.profile
        frontend_output_dir = args.frontend_output_dir or frontend_data_dir()
        recommendation_path = args.recommendation_path or intermediate_dir() / f'{output_dir.name}-recommendations'
        profile_paths = _profile_paths(args.profile)
        catalogue_profile = _catalogue_profile(args.profile)

        embedding_model_obj: EmbeddingModel | None = None
        resolved_model_path: Path | None = None
        rec_plan: RecommenderPlan | None = None
        model_id = resolve_embedding_model_id(args.embedding_model or DEFAULT_EMBEDDING_MODEL)
        embedding_batch_size = (
            args.embedding_batch_size
            if args.embedding_batch_size is not None
            else default_embedding_batch_size(model_id)
        )
        if args.with_embeddings:
            resolved_model_path = _resolve_local_model_path(model_id)
            embedding_model_obj = EmbeddingModel(
                source=EmbeddingSource.LOCAL if resolved_model_path is not None else EmbeddingSource.REMOTE,
                identifier=model_id,
            )
            cal_low, cal_high = default_embedding_gate(model_id)
            tau_low = args.embedding_tau_min if args.embedding_tau_min is not None else cal_low
            tau_high = args.embedding_tau_max if args.embedding_tau_max is not None else cal_high
            rec_plan = RecommenderPlan(
                embedding_gate_low=tau_low,
                embedding_gate_high=tau_high,
            )

        with TenraiClient(profile=catalogue_profile) as client:
            if args.update_ids:
                result = client.update_records(
                    args.update_ids,
                    snapshot_path=profile_paths.snapshot,
                    full_artifact_path=profile_paths.full_artifact,
                )
                log.info(
                    'Targeted ID update complete: {} new, {} updated, {} rejected, {} failed.',
                    result.new_count,
                    result.updated_count,
                    result.rejected_count,
                    len(result.failed_ids),
                )
                if result.failed_ids:
                    log.error(
                        'Targeted ID update failed for {} anime IDs: {}.',
                        len(result.failed_ids),
                        result.failed_ids,
                    )
                    return 1
            elif args.update:
                update_filters = profile_paths.filters.with_temporal_scope(
                    min_year=args.min_year,
                    max_year=args.max_year,
                    start_date=args.start_date,
                    end_date=args.end_date,
                    added_after=args.added_after,
                    added_before=args.added_before,
                )
                result = client.update_catalogue(
                    snapshot_path=profile_paths.snapshot,
                    filters=update_filters,
                    full_artifact_path=profile_paths.full_artifact,
                )
                log.info(
                    'Incremental update complete: {} new, {} updated, {} rejected, {} failed.',
                    result.new_count,
                    result.updated_count,
                    result.rejected_count,
                    len(result.failed_ids),
                )
                if result.failed_ids:
                    log.error(
                        'Incremental update failed for {} anime IDs: {}.',
                        len(result.failed_ids),
                        result.failed_ids,
                    )
                    return 1
            run_catalogue_pipeline(
                PipelineRunRequest(
                    client=client,
                    profile=args.profile,
                    profile_paths=profile_paths,
                    pipeline_plan=PipelinePlan(
                        feature_config=FeatureConfig(
                            embedding=embedding_model_obj,
                            embedding_batch_size=embedding_batch_size,
                            include_bm25=True,
                            include_lsa=False,
                            source_snapshot_id=f'tenrai-anime-{args.profile}',
                        ),
                        recommender_plan=rec_plan,
                    ),
                    recommendation_config=RecommendationConfig(),
                    output_dir=output_dir,
                    frontend_output_dir=frontend_output_dir,
                    embedding_cache=(embedding_cache_dir() / f'tenrai-anime-{args.profile}.npy')
                    if args.with_embeddings
                    else None,
                    embedding_model_path=resolved_model_path,
                    relationship_graph_path=args.relationship_graph_path
                    or canonical_dir() / f'tenrai-anime-{args.profile}-relationship-graph.json',
                    recommendation_path=recommendation_path,
                    overwrite_fetch=args.overwrite_fetch,
                    recommendation_batch_size=1_000,
                )
            )
    except (FetchError, StorageError, OSError, ValueError):
        log.exception('Pipeline failed.')
        return 1
    return 0


def _resolve_local_model_path(model_id: str) -> Path | None:
    """Resolve a local embedding model directory without mutating its canonical ID."""
    model_path = Path(model_id)
    if model_path.is_dir():
        return model_path
    structured_path = huggingface_model_path(model_id)
    if structured_path.is_dir():
        return structured_path
    cached_model_path = model_cache_dir() / model_path.name
    if cached_model_path.is_dir():
        return cached_model_path
    return None


def _catalogue_profile(profile: str) -> CatalogueProfile:
    """Resolve the fetch profile matching a pipeline CLI profile."""
    if profile == 'r-plus':
        return CatalogueProfile.r_plus(limit=50)
    if profile == 'sfw':
        return CatalogueProfile.sfw(limit=50)
    if profile == 'all':
        return CatalogueProfile.all_anime(limit=50)
    if profile == 'default':
        return replace(CatalogueProfile.all_anime(limit=50), name=profile)
    raise ValueError(f'unsupported catalogue profile: {profile}')


def _profile_paths(profile: str) -> CatalogueProfilePaths:
    """Resolve production defaults at the CLI boundary."""
    if profile == 'r-plus':
        return CatalogueProfilePaths(
            snapshot=tenrai_r_plus_snapshot_path(),
            checkpoint=tenrai_r_plus_checkpoint_path(),
            full_artifact=tenrai_r_plus_full_path(),
            filters=CatalogueFilters.r_plus_catalogue(),
        )
    if profile == 'sfw':
        return CatalogueProfilePaths(
            snapshot=tenrai_profile_snapshot_path('sfw'),
            checkpoint=tenrai_profile_checkpoint_path('sfw'),
            full_artifact=tenrai_profile_full_path('sfw'),
            filters=CatalogueFilters.sfw_catalogue(),
        )
    if profile == 'all':
        return CatalogueProfilePaths(
            snapshot=tenrai_profile_snapshot_path('all'),
            checkpoint=tenrai_profile_checkpoint_path('all'),
            full_artifact=tenrai_profile_full_path('all'),
            filters=CatalogueFilters.all_anime(),
        )
    if profile == 'default':
        return CatalogueProfilePaths(
            snapshot=tenrai_snapshot_path(),
            checkpoint=tenrai_checkpoint_path(),
            full_artifact=tenrai_full_path(),
            filters=CatalogueFilters.all_anime(),
        )
    raise ValueError(f'unsupported catalogue profile: {profile}')


if __name__ == '__main__':
    raise SystemExit(main())
