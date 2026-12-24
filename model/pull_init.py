"""Building one pull_sim run: its random streams, the character's state, the enemies, the starting state, the tallies
the Result reports and the queue of first events. Pull (pull_sim.py) takes these methods from PullInit."""
import hashlib
import math
import random
from collections import deque

from model.ability_formulas import physical_share
from model.pull_events import (
    EV_ARRIVE, EV_LEAVE, EV_MOB_SWING, EV_TICK, EV_WAKE, EV_CAST, EV_MANA, EV_EXTRA, EV_OTHER, EV_END, EV_HEAL,
    EV_TARGET, EV_HEALER, EV_FURY_CHANGE, EV_SELF_HEAL, EV_MAX_HEALTH, EV_SPECIAL_BLOCK,
    EV_SPECIAL_CONTACT, EV_PRIEST_SHIELD, EV_SPECIAL_REDOUBT, EV_MAGIC, EV_RET_CHANGE,
)
from model.pull_healer import attacked_chance
from model.pull_state import PullState
from model.pull_rules import (
    EXORCISM, HOLY_SHOCK, HOLY_WRATH, IMMUNITY, ITEM_RATE_KEYS, JUDGEMENTS, JUSTICE, JUSTICE_SEAL, REDOUBT_BLOCKS,
    REDOUBT_CHANCE, REPENTANCE, SOURCES, TURN, HealerState, OgreState, Priority, gcd_scale, regen,
)


# Native positions, 15 December validation, "Cast pushback and fleeing enemies".
# Use only the six kinds with repeated escapes above 20% of observations.
# The 10% health cutoff is the upper end of the measured median interval.
FLEE_HEALTH = 0.10
FLEE_RATES = {
    "Redridge Prisoner": 10 / 35,
    "Saltscale Muckdweller": 8 / 28,
    "Vilebranch Scalper": 6 / 21,
    "Shadowhide Bully": 5 / 21,
    "Saltseer Murderer": 7 / 30,
    "Scarlet Soldier": 7 / 33,
}


def random_stream(seed, name, i=0):
    """The random stream for one kind of roll (name, and enemy i for per-enemy rolls) on run seed. Its seed is a
    hash of all three, so no two streams of one run, and no stream of two different runs, share a sequence."""
    digest = hashlib.blake2b(f"{seed}|{name}|{i}".encode(), digest_size=8).digest()
    return random.Random(int.from_bytes(digest, "big"))


# Seconds between looks at a replayed cast waiting for mana. A judgement, of the order of your median reaction after a
# global cooldown (0.12 s in the Sunken Temple run, docs/parser-validation.md).
AFFORD_STEP = 0.25


def afford_casts(casts, setup, end):
    """Replayed (second, name, target) casts for a replay that casts each only when the mana pays for it, as
    (second, name, target, latest second, second): PullInit._affordable puts a cast short of mana back until
    regeneration pays for it, up to its latest second, and skips it after that. The latest second is your next
    recorded cast on the global cooldown less this spell's global cooldown or your next recorded cast of the same
    family less this spell's cooldown, whichever comes first; the end of the pull when there is neither, and never
    before the cast's own second. A wait up to there moves none of your later presses. A judgement: in game you
    might instead press the spell late and push the rest back. In game you can't cast a spell you lack the mana
    for, so a replay of edited casts that spends more mana than the recording loses the casts it can't pay for."""
    casts = [tuple(c) for c in casts]
    spells, scale = setup.spells, gcd_scale(setup.char)
    order = sorted(range(len(casts)), key=lambda k: casts[k][0])
    latest = [float(end)] * len(casts)
    for pos, k in enumerate(order):
        when, name = casts[k][0], casts[k][1]
        spell = spells.get(name)
        if spell is None:
            latest[k] = when
            continue
        family = spell.family or name
        gcd = spell.global_cooldown(family, scale) if spell.gcd else 0.0
        on_gcd = same = None
        for j in order[pos + 1:]:
            other = spells.get(casts[j][1])
            if other is None or casts[j][0] < when:
                continue
            if on_gcd is None and gcd and other.gcd:
                on_gcd = casts[j][0] - gcd
            if same is None and (other.family or casts[j][1]) == family:
                same = casts[j][0] - spell.cooldown
            if same is not None and (on_gcd is not None or not gcd):
                break
        latest[k] = max(when, min(x for x in (on_gcd, same, float(end)) if x is not None))
    return [(when, name, target, last, when) for (when, name, target), last in zip(casts, latest)]


