"""Ordinal age-rating safety gates and gap multipliers for recommendation candidates.

Stage 1 enforces hard age-safety ceilings (e.g., G/PG anchors exclude R+/Rx/Unknown),
while Stage 3 applies a gentle ordinal gap multiplier only for 2+ tier gaps so that
dark PG-13 anchors (e.g., Steins;Gate) freely match R-17+ peers under 5-axis tone.
"""

from collections.abc import Collection, Sequence
from enum import StrEnum
from functools import lru_cache
from typing import Final

import msgspec

from anime_catalogue.demographics import RATING_CLASS_TO_LEVEL
from normalization.ratings import RatingClass, normalize_rating

_cached_normalize_rating = lru_cache(maxsize=64)(normalize_rating)

CHILDREN_RATINGS: Final[frozenset[RatingClass]] = frozenset({RatingClass.G, RatingClass.PG})
GENERAL_AUDIENCE_RATINGS: Final[frozenset[RatingClass]] = frozenset({RatingClass.G, RatingClass.PG, RatingClass.PG_13})
TEEN_COMPATIBLE_RATINGS: Final[frozenset[RatingClass]] = frozenset(
    {RatingClass.G, RatingClass.PG, RatingClass.PG_13, RatingClass.R}
)
UNKNOWN_ANCHOR_COMPATIBLE_RATINGS: Final[frozenset[RatingClass]] = TEEN_COMPATIBLE_RATINGS | {RatingClass.UNKNOWN}
MATURE_RATINGS: Final[frozenset[RatingClass]] = frozenset({RatingClass.R, RatingClass.R_PLUS, RatingClass.R_X})

ORDINAL_GAP_2_MULTIPLIER: Final[float] = 0.98
ORDINAL_GAP_3_PLUS_MULTIPLIER: Final[float] = 0.92


class RatingPolicyMode(StrEnum):
    """Supported rating policy evaluation modes."""

    ORDINAL_V1 = 'ordinal_v1'


class RatingDecision(msgspec.Struct, frozen=True):
    """Result of evaluating candidate age-rating eligibility and ordinal gap."""

    allowed: bool
    reason: str
    parent_rating: str
    candidate_rating: str
    multiplier: float = 1.0


class RatingPolicy(msgspec.Struct, frozen=True):
    """Single-owner ordinal age-rating safety gate and gap multiplier."""

    mode: str = RatingPolicyMode.ORDINAL_V1.value
    name: str = 'rating-ordinal-v1'
    allow_r_plus_for_teen: bool = False

    @property
    def identity(self) -> str:
        """Return a stable policy identity string for caching and manifests."""
        return f'{self.name}:{self.mode}:rplus={int(self.allow_r_plus_for_teen)}'

    def evaluate(
        self,
        parent_rating: str | None,
        candidate_rating: str | None,
        *,
        parent_demographics: Collection[str] | Sequence[str] | None = None,
        candidate_demographics: Collection[str] | Sequence[str] | None = None,
        shared_themes: Collection[str] | None = None,
        shared_tags: Collection[str] | None = None,
        dense_cosine: float | None = None,
    ) -> RatingDecision:
        """Evaluate Stage 1 hard age safety and Stage 3 ordinal gap multiplier."""
        del parent_demographics, candidate_demographics, shared_themes, shared_tags, dense_cosine
        parent = _cached_normalize_rating(parent_rating)
        candidate = _cached_normalize_rating(candidate_rating)

        # Stage 1: Hard age-safety ceilings
        if candidate is RatingClass.R_X:
            return RatingDecision(
                allowed=False,
                reason='explicit_content_excluded',
                parent_rating=parent.value,
                candidate_rating=candidate.value,
                multiplier=0.0,
            )

        if parent in CHILDREN_RATINGS and candidate is RatingClass.UNKNOWN:
            return RatingDecision(
                allowed=False,
                reason='unknown_candidate_excluded_for_children_anchor',
                parent_rating=parent.value,
                candidate_rating=candidate.value,
                multiplier=0.0,
            )

        if parent is RatingClass.UNKNOWN:
            allowed = candidate in UNKNOWN_ANCHOR_COMPATIBLE_RATINGS
            reason = 'retained' if allowed else 'unknown_anchor_maturity_ceiling'
            return RatingDecision(
                allowed=allowed,
                reason=reason,
                parent_rating=parent.value,
                candidate_rating=candidate.value,
                multiplier=1.0 if allowed else 0.0,
            )

        if candidate is RatingClass.UNKNOWN:
            return RatingDecision(
                allowed=True,
                reason='retained_unknown_neutral',
                parent_rating=parent.value,
                candidate_rating=candidate.value,
                multiplier=1.0,
            )

        parent_level = RATING_CLASS_TO_LEVEL[parent]
        candidate_level = RATING_CLASS_TO_LEVEL[candidate]

        if parent is RatingClass.G and candidate_level >= 3:
            return RatingDecision(
                allowed=False,
                reason='g_anchor_excludes_mature',
                parent_rating=parent.value,
                candidate_rating=candidate.value,
                multiplier=0.0,
            )

        if parent is RatingClass.PG and candidate_level >= 4:
            return RatingDecision(
                allowed=False,
                reason='pg_anchor_excludes_explicit',
                parent_rating=parent.value,
                candidate_rating=candidate.value,
                multiplier=0.0,
            )

        if not self.allow_r_plus_for_teen and parent is RatingClass.PG_13 and candidate is RatingClass.R_PLUS:
            return RatingDecision(
                allowed=False,
                reason='r_plus_excluded_for_non_r_plus_anchor',
                parent_rating=parent.value,
                candidate_rating=candidate.value,
                multiplier=0.0,
            )

        # Stage 3: Ordinal gap multiplier (d <= 1 is 1.00 neutral)
        gap = abs(int(parent_level) - int(candidate_level))
        if gap <= 1:
            multiplier = 1.0
        elif gap == 2:
            multiplier = ORDINAL_GAP_2_MULTIPLIER
        else:
            multiplier = ORDINAL_GAP_3_PLUS_MULTIPLIER

        return RatingDecision(
            allowed=True,
            reason='retained',
            parent_rating=parent.value,
            candidate_rating=candidate.value,
            multiplier=multiplier,
        )

    def multiplier(
        self,
        parent_rating: str | None,
        candidate_rating: str | None,
        *,
        parent_demographics: Collection[str] | Sequence[str] | None = None,
        candidate_demographics: Collection[str] | Sequence[str] | None = None,
        shared_themes: Collection[str] | None = None,
        shared_tags: Collection[str] | None = None,
        dense_cosine: float | None = None,
    ) -> float:
        """Return the ordinal rating multiplier for a candidate."""
        return self.evaluate(
            parent_rating,
            candidate_rating,
            parent_demographics=parent_demographics,
            candidate_demographics=candidate_demographics,
            shared_themes=shared_themes,
            shared_tags=shared_tags,
            dense_cosine=dense_cosine,
        ).multiplier
