"""Event simulation of whole pulls for a Protection Paladin.

One run plays one pull as timed events: each enemy's swings, your white swings, casts, Consecration ticks, procs,
absorbs and mana changes. Every outcome is rolled from the hit tables and per-hit values the formula model uses
(forever_prot_weights_model.py, ability_formulas.py), so one run is one possible pull and many runs give the spread
of threat, damage taken and mana for one way of playing it.

What a run tracks that the rate model averages over a whole pull:
- Each enemy has its own level, armor, health, swing timer, arrival and death, so the number of enemies changes
  during the pull and Consecration, Holy Shield's charges, Redoubt, Reckoning and Shield Specialization meet the
  actual sequence of swings.
- Threat on each enemy, by ability, with Righteous Fury's multipliers.
- Mana second by second: costs, Shield Specialization's refunds and their internal cooldown, MP5, and Spirit outside
  the five-second rule (continuous, with SPIRIT_LEAD seconds credited when the rule ends).
- Time without melee: enemies still running in, a change of target, and movement.

Rules measured from the logs for this simulator (docs/parser-validation.md, "Pull simulator"):
- Seal of Fury's absorb (Light's Fury) holds LF_SHARE of the latest seal hit. A new seal hit replaces what is
  left of it. It lasts LF_SECONDS or until hits use it up.
- A parry takes PARRY_HASTE of the swing time off the parrying side's next swing, down to PARRY_FLOOR of it left.
- Reckoning's stored attacks all land with your next swing, each with its own seal hit.
- Haste shortens the global cooldown by the share it shortens your swing time.

Assumed from Classic and marked where used: crushing blows from enemies three or more levels above you.

The module does no file reading. pipeline/pull_sim_report.py builds a Setup from an export and runs it.
"""
from bisect import bisect_left, bisect_right
import heapq
import math
import random
from collections import deque
from dataclasses import dataclass, field

from forever_prot_weights_model import physical_share

FURY, CRUSADER, WISDOM = "Seal of Fury", "Seal of the Crusader", "Seal of Wisdom"
STRIKE, SHIELD, GROUND = "Holy Strike", "Holy Shield", "Consecration"
JUDGE, SWIFT = "Judgement", "Swift Judgement"
HAMMER, GRAVE = "Hammer of Wrath", "Touch of the Grave"
JUSTICE = "Hammer of Justice"
EXORCISM = "Exorcism"
# Instant spell, 1.5 / 3.5. Rank 4 tooltips change by 55 over 128 Holy power
# at level 49. The two recorded rank 3 critical hits did 1.5 times normal damage.
EXORCISM_COEFFICIENT = 3 / 7
SEALS = (FURY, CRUSADER, WISDOM)
JUDGEMENTS = (JUDGE, SWIFT)

# Seal of Fury tooltip with a shield. Dungeon scaling varies by zone and enemy level (shield_audit.py).
LF_SHARE = 1.0
BULWARK = "Templar's Bulwark"
# Spell 1311015 tooltip and 109 casts. Forbearance is separate from the four-minute cooldown.
BULWARK_SECONDS, FORBEARANCE_SECONDS, BULWARK_CD = 8.0, 50.0, 240.0
LF_SECONDS = 10.0     # Light's Fury lasts this long unused (logs: 10.0 s between applied and removed)
PARRY_HASTE = 0.40    # share of the swing time a parry takes off the next swing
PARRY_FLOOR = 0.20    # a parry leaves at least this share of the swing time
# Half-width of a non-crit hit's range as a share of its mean (logs at one spell power: Seal of Fury 26-29,
# Judgement of Fury 117-127, Mithril Shield Spike 15-20). The other abilities vary by 1 or 2 points.
HIT_SPREAD = dict(seal=0.05, judgement=0.04, shield_spike=0.14)
REDOUBT_CHANCE = 0.10
REDOUBT_SECONDS, REDOUBT_BLOCKS = 10.0, 5
RECKONING_LOCKOUT, RECKONING_MAX = 1.5, 4
FIVE_SECONDS = 5.0
# Spirit regeneration after the five-second rule (docs/parser-validation.md, "Spirit regeneration timing").
# Mana accrues continuously, not in 2 s ticks: a gain between two readings is the rate times the time since the
# previous gain (120 consecutive gains). Gains over 3 mana are rare before 5.0 s after a payment (3 of 197 short
# brackets from 4.0 to 5.0 s against 31 of 113 from 5.0 to 5.6 s), yet the first gain after 5.0 s is the rate
# times (time - 4.6 s): a fit over 983 gains in 305 payment windows puts the start 0.40 s early (0.35 s on November
# logs, 0.40 s on December logs). The model credits SPIRIT_LEAD seconds of Spirit at the moment the rule ends.
SPIRIT_LEAD = 0.40

# Touch of the Grave, the Forsaken racial (docs/parser-validation.md, "Touch of the Grave and Hammer of Wrath").
# Passive 1260189's tooltip gives a 20% chance on spells and attacks. Logs: of 11,754 instants with a landed
# white swing, Holy Strike, Judgement, Exorcism or Hammer of Wrath, 15 s or more after the previous drain and
# killing blows left out, 2,312 drew one: 19.7% +/- 0.4% (19.7% in the 17 logs to 5 December, 19.6% in the 15
# since). The count of instants to the next drain is geometric. A swing's seal damage, Consecration,
# Retribution Aura, Holy Shield and the shield spike drew none, and a swing that lands with Reckoning's extra
# attacks rolls once (86 of 383 such instants since 6 December, 22.5%).
GRAVE_CHANCE = 0.20
GRAVE_COOLDOWN = 15.0     # s between drains: the shortest of 2,330 gaps in 32 logs is 14.99
# Spell 1260198's tooltip: Shadow damage of 4% and a heal of 5% of your maximum health. Logs since
# 8 December: the damage before the target's modifiers is 3.94% to 4.01% of maximum health on 299 hits; it
# was 5% in the 19 logs before. It cannot crit (0 of 2,247) and takes nothing from spell power or attack power.
GRAVE_DAMAGE, GRAVE_HEAL = 0.04, 0.05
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
EPS = 1e-9

SOURCES = ("white", "seal", "judgement", "holy_strike", "consecration", "holy_shield", "ret_aura", "shield_spike",
           "hammer", "grave", "exorcism", "other")

(_ARRIVE, _LEAVE, _DIE, _MOB_SWING, _SWING, _TICK, _WAKE, _CAST, _MANA, _MOVE, _EXTRA, _OTHER, _END, _HEAL, _TARGET,
 _FINISH, _HEALER, _FURY_CHANGE, _SELF_HEAL, _MAX_HEALTH, _SPECIAL_BLOCK, _SPECIAL_CONTACT) = range(22)

# The group's healer (docs/parser-validation.md, "Healing received from the group"). Renew's ticks: 2,450 gaps
# between ticks of one cast on the character, median 3.000 s (10th to 90th percentile 2.991 to 3.009); 5 ticks on
# most of 703 casts. Renew is an instant and takes the healer's global cooldown (tooltip).
HOT_TICKS, HOT_EVERY = 5, 3.0
HEALER_GCD = 1.5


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
    stun_seconds: float | None = None  # conditional effect on generated swings, zero for a failed stun
    holy_range: tuple | None = None  # Exorcism damage at zero Holy power


@dataclass(frozen=True)
class Resolve:
    """Gross HP range and seconds between Krol'dok Resolve heals."""
    low: int
    high: int
    cooldown: float


@dataclass(frozen=True)
class Ogre:
    """Ogre Dominance at pull start. The five-piece tooltip gives 30 seconds and 20 stacks."""
    cooldown: float
    stacks: int = 0
    age: float = 0.0
    duration: float = 30.0
    cap: int = 20


