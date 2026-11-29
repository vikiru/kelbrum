"""Static clash flag definitions, token specs, and symmetric intra-layer matrices."""

from collections.abc import Iterable, Mapping
from enum import IntFlag, auto
from typing import Final

import msgspec

from anime_catalogue.taxonomy import Genre, Theme
from features.tags import Tag

# Severity tiers for intra-layer clash penalties.
HARD_CLASH: Final[float] = 0.72
MODERATE_CLASH: Final[float] = 0.82
MILD_CLASH: Final[float] = 0.90
TINY_NUDGE: Final[float] = 0.95

COMBINED_CLASH_FLOOR: Final[float] = 0.60
HIGH_COSINE_CLASH_FLOOR: Final[float] = 0.72
HIGH_COSINE_RELAX_THRESHOLD: Final[float] = 0.65


class ClashFlag(IntFlag):
    """Bitmask flags grouped strictly by orthogonal clash layer (fits in uint64)."""

    NONE = 0

    # --- Layer 2: Narrative Domain (27 flags) ---
    NARR_SPORTS_TEAM = auto()
    NARR_SPORTS_COMBAT = auto()
    NARR_SPORTS_RACING = auto()
    NARR_SPORTS_INDIVIDUAL = auto()
    NARR_SPORTS_ARTISTIC = auto()
    NARR_STRATEGY_GAMES = auto()
    NARR_CARD_BATTLERS = auto()
    NARR_CREATURE_TOY = auto()
    NARR_IDOL_SHOWBIZ = auto()
    NARR_MUSIC_BANDS = auto()
    NARR_STAGE_THEATER = auto()
    NARR_CULINARY_GOURMET = auto()
    NARR_VISUAL_ARTS = auto()
    NARR_OUTDOOR_HOBBIES = auto()
    NARR_PURE_SOL_IYASHIKEI = auto()
    NARR_COMEDY_GAG_PARODY = auto()
    NARR_BATTLE_SHONEN = auto()
    NARR_ISEKAI_LITRPG = auto()
    NARR_MECHA_SCIFI = auto()
    NARR_MAHOU_SHOUJO = auto()
    NARR_SUPERHERO_SAMURAI = auto()
    NARR_PSYCH_PHILO_TIME = auto()
    NARR_DETECTIVE_MYSTERY = auto()
    NARR_MEDICAL_LEGAL = auto()
    NARR_CRIME_ESPIONAGE = auto()
    NARR_DELINQUENTS_GANGS = auto()
    NARR_HORROR_SUPERNATURAL = auto()
    NARR_DISASTER_OUTBREAK = auto()
    NARR_DEATH_GAME_SURVIVAL = auto()
    NARR_WAR_MILITARY_POLITICAL = auto()
    NARR_EDUCATIONAL = auto()

    # --- Layer 3: Cast / Protagonist (7 flags) ---
    CAST_CHILD = auto()
    CAST_TEEN = auto()
    CAST_ADULT = auto()
    CAST_NON_HUMAN = auto()
    CAST_MALE_PROTAG = auto()
    CAST_FEMALE_PROTAG = auto()
    CAST_ENSEMBLE = auto()

    # --- Layer 4: Romance / Relationship (4 flags) ---
    REL_ROMANCE = auto()
    REL_HAREM = auto()
    REL_REVERSE_HAREM = auto()
    REL_PLATONIC_FAMILY = auto()

    # --- Layer 5: Setting / World (14 flags) ---
    SET_CONTEMP_URBAN_WORK = auto()
    SET_CONTEMP_SCHOOL_RURAL = auto()
    SET_HISTORICAL_EAST = auto()
    SET_HISTORICAL_WEST = auto()
    SET_ALT_HISTORY_STEAMPUNK = auto()
    SET_HIGH_FANTASY = auto()
    SET_ISEKAI_PORTAL = auto()
    SET_URBAN_SUPERNATURAL = auto()
    SET_AR_VR_SIMULATED = auto()
    SET_CYBERPUNK_FUTURISTIC = auto()
    SET_SPACE_OUTER_SPACE = auto()
    SET_POST_APOCALYPTIC = auto()
    SET_CLOSED_CONFINED = auto()
    SET_SPIRIT_AFTERLIFE_DREAM = auto()

    # --- Layer 6: Content Advisory (3 flags) ---
    CONT_GORE = auto()
    CONT_ECCHI = auto()
    CONT_CROSSDRESSING = auto()


