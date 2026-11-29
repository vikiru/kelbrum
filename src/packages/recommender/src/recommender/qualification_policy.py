"""Stage 1 canonical candidate qualification policy for editorial and coherence gates."""

from __future__ import annotations

from functools import lru_cache
from typing import TYPE_CHECKING

import msgspec

from anime_catalogue.demographics import ContentSeverityLevel, Demographic, parse_demographic
from anime_catalogue.taxonomy import SETTING_BACKDROP_THEMES, Genre, Theme
from normalization.ratings import RatingClass, normalize_rating
from recommender.conflicts import is_hard_retrieval_contradiction

_cached_parse_demographic = lru_cache(maxsize=64)(parse_demographic)
_cached_normalize_rating = lru_cache(maxsize=64)(normalize_rating)

if TYPE_CHECKING:
    from collections.abc import Callable

    from anime_catalogue.tone_space import TonalVector
    from recommender.post_ranking_metadata import AnimePostRankingMetadata

_GENERIC_SINGLE_GENRES: frozenset[Genre] = frozenset({Genre.ACTION, Genre.COMEDY, Genre.ADVENTURE, Genre.FANTASY})
_FANTASY_ACTION_ADVENTURE: frozenset[Genre] = frozenset({Genre.FANTASY, Genre.ADVENTURE, Genre.ACTION})


class CandidateProfile(msgspec.Struct, frozen=True):
    """Pre-resolved taxonomy, tone, and metadata profile for one anime."""

    anime_id: int
    genres: frozenset[Genre]
    themes: frozenset[Theme]
    raw_tags: frozenset[str]
    hook_tags: frozenset[str]
    tone: TonalVector
    content_level: ContentSeverityLevel
    meta: AnimePostRankingMetadata | None


class QualificationPolicy(msgspec.Struct, frozen=True):
    """Evaluate Stage-1 hard contradictions and low-corroboration editorial gates."""

    def is_eligible(
        self,
        source: CandidateProfile,
        candidate: CandidateProfile,
        *,
        dense_cosine_fn: Callable[[], float | None],
    ) -> bool:
        """Return whether ``candidate`` passes hard contradictions and editorial coherence gates."""
        if is_hard_retrieval_contradiction(
            source_genres=source.genres,
            source_themes=source.themes,
            source_tags=source.raw_tags,
            source_tone=source.tone,
            source_content_level=source.content_level,
            candidate_genres=candidate.genres,
            candidate_themes=candidate.themes,
            candidate_tags=candidate.raw_tags,
            candidate_tone=candidate.tone,
            candidate_content_level=candidate.content_level,
        ):
            return False

        source_meta = source.meta
        candidate_meta = candidate.meta
        if source_meta is None or candidate_meta is None:
            return True

        shared_themes = source.themes & candidate.themes
        shared_hooks = source.hook_tags & candidate.hook_tags
        substantive_shared_themes = shared_themes - SETTING_BACKDROP_THEMES
        has_corroboration = bool(substantive_shared_themes or shared_hooks)

        cached_cosine: float | None = None
        cosine_computed = False

        def dense_cosine() -> float | None:
            nonlocal cached_cosine, cosine_computed
            if not cosine_computed:
                cached_cosine = dense_cosine_fn()
                cosine_computed = True
            return cached_cosine

        source_demos = frozenset(_cached_parse_demographic(d) for d in source_meta.demographics)
        candidate_demos = frozenset(_cached_parse_demographic(d) for d in candidate_meta.demographics)

        if not _passes_audience_and_rating_gates(
            source_meta,
            candidate_meta,
            source_demos,
            candidate_demos,
            shared_themes,
            shared_hooks,
            has_corroboration=has_corroboration,
        ):
            return False

        if not has_corroboration and not _passes_uncorroborated_gates(
            source,
            candidate,
            source_demos,
            candidate_demos,
            shared_themes,
            dense_cosine,
        ):
            return False

        return _passes_seinen_dark_fantasy_gate(source, candidate, source_meta, dense_cosine)


