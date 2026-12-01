"""Frozen production recommendation ordering over independent path evidence."""

from collections.abc import Mapping, Sequence

import numpy as np

from anime_catalogue.demographics import (
    ContentSeverityLevel,
)
from anime_catalogue.tag_assignment import tag_assignment_registry_identity
from anime_catalogue.taxonomy import Genre, Theme
from anime_catalogue.tone_space import NEUTRAL_TONAL_VECTOR, TonalVector
from config import derive_payload_identity, derive_stage_identity
from features.tags import (
    similarity_tag_ids,
    tag_registry_identity,
)
from recommender.catalogue_state import (
    _CatalogueState as _CatalogueState,
)
from recommender.catalogue_state import (
    _metric_identity,
    _normalized_demographics,
)
from recommender.catalogue_state import (
    _prepare_catalogue as _prepare_catalogue,
)
from recommender.conflicts import is_hard_retrieval_contradiction
from recommender.contracts import RawRecommendation, RecommendationItem
from recommender.index_builder import (
    _build_retrieval_state as _build_retrieval_state,
)
from recommender.index_builder import (
    _build_structured_indexes as _build_structured_indexes,
)
from recommender.index_builder import (
    _build_synopsis_index as _build_synopsis_index,
)
from recommender.index_builder import (
    _RetrievalState as _RetrievalState,
)
from recommender.inputs import RecommenderInputs
from recommender.plan import RecommenderPlan
from recommender.post_ranking import (
    AnimePostRankingMetadata,
    _DenseSimilarityRanker,
    apply_metadata_post_ranking,
)
from recommender.qualification import (
    expand_story_line_entrypoints,
    nominate_story_line_entrypoints,
    qualify_candidates,
)
from recommender.qualification_policy import DEFAULT_QUALIFICATION_POLICY, CandidateProfile
from recommender.ranking import ScoredCandidate, ScoreDescending
from recommender.scoring import (
    SPECIFIC_HOOK_AND_TONE_TAGS,
    ScoringCatalogView,
    ScoringConfig,
    ScoringProperty,
    fuse_synopsis_vectors,
    make_salience_tversky,
    make_salience_weighted_tag_metric,
    score_candidates,
    sigmoid_embedding_gate_array,
    to_recommendation_item,
)
from recommender.surfacing import SurfacingPolicy
from recommender.synopsis_fusion import resolve_sigmoid_gate_params
from recommender.union import (
    CATEGORICAL_EVIDENCE_PATHS,
    SEMANTIC_EVIDENCE_PATHS,
    UNION_POLICY_IDENTITY,
    RetrievalDiagnostics,
    RetrievalPath,
    UnionCandidate,
    build_union,
)

RECOMMENDER_POLICY_DESCRIPTOR = {
    'score_domain': 'finite-non-negative',
    'retrieval': 'deterministic-path-reduction',
    'ranking': 'score-descending-candidate-id-ascending',
}
DEFAULT_RECOMMENDATION_SOURCE_BATCH_SIZE = 100
LOW_RECALL_FALLBACK_TRIGGER = 10
LOW_RECALL_FALLBACK_MAX_RESULTS = 20
LOW_RECALL_FALLBACK_MIN_COSINE = 0.45
LOW_RECALL_FALLBACK_SCAN_LIMIT = 300
LOW_RECALL_FALLBACK_SCORE_SCALE = 0.50


