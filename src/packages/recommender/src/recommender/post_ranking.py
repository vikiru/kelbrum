"""Bounded log-linear Stage-3 post-ranking for watching-experience cohesion.

Applies gentle, bounded log-space nudges for EffectiveFormat, TV/ONA storyline
volume, piecewise demographic affinity, same-studio cohesion, and MAL quality/award
priors: `exp(clip(sum_log_nudges, -0.18, +0.12))`.

Hard age safety and ordinal rating gaps are owned exclusively by `RatingPolicy`.
"""

from collections.abc import Collection, Mapping, Sequence
from functools import lru_cache
from math import exp, isfinite, log
from typing import Final, Protocol, Self

import numpy as np

from anime_catalogue.demographics import Demographic, compute_demographic_affinity_multiplier, parse_demographic
from anime_catalogue.tags import CORE_NARRATIVE_TAGS, TONE_ATMOSPHERE_TAGS
from features.tags import similarity_tag_ids
from recommender.post_ranking_metadata import (
    KNOWN_PERPETUAL_BROADCAST_EPISODES as KNOWN_PERPETUAL_BROADCAST_EPISODES,
)
from recommender.post_ranking_metadata import (
    AnimePostRankingMetadata as AnimePostRankingMetadata,
)
from recommender.post_ranking_metadata import (
    EffectiveFormat as EffectiveFormat,
)
from recommender.post_ranking_metadata import (
    build_mainline_runtime_index as build_mainline_runtime_index,
)
from recommender.post_ranking_metadata import (
    estimate_catalogue_duration_minutes as estimate_catalogue_duration_minutes,
)
from recommender.post_ranking_metadata import (
    estimate_catalogue_episodes as estimate_catalogue_episodes,
)
from recommender.post_ranking_metadata import (
    extract_post_ranking_metadata as extract_post_ranking_metadata,
)
from recommender.post_ranking_metadata import (
    normalize_demographic as normalize_demographic,
)
from recommender.post_ranking_metadata import (
    resolve_effective_format as resolve_effective_format,
)
from recommender.structure_policy import NarrativeProfile, NarrativeStructurePolicy
from recommender.union import RetrievalPath

LOG_BUDGET_MIN: Final[float] = -0.18
LOG_BUDGET_MAX: Final[float] = 0.12
MIN_MULTIPLIER_BOUND: Final[float] = exp(LOG_BUDGET_MIN)
MAX_MULTIPLIER_BOUND: Final[float] = exp(LOG_BUDGET_MAX)

SAME_STUDIO_LOG_BOOST: Final[float] = 0.030
AWARD_WINNING_LOG_BOOST: Final[float] = 0.015

_EFFECTIVE_FORMAT_LOG_MATRIX: Final[dict[tuple[EffectiveFormat, EffectiveFormat], float]] = {
    (EffectiveFormat.MOVIE_LENGTH, EffectiveFormat.MOVIE_LENGTH): 0.03,
    (EffectiveFormat.MOVIE_LENGTH, EffectiveFormat.HYBRID_ONA): -0.01,
    (EffectiveFormat.MOVIE_LENGTH, EffectiveFormat.SERIES_STANDARD): -0.015,
    (EffectiveFormat.MOVIE_LENGTH, EffectiveFormat.SERIES_SHORT): -0.05,
    (EffectiveFormat.SERIES_STANDARD, EffectiveFormat.SERIES_STANDARD): 0.02,
    (EffectiveFormat.SERIES_STANDARD, EffectiveFormat.HYBRID_ONA): -0.01,
    (EffectiveFormat.SERIES_STANDARD, EffectiveFormat.MOVIE_LENGTH): -0.015,
    (EffectiveFormat.SERIES_STANDARD, EffectiveFormat.SERIES_SHORT): -0.05,
    (EffectiveFormat.HYBRID_ONA, EffectiveFormat.HYBRID_ONA): 0.02,
    (EffectiveFormat.HYBRID_ONA, EffectiveFormat.SERIES_STANDARD): 0.0,
    (EffectiveFormat.HYBRID_ONA, EffectiveFormat.MOVIE_LENGTH): 0.0,
    (EffectiveFormat.HYBRID_ONA, EffectiveFormat.SERIES_SHORT): -0.02,
    (EffectiveFormat.SERIES_SHORT, EffectiveFormat.SERIES_SHORT): 0.03,
    (EffectiveFormat.SERIES_SHORT, EffectiveFormat.HYBRID_ONA): 0.0,
    (EffectiveFormat.SERIES_SHORT, EffectiveFormat.SERIES_STANDARD): -0.02,
    (EffectiveFormat.SERIES_SHORT, EffectiveFormat.MOVIE_LENGTH): -0.04,
}


