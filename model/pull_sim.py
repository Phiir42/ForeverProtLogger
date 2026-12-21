"""Event simulation of whole pulls for a Protection Paladin.

One run plays one pull as timed events: each enemy's swings, your white swings, casts, Consecration ticks, procs,
absorbs and mana changes. Every outcome is rolled from the hit tables and per-hit values of ability_formulas.py and
the character export, so one run is one possible pull and many runs give the spread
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
from collections.abc import Callable, Iterable
import heapq
from bisect import bisect_left, bisect_right
import math
from typing import cast

from model.pull_attacks import YourAttacks
from model.pull_guardian import Guardians
from model.pull_events import (
    EV_ARRIVE, EV_LEAVE, EV_DIE, EV_MOB_SWING, EV_SWING, EV_TICK, EV_WAKE, EV_CAST, EV_MANA, EV_MOVE, EV_EXTRA,
    EV_OTHER, EV_END, EV_HEAL, EV_TARGET, EV_FINISH, EV_HEALER, EV_FURY_CHANGE, EV_SELF_HEAL, EV_MAX_HEALTH,
    EV_SPECIAL_BLOCK, EV_SPECIAL_CONTACT, EV_PRIEST_SHIELD, EV_SPECIAL_REDOUBT, EV_MAGIC, EV_RET_CHANGE,
    EV_OGRE_EXPIRE, EV_GUARDIAN,
)
from model.pull_incoming import EnemyActions
from model.pull_init import FLEE_HEALTH, PullInit, afford_casts
from model.pull_rules import (
    AURA_GCD, CRUSADER, STRIKE, SHIELD, GROUND, HAMMER, JUSTICE, EXORCISM, SEALS, JUDGEMENTS, IMMUNITY,
    FORBEARANCE_SPELLS,
    BULWARK, BULWARK_SECONDS, FIVE_SECONDS, SPIRIT_LEAD, HAMMER_HEALTH, EPS, JUSTICE_MISS, JUSTICE_HALF, TURN,
    WISDOM_JUDGED_CHANCE, threat_multipliers, Result, Priority, WISDOM as WISDOM, REPENTANCE, HOLY_SHOCK, HOLY_WRATH,
)
# Reports and tests read these through pull_sim, the simulator's interface.
from model.pull_rules import (
    FURY as FURY, EXORCISM_COEFFICIENT as EXORCISM_COEFFICIENT, HOLY_WRATH_COEFFICIENT as HOLY_WRATH_COEFFICIENT,
    HAMMER_COEFFICIENT as HAMMER_COEFFICIENT, HOLY_WRATH_CAST as HOLY_WRATH_CAST, LAY_ON_HANDS as LAY_ON_HANDS,
    HOLY_LIGHT as HOLY_LIGHT, FLASH as FLASH, HIT_SPREAD as HIT_SPREAD, GRAVE_HEAL_EXPONENT as GRAVE_HEAL_EXPONENT,
    DUAL_WIELD_MISS as DUAL_WIELD_MISS, WISDOM_SEAL_CHANCE as WISDOM_SEAL_CHANCE, WISDOM_JOF_CHANCE as
    WISDOM_JOF_CHANCE, WISDOM_JOF_RETURNS as WISDOM_JOF_RETURNS, WISDOM_JUDGED_SECONDS as WISDOM_JUDGED_SECONDS, LIGHT
    as LIGHT, LIGHT_SEAL_CHANCE as LIGHT_SEAL_CHANCE, LIGHT_JUDGED_CHANCE as LIGHT_JUDGED_CHANCE, JUSTICE_SEAL_PPM as
    JUSTICE_SEAL_PPM, Emergency as Emergency, DIVINE_PROTECTION as DIVINE_PROTECTION, DIVINE_SHIELD as DIVINE_SHIELD,
    PROTECTION as PROTECTION, REACTION as REACTION, JUDGE as JUDGE, SWIFT as SWIFT, GRAVE as GRAVE, LF_SHARE as
    LF_SHARE, FORBEARANCE_SECONDS as FORBEARANCE_SECONDS, BULWARK_CD as BULWARK_CD, GRAVE_CHANCE as GRAVE_CHANCE,
    HOT_TICKS as HOT_TICKS, HOT_EVERY as HOT_EVERY, HEALER_GCD as HEALER_GCD, MEND_DELAY as MEND_DELAY, Spell as Spell,
    Resolve as Resolve, Ogre as Ogre, Setup as Setup, PartyDamage as PartyDamage, Mob as Mob, Healer as Healer,
    draw_quantile as draw_quantile, Encounter as Encounter, Start as Start, fixed_table as fixed_table, band_behind as
    band_behind, pull_behind as pull_behind, formula_table as formula_table, swings_lost as swings_lost, move_share_for
    as move_share_for, item_procs as item_procs, run_stats as run_stats, summarize as summarize, COMMAND as COMMAND,
    COMMAND_PPM as COMMAND_PPM, REDOUBT_BLOCKS as REDOUBT_BLOCKS, JUSTICE_SEAL as JUSTICE_SEAL, SOURCES as SOURCES,
    gcd_scale as gcd_scale, OgreState as OgreState, HealerState as HealerState, ITEM_RATE_KEYS as ITEM_RATE_KEYS,
)


class Pull(PullInit, YourAttacks, EnemyActions, Guardians):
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

    def _external_mana(self, amount):
        """Recorded drains and gains count only the mana actually lost or restored."""
        before = self.mana
        self.mana = min(self.max_mana, max(0.0, self.mana + amount))
        self.mana_gained["events"] += self.mana - before

    def _set_fury(self, active):
        # THREAT_PCT: an item effect on all your threat, in percent.
        threat = 1 + self.a.get("THREAT_PCT", 0.0) / 100
        self.mult = {k: v * threat for k, v in threat_multipliers(self.setup, active).items()}
        self.taken_mult = 1 - (self.t["IMP_RF"] if active else 0.0)
        self.creed = self.setup.iron_creed if active else 0.0
        self.incoming = [self._incoming_table(m) for m in self.enc.mobs]

    def _plan_movement(self):
        enc = self.enc
        for start, end in enc.no_melee:
            if end > start:
                self.schedule(start, EV_MOVE, 1)
                end = start + (end - start) * self.move_time
                if end < enc.max_seconds:        # a stretch that runs to the end of the pull never ends
                    self.schedule(end, EV_MOVE, -1)
        if enc.move_share <= 0 or enc.no_melee:
            return
        share = min(enc.move_share, 0.9)
        # Stretches of mean move_seconds, separated by exponential gaps, cover move_share of the time on average.
        gap = enc.move_seconds * (1 - share) / share
        first = min((m.arrive for m in self.mobs), default=0.0)
        t = first + self.rng_env.expovariate(1 / gap)
        while t < enc.max_seconds:
            # A faster run speed (MOVE_BONUS, percent over normal from an item) covers the same ground in less time.
            # The stretches start where they would at normal speed.
            length = self.rng_env.expovariate(1 / enc.move_seconds)
            self.schedule(t, EV_MOVE, 1)
            self.schedule(t + length * self.move_time, EV_MOVE, -1)
            t += length + self.rng_env.expovariate(1 / gap)

    def schedule(self, when, kind, arg):
        self.seq += 1
        heapq.heappush(self.heap, (when, self.seq, kind, arg))

    def wake_at(self, when):
        """Call the policy again at `when` (inside the pull)."""
        if self.now < when < self.enc.max_seconds:
            self.schedule(when, EV_WAKE, "policy")

    # ----- state the policy reads -----
    def crusader_on_target(self):
        f = self.focus
        return f is not None and self.crus_end[f] > self.now + EPS

    def crusader_target(self):
        """Whether your target takes Seal of the Crusader's opener: the boss in a pull with one, else any target."""
        f = self.focus
        return f is not None and (not self.has_boss or self.enc.mobs[f].boss)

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
        if spell.gcd and (self.gcd_ready > now + EPS or now + EPS >= self.swap_due):
            return False
        if self.ready.get(spell.family or name, 0.0) > now + EPS:
            return False
        if name in FORBEARANCE_SPELLS and self.forbearance_end > now + EPS:
            return False
        if check_mana and self.mana + EPS < spell.cost:
            return False
        return self.target_allows(name, spell, now)

    def target_allows(self, name, spell, now):
        """Whether the target, your movement and the spell's own condition allow casting name now."""
        if name in JUDGEMENTS:
            return self.engaged > 0 and self.seal is not None and self.seal_end > now + EPS
        if name == STRIKE:
            return (self.focus is not None and not self.moving and now + EPS >= self.melee_from
                    and now + EPS >= self.no_attack_end)
        if spell.heal is not None:
            return not self.moving
        if name == HAMMER:
            return self.hammer_target() is not None
        return self._special_target(name, spell, now)

    def _special_target(self, name, spell, now):
        """Spell-specific range, creature type and control requirements."""
        if name == EXORCISM:
            return self._exorcism_target(self.focus, spell)
        if name == HOLY_WRATH:
            # The addon offers it when your target is Undead or Demon (RotationAdvice.lua), so the model does too.
            return (spell.holy_range is not None and not self.moving
                    and self._exorcism_target(self.focus, spell))
        if name == TURN:
            return spell.flee_seconds is not None and not self.moving and self.turn_target() is not None
        if name == HOLY_SHOCK:
            return spell.holy_range is not None and self.focus is not None and self.state[self.focus] == 1
        if name == REPENTANCE:
            return spell.flee_seconds is not None and self.turn_target(("Humanoid",)) is not None
        if name == JUSTICE:
            stuns = cast(list[float], self.stunned_until)
            # The comparison assumes the focus is within the tooltip's ten yards at melee range.
            return (spell.stun_seconds is not None and self.focus is not None and not self.moving
                    and now + EPS >= self.melee_from and stuns[self.focus] <= now + EPS)
        return True

    def fleeing_at_low_health(self, i: int) -> bool:
        """Assume a runner resumes attacking if healed above the threshold."""
        if i not in self.runners or self.state[i] != 1:
            return False
        self._group(i, self.now)
        hp, maximum = self.hp[i], self.mobs[i].hp
        assert hp is not None and maximum is not None
        return 0 < hp <= FLEE_HEALTH * maximum

    def fleeing(self, i):
        return i == self.turned and cast(list[float], self.stunned_until)[i] > self.now + EPS

    def turn_target(self, types=None):
        """The engaged enemy of these creature types (default: Setup.turn_types, Turn Undead's) other than your
        target that hits hardest, when none is fleeing already. Which enemy you turn is your choice; the model
        assumes the most dangerous one. Repentance asks for Humanoids and holds one enemy at a time."""
        # Turn Undead and Repentance both allocate control timers in _init_enemies.
        stuns = cast(list[float], self.stunned_until)
        if types is None:
            types = self.setup.turn_types
            if self.turned is not None and self.fleeing(self.turned):
                return None
        elif self.repented is not None and stuns[self.repented] > self.now + EPS:
            return None
        best = None
        for i in range(self.n):
            m = self.mobs[i]
            if (self.state[i] == 1 and i != self.focus and m.creature_type in types
                    and stuns[i] <= self.now + EPS and (best is None or m.swing > self.mobs[best].swing)):
                best = i
        return best

    def hammer_target(self) -> int | None:
        """Your target when Hammer of Wrath can go on it: health tracked and at or below 20%. The addon reads
        the spell's usable flag, which answers for the current target only, so an order never sends it at
        another enemy."""
        i = self.focus
        if i is None or self.state[i] != 1 or self.hp[i] is None or self.mobs[i].leave is not None:
            return None
        self._group(i, self.now)
        hp, maximum = self.hp[i], self.mobs[i].hp
        assert hp is not None and maximum is not None
        return i if 0 < hp <= HAMMER_HEALTH * maximum else None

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
            self.schedule(when, EV_WAKE, "mana")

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
        if self.item_absorb:
            self.item_bank += self.item_absorb * dt
        if self.item_heal and self.health is not None and self.died_at is None:
            # Steady healing with no damage between two events: capping at the end of a step is the same as
            # capping at each instant, so where the clock stops doesn't change the result.
            gained = min(self.max_hp - self.health, self.item_heal * dt)
            self.health += gained
            self.healing["item_steady"] = self.healing.get("item_steady", 0.0) + gained
        if not self.engaged:
            return
        self.engaged_seconds += dt
        self.enemy_seconds += self.engaged * dt
        if self.other_rate:
            self._continuous_damage(now, to)
            if self.over:
                return
        if self.enc.top_threat_share > 0 or self.enc.rival_tps > 0 or self.has_rival:
            self._group_risk(now, to)
        f = self.focus
        if f is not None and self.const_dps:
            self._deal(f, self.const_dps * dt, "other", now + dt / 2)
        if f is not None and self.item_rate[f]:
            self._group(f, to)

    def _item_rates(self, i):
        """(enemy health, your threat) per second from steady item damage on enemy i: physical through its armor,
        magic with physical threat, as the gear model counts them, and a summoned guardian's with no threat of yours.
        Damage-reducing immunity windows don't apply."""
        physical, holy, magic, guardian = self.item_dps
        plain = physical * self.armor_out[i] + magic
        return plain + holy + guardian, plain * self.mult["item"] + holy * self.mult["item_holy"]

    def _item_damage(self, i, start, end):
        """Steady item damage on enemy i over [start, end], credited like its group damage in _group: it adds up
        the same however events split the time, and _schedule_death includes it in the enemy's time of death."""
        physical, holy, magic, guardian = self.item_dps
        dt = end - start
        for amount, source in (((physical * self.armor_out[i] + magic) * dt, "item"), (holy * dt, "item_holy"),
                               (guardian * dt, "guardian")):
            if amount:
                threat = amount * self.mult[source]
                self.dmg[source] += amount
                self.thr[source] += threat
                self.threat[i] += threat
                self.early += threat * (start + end) / 2
        if self.hp[i] is not None:
            self.hp[i] -= self.item_rate[i] * dt

    def _continuous_damage(self, now, to):
        # Split continuous damage at expiry. Discrete events at the expiry itself see no shield.
        cuts = sorted({end for end in (self.lf_end, self.priest_end, self.bulwark_end) if now < end < to})
        left = now
        for right in [*cuts, to]:
            self._take(self._absorb(self.other_rate * (right - left), left, discrete=False), "other", right)
            if self.over:
                return
            left = right

    def _group_risk(self, now, to):
        """Count enemy seconds above the melee aggro threshold between two events. Your threat there rises only with
        steady item damage, at its rate; the group's follows its recorded steps and its linear rates exactly, so the
        count does not depend on where unrelated events split the time."""
        share = self.enc.top_threat_share
        for i in range(self.n):
            if self.state[i] == 1:
                self._group(i, now)
                self.at_risk += self._seconds_above(i, now, to, share)
                self._group(i, to)

    def _seconds_above(self, i, now, to, share):
        """Seconds in [now, to) that enemy i's group threat (top member plus recorded rival) exceeds 110% of yours."""
        mob = self.mobs[i]
        party, rival = mob.party, mob.rival
        p0 = party.delivered(now) if party else 0.0
        r0 = rival.delivered(now) if rival else 0.0
        start = self.group_threat[i] + r0 - 1.1 * self.threat[i]
        # Your threat grows only with steady item damage on this enemy; the group's terms only grow.
        mine = 1.1 * self._item_rates(i)[1] if self.item_rate[i] else 0.0
        steady = self.enc.rival_tps + self.rate[i] * share - mine
        # With your threat constant the excess never falls: none at the end means none in the interval, and some
        # at the start means all of it.
        if not mine and start > 0:
            return to - now
        if not mine and (start + share * ((party.delivered(to) if party else 0.0) - p0)
                         + ((rival.delivered(to) if rival else 0.0) - r0) + steady * (to - now)) <= 0:
            return 0.0
        knots = {to}
        for curve in (party, rival):
            if curve:
                # The recorded steps inside (now, to): times are sorted, so cut the slice rather than scan them all.
                knots.update(curve.times[bisect_right(curve.times, now):bisect_left(curve.times, to)])
                if now < curve.end < to:
                    knots.add(curve.end)
        seconds, a = 0.0, now
        for b in sorted(knots):
            excess = (start + share * ((party.delivered(a) if party else 0.0) - p0)
                      + ((rival.delivered(a) if rival else 0.0) - r0) + steady * (a - now))
            slope = (steady + (share * party.tail_dps if party and a >= party.end else 0.0)
                     + (rival.tail_dps if rival and a >= rival.end else 0.0))
            if excess > 0:
                seconds += b - a if slope >= 0 else min(b - a, excess / -slope)
            elif slope > 0:
                seconds += max(0.0, b - a + excess / slope)
            a = b
        return seconds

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
            if self.item_rate[i]:
                self._item_damage(i, self.hp_t[i], to)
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
            self.item_rate[i] = self._item_rates(i)[0] if i == self.focus and self.item_dps else 0.0
            self._schedule_death(i)

    def _schedule_death(self, i):
        self.ver[i] += 1
        party = self.mobs[i].party
        if party:
            when = party.lethal_time(self.hp[i] + self.party_paid[i], self.now, self.item_rate[i])
            if math.isfinite(when):
                self.schedule(max(self.now, when), EV_DIE, (i, self.ver[i]))
        elif self.hp[i] is not None and self.mobs[i].leave is None and self.rate[i] + self.item_rate[i] > 0:
            rate = self.rate[i] + self.item_rate[i]
            self.schedule(self.now + max(0.0, self.hp[i]) / rate, EV_DIE, (i, self.ver[i]))

    # ----- cast results -----

    def _finish(self):
        """The end of a cast with a cast time. The cost is paid and the cooldown starts here. A cast whose
        target died meanwhile costs nothing and starts no cooldown (assumed from Classic; the logs have no
        such case). Your swing timer starts again at the end of the cast: after 41 Hammers the next white
        swing came 1.65 s or more after the success (the swing time), not earlier."""
        assert self.casting is not None
        name, i, _ = self.casting
        self.casting = None
        spell = self.spells[name]
        now = self.now
        if spell.heal is not None:
            self._pay(spell)
            self.counts["heals_cast"] += 1
            amount = self.rng_heal.uniform(*spell.heal)
            self._self_heal(name, amount)
        elif (self.state[i] == 1 if name != HOLY_WRATH else bool(self.holy_wrath_targets())):
            if spell.cost > 0:
                self.paid += min(spell.cost, self.mana)
                self.mana = max(0.0, self.mana - spell.cost)
                self.last_spend = now
                if self.mana < self.mana_min:
                    self.mana_min = self.mana
            if spell.cooldown > 0:
                family = spell.family or name
                self.ready[family] = now + spell.cooldown
                self.schedule(self.ready[family], EV_WAKE, family)
            if name == TURN:
                self._turn(i, spell)
            elif name == HOLY_WRATH:
                self._holy_wrath(spell)
            else:
                self._hammer(i)
        elif name == HAMMER:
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
                if name.startswith("Seal of "):
                    # A seal the model doesn't play (Seal of Righteousness) still replaces the active one, and a
                    # recorded Judgement after it goes out (_affordable); it deals nothing modeled.
                    self.seal, self.seal_end = name, now + self.setup.seal_seconds
            return False
        family = spell.family or name
        if forced:
            self._forced_issues(name, spell, family, now)
        elif not self.usable(name):
            return False
        if spell.cast_time > 0:
            return self._start_cast(name, spell, target, forced)
        self.casts.append((now, name))
        self._pay_instant(spell, family, now)
        self._apply(name, spell, family, target, now, forced)
        return True

    def _pay_instant(self, spell, family, now):
        """Spend the cast's mana, dispel, and start the global cooldown and the spell's own cooldown."""
        if spell.lay_on_hands:
            self.paid += self.mana
            self.mana = 0.0
            self.mana_min = 0.0
        else:
            self._pay(spell)
        if spell.dispel:
            self._dispel(now)
        if spell.gcd:
            self.gcd_ready = now + spell.global_cooldown(family, self.gcd_scale)
            self.schedule(self.gcd_ready, EV_WAKE, "gcd")
        cooldown = spell.cooldown
        if cooldown > 0:
            self.ready[family] = now + cooldown
            self.schedule(self.ready[family], EV_WAKE, family)

    def _apply(self, name, spell, family, target, now, forced):
        """The effect of an instant cast of name, already paid for."""
        if name in (EXORCISM, HOLY_SHOCK, REPENTANCE, JUSTICE):
            self._targeted(name, spell, target, now)
        elif name == BULWARK:
            self.bulwark_pool = self.max_hp
            self.bulwark_end = now + BULWARK_SECONDS
            self.forbearance_end = now + self.setup.forbearance_seconds
        elif name in IMMUNITY:
            self._immunity(name, now)
        elif spell.lay_on_hands:
            self._self_heal(name, self.max_hp)
            self.mana = min(self.max_mana, spell.mana_to_target)
            self.mana_gained["events"] += self.mana
        elif name in SEALS or name.startswith("Seal of "):
            # A seal the model gives no effect (Seal of Righteousness) still replaces the active one.
            self._set_seal(name, now)
        elif name in JUDGEMENTS:
            self._cast_judgement(name, target, now, forced)
        elif name == STRIKE:
            self._cast_strike(target, now)
        elif name == SHIELD:
            self.shield_end, self.shield_charges = now + self.setup.shield_seconds, self.setup.shield_charges
            self.schedule(self.shield_end, EV_WAKE, "shield")
        elif family == GROUND:
            self._lay_ground(name, now)

    def _targeted(self, name, spell, target, now):
        """Exorcism, Holy Shock, Repentance or Hammer of Justice on target, else on the spell's default enemy."""
        if name == REPENTANCE:
            if spell.flee_seconds:
                i = target if target is not None and self.state[target] == 1 else self.turn_target(("Humanoid",))
                if i is not None:
                    self._repent(i, spell)
            return
        i = self.focus if target is None else target
        if name == EXORCISM:
            if self._exorcism_target(i, spell):
                self._exorcism(i, spell)
            else:
                self.issues.append((now, name, "unverified target or damage"))
        elif i is None or self.state[i] != 1:
            return
        elif name == HOLY_SHOCK:
            if spell.holy_range is not None:
                self._holy_shock(i, spell)
        elif spell.stun_seconds and not self.mobs[i].stuns:
            self._justice(i, spell, now)

    def _cast_strike(self, target, now):
        """Holy Strike on target, else the melee target."""
        # All eight dodged or parried Holy Strikes in Alcaz still applied or refreshed the buff.
        if self.setup.shieldsworn:
            self.spell_block_end = now + self.setup.spell_block_seconds
        i = target if target is not None and self.state[target] == 1 else self._melee_target()
        if i is not None:
            self._strike(i)

    def _lay_ground(self, name, now):
        """Consecration: its Wisdom rolls at the cast, then its ticks."""
        if self.setup.wisdom_judged_mana:
            # One Judgement of Wisdom roll per judged enemy standing in it, at the cast.
            for i in range(self.n):
                if (self.state[i] == 1 and self.mobs[i].in_ground and self.wis_end[i] > now + EPS
                        and self.rng_wisdom.random() < WISDOM_JUDGED_CHANCE):
                    self._gain(self.setup.wisdom_judged_mana, "wisdom_judged")
        self.ground_ver += 1
        self.ground_ticks = self.setup.ground_ticks
        self.ground_spell = name
        self.schedule(now + self.setup.ground_interval, EV_TICK, self.ground_ver)
        self.schedule(now + self.setup.ground_ticks * self.setup.ground_interval + 1e-6, EV_WAKE, "ground")

    def _cast_judgement(self, name, target, now, forced):
        if self.seal is not None and self.seal_end > now + EPS:
            # In Alcaz 86 of 136 pack Fury Judgements matched focus, 46 matched minimum threat.
            i = target if target is not None and self.state[target] == 1 else self.focus
            seal = self.seal
            # Sanctified Judgement returns on Swift Judgement too: in the Sunken Temple log the 101 rank-2 returns
            # were 69% of 120 Judgements and 26 Swift Judgements (the talent's 66%), 84% of the Judgements alone.
            if i is not None and self._judge(i) and self.setup.judgement_return[0]:
                chance, share = self.setup.judgement_return
                if self.rng_talent.random() < chance and seal in self.spells:
                    self._gain(share * self.spells[seal].cost, "talent")
        elif forced:
            self.issues.append((now, name, "no active seal"))

    def _forced_issues(self, name, spell, family, now):
        """Record what a replayed cast of name breaks: Forbearance, the global cooldown, its cooldown or mana."""
        if name in FORBEARANCE_SPELLS and self.forbearance_end > now + EPS:
            self.issues.append((now, name, "Forbearance"))
        if spell.gcd and self.gcd_ready > now + 0.05:
            self.issues.append((now, name, "global cooldown"))
        if self.ready.get(family, 0.0) > now + 0.05:
            self.issues.append((now, name, "cooldown"))
        if self.mana + 0.5 < spell.cost:
            self.issues.append((now, name, f"{spell.cost - self.mana:.0f} mana short"))

    def _justice(self, i, spell, now):
        """Hammer of Justice on living enemy i without recorded stuns: it can miss or be halved."""
        rng = self.rng_out
        if rng.random() >= JUSTICE_MISS:
            seconds = spell.stun_seconds * (0.5 if rng.random() < JUSTICE_HALF else 1.0)
            assert self.stunned_until is not None
            self.stunned_until[i] = max(self.stunned_until[i], now + seconds)
            self.counts["stuns"] += 1

    def _immunity(self, name, now):
        """Divine Shield, Divine Protection or Blessing of Protection on you (IMMUNITY)."""
        seconds, physical, blocks_attacks, kept = IMMUNITY[name]
        self.immune_end, self.immune_physical = now + seconds, physical
        if blocks_attacks:
            self.no_attack_end = now + seconds
            self.schedule(self.no_attack_end, EV_WAKE, "melee")
        if kept < 1:
            self.kept_end, self.kept_share = now + seconds, kept
        self.forbearance_end = now + self.setup.forbearance_seconds

    def _set_seal(self, name, now):
        """Put up a seal, wake at its refresh window and its end, and note that Seal of the Crusader was cast."""
        self.seal, self.seal_end = name, now + self.setup.seal_seconds
        self.crusader_cast = self.crusader_cast or name == CRUSADER
        if isinstance(self.policy, Priority):
            refresh = self.seal_end - self.policy.refresh_window
            if now < refresh < self.seal_end:
                self.schedule(refresh, EV_WAKE, "seal")
        self.schedule(self.seal_end, EV_WAKE, "seal")
    def _start_cast(self, name, spell, target, forced):
        """Begin a cast with a cast time: Hammer of Wrath on an enemy, or a heal on yourself. Haste shortens it as
        it shortens the global cooldown (logs: Hammer 1.00 s without haste, 0.875 s at 15%). A replayed Hammer
        goes on its recorded target whatever that enemy's health."""
        now = self.now
        if spell.heal is not None:
            i = None
        elif name == HOLY_WRATH:
            # Its hits land on every Undead and Demon enemy at the end of the cast; i only keeps the cast alive.
            targets = self.holy_wrath_targets()
            i = targets[0] if targets else (self.focus if forced else None)
            if i is None:
                return False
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
            self.gcd_ready = now + spell.global_cooldown(name, self.gcd_scale)
            self.schedule(self.gcd_ready, EV_WAKE, "gcd")
        self.cast_ver += 1
        self.casting = (name, i, self.cast_ver)
        self.cast_length = spell.cast_time * self.gcd_scale
        self.cast_end = now + self.cast_length
        # A replayed cast starts at its recorded success less its recorded length, which already holds the
        # pushback it met, so it is not set back again.
        self.cast_pushes = None if forced else 0
        self.swing_ver += 1                  # the swing that was due waits for the end of the cast
        self.schedule(self.cast_end, EV_FINISH, self.cast_ver)
        return True

    # ----- the run -----
    def run(self) -> Result:
        """Stop at player death, encounter completion or the time limit. Return the pull's
        Result: length, threat in total and per enemy, damage taken, lowest health, mana and the per-spell counts."""
        heap = self.heap
        end = self.enc.max_seconds
        handlers = _EVENT_HANDLERS
        while heap and not self.over:
            when, _, kind, arg = heapq.heappop(heap)
            if when > end:
                break
            self._advance(when)
            if self.over or kind == EV_END:
                break
            ogre = self.ogre
            if ogre is not None and ogre.counted and when >= ogre.expires:
                self._ogre_health(when)   # stacks expiring at this second go before any heal or hit at it
            if handlers[kind](self, when, arg) is _HELD:
                continue
            if when + EPS >= self.swap_due:
                self._swap_aura(when)
            # A Holy Wrath cast before the pull lands before your first choice in it.
            if not self.over and self.policy is not None and self.engaged and not self.wrath_before:
                self.policy(self)
        return self._result(end)

    # Event handlers, one per event kind (_EVENT_HANDLERS at the end of the module). A handler returns _HELD when
    # it put the event back on the queue for later; the policy doesn't act on a held event.

    def _on_mob_swing(self, when, arg):
        i, ver = arg[0], arg[1]
        if ver == -1 and self._held(i, when, EV_MOB_SWING, arg):
            return _HELD
        if self.state[i] == 1 and (ver == -1 or ver == self.swing_no[i]):
            # Recorded swings (version -1) already account for flight.
            if ver != -1 and self.runners and self.fleeing_at_low_health(i):
                self._next_mob_swing(i, when + self.mobs[i].speed)
            else:
                self._mob_swing(i)
        return None

    def _on_swing(self, when, arg):
        if arg == self.swing_ver:
            self._swing()

    def _on_tick(self, when, arg):
        if arg == self.ground_ver and self.ground_ticks:
            self._tick()

    def _on_arrive(self, when, arg):
        self._arrive(arg)

    def _on_leave(self, when, arg):
        self._gone(arg, died=True)

    def _on_die(self, when, arg):
        i, ver = arg
        if self.state[i] == 1 and ver == self.ver[i]:
            self._group(i, when)
            self._gone(i, died=True)

    def _on_cast(self, when, arg):
        if self._affordable(when, arg):
            self.cast(arg[0], arg[1], forced=True)

    def _on_priest_shield(self, when, arg):
        self.priest_pool, self.priest_end = arg

    def _on_ret_change(self, when, arg):
        self.ret_on = arg

    def _swap_aura(self, now):
        """Setup.aura_swap at the first free global cooldown: Retribution Aura on or off, the armor change, and the
        global cooldown it takes."""
        if self.casting is not None or self.gcd_ready > now + EPS:
            return
        swap = self.setup.aura_swap
        assert swap is not None   # swap_due is finite only with a change set
        _, ret, armor = swap
        self.swap_due, self.aura_swapped_at, self.ret_on = math.inf, now, bool(ret)
        if armor:
            self.c = dict(self.c, ARMOR=self.c["ARMOR"] + armor)
            self.incoming = [self._incoming_table(m) for m in self.enc.mobs]
        self.gcd_ready = now + AURA_GCD * self.gcd_scale
        self.schedule(self.gcd_ready, EV_WAKE, "gcd")

    def _on_fury_change(self, when, arg):
        self._set_fury(arg)
        if not arg:
            self.creed_end = 0.0  # assume a lost prerequisite cancels the remaining reduction

    def _on_ogre_expire(self, when, arg):
        self._ogre_health(when)

    def _on_max_health(self, when, arg):
        self._max_health(arg)

    def _on_target(self, when, arg):
        self._retarget(arg)

    def _on_heal(self, when, arg):
        i, amount, source = arg[:3]
        if source is not None and self._held(source, when, EV_HEAL, arg):
            return _HELD
        if self.state[i] == 1 and (source is None or self.state[source] != 2):
            self._enemy_healed(i, amount, when)
        return None

    def _on_healer(self, when, arg):
        if arg[0] != "free":
            self._healed(*arg)
        elif self.health is not None and self.died_at is None:
            self._healer_acts(when)

    def _on_self_heal(self, when, arg):
        self._healed("self", arg)

    def _on_special_block(self, when, arg):
        self._special_block(arg, when)

    def _on_special_redoubt(self, when, arg):
        if self.state[arg] == 1:
            self._redoubt()

    def _on_special_contact(self, when, arg):
        """A physical special attack: arg is (enemy index, ...) for one from the enemy history, which comes only
        from a living enemy and waits out its stuns like its damage, or 0 for a replay's recorded contact. Only
        runs with Ogre Dominance have these events, so a stun that holds one doesn't lengthen the enemy's later
        delays."""
        if isinstance(arg, tuple):
            if self._held(arg[0], when, EV_SPECIAL_CONTACT, arg, passive=True):
                return _HELD
            if self.state[arg[0]] != 1:
                return None
        if self.died_at is None:
            self._ogre_contact(self.now)
        return None

    def _on_finish(self, when, arg):
        if self.casting is not None and arg == self.casting[2]:
            self._finish()

    def _on_magic(self, when, arg):
        source = arg[0]
        if source is not None and self._held(source, when, EV_MAGIC, arg):
            return _HELD
        self._magic_hit(*arg[:3])
        return None

    def _on_other(self, when, arg):
        source = arg[0]
        if source is not None and self._held(source, when, EV_OTHER, arg):
            return _HELD
        if source is not None or len(arg) == 2 or arg[2] not in self.dispelled:
            self._other_damage(arg, when)
        return None

    def _on_mana(self, when, arg):
        self._external_mana(arg)

    def _on_extra(self, when, arg):
        target = self.focus
        if target is not None:
            self._deal(target, arg, "party")
            if self.state[target] == 1:
                self._landed(target)

    def _on_move(self, when, arg):
        self.moving = arg > 0
        if not self.moving and self.swing_waiting:
            self._swing()

    def _on_wake(self, when, arg):
        if arg == "group":
            self._set_rates()
        elif arg == "melee" and self.swing_waiting:
            self._swing()
        elif arg == "wrath before":
            self._holy_wrath_before()

    def _retarget(self, i):
        """A recorded change of your melee target to enemy i."""
        if self.state[i] == 1 and self.focus != i:
            self.focus = i
            if self.turned == i and self.fleeing(i):
                assert self.stunned_until is not None
                self.stunned_until[i] = self.now
            self._set_rates()

    def _enemy_healed(self, i, amount, when):
        """A recorded heal of amount on living enemy i."""
        self._group(i, when)
        if self.hp[i] > 0:
            self.hp[i] = min(self.mobs[i].hp, self.hp[i] + amount)
            self._schedule_death(i)

    def _max_health(self, health):
        """A recorded change of your maximum health."""
        self._set_max_health(health + self.hp_shift)

    def _special_block(self, arg, when):
        """A recorded block of a special attack: arg is (enemy index, shield spike follows) or None to resolve."""
        if arg is None:
            self._resolve()
            return
        # Spell damage is already net of the recorded block. Only its responses are missing.
        i, spike = arg
        if self.state[i] == 1:
            roll = self.rng_special_block.random
            self._block_resources(self.redoubt_charges > 0 and self.redoubt_end > when + EPS,
                                  self.rng_special_reckoning.random())
            self._block_damage(i, self.shield_charges > 0 and self.shield_end > when + EPS,
                               roll(), roll() if spike else None)

    def _other_damage(self, arg, when):
        """Recorded damage other than swings, arg = (source index or None, amount, ...), taken as spells."""
        source, amount = arg[:2]
        # Blessing of Protection lets spell damage through.
        if when < self.immune_end and not self.immune_physical:
            self.counts["immune"] += 1
        elif source is None or self.state[source] == 1:
            damage = self._absorb(amount, when)
            self._take(damage, "other", when)
            if (self.died_at is None and damage > 0 and self.ret_on and self.melee_specials
                    and source is None and len(arg) == 2):
                attacker = self.melee_specials.get(when)
                if attacker is not None:
                    self._retaliate(attacker, self.rng_special_ret.random())

    def _result(self, end):
        """The pull's Result once the event loop has stopped; end is the encounter's max_seconds."""
        heap = self.heap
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
                      wisdom_overflow=self.wisdom_overflow,
                      burst=self.burst, at_risk=self.at_risk, deaths=list(self.deaths), died_at=self.died_at,
                      early_threat=early, engaged_seconds=self.engaged_seconds, enemy_seconds=self.enemy_seconds,
                      low_mana=self.low_mana, paid=self.paid, healing=dict(self.healing),
                      by_mob=[dict(m) for m in self.by_mob], health_min=self.health_min, lowest_share=self.lowest_share)


