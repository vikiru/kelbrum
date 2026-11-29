"""Candidate union and production retrieval-group reduction."""

from collections.abc import Iterable, Mapping, Sequence
from enum import StrEnum
from heapq import nsmallest
from math import isfinite

import msgspec


class PathEvidence(msgspec.Struct, frozen=True):
    """One path's nomination of a candidate."""

    path: str
    rank: int
    score: float
    post_reducer_position: int | None = None
    witness_member_id: int | None = None


class UnionCandidate(msgspec.Struct, frozen=True):
    """One unique anime ID with every path nomination retained."""

    anime_id: int
    evidence: tuple[PathEvidence, ...]
    witness_evidence: tuple[PathEvidence, ...] = ()
    witness_member_id: int | None = None
    score_multiplier: float = 1.0

    def __post_init__(self) -> None:
        if not isfinite(self.score_multiplier) or not 0.0 <= self.score_multiplier <= 1.0:
            raise ValueError('candidate score multiplier must be finite and between 0 and 1')

    @property
    def source_count(self) -> int:
        return len(self.evidence)

    @property
    def best_rank(self) -> int:
        return min(item.rank for item in self.evidence)

    @property
    def path_count(self) -> int:
        return len({item.path for item in self.evidence})

    @property
    def retrieval_group_count(self) -> int:
        return len({PATH_GROUPS[item.path] for item in self.evidence})

    @property
    def evidence_groups(self) -> tuple[str, ...]:
        return tuple(sorted({PATH_GROUPS[item.path] for item in self.evidence}))


class RetrievalGroupBudget(msgspec.Struct, frozen=True):
    """Maximum franchise slots retained from each retrieval group."""

    semantic: int = 500
    structured: int = 50
    neighbourhood: int = 100
    affinity: int = 60

    def __post_init__(self) -> None:
        if min(self.semantic, self.structured, self.neighbourhood, self.affinity) < 1:
            raise ValueError('retrieval group budgets must be positive')


class RetrievalDiagnostics(msgspec.Struct, frozen=True):
    """Aggregate candidate counts from the most recent raw recommendation batch."""

    source_count: int
    unbounded_candidate_count: int
    reduced_candidate_count: int
    retrieval_group_candidate_counts: dict[str, int]
    path_timings_ms: dict[str, float] = msgspec.field(default_factory=dict)
    path_candidate_counts: dict[str, int] = msgspec.field(default_factory=dict)


class GroupSelection(msgspec.Struct, frozen=True):
    """Candidate IDs retained through one retrieval group."""

    group: str
    candidate_ids: tuple[int, ...]


class PathReduction(msgspec.Struct, frozen=True):
    """Retained path evidence and the groups that selected each candidate."""

    path_results: tuple[tuple[str, tuple[tuple[int, float], ...]], ...]
    selected_by_group: tuple[GroupSelection, ...]
    original_path_results: tuple[tuple[str, tuple[tuple[int, float], ...]], ...]


class RetrievalPath(StrEnum):
    """Canonical candidate retrieval path identifiers."""

    EMBEDDING = 'embedding'
    WEIGHTED_V2 = 'weighted-v2'
    THEMES = 'themes'
    GENRES = 'genres'
    TAGS = 'tags'
    BM25 = 'bm25'
    CHAR_3_5G_TFIDF = 'char_3_5g_tfidf'
    LSA = 'lsa'
    DEMOGRAPHIC = 'demographic'
    STUDIO = 'studio'


class RetrievalGroup(StrEnum):
    """Canonical retrieval-group buckets used for candidate budget reduction."""

    SEMANTIC = 'semantic'
    STRUCTURED = 'structured'
    NEIGHBOURHOOD = 'neighbourhood'
    AFFINITY = 'affinity'


