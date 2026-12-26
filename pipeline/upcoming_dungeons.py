"""Simulated pulls for dungeons the character has not recorded, so the gear scores and ability orders also fit the
dungeons of the next levels (rotation_cumulative.planning_sessions).

Each projected pull is a recorded pull from the highest-level recorded dungeons with every enemy replaced by a
creature of the projected dungeon (config/dungeon_npcs.txt, from Wowhead's WoW Forever zone pages). The pull keeps
its length, its number of enemies, when each enemy arrived and turned to you, which side it stood on and when it
swung. Each enemy takes the creature's level, health, hit size before armor and spell damage. Your recorded hits
stay as they were and the rest of the group's hits grow with the enemy's health, so each enemy dies when it did in
the log if you deal what you dealt there (party_factor). That assumes the group's damage grows with the health of
the enemies it meets at level, a judgement: held out, the projected pull lengths of Uldaman and Zul'Farrak came
within 25% of the recorded ones by attacker band (docs/parser-validation.md, "Projected dungeons").

Hit size, speed and swing rate come from the creature's kind profile when the logs have one with enough landed hits.
Otherwise the replaced enemy's hit grows by the logs' 4.6% per level, and speed and swing rate are the pooled ones.
Health is described in health().
"""
import functools
import hashlib
import math
import random
from pathlib import Path
from statistics import median

from pipeline import boss_spells
from pipeline import enemy_observations
from pipeline import trash_magic
from pipeline.pull_bands import ABOVE, LEVEL_SCALE, band_of

CATALOG = Path(__file__).resolve().parents[1] / "config" / "dungeon_npcs.txt"
# How often each catalog creature is placed in its dungeon, and the dungeon's ordinary share (dungeon_spawn_build.py).
SPAWNS = CATALOG.with_name("dungeon_spawns.txt")
MANA_FILE = CATALOG.with_name("dungeon_mana.txt")
ZONES = {1176: "Zul'Farrak", 1337: "Uldaman", 1477: "Sunken Temple", 1583: "Blackrock Spire",
         1584: "Blackrock Depths", 2017: "Stratholme", 2057: "Scholomance", 2100: "Maraudon", 2557: "Dire Maul",
         16554: "Blackmaw Hold", 16620: "Alcaz Prison"}
# The instance names the game reports where they differ from the catalog's. The combat log of 18 December 2026 entered
# "The Temple of Atal'Hakkar" (ZONE_CHANGE 109), Wowhead's WoW Forever name for zone 1477; the catalog and the classic
# map call it Sunken Temple. The planner (recorded_zones) and the held-out forecast (holdout_trials.predictions) compare
# recorded zones with the catalog through catalog_name; boss_auras.trash_hits, a report script, still uses the raw name.
GAME_NAMES = {"The Temple of Atal'Hakkar": "Sunken Temple"}
# Bosses Wowhead's listing does not flag (all of Scholomance's, and the last boss of two others). From the dungeon
# journal of the original game.
BOSS_NAMES = frozenset({
    "Darkmaster Gandling", "Vectus", "Marduk Blackpool", "Lady Illucia Barov", "Jandice Barov", "Lord Alexei Barov",
    "Instructor Malicia", "Kirtonos the Herald", "The Ravenian", "Ras Frostwhisper", "Lorekeeper Polkelt",
    "Doctor Theolen Krastinov", "Rattlegore", "Baron Rivendare", "Atal'alarion", "Gyth"})
# The creatures of Upper Blackrock Spire, a dungeon for ten players that shares its zone and map with the five-player
# Lower Spire. The projected pulls are recorded five-player ones, so these creatures are left out. In the cmangos classic
# world database they are placed at x over 60 and z over 70, or z over 95, apart from every Lower Spire creature; the
# rest are spawned by its events (Solakar's rookery, Rend's arena, Jed's group) and have no placement.
UPPER_SPIRE = frozenset({
    "Blackhand Assassin", "Blackhand Dragon Handler", "Blackhand Dreadweaver", "Blackhand Elite",
    "Blackhand Incarcerator", "Blackhand Iron Guard", "Blackhand Summoner", "Blackhand Thug", "Blackhand Veteran",
    "Chromatic Dragonspawn", "Chromatic Elite Guard", "Chromatic Whelp", "Goraluk Anvilcrack", "Gyth",
    "Jed Runewatcher", "Rage Talon Captain", "Rage Talon Dragon Guard", "Rage Talon Dragonspawn",
    "Rage Talon Fire Tongue", "Rage Talon Flamescale", "Rage Talon Quartermaster", "Rookery Guardian",
    "Rookery Hatcher", "Rookery Whelp", "Solakar Flamewreath", "Summoned Blackhand Dreadweaver",
    "Summoned Blackhand Veteran"})
# Recorded sessions whose median enemy level is within this many levels of the highest one supply the pulls that
# are projected. A judgement: it keeps the 5 to 13 December runs (Uldaman, Krol'dok Stronghold, Zul'Farrak, median
# enemy 41 to 45), which were played at level, and leaves out the low dungeons replayed for loot.
TEMPLATE_GAP = 4
# A projected dungeon counts when the level the character would run it at (its median trash level plus
# pull_bands.ABOVE) is within this many levels of the character. A judgement: one dungeon band either side.
PROJECT_RANGE = 4
# All projected dungeons in range together count as this share of the recorded pulls they were built from, at the
# same level. A judgement: simulated enemies rest on fallbacks for most creatures, so a recorded at-level run
# weighs more than a simulated one, and a dungeon in range still moves the advice before it is recorded.
PROJECTED_SHARE = 0.5
# Wowhead's health against the logs, used when the catalog and the kind profiles have no creature in common.
# Measured 14 December 2026: median of recorded over Wowhead health on 29 creatures (docs/parser-validation.md).
HP_RATIO = 1.30
# Maximum health of a standard elite by level in Forever: the most common value among elite trash of level 50 to 62 in
# public Warcraft Logs runs of the level 50 and higher dungeons, 2 to 25 December 2026 (82 runs, 8,700 elite trash
# enemies). A creature's health is this times its classic HealthMultiplier / 3, whatever its class: 533 of 561
# creature and level pairs fit within 0.5%, and 24 of the other 28 are the Upper Spire's, at exactly 1.5 times
# (docs/parser-validation.md, "Who the projected enemies are"). 1.30 times the classic health is 7 to 10% too low from
# level 55, and 40% for creatures with mana.
STANDARD_ELITE = {50: 8727, 51: 9120, 52: 9522, 53: 9951, 54: 10374, 55: 10806, 56: 11265, 57: 11727, 58: 12315,
                  59: 12702, 60: 13095, 61: 13487, 62: 13887}