class FlagSpec(msgspec.Struct, frozen=True):
    """Token membership predicate for activating a ClashFlag."""

    any_of: frozenset[str]
    none_of: frozenset[str] = frozenset()


FLAG_SPECS: Final[dict[ClashFlag, FlagSpec]] = {
    # Layer 2: Narrative Domain
    ClashFlag.NARR_SPORTS_TEAM: FlagSpec(
        frozenset(
            {
                Theme.TEAM_SPORTS,
                Tag.BASEBALL,
                Tag.BASKETBALL,
                Tag.VOLLEYBALL,
                Tag.SOCCER,
                Tag.AMERICAN_FOOTBALL,
                Tag.RUGBY,
                Tag.HOCKEY,
                Tag.WATER_POLO,
            }
        )
    ),
    ClashFlag.NARR_SPORTS_COMBAT: FlagSpec(
        frozenset({Theme.COMBAT_SPORTS, Tag.BOXING, Tag.WRESTLING, Tag.JUDO, Tag.KENDO, Tag.SUMO, Tag.FENCING})
    ),
    ClashFlag.NARR_SPORTS_RACING: FlagSpec(frozenset({Theme.RACING, Tag.MOTORSPORT})),
    ClashFlag.NARR_SPORTS_INDIVIDUAL: FlagSpec(
        frozenset(
            {
                Tag.TENNIS,
                Tag.BADMINTON,
                Tag.TABLE_TENNIS,
                Tag.SWIMMING,
                Tag.CYCLING,
                Tag.RUNNING,
                Tag.TRACK_AND_FIELD,
                Tag.GOLF,
                Tag.ARCHERY,
                Tag.BILLIARDS,
                Tag.SURFING,
                Tag.SKATEBOARDING,
                Tag.SKIING,
                Tag.SCUBA_DIVING,
                Tag.WEIGHTLIFTING,
            }
        )
    ),
    ClashFlag.NARR_SPORTS_ARTISTIC: FlagSpec(
        frozenset({Tag.FIGURE_SKATING, Tag.ICE_SKATING, Tag.GYMNASTICS, Tag.DANCING})
    ),
    ClashFlag.NARR_STRATEGY_GAMES: FlagSpec(
        frozenset(
            {
                Theme.STRATEGY_GAME,
                Tag.SHOGI,
                Tag.GO,
                Tag.MAHJONG,
                Tag.KARUTA,
                Tag.GAMBLING,
            }
        )
    ),
    ClashFlag.NARR_CARD_BATTLERS: FlagSpec(frozenset({Tag.CARD_BATTLING})),
    ClashFlag.NARR_CREATURE_TOY: FlagSpec(frozenset({Tag.CREATURE_TAMING, Tag.PARTNER_BATTLING, Tag.TOY_BATTLING})),
    ClashFlag.NARR_IDOL_SHOWBIZ: FlagSpec(
        frozenset({Theme.IDOLS_FEMALE, Theme.IDOLS_MALE, Theme.SHOWBIZ, Tag.VOICE_ACTING, Tag.MEDIA_PRODUCTION})
    ),
    ClashFlag.NARR_MUSIC_BANDS: FlagSpec(frozenset({Theme.MUSIC, Tag.MUSICAL_BAND, Tag.CLASSICAL_MUSIC})),
    ClashFlag.NARR_STAGE_THEATER: FlagSpec(frozenset({Theme.PERFORMING_ARTS, Tag.THEATER, Tag.RAKUGO})),
    ClashFlag.NARR_CULINARY_GOURMET: FlagSpec(
        frozenset({Genre.GOURMET, Tag.COOKING, Tag.BAKING, Tag.COOKING_COMPETITION})
    ),
    ClashFlag.NARR_VISUAL_ARTS: FlagSpec(
        frozenset({Theme.VISUAL_ARTS, Tag.PAINTING_DRAWING, Tag.PHOTOGRAPHY, Tag.CALLIGRAPHY, Tag.MANGA_ANIME_CREATION})
    ),
    ClashFlag.NARR_OUTDOOR_HOBBIES: FlagSpec(frozenset({Tag.CAMPING, Tag.FISHING, Tag.MOUNTAINEERING})),
    ClashFlag.NARR_PURE_SOL_IYASHIKEI: FlagSpec(
        frozenset({Genre.SLICE_OF_LIFE, Theme.IYASHIKEI, Theme.CGDCT, Tag.SLOW_LIFE}),
        none_of=frozenset(
            {Genre.HORROR, Theme.GORE, Tag.DEATH_GAME, Tag.WAR, Genre.ACTION, Theme.SUPER_POWER, Theme.MILITARY}
        ),
    ),
    ClashFlag.NARR_COMEDY_GAG_PARODY: FlagSpec(frozenset({Theme.GAG_HUMOR, Theme.PARODY, Tag.SATIRE})),
    ClashFlag.NARR_BATTLE_SHONEN: FlagSpec(
        frozenset(
            {
                Theme.MARTIAL_ARTS,
                Theme.SUPER_POWER,
                Tag.ABILITY_BATTLES,
                Tag.POWER_SYSTEM,
                Tag.CULTIVATION,
                Tag.WEAK_TO_STRONG,
            }
        )
    ),
    ClashFlag.NARR_ISEKAI_LITRPG: FlagSpec(
        frozenset(
            {
                Theme.ISEKAI,
                Theme.REINCARNATION,
                Theme.VILLAINESS,
                Tag.DUNGEON,
                Tag.ADVENTURING_PARTY,
                Tag.MONSTER_HUNTING,
                Tag.LEVELING,
                Tag.SYSTEM,
            }
        )
    ),
    ClashFlag.NARR_MECHA_SCIFI: FlagSpec(
        frozenset({Theme.MECHA, Tag.SPACE_OPERA, Tag.MILITARY_STRATEGY, Tag.ASTRONAUT})
    ),
    ClashFlag.NARR_MAHOU_SHOUJO: FlagSpec(frozenset({Theme.MAHOU_SHOUJO})),
    ClashFlag.NARR_SUPERHERO_SAMURAI: FlagSpec(
        frozenset({Tag.SUPERHERO, Tag.VIGILANTES, Theme.SAMURAI, Tag.NINJA, Tag.SWORDSMANSHIP})
    ),
    ClashFlag.NARR_PSYCH_PHILO_TIME: FlagSpec(
        frozenset(
            {
                Theme.TIME_TRAVEL,
                Tag.TIME_LOOP,
                Tag.TIME_LEAP,
                Tag.REGRESSION,
                Theme.PSYCHOLOGICAL,
                Tag.PHILOSOPHICAL,
                Genre.AVANT_GARDE,
                Tag.MEMORY_MANIPULATION,
                Tag.MIND_GAMES,
            }
        )
    ),
    ClashFlag.NARR_DETECTIVE_MYSTERY: FlagSpec(
        frozenset(
            {
                Genre.MYSTERY,
                Theme.DETECTIVE,
                Tag.INVESTIGATION,
                Tag.MURDER_MYSTERY,
                Tag.SOCIAL_DEDUCTION,
                Tag.SERIAL_KILLER,
                Tag.CONSPIRACY,
                Tag.CAT_AND_MOUSE,
                Tag.MIND_GAMES,
                Tag.LAW_ENFORCEMENT,
            }
        )
    ),
    ClashFlag.NARR_MEDICAL_LEGAL: FlagSpec(
        frozenset({Theme.MEDICAL, Tag.APOTHECARY, Tag.LAWYERS, Tag.LEGAL, Tag.FIREFIGHTER, Tag.JOURNALISM})
    ),
    ClashFlag.NARR_CRIME_ESPIONAGE: FlagSpec(
        frozenset(
            {
                Tag.ESPIONAGE,
                Tag.SPY,
                Tag.UNDERCOVER,
                Tag.HEIST,
                Tag.CRIME,
                Theme.ORGANIZED_CRIME,
                Tag.ASSASSIN,
                Tag.BOUNTY_HUNTER,
                Tag.MARKSMANSHIP,
            }
        )
    ),
    ClashFlag.NARR_DELINQUENTS_GANGS: FlagSpec(frozenset({Theme.DELINQUENTS, Tag.GANGS})),
    ClashFlag.NARR_HORROR_SUPERNATURAL: FlagSpec(
        frozenset({Genre.HORROR, Tag.BODY_HORROR, Tag.MONSTERIZATION, Tag.PREDATION, Tag.OCCULT, Tag.CURSE})
    ),
    ClashFlag.NARR_DISASTER_OUTBREAK: FlagSpec(frozenset({Tag.OUTBREAK, Tag.NATURAL_DISASTER, Tag.ZOMBIE})),
    ClashFlag.NARR_DEATH_GAME_SURVIVAL: FlagSpec(
        frozenset({Tag.DEATH_GAME, Tag.BATTLE_ROYALE, Tag.DEATHMATCH, Tag.GLADIATOR})
    ),
    ClashFlag.NARR_WAR_MILITARY_POLITICAL: FlagSpec(
        frozenset(
            {
                Tag.WAR,
                Theme.MILITARY,
                Tag.POLITICAL,
                Tag.POLITICAL_VIOLENCE,
                Tag.REBELLION,
                Tag.LIBERATION,
                Tag.KINGDOM_BUILDING,
            }
        )
    ),
    ClashFlag.NARR_EDUCATIONAL: FlagSpec(frozenset({Theme.EDUCATIONAL})),
    # Layer 3: Cast / Protagonist
    ClashFlag.CAST_CHILD: FlagSpec(
        frozenset({Tag.CHILD_PROTAGONIST}),
        none_of=frozenset({Tag.DARK, Theme.GORE, Genre.HORROR, Genre.ECCHI, Tag.BLEAK}),
    ),
    ClashFlag.CAST_TEEN: FlagSpec(frozenset({Tag.TEEN_PROTAGONIST})),
    ClashFlag.CAST_ADULT: FlagSpec(frozenset({Theme.ADULT_CAST, Tag.ADULT_PROTAGONIST})),
    ClashFlag.CAST_NON_HUMAN: FlagSpec(frozenset({Tag.NON_HUMAN_PROTAGONIST, Theme.ANTHROPOMORPHIC})),
    ClashFlag.CAST_MALE_PROTAG: FlagSpec(frozenset({Tag.MALE_PROTAGONIST})),
    ClashFlag.CAST_FEMALE_PROTAG: FlagSpec(frozenset({Tag.FEMALE_PROTAGONIST})),
    ClashFlag.CAST_ENSEMBLE: FlagSpec(frozenset({Tag.ENSEMBLE_CAST})),
    # Layer 4: Romance / Relationship
    ClashFlag.REL_ROMANCE: FlagSpec(
        frozenset(
            {
                Genre.ROMANCE,
                Theme.LOVE_POLYGON,
                Theme.LOVE_STATUS_QUO,
                Tag.ENEMIES_TO_LOVERS,
                Tag.AGE_GAP_ROMANCE,
                Tag.ARRANGED_MARRIAGE,
                Tag.FAKE_RELATIONSHIP,
                Tag.FORBIDDEN_ROMANCE,
                Tag.UNREQUITED_LOVE,
            }
        )
    ),
    ClashFlag.REL_HAREM: FlagSpec(frozenset({Theme.HAREM})),
    ClashFlag.REL_REVERSE_HAREM: FlagSpec(frozenset({Theme.REVERSE_HAREM})),
    ClashFlag.REL_PLATONIC_FAMILY: FlagSpec(
        frozenset({Tag.FOUND_FAMILY, Tag.FAMILY, Theme.CHILDCARE, Tag.SIBLINGS, Tag.FRIENDSHIP}),
        none_of=frozenset({Genre.ROMANCE, Theme.HAREM, Theme.REVERSE_HAREM, Genre.ECCHI}),
    ),
    # Layer 5: Setting / World
    ClashFlag.SET_CONTEMP_URBAN_WORK: FlagSpec(
        frozenset({Tag.URBAN_SETTING, Theme.WORKPLACE, Tag.WORK_LIFE, Tag.RESTAURANT_CAFE}),
        none_of=frozenset({Genre.FANTASY, Theme.ISEKAI, Genre.SCI_FI, Theme.HISTORICAL, Theme.SPACE}),
    ),
    ClashFlag.SET_CONTEMP_SCHOOL_RURAL: FlagSpec(
        frozenset({Theme.SCHOOL, Tag.ACADEMY, Tag.SCHOOL_CLUB, Tag.TRANSFER_STUDENT, Tag.COUNTRYSIDE}),
        none_of=frozenset({Genre.FANTASY, Theme.ISEKAI, Genre.SCI_FI, Theme.HISTORICAL, Theme.MYTHOLOGY}),
    ),
    ClashFlag.SET_HISTORICAL_EAST: FlagSpec(frozenset({Theme.HISTORICAL, Theme.SAMURAI})),
    ClashFlag.SET_HISTORICAL_WEST: FlagSpec(frozenset({Tag.MEDIEVAL, Tag.VICTORIAN, Tag.HISTORICAL_FIGURES})),
    ClashFlag.SET_ALT_HISTORY_STEAMPUNK: FlagSpec(frozenset({Tag.ALTERNATE_HISTORY, Tag.STEAMPUNK})),
    ClashFlag.SET_HIGH_FANTASY: FlagSpec(
        frozenset({Genre.FANTASY, Tag.DUNGEON, Theme.MYTHOLOGY, Tag.DRAGONS, Tag.FAIRIES, Tag.ALCHEMY})
    ),
    ClashFlag.SET_ISEKAI_PORTAL: FlagSpec(
        frozenset(
            {
                Theme.ISEKAI,
                Theme.REINCARNATION,
                Theme.VILLAINESS,
                Tag.SUMMONED_TO_ANOTHER_WORLD,
                Tag.TRANSMIGRATION,
                Tag.TRANSPORTED_INTO_FICTION,
                Tag.WORLD_HOPPING,
                Tag.REVERSE_ISEKAI,
            }
        )
    ),
    ClashFlag.SET_URBAN_SUPERNATURAL: FlagSpec(
        frozenset(
            {
                Theme.URBAN_FANTASY,
                Genre.SUPERNATURAL,
                Theme.VAMPIRE,
                Tag.YOKAI,
                Tag.EXORCISM,
                Tag.GHOSTS,
                Tag.SPIRIT_MANIFESTATION,
                Tag.WEREWOLVES,
                Tag.WITCH,
                Tag.UNDEAD,
                Tag.NECROMANCY,
                Tag.HIDDEN_NONHUMAN_SOCIETY,
                Tag.URBAN_LEGEND,
            }
        )
    ),
    ClashFlag.SET_AR_VR_SIMULATED: FlagSpec(
        frozenset(
            {
                Theme.VIDEO_GAME,
                Tag.ESPORTS,
                Tag.VIRTUAL_REALITY,
                Tag.AUGMENTED_REALITY,
                Tag.TRAPPED_IN_GAME,
                Tag.GAME_WORLD_BECOMES_REALITY,
            }
        )
    ),
    ClashFlag.SET_CYBERPUNK_FUTURISTIC: FlagSpec(
        frozenset({Tag.CYBERPUNK, Tag.ARTIFICIAL_INTELLIGENCE, Tag.CYBERNETICS, Tag.ANDROID})
    ),
    ClashFlag.SET_SPACE_OUTER_SPACE: FlagSpec(frozenset({Theme.SPACE, Tag.OUTER_SPACE})),
    ClashFlag.SET_POST_APOCALYPTIC: FlagSpec(
        frozenset({Tag.POST_APOCALYPTIC, Tag.APOCALYPSE, Tag.DYSTOPIAN, Tag.ENVIRONMENTAL_COLLAPSE})
    ),
    ClashFlag.SET_CLOSED_CONFINED: FlagSpec(
        frozenset({Tag.PRISON_SETTING, Tag.CLOSED_SOCIETY, Tag.UNDERGROUND_SETTING, Tag.UNDERWATER_SETTING})
    ),
    ClashFlag.SET_SPIRIT_AFTERLIFE_DREAM: FlagSpec(
        frozenset({Tag.AFTERLIFE, Tag.SPIRIT_WORLD, Tag.DREAM_WORLDS, Tag.PARALLEL_WORLDS})
    ),
    # Layer 6: Content Advisory
    ClashFlag.CONT_GORE: FlagSpec(frozenset({Theme.GORE, Tag.BODY_HORROR})),
    ClashFlag.CONT_ECCHI: FlagSpec(frozenset({Genre.ECCHI})),
    ClashFlag.CONT_CROSSDRESSING: FlagSpec(frozenset({Theme.CROSSDRESSING})),
}

