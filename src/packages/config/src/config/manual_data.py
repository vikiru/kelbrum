"""Shared locations and filenames for curated manual CSV registries."""

from pathlib import Path

from config._paths import manual_data_dir

MANUAL_CSV_DIRECTORY = manual_data_dir()

MANUAL_GENRE_THEME_CORRECTIONS_CSV_FILENAME = 'anime_manual_genre_theme_corrections.csv'
MANUAL_TAGS_CSV_FILENAME = 'anime_manual_tags.csv'
MANUAL_ORIGIN_LANGUAGE_CSV_FILENAME = 'anime_manual_origin_language.csv'
MANUAL_RELATIONSHIPS_CSV_FILENAME = 'anime_relations.csv'
MANUAL_EXCLUDED_IDS_JSONL_FILENAME = 'anime_excluded_ids.jsonl'

MANUAL_GENRE_THEME_CORRECTIONS_CSV_PATH = MANUAL_CSV_DIRECTORY / MANUAL_GENRE_THEME_CORRECTIONS_CSV_FILENAME
MANUAL_TAGS_CSV_PATH = MANUAL_CSV_DIRECTORY / MANUAL_TAGS_CSV_FILENAME
MANUAL_ORIGIN_LANGUAGE_CSV_PATH = MANUAL_CSV_DIRECTORY / MANUAL_ORIGIN_LANGUAGE_CSV_FILENAME
MANUAL_RELATIONSHIPS_CSV_PATH = MANUAL_CSV_DIRECTORY / MANUAL_RELATIONSHIPS_CSV_FILENAME


def manual_genre_theme_corrections_csv_path() -> Path:
    """Return the path to the curated genre/theme corrections CSV registry."""
    return manual_data_dir() / MANUAL_GENRE_THEME_CORRECTIONS_CSV_FILENAME


def manual_tags_csv_path() -> Path:
    """Return the path to the curated anime tags CSV registry."""
    return manual_data_dir() / MANUAL_TAGS_CSV_FILENAME


def manual_origin_language_csv_path() -> Path:
    """Return the path to the curated origin language CSV registry."""
    return manual_data_dir() / MANUAL_ORIGIN_LANGUAGE_CSV_FILENAME


def manual_relationships_csv_path() -> Path:
    """Return the path to the curated manual relationships CSV registry."""
    return manual_data_dir() / MANUAL_RELATIONSHIPS_CSV_FILENAME


def manual_excluded_ids_jsonl_path() -> Path:
    """Return the path to the curated excluded anime IDs JSONL registry."""
    return manual_data_dir() / MANUAL_EXCLUDED_IDS_JSONL_FILENAME
