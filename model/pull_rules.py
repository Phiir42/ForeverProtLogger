"""Combat rules, encounter inputs, priority policies and results for whole-pull simulation.

The event loop in pull_sim owns each run. This module does not schedule events or read exports.
"""
from bisect import bisect_left, bisect_right
from collections.abc import Callable
from dataclasses import dataclass, field
import math

from model.pull_events import EPS
from model.pull_healer import (  # noqa: F401  (pull_sim re-exports the healer names)
    HEALER_GCD, HOT_EVERY, HOT_TICKS, MEND_DELAY, Healer, HealerState, draw_quantile,
)

FURY, CRUSADER, WISDOM = "Seal of Fury", "Seal of the Crusader", "Seal of Wisdom"
STRIKE, SHIELD, GROUND = "Holy Strike", "Holy Shield", "Consecration"
JUDGE, SWIFT = "Judgement", "Swift Judgement"
HAMMER, GRAVE = "Hammer of Wrath", "Touch of the Grave"
JUSTICE = "Hammer of Justice"
# Hammer of Justice on enemies, logs of 7 November to 14 December (docs/parser-validation.md, "Hammer of Justice
# and Turn Undead"). Of 225 casts, 9 met an immune target (bosses and a few named enemies) and 5 of the other 216
# missed or were reflected. From level 40 on, 49 stuns ran until removed rather than until the target died: 39
# lasted the rank's full time and 10 half of it, for reasons the logs do not show. A stunned enemy swung 0 times
# in 211 stuns and first swung a median 0.15 s after release (122 stuns); a caster began its next cast a median
# 0.8 s after release (114), and 106 of 109 casts in progress when the stun landed never finished.
JUSTICE_MISS = 5 / 216
# Turn Undead rank 2 (tooltip, snapshot 179): 50 mana, 1.3 s cast, 30 s cooldown; the targeted undead flees for up
# to 15 s, damage may end it, one target at a time. The logs hold 2 casts (12 November, Shadowfang Keep: 7.6 s
# and 10.0 s), too few to measure when damage ends it. The model ends it at the next recorded hit on that enemy
# from anyone else and keeps your own attacks off it: the shortest fear the tooltip allows when the group keeps
# hitting it. A fear that ran its full 15 s is the other bound (docs/parser-validation.md).
TURN = "Turn Undead"
JUSTICE_HALF = 10 / 49
EXORCISM = "Exorcism"
LAY_ON_HANDS, HOLY_LIGHT, FLASH = "Lay on Hands", "Holy Light", "Flash of Light"
DIVINE_PROTECTION, DIVINE_SHIELD, PROTECTION = "Divine Protection", "Divine Shield", "Blessing of Protection"
# Instant spell, 1.5 / 3.5. Rank 4 tooltips change by 55 over 128 Holy power
# at level 49. The two recorded rank 3 critical hits did 1.5 times normal damage.
EXORCISM_COEFFICIENT = 3 / 7
# Holy Wrath rank 1 (Wowhead /forever spell 2812, level 50): 645 mana before talents, 2 s cast, 1 min cooldown,
# 368 to 434 Holy damage to every Undead and Demon enemy within 20 yards and a 2 s stun on them. Spell data gives
# spell power coefficient 0.19 (one effect, School Damage). No cast in the logs to 16 December, so its miss and
# crit follow Exorcism (Judgement's spell miss, 1.5 times on the spell crit chance) and its stun follows Hammer
# of Justice (JUSTICE_MISS) until casts are logged. A cast with a cast time: nothing is dodged, parried or blocked
# while it runs and hits set it back (PUSHBACK).
HOLY_WRATH = "Holy Wrath"
HOLY_WRATH_COEFFICIENT = 0.19
# Its cast without haste. The saved tooltip shows the hasted time (1.7 s under Warchief's Blessing, snapshot 221),
# and pull_sim applies the sheet's haste itself.
HOLY_WRATH_CAST = 2.0
HOLY_WRATH_TYPES = ("Undead", "Demon")
# Seals never cast in the logs to 15 December (docs/parser-validation.md, "Seal of Light, Seal of Justice and
# Blessing of Sacrifice"), modeled from their tooltips and rates from other sources.
LIGHT, JUSTICE_SEAL = "Seal of Light", "Seal of Justice"
# Talents the saved build lacks, modeled from their Forever tooltips (pipeline/talent_events.py). Seal of Command:
# 7 procs per minute (MaNGOS Zero spell_proc_event; a Wowhead /forever comment says 6, unmeasured here).
# Repentance: incapacitates a Humanoid for up to 6 s, broken by any damage (tooltip, snapshot 206).
# Holy Shock: 161 to 172 Holy damage (talent text, snapshot 206), 225 mana and 10 s cooldown (Wowhead /forever
# spell 20473), spell power coefficient taken as Exorcism's 3/7 (unmeasured).
COMMAND, REPENTANCE, HOLY_SHOCK = "Seal of Command", "Repentance", "Holy Shock"
COMMAND_PPM = 7.0
SEALS = (FURY, CRUSADER, WISDOM, LIGHT, JUSTICE_SEAL, COMMAND)
# All five saved ranks say 40% faster. The median interval ratio was 0.714 on 277 pairs.
CRUSADER_HASTE = 1.4
JUDGEMENTS = (JUDGE, SWIFT)

# Seal of Fury tooltip with a shield. Dungeon scaling varies by zone and enemy level (shield_audit.py).
LF_SHARE = 1.0
BULWARK = "Templar's Bulwark"
# Spell 1311015 tooltip and 109 casts. Forbearance is separate from the four-minute cooldown.
BULWARK_SECONDS, FORBEARANCE_SECONDS, BULWARK_CD = 8.0, 50.0, 240.0
LF_SECONDS = 10.0     # Light's Fury lasts this long unused (logs: 10.0 s between applied and removed)
# Parry haste, the classic client's rule (a parry takes 40% of the swing time off the parrying side's next swing,
# leaving at least 20%). Not measured in Forever logs: unmeasured until a comparison is in parser validation.
PARRY_HASTE = 0.40    # share of the swing time a parry takes off the next swing
PARRY_FLOOR = 0.20    # a parry leaves at least this share of the swing time
# Half-width of a non-crit hit's range as a share of its mean (logs at one spell power: Seal of Fury 26-29,
# Judgement of Fury 117-127, Mithril Shield Spike 15-20). The other abilities vary by 1 or 2 points.
HIT_SPREAD = dict(seal=0.05, judgement=0.04, shield_spike=0.14)
# Rank 5 talent tooltips, snapshot 201. The logs also show Redoubt after
# avoidance. The Reckoning lockout applies only to gains from blocks.
REDOUBT_CHANCE = 0.10
REDOUBT_SECONDS, REDOUBT_BLOCKS = 10.0, 5
RECKONING_LOCKOUT, RECKONING_MAX = 1.5, 4
# An aura's global cooldown before haste, as every paladin spell's but Holy Strike's (Spell.gcd). Changing aura costs
# no mana but takes the global cooldown (owner's observation, 18 December 2026); not measured in the logs yet.
AURA_GCD = 1.5
FIVE_SECONDS = 5.0
# Spirit regeneration after the five-second rule (docs/parser-validation.md, "Spirit regeneration timing").
# Mana accrues continuously, not in 2 s ticks: a gain between two readings is the rate times the time since the
# previous gain (120 consecutive gains). Gains over 3 mana are rare before 5.0 s after a payment (3 of 197 short
# brackets from 4.0 to 5.0 s against 31 of 113 from 5.0 to 5.6 s), yet the first gain after 5.0 s is the rate
# times (time - 4.6 s): a fit over 983 gains in 305 payment windows puts the start 0.40 s early (0.35 s on November
# logs, 0.40 s on December logs). The model credits SPIRIT_LEAD seconds of Spirit at the moment the rule ends.
SPIRIT_LEAD = 0.40

