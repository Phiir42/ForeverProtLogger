"""Compare two ways to replay a disagreement over a finished dungeon run.

    python -m research.adaptive_disagreements SESSION ZONE [--advice SPELL] [--runs 20] [--json FILE] [--out FILE]

Reads the local combat log and save, dungeon history, export and RotationData.lua used by the disagreement report.
Prints Markdown or writes it to --out. The optional JSON file holds the same paired estimates and the pull starts.
Neither file is an input to the installed advice or the after-run job.
"""
import argparse
import json
import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path

from model import pull_sim as ps
from pipeline import carried_runs, disagreement_report, fpl_common, fpl_sv, run_predictions
from pipeline import play_disagreements as pd
from pipeline import run_mana as rm
from pipeline.generated import write_atomic
from pipeline.replay_experiment import load_orders


def fits(sim, name):
    """A replacement may not put a pending cast on cooldown. As in afford_casts, this uses the recorded future.
    The queue includes delayed presses. An unknown spell might need the global cooldown."""
    spell = sim.spells[name]
    family = spell.family or name
    gcd = spell.global_cooldown(family, sim.gcd_scale)
    for when, _, kind, arg in sim.heap:
        if kind != ps.EV_CAST:
            continue
        other = sim.spells.get(arg[0])
        if (other is None or other.gcd) and when + ps.EPS < sim.now + gcd:
            return False
        if other and (other.family or arg[0]) == family and when + ps.EPS < sim.now + spell.cooldown:
            return False
    return True


class Slot:
    """The Auto policy sees the pull through one available press. Restricting the choice to an instant on the
    same timer is a study assumption. It keeps the player's other presses, including utility, at their times."""

    def __init__(self, sim, timing):
        self.sim, self.timing = sim, timing
        self.seen = 0
        self.sampled_casts = -1
        self.missed = self.used = None

    def __getattr__(self, name):
        return getattr(self.sim, name)

    def usable(self, name, *, check_mana=True):
        if self.used or not self.timing.chosen(name):
            return False
        spell, missed = self.spells[name], self.spells[self.missed]
        return (not spell.cast_time and bool(spell.gcd) == bool(missed.gcd) and spell.cost < missed.cost
                and self.sim.usable(name, check_mana=check_mana) and fits(self.sim, name))

    def cast(self, name):
        if self.sim.cast(name):
            self.used = name
            return True
        return False

    def wait_for_mana(self, price):
        # No extra attempts. The recorded cast already waited until its last possible press.
        pass


class Replacements:
    """A pull policy that acts only on a new, final mana skip from afford_casts. A missing seal alone cannot
    trigger a replacement. For this study Auto samples threat at first contact, casts and replacement decisions.
    An unrelated simulator wake must not give Auto a new reading of the rival's threat curve."""

    def __init__(self, case, orders):
        self.auto = pd.advice_policy(orders, case)
        self.timing = pd.timing(case)
        self.slot = None
        self.counts = Counter()

    def __call__(self, sim):
        if self.slot is None or self.slot.sim is not sim:
            self.slot = Slot(sim, self.timing)
        slot = self.slot
        if len(sim.issues) > slot.seen:
            slot.seen = len(sim.issues)
            when, name, why = sim.issues[-1]
            if (when == sim.now and when < sim.enc.max_seconds and why.startswith("skipped:")
                    and why.endswith(" mana missing") and self.timing.chosen(name)):
                slot.missed, slot.used = name, None
                self.auto(slot)
                slot.sampled_casts = len(sim.casts)
                if slot.used is not None:
                    self.counts[name, slot.used] += 1
                    # run_mana.measure counts only the unfilled presses as skipped in this trial.
                    sim.issues[-1] = (when, name, f"replaced with {slot.used}")
                return
        if slot.sampled_casts != len(sim.casts):
            slot.sampled_casts = len(sim.casts)
            self.auto.pressure(slot)


@dataclass
class Replay:
    rows: list
    counts: list[Counter]

    def replacements(self):
        result = Counter()
        for counts in self.counts:
            result.update(counts)
        return result


