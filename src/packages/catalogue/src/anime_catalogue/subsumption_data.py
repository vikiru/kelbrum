"""Static ontology tables for the typed subsumption DAG and sibling transfer."""

from dataclasses import dataclass
from typing import Final

from anime_catalogue.tags import Tag
from anime_catalogue.taxonomy import Genre, Theme

type TaxonomyToken = Genre | Theme | Tag
type TokenKey = tuple[type[TaxonomyToken], TaxonomyToken]


@dataclass(frozen=True, slots=True)
class SubsumptionEdge:
    """Directed is-a edge where a child concept is subsumed by a parent hypernym."""

    child: TaxonomyToken
    parent: TaxonomyToken


@dataclass(frozen=True, slots=True)
class SiblingCluster:
    """Explicit cluster of interchangeable leaf concepts eligible for bounded sibling transfer."""

    name: str
    transfer: float
    members: frozenset[TaxonomyToken]

    def __post_init__(self) -> None:
        if not 0.0 < self.transfer <= 1.0:
            raise ValueError(f'SiblingCluster {self.name!r} transfer must be in (0, 1], got {self.transfer}')


@dataclass(frozen=True, slots=True)
class SiblingEdge:
    """Explicit pairwise sibling transfer edge between two distinct leaf concepts."""

    left: TaxonomyToken
    right: TaxonomyToken
    transfer: float
    name: str

    def __post_init__(self) -> None:
        if not 0.0 < self.transfer <= 1.0:
            raise ValueError(f'SiblingEdge {self.name!r} transfer must be in (0, 1], got {self.transfer}')


