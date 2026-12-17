"""When to bank mana with Seal of Wisdom and Judgement of Wisdom over a whole run.

Each addon-recorded run is played in order with the addon's Auto advice (advice_vs_play: Survival under 50% health,
Threat when party threat is urgent, Sustain when it is low, otherwise the band's Threat order from the installed
RotationData.lua), once as it is and once per Wisdom plan around it. Mana carries from pull to pull as
advice_vs_play.chain carries it: a pull opens at its recorded mana plus what the plan left after the pull before,
less what your recorded casts left there. A pull that would open below both its recorded mana and
pull_alternatives.RESERVE of maximum waits for drinking up to the lower of the two at pull_alternatives.DRINK of
maximum per second; that time counts against the run's pace and its threat per second.

A plan (Bank) judges Wisdom on your target while your mana is under `below` of maximum: Seal of Wisdom, Judgement,
then back to Seal of Fury. With `hold` it keeps Seal of Wisdom up after that until mana reaches `hold` of maximum.
The comparison reports, per plan against the advice without Wisdom and summed over the runs: time (pulls plus
drinking), drinking, threat per second of that time, damage taken, lowest health and deaths, and the mana the run
ends with.

Run once per export (--inputs) to write rows, then once over the row files for the report.
"""
import argparse
import json
import math
import statistics
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import advice_trials as avp
from pipeline import pull_alternatives as pa
from pipeline import pull_replay as replay
from pipeline import switch_trials as st
from pipeline.replay_experiment import load_orders

ps = replay.ps

# (below, hold, most enemies engaged for holding) with mana as shares of maximum; hold None judges and returns to
# Seal of Fury.
PLANS = ((0.1, None, None), (0.2, None, None), (0.3, None, None), (0.5, None, None), (0.7, None, None),
         (1.01, None, None),
         (0.1, 0.3, None), (0.2, 0.4, None), (0.3, 0.5, None), (0.5, 0.7, None), (0.3, 0.8, None),
         (0.1, 0.3, 1), (0.2, 0.4, 1), (0.3, 0.5, 1), (0.5, 0.7, 1), (0.5, 0.9, 1), (1.01, 1.01, 1),
         (0.3, 0.5, 2), (0.3, 1.01, 1),
         (0.08, 0.57, 1), (0.12, 0.57, 1), (0.12, 0.57, None))
BASE = "Advice without Wisdom"
JUDGE_SOON = 1.5    # s: a Judgement ready within this long lets the seal change to Wisdom


def plan_name(below, hold, hold_most=None):
    judge = "always" if below > 1 else f"under {100 * below:.0f}%"
    held = "" if not hold else ", keep the seal" if hold > 1 else f", hold the seal to {100 * hold:.0f}%"
    where = "" if not hold or hold_most is None else (f" with {hold_most} "
        f"enem{'y' if hold_most == 1 else 'ies'} or fewer")
    return f"Judge Wisdom {judge}{held}{where}"


class Bank(ps.Priority):
    """Plays `inner` and judges Wisdom on your target while mana is under `below` of maximum (see the module
    docstring). A Priority with no order of its own, so the simulator wakes it when a cooldown or a seal ends."""

    def __init__(self, inner, below, hold=None, hold_most=None):
        super().__init__(())
        self.inner, self.below, self.hold, self.hold_most = inner, below, hold, hold_most
        self.sim, self.holding = None, False

    def __call__(self, sim):
        if sim is not self.sim:
            self.sim, self.holding = sim, False
        share = sim.mana / sim.max_mana
        crowded = self.hold_most is not None and sim.engaged > self.hold_most
        if self.holding and (share >= self.hold or crowded):
            self.holding = False
        judged = sim.wisdom_on_target()
        want = sim.focus is not None and share < self.below and not judged
        lock = False
        if want or self.holding:
            if not sim.seal_up(ps.WISDOM):
                soon = any(name in sim.spells and sim.ready.get(name, 0.0) <= sim.now + JUDGE_SOON
                           for name in ps.JUDGEMENTS)
                if (soon or self.holding) and sim.usable(ps.WISDOM):
                    sim.cast(ps.WISDOM)
                    return
            else:
                lock = True
            if (self.hold is not None and share < self.hold and not crowded
                    and (judged or sim.seal_up(ps.WISDOM))):
                self.holding = True
        sim.seal_lock = lock or (self.holding and sim.seal_up(ps.WISDOM))
        try:
            self.inner(sim)
        finally:
            sim.seal_lock = False


