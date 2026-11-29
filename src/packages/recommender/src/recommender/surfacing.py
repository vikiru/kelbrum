"""Conservative variable-length display policy for ranked recommendations."""

from collections.abc import Iterable, Mapping, Sequence
from math import isfinite
from typing import ClassVar

import msgspec

from recommender.contracts import (
    RawRecommendation,
)

DEFAULT_MINIMUM_SCORE = 0.08
DEFAULT_MAXIMUM_RESULTS = 100
DEFAULT_MAX_PER_FRANCHISE = 2


class SurfacingPolicy(msgspec.Struct, frozen=True):
    """Apply display floor and franchise diversity cap without changing similarity scores."""

    name: ClassVar[str] = 'surfacing-diversity-v1'
    minimum_score: float = DEFAULT_MINIMUM_SCORE
    maximum_results: int = DEFAULT_MAXIMUM_RESULTS
    max_per_franchise: int = DEFAULT_MAX_PER_FRANCHISE

    canonical_entrypoint_surfacing: bool = True

    def __post_init__(self) -> None:
        if not 0.0 <= self.minimum_score <= 1.0:
            raise ValueError('minimum_score must be between 0 and 1')
        if not 1 <= self.maximum_results <= DEFAULT_MAXIMUM_RESULTS:
            raise ValueError(f'maximum_results must be between 1 and {DEFAULT_MAXIMUM_RESULTS}')
        if self.max_per_franchise < 1:
            raise ValueError('max_per_franchise must be at least 1')

    def surface(
        self,
        ranked_items: Sequence[RawRecommendation],
        franchise_by_id: Mapping[int, frozenset[int]] | None = None,
        same_story_exclusions_by_id: Mapping[int, frozenset[int]] | None = None,
        story_line_by_id: Mapping[int, int] | None = None,
        source_anime_id: int | None = None,
        year_by_id: Mapping[int, int | None] | None = None,
        sequel_hops_by_id: Mapping[int, int] | None = None,
        franchise_id_by_id: Mapping[int, int] | None = None,
    ) -> tuple[RawRecommendation, ...]:
        storylines_by_canonical_id: dict[int, StorylineWitnessAccumulator] = {}
        original_order: list[int] = []
        for item in ranked_items:
            if not isfinite(item.score) or item.score < self.minimum_score:
                continue
            canonical_id = (
                story_line_by_id.get(item.anime_id, item.anime_id) if story_line_by_id is not None else item.anime_id
            )
            accumulator = storylines_by_canonical_id.get(canonical_id)
            if accumulator is None:
                accumulator = StorylineWitnessAccumulator(canonical_id)
                storylines_by_canonical_id[canonical_id] = accumulator
                original_order.append(canonical_id)
            accumulator.record_witness(item)

        canonical_candidates: list[RawRecommendation] = []
        for canonical_id in original_order:
            storyline_accumulator = storylines_by_canonical_id[canonical_id]
            canonical_candidates.append(
                storyline_accumulator.to_raw_recommendation()
                if self.canonical_entrypoint_surfacing
                else storyline_accumulator.to_best_witness_recommendation()
            )

        if year_by_id is not None or sequel_hops_by_id is not None:
            anchor_franchise = (
                franchise_by_id.get(source_anime_id)
                if (source_anime_id is not None and franchise_by_id is not None)
                else None
            )
            anchor_year = (
                year_by_id.get(source_anime_id) if (source_anime_id is not None and year_by_id is not None) else None
            )
            canonical_candidates.sort(
                key=lambda item: (
                    item.score,
                    _franchise_tiebreak_bonus(
                        item.anime_id,
                        anchor_franchise=anchor_franchise,
                        anchor_year=anchor_year,
                        year_by_id=year_by_id,
                        sequel_hops_by_id=sequel_hops_by_id,
                    ),
                ),
                reverse=True,
            )
        else:
            canonical_candidates.sort(key=lambda item: item.score, reverse=True)

        return self.select_in_order(
            canonical_candidates,
            franchise_by_id=franchise_by_id,
            franchise_id_by_id=franchise_id_by_id,
            same_story_exclusions_by_id=same_story_exclusions_by_id,
            source_anime_id=source_anime_id,
        )

    def select_in_order(
        self,
        candidates: Iterable[RawRecommendation],
        *,
        franchise_by_id: Mapping[int, frozenset[int]] | None = None,
        franchise_id_by_id: Mapping[int, int] | None = None,
        same_story_exclusions_by_id: Mapping[int, frozenset[int]] | None = None,
        source_anime_id: int | None = None,
        limit: int | None = None,
    ) -> tuple[RawRecommendation, ...]:
        """Apply display rules to resolved candidates in the supplied priority order."""
        maximum_results = self.maximum_results if limit is None else min(limit, self.maximum_results)
        surfaced: list[RawRecommendation] = []
        surfaced_ids: set[int] = set()
        blocked_ids: set[int] = set()
        if source_anime_id is not None and same_story_exclusions_by_id is not None:
            blocked_ids.update(same_story_exclusions_by_id.get(source_anime_id, frozenset()))
        franchise_counts: dict[int, int] = {}

        for item in candidates:
            if len(surfaced) >= maximum_results:
                break
            if not isfinite(item.score) or item.score < self.minimum_score:
                continue
            if item.anime_id in blocked_ids or item.anime_id in surfaced_ids:
                continue

            fid = _resolve_franchise_id(item.anime_id, franchise_id_by_id, franchise_by_id)
            if franchise_counts.get(fid, 0) >= self.max_per_franchise:
                continue

            if same_story_exclusions_by_id is not None:
                exclusions = same_story_exclusions_by_id.get(item.anime_id, frozenset())
                if not exclusions.isdisjoint(surfaced_ids):
                    continue
                blocked_ids.update(exclusions)

            surfaced.append(item)
            surfaced_ids.add(item.anime_id)
            franchise_counts[fid] = franchise_counts.get(fid, 0) + 1

        return tuple(surfaced)


