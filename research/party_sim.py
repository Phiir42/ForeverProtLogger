"""Compare party survival, mana and time to kill when the tank attacks loose enemies.

    python -m research.party_sim run.txt
    python -m research.party_sim --details first.txt second.txt > inputs/party-sim.md
"""
import argparse
from collections import Counter, defaultdict
from dataclasses import replace
from itertools import groupby, product
from math import dist, isfinite
from types import SimpleNamespace

from model import pull_rules
from model.forever_prot_weights_model import ASSUMPTIONS, TALENTS
from pipeline import combatlog_lines as log
from pipeline import healer_observations, recorded_encounters, replay_validation
from pipeline.rotation_observations import SWING_EVENTS, mana_reading
from research import party_healer, party_ranks, party_returns, party_threat, party_windows
from research.party_battle import Action, Fight, Policy, Unit, labels, plans, simulate, summary


# Yards at which your attacks landed on the development logs. 99% of 11,107 swings were within 8.0 and 95% of
# 2,937 Judgements of Fury within 10.2.
MELEE_REACH, JUDGEMENT_REACH = 8, 10
POSITION_S = 4  # Judgement. An older position says nothing. An enemy's own swings renew it every 2 to 3 s.
# These landed on the target of your swing up to 0.1 s before for 69% (Touch of the Grave) to 100% of the hits.
PROCS = {"Seal of Fury", "Seal of Righteousness", "Fiery Weapon", "Windfury Totem", "Touch of the Grave"}
PROC_S = .1
ROLLS = 4  # Judgement. Sets of enemy target rolls in the range for one pull.
FOLLOW = Policy(targets=True, heals=True)


def _player(key, flags, me):
    return key == me or (key.startswith("Player-") and log.flag(flags) & party_threat.GROUP_FLAGS)


def _roster(events, me):
    # A player's own attacks, received attacks and heals identify combatants. Exclude bystanders,
    # pets and passive buff recipients. Keep a separate HP pool for every enemy, even of one species.
    party = {me: None}
    enemies: dict[str, None] = {}
    for e, _ in events:
        src, dst = _player(e.src, e.src_flags, me), _player(e.dst, e.dst_flags, me)
        if e.ev in log.DAMAGE_EVENTS or e.ev in log.MISS_EVENTS:
            if src and log.is_hostile_npc(e.dst, e.dst_flags):
                party[e.src] = enemies[e.dst] = None
            elif dst and log.is_hostile_npc(e.src, e.src_flags):
                enemies[e.src] = party[e.dst] = None
        elif src and dst and e.ev in healer_observations.HEAL_EVENTS:
            party[e.src] = party[e.dst] = None
    return list(party), list(enemies)


def _number(value):
    try:
        n = log.log_num(value)
        if n >= 0 and isfinite(n):
            return n
    except (ValueError, OverflowError):
        pass
    return None


def _heal(suffix):
    # incoming_healing documents the advanced heal suffix. Absorbs remove HP before the overheal check.
    if len(suffix) < 4 or suffix[0] in ("", "nil"):
        return None
    gross, over, absorbed = map(_number, (suffix[0], suffix[2], suffix[3]))
    if gross is None or over is None or absorbed is None:
        return None
    return max(0, gross - absorbed), max(0, gross - absorbed - over)


def _rates(start):
    # Match party_threat's tuning, default talents and Righteous Fury cases for the tank.
    values = ASSUMPTIONS
    if start < recorded_encounters.PRE_TUNING:
        values = dict(values, RF_ALL=recorded_encounters.PRE_TUNING_RF_ALL)
    setup = SimpleNamespace(values=values, talents=TALENTS)
    return [pull_rules.threat_multipliers(setup, active) for active in (False, True)]


