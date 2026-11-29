"""Tests for the exhaustive 5x5 smooth asymmetric origin-language policy."""

import pytest

from recommender.language_policy import LanguageCompatibilityPolicy, OriginLanguage


def test_origin_language_policy_same_language() -> None:
    policy = LanguageCompatibilityPolicy()
    assert policy.multiplier(OriginLanguage.JAPANESE, OriginLanguage.JAPANESE) == 1.02
    assert policy.multiplier(OriginLanguage.CHINESE, OriginLanguage.CHINESE) == 1.04
    assert policy.multiplier(OriginLanguage.KOREAN, OriginLanguage.KOREAN) == 1.04
    assert policy.multiplier(OriginLanguage.ENGLISH, OriginLanguage.ENGLISH) == 1.02


def test_origin_language_policy_cross_language_asymmetry() -> None:
    policy = LanguageCompatibilityPolicy()
    assert policy.multiplier(OriginLanguage.JAPANESE, OriginLanguage.CHINESE, dense_similarity=0.30) == 0.82
    assert policy.multiplier(OriginLanguage.CHINESE, OriginLanguage.JAPANESE, dense_similarity=0.30) == 0.94
    assert policy.multiplier(OriginLanguage.JAPANESE, OriginLanguage.KOREAN, dense_similarity=0.30) == 0.85
    assert policy.multiplier(OriginLanguage.ENGLISH, OriginLanguage.FRENCH, dense_similarity=0.30) == 0.94


def test_origin_language_policy_smooth_cosine_ramp() -> None:
    policy = LanguageCompatibilityPolicy()
    # Midpoint (0.55) linearly interpolates halfway between 0.82 and 1.00 -> 0.91
    assert policy.multiplier(OriginLanguage.JAPANESE, OriginLanguage.CHINESE, dense_similarity=0.55) == pytest.approx(
        0.91
    )
    assert policy.multiplier(OriginLanguage.JAPANESE, OriginLanguage.CHINESE, dense_similarity=0.65) == 1.0
    assert policy.multiplier(OriginLanguage.JAPANESE, OriginLanguage.CHINESE, dense_similarity=0.80) == 1.0


def test_origin_language_policy_unknown_is_neutral() -> None:
    policy = LanguageCompatibilityPolicy()
    assert policy.multiplier(OriginLanguage.UNKNOWN, OriginLanguage.JAPANESE, dense_similarity=0.10) == 1.0
    assert policy.multiplier(OriginLanguage.JAPANESE, OriginLanguage.UNKNOWN, dense_similarity=0.10) == 1.0