def chain(data, db, consts, orders, plans=PLANS, runs=10, seed=0, sessions=None, reserve=pa.RESERVE,
          rate=pa.DRINK, finite=False):
    """The export's pulls in order with the advice and with the advice inside each plan. One list per way of
    playing, one dict per trial: per-trial totals (threat, damage taken, pull seconds, drinking seconds, lowest health,
    deaths, mana at the end). With finite, enemies that died in the recording die from damage
    (pull_sim_report.finite_encounter), so a pull with less damage lasts longer."""
    pulls = pa.historical_pulls(data, db, consts, sessions)
    if finite:
        pulls = [(dict(row, encounter=replay.finite_encounter(row["trace"], row["encounter"])), carried, setup, start)
                 for row, carried, setup, start in pulls]
    if not pulls or ps.WISDOM not in pulls[-1][2].spells:
        return None
    recorded = pa.chain_trials(pulls, runs, seed)
    recorded_ends = [r["ends"] for r in recorded]
    # Recorded length against your recorded casts' replay, per pull: the check on finite health.
    replayed = [(row["trace"]["length"], statistics.mean(r["pull_seconds"][i] for r in recorded))
                for i, (row, _, _, _) in enumerate(pulls)]

    def play(make):
        rows = pa.chain_trials(pulls, runs, seed, lambda row, setup: make(setup, row["encounter"]),
                               recorded_ends, reserve=reserve, rate=rate, wisdom=True)
        for total in rows:
            total["mana_end"] /= pulls[-1][2].char["MANA"]
            del total["ends"], total["pull_seconds"]
        return rows

    def auto(setup, encounter):
        return st.Auto(avp.policies_for(orders, setup, encounter), avp.LOW_HEALTH, avp.SAVE_SHARE)

    ways = {BASE: play(auto)}
    for below, hold, most in plans:
        ways[plan_name(below, hold, most)] = play(
            lambda setup, enc, b=below, h=hold, m=most: Bank(auto(setup, enc), b, h, m))
    return dict(zone=data["selection"].get("instance") or (pulls[0][0]["trace"].get("zone")),
                pulls=len(pulls), stretches=sum(not c for _, c, _, _ in pulls),
                cap=pulls[-1][2].char["MANA"], recovery=dict(reserve=reserve, rate=rate), ways=ways,
                replayed=replayed, finite=finite)