# Macro-groups for concise, symmetric Layer 2 (Narrative) and Layer 5 (Setting) clash tables.
_NARR_LIGHT_EVERYDAY: Final[tuple[ClashFlag, ...]] = (
    ClashFlag.NARR_SPORTS_TEAM,
    ClashFlag.NARR_SPORTS_COMBAT,
    ClashFlag.NARR_SPORTS_RACING,
    ClashFlag.NARR_SPORTS_INDIVIDUAL,
    ClashFlag.NARR_SPORTS_ARTISTIC,
    ClashFlag.NARR_IDOL_SHOWBIZ,
    ClashFlag.NARR_MUSIC_BANDS,
    ClashFlag.NARR_STAGE_THEATER,
    ClashFlag.NARR_CULINARY_GOURMET,
    ClashFlag.NARR_VISUAL_ARTS,
    ClashFlag.NARR_OUTDOOR_HOBBIES,
    ClashFlag.NARR_PURE_SOL_IYASHIKEI,
)
_NARR_DARK_HIGH_STAKES: Final[tuple[ClashFlag, ...]] = (
    ClashFlag.NARR_HORROR_SUPERNATURAL,
    ClashFlag.NARR_DISASTER_OUTBREAK,
    ClashFlag.NARR_DEATH_GAME_SURVIVAL,
    ClashFlag.NARR_WAR_MILITARY_POLITICAL,
)
_NARR_ACTION_FANTASY: Final[tuple[ClashFlag, ...]] = (
    ClashFlag.NARR_BATTLE_SHONEN,
    ClashFlag.NARR_ISEKAI_LITRPG,
    ClashFlag.NARR_MECHA_SCIFI,
    ClashFlag.NARR_SUPERHERO_SAMURAI,
)
_NARR_SPORTS_ALL: Final[tuple[ClashFlag, ...]] = (
    ClashFlag.NARR_SPORTS_TEAM,
    ClashFlag.NARR_SPORTS_COMBAT,
    ClashFlag.NARR_SPORTS_RACING,
    ClashFlag.NARR_SPORTS_INDIVIDUAL,
    ClashFlag.NARR_SPORTS_ARTISTIC,
)

