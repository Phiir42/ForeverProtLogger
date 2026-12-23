"""Print enemy swing targets, party threat estimates and healer pressure from advanced Forever combat logs.

    python -m research.party_threat run.txt
    python -m research.party_threat --details first.txt second.txt
    python -m research.party_threat --guid Player-... --details run.txt > inputs/party-threat.md

Use the character in config/constants.yaml unless --guid selects another protection paladin. Give each log once.
The report uses the native parser's pull windows, including the last exchange involving you. It cannot see an
enemy's earlier target or a later return outside that window. A change of swing target can have causes other than
threat. The report makes no recommendation and writes no tables.
"""
import argparse
import math
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from itertools import groupby, pairwise
from types import SimpleNamespace

from model import pull_rules
from model.forever_prot_weights_model import ASSUMPTIONS, TALENTS
from pipeline import combatlog_lines as log
from pipeline import combatlog_pulls, debuff_lines, healer_observations, recorded_encounters, replay_validation
from pipeline.rotation_observations import SWING_EVENTS

# Affiliation bits are relative to the player who recorded the log, even when --guid selects a party member.
GROUP_FLAGS = sum(debuff_lines.GROUP)


@dataclass
class Turn:
    """Consecutive swings at one player. A missing target breaks the sequence."""
    t: float
    target: str | None
    mine: tuple[float, float] | None = (0, 0)
    theirs: float | None = 0
    hit_before: bool = False
    swings: int = 0
    damage: int = 0
    return_s: float | None = None


@dataclass
class Enemy:
    turns: list[Turn] = field(default_factory=list)
    damage: Counter[str] = field(default_factory=Counter)
    mine_low: float = 0
    mine_high: float = 0
    party: Counter[str] = field(default_factory=Counter)
    unknown_heals: set[str] = field(default_factory=set)
    hit: bool = False

    def switches(self, me):
        return [b for a, b in pairwise(self.turns) if a.target == me and b.target not in (None, me)]

    def first_party(self, me):
        return bool(self.turns) and self.turns[0].target not in (None, me)

    def swing(self, t, target, me, swings, damage):
        if not self.turns or self.turns[-1].target != target:
            if target == me:
                for previous in reversed(self.turns):
                    if previous.target in (None, me):
                        break
                    previous.return_s = round(t - previous.t, 3)
            mine = None if me in self.unknown_heals else (self.mine_low, self.mine_high)
            theirs = None if target in self.unknown_heals else self.party[target]
            self.turns.append(Turn(t, target, mine, theirs, self.hit))
        self.turns[-1].swings += swings
        self.turns[-1].damage += damage


@dataclass
class Pull:
    me: str
    attackers: int
    max_hp: int | None
    enemies: dict[str, Enemy] = field(default_factory=dict)
    heals: list[tuple[float, str, str, float | None]] = field(default_factory=list)
    first_hit: dict[str, float] = field(default_factory=dict)
    healer: str | None = None

    def identify_healer(self):
        # As in healer_observations.healer_of, by effective healing on you. Ties and pure overheal give no role.
        by: Counter[str] = Counter()
        for _, src, dst, amount in self.heals:
            if dst == self.me and src != self.me:
                if amount is None:
                    return
                by[src] += amount
        top = by.most_common(2)
        if top and top[0][1] > 0 and (len(top) == 1 or top[0][1] > top[1][1]):
            self.healer = top[0][0]

    @property
    def switches(self):
        return sum(len(enemy.switches(self.me)) for enemy in self.enemies.values())

    @property
    def first_party(self):
        return sum(enemy.first_party(self.me) for enemy in self.enemies.values())

    @property
    def healer_damage(self):
        if self.healer is None:
            return None
        return sum(enemy.damage[self.healer] for enemy in self.enemies.values())

    @property
    def pressured(self):
        if not self.max_hp or self.healer is None:
            return None
        return self.healer_damage >= healer_observations.HEALER_ATTACKED * self.max_hp

    @property
    def healing_after_hit(self):
        """Effective healing on you, the healer and other players after the first enemy damage to the healer."""
        if self.healer is None or self.healer not in self.first_hit:
            return None
        by: Counter[str] = Counter()
        for t, src, dst, amount in self.heals:
            if src == self.healer and t > self.first_hit[src]:
                if amount is None:
                    return None
                by[dst] += amount
        you, own = by[self.me], by[self.healer]
        return you, own, by.total() - you - own


def _player(guid, flags, me):
    return guid == me or (guid.startswith("Player-") and bool(log.flag(flags) & GROUP_FLAGS))


