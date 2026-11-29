"""Deterministic construction for identity, exclusion, and context graph policies."""

from collections.abc import Mapping, Sequence
from hashlib import sha256

import orjson

from graph.assertions import RELATIONSHIP_POLICY_VERSION, build_assertions, validate_manual_policies
from graph.contracts import (
    GraphNode,
    GraphRelation,
    IdentityEquivalenceAssertion,
    IdentityIntent,
    ManualEdgePolicy,
    RelationMap,
    RelationType,
    SameStoryIntent,
)
from graph.exclusions import build_exclusion_index
from graph.franchises import build_franchise_index, build_franchise_storylines_index
from graph.index import RelationshipIndex
from graph.registry import IDENTITY_EQUIVALENCE_REGISTRY, add_manual_relationships
from graph.storylines import build_story_line_index

IDENTITY_POLICY_VERSION = 'recommendation-identity-v1'
SAME_STORY_POLICY_VERSION = 'same-story-v1'
FRANCHISE_POLICY_VERSION = 'franchise-context-v3-character-other-excluded'

__all__ = [
    'FRANCHISE_POLICY_VERSION',
    'IDENTITY_POLICY_VERSION',
    'RELATIONSHIP_POLICY_VERSION',
    'SAME_STORY_POLICY_VERSION',
    'build_relationship_index',
]


def build_relationship_index(
    nodes: Sequence[GraphNode],
    relations: Mapping[int, Sequence[GraphRelation]],
    *,
    max_depth: int | None = None,
    manual_relationships: Mapping[int, Sequence[int]] | None = None,
    manual_edge_policies: Sequence[ManualEdgePolicy] = (),
    edge_overrides: Mapping[tuple[int, int, RelationType], SameStoryIntent] | None = None,
    identity_equivalences: Sequence[IdentityEquivalenceAssertion] = IDENTITY_EQUIVALENCE_REGISTRY,
    raw_relationship_version: str | None = None,
) -> RelationshipIndex:
    """Build three independent graph products from raw relationships and typed policy."""
    if max_depth is not None:
        raise ValueError('same-story traversal is transitive; bounded max_depth is unsupported')
    node_by_id = _validate_nodes(nodes)
    normalized = _validate_relations(relations)
    merged = add_manual_relationships(normalized, manual_relationships or {})
    catalogue_ids = frozenset(node_by_id)
    typed_manual = validate_manual_policies(manual_edge_policies, merged)
    overrides = edge_overrides or {}
    assertions = build_assertions(merged, typed_manual, overrides)
    reviewed_identity_edges = [
        IdentityEquivalenceAssertion(policy.source_id, policy.target_id, policy.rationale, policy.provenance)
        for policy in manual_edge_policies
        if policy.identity_intent is IdentityIntent.IDENTITY_EQUIVALENT
    ]
    identity_by_id, members_by_id = _build_identity_index(
        catalogue_ids, (*identity_equivalences, *reviewed_identity_edges)
    )
    exclusions, paths = build_exclusion_index(catalogue_ids, assertions)
    story_line_entrypoints, story_line_members = build_story_line_index(
        catalogue_ids, assertions, manual_edge_policies, node_by_id
    )
    franchise = build_franchise_index(catalogue_ids, merged, manual_edge_policies)
    franchise_id_by_id = {anime_id: min(members) for anime_id, members in franchise.items()}
    franchise_storylines_by_id = build_franchise_storylines_index(
        franchise,
        franchise_id_by_id,
        story_line_entrypoints,
        story_line_members,
    )
    raw_version = raw_relationship_version or _relationship_data_hash(merged)
    return RelationshipIndex(
        recommendation_entity_by_id=identity_by_id,
        recommendation_members_by_id=members_by_id,
        exclusions_by_id=exclusions,
        exclusion_paths_by_pair=paths,
        story_line_entrypoint_by_id=story_line_entrypoints,
        story_line_members_by_id=story_line_members,
        relations_by_id=merged,
        edge_assertions=assertions,
        identity_assertions=tuple(identity_equivalences) + tuple(reviewed_identity_edges),
        franchise_by_id=franchise,
        franchise_id_by_id=franchise_id_by_id,
        franchise_storylines_by_id=franchise_storylines_by_id,
        media_type_by_id={anime_id: node.media_type for anime_id, node in node_by_id.items()},
        raw_relationship_version=raw_version,
        identity_policy_version=IDENTITY_POLICY_VERSION,
        same_story_policy_version=SAME_STORY_POLICY_VERSION,
        franchise_policy_version=FRANCHISE_POLICY_VERSION,
    )


def _validate_nodes(nodes: Sequence[GraphNode]) -> dict[int, GraphNode]:
    node_by_id: dict[int, GraphNode] = {}
    for node in nodes:
        if node.anime_id <= 0 or node.anime_id in node_by_id:
            raise ValueError(f'invalid or duplicate graph node ID: {node.anime_id}')
        node_by_id[node.anime_id] = node
    return node_by_id


def _validate_relations(relations: Mapping[int, Sequence[GraphRelation]]) -> RelationMap:
    normalized: dict[int, tuple[GraphRelation, ...]] = {}
    for source, targets in relations.items():
        if source <= 0:
            raise ValueError(f'graph relation source must be positive: {source}')
        seen: set[GraphRelation] = set()
        ordered: list[GraphRelation] = []
        for relation in targets:
            try:
                edge = GraphRelation(relation.target_id, RelationType(relation.relation))
            except ValueError as error:
                raise ValueError(f'unsupported graph relation: {source} → {relation.target_id}') from error
            if edge.target_id <= 0 or edge.target_id == source:
                if edge.target_id == source:
                    raise ValueError(f'graph relation cannot connect an ID to itself: {source}')
                raise ValueError(f'invalid graph relation target: {source} → {edge.target_id}')
            if edge in seen:
                raise ValueError(f'duplicate graph relation: {source} → {edge.target_id} [{edge.relation}]')
            seen.add(edge)
            ordered.append(edge)
        normalized[source] = tuple(ordered)
    return normalized


def _build_identity_index(
    catalogue_ids: frozenset[int], equivalences: Sequence[IdentityEquivalenceAssertion]
) -> tuple[dict[int, int], dict[int, frozenset[int]]]:
    parent = {anime_id: anime_id for anime_id in catalogue_ids}

    def find(anime_id: int) -> int:
        while parent[anime_id] != anime_id:
            parent[anime_id] = parent[parent[anime_id]]
            anime_id = parent[anime_id]
        return anime_id

    for assertion in equivalences:
        left, right = assertion.source_id, assertion.target_id
        if left not in parent or right not in parent:
            continue
        root_left, root_right = find(left), find(right)
        parent[max(root_left, root_right)] = min(root_left, root_right)
    groups: dict[int, set[int]] = {}
    for anime_id in sorted(catalogue_ids):
        groups.setdefault(find(anime_id), set()).add(anime_id)
    identity: dict[int, int] = {}
    members: dict[int, frozenset[int]] = {}
    for group in groups.values():
        entity_id = min(group)
        frozen_group = frozenset(group)
        for anime_id in group:
            identity[anime_id] = entity_id
            members[anime_id] = frozen_group
    return identity, members


def _relationship_data_hash(relations: RelationMap) -> str:
    payload = sorted(
        (source_id, edge.target_id, edge.relation.value) for source_id, edges in relations.items() for edge in edges
    )
    return sha256(orjson.dumps(payload)).hexdigest()
