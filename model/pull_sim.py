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
from bisect import bisect_right
import heapq
import math
import random
from collections import deque

from forever_prot_weights_model import enemy_crit, physical_share
# Reports and simulations share these names through the pull_sim interface.
from pull_rules import (
    FURY, CRUSADER, STRIKE, SHIELD, GROUND, HAMMER, JUSTICE, EXORCISM, EXORCISM_COEFFICIENT, SEALS, JUDGEMENTS,
    IMMUNITY, FORBEARANCE_SPELLS, HEAL_CRIT, LAY_ON_HANDS as LAY_ON_HANDS, HOLY_LIGHT as HOLY_LIGHT, FLASH as FLASH,
    BULWARK, BULWARK_SECONDS, LF_SECONDS, PARRY_HASTE, PARRY_FLOOR, HIT_SPREAD, REDOUBT_CHANCE, REDOUBT_SECONDS,
    REDOUBT_BLOCKS, RECKONING_LOCKOUT, RECKONING_MAX, FIVE_SECONDS, SPIRIT_LEAD, GRAVE_COOLDOWN,
    GRAVE_HEAL, GRAVE_HEAL_EXPONENT, DUAL_WIELD_MISS, TABLE_ANCHOR, HAMMER_MIN, HAMMER_MAX, HAMMER_COEFFICIENT, HAMMER_HEALTH, PUSHBACK, EPS,
    JUSTICE_MISS, JUSTICE_HALF, TURN, CRUSADER_HASTE,
    WISDOM_SEAL_CHANCE, WISDOM_JUDGED_CHANCE, WISDOM_JOF_CHANCE, WISDOM_JOF_RETURNS,
    WISDOM_JUDGED_SECONDS as WISDOM_JUDGED_SECONDS,
    LIGHT, JUSTICE_SEAL, LIGHT_SEAL_CHANCE, LIGHT_JUDGED_CHANCE, JUSTICE_SEAL_PPM, SACRIFICE as SACRIFICE,
    SOURCES, gcd_scale, OgreState, threat_multipliers, regen, HealerState, Result, Priority, Emergency as Emergency,
    ItemProc as ItemProc, item_procs as item_procs,
    DIVINE_PROTECTION as DIVINE_PROTECTION, DIVINE_SHIELD as DIVINE_SHIELD, PROTECTION as PROTECTION,
    REACTION as REACTION,
    WISDOM as WISDOM, JUDGE as JUDGE, SWIFT as SWIFT, GRAVE as GRAVE, LF_SHARE as LF_SHARE,
    FORBEARANCE_SECONDS as FORBEARANCE_SECONDS, BULWARK_CD as BULWARK_CD, GRAVE_CHANCE as GRAVE_CHANCE,
    HOT_TICKS as HOT_TICKS, HOT_EVERY as HOT_EVERY, HEALER_GCD as HEALER_GCD, MEND_DELAY as MEND_DELAY, Spell as Spell,
    Resolve as Resolve, Ogre as Ogre, Setup as Setup, PartyDamage as PartyDamage, Mob as Mob, Healer as Healer,
    draw_quantile as draw_quantile, Encounter as Encounter, Start as Start, fixed_table as fixed_table,
    band_behind as band_behind, pull_behind as pull_behind,
    formula_table as formula_table, swings_lost as swings_lost, move_share_for as move_share_for,
    _stats as _stats, summarize as summarize,
)

(_ARRIVE, _LEAVE, _DIE, _MOB_SWING, _SWING, _TICK, _WAKE, _CAST, _MANA, _MOVE, _EXTRA, _OTHER, _END, _HEAL, _TARGET,
 _FINISH, _HEALER, _FURY_CHANGE, _SELF_HEAL, _MAX_HEALTH, _SPECIAL_BLOCK, _SPECIAL_CONTACT, _PRIEST_SHIELD,
 _SPECIAL_REDOUBT) = range(24)
