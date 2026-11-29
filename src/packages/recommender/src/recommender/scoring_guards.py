"""Subsumption, clash-rule, and tonal guard adjustments for candidate scoring."""

from __future__ import annotations

from typing import TYPE_CHECKING, Final

from anime_catalogue.subsumption import (
    NON_THEMATIC_ORTHOGONAL_TAGS,
    filter_thematic_leaf_tokens,
    get_sibling_transfer,
)
from anime_catalogue.tags import Tag
from anime_catalogue.taxonomy import SETTING_BACKDROP_THEMES, Genre, Theme, safe_parse_theme
from recommender.clash_rules import (
    ClashFlag,
    evaluate_compiled_clash_rules,
    extract_clash_flags,
    normalize_clash_tokens,
)
from recommender.guards import (
    GENERIC_BROAD_GENRE_DAMPING_FACTOR,
    GENERIC_BROAD_GENRE_NARRATIVE_THRESHOLD,
    GENERIC_BROAD_GENRES,
    GENERIC_BROAD_THEME_DAMPING_FACTOR,
    GENERIC_BROAD_THEME_NARRATIVE_THRESHOLD,
    NON_NARRATIVE_TAGS,
    PERSONA_ONLY_DAMPING_COSINE_THRESHOLD,
    PERSONA_ONLY_DAMPING_FACTOR,
    SPARSE_ANCHOR_GENRE_DAMPING_FACTOR,
    SPARSE_ANCHOR_NARRATIVE_THRESHOLD,
    SPECIFIC_HOOK_AND_TONE_TAGS,
    STORYLINE_ENTRYPOINT_COHERENCE_COSINE_THRESHOLD,
    STORYLINE_ENTRYPOINT_COHERENCE_DAMPING_FACTOR,
)
from recommender.union import RetrievalPath

LOW_SEMANTIC_SOFT_FLOOR_COSINE_THRESHOLD: Final[float] = 0.38
LOW_SEMANTIC_SOFT_FLOOR_FACTOR: Final[float] = 0.60
TIER1_CORROBORATION_SYNERGY_COSINE_THRESHOLD: Final[float] = 0.40
TIER1_CORROBORATION_SYNERGY_FACTOR: Final[float] = 1.15

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    import numpy as np

    from anime_catalogue.subsumption import TaxonomyToken
    from recommender.scoring import _SourceScoringContext
    from recommender.union import UnionCandidate


LEAF_SPORT_TAGS: Final[frozenset[Tag]] = frozenset(
    {Tag.BASEBALL, Tag.BASKETBALL, Tag.VOLLEYBALL, Tag.SOCCER, Tag.TENNIS}
)


_SPORT_SIBLING_CLUSTERS: Final[frozenset[str]] = frozenset(
    {
        'team_ball_sports',
        'combat_sports',
        'blade_sports',
        'racket_sports',
        'board_extreme_sports',
        'endurance_track_conditioning',
        'water_sports',
        'ice_artistic_sports',
        'precision_aimed_sports',
        'precision_ball_sports',
    }
)


def _compute_subsumption_multiplier(
    candidate_id: int,
    candidate_row: int,
    source_context: _SourceScoringContext,
    candidate_all_tokens: frozenset[TaxonomyToken],
    *,
    thematic_leaf_tokens_by_id: Mapping[int, frozenset[TaxonomyToken]] | None,
    thematic_leaf_tokens_by_row: Sequence[frozenset[TaxonomyToken]] | None,
) -> float:
    """Compute taxonomy sibling transfer and leaf-specificity adjustment."""
    exact_matches = source_context.source_all_tokens & candidate_all_tokens
    has_exact_leaf_sport = not exact_matches.isdisjoint(LEAF_SPORT_TAGS)

    best_transfer_by_cluster: dict[str, float] = {}
    candidate_leaves = candidate_all_tokens - exact_matches
    for candidate_token in candidate_leaves:
        candidate_sibling_pairs = source_context.anchor_sibling_hypernyms.get(candidate_token)
        if not candidate_sibling_pairs:
            continue
        for anchor_token, cluster_name in candidate_sibling_pairs:
            if anchor_token in exact_matches:
                continue
            if has_exact_leaf_sport and cluster_name in _SPORT_SIBLING_CLUSTERS:
                continue
            transfer = get_sibling_transfer(anchor_token, candidate_token) * 0.04
            if transfer > best_transfer_by_cluster.get(cluster_name, 0.0):
                best_transfer_by_cluster[cluster_name] = transfer

    sibling_bonus = sum(best_transfer_by_cluster.values())
    subsumption_multiplier = 1.0 + min(0.06, sibling_bonus)

    thematic_exact = exact_matches - NON_THEMATIC_ORTHOGONAL_TAGS
    if source_context.source_thematic_leaves and thematic_exact:
        if thematic_leaf_tokens_by_row is not None and candidate_row >= 0:
            matched_thematic_leaves = thematic_exact & thematic_leaf_tokens_by_row[candidate_row]
        elif thematic_leaf_tokens_by_id is not None and candidate_id in thematic_leaf_tokens_by_id:
            matched_thematic_leaves = thematic_exact & thematic_leaf_tokens_by_id[candidate_id]
        else:
            matched_thematic_leaves = filter_thematic_leaf_tokens(thematic_exact)

        if matched_thematic_leaves:
            subsumption_multiplier *= 1.10

    return subsumption_multiplier