# Complete taxonomy hypernym subsumption graph (Job A: anti-double-counting & hypernym marking).
# Every edge satisfies strict child => parent semantics with zero transitive redundancy.
_SUBSUMPTION_EDGES: Final[tuple[SubsumptionEdge, ...]] = (
    # --- Sports & Athletics Hierarchy ---
    # Team Sports
    SubsumptionEdge(child=Tag.BASEBALL, parent=Theme.TEAM_SPORTS),
    SubsumptionEdge(child=Tag.VOLLEYBALL, parent=Theme.TEAM_SPORTS),
    SubsumptionEdge(child=Tag.BASKETBALL, parent=Theme.TEAM_SPORTS),
    SubsumptionEdge(child=Tag.SOCCER, parent=Theme.TEAM_SPORTS),
    SubsumptionEdge(child=Tag.AMERICAN_FOOTBALL, parent=Theme.TEAM_SPORTS),
    SubsumptionEdge(child=Tag.RUGBY, parent=Theme.TEAM_SPORTS),
    SubsumptionEdge(child=Tag.HOCKEY, parent=Theme.TEAM_SPORTS),
    SubsumptionEdge(child=Tag.WATER_POLO, parent=Theme.TEAM_SPORTS),
    SubsumptionEdge(child=Theme.TEAM_SPORTS, parent=Genre.SPORTS),
    # Racket / Solo Athletics
    SubsumptionEdge(child=Tag.TENNIS, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.BADMINTON, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.TABLE_TENNIS, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.CYCLING, parent=Theme.RACING),
    SubsumptionEdge(child=Tag.RUNNING, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.SWIMMING, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.TRACK_AND_FIELD, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.FIGURE_SKATING, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.FIGURE_SKATING, parent=Theme.PERFORMING_ARTS),
    SubsumptionEdge(child=Tag.ICE_SKATING, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.GYMNASTICS, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.GOLF, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.SURFING, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.SKATEBOARDING, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.SKIING, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.WEIGHTLIFTING, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.FENCING, parent=Genre.SPORTS),
    SubsumptionEdge(child=Tag.BILLIARDS, parent=Genre.SPORTS),
    # Combat Sports & Martial Arts
    SubsumptionEdge(child=Tag.BOXING, parent=Theme.COMBAT_SPORTS),
    SubsumptionEdge(child=Tag.WRESTLING, parent=Theme.COMBAT_SPORTS),
    SubsumptionEdge(child=Tag.JUDO, parent=Theme.COMBAT_SPORTS),
    SubsumptionEdge(child=Tag.JUDO, parent=Theme.MARTIAL_ARTS),
    SubsumptionEdge(child=Tag.KENDO, parent=Theme.COMBAT_SPORTS),
    SubsumptionEdge(child=Tag.SUMO, parent=Theme.COMBAT_SPORTS),
    SubsumptionEdge(child=Tag.SUMO, parent=Theme.MARTIAL_ARTS),
    SubsumptionEdge(child=Theme.COMBAT_SPORTS, parent=Genre.SPORTS),
    SubsumptionEdge(child=Theme.MARTIAL_ARTS, parent=Genre.ACTION),
    # Automotive / Racing / Motorsport
    SubsumptionEdge(child=Tag.MOTORSPORT, parent=Theme.RACING),
    SubsumptionEdge(child=Theme.RACING, parent=Genre.SPORTS),
    # --- Performing Arts & Creative Professions Hierarchy ---
    SubsumptionEdge(child=Tag.THEATER, parent=Theme.PERFORMING_ARTS),
    SubsumptionEdge(child=Tag.DANCING, parent=Theme.PERFORMING_ARTS),
    SubsumptionEdge(child=Tag.RAKUGO, parent=Theme.PERFORMING_ARTS),
    SubsumptionEdge(child=Tag.CLASSICAL_MUSIC, parent=Theme.MUSIC),
    SubsumptionEdge(child=Tag.MUSICAL_BAND, parent=Theme.MUSIC),
    SubsumptionEdge(child=Theme.IDOLS_FEMALE, parent=Theme.MUSIC),
    SubsumptionEdge(child=Theme.IDOLS_MALE, parent=Theme.MUSIC),
    SubsumptionEdge(child=Theme.IDOLS_FEMALE, parent=Theme.SHOWBIZ),
    SubsumptionEdge(child=Theme.IDOLS_MALE, parent=Theme.SHOWBIZ),
    SubsumptionEdge(child=Tag.PAINTING_DRAWING, parent=Theme.VISUAL_ARTS),
    SubsumptionEdge(child=Tag.MANGA_ANIME_CREATION, parent=Theme.VISUAL_ARTS),
    SubsumptionEdge(child=Tag.MANGA_ANIME_CREATION, parent=Tag.MEDIA_PRODUCTION),
    SubsumptionEdge(child=Tag.PHOTOGRAPHY, parent=Theme.VISUAL_ARTS),
    SubsumptionEdge(child=Tag.CALLIGRAPHY, parent=Theme.VISUAL_ARTS),
    SubsumptionEdge(child=Tag.VOICE_ACTING, parent=Theme.SHOWBIZ),
    # --- Speculative / Sci-Fi / Cybernetics Hierarchy ---
    SubsumptionEdge(child=Tag.CYBERPUNK, parent=Genre.SCI_FI),
    SubsumptionEdge(child=Tag.POST_APOCALYPTIC, parent=Genre.SCI_FI),
    SubsumptionEdge(child=Tag.SPACE_OPERA, parent=Tag.OUTER_SPACE),
    SubsumptionEdge(child=Tag.OUTER_SPACE, parent=Theme.SPACE),
    SubsumptionEdge(child=Tag.ASTRONAUT, parent=Theme.SPACE),
    SubsumptionEdge(child=Tag.CYBERNETICS, parent=Genre.SCI_FI),
    SubsumptionEdge(child=Tag.ARTIFICIAL_INTELLIGENCE, parent=Genre.SCI_FI),
    SubsumptionEdge(child=Tag.ANDROID, parent=Genre.SCI_FI),
    SubsumptionEdge(child=Tag.ALIENS, parent=Genre.SCI_FI),
    SubsumptionEdge(child=Tag.CLONING, parent=Genre.SCI_FI),
    SubsumptionEdge(child=Tag.VIRTUAL_REALITY, parent=Genre.SCI_FI),
    SubsumptionEdge(child=Tag.AUGMENTED_REALITY, parent=Genre.SCI_FI),
    SubsumptionEdge(child=Theme.SPACE, parent=Genre.SCI_FI),
    SubsumptionEdge(child=Tag.TIME_LOOP, parent=Theme.TIME_TRAVEL),
    SubsumptionEdge(child=Tag.TIME_LEAP, parent=Theme.TIME_TRAVEL),
    SubsumptionEdge(child=Tag.REGRESSION, parent=Theme.TIME_TRAVEL),
    SubsumptionEdge(child=Theme.MECHA, parent=Genre.SCI_FI),
    # --- Virtual Reality / Gaming Worlds Hierarchy ---
    SubsumptionEdge(child=Tag.ESPORTS, parent=Theme.VIDEO_GAME),
    SubsumptionEdge(child=Tag.TRAPPED_IN_GAME, parent=Theme.VIDEO_GAME),
    SubsumptionEdge(child=Tag.GAME_WORLD_BECOMES_REALITY, parent=Theme.VIDEO_GAME),
    # --- Strategy Games & Tabletop Hierarchy ---
    SubsumptionEdge(child=Tag.SHOGI, parent=Theme.STRATEGY_GAME),
    SubsumptionEdge(child=Tag.GO, parent=Theme.STRATEGY_GAME),
    SubsumptionEdge(child=Tag.MAHJONG, parent=Theme.STRATEGY_GAME),
    SubsumptionEdge(child=Tag.KARUTA, parent=Theme.STRATEGY_GAME),
    SubsumptionEdge(child=Tag.CARD_BATTLING, parent=Theme.STRATEGY_GAME),
    # --- Historical / Period Settings Hierarchy ---
    SubsumptionEdge(child=Tag.MEDIEVAL, parent=Theme.HISTORICAL),
    SubsumptionEdge(child=Tag.VICTORIAN, parent=Theme.HISTORICAL),
    SubsumptionEdge(child=Theme.SAMURAI, parent=Theme.HISTORICAL),
    # --- Fantasy Systems, Dungeon Crawling & Isekai Hierarchy ---
    SubsumptionEdge(child=Theme.ISEKAI, parent=Genre.FANTASY),
    SubsumptionEdge(child=Theme.VILLAINESS, parent=Genre.FANTASY),
    SubsumptionEdge(child=Tag.TRANSMIGRATION, parent=Theme.ISEKAI),
    SubsumptionEdge(child=Tag.SUMMONED_TO_ANOTHER_WORLD, parent=Theme.ISEKAI),
    SubsumptionEdge(child=Tag.TRANSPORTED_INTO_FICTION, parent=Theme.ISEKAI),
    SubsumptionEdge(child=Theme.MAHOU_SHOUJO, parent=Genre.FANTASY),
    SubsumptionEdge(child=Theme.URBAN_FANTASY, parent=Genre.FANTASY),
    SubsumptionEdge(child=Tag.CULTIVATION, parent=Genre.FANTASY),
    SubsumptionEdge(child=Tag.CULTIVATION, parent=Theme.MARTIAL_ARTS),
    SubsumptionEdge(child=Tag.CULTIVATION, parent=Tag.POWER_SYSTEM),
    SubsumptionEdge(child=Tag.DUNGEON, parent=Genre.FANTASY),
    SubsumptionEdge(child=Tag.ADVENTURING_PARTY, parent=Genre.FANTASY),
    SubsumptionEdge(child=Tag.ADVENTURING_PARTY, parent=Genre.ADVENTURE),
    SubsumptionEdge(child=Tag.GUILDS, parent=Genre.FANTASY),
    SubsumptionEdge(child=Tag.ALCHEMY, parent=Genre.FANTASY),
    SubsumptionEdge(child=Tag.SUMMONING, parent=Genre.FANTASY),
    SubsumptionEdge(child=Tag.DRAGONS, parent=Genre.FANTASY),
    SubsumptionEdge(child=Tag.FAIRIES, parent=Genre.FANTASY),
    SubsumptionEdge(child=Tag.WITCH, parent=Genre.FANTASY),
    SubsumptionEdge(child=Tag.TOWER_CLIMBING, parent=Genre.FANTASY),
    SubsumptionEdge(child=Tag.TOWER_CLIMBING, parent=Tag.TRIALS),
    # --- Supernatural Entities, Spirits & Occult Hierarchy ---
    SubsumptionEdge(child=Theme.MYTHOLOGY, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.GODS, parent=Theme.MYTHOLOGY),
    SubsumptionEdge(child=Theme.VAMPIRE, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.ZOMBIE, parent=Tag.UNDEAD),
    SubsumptionEdge(child=Tag.UNDEAD, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.NECROMANCY, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.YOKAI, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.SPIRIT_WORLD, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.SPIRIT_MANIFESTATION, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.SPIRIT_MANIFESTATION, parent=Theme.SUPER_POWER),
    SubsumptionEdge(child=Tag.EXORCISM, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.GHOSTS, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.WEREWOLVES, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.WEREWOLVES, parent=Tag.SHAPESHIFTING),
    SubsumptionEdge(child=Tag.OCCULT, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.CURSE, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.POSSESSION, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.AFTERLIFE, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.URBAN_LEGEND, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.SUPERNATURAL_ENCOUNTERS, parent=Genre.SUPERNATURAL),
    SubsumptionEdge(child=Tag.HUMAN_NONHUMAN_CONFLICT, parent=Tag.INTERSPECIES_CONFLICT),
    # --- Superpower, Powers & Superheroics Hierarchy ---
    SubsumptionEdge(child=Tag.ELEMENTAL_POWERS, parent=Theme.SUPER_POWER),
    SubsumptionEdge(child=Tag.GRANTED_POWER, parent=Theme.SUPER_POWER),
    SubsumptionEdge(child=Tag.SEALED_POWER, parent=Theme.SUPER_POWER),
    SubsumptionEdge(child=Tag.POWER_SYSTEM, parent=Theme.SUPER_POWER),
    SubsumptionEdge(child=Tag.PSYCHIC, parent=Theme.SUPER_POWER),
    SubsumptionEdge(child=Tag.PRECOGNITION, parent=Theme.SUPER_POWER),
    SubsumptionEdge(child=Tag.SUPERHERO, parent=Theme.SUPER_POWER),
    SubsumptionEdge(child=Tag.TRANSFORMATION, parent=Theme.SUPER_POWER),
    # --- Military & Strategic Warfare Hierarchy ---
    SubsumptionEdge(child=Tag.MILITARY_STRATEGY, parent=Theme.MILITARY),
    SubsumptionEdge(child=Tag.MILITARY_STRATEGY, parent=Tag.WAR),
    SubsumptionEdge(child=Theme.MILITARY, parent=Genre.ACTION),
    # --- Combat Disciplines & Martial Action Hierarchy ---
    SubsumptionEdge(child=Tag.SWORDSMANSHIP, parent=Genre.ACTION),
    SubsumptionEdge(child=Tag.MARKSMANSHIP, parent=Genre.ACTION),
    SubsumptionEdge(child=Tag.ABILITY_BATTLES, parent=Genre.ACTION),
    SubsumptionEdge(child=Tag.BATTLE_ROYALE, parent=Genre.ACTION),
    SubsumptionEdge(child=Tag.BATTLE_ROYALE, parent=Theme.SURVIVAL),
    SubsumptionEdge(child=Tag.DEATHMATCH, parent=Genre.ACTION),
    SubsumptionEdge(child=Tag.GLADIATOR, parent=Genre.ACTION),
    SubsumptionEdge(child=Tag.MONSTER_HUNTING, parent=Genre.ACTION),
    SubsumptionEdge(child=Tag.MONSTER_HUNTING, parent=Tag.MONSTERS),
    SubsumptionEdge(child=Tag.NINJA, parent=Genre.ACTION),
    SubsumptionEdge(child=Tag.BOUNTY_HUNTER, parent=Genre.ACTION),
    SubsumptionEdge(child=Tag.ASSASSIN, parent=Genre.ACTION),
    SubsumptionEdge(child=Tag.REBELLION, parent=Genre.ACTION),
    SubsumptionEdge(child=Tag.LIBERATION, parent=Genre.ACTION),
    SubsumptionEdge(child=Tag.VIGILANTES, parent=Genre.ACTION),
    # --- Dark / Horror / Psychological / Threat Hierarchy ---
    SubsumptionEdge(child=Tag.BODY_HORROR, parent=Genre.HORROR),
    SubsumptionEdge(child=Tag.BLEAK, parent=Tag.DARK),
    SubsumptionEdge(child=Tag.ACTS_OF_TERROR, parent=Genre.SUSPENSE),
    SubsumptionEdge(child=Tag.THRILLER, parent=Genre.SUSPENSE),
    SubsumptionEdge(child=Tag.MIND_GAMES, parent=Theme.PSYCHOLOGICAL),
    SubsumptionEdge(child=Tag.SOCIAL_DEDUCTION, parent=Tag.MIND_GAMES),
    SubsumptionEdge(child=Tag.SOCIAL_DEDUCTION, parent=Genre.MYSTERY),
    SubsumptionEdge(child=Tag.MIND_CONTROL, parent=Theme.PSYCHOLOGICAL),
    SubsumptionEdge(child=Tag.MEMORY_MANIPULATION, parent=Theme.PSYCHOLOGICAL),
    SubsumptionEdge(child=Tag.CAT_AND_MOUSE, parent=Theme.PSYCHOLOGICAL),
    SubsumptionEdge(child=Tag.KINGDOM_BUILDING, parent=Tag.POLITICAL),
    # --- Investigative, Mystery, Crime & Espionage Hierarchy ---
    SubsumptionEdge(child=Theme.DETECTIVE, parent=Genre.MYSTERY),
    SubsumptionEdge(child=Tag.INVESTIGATION, parent=Genre.MYSTERY),
    SubsumptionEdge(child=Tag.MURDER_MYSTERY, parent=Tag.INVESTIGATION),
    SubsumptionEdge(child=Tag.MURDER_MYSTERY, parent=Tag.CRIME),
    SubsumptionEdge(child=Tag.SERIAL_KILLER, parent=Tag.INVESTIGATION),
    SubsumptionEdge(child=Tag.SERIAL_KILLER, parent=Tag.CRIME),
    SubsumptionEdge(child=Tag.PROCEDURAL, parent=Tag.INVESTIGATION),
    SubsumptionEdge(child=Tag.NOIR, parent=Tag.CRIME),
    SubsumptionEdge(child=Tag.SPY, parent=Tag.ESPIONAGE),
    SubsumptionEdge(child=Tag.UNDERCOVER, parent=Tag.HIDDEN_IDENTITY),
    SubsumptionEdge(child=Tag.LAWYERS, parent=Tag.LEGAL),
    SubsumptionEdge(child=Tag.DEATH_GAME, parent=Theme.HIGH_STAKES_GAME),
    SubsumptionEdge(child=Tag.DEATH_GAME, parent=Theme.SURVIVAL),
    SubsumptionEdge(child=Tag.GAMBLING, parent=Theme.HIGH_STAKES_GAME),
    SubsumptionEdge(child=Theme.HIGH_STAKES_GAME, parent=Genre.SUSPENSE),
    SubsumptionEdge(child=Tag.PIRATES, parent=Genre.ADVENTURE),
    SubsumptionEdge(child=Tag.TREASURE_HUNTING, parent=Genre.ADVENTURE),
    SubsumptionEdge(child=Tag.JOURNEY, parent=Genre.ADVENTURE),
    # --- Culinary Arts & Gourmet Hierarchy ---
    SubsumptionEdge(child=Tag.COOKING, parent=Genre.GOURMET),
    SubsumptionEdge(child=Tag.COOKING_COMPETITION, parent=Tag.COOKING),
    SubsumptionEdge(child=Tag.BAKING, parent=Tag.COOKING),
    SubsumptionEdge(child=Tag.RESTAURANT_CAFE, parent=Theme.WORKPLACE),
    # --- Workplace, Professions & Vocations Hierarchy ---
    SubsumptionEdge(child=Tag.WORK_LIFE, parent=Theme.WORKPLACE),
    SubsumptionEdge(child=Tag.JOURNALISM, parent=Theme.WORKPLACE),
    SubsumptionEdge(child=Tag.LEGAL, parent=Theme.WORKPLACE),
    SubsumptionEdge(child=Tag.FIREFIGHTER, parent=Theme.WORKPLACE),
    SubsumptionEdge(child=Tag.MEDIA_PRODUCTION, parent=Theme.WORKPLACE),
    SubsumptionEdge(child=Tag.APOTHECARY, parent=Theme.MEDICAL),
    # --- School & Institutional Settings Hierarchy ---
    SubsumptionEdge(child=Tag.ACADEMY, parent=Theme.SCHOOL),
    SubsumptionEdge(child=Tag.SCHOOL_CLUB, parent=Theme.SCHOOL),
    SubsumptionEdge(child=Tag.ACADEMIC_COMPETITION, parent=Theme.SCHOOL),
    SubsumptionEdge(child=Tag.TRANSFER_STUDENT, parent=Theme.SCHOOL),
    # --- Lighthearted / Iyashikei / Comedy / Survival Hierarchy ---
    SubsumptionEdge(child=Theme.GAG_HUMOR, parent=Genre.COMEDY),
    SubsumptionEdge(child=Theme.PARODY, parent=Genre.COMEDY),
    SubsumptionEdge(child=Tag.SATIRE, parent=Genre.COMEDY),
    SubsumptionEdge(child=Tag.ABSURDIST, parent=Genre.COMEDY),
    SubsumptionEdge(child=Theme.CGDCT, parent=Genre.SLICE_OF_LIFE),
    SubsumptionEdge(child=Theme.CHILDCARE, parent=Genre.SLICE_OF_LIFE),
    SubsumptionEdge(child=Theme.PETS, parent=Genre.SLICE_OF_LIFE),
    SubsumptionEdge(child=Theme.IYASHIKEI, parent=Genre.SLICE_OF_LIFE),
    SubsumptionEdge(child=Tag.AGRICULTURE, parent=Genre.SLICE_OF_LIFE),
    SubsumptionEdge(child=Tag.CAMPING, parent=Genre.SLICE_OF_LIFE),
    SubsumptionEdge(child=Tag.FISHING, parent=Genre.SLICE_OF_LIFE),
    SubsumptionEdge(child=Tag.OUTBREAK, parent=Theme.SURVIVAL),
    # --- Romance, Family & Cast Hierarchy ---
    SubsumptionEdge(child=Theme.LOVE_POLYGON, parent=Genre.ROMANCE),
    SubsumptionEdge(child=Theme.LOVE_STATUS_QUO, parent=Genre.ROMANCE),
    SubsumptionEdge(child=Tag.ENEMIES_TO_LOVERS, parent=Genre.ROMANCE),
    SubsumptionEdge(child=Tag.AGE_GAP_ROMANCE, parent=Genre.ROMANCE),
    SubsumptionEdge(child=Tag.ARRANGED_MARRIAGE, parent=Genre.ROMANCE),
    SubsumptionEdge(child=Tag.FORBIDDEN_ROMANCE, parent=Genre.ROMANCE),
    SubsumptionEdge(child=Tag.FAKE_RELATIONSHIP, parent=Genre.ROMANCE),
    SubsumptionEdge(child=Tag.SIBLINGS, parent=Tag.FAMILY),
    SubsumptionEdge(child=Tag.DYSFUNCTIONAL_FAMILY, parent=Tag.FAMILY),
    SubsumptionEdge(child=Tag.ADOPTION, parent=Tag.FAMILY),
    SubsumptionEdge(child=Tag.ADULT_PROTAGONIST, parent=Theme.ADULT_CAST),
    SubsumptionEdge(child=Tag.ANTHOLOGY, parent=Tag.EPISODIC),
)


