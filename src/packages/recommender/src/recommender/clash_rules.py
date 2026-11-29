"""Strictly intra-layer clash flags and multi-bucket max-affinity evaluation.

Each discrete layer (Narrative Domain, Cast, Romance/Relationship, Setting/World,
and Content Advisory) is evaluated independently once per candidate:
  - Missing or unlisted pairs default to 1.00 (neutral).
  - Multi-bucket anchors/candidates take max(M[a, b]) so sharing any bucket is 1.00.
  - Combined penalties are floored at 0.60 (0.72 when dense_cosine >= 0.65) so
    strong narrative similarity always takes precedence.

Pure tonal contradictions are owned exclusively by `anime_catalogue.tone_space`,
and BL/GL hard cohort isolation is owned exclusively by `recommender.conflicts`.
"""

from collections.abc import Iterable, Mapping

import numpy as np

from recommender.clash_rules_data import (
    _CAST_AGE_BITS,
    _CAST_AGE_FLAGS,
    _CAST_AGE_MATRIX,
    _NARR_LAYER_BITS,
    _NARRATIVE_FLAGS,
    _NARRATIVE_MATRIX,
    _SET_LAYER_BITS,
    _SETTING_FLAGS,
    _SETTING_MATRIX,
)
from recommender.clash_rules_data import (
    COMBINED_CLASH_FLOOR as COMBINED_CLASH_FLOOR,
)
from recommender.clash_rules_data import (
    FLAG_SPECS as FLAG_SPECS,
)
from recommender.clash_rules_data import (
    HARD_CLASH as HARD_CLASH,
)
from recommender.clash_rules_data import (
    HIGH_COSINE_CLASH_FLOOR as HIGH_COSINE_CLASH_FLOOR,
)
from recommender.clash_rules_data import (
    HIGH_COSINE_RELAX_THRESHOLD as HIGH_COSINE_RELAX_THRESHOLD,
)
from recommender.clash_rules_data import (
    MILD_CLASH as MILD_CLASH,
)
from recommender.clash_rules_data import (
    MODERATE_CLASH as MODERATE_CLASH,
)
from recommender.clash_rules_data import (
    TINY_NUDGE as TINY_NUDGE,
)
from recommender.clash_rules_data import (
    ClashFlag as ClashFlag,
)
from recommender.clash_rules_data import (
    FlagSpec as FlagSpec,
)


def normalize_clash_tokens(tokens: Iterable[str]) -> frozenset[str]:
    """Normalize raw taxonomy tokens into canonical lowercase underscore form."""
    normalized: set[str] = set()
    for token in tokens:
        cleaned = str(token).strip().casefold().replace(' ', '_').replace('-', '_')
        if cleaned:
            normalized.add(cleaned)
    return frozenset(normalized)


def extract_clash_flags(tokens: frozenset[str]) -> ClashFlag:
    """Extract the uint64 ClashFlag bitmask for one anime from normalized tokens."""
    mask = ClashFlag.NONE
    for flag, spec in FLAG_SPECS.items():
        if (tokens & spec.any_of) and not (tokens & spec.none_of):
            mask |= flag
    return mask


def _layer_matrix_multiplier(
    anchor_mask: int,
    candidate_mask: int,
    layer_flags: tuple[ClashFlag, ...],
    matrix: Mapping[tuple[ClashFlag, ClashFlag], float],
) -> float:
    """Evaluate one discrete layer via multi-bucket max-affinity (1.0 when any bucket matches)."""
    if anchor_mask & candidate_mask:
        return 1.0
    anchor_active = [flag for flag in layer_flags if anchor_mask & int(flag)]
    if not anchor_active:
        return 1.0
    candidate_active = [flag for flag in layer_flags if candidate_mask & int(flag)]
    if not candidate_active:
        return 1.0
    return max(matrix.get((a_flag, c_flag), 1.0) for a_flag in anchor_active for c_flag in candidate_active)


_CAST_LAYER_BITS = (
    _CAST_AGE_BITS
    | int(ClashFlag.CAST_NON_HUMAN)
    | int(ClashFlag.CAST_MALE_PROTAG)
    | int(ClashFlag.CAST_FEMALE_PROTAG)
    | int(ClashFlag.CAST_ENSEMBLE)
)