def _effective_heal(fields):
    """Use the same advanced heal suffix and effective amount as fpl_logs.record_resolve."""
    if len(fields) < 4 or fields[0] in ("", "nil"):
        return None
    try:
        raw, over, absorbed = (log.log_num(fields[i]) for i in (0, 2, 3))
    except ValueError:
        return None
    if all(math.isfinite(v) and v >= 0 for v in (raw, over, absorbed)):
        return max(0, raw - over - absorbed)
    return None


def _amount(e):
    return log.damage_fields(e.sfx)["amount"] if e.ev in log.DAMAGE_EVENTS else 0


class _Fight:
    """Estimate threat since the start of this window, separately for each enemy and player."""

    def __init__(self, p, me):
        self.pull = Pull(me, p["n_attackers"], p["health"]["max"])
        self.start = p["t_start"]
        self.active: set[str] = set()
        self.dead: set[str] = set()
        self.outside: dict[str, Enemy] = {}
        values = ASSUMPTIONS
        if p["start"] < recorded_encounters.PRE_TUNING:
            values = dict(values, RF_ALL=recorded_encounters.PRE_TUNING_RF_ALL)
        setup = SimpleNamespace(values=values, talents=TALENTS)
        self.mult = {on: pull_rules.threat_multipliers(setup, on) for on in (False, True)}

    def enemy(self, guid):
        if guid not in self.pull.enemies:
            self.pull.enemies[guid] = self.outside.pop(guid, None) or Enemy()
        return self.pull.enemies[guid]

    def swings(self, t, events):
        # No attack, heal or retaliation stamped at the swing's own time can explain its target.
        by_enemy: dict[str, list] = defaultdict(list)
        for e in events:
            if e.ev in SWING_EVENTS and log.is_hostile_npc(e.src, e.src_flags):
                by_enemy[e.src].append(e)
        for guid, swings in by_enemy.items():
            first = swings[0]
            known = _player(first.dst, first.dst_flags, self.pull.me)
            target = first.dst if known and all(e.dst == first.dst for e in swings) else None
            if guid in self.pull.enemies or any(_player(e.dst, e.dst_flags, self.pull.me) for e in swings):
                enemy = self.enemy(guid)
            else:
                enemy = self.outside.setdefault(guid, Enemy())
            enemy.swing(t, target, self.pull.me, len(swings), sum(_amount(e) for e in swings))

    def credit(self, enemy, src, amount, source, fury):
        if src == self.pull.me:
            # Keep both possibilities for damage dealt before the first observed Righteous Fury state.
            enemy.mine_low += amount * self.mult[fury is True][source]
            enemy.mine_high += amount * self.mult[fury is not False][source]
        else:
            # Unmeasured for the party. As in pull_sim, one threat per point of damage before modifiers.
            enemy.party[src] += amount * (pull_rules.HEAL_THREAT if source == "heal" else 1)

    def heal(self, t, e, fury):
        if not (_player(e.src, e.src_flags, self.pull.me) and _player(e.dst, e.dst_flags, self.pull.me)):
            return
        amount = _effective_heal(e.sfx)
        self.pull.heals.append((t, e.src, e.dst, amount))
        # The log has no engagement list. Approximate it by enemies already in exchanges with the group
        # and without a recorded death. Never split an early heal over enemies that appear later.
        alive = self.active - self.dead
        for guid in alive:
            enemy = self.pull.enemies[guid]
            if amount is None:
                enemy.unknown_heals.add(e.src)
            else:
                self.credit(enemy, e.src, amount / len(alive), "heal", fury)

    def exchange(self, t, e, fury):
        me = self.pull.me
        if _player(e.dst, e.dst_flags, me) and log.is_hostile_npc(e.src, e.src_flags):
            self.active.add(e.src)
            enemy = self.enemy(e.src)
            amount = _amount(e)
            enemy.damage[e.dst] += amount
            if amount > 0:
                self.pull.first_hit.setdefault(e.dst, t)
        elif _player(e.src, e.src_flags, me) and log.is_hostile_npc(e.dst, e.dst_flags):
            self.active.add(e.dst)
            enemy = self.enemy(e.dst)
            amount = _amount(e)
            enemy.hit |= e.src == me and amount > 0
            # The advanced log's Holy school mask is 0x2. Keep the simulator's spell-specific modifiers.
            source = replay_validation.SOURCE_OF.get(e.spell_name, "item_holy" if e.school == 0x2 else "other")
            self.credit(enemy, e.src, amount, source, fury)

    def death(self, t, guid):
        if guid.startswith("Player-"):
            for enemy in self.pull.enemies.values():
                if enemy.turns and enemy.turns[-1].target == guid:
                    enemy.turns.append(Turn(t, None))
                if guid == self.pull.me:
                    enemy.mine_low = enemy.mine_high = 0
                    enemy.hit = False
                enemy.party.pop(guid, None)
                enemy.unknown_heals.discard(guid)
        else:
            self.dead.add(guid)


