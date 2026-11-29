"""Command-line entry point for Tenrai catalogue fetching."""

import argparse
from collections.abc import Sequence
from pathlib import Path

import msgspec

from config import (
    Settings,
    bind_logger,
    setup_logging,
    tenrai_profile_full_path,
    tenrai_profile_snapshot_path,
    tenrai_r_plus_checkpoint_path,
    tenrai_r_plus_full_path,
    tenrai_r_plus_snapshot_path,
)
from fetch.client import TenraiClient
from fetch.profiles import CatalogueProfile
from fetch.transport import FetchError


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line parser for catalogue acquisition modes."""
    parser = argparse.ArgumentParser(
        prog='python -m fetch',
        description=(
            'Fetch or incrementally update Tenrai anime catalogue JSON snapshots.\n'
            'Default (without --force/--update/--update-ids): reuses existing snapshot or resumes checkpoint.'
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            'examples:\n'
            '  python -m fetch --update --min-year 2026\n'
            '  python -m fetch --update --added-after 2026-01-01\n'
            '  python -m fetch --update-ids 1 5114\n'
            '  python -m fetch --mode sfw --last-page 5'
        ),
    )
    parser.add_argument(
        '--last-page',
        type=int,
        metavar='N',
        help='Last catalogue page to fetch (default: discover all pages).',
    )
    parser.add_argument(
        '--mode',
        choices=('sfw', 'r-plus', 'all'),
        default='r-plus',
        help='Catalogue profile to use (default: r-plus).',
    )
    parser.add_argument(
        '--output',
        type=Path,
        default=None,
        help='Snapshot JSON path (defaults according to mode; derives sibling -full.json when set).',
    )
    checkpoint = parser.add_mutually_exclusive_group()
    checkpoint.add_argument(
        '--checkpoint',
        type=Path,
        default=None,
        help='Checkpoint path for resumable fetching (default: <output>.checkpoint.json, enabled by default).',
    )
    checkpoint.add_argument('--no-checkpoint', action='store_true', help='Disable resumable checkpointing.')
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument('--force', action='store_true', help='Replace an existing snapshot from scratch.')
    mode_group.add_argument(
        '--update-ids',
        type=int,
        nargs='+',
        metavar='MAL_ID',
        default=None,
        help='Fetch and update/insert specific anime IDs via /full without modifying other entries.',
    )
    mode_group.add_argument(
        '--update',
        action='store_true',
        help='Scan profile catalogue pages, updating matches and enriching only new IDs via /full.',
    )
    temporal = parser.add_argument_group('date / year scoping (preserves existing catalogue when used with --update)')
    temporal.add_argument(
        '--min-year', type=int, metavar='YYYY', default=None, help='Minimum release year (e.g. 2025).'
    )
    temporal.add_argument(
        '--max-year', type=int, metavar='YYYY', default=None, help='Maximum release year (e.g. 2026).'
    )
    temporal.add_argument(
        '--start-date',
        type=str,
        metavar='YYYY-MM-DD',
        default=None,
        help='Earliest aired start date (e.g. 2025-01-01).',
    )
    temporal.add_argument(
        '--end-date',
        type=str,
        metavar='YYYY-MM-DD',
        default=None,
        help='Latest aired end date (e.g. 2026-12-31).',
    )
    temporal.add_argument(
        '--added-after',
        type=str,
        metavar='YYYY-MM-DD',
        default=None,
        help='Only entries added after date (e.g. 2026-01-01).',
    )
    temporal.add_argument(
        '--added-before',
        type=str,
        metavar='YYYY-MM-DD',
        default=None,
        help='Only entries added before date (e.g. 2026-12-31).',
    )
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Fetch the selected Tenrai profile and return a process exit status."""
    args = build_parser().parse_args(argv)
    setup_logging(level=Settings().log_level)
    log = bind_logger(package='fetch', stage='fetch')
    if args.mode == 'sfw':
        profile = CatalogueProfile.sfw(limit=50)
        default_output = tenrai_profile_snapshot_path('sfw')
        default_checkpoint = default_output.with_suffix('.checkpoint.json')
        default_full = tenrai_profile_full_path('sfw')
    elif args.mode == 'r-plus':
        profile = CatalogueProfile.r_plus(limit=50)
        default_output, default_checkpoint = tenrai_r_plus_snapshot_path(), tenrai_r_plus_checkpoint_path()
        default_full = tenrai_r_plus_full_path()
    else:
        profile = CatalogueProfile.all_anime(limit=50)
        default_output = tenrai_profile_snapshot_path('all')
        default_checkpoint = default_output.with_suffix('.checkpoint.json')
        default_full = tenrai_profile_full_path('all')
    profile = msgspec.structs.replace(
        profile,
        filters=profile.filters.with_temporal_scope(
            min_year=args.min_year,
            max_year=args.max_year,
            start_date=args.start_date,
            end_date=args.end_date,
            added_after=args.added_after,
            added_before=args.added_before,
        ),
    )
    output = args.output or default_output
    full_path = output.with_name(f'{output.stem}-full.json') if args.output is not None else default_full
    derived_checkpoint = output.with_suffix('.checkpoint.json') if args.output is not None else default_checkpoint
    checkpoint_path = args.checkpoint or derived_checkpoint
    if args.force and not args.no_checkpoint and checkpoint_path.is_file():
        log.error('Refusing --force with an existing checkpoint; use --no-checkpoint for a fresh fetch.')
        return 1

    if args.update_ids:
        log.info('Starting targeted update for {} anime IDs (profile "{}").', len(args.update_ids), profile.name)
        try:
            with TenraiClient(profile=profile) as client:
                result = client.update_records(
                    args.update_ids,
                    snapshot_path=output,
                    full_artifact_path=full_path,
                )
        except (FetchError, OSError, ValueError):
            log.exception('Targeted update failed.')
            return 1
        log.info(
            'Targeted update complete: {} new, {} updated, {} rejected, {} failed.',
            result.new_count,
            result.updated_count,
            result.rejected_count,
            len(result.failed_ids),
        )
        return 1 if result.failed_ids else 0

    if args.update:
        log.info('Starting incremental update for profile "{}".', profile.name)
        try:
            with TenraiClient(profile=profile) as client:
                result = client.update_catalogue(
                    snapshot_path=output,
                    last_page=args.last_page,
                    full_artifact_path=full_path,
                )
        except (FetchError, OSError, ValueError):
            log.exception('Incremental update failed.')
            return 1
        log.info(
            'Incremental update complete: {} new, {} updated, {} rejected, {} failed.',
            result.new_count,
            result.updated_count,
            result.rejected_count,
            len(result.failed_ids),
        )
        return 1 if result.failed_ids else 0

    log.info('Starting full catalogue fetch for profile "{}".', profile.name)
    try:
        with TenraiClient(profile=profile) as client:
            entries = client.catalogue(
                args.last_page,
                entries_path=output,
                checkpoint_path=None if args.no_checkpoint else checkpoint_path,
                overwrite=args.force,
            )
            summary = client.last_summary
    except (FetchError, OSError, ValueError):
        log.exception('Fetch failed.')
        return 1
    if summary is None:
        log.info('Completed fetch: {} entries written to {}.', len(entries), output)
    else:
        log.info('Completed fetch: {} entries written to {} in {:.2f}s.', len(entries), output, summary.total_seconds)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
