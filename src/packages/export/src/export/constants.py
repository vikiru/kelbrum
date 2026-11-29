"""Stable frontend export policy constants."""

DEFAULT_FEATURED_LIMIT = 100
MINIMUM_HOMEPAGE_SCORE = 8.0

# Metadata filenames describe MAL ID ranges, which can contain fewer records.
DEFAULT_METADATA_CHUNK_SIZE = 1_000
DEFAULT_SEARCH_METADATA_CHUNK_SIZE = 50
DEFAULT_FULL_ENTRY_CHUNK_SIZE = 500
MIN_FULL_ENTRY_CHUNK_SIZE = 250
MAX_FULL_ENTRY_CHUNK_SIZE = 1_000

FILTER_NUMERIC_FIELDS = ('year', 'score', 'episodes')
FILTER_CATEGORICAL_FIELDS = ('anime_type', 'rating', 'demographic', 'genre', 'theme')
