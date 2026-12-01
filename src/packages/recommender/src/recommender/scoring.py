"""Weighted evidence scoring and similarity metrics for recommendations."""

from collections.abc import Mapping, Sequence
from typing import cast

import numpy as np
from scipy.sparse import csr_matrix

from anime_catalogue.subsumption import (
    SIBLINGS_BY_TOKEN,
    TaxonomyToken,
    filter_thematic_leaf_tokens,
)
from anime_catalogue.taxonomy import (
    Genre,
    Theme,
    safe_parse_genre,
    safe_parse_theme,
)
from features.tags import (
    Tag,
    similarity_tag_ids,
)
from recommender.clash_rules import (
    ClashFlag,
    compile_anchor_clash_rules,
    evaluate_compiled_clash_rules_batch,
    extract_clash_flags,
    normalize_clash_tokens,
)
from recommender.guards import SPECIFIC_HOOK_AND_TONE_TAGS as SPECIFIC_HOOK_AND_TONE_TAGS
from recommender.language_policy import (
    LanguageCompatibilityPolicy,
)
from recommender.metrics import WeightedCsrIndex
from recommender.ranking import RankingPolicy, ScoredCandidate, ScoreDescending
from recommender.rating_policy import RatingPolicy
from recommender.scoring_contracts import (
    ScoringCatalogView,
    ScoringConfig,
    _BaseSimilarityResult,
    _SourceScoringContext,
)
from recommender.scoring_guards import (
    _apply_clash_and_tone_guards,
    _compute_subsumption_multiplier,
)
from recommender.scoring_properties import (
    DEMOGRAPHIC_WEIGHT as DEMOGRAPHIC_WEIGHT,
)
from recommender.scoring_properties import (
    GENRE_WEIGHT as GENRE_WEIGHT,
)
from recommender.scoring_properties import (
    TAG_WEIGHT as TAG_WEIGHT,
)
from recommender.scoring_properties import (
    THEME_WEIGHT as THEME_WEIGHT,
)
from recommender.scoring_properties import (
    PropertyValues as PropertyValues,
)
from recommender.scoring_properties import (
    ScoringMetric as ScoringMetric,
)
from recommender.scoring_properties import (
    ScoringProperty as ScoringProperty,
)
from recommender.scoring_properties import (
    default_scoring_properties as default_scoring_properties,
)
from recommender.scoring_properties import (
    demographic_piecewise_affinity as demographic_piecewise_affinity,
)
from recommender.scoring_properties import (
    make_salience_tversky as make_salience_tversky,
)
from recommender.scoring_properties import (
    make_salience_weighted_tag_metric as make_salience_weighted_tag_metric,
)
from recommender.scoring_properties import (
    to_recommendation_item as to_recommendation_item,
)
from recommender.structure_policy import (
    NarrativeProfile,
    NarrativeStructurePolicy,
    resolve_narrative_profile,
)
from recommender.synopsis_fusion import (
    ARITHMETIC_FUSION_WEIGHT as ARITHMETIC_FUSION_WEIGHT,
)
from recommender.synopsis_fusion import (
    BM25_SCALE_FACTOR as BM25_SCALE_FACTOR,
)
from recommender.synopsis_fusion import (
    DEFAULT_SYNOPSIS_PATH_WEIGHTS as DEFAULT_SYNOPSIS_PATH_WEIGHTS,
)
from recommender.synopsis_fusion import (
    DEFAULT_SYNOPSIS_SCORING_PATHS as DEFAULT_SYNOPSIS_SCORING_PATHS,
)
from recommender.synopsis_fusion import (
    EMBEDDING_GATE_HIGH as EMBEDDING_GATE_HIGH,
)
from recommender.synopsis_fusion import (
    EMBEDDING_GATE_LOW as EMBEDDING_GATE_LOW,
)
from recommender.synopsis_fusion import (
    GEOMETRIC_FUSION_WEIGHT as GEOMETRIC_FUSION_WEIGHT,
)
from recommender.synopsis_fusion import (
    SIGMOID_GATE_CENTER as SIGMOID_GATE_CENTER,
)
from recommender.synopsis_fusion import (
    SIGMOID_GATE_SLOPE as SIGMOID_GATE_SLOPE,
)
from recommender.synopsis_fusion import (
    SYNOPSIS_FUSION_EPSILON as SYNOPSIS_FUSION_EPSILON,
)
from recommender.synopsis_fusion import (
    fuse_synopsis_scores as fuse_synopsis_scores,
)
from recommender.synopsis_fusion import (
    fuse_synopsis_vectors as fuse_synopsis_vectors,
)
from recommender.synopsis_fusion import (
    resolve_sigmoid_gate_params as resolve_sigmoid_gate_params,
)
from recommender.synopsis_fusion import (
    sigmoid_embedding_gate as sigmoid_embedding_gate,
)
from recommender.synopsis_fusion import (
    sigmoid_embedding_gate_array as sigmoid_embedding_gate_array,
)
from recommender.union import (
    NEIGHBOURHOOD_GROUP_PATHS,
    SEMANTIC_EVIDENCE_PATHS,
    STRUCTURED_GROUP_PATHS,
    RetrievalPath,
    UnionCandidate,
)

