"""Canonical genre and theme identities shared by catalogue consumers.

String values preserve CSV, Parquet and feature-vocabulary compatibility. Parse
external labels once at a boundary; domain rules refer to enum members.
Cross-listed labels reflect existing project curation; parsing does not move
labels between fields or change catalogue annotations.
"""

import re
from enum import Enum, StrEnum
from functools import lru_cache
from typing import Final


class Genre(StrEnum):
    """Canonical MyAnimeList genre taxonomy."""

    ACTION = 'action'
    ADVENTURE = 'adventure'
    AVANT_GARDE = 'avant_garde'
    AWARD_WINNING = 'award_winning'
    BOYS_LOVE = 'boys_love'
    COMEDY = 'comedy'
    DRAMA = 'drama'
    ECCHI = 'ecchi'
    FANTASY = 'fantasy'
    GIRLS_LOVE = 'girls_love'
    GOURMET = 'gourmet'
    HORROR = 'horror'
    MYSTERY = 'mystery'
    ROMANCE = 'romance'
    SCI_FI = 'sci_fi'
    SLICE_OF_LIFE = 'slice_of_life'
    SPORTS = 'sports'
    SUPERNATURAL = 'supernatural'
    SUSPENSE = 'suspense'


class Theme(StrEnum):
    """Canonical MyAnimeList theme taxonomy."""

    ADULT_CAST = 'adult_cast'
    ANTHROPOMORPHIC = 'anthropomorphic'
    CGDCT = 'cgdct'
    CHILDCARE = 'childcare'
    COMBAT_SPORTS = 'combat_sports'
    CROSSDRESSING = 'crossdressing'
    DELINQUENTS = 'delinquents'
    DETECTIVE = 'detective'
    EDUCATIONAL = 'educational'
    GAG_HUMOR = 'gag_humor'
    GORE = 'gore'
    HAREM = 'harem'
    HIGH_STAKES_GAME = 'high_stakes_game'
    HISTORICAL = 'historical'
    IDOLS_FEMALE = 'idols_female'
    IDOLS_MALE = 'idols_male'
    ISEKAI = 'isekai'
    IYASHIKEI = 'iyashikei'
    LOVE_POLYGON = 'love_polygon'
    LOVE_STATUS_QUO = 'love_status_quo'
    MAGICAL_GENDER_SHIFT = 'magical_gender_shift'
    MAHOU_SHOUJO = 'mahou_shoujo'
    MARTIAL_ARTS = 'martial_arts'
    MECHA = 'mecha'
    MEDICAL = 'medical'
    MILITARY = 'military'
    MUSIC = 'music'
    MYTHOLOGY = 'mythology'
    ORGANIZED_CRIME = 'organized_crime'
    OTAKU_CULTURE = 'otaku_culture'
    PARODY = 'parody'
    PERFORMING_ARTS = 'performing_arts'
    PETS = 'pets'
    PSYCHOLOGICAL = 'psychological'
    RACING = 'racing'
    REINCARNATION = 'reincarnation'
    REVERSE_HAREM = 'reverse_harem'
    SAMURAI = 'samurai'
    SCHOOL = 'school'
    SHOWBIZ = 'showbiz'
    SPACE = 'space'
    STRATEGY_GAME = 'strategy_game'
    SUPER_POWER = 'super_power'
    SURVIVAL = 'survival'
    TEAM_SPORTS = 'team_sports'
    TIME_TRAVEL = 'time_travel'
    URBAN_FANTASY = 'urban_fantasy'
    VAMPIRE = 'vampire'
    VIDEO_GAME = 'video_game'
    VILLAINESS = 'villainess'
    VISUAL_ARTS = 'visual_arts'
    WORKPLACE = 'workplace'


class GenreSalienceTier(float, Enum):
    """Curated narrative specificity tiers for genre similarity weighting."""

    SPECIFIC_IDENTITY = 1.30
    CORE_MID_BROAD = 0.85
    UMBRELLA = 0.45
    CONTENT_DESCRIPTOR = 0.35
    EXCLUDED_META = 0.00