# Curated leaf-to-leaf sibling clusters (Job B: bounded transfer across distinct sibling leaves).
# Invariant: no hypernym ancestor from _SUBSUMPTION_EDGES may appear in SIBLING_CLUSTERS.
SIBLING_CLUSTERS: Final[tuple[SiblingCluster, ...]] = (
    # Sports & Athletics
    SiblingCluster(
        'team_ball_sports',
        0.55,
        frozenset(
            {
                Tag.BASEBALL,
                Tag.BASKETBALL,
                Tag.VOLLEYBALL,
                Tag.SOCCER,
                Tag.AMERICAN_FOOTBALL,
                Tag.RUGBY,
                Tag.HOCKEY,
                Tag.WATER_POLO,
            }
        ),
    ),
    SiblingCluster('combat_sports', 0.55, frozenset({Tag.BOXING, Tag.WRESTLING, Tag.JUDO, Tag.SUMO})),
    SiblingCluster('blade_sports', 0.55, frozenset({Tag.FENCING, Tag.KENDO})),
    SiblingCluster('racket_sports', 0.60, frozenset({Tag.TENNIS, Tag.BADMINTON, Tag.TABLE_TENNIS})),
    SiblingCluster('board_extreme_sports', 0.50, frozenset({Tag.SURFING, Tag.SKATEBOARDING, Tag.SKIING})),
    SiblingCluster(
        'endurance_track_conditioning',
        0.45,
        frozenset({Tag.RUNNING, Tag.TRACK_AND_FIELD, Tag.CYCLING}),
    ),
    SiblingCluster('water_sports', 0.50, frozenset({Tag.SWIMMING, Tag.WATER_POLO, Tag.SURFING, Tag.SCUBA_DIVING})),
    SiblingCluster(
        'ice_artistic_sports',
        0.50,
        frozenset({Tag.FIGURE_SKATING, Tag.ICE_SKATING, Tag.GYMNASTICS}),
    ),
    SiblingCluster('precision_aimed_sports', 0.55, frozenset({Tag.ARCHERY, Tag.MARKSMANSHIP})),
    SiblingCluster('precision_ball_sports', 0.55, frozenset({Tag.GOLF, Tag.BILLIARDS})),
    # Games & Competitive Mind-Play
    SiblingCluster('ar_vr_tech', 0.50, frozenset({Tag.VIRTUAL_REALITY, Tag.AUGMENTED_REALITY})),
    SiblingCluster('traditional_board_games', 0.60, frozenset({Tag.SHOGI, Tag.GO, Tag.MAHJONG, Tag.KARUTA})),
    SiblingCluster(
        'collectible_monster_battlers',
        0.55,
        frozenset({Tag.CARD_BATTLING, Tag.PARTNER_BATTLING, Tag.TOY_BATTLING, Tag.CREATURE_TAMING}),
    ),
    SiblingCluster(
        'psychological_mind_games',
        0.55,
        frozenset({Tag.SOCIAL_DEDUCTION, Tag.CAT_AND_MOUSE, Tag.GAMBLING, Tag.PUZZLES}),
    ),
    # Isekai, Time, Progression & Transformation
    SiblingCluster(
        'portal_transmigration_isekai',
        0.60,
        frozenset(
            {
                Tag.SUMMONED_TO_ANOTHER_WORLD,
                Tag.TRANSMIGRATION,
                Tag.TRANSPORTED_INTO_FICTION,
                Tag.PERSON_IN_A_STRANGE_WORLD,
                Tag.WORLD_HOPPING,
                Tag.REVERSE_ISEKAI,
            }
        ),
    ),
    SiblingCluster(
        'game_world_litrpg',
        0.55,
        frozenset(
            {
                Tag.TRAPPED_IN_GAME,
                Tag.GAME_WORLD_BECOMES_REALITY,
                Tag.LEVELING,
                Tag.SYSTEM,
                Tag.TOWER_CLIMBING,
                Tag.DUNGEON,
                Tag.VIRTUAL_REALITY,
            }
        ),
    ),
    SiblingCluster(
        'time_manipulation_regression',
        0.65,
        frozenset({Tag.TIME_LOOP, Tag.TIME_LEAP, Tag.REGRESSION}),
    ),
    SiblingCluster('body_identity_shift', 0.50, frozenset({Tag.BODY_SWAP, Tag.BODY_SHARING, Tag.POSSESSION})),
    SiblingCluster(
        'form_transformation',
        0.50,
        frozenset({Tag.TRANSFORMATION, Tag.MONSTERIZATION, Tag.WEREWOLVES, Theme.MAGICAL_GENDER_SHIFT}),
    ),
    SiblingCluster(
        'action_power_systems',
        0.50,
        frozenset(
            {
                Tag.ABILITY_BATTLES,
                Tag.ELEMENTAL_POWERS,
                Tag.PSYCHIC,
                Tag.GRANTED_POWER,
                Tag.SEALED_POWER,
                Tag.SPIRIT_MANIFESTATION,
                Tag.CULTIVATION,
                Tag.ALCHEMY,
                Tag.SUMMONING,
                Tag.PRECOGNITION,
            }
        ),
    ),
    SiblingCluster('training_progression', 0.45, frozenset({Tag.WEAK_TO_STRONG, Tag.TRAINING, Tag.CULTIVATION})),
    SiblingCluster('samurai_swordplay', 0.50, frozenset({Theme.SAMURAI, Tag.SWORDSMANSHIP, Tag.NINJA})),
    # High-Stakes Thriller, Crime, Mystery & Politics
    SiblingCluster('death_games_arenas', 0.60, frozenset({Tag.DEATH_GAME, Tag.BATTLE_ROYALE, Tag.DEATHMATCH})),
    SiblingCluster(
        'detective_murder_investigation',
        0.60,
        frozenset({Tag.MURDER_MYSTERY, Tag.SERIAL_KILLER}),
    ),
    SiblingCluster(
        'espionage_covert_ops',
        0.55,
        frozenset({Tag.SPY, Tag.UNDERCOVER, Tag.SECRET_ORGANIZATION, Tag.CONSPIRACY}),
    ),
    SiblingCluster(
        'crime_heist_underworld',
        0.50,
        frozenset({Tag.HEIST, Tag.NOIR, Tag.UNDERCOVER}),
    ),
    SiblingCluster('street_gangs_delinquents', 0.60, frozenset({Tag.GANGS, Theme.DELINQUENTS})),
    SiblingCluster('law_police_justice', 0.55, frozenset({Tag.LAW_ENFORCEMENT, Tag.LAWYERS})),
    SiblingCluster(
        'crime_captivity_thriller',
        0.50,
        frozenset({Tag.CAPTIVITY, Tag.KIDNAPPING, Tag.FRAMED_FOR_A_CRIME, Tag.ACTS_OF_TERROR}),
    ),
    SiblingCluster(
        'politics_statecraft_rebellion',
        0.50,
        frozenset(
            {
                Tag.KINGDOM_BUILDING,
                Tag.POLITICAL_VIOLENCE,
                Tag.REBELLION,
                Tag.LIBERATION,
                Tag.IDEOLOGICAL_CONFLICT,
                Tag.ROYALTY,
                Tag.CONSPIRACY,
            }
        ),
    ),
    SiblingCluster(
        'hired_guns_assassins',
        0.50,
        frozenset({Tag.ASSASSIN, Tag.MERCENARY, Tag.BOUNTY_HUNTER, Tag.BODYGUARDS}),
    ),
    SiblingCluster('masked_heroes_vigilantes', 0.55, frozenset({Tag.SUPERHERO, Tag.VIGILANTES})),
    # Supernatural, Occult & Speculative
    SiblingCluster(
        'japanese_spirits_exorcism',
        0.55,
        frozenset(
            {Tag.YOKAI, Tag.GHOSTS, Tag.EXORCISM, Tag.URBAN_LEGEND, Tag.CURSE, Tag.OCCULT, Tag.SUPERNATURAL_ENCOUNTERS}
        ),
    ),
    SiblingCluster(
        'occult_curses_rituals',
        0.55,
        frozenset({Tag.OCCULT, Tag.CURSE, Tag.CONTRACT, Tag.SUMMONING, Tag.FORBIDDEN_KNOWLEDGE, Tag.WITCH}),
    ),
    SiblingCluster('religion_cult_prophecy', 0.50, frozenset({Tag.RELIGION, Tag.CULT, Tag.PROPHECY})),
    SiblingCluster(
        'urban_supernatural_society',
        0.50,
        frozenset({Theme.URBAN_FANTASY, Tag.HIDDEN_NONHUMAN_SOCIETY, Tag.URBAN_LEGEND}),
    ),
    SiblingCluster(
        'gothic_undead_monsters',
        0.55,
        frozenset({Theme.VAMPIRE, Tag.WEREWOLVES, Tag.ZOMBIE, Tag.NECROMANCY}),
    ),
    SiblingCluster('divine_infernal_beings', 0.50, frozenset({Tag.ANGELS, Tag.DEMONS, Tag.GODS})),
    SiblingCluster(
        'fantasy_questing_hunting',
        0.50,
        frozenset(
            {Tag.MONSTER_HUNTING, Tag.ADVENTURING_PARTY, Tag.DUNGEON, Tag.GUILDS, Tag.TREASURE_HUNTING, Tag.EXPLORATION}
        ),
    ),
    SiblingCluster(
        'pirates_adventure_exploration',
        0.50,
        frozenset({Tag.PIRATES, Tag.TREASURE_HUNTING, Tag.EXPLORATION}),
    ),
    SiblingCluster(
        'fantasy_craft_commerce',
        0.50,
        frozenset({Tag.ALCHEMY, Tag.CRAFTING, Tag.APOTHECARY, Tag.MERCHANT, Tag.AGRICULTURE}),
    ),
    SiblingCluster(
        'science_invention_knowledge',
        0.55,
        frozenset({Tag.SCIENCE, Tag.CRAFTING, Tag.MODERN_KNOWLEDGE}),
    ),
    SiblingCluster(
        'human_nonhuman_tension',
        0.55,
        frozenset({Tag.HUMAN_NONHUMAN_CONFLICT, Tag.HIDDEN_NONHUMAN_SOCIETY}),
    ),
    SiblingCluster('ai_synthetic_life', 0.55, frozenset({Tag.ARTIFICIAL_INTELLIGENCE, Tag.ANDROID, Tag.CYBERNETICS})),
    SiblingCluster(
        'space_mecha_scifi',
        0.50,
        frozenset({Theme.MECHA, Tag.SPACE_OPERA, Tag.ASTRONAUT, Tag.ALIENS}),
    ),
    SiblingCluster(
        'cyber_hacking_vr',
        0.55,
        frozenset({Tag.CYBERPUNK, Tag.HACKING, Tag.VIRTUAL_REALITY, Tag.AUGMENTED_REALITY}),
    ),
    SiblingCluster(
        'biotech_biohorror',
        0.50,
        frozenset({Tag.CLONING, Tag.EXPERIMENTAL_SUBJECTS, Tag.OUTBREAK, Tag.BODY_HORROR}),
    ),
    # Arts, Food & Hobbies
    SiblingCluster('culinary_food', 0.60, frozenset({Tag.BAKING, Tag.COOKING_COMPETITION})),
    SiblingCluster('musicians_bands', 0.55, frozenset({Tag.MUSICAL_BAND, Tag.CLASSICAL_MUSIC})),
    SiblingCluster('idols', 0.60, frozenset({Theme.IDOLS_FEMALE, Theme.IDOLS_MALE})),
    SiblingCluster('stage_storytelling', 0.50, frozenset({Tag.THEATER, Tag.RAKUGO})),
    SiblingCluster(
        'visual_creative_arts',
        0.50,
        frozenset({Tag.PAINTING_DRAWING, Tag.PHOTOGRAPHY, Tag.CALLIGRAPHY, Tag.MANGA_ANIME_CREATION}),
    ),
    SiblingCluster('outdoor_cozy_hobbies', 0.55, frozenset({Tag.CAMPING, Tag.FISHING, Tag.MOUNTAINEERING})),
    # Emotional / Tonal & Dramatic Arcs
    SiblingCluster(
        'cozy_healing_cgdct',
        0.55,
        frozenset({Tag.HEARTWARMING, Tag.SLOW_LIFE, Theme.CGDCT}),
    ),
    SiblingCluster(
        'community_slow_life',
        0.50,
        frozenset({Tag.COMMUNITY_LIFE, Tag.LIFESTYLE_CHANGE, Tag.SLOW_LIFE, Tag.AGRICULTURE}),
    ),
    SiblingCluster(
        'absurd_satirical_comedy',
        0.50,
        frozenset({Tag.ABSURDIST, Tag.SATIRE, Theme.PARODY, Theme.GAG_HUMOR}),
    ),
    SiblingCluster('melancholic_bittersweet', 0.55, frozenset({Tag.MELANCHOLIC, Tag.BITTERSWEET, Tag.NOSTALGIC})),
    SiblingCluster(
        'emotional_isolation_anxiety',
        0.50,
        frozenset({Tag.LONELINESS, Tag.SOCIAL_ANXIETY, Tag.SOCIAL_ISOLATION}),
    ),
    SiblingCluster(
        'grief_loss_mortality',
        0.50,
        frozenset({Tag.GRIEF, Tag.MORTALITY, Tag.TRAGEDY, Tag.SERIOUS_ILLNESS}),
    ),
    SiblingCluster(
        'redemption_second_chances',
        0.50,
        frozenset({Tag.REDEMPTION, Tag.RECONCILIATION, Tag.SECOND_CHANCE}),
    ),
    SiblingCluster(
        'trauma_memory_identity',
        0.50,
        frozenset({Tag.TRAUMA, Tag.MEMORY_LOSS, Tag.IDENTITY_CONFLICT}),
    ),
    SiblingCluster(
        'social_oppression',
        0.50,
        frozenset({Tag.SOCIAL_HIERARCHY, Tag.PERSECUTION, Tag.ENSLAVEMENT}),
    ),
    SiblingCluster(
        'legacy_lineage_saga',
        0.50,
        frozenset({Tag.BLOODLINE, Tag.LEGACY, Tag.GENERATIONAL_STORY, Tag.ARTIFACT}),
    ),
    SiblingCluster(
        'allegiance_betrayal_conflict',
        0.50,
        frozenset({Tag.BETRAYAL, Tag.CAUGHT_BETWEEN_SIDES, Tag.IDEOLOGICAL_CONFLICT, Tag.SACRIFICE}),
    ),
    # World-Collapse Settings & Tight Archetype / Relationship Pairs
    SiblingCluster(
        'apocalyptic_world_collapse',
        0.55,
        frozenset({Tag.APOCALYPSE, Tag.POST_APOCALYPTIC, Tag.ENVIRONMENTAL_COLLAPSE}),
    ),
    SiblingCluster(
        'genius_strategic_protagonist',
        0.50,
        frozenset({Tag.GENIUS_PROTAGONIST, Tag.STRATEGIC_PROTAGONIST}),
    ),
    SiblingCluster('contract_fake_romance', 0.50, frozenset({Tag.ARRANGED_MARRIAGE, Tag.FAKE_RELATIONSHIP})),
    SiblingCluster(
        'found_adoptive_family',
        0.50,
        frozenset({Theme.CHILDCARE, Tag.FOUND_FAMILY, Tag.ADOPTION}),
    ),
    SiblingCluster('non_human_anthropomorphic', 0.45, frozenset({Tag.NON_HUMAN_PROTAGONIST, Theme.ANTHROPOMORPHIC})),
)