SYNOPSIS_WEIGHT = 0.41
CROSS_GROUP_CONFIDENCE_MULTIPLIER = 0.04
NEIGHBOURHOOD_QUALIFICATION_MAX_RANK = 35
EVIDENCE_SYNOPSIS_THRESHOLD = 0.08
EVIDENCE_TAG_THRESHOLD = 0.22
EVIDENCE_THEME_THRESHOLD = 0.15
EVIDENCE_GENRE_THRESHOLD = 0.28
GATED_TRANSFER_THRESHOLD = 0.08
GATED_TRANSFER_FACTOR = 0.50
EMBEDDING_CONFIDENCE_GATE = EMBEDDING_GATE_HIGH

# The evidence API also accepts legacy names that are outside the configurable path registry.
SEMANTIC_GROUP_PATHS = SEMANTIC_EVIDENCE_PATHS | {'char_tfidf', 'char'}


def _prepare_source_scoring_context(
    source_anime_id: int,
    *,
    genres_by_id: Mapping[int, Sequence[str] | frozenset[str]],
    themes_by_id: Mapping[int, Sequence[str] | frozenset[str]],
    tags_by_id: Mapping[int, Sequence[str] | frozenset[str]],
    demographics_by_id: Mapping[int, Sequence[str] | frozenset[str]],
    ratings_by_id: Mapping[int, str] | None,
    properties: Sequence[ScoringProperty] | None,
    property_values: Mapping[str, PropertyValues] | None,
    clash_masks_by_id: Mapping[int, ClashFlag] | None,
    structure_policy: NarrativeStructurePolicy | None,
    narrative_profiles_by_id: Mapping[int, NarrativeProfile] | None,
    languages_by_id: Mapping[int, str] | None,
    synopses_by_id: Mapping[int, str | None] | None,
    taxonomy_tokens_by_id: Mapping[int, frozenset[TaxonomyToken]] | None,
    thematic_leaf_tokens_by_id: Mapping[int, frozenset[TaxonomyToken]] | None,
    similarity_tags_by_id: Mapping[int, frozenset[str]] | None,
    parsed_genres_by_id: Mapping[int, frozenset[Genre]] | None,
    parsed_themes_by_id: Mapping[int, frozenset[Theme]] | None,
    tag_enums_by_id: Mapping[int, frozenset[Tag]] | None,
) -> _SourceScoringContext:
    """Validate scoring properties and resolve precomputed source metadata."""
    default_values: dict[str, PropertyValues] = {
        'tags': tags_by_id,
        'themes': themes_by_id,
        'genres': genres_by_id,
        'demographics': demographics_by_id,
    }
    candidate_values = {**default_values, **(property_values or {})}
    active_properties = tuple(properties) if properties is not None else default_scoring_properties()
    property_names = tuple(property_spec.name for property_spec in active_properties)
    if len(set(property_names)) != len(property_names):
        raise ValueError('scoring property names must be unique')
    unknown_properties = set(property_names) - set(candidate_values)
    if unknown_properties:
        raise ValueError(f'unsupported scoring properties: {", ".join(sorted(unknown_properties))}')

    source_values = {
        name: (
            similarity_tags_by_id[source_anime_id]
            if name == 'tags' and similarity_tags_by_id is not None and source_anime_id in similarity_tags_by_id
            else frozenset(similarity_tag_ids(values.get(source_anime_id, ())))
            if name == 'tags'
            else frozenset(values.get(source_anime_id, ()))
        )
        for name, values in candidate_values.items()
    }
    if parsed_genres_by_id is not None and source_anime_id in parsed_genres_by_id:
        source_genres = parsed_genres_by_id[source_anime_id]
    else:
        source_genres = frozenset(
            genre for label in source_values.get('genres', ()) if (genre := safe_parse_genre(label))
        )

    if parsed_themes_by_id is not None and source_anime_id in parsed_themes_by_id:
        source_themes = parsed_themes_by_id[source_anime_id]
    else:
        source_themes = frozenset(
            theme for label in source_values.get('themes', ()) if (theme := safe_parse_theme(label))
        )

    if tag_enums_by_id is not None and source_anime_id in tag_enums_by_id:
        source_tags = tag_enums_by_id[source_anime_id]
    else:
        source_tags = frozenset(
            Tag(tag)
            for tag in source_values.get('tags', frozenset())
            if isinstance(tag, Tag) or tag in Tag._value2member_map_
        )

    if taxonomy_tokens_by_id is not None and source_anime_id in taxonomy_tokens_by_id:
        source_all_tokens = taxonomy_tokens_by_id[source_anime_id]
    else:
        source_all_tokens = frozenset(source_genres | source_themes | source_tags)

    if thematic_leaf_tokens_by_id is not None and source_anime_id in thematic_leaf_tokens_by_id:
        source_thematic_leaves = thematic_leaf_tokens_by_id[source_anime_id]
    else:
        source_thematic_leaves = filter_thematic_leaf_tokens(source_all_tokens)

    anchor_sibling_hypernyms: dict[TaxonomyToken, list[tuple[TaxonomyToken, str]]] = {}
    for anchor_token in source_all_tokens:
        token_siblings = SIBLINGS_BY_TOKEN.get(anchor_token)
        if token_siblings:
            for candidate_token, hypernym in token_siblings.items():
                anchor_sibling_hypernyms.setdefault(candidate_token, []).append((anchor_token, hypernym))

    source_struct = (
        (narrative_profiles_by_id.get(source_anime_id) if narrative_profiles_by_id is not None else None)
        or resolve_narrative_profile(
            frozenset(tags_by_id.get(source_anime_id, ())),
            synopses_by_id.get(source_anime_id) if synopses_by_id else None,
        )
        if structure_policy is not None
        else None
    )
    source_clash_mask = (
        clash_masks_by_id[source_anime_id]
        if clash_masks_by_id is not None and source_anime_id in clash_masks_by_id
        else extract_clash_flags(
            normalize_clash_tokens(
                (
                    *genres_by_id.get(source_anime_id, ()),
                    *themes_by_id.get(source_anime_id, ()),
                    *tags_by_id.get(source_anime_id, ()),
                )
            )
        )
    )
    anchor_clash_rules = compile_anchor_clash_rules(source_clash_mask)
    if similarity_tags_by_id is not None:
        source_clean_tags = similarity_tags_by_id.get(source_anime_id, frozenset())
    else:
        source_clean_tags = frozenset(similarity_tag_ids(tags_by_id.get(source_anime_id, ())))

    return _SourceScoringContext(
        active_properties=active_properties,
        candidate_values=candidate_values,
        source_values=source_values,
        source_genres=source_genres,
        source_themes=source_themes,
        source_tags=source_tags,
        source_all_tokens=source_all_tokens,
        source_thematic_leaves=source_thematic_leaves,
        anchor_sibling_hypernyms=anchor_sibling_hypernyms,
        source_struct=source_struct,
        source_clash_mask=source_clash_mask,
        anchor_clash_rules=anchor_clash_rules,
        source_language=languages_by_id.get(source_anime_id) if languages_by_id else None,
        source_rating=ratings_by_id.get(source_anime_id) if ratings_by_id is not None else None,
        source_demos=demographics_by_id.get(source_anime_id, ()),
        source_raw_themes=frozenset(themes_by_id.get(source_anime_id, ())),
        source_clean_tags=source_clean_tags,
    )