# The multiplier of a creature with neither classic data nor a health: a standard elite, or the middle of the ordinary
# creatures of Blackmaw Hold, 0.7 to 1.0 in 10 public runs.
STANDARD_MULTIPLIER = {True: 3.0, False: 0.75}
# A recorded enemy with less than this share of an elite's health at its level is ordinary. Measured 14 December
# 2026 on the creatures the catalog classes: ordinary ones (Earthen Rocksmasher, Stonebreaker, Sculptor, Deadly Cleft
# Scorpid) have 0.23 to 0.41 of the elites' 6,951 at level 44, elites 0.89 or more.
NORMAL_SHARE = 0.6
# An ordinary creature's hit and health against an elite's at the same level, from the kind profiles of 14 December
# 2026: hit ratio 0.88 (median of the 3 ordinary kinds with 10 or more landed hits) against 1.37 (13 elite kinds),
# health 2,676 to 2,882 against 6,951 at level 42 to 45.
ORDINARY_HIT = 0.64
ORDINARY_HP = 0.40
# The share of a dungeon's pulled enemies that are ordinary, against the share of its listed non-boss creature kinds
# that are: Zul'Farrak 0.32 against 0.25, Uldaman 0.50 against 0.375 (14 December 2026). Two dungeons, so a
# judgement as much as a measurement. Used only for a dungeon without classic placements (Alcaz Prison, Blackmaw Hold).
KIND_TO_PULL = 1.3
# The share of ordinary enemies in a dungeon of Forever's own (no classic placements): pooled over the recorded
# ones, Alcaz Prison 0.00 (191 enemies), Atal'Byzal 0.00 (40), Krol'dok Stronghold 0.13 (454) and The Drowned City
# 0.31 (412), bosses left out, 17 December 2026. The classic dungeons Chris ran averaged 0.33. Before this the
# projection of Alcaz Prison kept the templates' 0.40 (docs/parser-validation.md, "Classic melee damage").
FOREVER_ORDINARY = 0.17
# The share of ordinary creatures among the trash that fought the tank in public Warcraft Logs runs of 2 to 25 December
# 2026 (10 to 15 runs a dungeon; the 90% range over runs is 0.02 to 0.06 either way). Groups pull packs with more
# ordinary creatures than the dungeon's placements hold, and summoned ones have no placement.
LOGGED_ORDINARY = {"Blackrock Depths": 0.72, "Blackrock Spire": 0.36, "Dire Maul": 0.40, "Scholomance": 0.37,
                   "Stratholme": 0.39, "Blackmaw Hold": 0.49}
# Melee damage per 2.0 seconds before armor of four creatures that public runs meet often and whose classic damage is
# far from it (the rest of the trash is within a few percent of CLASSIC_HIT): landed swings at full attack power, 2 to
# 25 December 2026, 500 to 2,420 swings each. Gordok Brute swings irregularly, every 1.2 to 1.5 seconds, so 1,600 is
# good to about 20%. Blizzard's increase of 1 December is in them.
LOGGED_HIT = {11441: 1600.0, 10480: 76.0, 10678: 593.0, 9416: 471.0}
# The same for the trash of Blackmaw Hold, which has no classic damage: {dungeon: {elite: mean of its catalog
# creatures}}, 3,810 swings of elites and 3,414 of ordinary creatures in 10 runs. Single elites are 24% below to 41%
# above it. The recorded enemies' hits, moved up in level, were 1.4 and 2 times too high.
LOGGED_TRASH_HIT = {"Blackmaw Hold": {True: 424.0, False: 130.0}}
# The mean melee hit per 2.0 seconds before armor, and the mean health multiplier (3 is a standard elite), of the bosses
# of Blackmaw Hold, which have no classic data: seven bosses in 18 public runs of 2 to 25 December 2026, each boss
# counted once at its median hit (449 swings) and its most common health. The one figure stands for all seven: single
# bosses hit 38% below to 39% above it and have 0.6 to 1.4 times the health.
LOGGED_BOSS = {"Blackmaw Hold": dict(hit=652.0, multiplier=7.1)}
# A boss of Forever's own (no classic data) hits this many times its dungeon's median elite trash hit: median of the
# 13 recorded ones, 1.45 to 3.08, in Krol'dok Stronghold (3), The Drowned City (4), Atal'Byzal (1) and Alcaz Prison
# (5), 17 December 2026; 2.10 over the 8 recorded before Alcaz Prison. The classic bosses run 1.0 to 1.7
# (docs/parser-validation.md, "Classic melee damage").
FOREVER_BOSS_RATIO = 2.1
# A creature's logged melee hit before armor over its classic melee damage per swing (creature_template MinMeleeDmg
# and MaxMeleeDmg times DamageMultiplier). Median over the 224 creatures of the dungeon history of 7 November to 17
# December 2026 with 3 or more logged pulls, 17 December 2026: 1.18 at every level band from 15 to 48 for elite and
# ordinary trash alike, Uldaman 1.20 and Zul'Farrak 1.19 with a spread of 0.02 to 0.08 in log, Maraudon 0.94 with a
# spread of 0.29; bosses 1.20 (27 under level 30), 1.16 (16 at 30 to 39) and 1.24 (23 at 40 and up)
# (docs/parser-validation.md, "Classic melee damage").
CLASSIC_HIT = 1.18
# Creatures of the dungeons not yet recorded whose melee swings deal magic damage, as the combat log's school mask (4
# fire, 16 frost, 64 arcane). Armor does nothing against such a swing (pull_incoming._swing_chances for blocks). Counted
# in public Warcraft Logs reports, 25 December 2026: each landed at least 20 swings in 2 or more reports, and none of
# them a physical one. Every other creature without a profile of its own swings physical.
MAGIC_SWINGS = {
    8909: 4, 8910: 4, 8911: 4,                  # Fireguard, Blazing Fireguard, Fireguard Destroyer (Blackrock Depths)
    9017: 4,                                    # Lord Incendius (Blackrock Depths)
    11480: 64, 11483: 64, 11484: 64, 14399: 64,  # Arcane Aberration, Mana Remnant, Residual Monstrosity, Arcane Torrent
    13280: 16,                                  # Hydrospawn (Dire Maul, as the four before it)
}
# Blizzard raised the damage of every enemy in the level 50 and higher dungeons by 10% on 1 December 2026 and left the
# lower ones alone (boss_spells.HIGH_LEVEL names the dungeons). CLASSIC_HIT comes from creatures of level 15 to 48.