def _evaluate_all_layers(anchor_mask: int, candidate_mask: int, dense_cosine: float) -> float:
    """Evaluate all 5 discrete intra-layer clashes for a single candidate using pure-int bitwise ops."""
    if not anchor_mask:
        return 1.0

    cand = int(candidate_mask)

    # Layer 2: Narrative Domain
    cand_narr_bits = cand & _NARR_LAYER_BITS
    cand_has_narr = cand_narr_bits != 0
    mult = _layer_matrix_multiplier(
        anchor_mask & _NARR_LAYER_BITS,
        cand_narr_bits,
        _NARRATIVE_FLAGS,
        _NARRATIVE_MATRIX,
    )
    anchor_edu = bool(anchor_mask & int(ClashFlag.NARR_EDUCATIONAL))
    cand_edu = bool(cand & int(ClashFlag.NARR_EDUCATIONAL))
    if cand_has_narr and (cand_edu != anchor_edu):
        mult *= 0.92

    # Layer 3: Cast / Protagonist
    cand_has_cast = (cand & _CAST_LAYER_BITS) != 0
    mult *= _layer_matrix_multiplier(
        anchor_mask & _CAST_AGE_BITS,
        cand & _CAST_AGE_BITS,
        _CAST_AGE_FLAGS,
        _CAST_AGE_MATRIX,
    )
    anchor_non_human = bool(anchor_mask & int(ClashFlag.CAST_NON_HUMAN))
    cand_non_human = bool(cand & int(ClashFlag.CAST_NON_HUMAN))
    if cand_has_cast and (cand_non_human != anchor_non_human):
        mult *= TINY_NUDGE

    anchor_male = bool(anchor_mask & int(ClashFlag.CAST_MALE_PROTAG))
    anchor_female = bool(anchor_mask & int(ClashFlag.CAST_FEMALE_PROTAG))
    cand_male = bool(cand & int(ClashFlag.CAST_MALE_PROTAG))
    cand_female = bool(cand & int(ClashFlag.CAST_FEMALE_PROTAG))
    if (anchor_male and not anchor_female and cand_female and not cand_male) or (
        anchor_female and not anchor_male and cand_male and not cand_female
    ):
        mult *= 0.96

    anchor_ensemble = bool(anchor_mask & int(ClashFlag.CAST_ENSEMBLE))
    cand_ensemble = bool(cand & int(ClashFlag.CAST_ENSEMBLE))
    if cand_has_cast and (cand_ensemble != anchor_ensemble):
        mult *= 0.96

    # Layer 4: Romance / Relationship
    anchor_harem = bool(anchor_mask & int(ClashFlag.REL_HAREM))
    cand_harem = bool(cand & int(ClashFlag.REL_HAREM))
    anchor_rev = bool(anchor_mask & int(ClashFlag.REL_REVERSE_HAREM))
    cand_rev = bool(cand & int(ClashFlag.REL_REVERSE_HAREM))
    anchor_plat = bool(anchor_mask & int(ClashFlag.REL_PLATONIC_FAMILY))
    cand_plat = bool(cand & int(ClashFlag.REL_PLATONIC_FAMILY))
    anchor_any_harem = anchor_harem or anchor_rev
    cand_any_harem = cand_harem or cand_rev
    same_harem = (anchor_harem and cand_harem) or (anchor_rev and cand_rev)
    if not same_harem:
        opposite_harem = (anchor_harem and cand_rev) or (anchor_rev and cand_harem)
        harem_vs_platonic = (anchor_any_harem and not anchor_plat and cand_plat and not cand_any_harem) or (
            anchor_plat and not anchor_any_harem and cand_any_harem and not cand_plat
        )
        any_harem_diff = (cand_harem != anchor_harem) or (cand_rev != anchor_rev)
        anchor_romance = bool(anchor_mask & int(ClashFlag.REL_ROMANCE))
        cand_romance = bool(cand & int(ClashFlag.REL_ROMANCE))
        if opposite_harem:
            mult *= MODERATE_CLASH
        elif harem_vs_platonic:
            mult *= 0.85
        elif any_harem_diff:
            mult *= MILD_CLASH
        elif cand_romance != anchor_romance:
            mult *= 0.92

    # Layer 5: Setting / World
    mult *= _layer_matrix_multiplier(
        anchor_mask & _SET_LAYER_BITS,
        cand & _SET_LAYER_BITS,
        _SETTING_FLAGS,
        _SETTING_MATRIX,
    )

    # Layer 6: Content Advisory
    for flag, factor in (
        (ClashFlag.CONT_GORE, 0.92),
        (ClashFlag.CONT_ECCHI, 0.88),
        (ClashFlag.CONT_CROSSDRESSING, 0.96),
    ):
        if bool(cand & int(flag)) != bool(anchor_mask & int(flag)):
            mult *= factor

    floor = HIGH_COSINE_CLASH_FLOOR if dense_cosine >= HIGH_COSINE_RELAX_THRESHOLD else COMBINED_CLASH_FLOOR
    return max(floor, mult)


