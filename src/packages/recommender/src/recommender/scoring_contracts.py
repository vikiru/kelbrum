"""Contracts and internal data containers for Stage-2 candidate scoring."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

import msgspec
import numpy as np

from anime_catalogue.subsumption import TaxonomyToken
from anime_catalogue.tags import Tag
from anime_catalogue.taxonomy import Genre, Theme
from recommender.clash_rules import ClashFlag
from recommender.language_policy import LanguageCompatibilityPolicy
from recommender.metrics import WeightedCsrIndex
from recommender.ranking import RankingPolicy
from recommender.rating_policy import RatingPolicy
from recommender.scoring_properties import PropertyValues, ScoringProperty
from recommender.structure_policy import NarrativeProfile, NarrativeStructurePolicy
from recommender.synopsis_fusion import (
    DEFAULT_SYNOPSIS_SCORING_PATHS,
    EMBEDDING_GATE_HIGH,
    EMBEDDING_GATE_LOW,
)


@dataclass(frozen=True, slots=True)
class _SourceScoringContext:
    """Resolved source-anime properties, taxonomy tokens, and compiled guard state."""

    active_properties: tuple[ScoringProperty, ...]
    candidate_values: dict[str, PropertyValues]
    source_values: dict[str, frozenset[str]]
    source_genres: frozenset[Genre]
    source_themes: frozenset[Theme]
    source_tags: frozenset[Tag]
    source_all_tokens: frozenset[TaxonomyToken]
    source_thematic_leaves: frozenset[TaxonomyToken]
    anchor_sibling_hypernyms: dict[TaxonomyToken, list[tuple[TaxonomyToken, str]]]
    source_struct: NarrativeProfile | None
    source_clash_mask: ClashFlag
    anchor_clash_rules: tuple[int, ...]
    source_language: str | None
    source_rating: str | None
    source_demos: Sequence[str] | frozenset[str]
    source_raw_themes: frozenset[str]
    source_clean_tags: frozenset[str]


@dataclass(frozen=True, slots=True)
class _BaseSimilarityResult:
    """Vectorized synopsis and metadata similarity scores across candidates."""

    synopsis_scores: np.ndarray
    content_scores: np.ndarray
    prop_sim_arrays: dict[str, np.ndarray]
    candidate_row_indices: list[int]
    batch_tone_multipliers: np.ndarray | None


class ScoringCatalogView(msgspec.Struct, frozen=True):
    """Immutable bundle of catalogue-wide lookup tables and CSR matrices for Stage-2 scoring."""

    genres_by_id: Mapping[int, Sequence[str] | frozenset[str]]
    themes_by_id: Mapping[int, Sequence[str] | frozenset[str]]
    tags_by_id: Mapping[int, Sequence[str] | frozenset[str]]
    demographics_by_id: Mapping[int, Sequence[str] | frozenset[str]]
    ratings_by_id: Mapping[int, str] | None = None
    clash_masks_by_id: Mapping[int, ClashFlag] | None = None
    narrative_profiles_by_id: Mapping[int, NarrativeProfile] | None = None
    languages_by_id: Mapping[int, str] | None = None
    synopses_by_id: Mapping[int, str | None] | None = None
    taxonomy_tokens_by_id: Mapping[int, frozenset[TaxonomyToken]] | None = None
    thematic_leaf_tokens_by_id: Mapping[int, frozenset[TaxonomyToken]] | None = None
    similarity_tags_by_id: Mapping[int, frozenset[str]] | None = None
    parsed_genres_by_id: Mapping[int, frozenset[Genre]] | None = None
    parsed_themes_by_id: Mapping[int, frozenset[Theme]] | None = None
    tag_enums_by_id: Mapping[int, frozenset[Tag]] | None = None
    tags_csr: WeightedCsrIndex | None = None
    themes_csr: WeightedCsrIndex | None = None
    genres_csr: WeightedCsrIndex | None = None
    index_by_id: Mapping[int, int] | None = None
    ratings_by_row: Sequence[str | None] | None = None
    parsed_genres_by_row: Sequence[frozenset[Genre]] | None = None
    parsed_themes_by_row: Sequence[frozenset[Theme]] | None = None
    tag_enums_by_row: Sequence[frozenset[Tag]] | None = None
    taxonomy_tokens_by_row: Sequence[frozenset[TaxonomyToken]] | None = None
    thematic_leaf_tokens_by_row: Sequence[frozenset[TaxonomyToken]] | None = None
    narrative_profiles_by_row: Sequence[NarrativeProfile | None] | None = None
    synopses_by_row: Sequence[str | None] | None = None
    languages_by_row: Sequence[str | None] | None = None


class ScoringConfig(msgspec.Struct, frozen=True):
    """Static scoring policies and guard toggles shared across all sources in a run."""

    properties: tuple[ScoringProperty, ...] | None = None
    rating_policy: RatingPolicy | None = None
    ranking_policy: RankingPolicy | None = None
    structure_policy: NarrativeStructurePolicy | None = None
    language_policy: LanguageCompatibilityPolicy | None = None
    synopsis_scoring_paths: tuple[str, ...] = DEFAULT_SYNOPSIS_SCORING_PATHS
    embedding_gate_low: float = EMBEDDING_GATE_LOW
    embedding_gate_high: float = EMBEDDING_GATE_HIGH
    gated_synopsis_transfer: bool = False
    evidence_qualified_multiplier: bool = False
    pure_tone_contradiction_guard: bool = False
    generic_genre_suppression: bool = False
    hook_tag_promotion: bool = False
