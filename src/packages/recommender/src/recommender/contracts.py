"""Recommendation-owned runtime and persisted result contracts."""

import msgspec

MAX_RECOMMENDATIONS = 100


class RecommendationItem(msgspec.Struct, frozen=True):
    anime_id: int
    score: float
    # Each pair contains a scoring component name and its value.
    contributions: tuple[tuple[str, float], ...]


class RawRecommendation(msgspec.Struct, frozen=True):
    """Ranked candidate evidence before display or qualification policy."""

    anime_id: int
    witness_member_id: int
    score: float
    retrieval_paths: tuple[str, ...]
    semantic_available: bool
    categorical_available: bool


class RecommendationResult(msgspec.Struct, frozen=True):
    source_anime_id: int
    items: tuple[RecommendationItem, ...]
    fetched_date: str


class RecommendationConfig(msgspec.Struct, frozen=True):
    limit: int = 100

    def __post_init__(self) -> None:
        if not 1 <= self.limit <= MAX_RECOMMENDATIONS:
            raise ValueError('recommendation limit must be between 1 and 100')
