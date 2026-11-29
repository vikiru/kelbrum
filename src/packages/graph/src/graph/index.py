"""Immutable recommendation identity and relationship policy index."""

import weakref
from collections.abc import Mapping

import msgspec

from graph.contracts import EdgeAssertion, IdentityEquivalenceAssertion, RelationMap
from graph.diagnostics import graph_fingerprint

_FINGERPRINT_CACHE: dict[int, str] = {}


class RelationshipIndex(msgspec.Struct, frozen=True, forbid_unknown_fields=True, weakref=True):
    """Separate recommendation identity, story line entrypoints, anchor exclusions, and franchise context."""

    recommendation_entity_by_id: Mapping[int, int]
    recommendation_members_by_id: Mapping[int, frozenset[int]]
    exclusions_by_id: Mapping[int, frozenset[int]]
    exclusion_paths_by_pair: Mapping[tuple[int, int], tuple[EdgeAssertion, ...]]
    story_line_entrypoint_by_id: Mapping[int, int] = msgspec.field(default_factory=dict)
    story_line_members_by_id: Mapping[int, frozenset[int]] = msgspec.field(default_factory=dict)
    relations_by_id: RelationMap = msgspec.field(default_factory=dict)
    edge_assertions: tuple[EdgeAssertion, ...] = ()
    identity_assertions: tuple[IdentityEquivalenceAssertion, ...] = ()
    franchise_by_id: Mapping[int, frozenset[int]] = msgspec.field(default_factory=dict)
    franchise_id_by_id: Mapping[int, int] = msgspec.field(default_factory=dict)
    franchise_storylines_by_id: Mapping[int, tuple[tuple[int, ...], ...]] = msgspec.field(default_factory=dict)
    media_type_by_id: Mapping[int, str | None] = msgspec.field(default_factory=dict)
    raw_relationship_version: str = 'unknown'
    identity_policy_version: str = 'recommendation-identity-v1'
    same_story_policy_version: str = 'same-story-v1'
    franchise_policy_version: str = 'franchise-v1'

    def __post_init__(self) -> None:
        ids = set(self.recommendation_entity_by_id)
        if ids != set(self.recommendation_members_by_id) or ids != set(self.exclusions_by_id):
            raise ValueError('identity, member, and exclusion indexes must cover the same catalogue IDs')
        if set(self.franchise_by_id) != ids:
            raise ValueError('franchise index must cover every catalogue ID')
        if not self.franchise_id_by_id and self.franchise_by_id:
            object.__setattr__(
                self,
                'franchise_id_by_id',
                {anime_id: min(members) for anime_id, members in self.franchise_by_id.items()},
            )
        for anime_id in ids:
            entity_id = self.recommendation_entity_by_id[anime_id]
            if entity_id not in self.recommendation_members_by_id[anime_id]:
                raise ValueError(f'recommendation identity is outside its member set: {anime_id}')
            if anime_id not in self.exclusions_by_id[anime_id]:
                raise ValueError(f'same-story exclusions must include the anchor: {anime_id}')

    def recommendation_entity_id(self, anime_id: int) -> int:
        """Resolve reviewed identity equivalence; unknown IDs retain their own identity."""
        return self.recommendation_entity_by_id.get(anime_id, anime_id)

    def recommendation_entity_members(self, anime_id: int) -> frozenset[int]:
        """Return members of the recommendation identity containing ``anime_id``."""
        return self.recommendation_members_by_id.get(anime_id, frozenset({anime_id}))

    def story_line_entrypoint(self, anime_id: int) -> int:
        """Return the directed canonical entrypoint for a continuation story line."""
        return self.story_line_entrypoint_by_id.get(anime_id, anime_id)

    def same_story_exclusions(self, anchor_id: int) -> frozenset[int]:
        """Return catalogue entries excluded for the anchor by typed policy edges."""
        return self.exclusions_by_id.get(anchor_id, frozenset({anchor_id}))

    def same_story_exclusion_path(self, anchor_id: int, candidate_id: int) -> tuple[EdgeAssertion, ...] | None:
        """Return the deterministic policy-edge witness, or ``None`` if not excluded."""
        if candidate_id == anchor_id:
            return ()
        return self.exclusion_paths_by_pair.get((anchor_id, candidate_id))

    def franchise_members(self, anime_id: int) -> frozenset[int]:
        """Return catalogue entries connected in the context-only franchise graph."""
        return self.franchise_by_id.get(anime_id, frozenset({anime_id}))

    def franchise_id(self, anime_id: int) -> int:
        """Return the canonical integer franchise identifier for ``anime_id``."""
        if anime_id in self.franchise_id_by_id:
            return self.franchise_id_by_id[anime_id]
        members = self.franchise_by_id.get(anime_id)
        return min(members) if members else anime_id

    def same_franchise(self, anchor_id: int, candidate_id: int) -> bool:
        """Return whether two anime belong to the same franchise."""
        return self.franchise_id(anchor_id) == self.franchise_id(candidate_id)

    def franchise_storylines(self, anime_id: int) -> tuple[tuple[int, ...], ...]:
        """Return the distinct storyline member groups for ``anime_id``'s franchise."""
        fid = self.franchise_id(anime_id)
        storylines = self.franchise_storylines_by_id.get(fid)
        if storylines is not None:
            return storylines
        return ((self.story_line_entrypoint(anime_id),),)

    def fingerprint(self) -> str:
        """Return cached identity over raw data and all independent policy products."""
        key = id(self)
        cached = _FINGERPRINT_CACHE.get(key)
        if cached is not None:
            return cached
        digest = graph_fingerprint(
            self.recommendation_entity_by_id,
            self.recommendation_members_by_id,
            self.exclusions_by_id,
            self.exclusion_paths_by_pair,
            self.relations_by_id,
            self.franchise_by_id,
            self.media_type_by_id,
            self.edge_assertions,
            self.identity_assertions,
            self.raw_relationship_version,
            self.identity_policy_version,
            self.same_story_policy_version,
            self.franchise_policy_version,
            self.story_line_entrypoint_by_id,
            self.story_line_members_by_id,
        )
        _FINGERPRINT_CACHE[key] = digest
        weakref.finalize(self, _FINGERPRINT_CACHE.pop, key, None)
        return digest
