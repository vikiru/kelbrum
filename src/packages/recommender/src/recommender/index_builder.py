"""Retrieval index construction for synopsis, categorical, affinity, and weighted-v2 paths."""

from collections.abc import Mapping, Sequence

import msgspec
import numpy as np
import polars as pl
from numpy.typing import NDArray
from scipy.sparse import csr_matrix

from anime_catalogue.demographics import (
    DEMOGRAPHIC_AFFINITY,
)
from anime_catalogue.subsumption import (
    prune_within_layer_tag_ids,
    prune_within_layer_theme_labels,
)
from features.blocks import AvailabilityPolicy, FeatureBundle
from features.synopsis import LatentConfig, TfidfConfig
from features.tags import similarity_tag_ids
from graph import RelationshipIndex
from recommender.catalogue_state import _CatalogueState, _embedding_matrix
from recommender.paths import AffinityPathIndex, CategoricalPathIndex, SynopsisPathIndex, build_synopsis_path_index
from recommender.properties import SimilarityProperty
from recommender.retrieval import RetrievalEngine
from recommender.union import (
    SEMANTIC_EVIDENCE_PATHS,
    RetrievalGroupBudget,
    RetrievalPath,
)
from recommender.weighted_v2 import WeightedV2Index

DEMOGRAPHIC_COMPATIBILITY: dict[str, dict[str, float]] = {
    **{
        anchor.value: {candidate.value: score for candidate, score in targets.items()}
        for anchor, targets in DEMOGRAPHIC_AFFINITY.items()
    },
    **{
        anchor.value.casefold(): {candidate.value.casefold(): score for candidate, score in targets.items()}
        for anchor, targets in DEMOGRAPHIC_AFFINITY.items()
    },
}


class _RetrievalState(msgspec.Struct, frozen=True):
    """Prepared path indexes and resolved path configuration."""

    engine: RetrievalEngine
    similarity_properties: tuple[SimilarityProperty, ...]


def _build_synopsis_index(
    anime_ids: Sequence[int],
    synopsis_features: Sequence[str | None],
    bundle: FeatureBundle,
    active_paths: Sequence[str],
    *,
    include_bm25: bool,
    include_lsa: bool,
    include_embedding: bool,
    embedding_matrix: NDArray[np.floating] | None,
    tfidf_config: TfidfConfig | None,
    latent_config: LatentConfig | None,
) -> tuple[SynopsisPathIndex, tuple[str, ...]]:
    """Fit requested synopsis indexes and return the paths that can nominate candidates.

    A channel requested for scoring can fit from text when its feature block is absent.
    """
    index = build_synopsis_path_index(anime_ids, synopsis_features)
    if include_bm25:
        block = bundle.block('synopsis-bm25')
        if block is not None and isinstance(block.values, csr_matrix):
            index.fit_bm25_matrix(block.values)
        else:
            index.fit_bm25()
    if RetrievalPath.CHAR_3_5G_TFIDF in active_paths:
        index.fit_char_tfidf()
    if include_lsa:
        block = bundle.block('synopsis-lsa')
        if block is not None and not isinstance(block.values, csr_matrix):
            index.fit_lsa_matrix(block.values)
        else:
            index.fit_lsa(tfidf_config, latent_config)
    if embedding_matrix is None and include_embedding:
        embedding_matrix = _embedding_matrix(bundle)
    if embedding_matrix is not None and include_embedding:
        index.fit_embedding_matrix(np.asarray(embedding_matrix, dtype=np.float32))
    enabled_paths = tuple(
        path.value
        for path, enabled in (
            (RetrievalPath.BM25, include_bm25 and RetrievalPath.BM25 in active_paths),
            (RetrievalPath.CHAR_3_5G_TFIDF, RetrievalPath.CHAR_3_5G_TFIDF in active_paths),
            (RetrievalPath.LSA, include_lsa and RetrievalPath.LSA in active_paths),
            (
                RetrievalPath.EMBEDDING,
                include_embedding and embedding_matrix is not None and RetrievalPath.EMBEDDING in active_paths,
            ),
        )
        if enabled
    )
    return index, enabled_paths


