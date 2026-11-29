"""Directed storyline entrypoint and membership index construction."""

from collections import deque
from collections.abc import Callable, Mapping, Sequence

from graph.contracts import EdgeAssertion, GraphNode, ManualEdgePolicy, RelationType, SameStoryIntent


def _resolve_cycle_entrypoint(
    start_node: int,
    reverse_adjacency: Mapping[int, set[int]],
    root_sort_key: Callable[[int], tuple[int, int]],
    cycle_entrypoint_cache: dict[int, int],
) -> int:
    """Resolve and cache the canonical entrypoint for a cyclic continuation component."""
    if start_node in cycle_entrypoint_cache:
        return cycle_entrypoint_cache[start_node]
    # Cyclic continuation component: peel non-cyclic downstream tails (nodes with no
    # outgoing forward edge inside the component) so A <-> B -> C -> D resolves all
    # nodes to the true cyclic core {A, B}.
    visited_cycle: set[int] = set()
    stack = [start_node]
    while stack:
        node = stack.pop()
        if node in visited_cycle:
            continue
        visited_cycle.add(node)
        stack.extend(reverse_adjacency.get(node, ()))
    cycle_core = set(visited_cycle)
    while True:
        next_core = {
            parent for node in cycle_core for parent in reverse_adjacency.get(node, ()) if parent in cycle_core
        }
        if not next_core or len(next_core) == len(cycle_core):
            break
        cycle_core = next_core
    resolved = min(cycle_core or visited_cycle, key=root_sort_key)
    for core_node in cycle_core:
        cycle_entrypoint_cache[core_node] = resolved
    return resolved


def build_story_line_index(
    catalogue_ids: frozenset[int],
    assertions: Sequence[EdgeAssertion],
    manual_edge_policies: Sequence[ManualEdgePolicy] = (),
    node_by_id: Mapping[int, GraphNode] | None = None,
) -> tuple[dict[int, int], dict[int, frozenset[int]]]:
    """Return the entrypoint for each member and the member set for each entrypoint."""
    manual_direct_continuations = {
        (policy.source_id, policy.target_id)
        for policy in manual_edge_policies
        if policy.same_story_intent is SameStoryIntent.CONTINUATION
    }
    manual_undirected_continuations = {
        frozenset((policy.source_id, policy.target_id))
        for policy in manual_edge_policies
        if policy.same_story_intent is SameStoryIntent.CONTINUATION
    }

    continuation_edges: set[tuple[int, int]] = set()
    for assertion in assertions:
        if (
            assertion.source_id not in catalogue_ids
            or assertion.target_id not in catalogue_ids
            or assertion.same_story_intent is not SameStoryIntent.CONTINUATION
        ):
            continue
        pair = (assertion.source_id, assertion.target_id)
        # A curated continuation fixes the direction for both views of this pair.
        if frozenset(pair) in manual_undirected_continuations:
            if pair in manual_direct_continuations:
                continuation_edges.add(pair)
            continue
        if assertion.relation_type in {RelationType.PREQUEL, RelationType.PARENT_STORY, RelationType.FULL_STORY}:
            continuation_edges.add((assertion.target_id, assertion.source_id))
        else:
            continuation_edges.add((assertion.source_id, assertion.target_id))

    reverse_adjacency: dict[int, set[int]] = {}
    for source_id, target_id in continuation_edges:
        reverse_adjacency.setdefault(target_id, set()).add(source_id)

    roots_cache: dict[int, frozenset[int]] = {}

    def get_ancestor_roots(node: int) -> frozenset[int]:
        cached = roots_cache.get(node)
        if cached is not None:
            return cached
        if not reverse_adjacency.get(node):
            root_ids = frozenset((node,))
            roots_cache[node] = root_ids
            return root_ids
        ancestor_ids: set[int] = set()
        queue = deque((node,))
        visited = {node}
        while queue:
            current_id = queue.popleft()
            for parent in reverse_adjacency.get(current_id, ()):
                if parent not in visited:
                    visited.add(parent)
                    ancestor_ids.add(parent)
                    queue.append(parent)
        root_ids = frozenset(ancestor_id for ancestor_id in ancestor_ids if not reverse_adjacency.get(ancestor_id))
        roots_cache[node] = root_ids
        return root_ids

    # Media type preference order: TV (0) > ONA (1) > Movie (2) > other (3)
    type_priority = {'tv': 0, 'ona': 1, 'movie': 2}

    def root_sort_key(node_id: int) -> tuple[int, int]:
        media_type = (node_by_id[node_id].media_type or '').casefold() if node_by_id and node_id in node_by_id else ''
        media_type_priority = type_priority.get(media_type, 3)
        return media_type_priority, node_id

    entrypoint_by_id: dict[int, int] = {}
    members_by_entrypoint: dict[int, set[int]] = {}
    cycle_entrypoint_cache: dict[int, int] = {}
    for anime_id in sorted(catalogue_ids):
        roots = get_ancestor_roots(anime_id)
        if len(roots) == 1:
            entrypoint_id = next(iter(roots))
        elif len(roots) > 1:
            entrypoint_id = min(roots, key=root_sort_key)
        else:
            entrypoint_id = _resolve_cycle_entrypoint(
                anime_id,
                reverse_adjacency,
                root_sort_key,
                cycle_entrypoint_cache,
            )
        entrypoint_by_id[anime_id] = entrypoint_id
        members_by_entrypoint.setdefault(entrypoint_id, set()).add(anime_id)

    members_by_id: dict[int, frozenset[int]] = {
        entrypoint_id: frozenset(members) for entrypoint_id, members in members_by_entrypoint.items()
    }
    return entrypoint_by_id, members_by_id