# Seal of Wisdom and Judgement of Wisdom (docs/parser-validation.md, "Wisdom mana returns, 15 December 2026").
# wisdom_calibration.py's isolated opportunities in 35 logs of 7 November to 14 December (no other candidate
# attack within 80 ms). Each return is the rank's tooltip mana (Seal 50 at rank 1, 71 at rank 3; Judgement 33 and
# 46): all 961 returns to you in the logs, 4 of them partly lost at full mana. Another paladin's Judgement of
# Wisdom on an enemy also returns mana to you when you hit it (rank 1 returns while yours was rank 3).
# - Seal: one chance per landed white swing or Holy Strike while the seal is up, 225 of 463 swings and 35 of 64
#   Holy Strikes. Two weapons cannot tell a flat chance from a 15 per minute rule: 51.7% of 288 swings with a
#   2.2 s sword (the rule gives 55.0%) and 46.5% of 43 with the 1.9 s one (47.5%). At 1.9 s the two differ by 2
#   points, so the model takes the pooled share.
# - Judgement: one chance per landed white swing (269 of 602) or Holy Strike (35 of 83) on the judged enemy and
#   per Consecration cast for each judged enemy in it (27 of 54, at the cast, before the first tick). A Judgement
#   of Fury on it returned mana 41 times in 62, 57 returns in all (one or two each).
# - The debuff lasts 40 s; your landed swings and Holy Strikes on the enemy refresh it (697 of 787 refreshes came
#   under 0.1 s after one, 56 at a Judgement). No enemy had your Judgement of Wisdom and Judgement of the Crusader
#   at once (0 of 122 Wisdom and 256 Crusader applications), so a new Judgement replaces the other.
# - A killing swing is assumed to bring no Seal of Wisdom return, as it brings no Seal of Fury hit (unmeasured).
WISDOM_SEAL_CHANCE = 260 / 527
WISDOM_JUDGED_CHANCE = 331 / 739
WISDOM_JOF_CHANCE, WISDOM_JOF_RETURNS = 41 / 62, 57 / 41
WISDOM_JUDGED_SECONDS = 40.0

# Seal of Light and Judgement of Light. The tooltips have the same form as Wisdom's (a chance per melee attack, a
# 40 s judgement whose chance per attack your strikes refresh). wowsims/forever measured both pairs with the same
# rates on Forever (tools/database/overrides/spell_overrides.go: 15 per minute for every rank of either seal, 50%
# for either judgement on landed melee swings), so the model takes Chris's measured Wisdom shares for Light.
# Heals are the tooltip's amount (53 and 34 at rank 2), take no spell power and cannot crit (wowsims casts them
# with an always-hit outcome). Only your own attacks heal you; Judgement of Light heals party members who hit the
# enemy, which the simulator does not track.
LIGHT_SEAL_CHANCE, LIGHT_JUDGED_CHANCE = WISDOM_SEAL_CHANCE, WISDOM_JUDGED_CHANCE
# Seal of Justice: a 2 s stun (spell 20170) on a melee hit. Wowhead lists the aura's proc chance as 100%, which
# is the trigger, not the rate. MaNGOS Zero's spell_proc_event gives 5 procs per minute for Seal of Justice and
# 20 for Seal of Light and Wisdom; Forever's Light and Wisdom run at 15, so Forever's Justice may run at 3.75.
# The model takes 5 per minute on the weapon's swing time, the higher of the two. Unmeasured.
JUSTICE_SEAL_PPM = 5.0
# Judgement of Justice (spell 20184) stops a judged enemy fleeing for 10 s. Replays use recorded swing times, so a
# fleeing enemy is already in them; the simulator gives the judgement no effect.

# Touch of the Grave, the Forsaken racial (docs/parser-validation.md, "Touch of the Grave and Hammer of Wrath").
# Passive 1260189's tooltip gives a 20% chance on spells and attacks. Logs: of 11,754 instants with a landed
# white swing, Holy Strike, Judgement, Exorcism or Hammer of Wrath, 15 s or more after the previous drain and
# killing blows left out, 2,312 drew one: 19.7% +/- 0.4% (19.7% in the 17 logs to 5 December, 19.6% in the 15
# since). The count of instants to the next drain is geometric. A swing's seal damage, Consecration,
# Retribution Aura, Holy Shield and the shield spike drew none, and a swing that lands with Reckoning's extra
# attacks rolls once (86 of 383 such instants since 6 December, 22.5%).
# Setup.values keys of steady item damage per second (physical, Holy, magic) on your target. Gear trials set them
# to price the gear model's effect channels of the same names (gear_trials.ITEM_RATES).
ITEM_RATE_KEYS = ("ITEM_DPS_PHYSICAL", "ITEM_DPS_HOLY", "ITEM_DPS_MAGIC")
GRAVE_CHANCE = 0.20
GRAVE_COOLDOWN = 15.0     # s between drains: the shortest of 2,330 gaps in 32 logs is 14.99
# Spell 1260198's tooltip: Shadow damage of 4% and a heal of 5% of your maximum health. Logs since
# 8 December: the damage before the target's modifiers is 3.94% to 4.01% of maximum health on 299 hits; it
# was 5% in the 19 logs before. It cannot crit (0 of 2,247) and takes nothing from spell power or attack power.
GRAVE_DAMAGE, GRAVE_HEAL = 0.04, 0.05
# Inside a dungeon the heal is GRAVE_HEAL x (B / L) ** GRAVE_HEAL_EXPONENT, L the drained enemy's level and B the
# lowest enemy level of the dungeon; outdoors it is the whole 5%. Logs since 8 December, heals that were not
# killing blows: the exponent from each level's mean is 1.67 to 1.78 at levels 18 to 21 in Wailing Caverns
# (B 17, 51 heals) and 1.71 to 1.75 at 23 to 26 in Blackfathom Deeps (B 22, 30 heals); 1.72 gives 0.888 at
# level 45 in Zul'Farrak against 0.889 logged (B 42). Outdoors 164 heals at levels 37 to 55 came to 0.997 to
# 1.002 of 5%. The cause of the rule is not known; it is a fit.
GRAVE_HEAL_EXPONENT = 1.72
# Share of enemy swings from outside your front 180 degrees, by enemies in the pull: 1 enemy 4.9% of 1,916 placed
# swings (265 pulls), 2 to 4 10.1% of 14,384 (486), 5 or more 13.6% of 34,424 (376); dungeon history of 7 November
# to 14 December, 1,146 pulls. The fallback where the dungeon history gives no pool (rotation_cumulative.behind_pools).
BEHIND_BY_ENEMIES = ((1, 0.049), (4, 0.101), (math.inf, 0.136))
# A pull's own placed swings count against its band's share as if the band's share came from this many swings.
# Split-half test on the same 1,146 pulls, predicting the second half of each pull's swings from the first:
# log-likelihood -7,143.7 with the band's share alone, -7,117.8 at 160, -7,109.4 at 250, -7,111.2 at 400,
# -7,279.9 at 40. Where the attacker stood early in a pull says little about where it stands later.
BEHIND_PRIOR_SWINGS = 250


