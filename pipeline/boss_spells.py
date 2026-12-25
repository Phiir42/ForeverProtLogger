"""Each dungeon boss's own spells for projected boss pulls (upcoming_dungeons.project_enemy).

Reads config/boss_spells.json, written by boss_spell_build.py from the creature spell scan of boss_spell_scan.py, or
the copy the background refresh makes of it with the newest logs (AUTO).

A boss profile lists the spells the boss casts, when it first casts each one and how often it repeats it (the
creature's EventAI timers), how likely the cast is to reach the tank, and each spell's damage. Forever scales creature
spells with the caster's level: a spell whose level is above 1 and which has no level cap deals its classic amount
times the scale in SCALE, measured on every creature spell in the logs. Weapon specials deal the boss's melee hit
plus the spell's bonus. A spell the boss itself cast on you in the logs uses the measured amount per hit, moved to the
boss's level by the same scale. docs/parser-validation.md, "Boss spells", gives the measurements and the comparison
with the recorded bosses.
"""
import json
from contextlib import contextmanager
from functools import lru_cache
from pathlib import Path

from pipeline import locations

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "config" / "boss_spells.json"
SCAN = locations.WORK / "boss-spell-scan.json"  # boss_spell_scan.py writes it
# The catalog with the newest logs applied, written by the background refresh (boss_spell_model.refresh()).
AUTO = locations.WORK / "boss-spells.json"
# Spell effects (1.12 Spell.dbc Effect column) that deal damage, and the aura types (EffectApplyAuraName).
SCHOOL_DAMAGE, HEALTH_LEECH, APPLY_AURA, TRIGGER_SPELL = 2, 9, 6, 64
WEAPON_FLAT = {17, 58, 121}  # weapon damage plus a bonus
WEAPON_PERCENT = 31
PERIODIC_DAMAGE, PERIODIC_TRIGGER, PROC_TRIGGER, PERIODIC_LEECH = 3, 23, 42, 53
# Implicit targets (EffectImplicitTargetA/B) that hit every enemy around the caster or in front of it, which
# includes the tank: 15 and 22 (area around the caster), 24 (cone in front).
AREA_TARGETS = {15, 22, 24}
# EventAI cast targets (creature_ai_scripts action param2): 0 the caster itself (its area spells hit the tank),
# 1 the current victim (the tank), 4 a random hostile unit, 5 a random unit that is not the victim, 2 and 3 the
# second and last on the threat list.
VICTIM, SELF, RANDOM = 1, 0, 4
# A random target is the tank once in five in a five-player group: a judgement that ignores range and pets.
GROUP = 5
# Damage over time ticks when neither the logs nor the spell give a count: a judgement, the median of the
# periodic spells recorded on you per cast (docs/parser-validation.md, "Boss spells").
DEFAULT_TICKS = 5
# Timing for a scripted boss (C++ AI in cmangos, no EventAI timers) when the logs have no casts: first cast at 5 to
# 10 seconds, then every 10 to 20 seconds. A judgement, near the median EventAI boss timer (first 9.7 s, repeat
# 15.5 s over the 140 EventAI bosses in the catalog).
DEFAULT_FIRST, DEFAULT_REPEAT = (5.0, 10.0), (10.0, 20.0)
# Seconds a spell with a cast time keeps the boss from starting another: creature casts from start to finish in the
# three largest December logs took Fireball 3.00 s (40 casts), Frostbolt 3.00 (32), Lightning Bolt 2.89 (29), Shadow
# Bolt 3.36 (80) and Poison Bolt 2.50 (75).
CAST_SECONDS = 3.0
# Bosses of this level and up take MELEE_ADJUST (boss_spell_model.melee_check) on their classic melee ratio.
MELEE_LEVEL = 40


# Dungeons whose enemies deal 10% more damage since 1 December 2026: Blizzard's hotfix raised all enemy damage in
# "high-level (50+) dungeons" and left lower dungeons unchanged. The note names no dungeon. In public logs the same
# creatures hit 1.09 to 1.10 times as hard after it in Blackrock Depths and Sunken Temple, and as before in Maraudon and
# Zul'Farrak (docs/parser-validation.md, "Enemy damage in level 50 and higher dungeons"). The rest are a judgement.
HIGH_LEVEL = frozenset({"Sunken Temple", "Alcaz Prison", "Blackmaw Hold", "Blackrock Depths", "Blackrock Spire",
                        "Scholomance", "Stratholme", "Dire Maul"})
HIGH_LEVEL_DAMAGE, HIGH_LEVEL_SINCE = 1.10, "2026-12-01"

# The catalog that load() returns in place of the files while held_out() is active.
_held = None


