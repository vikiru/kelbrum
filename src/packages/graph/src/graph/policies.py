"""Relationship policy constants."""

from graph.contracts import RelationType

MANUAL_RELATION = RelationType.MANUAL

# Character appearances and 'Other' can bridge independent franchises via crossovers.
FRANCHISE_RELATIONS = frozenset(RelationType) - {
    RelationType.CHARACTER,
    RelationType.OTHER,
}