def simulate(setup: Setup, encounter: Encounter, start: Start, policy: Callable | None = None,
             casts: Iterable[tuple] = (), runs: int = 200, seed: int = 0, afford: bool = False) -> list[Result]:
    """`runs` results for one setup, encounter and way of playing: a policy (called with the Pull) or replayed
    casts (with afford, only those the mana pays for: afford_casts). Run k uses seed + k for every way of playing,
    so two policies meet the same enemy swing rolls and their difference carries less chance."""
    casts = afford_casts(casts, setup, encounter.max_seconds) if afford else casts
    return [Pull(setup, encounter, start, policy, casts, seed + k).run() for k in range(runs)]


# What an event handler returns when it put the event back on the queue (Pull._held).
_HELD = object()
_EVENT_HANDLERS = {
    EV_MOB_SWING: Pull._on_mob_swing, EV_SWING: Pull._on_swing, EV_TICK: Pull._on_tick, EV_ARRIVE: Pull._on_arrive,
    EV_LEAVE: Pull._on_leave, EV_DIE: Pull._on_die, EV_CAST: Pull._on_cast, EV_PRIEST_SHIELD: Pull._on_priest_shield,
    EV_RET_CHANGE: Pull._on_ret_change, EV_FURY_CHANGE: Pull._on_fury_change, EV_MAX_HEALTH: Pull._on_max_health,
    EV_TARGET: Pull._on_target, EV_HEAL: Pull._on_heal, EV_HEALER: Pull._on_healer, EV_SELF_HEAL: Pull._on_self_heal,
    EV_SPECIAL_BLOCK: Pull._on_special_block, EV_SPECIAL_REDOUBT: Pull._on_special_redoubt,
    EV_SPECIAL_CONTACT: Pull._on_special_contact, EV_FINISH: Pull._on_finish, EV_MAGIC: Pull._on_magic,
    EV_OTHER: Pull._on_other, EV_MANA: Pull._on_mana, EV_EXTRA: Pull._on_extra, EV_MOVE: Pull._on_move,
    EV_WAKE: Pull._on_wake, EV_OGRE_EXPIRE: Pull._on_ogre_expire,
    EV_GUARDIAN: Pull._on_guardian,
}
