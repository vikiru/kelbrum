"""Franchise connected-component and franchise-storyline index construction."""

from collections import deque
from collections.abc import Mapping, Sequence

from graph.contracts import ManualEdgePolicy, RelationMap, RelationType
from graph.policies import FRANCHISE_RELATIONS


def build_franchise_index(
    catalogue_ids: frozenset[int],
    relations: RelationMap,
    manual_policies: Sequence[ManualEdgePolicy],
) -> dict[int, frozenset[int]]:
    """Build connected-component franchise membership for each catalogue node."""
    adjacency: dict[int, set[int]] = {anime_id: set() for anime_id in catalogue_ids}
    for source_id, edges in relations.items():
        if source_id not in catalogue_ids:
            continue
        for edge in edges:
            if edge.relation is RelationType.MANUAL:
                continue
            if edge.relation not in FRANCHISE_RELATIONS or edge.target_id not in catalogue_ids:
                continue
            adjacency[source_id].add(edge.target_id)
            adjacency[edge.target_id].add(source_id)
    for policy in manual_policies:
        if (
            policy.relation_type not in FRANCHISE_RELATIONS
            or policy.source_id not in catalogue_ids
            or policy.target_id not in catalogue_ids
        ):
            continue
        adjacency[policy.source_id].add(policy.target_id)
        adjacency[policy.target_id].add(policy.source_id)
    result: dict[int, frozenset[int]] = {}
    for anime_id in sorted(catalogue_ids):
        if anime_id in result:
            continue
        visited = {anime_id}
        queue = deque((anime_id,))
        while queue:
            current = queue.popleft()
            for neighbor in adjacency[current]:
                if neighbor not in visited:
                    visited.add(neighbor)
                    queue.append(neighbor)
        component = frozenset(visited)
        for member in component:
            result[member] = component
    return result


def build_franchise_storylines_index(
    franchise_by_id: Mapping[int, frozenset[int]],
    franchise_id_by_id: Mapping[int, int],
    story_line_entrypoint_by_id: Mapping[int, int],
    story_line_members_by_id: Mapping[int, frozenset[int]],
) -> dict[int, tuple[tuple[int, ...], ...]]:
    """Precompute ``franchise_id -> ((storyline_1_members...), (storyline_2_members...), ...)``."""
    entrypoints_by_franchise: dict[int, set[int]] = {}
    for anime_id, fid in franchise_id_by_id.items():
        entrypoint_id = story_line_entrypoint_by_id.get(anime_id, anime_id)
        entrypoints_by_franchise.setdefault(fid, set()).add(entrypoint_id)

    result: dict[int, tuple[tuple[int, ...], ...]] = {}
    for fid, entrypoints in entrypoints_by_franchise.items():
        franchise_members = franchise_by_id.get(fid, frozenset({fid}))
        storylines: list[tuple[int, ...]] = []
        for entrypoint_id in sorted(entrypoints):
            members = story_line_members_by_id.get(entrypoint_id, frozenset({entrypoint_id}))
            in_franchise = tuple(sorted(members & franchise_members))
            storylines.append(in_franchise or (entrypoint_id,))
        result[fid] = tuple(storylines)
    return result
