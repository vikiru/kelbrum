"""Tests for taxonomy subsumption DAG (Job A) and explicit sibling clusters (Job B)."""

from anime_catalogue.subsumption import (
    _DIRECT_PARENTS_BY_KEY,
    _SUBSUMPTION_EDGES,
    ANCESTORS_BY_TOKEN,
    SIBLING_CLUSTERS,
    SIBLING_EDGES,
    SIBLINGS_BY_TOKEN,
    compute_sibling_hypernym,
    filter_thematic_leaf_tokens,
    get_sibling_transfer,
    is_ancestor_token,
    prune_ancestor_tokens,
    prune_within_layer_ancestors,
    prune_within_layer_tag_ids,
    prune_within_layer_theme_labels,
)
from anime_catalogue.tags import Tag
from anime_catalogue.taxonomy import Genre, Theme


def test_ancestor_lookup_contains_transitive_parents() -> None:
    baseball_ancestors = ANCESTORS_BY_TOKEN.get(Tag.BASEBALL, frozenset())
    assert Theme.TEAM_SPORTS in baseball_ancestors
    assert Genre.SPORTS in baseball_ancestors


def test_prune_ancestor_tokens_removes_redundant_hypernyms() -> None:
    tokens = {Tag.BASEBALL, Theme.TEAM_SPORTS, Genre.SPORTS}
    assert prune_ancestor_tokens(tokens) == {Tag.BASEBALL}


def test_prune_ancestor_tokens_deduplicates_cross_layer_pairs() -> None:
    assert prune_ancestor_tokens({Theme.ADULT_CAST, Tag.ADULT_PROTAGONIST}) == {Tag.ADULT_PROTAGONIST}
    assert prune_ancestor_tokens({Theme.SPACE, Tag.OUTER_SPACE}) == {Tag.OUTER_SPACE}
    assert prune_ancestor_tokens({Genre.SUSPENSE, Tag.THRILLER}) == {Tag.THRILLER}
    assert prune_ancestor_tokens({Genre.SUPERNATURAL, Tag.YOKAI}) == {Tag.YOKAI}


def test_pruned_false_edges_are_not_ancestors() -> None:
    assert Genre.HORROR not in ANCESTORS_BY_TOKEN.get(Theme.GORE, frozenset())
    assert Theme.SURVIVAL not in ANCESTORS_BY_TOKEN.get(Tag.POST_APOCALYPTIC, frozenset())
    assert Genre.ACTION not in ANCESTORS_BY_TOKEN.get(Tag.ANTIHERO, frozenset())
    assert Theme.MYTHOLOGY not in ANCESTORS_BY_TOKEN.get(Tag.DRAGONS, frozenset())
    assert Theme.REINCARNATION not in ANCESTORS_BY_TOKEN.get(Tag.REGRESSION, frozenset())
    assert Theme.TIME_TRAVEL in ANCESTORS_BY_TOKEN.get(Tag.REGRESSION, frozenset())


def test_prune_ancestor_tokens_preserves_orthogonal_tokens() -> None:
    tokens = {Tag.BASEBALL, Genre.ROMANCE}
    assert prune_ancestor_tokens(tokens) == {Tag.BASEBALL, Genre.ROMANCE}


def test_prune_within_layer_ancestors_preserves_cross_layer_tokens() -> None:
    tokens = {Tag.BAKING, Tag.COOKING, Genre.GOURMET}
    assert prune_within_layer_ancestors(tokens) == {Tag.BAKING, Genre.GOURMET}
    assert prune_within_layer_ancestors({Tag.BASEBALL, Theme.TEAM_SPORTS, Genre.SPORTS}) == {
        Tag.BASEBALL,
        Theme.TEAM_SPORTS,
        Genre.SPORTS,
    }


def test_prune_within_layer_string_helpers() -> None:
    assert prune_within_layer_tag_ids(('cooking', 'baking', 'unknown_tag')) == ('baking', 'unknown_tag')
    assert prune_within_layer_tag_ids(('crime', 'investigation', 'murder_mystery')) == ('murder_mystery',)
    assert prune_within_layer_theme_labels(('Music', 'Idols (Female)')) == ('Idols (Female)',)


def test_sibling_clusters_connect_tight_siblings_without_cross_bleed() -> None:
    assert compute_sibling_hypernym(Tag.BASEBALL, Tag.VOLLEYBALL) == 'team_ball_sports'
    assert get_sibling_transfer(Tag.BASEBALL, Tag.VOLLEYBALL) == 0.55
    assert get_sibling_transfer(Tag.BASEBALL, Tag.BOXING) == 0.0
    assert get_sibling_transfer(Tag.YOKAI, Tag.GHOSTS) == 0.55
    assert get_sibling_transfer(Tag.YOKAI, Tag.ANGELS) == 0.0
    assert get_sibling_transfer(Tag.VIRTUAL_REALITY, Tag.AUGMENTED_REALITY) == 0.55
    assert get_sibling_transfer(Tag.BASEBALL, Theme.GORE) == 0.0
    assert SIBLINGS_BY_TOKEN[Tag.BASEBALL][Tag.VOLLEYBALL] == 'team_ball_sports'


def test_cross_enum_tokens_do_not_collide_in_subsumption_lookups() -> None:
    assert ANCESTORS_BY_TOKEN.get(Genre.GOURMET) is None
    assert Genre.GOURMET not in prune_ancestor_tokens((Genre.GOURMET, Tag.COOKING))
    assert compute_sibling_hypernym(Genre.GOURMET, Tag.COOKING) is None


def test_no_hypernyms_in_sibling_clusters_or_edges() -> None:
    for cluster in SIBLING_CLUSTERS:
        for member in cluster.members:
            assert not is_ancestor_token(member), f'Hypernym {member!r} found in SiblingCluster {cluster.name!r}'
    for edge in SIBLING_EDGES:
        assert not is_ancestor_token(edge.left), f'Hypernym {edge.left!r} found in SiblingEdge {edge.name!r}'
        assert not is_ancestor_token(edge.right), f'Hypernym {edge.right!r} found in SiblingEdge {edge.name!r}'


def test_no_duplicate_or_transitively_redundant_subsumption_edges() -> None:
    seen: set[tuple[type, object, type, object]] = set()
    for edge in _SUBSUMPTION_EDGES:
        sig = (type(edge.child), edge.child, type(edge.parent), edge.parent)
        assert sig not in seen, f'Duplicate edge: {edge}'
        seen.add(sig)

        # Ensure edge.parent is not already reachable from edge.child via another direct parent.
        child_key = (type(edge.child), edge.child)
        parent_key = (type(edge.parent), edge.parent)
        other_parents = _DIRECT_PARENTS_BY_KEY[child_key] - {parent_key}
        for other in other_parents:
            other_ancestors = ANCESTORS_BY_TOKEN.get(other[1], frozenset())
            assert parent_key[1] not in other_ancestors or not any(
                type(a) is parent_key[0] and a == parent_key[1] for a in other_ancestors
            ), f'Transitively redundant edge: {edge.child!r} -> {edge.parent!r} (via {other[1]!r})'


def test_filter_thematic_leaf_tokens_preserves_standalone_parent_tags() -> None:
    standalone = filter_thematic_leaf_tokens((Tag.MIND_GAMES, Tag.POLITICAL))
    assert standalone == frozenset({Tag.MIND_GAMES, Tag.POLITICAL})

    with_descendant = filter_thematic_leaf_tokens((Tag.MIND_GAMES, Tag.SOCIAL_DEDUCTION))
    assert with_descendant == frozenset({Tag.SOCIAL_DEDUCTION})
