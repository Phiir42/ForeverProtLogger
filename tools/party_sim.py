"""Compare party outcomes and tank melee targets inside recorded Forever pull windows.

    python -m tools.party_sim run.txt
    python -m tools.party_sim --details first.txt second.txt > inputs/party-sim.md
"""
import argparse
from collections import Counter
from dataclasses import replace
from itertools import product
from math import isfinite
from types import SimpleNamespace

from model import pull_rules
from model.forever_prot_weights_model import ASSUMPTIONS, TALENTS
from pipeline import combatlog_lines as log
from pipeline import combatlog_pulls, healer_observations, recorded_encounters, replay_validation
from pipeline.rotation_observations import SWING_EVENTS, mana_reading
from tools import party_threat
from tools.party_battle import Action, Fight, Policy, Unit, labels, simulate, summary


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
        self.party, self.enemies = _roster(events, me)
        self.actors = set(self.enemies + self.party)
        self.roles = party_threat.Pull(me, pull["n_attackers"], pull["health"]["max"])
        self.rates = _rates(pull["start"])
        self.events: list[Action] = []
        self.opening: dict[str, Unit] = {}
        self.mana: dict[str, tuple] = {}
        self.costs: Counter[str] = Counter()
        self.unknown_costs: set[str] = set()
        self.low: dict[str, float] = {}
        self.damage: Counter[str] = Counter()
        self.dealt: Counter[str] = Counter()
        self.restored: Counter[str] = Counter()
        self.unknown_heals: set[str] = set()
        self.deaths: set[str] = set()
        player_markers: set[str] = set()
        self.off_tank = 0
        self.warnings: list[str] = []
        self.changed_cap = self.clipped = self.external = False
        for e, fury in events:
            if e.ev in ("UNIT_DIED", "PARTY_KILL"):
                if e.dst in self.party:
                    player_markers.add(e.dst)
                elif e.dst in self.enemies:
                    self.deaths.add(e.dst)
            self.collect(e, fury)
        # In the Maraudon fixture eight markers on one player across seven pulls have neither a
        # killing blow nor zero health. Preserve the measured minimum when neither confirms a death.
        self.deaths.update(k for k in player_markers if self.low.get(k) == 0)
        if player_markers - self.deaths:
            self.warnings.append("Unconfirmed player death markers excluded. No killing hit or zero health seen.")
        self.roles.identify_healer()
        self.healer = self.roles.healer

    def mult(self, e, fury):
        if e.src != self.me:
            return None
        if e.ev in healer_observations.HEAL_EVENTS:
            source = "heal"
        else:
            source = replay_validation.SOURCE_OF.get(e.spell_name, "item_holy" if e.school == 0x2 else "other")
        return self.rates[fury is True][source], self.rates[fury is not False][source]

    def sample(self, e):
        block = e.adv
        key = block[log.A_GUID]
        hp, cap = log.int_or_none(block[log.A_HP]), log.int_or_none(block[log.A_HPMAX])
        if hp is not None and cap and 0 <= hp <= cap:
            self.low[key] = min(self.low.get(key, 1), hp / cap)
            if key not in self.opening:
                # Advanced health is post-event (incoming_healing). Undo effective damage and healing
                # up to this sample, including the main swing before its LANDED copy.
                opening = hp + self.damage[key] - self.restored[key]
                if opening > 0:
                    self.clipped |= opening > cap
                    self.opening[key] = Unit(key, min(opening, cap), cap)
            else:
                self.changed_cap |= cap != self.opening[key].cap
        if key in self.party and key not in self.mana:
            value, pool = mana_reading(e, key)
            if value is not None and pool and isfinite(pool):
                # config/constants.yaml places the reading before payment. recovery.Reading.before_cast
                # places it after. Keep the first value and test adding back the possible debit separately.
                cost = self.costs[key] if e.ev == "SPELL_CAST_SUCCESS" and e.src == key else 0
                self.mana[key] = (value, pool, min(value + cost, pool))

    def collect(self, e, fury):
        t = round(e.t - self.pull["t_start"], 3)
        if e.ev == "SPELL_CAST_SUCCESS" and e.src in self.party:
            cost = None
            if e.adv and e.adv[log.A_GUID] == e.src and log.int_or_none(e.adv[log.A_PTYPE]) == 0:
                cost = _number(e.adv[log.A_COST])
            if cost is None:
                self.unknown_costs.add(e.src)
            else:
                self.costs[e.src] += cost
        if e.dst in self.actors:
            src = e.src if e.src in self.actors else None
            if e.ev in log.DAMAGE_EVENTS or e.ev in log.MISS_EVENTS:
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
                    self.events.append(Action(t, "heal", src, e.dst, values[0], self.mult(e, fury)))
        if e.adv and e.adv[log.A_GUID] in self.actors:
            self.sample(e)

    def attack(self, t, e, src, fury):
        swing = e.ev in SWING_EVENTS
        self.off_tank += swing and e.dst in self.party and e.dst != self.me
        amount = log.damage_fields(e.sfx)["amount"] if e.ev in log.DAMAGE_EVENTS else 0
        over = log.int_or_none(e.sfx[2]) if e.ev in log.DAMAGE_EVENTS and len(e.sfx) > 2 else None
        if over is not None and over >= 0:
            self.deaths.add(e.dst)
        effective = max(0, amount - max(0, over or 0))
        self.damage[e.dst] += effective
        if src in self.party:
            self.dealt[src] += effective
        # Damage to the same enemy from outside this roster still removes HP, without a modeled target or threat.
        if src is None or (src in self.enemies and e.dst in self.enemies):
            self.external = True
            src = None
        self.events.append(Action(t, "swing" if swing else "spell", src, e.dst, amount, self.mult(e, fury)))

    def observed(self):
        names = labels(self.party, self.me, self.healer)
        members = [dict(label=names[k], low=0 if k in self.deaths else self.low.get(k), taken=self.damage[k],
                        healed=None if k in self.unknown_heals else self.restored[k], dealt=self.dealt[k],
                        died=k in self.deaths) for k in self.party]
        spent = self.costs[self.healer] if self.healer and self.healer not in self.unknown_costs else None
        return summary(members, len(self.deaths.intersection(self.enemies)), self.off_tank, spent)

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
        if self.changed_cap:
            self.warnings.append("Maximum health changed. Estimates keep each first maximum.")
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
        return Fight(members, enemies, tuple(self.events), self.pull["duration_s"], self.healer,
                     mana, pool, profile, high)

    def row(self):
        p = self.pull
        fight = self.encounter()
        row = dict(index=p["index"], start=p["start"], seconds=p["duration_s"], enemies=len(self.enemies),
                   observed=self.observed(), model=None, alternative=None, group_delta_range=None,
                   warnings=self.warnings)
        if fight:
            row["model"], row["alternative"], row["group_delta_range"] = compare(fight)
            if min(row[key]["kills"] for key in ("model", "alternative")) < len(self.enemies):
                self.warnings.append("Enemies remained alive at the end of at least one estimate.")
        return row