class PullInit(PullState):
    """The setup half of Pull: __init__ calls these in order."""

    def _init_streams(self, seed):
        """Random streams, one per kind of roll."""
        setup, encounter = self.setup, self.enc
        # Separate streams, so that two ways of playing one seed meet the same enemy rolls and the same movement:
        # one per enemy for its swings and what they proc, one per enemy for whether it stands behind you at a
        # swing, one for your attacks, one for timing (movement and the enemies' first swings).
        self.rng_mob = [random_stream(seed, "mob", i) for i in range(len(encounter.mobs))]
        self.rng_behind = [random_stream(seed, "behind", i) for i in range(len(encounter.mobs))]
        self.runners = {i for i, m in enumerate(encounter.mobs)
                        if m.name in FLEE_RATES and m.hp and m.leave is None and not m.boss
                        and random_stream(seed, "flee", i).random() < FLEE_RATES[m.name]}
        # One for each kind of attack, and one per enemy for Consecration: a change that adds, drops or moves one cast
        # then leaves the rolls of every other attack as they were.
        self.rng_white, self.rng_seal_hit, self.rng_judge, self.rng_strike, self.rng_hammer, self.rng_justice = (
            random_stream(seed, name) for name in ("white", "seal hit", "judge", "strike", "hammer", "justice"))
        self.rng_ground = [random_stream(seed, "ground", i) for i in range(len(encounter.mobs))]
        self.rng_extra = random_stream(seed, "extra attack")
        self.rng_env = random_stream(seed, "env")
        # Its own stream: a character with the racial meets the same swing and spell rolls as one without.
        self.rng_grave = random_stream(seed, "grave")
        self.spells = setup.spells
        if EXORCISM in self.spells:
            self.rng_exorcism = random_stream(seed, "exorcism")
        if HOLY_SHOCK in self.spells:
            self.rng_shock = random_stream(seed, "shock")
        if HOLY_WRATH in self.spells:
            self.rng_wrath = random_stream(seed, "holy_wrath")
        # Its own stream, so that a heal cast in one way of playing leaves your attack rolls as they were.
        self.rng_heal = random_stream(seed, "heal")
        # Its own stream: Wisdom's returns leave your attack rolls as they were in a way of playing without it.
        self.rng_wisdom = random_stream(seed, "wisdom")
        # Its own stream for Seal of Light, Judgement of Light and Seal of Justice rolls.
        self.rng_seal = random_stream(seed, "seal")
        # Its own stream for talent rolls (Sanctified Judgement), so a build without them keeps every other roll.
        self.rng_talent = random_stream(seed, "talent")
        # Its own stream: worn item procs leave every other roll as it was without them.
        self.item_procs = setup.item_procs
        self.item_reductions = None
        if self.item_procs:
            self.rng_items = random_stream(seed, "items")
            self.item_ready = [0.0] * len(self.item_procs)
        # Its own stream: a summoned guardian's rolls leave every other roll as it was without it.
        self.summons = []
        if any(p.guardian for p in self.item_procs):
            self.rng_guardian = random_stream(seed, "guardian")
        # Its own stream: a group member's Thorns leaves every other roll as it was without it.
        self.thorns = self.enc.thorns
        if self.thorns:
            self.rng_thorns = random_stream(seed, "thorns")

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
        if setup.recorded_block_value is not None:
            self.block_value = setup.recorded_block_value
        self.ret_on = bool(a["RET"])
        swap = setup.aura_swap
        self.swap_due = swap[0] if swap else math.inf
        self.aura_swapped_at = None
        can_retaliate = self.ret_on or setup.ret_changes or (swap and swap[1])
        self.melee_specials = dict(encounter.melee_specials) if can_retaliate and encounter.melee_specials else None
        if self.melee_specials:
            # Additional aura rolls must not change the swing rolls in paired trials.
            self.rng_special_ret = random_stream(seed, "special_ret")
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
        self.group_at: list[float | None] = [None] * n     # the time _group last brought each enemy up to
        self.hp_t = [0.0] * n
        self.rate = [0.0] * n                # group damage per second on it now
        self.ver = [0] * n
        self.swing_at = [math.inf] * n
        # The end of a stun or a fear on each enemy: it acts again then.
        self.stunned_until = ([0.0] * n if JUSTICE in setup.spells or TURN in setup.spells
                              or REPENTANCE in setup.spells or HOLY_WRATH in setup.spells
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
        # Whether anyone else's threat is known, so that seconds above yours are counted (_group_risk).
        self.tracks_risk = (encounter.top_threat_share > 0 or encounter.rival_tps > 0
                            or any(m.rival is not None for m in mobs))
        self.crus_end = [0.0] * n
        self.wis_end = [m.wisdom_left for m in mobs]   # end of your Judgement of Wisdom on each enemy
        self.light_end = [0.0] * n                      # end of your Judgement of Light on each enemy
        # Item effects that gear trials price (gear_trials.item_rates); all are 0 on a plain sheet.
        # ENEMY_ARMOR: armor your items take off each enemy (negative). INC_PCT: change to all damage you take, %.
        # MOVE_BONUS: run speed over the recorded speed from the item, % (event_weights._as_measured converts
        # worn-speed points). EXTRA_ATTACK: extra melee attacks per swing.
        armor = a.get("ENEMY_ARMOR", 0.0)
        self.armor_out = [physical_share(max(0.0, (m.armor or 0) + armor), self.level) for m in mobs]
        self.incoming_pct = 1 + a.get("INC_PCT", 0.0) / 100
        self.move_time = 100 / (100 + a.get("MOVE_BONUS", 0.0))
        self.extra_attack = a.get("EXTRA_ATTACK", 0.0)
        # ITEM_HEAL: healing per second to you, gross, applied to missing health as time passes (what full health
        # can't take is lost). ITEM_ABSORB: damage per second that items take off the hits that reach you, banked
        # as time passes and spent on the next hit. ITEM_POOL: health per pull from use effects, banked at the
        # pull's start: a use effect is spent when needed, so none of it is lost to full health.
        self.item_heal = a.get("ITEM_HEAL", 0.0)
        self.item_absorb = a.get("ITEM_ABSORB", 0.0)
        self.item_bank = a.get("ITEM_POOL", 0.0)
        # Cursed Murloc Eyes worn: CURSED_EYE is the Shadow damage each eligible hit adds (pull_attacks.EYE_SOURCES),
        # 2 a hit and 8 on Murlocs (item_lines.EYE_LINE); event_weights prices a profile's share of Murloc hits.
        self.cursed_eye = a.get("CURSED_EYE", 0.0)
        self.tables = [setup.table(m.level) for m in mobs]
        self._set_fury(setup.righteous_fury)
        self.engaged = 0
        self.focus = None
        self.group_from = math.inf
        self.other_rate = 0.0                # non-swing damage per second from the engaged enemies
        # The buff-independent CONST_DPS is Touch of the Grave's average (config const_dps): a setup that rolls
        # the drain leaves it out.
        self.const_dps = 0.0 if setup.grave_chance else a["CONST_DPS"]
        # Steady item damage per second, only in gear trials that price those effect channels
        # (gear_trials.ITEM_RATES): physical damage meets the enemy's armor, magic damage makes physical threat.
        self.item_dps = tuple(a.get(key, 0.0) for key in ITEM_RATE_KEYS)
        self.item_rate = [0.0] * len(mobs)   # enemy health per second from steady item damage (_set_rates)

    def _init_start(self, start):
        """Your state when the pull opens: mana, cooldowns, seal, buffs and absorbs from start."""
        setup = self.setup
        self.mana = min(start.mana + start.item_mana, self.max_mana)
        self.paid = 0.0
        self.last_spend = -start.since_spend if start.since_spend is not None else -math.inf
        self.gcd_ready = start.gcd_left
        if self.item_procs:
            self.item_ready = [max(0.0, start.item_cooldowns.get(p.name, 0.0)) for p in self.item_procs]
        self.ready = {}
        for name, left in start.cooldowns.items():
            key = (self.spells[name].family or name) if name in self.spells else name
            self.ready[key] = max(self.ready.get(key, 0.0), left)
        self.wrath_before = start.holy_wrath_before
        self.seal = start.seal
        self.seal_lock = False               # set by a policy that keeps the current seal (Priority.wants)
        self.seal_end = (start.seal_left if start.seal_left is not None else setup.seal_seconds) if start.seal else 0.0
        self.spell_block_end = start.spell_block_left if setup.shieldsworn else 0.
        self.shield_end = start.shield_left
        self.shield_charges = ((start.shield_charges if start.shield_charges is not None else setup.shield_charges)
                               if start.shield_left > 0 else 0)
        self.ground_ticks = 0
        self.ground_spell = start.ground_spell
        self.ground_ver = 0
        if start.ground_left > 0:
            ticks = min(setup.ground_ticks, int((start.ground_left + 1e-6) / setup.ground_interval) + 1)
            self.ground_ticks = ticks
            self.schedule(max(0.0, start.ground_left - (ticks - 1) * setup.ground_interval), EV_TICK, self.ground_ver)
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
        encounter = self.enc
        self.dmg = dict.fromkeys(SOURCES, 0.0)
        self.thr = dict.fromkeys(SOURCES, 0.0)
        self.taken = dict(melee=0.0, other=0.0, absorbed=0.0, bulwark=0.0, blocked=0.0, raw=0.0)
        if encounter.priest_shields:
            self.taken["priest"] = 0.0
        self.counts = dict(swings_in=0, behind=0, pushback=0.0, miss=0, dodge=0, parry=0, block=0, block_logged=0,
                           crit=0, crush=0, hit=0, swings_out=0, out_miss=0, out_dodge=0,
                           out_parry=0, out_glance=0, out_crit=0, out_hit=0,
                           extra_attacks=0, item_extra_attacks=0, reckoning=0, redoubt=0, shield_blocks=0, refunds=0,
                           strike_refunds=0, seal_hits=0,
                           ground_hits=0, judgements=0, strikes=0, hammers=0, hammer_lost=0, grave=0,
                           cast_swings=0, stuns=0, seal_stuns=0, turns=0, immune=0, heals_cast=0, dispelled=0,
                           item_procs=0, spell_blocks=0, spell_attempts=0)
        self.by_mob = [dict(swings=0, miss=0, dodge=0, parry=0, block=0, crit=0, crush=0, taken=0.0, raw=0.0)
                       for _ in self.mobs]
        self.casts = []
        self.crusader_cast = False  # Seal of the Crusader opens a pull once (Priority.wants)
        self.has_boss = any(m.boss for m in self.enc.mobs)
        self.issues = []
        self.mana_min = self.mana
        self.wisdom_overflow = 0.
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
        self._init_health(start, seed)

    def _init_health(self, start, seed):
        setup, encounter = self.setup, self.enc
        c = setup.char
        opening = opening_ogre_health(setup.ogre)
        self.max_hp = c["HP"] + opening if opening else c["HP"]
        self.hp_shift = c["HP"] - setup.hp_base if setup.hp_base else 0.0
        tracked = (start.health is not None or encounter.heal_per_second is not None or encounter.healer is not None
                   or bool(encounter.self_heals or encounter.party_heals) or setup.resolve is not None)
        # Opening Ogre stacks keep the starting health's fraction of the maximum, as a gain does (_set_max_health).
        self.health = self._opening_health(start.health, c["HP"]) if tracked else None
        self.health_min = self.health
        # A changing maximum needs the share tracked as it goes: recorded changes, or Ogre stacks in a priced trial.
        changing = setup.hp_changes or (setup.ogre and setup.ogre.health)
        self.lowest_share = self.health / self.max_hp if self.health is not None and changing else None
        self.died_at = None
        self.healing = dict(grave=0.0, grave_over=0.0)
        if setup.item_procs:
            self.healing.update(item=0.0, item_over=0.0)
        self.ogre = OgreState(setup.ogre) if setup.ogre else None
        if setup.resolve:
            # Keep offensive, defensive and healer draws paired when the set is removed.
            self.rng_resolve = random_stream(seed, "resolve")
            self.resolve_ready = 0.0
            self.healing.update(resolve=0.0, resolve_over=0.0, resolve_procs=0)
        if encounter.self_heals:
            self.healing.update(self=0.0, self_over=0.0)
        # Its own stream, so that two ways of playing one seed meet the same healer decisions.
        self.healer = (HealerState(encounter.healer, c["HP"], random_stream(seed, "healer"),
                                   attacked=self._healer_attacked(encounter.healer, seed))
                       if encounter.healer is not None else None)
        if self.healer and self.max_hp != c["HP"]:
            # Opening Ogre stacks move the healer's thresholds; its heal size stays at the sheet's health, as for a
            # stack gained during the pull (_set_max_health).
            self.healer.max_hp = self.max_hp
        if self.healer:
            self.healing.update(healer=0.0, healer_over=0.0, hot=0.0, hot_over=0.0, healer_mana=0.0,
                                healer_casts=0.0)

    def _opening_health(self, recorded, sheet_hp):
        """Health at the start: the recorded health capped at the sheet's, or full, keeping its fraction of a maximum
        that opening Ogre stacks raised."""
        health = sheet_hp if recorded is None else min(sheet_hp, recorded)
        return health * self.max_hp / sheet_hp if self.max_hp != sheet_hp else health

    def _healer_attacked(self, healer, seed):
        """Whether enemies attack the healer in this run: as recorded, or drawn by the number of enemies."""
        encounter = self.enc
        if encounter.healer_attacked is not None:
            return encounter.healer_attacked
        chance = attacked_chance(healer, len(encounter.mobs))
        return chance > 0 and random_stream(seed, "healer attacked").random() < chance

    def _queue_events(self, casts, seed):
        """Push the recorded and scheduled events of the pull. Events at the same second run in the order they
        are pushed, so the order of these steps matters."""
        encounter = self.enc
        self._queue_state_changes()
        self._plan_movement()
        self._queue_mobs()
        if self.wrath_before:
            # After the first arrivals, which were pushed before it: the enemies there as the pull opens are the pack
            # the cast pulled.
            self.schedule(min((m.arrive for m in self.mobs), default=0.0), EV_WAKE, "wrath before")
        for when, amount in encounter.mana_events:
            self.schedule(when, EV_MANA, amount)
        if self.healer:
            # A pull that opens with health missing gets a look from the healer before the first hit.
            self.schedule(0.0, EV_HEALER, ("free", 0.0))
        for when, name, target, *afford in casts:
            self.schedule(when, EV_CAST, (name, target, *afford))
        self._queue_unattributed_damage()
        self._queue_party_heals()
        self._queue_specials(seed)
        for hit in encounter.extra_hits:
            when, amount = hit if isinstance(hit, tuple) else (hit, 0.0)
            self.schedule(when, EV_EXTRA, amount)
        self._queue_policy_wakes()
        self._queue_recorded_attacks(seed)
        self.schedule(encounter.max_seconds, EV_END, 0)

    def _affordable(self, when, arg):
        """Whether a replayed cast goes now. A cast from afford_casts (name, target, latest second, recorded second)
        that the mana can't pay for is looked at again when regeneration pays for it, every AFFORD_STEP seconds
        before that (a recorded gain or a refund may pay sooner), and at its latest second, after which it is
        skipped. A Judgement with no active seal (its seal was delayed or skipped for mana) waits the same way for a
        seal: in game it can't be cast without one. One that waited is listed as delayed. The same 0.5 mana slack as
        _forced_issues."""
        if len(arg) == 2:
            return True
        name, _target, latest, recorded = arg
        spell = self.spells.get(name)
        judged = spell is not None and name in JUDGEMENTS
        if judged and not (self.seal is not None and self.seal_end > when + 1e-9):
            wait, why = AFFORD_STEP, "skipped: no active seal"
        elif spell is None or spell.cost <= 0 or spell.lay_on_hands or self.mana + 0.5 >= spell.cost:
            if when > recorded + 1e-9:
                self.issues.append((when, name, f"delayed {when - recorded:.2f} s for mana or a seal" if judged
                                    else f"delayed {when - recorded:.2f} s for mana"))
            return True
        else:
            wait, why = self._mana_delay(spell.cost), f"skipped: {spell.cost - self.mana:.0f} mana missing"
        later = min(when + wait, when + AFFORD_STEP, latest)
        if later > when + 1e-9 and later < self.enc.max_seconds:
            self.schedule(later, EV_CAST, arg)
        else:
            self.issues.append((when, name, why))
        return False

    def _queue_state_changes(self):
        """Recorded changes of your state. A stretch without melee that starts with the pull has to be in force
        before the first enemy arrives. A replay treats the new aura state as effective for hits at the same
        timestamp (assumption)."""
        setup = self.setup
        for when, pool, end in self.enc.priest_shields:
            self.schedule(when, EV_PRIEST_SHIELD, (pool, end))
        for when, active in setup.ret_changes:
            self.schedule(when, EV_RET_CHANGE, active)
        if setup.aura_swap:
            self.schedule(setup.aura_swap[0], EV_WAKE, "aura")
        for when, active in setup.fury_changes:
            self.schedule(when, EV_FURY_CHANGE, active)
        for when, maximum in setup.hp_changes:
            self.schedule(when, EV_MAX_HEALTH, maximum)

    def _queue_mobs(self):
        """Each enemy's arrival and departure, then its recorded target changes and heals."""
        mobs = self.mobs
        for i, m in enumerate(mobs):
            self.schedule(m.arrive, EV_ARRIVE, i)
            if m.leave is not None:
                self.schedule(max(m.leave, m.arrive), EV_LEAVE, i)
        for i, m in enumerate(mobs):
            if m.focus_at is not None:
                self.schedule(m.focus_at, EV_TARGET, i)
            for when in m.retarget:
                self.schedule(when, EV_TARGET, i)
            for when, amount, source in m.heals:
                self.schedule(when, EV_HEAL, (i, amount, source))

    def _queue_unattributed_damage(self):
        """Hits on you with no recorded attacker, dispellable ticks and your recorded self-heals."""
        encounter = self.enc
        for when, amount in encounter.other_hits:
            self.schedule(when, EV_OTHER, (None, amount))
        self.dispelled = set()
        for k, (_, ticks) in enumerate(encounter.dispellable):
            for when, amount in ticks:
                self.schedule(when, EV_OTHER, (None, amount, k))
        for when, amount in encounter.self_heals:
            self.schedule(when, EV_SELF_HEAL, amount)

    def _queue_party_heals(self):
        encounter = self.enc
        if not encounter.party_heals:
            return
        if self.healer or encounter.heal_per_second:
            raise ValueError("Recorded party heals cannot be combined with modeled healing")
        self.healing.update(party=0.0, party_over=0.0)
        for when, amount in encounter.party_heals:
            self.schedule(when, EV_HEALER, ("party", amount))

    def _queue_specials(self, seed):
        """Recorded blocks of special attacks, Redoubt chances on them and contacts that feed Ogre Dominance."""
        encounter, t = self.enc, self.setup.talents
        if self.setup.resolve:
            for when in encounter.special_blocks:
                self.schedule(when, EV_SPECIAL_BLOCK, None)
        if encounter.block_responses:
            # Keep the swing rolls paired when validation includes a recorded special.
            self.rng_special_block = random_stream(seed, "special_block")
            self.rng_special_reckoning = random_stream(seed, "special_reckoning")
            for when, i, spike in encounter.block_responses:
                self.schedule(when, EV_SPECIAL_BLOCK, (i, spike))
        if encounter.redoubt_attempts and t["REDOUBT"] > 0:
            # As on a regular swing, consume a charge before refreshing the aura.
            special_roll = random_stream(seed, "special_roll")
            for when, i, landed in encounter.redoubt_attempts:
                if special_roll.random() < REDOUBT_CHANCE and (landed or t.get("REDOUBT_ANY_SWING", True)):
                    self.schedule(when, EV_SPECIAL_REDOUBT, i)
        if self.ogre:
            for when in encounter.special_contacts:
                self.schedule(when, EV_SPECIAL_CONTACT, 0)

    def _queue_policy_wakes(self):
        """Wake the policy when a cooldown or prepaid seal ends between two swings, and at its own times."""
        policy, limit = self.policy, self.enc.max_seconds
        if isinstance(policy, Priority):
            for when in (self.gcd_ready, self.shield_end, self.forbearance_end,
                         self.seal_end - policy.refresh_window, *self.ready.values()):
                if 0 < when < limit:
                    self.schedule(when, EV_WAKE, "initial")
        for when in getattr(policy, "not_before", {}).values():
            if 0 < when < limit:
                self.schedule(when, EV_WAKE, "policy")

    def _queue_recorded_attacks(self, seed):
        """The enemies' recorded spell hits, other hits and swings. The last logged exchange defines the pull
        length, so these go in before the end marker and a hit at exactly that time still counts."""
        for i, m in enumerate(self.mobs):
            if m.magic_hits:
                # Pair spell rolls by attacker and cast, even when a different order delays or skips a hit.
                roll = random_stream(seed, "spell_block", i).random
                for when, amount in m.magic_hits:
                    self.schedule(when, EV_MAGIC, (i, amount, (roll(), roll(), roll())))
            for when, amount in m.other_hits:
                self.schedule(when, EV_OTHER, (i, amount))
            if self.ogre:
                for when in m.contacts:
                    self.schedule(when, EV_SPECIAL_CONTACT, (i,))
            for when in m.swing_times or ():
                self.schedule(when, EV_MOB_SWING, (i, -1))


    # ----- setup helpers -----


def opening_ogre_health(ogre):
    """Maximum health that the Ogre Dominance stacks a priced trial opens with add: its sheet lacks them
    (OgreState.counted). Replays (no health per stack) and stacks older than the duration add none."""
    if not ogre or not ogre.health or not ogre.stacks or ogre.age >= ogre.duration:
        return 0.0
    return ogre.health * ogre.stacks