class ThemeSalienceTier(float, Enum):
    """Curated narrative specificity tiers for theme similarity weighting."""

    CORE_PREMISE = 1.40
    SUBGENRE_MOTIF = 1.00
    SETTING_BACKDROP = 0.45
    CONTENT_DESCRIPTOR = 0.35


UMBRELLA_GENRES: Final[frozenset[Genre]] = frozenset(
    {
        Genre.ACTION,
        Genre.COMEDY,
        Genre.DRAMA,
        Genre.FANTASY,
    }
)

SPECIFIC_IDENTITY_GENRES: Final[frozenset[Genre]] = frozenset(
    {
        Genre.AVANT_GARDE,
        Genre.BOYS_LOVE,
        Genre.GIRLS_LOVE,
        Genre.GOURMET,
        Genre.HORROR,
        Genre.MYSTERY,
        Genre.SPORTS,
        Genre.SUSPENSE,
    }
)

CORE_MID_BROAD_GENRES: Final[frozenset[Genre]] = frozenset(
    {
        Genre.ADVENTURE,
        Genre.ROMANCE,
        Genre.SCI_FI,
        Genre.SLICE_OF_LIFE,
        Genre.SUPERNATURAL,
    }
)

CONTENT_DESCRIPTOR_GENRES: Final[frozenset[Genre]] = frozenset({Genre.ECCHI})
EXCLUDED_META_GENRES: Final[frozenset[Genre]] = frozenset({Genre.AWARD_WINNING})

GENRE_SALIENCE: Final[dict[Genre, float]] = {
    **dict.fromkeys(SPECIFIC_IDENTITY_GENRES, GenreSalienceTier.SPECIFIC_IDENTITY.value),
    **dict.fromkeys(CORE_MID_BROAD_GENRES, GenreSalienceTier.CORE_MID_BROAD.value),
    **dict.fromkeys(UMBRELLA_GENRES, GenreSalienceTier.UMBRELLA.value),
    **dict.fromkeys(CONTENT_DESCRIPTOR_GENRES, GenreSalienceTier.CONTENT_DESCRIPTOR.value),
    **dict.fromkeys(EXCLUDED_META_GENRES, GenreSalienceTier.EXCLUDED_META.value),
}

CORE_PREMISE_THEMES: Final[frozenset[Theme]] = frozenset(
    {
        Theme.CGDCT,
        Theme.COMBAT_SPORTS,
        Theme.DETECTIVE,
        Theme.HIGH_STAKES_GAME,
        Theme.IDOLS_FEMALE,
        Theme.IDOLS_MALE,
        Theme.ISEKAI,
        Theme.IYASHIKEI,
        Theme.MAHOU_SHOUJO,
        Theme.MECHA,
        Theme.MEDICAL,
        Theme.MUSIC,
        Theme.ORGANIZED_CRIME,
        Theme.PSYCHOLOGICAL,
        Theme.RACING,
        Theme.REINCARNATION,
        Theme.SAMURAI,
        Theme.STRATEGY_GAME,
        Theme.SURVIVAL,
        Theme.TEAM_SPORTS,
        Theme.TIME_TRAVEL,
        Theme.URBAN_FANTASY,
        Theme.VAMPIRE,
        Theme.VILLAINESS,
    }
)

SUBGENRE_MOTIF_THEMES: Final[frozenset[Theme]] = frozenset(
    {
        Theme.ANTHROPOMORPHIC,
        Theme.CROSSDRESSING,
        Theme.DELINQUENTS,
        Theme.EDUCATIONAL,
        Theme.GAG_HUMOR,
        Theme.HAREM,
        Theme.LOVE_POLYGON,
        Theme.LOVE_STATUS_QUO,
        Theme.MAGICAL_GENDER_SHIFT,
        Theme.MARTIAL_ARTS,
        Theme.MILITARY,
        Theme.MYTHOLOGY,
        Theme.PARODY,
        Theme.PERFORMING_ARTS,
        Theme.PETS,
        Theme.REVERSE_HAREM,
        Theme.SHOWBIZ,
        Theme.SUPER_POWER,
        Theme.VIDEO_GAME,
        Theme.VISUAL_ARTS,
    }
)