def compare(fight):
    """Vary one tank decision on the same opportunities, repeating with earlier and later healer thresholds,
    both unknown aura states, uncertain mana and the healer spending all its time healing.
    """
    fury = (True, False) if any(e.rates and e.rates[0] != e.rates[1] for e in fight.events) else (True,)
    timings = (.5, .25, .75) if fight.profile else (.5,)
    pairs = []
    budgets = [fight.mana]
    if fight.mana_high is not None and fight.mana_high != fight.mana:
        budgets.append(fight.mana_high)
    # Removing every healer attack is an extreme sensitivity case. The central pair keeps them all.
    offense = fight.profile and fight.healer and any(
        e.src == fight.healer and e.kind in ("swing", "spell") for e in fight.events)
    for active, timing, mana, replay in product(fury, timings, budgets, (True, False) if offense else (True,)):
        policy = Policy(fury=active, timing=timing, replay_healer_attacks=replay)
        case = replace(fight, mana=mana)
        pairs.append((simulate(case, policy), simulate(case, replace(policy, rescue=True))))
    differences = [alt["group_damage"] - model["group_damage"] for model, alt in pairs]
    return *pairs[0], [min(differences), max(differences)]


def viewer_rows(path, consts):
    """One anonymous row per native pull. Match the local replay by the parser's start and zero-based index."""
    me = consts["character"]["guid"]
    pulls = iter(combatlog_pulls.Parser(consts).run(path))
    p = next(pulls, None)
    if p is None:
        return
    stats = dict(events=Counter(), unexpected_layout=Counter(), bad_lines=0)
    events = []
    fury = None
    for e in log.iter_events(path, stats):
        while e.t > p["t_end"]:
            yield _Record(p, events, me).row()
            events = []
            p = next(pulls, None)
            if p is None:
                return
        if e.ev == "COMBAT_LOG_VERSION":
            fury = None
        if e.dst == me and e.spell_name == consts["names"]["righteous_fury"]:
            if e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH"):
                fury = True
            elif e.ev == "SPELL_AURA_REMOVED":
                fury = False
        if e.t >= p["t_start"]:
            events.append((e, fury))
    yield _Record(p, events, me).row()