_SET_GROUNDED: Final[tuple[ClashFlag, ...]] = (
    ClashFlag.SET_CONTEMP_URBAN_WORK,
    ClashFlag.SET_CONTEMP_SCHOOL_RURAL,
)
_SET_HISTORICAL: Final[tuple[ClashFlag, ...]] = (
    ClashFlag.SET_HISTORICAL_EAST,
    ClashFlag.SET_HISTORICAL_WEST,
)
_SET_SPECULATIVE: Final[tuple[ClashFlag, ...]] = (
    ClashFlag.SET_HIGH_FANTASY,
    ClashFlag.SET_ISEKAI_PORTAL,
    ClashFlag.SET_CYBERPUNK_FUTURISTIC,
    ClashFlag.SET_SPACE_OUTER_SPACE,
)


def _build_symmetric_matrix(
    entries: Iterable[tuple[ClashFlag, ClashFlag, float]],
) -> dict[tuple[ClashFlag, ClashFlag], float]:
    matrix: dict[tuple[ClashFlag, ClashFlag], float] = {}
    for left, right, penalty in entries:
        if left is right:
            continue
        current = matrix.get((left, right), 1.0)
        if penalty < current:
            matrix[(left, right)] = penalty
            matrix[(right, left)] = penalty
    return matrix


