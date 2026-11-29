"""Catalogue state preparation, curated salience maps, and rating eligibility index."""

from collections.abc import Mapping, Sequence
from types import FunctionType

import msgspec
import numpy as np
import polars as pl
from numpy.typing import NDArray

from anime_catalogue import AnimeCatalogue
from anime_catalogue.demographics import (
    ContentSeverityLevel,
    get_content_severity_level,
)
from anime_catalogue.subsumption import (
    TaxonomyToken,
    filter_thematic_leaf_tokens,
    prune_within_layer_tag_ids,
    prune_within_layer_theme_labels,
)
from anime_catalogue.tag_assignment import apply_tag_assignments, get_tag_assignment_registry
from anime_catalogue.taxonomy import (
    Genre,
    Theme,
    get_genre_salience,
    get_theme_salience,
    safe_parse_genre,
    safe_parse_theme,
)
from anime_catalogue.tone_space import TonalVector, compute_tonal_vector
from features.blocks import FeatureBundle
from features.tags import (
    Tag,
    get_tag_salience,
    similarity_tag_ids,
)
from graph import ManualRelationshipRow, RelationshipIndex
from recommender.clash_rules import ClashFlag, extract_clash_flags, normalize_clash_tokens
from recommender.language_policy import OriginLanguage
from recommender.metrics import WeightedCsrIndex, build_weighted_csr
from recommender.post_ranking_metadata import (
    AnimePostRankingMetadata,
    build_mainline_runtime_index_with_details,
    extract_post_ranking_metadata,
)
from recommender.rating_policy import RatingPolicy
from recommender.scoring import (
    ScoringMetric,
)
from recommender.structure_policy import NarrativeProfile, resolve_narrative_profile


class _CatalogueState(msgspec.Struct, frozen=True):
    """Prepared row-aligned catalogue facts consumed by scoring and retrieval."""

    frame: pl.DataFrame
    catalogue: AnimeCatalogue
    anime_ids: tuple[int, ...]
    index_by_id: Mapping[int, int]
    titles: Mapping[int, str]
    genres: tuple[tuple[Genre, ...], ...]
    themes: tuple[tuple[Theme, ...], ...]
    demographics: tuple[tuple[str, ...], ...]
    tags: tuple[tuple[str, ...], ...]
    ratings: tuple[str, ...]
    eligible_ids_by_profile: Mapping[tuple[str, tuple[str, ...]], frozenset[int]]
    ineligible_ids_by_profile: Mapping[tuple[str, tuple[str, ...]], frozenset[int]]
    ineligible_masks_by_profile: Mapping[tuple[str, tuple[str, ...]], NDArray[np.bool_]]
    ratings_by_id: Mapping[int, str]
    genres_by_id: Mapping[int, frozenset[Genre]]
    themes_by_id: Mapping[int, frozenset[Theme]]
    demographics_by_id: Mapping[int, frozenset[str]]
    tags_by_id: Mapping[int, frozenset[str]]
    salience_by_property: Mapping[str, Mapping[str, float]]
    origin_language_by_id: Mapping[int, str]
    post_ranking_metadata_by_id: Mapping[int, AnimePostRankingMetadata]
    taxonomy_tokens_by_id: Mapping[int, frozenset[TaxonomyToken]]
    thematic_leaf_tokens_by_id: Mapping[int, frozenset[TaxonomyToken]]
    similarity_tags_by_id: Mapping[int, frozenset[str]]
    parsed_genres_by_id: Mapping[int, frozenset[Genre]]
    parsed_themes_by_id: Mapping[int, frozenset[Theme]]
    tag_enums_by_id: Mapping[int, frozenset[Tag]]
    clash_masks_by_id: Mapping[int, ClashFlag]
    tonal_coordinate_by_id: Mapping[int, TonalVector]
    content_severity_by_id: Mapping[int, ContentSeverityLevel]
    narrative_profiles_by_id: Mapping[int, NarrativeProfile]
    synopses_by_id: Mapping[int, str | None]
    pruned_themes: tuple[tuple[str, ...], ...] = ()
    pruned_similarity_tags: tuple[tuple[str, ...], ...] = ()
    tags_csr: WeightedCsrIndex | None = None
    themes_csr: WeightedCsrIndex | None = None
    genres_csr: WeightedCsrIndex | None = None


