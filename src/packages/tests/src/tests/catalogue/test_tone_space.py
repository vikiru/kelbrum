"""Tests for 5-axis masked continuous tonal space."""

from anime_catalogue.tags import Tag
from anime_catalogue.taxonomy import Genre, Theme
from anime_catalogue.tone_space import (
    compute_tonal_vector,
    is_fatal_tonal_contradiction,
)


def test_dark_and_cozy_sit_on_opposite_poles_of_darkness_axis() -> None:
    dark = compute_tonal_vector((Tag.DARK, Tag.BLEAK, Genre.HORROR))
    cozy = compute_tonal_vector((Theme.IYASHIKEI, Tag.HEARTWARMING, Tag.SLOW_LIFE))
    assert dark.darkness is not None
    assert dark.darkness > 0.7
    assert cozy.darkness is not None
    assert cozy.darkness < -0.7
    assert is_fatal_tonal_contradiction(dark, cozy) is True


def test_orthogonal_unmentioned_axes_do_not_penalize() -> None:
    dark = compute_tonal_vector((Tag.DARK,))
    surreal = compute_tonal_vector((Genre.AVANT_GARDE,))
    assert is_fatal_tonal_contradiction(dark, surreal) is False


def test_iyashikei_and_gag_humor_are_orthogonal_not_conflated() -> None:
    iyashikei = compute_tonal_vector((Theme.IYASHIKEI, Tag.SLOW_LIFE))
    gag = compute_tonal_vector((Theme.GAG_HUMOR, Theme.PARODY))
    assert iyashikei.darkness is not None
    assert iyashikei.seriousness is None
    assert gag.seriousness is not None
    assert gag.darkness is None
    assert is_fatal_tonal_contradiction(iyashikei, gag) is False


def test_cross_enum_tokens_do_not_collide_in_tone_space() -> None:
    assert compute_tonal_vector((Genre.SLICE_OF_LIFE,)).stakes is not None
    assert compute_tonal_vector((Genre.SLICE_OF_LIFE,)).stakes == -0.75


def test_melancholy_opposition_is_not_fatal_and_gore_vs_cgdct_has_darkness_polarity() -> None:
    tragedy = compute_tonal_vector((Tag.TRAGEDY, Tag.GRIEF))
    heartwarming = compute_tonal_vector((Tag.HEARTWARMING,))
    assert not is_fatal_tonal_contradiction(tragedy, heartwarming)

    gore = compute_tonal_vector((Theme.GORE,))
    cgdct = compute_tonal_vector((Genre.SLICE_OF_LIFE, Theme.CGDCT))
    assert gore.darkness is not None
    assert gore.darkness > 0.0
    assert cgdct.darkness is not None
    assert cgdct.darkness < 0.0