# Items in the arg of a recorded enemy action before the stun delay that a moved one carries.
_RECORDED_ARGS = {_MOB_SWING: 2, _HEAL: 3, _OTHER: 2}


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
        # Its own stream, so that a heal cast in one way of playing leaves your attack rolls as they were.
        self.rng_heal = random.Random(seed * 3 + 9)
        # Its own stream: Wisdom's returns leave your attack rolls as they were in a way of playing without it.
        self.rng_wisdom = random.Random((seed + 1) * 4007 + 1)
        # Its own stream for Seal of Light, Judgement of Light and Seal of Justice rolls.
        self.rng_seal = random.Random((seed + 1) * 5003 + 7)
        # Its own stream for talent rolls (Sanctified Judgement), so a build without them keeps every other roll.
        self.rng_talent = random.Random((seed + 1) * 6007 + 3)
        self.window = window
        # Its own stream: worn item procs leave every other roll as it was without them.
        self.item_procs = setup.item_procs
        if self.item_procs:
            self.rng_items = random.Random((seed + 1) * 5003 + 7)
            self.item_ready = [0.0] * len(self.item_procs)

        self.level = c["LEVEL"]
        self.sp = c["SP"]
        self.w_min, self.w_max, self.speed = c["W_MIN"], c["W_MAX"], c["SPEED"]
        self.swing_period = self.speed
        # AP_PER_DPS is 14. Use the weapon's unhasted speed for the attack power contribution.
        self.crusader_hit = setup.crusader_ap / 14 * (c.get("W_SPEED") or self.speed)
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
        self.melee_specials = dict(encounter.melee_specials) if self.ret_on and encounter.melee_specials else None
        if self.melee_specials:
            # Additional aura rolls must not change the swing rolls in paired trials.
            self.rng_special_ret = random.Random(seed * 3 + 10)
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
        # The end of a stun or a fear on each enemy: it acts again then.
        self.stunned_until = ([0.0] * n if JUSTICE in setup.spells or TURN in setup.spells
                              or (JUSTICE_SEAL in setup.spells and setup.justice_stun_seconds) else None)
        self.turned = None                   # the enemy Turn Undead last sent fleeing
        # Seconds by which a stun has pushed back each enemy's recorded swings, recorded spell hits and the
        # heals it casts: a stunned enemy acts again on release and its later actions follow at the logged gaps.
        self.delay = [0.0] * n
        self.kill_swung = [False] * n
        self.swing_no = [0] * n              # invalidates an enemy's scheduled swing when a parry moves it
        self.threat = [0.0] * n
        self.group_threat = [0.0] * n
        self.has_rival = any(m.rival is not None for m in mobs)
        self.crus_end = [0.0] * n
        self.wis_end = [m.wisdom_left for m in mobs]   # end of your Judgement of Wisdom on each enemy
        self.light_end = [0.0] * n                      # end of your Judgement of Light on each enemy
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
        self.seal_lock = False               # set by a policy that keeps the current seal (Priority.wants)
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
        self.redoubt_end = start.redoubt_left
        self.redoubt_charges = (REDOUBT_BLOCKS if start.redoubt_charges is None else start.redoubt_charges)
        if not self.redoubt_end:
            self.redoubt_charges = 0
        self.reck, self.reck_ready = 0, 0.0
        self.lf_pool, self.lf_end = start.lf_pool, start.lf_left
        self.bulwark_pool, self.bulwark_end = start.bulwark_pool, start.bulwark_left
        self.priest_pool = self.priest_end = 0.0
        self.forbearance_end = start.forbearance_left
        # Divine Protection, Divine Shield or Blessing of Protection on you: when it ends, whether it stops only
        # physical attacks, until when you cannot attack, and the share of your damage kept while it lasts.
        self.immune_end, self.immune_physical = 0.0, False
        self.no_attack_end = 0.0
        self.kept_end, self.kept_share = 0.0, 1.0
        self.grave_chance = setup.grave_chance
        self.grave_ready = start.grave_left
        self.casting = None                  # (ability, enemy index, version) while a cast with a cast time runs
        self.cast_end = 0.0
        self.cast_ver = 0
        self.cast_pushes = 0                 # hits that set the running cast back; None for a replayed cast
        self.cast_length = 0.0               # seconds the running cast takes without pushback
        self.moving = False
        self.swing_ready = 0.0
        self.swing_ver = 0
        self.swing_waiting = True
        self.melee_from = 0.0

        self.dmg = dict.fromkeys(SOURCES, 0.0)
        self.thr = dict.fromkeys(SOURCES, 0.0)
        self.taken = dict(melee=0.0, other=0.0, absorbed=0.0, bulwark=0.0, blocked=0.0, raw=0.0)
        if encounter.priest_shields:
            self.taken["priest"] = 0.0
        self.counts = dict(swings_in=0, behind=0, pushback=0.0, miss=0, dodge=0, parry=0, block=0, block_logged=0, crit=0, crush=0, hit=0,
                           swings_out=0, out_miss=0, out_dodge=0, out_parry=0, out_glance=0, out_crit=0, out_hit=0,
                           extra_attacks=0, reckoning=0, redoubt=0, shield_blocks=0, refunds=0, seal_hits=0,
                           ground_hits=0, judgements=0, strikes=0, hammers=0, hammer_lost=0, grave=0,
                           cast_swings=0, stuns=0, seal_stuns=0, turns=0, immune=0, heals_cast=0, dispelled=0,
                           item_procs=0)
        self.by_mob = [dict(swings=0, miss=0, dodge=0, parry=0, block=0, crit=0, crush=0, taken=0.0, raw=0.0)
                       for _ in self.mobs]
        self.casts = []
        self.issues = []
        self.mana_min = self.mana
        self.mana_gained = dict(refund=0.0, regen=0.0, events=0.0, wisdom_seal=0.0, wisdom_judged=0.0, item=0.0,
                                talent=0.0)
        self.recent = deque()
        self.recent_sum = 0.0
        self.burst = 0.0
        self.at_risk = 0.0
        self.deaths = []
        self.early = 0.0
        self.engaged_seconds = self.enemy_seconds = 0.0
        self.low_mana = 0.0
        # The rotation's abilities only: defensive spells and heals are not what running out of mana withholds.
        gcd_costs = [s.cost for n, s in self.spells.items()
                     if s.gcd and s.cost > 0 and s.heal is None and n not in IMMUNITY]
        self.cheapest = min(gcd_costs) if gcd_costs else 0.0
        self.max_hp = c["HP"]
        tracked = (encounter.heal_per_second is not None or encounter.healer is not None
                   or bool(encounter.self_heals or encounter.party_heals) or setup.resolve is not None)
        self.health = (c["HP"] if start.health is None else min(c["HP"], start.health)) if tracked else None
        self.health_min = self.health
        self.lowest_share = self.health / self.max_hp if tracked and setup.hp_changes else None
        self.died_at = None
        self.healing = dict(grave=0.0, grave_over=0.0)
        if setup.item_procs:
            self.healing.update(item=0.0, item_over=0.0)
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
        for when, pool, end in encounter.priest_shields:
            self._push(when, _PRIEST_SHIELD, (pool, end))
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
        self.dispelled = set()
        for k, (_, ticks) in enumerate(encounter.dispellable):
            for when, amount in ticks:
                self._push(when, _OTHER, (None, amount, k))
        for when, amount in encounter.self_heals:
            self._push(when, _SELF_HEAL, amount)
        if encounter.party_heals:
            if self.healer or encounter.heal_per_second:
                raise ValueError("Recorded party heals cannot be combined with modeled healing")
            self.healing.update(party=0.0, party_over=0.0)
            for when, amount in encounter.party_heals:
                self._push(when, _HEALER, ("party", amount))
        if setup.resolve:
            for when in encounter.special_blocks:
                self._push(when, _SPECIAL_BLOCK, None)
        if encounter.block_responses:
            # Keep the swing rolls paired when validation includes a recorded special.
            self.rng_special_block = random.Random(seed * 3 + 11)
            self.rng_special_reckoning = random.Random((seed + 1) * 5003 + 1)
            for when, i, spike in encounter.block_responses:
                self._push(when, _SPECIAL_BLOCK, (i, spike))
        if encounter.redoubt_attempts and t["REDOUBT"] > 0:
            # As on a regular swing, consume a charge before refreshing the aura.
            special_roll = random.Random((seed + 1) * 5003 + 2)
            for when, i, landed in encounter.redoubt_attempts:
                if special_roll.random() < REDOUBT_CHANCE and (landed or t.get("REDOUBT_ANY_SWING", True)):
                    self._push(when, _SPECIAL_REDOUBT, i)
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
        crit = enemy_crit(c["DEF"], m.level, c["LEVEL"]) / 100
        # Classic: an enemy 3 or more levels above you crushes for 150% on 2% per skill point above 15, less 15%.
        over = 5 * (m.level - c["LEVEL"])
        crush = max(0.0, 2 * over - 15) / 100 if over >= 15 else 0.0
        kept = physical_share(c["ARMOR"], m.level) if m.physical_swing else 1.0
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

    def wake_at(self, when):
        """Call the policy again at `when` (inside the pull)."""
        if self.now < when < self.enc.max_seconds:
            self._push(when, _WAKE, "policy")

    # ----- state the policy reads -----
    def crusader_on_target(self):
        f = self.focus
        return f is not None and self.crus_end[f] > self.now + EPS

    def wisdom_on_target(self):
        f = self.focus
        return f is not None and self.wis_end[f] > self.now + EPS

    def light_on_target(self):
        f = self.focus
        return f is not None and self.light_end[f] > self.now + EPS

    def seal_up(self, name):
        return self.seal == name and self.seal_end > self.now + EPS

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
        if name in FORBEARANCE_SPELLS and self.forbearance_end > now + EPS:
            return False
        if check_mana and self.mana + EPS < spell.cost:
            return False
        if name in JUDGEMENTS:
            return self.engaged > 0 and self.seal is not None and self.seal_end > now + EPS
        if name == STRIKE:
            return (self.focus is not None and not self.moving and now + EPS >= self.melee_from
                    and now + EPS >= self.no_attack_end)
        if spell.heal is not None:
            return not self.moving
        if name == HAMMER:
            return self.hammer_target() is not None
        if name == EXORCISM:
            return self._exorcism_target(self.focus, spell)
        if name == TURN:
            return spell.flee_seconds is not None and not self.moving and self.turn_target() is not None
        if name == JUSTICE:
            # The comparison assumes the focus is within the tooltip's ten yards at melee range.
            return (spell.stun_seconds is not None and self.focus is not None and not self.moving
                    and now + EPS >= self.melee_from and self.stunned_until[self.focus] <= now + EPS)
        return True

    def fleeing(self, i):
        return i == self.turned and self.stunned_until[i] > self.now + EPS

    def turn_target(self):
        """The engaged Undead enemy other than your target that hits hardest, when none is fleeing already. Which
        enemy you turn is your choice; the model assumes the most dangerous one."""
        if self.turned is not None and self.fleeing(self.turned):
            return None
        best = None
        for i in range(self.n):
            m = self.mobs[i]
            if (self.state[i] == 1 and i != self.focus and m.creature_type == "Undead"
                    and self.stunned_until[i] <= self.now + EPS and (best is None or m.swing > self.mobs[best].swing)):
                best = i
        return best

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
    def rival_threat(self, i):
        """The highest other player's threat on enemy i now: the recorded curve plus any modeled group threat."""
        rival = self.mobs[i].rival
        return self.group_threat[i] + (rival.delivered(self.now) if rival else 0.0)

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
            cuts = sorted({end for end in (self.lf_end, self.priest_end, self.bulwark_end) if now < end < to})
            left = now
            for right in [*cuts, to]:
                self._take(self._absorb(self.other_rate * (right - left), left), "other", right)
                left = right
        if self.enc.top_threat_share > 0 or self.enc.rival_tps > 0 or self.has_rival:
            for i in range(self.n):
                if self.state[i] == 1:
                    # Linear threat growth between events. Only count time above the melee aggro threshold.
                    self._group(i, to)
                    rival = self.mobs[i].rival
                    recorded = rival.delivered(to) if rival else 0.0
                    excess = self.group_threat[i] + recorded - 1.1 * self.threat[i]
                    if excess > 0:
                        rate = self.rate[i] * self.enc.top_threat_share + self.enc.rival_tps
                        if rival:
                            rate += (recorded - rival.delivered(now)) / dt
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
            # The top group member's share of the recorded party damage is its threat (top_threat_share).
            self.group_threat[i] += (paid - self.party_paid[i]) * self.enc.top_threat_share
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
        if self.now < self.kept_end:
            amount *= self.kept_share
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
        # Light's Fury came first on 183 of 187 two-shield pairs. One pair put the priest
        # shield before Bulwark, an uncertain order (parser validation).
        if self.priest_pool > 0 and self.priest_end > when:
            used = min(amount, self.priest_pool)
            self.priest_pool -= used
            self.taken["priest"] += used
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
        if self.casting is not None and self.cast_pushes is not None:
            self._pushback(when)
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

    def _pushback(self, when):
        """A damaging hit during a cast sets it back (PUSHBACK), by no more than the time already cast."""
        done = self.cast_length - (self.cast_end - when)
        push = min(PUSHBACK[min(self.cast_pushes, len(PUSHBACK) - 1)], max(0.0, done))
        self.cast_pushes += 1
        if push <= 0:
            return
        name, i, _ = self.casting
        self.cast_ver += 1
        self.casting = (name, i, self.cast_ver)
        self.cast_end += push
        self.counts["pushback"] += push
        self._push(self.cast_end, _FINISH, self.cast_ver)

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
        if self.focus is not None and self.turned == self.focus and self.fleeing(self.focus):
            self.stunned_until[self.focus] = self.now   # your attacks on it end the fear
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
        if self.rng_out.random() < self.spell_crit + self.tables[i]["level_crit"]:
            amount *= 2
        self.counts["seal_hits"] += 1
        share = self.mobs[i].lf_share
        self.lf_pool = (self.setup.lf_share if share is None else share) * amount
        self.lf_end = self.now + LF_SECONDS
        self._deal(i, amount, "seal")
        self._items(i, "hit")       # a Seal of Fury hit rolls weapon procs (item_effects.SEAL_ROLLS)

    @staticmethod
    def _vary(rng, source):
        spread = HIT_SPREAD[source]
        return rng.uniform(1 - spread, 1 + spread)

    def _melee_roll(self, i, white):
        """One roll for your melee attack on enemy i: 'miss', 'dodge', 'parry' or 'hit', and for a white swing
        also 'glance' and 'crit' (the sheet's crit chance plus the enemy level's term is a share of all white
        swings)."""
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
            if u < self.crit + tb["level_crit"]:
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
        weapon = self.rng_out.uniform(self.w_min, self.w_max)
        if self.seal == CRUSADER and self.seal_end > self.now + EPS:
            # On 447 swings the saved AP bonus and reciprocal haste predicted raw hits within 5.46 on average.
            weapon = (weapon + self.crusader_hit) / CRUSADER_HASTE
        amount = weapon * self.armor_out[i]
        if outcome == "glance":
            amount *= self.a["GLANCE_DMG"]
        elif outcome == "crit":
            amount *= 2
        self._deal(i, amount, "white")
        if self.state[i] == 1:
            self._landed(i, seal=not self._killing_swing(i))
        return True

    def _killing_swing(self, i):
        """True for your last swing on a recorded enemy your white swing killed: one landing within a swing time
        of its `leave`, once per enemy. A killing white swing brings no Seal of Fury hit (logs: 0 of 53 killing
        swings with the seal up). An enemy whose health is tracked leaves on the killing hit instead, and _deal
        has already ended it."""
        m = self.mobs[i]
        if not m.killed_by_swing or m.leave is None or self.kill_swung[i] or m.leave - self.now >= self.speed:
            return False
        self.kill_swung[i] = True
        return True

    def _landed(self, i, seal=True):
        """A landed melee hit refreshes your Judgement of the Crusader or of Wisdom on the enemy and brings the
        seal's hit or return."""
        now = self.now
        if self.crus_end[i] > now + EPS:
            self.crus_end[i] = now + self.setup.crusader_seconds
        if seal and self.seal == FURY and self.seal_end > now + EPS:
            self._seal_hit(i)
        self._wisdom(i, seal)
        self._light_justice(i, seal)

    def _gain(self, amount, key):
        before = self.mana
        self.mana = min(self.max_mana, self.mana + amount)
        self.mana_gained[key] += self.mana - before

    def _wisdom(self, i, seal=True):
        """Seal of Wisdom's and Judgement of Wisdom's rolls for a landed white swing or Holy Strike on enemy i
        (WISDOM_SEAL_CHANCE, WISDOM_JUDGED_CHANCE). The hit refreshes the enemy's Judgement of Wisdom."""
        now, setup = self.now, self.setup
        if seal and setup.wisdom_seal_mana and self.seal == WISDOM and self.seal_end > now + EPS:
            if self.rng_wisdom.random() < WISDOM_SEAL_CHANCE:
                self._gain(setup.wisdom_seal_mana, "wisdom_seal")
        if self.wis_end[i] > now + EPS:
            self.wis_end[i] = now + setup.wisdom_seconds
            if self.rng_wisdom.random() < WISDOM_JUDGED_CHANCE:
                self._gain(setup.wisdom_judged_mana, "wisdom_judged")

    def _light_justice(self, i, seal=True):
        """Seal of Light's heal, Judgement of Light's heal and Seal of Justice's stun for a landed white swing or
        Holy Strike on enemy i (LIGHT_SEAL_CHANCE, LIGHT_JUDGED_CHANCE, JUSTICE_SEAL_PPM). The hit refreshes the
        enemy's Judgement of Light."""
        now, setup = self.now, self.setup
        up = seal and self.seal_end > now + EPS
        if up and self.seal == LIGHT and setup.light_seal_heal and self.rng_seal.random() < LIGHT_SEAL_CHANCE:
            self._self_heal(LIGHT, setup.light_seal_heal, crit=False)
        if self.light_end[i] > now + EPS:
            self.light_end[i] = now + setup.light_seconds
            if setup.light_judged_heal and self.rng_seal.random() < LIGHT_JUDGED_CHANCE:
                self._self_heal("Judgement of Light", setup.light_judged_heal, crit=False)
        if (up and self.seal == JUSTICE_SEAL and setup.justice_stun_seconds and self.state[i] == 1
                and not self.mobs[i].stuns
                and self.rng_seal.random() < JUSTICE_SEAL_PPM * (self.c.get("W_SPEED") or self.speed) / 60
                and self.rng_seal.random() >= JUSTICE_MISS):
            self.stunned_until[i] = max(self.stunned_until[i], now + setup.justice_stun_seconds)
            self.counts["seal_stuns"] += 1

    def _swing(self):
        now = self.now
        if (self.moving or self.focus is None or now + EPS < self.swing_ready or now + EPS < self.melee_from
                or self.over or self.casting is not None or now + EPS < self.no_attack_end):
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
                self._items(target, "hit")
        if landed is not None:
            self._grave(landed)      # one roll for the swing and the Reckoning attacks that land with it
        self._restart_swing()

    def _restart_swing(self):
        # In 126 of 150 intervals where Crusader ended between attacks, the
        # next swing arrived within 80 ms of the original hasted deadline.
        self.swing_period = self.speed / CRUSADER_HASTE if self.seal_up(CRUSADER) else self.speed
        self.swing_ready = self.now + self.swing_period
        self.swing_ver += 1
        self.swing_waiting = False
        self._push(self.swing_ready, _SWING, self.swing_ver)

    def _hasten_me(self):
        left = self.swing_ready - self.now
        floor = PARRY_FLOOR * self.swing_period
        if left > floor:
            self.swing_ready = self.now + max(floor, left - PARRY_HASTE * self.swing_period)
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
            return False
        self._items(i, "spell")
        # One judgement debuff per paladin on an enemy: a new one replaces the other.
        if self.seal == CRUSADER:
            self.crus_end[i] = now + self.setup.crusader_seconds
            self.wis_end[i] = self.light_end[i] = 0.0
        elif self.seal == WISDOM:
            self.wis_end[i] = now + self.setup.wisdom_seconds
            self.crus_end[i] = self.light_end[i] = 0.0
        elif self.seal == LIGHT:
            self.light_end[i] = now + self.setup.light_seconds
            self.crus_end[i] = self.wis_end[i] = 0.0
        elif self.seal == FURY:
            amount = (a["JOF_BASE"] + a["C_JOF"] * (self.sp + self._bonus(i))) * self._vary(self.rng_out, "judgement")
            if self.rng_out.random() < tb["judge_crit"]:
                amount *= 2
            self._deal(i, amount, "judgement")
            if self.wis_end[i] > now + EPS and self.rng_wisdom.random() < WISDOM_JOF_CHANCE:
                # One return, or two: WISDOM_JOF_RETURNS per Judgement that returned any.
                twice = self.rng_wisdom.random() < WISDOM_JOF_RETURNS - 1
                self._gain(self.setup.wisdom_judged_mana * (2 if twice else 1), "wisdom_judged")
            self._grave(i)
        return True

    def grave_heal(self, i):
        """Touch of the Grave's heal from a drain on enemy i: 5% of maximum health outdoors, less in a dungeon on an
        enemy above the dungeon's lowest level (GRAVE_HEAL_EXPONENT)."""
        base, level = self.enc.grave_base_level, self.mobs[i].level
        share = min(1.0, (base / level) ** GRAVE_HEAL_EXPONENT) if base and level and level > 0 else 1.0
        return GRAVE_HEAL * self.max_hp * share

    def _grave(self, i):
        """Touch of the Grave's roll after a landed hit on enemy i. A hit that killed the enemy draws none (the
        logs' count leaves killing blows out). The drain can miss as Judgement does (21 misses in 2,278
        drains on enemies that were not immune, 0.9%). The heal is grave_heal(i). It makes no threat here."""
        if not self.grave_chance or self.state[i] != 1 or self.now + EPS < self.grave_ready:
            return
        rng = self.rng_grave
        if rng.random() >= self.grave_chance:
            return
        self.grave_ready = self.now + GRAVE_COOLDOWN
        if rng.random() < self.tables[i]["judge_miss"]:
            return
        self.counts["grave"] += 1
        heal = self.grave_heal(i)
        self.healing["grave"] += heal
        if self.health is not None and self.died_at is None:
            over = max(0.0, self.health + heal - self.max_hp)
            self.healing["grave_over"] += over
            self.health += heal - over
        self._deal(i, self.setup.grave_damage * self.max_hp, "grave")

    def _items(self, i, trigger):
        """Roll the worn items' procs (setup.item_procs) on one event against enemy i."""
        if not self.item_procs or self.state[i] != 1:
            return
        rng, now = self.rng_items, self.now
        for k, p in enumerate(self.item_procs):
            if trigger not in p.triggers or now + EPS < self.item_ready[k] or rng.random() >= p.chance:
                continue
            self.item_ready[k] = now + p.cooldown
            self.counts["item_procs"] += 1
            if p.damage:
                others = [j for j in range(self.n) if j != i and self.state[j] == 1]
                for j in [i] + others[:max(0, p.targets - 1)]:
                    mult = dict(p.vs).get(self.mobs[j].creature_type, 1.0)
                    self._deal(j, p.damage * mult, "item_holy" if p.holy else "item")
            if p.heal:
                self.healing["item"] += p.heal
                if self.health is not None and self.died_at is None:
                    over = max(0.0, self.health + p.heal - self.max_hp)
                    self.healing["item_over"] += over
                    self.health += p.heal - over
            if p.mana:
                self._gain(p.mana, "item")
            if p.extra_attacks:
                self.reck += p.extra_attacks     # counted in extra_attacks when the next swing takes them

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
        self._items(i, "spell")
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
        self._items(i, "spell")
        self._grave(i)

    def _turn(self, i, spell):
        """Turn Undead lands: enemy i flees until flee_seconds pass or someone else damages it (TURN)."""
        end = self.now + spell.flee_seconds
        party = self.mobs[i].party
        if party is not None:
            k = bisect_right(party.times, self.now)
            if k < len(party.times):
                end = min(end, party.times[k])
        if end > self.now + EPS:
            self.stunned_until[i] = max(self.stunned_until[i], end)
            self.turned = i
            self.counts["turns"] += 1

    def _finish(self):
        """The end of a cast with a cast time. The cost is paid and the cooldown starts here. A cast whose
        target died meanwhile costs nothing and starts no cooldown (assumed from Classic; the logs have no
        such case). Your swing timer starts again at the end of the cast: after 41 Hammers the next white
        swing came 1.65 s or more after the success (the swing time), not earlier."""
        name, i, _ = self.casting
        self.casting = None
        spell = self.spells[name]
        now = self.now
        if spell.heal is not None:
            self._pay(spell)
            self.counts["heals_cast"] += 1
            amount = self.rng_heal.uniform(*spell.heal)
            self._self_heal(name, amount)
        elif self.state[i] == 1:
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
            if name == TURN:
                self._turn(i, spell)
            else:
                self._hammer(i)
        elif name != TURN:
            self.counts["hammer_lost"] += 1
        self._restart_swing()

    def _pay(self, spell):
        if spell.cost > 0:
            self.paid += min(spell.cost, self.mana)
            self.mana = max(0.0, self.mana - spell.cost)
            self.last_spend = self.now
            if self.mana < self.mana_min:
                self.mana_min = self.mana

    def _self_heal(self, name, amount, crit=True):
        """A heal you cast on yourself: it crits on the Holy spell crit chance (HEAL_CRIT) and its effective part
        makes threat on the enemies engaged with you (HEAL_THREAT). A proc heal passes crit=False."""
        if crit and self.rng_heal.random() < self.spell_crit:
            amount *= HEAL_CRIT
        self.healing[name] = self.healing.get(name, 0.0) + amount
        if self.health is None or self.died_at is not None:
            return
        over = max(0.0, self.health + amount - self.max_hp)
        self.healing[name + "_over"] = self.healing.get(name + "_over", 0.0) + over
        self.health += amount - over
        engaged = [i for i in range(self.n) if self.state[i] == 1]
        if engaged and amount > over:
            threat = (amount - over) * self.mult["heal"] / len(engaged)
            for i in engaged:
                self.threat[i] += threat
                self.early += threat * self.now
            self.thr["heal"] += threat * len(engaged)
        if self.healer:
            self._healer_acts(self.now)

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
                  + a["C_HSTRIKE_TARGET"] * self._bonus(i)) * self.setup.strike_damage
        if self.rng_out.random() < self.spell_crit + self.tables[i]["level_crit"]:
            amount *= 2
        self._deal(i, amount, "holy_strike")
        if self.setup.shieldsworn:
            self._shieldsworn(i)
        if self.state[i] == 1 and self.crus_end[i] > self.now + EPS:
            self.crus_end[i] = self.now + self.setup.crusader_seconds
        self._wisdom(i)
        self._light_justice(i)
        self._items(i, "hit")
        self._grave(i)

    def _shieldsworn(self, i):
        """Shieldsworn's part of a landed Holy Strike on enemy i: one Holy Shield hit while Holy Shield is up and
        Shield Specialization's mana, using no charge and leaving the return's internal cooldown as it was."""
        a = self.a
        if (self.state[i] == 1 and self.shield_charges > 0 and self.shield_end > self.now + EPS
                and self.rng_talent.random() >= self.tables[i]["hsh_miss"]):
            self._deal(i, a["HSHIELD_DMG"] + a["C_HSHIELD"] * (self.sp + self._bonus(i)), "holy_shield")
        if self.refund > 0:
            self._gain(self.refund, "talent")

    def _tick(self):
        a = self.a
        spell = self.spells.get(self.ground_spell)
        base = spell.tick if spell is not None and spell.tick is not None else a["CONS_TICK"]
        extra = (spell.extra_tick if spell is not None and spell.extra_tick is not None
                 else a.get("CONS_EXTRA_TARGET_TICK", 6.0))
        share = self.enc.ground_share
        rank = 0
        for i in range(self.n):
            if self.state[i] != 1 or not self.mobs[i].in_ground or (self.turned is not None and self.fleeing(i)):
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
    def dispellable_running(self, now=None):
        """Indexes of Encounter.dispellable effects on you now: applied, not removed, with a tick still to come."""
        now = self.now if now is None else now
        return [k for k, (applied, ticks) in enumerate(self.enc.dispellable)
                if k not in self.dispelled and applied <= now + EPS and ticks and ticks[-1][0] > now]

    def _dispel(self, now):
        running = self.dispellable_running(now)
        if running:
            self.dispelled.add(running[0])
            self.counts["dispelled"] += 1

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
            if name in FORBEARANCE_SPELLS and self.forbearance_end > now + EPS:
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
        if spell.lay_on_hands:
            self.paid += self.mana
            self.mana = 0.0
            self.mana_min = 0.0
        elif spell.cost > 0:
            self.paid += min(spell.cost, self.mana)
            self.mana = max(0.0, self.mana - spell.cost)
            self.last_spend = now
            if self.mana < self.mana_min:
                self.mana_min = self.mana
        if spell.dispel:
            self._dispel(now)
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
            if i is not None and self.state[i] == 1 and not self.mobs[i].stuns:
                rng = self.rng_out
                if rng.random() >= JUSTICE_MISS:
                    seconds = spell.stun_seconds * (0.5 if rng.random() < JUSTICE_HALF else 1.0)
                    self.stunned_until[i] = max(self.stunned_until[i], now + seconds)
                    self.counts["stuns"] += 1
        elif name == BULWARK:
            self.bulwark_pool = self.max_hp
            self.bulwark_end = now + BULWARK_SECONDS
            self.forbearance_end = now + self.setup.forbearance_seconds
        elif name in IMMUNITY:
            seconds, physical, blocks_attacks, kept = IMMUNITY[name]
            self.immune_end, self.immune_physical = now + seconds, physical
            if blocks_attacks:
                self.no_attack_end = now + seconds
                self._push(self.no_attack_end, _WAKE, "melee")
            if kept < 1:
                self.kept_end, self.kept_share = now + seconds, kept
            self.forbearance_end = now + self.setup.forbearance_seconds
        elif spell.lay_on_hands:
            self._self_heal(name, self.max_hp)
            self.mana = min(self.max_mana, spell.mana_to_target)
            self.mana_gained["events"] += self.mana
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
                seal = self.seal
                if i is not None and self._judge(i) and name == JUDGE and self.setup.judgement_return[0]:
                    chance, share = self.setup.judgement_return
                    if self.rng_talent.random() < chance and seal in self.spells:
                        self._gain(share * self.spells[seal].cost, "talent")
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
            if self.setup.wisdom_judged_mana:
                # One Judgement of Wisdom roll per judged enemy standing in it, at the cast.
                for i in range(self.n):
                    if (self.state[i] == 1 and self.mobs[i].in_ground and self.wis_end[i] > now + EPS
                            and self.rng_wisdom.random() < WISDOM_JUDGED_CHANCE):
                        self._gain(self.setup.wisdom_judged_mana, "wisdom_judged")
            self.ground_ver += 1
            self.ground_ticks = self.setup.ground_ticks
            self.ground_spell = name
            self._push(now + self.setup.ground_interval, _TICK, self.ground_ver)
            self._push(now + self.setup.ground_ticks * self.setup.ground_interval + 1e-6, _WAKE, "ground")
        return True

    def _start_cast(self, name, spell, target, forced):
        """Begin a cast with a cast time: Hammer of Wrath on an enemy, or a heal on yourself. Haste shortens it as
        it shortens the global cooldown (logs: Hammer 1.00 s without haste, 0.875 s at 15%). A replayed Hammer
        goes on its recorded target whatever that enemy's health."""
        now = self.now
        if spell.heal is not None:
            i = None
        else:
            i = (target if forced and target is not None and self.state[target] == 1
                 else self.turn_target() if name == TURN else self.hammer_target())
            if i is None and forced:
                i = self.focus
                self.issues.append((now, name, "no target at or below 20% health"))
            if i is None:
                return False
        if self.casting is not None:
            return False
        self.casts.append((now, name))
        if spell.gcd:
            self.gcd_ready = now + spell.gcd * self.gcd_scale
            self._push(self.gcd_ready, _WAKE, "gcd")
        self.cast_ver += 1
        self.casting = (name, i, self.cast_ver)
        self.cast_length = spell.cast_time * self.gcd_scale
        self.cast_end = now + self.cast_length
        # A replayed cast starts at its recorded success less its recorded length, which already holds the
        # pushback it met, so it is not set back again.
        self.cast_pushes = None if forced else 0
        self.swing_ver += 1                  # the swing that was due waits for the end of the cast
        self._push(self.cast_end, _FINISH, self.cast_ver)
        return True

    def _judge_target(self):
        """Judgement goes on the engaged enemy with the least of your threat (its taunt is worth most there);
        with Seal of the Crusader or of Wisdom up it goes on the kill target."""
        if self.seal in (CRUSADER, WISDOM):
            return self.focus
        best = None
        for i in range(self.n):
            if (self.state[i] == 1 and not (self.turned is not None and self.fleeing(i))
                    and (best is None or self.threat[i] < self.threat[best])):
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
        t, counts = self.t, self.counts
        miss, dodge, parry, block0, crit, crush, kept = self.incoming[i]
        counts["swings_in"] += 1
        mine = self.by_mob[i]
        mine["swings"] += 1
        shield_up = self.shield_charges > 0 and self.shield_end > now + EPS
        redoubt_up = self.redoubt_charges > 0 and self.redoubt_end > now + EPS
        block = block0 + (t["HS_BLOCK"] if shield_up else 0.0) + (t["REDOUBT"] if redoubt_up else 0.0)
        # No blocks on 637 landed elemental swings across 35 logs. Their enemies
        # still missed and were dodged and parried. Resistances remain unmodeled.
        physical = m.physical_swing
        if not physical:
            block = 0.0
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
        if now < self.immune_end and (physical or not self.immune_physical):
            # Every swing misses as IMMUNE: it reaches no hit table, so it blocks nothing and procs nothing.
            counts["immune"] += 1
            return
        size = 1 + m.spread * (2 * size - 1)
        any_swing = t.get("REDOUBT_ANY_SWING", True)
        # A diagnostic can fix the attack result without replacing mitigation or changing the RNG stream.
        outcome = m.swing_outcomes[attempt] if attempt < len(m.swing_outcomes) else None
        if outcome in ("contact", "unblocked", "contact_noncrit", "unblocked_noncrit"):
            # Restrict the same uniform draw to contact. An isolated absorb with no
            # spike response also excludes the block interval at the top of the table.
            excluded = crit if outcome.endswith("_noncrit") else 0.0
            upper = (1.0 - block if outcome.startswith("unblocked") else 1.0) - excluded
            if avoid < upper:
                u = avoid + (upper - avoid) * u
                # Skip the crit interval without changing the relative weights of hit, crush and block.
                if excluded:
                    top = min(1.0 - block, max(TABLE_ANCHOR, avoid + crit + crush))
                    if u >= top - crit:
                        u += crit
                outcome = None
            else:
                # A contradictory table has no conditional distribution.
                reason = "contact despite full avoidance" if avoid >= 1 else "unblocked hit outside attack table"
                self.issues.append((now, "Incoming swing", reason))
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
        if physical and armor is not None:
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
            self._block_resources(redoubt_up, reck)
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
        self._items(i, "struck")
        if blocked:
            self._items(i, "block")
        # what the swing brings back on the enemy; a hit that kills it ends the rest
        if blocked:
            self._block_damage(i, shield_up, shield_roll, spike_roll)
        # Retribution Aura answers only a swing that dealt damage (logs: 663 of 663; 0 of 211 swings that a
        # block or an absorb took whole)
        if amount > 0 and self.ret_on:
            self._retaliate(i, ret_roll)

    def _block_resources(self, redoubt_up, reck):
        if redoubt_up:
            self.redoubt_charges -= 1
        if self.now + EPS >= self.refund_ready and self.refund > 0:
            self.refund_ready = self.now + self.refund_icd
            before = self.mana
            self.mana = min(self.max_mana, self.mana + self.refund)
            self.mana_gained["refund"] += self.mana - before
            self.counts["refunds"] += 1
        # The block lockout spans regular and special attacks. Isolated special
        # blocks triggered Reckoning 60 times in 174 opportunities (54.8 expected).
        if reck < self.t["RECK_BLOCK"] and self.now + EPS >= self.reck_ready and self.reck < RECKONING_MAX:
            self.reck += 1
            self.reck_ready = self.now + RECKONING_LOCKOUT
            self.counts["reckoning"] += 1

    def _block_damage(self, i, shield_up, shield_roll, spike_roll):
        a = self.a
        if shield_up:
            self.shield_charges -= 1
            self.counts["shield_blocks"] += 1
            if shield_roll >= self.tables[i]["hsh_miss"]:
                self._deal(i, a["HSHIELD_DMG"] + a["C_HSHIELD"] * (self.sp + self._bonus(i)), "holy_shield")
        # One spike per melee block including full blocks (343 of 343 swings).
        if spike_roll is not None:
            self._deal(i, a["SPIKE_DMG"] * (1 + HIT_SPREAD["shield_spike"] * (2 * spike_roll - 1)), "shield_spike")

    def _retaliate(self, i, roll):
        if roll >= self.tables[i]["ret_miss"]:
            a = self.setup.values
            self._deal(i, a["RET_BASE"] + a["C_RET"] * self.sp, "ret_aura")

    def _redoubt(self):
        self.redoubt_end, self.redoubt_charges = self.now + REDOUBT_SECONDS, REDOUBT_BLOCKS
        self.counts["redoubt"] += 1

    def _held(self, i, when, kind, arg):
        """Move a recorded action of enemy i (a swing, a spell hit or a heal it casts) past its stuns. True when
        the action was pushed to later. A moved action's arg ends with the delay already added to its time."""
        if not self.stunned_until:
            return False
        n = _RECORDED_ARGS[kind]
        applied = arg[n] if len(arg) > n else 0.0
        if self.delay[i] > applied + EPS:
            self._push(when + self.delay[i] - applied, kind, (*arg[:n], self.delay[i]))
            return True
        if self.state[i] == 1 and self.stunned_until[i] > when + EPS:
            self.delay[i] += self.stunned_until[i] - when
            self._push(self.stunned_until[i], kind, (*arg[:n], self.delay[i]))
            return True
        return False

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
                i, ver = arg[0], arg[1]
                if ver == -1 and self._held(i, when, kind, arg):
                    continue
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
            elif kind == _PRIEST_SHIELD:
                self.priest_pool, self.priest_end = arg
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
                    if self.turned == arg and self.fleeing(arg):
                        self.stunned_until[arg] = self.now
                    self._set_rates()
            elif kind == _HEAL:
                i, amount, source = arg[:3]
                if source is not None and self._held(source, when, kind, arg):
                    continue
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
                if arg is None:
                    self._resolve()
                else:
                    # Spell damage is already net of the recorded block. Only its responses are missing.
                    i, spike = arg
                    if self.state[i] == 1:
                        roll = self.rng_special_block.random
                        self._block_resources(self.redoubt_charges > 0 and self.redoubt_end > when + EPS,
                                              self.rng_special_reckoning.random())
                        self._block_damage(i, self.shield_charges > 0 and self.shield_end > when + EPS,
                                           roll(), roll() if spike else None)
            elif kind == _SPECIAL_REDOUBT:
                if self.state[arg] == 1:
                    self._redoubt()
            elif kind == _SPECIAL_CONTACT:
                if self.died_at is None:
                    self.ogre.contact(self.now)
            elif kind == _FINISH:
                if self.casting is not None and arg == self.casting[2]:
                    self._finish()
            elif kind == _OTHER:
                source, amount = arg[:2]
                if source is not None and self._held(source, when, kind, arg):
                    continue
                # For a sourced hit the third field is accumulated stun delay in seconds.
                if source is None and len(arg) > 2 and arg[2] in self.dispelled:
                    continue
                # Recorded damage other than swings is taken as spells: Blessing of Protection lets it through.
                if when < self.immune_end and not self.immune_physical:
                    self.counts["immune"] += 1
                elif source is None or self.state[source] == 1:
                    damage = self._absorb(amount, when)
                    self._take(damage, "other", when)
                    if damage > 0 and self.melee_specials and source is None and len(arg) == 2:
                        attacker = self.melee_specials.get(when)
                        if attacker is not None:
                            self._retaliate(attacker, self.rng_special_ret.random())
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
