"""Polars catalogue and storyline metadata extraction for post-ranking."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TYPE_CHECKING, Final

import polars as pl

from anime_catalogue.taxonomy import Genre
from graph.contracts import RelationType
from normalization.metadata import AnimeType
from normalization.ratings import normalize_rating as normalize_rating_label

if TYPE_CHECKING:
    from graph import RelationshipIndex


class EffectiveFormat(StrEnum):
    """Effective watching format derived from anime_type, episodes, and duration_minutes."""

    MOVIE_LENGTH = 'MOVIE_LENGTH'
    SERIES_STANDARD = 'SERIES_STANDARD'
    HYBRID_ONA = 'HYBRID_ONA'
    SERIES_SHORT = 'SERIES_SHORT'


STANDARD_EPISODE_MIN_MINUTES: Final[float] = 15.0
MOVIE_ONA_MIN_MINUTES: Final[float] = 45.0
SERIES_ONA_MIN_EPISODES: Final[int] = 4


def resolve_effective_format(
    anime_type: str | None,
    episodes: int | None,
    duration_minutes: float | None,
) -> EffectiveFormat:
    """Classify an entry into its effective watching format, handling flexible ONAs."""
    normalized_type = str(anime_type or AnimeType.TV).strip().upper()
    ep_count = int(episodes) if episodes is not None and episodes > 0 else 0
    dur = float(duration_minutes) if duration_minutes is not None and duration_minutes > 0 else 0.0

    if normalized_type == AnimeType.MOVIE.upper() or (
        normalized_type in (AnimeType.ONA.upper(), 'OVA', 'SPECIAL') and ep_count == 1 and dur >= MOVIE_ONA_MIN_MINUTES
    ):
        return EffectiveFormat.MOVIE_LENGTH
    if 0.0 < dur < STANDARD_EPISODE_MIN_MINUTES:
        return EffectiveFormat.SERIES_SHORT
    if normalized_type == AnimeType.TV.upper() or (
        normalized_type in (AnimeType.ONA.upper(), 'OVA')
        and ep_count >= SERIES_ONA_MIN_EPISODES
        and dur >= STANDARD_EPISODE_MIN_MINUTES
    ):
        return EffectiveFormat.SERIES_STANDARD
    return EffectiveFormat.HYBRID_ONA


MAINLINE_RELATION_TYPES = frozenset(
    {
        RelationType.SEQUEL,
        RelationType.PREQUEL,
        RelationType.PARENT_STORY,
        RelationType.FULL_STORY,
    }
)
MAINLINE_CONTINUATION_INTENT = 'continuation'


def normalize_demographic(value: object) -> str:
    """Normalize a demographic string or list of strings to its primary lowercase label."""
    if isinstance(value, (list, tuple)):
        first = next((str(item).strip() for item in value if item), '')
        return first.casefold()
    return (str(value) if value is not None else '').strip().casefold()


if TYPE_CHECKING:
    from collections.abc import Mapping


@dataclass(slots=True, frozen=True)
class AnimePostRankingMetadata:
    """Pre-extracted metadata attributes required for post-ranking adjustments."""

    anime_id: int
    anime_type: str
    demographic: str
    rating: str
    year: int | None
    score: float | None
    mainline_runtime_minutes: float
    demographics: tuple[str, ...] = ()
    studios: frozenset[int] | frozenset[str] | tuple[str, ...] = ()
    episodes: int | None = None
    storyline_episodes: int | None = None
    duration_minutes: float | None = None
    effective_format: EffectiveFormat | None = None
    is_award_winning: bool = False


# Curated episode overrides for perpetual multi-decade broadcast institutions
# whose MAL episodes property is null due to their indefinite ongoing status.
KNOWN_PERPETUAL_BROADCAST_EPISODES: Final[dict[int, int]] = {
    21: 1120,  # One Piece (1999~)
    235: 1140,  # Meitantei Conan (1996~)
    966: 1250,  # Crayon Shin-chan (1992~)
    1199: 2400,  # Nintama Rantarou (1993~)
    1960: 1650,  # Sore Ike! Anpanman (1988~)
    2406: 2700,  # Sazae-san (1969~)
    4459: 2000,  # Ojarumaru (1998~)
    6149: 1450,  # Chibi Maruko-chan (1995~)
    8336: 800,  # Hanakappa (2010~)
    8687: 1350,  # Doraemon (2005~)
    18941: 650,  # Shimajirou no Wow! (2012~)
}


def estimate_catalogue_episodes(
    raw_episodes: int | None,
    anime_type: str | None,
    anime_id: int | None = None,
) -> int:
    """Accurately resolve episode count without arbitrary linear year multiplication.

    For perpetual multi-decade giants (One Piece, Detective Conan), uses curated verified
    broadcast counts. For all other titles with missing episodes, uses standard format defaults:
    - MOVIE: 1 episode
    - TV: 12 episodes (standard 1-cour seasonal broadcast)
    - ONA / OVA / Special: 1 episode
    """
    if raw_episodes is not None and raw_episodes > 0:
        return raw_episodes
    if anime_id is not None and anime_id in KNOWN_PERPETUAL_BROADCAST_EPISODES:
        return KNOWN_PERPETUAL_BROADCAST_EPISODES[anime_id]
    normalized_type = (anime_type or 'TV').strip().upper()
    if normalized_type == AnimeType.MOVIE:
        return 1
    if normalized_type == AnimeType.TV:
        return 12
    return 1


def estimate_catalogue_duration_minutes(
    raw_duration: int | None,
    anime_type: str | None,
) -> int:
    """Estimate duration minutes when raw duration is missing."""
    if raw_duration is not None and raw_duration > 0:
        return raw_duration
    normalized_type = (anime_type or 'TV').strip().upper()
    if normalized_type == AnimeType.MOVIE:
        return 90
    if normalized_type == AnimeType.TV:
        return 24
    if normalized_type == AnimeType.ONA:
        return 15
    return 24


def _aggregate_by_storyline(
    item_runtime: Mapping[int, float],
    item_episodes: Mapping[int, int],
    relationship_index: RelationshipIndex,
) -> tuple[dict[int, float], dict[int, int]]:
    members_by_entrypoint: dict[int, list[int]] = {}
    for anime_id in item_runtime:
        entrypoint_id = relationship_index.story_line_entrypoint_by_id.get(anime_id, anime_id)
        members_by_entrypoint.setdefault(entrypoint_id, []).append(anime_id)

    mainline_runtimes: dict[int, float] = {}
    mainline_episodes: dict[int, int] = {}
    for members in members_by_entrypoint.values():
        total_runtime = sum(item_runtime[anime_id] for anime_id in members)
        total_episodes = sum(item_episodes[anime_id] for anime_id in members)
        for anime_id in members:
            mainline_runtimes[anime_id] = total_runtime
            mainline_episodes[anime_id] = total_episodes
    return mainline_runtimes, mainline_episodes


def build_mainline_runtime_index_with_details(
    frame: pl.DataFrame,
    relations_frame: pl.DataFrame | None = None,
    *,
    relationship_index: RelationshipIndex | None = None,
) -> tuple[dict[int, float], dict[int, int], dict[int, tuple[int, float, EffectiveFormat]]]:
    """Compute mainline runtime, storyline episodes, and per-item runtime details in one pass.

    When ``relationship_index`` is provided, aggregates over its canonical storylines
    (unifying automatic MAL sequel/prequel/parent-story edges with manual overrides).
    Otherwise falls back to traversing ``relations_frame`` mainline continuation edges.
    """
    item_runtime: dict[int, float] = {}
    item_episodes: dict[int, int] = {}
    item_details: dict[int, tuple[int, float, EffectiveFormat]] = {}
    anime_ids = frame.get_column('mal_id').to_list()
    episodes_column = frame.get_column('episodes').to_list() if 'episodes' in frame.columns else [None] * len(anime_ids)
    types_column = (
        frame.get_column('anime_type').to_list() if 'anime_type' in frame.columns else [None] * len(anime_ids)
    )
    durations_column = (
        frame.get_column('duration_minutes').to_list()
        if 'duration_minutes' in frame.columns
        else [None] * len(anime_ids)
    )
    for anime_id, raw_episodes, raw_type, raw_duration_minutes in zip(
        anime_ids, episodes_column, types_column, durations_column, strict=True
    ):
        anime_type = raw_type or 'TV'
        episodes = estimate_catalogue_episodes(
            raw_episodes,
            anime_type,
            anime_id=anime_id,
        )
        duration_minutes = estimate_catalogue_duration_minutes(
            raw_duration_minutes,
            anime_type,
        )
        effective_format = resolve_effective_format(anime_type, episodes, duration_minutes)
        item_details[anime_id] = (episodes, duration_minutes, effective_format)
        item_runtime[anime_id] = float(episodes * duration_minutes)
        # Only TV and standard-length ONA episodes count toward multi-season storyline volume.
        item_episodes[anime_id] = int(episodes) if effective_format is EffectiveFormat.SERIES_STANDARD else 0

    if relationship_index is not None:
        runtimes, episodes_map = _aggregate_by_storyline(item_runtime, item_episodes, relationship_index)
        return runtimes, episodes_map, item_details

    if relations_frame is None or relations_frame.is_empty():
        return item_runtime, item_episodes, item_details

    mainline_relations = relations_frame.filter(
        pl.col('relation_type').is_in(list(MAINLINE_RELATION_TYPES))
        & (pl.col('same_story_intent') == MAINLINE_CONTINUATION_INTENT)
    )

    adjacency: dict[int, list[int]] = {anime_id: [] for anime_id in item_runtime}
    for source_id, target_id in zip(
        mainline_relations.get_column('source_id').to_list(),
        mainline_relations.get_column('target_id').to_list(),
        strict=True,
    ):
        if source_id in adjacency and target_id in adjacency:
            adjacency[source_id].append(target_id)
            adjacency[target_id].append(source_id)

    mainline_runtimes: dict[int, float] = {}
    mainline_episodes: dict[int, int] = {}
    visited: set[int] = set()
    for start_id in adjacency:
        if start_id in visited:
            continue
        component: list[int] = []
        stack = [start_id]
        visited.add(start_id)
        while stack:
            node = stack.pop()
            component.append(node)
            for neighbor in adjacency[node]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    stack.append(neighbor)
        component_runtime = sum(item_runtime[anime_id] for anime_id in component)
        component_episode_count = sum(item_episodes[anime_id] for anime_id in component)
        for anime_id in component:
            mainline_runtimes[anime_id] = component_runtime
            mainline_episodes[anime_id] = component_episode_count

    return mainline_runtimes, mainline_episodes, item_details


def build_mainline_runtime_index(
    frame: pl.DataFrame,
    relations_frame: pl.DataFrame | None = None,
    *,
    relationship_index: RelationshipIndex | None = None,
) -> tuple[dict[int, float], dict[int, int]]:
    """Compute mainline runtime and storyline episode counts for each catalogue entry."""
    runtimes, episodes, _details = build_mainline_runtime_index_with_details(
        frame,
        relations_frame,
        relationship_index=relationship_index,
    )
    return runtimes, episodes


def extract_post_ranking_metadata(
    frame: pl.DataFrame,
    mainline_runtimes: Mapping[int, float],
    storyline_episodes_by_id: Mapping[int, int] | None = None,
    *,
    item_runtime_details: Mapping[int, tuple[int, float, EffectiveFormat]] | None = None,
) -> Mapping[int, AnimePostRankingMetadata]:
    """Build fast metadata lookup records for all catalogue items."""
    records: dict[int, AnimePostRankingMetadata] = {}
    storyline_episodes = storyline_episodes_by_id or {}
    runtime_details = item_runtime_details or {}
    anime_ids = frame.get_column('mal_id').to_list()
    row_count = len(anime_ids)

    def _column_values(name: str) -> list[object]:
        return frame.get_column(name).to_list() if name in frame.columns else [None] * row_count

    for (
        anime_id,
        demographics,
        raw_studios,
        raw_rating,
        raw_type,
        year,
        score,
        raw_episodes,
        raw_duration_minutes,
        raw_genres,
    ) in zip(
        anime_ids,
        _column_values('demographics'),
        _column_values('studios'),
        _column_values('rating'),
        _column_values('anime_type'),
        _column_values('year'),
        _column_values('score'),
        _column_values('episodes'),
        _column_values('duration_minutes'),
        _column_values('genres'),
        strict=True,
    ):
        demographics_tuple = tuple(demographics) if demographics else ()
        studios_tuple = tuple(raw_studios) if raw_studios else ()
        demographic_label = normalize_demographic(demographics)
        rating_label = normalize_rating_label(raw_rating)
        anime_type = raw_type or 'TV'
        cached_detail = runtime_details.get(anime_id)
        if cached_detail is not None:
            episodes, duration_minutes, effective_format = cached_detail
        else:
            episodes = estimate_catalogue_episodes(
                raw_episodes,
                anime_type,
                anime_id=anime_id,
            )
            duration_minutes = estimate_catalogue_duration_minutes(raw_duration_minutes, anime_type)
            effective_format = resolve_effective_format(anime_type, episodes, duration_minutes)
        default_storyline_episodes = episodes if effective_format is EffectiveFormat.SERIES_STANDARD else 0
        storyline_episode_count = storyline_episodes.get(anime_id, default_storyline_episodes)
        fallback_runtime_minutes = float(episodes * duration_minutes)
        mainline_runtime_minutes = mainline_runtimes.get(anime_id, fallback_runtime_minutes)
        genres_list = raw_genres or ()
        is_award_winning = any(
            genre == Genre.AWARD_WINNING or str(genre).strip().lower().replace(' ', '_') == Genre.AWARD_WINNING.value
            for genre in genres_list
        )

        records[anime_id] = AnimePostRankingMetadata(
            anime_id=anime_id,
            anime_type=anime_type,
            demographic=demographic_label,
            rating=rating_label,
            year=year,
            score=score,
            mainline_runtime_minutes=mainline_runtime_minutes,
            demographics=demographics_tuple,
            studios=studios_tuple,
            episodes=episodes,
            storyline_episodes=storyline_episode_count,
            duration_minutes=duration_minutes,
            effective_format=effective_format,
            is_award_winning=is_award_winning,
        )
    return records
