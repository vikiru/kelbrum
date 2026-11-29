"""Immutable indexed access to normalized anime catalogue rows."""

from collections.abc import Mapping, Sequence

import msgspec
import polars as pl

from anime_catalogue.taxonomy import Genre, Theme, parse_genre, parse_theme


class AnimeCatalogue(msgspec.Struct, frozen=True):
    """Stable row-aligned catalogue facts used by downstream components."""

    anime_ids: tuple[int, ...]
    titles: tuple[str, ...]
    genres: tuple[tuple[Genre, ...], ...]
    themes: tuple[tuple[Theme, ...], ...]
    demographics: tuple[tuple[str, ...], ...]
    ratings: tuple[str, ...]
    synopsis_features: tuple[str, ...]
    index_by_id: Mapping[int, int]

    def __post_init__(self) -> None:
        row_count = len(self.anime_ids)
        if any(anime_id <= 0 for anime_id in self.anime_ids):
            raise ValueError('catalogue IDs must be positive')
        if len(set(self.anime_ids)) != row_count:
            raise ValueError('catalogue IDs must be unique')
        aligned = (self.titles, self.genres, self.themes, self.demographics, self.ratings, self.synopsis_features)
        if any(len(values) != row_count for values in aligned):
            raise ValueError('catalogue fields must have equal row counts')
        expected_index = {anime_id: row for row, anime_id in enumerate(self.anime_ids)}
        if dict(self.index_by_id) != expected_index:
            raise ValueError('catalogue ID index does not match row order')
        if any(not isinstance(label, Genre) for row in self.genres for label in row):
            raise TypeError('catalogue genres must contain Genre members')
        if any(not isinstance(label, Theme) for row in self.themes for label in row):
            raise TypeError('catalogue themes must contain Theme members')

    @classmethod
    def from_frame(cls, frame: pl.DataFrame) -> 'AnimeCatalogue':
        """Build an indexed catalogue from one normalized, ordered frame."""
        required = {'mal_id', 'title', 'genres', 'themes', 'demographics', 'synopsis_features'}
        missing = required - set(frame.columns)
        if missing:
            raise ValueError(f'catalogue frame is missing columns: {sorted(missing)}')
        rating_column = 'rating_class' if 'rating_class' in frame.columns else 'rating'
        if rating_column not in frame.columns:
            raise ValueError('catalogue frame is missing rating or rating_class')
        raw_ids = frame['mal_id'].to_list()
        if any(value is None or isinstance(value, bool) for value in raw_ids):
            raise ValueError('catalogue mal_id values must be positive integers')
        anime_ids = tuple(int(value) for value in raw_ids)
        raw_titles = frame['title'].to_list()
        if any(value is None for value in raw_titles):
            raise ValueError('catalogue title values cannot be null')
        return cls(
            anime_ids=anime_ids,
            titles=tuple(str(value) for value in raw_titles),
            genres=tuple(
                tuple(parse_genre(label) for label in row) for row in _tuple_columns(frame['genres'].to_list())
            ),
            themes=tuple(
                tuple(parse_theme(label) for label in row) for row in _tuple_columns(frame['themes'].to_list())
            ),
            demographics=_tuple_columns(frame['demographics'].to_list()),
            ratings=tuple(str(value or '') for value in frame[rating_column].to_list()),
            synopsis_features=tuple(str(value or '') for value in frame['synopsis_features'].to_list()),
            index_by_id={anime_id: row for row, anime_id in enumerate(anime_ids)},
        )

    @property
    def row_count(self) -> int:
        return len(self.anime_ids)

    def validate_aligned_ids(self, aligned_ids: Sequence[int], *, source_name: str = 'aligned data') -> None:
        """Reject feature or cache rows that do not use this catalogue's ID order."""
        expected = self.anime_ids
        actual = tuple(aligned_ids)
        if actual != expected:
            raise ValueError(f'{source_name} IDs do not match catalogue row order')


def _tuple_columns(values: Sequence[object]) -> tuple[tuple[str, ...], ...]:
    return tuple(_string_values(row) for row in values)


def _string_values(value: object) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, Sequence) or isinstance(value, (str, bytes)):
        raise TypeError('catalogue list columns must contain sequences or null values')
    return tuple(str(item) for item in value)


def order_catalogue_frame(frame: pl.DataFrame) -> pl.DataFrame:
    """Return the canonical stable MAL-ID row order used by downstream stores."""
    if 'mal_id' not in frame.columns:
        raise ValueError('catalogue frame is missing mal_id')
    if frame.get_column('mal_id').is_sorted():
        return frame
    return frame.sort('mal_id')
