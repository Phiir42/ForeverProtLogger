"""Measure whether a Cleanse (or Purify) on yourself is worth its global cooldown and mana, by effect and pack size.

Each damaging effect that debuff_scan.py found on you and that your dispel removes is laid on the character DOT_AT
seconds into each sampled fight, with the tick count, first tick, spacing and damage the logs show for it. The fight
is played twice with the same dice: with the band's priority alone, and with Cleanse put in front of it from REACTION
seconds after the effect lands until it is gone. The difference is what the cast is worth: damage taken first, then
threat, then mana (the advice's objective order). A cast that ends the effect also ends its later ticks; the global
cooldown and the mana it takes delay the rest of the order.

Effects that deal no damage (slows, attack speed and stat reductions, roots) are listed with their counts and
lengths but not simulated: the model has no movement or attack speed debuffs on you.

    python pipeline/cleanse_comparison.py --inputs <export> --debuffs inputs/debuffs.json --runs 200
"""
import json
import statistics
from dataclasses import replace
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import ability_comparison
from model import pull_sim as ps
from pipeline import pull_replay as replay

CLEANSE, PURIFY = "Cleanse", "Purify"
# Seconds into a sampled fight at which the effect lands. Debuffs from the logs land in the first seconds of a
# pull; 5 s leaves the opener (seal, Judgement, Holy Shield) undisturbed. A judgement, unmeasured.
DOT_AT = 5.0
# Effects with fewer applications on you than this in the summarized logs are not simulated.
MIN_ON_ME = 3


def spell_for(ch):
    """Your highest dispel as a pull_sim Spell, from the spellbook's cost and global cooldown."""
    for name in (CLEANSE, PURIFY):
        rule = ch.spells.get(name) or {}
        if rule.get("mana_cost"):
            return name, ps.Spell(cost=rule["mana_cost"], gcd=rule.get("gcd") or 1.5, dispel=True)
    raise ValueError("Need a learned Cleanse or Purify with a mana cost.")


def ticks_of(row):
    """The effect's ticks as (seconds after it lands, damage): the logs' mean count, first tick and spacing, the
    mean damage split evenly between them."""
    count = round(row["ticks"] or 0)
    if count < 1 or not row["damage"]:
        return ()
    first = row["first_tick"] if row["first_tick"] is not None else (row["interval"] or 3.0)
    step = row["interval"] or 3.0
    amount = row["damage"] / count
    return tuple((round(first + k * step, 3), amount) for k in range(count))


class CleanseFirst(ps.Priority):
    """The band's order with the dispel in front of it while an effect it removes is on you, from REACTION seconds
    after the effect lands."""

    def __init__(self, base, name, landed):
        super().__init__((name, *base.order), reserve=base.reserve, refresh_window=base.refresh_window,
                         min_targets=base.min_targets, below=base.below,
                         not_before={**base.not_before, name: landed + ps.REACTION})
        self.dispel = name

    def wants(self, sim, name, *, check_mana=True):
        if name == self.dispel and not sim.dispellable_running():
            return False
        return super().wants(sim, name, check_mana=check_mana)


def taken(result):
    return result.taken["melee"] + result.taken["other"]


def compare(cases, order, reserve, name, spell, effect, runs, seed):
    """Mean damage taken, threat per second, ending mana and casts per pull, without and with the dispel."""
    rows = {}
    for label in ("none", "dispel"):
        values = []
        for i, (setup, encounter, start) in enumerate(cases):
            setup = replace(setup, spells={**setup.spells, name: spell})
            encounter = replace(encounter, dispellable=((DOT_AT, tuple((DOT_AT + t, a) for t, a in effect)),))
            base = replay.policy_for(order, reserve, setup.spells)
            policy = base if label == "none" else CleanseFirst(base, name, DOT_AT)
            for result in ps.simulate(setup, encounter, start, policy, runs=runs, seed=seed + i * runs):
                values.append((taken(result), result.threat / result.seconds, result.mana_end,
                               result.counts["dispelled"]))
        took, tps, mana, used = map(statistics.mean, zip(*values))
        rows[label] = dict(taken=took, tps=tps, mana=mana, used=used)
    return rows


