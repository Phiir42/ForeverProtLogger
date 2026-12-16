"""Order for the talent points from the saved build to level 60, priced on the event simulator (pull_sim).

talent_path.py prices builds with the formula rotation simulator on three made-up fights. This script runs the same
search (talent_path.search: one point per level, the best --beam builds extended, runs of points for talents that
pay late) but plays every build on the pulls the rotation tables are built from: the complete recorded and projected
pulls of the 1, 2-4 and 5+ attacker bands near the character's level (live_encounters.qualifying_cases), with the
group healer, each band's installed order (RotationData.lua) and each pull's level weight. Every build meets the same
rolls (run k of pull i uses one seed for every build), so the differences carry little chance.

A build's value against the saved build is in the gear scores' unit, Stamina equivalents, per band:
    (scale x S + LAM x T) / (scale x S1)
- S = 100 x ln(survival cost of the saved build / the build's), the survival cost being live_encounters'
  (healer mana + lowest health missing + the group's damage, 15 December 2026).
- T = percent change in threat net of mana per second (mana at the rotation tables' threat per mana).
- S1 = S for one point of Stamina, measured the same way (STAMINA_STEP points, divided).
- scale = the danger scale (SURVIVAL_MEASURE "danger"): the enemies' damage per pull before mitigation over your
  health, at most 1.
The bands weigh by their pulls' level weights. A band whose installed order leaves Holy Strike out
also plays it with Holy Strike put in after Holy Shield; a build takes whichever is worth more there, since
Shieldsworn and Sacred Arbiter can bring Holy Strike into an order that left it out. The saved build is measured
on its own best order of the two the same way, so a talent is credited only with what it adds. Stats, spell ranks and enemies stay the export's at every level.

Talent effects on the simulator (rank text numbers as talent_path.per_rank reads them):
- Sheet: Deflection, Toughness, Anticipation, Divine Strength, Divine Intellect, Conviction (talent_path.sheet_char).
- Sacred Arbiter: Holy Strike damage x (1 + 20% per rank); its threat follows the damage.
- Shieldsworn: Holy Strike's cooldown shorter by the text's seconds; a landed strike deals a Holy Shield hit while
  Holy Shield is up and returns Shield Specialization's mana without a charge or the internal cooldown.
  Blocking spells for 6 s is not modeled.
- Sanctified Judgement: a landed Judgement returns the judged seal's cost x 20% per rank, with chance 33% per rank
  (Wowhead /forever spell 1311074: 33/66/100% chance, 20/40/60%).
- Improved Seals: Seal of Fury and its Judgement damage +3% per rank.
- Improved Hammer of Justice: Hammer of Justice's cooldown shorter by 5 s per rank (it is first on 1 attacker).
- Iron Creed, Benediction, Improved Judgement, Holy Conduit: threat and damage reduction, costs, cooldown.
- Vindication: a landed white swing or Holy Strike applies it with VINDICATION_CHANCE for 30 s; the enemy's raw
  swings are smaller by the text's attack power over 14 x its swing time. With spread (tab targeting) your swings
  and Holy Strike go to an engaged enemy without it while your target has it.
- Events.full_tree, the rest (rank text numbers): Vengeance (rank% damage per stack after your crits, 5 stacks,
  30 s), Eye for an Eye, Spiritual Focus, Reverence, Consecrated Ground, Healing Light, Champion of the Light,
  Purifying Power, Divine Precision, Seal of Command, Holy Shock and Repentance (order variants in orders_for), and
  the Protection talents a build leaves out.
"""
import argparse
import math
import re
from concurrent.futures import ProcessPoolExecutor
from dataclasses import replace
from pathlib import Path

import live_encounters as le
import rotation_cumulative
import talent_path as tp
import pull_sim as ps
import pull_sim_report as replay
from generated import write_atomic
import fpl_common
import rotation_cumulative as history

