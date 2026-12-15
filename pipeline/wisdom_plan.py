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
from dataclasses import replace
from pathlib import Path

import _paths  # noqa: F401
import advice_vs_play as avp
import pull_alternatives as pa
import pull_sim_report as replay
import switch_thresholds as st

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
    where = "" if not hold or hold_most is None else f" with {hold_most} enem{'y' if hold_most == 1 else 'ies'} or fewer"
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
    import enemy_profiles
    ch = replay.theory.Character(data, db, consts, which="recorded")
    sample = enemy_profiles.replay_sample(sessions, data)
    _, prepared = replay.prepared_pulls(ch, data, db, consts, None, regen_by_pull=True, historical_build=True,
                                        dual_wield=enemy_profiles.dual_wielders(sample))
    pulls = []
    for row, carried in pa.ordered(prepared):
        setup, start, _, _ = replay.replay_health(row)
        row = dict(row, encounter=replay.finite_encounter(row["trace"], row["encounter"])) if finite else row
        pulls.append((row, carried, setup, start))
    if not pulls or ps.WISDOM not in pulls[-1][2].spells:
        return None

    def play(make, recorded_ends):
        out = []
        for k in range(runs):
            total = dict(threat=0.0, taken=0.0, wait=0.0, deaths=0, lowest=1.0, seconds=0.0, wisdom=0.0)
            ends, dead = [], False
            for i, (row, carried, setup, start) in enumerate(pulls):
                if carried and not dead:
                    cap = setup.char["MANA"]
                    opening = min(cap, max(0.0, start.mana + ends[-1] - recorded_ends[i - 1]))
                    missing = max(0.0, min(start.mana, reserve * cap) - opening)
                    total["wait"] += missing / (cap * rate)
                    start = replace(start, mana=opening + missing)
                r = ps.Pull(setup, row["encounter"], start, make(setup, row["encounter"]), replay.fixed_casts(row),
                            seed + k).run()
                dead = r.died_at is not None
                total["deaths"] += dead
                total["threat"] += r.threat
                total["taken"] += r.taken["melee"] + r.taken["other"]
                total["seconds"] += r.seconds
                total["wisdom"] += r.mana_gained["wisdom_seal"] + r.mana_gained["wisdom_judged"]
                if r.lowest_share is not None:
                    total["lowest"] = min(total["lowest"], r.lowest_share)
                ends.append(r.mana_end)
            total["mana_end"] = ends[-1] / pulls[-1][2].char["MANA"]
            out.append(total)
        return out

    def auto(setup, encounter):
        return st.Auto(avp.policies_for(orders, setup, encounter), avp.LOW_HEALTH, avp.SAVE_SHARE)

    # Mean mana your recorded casts leave after each pull, over the trials.
    rec = [[ps.Pull(setup, row["encounter"], start, None, row["casts"], seed + k).run()
            for row, _, setup, start in pulls] for k in range(runs)]
    mean_ends = [statistics.mean(e[i].mana_end for e in rec) for i in range(len(pulls))]
    # Recorded length against your recorded casts' replay, per pull: the check on finite health.
    replayed = [(row["trace"]["length"], statistics.mean(e[i].seconds for e in rec))
                for i, (row, _, _, _) in enumerate(pulls)]
    ways = {BASE: play(auto, mean_ends)}
    for below, hold, most in plans:
        ways[plan_name(below, hold, most)] = play(
            lambda setup, enc, b=below, h=hold, m=most: Bank(auto(setup, enc), b, h, m), mean_ends)
    return dict(zone=data["selection"].get("instance") or (pulls[0][0]["trace"].get("zone")),
                pulls=len(pulls), stretches=sum(not c for _, c, _, _ in pulls),
                cap=pulls[-1][2].char["MANA"], ways=ways, replayed=replayed, finite=finite)