def load(path=None):
    """The catalog: the one held_out() set, else the refreshed copy in inputs/auto when it was made from the committed
    catalog as it is now, else the committed catalog. With a path, that file."""
    if path is not None:
        return load_file(path)
    if _held is not None:
        return _held
    return _load_default()


@contextmanager
def held_out(data):
    """Use data as the catalog inside the block: holdout_trials plays a run with the catalog built from the logs
    before it (boss_spell_model.before())."""
    global _held
    previous, _held = _held, data
    try:
        yield data
    finally:
        _held = previous


@lru_cache(maxsize=1)
def _load_default():
    data = load_file(CONFIG)
    if AUTO.exists():
        try:
            auto = load_file(AUTO)
        except ValueError:
            return data
        if auto.get("base") and auto["base"] == data.get("version"):
            return auto
    return data


def clear_cache():
    """Forget the default catalog read by load(), so the next call reads the files again."""
    _load_default.cache_clear()


def load_file(path):
    path = Path(path)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"bosses": {}}


def profile(npc, data=None):
    data = load() if data is None else data
    return data["bosses"].get(str(npc))


def damage_tuning(dungeon, start=None):
    """What Blizzard's 1 December change multiplies enemy damage by in this dungeon, for a pull that started at `start`
    (an ISO time, None for today)."""
    changed = dungeon in HIGH_LEVEL and (start is None or start >= HIGH_LEVEL_SINCE)
    return HIGH_LEVEL_DAMAGE if changed else 1.0


def melee_ratio(npc, data=None):
    """A boss's melee hit over its dungeon's elite trash hit: the classic data's ratio times the measured adjustment
    for bosses of level 40 and up (boss_spell_model.melee_check), or None for a boss not in the classic data."""
    data = load() if data is None else data
    boss = profile(npc, data)
    if not boss or not boss.get("melee_ratio"):
        return None
    adjust = data.get("melee_adjust", 1.0) if (boss.get("level") or 0) >= MELEE_LEVEL else 1.0
    return boss["melee_ratio"] * adjust


def scale(level, data=None):
    """Forever's multiplier on a scaled creature spell's classic damage at the caster's level (SCALE in the config),
    linear between the measured levels and held at the ends."""
    data = load() if data is None else data
    table = data.get("scale") or {}
    levels, ratios = table.get("levels") or [], table.get("ratio") or []
    if not levels:
        return 1.0
    if level <= levels[0]:
        return ratios[0]
    for (a, ra), (b, rb) in zip(zip(levels, ratios), zip(levels[1:], ratios[1:])):
        if level <= b:
            return ra + (rb - ra) * (level - a) / (b - a)
    return ratios[-1]


def part_amount(part, level, raw, data=None):
    """One hit of a spell part before your armor and resistances, at the caster's level. raw is the boss's melee hit
    before armor; weapon parts need it."""
    kind = part["kind"]
    if kind == "percent":
        return (raw or 0.0) * part["base"] / 100.0
    top = min(level, part["cap"]) if part.get("cap") else level
    amount = part["base"] + part.get("per_level", 0.0) * max(0.0, top - part.get("level", 0))
    if kind == "weapon":
        return (raw or 0.0) + amount
    if part.get("scaled"):
        amount *= scale(level, data)
    return amount * part.get("adjust", 1.0)


def hit_amount(spell, part, level, raw, data=None, tuning=1.0):
    """A measured spell uses the amount the logs recorded from this boss, moved to the new level: the part's own when
    the logs gave each part (Forever's spells), else the spell's when it has one part. `tuning` (damage_tuning)
    multiplies an unmeasured spell; a weapon part's melee hit already has it."""
    measured = part.get("measured")
    if measured and measured.get("amount"):
        amount = measured["amount"]
        if part.get("scaled") and measured.get("level"):
            amount *= scale(level, data) / scale(measured["level"], data)
        return amount
    measured = spell.get("measured")
    if measured and measured.get("amount") and len(spell["parts"]) == 1:
        amount = measured["amount"]
        if part.get("scaled") and measured.get("level"):
            amount *= scale(level, data) / scale(measured["level"], data)
        return amount
    return part_amount(part, level, raw, data) * (1.0 if part["kind"] in ("percent", "weapon") else tuning)


def mitigation(part, school, data=None):
    """(share of the hit that lands as damage before your shields and block, chance it is avoided) for the part's
    category, measured on creature spells in the logs (MITIGATION in the config)."""
    data = load() if data is None else data
    table = data.get("mitigation") or {}
    if part["kind"] == "dot":
        row = table.get("periodic")
    elif school == 1:
        row = table.get("physical")
    else:
        row = table.get("magic")
    return (row["factor"], row["avoid"]) if row else (1.0, 0.0)