def measurements(path, before):
    """Observed (NPC, level, maximum health) counts available before a held-out session, or all counts for live use."""
    out: dict[tuple[int, int], dict[tuple[int, int, int], int]] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        session, zone, npc, level, hp, count, *alternate = line.split("|")
        if before and session >= before:
            continue
        pairs = out.setdefault((int(zone), int(npc)), {})
        pair = int(alternate[0] if alternate else npc), int(level), int(hp)
        pairs[pair] = pairs.get(pair, 0) + int(count)
    return out


def ordinary_target(dungeon, shares):
    """The ordinary share a dungeon's projection aims at: the logged one (LOGGED_ORDINARY), its placements' share
    (load_spawns), or FOREVER_ORDINARY for a dungeon of Forever's own."""
    return LOGGED_ORDINARY.get(dungeon, shares.get(dungeon, FOREVER_ORDINARY))


def load_spawns(path=SPAWNS):
    """({dungeon: {creature id: placements}}, {dungeon: ordinary share}) from config/dungeon_spawns.txt."""
    counts: dict[str, dict[int, float]] = {}
    shares: dict[str, float] = {}
    if not Path(path).exists():
        return counts, shares
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.startswith("share|"):
            _, dungeon, share = line.split("|")
            shares[dungeon] = float(share)
        elif line.startswith("spawn|"):
            _, dungeon, npc, _, n = line.split("|")
            counts.setdefault(dungeon, {})[int(npc)] = float(n)
    return counts, shares


def load_classic(kind, path=SPAWNS):
    """{dungeon: {creature id: value}} of one kind of line in config/dungeon_spawns.txt: "melee", the classic melee
    damage per 2.0 second swing, or "health", the classic health multiplier."""
    out: dict[str, dict[int, float]] = {}
    if Path(path).exists():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if line.startswith(kind + "|"):
                _, dungeon, npc, value = line.split("|")
                out.setdefault(dungeon, {})[int(npc)] = float(value)
    return out


@functools.cache
def classic_classes(path=SPAWNS):
    """{creature id: elite} for the creatures placed in classic five-player dungeons (config/dungeon_spawns.txt)."""
    out: dict[int, bool] = {}
    if Path(path).exists():
        for line in Path(path).read_text(encoding="utf-8").splitlines():
            if line.startswith("rank|"):
                _, npc, elite = line.split("|")
                out[int(npc)] = elite == "1"
    return out


def mana_ids(path=MANA_FILE):
    """The creature IDs config/dungeon_mana.txt lists as having a mana bar (none without the file)."""
    if not path.exists():
        return set()
    return {int(line.split("|")[1]) for line in path.read_text(encoding="utf-8").splitlines()
            if line and not line.startswith("#")}


def load_catalog(path=CATALOG, *, before=None):
    """Use the most frequent measured level and health pair, else the midpoint of the Forever catalog range. Each
    creature carries its placements in the dungeon (`spawns`) when the dungeon has classic placements, and its classic
    melee damage per 2.0 second swing (`classic_hit`) and health multiplier when the classic data has them.
    `logged_hit` is a hit read from public logs, and `trash_magic` is trash_magic.rule's."""
    observed = measurements(Path(path).with_name("dungeon_observations.txt"), before)
    spawns, _ = load_spawns(Path(path).with_name(SPAWNS.name))
    classic = load_classic("melee", Path(path).with_name(SPAWNS.name))
    multipliers = load_classic("health", Path(path).with_name(SPAWNS.name))
    mana = mana_ids(Path(path).with_name(MANA_FILE.name))
    out: dict[str, list[dict]] = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or line.startswith("zone|"):
            continue
        zone, npc, name, low, high, cls, boss, hp = line.split("|")
        dungeon = ZONES.get(int(zone))
        if dungeon is None:
            continue
        out.setdefault(dungeon, []).append(dict(
            id=int(npc), name=name, level=round((int(low) + int(high)) / 2), elite=int(cls) >= 1,
            boss=boss == "1" or name in BOSS_NAMES, hp=int(hp) if hp else None))
        if boss_spells.damage_tuning(dungeon) != 1.0:
            out[dungeon][-1]["tuning"] = boss_spells.damage_tuning(dungeon)
        if dungeon in spawns:
            out[dungeon][-1]["spawns"] = spawns[dungeon].get(int(npc), 0.0)
        magic = trash_magic.rule(dungeon, int(npc) in mana)
        if magic and not out[dungeon][-1]["boss"]:
            out[dungeon][-1]["trash_magic"] = magic
        if classic.get(dungeon, {}).get(int(npc)):
            out[dungeon][-1]["classic_hit"] = classic[dungeon][int(npc)]
        if multipliers.get(dungeon, {}).get(int(npc)):
            out[dungeon][-1]["health_multiplier"] = multipliers[dungeon][int(npc)]
        logged = LOGGED_HIT.get(int(npc))
        if out[dungeon][-1]["boss"] and dungeon in LOGGED_BOSS:
            logged = LOGGED_BOSS[dungeon]["hit"]
            out[dungeon][-1]["health_multiplier"] = LOGGED_BOSS[dungeon]["multiplier"]
        if not logged and not out[dungeon][-1]["boss"]:
            logged = LOGGED_TRASH_HIT.get(dungeon, {}).get(out[dungeon][-1]["elite"])
        if logged:
            out[dungeon][-1]["logged_hit"] = logged
        pairs = observed.get((int(zone), int(npc)))
        if pairs:
            creature = out[dungeon][-1]
            _, creature["level"], creature["measured_hp"] = max(pairs, key=pairs.get)
            creature["samples"] = [(*key, count) for key, count in pairs.items()]
    return out