def compile_anchor_clash_rules(anchor_mask: ClashFlag) -> tuple[int, ...]:
    """Return a compact compiled representation of the anchor's clash mask."""
    return (int(anchor_mask),)


def evaluate_compiled_clash_rules(
    compiled_rules: tuple[int, ...],
    candidate_mask: ClashFlag | int,
    dense_cosine: float,
    anchor_mask: ClashFlag | int = 0,
) -> float:
    """Evaluate all 5 discrete intra-layer clashes for one candidate."""
    resolved_anchor = int(anchor_mask) if anchor_mask else (compiled_rules[0] if compiled_rules else 0)
    return _evaluate_all_layers(resolved_anchor, int(candidate_mask), dense_cosine)


def _layer_matrix_multiplier_batch(
    anchor_layer_mask: int,
    cand_layer_masks: np.ndarray,
    layer_flags: tuple[ClashFlag, ...],
    matrix: Mapping[tuple[ClashFlag, ClashFlag], float],
) -> np.ndarray:
    """Vectorized multi-bucket max-affinity for one discrete layer."""
    result = np.ones(len(cand_layer_masks), dtype=np.float64)
    if not anchor_layer_mask:
        return result
    anchor_active = tuple(flag for flag in layer_flags if anchor_layer_mask & int(flag))
    if not anchor_active:
        return result

    needs_eval = (cand_layer_masks != 0) & ((cand_layer_masks & np.uint64(anchor_layer_mask)) == 0)
    if not np.any(needs_eval):
        return result

    best = np.full(len(cand_layer_masks), -1.0, dtype=np.float64)
    for c_flag in layer_flags:
        c_bit = np.uint64(int(c_flag))
        c_active = needs_eval & ((cand_layer_masks & c_bit) != 0)
        if not np.any(c_active):
            continue
        affinity = max(matrix.get((a_flag, c_flag), 1.0) for a_flag in anchor_active)
        best = np.where(c_active, np.maximum(best, affinity), best)
    return np.where(best >= 0.0, best, 1.0)