def replay(chain, orders, edits=None, control=None):
    """Each trial opens at the logged mana plus the difference carried against its matching adaptive control.
    Reuse the control before the first edit in each uninterrupted stretch, including any replacements it made."""
    edits = edits or {}
    policies, casts = {}, {}
    counts = list(control.counts) if control else [Counter() for _ in chain.cases]
    changed = False
    for i, case in enumerate(chain.cases):
        if i in chain.first:
            changed = False
        changed = changed or i in edits
        if changed or control is None:
            policies[i] = Replacements(case, orders)
            casts[i] = edits.get(i, case.casts)
            counts[i] = policies[i].counts
    anchor = control.rows if control else None
    rows = chain.play(casts=casts, policies=policies, base=anchor, anchor=anchor)
    return Replay(rows, counts)


MEASURES = (*rm.MEASURES, "skipped")


def changes(after, before):
    """One difference per seed, keeping unmeasured outcomes unknown even when nothing changed."""
    return [{k: a[k] - b[k] if a[k] is not None and b[k] is not None else None for k in MEASURES}
            for a, b in zip(after, before, strict=True)]


def estimate(trials):
    effect, noise = {}, {}
    for key in MEASURES:
        values = [trial[key] for trial in trials if trial[key] is not None]
        effect[key] = round(statistics.fmean(values), 6) if values else None
        noise[key] = round(2 * statistics.stdev(values) / len(values) ** 0.5, 6) if len(values) > 1 else None
    return dict(effect=effect, noise=noise)


def experiment(chain, orders, base, control, edits):
    fixed = chain.play(casts=edits, base=base, anchor=base)
    adaptive = replay(chain, orders, edits, control)
    f = changes(rm.totals(fixed, chain.cases), rm.totals(base, chain.cases))
    a = changes(rm.totals(adaptive.rows, chain.cases), rm.totals(control.rows, chain.cases))
    counts = adaptive.replacements()
    n = chain.trials
    return dict(fixed=estimate(f), adaptive=estimate(a), difference=estimate(changes(a, f)),
                replacements=counts.total() / n, control_replacements=control.replacements().total() / n,
                choices=[dict(missed=missed, cast=cast, count=count / n)
                         for (missed, cast), count in counts.most_common()])


def patterns(cases, orders, advice):
    """Group exactly the edits and counts the after-run report uses, including its timing and reaction checks."""
    reaction = pd.run_reaction([c for c, _ in cases])
    edits = defaultdict(dict)
    instances = Counter()
    for i, (case, band) in enumerate(cases):
        record, by_name = pd.analyse_pull(case, orders, band, reaction)
        for key, casts in by_name.items():
            kind, yours, pick = (None if x == "None" else x for x in key.split("|"))
            if advice is not None and pick != advice:
                continue
            name = band, kind, yours, pick
            edits[name][i] = casts
            instances[name] += record["patterns"][key]["n"]
    for name, n in instances.most_common():
        band, kind, yours, pick = name
        yield dict(band=band, kind=kind, yours=yours, advice=pick, instances=n, pulls=len(edits[name])), edits[name]


def compare(cases, orders, changes_between, advice):
    plain = [c for c, _ in cases]
    chain = rm.Chain(plain, rm.links(plain, changes_between))
    base = chain.play()
    control = replay(chain, orders)
    return [dict(item, **experiment(chain, orders, base, control, edits))
            for item, edits in patterns(cases, orders, advice)]


def document(cases, orders, changes_between, zone, session, advice=None):
    if not cases:
        raise fpl_common.Stop("No replayable pulls in that run.")
    return dict(session=session, zone=zone, level=cases[0][0].level, pulls=len(cases),
                starts=[c.when for c, _ in cases], trials=min(c.runs for c, _ in cases), advice_filter=advice,
                patterns=compare(cases, orders, changes_between, advice))


def _cell(row, key):
    value, noise = row["effect"][key], row["noise"][key]
    if value is None:
        return "-"
    if key == "lowest":
        value = 100 * value
        noise = None if noise is None else 100 * noise
    return f"{value:+,.2f}" + (f" ± {noise:,.2f}" if noise is not None else "")