def hp_fit(catalog, kinds):
    """How to price a creature's health: the median ratio of recorded to Wowhead health, and the growth of recorded
    health per level (log health = a + b x level over the non-boss kinds of level 30 and up)."""
    known = {c["id"]: c for creatures in catalog.values() for c in creatures}
    pairs = [(kind["hp"], known[int(npc)]["hp"]) for npc, kind in (kinds or {}).get("kinds", {}).items()
             if kind.get("hp") and int(npc) in known and known[int(npc)]["hp"]]
    ratio = median(a / b for a, b in pairs) if len(pairs) >= 5 else HP_RATIO
    curve = _health_curve(kinds, known)
    elites = [(sum(k["levels"]) / 2, k["hp"]) for npc, k in (kinds or {}).get("kinds", {}).items()
              if k.get("hp") and k.get("levels") and int(npc) in known and known[int(npc)]["elite"]
              and not known[int(npc)]["boss"]]
    elite = (median(x for x, _ in elites), median(y for _, y in elites)) if len(elites) >= 5 else None
    return dict(ratio=ratio, pairs=len(pairs), curve=curve, elite=elite)


def _health_curve(kinds, known):
    """(a, b) of log health = a + b x level over the non-boss kinds of level 30 and up, or None for fewer than 10."""
    points = [(sum(k["levels"]) / 2, math.log(k["hp"])) for npc, k in (kinds or {}).get("kinds", {}).items()
              if k.get("hp") and k.get("levels") and k["levels"][0] >= 30
              and not (int(npc) in known and known[int(npc)]["boss"])]
    if len(points) < 10:
        return None
    mx = sum(x for x, _ in points) / len(points)
    my = sum(y for _, y in points) / len(points)
    sxx = sum((x - mx) ** 2 for x, _ in points)
    b = sum((x - mx) * (y - my) for x, y in points) / sxx if sxx else 0.0
    return (my - b * mx, b)


def full_health(enemy):
    """The enemy's logged health. hp holds the damage it took instead after kill_records.repaired."""
    return enemy.get("max_hp") or enemy.get("hp")


def non_elite(enemy, fit):
    """Whether a recorded enemy is an ordinary (non-elite) creature: by the catalog when it lists the creature, else by
    its classic class when it is placed in a classic dungeon, otherwise by health under NORMAL_SHARE of an elite's at
    its level (fit["elite"] grown by the curve's slope)."""
    known = fit.get("classes", {}).get(enemy.get("id"))
    if known is None:
        known = classic_classes().get(enemy.get("id"))
    if known is not None:
        return not known
    seen = full_health(enemy)
    if not seen or not fit.get("elite") or not fit.get("curve"):
        return False
    level, hp = fit["elite"]
    return seen < NORMAL_SHARE * hp * math.exp(fit["curve"][1] * ((enemy.get("level") or level) - level))


def standard_health(creature):
    """STANDARD_ELITE's health at the creature's level times its classic multiplier, or None without either. A trash
    creature without classic data or a health of its own takes STANDARD_MULTIPLIER."""
    standard, multiplier = STANDARD_ELITE.get(creature["level"]), creature.get("health_multiplier")
    if multiplier is None and not creature["hp"] and not creature["boss"]:
        multiplier = STANDARD_MULTIPLIER[creature["elite"]]
    return standard * multiplier / 3 if standard and multiplier else None


def health(creature, kinds, fit, enemy=None, hp_scale=1.0):
    """Health of a creature at its catalog level, by the first source that has it: its recorded health (moved to the
    level by the curve's slope), the standard health of its level (standard_health), Wowhead's times the measured
    ratio, or the recorded enemy it replaces grown by the level curve's slope. The curve itself is
    fit on outdoor enemies too and gives dungeon elites about two thirds of their health, so only its slope is used."""
    if creature.get("measured_hp"):
        return creature["measured_hp"]
    kind = (kinds or {}).get("kinds", {}).get(str(creature["id"]))
    if kind and kind.get("hp"):
        seen = sum(kind["levels"]) / 2 if kind.get("levels") else creature["level"]
        slope = fit["curve"][1] if fit["curve"] else 0.0
        return kind["hp"] * math.exp(slope * (creature["level"] - seen))
    standard = standard_health(creature)
    if standard:
        return standard
    if creature["hp"]:
        return creature["hp"] * fit["ratio"]
    if enemy and full_health(enemy) and fit["curve"]:
        return hp_scale * full_health(enemy) * math.exp(fit["curve"][1] * (creature["level"]
            - (enemy.get("level") or creature["level"])))
    return None