_cached_parse_demographic = lru_cache(maxsize=64)(parse_demographic)


def compute_audience_adjustment(anchor: AnimePostRankingMetadata, candidate: AnimePostRankingMetadata) -> float:
    """Return the piecewise demographic log-nudge (0.0 when either demographic is missing)."""
    raw_anchor = anchor.demographics or (
        (anchor.demographic,) if anchor.demographic not in ('missing', 'multiple', 'Missing', 'Multiple', '') else ()
    )
    raw_candidate = candidate.demographics or (
        (candidate.demographic,)
        if candidate.demographic not in ('missing', 'multiple', 'Missing', 'Multiple', '')
        else ()
    )
    anchor_demos = tuple(d for d in raw_anchor if _cached_parse_demographic(d) is not Demographic.UNKNOWN)
    candidate_demos = tuple(d for d in raw_candidate if _cached_parse_demographic(d) is not Demographic.UNKNOWN)
    if not anchor_demos or not candidate_demos:
        return 0.0
    best_mult = max(compute_demographic_affinity_multiplier(a, c) for a in anchor_demos for c in candidate_demos)
    return log(max(0.5, best_mult))


def _storyline_volume_log_nudge(anchor_episodes: int, candidate_episodes: int) -> float:
    """Return empirically tuned storyline-volume log-nudge for standard TV/ONA pairs."""
    if anchor_episodes <= 0 or candidate_episodes <= 0:
        return 0.0
    anchor_long = anchor_episodes >= 50
    candidate_long = candidate_episodes >= 50
    anchor_multi = 17 <= anchor_episodes < 50
    candidate_multi = 17 <= candidate_episodes < 50
    anchor_single = anchor_episodes <= 16
    candidate_single = candidate_episodes <= 16

    if anchor_long and candidate_long:
        return 0.04
    if (anchor_multi and (candidate_multi or candidate_long)) or (anchor_long and candidate_multi):
        return 0.02
    if (anchor_long and candidate_single) or (anchor_single and candidate_long):
        return -0.05
    return 0.0


def compute_format_commitment_adjustment(
    anchor: AnimePostRankingMetadata,
    candidate: AnimePostRankingMetadata,
) -> float:
    """Return the combined Type-Aware EffectiveFormat and TV/ONA storyline-volume log-nudge."""
    anchor_fmt = anchor.effective_format or resolve_effective_format(
        anchor.anime_type, anchor.episodes, anchor.duration_minutes
    )
    candidate_fmt = candidate.effective_format or resolve_effective_format(
        candidate.anime_type, candidate.episodes, candidate.duration_minutes
    )
    log_nudge = _EFFECTIVE_FORMAT_LOG_MATRIX.get((anchor_fmt, candidate_fmt), 0.0)

    anchor_storyline_eps = anchor.storyline_episodes or 0
    candidate_storyline_eps = candidate.storyline_episodes or 0

    # Distinguish standalone movies (storyline_episodes == 0) from TV-connected franchise movies.
    if (
        anchor_fmt is EffectiveFormat.MOVIE_LENGTH
        and candidate_fmt is EffectiveFormat.MOVIE_LENGTH
        and (anchor_storyline_eps == 0) != (candidate_storyline_eps == 0)
    ):
        log_nudge -= 0.015

    # Long-running / multi-season volume applies strictly to standard TV & series-like ONA pairs.
    if anchor_fmt is EffectiveFormat.SERIES_STANDARD and candidate_fmt is EffectiveFormat.SERIES_STANDARD:
        log_nudge += _storyline_volume_log_nudge(anchor_storyline_eps, candidate_storyline_eps)

    return log_nudge


