"""Your side of a pulled fight in pull_sim.Pull: white swings, seal and Judgement hits, Holy Strike, Consecration
ticks, Hammer of Wrath, Exorcism, Holy Wrath, Turn Undead, Touch of the Grave and worn item procs.

Pull inherits these methods. They read and change the Pull's state and are not used on their own.
"""
import math
from typing import cast
from bisect import bisect_right

from model.pull_events import EV_SWING, EV_TICK, EV_WAKE
from model.pull_state import PullState
from model.pull_rules import (
    COMMAND, CRUSADER, CRUSADER_HASTE, EPS, EXORCISM_COEFFICIENT, FURY, HOLY_WRATH, HOLY_WRATH_COEFFICIENT,
    HOLY_WRATH_TYPES,
    JUSTICE_MISS, GRAVE_COOLDOWN, GRAVE_HEAL, GRAVE_HEAL_EXPONENT, HAMMER,
    HAMMER_COEFFICIENT, HAMMER_MAX, HAMMER_MIN, HIT_SPREAD, JUSTICE_SEAL, JUSTICE_SEAL_PPM, LF_SECONDS,
    LIGHT, LIGHT_JUDGED_CHANCE, LIGHT_SEAL_CHANCE, PARRY_FLOOR, PARRY_HASTE, WISDOM, WISDOM_JOF_CHANCE,
    WISDOM_JOF_RETURNS, WISDOM_JUDGED_CHANCE, WISDOM_SEAL_CHANCE,
)


# Holy spell damage Consecrated Ground raises (its text: "your Holy spells").
# Your attacks and offensive spell hits that each bring Cursed Murloc Eye's Shadow hit (item_lines.EYE_LINE: "Spells and
# attacks deal 2 Shadow damage"): swings, Holy Strike, Judgement, Consecration ticks, and Exorcism, Hammer of Wrath,
# Holy Shock and Holy Wrath. The gear model counted only the first four; the item text names all spells, so the
# simulator counts every damage spell you cast. Seal hits, Holy Shield and retaliation are left out, as in the gear
# model (unmeasured: no equipped log shows the eye on them).
EYE_SOURCES = frozenset(("white", "holy_strike", "judgement", "consecration", "exorcism", "hammer", "holy_shock",
                         "holy_wrath"))
GROUND_SOURCES = frozenset(("seal", "judgement", "holy_strike", "consecration", "holy_shield", "hammer", "exorcism",
                            "command", "holy_shock", "holy_wrath"))