def templates(sessions):
    """The recorded rows that are projected: every row of a pull you survived with a level and an attacker band, from
    the sessions within TEMPLATE_GAP of the highest median enemy level."""
    typical = {}
    for key, session in sessions.items():
        levels = [r["level"] for r in session["rows"] if r.get("level")]
        if levels and not session.get("projected"):
            typical[key] = median(levels)
    if not typical:
        return []
    top = max(typical.values())
    return [(key, row) for key in sorted(typical) if typical[key] >= top - TEMPLATE_GAP
            for row in sessions[key]["rows"] if row.get("level") and (row.get("seconds") or 0) > 0
            and row.get("profile") and band_of(row) and not row.get("died")]


def _scaled(pairs, factor):
    return [(t, amount * factor) for t, amount in pairs]


def measured_kind(kinds, npc):
    """Whether the enemy profiles hold enough landed swings of this creature to give its own hit."""
    profile = (kinds or {}).get("kinds", {}).get(str(npc))
    return bool(profile and profile["landed"] >= enemy_observations.MIN_LANDED)


def project_enemy(enemy, creature, kinds, fit, change=(1.0, 1.0), boss=False, hit=None, tuned=1.0, seconds=0.0):
    """The recorded enemy with the creature's level, health, hit size and spell damage. Your recorded hits stay and
    the rest of the group's grow by party_factor, so the enemy dies at its logged time if you deal what you dealt.
    `change` multiplies the recorded hit and the health taken from the recorded enemy when the creature is of the
    other class (ordinary for elite or the reverse). A boss with a profile in config/boss_spells.json casts its own
    spells over the recorded enemy's life (boss_spells.timeline) in place of the template's. `hit`, when given, is
    the creature's melee hit before armor in place of the one from its profile or the template. `tuned` multiplies
    the damage taken from the recorded enemy when Blizzard tuned its dungeon and the creature's differently
    (boss_spells.damage_tuning). `seconds` is the pull's length: an enemy without a recorded death casts to its end."""
    level = creature["level"]
    hp = health(creature, kinds, fit, enemy, change[1])
    old_level = enemy.get("level") or level
    a, b = (kinds or {}).get("curve") or (0.0, 0.0)
    grow = math.exp(b * (level - old_level)) * tuned  # pooled hit growth per level of the logs
    profile = (kinds or {}).get("kinds", {}).get(str(creature["id"]))
    if not measured_kind(kinds, creature["id"]):
        profile = None
    if hit is None:     # else given by the caller (a boss's classic melee ratio)
        hit = _projected_hit(enemy, creature, kinds, profile, grow * change[0])
    swing = hit / enemy["raw"] if hit and enemy.get("raw") else grow
    factor = _health_factor(enemy, hp, fit, level - old_level)
    events = list(enemy.get("health_events", ()))
    party = party_factor(events, enemy, factor, enemy.get("heals", ()))
    if party is None:
        # The log has only your hits on it, so nothing says how the group would share a larger health pool. It keeps
        # its recorded health, a judgement that holds its kill time to the log's instead of leaving you to finish it.
        factor = 1.0
    out = dict(enemy, id=creature["id"], name=creature["name"], level=level, armor=None,
               **_scaled_health(enemy, events, factor, party),
               raw=enemy["raw"] * swing if enemy.get("raw") else None,
               swing_bases=[base * swing if base else base for base in enemy.get("swing_bases", ())],
               magic=_scaled(enemy.get("magic", ()), grow),
               other=_scaled(enemy.get("other", ()), grow), damage=enemy.get("damage", 0) * swing,
               peak=enemy.get("peak", 0) * swing, dual_wield=bool(profile and profile.get("dual_wield")),
               projected=True)
    if creature["id"] != enemy.get("id"):
        # A projected hit retains the template timing and scaled amount, not the original creature's ability.
        out["spells"] = {}
        if boss:
            own = boss_timeline(enemy, creature["id"], level, hit)
            if own:
                out["magic"], out["other"] = own
        elif creature.get("trash_magic"):
            first = enemy.get("first") or 0.0
            life = enemy.get("life") or max(0.0, seconds - first)
            out["magic"] = trash_magic.hits(creature["trash_magic"], life, first,
                                            _rng("trash magic", creature["id"], first, life))
            out["other"] = _scaled(out["other"], 1 - trash_magic.PERIODIC_SHARE)
    if kinds:
        out["kind"] = _kind_record(kinds, profile, hit, creature["id"])
    return out


def _scaled_health(enemy, events, factor, party):
    """The enemy's health, health events, heals and corrections with its health scaled by factor; your hits stay and
    the rest of the group's grow by party (or factor when party is None)."""
    return dict(hp=enemy["hp"] * factor if enemy.get("hp") else None,
                health_events=[(t, mine, amount * (1.0 if mine and party else party or factor),
                                over if over < 0 or (mine and party) else over * (party or factor))
                               for t, mine, amount, over in events],
                heals=[(t, amount * factor, src) for t, amount, src in enemy.get("heals", ())],
                corrections=[(i, gap * factor) for i, gap in enemy.get("corrections", ())])


def _kind_record(kinds, profile, hit, npc):
    """The projected enemy's kind: its hit, and speed, swing school and uptime from its profile, else the pooled speed
    and uptime and the school of MAGIC_SWINGS (physical when it isn't there)."""
    return dict(hit=hit, speed=profile["speed"] if profile else kinds["speed"],
                swing_school=profile.get("swing_school", 1) if profile else MAGIC_SWINGS.get(npc, 1),
                uptime=profile["uptime"] if profile else kinds["uptime"])


