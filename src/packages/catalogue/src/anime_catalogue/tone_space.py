"""Five-axis continuous tone space with masked axis-wise opposition.

Replaces the 1D tonal scalar (which conflated calm iyashikei with slapstick gag
comedy) with five orthogonal axes in [-1.0, +1.0]. Missing axes are represented
as None so orthogonal tones (e.g., dark vs surreal) never trigger false penalties.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from anime_catalogue.tags import Tag
from anime_catalogue.taxonomy import Genre, Theme

type TokenKey = tuple[type[Genre | Theme | Tag], Genre | Theme | Tag]


class TonalAxis(StrEnum):
    """Orthogonal mood, levity, stakes, and emotional atmosphere axes."""

    DARKNESS = 'darkness'
    SERIOUSNESS = 'seriousness'
    STAKES = 'stakes'
    MELANCHOLY = 'melancholy'
    SURREALISM = 'surrealism'


@dataclass(frozen=True, slots=True)
class TonalVector:
    """Five-axis tonal profile where None indicates no signal on that axis."""

    darkness: float | None = None
    seriousness: float | None = None
    stakes: float | None = None
    melancholy: float | None = None
    surrealism: float | None = None

    def axes(self) -> tuple[float | None, ...]:
        """Return axis values in canonical order."""
        return (self.darkness, self.seriousness, self.stakes, self.melancholy, self.surrealism)


NEUTRAL_TONAL_VECTOR: Final[TonalVector] = TonalVector()


@dataclass(frozen=True, slots=True)
class AxisValence:
    """Weighted valence contribution of a taxonomy token onto one tonal axis."""

    token: Genre | Theme | Tag
    axis: TonalAxis
    valence: float
    weight: float = 1.0


_AXIS_VALENCES: Final[tuple[AxisValence, ...]] = (
    # Axis 1: Darkness (+1.0) vs Cozy / Healing (-1.0)
    AxisValence(Tag.BLEAK, TonalAxis.DARKNESS, +0.95, 1.6),
    AxisValence(Tag.BODY_HORROR, TonalAxis.DARKNESS, +0.95, 1.6),
    AxisValence(Tag.DARK, TonalAxis.DARKNESS, +0.85, 1.5),
    AxisValence(Genre.HORROR, TonalAxis.DARKNESS, +0.85, 1.5),
    AxisValence(Theme.GORE, TonalAxis.DARKNESS, +0.85, 1.4),
    AxisValence(Tag.SERIAL_KILLER, TonalAxis.DARKNESS, +0.85, 1.4),
    AxisValence(Tag.ABUSIVE_TREATMENT, TonalAxis.DARKNESS, +0.70, 1.2),
    AxisValence(Tag.ENSLAVEMENT, TonalAxis.DARKNESS, +0.70, 1.2),
    AxisValence(Tag.APOCALYPSE, TonalAxis.DARKNESS, +0.70, 1.2),
    AxisValence(Tag.CAPTIVITY, TonalAxis.DARKNESS, +0.65, 1.1),
    AxisValence(Tag.DYSTOPIAN, TonalAxis.DARKNESS, +0.65, 1.1),
    AxisValence(Tag.PERSECUTION, TonalAxis.DARKNESS, +0.60, 1.1),
    AxisValence(Tag.REVENGE, TonalAxis.DARKNESS, +0.60, 1.1),
    AxisValence(Tag.BETRAYAL, TonalAxis.DARKNESS, +0.55, 1.0),
    AxisValence(Tag.BULLYING, TonalAxis.DARKNESS, +0.55, 1.0),
    AxisValence(Tag.ABANDONMENT, TonalAxis.DARKNESS, +0.55, 1.0),
    AxisValence(Tag.POST_APOCALYPTIC, TonalAxis.DARKNESS, +0.55, 1.0),
    AxisValence(Genre.SLICE_OF_LIFE, TonalAxis.DARKNESS, -0.50, 0.9),
    AxisValence(Theme.CGDCT, TonalAxis.DARKNESS, -0.50, 1.1),
    AxisValence(Theme.PETS, TonalAxis.DARKNESS, -0.60, 1.1),
    AxisValence(Theme.CHILDCARE, TonalAxis.DARKNESS, -0.70, 1.3),
    AxisValence(Tag.HEARTWARMING, TonalAxis.DARKNESS, -0.75, 1.4),
    AxisValence(Tag.SLOW_LIFE, TonalAxis.DARKNESS, -0.80, 1.4),
    AxisValence(Theme.IYASHIKEI, TonalAxis.DARKNESS, -0.90, 1.6),
    # Axis 2: Serious / Philosophical (+1.0) vs Gag / Parody (-1.0)
    AxisValence(Tag.PHILOSOPHICAL, TonalAxis.SERIOUSNESS, +0.90, 1.5),
    AxisValence(Theme.PSYCHOLOGICAL, TonalAxis.SERIOUSNESS, +0.85, 1.5),
    AxisValence(Tag.THRILLER, TonalAxis.SERIOUSNESS, +0.80, 1.4),
    AxisValence(Tag.NOIR, TonalAxis.SERIOUSNESS, +0.80, 1.4),
    AxisValence(Genre.SUSPENSE, TonalAxis.SERIOUSNESS, +0.75, 1.3),
    AxisValence(Tag.MURDER_MYSTERY, TonalAxis.SERIOUSNESS, +0.75, 1.3),
    AxisValence(Tag.MIND_GAMES, TonalAxis.SERIOUSNESS, +0.70, 1.2),
    AxisValence(Tag.POLITICAL, TonalAxis.SERIOUSNESS, +0.65, 1.1),
    AxisValence(Genre.DRAMA, TonalAxis.SERIOUSNESS, +0.45, 0.9),
    AxisValence(Tag.SATIRE, TonalAxis.SERIOUSNESS, -0.45, 1.0),
    AxisValence(Tag.ABSURDIST, TonalAxis.SERIOUSNESS, -0.50, 1.1),
    AxisValence(Genre.COMEDY, TonalAxis.SERIOUSNESS, -0.55, 1.0),
    AxisValence(Theme.PARODY, TonalAxis.SERIOUSNESS, -0.80, 1.4),
    AxisValence(Theme.GAG_HUMOR, TonalAxis.SERIOUSNESS, -0.95, 1.7),
    # Axis 3: High Stakes (+1.0) vs Low-Stakes Everyday (-1.0)
    AxisValence(Tag.DEATH_GAME, TonalAxis.STAKES, +0.95, 1.6),
    AxisValence(Tag.DEATHMATCH, TonalAxis.STAKES, +0.90, 1.5),
    AxisValence(Tag.BATTLE_ROYALE, TonalAxis.STAKES, +0.90, 1.5),
    AxisValence(Theme.SURVIVAL, TonalAxis.STAKES, +0.85, 1.5),
    AxisValence(Tag.APOCALYPSE, TonalAxis.STAKES, +0.85, 1.4),
    AxisValence(Theme.HIGH_STAKES_GAME, TonalAxis.STAKES, +0.75, 1.3),
    AxisValence(Tag.ASSASSIN, TonalAxis.STAKES, +0.70, 1.2),
    AxisValence(Tag.WAR, TonalAxis.STAKES, +0.60, 1.1),
    AxisValence(Genre.SUSPENSE, TonalAxis.STAKES, +0.60, 1.1),
    AxisValence(Tag.SCHOOL_CLUB, TonalAxis.STAKES, -0.55, 1.0),
    AxisValence(Genre.GOURMET, TonalAxis.STAKES, -0.70, 1.2),
    AxisValence(Tag.COMMUNITY_LIFE, TonalAxis.STAKES, -0.70, 1.2),
    AxisValence(Genre.SLICE_OF_LIFE, TonalAxis.STAKES, -0.75, 1.3),
    AxisValence(Theme.CHILDCARE, TonalAxis.STAKES, -0.75, 1.3),
    AxisValence(Tag.RESTAURANT_CAFE, TonalAxis.STAKES, -0.75, 1.3),
    AxisValence(Tag.SLOW_LIFE, TonalAxis.STAKES, -0.90, 1.5),
    AxisValence(Theme.IYASHIKEI, TonalAxis.STAKES, -0.90, 1.5),
    # Axis 4: Melancholy / Tragic (-1.0) vs Upbeat / Warm (+1.0)
    AxisValence(Tag.TRAGEDY, TonalAxis.MELANCHOLY, -0.90, 1.5),
    AxisValence(Tag.GRIEF, TonalAxis.MELANCHOLY, -0.85, 1.4),
    AxisValence(Tag.TRAUMA, TonalAxis.MELANCHOLY, -0.80, 1.3),
    AxisValence(Tag.MORTALITY, TonalAxis.MELANCHOLY, -0.75, 1.3),
    AxisValence(Tag.MELANCHOLIC, TonalAxis.MELANCHOLY, -0.75, 1.3),
    AxisValence(Tag.LONELINESS, TonalAxis.MELANCHOLY, -0.65, 1.2),
    AxisValence(Tag.BITTERSWEET, TonalAxis.MELANCHOLY, -0.50, 1.1),
    AxisValence(Tag.NOSTALGIC, TonalAxis.MELANCHOLY, -0.30, 0.9),
    AxisValence(Tag.HEARTWARMING, TonalAxis.MELANCHOLY, +0.75, 1.4),
    AxisValence(Tag.WHIMSICAL, TonalAxis.MELANCHOLY, +0.80, 1.4),
    AxisValence(Genre.COMEDY, TonalAxis.MELANCHOLY, +0.50, 0.9),
    # Axis 5: Surreal / Avant-Garde / Whimsical (+1.0) vs Gritty / Noir (-1.0)
    AxisValence(Genre.AVANT_GARDE, TonalAxis.SURREALISM, +0.90, 1.5),
    AxisValence(Tag.ABSURDIST, TonalAxis.SURREALISM, +0.80, 1.3),
    AxisValence(Tag.WHIMSICAL, TonalAxis.SURREALISM, +0.75, 1.3),
    AxisValence(Tag.NOIR, TonalAxis.SURREALISM, -0.80, 1.4),
    AxisValence(Tag.BLEAK, TonalAxis.SURREALISM, -0.70, 1.2),
    AxisValence(Tag.THRILLER, TonalAxis.SURREALISM, -0.65, 1.1),
)

_VALENCES_BY_TOKEN: Final[dict[TokenKey, tuple[AxisValence, ...]]] = {}
for _entry in _AXIS_VALENCES:
    _key: TokenKey = (type(_entry.token), _entry.token)
    _VALENCES_BY_TOKEN[_key] = (*_VALENCES_BY_TOKEN.get(_key, ()), _entry)

# Fatal opposition threshold on a single axis (range is [0.0, 2.0]).
FATAL_AXIS_OPPOSITION_THRESHOLD: Final[float] = 1.55


def compute_tonal_vector(tokens: Iterable[Genre | Theme | Tag]) -> TonalVector:
    """Compute a 5-axis tonal vector; axes without evidence remain None."""
    weighted_sums: dict[TonalAxis, float] = {}
    total_weights: dict[TonalAxis, float] = {}
    seen: set[TokenKey] = set()
    for token in tokens:
        key: TokenKey = (type(token), token)
        if key in seen:
            continue
        seen.add(key)
        entries = _VALENCES_BY_TOKEN.get(key)
        if entries is None:
            continue
        for entry in entries:
            weighted_sums[entry.axis] = weighted_sums.get(entry.axis, 0.0) + entry.valence * entry.weight
            total_weights[entry.axis] = total_weights.get(entry.axis, 0.0) + entry.weight

    def _axis_value(axis: TonalAxis) -> float | None:
        weight = total_weights.get(axis, 0.0)
        if weight <= 0.0:
            return None
        return max(-1.0, min(1.0, weighted_sums[axis] / weight))

    return TonalVector(
        darkness=_axis_value(TonalAxis.DARKNESS),
        seriousness=_axis_value(TonalAxis.SERIOUSNESS),
        stakes=_axis_value(TonalAxis.STAKES),
        melancholy=_axis_value(TonalAxis.MELANCHOLY),
        surrealism=_axis_value(TonalAxis.SURREALISM),
    )


_FATAL_CONTRADICTION_AXES: Final[tuple[TonalAxis, ...]] = (
    TonalAxis.DARKNESS,
    TonalAxis.SERIOUSNESS,
    TonalAxis.STAKES,
)


def _max_opposing_axis_distance(
    tone_a: TonalVector,
    tone_b: TonalVector,
    *,
    fatal_axes_only: bool = False,
) -> float:
    """Return the largest opposite-sign distance across mutually defined axes."""
    axis_order = (
        TonalAxis.DARKNESS,
        TonalAxis.SERIOUSNESS,
        TonalAxis.STAKES,
        TonalAxis.MELANCHOLY,
        TonalAxis.SURREALISM,
    )
    max_distance = 0.0
    for axis, val_a, val_b in zip(axis_order, tone_a.axes(), tone_b.axes(), strict=True):
        if fatal_axes_only and axis not in _FATAL_CONTRADICTION_AXES:
            continue
        if val_a is None or val_b is None:
            continue
        # Only penalize when anchor and candidate sit on opposite poles of the same axis.
        if val_a * val_b < 0.0:
            distance = abs(val_a - val_b)
            if distance > max_distance:
                max_distance = distance
    return max_distance


def is_fatal_tonal_contradiction(tone_a: TonalVector, tone_b: TonalVector) -> bool:
    """Return True when any fatal tonal axis (DARKNESS, SERIOUSNESS, STAKES) exhibits an extreme contradiction."""
    return _max_opposing_axis_distance(tone_a, tone_b, fatal_axes_only=True) >= FATAL_AXIS_OPPOSITION_THRESHOLD