def _prepare_catalogue(
    frame: pl.DataFrame,
    bundle: FeatureBundle,
    rating_policy: RatingPolicy,
    *,
    manual_relationships: Sequence[ManualRelationshipRow] = (),
    relationship_index: RelationshipIndex | None = None,
) -> _CatalogueState:
    """Validate and prepare all row-aligned catalogue facts."""
    ordered_frame = frame.sort('mal_id')
    catalogue = AnimeCatalogue.from_frame(ordered_frame)
    catalogue.validate_aligned_ids(bundle.anime_ids.tolist(), source_name='feature bundle')
    anime_ids = catalogue.anime_ids
    genres = catalogue.genres
    themes = catalogue.themes
    demographics = catalogue.demographics
    if 'manual_tags' in ordered_frame.columns:
        tags = tuple(tuple(tag_list or ()) for tag_list in ordered_frame.get_column('manual_tags').to_list())
        tag_map = dict(zip(anime_ids, tags, strict=True))
    else:
        tag_map = apply_tag_assignments(anime_ids, get_tag_assignment_registry().assignments)
        tags = tuple(tuple(tag_map.get(anime_id, ())) for anime_id in anime_ids)
    genres_by_id, themes_by_id, demographics_by_id, tags_by_id = _build_feature_maps(
        anime_ids,
        genres,
        themes,
        demographics,
        tags,
    )
    sim_tag_lists = tuple(prune_within_layer_tag_ids(similarity_tag_ids(tag_set)) for tag_set in tags)
    pruned_themes = tuple(prune_within_layer_theme_labels(theme_set) for theme_set in themes)
    salience_by_property = _build_salience_by_property(genres, pruned_themes, sim_tag_lists)
    eligible_ids_by_profile, ineligible_ids_by_profile, ineligible_masks_by_profile = _build_eligibility_index(
        anime_ids,
        catalogue.ratings,
        demographics,
        rating_policy,
    )

    taxonomy_tokens_by_id: dict[int, frozenset[TaxonomyToken]] = {}
    thematic_leaf_tokens_by_id: dict[int, frozenset[TaxonomyToken]] = {}
    similarity_tags_by_id: dict[int, frozenset[str]] = {}
    parsed_genres_by_id: dict[int, frozenset[Genre]] = {}
    parsed_themes_by_id: dict[int, frozenset[Theme]] = {}
    tag_enums_by_id: dict[int, frozenset[Tag]] = {}
    clash_masks_by_id: dict[int, ClashFlag] = {}
    tonal_coordinate_by_id: dict[int, TonalVector] = {}
    content_severity_by_id: dict[int, ContentSeverityLevel] = {}

    ratings_by_id = dict(zip(anime_ids, catalogue.ratings, strict=True))
    raw_synopses = (
        ordered_frame.get_column('synopsis').to_list()
        if 'synopsis' in ordered_frame.columns
        else catalogue.synopsis_features
    )
    synopses_by_id = {
        anime_id: (
            str(raw_synopsis)
            if raw_synopsis is not None and str(raw_synopsis).strip()
            else (catalogue.synopsis_features[row_index] or None)
        )
        for row_index, (anime_id, raw_synopsis) in enumerate(zip(anime_ids, raw_synopses, strict=True))
    }
    narrative_profiles_by_id = {
        anime_id: resolve_narrative_profile(
            tags_by_id.get(anime_id, frozenset()),
            synopses_by_id.get(anime_id),
        )
        for anime_id in anime_ids
    }
    for row_index, anime_id in enumerate(anime_ids):
        anime_genres = frozenset(
            genre for label in genres_by_id.get(anime_id, ()) if (genre := safe_parse_genre(label))
        )
        anime_themes = frozenset(
            theme for label in themes_by_id.get(anime_id, ()) if (theme := safe_parse_theme(label))
        )
        anime_tags = frozenset(
            Tag(tag) for tag in tags_by_id.get(anime_id, ()) if isinstance(tag, Tag) or tag in Tag._value2member_map_
        )
        all_tokens = frozenset(anime_genres | anime_themes | anime_tags)
        taxonomy_tokens_by_id[anime_id] = all_tokens
        thematic_leaf_tokens_by_id[anime_id] = filter_thematic_leaf_tokens(all_tokens)
        similarity_tags_by_id[anime_id] = frozenset(sim_tag_lists[row_index])
        parsed_genres_by_id[anime_id] = anime_genres
        parsed_themes_by_id[anime_id] = anime_themes
        tag_enums_by_id[anime_id] = anime_tags
        clash_masks_by_id[anime_id] = extract_clash_flags(
            normalize_clash_tokens(
                genres_by_id.get(anime_id, frozenset())
                | themes_by_id.get(anime_id, frozenset())
                | tags_by_id.get(anime_id, frozenset())
            )
        )
        tonal_coordinate_by_id[anime_id] = compute_tonal_vector(taxonomy_tokens_by_id[anime_id])
        content_severity_by_id[anime_id] = get_content_severity_level(ratings_by_id.get(anime_id, ''))

    raw_origin_languages = (
        ordered_frame.get_column('origin_language').to_list()
        if 'origin_language' in ordered_frame.columns
        else [None] * len(anime_ids)
    )
    return _CatalogueState(
        frame=ordered_frame,
        catalogue=catalogue,
        anime_ids=anime_ids,
        index_by_id=catalogue.index_by_id,
        titles=dict(zip(anime_ids, catalogue.titles, strict=True)),
        genres=genres,
        themes=themes,
        demographics=demographics,
        tags=tags,
        ratings=catalogue.ratings,
        eligible_ids_by_profile=eligible_ids_by_profile,
        ineligible_ids_by_profile=ineligible_ids_by_profile,
        ineligible_masks_by_profile=ineligible_masks_by_profile,
        ratings_by_id=ratings_by_id,
        genres_by_id=genres_by_id,
        themes_by_id=themes_by_id,
        demographics_by_id=demographics_by_id,
        tags_by_id=tags_by_id,
        salience_by_property=salience_by_property,
        origin_language_by_id={
            anime_id: str(raw_language or OriginLanguage.UNKNOWN)
            for anime_id, raw_language in zip(anime_ids, raw_origin_languages, strict=True)
        },
        post_ranking_metadata_by_id=_prepare_post_ranking_metadata(
            ordered_frame,
            manual_relationships,
            relationship_index=relationship_index,
        ),
        taxonomy_tokens_by_id=taxonomy_tokens_by_id,
        thematic_leaf_tokens_by_id=thematic_leaf_tokens_by_id,
        similarity_tags_by_id=similarity_tags_by_id,
        parsed_genres_by_id=parsed_genres_by_id,
        parsed_themes_by_id=parsed_themes_by_id,
        tag_enums_by_id=tag_enums_by_id,
        clash_masks_by_id=clash_masks_by_id,
        pruned_themes=pruned_themes,
        pruned_similarity_tags=sim_tag_lists,
        tags_csr=build_weighted_csr(sim_tag_lists, weight_map=salience_by_property['tags']),
        themes_csr=build_weighted_csr(pruned_themes, weight_map=salience_by_property['themes']),
        genres_csr=build_weighted_csr(genres, weight_map=salience_by_property['genres']),
        tonal_coordinate_by_id=tonal_coordinate_by_id,
        content_severity_by_id=content_severity_by_id,
        narrative_profiles_by_id=narrative_profiles_by_id,
        synopses_by_id=synopses_by_id,
    )