def report(files):
    """Plan minus the advice without Wisdom, summed over runs, with 95% intervals from the paired trials."""
    chains = [c for f in files for c in f["chains"] if c]
    names = list(chains[0]["ways"]) if chains else []
    trials = min(len(c["ways"][BASE]) for c in chains) if chains else 0
    lines = ["# Banking mana with Seal of Wisdom over whole runs", "",
             f"{len(chains)} recorded runs, {sum(c['pulls'] for c in chains)} pulls, {trials} paired trials each. "
             "Time is the pulls' length plus drinking. Differences are each plan minus the advice without Wisdom, "
             "summed over the runs; ± is a 95% interval over trials.", "", "{baseline}", "",
             "| Plan | Time (s) | Drinking (s) | Threat/s of time | Damage taken | Lowest health (points) | Deaths "
             "| Wisdom mana | Mana at the end (% of max) |",
             "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]

    def per_trial(name, get):
        return [sum(get(c["ways"][name][k]) for c in chains) for k in range(trials)]

    def diff(name, get):
        a, b = per_trial(BASE, get), per_trial(name, get)
        d = [y - x for x, y in zip(a, b)]
        mean = statistics.mean(d)
        half = 1.96 * statistics.stdev(d) / math.sqrt(len(d)) if len(d) > 1 else 0.0
        return mean, half, statistics.mean(a)

    pairs = [p for c in chains if c.get("finite") for p in c.get("replayed", ())]
    if pairs:
        lines.insert(lines.index("{baseline}"), (
            f"Enemies that died in the recording die from damage. Your recorded casts replayed that way last "
            f"{sum(b for _, b in pairs):,.0f} s against {sum(a for a, _ in pairs):,.0f} s recorded over {len(pairs)} "
            f"pulls (mean absolute difference {statistics.mean(abs(b - a) for a, b in pairs):.1f} s a pull)."))
        lines.insert(lines.index("{baseline}"), "")
    if chains:
        lines[lines.index("{baseline}")] = (
            f"Advice without Wisdom: {statistics.mean(per_trial(BASE, lambda t: t['seconds'])):,.0f} s of pulls, "
            f"{statistics.mean(per_trial(BASE, lambda t: t['wait'])):,.0f} s of drinking, "
            f"{statistics.mean(per_trial(BASE, lambda t: t['taken'])):,.0f} damage taken.")
    for name in names:
        time = diff(name, lambda t: t["seconds"] + t["wait"])
        wait = diff(name, lambda t: t["wait"])
        base_rate = statistics.mean(per_trial(BASE, lambda t: t["threat"])) / time[2]
        rates = [sum(c["ways"][name][k]["threat"] for c in chains)
                 / sum(c["ways"][name][k]["seconds"] + c["ways"][name][k]["wait"] for c in chains)
                 for k in range(trials)]
        taken = diff(name, lambda t: t["taken"])
        lowest = diff(name, lambda t: t["lowest"])
        deaths = diff(name, lambda t: t["deaths"])
        wisdom = statistics.mean(per_trial(name, lambda t: t["wisdom"]))
        end = diff(name, lambda t: t["mana_end"])
        lines.append(
            f"| {name} | {time[0]:+.1f} ± {time[1]:.1f} | {wait[0]:+.1f} ± {wait[1]:.1f} "
            f"| {100 * (statistics.mean(rates) / base_rate - 1):+.1f}% | "
            f"{100 * taken[0] / max(taken[2], 1):+.1f}% ± {100 * taken[1] / max(taken[2], 1):.1f} | "
            f"{100 * lowest[0] / max(len(chains), 1):+.2f} | {deaths[0]:+.2f} | {wisdom:,.0f} | "
            f"{100 * end[0] / max(len(chains), 1):+.1f} |")
    lines += ["", "## By run", "", "| Run | Pulls | Plan | Time (s) | Drinking (s) | Damage taken | Threat |",
              "| --- | ---: | --- | ---: | ---: | ---: | ---: |"]
    for c in chains:
        base = c["ways"][BASE]
        for name in names[1:]:
            way = c["ways"][name]
            n = min(len(base), len(way))
            dt = statistics.mean(way[k]["seconds"] + way[k]["wait"] - base[k]["seconds"] - base[k]["wait"]
                                 for k in range(n))
            dw = statistics.mean(way[k]["wait"] - base[k]["wait"] for k in range(n))
            tk = statistics.mean(way[k]["taken"] - base[k]["taken"] for k in range(n))
            th = statistics.mean(way[k]["threat"] - base[k]["threat"] for k in range(n))
            lines.append(f"| {c.get('name') or c['zone']} | {c['pulls']} | {name} | {dt:+.1f} | {dw:+.1f} "
                         f"| {tk:+.0f} | {th:+.0f} |")
    return "\n".join(lines) + "\n"


def main():
    import fpl_export as fe
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--rotation-data", type=Path, help="The installed RotationData.lua whose orders are played")
    parser.add_argument("--inputs", type=Path, help="A recorded export to replay")
    parser.add_argument("--sv", type=Path, help="Intact SavedVariables matching the export")
    parser.add_argument("--runs", type=int, default=10, help="Trials per run and way of playing")
    parser.add_argument("--history", type=Path, default=Path(fe.REPO) / "inputs/auto/dungeon-history.json",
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
        import rotation_cumulative
        consts = fe.load_constants()
        data = replay.gear.model_modes.load_inputs(args.inputs)
        db = fe.load_sv(args.sv or data.get("saved_variables") or consts["paths"]["saved_variables"])
        sessions = rotation_cumulative.history_sessions(args.history, consts["character"]["guid"])
        result = chain(data, db, consts, st.load_orders(args.rotation_data), runs=args.runs, sessions=sessions,
                       reserve=args.reserve, rate=args.rate, finite=args.finite)
        if result:
            result["name"] = args.inputs.stem
        args.rows[0].write_text(json.dumps(dict(chains=[result])), encoding="utf-8")
        print(f"{args.inputs.name}: {result and result['pulls']} pulls written to {args.rows[0]}")
        return
    files = [json.loads(path.read_text(encoding="utf-8")) for path in args.rows]
    text = report(files)
    if args.out:
        args.out.write_text(text, encoding="utf-8")
    else:
        print(text)


if __name__ == "__main__":
    main()
