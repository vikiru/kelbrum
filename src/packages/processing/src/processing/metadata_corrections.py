"""CSV-backed manual genre and theme corrections for catalogue records.

Loads curated genre and theme additions from ``anime_manual_genre_theme_corrections.csv``,
filters out globally excluded anime IDs, validates every label against the canonical
taxonomy, and exposes a versioned, mtime-cached registry for downstream pipeline stages.
"""

import csv
from collections import defaultdict
from functools import lru_cache
from pathlib import Path

import msgspec

from anime_catalogue.taxonomy import parse_genre, parse_theme, safe_parse_genre, safe_parse_theme
from config import derive_payload_identity
from config.manual_data import MANUAL_GENRE_THEME_CORRECTIONS_CSV_PATH, manual_genre_theme_corrections_csv_path
from processing.excluded_ids import get_excluded_ids


class ThemeCorrection(msgspec.Struct, frozen=True):
    """Manual genre and theme labels for a validated set of catalogue entries."""

    anime_ids: tuple[int, ...]
    themes: tuple[str, ...]
    remove_themes: tuple[str, ...] = ()
    genres: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.anime_ids or any(anime_id <= 0 for anime_id in self.anime_ids):
            raise ValueError('theme correction IDs must be positive')
        if not (self.themes or self.genres or self.remove_themes):
            raise ValueError('theme correction must specify at least one theme, genre, or removal')
        if any(not label.strip() for label in (*self.themes, *self.genres)):
            raise ValueError('genre and theme correction names cannot be empty')
        if any(not theme.strip() for theme in self.remove_themes):
            raise ValueError('theme removal names cannot be empty')


class ThemeCorrectionRegistry(msgspec.Struct, frozen=True):
    """Versioned typed curation resource owned by processing."""

    version: str
    corrections: tuple[ThemeCorrection, ...]

    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError('theme correction registry version cannot be empty')

    def identity(self) -> str:
        """Return the deterministic identity of this curated resource."""
        return derive_payload_identity(self)


#: Schema version embedded in the derived registry identity for cache invalidation.
THEME_CORRECTIONS_VERSION = 'theme-corrections-v1'


def load_manual_theme_corrections(
    path: Path = MANUAL_GENRE_THEME_CORRECTIONS_CSV_PATH,
) -> tuple[ThemeCorrection, ...]:
    """Load and validate manual genre/theme corrections from the curation CSV.

    Excludes IDs listed in the global exclusion registry and normalizes every label
    into canonical taxonomy names, grouping anime IDs by theme and genre.
    """
    theme_dict: dict[str, set[int]] = defaultdict(set)
    genre_dict: dict[str, set[int]] = defaultdict(set)
    excluded_ids = get_excluded_ids()

    if path.is_file():
        with path.open(newline='', encoding='utf-8-sig') as source:
            reader = csv.DictReader(source)
            fieldnames = reader.fieldnames or ()
            if not {'source id', 'manual_genres', 'manual_themes'}.issubset(fieldnames):
                raise ValueError(
                    'manual theme correction CSV must contain source id, manual_genres, and manual_themes '
                    f'columns: {path}'
                )
            if len(set(fieldnames)) != len(fieldnames):
                raise ValueError(f'manual theme correction CSV contains duplicate column names: {path}')
            for row in reader:
                try:
                    raw_anime_id = (row.get('source id') or '').strip()
                    if not raw_anime_id:
                        continue
                    anime_id = int(raw_anime_id)
                except ValueError as error:
                    raise ValueError(f'invalid source id on theme correction row {reader.line_num}: {path}') from error
                if anime_id <= 0:
                    raise ValueError(f'invalid source id on theme correction row {reader.line_num}: {path}')
                if anime_id in excluded_ids:
                    continue
                for label in (row.get('manual_genres') or '').split(','):
                    clean_label = label.strip()
                    if not clean_label:
                        continue
                    parsed_genre = safe_parse_genre(clean_label)
                    if parsed_genre is not None:
                        genre_dict[parsed_genre.value].add(anime_id)
                    elif (parsed_theme := safe_parse_theme(clean_label)) is not None:
                        theme_dict[parsed_theme.value].add(anime_id)
                    else:
                        parse_genre(clean_label)
                for label in (row.get('manual_themes') or '').split(','):
                    clean_label = label.strip()
                    if not clean_label:
                        continue
                    parsed_theme = safe_parse_theme(clean_label)
                    if parsed_theme is not None:
                        theme_dict[parsed_theme.value].add(anime_id)
                    elif (parsed_genre := safe_parse_genre(clean_label)) is not None:
                        genre_dict[parsed_genre.value].add(anime_id)
                    else:
                        parse_theme(clean_label)

    theme_corrections = tuple(
        ThemeCorrection(anime_ids=tuple(sorted(anime_ids)), themes=(theme,))
        for theme, anime_ids in sorted(theme_dict.items())
        if anime_ids
    )
    genre_corrections = tuple(
        ThemeCorrection(anime_ids=tuple(sorted(anime_ids)), themes=(), genres=(genre,))
        for genre, anime_ids in sorted(genre_dict.items())
        if anime_ids
    )
    return (*theme_corrections, *genre_corrections)


@lru_cache(maxsize=4)
def _cached_theme_correction_registry(
    csv_key: tuple[Path, int, int] | None,
    excluded_ids_key: frozenset[int],
) -> ThemeCorrectionRegistry:
    """Build and cache the registry keyed by CSV ``(path, mtime_ns, size)`` and excluded IDs."""
    del excluded_ids_key
    return ThemeCorrectionRegistry(
        THEME_CORRECTIONS_VERSION,
        load_manual_theme_corrections(csv_key[0]) if csv_key is not None else load_manual_theme_corrections(),
    )


def get_theme_correction_registry() -> ThemeCorrectionRegistry:
    """Lazily load and cache the validated theme-correction registry (invalidated on CSV/exclusion edits)."""
    csv_path = manual_genre_theme_corrections_csv_path()
    csv_key: tuple[Path, int, int] | None = None
    if csv_path.is_file():
        stat = csv_path.stat()
        csv_key = (csv_path.resolve(), stat.st_mtime_ns, stat.st_size)
    return _cached_theme_correction_registry(csv_key, get_excluded_ids())


def get_manual_theme_additions() -> tuple[ThemeCorrection, ...]:
    """Return the cached curated theme and genre corrections."""
    return get_theme_correction_registry().corrections


def theme_correction_registry_identity() -> str:
    """Return the identity of processing theme corrections."""
    return get_theme_correction_registry().identity()