AVAILABLE_RETRIEVAL_PATHS = (
    RetrievalPath.WEIGHTED_V2,
    RetrievalPath.GENRES,
    RetrievalPath.THEMES,
    RetrievalPath.TAGS,
    RetrievalPath.BM25,
    RetrievalPath.CHAR_3_5G_TFIDF,
    RetrievalPath.LSA,
    RetrievalPath.EMBEDDING,
    RetrievalPath.DEMOGRAPHIC,
    RetrievalPath.STUDIO,
)
PATH_GROUPS: dict[str, str] = {
    RetrievalPath.BM25: RetrievalGroup.SEMANTIC,
    RetrievalPath.CHAR_3_5G_TFIDF: RetrievalGroup.SEMANTIC,
    RetrievalPath.LSA: RetrievalGroup.SEMANTIC,
    RetrievalPath.EMBEDDING: RetrievalGroup.SEMANTIC,
    RetrievalPath.GENRES: RetrievalGroup.STRUCTURED,
    RetrievalPath.THEMES: RetrievalGroup.STRUCTURED,
    RetrievalPath.TAGS: RetrievalGroup.STRUCTURED,
    RetrievalPath.WEIGHTED_V2: RetrievalGroup.NEIGHBOURHOOD,
    RetrievalPath.DEMOGRAPHIC: RetrievalGroup.AFFINITY,
    RetrievalPath.STUDIO: RetrievalGroup.AFFINITY,
}
DEFAULT_RETRIEVAL_PATHS = (
    RetrievalPath.EMBEDDING,
    RetrievalPath.WEIGHTED_V2,
    RetrievalPath.THEMES,
    RetrievalPath.GENRES,
    RetrievalPath.TAGS,
)
DEFAULT_PATH_LIMITS: dict[str, int] = {
    RetrievalPath.EMBEDDING: 500,
    RetrievalPath.WEIGHTED_V2: 200,
    RetrievalPath.GENRES: 150,
    RetrievalPath.THEMES: 150,
    RetrievalPath.TAGS: 150,
}
RETRIEVAL_REDUCER_POLICY = {
    'group_reduction': 'raw-max-per-franchise-retrieval-group-budget-v2',
    'tie_break': 'candidate-id-ascending',
    'invalid_scores': 'discard-non-finite-and-non-positive',
}
RETRIEVAL_PATH_ORDER = AVAILABLE_RETRIEVAL_PATHS
SEMANTIC_EVIDENCE_PATHS = frozenset(path for path, group in PATH_GROUPS.items() if group == RetrievalGroup.SEMANTIC)
STRUCTURED_GROUP_PATHS = frozenset(path for path, group in PATH_GROUPS.items() if group == RetrievalGroup.STRUCTURED)
NEIGHBOURHOOD_GROUP_PATHS = frozenset(
    path for path, group in PATH_GROUPS.items() if group == RetrievalGroup.NEIGHBOURHOOD
)
CATEGORICAL_EVIDENCE_PATHS = frozenset(PATH_GROUPS) - SEMANTIC_EVIDENCE_PATHS
DEFAULT_RETRIEVAL_GROUP_BUDGET = RetrievalGroupBudget()
UNION_POLICY_IDENTITY = 'evidence-union-v2'


def validate_retrieval_paths(paths: Sequence[str]) -> tuple[str, ...]:
    """Validate and preserve the caller's explicit retrieval path order."""
    active = tuple(paths)
    if len(set(active)) != len(active):
        raise ValueError('retrieval paths must be unique')
    unknown = set(active) - set(AVAILABLE_RETRIEVAL_PATHS)
    if unknown:
        raise ValueError(f'unsupported retrieval paths: {", ".join(sorted(unknown))}')
    return active


def reduce_path_results(
    path_results: Sequence[tuple[str, Sequence[tuple[int, float]]]],
    *,
    budgets: RetrievalGroupBudget = DEFAULT_RETRIEVAL_GROUP_BUDGET,
    story_line_entrypoint_by_id: Mapping[int, int] | None = None,
    franchise_id_by_id: Mapping[int, int] | None = None,
) -> PathReduction:
    """Apply group budgets by franchise slot (falling back to storyline) while retaining all member evidence.

    Each franchise consumes a single retrieval budget slot, carrying all of its retrieved distinct
    storylines and constituent members forward into Stage 2/3 scoring.
    """
    for path, _ in path_results:
        if path not in PATH_GROUPS:
            raise ValueError(f'unknown retrieval path: {path}')

    slot_key_by_id = franchise_id_by_id if franchise_id_by_id is not None else story_line_entrypoint_by_id
    group_scores = _collect_group_scores(path_results, slot_key_by_id)
    group_limits: dict[str, int] = {
        RetrievalGroup.SEMANTIC: budgets.semantic,
        RetrievalGroup.STRUCTURED: budgets.structured,
        RetrievalGroup.NEIGHBOURHOOD: budgets.neighbourhood,
        RetrievalGroup.AFFINITY: budgets.affinity,
    }
    selected_by_group = tuple(
        GroupSelection(group, tuple(sorted(_top_candidate_ids(scores, group_limits[group]))))
        for group, scores in sorted(group_scores.items())
    )
    selected_slots = {slot_id for selection in selected_by_group for slot_id in selection.candidate_ids}
    retained_path_results = tuple(
        (
            path,
            tuple(
                (candidate_id, score)
                for candidate_id, score in results
                if isfinite(score) and score > 0.0 and _slot_id(candidate_id, slot_key_by_id) in selected_slots
            ),
        )
        for path, results in path_results
    )
    original_results = tuple((path, tuple(results)) for path, results in path_results)
    return PathReduction(retained_path_results, selected_by_group, original_results)