def compute_studio_adjustment(
    anchor: AnimePostRankingMetadata,
    candidate: AnimePostRankingMetadata,
    *,
    dense_cosine: float | None = 0.50,
    shared_hooks_count: int = 0,
) -> float:
    """Return a cosine-gated log-boost when anchor and candidate share a studio."""
    if not anchor.studios or not candidate.studios:
        return 0.0
    if not any(studio in anchor.studios for studio in candidate.studios):
        return 0.0
    if (dense_cosine is None or dense_cosine < 0.40) and shared_hooks_count < 1:
        return 0.0
    return SAME_STUDIO_LOG_BOOST


def compute_quality_adjustment(
    anchor: AnimePostRankingMetadata,
    candidate: AnimePostRankingMetadata,
    *,
    dense_cosine: float | None = 0.50,
    shared_hooks_count: int = 0,
) -> float:
    """Return a percentile-aligned MAL score log-nudge (positive boosts are cosine-gated)."""
    del anchor
    score = candidate.score
    if score is None or not isfinite(score):
        return -0.015
    if score >= 8.0:
        nudge = 0.025
    elif score >= 7.0:
        nudge = 0.010
    elif score >= 6.0:
        nudge = -0.015
    else:
        nudge = -0.040

    if nudge > 0.0 and (dense_cosine is None or dense_cosine < 0.40) and shared_hooks_count < 1:
        return 0.0
    return nudge


def compute_metadata_multiplier(
    anchor: AnimePostRankingMetadata,
    candidate: AnimePostRankingMetadata,
    *,
    dense_cosine: float | None = 0.50,
    shared_hooks_count: int = 0,
    structure_log_nudge: float = 0.0,
) -> float:
    """Compute the bounded Stage-3 metadata & narrative structure multiplier."""
    format_nudge = compute_format_commitment_adjustment(anchor, candidate)
    demo_nudge = compute_audience_adjustment(anchor, candidate)
    studio_nudge = compute_studio_adjustment(
        anchor,
        candidate,
        dense_cosine=dense_cosine,
        shared_hooks_count=shared_hooks_count,
    )
    quality_nudge = compute_quality_adjustment(
        anchor,
        candidate,
        dense_cosine=dense_cosine,
        shared_hooks_count=shared_hooks_count,
    )
    award_nudge = (
        AWARD_WINNING_LOG_BOOST
        if candidate.is_award_winning and dense_cosine is not None and dense_cosine >= 0.45
        else 0.0
    )

    total_log_nudge = format_nudge + demo_nudge + studio_nudge + quality_nudge + award_nudge + structure_log_nudge
    clamped = max(LOG_BUDGET_MIN, min(LOG_BUDGET_MAX, total_log_nudge))
    return float(exp(clamped))


class _PostRankableCandidate(Protocol):
    @property
    def recommendation_entity_id(self) -> int: ...
    @property
    def witness_member_id(self) -> int | None: ...
    @property
    def score(self) -> float: ...
    @property
    def retrieval_paths(self) -> Collection[str]: ...

    def _replace(self, *, score: float = ...) -> Self: ...


class _DenseSimilarityRanker(Protocol):
    @property
    def fitted_paths(self) -> Collection[str]: ...

    def pairwise_dense_similarities(
        self,
        path: str,
        source_index: int,
        target_indices: Sequence[int] | None = None,
    ) -> np.ndarray: ...


