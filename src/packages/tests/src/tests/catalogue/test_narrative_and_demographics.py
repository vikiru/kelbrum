"""Tests for piecewise demographic affinity and content severity levels."""

from anime_catalogue.demographics import (
    ContentSeverityLevel,
    compute_demographic_affinity_multiplier,
    get_content_severity_level,
)


def test_content_severity_mapping() -> None:
    assert get_content_severity_level('G') == ContentSeverityLevel.LEVEL_0_UNIVERSAL
    assert get_content_severity_level('PG-13') == ContentSeverityLevel.LEVEL_2_TEEN
    assert get_content_severity_level('R-17+') == ContentSeverityLevel.LEVEL_3_MATURE


def test_demographic_affinity_multiplier() -> None:
    assert compute_demographic_affinity_multiplier('shounen', 'shounen') == 1.03
    assert compute_demographic_affinity_multiplier('shounen', 'seinen') == 1.02
    assert compute_demographic_affinity_multiplier('shonen', 'shojo') == 1.00
    assert compute_demographic_affinity_multiplier('seinen', 'kids') == 0.85
    assert compute_demographic_affinity_multiplier('shounen', 'kids') == 0.95
    assert compute_demographic_affinity_multiplier('unknown', 'seinen') == 1.0
    assert compute_demographic_affinity_multiplier('shounen', 'unrecognized') == 1.0