class StorylineWitnessAccumulator:
    """Accumulates and preserves the strongest similarity evidence across constituent member witnesses."""

    def __init__(self, canonical_anime_id: int) -> None:
        self.canonical_anime_id = canonical_anime_id
        self.best_witness_anime_id = canonical_anime_id
        self.maximum_similarity_score = -1.0
        self.retrieval_paths: tuple[str, ...] = ()
        self.semantic_available = False
        self.categorical_available = False

    def record_witness(self, recommendation: RawRecommendation) -> None:
        """Update preserved evidence if the candidate exhibits higher similarity to the anchor."""
        if recommendation.score > self.maximum_similarity_score:
            self.maximum_similarity_score = recommendation.score
            self.best_witness_anime_id = recommendation.witness_member_id
            self.retrieval_paths = tuple(sorted(recommendation.retrieval_paths))
            self.semantic_available = recommendation.semantic_available
            self.categorical_available = recommendation.categorical_available

    def to_raw_recommendation(self) -> RawRecommendation:
        return RawRecommendation(
            anime_id=self.canonical_anime_id,
            witness_member_id=self.best_witness_anime_id,
            score=max(0.0, self.maximum_similarity_score),
            retrieval_paths=self.retrieval_paths,
            semantic_available=self.semantic_available,
            categorical_available=self.categorical_available,
        )

    def to_best_witness_recommendation(self) -> RawRecommendation:
        return RawRecommendation(
            anime_id=self.best_witness_anime_id,
            witness_member_id=self.best_witness_anime_id,
            score=max(0.0, self.maximum_similarity_score),
            retrieval_paths=self.retrieval_paths,
            semantic_available=self.semantic_available,
            categorical_available=self.categorical_available,
        )


def _resolve_franchise_id(
    anime_id: int,
    franchise_id_by_id: Mapping[int, int] | None,
    franchise_by_id: Mapping[int, frozenset[int]] | None,
) -> int:
    """Resolve an anime's canonical integer franchise ID, falling back to ``min(members)`` or self."""
    if franchise_id_by_id:
        return franchise_id_by_id.get(anime_id, anime_id)
    if franchise_by_id is not None:
        members = franchise_by_id.get(anime_id)
        if members:
            return min(members)
    return anime_id


def _franchise_tiebreak_bonus(
    candidate_id: int,
    *,
    anchor_franchise: frozenset[int] | None,
    anchor_year: int | None,
    year_by_id: Mapping[int, int | None] | None,
    sequel_hops_by_id: Mapping[int, int] | None,
) -> float:
    """Small intra-franchise tie-breaker favoring era proximity and direct sequel hops."""
    if anchor_franchise is None or candidate_id not in anchor_franchise:
        return 0.0
    bonus = 0.0
    if anchor_year is not None and year_by_id is not None:
        candidate_year = year_by_id.get(candidate_id)
        if candidate_year is not None:
            bonus += 0.00006 * max(0.0, 1.0 - abs(candidate_year - anchor_year) / 20.0)
    if sequel_hops_by_id is not None:
        hops = sequel_hops_by_id.get(candidate_id)
        if hops is not None and 1 <= hops <= 3:
            bonus += 0.00008 / hops
    return bonus