class _Record:
    """Collect the measured outcomes separately from the initial conditions and attack opportunities."""

    def __init__(self, pull, events, me):
        self.pull, self.me = pull, me
        # The parser's displayed duration rounds to milliseconds. Spells and impacts use microseconds.
        self.end = round(pull["t_end"] - pull["t_start"], 6)
        self.party, self.enemies = _roster(events, me)
        self.actors = set(self.enemies + self.party)
        self.roles = party_threat.Pull(me, pull["n_attackers"], pull["health"]["max"])
        self.rates = _rates(pull["start"])
        self.events: list[Action] = []
        self.native: dict[int, int] = {}
        self.hits = defaultdict(list)
        self.heals = defaultdict(list)
        self.samples = defaultdict(list)
        self.opening: dict[str, Unit] = {}
        self.unknown_openings: set[str] = set()
        self.last_hp: dict[str, tuple[int, int]] = {}
        # HP, maximum and net logged change (see net) at a player's reading. Readings hold one timestamp.
        self.readings: dict[str, tuple[int, int, float]] = {}
        self.balances: dict[str, tuple[int, int, float]] = {}
        self.player_caps: dict[str, int] = {}
        self.mana: dict[str, tuple] = {}
        self.last_mana = {}
        self.low: dict[str, float] = {}
        self.damage = defaultdict(int)
        self.spent = defaultdict(int)
        self.dealt = defaultdict(int)
        self.restored = defaultdict(int)
        self.unknown_heals: set[str] = set()
        self.deaths: set[str] = set()
        player_markers: set[str] = set()
        self.off_tank = 0
        self.places: dict[str, tuple[tuple[float, float], float]] = {}  # Yards on the map and pull seconds.
        self.swung = (-1.0, "")  # Time and target of the tank's last swing.
        self.warnings: list[str] = []
        self.changed_enemy_cap = self.clipped = self.external = False
        caps: dict[str, float] = {}
        sacrifices = set()
        for when, group in groupby(events, key=lambda pair: pair[0].t):
            self.player_caps.clear()
            rows = list(group)
            changed = {e.dst for e, _ in rows if e.ev in log.DAMAGE_EVENTS or e.ev in healer_observations.HEAL_EVENTS
                       or e.ev in ("ENVIRONMENTAL_DAMAGE", "SWING_DAMAGE_LANDED")}
            for e, fury in rows:
                if e.spell_name == "Dark Sacrifice" and e.spell_id and e.src in self.party:
                    if e.ev == "SPELL_CAST_SUCCESS":
                        sacrifices.add((e.src, e.spell_id))
                    elif e.ev == "SPELL_PERIODIC_ENERGIZE" and e.src == e.dst:
                        if e.dst not in changed and (e.src, e.spell_id) in sacrifices:
                            self.spend_health(e)
                        # Even without an advanced block the tick invalidates the previous balance.
                        self.last_hp.pop(e.dst, None)
                if e.ev in ("UNIT_DIED", "PARTY_KILL"):
                    if e.dst in self.party:
                        player_markers.add(e.dst)
                    elif e.dst in self.enemies:
                        self.deaths.add(e.dst)
                self.collect(e, fury)
            # Use the final live reading at this timestamp, even if a buff changed twice.
            for key, cap in self.player_caps.items():
                if cap != caps.get(key, self.opening[key].cap):
                    caps[key] = cap
                    self.events.append(Action(round(when - pull["t_start"], 6), "max_hp", None, key, cap))
            self.reconcile(round(when - pull["t_start"], 6))
        # In the Maraudon fixture eight markers on one player across seven pulls have neither a
        # killing blow nor zero health. Preserve the measured minimum when neither confirms a death.
        self.deaths.update(k for k in player_markers if self.low.get(k) == 0)
        if player_markers - self.deaths:
            self.warnings.append("Unconfirmed player death markers excluded. No killing hit or zero health seen.")
        self.roles.identify_healer()
        self.healer = self.roles.healer
        self.kills, corrections, self.reason = party_windows.verified(
            self.enemies, self.opening, self.samples, self.hits, self.heals)
        for i, delta in corrections.items():
            self.events[i] = replace(self.events[i], amount=self.events[i].amount + delta)
        self.casts, self.costs = (), {}
        self.recovery: tuple[tuple[float, float], ...] = ()
        self.ranks: tuple[party_ranks.Direct, ...] = ()
        if self.healer:
            self.schedule(events)

    def spend_health(self, e):
        # 218 of 219 ticks had no tied hit. Infer the cost from adjacent live readings with
        # the same maximum. A trial can have a different balance when it pays this cost.
        prior = self.last_hp.get(e.dst)
        if not prior or not e.adv or e.adv[log.A_GUID] != e.dst:
            return
        hp = log.int_or_none(e.adv[log.A_HP])
        if hp and 0 < hp < prior[0] and log.int_or_none(e.adv[log.A_HPMAX]) == prior[1]:
            self.native[id(e)] = len(self.events)
            t = round(e.t - self.pull["t_start"], 6)
            self.events.append(Action(t, "health_cost", None, e.dst, prior[0] - hp))
            self.spent[e.dst] += prior[0] - hp

    def net(self, key):
        """HP gained from logged heals less logged hits and costs so far."""
        return self.restored[key] - self.damage[key] - self.spent[key]

    def unlogged(self, t, key, hp, cap, net):
        """Replay the part of a change in HP since the last reading that no logged hit or heal explains."""
        if key in self.balances:
            before, maximum, earlier = self.balances[key]
            # Keep the percentage when the maximum changes, as party_battle does.
            delta = hp - (before * cap / maximum + net - earlier)
            if abs(delta) >= 1:
                self.events.append(Action(t, "unlogged", None, key, delta))
        self.balances[key] = hp, cap, net

    def reconcile(self, t):
        # Of 144,158 development readings 9,878 differed by at least 1 HP (parser validation). The
        # largest group was 214 clean Life Taps, a median 14.5% of maximum health each. Others were
        # regeneration and hits the log listed just after the reading. Skip a reading followed by a
        # hit or heal at the same time, and zero, which the death rules judge.
        for key, (hp, cap, net) in self.readings.items():
            if hp and key not in self.deaths and net == self.net(key):
                self.unlogged(t, key, hp, cap, net)
        self.readings.clear()

    def schedule(self, events):
        self.costs = party_healer.payments(events, self.healer)
        start = self.pull["t_start"]
        self.casts, links = party_healer.recorded(events, self.healer, self.enemies, start, costs=self.costs)
        if self.healer in self.mana:
            pool = self.mana[self.healer][1]
            recovery = defaultdict(float)
            for t, amount, index in party_healer.credits(events, self.healer, start, links, self.costs):
                if index is None:
                    recovery[t] += amount
                else:
                    self.events.append(Action(t, "mana", None, self.healer, amount, cast=index))
            self.recovery = tuple(recovery.items())
            self.ranks = party_ranks.options(events, self.healer, start, pool)
        for event_id, i in self.native.items():
            if event_id in links:
                self.events[i] = replace(self.events[i], cast=links[event_id])
        for heal, damage in party_returns.grave_returns(events).items():
            i, j = self.native.get(heal), self.native.get(damage)
            if i is None or j is None or self.events[i].src != self.healer:
                continue
            hit = self.events[j]
            kind = "self_return" if hit.dst == self.healer else "passive"
            self.events[i] = replace(self.events[i], kind=kind, trigger=j)
            self.events[j] = replace(hit, trigger=j)

    def mult(self, e, fury):
        if e.src != self.me:
            return None
        if e.ev in healer_observations.HEAL_EVENTS:
            source = "heal"
        else:
            source = replay_validation.SOURCE_OF.get(e.spell_name, "item_holy" if e.school == 0x2 else "other")
        return self.rates[fury is True][source], self.rates[fury is not False][source]

    def sample(self, e, t):
        block = e.adv
        key = block[log.A_GUID]
        hp, cap = log.int_or_none(block[log.A_HP]), log.int_or_none(block[log.A_HPMAX])
        if hp is not None and cap and 0 <= hp <= cap:
            if key in self.enemies:
                self.samples[key].append(dict(t=t, hp=hp, max_hp=cap))
            else:
                self.last_hp[key] = hp, cap
                self.readings[key] = hp, cap, self.net(key)
            self.low[key] = min(self.low.get(key, 1), hp / cap)
            if key not in self.opening:
                # Advanced health is post-event (incoming_healing). Undo effective damage and healing
                # up to this sample, including the main swing before its LANDED copy.
                opening = hp + self.damage[key] - self.restored[key]
                if opening > 0 and key not in self.unknown_openings:
                    self.clipped |= opening > cap
                    self.opening[key] = Unit(key, min(opening, cap), cap)
            elif key in self.enemies:
                self.changed_enemy_cap |= cap != self.opening[key].cap
            elif self.low[key] > 0 and key not in self.deaths:
                # Buffs can drop on death. Their removal is not a change to replay on a survivor.
                self.player_caps[key] = cap
        else:
            self.last_hp.pop(key, None)
        if key in self.party:
            value, pool = mana_reading(e, key)
            if value is not None and pool and isfinite(pool):
                # 85 isolated healer casts showed the debit after this reading, none before
                # (parser validation). The higher starting balance tests the ambiguous cases.
                paid = e.ev == "SPELL_CAST_SUCCESS" and e.src == key
                cost = (party_healer.cast_cost(e) or 0) if paid else 0
                self.mana.setdefault(key, (value, pool, min(value + cost, pool)))
                self.last_mana[key] = (t, value, id(e) if paid else None)

    def place(self, e, t):
        try:
            spot = float(e.adv[log.A_X]), float(e.adv[log.A_Y])
        except (IndexError, TypeError, ValueError):
            return
        if spot != (0, 0):
            self.places[e.adv[log.A_GUID]] = spot, t

    def near(self, t, yards):
        """Enemies the tank could attack at this moment, as far as the log shows."""
        spots = {key: spot for key, (spot, when) in self.places.items() if t - when <= POSITION_S}
        if self.me not in spots:
            return frozenset()
        return frozenset(k for k in self.enemies if k in spots and dist(spots[self.me], spots[k]) <= yards)

    def collect(self, e, fury):
        t = round(e.t - self.pull["t_start"], 6)
        if e.adv:
            self.place(e, t)
        if e.dst in self.actors:
            src = e.src if e.src in self.actors else None
            if e.dst in self.party and (e.ev == "ENVIRONMENTAL_DAMAGE" or
                                        (src == e.dst and e.ev in log.DAMAGE_EVENTS)):
                self.fixed_damage(t, e)
            elif e.ev in log.DAMAGE_EVENTS or e.ev in log.MISS_EVENTS:
                if e.dst in self.enemies or src in self.enemies:
                    self.attack(t, e, src, fury)
            elif e.ev in healer_observations.HEAL_EVENTS:
                values = _heal(e.sfx)
                if src in self.party and e.dst in self.party:
                    self.roles.heals.append((t, src, e.dst, values[1] if values else None))
                if values is None:
                    self.unknown_heals.add(e.dst)
                else:
                    self.restored[e.dst] += values[1]
                    self.native[id(e)] = len(self.events)
                    if e.dst in self.enemies:
                        # The battle resolves damage before healing on a tie. Apply the same gross heal
                        # and cap there, even if the log recorded the heal before that hit.
                        self.heals[e.dst].append((t, values[0], src))
                    self.events.append(Action(t, "heal", src, e.dst, values[0], self.mult(e, fury)))
            # Only the target's next reading can establish remaining HP after a hit or heal.
            if e.ev in log.DAMAGE_EVENTS or e.ev in healer_observations.HEAL_EVENTS or e.ev == "ENVIRONMENTAL_DAMAGE":
                self.last_hp.pop(e.dst, None)
        if e.adv and e.adv[log.A_GUID] in self.actors:
            self.sample(e, t)

    def fixed_damage(self, t, e):
        """Damage to a player from the environment or from that player, inside the existing window."""
        amount = _number(e.sfx[0]) if e.sfx else None
        if not amount:
            return
        # Suffix field 2 was zero on 78 environmental hits, including the one death, and
        # negative on 1,722 self-hits. Only cap observed damage at a known preceding balance.
        effective = amount
        if e.adv and e.adv[log.A_GUID] == e.dst and log.int_or_none(e.adv[log.A_HP]) == 0:
            prior = self.last_hp.get(e.dst)
            if prior and prior[0] > 0 and prior[1] == log.int_or_none(e.adv[log.A_HPMAX]):
                effective = min(amount, prior[0])
            elif e.dst not in self.opening:
                self.unknown_openings.add(e.dst)
        self.damage[e.dst] += effective
        # Omitting the attacker keeps the hit out of threat and damage dealt. It still lands
        # on this player when the tank switches targets or the healer forgoes attacks.
        self.native[id(e)] = len(self.events)
        self.events.append(Action(t, "spell", None, e.dst, amount))

    def attack(self, t, e, src, fury):
        swing = e.ev in SWING_EVENTS
        self.off_tank += swing and e.dst in self.party and e.dst != self.me
        amount = log.damage_fields(e.sfx)["amount"] if e.ev in log.DAMAGE_EVENTS else 0
        over = log.int_or_none(e.sfx[2]) if e.ev in log.DAMAGE_EVENTS and len(e.sfx) > 2 else None
        effective = max(0, amount - max(0, over or 0))
        if over is not None and over >= 0:
            if e.dst in self.balances and e.dst not in self.deaths:
                # The damage of a killing blow before overkill is the health that was left.
                self.unlogged(max(0, round(t - .000001, 6)), e.dst, effective, self.balances[e.dst][1], self.net(e.dst))
            self.deaths.add(e.dst)
        self.damage[e.dst] += effective
        if src in self.party:
            self.dealt[src] += effective
        # Damage to the same enemy from outside this roster still removes HP, without a modeled target or threat.
        if src is None:
            self.external = True
        if src in self.enemies and e.dst in self.enemies:
            # A fixed target keeps its original damage source. A dead enemy cannot land this hit.
            swing = False
        index = len(self.events)
        self.native[id(e)] = index
        if e.dst in self.enemies and e.ev in log.DAMAGE_EVENTS:
            self.hits[e.dst].append((index, (t, e.src == self.me, amount, over if over is not None else -1)))
        kind, reach, taunt = "swing" if swing else "spell", None, False
        if src == self.me and e.dst in self.enemies:
            if swing:
                self.swung = t, e.dst
                reach = self.near(t, MELEE_REACH)
            elif e.spell_name in PROCS and self.swung[1] == e.dst and t - self.swung[0] <= PROC_S:
                kind = "proc"
            elif e.spell_name == "Holy Strike":
                kind, reach = "aimed", self.near(t, MELEE_REACH)
            elif (e.spell_name or "").startswith("Judgement of "):
                kind, reach = "aimed", self.near(t, JUDGEMENT_REACH)
                taunt = e.spell_name == "Judgement of Fury" and e.ev in log.DAMAGE_EVENTS
        self.events.append(Action(t, kind, src, e.dst, amount, self.mult(e, fury),
                                  overkill=max(0, over or 0), taunt=taunt, reach=reach))

    def observed(self):
        names = labels(self.party, self.me, self.healer)
        members = [dict(label=names[k], low=0 if k in self.deaths else self.low.get(k), taken=self.damage[k],
                        healed=None if k in self.unknown_heals else self.restored[k], dealt=self.dealt[k],
                        died=k in self.deaths) for k in self.party]
        spent = sum(self.costs.values()) if self.healer and None not in self.costs.values() else None
        result = summary(members, len(self.deaths.intersection(self.enemies)), self.off_tank, spent)
        end = max(self.kills, default=None)
        result.update(status="clear" if self.kills else "window", seconds=end, kill_times=list(self.kills))
        if self.healer:
            result["healer_attacks"] = sum(a.src == self.healer and a.kind in ("swing", "spell") for a in self.events)
            for category, offensive in (("healer_offense_spent", True), ("healer_utility_spent", False)):
                costs = [c.cost for c in self.casts if c.offensive == offensive and not c.heal]
                result[category] = None if None in costs else sum(costs)
            if self.healer in self.last_mana:
                t, value, event = self.last_mana[self.healer]
                limit = end if end is not None else self.end
                result["healer_recovered"] = sum(amount for when, amount in self.recovery if when <= limit)
                result["healer_recovered"] += sum(a.amount for a in self.events if a.kind == "mana" and a.t <= limit)
                cost = self.costs.get(event) if event is not None else 0
                # Stale readings cannot tell us the final mana after regeneration or later casts.
                if t == limit and cost is not None and value >= cost:
                    result["healer_left"] = value - cost
        return result

    def encounter(self):
        if len(self.party) < 2:
            self.warnings.append("No other party player identified.")
            return None
        if not self.enemies:
            self.warnings.append("No enemy exchange identified.")
            return None
        if self.unknown_heals:
            self.warnings.append("Unreadable healing prevents reconstruction.")
            return None
        if self.actors - self.opening.keys():
            self.warnings.append("Missing opening health for at least one participant.")
            return None
        if self.clipped:
            self.warnings.append("Opening health capped at the first recorded maximum.")
        if self.changed_enemy_cap:
            self.warnings.append("Enemy maximum health changed. Estimates keep the first maximum for each enemy.")
        if self.external:
            self.warnings.append("Some enemy damage has no party source. It adds no threat.")
        if any(e.rates and e.rates[0] != e.rates[1] for e in self.events):
            self.warnings.append("Righteous Fury initially unknown. Main estimates assume it was active.")
        mana, pool, high = self.mana.get(self.healer, (None, None, None))
        profile = None
        if self.healer is None:
            self.warnings.append("No unique healer. Recorded heals only.")
        elif pool is None:
            self.warnings.append("Healer mana unknown. Recorded heals only.")
        else:
            if high != mana:
                self.warnings.append("First healer mana came from a paid cast. The range tests both payment orders.")
            heals = [dict(src=src, amount=amount) for _, src, dst, amount in self.roles.heals
                     if dst == self.me and src != self.me]
            profile = healer_observations.healer_on(self.pull["start"], heals)
        members = tuple(self.opening[k] for k in self.party)
        enemies = tuple(self.opening[k] for k in self.enemies)
        return Fight(members, enemies, tuple(self.events), max(self.kills, default=self.end),
                     self.healer, mana, pool, profile, high, kills=self.kills, casts=self.casts,
                     recovery=self.recovery, ranks=self.ranks)

    def row(self):
        p = self.pull
        fight = self.encounter()
        row = dict(index=p["index"], start=p["start"], zone=p["zone"], seconds=p["duration_s"],
                   enemies=len(self.enemies), dynamic_reason=self.reason,
                   observed=self.observed(), model=None, replay=None, alternative=None, group_delta_range=None,
                   warnings=self.warnings)
        if fight:
            row["model"] = simulate(fight)
            row["replay"], row["alternative"], row["group_delta_range"] = compare(fight)
            kills = min(row[key]["kills"] for key in ("model", "replay", "alternative"))
            if not self.kills and kills < len(self.enemies):
                self.warnings.append("Enemies remained alive at the end of at least one estimate.")
        return row


