"""Audience demographic piecewise affinity and ordinal age-rating severity levels.

Demographic is treated as a soft editorial tie-breaker (neutral when missing, since
62.8% of the catalogue has no MAL demographic), while ContentSeverityLevel provides
the ordinal age-rating scale consumed by RatingPolicy.
"""

from enum import IntEnum, StrEnum
from functools import lru_cache
from typing import Final

from normalization.metadata import DEMOGRAPHIC_LABELS
from normalization.ratings import RatingClass, normalize_rating


class Demographic(StrEnum):
    """Canonical MAL manga-magazine demographic cohorts."""

    KIDS = 'Kids'
    SHOUNEN = 'Shounen'
    SHOUJO = 'Shoujo'
    SEINEN = 'Seinen'
    JOSEI = 'Josei'
    UNKNOWN = 'Unknown'


class ContentSeverityLevel(IntEnum):
    """Ordinal age-rating ceiling from universal (0) to explicit (4)."""

    LEVEL_0_UNIVERSAL = 0  # G
    LEVEL_1_GUIDANCE = 1  # PG
    LEVEL_2_TEEN = 2  # PG-13
    LEVEL_3_MATURE = 3  # R-17+
    LEVEL_4_EXPLICIT = 4  # R+ / Rx


RATING_CLASS_TO_LEVEL: Final[dict[RatingClass, ContentSeverityLevel]] = {
    RatingClass.G: ContentSeverityLevel.LEVEL_0_UNIVERSAL,
    RatingClass.PG: ContentSeverityLevel.LEVEL_1_GUIDANCE,
    RatingClass.PG_13: ContentSeverityLevel.LEVEL_2_TEEN,
    RatingClass.R: ContentSeverityLevel.LEVEL_3_MATURE,
    RatingClass.R_PLUS: ContentSeverityLevel.LEVEL_4_EXPLICIT,
    RatingClass.R_X: ContentSeverityLevel.LEVEL_4_EXPLICIT,
}

NEUTRAL_DEMOGRAPHIC_AFFINITY: Final[float] = 1.0

# Rows describe the anchor cohort and columns describe the candidate cohort.
# Values above 1 boost the candidate and values below 1 reduce its score.
DEMOGRAPHIC_AFFINITY: Final[dict[Demographic, dict[Demographic, float]]] = {
    Demographic.SHOUJO: {
        Demographic.SHOUJO: 1.03,
        Demographic.JOSEI: 1.02,
        Demographic.SHOUNEN: 1.00,
        Demographic.SEINEN: 0.99,
        Demographic.KIDS: 0.95,
    },
    Demographic.JOSEI: {
        Demographic.JOSEI: 1.03,
        Demographic.SHOUJO: 1.02,
        Demographic.SEINEN: 1.00,
        Demographic.SHOUNEN: 0.99,
        Demographic.KIDS: 0.85,
    },
    Demographic.SHOUNEN: {
        Demographic.SHOUNEN: 1.03,
        Demographic.SEINEN: 1.02,
        Demographic.SHOUJO: 1.00,
        Demographic.JOSEI: 0.99,
        Demographic.KIDS: 0.95,
    },
    Demographic.SEINEN: {
        Demographic.SEINEN: 1.03,
        Demographic.SHOUNEN: 1.02,
        Demographic.JOSEI: 1.00,
        Demographic.SHOUJO: 0.99,
        Demographic.KIDS: 0.85,
    },
    Demographic.KIDS: {
        Demographic.KIDS: 1.03,
        Demographic.SHOUNEN: 0.95,
        Demographic.SHOUJO: 0.95,
        Demographic.SEINEN: 0.85,
        Demographic.JOSEI: 0.85,
    },
}


@lru_cache(maxsize=64)
def parse_demographic(value: str | None) -> Demographic:
    """Parse a raw demographic label into a canonical Demographic enum."""
    if not value:
        return Demographic.UNKNOWN
    canonical = DEMOGRAPHIC_LABELS.get(value.strip().casefold())
    return Demographic(canonical) if canonical is not None else Demographic.UNKNOWN


def get_content_severity_level(rating_str: str) -> ContentSeverityLevel:
    """Map a raw age rating to its severity, defaulting to teen for unknown values."""
    return RATING_CLASS_TO_LEVEL.get(normalize_rating(rating_str), ContentSeverityLevel.LEVEL_2_TEEN)


def compute_demographic_affinity_multiplier(anchor_demographic: str, candidate_demographic: str) -> float:
    """Return the piecewise demographic tie-breaker multiplier (1.00 when either is Unknown)."""
    anchor = parse_demographic(anchor_demographic)
    candidate = parse_demographic(candidate_demographic)
    if anchor is Demographic.UNKNOWN or candidate is Demographic.UNKNOWN:
        return NEUTRAL_DEMOGRAPHIC_AFFINITY
    return DEMOGRAPHIC_AFFINITY.get(anchor, {}).get(candidate, NEUTRAL_DEMOGRAPHIC_AFFINITY)