class YourAttacks(PullState):
    # ----- damage dealt -----
    def _deal(self, i, amount, source, when=None):
        """Your damage to enemy i: threat by the source's multiplier, and its health when that is tracked."""
        if amount <= 0 or self.state[i] != 1:
            return
        if i == self.repented:
            stuns = cast(list[float], self.stunned_until)
            stuns[i] = min(stuns[i], self.now)    # damage ends Repentance
            self.repented = None
        if (self.veng_stacks and self.now < self.veng_end
                and source not in ("grave", "item", "eye", "party", "guardian")):
            amount *= 1 + self.setup.vengeance[0] * self.veng_stacks
        if (self.setup.ground_bonus and source in GROUND_SOURCES and i < 4 and self.ground_ticks
                and self.mobs[i].in_ground):
            amount *= 1 + self.setup.ground_bonus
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
            elif self.rate[i] > 0 or self.item_rate[i] or self.mobs[i].party:
                self._schedule_death(i)
        if self.cursed_eye and source in EYE_SOURCES:
            self._deal(i, self.cursed_eye, "cursed_eye", when)
    # ----- swings and seals -----
    def _bonus(self, i):
        return self.setup.crusader_power if self.crus_end[i] > self.now + EPS else 0.0

    def _seal_hit(self, i):
        a = self.a
        amount = (a["SOF_BASE"] + a["C_SOF"] * (self.sp + self._bonus(i))) * self._vary(self.rng_seal_hit, "seal")
        if self.rng_seal_hit.random() < self.spell_crit + self.tables[i]["level_crit"]:
            amount *= 2
            self._own_crit()
        self.counts["seal_hits"] += 1
        share = self.mobs[i].lf_share
        self.lf_pool = (self.setup.lf_share if share is None else share) * amount
        self.lf_end = self.now + LF_SECONDS
        self._deal(i, amount, "seal")
        self._items(i, "hit")       # a Seal of Fury hit rolls weapon procs (item_effects.SEAL_ROLLS)

    def _command_hit(self, i):
        """Seal of Command's roll for a landed white swing on enemy i: COMMAND_PPM procs per minute at the weapon's
        speed, each the share of a weapon swing's damage the tooltip gives, as Holy damage (no armor)."""
        ppm, share, _, _ = self.setup.command
        if self.rng_seal.random() >= ppm * (self.c.get("W_SPEED") or self.speed) / 60:
            return
        amount = share * self.rng_seal.uniform(self.w_min, self.w_max)
        if self.rng_seal.random() < self.crit + self.tables[i]["level_crit"]:
            amount *= 2
            self._own_crit()
        self.counts["command_hits"] = self.counts.get("command_hits", 0) + 1
        self._deal(i, amount, "command")

    def _own_crit(self):
        """Vengeance: a non-periodic crit of yours adds a stack, up to the most, and restarts its time."""
        if self.setup.vengeance:
            _, most, seconds = self.setup.vengeance
            self.veng_stacks = min(most, self.veng_stacks + 1)
            self.veng_end = self.now + seconds

    def _vindicate(self, i):
        """Vindication's roll for a landed damaging melee attack on enemy i."""
        v = self.setup.vindication
        if v and self.state[i] == 1 and self.rng_talent.random() < v[0]:
            self.vind_end[i] = self.now + v[2]

    def _melee_target(self):
        """Your target, or with Vindication spread an engaged enemy without the debuff while your target has it:
        the one that hits hardest, not held by Turn Undead or Repentance."""
        v, focus = self.setup.vindication, self.focus
        if not v or not v[3] or focus is None or self.vind_end[focus] <= self.now + EPS:
            return focus
        best = None
        for i in range(self.n):
            if (self.state[i] == 1 and i != focus and self.vind_end[i] <= self.now + EPS
                    and not (self.stunned_until is not None and self.stunned_until[i] > self.now + EPS)
                    and (best is None or self.mobs[i].swing > self.mobs[best].swing)):
                best = i
        return focus if best is None else best

    def _repent(self, i, spell):
        """Repentance lands: enemy i stops acting until flee_seconds pass or it takes damage (_deal)."""
        assert self.stunned_until is not None
        self.stunned_until[i] = max(self.stunned_until[i], self.now + spell.flee_seconds)
        self.repented = i
        self.counts["repents"] = self.counts.get("repents", 0) + 1

    @staticmethod
    def _vary(rng, source):
        spread = HIT_SPREAD[source]
        return rng.uniform(1 - spread, 1 + spread)

    def _melee_roll(self, i, white, u):
        """One roll for your melee attack on enemy i: 'miss', 'dodge', 'parry' or 'hit', and for a white swing
        also 'glance' and 'crit' (the sheet's crit chance plus the enemy level's term is a share of all white
        swings)."""
        tb = self.tables[i]
        # No dodge or parry on 270 white attacks during a confirmed stun. Seven missed.
        stuns = self.mobs[i].stuns
        stunned = ((self.stunned_until and self.now < self.stunned_until[i])
                   or (stuns and any(begin <= self.now < end for begin, end in stuns)))
        u -= tb["own_miss"]
        if u < 0:
            return "miss"
        if not stunned:
            u -= tb["mob_dodge"]
            if u < 0:
                return "dodge"
            u -= tb["mob_parry"]
            if u < 0:
                return "parry"
        if white:
            u -= tb["glance"]
            if u < 0:
                return "glance"
            if u < self.crit + tb["level_crit"]:
                return "crit"
        return "hit"

    def _white(self, i):
        self.counts["swings_out"] += 1
        # Both draws are made for every swing, used or not, so that later swings meet the same rolls whatever became of
        # this one (as _mob_swing).
        rng = self.rng_white
        u, weapon = rng.random(), rng.uniform(self.w_min, self.w_max)
        outcome = self._melee_roll(i, True, u)
        self.counts["out_" + outcome] += 1
        if outcome in ("miss", "dodge", "parry"):
            if outcome == "parry":
                self._hasten_mob(i)
            return False
        if self.seal == CRUSADER and self.seal_end > self.now + EPS:
            # On 447 swings the saved AP bonus and reciprocal haste predicted raw hits within 5.46 on average.
            weapon = (weapon + self.crusader_hit) / CRUSADER_HASTE
        amount = weapon * self.armor_out[i]
        if outcome == "glance":
            amount *= self.tables[i]["glance_share"]
        elif outcome == "crit":
            amount *= 2
            self._own_crit()
        self._deal(i, amount, "white")
        if self.state[i] == 1:
            self._vindicate(i)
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
        elif seal and self.seal == COMMAND and self.seal_end > now + EPS and self.setup.command:
            self._command_hit(i)
        self._wisdom(i, seal)
        self._light_justice(i, seal)

    def _gain(self, amount, key):
        before = self.mana
        self.mana = min(self.max_mana, self.mana + amount)
        self.mana_gained[key] += self.mana - before
        if key in ("wisdom_seal", "wisdom_judged"):
            self.wisdom_overflow += max(0., before + amount - self.max_mana)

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
            assert self.stunned_until is not None
            self.stunned_until[i] = max(self.stunned_until[i], now + setup.justice_stun_seconds)
            self.counts["seal_stuns"] += 1

    def _swing(self):
        now = self.now
        if (self.moving or self.focus is None or now + EPS < self.swing_ready or now + EPS < self.melee_from
                or self.over or self.casting is not None or now + EPS < self.no_attack_end):
            self.swing_waiting = True
            return
        self.swing_waiting = False
        extra = 1 if self.extra_attack and self.rng_extra.random() < self.extra_attack else 0
        attacks = 1 + self.reck + extra
        self.counts["extra_attacks"] += self.reck
        self.counts["item_extra_attacks"] += extra
        self.reck = 0
        landed = None
        for _ in range(attacks):
            target = self._melee_target()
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
        self.schedule(self.swing_ready, EV_SWING, self.swing_ver)

    def _hasten_me(self):
        left = self.swing_ready - self.now
        floor = PARRY_FLOOR * self.swing_period
        if left > floor:
            self.swing_ready = self.now + max(floor, left - PARRY_HASTE * self.swing_period)
            self.swing_ver += 1
            self.schedule(self.swing_ready, EV_SWING, self.swing_ver)

    def _hasten_mob(self, i):
        m = self.mobs[i]
        if m.swing_times is not None or self.swing_at[i] == math.inf:
            return
        left = self.swing_at[i] - self.now
        floor = PARRY_FLOOR * m.speed
        if left > floor:
            self._next_mob_swing(i, self.now + max(floor, left - PARRY_HASTE * m.speed))
    # ----- Judgement, procs and spells -----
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

    def _judge(self, i):
        a, tb = self.a, self.tables[i]
        now = self.now
        self.counts["judgements"] += 1
        rng = self.rng_judge
        miss, size, crit = rng.random(), rng.random(), rng.random()
        if miss < tb["judge_miss"]:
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
        elif self.seal == COMMAND and self.setup.command:
            _, _, low, high = self.setup.command
            amount = low + (high - low) * size
            if self.stunned_until is not None and self.stunned_until[i] > now + EPS:
                amount *= 2         # the tooltip's higher range on a stunned or incapacitated target
            if crit < tb["judge_crit"]:
                amount *= 2
                self._own_crit()
            self._deal(i, amount, "judgement")
        elif self.seal == FURY:
            spread = HIT_SPREAD["judgement"]
            amount = (a["JOF_BASE"] + a["C_JOF"] * (self.sp + self._bonus(i))) * (1 + spread * (2 * size - 1))
            if crit < tb["judge_crit"]:
                amount *= 2
                self._own_crit()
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
            if p.reduction:
                if self.item_reductions is None:
                    self.item_reductions = {}
                self.item_reductions[k] = (now + p.reduction_seconds, p.reduction)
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
            if p.guardian:
                self._summon(p.guardian, i)

    def _exorcism_target(self, i, spell):
        # English spellbook restriction. Unknown types cannot establish eligibility.
        return (i is not None and self.state[i] == 1 and spell.holy_range is not None
                and self.mobs[i].creature_type in ("Undead", "Demon"))

    def _exorcism(self, i, spell):
        # Judgement's miss rate, the spell table, is an assumption until there are rank 4 hits.
        rng = self.rng_exorcism
        if rng.random() < self.tables[i]["judge_miss"]:
            return
        amount = rng.uniform(*spell.holy_range) + EXORCISM_COEFFICIENT * (self.sp + self._bonus(i))
        if rng.random() < self.spell_crit:
            amount *= 1.5
            self._own_crit()
        self._deal(i, amount, "exorcism")
        self._items(i, "spell")
        self._grave(i)

    def holy_wrath_targets(self):
        """Engaged Undead and Demon enemies: the ones Holy Wrath hits. Every engaged enemy is taken to be within its
        20 yards (melee range or casting at you)."""
        return [i for i in range(self.n) if self.state[i] == 1 and self.mobs[i].creature_type in HOLY_WRATH_TYPES]

    def _holy_wrath(self, spell):
        """Holy Wrath lands at the end of its cast on every enemy of holy_wrath_targets: Judgement's spell miss, the
        spell crit for 1.5 times, and spell.stun_seconds of stun on each one hit (Hammer of Justice's miss rate;
        an enemy with recorded stuns of its own keeps them). Touch of the Grave and worn spell procs roll once,
        on the first enemy hit, as for one attack."""
        rng = self.rng_wrath
        first = None
        for i in self.holy_wrath_targets():
            if rng.random() < self.tables[i]["judge_miss"]:
                continue
            amount = rng.uniform(*spell.holy_range) + HOLY_WRATH_COEFFICIENT * (self.sp + self._bonus(i))
            if rng.random() < self.spell_crit:
                amount *= 1.5
                self._own_crit()
            self._deal(i, amount, "holy_wrath")
            if (spell.stun_seconds and self.state[i] == 1 and not self.mobs[i].stuns
                    and rng.random() >= JUSTICE_MISS):
                assert self.stunned_until is not None
                self.stunned_until[i] = max(self.stunned_until[i], self.now + spell.stun_seconds)
                self.counts["stuns"] += 1
            if first is None:
                first = i
        if first is not None:
            self._items(first, "spell")
            self._grave(first)

    def _holy_wrath_before(self):
        """Holy Wrath cast before the pull (Start.holy_wrath_before). The cast ends as the pull opens, so no hit sets
        it back and no swing lands during it; it hits and stuns the Undead and Demon enemies there at 0 s, and enemies
        that join later are not hit. It needs its mana and its cooldown ready, costs the mana and starts the cooldown
        at 0 s. Sunken Temple, 19 December 2026: three such casts took 1.75 s with no pushback and hit 3 to 5 enemies
        (docs/parser-validation.md, "Holy Wrath before and after the pull")."""
        self.wrath_before = False
        spell = self.spells.get(HOLY_WRATH)
        if spell is None or spell.holy_range is None or not self.holy_wrath_targets():
            return
        family = spell.family or HOLY_WRATH
        # A cooldown carried in (Start.cooldowns) or too little mana means no cast before this pull.
        if self.ready.get(family, 0.0) > self.now or spell.cost > self.mana:
            return
        if spell.cost > 0:
            self.paid += spell.cost
            self.mana -= spell.cost
            self.last_spend = self.now
            self.mana_min = min(self.mana_min, self.mana)
        if spell.cooldown > 0:
            self.ready[family] = self.now + spell.cooldown
            self.schedule(self.ready[family], EV_WAKE, family)
        # Seconds of your time the cast took before the pull; live_encounters.measure counts them in the pull.
        self.counts["before_cast"] = spell.cast_time * self.gcd_scale       # hasted as in combat (pull_sim)
        self._holy_wrath(spell)

    def _holy_shock(self, i, spell):
        """Holy Shock on enemy i: rolls Judgement's spell miss and the spell crit for 1.5 times, like Exorcism."""
        rng = self.rng_shock
        if rng.random() < self.tables[i]["judge_miss"]:
            return
        amount = rng.uniform(*spell.holy_range) + EXORCISM_COEFFICIENT * (self.sp + self._bonus(i))
        if rng.random() < self.spell_crit:
            amount *= 1.5
            self._own_crit()
        self._deal(i, amount, "holy_shock")
        self._items(i, "spell")
        self._grave(i)

    def _hammer(self, i):
        """Hammer of Wrath's hit at the end of its cast. It crits for twice the damage on the Holy spell crit
        chance (8 of 68 casts in the logs, all at 2.0 times)."""
        self.counts["hammers"] += 1
        rng = self.rng_hammer
        miss, size, crit = rng.random(), rng.random(), rng.random()
        if miss < self.tables[i]["judge_miss"]:
            return
        # The learned rank's range from its tooltip where the spell carries one; rank 1's measured range otherwise.
        spell = self.spells.get(HAMMER)
        low, high = spell.holy_range if spell is not None and spell.holy_range else (HAMMER_MIN, HAMMER_MAX)
        amount = low + (high - low) * size + HAMMER_COEFFICIENT * (self.sp + self._bonus(i))
        if crit < self.spell_crit:
            amount *= 2
            self._own_crit()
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
            assert self.stunned_until is not None
            self.stunned_until[i] = max(self.stunned_until[i], end)
            self.turned = i
            self.counts["turns"] += 1

    def _strike(self, i):
        a = self.a
        self.counts["strikes"] += 1
        if self.creed:
            self.creed_end = self.now + self.setup.iron_creed_seconds
        rng = self.rng_strike
        u, weapon, crit = rng.random(), rng.uniform(self.w_min, self.w_max), rng.random()
        outcome = self._melee_roll(i, False, u)
        if outcome != "hit":
            self.counts["out_" + outcome] += 1
            if outcome == "parry":
                self._hasten_mob(i)
            return
        weapon += self.strike_ap
        # Judgement of the Crusader adds C_HSTRIKE_TARGET of its value here, not the spell power coefficient
        amount = (a["HSTRIKE_WPN"] * weapon + a["HSTRIKE_BASE"] + a["C_HSTRIKE"] * self.sp
                  + a["C_HSTRIKE_TARGET"] * self._bonus(i)) * self.setup.strike_damage
        if crit < self.spell_crit + self.tables[i]["level_crit"]:
            amount *= 2
            self._own_crit()
        self._deal(i, amount, "holy_strike")
        self._vindicate(i)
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
            amount = a["HSHIELD_DMG"] + a["C_HSHIELD"] * (self.sp + self._bonus(i))
            # This hit (spell 456544) can crit, 73 of 370 at 1.5 times; none of 4,727 Holy Shield hits from blocks did.
            if self.rng_talent.random() < self.spell_crit:
                amount *= 1.5
                self._own_crit()
            self._deal(i, amount, "holy_shield")
        if self.refund > 0:
            if self.setup.shared_strike_refund:
                if self.now + EPS < self.refund_ready:
                    return
                self.refund_ready = self.now + self.refund_icd
            # All 160 landed Alcaz strikes logged Shield Specialization within 60 ms, none of eight avoids.
            # Count the cast even at full mana. The mana ledger already credits the talent once.
            self.counts["refunds"] += 1
            self.counts["strike_refunds"] += 1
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
            rng = self.rng_ground[i]
            inside, miss, crit = rng.random(), rng.random(), rng.random()
            if inside >= share:
                continue
            if miss < self.tables[i]["cons_miss"]:
                continue
            amount = base + a["C_CONS"] * (self.sp + self._bonus(i)) if rank <= 4 else extra
            if crit < self.spell_crit:
                amount *= a["CONS_CRIT_MULT"]
            self.counts["ground_hits"] += 1
            self._deal(i, amount, "consecration")
        self.ground_ticks -= 1
        if self.ground_ticks:
            self.schedule(self.now + self.setup.ground_interval, EV_TICK, self.ground_ver)