def compare(fight):
    """Follow the log, then let the tank attack loose enemies with the same luck.

    The range repeats this with earlier and later healer thresholds, both unknown aura states, uncertain mana,
    a healer who makes no attacks and other rolls for the enemies' targets.
    """
    fury = (True, False) if any(e.rates and e.rates[0] != e.rates[1] for e in fight.events) else (True,)
    timings = (.5, .25, .75) if fight.profile else (.5,)
    budgets = [fight.mana]
    if fight.mana_high is not None and fight.mana_high != fight.mana:
        budgets.append(fight.mana_high)
    # Removing every healer attack is an extreme sensitivity case. The central pair keeps them all.
    # A projectile that has yet to land has already used time and mana.
    offense = fight.profile and fight.healer and (any(c.offensive for c in fight.casts) or any(
        e.src == fight.healer and e.kind in ("swing", "spell") for e in fight.events))
    cases = [(replace(fight, mana=mana), replace(FOLLOW, fury=active, timing=timing, replay_healer_attacks=replay))
             for active, timing, mana, replay in product(fury, timings, budgets, (True, False) if offense else (True,))]
    pairs = [plans(*case) for case in cases + [(fight, replace(FOLLOW, seed=seed)) for seed in range(1, ROLLS)]]
    # A shorter exposure due to a wipe or a time limit cannot establish a saving.
    if fight.kills and any(r["status"] != "clear" for trials in pairs for r in trials):
        return *pairs[0], None
    differences = [alternative["group_damage"] - base["group_damage"] for base, alternative in pairs]
    return *pairs[0], [min(differences), max(differences)]