RUNS = 6                 # runs per pull and build, a build time judgement (see the report's standard errors)
STAMINA_STEP = 10        # Stamina points for the reference build
HOJ = "Improved Hammer of Justice"
GCD = 1.5
# Talents the saved build lacks, priced from these sources (each also in the module docstring):
# Vindication: about 11% of damaging melee attacks applied it, about 1 in 10 resisted (a Wowhead /forever comment on
# spell 9452, 34 fights; unmeasured in Chris's logs); 30 s.
VINDICATION_CHANCE, VINDICATION_SECONDS = 0.10, 30.0
# Seal of Command: 65 mana at rank 1 (Wowhead /forever spell 20375), scaled to the level-51 rank by its Judgement
# (85 to 90 at 51 against 69 to 73 at rank 1); Judgement range from the snapshot's tooltip.
COMMAND_COST, COMMAND_JUDGEMENT = 80.0, (85.0, 90.0)
# Holy Shock and Repentance: Wowhead /forever spells 20473 (225 mana, 10 s) and 20066 (60 mana, 60 s, 6 s).
HOLY_SHOCK_COST, HOLY_SHOCK_COOLDOWN = 225.0, 10.0
# Talents Events.full_tree prices that talent_path does not, offered to the search with full=True.
FULL_TREE = ("Vengeance", "Eye for an Eye", "Spiritual Focus", "Reverence", "Consecrated Ground", "Healing Light",
             "Champion of the Light", "Purifying Power", "Seal of Command", "Holy Shock", "Repentance",
             "Divine Precision")
REPENTANCE_COST, REPENTANCE_COOLDOWN, REPENTANCE_SECONDS = 60.0, 60.0, 6.0
SEALS = ("SOF_BASE", "C_SOF", "JOF_BASE", "C_JOF")
MANA_VALUE = re.compile(r"Unspent mana is valued at ([\d.]+) threat per mana")


def mana_value(path):
    """The rotation tables' threat per mana from rotation-comparison.md, or 0 without it."""
    try:
        m = MANA_VALUE.search(path.read_text(encoding="utf-8"))
    except OSError:
        return 0.0
    return float(m[1]) if m else 0.0


def number(text, pattern, default):
    m = re.search(pattern, text or "")
    return float(m[1]) if m else default