def _compute_base_similarity(
    source_anime_id: int,
    candidates: Sequence[UnionCandidate],
    source_context: _SourceScoringContext,
    *,
    property_values: Mapping[str, PropertyValues] | None,
    synopsis_pairwise_dense: Mapping[int, float] | None,
    rating_embedding_cosine: Mapping[int, float] | None,
    embedding_gate_low: float,
    embedding_gate_high: float,
    gated_synopsis_transfer: bool,
    pure_tone_contradiction_guard: bool,
    clash_masks_by_id: Mapping[int, ClashFlag] | None,
    synopsis_scoring_paths: Sequence[str],
    similarity_tags_by_id: Mapping[int, frozenset[str]] | None,
    tags_csr: WeightedCsrIndex | None,
    themes_csr: WeightedCsrIndex | None,
    genres_csr: WeightedCsrIndex | None,
    index_by_id: Mapping[int, int] | None,
    precomputed_csr_rows: Mapping[str, csr_matrix] | None = None,
) -> _BaseSimilarityResult:
    """Compute vectorized synopsis, CSR metadata, and gated base content similarity."""
    num_candidates = len(candidates)
    batch_tone_multipliers: np.ndarray | None = None
    if pure_tone_contradiction_guard and clash_masks_by_id is not None and candidates:
        get_clash_mask = clash_masks_by_id.get
        candidate_clash_masks = np.array(
            [int(get_clash_mask(candidate.anime_id, 0)) for candidate in candidates], dtype=np.uint64
        )
        if rating_embedding_cosine is not None:
            candidate_embedding_cosines = np.array(
                [
                    float(
                        rating_embedding_cosine[candidate.anime_id]
                        if candidate.anime_id in rating_embedding_cosine
                        else next(
                            (
                                float(evidence.score)
                                for evidence in candidate.evidence
                                if evidence.path == RetrievalPath.EMBEDDING
                            ),
                            0.50,
                        )
                    )
                    for candidate in candidates
                ],
                dtype=np.float64,
            )
        else:
            candidate_embedding_cosines = np.array(
                [
                    next(
                        (
                            float(evidence.score)
                            for evidence in candidate.evidence
                            if evidence.path == RetrievalPath.EMBEDDING
                        ),
                        0.50,
                    )
                    for candidate in candidates
                ],
                dtype=np.float64,
            )
        batch_tone_multipliers = evaluate_compiled_clash_rules_batch(
            source_context.anchor_clash_rules,
            candidate_clash_masks,
            candidate_embedding_cosines,
            anchor_mask=int(source_context.source_clash_mask),
        )

    if synopsis_pairwise_dense is not None:
        synopsis_scores = np.array(
            [synopsis_pairwise_dense.get(candidate.anime_id, 0.0) for candidate in candidates],
            dtype=np.float64,
        )
    elif candidates:
        bm25_scores = np.zeros(num_candidates, dtype=np.float64)
        lsa_scores = np.zeros(num_candidates, dtype=np.float64)
        gate_center, gate_slope = resolve_sigmoid_gate_params(embedding_gate_low, embedding_gate_high)
        embedding_scores = np.zeros(num_candidates, dtype=np.float64)
        for index, candidate in enumerate(candidates):
            for item in candidate.evidence:
                if item.path == RetrievalPath.BM25:
                    bm25_scores[index] = item.score
                elif item.path == RetrievalPath.LSA:
                    lsa_scores[index] = item.score
                elif item.path == RetrievalPath.EMBEDDING:
                    embedding_scores[index] = sigmoid_embedding_gate(item.score, slope=gate_slope, center=gate_center)
        synopsis_scores = fuse_synopsis_vectors(
            bm25_scores,
            lsa_scores,
            embedding_scores,
            active_paths=synopsis_scoring_paths,
        )
    else:
        synopsis_scores = np.zeros(num_candidates, dtype=np.float64)

    batch_prop_sims: dict[str, np.ndarray] = {}
    candidate_row_indices: list[int] = []
    if index_by_id is not None and candidates:
        candidate_row_indices = [index_by_id.get(candidate.anime_id, -1) for candidate in candidates]
        source_row_index = index_by_id.get(source_anime_id)
        if source_row_index is not None and all(row_index >= 0 for row_index in candidate_row_indices):
            active_props_by_name = {prop.name: prop for prop in source_context.active_properties}
            overridden_properties = frozenset(property_values) if property_values is not None else frozenset()
            csr_bundles = (
                ('tags', tags_csr),
                ('themes', themes_csr),
                ('genres', genres_csr),
            )
            for prop_name, csr_bundle in csr_bundles:
                prop_spec = active_props_by_name.get(prop_name)
                if (
                    csr_bundle is None
                    or prop_spec is None
                    or prop_spec.csr_tversky_params is None
                    or prop_name in overridden_properties
                ):
                    continue
                alpha, beta = prop_spec.csr_tversky_params
                weighted_matrix = csr_bundle.matrix
                row_totals = csr_bundle.row_totals
                precomputed_row = precomputed_csr_rows.get(prop_name) if precomputed_csr_rows is not None else None
                if precomputed_row is not None:
                    # CSR indexing with an array of column indices returns a CSR matrix at runtime.
                    candidate_intersections = cast('csr_matrix', precomputed_row[0, candidate_row_indices])
                    intersection_weights = np.asarray(candidate_intersections.toarray()).ravel()
                else:
                    candidate_rows = cast('csr_matrix', weighted_matrix[candidate_row_indices])
                    source_row = weighted_matrix.getrow(source_row_index)
                    intersection_weights = np.asarray((candidate_rows @ source_row.T).toarray()).ravel()
                source_total_weight = float(row_totals[source_row_index])
                candidate_total_weights = row_totals[candidate_row_indices]
                source_only = np.maximum(0.0, source_total_weight - intersection_weights)
                candidate_only = np.maximum(0.0, candidate_total_weights - intersection_weights)
                denominator = intersection_weights + alpha * source_only + beta * candidate_only
                batch_prop_sims[prop_name] = np.divide(
                    intersection_weights,
                    denominator,
                    out=np.zeros_like(intersection_weights),
                    where=denominator > 0.0,
                )

    raw_metadata_scores = np.zeros(num_candidates, dtype=np.float64)
    unavailable_weights = np.zeros(num_candidates, dtype=np.float64)
    prop_sim_arrays: dict[str, np.ndarray] = {}
    for property_spec in source_context.active_properties:
        name = property_spec.name
        source_property_values = source_context.source_values[name]
        if not source_property_values:
            unavailable_weights += property_spec.weight
            continue
        candidate_values_by_id = source_context.candidate_values[name]
        if name == 'tags':
            candidate_values = [
                (
                    similarity_tags_by_id[candidate.anime_id]
                    if similarity_tags_by_id is not None and candidate.anime_id in similarity_tags_by_id
                    else similarity_tag_ids(candidate_values_by_id.get(candidate.anime_id, ()))
                )
                if candidate_values_by_id.get(candidate.anime_id, ())
                else ()
                for candidate in candidates
            ]
        else:
            candidate_values = [candidate_values_by_id.get(candidate.anime_id, ()) for candidate in candidates]
        candidate_has_values = (
            np.ones(num_candidates, dtype=bool)
            if name == 'demographics'
            else np.fromiter((bool(values) for values in candidate_values), dtype=bool, count=num_candidates)
        )
        batch_similarities = batch_prop_sims.get(name)
        if batch_similarities is not None:
            similarity_array = np.where(candidate_has_values, batch_similarities, 0.0)
        else:
            similarity_array = np.array(
                [
                    property_spec.metric(source_property_values, candidate_values[candidate_index])
                    if candidate_has_values[candidate_index]
                    else 0.0
                    for candidate_index in range(num_candidates)
                ],
                dtype=np.float64,
            )
        prop_sim_arrays[name] = similarity_array
        raw_metadata_scores += property_spec.weight * similarity_array
        unavailable_weights += np.where(candidate_has_values, 0.0, property_spec.weight)

    if gated_synopsis_transfer:
        transfer_gates = np.clip(synopsis_scores / GATED_TRANSFER_THRESHOLD, 0.0, 1.0)
        effective_synopsis_weights = np.where(
            unavailable_weights > 0.0,
            SYNOPSIS_WEIGHT + GATED_TRANSFER_FACTOR * unavailable_weights * transfer_gates,
            SYNOPSIS_WEIGHT,
        )
    else:
        effective_synopsis_weights = np.full(num_candidates, SYNOPSIS_WEIGHT, dtype=np.float64)

    content_scores = effective_synopsis_weights * synopsis_scores + raw_metadata_scores
    return _BaseSimilarityResult(
        synopsis_scores=synopsis_scores,
        content_scores=content_scores,
        prop_sim_arrays=prop_sim_arrays,
        candidate_row_indices=candidate_row_indices,
        batch_tone_multipliers=batch_tone_multipliers,
    )