class Recommender:
    """Production recommender with shared retrieval indexes and frozen v2 scoring."""

    def __init__(
        self,
        inputs: RecommenderInputs,
        plan: RecommenderPlan,
    ) -> None:
        active_retrieval_paths = plan.retrieval_paths
        self._rating_policy = plan.rating_policy
        state = _prepare_catalogue(
            inputs.frame,
            inputs.bundle,
            self._rating_policy,
            manual_relationships=inputs.manual_relationships,
            relationship_index=inputs.relationship_index,
        )
        self._catalogue_state = state
        self._hook_tags_by_id = {
            anime_id: tags & SPECIFIC_HOOK_AND_TONE_TAGS for anime_id, tags in state.tags_by_id.items()
        }
        self._relationship_index = inputs.relationship_index
        self._relationship_policy_identity = plan.relationship_policy_identity
        self._ranking_policy = plan.ranking_policy
        self._scoring_paths = frozenset(plan.scoring_paths)
        self._scoring_properties = tuple(
            ScoringProperty(
                name=scoring_property.name,
                weight=scoring_property.weight,
                metric=(
                    make_salience_weighted_tag_metric(weight_map=state.salience_by_property.get(scoring_property.name))
                    if scoring_property.name == 'tags' and scoring_property.csr_tversky_params is not None
                    else make_salience_tversky(
                        alpha=scoring_property.csr_tversky_params[0],
                        beta=scoring_property.csr_tversky_params[1],
                        weight_map=state.salience_by_property.get(scoring_property.name),
                    )
                    if scoring_property.csr_tversky_params is not None
                    else scoring_property.metric
                ),
                metric_identity=scoring_property.metric_identity,
                csr_tversky_params=scoring_property.csr_tversky_params,
            )
            for scoring_property in plan.scoring_properties
        )
        self._scoring_property_values = dict(inputs.scoring_property_values or {})
        self._availability_policy_identity = plan.availability_policy_identity
        self._feature_configuration_identity = inputs.feature_configuration_identity
        self._embedding_gate_low = plan.embedding_gate_low
        self._embedding_gate_high = plan.embedding_gate_high
        self._gated_synopsis_transfer = plan.gated_synopsis_transfer
        self._evidence_qualified_multiplier = plan.evidence_qualified_multiplier
        self._pure_tone_contradiction_guard = plan.pure_tone_contradiction_guard
        self._generic_genre_suppression = plan.generic_genre_suppression
        self._hook_tag_promotion = plan.hook_tag_promotion
        self._structure_policy = plan.structure_policy
        self._language_policy = plan.language_policy
        self._metadata_post_ranking = plan.metadata_post_ranking
        self._scoring_config = ScoringConfig(
            properties=self._scoring_properties,
            rating_policy=self._rating_policy,
            ranking_policy=self._ranking_policy,
            structure_policy=self._structure_policy,
            language_policy=self._language_policy,
            synopsis_scoring_paths=tuple(sorted(self._scoring_paths)),
            embedding_gate_low=self._embedding_gate_low,
            embedding_gate_high=self._embedding_gate_high,
            gated_synopsis_transfer=self._gated_synopsis_transfer,
            evidence_qualified_multiplier=self._evidence_qualified_multiplier,
            pure_tone_contradiction_guard=self._pure_tone_contradiction_guard,
            generic_genre_suppression=self._generic_genre_suppression,
            hook_tag_promotion=self._hook_tag_promotion,
        )
        self._resolved_plan_identity = plan.identity
        self._synopsis_tfidf_config = inputs.synopsis_tfidf_config
        self._synopsis_latent_config = inputs.synopsis_latent_config
        self._surfacing_policy = inputs.surfacing_policy or SurfacingPolicy()
        retrieval_state = _build_retrieval_state(
            state,
            inputs.bundle,
            active_retrieval_paths,
            include_bm25=plan.has_path(RetrievalPath.BM25) or RetrievalPath.BM25 in self._scoring_paths,
            include_lsa=plan.has_path(RetrievalPath.LSA) or RetrievalPath.LSA in self._scoring_paths,
            include_embedding=plan.has_path(RetrievalPath.EMBEDDING) or RetrievalPath.EMBEDDING in self._scoring_paths,
            synopsis_embedding_matrix=inputs.synopsis_embedding_matrix,
            synopsis_tfidf_config=inputs.synopsis_tfidf_config,
            synopsis_latent_config=inputs.synopsis_latent_config,
            retrieval_limit=plan.retrieval_limit,
            retrieval_batch_size=plan.retrieval_batch_size,
            retrieval_group_budget=plan.retrieval_group_budget,
            relationship_index=inputs.relationship_index,
            similarity_properties=plan.similarity_properties,
            availability_policy=plan.availability_policy,
        )
        self._similarity_properties = retrieval_state.similarity_properties
        self._retrieval = retrieval_state.engine
        self._pairwise_dense_cosine_cache: dict[tuple[int, int], float] = {}
        self._source_dense_cosine_rows: dict[int, np.ndarray] = {}
        self._post_ranking_meta_by_row = tuple(
            state.post_ranking_metadata_by_id.get(anime_id) for anime_id in state.anime_ids
        )
        self._themes_by_row = tuple(state.themes_by_id.get(anime_id, frozenset()) for anime_id in state.anime_ids)
        self._genres_by_row = tuple(state.genres_by_id.get(anime_id, frozenset()) for anime_id in state.anime_ids)
        self._tags_by_row = tuple(state.tags_by_id.get(anime_id, frozenset()) for anime_id in state.anime_ids)
        self._hook_tags_by_row = tuple(self._hook_tags_by_id.get(anime_id, frozenset()) for anime_id in state.anime_ids)
        self._tonal_coordinate_by_row = tuple(
            state.tonal_coordinate_by_id.get(anime_id, NEUTRAL_TONAL_VECTOR) for anime_id in state.anime_ids
        )
        self._content_severity_by_row = tuple(
            state.content_severity_by_id.get(anime_id, ContentSeverityLevel.LEVEL_0_UNIVERSAL)
            for anime_id in state.anime_ids
        )
        self._ratings_by_row = tuple(state.ratings_by_id.get(anime_id) for anime_id in state.anime_ids)
        self._demographics_by_row = tuple(
            state.demographics_by_id.get(anime_id, frozenset()) for anime_id in state.anime_ids
        )
        self._parsed_genres_by_row = tuple(
            state.parsed_genres_by_id.get(anime_id, frozenset()) for anime_id in state.anime_ids
        )
        self._parsed_themes_by_row = tuple(
            state.parsed_themes_by_id.get(anime_id, frozenset()) for anime_id in state.anime_ids
        )
        self._tag_enums_by_row = tuple(state.tag_enums_by_id.get(anime_id, frozenset()) for anime_id in state.anime_ids)
        self._taxonomy_tokens_by_row = tuple(
            state.taxonomy_tokens_by_id.get(anime_id, frozenset()) for anime_id in state.anime_ids
        )
        self._thematic_leaf_tokens_by_row = tuple(
            state.thematic_leaf_tokens_by_id.get(anime_id, frozenset()) for anime_id in state.anime_ids
        )
        self._narrative_profiles_by_row = tuple(
            state.narrative_profiles_by_id.get(anime_id) for anime_id in state.anime_ids
        )
        self._synopses_by_row = tuple(state.synopses_by_id.get(anime_id) for anime_id in state.anime_ids)
        self._languages_by_row = tuple(state.origin_language_by_id.get(anime_id) for anime_id in state.anime_ids)

    @property
    def relationship_fingerprint(self) -> str:
        """Return the structural graph identity used by this recommender."""
        if self._relationship_index is None:
            return 'none'
        return self._relationship_index.fingerprint()

    @property
    def retrieval_identity(self) -> str:
        """Return a deterministic identity for retrieval and group reduction."""
        return self._retrieval.identity

    @property
    def union_identity(self) -> str:
        """Return the active candidate-merging policy identity."""
        return UNION_POLICY_IDENTITY

    @property
    def ranking_identity(self) -> str:
        """Return the active ordering policy identity."""
        return self._ranking_policy.identity

    @property
    def policy_identity(self) -> str:
        """Return one deterministic identity for all recommendation policy choices."""
        return derive_stage_identity(
            'recommender',
            contract_identity='recommendation-policy-v1',
            source_identity='none',
            configuration_identity=derive_payload_identity(self._policy_configuration()),
            policy_identity=derive_payload_identity(RECOMMENDER_POLICY_DESCRIPTOR),
            producer_identity='recommender.pipeline',
        )

    def _policy_configuration(self) -> dict[str, object]:
        """Build the semantic configuration payload used by policy identity."""
        return {
            'recommender_policy': RECOMMENDER_POLICY_DESCRIPTOR,
            'relationship_graph': self.relationship_fingerprint,
            'relationship_policy': self._relationship_policy_identity,
            'catalogue': derive_payload_identity(tuple(self._catalogue_state.anime_ids)),
            'feature_configuration': self._feature_configuration_identity,
            'synopsis_configuration': {
                'tfidf': self._synopsis_tfidf_config,
                'latent': self._synopsis_latent_config,
            },
            'rating': self._rating_policy.identity,
            'scoring_paths': tuple(sorted(self._scoring_paths)),
            'resolved_plan': self._resolved_plan_identity,
            'metadata_post_ranking': self._metadata_post_ranking,
            'retrieval': self.retrieval_identity,
            'union': self.union_identity,
            'ranking': self.ranking_identity,
            'surfacing': {
                'name': self._surfacing_policy.name,
                'minimum_score': self._surfacing_policy.minimum_score,
                'maximum_results': self._surfacing_policy.maximum_results,
                'max_per_franchise': self._surfacing_policy.max_per_franchise,
                'canonical_entrypoint_surfacing': self._surfacing_policy.canonical_entrypoint_surfacing,
            },
            'similarity_properties': [
                {
                    'name': property_spec.name,
                    'weight': property_spec.weight,
                    'metric': property_spec.metric,
                    'content': property_spec.contributes_to_content,
                }
                for property_spec in self._similarity_properties
            ],
            'scoring_properties': [
                {
                    'name': property_spec.name,
                    'weight': property_spec.weight,
                    'metric': property_spec.metric_identity or _metric_identity(property_spec.metric),
                }
                for property_spec in self._scoring_properties
            ],
            'scoring_property_values': derive_payload_identity(self._scoring_property_values),
            'scoring_version': 'scoring-v3-3',
            'availability_policy': self._availability_policy_identity,
            'tag_vocabulary_identity': tag_registry_identity(),
            'tag_assignment_identity': tag_assignment_registry_identity(),
        }

    @property
    def last_retrieval_diagnostics(self) -> RetrievalDiagnostics:
        """Return aggregate counts from the most recent raw recommendation batch."""
        return self._retrieval.last_diagnostics

    @property
    def titles(self) -> Mapping[int, str]:
        """Return the read-only mapping of anime IDs to canonical titles."""
        return self._catalogue_state.titles

    def recommend(
        self,
        source_anime_id: int,
        *,
        limit: int,
    ) -> tuple[RecommendationItem, ...]:
        """Return ranked recommendations for a single source anime."""
        return self.recommend_batch((source_anime_id,), limit=limit)[source_anime_id]

    def recommend_batch(
        self,
        source_anime_ids: Sequence[int],
        *,
        limit: int,
        source_batch_size: int = DEFAULT_RECOMMENDATION_SOURCE_BATCH_SIZE,
    ) -> Mapping[int, tuple[RecommendationItem, ...]]:
        """Return ranked recommendations for multiple sources in bounded batches."""
        if limit < 1:
            raise ValueError('limit must be positive')
        if source_batch_size < 1:
            raise ValueError('source_batch_size must be positive')

        recommendations: dict[int, tuple[RecommendationItem, ...]] = {}
        try:
            for start in range(0, len(source_anime_ids), source_batch_size):
                end = min(start + source_batch_size, len(source_anime_ids))
                batch_ids = source_anime_ids[start:end]
                raw_results = self._post_rank_batch(batch_ids)
                for source_id in batch_ids:
                    recommendations[source_id] = self._present_raw_items(
                        raw_results[source_id],
                        limit=limit,
                        source_anime_id=source_id,
                    )
                if end < len(source_anime_ids):
                    self._pairwise_dense_cosine_cache.clear()
                    if hasattr(self, '_source_dense_cosine_rows'):
                        self._source_dense_cosine_rows.clear()
        finally:
            if hasattr(self, '_source_dense_cosine_rows'):
                self._source_dense_cosine_rows.clear()
        return recommendations

    def _present_raw_items(
        self,
        raw_items: Sequence[RawRecommendation],
        *,
        limit: int,
        source_anime_id: int | None = None,
    ) -> tuple[RecommendationItem, ...]:
        franchise_by_id = self._relationship_index.franchise_by_id if self._relationship_index is not None else None
        franchise_id_by_id = (
            self._relationship_index.franchise_id_by_id if self._relationship_index is not None else None
        )
        same_story_exclusions = (
            self._relationship_index.exclusions_by_id if self._relationship_index is not None else None
        )
        story_line_by_id = (
            self._relationship_index.story_line_entrypoint_by_id if self._relationship_index is not None else None
        )
        surfaced_items = self._surfacing_policy.surface(
            raw_items,
            franchise_by_id=franchise_by_id,
            same_story_exclusions_by_id=same_story_exclusions,
            story_line_by_id=story_line_by_id,
            source_anime_id=source_anime_id,
            franchise_id_by_id=franchise_id_by_id,
        )[:limit]
        if source_anime_id is not None and len(surfaced_items) < min(limit, LOW_RECALL_FALLBACK_TRIGGER):
            surfaced_items = self._append_low_recall_dense_fallback(
                source_anime_id,
                surfaced_items,
                limit=limit,
            )
        return tuple(to_recommendation_item(item.anime_id, item.score) for item in surfaced_items)

    def _append_low_recall_dense_fallback(
        self,
        source_anime_id: int,
        surfaced_items: tuple[RawRecommendation, ...],
        *,
        limit: int,
    ) -> tuple[RawRecommendation, ...]:
        """Backfill sparse anchors with same-genre dense neighbors under full safety guards."""
        cosine_row = getattr(self, '_source_dense_cosine_rows', {}).get(source_anime_id)
        if cosine_row is None or cosine_row.size == 0:
            return surfaced_items

        source_index = self._catalogue_state.index_by_id.get(source_anime_id)
        if source_index is None:
            return surfaced_items

        target_count = min(limit, self._surfacing_policy.maximum_results, LOW_RECALL_FALLBACK_MAX_RESULTS)
        if len(surfaced_items) >= target_count:
            return surfaced_items

        source_genres = frozenset(self._catalogue_state.genres[source_index])
        profile_key = (
            self._catalogue_state.ratings[source_index],
            _normalized_demographics(self._catalogue_state.demographics[source_index]),
        )
        ineligible_ids = self._catalogue_state.ineligible_ids_by_profile.get(profile_key, frozenset())

        rel_index = self._relationship_index
        same_story_exclusions = (
            rel_index.exclusions_by_id.get(source_anime_id, frozenset()) if rel_index else frozenset()
        )
        entrypoint_by_id: Mapping[int, int] = rel_index.story_line_entrypoint_by_id if rel_index else {}
        franchise_id_by_id: Mapping[int, int] = rel_index.franchise_id_by_id if rel_index else {}
        source_franchise_id = franchise_id_by_id.get(source_anime_id)

        seen_ids: set[int] = {source_anime_id, *(item.anime_id for item in surfaced_items)}
        score_ceiling = min((item.score for item in surfaced_items), default=1.0) * 0.95
        scan_count = min(LOW_RECALL_FALLBACK_SCAN_LIMIT, int(cosine_row.size))
        top_indices = np.argpartition(cosine_row, -scan_count)[-scan_count:]
        top_indices = top_indices[np.argsort(cosine_row[top_indices])[::-1]]

        tonal_by_id = getattr(self._catalogue_state, 'tonal_coordinate_by_id', {})
        parsed_genres_by_id = getattr(self._catalogue_state, 'parsed_genres_by_id', {})
        source_tone = tonal_by_id.get(source_anime_id, NEUTRAL_TONAL_VECTOR)
        source_parsed_genres = parsed_genres_by_id.get(source_anime_id, frozenset())

        fallback_hits: list[tuple[int, int, float]] = []
        for row_idx in top_indices:
            cosine = float(cosine_row[row_idx])
            if not np.isfinite(cosine):
                continue
            if cosine < LOW_RECALL_FALLBACK_MIN_COSINE:
                break

            candidate_id = self._catalogue_state.anime_ids[int(row_idx)]
            entrypoint_id = entrypoint_by_id.get(candidate_id, candidate_id)
            if entrypoint_id in seen_ids or entrypoint_id in same_story_exclusions or entrypoint_id in ineligible_ids:
                continue

            entrypoint_index = self._catalogue_state.index_by_id.get(entrypoint_id)
            if entrypoint_index is None:
                continue
            if source_genres and source_genres.isdisjoint(self._catalogue_state.genres[entrypoint_index]):
                continue
            if is_hard_retrieval_contradiction(
                source_genres=source_parsed_genres,
                source_themes=frozenset(),
                source_tags=frozenset(),
                source_tone=source_tone,
                source_content_level=ContentSeverityLevel.LEVEL_2_TEEN,
                candidate_genres=parsed_genres_by_id.get(entrypoint_id, frozenset()),
                candidate_themes=frozenset(),
                candidate_tone=tonal_by_id.get(entrypoint_id, NEUTRAL_TONAL_VECTOR),
                candidate_content_level=ContentSeverityLevel.LEVEL_2_TEEN,
            ):
                continue

            candidate_franchise_id = franchise_id_by_id.get(entrypoint_id)
            if source_franchise_id is not None and candidate_franchise_id == source_franchise_id:
                continue
            fallback_hits.append((entrypoint_id, candidate_id, cosine))
            seen_ids.add(entrypoint_id)

        if not fallback_hits:
            return surfaced_items

        max_fallback_cosine = fallback_hits[0][2]
        combined = list(surfaced_items)
        for entrypoint_id, candidate_id, cosine in fallback_hits:
            scaled_ceiling = score_ceiling * (cosine / max_fallback_cosine) if max_fallback_cosine > 0.0 else 0.0
            fallback_score = min(cosine * LOW_RECALL_FALLBACK_SCORE_SCALE, scaled_ceiling)
            combined.append(
                RawRecommendation(
                    anime_id=entrypoint_id,
                    witness_member_id=candidate_id,
                    score=fallback_score,
                    retrieval_paths=('embedding_fallback',),
                    semantic_available=True,
                    categorical_available=bool(source_genres),
                )
            )
        return self._surfacing_policy.select_in_order(
            combined,
            franchise_by_id=rel_index.franchise_by_id if rel_index else None,
            franchise_id_by_id=franchise_id_by_id,
            same_story_exclusions_by_id=rel_index.exclusions_by_id if rel_index else None,
            source_anime_id=source_anime_id,
            limit=target_count,
        )

    def _score_batch(
        self,
        source_anime_ids: Sequence[int],
    ) -> Mapping[int, tuple[ScoredCandidate, ...]]:
        """Retrieve, qualify, and score candidates for each source anime."""
        source_indices = tuple(
            self._catalogue_state.index_by_id[source_anime_id] for source_anime_id in source_anime_ids
        )
        ineligible_ids_by_source = tuple(
            self._catalogue_state.ineligible_ids_by_profile.get(
                (
                    self._catalogue_state.ratings[source_index],
                    _normalized_demographics(self._catalogue_state.demographics[source_index]),
                ),
                frozenset(),
            )
            for source_index in source_indices
        )
        ineligible_masks_by_source = tuple(
            self._catalogue_state.ineligible_masks_by_profile.get(
                (
                    self._catalogue_state.ratings[source_index],
                    _normalized_demographics(self._catalogue_state.demographics[source_index]),
                ),
            )
            for source_index in source_indices
        )
        retrieval = self._retrieval.retrieve(
            source_indices,
            ineligible_ids_by_source=ineligible_ids_by_source,
            ineligible_masks_by_source=ineligible_masks_by_source,
        )
        synopsis_ranker = getattr(self._retrieval, 'synopsis', None)
        if retrieval.embedding_cosines is not None:
            for row_number, source_anime_id in enumerate(source_anime_ids):
                self._source_dense_cosine_rows[source_anime_id] = retrieval.embedding_cosines[row_number]
        batch_csr_intersections = {}
        if source_indices:
            source_index_list = list(source_indices)
            for prop_name, csr_bundle in (
                ('tags', self._catalogue_state.tags_csr),
                ('themes', self._catalogue_state.themes_csr),
                ('genres', self._catalogue_state.genres_csr),
            ):
                if csr_bundle is not None:
                    weighted_matrix = csr_bundle.matrix
                    batch_csr_intersections[prop_name] = (
                        weighted_matrix[source_index_list] @ weighted_matrix.T
                    ).tocsr()
        results: dict[int, tuple[ScoredCandidate, ...]] = {}
        for row_number, source_anime_id in enumerate(source_anime_ids):
            source_index = source_indices[row_number]
            path_results = retrieval.results[row_number]
            eligible_ids = self._catalogue_state.eligible_ids_by_profile.get(
                (
                    self._catalogue_state.ratings[source_index],
                    _normalized_demographics(self._catalogue_state.demographics[source_index]),
                ),
                frozenset(),
            )

            canonical_eligibility_cache: dict[int, bool] = {}
            source_exclusions = (
                self._relationship_index.same_story_exclusions(source_anime_id)
                if self._relationship_index is not None
                else frozenset()
            )
            source_metadata = self._catalogue_state.post_ranking_metadata_by_id.get(source_anime_id)
            source_themes = self._catalogue_state.themes_by_id.get(source_anime_id, frozenset())
            source_hook_tags = self._hook_tags_by_id.get(source_anime_id, frozenset())
            source_genres = self._catalogue_state.genres_by_id.get(source_anime_id, frozenset())
            source_raw_tags = self._catalogue_state.tags_by_id.get(source_anime_id, frozenset())
            source_tonal_coordinate = self._catalogue_state.tonal_coordinate_by_id.get(
                source_anime_id, NEUTRAL_TONAL_VECTOR
            )
            source_content_level = self._catalogue_state.content_severity_by_id.get(
                source_anime_id, ContentSeverityLevel.LEVEL_0_UNIVERSAL
            )

            def is_canonical(
                candidate_id: int,
                source_id: int = source_anime_id,
                allowed_ids: frozenset[int] = eligible_ids,
                eligibility_cache: dict[int, bool] = canonical_eligibility_cache,
                exclusions: frozenset[int] = source_exclusions,
                source_metadata: AnimePostRankingMetadata | None = source_metadata,
                source_themes: frozenset[Theme] = source_themes,
                hook_tags: frozenset[str] = source_hook_tags,
                source_genres: frozenset[Genre] = source_genres,
                source_raw_tags: frozenset[str] = source_raw_tags,
                tonal_coordinate: TonalVector = source_tonal_coordinate,
                content_level: ContentSeverityLevel = source_content_level,
            ) -> bool:
                cached_eligibility = eligibility_cache.get(candidate_id)
                if cached_eligibility is not None:
                    return cached_eligibility
                is_candidate_eligible = self._canonical_candidate_is_eligible(
                    source_id,
                    candidate_id,
                    allowed_ids,
                    source_exclusions=exclusions,
                    source_meta=source_metadata,
                    source_themes=source_themes,
                    source_tags=hook_tags,
                    source_genres=source_genres,
                    source_raw_tags=source_raw_tags,
                    source_tone=tonal_coordinate,
                    source_content_level=content_level,
                )
                eligibility_cache[candidate_id] = is_candidate_eligible
                return is_candidate_eligible

            qualified = qualify_candidates(
                source_anime_id,
                build_union(
                    path_results,
                    original_path_results=(
                        retrieval.original_results[row_number] if retrieval.original_results else None
                    ),
                ),
                relationship_index=self._relationship_index,
                is_eligible=eligible_ids.__contains__,
                is_canonical_eligible=is_canonical,
            )
            entrypoint_candidates, _ = nominate_story_line_entrypoints(
                source_anime_id,
                qualified,
                relationship_index=self._relationship_index,
                is_eligible=eligible_ids.__contains__,
                is_canonical_eligible=is_canonical,
            )
            scoring_candidates, scoring_entity_ids = expand_story_line_entrypoints(
                entrypoint_candidates,
                relationship_index=self._relationship_index,
            )
            synopsis_pairwise_dense: dict[int, float] | None = None
            rating_embedding_cosine: dict[int, float] | None = None
            if (
                synopsis_ranker is not None
                and hasattr(synopsis_ranker, 'pairwise_dense_similarities')
                and scoring_candidates
            ):
                synopsis_pairwise_dense, rating_embedding_cosine = self._score_synopsis_candidates(
                    synopsis_ranker,
                    source_anime_id=source_anime_id,
                    source_index=source_index,
                    candidates=scoring_candidates,
                    scoring_entity_ids=scoring_entity_ids,
                    precomputed_cosine_row=(
                        retrieval.embedding_cosines[row_number] if retrieval.embedding_cosines is not None else None
                    ),
                )

            catalog_view = getattr(self, '_catalog_view', None)
            if catalog_view is None:
                catalog_view = self._scoring_catalog_view()
                self._catalog_view = catalog_view
            precomputed_csr_rows = (
                {prop_name: batch_mat.getrow(row_number) for prop_name, batch_mat in batch_csr_intersections.items()}
                if batch_csr_intersections
                else None
            )
            results[source_anime_id] = score_candidates(
                source_anime_id,
                scoring_candidates,
                catalog=catalog_view,
                config=self._scoring_config,
                recommendation_entity_ids=scoring_entity_ids,
                property_values=self._scoring_property_values,
                synopsis_pairwise_dense=synopsis_pairwise_dense,
                rating_embedding_cosine=rating_embedding_cosine,
                precomputed_csr_rows=precomputed_csr_rows,
            )
        return results

    def _score_synopsis_candidates(
        self,
        synopsis_ranker: _DenseSimilarityRanker,
        *,
        source_anime_id: int,
        source_index: int,
        candidates: Sequence[UnionCandidate],
        scoring_entity_ids: Mapping[int, int],
        precomputed_cosine_row: np.ndarray | None,
    ) -> tuple[dict[int, float], dict[int, float] | None]:
        """Fuse synopsis scores and retain raw embedding cosines for later ranking."""
        target_indices = [self._catalogue_state.index_by_id[candidate.anime_id] for candidate in candidates]
        fitted_paths = getattr(synopsis_ranker, 'fitted_paths', ())
        active_scoring_paths = tuple(path for path in self._scoring_paths if path in fitted_paths)
        bm25_similarities = (
            synopsis_ranker.pairwise_dense_similarities(RetrievalPath.BM25, source_index, target_indices)
            if RetrievalPath.BM25 in self._scoring_paths and RetrievalPath.BM25 in fitted_paths
            else np.zeros(len(target_indices), dtype=np.float32)
        )
        lsa_similarities = (
            synopsis_ranker.pairwise_dense_similarities(RetrievalPath.LSA, source_index, target_indices)
            if RetrievalPath.LSA in self._scoring_paths and RetrievalPath.LSA in fitted_paths
            else np.zeros(len(target_indices), dtype=np.float32)
        )
        rating_embedding_cosine: dict[int, float] | None = None
        if RetrievalPath.EMBEDDING in self._scoring_paths and RetrievalPath.EMBEDDING in fitted_paths:
            candidate_ids = [candidate.anime_id for candidate in candidates]
            cosine_target_ids = list(dict.fromkeys((*candidate_ids, *scoring_entity_ids.values())))
            cosine_target_indices = [
                self._catalogue_state.index_by_id[anime_id]
                for anime_id in cosine_target_ids
                if anime_id in self._catalogue_state.index_by_id
            ]
            resolved_cosine_ids = [
                anime_id for anime_id in cosine_target_ids if anime_id in self._catalogue_state.index_by_id
            ]
            if precomputed_cosine_row is not None:
                all_embedding_similarities = precomputed_cosine_row[cosine_target_indices]
            else:
                all_embedding_similarities = synopsis_ranker.pairwise_dense_similarities(
                    RetrievalPath.EMBEDDING, source_index, cosine_target_indices
                )
            rating_embedding_cosine = {}
            for anime_id, similarity in zip(resolved_cosine_ids, all_embedding_similarities, strict=True):
                similarity_value = float(similarity)
                rating_embedding_cosine[anime_id] = similarity_value
                if np.isfinite(similarity):
                    self._pairwise_dense_cosine_cache[(source_anime_id, anime_id)] = similarity_value
            embedding_similarities = np.array(
                [rating_embedding_cosine.get(anime_id, 0.0) for anime_id in candidate_ids],
                dtype=np.float32,
            )
            gate_center, gate_slope = resolve_sigmoid_gate_params(self._embedding_gate_low, self._embedding_gate_high)
            gated_embedding_similarities = sigmoid_embedding_gate_array(
                embedding_similarities,
                slope=gate_slope,
                center=gate_center,
            )
        else:
            gated_embedding_similarities = np.zeros(len(target_indices), dtype=np.float32)
        fused_synopsis_similarities = fuse_synopsis_vectors(
            bm25_similarities,
            lsa_similarities,
            gated_embedding_similarities,
            active_paths=active_scoring_paths,
        )
        synopsis_pairwise_dense = {
            candidate.anime_id: float(similarity)
            for candidate, similarity in zip(candidates, fused_synopsis_similarities, strict=True)
        }
        return synopsis_pairwise_dense, rating_embedding_cosine

    def _scoring_catalog_view(self) -> ScoringCatalogView:
        state = self._catalogue_state
        return ScoringCatalogView(
            genres_by_id=state.genres_by_id,
            themes_by_id=state.themes_by_id,
            tags_by_id=state.tags_by_id,
            demographics_by_id=state.demographics_by_id,
            ratings_by_id=state.ratings_by_id,
            clash_masks_by_id=state.clash_masks_by_id,
            narrative_profiles_by_id=state.narrative_profiles_by_id,
            languages_by_id=state.origin_language_by_id,
            synopses_by_id=state.synopses_by_id,
            taxonomy_tokens_by_id=state.taxonomy_tokens_by_id,
            thematic_leaf_tokens_by_id=state.thematic_leaf_tokens_by_id,
            similarity_tags_by_id=state.similarity_tags_by_id,
            parsed_genres_by_id=state.parsed_genres_by_id,
            parsed_themes_by_id=state.parsed_themes_by_id,
            tag_enums_by_id=state.tag_enums_by_id,
            tags_csr=state.tags_csr,
            themes_csr=state.themes_csr,
            genres_csr=state.genres_csr,
            index_by_id=state.index_by_id,
            ratings_by_row=getattr(self, '_ratings_by_row', None),
            parsed_genres_by_row=getattr(self, '_parsed_genres_by_row', None),
            parsed_themes_by_row=getattr(self, '_parsed_themes_by_row', None),
            tag_enums_by_row=getattr(self, '_tag_enums_by_row', None),
            taxonomy_tokens_by_row=getattr(self, '_taxonomy_tokens_by_row', None),
            thematic_leaf_tokens_by_row=getattr(self, '_thematic_leaf_tokens_by_row', None),
            narrative_profiles_by_row=getattr(self, '_narrative_profiles_by_row', None),
            synopses_by_row=getattr(self, '_synopses_by_row', None),
            languages_by_row=getattr(self, '_languages_by_row', None),
        )

    def _pairwise_dense_cosine(
        self, source_anime_id: int, candidate_id: int, fallback: float | None = None
    ) -> float | None:
        """Compute pairwise dense synopsis similarity between source and candidate."""
        index_by_id = getattr(self._catalogue_state, 'index_by_id', {})
        candidate_index = index_by_id.get(candidate_id)
        if candidate_index is None:
            return fallback

        source_rows = getattr(self, '_source_dense_cosine_rows', None)
        if source_rows is not None:
            cached_row = source_rows.get(source_anime_id)
            if cached_row is not None:
                cached_similarity = float(cached_row[candidate_index])
                return cached_similarity if np.isfinite(cached_similarity) else fallback

        if hasattr(self, '_pairwise_dense_cosine_cache'):
            cached_similarity = self._pairwise_dense_cosine_cache.get((source_anime_id, candidate_id))
            if cached_similarity is not None:
                return cached_similarity

        synopsis_ranker = getattr(getattr(self, '_retrieval', None), 'synopsis', None)
        fitted_paths = getattr(synopsis_ranker, 'fitted_paths', ())
        if synopsis_ranker is None or RetrievalPath.EMBEDDING not in fitted_paths:
            return fallback

        source_index = index_by_id.get(source_anime_id)
        if source_index is None:
            return fallback

        if source_rows is not None and hasattr(synopsis_ranker, 'pairwise_dense_similarities'):
            source_similarities = synopsis_ranker.pairwise_dense_similarities(
                RetrievalPath.EMBEDDING,
                source_index,
                range(len(self._catalogue_state.anime_ids)),
            )
            source_rows[source_anime_id] = source_similarities
            candidate_similarity = float(source_similarities[candidate_index])
            return candidate_similarity if np.isfinite(candidate_similarity) else fallback

        similarities = synopsis_ranker.pairwise_dense_similarities(
            RetrievalPath.EMBEDDING, source_index, [candidate_index]
        )
        if len(similarities) > 0 and np.isfinite(similarities[0]):
            candidate_similarity = float(similarities[0])
            if hasattr(self, '_pairwise_dense_cosine_cache'):
                self._pairwise_dense_cosine_cache[(source_anime_id, candidate_id)] = candidate_similarity
            return candidate_similarity
        return fallback

    def _candidate_profile(self, anime_id: int) -> CandidateProfile:
        state = self._catalogue_state
        row_index = state.index_by_id.get(anime_id) if hasattr(self, '_post_ranking_meta_by_row') else None
        if row_index is not None:
            return CandidateProfile(
                anime_id=anime_id,
                genres=self._genres_by_row[row_index],
                themes=self._themes_by_row[row_index],
                raw_tags=self._tags_by_row[row_index],
                hook_tags=self._hook_tags_by_row[row_index],
                tone=self._tonal_coordinate_by_row[row_index],
                content_level=self._content_severity_by_row[row_index],
                meta=self._post_ranking_meta_by_row[row_index],
            )
        return CandidateProfile(
            anime_id=anime_id,
            genres=state.genres_by_id.get(anime_id, frozenset()),
            themes=state.themes_by_id.get(anime_id, frozenset()),
            raw_tags=state.tags_by_id.get(anime_id, frozenset()),
            hook_tags=self._hook_tags_by_id.get(anime_id, frozenset()),
            tone=state.tonal_coordinate_by_id.get(anime_id, NEUTRAL_TONAL_VECTOR),
            content_level=state.content_severity_by_id.get(anime_id, ContentSeverityLevel.LEVEL_0_UNIVERSAL),
            meta=state.post_ranking_metadata_by_id.get(anime_id),
        )

    def _canonical_candidate_is_eligible(
        self,
        source_anime_id: int,
        candidate_id: int,
        eligible_ids: frozenset[int],
        *,
        source_exclusions: frozenset[int] | None = None,
        source_meta: AnimePostRankingMetadata | None = None,
        source_themes: frozenset[Theme] | None = None,
        source_tags: frozenset[str] | None = None,
        source_genres: frozenset[Genre] | None = None,
        source_raw_tags: frozenset[str] | None = None,
        source_tone: TonalVector | None = None,
        source_content_level: ContentSeverityLevel | None = None,
    ) -> bool:
        if candidate_id not in eligible_ids:
            return False
        exclusions = (
            source_exclusions
            if source_exclusions is not None
            else (
                self._relationship_index.same_story_exclusions(source_anime_id)
                if self._relationship_index is not None
                else frozenset()
            )
        )
        if candidate_id in exclusions:
            return False

        candidate_profile = self._candidate_profile(candidate_id)
        base_source = self._candidate_profile(source_anime_id)
        source_profile = CandidateProfile(
            anime_id=source_anime_id,
            genres=base_source.genres if source_genres is None else source_genres,
            themes=base_source.themes if source_themes is None else source_themes,
            raw_tags=base_source.raw_tags if source_raw_tags is None else source_raw_tags,
            hook_tags=base_source.hook_tags if source_tags is None else source_tags,
            tone=base_source.tone if source_tone is None else source_tone,
            content_level=base_source.content_level if source_content_level is None else source_content_level,
            meta=base_source.meta if source_meta is None else source_meta,
        )
        if source_profile.meta is None or candidate_profile.meta is None:
            return True

        return DEFAULT_QUALIFICATION_POLICY.is_eligible(
            source_profile,
            candidate_profile,
            dense_cosine_fn=lambda: self._pairwise_dense_cosine(source_anime_id, candidate_id),
        )

    def _post_rank_batch(
        self,
        source_anime_ids: Sequence[int],
    ) -> Mapping[int, tuple[RawRecommendation, ...]]:
        """Return canonical ranked candidates before qualification or display policy."""
        raw_results = self._score_batch(source_anime_ids)
        result: dict[int, tuple[RawRecommendation, ...]] = {}
        for source_id, candidates in raw_results.items():
            similarity_tags_by_id = getattr(self._catalogue_state, 'similarity_tags_by_id', None)
            if similarity_tags_by_id is not None:
                source_tags = similarity_tags_by_id.get(source_id, frozenset())
            else:
                source_tags = frozenset(
                    similarity_tag_ids(self._catalogue_state.tags_by_id.get(source_id, frozenset()))
                )
            ranked_candidates = candidates
            if self._metadata_post_ranking:
                ranked_candidates = self._apply_metadata_post_ranking(source_id, ranked_candidates)
            if isinstance(self._ranking_policy, ScoreDescending):
                shared_tag_counts = {
                    candidate.recommendation_entity_id: len(
                        source_tags
                        & (
                            similarity_tags_by_id.get(
                                candidate.witness_member_id or candidate.recommendation_entity_id, frozenset()
                            )
                            if similarity_tags_by_id is not None
                            else self._catalogue_state.tags_by_id.get(
                                candidate.witness_member_id or candidate.recommendation_entity_id, frozenset()
                            )
                        )
                    )
                    for candidate in ranked_candidates
                }
                ranked_candidates = self._ranking_policy.rank(
                    ranked_candidates,
                    shared_tag_counts=shared_tag_counts,
                )
            elif self._metadata_post_ranking:
                ranked_candidates = self._ranking_policy.rank(ranked_candidates)
            result[source_id] = tuple(
                RawRecommendation(
                    anime_id=candidate.recommendation_entity_id,
                    witness_member_id=candidate.witness_member_id,
                    score=candidate.score,
                    retrieval_paths=candidate.retrieval_paths,
                    semantic_available=any(path in SEMANTIC_EVIDENCE_PATHS for path in candidate.retrieval_paths),
                    categorical_available=any(path in CATEGORICAL_EVIDENCE_PATHS for path in candidate.retrieval_paths),
                )
                for candidate in ranked_candidates
            )
        if hasattr(self, '_pairwise_dense_cosine_cache'):
            self._pairwise_dense_cosine_cache.clear()
        return result

    def _apply_metadata_post_ranking(
        self,
        source_id: int,
        candidates: Sequence[ScoredCandidate],
    ) -> tuple[ScoredCandidate, ...]:
        state = self._catalogue_state
        surfacing_policy = getattr(self, '_surfacing_policy', None)
        canonical_surfacing = surfacing_policy.canonical_entrypoint_surfacing if surfacing_policy is not None else True
        return apply_metadata_post_ranking(
            source_id,
            candidates,
            meta_by_id=state.post_ranking_metadata_by_id,
            tags_by_id=getattr(state, 'tags_by_id', {}),
            index_by_id=getattr(state, 'index_by_id', {}),
            synopsis_ranker=getattr(getattr(self, '_retrieval', None), 'synopsis', None),
            source_cosine_row=getattr(self, '_source_dense_cosine_rows', {}).get(source_id),
            pairwise_cosine_cache=getattr(self, '_pairwise_dense_cosine_cache', None),
            structure_policy=getattr(self, '_structure_policy', None),
            narrative_profiles_by_id=getattr(state, 'narrative_profiles_by_id', None),
            canonical_entrypoint_surfacing=canonical_surfacing,
        )