def _resolve_tone_multiplier(
    candidate: UnionCandidate,
    candidate_index: int,
    source_context: _SourceScoringContext,
    candidate_genres: frozenset[Genre],
    candidate_themes: frozenset[Theme],
    candidate_tags: frozenset[Tag],
    *,
    batch_tone_multipliers: np.ndarray | None,
    clash_masks_by_id: Mapping[int, ClashFlag] | None,
    rating_embedding_cosine: Mapping[int, float] | None,
) -> float:
    if batch_tone_multipliers is not None:
        return float(batch_tone_multipliers[candidate_index])

    candidate_evidence_scores = {item.path: item.score for item in candidate.evidence}
    dense_cos = (
        rating_embedding_cosine.get(candidate.anime_id)
        if rating_embedding_cosine is not None and candidate.anime_id in rating_embedding_cosine
        else candidate_evidence_scores.get(RetrievalPath.EMBEDDING, 0.50)
    )
    dense_cosine_val = float(dense_cos) if dense_cos is not None else 0.50
    candidate_clash_mask = (
        clash_masks_by_id[candidate.anime_id]
        if clash_masks_by_id is not None and candidate.anime_id in clash_masks_by_id
        else extract_clash_flags(normalize_clash_tokens((*candidate_genres, *candidate_themes, *candidate_tags)))
    )
    return evaluate_compiled_clash_rules(
        source_context.anchor_clash_rules,
        candidate_clash_mask,
        dense_cosine_val,
        anchor_mask=source_context.source_clash_mask,
    )


def _apply_generic_backdrop_damping(
    score: float,
    dense_cosine: float | None,
    source_context: _SourceScoringContext,
    candidate_genres: frozenset[Genre],
    candidate_themes: frozenset[Theme],
    shared_genres: frozenset[Genre],
    shared_themes: frozenset[Theme],
    all_shared_tags: frozenset[Tag],
    shared_narrative_tags: frozenset[Tag],
) -> float:
    if dense_cosine is None:
        return score
    is_sparse_anchor = (len(source_context.source_genres) <= 1 and not source_context.source_themes) or len(
        source_context.source_tags
    ) <= 1
    effective_narrative_threshold = (
        SPARSE_ANCHOR_NARRATIVE_THRESHOLD if is_sparse_anchor else GENERIC_BROAD_GENRE_NARRATIVE_THRESHOLD
    )
    effective_damping_factor = (
        SPARSE_ANCHOR_GENRE_DAMPING_FACTOR if is_sparse_anchor else GENERIC_BROAD_GENRE_DAMPING_FACTOR
    )

    is_lone_broad_candidate = len(candidate_genres) <= 1 and not candidate_themes
    damping_factors: list[float] = []
    if shared_genres:
        is_broad_only = shared_genres.issubset(GENERIC_BROAD_GENRES)
        if (
            is_broad_only
            and not shared_themes
            and not shared_narrative_tags
            and dense_cosine < effective_narrative_threshold
        ):
            lone_factor = 0.70 if is_lone_broad_candidate else 1.00
            damping_factors.append(effective_damping_factor * lone_factor)
    elif not shared_themes and not shared_narrative_tags and dense_cosine < effective_narrative_threshold:
        lone_factor = 0.70 if is_lone_broad_candidate else 1.00
        damping_factors.append(effective_damping_factor * lone_factor)

    if (
        shared_themes
        and shared_themes.issubset(SETTING_BACKDROP_THEMES)
        and not shared_narrative_tags
        and dense_cosine < GENERIC_BROAD_THEME_NARRATIVE_THRESHOLD
    ):
        damping_factors.append(GENERIC_BROAD_THEME_DAMPING_FACTOR)

    if (
        all_shared_tags
        and not shared_narrative_tags
        and not shared_themes
        and dense_cosine < PERSONA_ONLY_DAMPING_COSINE_THRESHOLD
    ):
        damping_factors.append(PERSONA_ONLY_DAMPING_FACTOR)

    if damping_factors:
        score *= min(damping_factors)
    return score