class Events:
    """The bands' pulls and orders for one export, and a build's metrics on them."""

    def __init__(self, ctx, history_path, rotation_path, runs=RUNS, comparison=None, spread=False, boss=False):
        self.ctx, self.runs, self.spread = ctx, runs, spread
        ch = ctx.base
        if HOJ in ctx.nodes and HOJ not in ctx.per:
            ctx.per[HOJ] = (number(ctx.nodes[HOJ]["text"], r"by (\d+) sec", 5.0)
                            / max(1, ctx.nodes[HOJ]["rank"]),)
            ctx.modeled = tuple(sorted(ctx.per))
        guid = fpl_common.load_constants()["character"]["guid"]
        sessions = rotation_cumulative.planning_sessions(history_path, guid)
        if not sessions:
            raise ValueError(f"no dungeon history for this character in {history_path}")
        weighted = history.weigh(sessions, ch.char["LEVEL"])
        installed = le.installed_orders(rotation_path)
        extra = {ps.JUSTICE: le.justice_spell(ch), ps.EXORCISM: le.exorcism_spell(ch), ps.TURN: le.turn_spell(ch)}
        self.mana_value = mana_value(comparison or rotation_path.with_name("rotation-comparison.md"))
        self.bands = {}
        if boss and le.BOSS_BAND not in installed and history.PACKS[0] in installed:
            installed[le.BOSS_BAND] = installed[history.PACKS[0]]      # boss fights play the 1 attacker order
        for band in history.PACKS + ((le.BOSS_BAND,) if boss else ()):
            finite = le.finite_setup(ch, weighted, band)
            if finite is None or band not in installed:
                continue
            summary, fight, base = finite
            cases = le.qualifying_cases(weighted, band, summary, fight, base)
            if not cases:
                continue
            order, reserve = installed[band]
            adds = {n: s for n, s in extra.items() if n in order and s is not None}
            cases = [(w, (replace(sheet, spells={**sheet.spells, **adds}), enc, start))
                     for w, (sheet, enc, start) in cases]
            spells = cases[0][1][0].spells
            order = tuple(n for n in order if n in spells)
            orders = [order]
            if ps.STRIKE in spells and ps.STRIKE not in order:
                orders.append(toggled(order))
            self.bands[band] = dict(cases=cases, order=order, orders=orders, reserve=reserve and ps.GROUND in order,
                                    weight=sum(w for w, _ in cases))
        if not self.bands:
            raise ValueError("no band has complete pulls and an installed order")
        strike = ctx.nodes.get("Shieldsworn")
        self.sworn_seconds = number(strike and strike["text"], r"cooldown of your Holy Strike ability by (\d+) sec",
                                    4.0)
        self.stamina_hp = STAMINA_STEP * ctx.assumptions["HP_PER_STA"] * ctx.assumptions["KINGS"]

    def changed(self, ranks):
        r0 = self.ctx.saved
        return {n: ranks[n] - r0[n] for n in ranks if ranks[n] != r0.get(n, 0)}

    def build_case(self, sheet, enc, ranks, stamina=0.0):
        """(sheet, encounter) for one pull with the ranks' effects, against the saved ranks'."""
        ctx, per, r0 = self.ctx, self.ctx.per, self.ctx.saved
        diff = self.changed(ranks)
        char = tp.sheet_char(ctx, sheet.char, ranks) if diff else dict(sheet.char)
        if stamina:
            char["HP"] += stamina
        values, talents, spells = dict(sheet.values), dict(sheet.talents), dict(sheet.spells)
        fields = {}

        def scaled(name, i=0):      # (1 + per-rank percent x rank) over the saved rank's
            s = per[name][i] / 100
            return (1 + s * ranks[name]) / (1 + s * r0[name])

        def cut(name, i=0):         # (1 - per-rank percent x rank) over the saved rank's
            s = per[name][i] / 100
            return (1 - s * ranks[name]) / (1 - s * r0[name])

        if "Iron Creed" in diff:
            talents["HSTRIKE_THREAT"] = talents["HSTRIKE_THREAT"] * scaled("Iron Creed")
            fields["iron_creed"] = per["Iron Creed"][1] / 100 * ranks["Iron Creed"]
        if "Sacred Arbiter" in diff:
            fields["strike_damage"] = sheet.strike_damage * scaled("Sacred Arbiter")
        if "Improved Seals" in diff:
            for key in SEALS:
                values[key] = values[key] * scaled("Improved Seals")
        if ranks.get("Shieldsworn") and not r0.get("Shieldsworn") and ps.STRIKE in spells:
            fields["shieldsworn"] = True
            s = spells[ps.STRIKE]
            spells[ps.STRIKE] = replace(s, cooldown=max(s.gcd, s.cooldown - self.sworn_seconds))
        if "Sanctified Judgement" in diff and ranks["Sanctified Judgement"]:
            r, top = ranks["Sanctified Judgement"], ctx.nodes["Sanctified Judgement"]["max"]
            fields["judgement_return"] = (min(1.0, r / top), min(1.0, per["Sanctified Judgement"][0] * r / 100))
        if HOJ in diff and ps.JUSTICE in spells:
            s = spells[ps.JUSTICE]
            spells[ps.JUSTICE] = replace(s, cooldown=max(0.0, s.cooldown - per[HOJ][0] * diff[HOJ]))
        cost = cut("Benediction") if "Benediction" in diff else 1.0
        ground = cut("Holy Conduit") if "Holy Conduit" in diff else 1.0
        if cost != 1.0 or ground != 1.0:
            for name, s in spells.items():
                if s.cast_time or s.heal is not None:
                    continue
                spells[name] = replace(s, cost=s.cost * cost * (ground if (s.family or name) == ps.GROUND else 1))
        if "Improved Judgement" in diff and ps.JUDGE in spells:
            s = spells[ps.JUDGE]
            spells[ps.JUDGE] = replace(s, cooldown=s.cooldown - per["Improved Judgement"][0] * diff["Improved Judgement"])
        talents, values, spells, fields, char, enc = self.full_tree(sheet, enc, ranks, talents, values, spells, fields,
                                                                   char)
        sheet = replace(sheet, char=char, values=values, talents=talents, spells=spells, **fields)
        return sheet, enc

    def rank_value(self, name, pattern, default):
        """A talent's number per rank from its rank text (the saved rank's text, or rank 1's at rank 0)."""
        node = self.ctx.nodes.get(name)
        if node is None:
            return default
        return number(node["text"], pattern, default * max(1, node["rank"])) / max(1, node["rank"])

    def full_tree(self, sheet, enc, ranks, talents, values, spells, fields, char):
        """The effects of the talents talent_path does not price, against the saved ranks: Protection talents a
        build leaves out and the Holy and Retribution talents the saved build lacks (sources in TALENT_NOTES)."""
        r0, nodes = self.ctx.saved, self.ctx.nodes

        def rank(name):
            return ranks.get(name, 0) if name in nodes else 0

        def moved(name):
            return name in nodes and rank(name) != r0.get(name, 0)

        def share(name):            # rank over the saved rank, for a saved talent whose effect scales with rank
            return rank(name) / r0[name] if r0.get(name) else float(rank(name) > 0)

        if moved("Redoubt"):
            # Its proc chance scales with rank (10% at 5/5); the block bonus scaled instead keeps the mean block.
            talents["REDOUBT"] = talents["REDOUBT"] * share("Redoubt")
        if moved("Reckoning"):
            talents["RECK_BLOCK"] = talents["RECK_BLOCK"] * share("Reckoning")
            talents["RECK_CRIT"] = talents["RECK_CRIT"] * share("Reckoning")
        if moved("Improved Righteous Fury"):
            talents["IMP_RF"] = self.rank_value("Improved Righteous Fury", r"reduced by (\d+)%", 4.0) / 100 \
                * rank("Improved Righteous Fury")
        if moved("Shield Specialization"):
            per = self.rank_value("Shield Specialization", r"absorbed by your shield by (\d+)%", 15.0) / 100
            talents["SHIELD_SPEC"] = 1 + per * rank("Shield Specialization")
            values["SS_REFUND"] = values["SS_REFUND"] * share("Shield Specialization")
        if moved("Sacred Duty"):
            back = r0.get("Sacred Duty", 0) - rank("Sacred Duty")
            cd = self.rank_value("Sacred Duty", r"spells by (\d+) sec", 30.0)
            forb = self.rank_value("Sacred Duty", r"Forbearance by (\d+) sec", 5.0)
            for name in (ps.BULWARK, "Divine Shield", "Divine Protection"):
                if name in spells:
                    spells[name] = replace(spells[name], cooldown=spells[name].cooldown + cd * back)
            fields["forbearance_seconds"] = sheet.forbearance_seconds + forb * back
        for name, spell in (("Templar's Bulwark", ps.BULWARK), ("Holy Shield", ps.SHIELD),
                            ("Swift Judgement", ps.SWIFT)):
            if name in nodes and not rank(name):
                spells.pop(spell, None)
        if "Holy Shield" in nodes and not rank("Holy Shield"):
            talents["HOLY_SHIELD"] = False
        melee = spell = 0.0
        if moved("Precision"):
            melee = self.rank_value("Precision", r"hit by (\d+)%", 1.0) * (rank("Precision") - r0["Precision"])
            char["HIT"] = char["HIT"] + melee
        if rank("Divine Precision"):
            spell = self.rank_value("Divine Precision", r"Holy spells by (\d+)%", 2.0) * rank("Divine Precision")
        if melee or spell:
            fields["table"] = shifted(sheet.table, melee / 100, spell / 100)
        if rank("Vindication"):
            fields["vindication"] = (VINDICATION_CHANCE, self.rank_value("Vindication", r"Power by (\d+)", 58.0)
                                     * rank("Vindication"), VINDICATION_SECONDS, self.spread)
        if rank("Vengeance"):
            fields["vengeance"] = (self.rank_value("Vengeance", r"dealt by (\d+)%", 1.0) / 100 * rank("Vengeance"),
                                   5, 30.0)
        if rank("Eye for an Eye"):
            fields["crit_reflect"] = self.rank_value("Eye for an Eye", r"cause (\d+)%", 5.0) / 100 \
                * rank("Eye for an Eye")
        if rank("Spiritual Focus"):
            fields["focus_chance"] = self.rank_value("Spiritual Focus", r"a (\d+)% chance", 14.0) / 100 \
                * rank("Spiritual Focus")
        if rank("Reverence"):
            fields["casting_regen"] = self.rank_value("Reverence", r"Allows (\d+)%", 15.0) / 100 * rank("Reverence")
        if rank("Consecrated Ground"):
            fields["ground_bonus"] = self.rank_value("Consecrated Ground", r"(\d+)% increased", 5.0) / 100 \
                * rank("Consecrated Ground")
        if rank("Healing Light"):
            more = 1 + self.rank_value("Healing Light", r"by (\d+)%", 4.0) / 100 * rank("Healing Light")
            for name in (ps.HOLY_LIGHT, ps.FLASH):
                if name in spells and spells[name].heal:
                    lo, hi = spells[name].heal
                    spells[name] = replace(spells[name], heal=(lo * more, hi * more))
        if rank("Champion of the Light"):
            r = rank("Champion of the Light")
            char["SP"] = char["SP"] + self.rank_value("Champion of the Light", r"(\d+)% of your Intellect", 12.0) \
                / 100 * r * char["INT"]
            if ps.HAMMER in spells:
                cut = self.rank_value("Champion of the Light", r"Hammer of Wrath by ([\d.]+) sec", 0.2) * r
                spells[ps.HAMMER] = replace(spells[ps.HAMMER], cast_time=max(0.0, spells[ps.HAMMER].cast_time - cut))
        if rank("Purifying Power") and ps.EXORCISM in spells:
            cut = self.rank_value("Purifying Power", r"Holy Wrath spells by (\d+)%", 17.0) / 100 * rank("Purifying Power")
            spells[ps.EXORCISM] = replace(spells[ps.EXORCISM], cooldown=spells[ps.EXORCISM].cooldown * (1 - cut))
        if rank("Seal of Command"):
            spells[ps.COMMAND] = ps.Spell(cost=COMMAND_COST, gcd=GCD)
            fields["command"] = (ps.COMMAND_PPM, self.rank_value("Seal of Command", r"equal to (\d+)%", 70.0) / 100,
                                 *COMMAND_JUDGEMENT)
        if rank("Holy Shock"):
            low, high = (number(nodes["Holy Shock"]["text"], p, d) for p, d in ((r"causing (\d+) to", 161.0),
                                                                                (r"to (\d+) Holy damage", 172.0)))
            spells[ps.HOLY_SHOCK] = ps.Spell(cost=HOLY_SHOCK_COST, cooldown=HOLY_SHOCK_COOLDOWN, gcd=GCD,
                                             holy_range=(low, high))
        if rank("Repentance"):
            spells[ps.REPENTANCE] = ps.Spell(cost=REPENTANCE_COST, cooldown=REPENTANCE_COOLDOWN, gcd=GCD,
                                             flee_seconds=REPENTANCE_SECONDS)
            # Upper bound: the pulls carry no creature types, so every enemy counts as a Humanoid.
            enc = replace(enc, mobs=tuple(m if m.creature_type else replace(m, creature_type="Humanoid")
                                          for m in enc.mobs))
        return talents, values, spells, fields, char, enc

    def orders_for(self, b, spells):
        """The band's orders a build can play: the base orders without spells it lacks, then with Seal of Command
        in place of Seal of Fury, Holy Shock after Holy Shield and Repentance first where it has them."""
        out = []
        for order in b["orders"]:
            order = tuple(n for n in order if n in spells)
            if order not in out:
                out.append(order)
        if ps.COMMAND in spells:
            out += [tuple(ps.COMMAND if n == ps.FURY else n for n in o) for o in out if ps.FURY in o]
        if ps.HOLY_SHOCK in spells:
            out += [insert_after(o, ps.HOLY_SHOCK, (ps.SHIELD, ps.SWIFT, ps.JUDGE)) for o in out]
        if ps.REPENTANCE in spells:
            out += [(ps.REPENTANCE,) + o for o in out]
        return out

    def run(self, ranks, stamina=0.0):
        """{band: [per-pull rows for each order the build plays there]} for one build. A row holds lists over the
        runs: survival cost, threat, mana spent, seconds, damage done, damage taken; the raw enemy damage, and the
        order."""
        out = {}
        for band, b in self.bands.items():
            cases = [(w, self.build_case(sheet, enc, ranks, stamina), start)
                     for w, (sheet, enc, start) in b["cases"]]
            out[band] = [self.run_order(b, order, cases) for order in self.orders_for(b, cases[0][1][0].spells)]
        return out

    def run_order(self, b, order, cases):
        rows = []
        for i, (w, (sheet, enc), start) in enumerate(cases):
            policy = replay.policy_for(order, b["reserve"] and ps.GROUND in order and ps.SHIELD in order,
                                       sheet.spells)
            results = ps.simulate(sheet, enc, start, policy, runs=self.runs, seed=i * self.runs)
            costs = le.survival_costs(results, enc, sheet.char["HP"])
            if costs is None:
                raise ValueError("a pull without the healer or tracked health")
            raw = sum(m.swing / m.speed * m.swing_uptime + m.other_dps for m in enc.mobs)
            rows.append(dict(weight=w, cost=costs, threat=[r.threat for r in results],
                             spend=[start.mana - r.mana_end for r in results],
                             seconds=[r.seconds for r in results],
                             dealt=[sum(r.damage_by_source.values()) for r in results],
                             taken=[r.taken["melee"] + r.taken["other"] for r in results],
                             raw=raw, hp=sheet.char["HP"], order=order))
        return rows


