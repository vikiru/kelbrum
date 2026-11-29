"""Typed subsumption DAG mapping fine-grained leaf concepts to their hypernyms.

This module provides pure, deterministic lookups for two distinct jobs:
- Job A (Parent/Child): deduplicate within-layer ancestors (`prune_within_layer_*`) for per-block
  similarity scoring, and identify cross-layer hypernyms (`ALL_ANCESTOR_TOKEN_KEYS`) for
  thematic-leaf corroboration (`filter_thematic_leaf_tokens`).
- Job B (Sibling): award bounded transfer mass across distinct leaf concepts (`SIBLING_CLUSTERS`
  and `SIBLING_EDGES`). Zero hypernyms may appear in sibling tables.
"""

from collections.abc import Iterable, Iterator, Mapping
from functools import lru_cache
from typing import Final, override

from anime_catalogue.subsumption_data import (
    _SUBSUMPTION_EDGES as _SUBSUMPTION_EDGES,
)
from anime_catalogue.subsumption_data import (
    SIBLING_CLUSTERS as SIBLING_CLUSTERS,
)
from anime_catalogue.subsumption_data import (
    SIBLING_EDGES as SIBLING_EDGES,
)
from anime_catalogue.subsumption_data import (
    SiblingCluster as SiblingCluster,
)
from anime_catalogue.subsumption_data import (
    SiblingEdge as SiblingEdge,
)
from anime_catalogue.subsumption_data import (
    SubsumptionEdge as SubsumptionEdge,
)
from anime_catalogue.subsumption_data import (
    TaxonomyToken as TaxonomyToken,
)
from anime_catalogue.subsumption_data import (
    TokenKey as TokenKey,
)
from anime_catalogue.tags import (
    NARRATIVE_POLICY_TAGS,
    PERSONA_RELATIONSHIP_TAGS,
    SETTING_WORLD_TAGS,
    Tag,
)
from anime_catalogue.taxonomy import Genre, Theme, safe_parse_theme


def _token_key(token: TaxonomyToken) -> TokenKey:
    return (type(token), token)


class _TokenLookup[V](Mapping[TaxonomyToken, V]):
    """Read-only token mapping keyed by (type(token), token) to prevent StrEnum collisions."""

    __slots__ = ('_by_key',)

    def __init__(self, by_key: Mapping[TokenKey, V]) -> None:
        self._by_key = dict(by_key)

    @override
    def __getitem__(self, key: TaxonomyToken) -> V:
        return self._by_key[_token_key(key)]

    @override
    def __iter__(self) -> Iterator[TaxonomyToken]:
        return (token for _token_type, token in self._by_key)

    @override
    def __len__(self) -> int:
        return len(self._by_key)

    @override
    def __contains__(self, key: object) -> bool:
        if not isinstance(key, (Genre, Theme, Tag)):
            return False
        return _token_key(key) in self._by_key


def _build_direct_parents_by_key() -> dict[TokenKey, set[TokenKey]]:
    direct_parents: dict[TokenKey, set[TokenKey]] = {}
    for edge in _SUBSUMPTION_EDGES:
        direct_parents.setdefault(_token_key(edge.child), set()).add(_token_key(edge.parent))
    return direct_parents


def _build_ancestors_by_key(
    direct_parents: Mapping[TokenKey, set[TokenKey]],
) -> dict[TokenKey, frozenset[TokenKey]]:
    """Build memoized transitive ancestor key sets for every child token in the DAG."""
    ancestors_lookup: dict[TokenKey, frozenset[TokenKey]] = {}
    visiting: set[TokenKey] = set()

    def _resolve(key: TokenKey) -> frozenset[TokenKey]:
        cached = ancestors_lookup.get(key)
        if cached is not None:
            return cached
        if key in visiting:
            raise ValueError(f'Cycle detected in subsumption DAG involving {key}')
        visiting.add(key)
        resolved: set[TokenKey] = set()
        for parent_key in direct_parents.get(key, ()):
            resolved.add(parent_key)
            resolved.update(_resolve(parent_key))
        visiting.remove(key)
        result = frozenset(resolved)
        ancestors_lookup[key] = result
        return result

    for child_key in direct_parents:
        _resolve(child_key)
    return {key: ancestors for key, ancestors in ancestors_lookup.items() if ancestors}


_DIRECT_PARENTS_BY_KEY: Final[dict[TokenKey, set[TokenKey]]] = _build_direct_parents_by_key()
_ANCESTORS_BY_KEY: Final[dict[TokenKey, frozenset[TokenKey]]] = _build_ancestors_by_key(_DIRECT_PARENTS_BY_KEY)

