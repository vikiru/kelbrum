"""Transitive and pairwise same-story exclusion index construction."""

from collections import deque
from collections.abc import Mapping, Sequence

from graph.contracts import EdgeAssertion, TraversalMode


def _transitive_components(
    catalogue_ids: frozenset[int],
    transitive: Mapping[int, Sequence[tuple[int, EdgeAssertion]]],
) -> dict[int, frozenset[int]]:
    """Partition catalogue nodes into connected components over transitive exclusion edges."""
    component_by_node: dict[int, frozenset[int]] = {}
    for start_id in sorted(catalogue_ids):
        if start_id in component_by_node:
            continue
        if not transitive[start_id]:
            component_by_node[start_id] = frozenset((start_id,))
            continue
        members: set[int] = {start_id}
        queue = deque((start_id,))
        while queue:
            current_id = queue.popleft()
            for target_id, _edge in transitive[current_id]:
                if target_id not in members:
                    members.add(target_id)
                    queue.append(target_id)
        shared_component = frozenset(members)
        for member_id in shared_component:
            component_by_node[member_id] = shared_component
    return component_by_node


def build_exclusion_index(
    catalogue_ids: frozenset[int], assertions: Sequence[EdgeAssertion]
) -> tuple[dict[int, frozenset[int]], dict[tuple[int, int], tuple[EdgeAssertion, ...]]]:
    """Build same-story exclusion sets and shortest witness paths for each catalogue node."""
    transitive: dict[int, list[tuple[int, EdgeAssertion]]] = {anime_id: [] for anime_id in catalogue_ids}
    pairwise: dict[int, list[tuple[int, EdgeAssertion]]] = {anime_id: [] for anime_id in catalogue_ids}
    for assertion in assertions:
        if assertion.source_id not in catalogue_ids or assertion.target_id not in catalogue_ids:
            continue
        if assertion.traversal_mode is TraversalMode.TRANSITIVE:
            transitive[assertion.source_id].append((assertion.target_id, assertion))
            transitive[assertion.target_id].append((assertion.source_id, assertion))
        elif assertion.traversal_mode is TraversalMode.ENDPOINT_ONLY:
            pairwise[assertion.source_id].append((assertion.target_id, assertion))
            pairwise[assertion.target_id].append((assertion.source_id, assertion))
    for node in catalogue_ids:
        transitive[node].sort(key=lambda item: (item[0], item[1].relation_type.value))
        pairwise[node].sort(key=lambda item: (item[0], item[1].relation_type.value))

    component_by_node = _transitive_components(catalogue_ids, transitive)

    exclusions: dict[int, frozenset[int]] = {}
    paths: dict[tuple[int, int], tuple[EdgeAssertion, ...]] = {}
    for anchor_id in sorted(catalogue_ids):
        transitive_component = component_by_node[anchor_id]
        pairwise_edges = pairwise[anchor_id]
        if len(transitive_component) == 1 and not pairwise_edges:
            exclusions[anchor_id] = transitive_component
            continue
        found: dict[int, tuple[EdgeAssertion, ...]] = {anchor_id: ()}
        if len(transitive_component) > 1:
            queue = deque((anchor_id,))
            while queue:
                current_id = queue.popleft()
                current_path = found[current_id]
                for target_id, edge in transitive[current_id]:
                    if target_id not in found:
                        found[target_id] = (*current_path, edge)
                        queue.append(target_id)
        for target_id, edge in pairwise_edges:
            found.setdefault(target_id, (edge,))
        exclusions[anchor_id] = transitive_component if not pairwise_edges else frozenset(found)
        for target_id, path in found.items():
            if target_id != anchor_id:
                paths[(anchor_id, target_id)] = path
    return exclusions, paths
