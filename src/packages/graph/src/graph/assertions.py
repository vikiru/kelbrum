"""Edge assertion and manual-policy derivation for the relationship graph."""

from collections.abc import Mapping, Sequence

from graph.contracts import (
    EdgeAssertion,
    IdentityIntent,
    ManualEdgePolicy,
    RelationMap,
    RelationType,
    SameStoryIntent,
    TraversalMode,
)
from graph.policies import MANUAL_RELATION

RELATIONSHIP_POLICY_VERSION = 'same-story-identity-v1'


def validate_manual_policies(
    policies: Sequence[ManualEdgePolicy], relations: RelationMap
) -> dict[frozenset[int], ManualEdgePolicy]:
    """Validate that each manual policy is unique and backed by a raw manual edge."""
    typed: dict[frozenset[int], ManualEdgePolicy] = {}
    for policy in policies:
        key = frozenset((policy.source_id, policy.target_id))
        if key in typed:
            raise ValueError(f'duplicate typed manual edge: {sorted(key)}')
        if not _has_manual_edge(relations, policy.source_id, policy.target_id):
            raise ValueError(f'typed manual policy has no raw manual edge: {sorted(key)}')
        typed[key] = policy
    return typed


def _has_manual_edge(relations: RelationMap, source_id: int, target_id: int) -> bool:
    return any(
        relation.target_id == target_id and relation.relation is MANUAL_RELATION
        for relation in relations.get(source_id, ())
    ) or any(
        relation.target_id == source_id and relation.relation is MANUAL_RELATION
        for relation in relations.get(target_id, ())
    )


def build_assertions(
    relations: RelationMap,
    manual_policies: Mapping[frozenset[int], ManualEdgePolicy],
    overrides: Mapping[tuple[int, int, RelationType], SameStoryIntent],
) -> tuple[EdgeAssertion, ...]:
    """Derive typed edge assertions from raw relations, manual policies, and explicit overrides."""
    assertions: list[EdgeAssertion] = []
    for source_id, edges in sorted(relations.items()):
        for relation in sorted(edges, key=lambda edge: (edge.target_id, edge.relation.value)):
            pair = frozenset((source_id, relation.target_id))
            policy = manual_policies.get(pair) if relation.relation is MANUAL_RELATION else None
            override_intent = overrides.get((source_id, relation.target_id, relation.relation))
            if override_intent is not None:
                intent = override_intent
            elif policy is not None:
                intent = policy.same_story_intent
            else:
                intent = _default_intent(relation.relation)
            traversal = (
                policy.traversal_mode if policy and policy.traversal_mode is not None else _traversal_mode(intent)
            )
            rationale = policy.rationale if policy else _default_rationale(relation.relation, intent)
            provenance = (
                policy.provenance
                if policy
                else (
                    'manual-registry-untyped' if relation.relation is MANUAL_RELATION else 'catalogue-relationship-feed'
                )
            )
            assertions.append(
                EdgeAssertion(
                    source_id,
                    relation.target_id,
                    relation.relation,
                    provenance,
                    f'{source_id}:{relation.relation.value}:{relation.target_id}',
                    policy.identity_intent if policy else IdentityIntent.DISTINCT,
                    intent,
                    traversal,
                    rationale,
                    RELATIONSHIP_POLICY_VERSION,
                )
            )
    return tuple(assertions)


def _default_intent(relation: RelationType) -> SameStoryIntent:
    if relation in {RelationType.SEQUEL, RelationType.PREQUEL}:
        return SameStoryIntent.CONTINUATION
    if relation in {RelationType.SUMMARY, RelationType.FULL_STORY}:
        return SameStoryIntent.SAME_STORY_LINK
    if relation in {RelationType.PARENT_STORY, RelationType.SIDE_STORY, RelationType.SPIN_OFF}:
        return SameStoryIntent.FRANCHISE_ONLY
    if relation is RelationType.MANUAL:
        return SameStoryIntent.NEEDS_REVIEW
    return SameStoryIntent.NEEDS_REVIEW


def _traversal_mode(intent: SameStoryIntent) -> TraversalMode:
    if intent is SameStoryIntent.CONTINUATION:
        return TraversalMode.TRANSITIVE
    if intent in {SameStoryIntent.SAME_STORY_LINK, SameStoryIntent.PAIRWISE_EXCLUSION}:
        return TraversalMode.ENDPOINT_ONLY
    return TraversalMode.NONE


def _default_rationale(relation: RelationType, intent: SameStoryIntent) -> str:
    if intent is SameStoryIntent.CONTINUATION:
        return f'{relation.value} defaults to continuing-story traversal.'
    if intent is SameStoryIntent.FRANCHISE_ONLY:
        return f'{relation.value} provides context without same-story exclusion.'
    if relation is RelationType.MANUAL:
        return 'Untyped manual relationship requires review and does not exclude.'
    return f'{relation.value} requires an explicit reviewed same-story override.'