def _build_structured_indexes(
    anime_ids: Sequence[int],
    frame: pl.DataFrame,
    genres: Sequence[Sequence[str]],
    themes: Sequence[Sequence[str]],
    demographics: Sequence[Sequence[str]],
    tags: Sequence[Sequence[str]],
    active_paths: Sequence[str],
    *,
    salience_by_property: Mapping[str, Mapping[str, float]] | None = None,
    pruned_themes: Sequence[Sequence[str]] | None = None,
    pruned_similarity_tags: Sequence[Sequence[str]] | None = None,
) -> tuple[dict[str, CategoricalPathIndex], dict[str, AffinityPathIndex]]:
    """Build categorical and affinity indexes for enabled structured paths using curated salience."""
    salience = salience_by_property or {}
    categorical: dict[str, CategoricalPathIndex] = {}
    if RetrievalPath.GENRES in active_paths:
        categorical[RetrievalPath.GENRES] = CategoricalPathIndex(
            anime_ids,
            genres,
            alpha=0.60,
            beta=0.40,
            weights=salience.get('genres'),
        )
    if RetrievalPath.THEMES in active_paths:
        resolved_themes = (
            pruned_themes
            if pruned_themes is not None
            else tuple(prune_within_layer_theme_labels(row) for row in themes)
        )
        categorical[RetrievalPath.THEMES] = CategoricalPathIndex(
            anime_ids,
            resolved_themes,
            alpha=0.75,
            beta=0.25,
            weights=salience.get('themes'),
        )
    if RetrievalPath.TAGS in active_paths:
        resolved_tags = (
            pruned_similarity_tags
            if pruned_similarity_tags is not None
            else tuple(prune_within_layer_tag_ids(similarity_tag_ids(row)) for row in tags)
        )
        categorical[RetrievalPath.TAGS] = CategoricalPathIndex(
            anime_ids,
            resolved_tags,
            alpha=0.80,
            beta=0.20,
            weights=salience.get('tags'),
        )
    affinity: dict[str, AffinityPathIndex] = {}
    if RetrievalPath.DEMOGRAPHIC in active_paths:
        affinity[RetrievalPath.DEMOGRAPHIC.value] = AffinityPathIndex(
            anime_ids, demographics, DEMOGRAPHIC_COMPATIBILITY
        )
    if RetrievalPath.STUDIO in active_paths and 'studio_ids' in frame.columns:
        studio_values = tuple(
            tuple(str(studio_id) for studio_id in (values or ())) for values in frame['studio_ids'].to_list()
        )
        affinity[RetrievalPath.STUDIO.value] = AffinityPathIndex(anime_ids, studio_values)
    return categorical, affinity


def _build_retrieval_state(
    state: _CatalogueState,
    bundle: FeatureBundle,
    active_paths: Sequence[str],
    *,
    include_bm25: bool,
    include_lsa: bool,
    include_embedding: bool,
    synopsis_embedding_matrix: NDArray[np.floating] | None,
    synopsis_tfidf_config: TfidfConfig | None,
    synopsis_latent_config: LatentConfig | None,
    retrieval_limit: int,
    retrieval_batch_size: int,
    retrieval_group_budget: RetrievalGroupBudget | None,
    relationship_index: RelationshipIndex | None = None,
    similarity_properties: Sequence[SimilarityProperty] | None,
    availability_policy: AvailabilityPolicy | None,
) -> _RetrievalState:
    """Build weighted, synopsis, categorical, and affinity retrieval indexes."""
    weighted_v2 = (
        WeightedV2Index(bundle, properties=similarity_properties, availability_policy=availability_policy)
        if RetrievalPath.WEIGHTED_V2 in active_paths
        else None
    )
    synopsis, enabled_synopsis_paths = _build_synopsis_index(
        state.anime_ids,
        state.catalogue.synopsis_features,
        bundle,
        active_paths,
        include_bm25=include_bm25,
        include_lsa=include_lsa,
        include_embedding=include_embedding,
        embedding_matrix=synopsis_embedding_matrix,
        tfidf_config=synopsis_tfidf_config,
        latent_config=synopsis_latent_config,
    )
    resolved_paths = tuple(
        path for path in active_paths if path not in SEMANTIC_EVIDENCE_PATHS or path in enabled_synopsis_paths
    )
    categorical, affinity = _build_structured_indexes(
        state.anime_ids,
        state.frame,
        state.genres,
        state.themes,
        state.demographics,
        state.tags,
        active_paths,
        salience_by_property=state.salience_by_property,
        pruned_themes=state.pruned_themes or None,
        pruned_similarity_tags=state.pruned_similarity_tags or None,
    )
    return _RetrievalState(
        engine=RetrievalEngine(
            synopsis,
            weighted_v2,
            categorical,
            affinity,
            retrieval_limit=retrieval_limit,
            retrieval_batch_size=retrieval_batch_size,
            group_budget=retrieval_group_budget,
            enabled_paths=resolved_paths,
            relationship_index=relationship_index,
        ),
        similarity_properties=() if weighted_v2 is None else weighted_v2.properties,
    )
