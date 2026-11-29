"""Tests for ordinal age-rating safety gates and gap multipliers."""

import pytest

from normalization.metadata import MetadataState
from normalization.ratings import display_rating, normalize_rating, rating_metadata_state
from recommender.rating_policy import RatingClass, RatingPolicy


def test_rating_class_preserves_each_normalized_rating_value() -> None:
    assert tuple(item.value for item in RatingClass) == ('UNKNOWN', 'G', 'PG', 'PG_13', 'R', 'R_PLUS', 'R_X')


def test_ordinal_hard_safety_ceilings() -> None:
    policy = RatingPolicy()

    # G excludes R, R+, Rx, and Unknown
    for candidate in ('G', 'PG', 'PG-13'):
        assert policy.evaluate('G', candidate).allowed
    for candidate in ('R', 'R+', 'Rx', 'UNKNOWN', None):
        assert not policy.evaluate('G', candidate).allowed

    # PG excludes R+, Rx, and Unknown
    for candidate in ('G', 'PG', 'PG-13', 'R'):
        assert policy.evaluate('PG', candidate).allowed
    for candidate in ('R+', 'Rx', 'UNKNOWN', None):
        assert not policy.evaluate('PG', candidate).allowed

    for parent in ('PG-13', 'R'):
        for candidate in ('G', 'PG', 'PG-13', 'R', 'UNKNOWN'):
            assert policy.evaluate(parent, candidate).allowed
        assert not policy.evaluate(parent, 'Rx').allowed
    assert not policy.evaluate('PG-13', 'R+').allowed
    assert policy.evaluate('R', 'R+').allowed

    # R+ anchor admits R+ candidates but still excludes Rx
    assert policy.evaluate('R+', 'R+').allowed
    assert not policy.evaluate('R+', 'Rx').allowed


def test_ordinal_gap_multipliers() -> None:
    policy = RatingPolicy()
    # d <= 1 is 1.00 neutral (zero +same-rating boost)
    assert policy.evaluate('PG-13', 'PG-13').multiplier == pytest.approx(1.0)
    assert policy.evaluate('PG-13', 'R').multiplier == pytest.approx(1.0)
    assert policy.evaluate('G', 'PG').multiplier == pytest.approx(1.0)
    assert policy.evaluate('G', 'PG-13').multiplier == pytest.approx(0.98)
    assert policy.evaluate('PG', 'R').multiplier == pytest.approx(0.98)
    assert policy.evaluate('R', 'G').multiplier == pytest.approx(0.92)
    # Unknown candidate on PG-13/R is 1.00 neutral
    assert policy.evaluate('PG-13', 'UNKNOWN').multiplier == pytest.approx(1.0)


@pytest.mark.parametrize(
    ('raw_rating', 'normalized', 'display'),
    [
        ('G - All Ages', 'G', 'G'),
        ('PG - Children', 'PG', 'PG'),
        ('PG-13 - Teens 13 or older', 'PG_13', 'PG-13'),
        ('R - 17+ (violence & profanity)', 'R', 'R'),
        ('R+ - Mild Nudity', 'R_PLUS', 'R+'),
        ('R+-Mild Nudity', 'R_PLUS', 'R+'),
        ('R + - Mild Nudity', 'R_PLUS', 'R+'),
        ('R-Plus', 'R_PLUS', 'R+'),
        ('PG-13', 'PG_13', 'PG-13'),
        ('R+', 'R_PLUS', 'R+'),
        ('PG_13', 'PG_13', 'PG-13'),
        ('R_PLUS', 'R_PLUS', 'R+'),
        ('R_X', 'R_X', 'Rx'),
        ('Rx', 'R_X', 'Rx'),
        ('R-X - Hentai', 'R_X', 'Rx'),
        ('Rx-Hentai', 'R_X', 'Rx'),
        ('Hentai', 'R_X', 'Rx'),
        ('None', 'UNKNOWN', 'Unknown'),
    ],
)
def test_catalogue_rating_strings_normalize_to_stable_classes(raw_rating: str, normalized: str, display: str) -> None:
    assert normalize_rating(raw_rating).value == normalized
    assert display_rating(raw_rating) == display


@pytest.mark.parametrize('raw_rating', ['Rubbish', 'Random', 'GARBAGE', 'General', 'PG nonsense', 'RXjunk'])
def test_unknown_rating_near_matches_remain_unknown(raw_rating: str) -> None:
    assert normalize_rating(raw_rating).value == 'UNKNOWN'
    assert rating_metadata_state(raw_rating) is MetadataState.UNKNOWN