def cast_rate(spell, data=None):
    """The share of a spell's timer casts that the boss gets off: the logs' own rate for a spell the boss cast in the
    recorded pulls, else the rate measured over the recorded bosses (RATE in the config). A health threshold or a
    single cast at the pull's start fires once."""
    if spell.get("event") == "hp" or not spell.get("repeat"):
        return 1.0
    if "rate" in spell:
        return spell["rate"]
    data = load() if data is None else data
    return data.get("rate", 1.0)


def casts(spell, seconds, rng, data=None):
    """Cast times within a pull of this length: the first between first[0] and first[1], then one every repeat, each
    kept at the spell's chance, its cast rate and its chance to reach the tank."""
    first, repeat = spell.get("first") or (0.0, 0.0), spell.get("repeat")
    if spell.get("event") == "hp":
        # A health threshold fires once when the boss falls to it, assuming health falls evenly over the pull.
        times = [seconds * (1.0 - spell.get("hp", 0) / 100.0)]
    else:
        times = []
        t = rng.uniform(*first)
        while t < seconds:
            times.append(t)
            if not repeat or repeat[1] <= 0:
                break
            t += rng.uniform(*repeat)
    chance = spell.get("chance", 1.0) * spell.get("tank", 1.0) * cast_rate(spell, data)
    return [t for t in times if t < seconds and rng.random() < chance]


def timeline(npc, level, seconds, raw, rng, data=None, resist=None):
    """(magic, other): the boss's spell damage on you as (second, amount) pairs. magic holds direct spells of a magic
    school before block and your absorbs; other holds physical specials and damage over time, net of armor and
    avoidance. None when the catalog has no profile for the boss. `resist` maps a school (1.12 school mask) to a
    factor on that school's direct spells and damage over time: a resistance aura (boss_auras). The random draws
    do not depend on it, so the same rng gives the same casts."""
    data = load() if data is None else data
    boss = profile(npc, data)
    if not boss:
        return None
    magic, other = [], []
    tuning = damage_tuning(boss.get("dungeon"))
    planned = sorted((when, k) for k, spell in enumerate(boss["spells"]) if spell.get("event") != "proc"
                     for when in casts(spell, seconds, rng, data))
    busy = -1.0
    for when, k in planned:
        spell = boss["spells"][k]
        if spell.get("cast"):
            # One spell with a cast time at a time: two bolts on 2.4 to 3.8 second timers cannot both be cast.
            if when < busy:
                continue
            busy = when + CAST_SECONDS
        for part in spell["parts"]:
            factor, avoid = mitigation(part, spell["school"], data)
            amount = (hit_amount(spell, part, level, raw, data, tuning) * factor
                      * (resist or {}).get(spell["school"], 1.0))
            ticks = max(1, round(part.get("hits", 1)))
            step = part.get("tick", 0.0)
            for j in range(ticks):
                t = when + (j + 1) * step if step else when
                if t >= seconds or rng.random() < avoid:
                    continue
                if part["kind"] == "spell" and spell["school"] != 1:
                    magic.append((round(t, 3), amount))
                else:
                    other.append((round(t, 3), amount))
    return sorted(magic), sorted(other)


def expected_dps(npc, level, raw, seconds, data=None):
    """Mean spell damage per second on you over a pull of this length, without random draws."""
    data = load() if data is None else data
    boss = profile(npc, data)
    if not boss:
        return None
    total, tuning = 0.0, damage_tuning(boss.get("dungeon"))
    for spell in boss["spells"]:
        if spell.get("event") == "proc":
            continue
        n = expected_casts(spell, seconds) * spell.get("chance", 1.0) * spell.get("tank", 1.0) * cast_rate(spell, data)
        for part in spell["parts"]:
            factor, avoid = mitigation(part, spell["school"], data)
            hits = max(1, round(part.get("hits", 1)))
            total += n * hits * hit_amount(spell, part, level, raw, data, tuning) * factor * (1 - avoid)
    return total / seconds if seconds else 0.0


def expected_casts(spell, seconds):
    if spell.get("event") == "hp":
        return 1.0
    first = sum(spell.get("first") or (0.0, 0.0)) / 2
    repeat = spell.get("repeat")
    if first >= seconds:
        return 0.0
    if not repeat or repeat[1] <= 0:
        return 1.0
    # One cast at `first`, then one per repeat: over pull lengths that do not fall on a cast, half a repeat's cast
    # on average after the last whole repeat.
    return 0.5 + (seconds - first) / (sum(repeat) / 2)