ANCESTORS_BY_TOKEN: Final[Mapping[TaxonomyToken, frozenset[TaxonomyToken]]] = _TokenLookup(
    {key: frozenset(token for _token_type, token in ancestor_keys) for key, ancestor_keys in _ANCESTORS_BY_KEY.items()}
)
ALL_ANCESTOR_TOKEN_KEYS: Final[frozenset[TokenKey]] = frozenset(
    ancestor_key for ancestor_keys in _ANCESTORS_BY_KEY.values() for ancestor_key in ancestor_keys
)
ALL_ANCESTOR_TOKENS: Final[frozenset[TaxonomyToken]] = frozenset(
    token for _token_type, token in ALL_ANCESTOR_TOKEN_KEYS
)

# Within-layer ancestor maps (Tag -> Tag, Theme -> Theme) used to eliminate per-block double-counting
# without emptying cross-layer theme/genre blocks.
_WITHIN_LAYER_ANCESTORS_BY_KEY: Final[dict[TokenKey, frozenset[TokenKey]]] = {
    key: frozenset(anc for anc in ancestor_keys if anc[0] is key[0])
    for key, ancestor_keys in _ANCESTORS_BY_KEY.items()
    if any(anc[0] is key[0] for anc in ancestor_keys)
}
_WITHIN_LAYER_TAG_ANCESTORS: Final[dict[str, frozenset[str]]] = {
    key[1].value: frozenset(anc[1].value for anc in ancs)
    for key, ancs in _WITHIN_LAYER_ANCESTORS_BY_KEY.items()
    if key[0] is Tag
}
_WITHIN_LAYER_THEME_ANCESTORS: Final[dict[Theme, frozenset[Theme]]] = {
    key[1]: frozenset(anc[1] for anc in ancs if isinstance(anc[1], Theme))
    for key, ancs in _WITHIN_LAYER_ANCESTORS_BY_KEY.items()
    if key[0] is Theme and isinstance(key[1], Theme)
}

# Orthogonal setting, cast/relationship, and delivery-form tokens excluded from thematic leaf checks.
NON_THEMATIC_ORTHOGONAL_TAGS: Final[frozenset[Tag | Theme]] = frozenset(
    SETTING_WORLD_TAGS | PERSONA_RELATIONSHIP_TAGS | NARRATIVE_POLICY_TAGS | {Theme.ADULT_CAST}
)
_NON_THEMATIC_ORTHOGONAL_KEYS: Final[frozenset[TokenKey]] = frozenset(
    _token_key(token) for token in NON_THEMATIC_ORTHOGONAL_TAGS
)


def is_ancestor_token(token: TaxonomyToken) -> bool:
    """Return whether ``token`` is a hypernym ancestor without StrEnum cross-layer collisions."""
    return _token_key(token) in ALL_ANCESTOR_TOKEN_KEYS


def filter_thematic_leaf_tokens(tokens: Iterable[TaxonomyToken]) -> frozenset[TaxonomyToken]:
    """Return thematic leaf tokens excluding orthogonal tags and ancestors subsumed by a present descendant."""
    token_list = tuple(tokens)
    present_keys = frozenset(_token_key(token) for token in token_list)
    subsumed_keys = frozenset().union(*(_ANCESTORS_BY_KEY.get(key, frozenset()) for key in present_keys))
    return frozenset(
        token
        for token in token_list
        if _token_key(token) not in _NON_THEMATIC_ORTHOGONAL_KEYS and _token_key(token) not in subsumed_keys
    )


@lru_cache(maxsize=8192)
def _prune_ancestor_frozenset(token_keys: frozenset[TokenKey]) -> frozenset[TaxonomyToken]:
    subsumed_keys = frozenset().union(*(_ANCESTORS_BY_KEY.get(key, frozenset()) for key in token_keys))
    return frozenset(key[1] for key in token_keys if key not in subsumed_keys)


def prune_ancestor_tokens(tokens: Iterable[TaxonomyToken]) -> frozenset[TaxonomyToken]:
    """Prune any hypernym ancestor (within or across layers) subsumed by a descendant.

    Example:
        {Tag.BASEBALL, Theme.TEAM_SPORTS, Genre.SPORTS} -> {Tag.BASEBALL}
    """
    token_keys = frozenset(_token_key(token) for token in tokens)
    return _prune_ancestor_frozenset(token_keys)


@lru_cache(maxsize=8192)
def _prune_within_layer_frozenset(token_keys: frozenset[TokenKey]) -> frozenset[TaxonomyToken]:
    subsumed_keys = frozenset().union(*(_WITHIN_LAYER_ANCESTORS_BY_KEY.get(key, frozenset()) for key in token_keys))
    return frozenset(key[1] for key in token_keys if key not in subsumed_keys)


