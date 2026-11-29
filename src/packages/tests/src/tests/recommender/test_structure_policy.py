from recommender.structure_policy import (
    NarrativeStructure,
    NarrativeStructurePolicy,
    resolve_narrative_structure,
)


def test_narrative_structure_resolution_from_tags_and_synopsis() -> None:
    # Resolves from tags
    assert resolve_narrative_structure(frozenset({'Anthology'})) is NarrativeStructure.ANTHOLOGY
    assert resolve_narrative_structure(frozenset({'Episodic'})) is NarrativeStructure.EPISODIC
    assert resolve_narrative_structure(frozenset({'Serialized'})) is NarrativeStructure.SERIALIZED

    # Resolves from synopsis keywords when tags absent
    assert (
        resolve_narrative_structure(frozenset(), synopsis='A short stories collection.') is NarrativeStructure.ANTHOLOGY
    )
    assert (
        resolve_narrative_structure(frozenset(), synopsis='An omnibus of independent tales.')
        is NarrativeStructure.ANTHOLOGY
    )
    assert (
        resolve_narrative_structure(frozenset(), synopsis='Self-contained standalone stories every week.')
        is NarrativeStructure.EPISODIC
    )

    # Unclassified fallback returns UNKNOWN (neither penalized nor boosted)
    assert resolve_narrative_structure(frozenset(), synopsis='A continuous epic journey.') is NarrativeStructure.UNKNOWN


def test_narrative_structure_policy_multipliers() -> None:
    policy = NarrativeStructurePolicy()
    assert policy.log_nudge(NarrativeStructure.ANTHOLOGY, NarrativeStructure.ANTHOLOGY) == 0.02
    assert policy.log_nudge(NarrativeStructure.EPISODIC, NarrativeStructure.PROCEDURAL) == 0.0
    assert policy.log_nudge(NarrativeStructure.SERIALIZED, NarrativeStructure.EPISODIC) == -0.03
    assert policy.log_nudge(NarrativeStructure.SERIALIZED, NarrativeStructure.ANTHOLOGY) == -0.08
    assert policy.multiplier(NarrativeStructure.ANTHOLOGY, NarrativeStructure.UNKNOWN) == 1.0
    assert policy.multiplier(NarrativeStructure.UNKNOWN, NarrativeStructure.ANTHOLOGY) == 1.0