def insert_after(order, name, anchors):
    """The order with name put in after the first of the anchors it has, or first."""
    for anchor in anchors:
        if anchor in order:
            at = order.index(anchor) + 1
            return order[:at] + (name,) + order[at:]
    return (name,) + order


def shifted(table, melee, spell):
    """A hit table function with your misses lowered: melee off every miss (sheet hit), spell off the Holy
    spells' (Judgement, Consecration, Holy Shield, Retribution Aura)."""
    rows = {}

    def out(level):
        row = rows.get(level)
        if row is None:
            row = dict(table(level))
            row["own_miss"] = max(0.0, row["own_miss"] - melee)
            for key in ("judge_miss", "cons_miss", "hsh_miss", "ret_miss"):
                row[key] = max(0.0, row[key] - melee - spell)
            rows[level] = row
        return row
    return out


def toggled(order):
    """The order with Holy Strike taken out, or put in after Holy Shield (first when the order has no Holy
    Shield)."""
    if ps.STRIKE in order:
        return tuple(n for n in order if n != ps.STRIKE)
    at = order.index(ps.SHIELD) + 1 if ps.SHIELD in order else 0
    return order[:at] + (ps.STRIKE,) + order[at:]


def summary(rows, mana_value):
    """A band's weighted means: survival cost per pull, threat net of mana per second, damage per second, damage
    taken per pull, and the danger scale."""
    w = sum(r["weight"] for r in rows)

    def mean(key, r):
        return sum(r[key]) / len(r[key])

    cost = sum(r["weight"] * mean("cost", r) for r in rows) / w
    seconds = sum(r["weight"] * mean("seconds", r) for r in rows)
    net = sum(r["weight"] * (mean("threat", r) - mana_value * mean("spend", r)) for r in rows) / seconds
    threat = sum(r["weight"] * mean("threat", r) for r in rows) / seconds
    dps = sum(r["weight"] * mean("dealt", r) for r in rows) / seconds
    taken = sum(r["weight"] * mean("taken", r) for r in rows) / w
    scale = min(1.0, sum(r["weight"] * r["raw"] * mean("seconds", r) / r["hp"] for r in rows) / w)
    return dict(cost=cost, net=net, threat=threat, dps=dps, taken=taken, scale=scale, weight=w)