def apply_metadata_post_ranking[CandidateT: _PostRankableCandidate](
    source_id: int,
    candidates: Sequence[CandidateT],
    *,
    meta_by_id: Mapping[int, AnimePostRankingMetadata],
    tags_by_id: Mapping[int, frozenset[str]],
    index_by_id: Mapping[int, int],
    synopsis_ranker: _DenseSimilarityRanker | None = None,
    source_cosine_row: np.ndarray | None = None,
    pairwise_cosine_cache: dict[tuple[int, int], float] | None = None,
    structure_policy: NarrativeStructurePolicy | None = None,
    narrative_profiles_by_id: Mapping[int, NarrativeProfile] | None = None,
    canonical_entrypoint_surfacing: bool = True,
) -> tuple[CandidateT, ...]:
    """Apply Stage 3 bounded metadata, narrative structure, and path-reliability multipliers.

    When ``canonical_entrypoint_surfacing`` is True, both metadata and Stage-3 relevance gates
    are evaluated on ``recommendation_entity_id`` (the surfaced canonical entity) so it stands
    on its own evidence and metadata rather than borrowing a sequel/movie witness's attributes.
    """
    source_meta = meta_by_id.get(source_id)
    if source_meta is None:
        return tuple(candidates)

    source_tags = frozenset(similarity_tag_ids(tags_by_id.get(source_id, frozenset())))
    source_struct = narrative_profiles_by_id.get(source_id) if narrative_profiles_by_id is not None else None
    hook_and_tone_tags = CORE_NARRATIVE_TAGS | TONE_ATMOSPHERE_TAGS
    fitted_paths = getattr(synopsis_ranker, 'fitted_paths', ())
    has_dense_sims = synopsis_ranker is not None and RetrievalPath.EMBEDDING in fitted_paths
    cache: dict[tuple[int, int], float] = pairwise_cosine_cache if pairwise_cosine_cache is not None else {}

    def _target_id(candidate: CandidateT) -> int:
        if canonical_entrypoint_surfacing:
            return candidate.recommendation_entity_id
        return candidate.witness_member_id or candidate.recommendation_entity_id

    dense_cos_by_id: dict[int, float] = {}
    uncached_candidates: list[tuple[int, int]] = []
    for candidate in candidates:
        candidate_id = _target_id(candidate)
        if source_cosine_row is not None:
            candidate_index = index_by_id.get(candidate_id)
            if candidate_index is not None:
                cosine_similarity = float(source_cosine_row[candidate_index])
                if np.isfinite(cosine_similarity):
                    dense_cos_by_id[candidate_id] = cosine_similarity
                    continue
        cached_similarity = cache.get((source_id, candidate_id))
        if cached_similarity is not None:
            dense_cos_by_id[candidate_id] = cached_similarity
        elif has_dense_sims:
            candidate_index = index_by_id.get(candidate_id)
            if candidate_index is not None:
                uncached_candidates.append((candidate_id, candidate_index))

    if uncached_candidates and has_dense_sims:
        source_index = index_by_id.get(source_id)
        if source_index is not None:
            candidate_ids, candidate_indices = zip(*uncached_candidates, strict=True)
            batch_similarities = synopsis_ranker.pairwise_dense_similarities(
                RetrievalPath.EMBEDDING, source_index, candidate_indices
            )
            for candidate_id, similarity in zip(candidate_ids, batch_similarities, strict=True):
                if np.isfinite(similarity):
                    cosine_similarity = float(similarity)
                    dense_cos_by_id[candidate_id] = cosine_similarity
                    cache[(source_id, candidate_id)] = cosine_similarity

    adjusted: list[CandidateT] = []
    for candidate in candidates:
        candidate_id = _target_id(candidate)
        candidate_tags = tags_by_id.get(candidate_id, frozenset())
        shared_hooks_count = len((source_tags & candidate_tags) & hook_and_tone_tags)
        dense_cosine = dense_cos_by_id.get(candidate_id)

        candidate_meta = meta_by_id.get(candidate_id)
        if candidate_meta is None:
            adjusted.append(candidate)
            continue

        structure_log_nudge = 0.0
        if structure_policy is not None and source_struct is not None and narrative_profiles_by_id is not None:
            candidate_struct = narrative_profiles_by_id.get(candidate_id)
            if candidate_struct is not None:
                structure_log_nudge = structure_policy.log_nudge(source_struct, candidate_struct)

        multiplier = compute_metadata_multiplier(
            source_meta,
            candidate_meta,
            dense_cosine=dense_cosine,
            shared_hooks_count=shared_hooks_count,
            structure_log_nudge=structure_log_nudge,
        )
        adjusted.append(candidate._replace(score=candidate.score * multiplier))

    return tuple(adjusted)