def _projected_hit(enemy, creature, kinds, profile, scale):
    """The creature's melee hit before armor: from its measured profile, else its hit in public logs, else its classic
    melee damage times CLASSIC_HIT, else the recorded enemy's hit times scale (growth by level and the elite change),
    else the pooled curve."""
    if not profile and creature.get("logged_hit"):
        return creature["logged_hit"]
    if not profile and creature.get("classic_hit"):
        return creature["classic_hit"] * CLASSIC_HIT * creature.get("tuning", 1.0)
    # An unseen creature without classic data keeps the recorded enemy's hit grown by level. The pooled curve would
    # not do: it is fit on outdoor enemies too, and the dungeon enemies of 5 to 13 December hit 1.3 times as hard as it
    # gives.
    template_hit = enemy.get("raw") or (enemy.get("kind") or {}).get("hit")
    if not profile and template_hit:
        return template_hit * scale
    return enemy_observations.hit_at(kinds, creature["id"], creature["level"])


def _health_factor(enemy, hp, fit, levels_up):
    """The projected health over the recorded enemy's: from both healths, else the fitted growth per level."""
    if full_health(enemy) and hp:
        return hp / full_health(enemy)
    if fit["curve"]:
        return math.exp(fit["curve"][1] * levels_up)
    return 1.0


def boss_timeline(enemy, npc, level, hit, resist=None):
    """(magic, other) for a boss's own spells over the recorded enemy's life, at times from the pull's start, or None
    when the boss has no profile or the enemy no recorded life. `resist` is boss_spells.timeline's."""
    life, first = enemy.get("life"), enemy.get("first") or 0.0
    if not life or not hit:
        return None
    own = boss_spells.timeline(npc, level, life, hit, _rng("boss spells", npc, first, life), resist=resist)
    if own is None:
        return None
    return tuple([(round(first + t, 3), amount) for t, amount in part] for part in own)


def party_factor(events, enemy, factor, heals):
    """What the rest of the group's hits on an enemy are multiplied by so that its health, scaled by `factor`, still
    runs out when it did in the log while your hits stay as recorded: the simulator deals your damage itself, and
    the party's damage is the part that grows with the dungeon. None when the party dealt none of the damage; the
    enemy then keeps its recorded health (project_enemy)."""
    if not events or not enemy.get("hp"):
        return None
    kill = events[-1]
    others = sum(a for _, mine, a, _ in events if not mine) - (max(0, kill[3]) if not kill[1] else 0)
    if others <= 0:
        return None
    added = (enemy["hp"] + sum(h[1] for h in heals)) * (factor - 1)
    return max(0.0, (others + added) / others)


def _rng(*parts):
    return random.Random(int(hashlib.sha256("|".join(map(str, parts)).encode()).hexdigest()[:16], 16))


def bosses(creatures):
    """A dungeon's bosses: the flagged ones, and any named elite with over twice the median trash health, which is an
    event or wing boss in all but name. A judgement against Wowhead's flags, which miss Sunken Temple's troll
    minibosses and Baron Rivendare. A creature placed more than once in its dungeon is trash whatever its health, such
    as Blackrock Spire's eight Rage Talon Dragon Guards."""
    trash = [c for c in creatures if c["elite"] and not c["boss"]]
    typical_hp = median([c["hp"] for c in trash if c["hp"]] or [0])
    big = [c for c in trash if typical_hp and c["hp"] and c["hp"] > 2 * typical_hp and c.get("spawns", 0) <= 1]
    out = [c for c in creatures if c["boss"]] + big
    # Both Alcaz kills recorded Reveal Form on Blazeroar (255702), with no separate Zarla Ober (255707).
    if any(c["id"] == 255702 and c.get("samples") for c in out):
        out = [c for c in out if c["id"] != 255707]
    return out


def _scale_pulls(rows, out):
    for k, (_, row) in enumerate(rows):
        enemies = out[k]["enemies"]
        levels = [e["level"] for e in enemies] or [row["level"]]
        raws = [e["raw"] for e in enemies if e.get("raw")]
        grow = (median(raws) / row["raw"]) if raws and row.get("raw") else 1.0
        out[k].update(level=median(levels), raw=row["raw"] * grow if row.get("raw") else None,
                      other_hits=_scaled(row.get("other_hits", ()), grow), lf=None, threat=None)


def project(dungeon, creatures, rows, kinds, fit, ordinary_share=None):
    """One projected session for a dungeon from the template rows. Elite trash becomes the dungeon's elite trash and
    ordinary enemies (adds, totems, critters) its ordinary creatures, each drawn at random with a seed fixed by
    dungeon, session and pull, in proportion to its placements in the dungeon where they are known (equally
    otherwise); each boss pull gets the dungeon's bosses in turn. Where the catalog lists no ordinary creature for the
    dungeon, an ordinary enemy keeps its own name, hit and health, moved to the dungeon's level. `ordinary_share` is
    the dungeon's share of ordinary placements (load_spawns), which sets the projected mix (mix)."""
    creatures = [c for c in creatures if c["name"] not in UPPER_SPIRE]
    boss_list = bosses(creatures)
    trash = [c for c in creatures if c["elite"] and not c["boss"] and c not in boss_list]
    if not trash:
        return None
    proj = _Projection(dungeon, boss_list, trash, [c for c in creatures if not c["elite"]], rows, kinds, fit,
                       ordinary_share)
    for key, row in rows:
        proj.pull(key, row)
    out = proj.out
    # A boss not met in the logs takes its logged hit or its classic melee times CLASSIC_HIT (project_enemy).
    # Without classic damage of its own it hits as hard as the dungeon's projected elite trash times its classic
    # melee over the trash's (boss_spells.melee_ratio): on the 65 recorded bosses that left a mean log error of 0.16
    # in the boss's hit, against 0.34 for the recorded boss it replaces grown by level (archive
    # validation/2026-12-16.md, "Boss melee"). A boss of Forever's own takes FOREVER_BOSS_RATIO.
    trash_hit = median(proj.trash_hits) if proj.trash_hits else None
    forever = dungeon not in load_spawns()[1]
    for k, j, e, creature, change, tuned in proj.bosses_seen:
        ratio = boss_spells.melee_ratio(creature["id"]) or (FOREVER_BOSS_RATIO if forever else None)
        known = creature.get("logged_hit") or creature.get("classic_hit")
        if trash_hit and ratio and not known and not measured_kind(kinds, creature["id"]):
            out[k]["enemies"][j] = project_enemy(e, creature, kinds, fit, change, boss=True, hit=trash_hit * ratio,
                                                 tuned=tuned)
    _scale_pulls(rows, out)
    # Touch of the Grave's heal in a dungeon is set by its lowest enemy level (pull_rules.GRAVE_HEAL_EXPONENT). The
    # catalog leaves out creatures under level 40 and under 1,000 health, such as wards and totems.
    base = min(c["level"] for c in creatures)
    return dict(rows=out, projected=True, dungeon=dungeon, typical=proj.typical, base=base, templates=len(rows))