def paired_se(rows, other):
    """Standard error of the weighted mean difference in survival cost per pull between two builds' runs."""
    w = sum(r["weight"] for r in rows)
    var = 0.0
    for a, b in zip(rows, other):
        d = [x - y for x, y in zip(a["cost"], b["cost"])]
        n = len(d)
        m = sum(d) / n
        var += (a["weight"] / w) ** 2 * (sum((x - m) ** 2 for x in d) / max(1, n - 1)) / n
    return var ** 0.5


class Scorer:
    """Stamina equivalents of a build's metrics against the base build's, per band and weighted over the bands."""

    def __init__(self, events, stamina_rows, lam):
        self.events, self.lam = events, lam
        self.stamina = stamina_rows

    def bands(self, metrics, base):
        """{band: dict(value, survival, threat, ...)} for the band's order that is worth most with this build,
        against the base build on the installed order."""
        out = {}
        mv = self.events.mana_value
        for band, options in metrics.items():
            ref = self.reference(band, base)
            b, s = summary(base[band][ref], mv), summary(self.stamina[band][ref], mv)
            s1 = 100 * math.log(b["cost"] / s["cost"]) / STAMINA_STEP
            scale = b["scale"]
            best = None
            for k, rows in enumerate(options):
                m = summary(rows, mv)
                surv = 100 * math.log(b["cost"] / m["cost"])
                thr = 100 * (m["net"] / b["net"] - 1)
                row = dict(value=(scale * surv + self.lam * thr) / (scale * s1), survival=surv / s1,
                           threat=thr, cost=m["cost"] / b["cost"] - 1, taken=m["taken"] / b["taken"] - 1,
                           dps=m["dps"] / b["dps"] - 1, se=paired_se(rows, base[band][ref]) / b["cost"],
                           weight=b["weight"], scale=scale, s1=s1,
                           order=rows[0].get("order") or self.events.bands[band]["orders"][k])
                if best is None or row["value"] > best["value"]:
                    best = row
            out[band] = best
        return out

    def reference(self, band, base):
        """Index of the base build's order that is worth most in the band, against its installed order: a talent
        is credited only with what it adds over the base build's own best order."""
        mv = self.events.mana_value
        b, s = summary(base[band][0], mv), summary(self.stamina[band][0], mv)
        s1 = 100 * math.log(b["cost"] / s["cost"]) / STAMINA_STEP

        def worth(rows):
            m = summary(rows, mv)
            return b["scale"] * 100 * math.log(b["cost"] / m["cost"]) + self.lam * 100 * (m["net"] / b["net"] - 1)
        options = base[band]
        return max(range(len(options)), key=lambda k: (worth(options[k]) / (b["scale"] * s1), -k))

    def __call__(self, metrics, base):
        rows = self.bands(metrics, base)
        w = sum(r["weight"] for r in rows.values())
        return sum(r["weight"] * r["value"] for r in rows.values()) / w


