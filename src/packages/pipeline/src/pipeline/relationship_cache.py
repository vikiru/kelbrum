"""Load, validate, and persist the catalogue relationship graph."""

from collections.abc import Mapping, Sequence
from pathlib import Path

import msgspec

from config import LogEvent, bind_logger, derive_payload_identity, derive_stage_identity, emit_event
from fetch.contracts import TenraiAnimeEntry
from graph import (
    IDENTITY_EQUIVALENCE_REGISTRY,
    SAME_STORY_EDGE_OVERRIDES,
    EdgeAssertion,
    GraphNode,
    GraphRelation,
    IdentityEquivalenceAssertion,
    RelationshipIndex,
    build_relationship_index,
    get_manual_relationships,
    get_typed_manual_edge_policies,
    load_manual_relationships,
    manual_relationships_csv_hash,
    manual_relationships_to_dict,
    manual_relationships_to_policies,
)
from pipeline.relation_evidence import RelationEvidenceAudit, normalize_relation_evidence
from storage.errors import StorageError
from storage.hashing import sha256_file
from storage.json_io import read_json
from storage.msgpack_io import read_msgpack, write_msgpack

RELATIONSHIP_POLICY_DESCRIPTOR = {
    'recommendation_identity': 'explicit-reviewed-equivalence-only',
    'story_line': 'directed-continuation-root-entrypoint',
    'same_story': 'typed-continuation-transitive-pairwise-endpoint',
    'franchise': 'catalogue-context-connectivity-character-excluded',
    'manual_relations': 'csv-curated-relations-preserve-source-type',
    'max_depth': None,
}


class _ExclusionPathEntry(msgspec.Struct, frozen=True):
    source_id: int
    target_id: int
    edges: tuple[EdgeAssertion, ...]


class CachedRelationshipGraph(msgspec.Struct, frozen=True, forbid_unknown_fields=True):
    """Typed MessagePack cache contract for a built relationship graph."""

    anime_ids: tuple[int, ...]
    source_sha256: str
    build_identity: str
    recommendation_entity_by_id: dict[int, int]
    recommendation_members_by_id: dict[int, frozenset[int]]
    story_line_entrypoint_by_id: dict[int, int]
    story_line_members_by_id: dict[int, frozenset[int]]
    exclusions_by_id: dict[int, frozenset[int]]
    exclusion_paths_by_pair: tuple[_ExclusionPathEntry, ...]
    edge_assertions: tuple[EdgeAssertion, ...]
    identity_assertions: tuple[IdentityEquivalenceAssertion, ...]
    franchise_by_id: dict[int, frozenset[int]]
    franchise_id_by_id: dict[int, int]
    franchise_storylines_by_id: dict[int, tuple[tuple[int, ...], ...]]
    media_type_by_id: dict[int, str | None]
    relations_by_id: dict[int, tuple[GraphRelation, ...]]
    raw_relationship_version: str
    identity_policy_version: str
    same_story_policy_version: str
    franchise_policy_version: str
    evidence_audit: RelationEvidenceAudit


log = bind_logger(package='pipeline', stage='relationship-graph')


class RelationshipGraphArtifacts(msgspec.Struct, frozen=True):
    """Relationship index produced for downstream recommendation construction."""

    index: RelationshipIndex
    evidence_audit: RelationEvidenceAudit = msgspec.field(default_factory=lambda: RelationEvidenceAudit(0, 0))


def load_or_build_relationship_graph(
    full_artifact: Path,
    graph_path: Path,
    anime_ids: Sequence[int],
    anime_types: Mapping[int, str | None],
    run_id: str = '-',
) -> RelationshipGraphArtifacts:
    """Reuse a valid graph cache or build and persist the current graph identity."""
    ordered_ids = tuple(anime_ids)
    cached = _load_graph_cache(graph_path, ordered_ids, full_artifact, anime_types)
    if cached is None:
        entries = read_json(full_artifact, list[TenraiAnimeEntry])
        evidence = normalize_relation_evidence(entries, set(ordered_ids))
        relations = evidence.relations
        emit_event(
            log,
            LogEvent(
                event_name='cache.decision',
                package='pipeline',
                stage='relationship-graph',
                run_id=run_id,
                cache_decision='rebuilt',
                cache_reason='missing-or-invalid',
                row_count=len(ordered_ids),
            ),
        )
        log.info('Building the relationship graph for {:,} records.', len(ordered_ids))
        nodes = tuple(GraphNode(anime_id, anime_types.get(anime_id)) for anime_id in ordered_ids)
        manual_rows = load_manual_relationships()
        manual_policies = manual_relationships_to_policies(manual_rows)
        manual_dict = manual_relationships_to_dict(manual_rows)
        graph = build_relationship_index(
            nodes,
            relations,
            manual_relationships=manual_dict or get_manual_relationships(),
            manual_edge_policies=manual_policies or get_typed_manual_edge_policies(),
            edge_overrides=SAME_STORY_EDGE_OVERRIDES,
            raw_relationship_version=sha256_file(full_artifact),
        )
        _write_graph_cache(graph_path, graph, ordered_ids, full_artifact, anime_types, evidence.audit)

        evidence_audit = evidence.audit
    else:
        graph, evidence_audit = cached
        emit_event(
            log,
            LogEvent(
                event_name='cache.decision',
                package='pipeline',
                stage='relationship-graph',
                run_id=run_id,
                cache_decision='reused',
                cache_reason='identity-and-alignment-match',
                row_count=len(ordered_ids),
            ),
        )
        log.info('Reusing the cached relationship graph for {:,} records.', len(ordered_ids))
    return RelationshipGraphArtifacts(graph, evidence_audit)