def _narrative_clash_entries() -> list[tuple[ClashFlag, ClashFlag, float]]:
    entries: list[tuple[ClashFlag, ClashFlag, float]] = []
    for light in _NARR_LIGHT_EVERYDAY:
        entries.extend((light, dark, HARD_CLASH) for dark in _NARR_DARK_HIGH_STAKES)
        entries.extend((light, action, MODERATE_CLASH) for action in _NARR_ACTION_FANTASY)
    for sport in _NARR_SPORTS_ALL:
        if sport is not ClashFlag.NARR_SPORTS_ARTISTIC:
            entries.append((sport, ClashFlag.NARR_IDOL_SHOWBIZ, MILD_CLASH))
        entries.append((sport, ClashFlag.NARR_CULINARY_GOURMET, MILD_CLASH))
        entries.append((sport, ClashFlag.NARR_DETECTIVE_MYSTERY, MODERATE_CLASH))
        entries.append((sport, ClashFlag.NARR_CRIME_ESPIONAGE, MODERATE_CLASH))
    for dark in _NARR_DARK_HIGH_STAKES:
        entries.append((ClashFlag.NARR_CREATURE_TOY, dark, HARD_CLASH))
        entries.append((ClashFlag.NARR_CARD_BATTLERS, dark, HARD_CLASH))
        entries.append((ClashFlag.NARR_COMEDY_GAG_PARODY, dark, MODERATE_CLASH))
    # Distinct sport sub-families (e.g., team ball sports vs racing vs combat)
    entries.append((ClashFlag.NARR_SPORTS_TEAM, ClashFlag.NARR_SPORTS_COMBAT, MILD_CLASH))
    entries.append((ClashFlag.NARR_SPORTS_TEAM, ClashFlag.NARR_SPORTS_RACING, MILD_CLASH))
    entries.append((ClashFlag.NARR_SPORTS_COMBAT, ClashFlag.NARR_SPORTS_RACING, MILD_CLASH))
    # Empirically validated low-co-occurrence domain clashes (lift <= 0.38x across canonical.parquet)
    entries.extend(
        (
            (ClashFlag.NARR_STRATEGY_GAMES, ClashFlag.NARR_HORROR_SUPERNATURAL, 0.82),
            (ClashFlag.NARR_STRATEGY_GAMES, ClashFlag.NARR_PURE_SOL_IYASHIKEI, 0.82),
            (ClashFlag.NARR_MAHOU_SHOUJO, ClashFlag.NARR_CRIME_ESPIONAGE, 0.82),
            (ClashFlag.NARR_MAHOU_SHOUJO, ClashFlag.NARR_WAR_MILITARY_POLITICAL, 0.82),
            (ClashFlag.NARR_DETECTIVE_MYSTERY, ClashFlag.NARR_PURE_SOL_IYASHIKEI, 0.82),
            (ClashFlag.NARR_DETECTIVE_MYSTERY, ClashFlag.NARR_IDOL_SHOWBIZ, 0.82),
            (ClashFlag.NARR_CRIME_ESPIONAGE, ClashFlag.NARR_PURE_SOL_IYASHIKEI, 0.82),
            (ClashFlag.NARR_PSYCH_PHILO_TIME, ClashFlag.NARR_PURE_SOL_IYASHIKEI, 0.82),
            (ClashFlag.NARR_PSYCH_PHILO_TIME, ClashFlag.NARR_IDOL_SHOWBIZ, 0.82),
            (ClashFlag.NARR_DELINQUENTS_GANGS, ClashFlag.NARR_IDOL_SHOWBIZ, 0.82),
            (ClashFlag.NARR_DELINQUENTS_GANGS, ClashFlag.NARR_ISEKAI_LITRPG, 0.85),
            (ClashFlag.NARR_SPORTS_COMBAT, ClashFlag.NARR_PURE_SOL_IYASHIKEI, 0.82),
            (ClashFlag.NARR_CREATURE_TOY, ClashFlag.NARR_IDOL_SHOWBIZ, 0.82),
            (ClashFlag.NARR_CREATURE_TOY, ClashFlag.NARR_MUSIC_BANDS, 0.85),
            (ClashFlag.NARR_CREATURE_TOY, ClashFlag.NARR_CRIME_ESPIONAGE, 0.82),
            (ClashFlag.NARR_CARD_BATTLERS, ClashFlag.NARR_PURE_SOL_IYASHIKEI, 0.82),
            (ClashFlag.NARR_SPORTS_RACING, ClashFlag.NARR_PSYCH_PHILO_TIME, 0.85),
            (ClashFlag.NARR_MECHA_SCIFI, ClashFlag.NARR_DELINQUENTS_GANGS, 0.85),
            (ClashFlag.NARR_CULINARY_GOURMET, ClashFlag.NARR_DETECTIVE_MYSTERY, 0.85),
            (ClashFlag.NARR_SPORTS_TEAM, ClashFlag.NARR_MUSIC_BANDS, 0.88),
        )
    )
    return entries