_EVENTS = None


def _init(args):
    global _EVENTS
    _EVENTS = make_events(*args)[1]


def _work(ranks):
    return _EVENTS.run(ranks)


class Runner:
    """talent_path.Runner's interface on the event simulator."""

    def __init__(self, ctx, events, jobs=1, args=None):
        self.ctx, self.events, self.cache, self.pool = ctx, events, {}, None
        if jobs > 1 and args is not None:
            self.pool = ProcessPoolExecutor(jobs, initializer=_init, initargs=(args,))

    def close(self):
        if self.pool:
            self.pool.shutdown()

    def run(self, builds, full=False):
        todo = {}
        for ranks in builds:
            k = self.ctx.key(ranks)
            if k not in self.cache and k not in todo:
                todo[k] = ranks
        if todo:
            items = list(todo.values())
            got = list(self.pool.map(_work, items)) if self.pool else [self.events.run(r) for r in items]
            self.cache.update(zip(todo, got))
        return [self.cache[self.ctx.key(r)] for r in builds]


def make_events(inputs, sv, history_path, rotation_path, runs, lam, spread=False, boss=False, full=False):
    ctx = tp.make_context(inputs, sv, tp.MOBS, None, None, tp.STEP, False, None, lam)
    if full:
        ctx.modeled = tuple(sorted(set(ctx.modeled) | {n for n in FULL_TREE if n in ctx.nodes}))
    return ctx, Events(ctx, history_path, rotation_path, runs, spread=spread, boss=boss)