def band_behind(enemies):
    """BEHIND_BY_ENEMIES for a pull with this many enemies."""
    return next(share for most, share in BEHIND_BY_ENEMIES if enemies <= most)


def pull_behind(sides, prior):
    """Chance that a swing of the pull comes from behind you, from its placed swings (True behind, False in front,
    None unplaced) shrunk toward the band's share `prior` (BEHIND_PRIOR_SWINGS)."""
    placed = [s for s in sides if s is not None]
    return (sum(placed) + BEHIND_PRIOR_SWINGS * prior) / (len(placed) + BEHIND_PRIOR_SWINGS)


# An enemy with a weapon in each hand misses this much more often (Classic's dual wield rule). Logs: the six
# creature kinds that show two hit sizes missed 25.6% of 3,630 swings against 7% for the other 139 kinds.
DUAL_WIELD_MISS = 0.19
# Where the crit window ends on an enemy swing's roll (0 to 1). A layout choice with no effect on any chance;
# it keeps the window still when dodge or block changes by a few points (Pull._mob_swing).
TABLE_ANCHOR = 0.5
# Hammer of Wrath rank 1, spell 24275: 286 to 314 Holy damage on a target at or below 20% health. 68 casts in
# the logs at 67 to 162 spell power: the damage before the target's modifiers follows the tooltip's range plus
# 3/7 of spell power (328 at 67, 360 at 147), 8 crits at twice the damage, no miss. The most health a
# target had before a hit was 19.1%.
HAMMER_MIN, HAMMER_MAX, HAMMER_COEFFICIENT, HAMMER_HEALTH = 286.0, 314.0, 3 / 7, 0.20
# Cast pushback. Each hit that deals damage to you during a cast with a cast time sets the cast back by the k-th
# value (the last repeats), and never by more than the time already cast. Logs of 7 November to 14 December, 32
# successful casts of Hammer of Wrath, Holy Light, Flash of Light and Turn Undead with 1 to 11 damaging hits:
# mean absolute error of the predicted end 0.089 s with these values, 0.35 s with 1.0 per hit, 0.38 s with 0.5,
# 0.28 s with 1.0 then 0.5. Fully absorbed hits and avoided swings did not delay a cast (8 and 4 casts).
PUSHBACK = (1.0, 0.8, 0.6, 0.4, 0.2)
# Defensive and healing spells (docs/parser-validation.md, "Defensive cooldowns and self-heals"). Tooltips of
# snapshot 179 (level 49) and the character's casts in 35 logs of 7 November to 14 December:
# - Templar's Bulwark, Divine Protection, Divine Shield and Blessing of Protection each apply Forbearance (126 of 126
#   casts), and none can be cast under it. Lay on Hands, Holy Light and Flash of Light do not (0 of 92).
# - Divine Protection: all physical attacks and spells on you miss (IMMUNE) for 8 s (4 of 4 auras lasted 8.0 s);
#   you cannot attack or use physical abilities. During it the logs show Consecration and Judgement and no white
#   swing or Holy Strike.
# - Divine Shield: all damage on you misses for 10 s (3 of 4 auras 9.9 to 10.0 s, one cancelled at 9.1 s); your
#   damage is halved. White swings, Holy Strike and Consecration went on during it.
# - Under these three, enemies mostly stop attacking you and turn on the group: 18 swings at you in their windows
#   against 174 in windows as long before them (Bulwark: 1,653 against 1,522). The simulator counts no damage on
#   you in the window and leaves the group's damage out; it keeps your threat where it was.
# - Blessing of Protection on yourself: physical attacks miss for 10 s; you cannot attack or use physical
#   abilities. Enemy spells still land.
# IMMUNITY: name -> (seconds, physical only, attacks blocked, share of your damage kept).
IMMUNITY = {DIVINE_PROTECTION: (8.0, False, True, 1.0), DIVINE_SHIELD: (10.0, False, False, 0.5),
            PROTECTION: (10.0, True, True, 1.0)}
FORBEARANCE_SPELLS = (BULWARK, DIVINE_PROTECTION, DIVINE_SHIELD, PROTECTION)
# Lay on Hands heals your maximum health: 17 of 17 heals were exactly the maximum before any overheal, 2 of them
# critical at 1.5 times. It sets your mana to 0, then restores the tooltip's mana to the target (Spell
# mana_to_target; rank 2 gives 250, and the log's mana after each of the 13 rank 2 self-casts is 250). It does
# not start the five-second rule (tooltip).
# A critical heal heals 1.5 times as much: Holy Light 763 against 510 to 552 at the same rank, Lay on Hands 3,153
# and 6,768 against maxima of 2,102 and 4,512.
HEAL_CRIT = 1.5
# Healing makes threat: half the effective heal, split between the enemies engaged with you, with Righteous Fury's
# Holy multiplier. Classic's rule, not measured on Forever.
HEAL_THREAT = 0.5
# Crit chance added per point of skill above the enemy's defense (your level minus the enemy's, times 5) on white
# swings, Holy Strike and Seal of Fury. Classic's rule; the logs fit 0.051 +/- 0.007 (formula_table).
LEVEL_CRIT_PER_POINT = 0.04

SOURCES = ("white", "seal", "judgement", "holy_strike", "consecration", "holy_shield", "ret_aura", "shield_spike",
           "hammer", "grave", "exorcism", "other", "heal", "item", "item_holy", "command", "eye", "holy_shock",
           "holy_wrath", "party", "cursed_eye")



def gcd_scale(char):
    """Share of a spell's global cooldown that is left under the character's haste. Haste shortens the global
    cooldown as it shortens the swing: casts on it come 1.50 s apart at the weapon's own swing time and 1.30 s
    apart under Warchief's Blessing's 15% (logs). A swing slower than the weapon's does not lengthen it. SPEED
    must hold haste only: an effect that sped up the swing alone left the global cooldown as it was."""
    return min(1.0, char["SPEED"] / char["W_SPEED"]) if char.get("W_SPEED") else 1.0


@dataclass(frozen=True)
class Spell:
    """A castable ability: mana cost, cooldown and global cooldown in seconds (0: off the global cooldown; the
    time is the one without haste).
    family names the ability whose cooldown and effect it shares (a lower Consecration rank). tick and extra_tick
    are a Consecration rank's damage per tick at 0 spell power, on the first four enemies and on the rest.
    cast_time is the seconds from start to success without haste. The global cooldown starts with the cast;
    the cost is paid and the cooldown starts at success (logs, Hammer of Wrath)."""
    cost: float = 0.0
    cooldown: float = 0.0
    gcd: float = 1.5
    family: str | None = None
    tick: float | None = None
    extra_tick: float | None = None
    cast_time: float = 0.0
    stun_seconds: float | None = None  # Hammer of Justice's or Holy Wrath's full stun; None: no stun
    holy_range: tuple | None = None  # Exorcism's or Holy Wrath's damage at zero Holy power
    flee_seconds: float | None = None  # Turn Undead's longest fear
    heal: tuple | None = None  # a heal's (low, high) as the sheet's tooltip gives it, spell power included
    lay_on_hands: bool = False  # heals your maximum health, drains your mana, then restores mana_to_target
    mana_to_target: float = 0.0
    dispel: bool = False  # removes the oldest running Encounter.dispellable effect on you (Cleanse, Purify)

    def global_cooldown(self, name, scale):
        """None of 88 hasted Alcaz gaps after Holy Strike were under 1.45 seconds."""
        return self.gcd if (self.family or name) == STRIKE else self.gcd * scale


