from graph import GraphNode, GraphRelation, RelationType, build_relationship_index


def test_franchise_membership_can_span_separate_story_families() -> None:
    nodes = tuple(GraphNode(anime_id, media_type) for anime_id, media_type in ((1, 'TV'), (2, 'TV'), (3, 'Movie')))
    relations = {
        1: (GraphRelation(2, RelationType.SPIN_OFF),),
        2: (GraphRelation(3, RelationType.SEQUEL),),
    }

    index = build_relationship_index(nodes, relations)

    assert index.same_story_exclusions(1) == frozenset({1})
    assert index.same_story_exclusions(2) == frozenset({2, 3})
    assert index.franchise_members(1) == frozenset({1, 2, 3})
    assert index.franchise_members(3) == frozenset({1, 2, 3})
    assert index.franchise_id(1) == 1
    assert index.franchise_id(3) == 1
    assert index.same_franchise(1, 3) is True
    assert index.franchise_storylines(1) == ((1,), (2, 3))
