from pathlib import Path

import msgspec
import polars as pl
import pytest

from fetch.contracts import AnimeRelation, NamedResource, RelationEntry, Taxonomy
from normalization.metadata import MetadataState
from processing.build import ProcessingResult, canonical_frame
from processing.contracts import CanonicalAnime
from processing.eligibility import EligibilityAudit
from processing.persistence import load_canonical_parquet, write_canonical_parquet
from storage.errors import CorruptArtifactError


def test_canonical_parquet_validates_legacy_taxonomy_lists(tmp_path: Path) -> None:
    path = tmp_path / 'canonical.parquet'
    frame = pl.DataFrame({'mal_id': [1], 'title': ['Example'], 'genres': [['Action']], 'themes': [None]})
    frame.write_parquet(path)

    (record,) = load_canonical_parquet(path)
    assert record.genres == (Taxonomy(0, 'Action'),)
    assert record.themes == ()

    frame.with_columns(pl.lit('Action').alias('genres')).write_parquet(path)
    with pytest.raises(CorruptArtifactError, match=r'genres.*canonical\.parquet'):
        load_canonical_parquet(path)


def _record(anime_id: int) -> CanonicalAnime:
    return CanonicalAnime(
        mal_id=anime_id,
        url=None,
        title=f'Anime {anime_id}',
        title_english=None,
        title_japanese=None,
        title_synonyms=(),
        anime_type='TV',
        source='Original',
        rating='PG',
        season=None,
        episodes=12,
        duration_minutes=24,
        year=2024,
        status='Finished Airing',
        score=8.0,
        synopsis='A short synopsis.',
        synopsis_features='A short synopsis.',
        background=None,
        moreinfo=None,
        images=None,
        trailer=None,
        external=(),
        studios=(),
        producers=(),
        licensors=(),
        genres=(),
        themes=(),
        demographics=(),
        relations=(),
        synopsis_state=MetadataState.OBSERVED,
        genres_state=MetadataState.OBSERVED_ABSENT,
        themes_state=MetadataState.UNKNOWN,
        tags_state=MetadataState.UNKNOWN,
    )


def test_canonical_parquet_round_trip_preserves_downstream_fields(tmp_path: Path) -> None:
    record = msgspec.structs.replace(
        _record(10),
        url='https://example.test/anime/10',
        title_synonyms=('Alias',),
        season='spring',
        background='Background',
        moreinfo='More information',
        studios=(NamedResource(20, 'Studio', 'anime', 'https://example.test/studio/20'),),
        genres=(Taxonomy(30, 'Drama', 'anime', 'https://example.test/genre/30'),),
        relations=(AnimeRelation('Sequel', [RelationEntry(11, 'anime', 'Next')]),),
    )
    result = ProcessingResult(
        records=(record,),
        audit=EligibilityAudit(1, 0, (), (), ()),
        duplicate_ids=(),
    )
    path = tmp_path / 'canonical.parquet'

    write_canonical_parquet(result, path)

    assert load_canonical_parquet(path) == (record,)
    assert canonical_frame((record,)).height == 1