def _passes_audience_and_rating_gates(
    source_meta: AnimePostRankingMetadata,
    candidate_meta: AnimePostRankingMetadata,
    source_demos: frozenset[Demographic],
    candidate_demos: frozenset[Demographic],
    shared_themes: frozenset[Theme],
    shared_hooks: frozenset[str],
    *,
    has_corroboration: bool,
) -> bool:
    source_demographic = _cached_parse_demographic(source_meta.demographic or '')
    candidate_demographic = _cached_parse_demographic(candidate_meta.demographic or '')
    candidate_is_kids = Demographic.KIDS in candidate_demos or candidate_demographic is Demographic.KIDS

    source_is_non_kids = (
        bool(source_demos) and Demographic.KIDS not in source_demos and source_demos != frozenset({Demographic.UNKNOWN})
    ) or source_demographic not in (Demographic.KIDS, Demographic.UNKNOWN)

    if source_is_non_kids and candidate_is_kids and not shared_themes and not shared_hooks:
        return False

    source_rating = _cached_normalize_rating(source_meta.rating)
    candidate_rating = _cached_normalize_rating(candidate_meta.rating)
    is_source_adult_demo = Demographic.SEINEN in source_demos or Demographic.JOSEI in source_demos
    # G/PG-rated Seinen/Josei (e.g. Crayon Shin-chan, Only Yesterday, Emma) are not mature-gated.
    is_source_mature = source_rating in (RatingClass.R, RatingClass.R_PLUS, RatingClass.R_X) or (
        is_source_adult_demo and source_rating not in (RatingClass.G, RatingClass.PG)
    )
    is_candidate_children = candidate_rating in (RatingClass.G, RatingClass.PG) or candidate_is_kids
    return not (is_source_mature and is_candidate_children and not has_corroboration)


def _passes_uncorroborated_gates(
    source: CandidateProfile,
    candidate: CandidateProfile,
    source_demos: frozenset[Demographic],
    candidate_demos: frozenset[Demographic],
    shared_themes: frozenset[Theme],
    dense_cosine: Callable[[], float | None],
) -> bool:
    cos = dense_cosine()

    if candidate.genres and candidate.genres.issubset(_FANTASY_ACTION_ADVENTURE) and cos is not None and cos < 0.28:
        return False

    if (
        Demographic.SEINEN in source_demos
        and Demographic.SHOUNEN in candidate_demos
        and Genre.SPORTS in candidate.genres
        and Genre.SPORTS not in source.genres
        and shared_themes.issubset({Theme.SCHOOL})
        and Theme.PSYCHOLOGICAL not in candidate.themes
    ):
        return False

    if cos is not None and cos < 0.12:
        return False

    if Genre.SPORTS in candidate.genres and Genre.SPORTS not in source.genres and cos is not None and cos < 0.40:
        return False

    substantive_shared_genres = (source.genres & candidate.genres) - {Genre.AWARD_WINNING}
    is_single_generic = len(substantive_shared_genres) == 1 and substantive_shared_genres.issubset(
        _GENERIC_SINGLE_GENRES
    )
    if (not substantive_shared_genres or is_single_generic) and (cos is None or cos < 0.72):
        return False

    return not (len(source.genres) <= 1 and not source.themes and cos is not None and cos < 0.28)


def _passes_seinen_dark_fantasy_gate(
    source: CandidateProfile,
    candidate: CandidateProfile,
    source_meta: AnimePostRankingMetadata,
    dense_cosine: Callable[[], float | None],
) -> bool:
    source_demos = {parse_demographic(demographic) for demographic in source_meta.demographics}
    cos = dense_cosine()
    return not (
        Genre.FANTASY in source.genres
        and bool(source.themes & {Theme.GORE, Theme.MILITARY})
        and Demographic.SEINEN in source_demos
        and (Theme.SCHOOL in candidate.themes or Genre.MYSTERY in candidate.genres)
        and Genre.FANTASY not in candidate.genres
        and cos is not None
        and cos < 0.35
    )


DEFAULT_QUALIFICATION_POLICY = QualificationPolicy()
