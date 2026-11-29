"""Kelbrum-owned catalogue tags and their manual assignments."""

from collections.abc import Iterable
from enum import Enum
from functools import cache
from typing import Final

import msgspec

from anime_catalogue.tag_assignment import TagAssignment as TagAssignment
from anime_catalogue.tag_assignment import apply_tag_assignments as apply_tag_assignments
from anime_catalogue.tag_definitions import TAGS, TagDefinition
from anime_catalogue.tags import CORE_NARRATIVE_TAGS as CORE_NARRATIVE_TAGS
from anime_catalogue.tags import ENTITY_CREATURE_TAGS as ENTITY_CREATURE_TAGS
from anime_catalogue.tags import MOTIF_PLOT_TAGS as MOTIF_PLOT_TAGS
from anime_catalogue.tags import NARRATIVE_POLICY_TAGS as NARRATIVE_POLICY_TAGS
from anime_catalogue.tags import PERSONA_RELATIONSHIP_TAGS as PERSONA_RELATIONSHIP_TAGS
from anime_catalogue.tags import PROFESSION_ROLE_TAGS as PROFESSION_ROLE_TAGS
from anime_catalogue.tags import SETTING_WORLD_TAGS as SETTING_WORLD_TAGS
from anime_catalogue.tags import TONE_ATMOSPHERE_TAGS as TONE_ATMOSPHERE_TAGS
from anime_catalogue.tags import Tag as Tag
from config import derive_payload_identity

TAG_VOCABULARY_VERSION = 'tag-vocabulary-v3'


class TagSalienceTier(float, Enum):
    """Curated narrative specificity tiers for tag similarity weighting."""

    CORE_NARRATIVE = 1.45
    TONE_ATMOSPHERE = 1.25
    PROFESSION_ROLE = 0.95
    MOTIF_PLOT = 0.90
    ENTITY_CREATURE = 0.65
    SETTING_WORLD = 0.50
    PERSONA_RELATIONSHIP = 0.30
    NARRATIVE_POLICY = 0.00


def similarity_tag_ids(tag_ids: Iterable[str]) -> tuple[str, ...]:
    """Keep narrative form available to policy without counting it as content evidence."""
    return tuple(tag_id for tag_id in tag_ids if tag_id not in NARRATIVE_POLICY_TAGS)


class TagRegistry(msgspec.Struct, frozen=True):
    """Versioned typed vocabulary resource consumed by feature engineering."""

    version: str
    definitions: tuple[TagDefinition, ...]

    def __post_init__(self) -> None:
        if not self.version.strip():
            raise ValueError('tag vocabulary version cannot be empty')
        tag_ids = [tag.id for tag in self.definitions]
        if len(tag_ids) != len(set(tag_ids)) or any(not tag_id for tag_id in tag_ids):
            raise ValueError('tag vocabulary IDs must be unique and non-empty')

    def identity(self) -> str:
        """Return the deterministic identity of this curated resource."""
        return derive_payload_identity(self)


TAG_REGISTRY = TagRegistry(TAG_VOCABULARY_VERSION, TAGS)


@cache
def tag_registry_identity() -> str:
    """Return the cached identity of the feature tag vocabulary and salience mapping."""
    return derive_payload_identity(
        {
            'registry': TAG_REGISTRY,
            'salience': tuple(sorted(TAG_SALIENCE_MAPPING.items())),
        }
    )


_TAG_TIER_SETS: Final[tuple[tuple[frozenset[Tag], TagSalienceTier], ...]] = (
    (CORE_NARRATIVE_TAGS, TagSalienceTier.CORE_NARRATIVE),
    (TONE_ATMOSPHERE_TAGS, TagSalienceTier.TONE_ATMOSPHERE),
    (MOTIF_PLOT_TAGS, TagSalienceTier.MOTIF_PLOT),
    (PROFESSION_ROLE_TAGS, TagSalienceTier.PROFESSION_ROLE),
    (ENTITY_CREATURE_TAGS, TagSalienceTier.ENTITY_CREATURE),
    (SETTING_WORLD_TAGS, TagSalienceTier.SETTING_WORLD),
    (PERSONA_RELATIONSHIP_TAGS, TagSalienceTier.PERSONA_RELATIONSHIP),
    (NARRATIVE_POLICY_TAGS, TagSalienceTier.NARRATIVE_POLICY),
)


_TAG_SALIENCE_OVERRIDES: Final[dict[Tag, float]] = {
    Tag.PERSON_IN_A_STRANGE_WORLD: 0.70,
}


def _build_tag_salience_mapping() -> dict[str, float]:
    mapping: dict[str, float] = {}
    for tier_tags, tier in _TAG_TIER_SETS:
        for tag in tier_tags:
            if tag.value in mapping:
                raise ValueError(f'tag assigned to multiple salience tiers: {tag.value}')
            mapping[tag.value] = _TAG_SALIENCE_OVERRIDES.get(tag, tier.value)
    missing = [tag.value for tag in Tag if tag.value not in mapping]
    if missing:
        raise ValueError(f'tags missing salience tier assignment: {missing}')
    return mapping


TAG_SALIENCE_MAPPING: Final[dict[str, float]] = _build_tag_salience_mapping()


def get_tag_salience(tag_id: str) -> float:
    """Return the curated narrative salience weight for a tag identifier."""
    return TAG_SALIENCE_MAPPING.get(tag_id, TagSalienceTier.MOTIF_PLOT.value)