def evaluate_compiled_clash_rules_batch(
    compiled_rules: tuple[int, ...],
    candidate_masks: np.ndarray,
    dense_cosines: np.ndarray,
    anchor_mask: int = 0,
) -> np.ndarray:
    """Evaluate all 5 discrete intra-layer clashes across a candidate batch."""
    resolved_anchor = int(anchor_mask) if anchor_mask else (compiled_rules[0] if compiled_rules else 0)
    count = len(candidate_masks)
    result = np.ones(count, dtype=np.float64)
    if not resolved_anchor or count == 0:
        return result

    cand = np.asarray(candidate_masks, dtype=np.uint64)

    # Layer 2: Narrative Domain
    cand_narr_bits = cand & np.uint64(_NARR_LAYER_BITS)
    cand_has_narr = cand_narr_bits != 0
    mult = _layer_matrix_multiplier_batch(
        resolved_anchor & _NARR_LAYER_BITS,
        cand_narr_bits,
        _NARRATIVE_FLAGS,
        _NARRATIVE_MATRIX,
    )
    anchor_edu = bool(resolved_anchor & int(ClashFlag.NARR_EDUCATIONAL))
    cand_edu = (cand & np.uint64(int(ClashFlag.NARR_EDUCATIONAL))) != 0
    mult = np.where(cand_has_narr & (cand_edu != anchor_edu), mult * 0.92, mult)

    # Layer 3: Cast / Protagonist
    cast_layer_bits = np.uint64(
        _CAST_AGE_BITS
        | int(ClashFlag.CAST_NON_HUMAN)
        | int(ClashFlag.CAST_MALE_PROTAG)
        | int(ClashFlag.CAST_FEMALE_PROTAG)
        | int(ClashFlag.CAST_ENSEMBLE)
    )
    cand_has_cast = (cand & cast_layer_bits) != 0
    mult *= _layer_matrix_multiplier_batch(
        resolved_anchor & _CAST_AGE_BITS,
        cand & np.uint64(_CAST_AGE_BITS),
        _CAST_AGE_FLAGS,
        _CAST_AGE_MATRIX,
    )
    anchor_non_human = bool(resolved_anchor & int(ClashFlag.CAST_NON_HUMAN))
    cand_non_human = (cand & np.uint64(int(ClashFlag.CAST_NON_HUMAN))) != 0
    mult = np.where(cand_has_cast & (cand_non_human != anchor_non_human), mult * TINY_NUDGE, mult)

    anchor_male = bool(resolved_anchor & int(ClashFlag.CAST_MALE_PROTAG))
    anchor_female = bool(resolved_anchor & int(ClashFlag.CAST_FEMALE_PROTAG))
    cand_male = (cand & np.uint64(int(ClashFlag.CAST_MALE_PROTAG))) != 0
    cand_female = (cand & np.uint64(int(ClashFlag.CAST_FEMALE_PROTAG))) != 0
    protag_mismatch = (anchor_male and not anchor_female) & (cand_female & ~cand_male) | (
        (anchor_female and not anchor_male) & (cand_male & ~cand_female)
    )
    mult = np.where(protag_mismatch, mult * 0.96, mult)

    anchor_ensemble = bool(resolved_anchor & int(ClashFlag.CAST_ENSEMBLE))
    cand_ensemble = (cand & np.uint64(int(ClashFlag.CAST_ENSEMBLE))) != 0
    mult = np.where(cand_has_cast & (cand_ensemble != anchor_ensemble), mult * 0.96, mult)

    # Layer 4: Romance / Relationship
    anchor_harem = bool(resolved_anchor & int(ClashFlag.REL_HAREM))
    cand_harem = (cand & np.uint64(int(ClashFlag.REL_HAREM))) != 0
    anchor_rev = bool(resolved_anchor & int(ClashFlag.REL_REVERSE_HAREM))
    cand_rev = (cand & np.uint64(int(ClashFlag.REL_REVERSE_HAREM))) != 0
    anchor_plat = bool(resolved_anchor & int(ClashFlag.REL_PLATONIC_FAMILY))
    cand_plat = (cand & np.uint64(int(ClashFlag.REL_PLATONIC_FAMILY))) != 0
    anchor_any_harem = anchor_harem or anchor_rev
    cand_any_harem = cand_harem | cand_rev
    same_harem = (anchor_harem & cand_harem) | (anchor_rev & cand_rev)
    opposite_harem = (anchor_harem & cand_rev) | (anchor_rev & cand_harem)
    harem_vs_platonic = ((anchor_any_harem and not anchor_plat) & (cand_plat & ~cand_any_harem)) | (
        (anchor_plat and not anchor_any_harem) & (cand_any_harem & ~cand_plat)
    )
    any_harem_diff = (cand_harem != anchor_harem) | (cand_rev != anchor_rev)
    anchor_romance = bool(resolved_anchor & int(ClashFlag.REL_ROMANCE))
    cand_romance = (cand & np.uint64(int(ClashFlag.REL_ROMANCE))) != 0
    mult = np.where(
        ~same_harem & opposite_harem,
        mult * MODERATE_CLASH,
        np.where(
            ~same_harem & harem_vs_platonic,
            mult * 0.85,
            np.where(
                ~same_harem & any_harem_diff,
                mult * MILD_CLASH,
                np.where(~same_harem & (cand_romance != anchor_romance), mult * 0.92, mult),
            ),
        ),
    )

    # Layer 5: Setting / World
    mult *= _layer_matrix_multiplier_batch(
        resolved_anchor & _SET_LAYER_BITS,
        cand & np.uint64(_SET_LAYER_BITS),
        _SETTING_FLAGS,
        _SETTING_MATRIX,
    )

    # Layer 6: Content Advisory
    for flag, factor in (
        (ClashFlag.CONT_GORE, 0.92),
        (ClashFlag.CONT_ECCHI, 0.88),
        (ClashFlag.CONT_CROSSDRESSING, 0.96),
    ):
        anchor_has = bool(resolved_anchor & int(flag))
        cand_has = (cand & np.uint64(int(flag))) != 0
        mult = np.where(cand_has != anchor_has, mult * factor, mult)

    cosines = np.asarray(dense_cosines, dtype=np.float64)
    floors = np.where(cosines >= HIGH_COSINE_RELAX_THRESHOLD, HIGH_COSINE_CLASH_FLOOR, COMBINED_CLASH_FLOOR)
    return np.maximum(floors, mult)