def _prepare_post_ranking_metadata(
    frame: pl.DataFrame,
    manual_relationships: Sequence[ManualRelationshipRow] = (),
    *,
    relationship_index: RelationshipIndex | None = None,
) -> Mapping[int, AnimePostRankingMetadata]:
    relations_frame = (
        pl.DataFrame(
            {
                'source_id': [row.source_id for row in manual_relationships],
                'target_id': [row.target_id for row in manual_relationships],
                'relation_type': [row.relation_type for row in manual_relationships],
                'same_story_intent': [row.same_story_intent.value for row in manual_relationships],
            }
        )
        if manual_relationships and relationship_index is None
        else None
    )
    runtimes, episodes, item_details = build_mainline_runtime_index_with_details(
        frame,
        relations_frame,
        relationship_index=relationship_index,
    )
    return extract_post_ranking_metadata(
        frame,
        runtimes,
        storyline_episodes_by_id=episodes,
        item_runtime_details=item_details,
    )


def _build_salience_by_property(
    genres: Sequence[Sequence[Genre]],
    themes: Sequence[Sequence[str]],
    similarity_tags: Sequence[Sequence[str]],
) -> dict[str, dict[str, float]]:
    """Build curated salience weight maps for genres, themes, and tags."""
    return {
        'genres': {genre: get_genre_salience(genre) for row in genres for genre in row},
        'themes': {theme: get_theme_salience(theme) for row in themes for theme in row},
        'tags': {tag: get_tag_salience(tag) for row in similarity_tags for tag in row},
    }


