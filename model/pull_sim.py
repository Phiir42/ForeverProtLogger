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

Pull holds the event loop, the state set up from the Setup, Encounter and Start, and casting. It inherits your
attacks from pull_attacks.YourAttacks and the enemies' actions, damage taken and healing from
pull_incoming.EnemyActions. pull_events names the event kinds.

The module does no file reading. pipeline/pull_sim_report.py builds a Setup from an export and runs it.
"""
import hashlib
import heapq
import math
import random
from collections import deque

from forever_prot_weights_model import physical_share
from pull_attacks import YourAttacks
from pull_events import (
    _ARRIVE, _LEAVE, _DIE, _MOB_SWING, _SWING, _TICK, _WAKE, _CAST, _MANA, _MOVE, _EXTRA, _OTHER, _END, _HEAL, _TARGET,
    _FINISH, _HEALER, _FURY_CHANGE, _SELF_HEAL, _MAX_HEALTH, _SPECIAL_BLOCK, _SPECIAL_CONTACT, _PRIEST_SHIELD,
    _SPECIAL_REDOUBT,
)
from pull_incoming import EnemyActions
from pull_rules import (
    CRUSADER, STRIKE, SHIELD, GROUND, HAMMER, JUSTICE, EXORCISM, SEALS, JUDGEMENTS, IMMUNITY, FORBEARANCE_SPELLS,
    BULWARK, BULWARK_SECONDS, REDOUBT_CHANCE, REDOUBT_BLOCKS, FIVE_SECONDS, SPIRIT_LEAD, HAMMER_HEALTH,
    EPS, JUSTICE_MISS, JUSTICE_HALF, TURN, WISDOM_JUDGED_CHANCE, JUSTICE_SEAL, SOURCES, gcd_scale, OgreState,
    threat_multipliers, regen, HealerState, Result, Priority, WISDOM, REPENTANCE, HOLY_SHOCK,
)
# Reports and tests read these through pull_sim, the simulator's interface.
from pull_rules import (
    FURY as FURY, EXORCISM_COEFFICIENT as EXORCISM_COEFFICIENT, LAY_ON_HANDS as LAY_ON_HANDS, HOLY_LIGHT as HOLY_LIGHT,
    FLASH as FLASH, HIT_SPREAD as HIT_SPREAD, GRAVE_HEAL_EXPONENT as GRAVE_HEAL_EXPONENT,
    DUAL_WIELD_MISS as DUAL_WIELD_MISS, WISDOM_SEAL_CHANCE as WISDOM_SEAL_CHANCE,
    WISDOM_JOF_CHANCE as WISDOM_JOF_CHANCE, WISDOM_JOF_RETURNS as WISDOM_JOF_RETURNS,
    WISDOM_JUDGED_SECONDS as WISDOM_JUDGED_SECONDS, LIGHT as LIGHT, LIGHT_SEAL_CHANCE as LIGHT_SEAL_CHANCE,
    LIGHT_JUDGED_CHANCE as LIGHT_JUDGED_CHANCE, JUSTICE_SEAL_PPM as JUSTICE_SEAL_PPM, Emergency as Emergency,
    DIVINE_PROTECTION as DIVINE_PROTECTION, DIVINE_SHIELD as DIVINE_SHIELD, PROTECTION as PROTECTION,
    REACTION as REACTION, JUDGE as JUDGE, SWIFT as SWIFT, GRAVE as GRAVE, LF_SHARE as LF_SHARE,
    FORBEARANCE_SECONDS as FORBEARANCE_SECONDS, BULWARK_CD as BULWARK_CD, GRAVE_CHANCE as GRAVE_CHANCE,
    HOT_TICKS as HOT_TICKS, HOT_EVERY as HOT_EVERY, HEALER_GCD as HEALER_GCD, MEND_DELAY as MEND_DELAY, Spell as Spell,
    Resolve as Resolve, Ogre as Ogre, Setup as Setup, PartyDamage as PartyDamage, Mob as Mob, Healer as Healer,
    draw_quantile as draw_quantile, Encounter as Encounter, Start as Start, fixed_table as fixed_table,
    band_behind as band_behind, pull_behind as pull_behind, formula_table as formula_table, swings_lost as swings_lost,
    move_share_for as move_share_for, item_procs as item_procs, _stats as _stats, summarize as summarize,
    COMMAND as COMMAND, COMMAND_PPM as COMMAND_PPM,
)

def _stream(seed, name, i=0):
    """The random stream for one kind of roll (name, and enemy i for per-enemy rolls) on run seed. Its seed is a
    hash of all three, so no two streams of one run, and no stream of two different runs, share a sequence."""
    digest = hashlib.blake2b(f"{seed}|{name}|{i}".encode(), digest_size=8).digest()
    return random.Random(int.from_bytes(digest, "big"))

class Pull(YourAttacks, EnemyActions):
    """One run. Build it, call run(), read the Result. A policy is called with the Pull whenever something
    happened or became ready and casts through cast(); `casts` replays (second, name, enemy index or None) casts
    at their times instead, whatever the modeled state allows (each disagreement is listed in the result)."""

    def __init__(self, setup, encounter, start, policy=None, casts=(), seed=0, window=5.0, block_samples=None):
        self.block_samples = block_samples
        self.setup, self.enc = setup, encounter
        self.policy = policy
        self.window = window
        self._init_streams(seed)
        self._init_character(seed)
        self._init_enemies()
        self.now = 0.0
        self.heap = []
        self.seq = 0
        self.over = False
        self.end = None
        self._init_start(start)
        self._init_tallies(start, seed)
        self._queue_events(casts, seed)

    def _init_streams(self, seed):
        """Random streams, one per kind of roll."""
        setup, encounter = self.setup, self.enc
        # Separate streams, so that two ways of playing one seed meet the same enemy rolls and the same movement:
        # one per enemy for its swings and what they proc, one per enemy for whether it stands behind you at a
        # swing, one for your attacks, one for timing (movement and the enemies' first swings).
        self.rng_mob = [_stream(seed, "mob", i) for i in range(len(encounter.mobs))]
        self.rng_behind = [_stream(seed, "behind", i) for i in range(len(encounter.mobs))]
        self.rng_out = _stream(seed, "out")
        self.rng_env = _stream(seed, "env")
        # Its own stream: a character with the racial meets the same swing and spell rolls as one without.
        self.rng_grave = _stream(seed, "grave")
        self.spells = setup.spells
        if EXORCISM in self.spells:
            self.rng_exorcism = _stream(seed, "exorcism")
        if HOLY_SHOCK in self.spells:
            self.rng_shock = _stream(seed, "shock")
        # Its own stream, so that a heal cast in one way of playing leaves your attack rolls as they were.
        self.rng_heal = _stream(seed, "heal")
        # Its own stream: Wisdom's returns leave your attack rolls as they were in a way of playing without it.
        self.rng_wisdom = _stream(seed, "wisdom")
        # Its own stream for Seal of Light, Judgement of Light and Seal of Justice rolls.
        self.rng_seal = _stream(seed, "seal")
        # Its own stream for talent rolls (Sanctified Judgement), so a build without them keeps every other roll.
        self.rng_talent = _stream(seed, "talent")
        # Its own stream: worn item procs leave every other roll as it was without them.
        self.item_procs = setup.item_procs
        if self.item_procs:
            self.rng_items = _stream(seed, "items")
            self.item_ready = [0.0] * len(self.item_procs)

    def _init_character(self, seed):
        """Your values from the sheet, talents and config that the rolls use."""
        setup, encounter = self.setup, self.enc
        c, t, a = setup.char, setup.talents, setup.values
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
            self.rng_special_ret = _stream(seed, "special_ret")
        self.max_mana = c["MANA"]
        self.base_mps, self.spirit_mps = regen(setup)
        self.refund = a["SS_REFUND"] * self.max_mana
        self.refund_icd = a["SS_ICD"]
        self.a, self.t, self.c = a, t, c

    def _init_enemies(self):
        """Per-enemy state, indexed like encounter.mobs."""
        setup, encounter = self.setup, self.enc
        a = setup.values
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
                              or REPENTANCE in setup.spells
                              or (JUSTICE_SEAL in setup.spells and setup.justice_stun_seconds) else None)
        self.turned = None                   # the enemy Turn Undead last sent fleeing
        self.repented = None                 # the enemy Repentance holds; any damage to it ends that
        self.vind_end = [0.0] * n            # end of Vindication's debuff on each enemy
        self.veng_stacks, self.veng_end = 0, 0.0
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

    def _init_start(self, start):
        """Your state when the pull opens: mana, cooldowns, seal, buffs and absorbs from start."""
        setup = self.setup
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

    def _init_tallies(self, start, seed):
        """Totals the Result reports, health tracking and the group's healer."""
        setup, encounter = self.setup, self.enc
        c = setup.char
        self.dmg = dict.fromkeys(SOURCES, 0.0)
        self.thr = dict.fromkeys(SOURCES, 0.0)
        self.taken = dict(melee=0.0, other=0.0, absorbed=0.0, bulwark=0.0, blocked=0.0, raw=0.0)
        if encounter.priest_shields:
            self.taken["priest"] = 0.0
        self.counts = dict(swings_in=0, behind=0, pushback=0.0, miss=0, dodge=0, parry=0, block=0, block_logged=0,
                           crit=0, crush=0, hit=0, swings_out=0, out_miss=0, out_dodge=0, out_parry=0, out_glance=0, out_crit=0, out_hit=0,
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
            self.rng_resolve = _stream(seed, "resolve")
            self.resolve_ready = 0.0
            self.healing.update(resolve=0.0, resolve_over=0.0, resolve_procs=0)
        if encounter.self_heals:
            self.healing.update(self=0.0, self_over=0.0)
        # Its own stream, so that two ways of playing one seed meet the same healer decisions.
        self.healer = (HealerState(encounter.healer, c["HP"], _stream(seed, "healer"))
                       if encounter.healer is not None else None)
        if self.healer:
            self.healing.update(healer=0.0, healer_over=0.0, hot=0.0, hot_over=0.0, healer_mana=0.0,
                                healer_casts=0.0)

    def _queue_events(self, casts, seed):
        """Push the recorded and scheduled events of the pull."""
        setup, encounter = self.setup, self.enc
        t = setup.talents
        policy = self.policy
        mobs = self.mobs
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
            self.rng_special_block = _stream(seed, "special_block")
            self.rng_special_reckoning = _stream(seed, "special_reckoning")
            for when, i, spike in encounter.block_responses:
                self._push(when, _SPECIAL_BLOCK, (i, spike))
        if encounter.redoubt_attempts and t["REDOUBT"] > 0:
            # As on a regular swing, consume a charge before refreshing the aura.
            special_roll = _stream(seed, "special_roll")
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
        if name == HOLY_SHOCK:
            return spell.holy_range is not None and self.focus is not None and self.state[self.focus] == 1
        if name == REPENTANCE:
            return spell.flee_seconds is not None and self.turn_target(("Humanoid",)) is not None
        if name == JUSTICE:
            # The comparison assumes the focus is within the tooltip's ten yards at melee range.
            return (spell.stun_seconds is not None and self.focus is not None and not self.moving
                    and now + EPS >= self.melee_from and self.stunned_until[self.focus] <= now + EPS)
        return True

    def fleeing(self, i):
        return i == self.turned and self.stunned_until[i] > self.now + EPS

    def turn_target(self, types=None):
        """The engaged enemy of these creature types (default: Setup.turn_types, Turn Undead's) other than your
        target that hits hardest, when none is fleeing already. Which enemy you turn is your choice; the model
        assumes the most dangerous one. Repentance asks for Humanoids and holds one enemy at a time."""
        if types is None:
            types = self.setup.turn_types
            if self.turned is not None and self.fleeing(self.turned):
                return None
        elif self.repented is not None and self.stunned_until[self.repented] > self.now + EPS:
            return None
        best = None
        for i in range(self.n):
            m = self.mobs[i]
            if (self.state[i] == 1 and i != self.focus and m.creature_type in types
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
        if self.setup.casting_regen and now < rule_end:
            gain += self.setup.casting_regen * self.spirit_mps * (min(to, rule_end) - now)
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

    # ----- cast results -----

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
        elif name == HOLY_SHOCK:
            i = self.focus if target is None else target
            if i is not None and self.state[i] == 1 and spell.holy_range is not None:
                self._holy_shock(i, spell)
        elif name == REPENTANCE and spell.flee_seconds:
            i = target if target is not None and self.state[target] == 1 else self.turn_target(("Humanoid",))
            if i is not None:
                self._repent(i, spell)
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
            i = target if target is not None and self.state[target] == 1 else self._melee_target()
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

    # ----- the run -----
    def run(self):
        """Play the queued events in time order until every enemy is dead or max_seconds passes, and return the pull's
        Result: length, threat in total and per enemy, damage taken, lowest health, mana and the per-spell counts."""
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