class OgreState:
    """Measure Stamina over time independently of the recorded maximum health in validation."""

    def __init__(self, effect):
        self.effect = effect
        self.stacks = effect.stacks
        self.ready = effect.cooldown - effect.age if effect.stacks else 0.0
        self.expires = effect.duration - effect.age
        self.last = self.area = 0.0
        self.gains = 0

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
    without the racial) and grave_heal_scale the share of its 5% heal that arrives (see Pull._grave)."""
    char: dict
    talents: dict
    values: dict
    spells: dict
    table: object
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
    grave_heal_scale: float = 1.0
    fury_changes: tuple = ()  # (seconds, active) from the player's native Righteous Fury aura events
    hp_changes: tuple = ()  # (seconds, maximum health) for recorded validation only
    resolve: Resolve | None = None
    ogre: Ogre | None = None


def threat_multipliers(setup, active):
    """Righteous Fury applies to all damage and again to Holy damage. Spell bonuses apply in either state."""
    a, t = setup.values, setup.talents
    phys = 1 + a["RF_ALL"] if active else 1.0
    holy = (phys + a["RF_HOLY"] if a["RF"] == "add" else phys * (1 + a["RF_HOLY"])) if active else 1.0
    # Touch of the Grave is Shadow. Applying only the all-damage bonus is an unmeasured assumption.
    return dict(white=phys, seal=holy, judgement=holy, holy_strike=holy * t["HSTRIKE_THREAT"],
                consecration=holy, holy_shield=holy * a["HS_THREAT"], ret_aura=holy, shield_spike=phys,
                hammer=holy, grave=phys, exorcism=holy, other=phys)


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

    def lethal_time(self, required):
        n = bisect_left(self.totals, required)
        if n < len(self.times):
            return self.times[n]
        if self.tail_dps > 0:
            return self.end + (required - (self.totals[-1] if self.totals else 0)) / self.tail_dps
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
    heals: tuple = ()  # (second, effective heal, healer index or None)
    dual_wield: bool = False  # a weapon in each hand: DUAL_WIELD_MISS more misses
    focus_at: float | None = None  # first recorded white attempt against this target
    retarget: tuple = ()  # later switches back to this enemy
    other_hits: tuple = ()
    swing_outcomes: tuple = ()  # diagnostic replay only, aligned with swing_times
    stuns: tuple = ()  # recorded [application, removal) in seconds, already reflected in swing_times
    creature_type: str | None = None


@dataclass(frozen=True)
class Healer:
    """The group's healer as it treats you. It starts a direct heal when the share of your maximum health that it
    expects to be missing when the heal lands reaches a threshold drawn from `start_deficit`, and the heal lands
    `cast` seconds later for a share of your maximum health drawn from `size`. The expected share is the missing
    share now plus the damage you took in the last `lookback` seconds, at that rate over the cast time (0: the
    missing share now). It puts a heal over time on you (HOT_TICKS ticks HOT_EVERY seconds apart, `hot` of your
    maximum health in all) when the missing share reaches a draw from `hot_deficit` and none is running, with
    chance `hot_chance`; when it passes one over it waits for its next direct heal. A direct heal that is due goes
    first. Each threshold is drawn again after the cast it started. The tuples are quantiles at equal steps of
    probability from 0 to 1 (draw_quantile). heal_mana and hot_mana are one cast's share of the healer's mana pool.
    The thresholds are measured with the healer also healing others, so they include that delay.
    With reference_hp set, `size` and `hot` are shares of that health instead of yours, so a heal stays the same
    amount when your maximum health changes; the thresholds stay shares of yours. Inside one log, missing health at
    a direct heal's landing grows as your maximum health to the power 0.82 +/- 0.14 and the heal as 0.09 +/- 0.06
    (2,295 heals, 39 groups of one healer and spell; docs/parser-validation.md).
    pipeline/incoming_healing.py fits these from recorded pulls."""
    start_deficit: tuple
    size: tuple
    cast: float = 2.5
    lookback: float = 0.0
    hot_deficit: tuple = ()
    hot: float = 0.0
    hot_chance: float = 1.0
    heal_mana: float = 0.0
    hot_mana: float = 0.0
    reference_hp: float | None = None


def draw_quantile(quantiles, rng):
    """A value from a distribution given as quantiles at equal steps of probability, interpolated linearly."""
    n = len(quantiles)
    if n == 1:
        return quantiles[0]
    x = rng.random() * (n - 1)
    k = min(int(x), n - 2)
    return quantiles[k] + (quantiles[k + 1] - quantiles[k]) * (x - k)


class HealerState:
    """What the healer is doing during one run. took() records damage you take; act() is called whenever your health
    drops or a heal lands and returns the events the healer's decision schedules: (second, "heal", "tick" or
    "free", amount)."""

    def __init__(self, healer, max_hp, rng):
        self.h, self.max_hp, self.rng = healer, max_hp, rng
        self.heal_hp = healer.reference_hp or max_hp
        self.busy = 0.0
        self.hot_end = -math.inf
        self._next_heal()
        self.hot_at = draw_quantile(healer.hot_deficit, rng) if healer.hot_deficit and healer.hot > 0 else math.inf
        self.mana = 0.0
        self.casts = dict(heal=0, hot=0)
        self.recent = deque()
        self.recent_sum = 0.0

    def _next_heal(self):
        self.size = draw_quantile(self.h.size, self.rng)
        self.heal_at = draw_quantile(self.h.start_deficit, self.rng)

    def took(self, now, amount):
        if self.h.lookback > 0:
            self.recent.append((now, amount))
            self.recent_sum += amount

    def expected(self, now, missing):
        """The share of maximum health the healer expects to be missing when a heal started now lands."""
        h = self.h
        if h.lookback <= 0:
            return missing
        while self.recent and self.recent[0][0] < now - h.lookback:
            self.recent_sum -= self.recent.popleft()[1]
        return missing + self.recent_sum / h.lookback * h.cast / self.max_hp

    def act(self, now, health):
        if now + EPS < self.busy:
            return []
        h, missing = self.h, 1 - health / self.max_hp
        if self.expected(now, missing) >= self.heal_at:
            self.busy = now + h.cast
            size = self.size
            self._next_heal()
            if self.hot_at == math.inf and h.hot_deficit and h.hot > 0:
                self.hot_at = draw_quantile(h.hot_deficit, self.rng)
            self.mana += h.heal_mana
            self.casts["heal"] += 1
            return [(self.busy, "heal", size * self.heal_hp)]
        if missing >= self.hot_at and now + EPS >= self.hot_end:
            if self.rng.random() >= h.hot_chance:
                # Passed over until the healer's next direct heal.
                self.hot_at = math.inf
                return []
            self.busy = now + HEALER_GCD
            self.hot_end = now + HOT_TICKS * HOT_EVERY
            self.hot_at = draw_quantile(h.hot_deficit, self.rng)
            self.mana += h.hot_mana
            self.casts["hot"] += 1
            tick = h.hot * self.heal_hp / HOT_TICKS
            # A wake when the global cooldown ends, so a heal that is due then is not left until the next hit.
            return [(now + HOT_EVERY * (k + 1), "tick", tick) for k in range(HOT_TICKS)] + [(self.busy, "free", 0.0)]
        return []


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
    either a run tracks your health.
    mana_events are (second, mana) gains from outside the model. extra_hits are the seconds of landed melee
    attacks from outside the model (a Windfury Totem's): each brings the seal's hit on the kill target.
    behind_share is the chance that an enemy swings from outside your front 180 degrees; such a swing can miss,
    crit or crush and is never dodged, parried or blocked."""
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
    mana_events: tuple = ()
    extra_hits: tuple = ()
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
    health: float | None = None   # your health when the pull opens; None is full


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
    pool spent) and healer_casts. Recorded self-heals contribute self and self_over, gross and excess healing.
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


def fixed_table(values):
    """One hit table for every enemy level, from the model's ASSUMPTIONS (an export's log values)."""
    row = dict(own_miss=max(0.0, values["OWN_MISS"]) / 100, mob_dodge=max(0.0, values["MOB_DODGE"]) / 100,
               mob_parry=max(0.0, values["MOB_PARRY"]) / 100, glance=max(0.0, values["GLANCE"]),
               judge_miss=max(0.0, values["JUDGE_MISS"]) / 100, cons_miss=max(0.0, values["CONS_MISS"]) / 100,
               hsh_miss=max(0.0, values["HSH_MISS"]) / 100, ret_miss=max(0.0, values["RET_MISS"]) / 100,
               judge_crit=max(0.0, values["JUDGE_CRIT"]) / 100, white_crit=0.0)
    return lambda level: row


def formula_table(level, hit, crit, expertise=0.0):
    """A hit table per enemy level from ability_formulas.hit_table, for a character of this level, hit, crit and
    expertise (all in %). white_crit is what the enemy's level adds to the sheet's crit chance on white swings:
    Classic's 0.04% per point of skill difference (logs: 27.5% of 444 swings at level 48 against level 20 with
    20.5% on the sheet, 26.1% by this rule)."""
    import ability_formulas as af
    rows = {}

    def table(mob_level):
        row = rows.get(mob_level)
        if row is None:
            t = af.hit_table(level, mob_level, hit, crit, expertise)
            row = rows[mob_level] = dict(
                own_miss=max(0.0, t["OWN_MISS"]) / 100, mob_dodge=max(0.0, t["MOB_DODGE"]) / 100,
                mob_parry=max(0.0, t["MOB_PARRY"]) / 100, glance=max(0.0, t["GLANCE"]),
                judge_miss=max(0.0, t["JUDGE_MISS"]) / 100, cons_miss=max(0.0, t["CONS_MISS"]) / 100,
                hsh_miss=max(0.0, t["HSH_MISS"]) / 100, ret_miss=max(0.0, t["RET_MISS"]) / 100,
                judge_crit=max(0.0, t["JUDGE_CRIT"]) / 100, white_crit=0.04 * 5 * (level - mob_level) / 100)
        return row
    return table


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
    """Cast the first usable ability of `order` whenever one is ready, with rotation_search.run_priority's rules:
    a seal only when it is down or within refresh_window of ending, Seal of the Crusader only until its Judgement
    is on the target, Judgements only where they do something, Holy Shield only with no charges left,
    Consecration only when none is on the ground.

    reserve maps an ability to the mana that must remain after casting it. min_targets maps an ability to the
    number of engaged enemies it needs."""

    def __init__(self, order, reserve=None, refresh_window=0.0, min_targets=None, not_before=None):
        self.order = tuple(order)
        self.reserve = reserve or {}
        self.refresh_window = refresh_window
        self.min_targets = min_targets or {}
        self.not_before = not_before or {}

    def price(self, name, spell):
        if not spell.cost:
            return 0
        return spell.cost + self.reserve.get(name, self.reserve.get(spell.family or name, 0.0))

    def wants(self, sim, name, *, check_mana=True):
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
        seal = sim.seal if sim.seal_end > now + EPS else None
        judged = sim.crusader_on_target()
        if name in SEALS and seal == name and sim.seal_end > now + self.refresh_window:
            return False
        if name == FURY and seal == CRUSADER and not judged:
            return False
        if name == CRUSADER and judged:
            return False
        if name in JUDGEMENTS and (seal == CRUSADER and judged or seal not in (FURY, CRUSADER)):
            return False
        if name == SHIELD and sim.shield_charges > 0 and sim.shield_end > now + EPS:
            return False
        if family == GROUND and sim.ground_ticks:
            return False
        return True

    def __call__(self, sim):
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
                sim.cast(name)
                used.add(name)
                break
            else:
                if need <= sim.max_mana:
                    sim.wait_for_mana(need)
                return