def _setting_clash_entries() -> list[tuple[ClashFlag, ClashFlag, float]]:
    entries: list[tuple[ClashFlag, ClashFlag, float]] = []
    for grounded in _SET_GROUNDED:
        entries.extend((grounded, speculative, MILD_CLASH) for speculative in _SET_SPECULATIVE)
        entries.extend((grounded, historical, 0.92) for historical in _SET_HISTORICAL)
    for historical in _SET_HISTORICAL:
        entries.append((historical, ClashFlag.SET_CYBERPUNK_FUTURISTIC, MILD_CLASH))
        entries.append((historical, ClashFlag.SET_SPACE_OUTER_SPACE, MILD_CLASH))
        entries.append((historical, ClashFlag.SET_AR_VR_SIMULATED, MILD_CLASH))
    entries.extend(
        (
            (ClashFlag.SET_POST_APOCALYPTIC, ClashFlag.SET_CONTEMP_SCHOOL_RURAL, 0.88),
            (ClashFlag.SET_ISEKAI_PORTAL, ClashFlag.SET_CYBERPUNK_FUTURISTIC, MILD_CLASH),
            (ClashFlag.SET_ISEKAI_PORTAL, ClashFlag.SET_SPACE_OUTER_SPACE, MILD_CLASH),
            (ClashFlag.SET_URBAN_SUPERNATURAL, ClashFlag.SET_SPACE_OUTER_SPACE, MILD_CLASH),
        )
    )
    return entries