def _amount(value):
    return "unknown" if value is None else f"{value:,.0f}"


def report(rows, details=False):
    """Compare only paired windows. Keep player and log names out of both output formats."""
    paired = [r for r in rows if r["model"]]
    lines = ["# Party simulation", "", f"Compared {len(paired)} of {len(rows)} recorded pulls.",
             "Each comparison ends at your last hostile exchange. Group damage excludes you. "
             "A surviving enemy at that point has no estimated kill time.", ""]
    cases = (("observed", "Log"), ("model", "Model"), ("alternative", "Change melee target"))
    if paired:
        lines += ["| Paired windows | Player deaths | Kills | Group damage | Swings at others |",
                  "|---|---:|---:|---:|---:|"]
        for key, title in cases:
            fields = ["deaths", "kills", "group_damage", "off_tank_swings"]
            totals = [_amount(sum(r[key][field] for r in paired)) for field in fields]
            lines.append(f"| {title} | " + " | ".join(totals) + " |")
        error = sum(abs(r["model"]["group_damage"] - r["observed"]["group_damage"]) for r in paired)
        lines += ["", f"Mean absolute error in modeled group damage was {error / len(paired):,.1f} HP per pull.",
                  "The alternative moves your next melee swing to an enemy targeting a teammate. "
                  "Its change in group damage is relative to the model. The range varies healer timing, "
                  "uncertain opening mana and unknown Righteous Fury. It also tests omitting all attacks by the "
                  "modeled healer. It does not measure confidence.", "",
                  "| Pull | Changed swings | Change in group damage | Range |",
                  "|---|---:|---:|---:|"]
        for number, r in enumerate(rows, 1):
            if r["model"]:
                lo, hi = r["group_delta_range"]
                delta = r["alternative"]["group_damage"] - r["model"]["group_damage"]
                lines.append(f"| {number} | {r['alternative']['redirects']} | {delta:+,.0f} | "
                             f"{lo:+,.0f} to {hi:+,.0f} |")
    lines += ["", "The log counts a player death on a killing hit or a death marker with zero health. "
              "Highest estimated threat takes each swing. A changed target keeps the original damage or miss. "
              "Both main estimates keep the healer's recorded attacks. They can overlap a generated heal. "
              "Only direct heals and Renew cost the healer time and mana in the model. No regeneration, range, "
              "taunts or other players' threat modifiers are modeled. These estimates do not determine advice.", ""]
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
            lines += ["", "Healer mana spent (all logged casts or modeled heals only)", ""]
            for key, title in cases:
                if r[key]:
                    lines.append(f"- {title} {_amount(r[key]['healer_spent'])}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("logs", nargs="+", help="advanced Forever combat logs")
    parser.add_argument("--guid", help="protection paladin's GUID")
    parser.add_argument("--details", action="store_true", help="show each party member in each pull")
    args = parser.parse_args(argv)
    consts = log.read_constants()
    if args.guid:
        consts["character"]["guid"] = args.guid
    print(report([row for path in args.logs for row in viewer_rows(path, consts)], args.details))


if __name__ == "__main__":
    main()
