from fetch.contracts import Taxonomy, TenraiAnimeEntry
from processing.build import _apply_genre_corrections, _apply_theme_corrections


def test_theme_corrections_remove_before_adding() -> None:
    entry = TenraiAnimeEntry(
        mal_id=1,
        title='Example',
        themes=[Taxonomy(mal_id=1, name='School', type='anime')],
    )

    corrected = _apply_theme_corrections(entry, ('Workplace',), ('School',))

    assert [theme.name for theme in corrected.themes or ()] == ['workplace']


def test_theme_and_genre_corrections_preserve_none_on_untouched_entries() -> None:
    entry = TenraiAnimeEntry(mal_id=2, title='Untouched', themes=None, genres=None)

    assert _apply_theme_corrections(entry, (), ()) is entry
    assert _apply_genre_corrections(entry, ()) is entry
    assert entry.themes is None
    assert entry.genres is None