class Pull:
    """One run. Build it, call run(), read the Result. A policy is called with the Pull whenever something
    happened or became ready and casts through cast(); `casts` replays (second, name, enemy index or None) casts
    at their times instead, whatever the modeled state allows (each disagreement is listed in the result)."""

    def __init__(self, setup, encounter, start, policy=None, casts=(), seed=0, window=5.0, block_samples=None):
        self.block_samples = block_samples
        self.setup, self.enc = setup, encounter
        c, t, a = setup.char, setup.talents, setup.values
        # Separate streams, so that two ways of playing one seed meet the same enemy rolls and the same movement:
        # one per enemy for its swings and what they proc, one per enemy for whether it stands behind you at a
        # swing, one for your attacks, one for timing (movement and the enemies' first swings).
        self.rng_mob = [random.Random((seed + 1) * 1009 + i) for i in range(len(encounter.mobs))]
        self.rng_behind = [random.Random((seed + 1) * 2003 + i) for i in range(len(encounter.mobs))]
        self.rng_out = random.Random(seed * 3 + 2)
        self.rng_env = random.Random(seed * 3 + 3)
        # Its own stream: a character with the racial meets the same swing and spell rolls as one without.
        self.rng_grave = random.Random(seed * 3 + 4)
        self.policy = policy
        self.spells = setup.spells
        if EXORCISM in self.spells:
            self.rng_exorcism = random.Random(seed * 3 + 8)
        self.window = window

        self.level = c["LEVEL"]
        self.sp = c["SP"]
        self.w_min, self.w_max, self.speed = c["W_MIN"], c["W_MAX"], c["SPEED"]
        # Holy Strike's weapon damage takes attack power at HSTRIKE_NORM_SPEED where the sheet's weapon damage
        # has it at the weapon's own swing time (W_SPEED; SPEED has haste in it).
        self.strike_ap = c["AP"] / 14 * (a["HSTRIKE_NORM_SPEED"] - (c.get("W_SPEED") or c["SPEED"]))
        self.gcd_scale = gcd_scale(c)
        self.crit = max(0.0, c["CRIT"]) / 100
        holy_crit = c.get("HOLY_CRIT")
        if holy_crit is None:
            holy_crit = c["CRIT"] + c["INT"] / a["INT_PER_SPELL_CRIT"]
        self.spell_crit = max(0.0, holy_crit) / 100
        self.block_value = ((a["SHIELD_BV"] + a["BV_FLAT"]) * t["SHIELD_SPEC"] + c["STR"] / a["STR_PER_BV"]
                            + a["BV_OFFSET"])
        self.ret_on = bool(a["RET"])
        self.max_mana = c["MANA"]
        self.base_mps, self.spirit_mps = regen(setup)
        self.refund = a["SS_REFUND"] * self.max_mana
        self.refund_icd = a["SS_ICD"]
        self.a, self.t, self.c = a, t, c

        mobs = encounter.mobs
        n = len(mobs)
        self.mobs = mobs
        self.n = n
        self.state = [0] * n                 # 0 not here yet, 1 engaged, 2 gone
        if any(m.party is not None and (m.hp is None or m.leave is not None or encounter.group_dps
                                        or encounter.group_cleave_dps) for m in mobs):
            raise ValueError("Timed party damage requires HP without fixed departure or additional group DPS")
        self.hp = [m.hp for m in mobs]
        self.attempt = [0] * n
        self.party_paid = [0.0] * n
        self.hp_t = [0.0] * n
        self.rate = [0.0] * n                # group damage per second on it now
        self.ver = [0] * n
        self.swing_at = [math.inf] * n
        self.stunned_until = [0.0] * n if JUSTICE in setup.spells else None
        self.swing_no = [0] * n              # invalidates an enemy's scheduled swing when a parry moves it
        self.threat = [0.0] * n
        self.group_threat = [0.0] * n
        self.crus_end = [0.0] * n
        self.armor_out = [physical_share(m.armor or 0, self.level) for m in mobs]
        self.tables = [setup.table(m.level) for m in mobs]
        self._set_fury(setup.righteous_fury)
        self.engaged = 0
        self.focus = None
        self.group_from = math.inf
        self.other_rate = 0.0                # non-swing damage per second from the engaged enemies
        # The buff-independent CONST_DPS is Touch of the Grave's average (config const_dps): a setup that rolls
        # the drain leaves it out.
        self.const_dps = 0.0 if setup.grave_chance else a["CONST_DPS"]

        self.now = 0.0
        self.heap = []
        self.seq = 0
        self.over = False
        self.end = None

        self.mana = min(start.mana, self.max_mana)
        self.paid = 0.0
        self.last_spend = -start.since_spend if start.since_spend is not None else -math.inf
        self.gcd_ready = start.gcd_left
        self.ready = {}
        for name, left in start.cooldowns.items():
            key = (self.spells[name].family or name) if name in self.spells else name
            self.ready[key] = max(self.ready.get(key, 0.0), left)
        self.seal = start.seal
        self.seal_end = (start.seal_left if start.seal_left is not None else setup.seal_seconds) if start.seal else 0.0
        self.shield_end = start.shield_left
        self.shield_charges = ((start.shield_charges if start.shield_charges is not None else setup.shield_charges)
                               if start.shield_left > 0 else 0)
        self.ground_ticks = 0
        self.ground_spell = start.ground_spell
        self.ground_ver = 0
        if start.ground_left > 0:
            ticks = min(setup.ground_ticks, int((start.ground_left + 1e-6) / setup.ground_interval) + 1)
            self.ground_ticks = ticks
            self._push(max(0.0, start.ground_left - (ticks - 1) * setup.ground_interval), _TICK, self.ground_ver)
        self.refund_ready = start.refund_left
        self.creed_end = start.creed_left
        self.redoubt_end, self.redoubt_charges = 0.0, 0
        self.reck, self.reck_ready = 0, 0.0
        self.lf_pool, self.lf_end = start.lf_pool, start.lf_left
        self.bulwark_pool, self.bulwark_end = start.bulwark_pool, start.bulwark_left
        self.forbearance_end = start.forbearance_left
        self.grave_chance = setup.grave_chance
        self.grave_ready = start.grave_left
        self.casting = None                  # (ability, enemy index, version) while a cast with a cast time runs
        self.cast_end = 0.0
        self.cast_ver = 0
        self.moving = False
        self.swing_ready = 0.0
        self.swing_ver = 0
        self.swing_waiting = True
        self.melee_from = 0.0

        self.dmg = dict.fromkeys(SOURCES, 0.0)
        self.thr = dict.fromkeys(SOURCES, 0.0)
        self.taken = dict(melee=0.0, other=0.0, absorbed=0.0, bulwark=0.0, blocked=0.0, raw=0.0)
        self.counts = dict(swings_in=0, behind=0, miss=0, dodge=0, parry=0, block=0, block_logged=0, crit=0, crush=0, hit=0,
                           swings_out=0, out_miss=0, out_dodge=0, out_parry=0, out_glance=0, out_crit=0, out_hit=0,
                           extra_attacks=0, reckoning=0, redoubt=0, shield_blocks=0, refunds=0, seal_hits=0,
                           ground_hits=0, judgements=0, strikes=0, hammers=0, hammer_lost=0, grave=0,
                           cast_swings=0)
        self.by_mob = [dict(swings=0, miss=0, dodge=0, parry=0, block=0, crit=0, crush=0, taken=0.0, raw=0.0)
                       for _ in self.mobs]
        self.casts = []
        self.issues = []
        self.mana_min = self.mana
        self.mana_gained = dict(refund=0.0, regen=0.0, events=0.0)
        self.recent = deque()
        self.recent_sum = 0.0
        self.burst = 0.0
        self.at_risk = 0.0
        self.deaths = []
        self.early = 0.0
        self.engaged_seconds = self.enemy_seconds = 0.0
        self.low_mana = 0.0
        gcd_costs = [s.cost for s in self.spells.values() if s.gcd and s.cost > 0]
        self.cheapest = min(gcd_costs) if gcd_costs else 0.0
        self.max_hp = c["HP"]
        tracked = (encounter.heal_per_second is not None or encounter.healer is not None
                   or bool(encounter.self_heals) or setup.resolve is not None)
        self.health = (c["HP"] if start.health is None else min(c["HP"], start.health)) if tracked else None
        self.health_min = self.health
        self.lowest_share = self.health / self.max_hp if tracked and setup.hp_changes else None
        self.died_at = None
        self.healing = dict(grave=0.0, grave_over=0.0)
        self.ogre = OgreState(setup.ogre) if setup.ogre else None
        if setup.resolve:
            # Keep offensive, defensive and healer draws paired when the set is removed.
            self.rng_resolve = random.Random(seed * 3 + 7)
            self.resolve_ready = 0.0
            self.healing.update(resolve=0.0, resolve_over=0.0, resolve_procs=0)
        if encounter.self_heals:
            self.healing.update(self=0.0, self_over=0.0)
        # Its own stream, so that two ways of playing one seed meet the same healer decisions.
        self.healer = (HealerState(encounter.healer, c["HP"], random.Random(seed * 3 + 5))
                       if encounter.healer is not None else None)
        if self.healer:
            self.healing.update(healer=0.0, healer_over=0.0, hot=0.0, hot_over=0.0, healer_mana=0.0,
                                healer_casts=0.0)

        # Events at the same second run in the order they are pushed: a stretch without melee that starts with
        # the pull has to be in force before the first enemy arrives.
        # A replay treats the new aura state as effective for hits at the same timestamp (assumption).
        for when, active in setup.fury_changes:
            self._push(when, _FURY_CHANGE, active)
        for when, maximum in setup.hp_changes:
            self._push(when, _MAX_HEALTH, maximum)
        self._plan_movement()
        for i, m in enumerate(mobs):
            self._push(m.arrive, _ARRIVE, i)
            if m.leave is not None:
                self._push(max(m.leave, m.arrive), _LEAVE, i)
        for i, m in enumerate(mobs):
            if m.focus_at is not None:
                self._push(m.focus_at, _TARGET, i)
            for when in m.retarget:
                self._push(when, _TARGET, i)
            for when, amount, source in m.heals:
                self._push(when, _HEAL, (i, amount, source))
        for when, amount in encounter.mana_events:
            self._push(when, _MANA, amount)
        if self.healer:
            # A pull that opens with health missing gets a look from the healer before the first hit.
            self._push(0.0, _HEALER, ("free", 0.0))
        for when, name, target in casts:
            self._push(when, _CAST, (name, target))
        for when, amount in encounter.other_hits:
            self._push(when, _OTHER, (None, amount))
        for when, amount in encounter.self_heals:
            self._push(when, _SELF_HEAL, amount)
        if setup.resolve:
            for when in encounter.special_blocks:
                self._push(when, _SPECIAL_BLOCK, 0)
        if self.ogre:
            for when in encounter.special_contacts:
                self._push(when, _SPECIAL_CONTACT, 0)
        for when in encounter.extra_hits:
            self._push(when, _EXTRA, 0)
        if isinstance(policy, Priority):
            # A cooldown or prepaid seal can end between two swings.
            for when in (self.gcd_ready, self.shield_end, self.forbearance_end,
                         self.seal_end - policy.refresh_window, *self.ready.values()):
                if 0 < when < encounter.max_seconds:
                    self._push(when, _WAKE, "initial")
        for when in getattr(policy, "not_before", {}).values():
            if 0 < when < encounter.max_seconds:
                self._push(when, _WAKE, "policy")
        # The last logged exchange defines the pull length. Queue recorded attacks before
        # the end marker so that a hit at exactly that time still counts.
        for i, m in enumerate(mobs):
            for when, amount in m.other_hits:
                self._push(when, _OTHER, (i, amount))
            for when in m.swing_times or ():
                self._push(when, _MOB_SWING, (i, -1))
        self._push(encounter.max_seconds, _END, 0)

    # ----- setup helpers -----
    def _set_fury(self, active):
        self.mult = threat_multipliers(self.setup, active)
        self.taken_mult = 1 - (self.t["IMP_RF"] if active else 0.0)
        self.creed = self.setup.iron_creed if active else 0.0
        self.incoming = [self._incoming_table(m) for m in self.enc.mobs]

    def _incoming_table(self, m):
        """Chances of an enemy's swing against you: (miss, dodge, parry, block with nothing up, crit, crush) and
        the share of the hit left after armor and Improved Righteous Fury."""
        c = self.c
        skill = 5 * m.level
        gap = c["DEF"] - skill
        shift = 0.2 * (c["LEVEL"] - m.level)      # the sheet's chances are against your own level
        miss = max(0.0, 5 + 0.04 * gap) / 100 + (DUAL_WIELD_MISS if m.dual_wield else 0.0)
        dodge = max(0.0, c["DODGE"] + shift) / 100
        parry = max(0.0, c["PARRY"] + shift) / 100
        block = max(0.0, c["BLOCK"] + shift) / 100
        crit = max(0.0, 5 - 0.04 * gap) / 100
        # Classic: an enemy 3 or more levels above you crushes for 150% on 2% per skill point above 15, less 15%.
        over = 5 * (m.level - c["LEVEL"])
        crush = max(0.0, 2 * over - 15) / 100 if over >= 15 else 0.0
        kept = physical_share(c["ARMOR"], m.level)
        return miss, dodge, parry, block, crit, crush, kept * self.taken_mult

    def _plan_movement(self):
        enc = self.enc
        for start, end in enc.no_melee:
            if end > start:
                self._push(start, _MOVE, 1)
                if end < enc.max_seconds:        # a stretch that runs to the end of the pull never ends
                    self._push(end, _MOVE, -1)
        if enc.move_share <= 0 or enc.no_melee:
            return
        share = min(enc.move_share, 0.9)
        # Stretches of mean move_seconds, separated by exponential gaps, cover move_share of the time on average.
        gap = enc.move_seconds * (1 - share) / share
        first = min((m.arrive for m in self.mobs), default=0.0)
        t = first + self.rng_env.expovariate(1 / gap)
        while t < enc.max_seconds:
            length = self.rng_env.expovariate(1 / enc.move_seconds)
            self._push(t, _MOVE, 1)
            self._push(t + length, _MOVE, -1)
            t += length + self.rng_env.expovariate(1 / gap)

    def _push(self, when, kind, arg):
        self.seq += 1
        heapq.heappush(self.heap, (when, self.seq, kind, arg))

    # ----- state the policy reads -----
    def crusader_on_target(self):
        f = self.focus
        return f is not None and self.crus_end[f] > self.now + EPS

    def usable(self, name, *, check_mana=True):
        """Check readiness. The priority can check mana separately to include its reserve."""
        spell = self.spells[name]
        now = self.now
        if self.casting is not None:
            return False
        if spell.gcd and self.gcd_ready > now + EPS:
            return False
        if self.ready.get(spell.family or name, 0.0) > now + EPS:
            return False
        if name == BULWARK and self.forbearance_end > now + EPS:
            return False
        if check_mana and self.mana + EPS < spell.cost:
            return False
        if name in JUDGEMENTS:
            return self.engaged > 0 and self.seal is not None and self.seal_end > now + EPS
        if name == STRIKE:
            return self.focus is not None and not self.moving and now + EPS >= self.melee_from
        if name == HAMMER:
            return self.hammer_target() is not None
        if name == EXORCISM:
            return self._exorcism_target(self.focus, spell)
        if name == JUSTICE:
            # The comparison assumes the focus is within the tooltip's ten yards at melee range.
            return (spell.stun_seconds is not None and self.focus is not None and not self.moving
                    and now + EPS >= self.melee_from and self.mobs[self.focus].swing_times is None)
        return True

    def hammer_target(self):
        """Your target when Hammer of Wrath can go on it: health tracked and at or below 20%. The addon reads
        the spell's usable flag, which answers for the current target only, so an order never sends it at
        another enemy."""
        i = self.focus
        if i is None or self.state[i] != 1 or self.hp[i] is None or self.mobs[i].leave is not None:
            return None
        self._group(i, self.now)
        return i if 0 < self.hp[i] <= HAMMER_HEALTH * self.mobs[i].hp else None

    def _mana_delay(self, price):
        """Seconds to afford price from regeneration alone, including the gain at rule expiry."""
        missing = price - self.mana
        if missing <= EPS:
            return 0.0
        if price > self.max_mana:
            return math.inf
        inside = max(0.0, self.last_spend + FIVE_SECONDS - self.now)
        lead = self.spirit_mps * SPIRIT_LEAD if inside > 0 else 0.0
        if self.base_mps > 0 and missing <= self.base_mps * inside:
            return missing / self.base_mps
        if missing <= self.base_mps * inside + lead:
            return inside
        if self.base_mps + self.spirit_mps > 0:
            return inside + (missing - self.base_mps * inside - lead) / (self.base_mps + self.spirit_mps)
        return math.inf

    def wait_for_mana(self, price):
        delay = self._mana_delay(price)
        if not delay or not math.isfinite(delay):
            return
        # Every earlier event runs the policy again, including a refund or another mana spend.
        when = self.now + delay
        if self.now < when < self.enc.max_seconds and (not self.heap or when < self.heap[0][0]):
            self._push(when, _WAKE, "mana")

    # ----- continuous quantities -----
    def _advance(self, to):
        """Move the clock to `to`: mana regeneration, damage that comes at a steady rate, and group threat."""
        now = self.now
        dt = to - now
        if dt <= 0:
            return
        # Recovery can occur between events, even when a replay schedules no mana wake.
        if self.mana < self.cheapest:
            self.low_mana += min(dt, self._mana_delay(self.cheapest))
        self.now = to
        rule_end = self.last_spend + FIVE_SECONDS
        gain = self.base_mps * dt + self.spirit_mps * max(0.0, to - max(now, rule_end))
        if now < rule_end <= to:
            gain += self.spirit_mps * SPIRIT_LEAD
        if gain:
            before = self.mana
            self.mana = min(self.max_mana, self.mana + gain)
            self.mana_gained["regen"] += self.mana - before
        if self.health is not None and self.died_at is None and self.enc.heal_per_second:
            self.health = min(self.max_hp, self.health + self.enc.heal_per_second * dt)
        if not self.engaged:
            return
        self.engaged_seconds += dt
        self.enemy_seconds += self.engaged * dt
        if self.other_rate:
            # Split continuous damage at expiry. Discrete events at the expiry itself see no shield.
            cuts = sorted({end for end in (self.lf_end, self.bulwark_end) if now < end < to})
            left = now
            for right in [*cuts, to]:
                self._take(self._absorb(self.other_rate * (right - left), left), "other", right)
                left = right
        if self.enc.top_threat_share > 0 or self.enc.rival_tps > 0:
            for i in range(self.n):
                if self.state[i] == 1:
                    # Linear threat growth between events. Only count time above the melee aggro threshold.
                    self._group(i, to)
                    excess = self.group_threat[i] - 1.1 * self.threat[i]
                    if excess > 0:
                        rate = self.rate[i] * self.enc.top_threat_share + self.enc.rival_tps
                        self.at_risk += min(dt, excess / rate) if rate else dt
        f = self.focus
        if f is not None and self.const_dps:
            self._deal(f, self.const_dps * dt, "other", now + dt / 2)

    def _group(self, i, to):
        """Bring enemy i's health and group threat up to `to` at its current group damage rate."""
        dt = to - self.hp_t[i]
        party = self.mobs[i].party
        if party:
            paid = party.delivered(to)
            self.hp[i] -= paid - self.party_paid[i]
            self.party_paid[i] = paid
        if dt > 0:
            self.group_threat[i] += self.enc.rival_tps * dt
            rate = self.rate[i]
            if rate:
                if self.hp[i] is not None:
                    self.hp[i] -= rate * dt
                self.group_threat[i] += rate * dt * self.enc.top_threat_share
            self.hp_t[i] = to

    def _set_rates(self):
        """Group damage follows the kill target: recompute each engaged enemy's rate and its time of death."""
        enc = self.enc
        now = self.now
        on = now + EPS >= self.group_from
        for i in range(self.n):
            if self.state[i] != 1:
                continue
            self._group(i, now)
            self.rate[i] = (enc.group_dps if i == self.focus else enc.group_cleave_dps) if on else 0.0
            self._schedule_death(i)

    def _schedule_death(self, i):
        self.ver[i] += 1
        party = self.mobs[i].party
        if party:
            when = party.lethal_time(self.hp[i] + self.party_paid[i])
            if math.isfinite(when):
                self._push(max(self.now, when), _DIE, (i, self.ver[i]))
        elif self.hp[i] is not None and self.mobs[i].leave is None and self.rate[i] > 0:
            self._push(self.now + max(0.0, self.hp[i]) / self.rate[i], _DIE, (i, self.ver[i]))

    # ----- damage and threat -----
    def _deal(self, i, amount, source, when=None):
        """Your damage to enemy i: threat by the source's multiplier, and its health when that is tracked."""
        if amount <= 0 or self.state[i] != 1:
            return
        dynamic = self.hp[i] is not None and self.mobs[i].leave is None
        if dynamic:
            self._group(i, self.now)
            # Overkill has no remaining HP to remove and cannot improve the damage objective.
            amount = min(amount, max(0.0, self.hp[i]))
        self.dmg[source] += amount
        threat = amount * self.mult[source]
        self.thr[source] += threat
        self.threat[i] += threat
        self.early += threat * (when if when is not None else self.now)
        if dynamic:
            self.hp[i] -= amount
            if self.hp[i] <= 0:
                self._gone(i, died=True)
            elif self.rate[i] > 0 or self.mobs[i].party:
                self._schedule_death(i)

    def _absorb(self, amount, when):
        # Light's Fury precedes Bulwark in all 282 split hits in 32 native logs.
        if self.lf_pool > 0 and self.lf_end > when:
            used = min(amount, self.lf_pool)
            self.lf_pool -= used
            self.taken["absorbed"] += used
            amount -= used
        if self.bulwark_pool > 0 and self.bulwark_end > when:
            used = min(amount, self.bulwark_pool)
            self.bulwark_pool -= used
            self.taken["bulwark"] += used
            amount -= used
        return amount

    def _take(self, amount, kind, when):
        if amount <= 0:
            return
        self.taken[kind] += amount
        recent = self.recent
        recent.append((when, amount))
        self.recent_sum += amount
        while recent and recent[0][0] < when - self.window:
            self.recent_sum -= recent.popleft()[1]
        if self.recent_sum > self.burst:
            self.burst = self.recent_sum
        if self.health is not None and self.died_at is None:
            self.health -= amount
            self.health_min = min(self.health_min, self.health)
            if self.lowest_share is not None:
                self.lowest_share = min(self.lowest_share, max(0.0, self.health) / self.max_hp)
            if self.health <= 0:
                self.died_at = when
            elif self.healer:
                self.healer.took(when, amount)
                self._healer_acts(when)

    def _healer_acts(self, when):
        for at, kind, amount in self.healer.act(when, self.health):
            self._push(at, _HEALER, (kind, amount))

    def _healed(self, kind, amount):
        """Apply a gross heal to the current deficit. Recorded overheal belongs to the original fight."""
        if self.health is None or self.died_at is not None:
            return
        key = "healer" if kind == "heal" else "hot" if kind == "tick" else kind
        over = max(0.0, self.health + amount - self.max_hp)
        self.healing[key] += amount
        self.healing[key + "_over"] += over
        self.health += amount - over
        if self.healer:
            self._healer_acts(self.now)

    def _resolve(self):
        """A block heals immediately when ready (505 of 508 isolated eligible blocks)."""
        if self.now + EPS < self.resolve_ready or self.health is None or self.died_at is not None:
            return
        effect = self.setup.resolve
        self.resolve_ready = self.now + effect.cooldown
        # Uniform integer roll and sheet spell crit are assumptions. The log shows 44 HP
        # noncrits and 66 HP crits in 332 Blackfathom Deeps and Zul'Farrak heals.
        amount = self.rng_resolve.randint(effect.low, effect.high)
        if self.rng_resolve.random() < self.spell_crit:
            amount *= 1.5
        self.healing["resolve_procs"] += 1
        self._healed("resolve", amount)

    # ----- enemies arriving and leaving -----
    def _arrive(self, i):
        if self.state[i] != 0:
            return
        self.state[i] = 1
        self.engaged += 1
        self.hp_t[i] = self.now
        m = self.mobs[i]
        self.other_rate += m.other_dps
        if self.group_from == math.inf:
            self.group_from = self.now + self.enc.group_delay
            if self.enc.group_delay > 0 and (self.enc.group_dps or self.enc.group_cleave_dps):
                self._push(self.group_from, _WAKE, "group")
        if m.swing_times is not None:
            # Past the recorded kill there are no observed attacks. Continue at the profile cadence
            # only for enemies that actually swung at the player.
            if m.party and m.swing_times and m.speed > 0:
                self._next_mob_swing(i, max(m.party.end, m.swing_times[-1]) + m.speed)
        elif m.swing > 0:
            self._next_mob_swing(i, self.now + self.rng_env.random() * m.speed)
        if self.focus is None:
            self._refocus(switch=False)
        else:
            self._set_rates()
        if self.swing_waiting:
            self._swing()

    def _next_mob_swing(self, i, when):
        self.swing_at[i] = when
        self.swing_no[i] += 1
        self._push(when, _MOB_SWING, (i, self.swing_no[i]))

    def _gone(self, i, died):
        if self.state[i] != 1:
            return
        self.state[i] = 2
        self.engaged -= 1
        self.other_rate = sum(self.mobs[k].other_dps for k in range(self.n) if self.state[k] == 1)
        self.ver[i] += 1
        self.swing_at[i] = math.inf
        self.deaths.append((self.now, i, died))
        if i == self.focus:
            self._refocus(switch=True)
        if self.engaged == 0 and not self.enc.replay_to_end and all(s == 2 for s in self.state):
            self.over = True
            self.end = self.now

    def _refocus(self, switch):
        self.focus = next((i for i in range(self.n) if self.state[i] == 1), None)
        if switch and self.focus is not None and self.enc.switch_seconds > 0:
            self.melee_from = self.now + self.enc.switch_seconds
            self._push(self.melee_from, _WAKE, "melee")
        self._set_rates()

    # ----- your attacks -----
    def _bonus(self, i):
        return self.setup.crusader_power if self.crus_end[i] > self.now + EPS else 0.0

    def _seal_hit(self, i):
        a = self.a
        amount = (a["SOF_BASE"] + a["C_SOF"] * (self.sp + self._bonus(i))) * self._vary(self.rng_out, "seal")
        if self.rng_out.random() < self.spell_crit:
            amount *= 2
        self.counts["seal_hits"] += 1
        share = self.mobs[i].lf_share
        self.lf_pool = (self.setup.lf_share if share is None else share) * amount
        self.lf_end = self.now + LF_SECONDS
        self._deal(i, amount, "seal")

    @staticmethod
    def _vary(rng, source):
        spread = HIT_SPREAD[source]
        return rng.uniform(1 - spread, 1 + spread)

    def _melee_roll(self, i, white):
        """One roll for your melee attack on enemy i: 'miss', 'dodge', 'parry' or 'hit', and for a white swing
        also 'glance' and 'crit' (the sheet's crit chance is a share of all white swings)."""
        tb = self.tables[i]
        u = self.rng_out.random()
        # No dodge or parry on 270 white attacks during a confirmed stun. Seven missed.
        stuns = self.mobs[i].stuns
        stunned = ((self.stunned_until and self.now < self.stunned_until[i])
                   or (stuns and any(begin <= self.now < end for begin, end in stuns)))
        for outcome, key in (("miss", "own_miss"), ("dodge", "mob_dodge"), ("parry", "mob_parry")):
            if stunned and outcome != "miss":
                break
            u -= tb[key]
            if u < 0:
                return outcome
        if white:
            u -= tb["glance"]
            if u < 0:
                return "glance"
            if u < self.crit + tb["white_crit"]:
                return "crit"
        return "hit"

    def _white(self, i):
        self.counts["swings_out"] += 1
        outcome = self._melee_roll(i, True)
        self.counts["out_" + outcome] += 1
        if outcome in ("miss", "dodge", "parry"):
            if outcome == "parry":
                self._hasten_mob(i)
            return False
        amount = self.rng_out.uniform(self.w_min, self.w_max) * self.armor_out[i]
        if outcome == "glance":
            amount *= self.a["GLANCE_DMG"]
        elif outcome == "crit":
            amount *= 2
        self._deal(i, amount, "white")
        if self.state[i] == 1:
            self._landed(i)
        return True

    def _landed(self, i):
        """A landed melee hit refreshes your Judgement of the Crusader on the enemy and brings the seal's hit."""
        now = self.now
        if self.crus_end[i] > now + EPS:
            self.crus_end[i] = now + self.setup.crusader_seconds
        if self.seal == FURY and self.seal_end > now + EPS:
            self._seal_hit(i)

    def _swing(self):
        now = self.now
        if (self.moving or self.focus is None or now + EPS < self.swing_ready or now + EPS < self.melee_from
                or self.over or self.casting is not None):
            self.swing_waiting = True
            return
        self.swing_waiting = False
        attacks = 1 + self.reck
        self.counts["extra_attacks"] += self.reck
        self.reck = 0
        landed = None
        for _ in range(attacks):
            target = self.focus
            if target is None:
                break
            if self._white(target):
                landed = target
        if landed is not None:
            self._grave(landed)      # one roll for the swing and the Reckoning attacks that land with it
        self.swing_ready = now + self.speed
        self.swing_ver += 1
        self._push(self.swing_ready, _SWING, self.swing_ver)

    def _hasten_me(self):
        left = self.swing_ready - self.now
        floor = PARRY_FLOOR * self.speed
        if left > floor:
            self.swing_ready = self.now + max(floor, left - PARRY_HASTE * self.speed)
            self.swing_ver += 1
            self._push(self.swing_ready, _SWING, self.swing_ver)

    def _hasten_mob(self, i):
        m = self.mobs[i]
        if m.swing_times is not None or self.swing_at[i] == math.inf:
            return
        left = self.swing_at[i] - self.now
        floor = PARRY_FLOOR * m.speed
        if left > floor:
            self._next_mob_swing(i, self.now + max(floor, left - PARRY_HASTE * m.speed))

    def _judge(self, i):
        a, tb = self.a, self.tables[i]
        now = self.now
        self.counts["judgements"] += 1
        if self.rng_out.random() < tb["judge_miss"]:
            return
        if self.seal == CRUSADER:
            self.crus_end[i] = now + self.setup.crusader_seconds
        elif self.seal == FURY:
            amount = (a["JOF_BASE"] + a["C_JOF"] * (self.sp + self._bonus(i))) * self._vary(self.rng_out, "judgement")
            if self.rng_out.random() < tb["judge_crit"]:
                amount *= 2
            self._deal(i, amount, "judgement")
            self._grave(i)

    def _grave(self, i):
        """Touch of the Grave's roll after a landed hit on enemy i. A hit that killed the enemy draws none (the
        logs' count leaves killing blows out). The drain can miss as Judgement does (21 misses in 2,278
        drains on enemies that were not immune, 0.9%). The heal is 5% of maximum health on enemies of the
        zone's lowest level and less on higher ones (5% x 0.70 to 0.93 in Wailing Caverns, Blackfathom Deeps
        and Zul'Farrak, 5% outdoors at levels 46 to 55); grave_heal_scale carries that share. The heal makes
        no threat here."""
        if not self.grave_chance or self.state[i] != 1 or self.now + EPS < self.grave_ready:
            return
        rng = self.rng_grave
        if rng.random() >= self.grave_chance:
            return
        self.grave_ready = self.now + GRAVE_COOLDOWN
        if rng.random() < self.tables[i]["judge_miss"]:
            return
        self.counts["grave"] += 1
        heal = GRAVE_HEAL * self.max_hp * self.setup.grave_heal_scale
        self.healing["grave"] += heal
        if self.health is not None and self.died_at is None:
            over = max(0.0, self.health + heal - self.max_hp)
            self.healing["grave_over"] += over
            self.health += heal - over
        self._deal(i, GRAVE_DAMAGE * self.max_hp, "grave")

    def _exorcism_target(self, i, spell):
        # English spellbook restriction. Unknown types cannot establish eligibility.
        return (i is not None and self.state[i] == 1 and spell.holy_range is not None
                and self.mobs[i].creature_type in ("Undead", "Demon"))

    def _exorcism(self, i, spell):
        # Judgement's miss rate is an assumption until there are rank 4 hits.
        rng = self.rng_exorcism
        if rng.random() < self.tables[i]["judge_miss"]:
            return
        amount = rng.uniform(*spell.holy_range) + EXORCISM_COEFFICIENT * (self.sp + self._bonus(i))
        if rng.random() < self.spell_crit:
            amount *= 1.5
        self._deal(i, amount, "exorcism")
        self._grave(i)

    def _hammer(self, i):
        """Hammer of Wrath's hit at the end of its cast. It crits for twice the damage on the Holy spell crit
        chance (8 of 68 casts in the logs, all at 2.0 times)."""
        self.counts["hammers"] += 1
        if self.rng_out.random() < self.tables[i]["judge_miss"]:
            return
        amount = (self.rng_out.uniform(HAMMER_MIN, HAMMER_MAX)
                  + HAMMER_COEFFICIENT * (self.sp + self._bonus(i)))
        if self.rng_out.random() < self.spell_crit:
            amount *= 2
        self._deal(i, amount, "hammer")
        self._grave(i)

    def _finish(self):
        """The end of a cast with a cast time. The cost is paid and the cooldown starts here. A cast whose
        target died meanwhile costs nothing and starts no cooldown (assumed from Classic; the logs have no
        such case). Your swing timer starts again at the end of the cast: after 41 Hammers the next white
        swing came 1.65 s or more after the success (the swing time), not earlier."""
        name, i, _ = self.casting
        self.casting = None
        spell = self.spells[name]
        now = self.now
        if self.state[i] == 1:
            if spell.cost > 0:
                self.paid += min(spell.cost, self.mana)
                self.mana = max(0.0, self.mana - spell.cost)
                self.last_spend = now
                if self.mana < self.mana_min:
                    self.mana_min = self.mana
            if spell.cooldown > 0:
                family = spell.family or name
                self.ready[family] = now + spell.cooldown
                self._push(self.ready[family], _WAKE, family)
            self._hammer(i)
        else:
            self.counts["hammer_lost"] += 1
        self.swing_ready = now + self.speed
        self.swing_ver += 1
        self.swing_waiting = False
        self._push(self.swing_ready, _SWING, self.swing_ver)

    def _strike(self, i):
        a = self.a
        self.counts["strikes"] += 1
        if self.creed:
            self.creed_end = self.now + self.setup.iron_creed_seconds
        outcome = self._melee_roll(i, False)
        if outcome != "hit":
            self.counts["out_" + outcome] += 1
            if outcome == "parry":
                self._hasten_mob(i)
            return
        weapon = self.rng_out.uniform(self.w_min, self.w_max) + self.strike_ap
        # Judgement of the Crusader adds C_HSTRIKE_TARGET of its value here, not the spell power coefficient
        amount = (a["HSTRIKE_WPN"] * weapon + a["HSTRIKE_BASE"] + a["C_HSTRIKE"] * self.sp
                  + a["C_HSTRIKE_TARGET"] * self._bonus(i))
        if self.rng_out.random() < self.spell_crit:
            amount *= 2
        self._deal(i, amount, "holy_strike")
        if self.state[i] == 1 and self.crus_end[i] > self.now + EPS:
            self.crus_end[i] = self.now + self.setup.crusader_seconds
        self._grave(i)

    def _tick(self):
        a = self.a
        spell = self.spells.get(self.ground_spell)
        base = spell.tick if spell is not None and spell.tick is not None else a["CONS_TICK"]
        extra = (spell.extra_tick if spell is not None and spell.extra_tick is not None
                 else a.get("CONS_EXTRA_TARGET_TICK", 6.0))
        share = self.enc.ground_share
        rank = 0
        for i in range(self.n):
            if self.state[i] != 1 or not self.mobs[i].in_ground:
                continue
            rank += 1
            if share < 1 and self.rng_out.random() >= share:
                continue
            if self.rng_out.random() < self.tables[i]["cons_miss"]:
                continue
            amount = base + a["C_CONS"] * (self.sp + self._bonus(i)) if rank <= 4 else extra
            if self.rng_out.random() < self.spell_crit:
                amount *= a["CONS_CRIT_MULT"]
            self.counts["ground_hits"] += 1
            self._deal(i, amount, "consecration")
        self.ground_ticks -= 1
        if self.ground_ticks:
            self._push(self.now + self.setup.ground_interval, _TICK, self.ground_ver)

    # ----- casting -----
    def cast(self, name, target=None, forced=False):
        """Cast `name` now. A forced cast (a replayed one) goes through whatever the state, and what it broke is
        added to the issues."""
        spell = self.spells.get(name)
        now = self.now
        if spell is None:
            if forced:
                self.issues.append((now, name, "not modeled"))
                self.casts.append((now, name))
            return False
        family = spell.family or name
        if forced:
            if name == BULWARK and self.forbearance_end > now + EPS:
                self.issues.append((now, name, "Forbearance"))
            if spell.gcd and self.gcd_ready > now + 0.05:
                self.issues.append((now, name, "global cooldown"))
            if self.ready.get(family, 0.0) > now + 0.05:
                self.issues.append((now, name, "cooldown"))
            if self.mana + 0.5 < spell.cost:
                self.issues.append((now, name, f"{spell.cost - self.mana:.0f} mana short"))
        elif not self.usable(name):
            return False
        if spell.cast_time > 0:
            return self._start_cast(name, spell, target, forced)
        self.casts.append((now, name))
        if spell.cost > 0:
            self.paid += min(spell.cost, self.mana)
            self.mana = max(0.0, self.mana - spell.cost)
            self.last_spend = now
            if self.mana < self.mana_min:
                self.mana_min = self.mana
        if spell.gcd:
            self.gcd_ready = now + spell.gcd * self.gcd_scale
            self._push(self.gcd_ready, _WAKE, "gcd")
        cooldown = spell.cooldown
        if cooldown > 0:
            self.ready[family] = now + cooldown
            self._push(self.ready[family], _WAKE, family)
        if name == EXORCISM:
            i = self.focus if target is None else target
            if self._exorcism_target(i, spell):
                self._exorcism(i, spell)
            else:
                self.issues.append((now, name, "unverified target or damage"))
        elif name == JUSTICE and spell.stun_seconds:
            i = self.focus if target is None else target
            if i is not None and self.state[i] == 1 and self.mobs[i].swing_times is None:
                self.stunned_until[i] = now + spell.stun_seconds
        elif name == BULWARK:
            self.bulwark_pool = self.max_hp
            self.bulwark_end = now + BULWARK_SECONDS
            self.forbearance_end = now + self.setup.forbearance_seconds
        elif name in SEALS:
            self.seal, self.seal_end = name, now + self.setup.seal_seconds
            if isinstance(self.policy, Priority):
                refresh = self.seal_end - self.policy.refresh_window
                if now < refresh < self.seal_end:
                    self._push(refresh, _WAKE, "seal")
            self._push(self.seal_end, _WAKE, "seal")
        elif name in JUDGEMENTS:
            if self.seal is not None and self.seal_end > now + EPS:
                i = target if target is not None and self.state[target] == 1 else self._judge_target()
                if i is not None:
                    self._judge(i)
            elif forced:
                self.issues.append((now, name, "no active seal"))
        elif name == STRIKE:
            i = target if target is not None and self.state[target] == 1 else self.focus
            if i is not None:
                self._strike(i)
        elif name == SHIELD:
            self.shield_end, self.shield_charges = now + self.setup.shield_seconds, self.setup.shield_charges
            self._push(self.shield_end, _WAKE, "shield")
        elif family == GROUND:
            self.ground_ver += 1
            self.ground_ticks = self.setup.ground_ticks
            self.ground_spell = name
            self._push(now + self.setup.ground_interval, _TICK, self.ground_ver)
            self._push(now + self.setup.ground_ticks * self.setup.ground_interval + 1e-6, _WAKE, "ground")
        return True

    def _start_cast(self, name, spell, target, forced):
        """Begin Hammer of Wrath, the one modeled cast with a cast time. Haste shortens it as it shortens the
        global cooldown (logs: 1.00 s without haste, 0.875 s at 15%). A replayed cast goes on its recorded
        target whatever that enemy's health."""
        now = self.now
        i = target if forced and target is not None and self.state[target] == 1 else self.hammer_target()
        if i is None and forced:
            i = self.focus
            self.issues.append((now, name, "no target at or below 20% health"))
        if i is None or self.casting is not None:
            return False
        self.casts.append((now, name))
        if spell.gcd:
            self.gcd_ready = now + spell.gcd * self.gcd_scale
            self._push(self.gcd_ready, _WAKE, "gcd")
        self.cast_ver += 1
        self.casting = (name, i, self.cast_ver)
        self.cast_end = now + spell.cast_time * self.gcd_scale
        self.swing_ver += 1                  # the swing that was due waits for the end of the cast
        self._push(self.cast_end, _FINISH, self.cast_ver)
        return True

    def _judge_target(self):
        """Judgement goes on the engaged enemy with the least of your threat (its taunt is worth most there);
        with Seal of the Crusader up it goes on the kill target."""
        if self.seal == CRUSADER:
            return self.focus
        best = None
        for i in range(self.n):
            if self.state[i] == 1 and (best is None or self.threat[i] < self.threat[best]):
                best = i
        return best

    # ----- enemy swings -----
    def _mob_swing(self, i):
        m = self.mobs[i]
        if self.stunned_until and self.now < self.stunned_until[i]:
            # No swing within 211 matched stun windows. Approximate the first overdue
            # attack as immediate on release (median observed delay 126 ms on 143 targets).
            self._next_mob_swing(i, self.stunned_until[i])
            return
        rng = self.rng_mob[i]
        if m.swing_times is None or (m.party and self.now > m.party.end):
            self._next_mob_swing(i, self.now + m.speed)
            if m.swing_uptime < 1 and rng.random() >= m.swing_uptime:
                return
        now = self.now
        a, t, counts = self.a, self.t, self.counts
        miss, dodge, parry, block0, crit, crush, kept = self.incoming[i]
        counts["swings_in"] += 1
        mine = self.by_mob[i]
        mine["swings"] += 1
        shield_up = self.shield_charges > 0 and self.shield_end > now + EPS
        redoubt_up = self.redoubt_charges > 0 and self.redoubt_end > now + EPS
        block = block0 + (t["HS_BLOCK"] if shield_up else 0.0) + (t["REDOUBT"] if redoubt_up else 0.0)
        # An enemy outside your front 180 degrees is never dodged, parried or blocked (logs: 0.9%, 0.8% and 1.7%
        # of 6,130 such swings against 6.4%, 6.2% and 24.7% from the front).
        attempt = self.attempt[i]
        self.attempt[i] += 1
        side = m.behind[attempt] if attempt < len(m.behind) else None
        fallback = self.rng_behind[i].random() < self.enc.behind_share
        if side is None:
            side = fallback
        if side:
            counts["behind"] += 1
            dodge = parry = block = 0.0
        if self.casting is not None:
            # Nothing is dodged, parried or blocked during a cast: 0 of the 53 swings that arrived during a
            # Hammer of Wrath cast and 0 of 10 during Holy Light, against 33% of all 54,863 swings.
            counts["cast_swings"] += 1
            dodge = parry = block = 0.0
        avoid = miss + dodge + parry
        block = min(block, max(0.0, 1.0 - avoid))
        crit = min(crit, max(0.0, 1.0 - avoid - block))
        # Seven draws for every swing, used or not: the enemy's later swings then meet the same rolls whatever
        # you had up for this one.
        u, proc, reck, size, shield_roll, spike_roll, ret_roll = (rng.random() for _ in range(7))
        size = 1 + m.spread * (2 * size - 1)
        any_swing = t.get("REDOUBT_ANY_SWING", True)
        # A diagnostic can fix the attack result without replacing mitigation or changing the RNG stream.
        outcome = m.swing_outcomes[attempt] if attempt < len(m.swing_outcomes) else None
        if outcome == "contact":
            # Full absorbs prove contact, but can hide a block. Restrict the same
            # uniform draw to the part of the table left after avoidance.
            if avoid < 1:
                u = avoid + (1 - avoid) * u
                outcome = None
            else:
                # A contradictory table has no conditional distribution.
                self.issues.append((now, "Incoming swing", "contact despite full avoidance"))
                outcome = "hit"
        if outcome is None and u < avoid:
            outcome = "miss" if u < miss else "dodge" if u < miss + dodge else "parry"
        if outcome in ("miss", "dodge", "parry"):
            if outcome == "miss":
                counts["miss"] += 1
                mine["miss"] += 1
            elif outcome == "dodge":
                counts["dodge"] += 1
                mine["dodge"] += 1
            else:
                counts["parry"] += 1
                mine["parry"] += 1
                self._hasten_me()
            if any_swing and t["REDOUBT"] > 0 and proc < REDOUBT_CHANCE:
                self._redoubt()
            return
        # Avoidance fills the roll from the bottom, block from the top, and crit and crush sit below
        # TABLE_ANCHOR with ordinary hits on both sides. The chances are the same as on a table laid end to
        # end. Laid this way a point of dodge or block turns only ordinary hits into dodges or blocks and
        # leaves every other swing's outcome as it was, so two sheets compared on the same seed differ by that
        # point alone. Block pushes the crit window down only once it reaches it, as on the game's table.
        if outcome is None:
            top = min(1.0 - block, max(TABLE_ANCHOR, avoid + crit + crush))
            if u >= 1.0 - block:
                outcome = "block"
            elif top - crit <= u < top:
                outcome = "crit"
            elif top - crit - crush <= u < top - crit:
                outcome = "crush"
        observed = m.swing_bases[attempt] if attempt < len(m.swing_bases) else None
        raw = observed or m.swing * size
        armor = m.defender_armor[attempt] if attempt < len(m.defender_armor) else None
        if armor is not None:
            kept = physical_share(armor, m.level) * self.taken_mult
        amount = raw * kept
        if now < self.creed_end:
            amount *= 1 - self.creed
        self.taken["raw"] += raw
        mine["raw"] += raw
        blocked = outcome == "block"
        if blocked:
            counts["block"] += 1
            mine["block"] += 1
            if self.block_samples is not None:
                # Record damage before block and the absorb available immediately after block.
                self.block_samples.append((amount, self.lf_pool if self.lf_end > now else 0.0))
            stopped = min(amount, self.block_value)
            amount -= stopped
            self.taken["blocked"] += stopped
            if redoubt_up:
                self.redoubt_charges -= 1
            if now + EPS >= self.refund_ready and self.refund > 0:
                self.refund_ready = now + self.refund_icd
                before = self.mana
                self.mana = min(self.max_mana, self.mana + self.refund)
                self.mana_gained["refund"] += self.mana - before
                counts["refunds"] += 1
            if reck < t["RECK_BLOCK"] and now + EPS >= self.reck_ready and self.reck < RECKONING_MAX:
                self.reck += 1
                self.reck_ready = now + RECKONING_LOCKOUT
                counts["reckoning"] += 1
        elif outcome == "crit":
            counts["crit"] += 1
            mine["crit"] += 1
            amount *= 2
            if reck < t["RECK_CRIT"] and self.reck < RECKONING_MAX:
                self.reck += 1
                counts["reckoning"] += 1
        elif outcome == "crush":
            counts["crush"] += 1
            mine["crush"] += 1
            amount *= 1.5
        else:
            counts["hit"] += 1
        if t["REDOUBT"] > 0 and proc < REDOUBT_CHANCE:
            self._redoubt()
        before_absorb = amount
        amount = self._absorb(amount, now)
        if blocked and (amount > 0 or not before_absorb):
            counts["block_logged"] += 1      # the combat log shows a block that an absorb finished as absorbed
        self._take(amount, "melee", now)
        if self.ogre and self.died_at is None:
            self.ogre.contact(now)
        if blocked and self.setup.resolve:
            self._resolve()
        mine["taken"] += amount
        # what the swing brings back on the enemy; a hit that kills it ends the rest
        if blocked:
            if shield_up:
                self.shield_charges -= 1
                counts["shield_blocks"] += 1
                if shield_roll >= self.tables[i]["hsh_miss"]:
                    self._deal(i, a["HSHIELD_DMG"] + a["C_HSHIELD"] * (self.sp + self._bonus(i)), "holy_shield")
            # one spike per block, whatever the block left (logs: 343 of 343 blocks). The export's
            # SPIKE_PER_BLOCK counts spikes per block the log shows and is not used here.
            self._deal(i, a["SPIKE_DMG"] * (1 + HIT_SPREAD["shield_spike"] * (2 * spike_roll - 1)), "shield_spike")
        # Retribution Aura answers only a swing that dealt damage (logs: 663 of 663; 0 of 211 swings that a
        # block or an absorb took whole)
        if amount > 0 and self.ret_on and ret_roll >= self.tables[i]["ret_miss"]:
            self._deal(i, a["RET_BASE"] + a["C_RET"] * self.sp, "ret_aura")

    def _redoubt(self):
        self.redoubt_end, self.redoubt_charges = self.now + REDOUBT_SECONDS, REDOUBT_BLOCKS
        self.counts["redoubt"] += 1

    # ----- the run -----
    def run(self):
        heap = self.heap
        end = self.enc.max_seconds
        while heap and not self.over:
            when, _, kind, arg = heapq.heappop(heap)
            if when > end:
                break
            self._advance(when)
            if kind == _MOB_SWING:
                i, ver = arg
                if self.state[i] == 1 and (ver == -1 or ver == self.swing_no[i]):
                    self._mob_swing(i)
            elif kind == _SWING:
                if arg == self.swing_ver:
                    self._swing()
            elif kind == _TICK:
                if arg == self.ground_ver and self.ground_ticks:
                    self._tick()
            elif kind == _ARRIVE:
                self._arrive(arg)
            elif kind == _LEAVE:
                self._gone(arg, died=True)
            elif kind == _DIE:
                i, ver = arg
                if self.state[i] == 1 and ver == self.ver[i]:
                    self._group(i, when)
                    self._gone(i, died=True)
            elif kind == _CAST:
                self.cast(arg[0], arg[1], forced=True)
            elif kind == _FURY_CHANGE:
                self._set_fury(arg)
                if not arg:
                    self.creed_end = 0.0  # assume a lost prerequisite cancels the remaining reduction
            elif kind == _MAX_HEALTH:
                # Preserving the fraction fit 321 observed Ogre Dominance increases best (parser validation).
                if self.health is not None and self.died_at is None:
                    self.health *= arg / self.max_hp
                self.max_hp = arg
                if self.healer:
                    self.healer.max_hp = arg
            elif kind == _TARGET:
                if self.state[arg] == 1 and self.focus != arg:
                    self.focus = arg
                    self._set_rates()
            elif kind == _HEAL:
                i, amount, source = arg
                if self.state[i] == 1 and (source is None or self.state[source] != 2):
                    self._group(i, when)
                    if self.hp[i] > 0:
                        self.hp[i] = min(self.mobs[i].hp, self.hp[i] + amount)
                        self._schedule_death(i)
            elif kind == _HEALER:
                if arg[0] == "free":
                    if self.health is not None and self.died_at is None:
                        self._healer_acts(when)
                else:
                    self._healed(*arg)
            elif kind == _SELF_HEAL:
                self._healed("self", arg)
            elif kind == _SPECIAL_BLOCK:
                self._resolve()
            elif kind == _SPECIAL_CONTACT:
                if self.died_at is None:
                    self.ogre.contact(self.now)
            elif kind == _FINISH:
                if self.casting is not None and arg == self.casting[2]:
                    self._finish()
            elif kind == _OTHER:
                source, amount = arg
                if source is None or self.state[source] == 1:
                    self._take(self._absorb(amount, when), "other", when)
            elif kind == _MANA:
                before = self.mana
                self.mana = min(self.max_mana, max(0.0, self.mana + arg))
                self.mana_gained["events"] += self.mana - before
            elif kind == _EXTRA:
                if self.focus is not None:
                    self._landed(self.focus)
            elif kind == _MOVE:
                self.moving = arg > 0
                if not self.moving and self.swing_waiting:
                    self._swing()
            elif kind == _WAKE:
                if arg == "group":
                    self._set_rates()
                elif arg == "melee" and self.swing_waiting:
                    self._swing()
            elif kind == _END:
                break
            if self.over:
                break
            if self.policy is not None and self.engaged:
                self.policy(self)
        seconds = self.end if self.end is not None else min(self.now, end)
        if self.end is None and self.now < end and not heap:
            seconds = self.now
        if self.healer:
            self.healing["healer_mana"] = self.healer.mana
            self.healing["healer_casts"] = float(sum(self.healer.casts.values()))
        if self.ogre:
            self.counts.update(ogre_gains=self.ogre.gains, ogre_seconds=self.ogre.stack_seconds(seconds))
        total = sum(self.threat)
        # threat-weighted mean time, as a share of the pull: lower means threat came earlier
        early = self.early / (total * seconds) if total > 0 and seconds > 0 else 0.0
        if self.lowest_share is None and self.health_min is not None:
            self.lowest_share = max(0.0, self.health_min) / self.max_hp
        return Result(seconds=seconds, threat=total, threat_by_mob=list(self.threat),
                      threat_by_source=dict(self.thr), damage_by_source=dict(self.dmg), taken=dict(self.taken),
                      counts=dict(self.counts), casts=list(self.casts), issues=list(self.issues),
                      mana_end=self.mana, mana_min=self.mana_min, mana_gained=dict(self.mana_gained),
                      burst=self.burst, at_risk=self.at_risk, deaths=list(self.deaths), died_at=self.died_at,
                      early_threat=early, engaged_seconds=self.engaged_seconds, enemy_seconds=self.enemy_seconds,
                      low_mana=self.low_mana, paid=self.paid, healing=dict(self.healing),
                      by_mob=[dict(m) for m in self.by_mob], health_min=self.health_min, lowest_share=self.lowest_share)


def simulate(setup, encounter, start, policy=None, casts=(), runs=200, seed=0):
    """`runs` results for one setup, encounter and way of playing: a policy (called with the Pull) or replayed
    casts. Run k uses seed + k for every way of playing, so two policies meet the same enemy swing rolls and
    their difference carries less chance."""
    return [Pull(setup, encounter, start, policy, casts, seed + k).run() for k in range(runs)]


def _stats(values):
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
        out[key] = _stats([get(r) for r in results])
    for group in ("threat_by_source", "damage_by_source", "taken", "counts", "mana_gained", "healing"):
        out[group] = {k: _stats([getattr(r, group)[k] for r in results]) for k in getattr(r0, group)}
    names = sorted({name for r in results for _, name in r.casts})
    out["casts"] = {name: _stats([sum(1 for _, n in r.casts if n == name) for r in results]) for name in names}
    out["died"] = sum(1 for r in results if r.died_at is not None) / len(results)
    if r0.health_min is not None:
        out["health_min"] = _stats([r.health_min for r in results])
    return out