def orders(args, to_level=tp.MAX_LEVEL, drop=None, beam=4, end_weight=None, jobs=1):
    """(ctx, events, scorer, level, [(dropped talent or None, plan)]) as talent_path.orders, on the event
    simulator. args are make_events'."""
    ctx, events = make_events(*args)
    level = int(ctx.base.char["LEVEL"])
    unspent = int((ctx.base.snap.get("talents") or {}).get("unspent") or 0)
    points = max(0, to_level - level) + unspent
    if drop and drop not in ctx.nodes:
        raise ValueError(f"--drop: the tree has no talent named {drop!r}")
    starts = [(None, dict(ctx.saved), points)]
    if drop:
        starts.append((drop, {**ctx.saved, drop: 0}, points + ctx.saved[drop]))
    runner = Runner(ctx, events, jobs, args)
    try:
        scorer = Scorer(events, events.run(ctx.saved, stamina=events.stamina_hp), ctx.lam)
        ctx.scorer = scorer
        plans = [(dropped, tp.plan(ctx, runner, start, level, n, beam, end_weight, max(level, to_level)))
                 for dropped, start, n in starts]
        return ctx, events, scorer, level, plans
    finally:
        runner.close()


def report(ctx, events, scorer, result, level, title=None, dropped=None):
    """Markdown talent order report: the bands, the value definition, then for each level the talent taken, the build,
    its value and per-band cells, and the next best choice at that level."""
    bands = list(events.bands)
    lines = [f"# {title or 'Talent order to level 60 on the event simulator'}", "",
             f"Level {ctx.base.char['LEVEL']:g}, saved build {tp.split(ctx, ctx.saved)}. "
             + "; ".join(f"{b}: {len(events.bands[b]['cases'])} pulls, order {', '.join(events.bands[b]['order'])}"
                         for b in bands) + f". {events.runs} runs per pull, paired.", "",
             "Value: Stamina equivalents against the saved build, (danger scale x survival + threat) over one "
             "Stamina's survival, weighted over the bands. Each band cell: survival in Stamina / threat net of "
             "mana / damage taken.", ""]
    if dropped:
        lines += [f"Without {dropped}: its points are spent at level {level}. Taking it out alone is worth "
                  f"{result['start']['value']:+.1f}.", ""]
    lines += ["| Level | Talent | Build | Value | " + " | ".join(bands) + " | Next best at this level |",
              "|---:|---|---|---:|" + "---:|" * len(bands) + "---|"]
    for s in result["steps"]:
        node = ctx.nodes[s["name"]]
        per = scorer.bands(s["metrics"], result["base"])
        cells = " | ".join(f"{per[b]['survival']:+.1f} / {per[b]['threat']:+.1f}% / {per[b]['taken']:+.1%}"
                           for b in bands)
        others = ", ".join(f"{n} {v:+.1f}" for v, n in s["others"][:2]) or "none"
        lines.append(f"| {s['level']} | {s['name']} {s['rank']}/{node['max']} | {tp.split(ctx, s['ranks'])} "
                     f"| {s['value']:+.1f} | {cells} | {others} |")
    if result["steps"]:
        last = result["steps"][-1]
        per = scorer.bands(last["metrics"], result["base"])
        lines += ["", f"Orders of the level {last['level']} build:", ""]
        lines += [f"- {b}: {', '.join(per[b]['order'])}" for b in bands]
    rest = [n for n in tp.unmodeled(ctx) if n not in ctx.modeled]
    if rest:
        lines += ["", "No value in the model, so never picked: " + ", ".join(rest) + "."]
    return "\n".join(lines) + "\n"