def _apply_entrypoint_coherence_damping(
    score: float,
    entity_id: int,
    source_context: _SourceScoringContext,
    *,
    rating_embedding_cosine: Mapping[int, float],
    themes_by_id: Mapping[int, Sequence[str] | frozenset[str]],
    tags_by_id: Mapping[int, Sequence[str] | frozenset[str]],
    parsed_themes_by_id: Mapping[int, frozenset[Theme]] | None = None,
    tag_enums_by_id: Mapping[int, frozenset[Tag]] | None = None,
) -> float:
    entrypoint_themes = (
        parsed_themes_by_id.get(entity_id, frozenset())
        if parsed_themes_by_id is not None
        else frozenset(
            theme for label in themes_by_id.get(entity_id, ()) if (theme := safe_parse_theme(label)) is not None
        )
    )
    entrypoint_tags = (
        tag_enums_by_id.get(entity_id, frozenset())
        if tag_enums_by_id is not None
        else frozenset(
            Tag(tag) for tag in tags_by_id.get(entity_id, ()) if isinstance(tag, Tag) or tag in Tag._value2member_map_
        )
    )
    entrypoint_narrative_tags = (source_context.source_tags & entrypoint_tags) - NON_NARRATIVE_TAGS
    entrypoint_shared_themes = source_context.source_themes & entrypoint_themes
    entrypoint_dense = rating_embedding_cosine.get(entity_id)
    if entrypoint_dense is None:
        return score

    if not entrypoint_shared_themes and not entrypoint_narrative_tags:
        if entrypoint_dense < STORYLINE_ENTRYPOINT_COHERENCE_COSINE_THRESHOLD:
            return score * STORYLINE_ENTRYPOINT_COHERENCE_DAMPING_FACTOR
    elif entrypoint_dense < 0.30:
        return score * 0.90
    return score


def _apply_clash_and_tone_guards(
    score: float,
    candidate: UnionCandidate,
    candidate_index: int,
    entity_id: int,
    dense_cosine: float | None,
    source_context: _SourceScoringContext,
    candidate_genres: frozenset[Genre],
    candidate_themes: frozenset[Theme],
    candidate_tags: frozenset[Tag],
    *,
    pure_tone_contradiction_guard: bool,
    generic_genre_suppression: bool,
    hook_tag_promotion: bool,
    batch_tone_multipliers: np.ndarray | None,
    clash_masks_by_id: Mapping[int, ClashFlag] | None,
    rating_embedding_cosine: Mapping[int, float] | None,
    themes_by_id: Mapping[int, Sequence[str] | frozenset[str]],
    tags_by_id: Mapping[int, Sequence[str] | frozenset[str]],
    parsed_themes_by_id: Mapping[int, frozenset[Theme]] | None = None,
    tag_enums_by_id: Mapping[int, frozenset[Tag]] | None = None,
) -> float:
    """Apply tonal clash rules, hook-tag promotion, and generic-backdrop suppression guards."""
    tone_multiplier = 1.0
    if pure_tone_contradiction_guard:
        tone_multiplier = _resolve_tone_multiplier(
            candidate,
            candidate_index,
            source_context,
            candidate_genres,
            candidate_themes,
            candidate_tags,
            batch_tone_multipliers=batch_tone_multipliers,
            clash_masks_by_id=clash_masks_by_id,
            rating_embedding_cosine=rating_embedding_cosine,
        )

    if not (generic_genre_suppression or hook_tag_promotion):
        return score * tone_multiplier

    soft_score = score
    shared_genres = source_context.source_genres & candidate_genres
    shared_themes = source_context.source_themes & candidate_themes
    all_shared_tags = source_context.source_tags & candidate_tags
    shared_hook_tags = all_shared_tags & SPECIFIC_HOOK_AND_TONE_TAGS
    shared_narrative_tags = all_shared_tags - NON_NARRATIVE_TAGS

    if (
        generic_genre_suppression
        and dense_cosine is not None
        and dense_cosine < LOW_SEMANTIC_SOFT_FLOOR_COSINE_THRESHOLD
        and len(shared_themes) <= 1
        and not shared_narrative_tags
    ):
        soft_score *= LOW_SEMANTIC_SOFT_FLOOR_FACTOR

    shared_non_setting_themes = shared_themes - SETTING_BACKDROP_THEMES
    if (
        hook_tag_promotion
        and dense_cosine is not None
        and dense_cosine >= TIER1_CORROBORATION_SYNERGY_COSINE_THRESHOLD
        and (len(shared_non_setting_themes) >= 1 or len(shared_hook_tags) >= 1)
        and (not pure_tone_contradiction_guard or tone_multiplier >= 0.85)
    ):
        soft_score *= TIER1_CORROBORATION_SYNERGY_FACTOR

    if generic_genre_suppression:
        soft_score = _apply_generic_backdrop_damping(
            soft_score,
            dense_cosine,
            source_context,
            candidate_genres,
            candidate_themes,
            shared_genres,
            shared_themes,
            all_shared_tags,
            shared_narrative_tags,
        )

        if entity_id != candidate.anime_id and rating_embedding_cosine is not None:
            soft_score = _apply_entrypoint_coherence_damping(
                soft_score,
                entity_id,
                source_context,
                rating_embedding_cosine=rating_embedding_cosine,
                themes_by_id=themes_by_id,
                tags_by_id=tags_by_id,
                parsed_themes_by_id=parsed_themes_by_id,
                tag_enums_by_id=tag_enums_by_id,
            )

    # Floor only the combined soft heuristic guards at 0.35x so hard clash/rating/language policies
    # applied afterward are never rescued, while sparsely tagged peers aren't wiped below minimum_score.
    if soft_score > 0.0 and score > 0.0:
        soft_score = max(soft_score, score * 0.35)
    return soft_score * tone_multiplier
