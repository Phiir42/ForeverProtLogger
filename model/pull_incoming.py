"""The enemies' side of a pulled fight in pull_sim.Pull: arrival and departure, their swings against your hit
table, blocks with Holy Shield, Redoubt and Reckoning, damage taken after absorbs, cast pushback and healing.

Pull inherits these methods. They read and change the Pull's state and are not used on their own.
"""
import math

from model.ability_formulas import FLAT_REDUCTION_CAP, enemy_crit, physical_share
from model.pull_events import EV_FINISH, EV_HEALER, EV_MOB_SWING, EV_OGRE_EXPIRE, RECORDED_ARGS, EV_WAKE
from model.pull_state import PullState
from model.procs import RECKONING_LOCKOUT
from model.pull_rules import (
    DUAL_WIELD_MISS, EPS, FLASH, HEAL_CRIT, HIT_SPREAD, HOLY_LIGHT, PUSHBACK, RECKONING_MAX, REDOUBT_BLOCKS,
    REDOUBT_CHANCE, REDOUBT_SECONDS, TABLE_ANCHOR,
)



def _table_outcome(u, avoid, block, crit, crush):
    """Outcome of a swing that was not avoided, from its uniform draw u: block, crit, crush or hit."""
    # Avoidance fills the roll from the bottom, block from the top, and crit and crush sit below
    # TABLE_ANCHOR with ordinary hits on both sides. The chances are the same as on a table laid end to
    # end. Laid this way a point of dodge or block turns only ordinary hits into dodges or blocks and
    # leaves every other swing's outcome as it was, so two sheets compared on the same seed differ by that
    # point alone. Block pushes the crit window down only once it reaches it, as on the game's table.
    top = min(1.0 - block, max(TABLE_ANCHOR, avoid + crit + crush))
    if u >= 1.0 - block:
        return "block"
    if top - crit <= u < top:
        return "crit"
    if top - crit - crush <= u < top - crit:
        return "crush"
    return "hit"

