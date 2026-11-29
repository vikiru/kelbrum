"""Canonical rating values and parsing shared across pipeline stages."""

import logging
import re
from enum import StrEnum
from functools import lru_cache

from normalization.metadata import MetadataState

_log = logging.getLogger(__name__)
_UNKNOWN_RATING_SENTINELS = frozenset({'', 'UNKNOWN', 'N/A', 'NONE'})


class RatingClass(StrEnum):
    UNKNOWN = 'UNKNOWN'
    G = 'G'
    PG = 'PG'
    PG_13 = 'PG_13'
    R = 'R'
    R_PLUS = 'R_PLUS'
    R_X = 'R_X'


DISPLAY_RATINGS = {
    RatingClass.UNKNOWN: 'Unknown',
    RatingClass.G: 'G',
    RatingClass.PG: 'PG',
    RatingClass.PG_13: 'PG-13',
    RatingClass.R: 'R',
    RatingClass.R_PLUS: 'R+',
    RatingClass.R_X: 'Rx',
}

_RATING_DESCRIPTION_SPLIT = re.compile(r'\s+-\s+|\s*-\s*(?!PLUS\b)(?=[A-Z]{2,})')

_COMPACT_SOURCE_RATINGS = {
    'G': RatingClass.G,
    'PG': RatingClass.PG,
    'PG13': RatingClass.PG_13,
    'R': RatingClass.R,
    'R17': RatingClass.R,
    'R17+': RatingClass.R,
    'R+': RatingClass.R_PLUS,
    'RPLUS': RatingClass.R_PLUS,
    'RX': RatingClass.R_X,
    'HENTAI': RatingClass.R_X,
}


def _compact_rating_key(value: str | None) -> str:
    """Extract the rating code before any '-' description and strip spacing/punctuation (preserving '+')."""
    upper = (value or '').strip().upper()
    code = _RATING_DESCRIPTION_SPLIT.split(upper, maxsplit=1)[0]
    return ''.join(ch for ch in code if ch.isalnum() or ch == '+')


@lru_cache(maxsize=64)
def normalize_rating(value: str | None) -> RatingClass:
    """Normalize display/API strings and canonical enum values consistently."""
    normalized = ' '.join((value or '').split()).upper()
    try:
        return RatingClass(normalized)
    except ValueError:
        compact = _compact_rating_key(value)
        resolved = _COMPACT_SOURCE_RATINGS.get(compact, RatingClass.UNKNOWN)
        if resolved is RatingClass.UNKNOWN and normalized not in _UNKNOWN_RATING_SENTINELS:
            _log.warning('Unrecognized rating string %r mapped to RatingClass.UNKNOWN', value)
        return resolved


def rating_metadata_state(value: str | None) -> MetadataState:
    """Distinguish an unknown age rating from an observed blank value."""
    if value is None:
        return MetadataState.UNKNOWN
    if not value.strip():
        return MetadataState.OBSERVED_ABSENT
    if normalize_rating(value) is RatingClass.UNKNOWN:
        return MetadataState.UNKNOWN
    return MetadataState.OBSERVED


def display_rating(value: str | None) -> str:
    """Return the stable human-facing rating label."""
    return DISPLAY_RATINGS[normalize_rating(value)]