def report(doc):
    lines = [f"# Mana and missed casts in {doc['zone']}", "",
             f"{doc['session']}, starting level {doc['level']}, {doc['pulls']} pulls and {doc['trials']} trials.",
             "", "Each row estimates the effect of changing one pattern against your casts under the same rule. "
             "Each pull opens at its recorded mana plus the change carried from earlier pulls. Pull lengths stay "
             "as recorded and there is no drinking.", "",
             "Both replays wait for mana as long as the next press allows. Fixed then skips the cast. Adaptive "
             "tries one cheaper instant from the installed order on the same timer, including in the control. "
             "It samples threat at first contact, casts and replacement decisions. "
             "It uses later recorded presses to avoid cooldown conflicts. This is a hindsight estimate. A missing "
             "seal or a missed utility spell alone never triggers another cast.", "",
             "Difference is adaptive minus fixed, paired within trials. ± gives two standard errors. Lowest health "
             "is the run mean over pulls with your casts and a health reading. A dash means no measurement. "
             "These estimates leave the after-run verdicts unchanged.", ""]
    if doc["advice_filter"]:
        lines.extend([f"Only patterns where the advice casts {doc['advice_filter']} are included.", ""])
    if not doc["patterns"]:
        lines.append("No disagreements matched.")
    for p in doc["patterns"]:
        lines += [f"## {p['band']}, {p['yours'] or 'nothing'} to {p['advice'] or 'nothing'}", "",
                  f"{p['instances']} moments in {p['pulls']} pulls. Replacements per trial averaged "
                  f"{p['replacements']:.2f} with this change and {p['control_replacements']:.2f} without it.", "",
                  "| Replay | Survival cost (healer pools) | Lowest health (points) | Damage taken | Threat | "
                  "Damage dealt | Unfilled presses |", "|---|---:|---:|---:|---:|---:|---:|"]
        for key in ("fixed", "adaptive", "difference"):
            lines.append(f"| {key.capitalize()} | " + " | ".join(_cell(p[key], m) for m in MEASURES) + " |")
        lines.append("")
        for row in p["choices"]:
            lines.append(f"- {row['cast']} replaced {row['missed']} {row['count']:.2f} times per trial.")
        if p["choices"]:
            lines.append("")
    return "\n".join(lines) + "\n"


def load_cases(session, zone, work, runs):
    consts = fpl_common.load_constants()
    log = run_predictions.log_for(consts, session)
    if log is None:
        raise fpl_common.Stop(f"No combat log for {session}.")
    db = fpl_sv.load_sv(consts["paths"]["saved_variables"])
    template, _ = run_predictions.template(consts, db, work)
    sessions = json.loads((work / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
    cases = pd.collect_cases(template, log, zone, sessions, runs)
    orders = load_orders(work / "RotationData.lua")
    between = carried_runs.own_mana(log, consts["character"]["guid"])
    return cases, orders, between


def study(session, zone, work, runs, advice):
    return document(*load_cases(session, zone, work, runs), zone, session, advice)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("session")
    parser.add_argument("zone")
    parser.add_argument("--work", type=Path, default=run_predictions.WORK, help="history, export and rotation folder")
    parser.add_argument("--runs", type=int, default=disagreement_report.RUNS, help="trials per pull")
    parser.add_argument("--advice", help="limit the comparison to this advised spell")
    parser.add_argument("--out", type=Path, help="write the Markdown report here instead of printing it")
    parser.add_argument("--json", type=Path, help="also write the paired estimates as JSON")
    args = parser.parse_args(argv)
    if args.runs < 1:
        parser.error("--runs must be positive")
    if args.json and args.out and args.json.resolve() == args.out.resolve():
        parser.error("Use distinct paths for --out and --json.")
    try:
        doc = study(args.session, args.zone, args.work, args.runs, args.advice)
    except fpl_common.Stop as exc:
        parser.error(str(exc))
    if args.out:
        write_atomic(args.out, report(doc))
    else:
        print(report(doc), end="")
    if args.json:
        write_atomic(args.json, json.dumps(doc, allow_nan=False, indent=2) + "\n")


if __name__ == "__main__":
    main()