def simulated(effects, spell_name):
    key = "cleanse" if spell_name == CLEANSE else "purify"
    return [e for e in effects if e[key] and e["on_me"] >= MIN_ON_ME and ticks_of(e)]


def report(ch, sessions, runs, seed, debuffs):
    """Markdown report on dispelling each logged debuff on yourself: per band, the change in damage taken, threat and
    lowest health when the dispel goes in front of the order, from runs paired trials per sampled fight."""
    name, spell = spell_for(ch)
    effects = debuffs["effects"]
    chosen = simulated(effects, name)
    level = ch.char["LEVEL"]
    lines = [f"# {name} on yourself", "",
             f"Level {level:g}. {name} costs {spell.cost:g} mana and a {spell.gcd:g} s global cooldown. "
             f"{runs} paired trials per sampled fight from seed {seed}. Effects from {debuffs['logs']} combat logs; "
             f"your casts there: " + ", ".join(f"{k} {v}" for k, v in sorted(debuffs["casts"].items())) + ".", "",
             f"Each effect lands {DOT_AT:g} s into the fight. The dispel goes in front of the band's order "
             f"{ps.REACTION:g} s later and stays there until the effect is gone. A negative change in damage "
             "taken means the dispel saves more than its global cooldown costs."]
    found = False
    for label, summary, choice, cases in ability_comparison.bands(ch, sessions):
        found = True
        order = choice["priority"]
        lines.extend(["", f"## {label}", "", f"{summary['pulls']} pulls, weight {summary['weight']:.2f}, "
                      f"{len(cases)} samples. Order: " + ", ".join(order) + ".", "",
                      "| Effect | Id | Type | On you | Damage | Ticks | Taken without | Change | Threat/s change "
                      "| Mana change | Casts |",
                      "|---|---:|---|---:|---:|---:|---:|---:|---:|---:|---:|"])
        for e in chosen:
            rows = compare(cases, order, choice["reserve"], name, spell, ticks_of(e), runs, seed)
            a, b = rows["none"], rows["dispel"]
            lines.append(f"| {e['name']} | {e['spell_id']} | {e['type']} | {e['on_me']} | {e['damage']:.0f} | "
                         f"{e['ticks']:.1f} | {a['taken']:.1f} | {b['taken'] - a['taken']:+.1f} | "
                         f"{b['tps'] - a['tps']:+.2f} | {b['mana'] - a['mana']:+.0f} | {b['used']:.2f} |")
    if not found:
        raise ValueError("No pack band with a consistent priority and sufficient history.")
    key = "cleanse" if name == CLEANSE else "purify"
    rest = [e for e in effects if e[key] and e not in chosen and e["on_me"] + e["on_group"] >= MIN_ON_ME]
    if rest:
        lines.extend(["", "## Not simulated", "",
                      "Removable effects that deal no damage, or that landed on you fewer than "
                      f"{MIN_ON_ME} times.", "", "| Effect | Id | Type | On you | On the group | Seconds | Damage |",
                      "|---|---:|---|---:|---:|---:|---:|"])
        for e in rest:
            seconds = "" if e["seconds"] is None else f"{e['seconds']:.1f}"
            lines.append(f"| {e['name']} | {e['spell_id']} | {e['type']} | {e['on_me']} | {e['on_group']} | "
                         f"{seconds} | {e['damage']:.0f} |")
    return "\n".join(lines) + "\n"


def main():
    ability_comparison.run(report, __doc__, extra=[("--debuffs", dict(
        required=True, type=lambda p: json.loads(Path(p).read_text()),
        help="Output of pipeline/debuff_scan.py"))])


if __name__ == "__main__":
    main()
