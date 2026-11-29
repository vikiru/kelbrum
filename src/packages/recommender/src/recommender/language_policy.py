"""Origin language compatibility policy using an exhaustive 5x5 smooth asymmetric matrix.

Replaces the binary 0.40x cross-language cliff with a smooth linear cosine ramp
(0.45 -> 0.65) so generic donghua do not flood Japanese anchors while genuine
cross-language peers (e.g., Link Click <-> Steins;Gate) rank naturally.
"""

from functools import lru_cache
from math import isfinite
from typing import Final

import msgspec

from normalization.metadata import OriginLanguage

_LABEL_TO_ORIGIN_LANGUAGE: Final[dict[str, OriginLanguage]] = {
    'ja': OriginLanguage.JAPANESE,
    'japanese': OriginLanguage.JAPANESE,
    'zh': OriginLanguage.CHINESE,
    'chinese': OriginLanguage.CHINESE,
    'ko': OriginLanguage.KOREAN,
    'korean': OriginLanguage.KOREAN,
    'fr': OriginLanguage.FRENCH,
    'french': OriginLanguage.FRENCH,
    'en': OriginLanguage.ENGLISH,
    'english': OriginLanguage.ENGLISH,
}

# Exhaustive 5x5 base multipliers at dense_similarity <= ramp_low (UNKNOWN is always 1.00).
_LANGUAGE_COMPATIBILITY_MATRIX: Final[dict[tuple[OriginLanguage, OriginLanguage], float]] = {
    (OriginLanguage.JAPANESE, OriginLanguage.JAPANESE): 1.02,
    (OriginLanguage.JAPANESE, OriginLanguage.CHINESE): 0.82,
    (OriginLanguage.JAPANESE, OriginLanguage.KOREAN): 0.85,
    (OriginLanguage.JAPANESE, OriginLanguage.ENGLISH): 0.88,
    (OriginLanguage.JAPANESE, OriginLanguage.FRENCH): 0.88,
    (OriginLanguage.CHINESE, OriginLanguage.JAPANESE): 0.94,
    (OriginLanguage.CHINESE, OriginLanguage.CHINESE): 1.04,
    (OriginLanguage.CHINESE, OriginLanguage.KOREAN): 0.88,
    (OriginLanguage.CHINESE, OriginLanguage.ENGLISH): 0.85,
    (OriginLanguage.CHINESE, OriginLanguage.FRENCH): 0.85,
    (OriginLanguage.KOREAN, OriginLanguage.JAPANESE): 0.94,
    (OriginLanguage.KOREAN, OriginLanguage.CHINESE): 0.88,
    (OriginLanguage.KOREAN, OriginLanguage.KOREAN): 1.04,
    (OriginLanguage.KOREAN, OriginLanguage.ENGLISH): 0.88,
    (OriginLanguage.KOREAN, OriginLanguage.FRENCH): 0.88,
    (OriginLanguage.ENGLISH, OriginLanguage.JAPANESE): 0.95,
    (OriginLanguage.ENGLISH, OriginLanguage.CHINESE): 0.85,
    (OriginLanguage.ENGLISH, OriginLanguage.KOREAN): 0.88,
    (OriginLanguage.ENGLISH, OriginLanguage.ENGLISH): 1.02,
    (OriginLanguage.ENGLISH, OriginLanguage.FRENCH): 0.94,
    (OriginLanguage.FRENCH, OriginLanguage.JAPANESE): 0.95,
    (OriginLanguage.FRENCH, OriginLanguage.CHINESE): 0.85,
    (OriginLanguage.FRENCH, OriginLanguage.KOREAN): 0.88,
    (OriginLanguage.FRENCH, OriginLanguage.ENGLISH): 0.94,
    (OriginLanguage.FRENCH, OriginLanguage.FRENCH): 1.02,
}


@lru_cache(maxsize=64)
def normalize_origin_language(value: str | OriginLanguage | None) -> OriginLanguage:
    """Normalize language labels and ISO-639-1 codes to canonical OriginLanguage."""
    if value is None:
        return OriginLanguage.UNKNOWN
    if isinstance(value, OriginLanguage):
        return value
    clean = str(value).strip().casefold()
    if not clean or clean in {'unknown', 'none'}:
        return OriginLanguage.UNKNOWN
    return _LABEL_TO_ORIGIN_LANGUAGE.get(clean, OriginLanguage.UNKNOWN)


class LanguageCompatibilityPolicy(msgspec.Struct, frozen=True):
    """Smooth asymmetric 5x5 origin-language compatibility policy."""

    cosine_ramp_low: float = 0.45
    cosine_ramp_high: float = 0.65

    def __post_init__(self) -> None:
        if self.cosine_ramp_high <= self.cosine_ramp_low:
            raise ValueError('cosine_ramp_high must be strictly greater than cosine_ramp_low')

    def multiplier(
        self,
        source_lang: str | OriginLanguage | None,
        candidate_lang: str | OriginLanguage | None,
        dense_similarity: float = 0.0,
    ) -> float:
        """Return a smooth compatibility multiplier (1.00 when either language is UNKNOWN)."""
        source = normalize_origin_language(source_lang)
        candidate = normalize_origin_language(candidate_lang)

        if source is OriginLanguage.UNKNOWN or candidate is OriginLanguage.UNKNOWN:
            return 1.0

        base = _LANGUAGE_COMPATIBILITY_MATRIX.get((source, candidate), 1.0)
        if base >= 1.0:
            return base
        if not isfinite(dense_similarity) or dense_similarity <= self.cosine_ramp_low:
            return base
        if dense_similarity >= self.cosine_ramp_high:
            return 1.0
        progress = (dense_similarity - self.cosine_ramp_low) / (self.cosine_ramp_high - self.cosine_ramp_low)
        return base + progress * (1.0 - base)


DEFAULT_LANGUAGE_COMPATIBILITY_POLICY: Final[LanguageCompatibilityPolicy] = LanguageCompatibilityPolicy()

__all__ = [
    'DEFAULT_LANGUAGE_COMPATIBILITY_POLICY',
    'LanguageCompatibilityPolicy',
    'OriginLanguage',
    'normalize_origin_language',
]
