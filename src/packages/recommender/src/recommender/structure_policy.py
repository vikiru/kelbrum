"""Narrative structure affinity policy for serialized, episodic, procedural, and anthology anime."""

import re
from enum import StrEnum
from math import exp
from typing import Final

import msgspec

from features.tags import Tag

_EPISODIC_SYNOPSIS_PATTERN: Final[re.Pattern[str]] = re.compile(
    r'(?<!non-)(?<!not\s)\bepisodic\b|standalone stories|case-of-the-week'
    r'|monster of the week|self-contained\s+episodes?'
)
_ANTHOLOGY_SYNOPSIS_PATTERN: Final[re.Pattern[str]] = re.compile(
    r'\banthology\b(?!\s+magazine)|short stories|collection of short|\bomnibus\b(?!\s+edition)|\bvignettes\b'
)


class NarrativeStructure(StrEnum):
    """Canonical narrative delivery structure for a catalogue entry."""

    ANTHOLOGY = 'ANTHOLOGY'
    EPISODIC = 'EPISODIC'
    PROCEDURAL = 'PROCEDURAL'
    SERIALIZED = 'SERIALIZED'
    UNKNOWN = 'UNKNOWN'


class NarrativeProfile(msgspec.Struct, frozen=True):
    """Resolved narrative delivery form for a catalogue entry."""

    structure: NarrativeStructure


class NarrativeStructurePolicy(msgspec.Struct, frozen=True):
    """Bounded log-space affinity between anchor and candidate narrative structures."""

    same_structure_log_boost: float = 0.02
    serialized_vs_episodic_log_penalty: float = -0.03
    serialized_vs_anthology_log_penalty: float = -0.08

    def log_nudge(
        self,
        source_structure: str | NarrativeStructure | NarrativeProfile | None,
        candidate_structure: str | NarrativeStructure | NarrativeProfile | None,
    ) -> float:
        """Return a bounded log-space nudge (0.0 when either structure is UNKNOWN)."""
        source = _coerce_structure(source_structure)
        candidate = _coerce_structure(candidate_structure)
        if source is NarrativeStructure.UNKNOWN or candidate is NarrativeStructure.UNKNOWN:
            return 0.0
        if source is candidate:
            return self.same_structure_log_boost
        if {source, candidate} == {NarrativeStructure.EPISODIC, NarrativeStructure.PROCEDURAL}:
            return 0.0
        if NarrativeStructure.SERIALIZED in (source, candidate):
            other = candidate if source is NarrativeStructure.SERIALIZED else source
            if other is NarrativeStructure.ANTHOLOGY:
                return self.serialized_vs_anthology_log_penalty
            return self.serialized_vs_episodic_log_penalty
        return 0.0

    def multiplier(
        self,
        source_structure: str | NarrativeStructure | NarrativeProfile | None,
        candidate_structure: str | NarrativeStructure | NarrativeProfile | None,
    ) -> float:
        """Return the multiplicative form exp(log_nudge) for callers not yet in log-space."""
        return float(exp(self.log_nudge(source_structure, candidate_structure)))


DEFAULT_NARRATIVE_STRUCTURE_POLICY: Final[NarrativeStructurePolicy] = NarrativeStructurePolicy()


def _coerce_structure(value: str | NarrativeStructure | NarrativeProfile | None) -> NarrativeStructure:
    if isinstance(value, NarrativeProfile):
        return value.structure
    if isinstance(value, NarrativeStructure):
        return value
    cleaned = str(value or '').strip().upper()
    try:
        return NarrativeStructure(cleaned)
    except ValueError:
        return NarrativeStructure.UNKNOWN


def resolve_narrative_structure(
    tags: frozenset[str] | set[str] | tuple[str, ...],
    synopsis: str | None = None,
) -> NarrativeStructure:
    """Resolve narrative structure from curated policy tags with synopsis fallback."""
    tag_set = {str(tag).strip().casefold() for tag in tags}
    if Tag.ANTHOLOGY in tag_set:
        return NarrativeStructure.ANTHOLOGY
    if Tag.EPISODIC in tag_set:
        return NarrativeStructure.EPISODIC
    if Tag.SERIALIZED in tag_set:
        return NarrativeStructure.SERIALIZED
    if Tag.PROCEDURAL in tag_set:
        return NarrativeStructure.PROCEDURAL

    if synopsis:
        synopsis_lower = synopsis.casefold()
        if _ANTHOLOGY_SYNOPSIS_PATTERN.search(synopsis_lower):
            return NarrativeStructure.ANTHOLOGY
        if _EPISODIC_SYNOPSIS_PATTERN.search(synopsis_lower):
            return NarrativeStructure.EPISODIC

    return NarrativeStructure.UNKNOWN


def resolve_narrative_profile(
    tags: frozenset[str] | set[str] | tuple[str, ...],
    synopsis: str | None = None,
) -> NarrativeProfile:
    """Resolve a frozen NarrativeProfile wrapper for a catalogue entry."""
    return NarrativeProfile(structure=resolve_narrative_structure(tags, synopsis))