def _load_graph_cache(
    path: Path, anime_ids: Sequence[int], source_path: Path, anime_types: Mapping[int, str | None]
) -> tuple[RelationshipIndex, RelationEvidenceAudit] | None:
    """Load a typed MessagePack graph cache only when its source, identity, and IDs still match."""
    if not path.is_file():
        return None
    try:
        cached = read_msgpack(path, CachedRelationshipGraph)
        source_sha256 = sha256_file(source_path)
        expected_identity = _graph_build_identity(anime_ids, source_sha256, anime_types)
    except (StorageError, TypeError, ValueError, msgspec.MsgspecError) as error:
        log.debug('Relationship graph cache at {} could not be loaded ({}); rebuilding.', path, error)
        return None
    if (
        cached.anime_ids != tuple(anime_ids)
        or cached.source_sha256 != source_sha256
        or cached.build_identity != expected_identity
    ):
        log.debug('Relationship graph cache at {} is stale (identity or source changed); rebuilding.', path)
        return None
    graph = RelationshipIndex(
        recommendation_entity_by_id=cached.recommendation_entity_by_id,
        recommendation_members_by_id=cached.recommendation_members_by_id,
        exclusions_by_id=cached.exclusions_by_id,
        exclusion_paths_by_pair={
            (entry.source_id, entry.target_id): entry.edges for entry in cached.exclusion_paths_by_pair
        },
        story_line_entrypoint_by_id=cached.story_line_entrypoint_by_id,
        story_line_members_by_id=cached.story_line_members_by_id,
        relations_by_id=cached.relations_by_id,
        edge_assertions=cached.edge_assertions,
        identity_assertions=cached.identity_assertions,
        franchise_by_id=cached.franchise_by_id,
        franchise_id_by_id=cached.franchise_id_by_id,
        franchise_storylines_by_id=cached.franchise_storylines_by_id,
        media_type_by_id=cached.media_type_by_id,
        raw_relationship_version=cached.raw_relationship_version,
        identity_policy_version=cached.identity_policy_version,
        same_story_policy_version=cached.same_story_policy_version,
        franchise_policy_version=cached.franchise_policy_version,
    )
    return graph, cached.evidence_audit


def _write_graph_cache(
    path: Path,
    graph: RelationshipIndex,
    anime_ids: Sequence[int],
    source_path: Path,
    anime_types: Mapping[int, str | None],
    evidence_audit: RelationEvidenceAudit,
) -> None:
    """Persist the typed graph cache as MessagePack."""
    source_sha256 = sha256_file(source_path)
    write_msgpack(
        path,
        CachedRelationshipGraph(
            anime_ids=tuple(anime_ids),
            source_sha256=source_sha256,
            build_identity=_graph_build_identity(anime_ids, source_sha256, anime_types),
            recommendation_entity_by_id=dict(graph.recommendation_entity_by_id),
            recommendation_members_by_id=dict(graph.recommendation_members_by_id),
            story_line_entrypoint_by_id=dict(graph.story_line_entrypoint_by_id),
            story_line_members_by_id=dict(graph.story_line_members_by_id),
            exclusions_by_id=dict(graph.exclusions_by_id),
            exclusion_paths_by_pair=tuple(
                _ExclusionPathEntry(source_id, target_id, edges)
                for (source_id, target_id), edges in sorted(graph.exclusion_paths_by_pair.items())
            ),
            edge_assertions=graph.edge_assertions,
            identity_assertions=graph.identity_assertions,
            franchise_by_id=dict(graph.franchise_by_id),
            franchise_id_by_id=dict(graph.franchise_id_by_id),
            franchise_storylines_by_id=dict(graph.franchise_storylines_by_id),
            media_type_by_id=dict(graph.media_type_by_id),
            relations_by_id={key: tuple(values) for key, values in graph.relations_by_id.items()},
            raw_relationship_version=graph.raw_relationship_version,
            identity_policy_version=graph.identity_policy_version,
            same_story_policy_version=graph.same_story_policy_version,
            franchise_policy_version=graph.franchise_policy_version,
            evidence_audit=evidence_audit,
        ),
    )


def _graph_build_identity(anime_ids: Sequence[int], source_identity: str, anime_types: Mapping[int, str | None]) -> str:
    """Build the deterministic identity for one relationship-graph artifact."""
    return derive_stage_identity(
        'relationship-graph',
        source_identity=source_identity,
        ordered_ids=tuple(anime_ids),
        configuration_identity=derive_payload_identity(
            tuple((anime_id, anime_types.get(anime_id)) for anime_id in anime_ids)
        ),
        policy_identity=derive_payload_identity(RELATIONSHIP_POLICY_DESCRIPTOR),
        registry_identity=derive_payload_identity(
            {
                'manual_relationships_csv_hash': manual_relationships_csv_hash(),
                'manual_relationships': sorted(
                    (source, sorted(targets)) for source, targets in get_manual_relationships().items()
                ),
                'typed_manual_policies': [msgspec.to_builtins(item) for item in get_typed_manual_edge_policies()],
                'identity_equivalences': [msgspec.to_builtins(item) for item in IDENTITY_EQUIVALENCE_REGISTRY],
                'same_story_edge_overrides': sorted(
                    (source, target, relation.value, intent.value)
                    for (source, target, relation), intent in SAME_STORY_EDGE_OVERRIDES.items()
                ),
            }
        ),
        producer_identity='pipeline.relationship_cache',
    )