def prune_within_layer_ancestors(tokens: Iterable[TaxonomyToken]) -> frozenset[TaxonomyToken]:
    """Prune only same-layer ancestors (`Tag -> Tag`, `Theme -> Theme`) to prevent block double-counting."""
    token_keys = frozenset(_token_key(token) for token in tokens)
    return _prune_within_layer_frozenset(token_keys)


def prune_within_layer_tag_ids(tag_ids: Iterable[str]) -> tuple[str, ...]:
    """Prune same-layer ancestor tag IDs while preserving order and unrecognized tags."""
    ordered = tuple(tag_ids)
    if len(ordered) <= 1 or not _WITHIN_LAYER_TAG_ANCESTORS:
        return ordered
    subsumed: set[str] = set()
    for tag_id in ordered:
        ancestors = _WITHIN_LAYER_TAG_ANCESTORS.get(tag_id)
        if ancestors:
            subsumed.update(ancestors)
    if not subsumed:
        return ordered
    return tuple(tag_id for tag_id in ordered if tag_id not in subsumed)


def prune_within_layer_theme_labels(theme_labels: Iterable[str]) -> tuple[str, ...]:
    """Prune same-layer ancestor theme labels while preserving order and unrecognized labels."""
    ordered = tuple(theme_labels)
    if len(ordered) <= 1 or not _WITHIN_LAYER_THEME_ANCESTORS:
        return ordered
    subsumed: set[Theme] = set()
    parsed_labels: list[tuple[str, Theme | None]] = []
    for label in ordered:
        parsed = safe_parse_theme(label)
        parsed_labels.append((label, parsed))
        if parsed is not None:
            ancestors = _WITHIN_LAYER_THEME_ANCESTORS.get(parsed)
            if ancestors:
                subsumed.update(ancestors)
    if not subsumed:
        return ordered
    return tuple(label for label, parsed in parsed_labels if parsed is None or parsed not in subsumed)


def _build_sibling_tables() -> tuple[dict[TokenKey, dict[TokenKey, str]], dict[TokenKey, dict[TokenKey, float]]]:
    cluster_table: dict[TokenKey, dict[TokenKey, str]] = {}
    transfer_table: dict[TokenKey, dict[TokenKey, float]] = {}

    def _record_pair(key_a: TokenKey, key_b: TokenKey, name: str, transfer: float) -> None:
        if key_a == key_b:
            return
        if transfer > transfer_table.get(key_a, {}).get(key_b, 0.0):
            cluster_table.setdefault(key_a, {})[key_b] = name
            cluster_table.setdefault(key_b, {})[key_a] = name
            transfer_table.setdefault(key_a, {})[key_b] = transfer
            transfer_table.setdefault(key_b, {})[key_a] = transfer

    for cluster in SIBLING_CLUSTERS:
        member_keys = tuple(
            sorted((_token_key(member) for member in cluster.members), key=lambda key: (key[0].__name__, key[1].value))
        )
        for index, key_a in enumerate(member_keys):
            for key_b in member_keys[index + 1 :]:
                _record_pair(key_a, key_b, cluster.name, cluster.transfer)

    for edge in SIBLING_EDGES:
        _record_pair(_token_key(edge.left), _token_key(edge.right), edge.name, edge.transfer)

    return cluster_table, transfer_table


_SIBLING_CLUSTERS_BY_KEY, _SIBLING_TRANSFERS_BY_KEY = _build_sibling_tables()
SIBLINGS_BY_TOKEN: Final[Mapping[TaxonomyToken, Mapping[TaxonomyToken, str]]] = _TokenLookup(
    {key: _TokenLookup(siblings) for key, siblings in _SIBLING_CLUSTERS_BY_KEY.items()}
)


def get_sibling_transfer(token_a: TaxonomyToken, token_b: TaxonomyToken) -> float:
    """Return the curated sibling transfer weight between two distinct tokens, or 0.0."""
    key_a = _token_key(token_a)
    key_b = _token_key(token_b)
    if key_a == key_b:
        return 0.0
    transfers = _SIBLING_TRANSFERS_BY_KEY.get(key_a)
    return transfers.get(key_b, 0.0) if transfers is not None else 0.0


def compute_sibling_hypernym(token_a: TaxonomyToken, token_b: TaxonomyToken) -> str | None:
    """Return the shared sibling cluster name if two distinct tokens are curated siblings, else None."""
    key_a = _token_key(token_a)
    key_b = _token_key(token_b)
    if key_a == key_b:
        return None
    token_siblings = _SIBLING_CLUSTERS_BY_KEY.get(key_a)
    return token_siblings.get(key_b) if token_siblings is not None else None