def record(pull, core, tail, me):
    """Reconstruct one native window, longer or shorter where the log verifies the last kill elsewhere."""
    extension = party_windows.continuation(tail, *_roster(core, me))
    result = _Record(pull, core + extension, me)
    if extension and not result.kills:
        reason = result.reason
        result = _Record(pull, core, me)
        # An ambiguous second killing blow also disqualifies the earlier timing.
        result.kills, result.reason = (), reason
    if result.kills and max(result.kills) < result.end:
        # Late ticks can keep the tank window open past the final kill. Do not charge the
        # observed healer for post-fight casts that the simulation has no chance to perform.
        end = max(result.kills)
        trimmed = [(e, aura) for e, aura in core if round(e.t - pull["t_start"], 6) <= end]
        earlier = _Record(pull, trimmed, me)
        if earlier.enemies == result.enemies and earlier.kills == result.kills:
            result = earlier
        else:
            result.kills, result.reason = (), "Evidence for opening health arrived after the last kill."
    end = max(result.kills, default=result.end)
    later = [(e, aura) for e, aura in core + tail if round(e.t - pull["t_start"], 6) > end]
    result.deaths |= party_windows.late_deaths(later, result.party)
    return result


def viewer_rows(path, consts):
    """One anonymous row per native pull. Match the local replay by the parser's start and zero-based index."""
    me = consts["character"]["guid"]
    for pull, core, tail in party_windows.windows(path, consts):
        yield record(pull, core, tail, me).row()