_NARRATIVE_MATRIX: Final[Mapping[tuple[ClashFlag, ClashFlag], float]] = _build_symmetric_matrix(
    _narrative_clash_entries()
)
_SETTING_MATRIX: Final[Mapping[tuple[ClashFlag, ClashFlag], float]] = _build_symmetric_matrix(_setting_clash_entries())
_CAST_AGE_MATRIX: Final[Mapping[tuple[ClashFlag, ClashFlag], float]] = _build_symmetric_matrix(
    (
        (ClashFlag.CAST_CHILD, ClashFlag.CAST_ADULT, MODERATE_CLASH),
        (ClashFlag.CAST_CHILD, ClashFlag.CAST_TEEN, 0.92),
        (ClashFlag.CAST_TEEN, ClashFlag.CAST_ADULT, 0.94),
    )
)

_NARRATIVE_FLAGS: Final[tuple[ClashFlag, ...]] = tuple(
    flag
    for flag in ClashFlag
    if flag is not ClashFlag.NONE and flag is not ClashFlag.NARR_EDUCATIONAL and (flag.name or '').startswith('NARR_')
)
_SETTING_FLAGS: Final[tuple[ClashFlag, ...]] = tuple(
    flag for flag in ClashFlag if flag is not ClashFlag.NONE and (flag.name or '').startswith('SET_')
)
_CAST_AGE_FLAGS: Final[tuple[ClashFlag, ...]] = (
    ClashFlag.CAST_CHILD,
    ClashFlag.CAST_TEEN,
    ClashFlag.CAST_ADULT,
)


def _combine_flag_bits(flags: Iterable[ClashFlag]) -> int:
    bits = 0
    for flag in flags:
        bits |= int(flag)
    return bits


_NARR_LAYER_BITS: Final[int] = _combine_flag_bits(_NARRATIVE_FLAGS)
_SET_LAYER_BITS: Final[int] = _combine_flag_bits(_SETTING_FLAGS)
_CAST_AGE_BITS: Final[int] = _combine_flag_bits(_CAST_AGE_FLAGS)