def _collect_group_scores(
    path_results: Sequence[tuple[str, Sequence[tuple[int, float]]]],
    slot_key_by_id: Mapping[int, int] | None,
) -> dict[str, dict[int, float]]:
    group_scores: dict[str, dict[int, float]] = {}
    for path, results in path_results:
        group = PATH_GROUPS[path]
        candidates = group_scores.setdefault(group, {})
        # Keep raw similarities for structured/semantic paths so weak hits don't crowd out stronger ones.
        if group in (RetrievalGroup.STRUCTURED, RetrievalGroup.SEMANTIC):
            scale = 1.0
        else:
            valid_scores = [score for _, score in results if isfinite(score) and score > 0.0]
            max_score = max(valid_scores, default=1.0)
            scale = max_score if max_score > 0.0 else 1.0
        for candidate_id, score in results:
            if not isfinite(score) or score <= 0.0:
                continue
            slot_id = _slot_id(candidate_id, slot_key_by_id)
            normalized_score = score / scale
            candidates[slot_id] = max(candidates.get(slot_id, float('-inf')), normalized_score)
    return group_scores


def _slot_id(candidate_id: int, slot_key_by_id: Mapping[int, int] | None) -> int:
    if slot_key_by_id is None:
        return candidate_id
    return slot_key_by_id.get(candidate_id, candidate_id)


def _top_candidate_ids(
    scores: dict[int, float],
    limit: int,
    *,
    tie_breakers: Mapping[int, float] | None = None,
) -> set[int]:
    if tie_breakers is None:
        return {
            candidate_id for candidate_id, _ in nsmallest(limit, scores.items(), key=lambda item: (-item[1], item[0]))
        }
    return {
        candidate_id
        for candidate_id, _ in nsmallest(
            limit,
            scores.items(),
            key=lambda item: (-item[1], -tie_breakers.get(item[0], 0.0), item[0]),
        )
    }


def build_union(
    path_results: Iterable[tuple[str, Sequence[tuple[int, float]]]],
    *,
    original_path_results: Iterable[tuple[str, Sequence[tuple[int, float]]]] | None = None,
) -> tuple[UnionCandidate, ...]:
    """Merge path results once by anime ID without mixing path scores."""
    original_ranks: dict[str, dict[int, int]] = {}
    for path, results in original_path_results or ():
        ranks_for_path: dict[int, int] = {}
        for rank, (anime_id, _score) in enumerate(results, start=1):
            if anime_id not in ranks_for_path:
                ranks_for_path[anime_id] = rank
        original_ranks[path] = ranks_for_path
    collected: dict[int, list[PathEvidence]] = {}
    for path, results in path_results:
        if not path.strip():
            raise ValueError('retrieval path name cannot be empty')
        path_ranks = original_ranks.get(path)
        unique_results: dict[int, tuple[int, float, int]] = {}
        for post_reducer_position, (anime_id, score) in enumerate(results, start=1):
            rank = path_ranks.get(anime_id, post_reducer_position) if path_ranks is not None else post_reducer_position
            if anime_id <= 0 or rank <= 0:
                raise ValueError('retrieval results require positive IDs and ranks')
            if not isfinite(score):
                raise ValueError('retrieval scores must be finite')
            previous = unique_results.get(anime_id)
            if previous is None or score > previous[1]:
                unique_results[anime_id] = (rank, score, post_reducer_position)
        for anime_id, (rank, score, post_reducer_position) in unique_results.items():
            collected.setdefault(anime_id, []).append(PathEvidence(path, rank, score, post_reducer_position))
    candidates = []
    for anime_id, evidence in collected.items():
        ordered_evidence = tuple(sorted(evidence, key=_evidence_order))
        witness_evidence = tuple(
            PathEvidence(item.path, item.rank, item.score, item.post_reducer_position, anime_id)
            for item in ordered_evidence
        )
        candidates.append(
            UnionCandidate(
                anime_id=anime_id,
                evidence=ordered_evidence,
                witness_evidence=witness_evidence,
                witness_member_id=anime_id,
            )
        )
    return tuple(sorted(candidates, key=_candidate_order))


def _evidence_order(item: PathEvidence) -> tuple[str, int]:
    return item.path, item.rank


def _candidate_order(candidate: UnionCandidate) -> int:
    return candidate.anime_id