def _compute_cross_group_score(
    candidate: UnionCandidate,
    candidate_index: int,
    synopsis_score: float,
    content_score: float,
    *,
    evidence_qualified_multiplier: bool,
    tag_similarities: np.ndarray | None,
    theme_similarities: np.ndarray | None,
    genre_similarities: np.ndarray | None,
) -> tuple[float, set[str]]:
    """Apply cross-group corroboration multiplier and collect candidate evidence paths."""
    candidate_paths: set[str] = set()
    has_neighbourhood = False
    for item in candidate.evidence:
        candidate_paths.add(item.path)
        if item.path in NEIGHBOURHOOD_GROUP_PATHS and item.rank <= NEIGHBOURHOOD_QUALIFICATION_MAX_RANK:
            has_neighbourhood = True
    has_semantic = bool(candidate_paths & SEMANTIC_GROUP_PATHS)
    has_structured = bool(candidate_paths & STRUCTURED_GROUP_PATHS)

    if evidence_qualified_multiplier:
        semantic_qualified = synopsis_score >= EVIDENCE_SYNOPSIS_THRESHOLD
        structured_qualified = (
            (tag_similarities is not None and float(tag_similarities[candidate_index]) >= EVIDENCE_TAG_THRESHOLD)
            or (
                theme_similarities is not None
                and float(theme_similarities[candidate_index]) >= EVIDENCE_THEME_THRESHOLD
            )
            or (
                genre_similarities is not None
                and float(genre_similarities[candidate_index]) >= EVIDENCE_GENRE_THRESHOLD
            )
        )
        present_groups = (
            (1 if semantic_qualified else 0) + (1 if structured_qualified else 0) + (1 if has_neighbourhood else 0)
        )
    else:
        present_groups = (1 if has_semantic else 0) + (1 if has_structured else 0) + (1 if has_neighbourhood else 0)

    r_cross = max(0, present_groups - 1)
    return content_score * (1.0 + CROSS_GROUP_CONFIDENCE_MULTIPLIER * r_cross), candidate_paths