class _Projection:
    """project's pulls in order: the creature drawn for each template enemy, the bosses in turn, and the bosses and
    elite trash hits the boss melee step reads afterwards."""

    def __init__(self, dungeon, boss_list, trash, ordinary, rows, kinds, fit, ordinary_share=None):
        self.dungeon, self.boss_list, self.trash, self.ordinary = dungeon, boss_list, trash, ordinary
        self.kinds, self.fit = kinds, fit
        self.typical = median(c["level"] for c in trash)
        self.convert = mix(rows, ordinary, trash, fit, ordinary_share)
        self.weights = {id(group): placement_weights(group) for group in (trash, ordinary)}
        self.out, self.boss_turn, self.bosses_seen, self.trash_hits = [], 0, [], []

    def pull(self, key, row):
        rng = _rng(self.dungeon, key, row.get("index"), row.get("t0"))
        named = set(row["profile"].split(" + ")) if band_of(row) == "Single boss" else set()
        chance = self.convert.get(band_of(row), {False: 0.0, True: 0.0})
        boss = None
        if named and self.boss_list:
            boss = self.boss_list[self.boss_turn % len(self.boss_list)]
            self.boss_turn += 1
        enemies = []
        tuned = (boss_spells.damage_tuning(self.dungeon)
                 / boss_spells.damage_tuning(catalog_name(row.get("zone")), row.get("start")))
        for e in row["enemies"]:
            creature, change = self.pick(e, rng, boss, named, chance)
            from_trash = creature in self.trash and change == (1.0, 1.0)
            samples = creature.get("samples")
            if samples:
                # Draw the level and health together. A level 48 Jailer never had the level 49 health.
                npc, level, hp, _ = rng.choices(samples, weights=[s[3] for s in samples])[0]
                creature = dict(creature, id=npc, level=level, measured_hp=hp)
            is_boss = bool(boss) and e["name"] in named
            enemies.append(project_enemy(e, creature, self.kinds, self.fit, change, boss=is_boss, tuned=tuned,
                                         seconds=row["seconds"]))
            if is_boss:
                self.bosses_seen.append((len(self.out), len(enemies) - 1, e, creature, change, tuned))
            elif from_trash and enemies[-1].get("kind"):
                self.trash_hits.append(enemies[-1]["kind"]["hit"])
        self.out.append(dict(row, zone=self.dungeon, profile=boss["name"] if boss else row["profile"],
                             enemies=enemies, template=key, projected=True))

    def pick(self, e, rng, boss, named, chance):
        """(creature, (hit, health) change) for template enemy e: the pull's boss, or trash or an ordinary creature
        converted between classes by chance."""
        trash, ordinary = self.trash, self.ordinary
        if boss and e["name"] in named:
            return boss, (1.0, 1.0)
        low = non_elite(e, self.fit)
        if rng.random() < chance[low]:
            return (self.draw(trash, rng), (1 / ORDINARY_HIT, 1 / ORDINARY_HP)) if low else \
                (self.draw(ordinary, rng), (ORDINARY_HIT, ORDINARY_HP))
        if not low:
            return self.draw(trash, rng), (1.0, 1.0)
        if ordinary:
            return self.draw(ordinary, rng), (1.0, 1.0)
        return dict(id=e["id"], name=e["name"], level=self.typical, elite=False, boss=False, hp=None), (1.0, 1.0)

    def draw(self, group, rng):
        weights = self.weights[id(group)]
        return rng.choices(group, weights=weights)[0] if weights else rng.choice(group)


def placement_weights(group):
    """Each creature's placements in its dungeon, or None to draw equally: when the dungeon has no classic placements
    or none of the group's creatures is placed (Zul'Farrak's ordinary creatures are all summoned or event creatures).
    A creature with no placement of its own is a summon or an event creature, which the template's own adds stand
    for."""
    weights = [c.get("spawns") or 0.0 for c in group]
    return weights if group and sum(weights) > 0 else None


