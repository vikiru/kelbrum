"""Scoring property definitions, salience-weighted metrics, and affinity helpers."""

from collections.abc import Callable, Iterable, Mapping, Sequence
from math import isfinite

import msgspec

from anime_catalogue.demographics import DEMOGRAPHIC_AFFINITY, Demographic, parse_demographic
from features.tags import get_tag_salience, similarity_tag_ids
from recommender.contracts import RecommendationItem
from recommender.metrics import weighted_tversky

TAG_WEIGHT = 0.20
THEME_WEIGHT = 0.17
GENRE_WEIGHT = 0.16
DEMOGRAPHIC_WEIGHT = 0.06

ScoringMetric = Callable[[frozenset[str], Sequence[str] | frozenset[str]], float]
PropertyValues = Mapping[int, Sequence[str] | frozenset[str]]


def demographic_piecewise_affinity(
    source_demographics: frozenset[str],
    candidate_demographics: Sequence[str] | frozenset[str] | None,
) -> float:
    """Calculate demographic affinity using canonical cohort proximity from anime_catalogue.

    Returns neutral ``1.0`` when either side has no known demographic so the ~63% of the
    catalogue without magazine demographics is never penalized below mismatched cohorts.
    """
    if not source_demographics or not candidate_demographics:
        return 1.0
    source_list = tuple(
        parsed
        for demographic in source_demographics
        if (parsed := parse_demographic(demographic)) is not Demographic.UNKNOWN
    )
    candidate_list = tuple(
        parsed
        for demographic in candidate_demographics
        if demographic and (parsed := parse_demographic(demographic)) is not Demographic.UNKNOWN
    )
    if not source_list or not candidate_list:
        return 1.0

    max_affinities: list[float] = []
    for source_demographic in source_list:
        affinity_by_candidate = DEMOGRAPHIC_AFFINITY.get(source_demographic, {})
        best_affinity = max(
            affinity_by_candidate.get(candidate_demographic, 1.0) for candidate_demographic in candidate_list
        )
        max_affinities.append(best_affinity)

    return sum(max_affinities) / len(max_affinities) if max_affinities else 1.0


class ScoringProperty(msgspec.Struct, frozen=True):
    """Describe one metadata contribution and its replaceable metric."""

    name: str
    weight: float
    metric: ScoringMetric
    metric_identity: str | None = None
    csr_tversky_params: tuple[float, float] | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError('scoring property name cannot be empty')
        if not isfinite(self.weight) or self.weight < 0.0:
            raise ValueError('scoring property weight cannot be negative')
        if self.metric_identity is not None and not self.metric_identity.strip():
            raise ValueError('metric identity cannot be empty')


def make_salience_tversky(
    *,
    alpha: float = 0.8,
    beta: float = 0.2,
    weight_map: Mapping[str, float] | None = None,
) -> ScoringMetric:
    """Create a curated salience-weighted asymmetric Tversky scoring metric."""
    if not isfinite(alpha) or not isfinite(beta) or alpha < 0.0 or beta < 0.0:
        raise ValueError('Tversky alpha and beta must be finite and non-negative')
    if weight_map is not None and any(not isfinite(value) or value < 0.0 for value in weight_map.values()):
        raise ValueError('salience weights must be finite and non-negative')

    def metric(source: frozenset[str], candidate: Sequence[str] | frozenset[str]) -> float:
        return weighted_tversky(source, candidate, alpha=alpha, beta=beta, weight_map=weight_map)

    return metric


def make_salience_weighted_tag_metric(*, weight_map: Mapping[str, float] | None = None) -> ScoringMetric:
    """Create a thread-safe curated salience-weighted Tversky metric for similarity tags."""
    resolved_weights = dict(weight_map) if weight_map is not None else {}

    def metric(left: Iterable[str], right: Iterable[str]) -> float:
        set_left = frozenset(similarity_tag_ids(left))
        set_right = frozenset(similarity_tag_ids(right))
        if not set_left or not set_right:
            return 0.0
        matched = set_left & set_right
        if not matched:
            return 0.0
        matched_weight = sum(resolved_weights.get(tag, get_tag_salience(tag)) for tag in matched)
        left_only_weight = sum(resolved_weights.get(tag, get_tag_salience(tag)) for tag in (set_left - set_right))
        right_only_weight = sum(resolved_weights.get(tag, get_tag_salience(tag)) for tag in (set_right - set_left))
        denominator = matched_weight + 0.8 * left_only_weight + 0.2 * right_only_weight
        return matched_weight / denominator if denominator > 0.0 else 0.0

    return metric


def default_scoring_properties(
    *,
    tag_salience: Mapping[str, float] | None = None,
    theme_salience: Mapping[str, float] | None = None,
    genre_salience: Mapping[str, float] | None = None,
) -> tuple[ScoringProperty, ...]:
    """Return the default metadata scoring policy in stable order."""
    return (
        ScoringProperty(
            'tags',
            TAG_WEIGHT,
            make_salience_weighted_tag_metric(weight_map=tag_salience),
            'salience-tversky-82',
            csr_tversky_params=(0.8, 0.2),
        ),
        ScoringProperty(
            'themes',
            THEME_WEIGHT,
            make_salience_tversky(alpha=0.75, beta=0.25, weight_map=theme_salience),
            'salience-tversky-7525',
            csr_tversky_params=(0.75, 0.25),
        ),
        ScoringProperty(
            'genres',
            GENRE_WEIGHT,
            make_salience_tversky(alpha=0.6, beta=0.4, weight_map=genre_salience),
            'salience-tversky-64',
            csr_tversky_params=(0.6, 0.4),
        ),
        ScoringProperty(
            'demographics',
            DEMOGRAPHIC_WEIGHT,
            demographic_piecewise_affinity,
            'piecewise-affinity',
        ),
    )


def to_recommendation_item(anime_id: int, score: float) -> RecommendationItem:
    """Map a scored candidate to the lightweight result contract."""
    return RecommendationItem(
        anime_id=anime_id,
        score=score,
        contributions=(('normalized_fusion', score),),
    )