def _resolve_candidate_taxonomy(
    candidate_id: int,
    candidate_row: int,
    *,
    genres_by_id: Mapping[int, Sequence[str] | frozenset[str]],
    themes_by_id: Mapping[int, Sequence[str] | frozenset[str]],
    tags_by_id: Mapping[int, Sequence[str] | frozenset[str]],
    parsed_genres_by_id: Mapping[int, frozenset[Genre]] | None,
    parsed_themes_by_id: Mapping[int, frozenset[Theme]] | None,
    tag_enums_by_id: Mapping[int, frozenset[Tag]] | None,
    taxonomy_tokens_by_id: Mapping[int, frozenset[TaxonomyToken]] | None,
    parsed_genres_by_row: Sequence[frozenset[Genre]] | None,
    parsed_themes_by_row: Sequence[frozenset[Theme]] | None,
    tag_enums_by_row: Sequence[frozenset[Tag]] | None,
    taxonomy_tokens_by_row: Sequence[frozenset[TaxonomyToken]] | None,
) -> tuple[frozenset[Genre], frozenset[Theme], frozenset[Tag], frozenset[TaxonomyToken]]:
    """Resolve candidate genres, themes, tags, and combined taxonomy tokens."""
    if parsed_genres_by_row is not None and candidate_row >= 0:
        candidate_genres = parsed_genres_by_row[candidate_row]
    elif parsed_genres_by_id is not None and candidate_id in parsed_genres_by_id:
        candidate_genres = parsed_genres_by_id[candidate_id]
    else:
        candidate_genres = frozenset(
            genre for label in genres_by_id.get(candidate_id, ()) if (genre := safe_parse_genre(label))
        )

    if parsed_themes_by_row is not None and candidate_row >= 0:
        candidate_themes = parsed_themes_by_row[candidate_row]
    elif parsed_themes_by_id is not None and candidate_id in parsed_themes_by_id:
        candidate_themes = parsed_themes_by_id[candidate_id]
    else:
        candidate_themes = frozenset(
            theme for label in themes_by_id.get(candidate_id, ()) if (theme := safe_parse_theme(label))
        )

    if tag_enums_by_row is not None and candidate_row >= 0:
        candidate_tags = tag_enums_by_row[candidate_row]
    elif tag_enums_by_id is not None and candidate_id in tag_enums_by_id:
        candidate_tags = tag_enums_by_id[candidate_id]
    else:
        candidate_tags = frozenset(
            Tag(tag)
            for tag in tags_by_id.get(candidate_id, ())
            if isinstance(tag, Tag) or tag in Tag._value2member_map_
        )

    if taxonomy_tokens_by_row is not None and candidate_row >= 0:
        candidate_all_tokens = taxonomy_tokens_by_row[candidate_row]
    elif taxonomy_tokens_by_id is not None and candidate_id in taxonomy_tokens_by_id:
        candidate_all_tokens = taxonomy_tokens_by_id[candidate_id]
    else:
        candidate_all_tokens = frozenset(candidate_genres | candidate_themes | candidate_tags)

    return candidate_genres, candidate_themes, candidate_tags, candidate_all_tokens