@dataclass(frozen=True)
class Resolve:
    """Gross HP range and seconds between Krol'dok Resolve heals."""
    low: int
    high: int
    cooldown: float
    mortal_strike: tuple = ()  # seconds from recorded application to removal on the tank


@dataclass(frozen=True)
class ItemProc:
    """An item proc the simulator rolls: on `triggers` ("hit": a landed white swing or Holy Strike, "spell": a landed
    Judgement, Exorcism or Hammer of Wrath, "struck": an enemy swing that reaches you, "block": a block), with
    `chance` per event and `cooldown` seconds after a proc. It deals `damage` to `targets` enemies (Holy damage
    takes the Holy threat multiplier, other schools the physical one; vs: (creature type, multiplier) pairs), heals
    `heal`, returns `mana`, or adds `extra_attacks` to your next swing (as Reckoning's are). A damage over time is
    dealt at the proc. A timed all-school reduction applies to each subsequent hit while active."""
    name: str
    triggers: tuple
    chance: float
    cooldown: float = 0.0
    damage: float = 0.0
    holy: bool = False
    targets: int = 1
    vs: tuple = ()
    heal: float = 0.0
    mana: float = 0.0
    extra_attacks: int = 0
    reduction: float = 0.0
    reduction_seconds: float = 0.0


SIM_TRIGGERS = {"hit": ("hit",), "attack": ("hit", "spell"), "spell": ("spell",), "struck": ("struck",),
                "block": ("block",)}


def _proc_values(e):
    """Return the effect parameters for ItemProc, or None for an unsupported absorb."""
    amount = e.get("amount") or 0.0
    if e["kind"] == "damage":
        kw = dict(damage=amount, holy=e.get("school") == "Holy", targets=int(e.get("targets") or 1),
                  vs=tuple(sorted((e.get("vs") or {}).items())))
    elif e["kind"] == "absorb":
        # Force of Will (11810) reduces every hit. A fixed pool or a school restriction needs other rules.
        if e.get("school") != "All" or not e.get("absorb_per_hit") or not e.get("seconds"):
            return None
        kw = dict(reduction=e["absorb_per_hit"], reduction_seconds=e["seconds"])
    elif e["kind"] == "heal":
        kw = dict(heal=amount)
    elif e["kind"] == "mana":
        kw = dict(mana=amount)
    else:
        kw = dict(extra_attacks=int(e.get("attacks") or 1))
    return kw


def item_procs(effects, weapon_speed, defaults=None):
    """ItemProc records for the item_effects records the simulator plays: procs on your hits, spells, the swings
    that reach you and blocks, that deal damage, heal, return mana or give extra attacks. A proc with a rate per
    minute rolls ppm x weapon_speed / 60 per hit; one whose tooltip gives no rate takes item_effects.DEFAULTS."""
    from model import item_effects
    d = {**item_effects.DEFAULTS, **(defaults or {})}
    fallback = dict(hit=d["hit_ppm"] * weapon_speed / 60, attack=d["attack_chance"], spell=d["spell_chance"],
                    struck=d["struck_chance"], block=d["block_chance"])
    out = []
    for e in effects or ():
        triggers = SIM_TRIGGERS.get(e.get("trigger"))
        if not triggers or e["kind"] not in ("damage", "heal", "mana", "extra_attacks", "absorb") or e.get("every"):
            continue
        if e.get("per_cast") or e.get("self_share") or e.get("zone_only"):
            continue
        chance = e.get("chance")
        if chance is None and e.get("ppm"):
            chance = e["ppm"] * weapon_speed / 60
        if chance is None:
            chance = fallback[e["trigger"]]
        kw = _proc_values(e)
        if kw is None:
            continue
        out.append(ItemProc(name=e["text"].removeprefix("Equip: "), triggers=triggers,
                            chance=min(1.0, chance),
                            cooldown=e.get("cooldown_s") or 0.0, **kw))
    return tuple(out)


@dataclass(frozen=True)
class Ogre:
    """Ogre Dominance at pull start. The five-piece tooltip gives 30 seconds and 20 stacks. health is the maximum
    health one stack adds (1 Stamina); replays leave it 0 because their recorded maximum health already has the
    stacks, and a priced gear trial sets it (gear_trials.ogre_dominance)."""
    cooldown: float
    stacks: int = 0
    age: float = 0.0
    duration: float = 30.0
    cap: int = 20
    health: float = 0.0


class OgreState:
    """Measure Stamina over time independently of the recorded maximum health in validation."""

    def __init__(self, effect):
        self.effect = effect
        self.stacks = effect.stacks
        self.ready = effect.cooldown - effect.age if effect.stacks else 0.0
        self.expires = effect.duration - effect.age
        self.last = self.area = 0.0
        self.gains = 0
        self.counted = effect.stacks if effect.health else 0   # stacks in maximum health (EnemyActions._ogre_contact)

    def stack_seconds(self, now):
        return self.area + self.stacks * max(0.0, min(now, self.expires) - self.last)

    def contact(self, now):
        if now + EPS < self.ready:
            return
        self.area = self.stack_seconds(now)
        self.last = now
        if now >= self.expires:
            self.stacks = 0
        if self.stacks < self.effect.cap:
            self.stacks += 1
            self.gains += 1
        self.ready = now + self.effect.cooldown
        self.expires = now + self.effect.duration