def per_point(ctx, events, scorer, runner, start):
    """Markdown rows: every modeled talent with ranks left, its first open point and all of its open points
    against `start`, per point."""
    base = runner.run([start])[0]
    lines = ["| Talent | Points | Value per point | " + " | ".join(events.bands) + " |",
             "|---|---:|---:|" + "---:|" * len(events.bands)]
    for name in ctx.modeled:
        left = ctx.nodes[name]["max"] - start[name]
        if left <= 0:
            continue
        ranks = {**start, name: ctx.nodes[name]["max"]}
        m = runner.run([ranks])[0]
        per = scorer.bands(m, base)
        total = scorer(m, base)
        cells = " | ".join(f"{per[b]['survival'] / left:+.2f} / {per[b]['threat'] / left:+.2f}% "
                           f"(SE {per[b]['se'] * 100:.2f}%)" for b in events.bands)
        closed = "" if tp.legal(ctx, start, name) else " (row closed)"
        lines.append(f"| {name}{closed} | {left} | {total / left:+.2f} | {cells} |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--sv", type=Path)
    parser.add_argument("--history", type=Path, required=True, help="dungeon-history.json")
    parser.add_argument("--rotation", type=Path, required=True, help="The installed RotationData.lua")
    parser.add_argument("--runs", type=int, default=RUNS, help="Runs per pull and build")
    parser.add_argument("--beam", type=int, default=4, help="Builds extended at each level")
    parser.add_argument("--threat-weight", type=float, default=1.0,
                        help="Percent threat counted per percent survival (default 1, the gear scores' LAM)")
    parser.add_argument("--drop", metavar="TALENT", help="Also price the order with this talent's points freed")
    parser.add_argument("--per-point", action="store_true",
                        help="Also list every open talent's value per point against the saved build")
    parser.add_argument("--jobs", type=int, default=1, help="Processes to run builds in")
    parser.add_argument("--full", action="store_true",
                        help="Offer every talent Events.full_tree prices (FULL_TREE), not only talent_path's")
    parser.add_argument("--boss", action="store_true", help="Add the single boss pulls as a band (1 attacker order)")
    parser.add_argument("--spread", action="store_true",
                        help="Vindication spread: white swings and Holy Strike go to an enemy without it")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    margs = (args.inputs, args.sv, args.history, args.rotation, args.runs, args.threat_weight, args.spread, args.boss,
             args.full)
    try:
        ctx, events, scorer, level, plans = orders(margs, drop=args.drop, beam=args.beam, jobs=args.jobs)
        text = "\n".join(report(ctx, events, scorer, result, level,
                                f"Talent order without {dropped}" if dropped else None, dropped)
                         for dropped, result in plans)
        if args.per_point:
            runner = Runner(ctx, events, args.jobs, margs)
            try:
                text += "\n## Value per point against the saved build\n\n" + per_point(ctx, events, scorer, runner,
                                                                                      dict(ctx.saved))
            finally:
                runner.close()
    except (ValueError, OSError, KeyError, fpl_common.Stop) as exc:
        parser.exit(2, f"Cannot price the talents: {exc!r}\n")
    if args.report:
        write_atomic(args.report, text)
        print(f"-> {args.report}")
    else:
        print(text)


if __name__ == "__main__":
    main()