def _apply_post_ranking(
    score: float,
    candidate: UnionCandidate,
    candidate_row: int,
    dense_cosine: float | None,
    source_context: _SourceScoringContext,
    *,
    language_policy: LanguageCompatibilityPolicy | None,
    languages_by_id: Mapping[int, str] | None,
    languages_by_row: Sequence[str | None] | None,
) -> float:
    """Apply hard origin-language and candidate rating/policy multipliers (never floored)."""
    candidate_id = candidate.anime_id
    if language_policy is not None and (languages_by_id or languages_by_row):
        candidate_language = (
            languages_by_row[candidate_row]
            if languages_by_row is not None and candidate_row >= 0
            else languages_by_id.get(candidate_id)
            if languages_by_id is not None
            else None
        )
        score *= language_policy.multiplier(
            source_context.source_language,
            candidate_language,
            dense_similarity=dense_cosine if dense_cosine is not None else 0.0,
        )

    score *= candidate.score_multiplier
    return score


def score_candidates(
    source_anime_id: int,
    candidates: Sequence[UnionCandidate],
    *,
    catalog: ScoringCatalogView | None = None,
    config: ScoringConfig | None = None,
    genres_by_id: Mapping[int, Sequence[str] | frozenset[str]] | None = None,
    themes_by_id: Mapping[int, Sequence[str] | frozenset[str]] | None = None,
    tags_by_id: Mapping[int, Sequence[str] | frozenset[str]] | None = None,
    demographics_by_id: Mapping[int, Sequence[str] | frozenset[str]] | None = None,
    ratings_by_id: Mapping[int, str] | None = None,
    rating_policy: RatingPolicy | None = None,
    recommendation_entity_ids: Mapping[int, int] | None = None,
    ranking_policy: RankingPolicy | None = None,
    properties: Sequence[ScoringProperty] | None = None,
    property_values: Mapping[str, PropertyValues] | None = None,
    synopsis_pairwise_dense: Mapping[int, float] | None = None,
    rating_embedding_cosine: Mapping[int, float] | None = None,
    embedding_gate_low: float = EMBEDDING_GATE_LOW,
    embedding_gate_high: float = EMBEDDING_GATE_HIGH,
    gated_synopsis_transfer: bool = False,
    evidence_qualified_multiplier: bool = False,
    pure_tone_contradiction_guard: bool = False,
    clash_masks_by_id: Mapping[int, ClashFlag] | None = None,
    generic_genre_suppression: bool = False,
    hook_tag_promotion: bool = False,
    structure_policy: NarrativeStructurePolicy | None = None,
    narrative_profiles_by_id: Mapping[int, NarrativeProfile] | None = None,
    language_policy: LanguageCompatibilityPolicy | None = None,
    languages_by_id: Mapping[int, str] | None = None,
    synopses_by_id: Mapping[int, str | None] | None = None,
    synopsis_scoring_paths: Sequence[str] = DEFAULT_SYNOPSIS_SCORING_PATHS,
    taxonomy_tokens_by_id: Mapping[int, frozenset[TaxonomyToken]] | None = None,
    thematic_leaf_tokens_by_id: Mapping[int, frozenset[TaxonomyToken]] | None = None,
    similarity_tags_by_id: Mapping[int, frozenset[str]] | None = None,
    parsed_genres_by_id: Mapping[int, frozenset[Genre]] | None = None,
    parsed_themes_by_id: Mapping[int, frozenset[Theme]] | None = None,
    tag_enums_by_id: Mapping[int, frozenset[Tag]] | None = None,
    tags_csr: WeightedCsrIndex | None = None,
    themes_csr: WeightedCsrIndex | None = None,
    genres_csr: WeightedCsrIndex | None = None,
    index_by_id: Mapping[int, int] | None = None,
    ratings_by_row: Sequence[str | None] | None = None,
    demographics_by_row: Sequence[frozenset[str]] | None = None,
    parsed_genres_by_row: Sequence[frozenset[Genre]] | None = None,
    parsed_themes_by_row: Sequence[frozenset[Theme]] | None = None,
    tag_enums_by_row: Sequence[frozenset[Tag]] | None = None,
    taxonomy_tokens_by_row: Sequence[frozenset[TaxonomyToken]] | None = None,
    thematic_leaf_tokens_by_row: Sequence[frozenset[TaxonomyToken]] | None = None,
    narrative_profiles_by_row: Sequence[NarrativeProfile | None] | None = None,
    synopses_by_row: Sequence[str | None] | None = None,
    languages_by_row: Sequence[str | None] | None = None,
    precomputed_csr_rows: Mapping[str, csr_matrix] | None = None,
) -> tuple[ScoredCandidate, ...]:
    """Score qualified candidates using the active synopsis channels and metadata."""
    del demographics_by_row
    if config is not None:
        properties = config.properties if properties is None else properties
        rating_policy = config.rating_policy if rating_policy is None else rating_policy
        ranking_policy = config.ranking_policy if ranking_policy is None else ranking_policy
        structure_policy = config.structure_policy if structure_policy is None else structure_policy
        language_policy = config.language_policy if language_policy is None else language_policy
        synopsis_scoring_paths = config.synopsis_scoring_paths
        embedding_gate_low = config.embedding_gate_low
        embedding_gate_high = config.embedding_gate_high
        gated_synopsis_transfer = config.gated_synopsis_transfer
        evidence_qualified_multiplier = config.evidence_qualified_multiplier
        pure_tone_contradiction_guard = config.pure_tone_contradiction_guard
        generic_genre_suppression = config.generic_genre_suppression
        hook_tag_promotion = config.hook_tag_promotion
    if catalog is not None:
        genres_by_id = catalog.genres_by_id if genres_by_id is None else genres_by_id
        themes_by_id = catalog.themes_by_id if themes_by_id is None else themes_by_id
        tags_by_id = catalog.tags_by_id if tags_by_id is None else tags_by_id
        demographics_by_id = catalog.demographics_by_id if demographics_by_id is None else demographics_by_id
        ratings_by_id = catalog.ratings_by_id if ratings_by_id is None else ratings_by_id
        clash_masks_by_id = catalog.clash_masks_by_id if clash_masks_by_id is None else clash_masks_by_id
        narrative_profiles_by_id = (
            catalog.narrative_profiles_by_id if narrative_profiles_by_id is None else narrative_profiles_by_id
        )
        languages_by_id = catalog.languages_by_id if languages_by_id is None else languages_by_id
        synopses_by_id = catalog.synopses_by_id if synopses_by_id is None else synopses_by_id
        taxonomy_tokens_by_id = (
            catalog.taxonomy_tokens_by_id if taxonomy_tokens_by_id is None else taxonomy_tokens_by_id
        )
        thematic_leaf_tokens_by_id = (
            catalog.thematic_leaf_tokens_by_id if thematic_leaf_tokens_by_id is None else thematic_leaf_tokens_by_id
        )
        similarity_tags_by_id = (
            catalog.similarity_tags_by_id if similarity_tags_by_id is None else similarity_tags_by_id
        )
        parsed_genres_by_id = catalog.parsed_genres_by_id if parsed_genres_by_id is None else parsed_genres_by_id
        parsed_themes_by_id = catalog.parsed_themes_by_id if parsed_themes_by_id is None else parsed_themes_by_id
        tag_enums_by_id = catalog.tag_enums_by_id if tag_enums_by_id is None else tag_enums_by_id
        tags_csr = catalog.tags_csr if tags_csr is None else tags_csr
        themes_csr = catalog.themes_csr if themes_csr is None else themes_csr
        genres_csr = catalog.genres_csr if genres_csr is None else genres_csr
        index_by_id = catalog.index_by_id if index_by_id is None else index_by_id
        ratings_by_row = catalog.ratings_by_row if ratings_by_row is None else ratings_by_row
        parsed_genres_by_row = catalog.parsed_genres_by_row if parsed_genres_by_row is None else parsed_genres_by_row
        parsed_themes_by_row = catalog.parsed_themes_by_row if parsed_themes_by_row is None else parsed_themes_by_row
        tag_enums_by_row = catalog.tag_enums_by_row if tag_enums_by_row is None else tag_enums_by_row
        taxonomy_tokens_by_row = (
            catalog.taxonomy_tokens_by_row if taxonomy_tokens_by_row is None else taxonomy_tokens_by_row
        )
        thematic_leaf_tokens_by_row = (
            catalog.thematic_leaf_tokens_by_row if thematic_leaf_tokens_by_row is None else thematic_leaf_tokens_by_row
        )
        narrative_profiles_by_row = (
            catalog.narrative_profiles_by_row if narrative_profiles_by_row is None else narrative_profiles_by_row
        )
        synopses_by_row = catalog.synopses_by_row if synopses_by_row is None else synopses_by_row
        languages_by_row = catalog.languages_by_row if languages_by_row is None else languages_by_row

    if genres_by_id is None or themes_by_id is None or tags_by_id is None or demographics_by_id is None:
        raise ValueError('score_candidates requires either catalog or genres/themes/tags/demographics maps')
    source_context = _prepare_source_scoring_context(
        source_anime_id,
        genres_by_id=genres_by_id,
        themes_by_id=themes_by_id,
        tags_by_id=tags_by_id,
        demographics_by_id=demographics_by_id,
        ratings_by_id=ratings_by_id,
        properties=properties,
        property_values=property_values,
        clash_masks_by_id=clash_masks_by_id,
        structure_policy=structure_policy,
        narrative_profiles_by_id=narrative_profiles_by_id,
        languages_by_id=languages_by_id,
        synopses_by_id=synopses_by_id,
        taxonomy_tokens_by_id=taxonomy_tokens_by_id,
        thematic_leaf_tokens_by_id=thematic_leaf_tokens_by_id,
        similarity_tags_by_id=similarity_tags_by_id,
        parsed_genres_by_id=parsed_genres_by_id,
        parsed_themes_by_id=parsed_themes_by_id,
        tag_enums_by_id=tag_enums_by_id,
    )
    base_similarity = _compute_base_similarity(
        source_anime_id,
        candidates,
        source_context,
        property_values=property_values,
        synopsis_pairwise_dense=synopsis_pairwise_dense,
        rating_embedding_cosine=rating_embedding_cosine,
        embedding_gate_low=embedding_gate_low,
        embedding_gate_high=embedding_gate_high,
        gated_synopsis_transfer=gated_synopsis_transfer,
        pure_tone_contradiction_guard=pure_tone_contradiction_guard,
        clash_masks_by_id=clash_masks_by_id,
        synopsis_scoring_paths=synopsis_scoring_paths,
        similarity_tags_by_id=similarity_tags_by_id,
        tags_csr=tags_csr,
        themes_csr=themes_csr,
        genres_csr=genres_csr,
        index_by_id=index_by_id,
        precomputed_csr_rows=precomputed_csr_rows,
    )

    identity_map = recommendation_entity_ids or {}
    num_candidates = len(candidates)
    tag_similarities = base_similarity.prop_sim_arrays.get('tags')
    theme_similarities = base_similarity.prop_sim_arrays.get('themes')
    genre_similarities = base_similarity.prop_sim_arrays.get('genres')
    best_by_entity: dict[int, tuple[float, int, set[str]]] = {}

    for candidate_index, candidate in enumerate(candidates):
        candidate_id = candidate.anime_id
        entity_id = identity_map.get(candidate_id, candidate_id)
        synopsis_score = float(base_similarity.synopsis_scores[candidate_index])
        content_score = float(base_similarity.content_scores[candidate_index])

        final_score, candidate_paths = _compute_cross_group_score(
            candidate,
            candidate_index,
            synopsis_score,
            content_score,
            evidence_qualified_multiplier=evidence_qualified_multiplier,
            tag_similarities=tag_similarities,
            theme_similarities=theme_similarities,
            genre_similarities=genre_similarities,
        )

        dense_cosine: float | None = (
            float(rating_embedding_cosine[candidate_id])
            if rating_embedding_cosine is not None and candidate_id in rating_embedding_cosine
            else next(
                (float(item.score) for item in candidate.evidence if item.path == RetrievalPath.EMBEDDING),
                None,
            )
        )
        candidate_row = (
            base_similarity.candidate_row_indices[candidate_index]
            if index_by_id is not None and len(base_similarity.candidate_row_indices) == num_candidates
            else -1
        )

        if rating_policy is not None and (ratings_by_id is not None or ratings_by_row is not None):
            candidate_rating = (
                ratings_by_row[candidate_row]
                if ratings_by_row is not None and candidate_row >= 0
                else ratings_by_id.get(candidate_id)
                if ratings_by_id is not None
                else None
            )
            final_score *= rating_policy.multiplier(
                source_context.source_rating,
                candidate_rating,
            )

        candidate_genres, candidate_themes, candidate_tags, candidate_all_tokens = _resolve_candidate_taxonomy(
            candidate_id,
            candidate_row,
            genres_by_id=genres_by_id,
            themes_by_id=themes_by_id,
            tags_by_id=tags_by_id,
            parsed_genres_by_id=parsed_genres_by_id,
            parsed_themes_by_id=parsed_themes_by_id,
            tag_enums_by_id=tag_enums_by_id,
            taxonomy_tokens_by_id=taxonomy_tokens_by_id,
            parsed_genres_by_row=parsed_genres_by_row,
            parsed_themes_by_row=parsed_themes_by_row,
            tag_enums_by_row=tag_enums_by_row,
            taxonomy_tokens_by_row=taxonomy_tokens_by_row,
        )

        final_score *= _compute_subsumption_multiplier(
            candidate_id,
            candidate_row,
            source_context,
            candidate_all_tokens,
            thematic_leaf_tokens_by_id=thematic_leaf_tokens_by_id,
            thematic_leaf_tokens_by_row=thematic_leaf_tokens_by_row,
        )

        final_score = _apply_clash_and_tone_guards(
            final_score,
            candidate,
            candidate_index,
            entity_id,
            dense_cosine,
            source_context,
            candidate_genres,
            candidate_themes,
            candidate_tags,
            pure_tone_contradiction_guard=pure_tone_contradiction_guard,
            generic_genre_suppression=generic_genre_suppression,
            hook_tag_promotion=hook_tag_promotion,
            batch_tone_multipliers=base_similarity.batch_tone_multipliers,
            clash_masks_by_id=clash_masks_by_id,
            rating_embedding_cosine=rating_embedding_cosine,
            themes_by_id=themes_by_id,
            tags_by_id=tags_by_id,
            parsed_themes_by_id=parsed_themes_by_id,
            tag_enums_by_id=tag_enums_by_id,
        )

        final_score = _apply_post_ranking(
            final_score,
            candidate,
            candidate_row,
            dense_cosine,
            source_context,
            language_policy=language_policy,
            languages_by_id=languages_by_id,
            languages_by_row=languages_by_row,
        )

        witness_id = candidate.witness_member_id or candidate_id
        _record_entity_candidate(best_by_entity, entity_id, witness_id, final_score, candidate_paths)

    deduplicated = tuple(
        ScoredCandidate(entity_id, witness_id, score, tuple(sorted(paths)))
        for entity_id, (score, witness_id, paths) in best_by_entity.items()
    )
    return (ranking_policy or ScoreDescending()).rank(deduplicated)


def _record_entity_candidate(
    best_by_entity: dict[int, tuple[float, int, set[str]]],
    entity_id: int,
    witness_id: int,
    final_score: float,
    candidate_paths: set[str],
) -> None:
    """Keep the highest-scoring witness per entity while unioning all retrieved paths."""
    candidate_key = (final_score, witness_id == entity_id, len(candidate_paths), -witness_id)
    existing = best_by_entity.get(entity_id)
    if existing is None:
        best_by_entity[entity_id] = (final_score, witness_id, set(candidate_paths))
        return
    existing_key = (existing[0], existing[1] == entity_id, len(existing[2]), -existing[1])
    merged_paths = existing[2] | candidate_paths
    if candidate_key > existing_key:
        best_by_entity[entity_id] = (final_score, witness_id, merged_paths)
    else:
        best_by_entity[entity_id] = (existing[0], existing[1], merged_paths)