def report(files):
    """Plan minus the advice without Wisdom, summed over runs, with 95% intervals from the paired trials."""
    chains = [c for f in files for c in f["chains"] if c]
    if not chains:
        return "# Banking mana with Seal of Wisdom over whole runs\n\nNo eligible runs with Seal of Wisdom.\n"
    names, scenario, trials = _checked_plans(chains)
    recovery = ("Recovery settings were not saved with these rows." if not scenario else
                "No extra waiting for mana." if not scenario["reserve"] else
                f"Extra waiting assumes {scenario['rate']:.2%} of maximum mana per second up to the lower of "
                f"{scenario['reserve']:.1%} and the recorded opening.")
    lines = ["# Banking mana with Seal of Wisdom over whole runs", "",
             f"{len(chains)} recorded runs, {sum(c['pulls'] for c in chains)} pulls, {trials} paired trials each. "
             "Time is the pulls' length plus drinking. Differences are each plan minus the advice without Wisdom, "
             "summed over the runs. Threat per second averages the rate from each trial. "
             "Approximate 95% intervals cover simulation noise only.", "", recovery, ""]
    pairs = [p for c in chains if c.get("finite") for p in c.get("replayed", ())]
    if pairs:
        lines += [f"Enemies that died in the recording die from damage. Your recorded casts replayed that way last "
                  f"{sum(b for _, b in pairs):,.0f} s against {sum(a for a, _ in pairs):,.0f} s recorded over "
                  f"{len(pairs)} pulls (mean absolute difference {statistics.mean(abs(b - a) for a, b in pairs):.1f} "
                  "s a pull).", ""]
    paired = _PairedTrials(chains, trials)
    lines += [f"Advice without Wisdom: {statistics.mean(paired.per_trial(BASE, lambda t: t['seconds'])):,.0f} s of "
              f"pulls, {statistics.mean(paired.per_trial(BASE, lambda t: t['wait'])):,.0f} s of drinking, "
              f"{statistics.mean(paired.per_trial(BASE, lambda t: t['taken'])):,.0f} damage taken.", "",
              "| Plan | Time (s) | Drinking (s) | Threat/s of time | Damage taken | Lowest health (points) | Deaths "
              "| Wisdom mana | Mana at the end (% of max) |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    base_rate = paired.mean_rate(BASE)
    lines += [paired.plan_row(name, base_rate) for name in names]
    lines += ["", "## By run", "", "| Run | Pulls | Plan | Time (s) | Drinking (s) | Damage taken | Threat |",
              "| --- | ---: | --- | ---: | ---: | ---: | ---: |"]
    lines += _by_run_lines(chains, names, trials)
    return "\n".join(lines) + "\n"


def _checked_plans(chains):
    """(plan names, recovery scenario, paired trials) shared by every run; raises ValueError when runs differ."""
    names = list(chains[0]["ways"])
    scenario = chains[0].get("recovery")
    if any(c.get("recovery") != scenario for c in chains):
        raise ValueError("Compare runs with the same recovery assumptions. Regenerate older rows separately.")
    if BASE not in names or any(set(c["ways"]) != set(names) for c in chains):
        raise ValueError("Every run must compare the same Wisdom plans and baseline")
    trials = min(len(c["ways"][BASE]) for c in chains)
    if not trials or any(len(w) != len(c["ways"][BASE]) for c in chains for w in c["ways"].values()):
        raise ValueError("Each plan needs one result per baseline trial in its run")
    return names, scenario, trials


class _PairedTrials:
    """Sums over the runs per paired trial, and plan-minus-baseline differences with 95% intervals."""

    def __init__(self, chains, trials):
        self.chains, self.trials = chains, trials

    def per_trial(self, name, get):
        return [sum(get(c["ways"][name][k]) for c in self.chains) for k in range(self.trials)]

    def diff(self, name, get):
        a, b = self.per_trial(BASE, get), self.per_trial(name, get)
        d = [y - x for x, y in zip(a, b)]
        mean = statistics.mean(d)
        half = 1.96 * statistics.stdev(d) / math.sqrt(len(d)) if len(d) > 1 else 0.0
        return mean, half, statistics.mean(a)

    def mean_rate(self, name):
        amounts = self.per_trial(name, lambda t: t["threat"])
        elapsed = self.per_trial(name, lambda t: t["seconds"] + t["wait"])
        if any(t <= 0 for t in elapsed):
            return None
        return statistics.mean(a / t for a, t in zip(amounts, elapsed))

    def interval(self, mean, half):
        return f"{mean:+.1f}" + (f" ± {half:.1f}" if self.trials > 1 else "")

    def plan_row(self, name, base_rate):
        """The table row of one plan against the advice without Wisdom."""
        interval, runs = self.interval, max(len(self.chains), 1)
        time = self.diff(name, lambda t: t["seconds"] + t["wait"])
        wait = self.diff(name, lambda t: t["wait"])
        rate = self.mean_rate(name)
        threat = f"{100 * (rate / base_rate - 1):+.1f}%" if base_rate and rate is not None else "n/a"
        taken = self.diff(name, lambda t: t["taken"])
        damage = interval(100 * taken[0] / taken[2], 100 * taken[1] / taken[2]) + "%" if taken[2] else "n/a"
        lowest = self.diff(name, lambda t: t["lowest"])
        deaths = self.diff(name, lambda t: t["deaths"])
        wisdom = statistics.mean(self.per_trial(name, lambda t: t["wisdom"]))
        end = self.diff(name, lambda t: t["mana_end"])
        return (f"| {name} | {interval(*time[:2])} | {interval(*wait[:2])} | {threat} | {damage} | "
                f"{100 * lowest[0] / runs:+.2f} | {deaths[0]:+.2f} | {wisdom:,.0f} | "
                f"{100 * end[0] / runs:+.1f} |")


def _by_run_lines(chains, names, n):
    """Each plan minus the baseline per run, as table rows."""
    lines = []
    for c in chains:
        base = c["ways"][BASE]
        for name in names:
            if name == BASE:
                continue
            way = c["ways"][name]
            dt = statistics.mean(way[k]["seconds"] + way[k]["wait"] - base[k]["seconds"] - base[k]["wait"]
                                 for k in range(n))
            dw = statistics.mean(way[k]["wait"] - base[k]["wait"] for k in range(n))
            tk = statistics.mean(way[k]["taken"] - base[k]["taken"] for k in range(n))
            th = statistics.mean(way[k]["threat"] - base[k]["threat"] for k in range(n))
            lines.append(f"| {c.get('name') or c['zone']} | {c['pulls']} | {name} | {dt:+.1f} | {dw:+.1f} "
                         f"| {tk:+.0f} | {th:+.0f} |")
    return lines


def main():
    from pipeline import fpl_common
    from pipeline import replay_experiment as rx
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rotation-data", type=Path, help="The installed RotationData.lua whose orders are played")
    parser.add_argument("--inputs", type=Path, help="A recorded export to replay")
    parser.add_argument("--sv", type=Path, help="Intact SavedVariables matching the export")
    parser.add_argument("--runs", type=int, default=10, help="Trials per run and way of playing")
    parser.add_argument("--history", type=Path, default=Path(fpl_common.REPO) / "inputs/auto/dungeon-history.json",
                        help="Dungeon history that names the dual wielding enemies")
    parser.add_argument("--reserve", type=float, default=pa.RESERVE,
                        help="Share of maximum mana a pull waits for when it would open below its recorded mana")
    parser.add_argument("--rate", type=float, default=pa.DRINK,
                        help="Share of maximum mana gained per second of that wait (drinking by default)")
    parser.add_argument("--finite", action="store_true",
                        help="Enemies that died in the recording die from damage instead of at their recorded time")
    parser.add_argument("--rows", type=Path, nargs="+", required=True,
                        help="With --inputs, the JSON file to write. Without it, the row files to report on")
    parser.add_argument("--out", type=Path, help="Write the report here instead of printing it")
    args = parser.parse_args()
    if args.inputs:
        if not args.rotation_data or len(args.rows) != 1:
            parser.error("--inputs needs --rotation-data and one --rows file")
        consts, data, db = rx.load_export(args.inputs, args.sv)
        sessions = rx.history(args.history, consts)
        result = chain(data, db, consts, load_orders(args.rotation_data), runs=args.runs, sessions=sessions,
                       reserve=args.reserve, rate=args.rate, finite=args.finite)
        if result:
            result["name"] = args.inputs.stem
        args.rows[0].write_text(json.dumps(dict(chains=[result])), encoding="utf-8")
        print(f"{args.inputs.name}: {result and result['pulls']} pulls written to {args.rows[0]}")
        return
    files = rx.read_files(args.rows)
    try:
        text = report(files)
    except ValueError as exc:
        parser.error(str(exc))
    rx.emit(text, args.out)


if __name__ == "__main__":
    main()