# Pairwise leaf-to-leaf sibling edges (zero hypernym endpoints).
SIBLING_EDGES: Final[tuple[SiblingEdge, ...]] = (
    SiblingEdge(Tag.TRANSFORMATION, Theme.MAHOU_SHOUJO, 0.50, 'transformation_mahou_shoujo'),
    SiblingEdge(Tag.TRANSPORTED_INTO_FICTION, Theme.VILLAINESS, 0.60, 'otome_fiction_isekai'),
    SiblingEdge(Tag.ACTS_OF_TERROR, Tag.POLITICAL_VIOLENCE, 0.55, 'political_terror'),
    SiblingEdge(Tag.CONTRACT, Tag.SUMMONING, 0.55, 'supernatural_contract_summoning'),
    SiblingEdge(Tag.TOURNAMENT, Tag.TRAINING, 0.50, 'tournament_training'),
    SiblingEdge(Tag.CYBERPUNK, Tag.DYSTOPIAN, 0.50, 'cyberpunk_dystopian'),
    SiblingEdge(Tag.ENEMIES_TO_LOVERS, Tag.FORBIDDEN_ROMANCE, 0.50, 'romance_tension_hooks'),
    SiblingEdge(Tag.BULLYING, Tag.ABUSIVE_TREATMENT, 0.55, 'bullying_abuse'),
    SiblingEdge(Tag.DANCING, Tag.THEATER, 0.50, 'stage_dance_performance'),
    SiblingEdge(Theme.CROSSDRESSING, Theme.MAGICAL_GENDER_SHIFT, 0.50, 'gender_expression_shift'),
    SiblingEdge(Tag.NATURAL_DISASTER, Tag.APOCALYPSE, 0.50, 'cataclysmic_disaster'),
    SiblingEdge(Tag.DISABILITY, Tag.SERIOUS_ILLNESS, 0.45, 'chronic_condition_struggle'),
)