def _embedding_matrix(bundle: FeatureBundle) -> NDArray[np.floating] | None:
    """Return the aligned embedding block when preparation generated one."""
    block = bundle.block('synopsis-embedding')
    return None if block is None else np.asarray(block.values, dtype=np.float32)


def _metric_identity(metric: ScoringMetric) -> str:
    if isinstance(metric, FunctionType):
        return f'{metric.__module__}.{metric.__qualname__}'
    metric_type = type(metric)
    return f'{metric_type.__module__}.{metric_type.__qualname__}'


def _build_eligibility_index(
    anime_ids: Sequence[int],
    ratings: Sequence[str],
    demographics: Sequence[Sequence[str]],
    rating_policy: RatingPolicy,
) -> tuple[
    dict[tuple[str, tuple[str, ...]], frozenset[int]],
    dict[tuple[str, tuple[str, ...]], frozenset[int]],
    dict[tuple[str, tuple[str, ...]], NDArray[np.bool_]],
]:
    """Precompute eligible candidates and boolean row masks for each source profile."""
    all_anime_ids = frozenset(anime_ids)
    source_profiles = {
        (parent_rating, _normalized_demographics(parent_demographics))
        for parent_rating, parent_demographics in zip(ratings, demographics, strict=True)
    }
    eligible = {
        (parent_rating, parent_demographics): frozenset(
            anime_id
            for anime_id, candidate_rating in zip(anime_ids, ratings, strict=True)
            if rating_policy.evaluate(
                parent_rating,
                candidate_rating,
                parent_demographics=parent_demographics,
            ).allowed
        )
        for parent_rating, parent_demographics in source_profiles
    }
    ineligible = {profile: all_anime_ids - eligible_ids for profile, eligible_ids in eligible.items()}
    ineligible_masks = {
        profile: np.fromiter(
            (anime_id not in eligible_ids for anime_id in anime_ids),
            dtype=np.bool_,
            count=len(anime_ids),
        )
        for profile, eligible_ids in eligible.items()
    }
    return eligible, ineligible, ineligible_masks


def _normalized_demographics(demographics: Sequence[str]) -> tuple[str, ...]:
    return tuple(sorted({demographic.strip().casefold() for demographic in demographics if demographic.strip()}))


def _build_feature_maps(
    anime_ids: Sequence[int],
    genres: Sequence[Sequence[Genre]],
    themes: Sequence[Sequence[Theme]],
    demographics: Sequence[Sequence[str]],
    tags: Sequence[Sequence[str]],
) -> tuple[
    dict[int, frozenset[Genre]],
    dict[int, frozenset[Theme]],
    dict[int, frozenset[str]],
    dict[int, frozenset[str]],
]:
    """Build ID-keyed feature maps used by the scoring stage."""
    return (
        dict(zip(anime_ids, map(frozenset, genres), strict=True)),
        dict(zip(anime_ids, map(frozenset, themes), strict=True)),
        dict(zip(anime_ids, map(frozenset, demographics), strict=True)),
        dict(zip(anime_ids, map(frozenset, tags), strict=True)),
    )