def scan(path, consts):
    """Yield one result per native pull with actor IDs retained only in memory."""
    me = consts["character"]["guid"]
    pulls = iter(combatlog_pulls.Parser(consts).run(path))
    p = next(pulls, None)
    if p is None:
        return
    fight = _Fight(p, me)
    fury = None
    stats = {"events": Counter(), "unexpected_layout": Counter(), "bad_lines": 0}
    for stamp, group in groupby(log.iter_events(path, stats), key=lambda e: e.t):
        while stamp > p["t_end"]:
            fight.pull.identify_healer()
            yield fight.pull
            p = next(pulls, None)
            if p is None:
                return
            fight = _Fight(p, me)
        events = list(group)
        t = round(stamp - fight.start, 3)
        if t >= 0:
            fight.swings(t, events)
        for e in events:
            if e.ev == "COMBAT_LOG_VERSION":
                fury = None
            if e.dst == me and e.spell_name == consts["names"]["righteous_fury"]:
                if e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH"):
                    fury = True
                elif e.ev == "SPELL_AURA_REMOVED":
                    fury = False
            if t < 0:
                continue
            if e.ev in healer_observations.HEAL_EVENTS:
                fight.heal(t, e, fury)
            elif e.ev in log.DAMAGE_EVENTS or e.ev in log.MISS_EVENTS:
                fight.exchange(t, e, fury)
            elif e.ev in ("UNIT_DIED", "PARTY_KILL"):
                fight.death(t, e.dst)
    fight.pull.identify_healer()
    yield fight.pull


def _details(pull, number):
    labels = {pull.me: "you", None: "unknown"}
    if pull.healer:
        labels[pull.healer] = "likely healer"
    others = 0
    noun = "attacker" if pull.attackers == 1 else "attackers"
    lines = [f"### Pull {number} ({pull.attackers} {noun} on you)", ""]
    if pull.healer is None:
        lines.append("Healer unknown.")
    else:
        lines.append(f"Enemy damage to the likely healer was {pull.healer_damage}.")
        if pull.healing_after_hit:
            you, own, other = pull.healing_after_hit
            lines.append(f"After the first hit the healer restored {you} to you, {own} to self and {other} to others.")
        elif pull.healer_damage:
            lines.append("Healing after the hit is unknown because a heal amount was unreadable.")
    lines += ["", "| Enemy (NPC ID) | First swing | Target | Swings | Swing damage | You hit it earlier | "
              "Estimated threat, you / target | Next swing at you |", "|---|---:|---|---:|---:|---|---:|---|"]
    for index, (guid, enemy) in enumerate(pull.enemies.items(), 1):
        name = f"{index} ({log.npc_id(guid) or '?'})"
        if not enemy.turns:
            lines.append(f"| {name} | - | No swing | 0 | 0 | - | - | - |")
        for turn in enemy.turns:
            if turn.target not in labels:
                others += 1
                labels[turn.target] = f"member {others}"
            threat = hit = back = "-"
            if turn.target not in (None, pull.me):
                threat = "unknown threat"
                if turn.mine is not None and turn.theirs is not None:
                    lo, hi = turn.mine
                    yours = f"{lo:.1f}" if lo == hi else f"{lo:.1f} to {hi:.1f}"
                    threat = f"{yours} / {turn.theirs:.1f}"
                hit = "yes" if turn.hit_before else "no"
                back = f"+{turn.return_s:g} s" if turn.return_s is not None else "no return seen"
            when = f"{turn.t:g} s" if turn.swings else "death"
            lines.append(f"| {name} | {when} | {labels[turn.target]} | {turn.swings} | "
                         f"{turn.damage} | {hit} | {threat} | {back} |")
    return lines + [""]


def _enemy_summary(pulls):
    """Count every enemy once per pull, even when it switched repeatedly."""
    rows = defaultdict(Counter)
    for p in pulls:
        for guid, enemy in p.enemies.items():
            row = rows[log.npc_id(guid)]
            row["count"] += 1
            row["first"] += enemy.first_party(p.me)
            changes = enemy.switches(p.me)
            row["switches"] += len(changes)
            row["returns"] += sum(c.return_s is not None for c in changes)
            if p.healer:
                row["damage"] += enemy.damage[p.healer]
    lines = []
    for npc, row in sorted(rows.items(), key=lambda item: -item[1]["switches"]):
        if row["switches"] or row["first"] or row["damage"]:
            lines.append(f"| {npc or '?'} | {row['count']} | {row['first']} | {row['switches']} | "
                         f"{row['returns']} | {row.get('damage', 'unknown')} |")
    if not lines:
        return []
    return ["## Enemies that swung at the party or damaged the likely healer", "",
            "| NPC ID | Enemies | First swing at party | Switches from you | Returns | Damage to identified healers |",
            "|---|---:|---:|---:|---:|---:|", *lines, ""]