class EnemyActions(PullState):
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
    # ----- damage taken and healing -----
    def _absorb(self, amount, when, *, discrete=True):
        amount *= self.incoming_pct          # INC_PCT: an item effect on all damage you take (pull_init)
        if discrete and self.item_bank > 0:
            used = min(amount, self.item_bank)
            self.item_bank -= used
            self.taken["item"] = self.taken.get("item", 0.0) + used
            amount -= used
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

    def _less_items(self, amount, when, kept=1.0):
        """One hit after the worn items' flat reductions (Force of Will), at most half of it (config/facts.yaml,
        item.flat_reduction). Give a swing's size before armor and the share that armor leaves as kept, for the count of what
        the items saved you. A continuous damage rate has no hits, so nothing comes off it. That spells and recorded
        special attacks, whose size is known only as you took it, lose as much is assumed."""
        if not self.item_reductions:
            return amount
        off = min(sum(value for end, value in self.item_reductions.values() if when < end), FLAT_REDUCTION_CAP * amount)
        self.taken["item"] = self.taken.get("item", 0.0) + off * kept
        return amount - off

    def _ogre_contact(self, now):
        """A contact that can gain an Ogre Dominance stack. With health per stack set (a priced gear trial), maximum
        health follows the stacks that are up, and each gain or refresh schedules the check at its expiry. A priced
        trial starts with the stacks carried from the pull before (gear_trials.ogre_dominance); replays carry recorded
        stacks into the pull."""
        ogre = self.ogre
        assert ogre is not None
        gains, expires = ogre.gains, ogre.expires
        ogre.contact(now)
        # A gain can leave the expiry where it was (a first contact at 0 s); a refresh at the 20-stack cap moves it
        # without a gain.
        if ogre.effect.health and (ogre.gains > gains or ogre.expires != expires):
            self._ogre_health(now)
            self.schedule(ogre.expires, EV_OGRE_EXPIRE, None)

    def _ogre_health(self, now):
        """Set maximum health to the stacks up at now; an expiry that a later stack refreshed changes nothing."""
        ogre = self.ogre
        assert ogre is not None
        up = ogre.stacks if now < ogre.expires else 0
        change, ogre.counted = up - ogre.counted, up
        if change:
            self._set_max_health(self.max_hp + ogre.effect.health * change)

    def _set_max_health(self, health):
        """A change of your maximum health. Current health keeps its fraction of the maximum, which fit 321
        observed Ogre Dominance increases best (parser validation), and the healer sees the new maximum."""
        if self.health is not None and self.died_at is None:
            self.health *= health / self.max_hp
        self.max_hp = health
        if self.healer:
            self.healer.max_hp = health

    def _take(self, amount, kind, when):
        if self.ogre and self.ogre.counted and when >= self.ogre.expires:
            self._ogre_health(when)   # stacks expiring at this second go before the damage queued with them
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
            assert self.health_min is not None
            self.health_min = min(self.health_min, self.health)
            if self.lowest_share is not None:
                self.lowest_share = min(self.lowest_share, max(0.0, self.health) / self.max_hp)
            if self.health <= 0:
                self.died_at = self.end = when
                self.over = True
            elif self.healer:
                self.healer.took(when, amount)
                self._healer_acts(when)

    def _pushback(self, when):
        """A damaging hit during a cast sets it back (PUSHBACK), by no more than the time already cast."""
        if (self.setup.focus_chance and self.casting and self.casting[0] in (HOLY_LIGHT, FLASH)
                and self.rng_talent.random() < self.setup.focus_chance):
            return          # Spiritual Focus
        assert self.cast_pushes is not None and self.casting is not None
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
        self.schedule(self.cast_end, EV_FINISH, self.cast_ver)

    def _healer_acts(self, when):
        assert self.healer is not None and self.health is not None
        for at, kind, amount in self.healer.act(when, self.health):
            self.schedule(at, EV_HEALER, (kind, amount))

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

    def _resolve(self):
        """A block heals immediately when ready (505 of 508 isolated eligible blocks)."""
        if self.now + EPS < self.resolve_ready or self.health is None or self.died_at is not None:
            return
        effect = self.setup.resolve
        assert effect is not None
        self.resolve_ready = self.now + effect.cooldown
        # Uniform integer roll and sheet spell crit are assumptions. The log shows 44 HP
        # noncrits and 66 HP crits in 332 Blackfathom Deeps and Zul'Farrak heals.
        amount: float = self.rng_resolve.randint(effect.low, effect.high)
        if self.rng_resolve.random() < self.spell_crit:
            amount *= 1.5
        # Forever spell 16856 halves healing. All six affected Resolve heals in Alcaz were 22 HP.
        if effect.mortal_strike and any(start <= self.now < end for start, end in effect.mortal_strike):
            amount *= .5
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
                self.schedule(self.group_from, EV_WAKE, "group")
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
        self.schedule(when, EV_MOB_SWING, (i, self.swing_no[i]))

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
            assert self.stunned_until is not None
            self.stunned_until[self.focus] = self.now   # your attacks on it end the fear
        if switch and self.focus is not None and self.enc.switch_seconds > 0:
            self.melee_from = self.now + self.enc.switch_seconds
            self.schedule(self.melee_from, EV_WAKE, "melee")
        self._set_rates()
    # ----- enemy swings -----
    def _swing_due(self, i, m, rng):
        """Schedule the next attempt and check whether this swing happens."""
        if self.stunned_until and self.now < self.stunned_until[i]:
            # No swing within 211 matched stun windows. Approximate the first overdue
            # attack as immediate on release (median observed delay 126 ms on 143 targets).
            self._next_mob_swing(i, self.stunned_until[i])
            return False
        if m.swing_times is None or (m.party and self.now > m.party.end):
            self._next_mob_swing(i, self.now + m.speed)
            if m.swing_uptime < 1 and rng.random() >= m.swing_uptime:
                return False
        return True

    def _mob_swing(self, i):
        """Resolve enemy i's swing at the current time: schedule its next swing, roll it on the hit table (from the
        front, from behind or during a cast), apply block, absorbs and damage to you, and run what the swing triggers
        on the enemy (Retribution Aura, Holy Shield, Reckoning, Redoubt and procs). A stunned enemy swings when the
        stun ends."""
        m = self.mobs[i]
        rng = self.rng_mob[i]
        if not self._swing_due(i, m, rng):
            return
        now = self.now
        t, counts = self.t, self.counts
        counts["swings_in"] += 1
        mine = self.by_mob[i]
        mine["swings"] += 1
        miss, dodge, parry, block, crit, crush, kept, shield_up, redoubt_up, attempt, physical = \
            self._swing_chances(i, m, now)
        avoid = miss + dodge + parry
        # Seven draws for every swing, used or not: the enemy's later swings then meet the same rolls whatever
        # you had up for this one.
        roll = rng.random
        u, proc, reck, size, shield_roll, spike_roll, ret_roll = roll(), roll(), roll(), roll(), roll(), roll(), roll()
        if now < self.immune_end and (physical or not self.immune_physical):
            # Every swing misses as IMMUNE: it reaches no hit table, so it blocks nothing and procs nothing.
            counts["immune"] += 1
            return
        size = 1 + m.spread * (2 * size - 1)
        any_swing = t.get("REDOUBT_ANY_SWING", True)
        # A diagnostic can fix the attack result without replacing mitigation or changing the RNG stream.
        outcome = m.swing_outcomes[attempt] if attempt < len(m.swing_outcomes) else None
        if outcome in ("contact", "unblocked", "contact_noncrit", "unblocked_noncrit"):
            outcome, u = self._forced_contact(outcome, u, avoid, block, crit, crush, now)
        if outcome is None and u < avoid:
            outcome = "miss" if u < miss else "dodge" if u < miss + dodge else "parry"
        if outcome in ("miss", "dodge", "parry"):
            self._avoided(outcome, mine, any_swing, proc)
            return
        if outcome is None:
            outcome = _table_outcome(u, avoid, block, crit, crush)
        amount = self._swing_size(i, m, attempt, size, kept, now)
        amount = self._contact_damage(outcome, mine, amount, redoubt_up, reck, now)
        if t["REDOUBT"] > 0 and proc < REDOUBT_CHANCE:
            self._redoubt()
        self._swing_landed(i, outcome, amount, shield_up, shield_roll, spike_roll, ret_roll, now)

    def _contact_damage(self, outcome, mine, amount, redoubt_up, reck, now):
        """Apply block, critical or crushing damage and the resources gained on contact."""
        counts, t = self.counts, self.t
        blocked = outcome == "block"
        counts[outcome] += 1
        if outcome != "hit":
            mine[outcome] += 1
        if blocked:
            if self.block_samples is not None:
                # Record damage before block and the absorb available immediately after block.
                self.block_samples.append((amount, self.lf_pool if self.lf_end > now else 0.0))
            stopped = min(amount, self._block_value(now))
            amount -= stopped
            self.taken["blocked"] += stopped
            self._block_resources(redoubt_up, reck)
        elif outcome == "crit":
            amount *= 2
            if reck < t["RECK_CRIT"] and self.reck < RECKONING_MAX:
                self.reck += 1
                counts["reckoning"] += 1
        elif outcome == "crush":
            amount *= 1.5
        return amount

    def _swing_chances(self, i, m, now):
        """Enemy i's hit table for this swing: (miss, dodge, parry, block, crit, crush, kept damage share, Holy Shield
        up, Redoubt up, attempt index, physical). Block adds Holy Shield and Redoubt; a swing from behind or during
        your cast is never dodged, parried or blocked."""
        t, counts = self.t, self.counts
        miss, dodge, parry, block0, crit, crush, kept = self.incoming[i]
        shield_up = self.shield_charges > 0 and self.shield_end > now + EPS
        redoubt_up = self.redoubt_charges > 0 and self.redoubt_end > now + EPS
        block = block0 + (t["HS_BLOCK"] if shield_up else 0.0) + (t["REDOUBT"] if redoubt_up else 0.0)
        # A swing that deals magic damage can be missed, dodged and parried, and blocked only while Shieldsworn ("Able to
        # Block spells") is up. PUBLIC, Paladin tanks in Blackrock Depths and Dire Maul, December 2026: 222 of 684 such
        # swings blocked with it and 2 of 322 without; physical swings 34% and 27%. LOG, no block on 637 landed elemental
        # swings in 35 logs up to 15 December. Redoubt is left out, as for spells (_magic_hit): assumed. Resistances
        # remain unmodeled.
        physical = m.physical_swing
        if not physical:
            redoubt_up = False
            block = block0 + (t["HS_BLOCK"] if shield_up else 0.0) if now + EPS < self.spell_block_end else 0.0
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
        return miss, dodge, parry, block, crit, crush, kept, shield_up, redoubt_up, attempt, physical

    def _avoided(self, outcome, mine, any_swing, proc):
        """A missed, dodged or parried swing: counted; a parry hastens your next swing; Redoubt may proc."""
        self.counts[outcome] += 1
        mine[outcome] += 1
        if outcome == "parry":
            self._hasten_me()
        if any_swing and self.t["REDOUBT"] > 0 and proc < REDOUBT_CHANCE:
            self._redoubt()

    def _swing_landed(self, i, outcome, amount, shield_up, shield_roll, spike_roll, ret_roll, now):
        """Absorbs and damage to you from enemy i's landed swing of amount after block and crit, and what it
        triggers: item procs, Holy Shield's damage on a block and Retribution Aura."""
        counts, mine = self.counts, self.by_mob[i]
        blocked = outcome == "block"
        before_absorb = amount
        amount = self._absorb(amount, now)
        if blocked and (amount > 0 or not before_absorb):
            counts["block_logged"] += 1      # the combat log shows a block that an absorb finished as absorbed
        self._take(amount, "melee", now)
        if self.died_at is not None:
            mine["taken"] += amount
            return
        if outcome == "crit" and self.setup.crit_reflect and amount > 0:
            self._deal(i, min(self.setup.crit_reflect * amount, 0.5 * self.max_hp), "eye")
        if self.ogre and self.died_at is None:
            self._ogre_contact(now)
        if blocked and self.setup.resolve:
            self._resolve()
        mine["taken"] += amount
        self._items(i, "struck")
        if amount > 0:
            self._items(i, "hurt")
        if blocked:
            self._items(i, "block")
        # what the swing brings back on the enemy; a hit that kills it ends the rest
        if blocked:
            self._block_damage(i, shield_up, shield_roll, spike_roll)
        # Retribution Aura answers only a swing that dealt damage (logs: 663 of 663; 0 of 211 swings that a
        # block or an absorb took whole)
        if amount > 0 and self.ret_on:
            self._retaliate(i, ret_roll)
        # Thorns answers every swing that reaches you, blocked or absorbed whole included: 2,227 Thorns hits and 80
        # misses against 2,286 such swings in the 1 December log. Its miss chance is taken as Retribution Aura's, a
        # judgement (the log's 80 of 2,307 is 3.5%).
        if self.thorns and self.rng_thorns.random() >= self.tables[i]["ret_miss"]:
            self._deal(i, self.thorns, "party")

    def _forced_contact(self, outcome, u, avoid, block, crit, crush, now):
        """(outcome, u) for a swing a diagnostic fixed to contact: the same uniform draw restricted to the hit
        part of the table, or a plain hit with an issue when the table leaves no room for contact."""
        # An isolated absorb with no spike response also excludes the block interval at the top of the table.
        excluded = crit if outcome.endswith("_noncrit") else 0.0
        upper = (1.0 - block if outcome.startswith("unblocked") else 1.0) - excluded
        if avoid < upper:
            u = avoid + (upper - avoid) * u
            # Skip the crit interval without changing the relative weights of hit, crush and block.
            if excluded:
                top = min(1.0 - block, max(TABLE_ANCHOR, avoid + crit + crush))
                if u >= top - crit:
                    u += crit
            return None, u
        # A contradictory table has no conditional distribution.
        reason = "contact despite full avoidance" if avoid >= 1 else "unblocked hit outside attack table"
        self.issues.append((now, "Incoming swing", reason))
        return "hit", u

    def _swing_size(self, i, m, attempt, size, kept, now):
        """Damage of enemy i's landed swing before block, crit and absorbs: the recorded or modeled size after
        Vindication, armor and Iron Creed. Adds the size before armor to taken["raw"]."""
        observed = m.swing_bases[attempt] if attempt < len(m.swing_bases) else None
        raw = observed or m.swing * size
        physical = m.physical_swing
        if physical and self.vind_end[i] > now + EPS:
            # Vindication: the attack power taken off, at 14 attack power per point of damage per second
            raw = max(0.0, raw - self.setup.vindication[1] / 14 * m.speed)
        armor = m.defender_armor[attempt] if attempt < len(m.defender_armor) else None
        if physical and armor is not None:
            kept = physical_share(armor, m.level) * self.taken_mult
        creed = 1 - self.creed if now < self.creed_end else 1.0
        amount = self._less_items(raw, now, kept * creed) * kept * creed
        self.taken["raw"] += raw
        self.by_mob[i]["raw"] += raw
        return amount

    def _block_value(self, now):
        """Damage a block stops: the block value, raised by an item's percent while Holy Shield is up."""
        if self.setup.shield_block_pct and self.shield_charges > 0 and self.shield_end > now + EPS:
            return self.block_value * (1 + self.setup.shield_block_pct / 100)
        return self.block_value

    def _magic_hit(self, i, amount, rolls):
        """Direct nonphysical spell contact after recorded resistance, before block and personal absorbs."""
        if self.state[i] != 1:
            return
        now = self.now
        if now < self.immune_end and not self.immune_physical:
            self.counts["immune"] += 1
            return
        amount = self._less_items(amount, now)
        shield = self.shield_charges > 0 and self.shield_end > now + EPS
        blocked = False
        if now + EPS < self.spell_block_end:
            self.counts["spell_attempts"] += 1
            # Provisional sheet chance plus Holy Shield. Redoubt spent no charge on 14 visible Alcaz
            # spell blocks with it active. Including its melee bonus predicted 33 blocks against 18 visible.
            chance = self.incoming[i][3]
            if shield:
                chance += self.t["HS_BLOCK"]
            blocked = rolls[0] < chance
            if blocked:
                stopped = min(amount, max(0., self._block_value(now)))
                amount -= stopped
                self.taken["blocked"] += stopped
                self.counts["spell_blocks"] += 1
                self._block_resources(False, rolls[1])
        self._take(self._absorb(amount, now), "other", now)
        if blocked and self.died_at is None:
            if self.setup.resolve:
                self._resolve()
            self._block_damage(i, shield, rolls[2], None)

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

    def _held(self, i, when, kind, arg, passive=False):
        """Move a recorded action of enemy i (a swing, a spell hit or a heal it casts) past its stuns. True when
        the action was pushed to later. A moved action's arg ends with the delay already added to its time. A
        passive action follows the delay but doesn't add to it, so runs with and without it delay the rest alike."""
        if not self.stunned_until:
            return False
        n = RECORDED_ARGS[kind]
        applied = arg[n] if len(arg) > n else 0.0
        if self.delay[i] > applied + EPS:
            self.schedule(when + self.delay[i] - applied, kind, (*arg[:n], self.delay[i]))
            return True
        if self.state[i] == 1 and self.stunned_until[i] > when + EPS:
            wait = self.stunned_until[i] - when
            if not passive:
                self.delay[i] += wait
            self.schedule(self.stunned_until[i], kind, (*arg[:n], applied + wait if passive else self.delay[i]))
            return True
        return False