SETTING_BACKDROP_THEMES: Final[frozenset[Theme]] = frozenset(
    {
        Theme.ADULT_CAST,
        Theme.CHILDCARE,
        Theme.HISTORICAL,
        Theme.OTAKU_CULTURE,
        Theme.SCHOOL,
        Theme.SPACE,
        Theme.WORKPLACE,
    }
)

CONTENT_DESCRIPTOR_THEMES: Final[frozenset[Theme]] = frozenset({Theme.GORE})

THEME_SALIENCE: Final[dict[Theme, float]] = {
    **dict.fromkeys(CORE_PREMISE_THEMES, ThemeSalienceTier.CORE_PREMISE.value),
    **dict.fromkeys(SUBGENRE_MOTIF_THEMES, ThemeSalienceTier.SUBGENRE_MOTIF.value),
    **dict.fromkeys(SETTING_BACKDROP_THEMES, ThemeSalienceTier.SETTING_BACKDROP.value),
    **dict.fromkeys(CONTENT_DESCRIPTOR_THEMES, ThemeSalienceTier.CONTENT_DESCRIPTOR.value),
}


def get_genre_salience(value: str | Genre) -> float:
    """Return the curated salience weight for a genre label."""
    parsed = safe_parse_genre(value)
    if parsed is None:
        return GenreSalienceTier.CORE_MID_BROAD.value
    return GENRE_SALIENCE[parsed]


def get_theme_salience(value: str | Theme) -> float:
    """Return the curated salience weight for a theme label."""
    parsed = safe_parse_theme(value)
    if parsed is None:
        return ThemeSalienceTier.SUBGENRE_MOTIF.value
    return THEME_SALIENCE[parsed]


_LABEL_SEPARATOR = re.compile(r'[^a-z0-9]+')


@lru_cache(maxsize=256)
def parse_genre(value: str | Genre) -> Genre:
    """Normalize a genre label by case and separators.

    Raise ValueError for an unknown label and TypeError for an incompatible type.
    """
    return _parse_label(value, Genre)


@lru_cache(maxsize=256)
def parse_theme(value: str | Theme) -> Theme:
    """Normalize a theme label and resolve known aliases.

    Raise ValueError for an unknown label and TypeError for an incompatible type.
    """
    if isinstance(value, Theme):
        return value
    if isinstance(value, StrEnum):
        raise TypeError(f'theme label belongs to another enum: {value!r}')
    if isinstance(value, str):
        normalized = _LABEL_SEPARATOR.sub('_', value.strip().casefold()).strip('_')
        if 'magical' in normalized and 'shift' in normalized:
            return Theme.MAGICAL_GENDER_SHIFT
        try:
            return Theme(normalized)
        except ValueError as error:
            raise ValueError(f'unsupported theme label: {value!r}') from error
    return _parse_label(value, Theme)


def safe_parse_genre(value: str | Genre) -> Genre | None:
    """Return the canonical genre if recognized, otherwise None."""
    try:
        return parse_genre(value)
    except (ValueError, TypeError):
        return None


def safe_parse_theme(value: str | Theme) -> Theme | None:
    """Return the canonical theme if recognized, otherwise None."""
    try:
        return parse_theme(value)
    except (ValueError, TypeError):
        return None


def _parse_label[Label: StrEnum](value: str | Label, enum: type[Label]) -> Label:
    if isinstance(value, enum):
        return value
    if isinstance(value, StrEnum):
        raise TypeError(f'{enum.__name__.lower()} label belongs to another enum: {value!r}')
    if not isinstance(value, str):
        raise TypeError(f'{enum.__name__.lower()} labels must be strings or enum members')
    key = _LABEL_SEPARATOR.sub('_', value.strip().casefold()).strip('_')
    try:
        return enum(key)
    except ValueError as error:
        raise ValueError(f'unsupported {enum.__name__.lower()} label: {value!r}') from error