def _amount(value):
    return "unknown" if value is None else f"{value:,.0f}"


def report(rows, details=False):
    """Compare only paired windows. Keep player and log names out of both output formats."""
    paired = [r for r in rows if r["model"]]
    clears = [r for r in paired if all(r[k]["status"] == "clear" for k in ("replay", "alternative"))]
    lines = ["# Party simulation", "", f"Compared {len(paired)} of {len(rows)} recorded pulls. "
             f"The replay and the switch both finished all enemies on {len(clears)} verified pulls.",
             "The last kill ends a complete fight. A window ends at your last exchange when the log cannot "
             "establish every kill. Group damage excludes you.", ""]
    cases = (("observed", "Log"), ("model", "Forecast"), ("replay", "Replay"), ("alternative", "Switch"))
    if paired:
        lines += ["| All comparisons | Player deaths | Kills | Group damage | Swings at others |",
                  "|---|---:|---:|---:|---:|"]
        for key, title in cases:
            fields = ["deaths", "kills", "group_damage", "off_tank_swings"]
            totals = [_amount(sum(r[key][field] for r in paired)) for field in fields]
            lines.append(f"| {title} | " + " | ".join(totals) + " |")
        error = sum(abs(r["model"]["group_damage"] - r["observed"]["group_damage"]) for r in paired)
        lines += ["", f"Mean absolute error in forecast group damage was {error / len(paired):,.1f} HP per pull.",
                  "The forecast chooses every enemy target and heal by rule. The replay follows the log. The switch "
                  "follows it too, except that your attacks go to enemies in reach that are on a teammate. "
                  "Its change in group damage is relative to the replay. The range varies healer timing, "
                  "uncertain opening mana, unknown Righteous Fury and the rolls for enemy targets. It also tests "
                  "omitting all attacks by the modeled healer. It does not measure confidence.", "",
                  "| Pull | Log end | Forecast end | Switch end | Moved attacks | Change in group damage | Range |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for number, r in enumerate(rows, 1):
            if r["model"]:
                spread = r["group_delta_range"]
                limits = f"{spread[0]:+,.0f} to {spread[1]:+,.0f}" if spread else "unknown"
                ends = " | ".join(_end(r[k]) for k in ("observed", "model", "alternative"))
                delta = r["alternative"]["group_damage"] - r["replay"]["group_damage"]
                comparable = all(r[k]["status"] in ("clear", "window") for k in ("replay", "alternative"))
                change = f"{delta:+,.0f}" if comparable else "unknown"
                lines.append(f"| {number} | {ends} | {r['alternative']['redirects']} | {change} | {limits} |")
    lines += ["", "The log counts a player death on a killing hit or a death marker with zero health. "
              "Estimated threat sets the chance that an enemy changes target. A swing at a different player "
              "changes its damage by a measured ratio. "
              "In the forecast, healer attacks and utility compete with generated heals for cast time and mana. "
              "Every trial uses estimated mana gains. The simulation omits walking and other players' "
              "threat modifiers. These estimates do not determine advice.", ""]
    for warning, n in Counter(w for row in rows for w in row["warnings"]).items():
        lines.append(f"- {warning} ({n} of {len(rows)})")
    if details:
        for number, r in enumerate(rows, 1):
            lines += ["", f"## Pull {number} ({r['seconds']:g} s)", "", *r["warnings"], "",
                      "| Case | Player | Lowest HP | Damage taken | Healing received | Damage dealt | Death |",
                      "|---|---|---:|---:|---:|---:|---|"]
            for key, title in cases:
                if r[key]:
                    for m in r[key]["members"]:
                        low = "unknown" if m["low"] is None else f"{m['low']:.1%}"
                        lines.append(f"| {title} | {m['label']} | {low} | {_amount(m['taken'])} | "
                                     f"{_amount(m['healed'])} | {_amount(m['dealt'])} | "
                                     f"{'yes' if m['died'] else 'no'} |")
            lines += ["", "Healer mana spent on healing, attacks and utility", ""]
            for key, title in cases:
                if r[key]:
                    side = r[key]
                    lines.append(f"- {title} spent {_amount(side['healer_spent'])} mana. Estimated recovery "
                                 f"was {_amount(side.get('healer_recovered'))} mana.")
    return "\n".join(lines)


def _end(side):
    return side["status"] if side["seconds"] is None else f"{side['status']} at {side['seconds']:.2f} s"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", nargs="+", help="advanced Forever combat logs")
    parser.add_argument("--guid", help="protection paladin's GUID")
    parser.add_argument("--details", action="store_true", help="show each party member in each pull")
    args = parser.parse_args(argv)
    consts = log.read_constants()
    if args.guid:
        consts["character"] = {"guid": args.guid}
    print(report([row for path in args.logs for row in viewer_rows(path, consts)], args.details))


if __name__ == "__main__":
    main()