def mix(rows, ordinary, trash, fit, ordinary_share=None):
    """{band: {False: chance an elite becomes ordinary, True: chance an ordinary enemy becomes elite}}, so that the
    projected pulls have the dungeon's expected ordinary share: its share of ordinary placements when known
    (ordinary_share, which can also lower the templates' share), else its listed share of ordinary kinds times
    KIND_TO_PULL, or the templates' own share when that is larger.
    Each band's odds of an ordinary enemy are multiplied by one common factor, so big packs keep more of the ordinary
    adds than small pulls, as in the logs (Uldaman 0.61 of enemies in 5+ pulls against 0.16 in 2-4, Zul'Farrak 0.36
    against 0.21). Without ordinary creatures in the catalog the templates' ordinary share can only fall (to the
    placements' share) or stays, since an elite has no ordinary creature to become."""
    if not ordinary and ordinary_share is None:
        return {}
    counts: dict[str, list[int]] = {}
    for _, r in rows:
        band = rc_band(r)
        for e in r["enemies"]:
            if band == "Single boss" and e["name"] in r["profile"].split(" + "):
                continue
            pair = counts.setdefault(band, [0, 0])
            pair[0] += non_elite(e, fit)
            pair[1] += 1
    total = sum(n for _, n in counts.values())
    if not total:
        return {}
    current = sum(low for low, _ in counts.values()) / total
    if ordinary_share is not None:
        # Placements count every creature at level, so the share can move the mix either way. Without an ordinary
        # creature to draw, an elite cannot become ordinary, so the mix can only lose ordinary enemies.
        want = ordinary_share if ordinary else min(ordinary_share, current)
        if abs(want - current) < 1e-9 or not trash:
            return {}
    else:
        want = min(1.0, KIND_TO_PULL * len(ordinary) / (len(ordinary) + len(trash)))
        # The catalog lists only ordinary creatures with 1,000 health or more, so the listed share is a floor: a
        # dungeon whose listing falls short of the templates' own share keeps the templates' mix. Maraudon lists 2
        # ordinary kinds against 18 elite (target 0.13) and pulled 0.41 ordinary (docs/parser-validation.md,
        # "Maraudon against its projection").
        if want <= current:
            return {}

    def shifted(p, k):
        return 1.0 if p >= 1 else k * p / (1 - p + k * p)

    def share(k):
        return sum(shifted(low / n, k) * n for low, n in counts.values()) / total

    # Bisection on log k; a band with no ordinary enemy cannot gain any by an odds factor, so the mix falls short
    # of `want` when every ordinary enemy is in such bands (it then converts nothing there).
    lo, hi = -12.0, 12.0
    for _ in range(60):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if share(math.exp(mid)) < want else (lo, mid)
    k = math.exp((lo + hi) / 2)
    out = {}
    for band, (low, n) in counts.items():
        have, goal = low / n, shifted(low / n, k)
        if goal >= have:
            out[band] = {False: (goal - have) / (1 - have) if have < 1 else 0.0, True: 0.0}
        else:
            out[band] = {False: 0.0, True: (have - goal) / have}
    return out


def rc_band(row):
    return band_of(row)


def catalog_name(zone):
    """The catalog's name for a zone the game reports (GAME_NAMES), or the zone itself."""
    return GAME_NAMES.get(zone, zone)


def recorded_zones(sessions):
    """The catalog names of the zones with recorded pulls."""
    return {catalog_name(r["zone"]) for s in sessions.values() if not s.get("projected") for r in s["rows"]
            if r.get("zone")}


def projected_sessions(sessions, kinds, catalog=None):
    """{"projected <dungeon>": session} for every catalog dungeon without recorded pulls, each built from the
    template rows. Weights are set by projected_weights, through rotation_cumulative.weigh, by the character's level."""
    catalog = load_catalog() if catalog is None else catalog
    rows = templates(sessions)
    if not rows:
        return {}
    fit: dict = dict(hp_fit(catalog, kinds), classes={c["id"]: c["elite"] for cs in catalog.values() for c in cs})
    seen = recorded_zones(sessions)
    _, shares = load_spawns()
    out = {}
    for dungeon, creatures in sorted(catalog.items()):
        if dungeon in seen:
            continue
        session = project(dungeon, creatures, rows, kinds, fit, ordinary_target(dungeon, shares))
        if session:
            session["health_fit"] = dict(ratio=round(fit["ratio"], 3), pairs=fit["pairs"])
            out[f"projected {dungeon}"] = session
    return out


def summary(sessions, level):
    """The projected dungeons and the weight each pull of theirs has at this level (0 when out of range)."""
    weights = projected_weights(sessions, level)
    return [dict(dungeon=s["dungeon"], typical=s["typical"], pulls=len(s["rows"]),
                 weight=round(weights.get(key, 0.0), 4),
                 health=s.get("health_fit"))
            for key, s in sorted(sessions.items(), key=lambda kv: kv[1].get("typical", 0)) if s.get("projected")]


def lines(projected):
    """Markdown lines for the rotation and gear reports."""
    if not projected:
        return []
    out = ["### Projected dungeons", "",
           "Pulls of dungeons you have not recorded, built from your recorded pulls at level with each enemy replaced "
           "by one of the dungeon's creatures (pipeline/upcoming_dungeons.py). The weight is per pull; a recorded "
           "pull at your level weighs 1.", "",
           "| Dungeon | Median trash level | Pulls | Weight per pull |", "|---|---:|---:|---:|"]
    for p in projected:
        out.append(f"| {p['dungeon']} | {p['typical']:g} | {p['pulls']} | "
                   + (f"{p['weight']:.3f} |" if p["weight"] else "out of range |"))
    fit = projected[0].get("health")
    if fit:
        out += ["", f"Health: a creature's recorded health, else Wowhead's times {fit['ratio']:.2f} (recorded over "
                f"Wowhead on {fit['pairs']} creatures), else the replaced enemy's grown by level."]
    return out + [""]


def projected_weights(sessions, level):
    """{session key: weight per pull} for the projected dungeons (upcoming_dungeons) that count at this level. A
    dungeon counts when the level it is run at, its median trash level plus ABOVE, is within PROJECT_RANGE of the
    character; its weight falls with that distance as a recorded session's does, and the dungeons in range share
    PROJECTED_SHARE between them."""
    near = {key: abs(s["typical"] + ABOVE - level) for key, s in sessions.items()
            if s.get("projected") and abs(s["typical"] + ABOVE - level) <= PROJECT_RANGE}
    return {key: PROJECTED_SHARE * math.exp(-gap / LEVEL_SCALE) / len(near) for key, gap in near.items()}