@dataclass(frozen=True)
class Setup:
    """The character for one simulation: the model's CHAR, TALENTS and ASSUMPTIONS values and the spells it can cast.

    table(enemy level) returns the hit table against that level as fractions (see fixed_table and formula_table).
    crusader_power is the value of Judgement of the Crusader on its target: your Holy abilities take it as spell
    power, Holy Strike takes C_HSTRIKE_TARGET of it and Retribution Aura none. spirit_mps is the mana per
    second Spirit gives outside the five-second rule (None: the model's REGEN_BASE + SPI_REGEN x Spirit).
    righteous_fury False removes the threat multipliers and Improved Righteous Fury's damage reduction.
    iron_creed is the share Iron Creed takes off swings at you for iron_creed_seconds after a Holy Strike, with
    Righteous Fury up. grave_chance is Touch of the Grave's chance per landed hit (0 for a character
    without the racial), grave_damage its damage as a share of your maximum health (GRAVE_DAMAGE; 0.05 for a
    replay of a pull before 8 December)."""
    char: dict
    talents: dict
    values: dict
    spells: dict
    table: Callable[[float], dict[str, float]]
    crusader_power: float = 0.0
    spirit_mps: float | None = None
    righteous_fury: bool = True
    iron_creed: float = 0.0
    iron_creed_seconds: float = 6.0
    shield_charges: int = 4
    shield_seconds: float = 10.0
    seal_seconds: float = 30.0
    crusader_seconds: float = 40.0
    ground_ticks: int = 8
    ground_interval: float = 1.0
    lf_share: float = LF_SHARE
    forbearance_seconds: float = FORBEARANCE_SECONDS
    grave_chance: float = 0.0
    grave_damage: float = GRAVE_DAMAGE
    # Mana per Seal of Wisdom return and per Judgement of Wisdom return (the rank's tooltip). 0 models none.
    wisdom_seal_mana: float = 0.0
    wisdom_judged_mana: float = 0.0
    wisdom_seconds: float = WISDOM_JUDGED_SECONDS
    # Health per Seal of Light heal and per Judgement of Light heal on you (the rank's tooltip). 0 models none.
    light_seal_heal: float = 0.0
    light_judged_heal: float = 0.0
    light_seconds: float = WISDOM_JUDGED_SECONDS
    justice_stun_seconds: float = 0.0  # Seal of Justice's stun (tooltip); 0 models none
    ret_changes: tuple = ()  # (seconds, active) from the player's native Retribution Aura events
    # (seconds, Retribution Aura on after it, armor it adds) for a change of aura in the pull: it waits for the first
    # free global cooldown from then and takes that global cooldown with no mana (an aura is a spell on the global
    # cooldown, Chris 18 December 2026). The policy casts nothing on the global cooldown while it waits. None: none.
    aura_swap: tuple | None = None
    fury_changes: tuple = ()  # (seconds, active) from the player's native Righteous Fury aura events
    hp_changes: tuple = ()  # (seconds, maximum health) for recorded validation only
    # The maximum health the hp_changes were recorded under. A sheet with another maximum (a build or item with more
    # Stamina played on a recorded pull) moves each recorded maximum by the same difference, so the change keeps its
    # size and the sheet's extra health is not lost at the first buff the log shows. None: no shift.
    hp_base: float | None = None
    resolve: Resolve | None = None
    ogre: Ogre | None = None
    # Spells of the spellbook that a recorded replay plays as recorded instead (its heals on you): a policy
    # comparison on the replay can add them back.
    held_spells: dict = field(default_factory=dict)
    crusader_ap: float = 0.0  # active seal's melee attack power, separate from the Judgement's Holy bonus
    recorded_block_value: float | None = None  # prior GetShieldBlock reading in historical replay only
    shield_block_pct: float = 0.0  # percent more block value while Holy Shield is up (an item's ability modifier)
    crusader_ranks: tuple = ()  # (spell ID, melee attack power) from saved tooltips
    item_procs: tuple = ()  # ItemProc records of the worn items
    # Talents that the saved build may not have yet (pipeline/talent_events.py prices them). strike_damage multiplies
    # Holy Strike's damage (Sacred Arbiter). shieldsworn: a landed Holy Strike also deals a Holy Shield hit while
    # Holy Shield is up and returns Shield Specialization's mana, without using a charge or the return's internal
    # cooldown (the talent text). judgement_return is (chance, share of the judged seal's cost) a landed Judgement
    # gives back (Sanctified Judgement).
    strike_damage: float = 1.0
    shieldsworn: bool = False
    spell_block_seconds: float = 6.0  # Shieldsworn tooltip, buff 1328551 on all 168 Alcaz Holy Strikes
    shared_strike_refund: bool = False  # optional sensitivity test contrary to the saved Shieldsworn text
    judgement_return: tuple = (0.0, 0.0)
    # vindication: (chance per landed melee attack, enemy attack power taken off, seconds, spread). With spread your
    # white swings and Holy Strike go to an engaged enemy without the debuff while your target has it (tab
    # targeting). vengeance: (damage share per stack, most stacks, seconds) after a non-periodic crit of yours.
    # crit_reflect: Eye for an Eye's share of a crit you take dealt back to its enemy, at most half your health.
    # focus_chance: Spiritual Focus's chance that a hit does not push back Holy Light or Flash of Light.
    # casting_regen: Reverence's share of Spirit regeneration that continues inside the five-second rule.
    # command: Seal of Command (procs per minute, share of weapon damage, Judgement low, Judgement high).
    # turn_types: creature types Turn Undead affects (Turn Evil adds Demon).
    # ground_bonus: Consecrated Ground's extra Holy damage on the first four enemies standing in Consecration.
    vindication: tuple = ()
    vengeance: tuple = ()
    crit_reflect: float = 0.0
    focus_chance: float = 0.0
    casting_regen: float = 0.0
    command: tuple = ()
    turn_types: tuple = ("Undead",)
    ground_bonus: float = 0.0


def threat_multipliers(setup, active):
    """Righteous Fury applies to all damage and again to Holy damage. Spell bonuses apply in either state."""
    a, t = setup.values, setup.talents
    phys = 1 + a["RF_ALL"] if active else 1.0
    holy = (phys + a["RF_HOLY"] if a["RF"] == "add" else phys * (1 + a["RF_HOLY"])) if active else 1.0
    # Touch of the Grave is Shadow. Applying only the all-damage bonus is an unmeasured assumption.
    return dict(white=phys, seal=holy, judgement=holy, holy_strike=holy * t["HSTRIKE_THREAT"],
                consecration=holy, holy_shield=holy * a["HS_THREAT"], ret_aura=holy, shield_spike=phys,
                hammer=holy, grave=phys, exorcism=holy, other=phys, heal=holy * HEAL_THREAT,
                item=phys, item_holy=holy, command=holy, eye=phys, holy_shock=holy, holy_wrath=holy,
                # Group buffs that deal damage in your name (Windfury Totem's attacks, Thorns): Physical and Nature.
                # Cursed Murloc Eye's Shadow hits take the all-damage bonus only, like Touch of the Grave.
                party=phys, cursed_eye=phys)


def regen(setup):
    """(mana per second at all times, mana per second from Spirit outside the five-second rule)."""
    c, a = setup.char, setup.values
    spirit = setup.spirit_mps if setup.spirit_mps is not None else a["REGEN_BASE"] + a["SPI_REGEN"] * c["SPI"]
    return c["MP5"] / 5 + a["MANA_SPRING"], spirit


@dataclass(frozen=True)
class PartyDamage:
    """Cumulative external damage to one enemy, in pull seconds. Only player damage is replaced.

    If it outlives the recording, extend the observed effective rate on this enemy. This is a
    judgement for comparisons, not a prediction of party retargeting.
    """
    times: tuple
    totals: tuple
    end: float
    tail_dps: float

    def delivered(self, when):
        n = bisect_right(self.times, when)
        return (self.totals[n-1] if n else 0) + max(0, when - self.end) * self.tail_dps

    def lethal_time(self, required, now=0.0, rate=0.0):
        """When the recorded damage plus `rate` per second from `now` first reaches `required` (cumulative)."""
        if rate <= 0:
            n = bisect_left(self.totals, required)
            if n < len(self.times):
                return self.times[n]
            if self.tail_dps > 0:
                return self.end + (required - (self.totals[-1] if self.totals else 0)) / self.tail_dps
            return math.inf
        # Between recorded steps the total grows at rate (and the tail after the recording); check each stretch.
        knots = sorted({*self.times[bisect_right(self.times, now):], *([self.end] if self.end > now else [])})
        a = now
        for b in [*knots, math.inf]:
            reached = self.delivered(a) + rate * (a - now)
            if reached >= required:
                return a
            crossing = a + (required - reached) / (rate + (self.tail_dps if a >= self.end else 0.0))
            if crossing < b:
                return crossing
            a = b
        return math.inf