def _share(values):
    return f"{sum(values)} / {len(values)}" if values else "unknown"


def report(pulls, details=False):
    """Markdown over the supplied pulls. Only the order of logs, pulls and separate enemies identifies them."""
    if not pulls:
        return "No pulls found for this character."
    seen = [p for p in pulls if any(s.target for e in p.enemies.values() for s in e.turns)]
    changes = [s for p in seen for e in p.enemies.values() for s in e.switches(p.me)]
    away = sum(p.switches > 0 for p in seen)
    healed = [p for p in pulls if p.healer]
    noun = "pull" if len(pulls) == 1 else "pulls"
    coverage = f"The log identified group swing targets in {len(seen)} of {len(pulls)} {noun}."
    if not seen:
        coverage = f"No group swing targets identified across {len(pulls)} {noun}."
    openings = sum(p.first_party for p in seen)
    lines = ["# Enemy swings and healer pressure", "", coverage,
             f"An enemy swung at you and then another player on {away} {'pull' if away == 1 else 'pulls'}. "
             f"The first swing was at another player for {openings} {'enemy' if openings == 1 else 'enemies'}.", "",
             "Misses count. A spell can damage the healer without a change of swing target. "
             "Other targets, conflicting targets at one time and target deaths interrupt the sequence. "
             "Observation ends at your last hostile exchange.", "",
             "The likely healer is the party member who restored the most health to you. "
             f"One player led in {len(healed)} of {len(pulls)} {noun} ({len(pulls) - len(healed)} unknown). "
             f"Pressure means enemy damage to that player reached "
             f"{healer_observations.HEALER_ATTACKED:.0%} of your maximum health.", "",
             "| Attackers on you | Pulls | With switches | Healer damaged / identified | Pressure / measurable |",
             "|---|---:|---:|---:|---:|"]
    large = healer_observations.LARGE_PULL
    for label, group in [(f"Under {large}", [p for p in pulls if p.attackers < large]),
                         (f"{large}+", [p for p in pulls if p.attackers >= large])]:
        if group:
            damaged = [p.healer_damage > 0 for p in group if p.healer]
            pressured = [p.pressured for p in group if p.pressured is not None]
            lines.append(f"| {label} | {len(group)} | {sum(p.switches > 0 for p in group)} | "
                         f"{_share(damaged)} | {_share(pressured)} |")
    lines.append("")
    after = [p.healing_after_hit for p in healed if p.healer_damage]
    if after:
        known = [h for h in after if h is not None]
        noun = "pull" if len(healed) == 1 else "pulls"
        lines.append(f"The likely healer took damage in {len(after)} of {len(healed)} {noun}.")
        if known:
            you, own, other = map(sum, zip(*known))
            lines.append(f"After the first hit in each measured pull, the healer restored {you} to you, "
                         f"{own} to self and {other} to others.")
        if len(known) < len(after):
            lines.append(f"Healing after the hit was unknown in {len(after) - len(known)} of these pulls.")
        lines.append("")
    lines += _enemy_summary(pulls)
    lines += ["## Estimated threat at switches from you", ""]
    if changes:
        above = [c.theirs > c.mine[1] for c in changes if c.mine is not None and c.theirs is not None]
        lines += ["| Switches from you | Before you damaged that enemy | Target above your highest estimate / known |",
                  "|---:|---:|---:|", f"| {len(changes)} | {sum(not c.hit_before for c in changes)} | "
                  f"{_share(above)} |", ""]
    else:
        lines += ["No switches from you observed.", ""]
    lines += ["The log omits threat and the reason for a switch. Estimates start at zero in each window and "
              "use only earlier timestamps. Your damage uses the model's default talents and observed Righteous "
              "Fury changes. Ranges cover missing opening aura data. Party damage counts one for one. "
              "Healing threat is an unmeasured assumption split among enemies seen fighting the group without a "
              "logged death. Other threat modifiers, pets and taunts are omitted.", ""]
    if details:
        lines += ["## Observed targets", "", "Each row starts a series of swings at the same target. "
                  "Returns are measured from that row's first swing until the next swing at you in the sequence. "
                  "Numbers follow input order. Member labels apply within a pull.", ""]
        for i, p in enumerate(pulls, 1):
            lines.extend(_details(p, i))
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--guid", help="your character's GUID")
    parser.add_argument("--details", action="store_true", help="show every enemy and target change")
    parser.add_argument("logs", nargs="+", help="advanced combat logs")
    args = parser.parse_args(argv)
    consts = log.read_constants()
    if args.guid:
        consts["character"]["guid"] = args.guid
    print(report([pull for path in args.logs for pull in scan(path, consts)], args.details))


if __name__ == "__main__":
    main()
