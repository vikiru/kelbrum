"""Stage 1 hard retrieval qualification gates for fatal contradictions."""

from anime_catalogue.demographics import ContentSeverityLevel
from anime_catalogue.taxonomy import Genre, Theme
from anime_catalogue.tone_space import TonalVector, is_fatal_tonal_contradiction


def is_hard_retrieval_contradiction(
    *,
    source_genres: frozenset[Genre],
    source_themes: frozenset[Theme],
    source_tags: frozenset[str],
    source_tone: TonalVector,
    source_content_level: ContentSeverityLevel,
    candidate_genres: frozenset[Genre],
    candidate_themes: frozenset[Theme],
    candidate_tags: frozenset[str] = frozenset(),
    candidate_tone: TonalVector,
    candidate_content_level: ContentSeverityLevel,
) -> bool:
    """Drop fatal Stage 1 contradictions before scoring budget allocation.

    Enforces strictly hard non-rating boundaries (age safety is owned by RatingPolicy):
      1. Cohort Isolation: symmetric BL and GL isolation.
      2. Fatal Tonal Polarity: extreme opposite-pole distance on any tonal axis.
    """
    del source_themes, source_tags, source_content_level
    del candidate_themes, candidate_tags, candidate_content_level
    source_is_bl = Genre.BOYS_LOVE in source_genres
    candidate_is_bl = Genre.BOYS_LOVE in candidate_genres
    if source_is_bl != candidate_is_bl:
        return True

    source_is_gl = Genre.GIRLS_LOVE in source_genres
    candidate_is_gl = Genre.GIRLS_LOVE in candidate_genres
    if source_is_gl != candidate_is_gl:
        return True

    return is_fatal_tonal_contradiction(source_tone, candidate_tone)