@dataclass(frozen=True)
class Mob:
    """One enemy. swing is its mean melee hit before armor and block, spread the +/- share it varies by, speed the
    seconds between its swings and swing_uptime the share of those swings it makes (the rest go to casts and
    stuns). arrive is the second of the pull it reaches you; its first swing comes within one swing time of that.
    It leaves at `leave` when that is set (a recorded pull), otherwise when its health is gone. other_dps is the
    non-swing damage per second it lands on you. swing_times replays its swings at exactly these seconds."""
    level: float
    name: str = "enemy"
    hp: float | None = None
    armor: float | None = None
    swing: float = 0.0
    spread: float = 0.15
    speed: float = 2.0
    swing_uptime: float = 1.0
    arrive: float = 0.0
    leave: float | None = None
    other_dps: float = 0.0
    in_ground: bool = True
    swing_times: tuple | None = None
    lf_share: float | None = None
    # Attempt-aligned log data. Missing values and swings beyond the log use the profile.
    behind: tuple = ()
    defender_armor: tuple = ()  # historical replay only, never replace the candidate sheet
    swing_bases: tuple = ()
    guid: str | None = None
    party: PartyDamage | None = None
    # The highest other player's cumulative threat on this enemy, from a recording (pull_sim_report.rival_curve).
    # It only counts toward Result.at_risk and Pull.rival_threat; it does not damage the enemy.
    rival: PartyDamage | None = None
    heals: tuple = ()  # (second, effective heal, healer index or None)
    dual_wield: bool = False  # a weapon in each hand: DUAL_WIELD_MISS more misses
    focus_at: float | None = None  # first recorded white attempt against this target
    retarget: tuple = ()  # later switches back to this enemy
    other_hits: tuple = ()
    contacts: tuple = ()  # seconds of its physical special attacks that can give an Ogre Dominance stack
    swing_outcomes: tuple = ()  # diagnostic replay only, aligned with swing_times
    stuns: tuple = ()  # recorded [application, removal) in seconds, already reflected in swing_times
    creature_type: str | None = None
    boss: bool = False  # the pull's boss: Seal of the Crusader opens on it alone (Priority.wants)
    # A recorded pull's enemy that your white swing killed. That swing brings no Seal of Fury hit, and the
    # replay drops the seal hit of your last swing on it before `leave` (pull_sim.Pull._white).
    killed_by_swing: bool = False
    wisdom_left: float = 0.0  # seconds your Judgement of Wisdom on it has left when the pull opens
    swing_school: int = 1  # combat log damage mask, physical unless a recorded school is known

    magic_hits: tuple = ()  # (second, direct magic damage before block and personal absorbs)

    @property
    def physical_swing(self):
        return bool(self.swing_school & 1)


@dataclass(frozen=True)
class Encounter:
    """A pull: its enemies in the order the group kills them, and what happens around you.

    group_dps is the others' damage per second on the kill target and group_cleave_dps on each other enemy, from
    group_delay seconds after the first enemy arrives. top_threat_share is the share of that damage that is one
    player's threat (their threat per damage included); with it above 0 a run counts the seconds an enemy's
    highest group threat is above 110% of yours.
    move_share is the share of the pull you spend moving, in stretches of about move_seconds; your swing timer
    runs on while you move, so the share of white swings this costs is smaller (swings_lost). no_melee lists fixed
    (start, end) windows without your melee instead (a recorded pull). switch_seconds is the time without melee
    after your target dies. ground_share is the chance a Consecration tick reaches an enemy in it.
    heal_per_second is the group's healing on you at a steady rate, and healer the group's healer (Healer); with
    either a run tracks your health. healer_attacked says whether enemies attacked the healer during the pull (a
    recorded pull); None draws it per run from Healer.attacked_chance and the number of enemies.
    mana_events are (second, mana) gains from outside the model. extra_hits are the landed melee attacks from
    outside the model (a Windfury Totem's) as seconds or (second, damage) pairs: each brings the seal's hit on the
    kill target and deals its damage there as the party source. thorns is the damage a group member's Thorns deals
    to an enemy for each of its swings that reaches you (hit, block or absorb), 0 without Thorns.
    behind_share is the chance that an enemy swings from outside your front 180 degrees when its Mob.behind has no
    recorded side for the swing; such a swing can miss, crit or crush and is never dodged, parried or blocked.
    grave_base_level is the dungeon's lowest enemy level,
    which sets Touch of the Grave's heal (GRAVE_HEAL_EXPONENT); None outdoors, where the heal is whole."""
    mobs: tuple
    max_seconds: float = 300.0
    group_dps: float = 0.0
    group_cleave_dps: float = 0.0
    group_delay: float = 0.0
    top_threat_share: float = 0.0
    move_share: float = 0.0
    move_seconds: float = 2.0
    no_melee: tuple = ()
    switch_seconds: float = 0.0
    ground_share: float = 1.0
    heal_per_second: float | None = None
    healer: Healer | None = None
    healer_attacked: bool | None = None
    mana_events: tuple = ()
    grave_base_level: float | None = None
    extra_hits: tuple = ()
    thorns: float = 0.0
    behind_share: float = 0.0
    # (second, damage after mitigation but before the two modeled absorbs).
    other_hits: tuple = ()
    # Threat from a hypothetical rival is independent of the damage already in the party timeline.
    rival_tps: float = 0.0
    # (second, gross heal) for recorded self-directed spells and consumables held fixed in the replay.
    self_heals: tuple = ()
    special_blocks: tuple = ()  # recorded blocks outside the melee swing table, in seconds
    special_contacts: tuple = ()  # recorded physical hits outside the melee swing table, in seconds
    replay_to_end: bool = False  # historical poison ticks can outlast every enemy
    # Effects on you that a dispel removes: (second applied, ((second, damage after mitigation), ...)) each. A tick
    # lands unless a dispel removed the effect after it was applied and before the tick.
    dispellable: tuple = ()
    # Recorded Power Word: Shield grants (pull second, capacity, expiry second). Historical validation only.
    priest_shields: tuple = ()
    # Isolated hostile melee abilities in other_hits, as (second, enemy index) for historical validation.
    melee_specials: tuple = ()
    # Historical validation only. Recorded special blocks (second, enemy index, can trigger a spike).
    block_responses: tuple = ()
    # Historical melee abilities (second, enemy index, landed), including dodges, parries and misses.
    redoubt_attempts: tuple = ()
    # Diagnostic only. Gross party heals (second, amount) replace the reactive healer.
    party_heals: tuple = ()


@dataclass(frozen=True)
class Start:
    """Your state when the pull opens: mana, active seal and time left, Holy Shield's time and charges left,
    cooldowns left by ability, global cooldown left, Consecration's time left, seconds since the last mana spend,
    Shield Specialization's internal cooldown left, Iron Creed's time left and the time until Touch of the
    Grave can drain again."""
    mana: float
    seal: str | None = FURY
    seal_left: float | None = None
    shield_left: float = 0.0
    shield_charges: int | None = None
    cooldowns: dict = field(default_factory=dict)
    gcd_left: float = 0.0
    ground_left: float = 0.0
    ground_spell: str = GROUND
    since_spend: float | None = None
    refund_left: float = 0.0
    creed_left: float = 0.0
    lf_left: float = 0.0
    lf_pool: float = 0.0
    bulwark_left: float = 0.0
    bulwark_pool: float = 0.0
    forbearance_left: float = 0.0
    grave_left: float = 0.0
    health: float | None = None   # explicit health enables tracking even without healing
    redoubt_left: float = 0.0
    redoubt_charges: int | None = None
    spell_block_left: float = 0.0
    # Mana an item restores as the pull opens, before the first cast; the cap discards what does not fit, and
    # spending still counts from mana (gear_trials.item_rates, live_encounters.measure).
    item_mana: float = 0.0


@dataclass
class Result:
    """One simulated pull. threat and damage are sums over enemies; *_by_source split them by ability. taken holds
    the damage that reached you by kind (melee, other), with absorbed (Light's Fury), bulwark, blocked and raw
    (before armor) beside it. paid is mana actually deducted, including partial payment on a forced replay.
    counts holds incoming swing outcomes (block_logged: the blocks that left damage after absorbs, which is how the
    combat log shows a block), your swing outcomes and proc counts. burst is the most damage taken in
    any `window` seconds. at_risk is the enemy-seconds a group member's threat was above 110% of yours.
    low_mana is the time spent unable to afford the cheapest ability on the global cooldown. healing holds
    Touch of the Grave's heals: grave is what the 5% of maximum health came to, grave_over the part above full
    health when health is tracked. With a healer it also holds healer and hot (the healer's direct heals and
    heal over time, overheal included), healer_over and hot_over, healer_mana (the share of the healer's mana
    pool spent) and healer_casts. Recorded self-heals contribute self and self_over, gross and excess healing; worn
    item procs item and item_over.
    health_min is the lowest health when health is tracked. by_mob holds each
    enemy's swings at you in encounter order: swings, miss, dodge, parry, block, crit and crush counts, raw
    (before armor) and taken (after block and absorbs)."""
    seconds: float
    threat: float
    threat_by_mob: list
    threat_by_source: dict
    damage_by_source: dict
    taken: dict
    counts: dict
    casts: list
    issues: list
    mana_end: float
    mana_min: float
    mana_gained: dict
    burst: float
    at_risk: float
    deaths: list
    died_at: float | None
    early_threat: float
    engaged_seconds: float
    low_mana: float = 0.0
    paid: float = 0.0
    enemy_seconds: float = 0.0
    healing: dict = field(default_factory=dict)
    by_mob: list = field(default_factory=list)
    health_min: float | None = None
    lowest_share: float | None = None
    wisdom_overflow: float = 0.0


def fixed_table(values):
    """One hit table for every enemy level, from the model's ASSUMPTIONS (an export's log values)."""
    row = dict(own_miss=max(0.0, values["OWN_MISS"]) / 100, mob_dodge=max(0.0, values["MOB_DODGE"]) / 100,
               mob_parry=max(0.0, values["MOB_PARRY"]) / 100, glance=max(0.0, values["GLANCE"]),
               judge_miss=max(0.0, values["JUDGE_MISS"]) / 100, cons_miss=max(0.0, values["CONS_MISS"]) / 100,
               hsh_miss=max(0.0, values["HSH_MISS"]) / 100, ret_miss=max(0.0, values["RET_MISS"]) / 100,
               judge_crit=max(0.0, values["JUDGE_CRIT"]) / 100, level_crit=0.0)
    return FixedTable(row)


class FixedTable:
    """The same hit table row at every enemy level. A class, not a closure, so a Setup pickles to sim_pool's
    worker processes."""

    def __init__(self, row):
        self.row = row

    def __call__(self, mob_level):
        return self.row


def formula_table(level, hit, crit, expertise=0.0):
    """A hit table per enemy level from ability_formulas.hit_table, for a character of this level, hit, crit and
    expertise (all in %). level_crit is what the enemy's level adds to the sheet's crit chance on white swings,
    Holy Strike and Seal of Fury hits: Classic's 0.04% per point of skill difference, 5 points a level, negative
    against higher enemies. Logs of 9-14 December with a sheet: white swings 592 crits where the sheet plus this
    rule gives 581 and the sheet alone 493 (fit 0.051 +/- 0.007 per point); Holy Strike 77 against 76 and 65;
    Seal of Fury 460 against 445 and 376 (docs/parser-validation.md, "Crit against lower-level enemies").
    Judgement has its own term (JUDGE_CRIT); Consecration, Exorcism and Hammer of Wrath keep the sheet's."""
    return FormulaTable(level, hit, crit, expertise)


class FormulaTable:
    """formula_table's rows per enemy level, made on first use. A class, not a closure, so a Setup pickles to
    sim_pool's worker processes."""

    def __init__(self, level, hit, crit, expertise):
        self.level, self.hit, self.crit, self.expertise = level, hit, crit, expertise
        self.rows = {}

    def __call__(self, mob_level):
        from model import ability_formulas as af
        row = self.rows.get(mob_level)
        if row is None:
            level = self.level
            t = af.hit_table(level, mob_level, self.hit, self.crit, self.expertise)
            row = self.rows[mob_level] = dict(
                own_miss=max(0.0, t["OWN_MISS"]) / 100, mob_dodge=max(0.0, t["MOB_DODGE"]) / 100,
                mob_parry=max(0.0, t["MOB_PARRY"]) / 100, glance=max(0.0, t["GLANCE"]),
                judge_miss=max(0.0, t["JUDGE_MISS"]) / 100, cons_miss=max(0.0, t["CONS_MISS"]) / 100,
                hsh_miss=max(0.0, t["HSH_MISS"]) / 100, ret_miss=max(0.0, t["RET_MISS"]) / 100,
                judge_crit=max(0.0, t["JUDGE_CRIT"]) / 100,
                level_crit=LEVEL_CRIT_PER_POINT * 5 * (level - mob_level) / 100)
        return row


def swings_lost(move_share, speed, move_seconds=2.0):
    """Share of your white swings that moving for move_share of a pull costs, in stretches of mean move_seconds
    (exponential lengths, as Pull plans them) with a weapon of this speed.

    The swing timer runs on while you are out of reach and the waiting swing lands when you are back. A stretch of
    L seconds that starts U seconds before the next swing was due costs max(0, L - U) of swing time; with U
    uniform over one swing time that is move_seconds^2 / speed x (1 - exp(-speed / move_seconds)) per stretch."""
    if move_share <= 0:
        return 0.0
    return move_share * move_seconds / speed * (1 - math.exp(-speed / move_seconds))


def move_share_for(lost, speed, move_seconds=2.0):
    """The move_share that costs `lost` of your white swings (the inverse of swings_lost)."""
    if lost <= 0:
        return 0.0
    return lost * speed / (move_seconds * (1 - math.exp(-speed / move_seconds)))


class Priority:
    """Cast the first usable ability of `order` whenever one is ready:
    a seal only when it is down or within refresh_window of ending, Seal of the Crusader once a pull and only until
    its Judgement is on the target, Judgements only where they do something (under Seal of Wisdom: while the target
    lacks its debuff), Holy Shield only with no charges left, Consecration only when none is on the ground, and no
    seal while sim.seal_lock is set (a policy around this one keeps its seal).

    reserve maps an ability to the mana that must remain after casting it. min_targets maps an ability to the
    number of engaged enemies it needs. below maps an ability to the share of maximum health you must be under
    for it to go out (only in a run that tracks your health)."""

    def __init__(self, order, reserve=None, refresh_window=0.0, min_targets=None, not_before=None, below=None):
        self.order = tuple(order)
        self.below = below or {}
        self.reserve = reserve or {}
        self.refresh_window = refresh_window
        self.min_targets = min_targets or {}
        self.not_before = not_before or {}

    def price(self, name, spell):
        if not spell.cost:
            return 0
        return spell.cost + self.reserve.get(name, self.reserve.get(spell.family or name, 0.0))

    def wants(self, sim, name, *, check_mana=True):
        """Whether the order casts name now: its minimum delay has passed, you have the mana (when check_mana), enough
        enemies are engaged, your health is under its line, and the seal, debuff and cooldown
        conditions for that spell hold."""
        now = sim.now
        if now < self.not_before.get(name, 0):
            return False
        spell = sim.spells[name]
        family = spell.family or name
        if check_mana and sim.mana + EPS < self.price(name, spell):
            return False
        need = self.min_targets.get(name, self.min_targets.get(family, 0))
        if need and sim.engaged < need:
            return False
        if name in self.below and (sim.health is None or sim.health >= self.below[name] * sim.max_hp):
            return False
        seal = sim.seal if sim.seal_end > now + EPS else None
        if not self.seal_allows(sim, name, seal, now):
            return False
        if name == SHIELD and sim.shield_charges > 0 and sim.shield_end > now + EPS:
            return False
        return not (family == GROUND and sim.ground_ticks)

    def seal_allows(self, sim, name, seal, now):
        """Whether the active seal and the target's Crusader, Light and Wisdom debuffs allow casting name now."""
        judged = sim.crusader_on_target()
        crusade = sim.crusader_target()
        if name in SEALS and not self.seal_change_allowed(sim, name, seal, now):
            return False
        if name == FURY and seal == CRUSADER and not judged and crusade:
            return False
        # Seal of the Crusader opens the pull once, on the boss where the pull has one: you judge it on the boss and
        # change to Seal of Fury (the owner's rule, 16 December 2026). Reopening on every new target cost the
        # Maraudon boss pulls with adds 3.7 Crusader casts and 16% of their threat per second
        # (docs/parser-validation.md).
        if name == CRUSADER and (judged or sim.crusader_cast or not crusade):
            return False
        return self._light_and_judgement(sim, name, seal, judged, crusade)

    def _light_and_judgement(self, sim, name, seal, judged, crusade):
        # Judgement of Light as an opener: Seal of Light, Judgement, then Seal of Fury, as with the Crusader.
        lit = (seal == LIGHT or name == LIGHT) and sim.light_on_target()
        if name == FURY and seal == LIGHT and not lit:
            return False
        if name == LIGHT and lit and FURY in self.order and LIGHT not in self.below:
            return False
        return not (name in JUDGEMENTS and (seal == CRUSADER and (judged or not crusade)
                                            or seal == WISDOM and sim.wisdom_on_target()
                                            or seal == LIGHT and lit or seal == JUSTICE_SEAL or seal not in SEALS))

    def seal_change_allowed(self, sim, name, seal, now):
        """Whether seal name may replace the active seal: not while the same seal has more than the refresh window
        left or the seal is locked, and not while a seal kept for low health (below) has your health under its
        line."""
        if seal == name and sim.seal_end > now + self.refresh_window or sim.seal_lock:
            return False
        return not (seal in self.below and seal != name and sim.health is not None
                    and sim.health < self.below[seal] * sim.max_hp)

    def __call__(self, sim, *, on_choice=None):
        used = set()
        while True:
            need = math.inf
            for name in self.order:
                if name in used or name not in sim.spells or not sim.usable(name, check_mana=False):
                    continue
                if not self.wants(sim, name, check_mana=False):
                    continue
                spell = sim.spells[name]
                price = self.price(name, spell)
                if spell.cost and sim.mana + EPS < price:
                    need = min(need, price)
                    continue
                if on_choice is not None:
                    on_choice(sim, used, name)
                sim.cast(name)
                used.add(name)
                break
            else:
                if need <= sim.max_mana:
                    sim.wait_for_mana(need)
                return


# Seconds from your health first falling under a rule's share to the press. A judgement: a reaction to the health
# bar, not measured.
REACTION = 0.5


class Emergency(Priority):
    """Plays `base`, and first casts a defensive spell or a heal on yourself while your health is under its share of
    maximum. rules are (name, share) pairs, tried in order; one is cast per call. A rule fires `reaction` seconds
    after health first fell under its share, if health is still under it then. A Priority with no order of its own,
    so the simulator wakes it as it wakes `base`."""

    def __init__(self, base, rules, reaction=REACTION):
        super().__init__(())
        self.base, self.rules, self.reaction = base, tuple(rules), reaction
        self.sim, self.below = None, {}

    def __call__(self, sim):
        if sim is not self.sim:
            self.sim, self.below = sim, {}
        if sim.health is not None and sim.died_at is None:
            for name, share in self.rules:
                if name not in sim.spells:
                    continue
                if sim.health >= share * sim.max_hp:
                    self.below.pop(name, None)
                    continue
                since = self.below.setdefault(name, sim.now)
                if sim.now + EPS < since + self.reaction:
                    sim.wake_at(since + self.reaction)
                    continue
                if sim.usable(name) and sim.cast(name):
                    self.below.pop(name, None)
                    break
        self.base(sim)


def run_stats(values):
    n = len(values)
    mean = sum(values) / n
    var = sum((v - mean) ** 2 for v in values) / (n - 1) if n > 1 else 0.0
    ordered = sorted(values)

    def q(p):
        return ordered[min(n - 1, max(0, int(round(p * (n - 1)))))]
    return dict(mean=mean, sd=math.sqrt(var), se=math.sqrt(var / n), p5=q(0.05), p50=q(0.5), p95=q(0.95))


def summarize(results):
    """Mean, standard deviation, standard error and 5th, 50th and 95th percentiles of each quantity over runs."""
    r0 = results[0]
    out = dict(runs=len(results))
    simple = dict(seconds=lambda r: r.seconds, threat=lambda r: r.threat,
                  tps=lambda r: r.threat / r.seconds if r.seconds else 0.0,
                  damage_taken=lambda r: r.taken["melee"] + r.taken["other"],
                  dtps=lambda r: (r.taken["melee"] + r.taken["other"]) / r.seconds if r.seconds else 0.0,
                  mana_end=lambda r: r.mana_end, mana_min=lambda r: r.mana_min, burst=lambda r: r.burst,
                  at_risk=lambda r: r.at_risk, early_threat=lambda r: r.early_threat,
                  low_mana=lambda r: r.low_mana,
                  least_threat=lambda r: min(r.threat_by_mob) if r.threat_by_mob else 0.0,
                  issues=lambda r: float(len(r.issues)))
    for key, get in simple.items():
        out[key] = run_stats([get(r) for r in results])
    for group in ("threat_by_source", "damage_by_source", "taken", "counts", "mana_gained", "healing"):
        out[group] = {k: run_stats([getattr(r, group)[k] for r in results]) for k in getattr(r0, group)}
    names = sorted({name for r in results for _, name in r.casts})
    out["casts"] = {name: run_stats([sum(1 for _, n in r.casts if n == name) for r in results]) for name in names}
    out["died"] = sum(1 for r in results if r.died_at is not None) / len(results)
    if r0.health_min is not None:
        out["health_min"] = run_stats([r.health_min for r in results])
    return out
