"""Whole dungeon runs on the pull simulator: each recorded pull of a run played in order, with your mana, cooldowns
and Forbearance carried from one pull to the next instead of reset.

The one-pull model (pull_replay, live_encounters) opens every pull with the recorded mana and every defensive
cooldown ready, so it cannot say what a cooldown that lasts longer than a pull is worth, or whether it is ready
when a boss comes. Here a run is one dungeon of one combat log, its pulls in recorded order and at their recorded
start times:

- Mana: the first pull opens at its recorded mana. Each later pull opens at what the pull before it left, plus
  out-of-combat regeneration over the gap (pull_rules.regen: MP5 and Mana Spring always, Spirit once five seconds
  have passed since the last spend), less what you spent between the two pulls in the log (seals, blessings,
  Righteous Fury, Cleanse, a pre-pull Consecration). No drinking is added: Chris pulls on low mana and climbs back
  with Wisdom. The gap is the recorded time from one pull's start to the next less the simulated pull's length.
- Cooldowns: whatever a pull's casts leave cooling down (Pull.ready), worn item procs' internal cooldowns
  (Pull.item_ready, such as Dragon's Call's 45 s) and Forbearance carry over, less the gap.
- Health, seal, Holy Shield and Consecration at the start stay as recorded.

A run is played with the installed advice (switch_trials.Auto over RotationData.lua) and the addon's emergency
ladder (Emergency.lua: Templar's Bulwark under 70% health, Lay on Hands under 25%, Divine Shield under 30% while
Lay on Hands is cooling down). The recorded casts of those spells are taken out (defensive_thresholds.strip). The
ways of playing compared:

  carried     the run as described above
  fresh       every pull opens at its recorded mana with every cooldown ready (the one-pull model's assumption)
  saved       carried, with Lay on Hands and Divine Shield kept for boss pulls (none on trash)

and, with the recorded casts, the opening mana the carry predicts against the log's (validation of the carry).

Run once per combat log (--logs) to write a row file, then once over the row files for the report.
"""
import argparse
import math
import statistics
from dataclasses import replace
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from pipeline import defensive_spells as dt
from pipeline import replay_experiment as rx
from pipeline import switch_trials as st
from pipeline.advice_trials import LOW_HEALTH, SAVE_SHARE, policies_for
from pipeline.carried_runs import (  # noqa: F401  (wr.RunPull etc. stay readable here)
    BAND_PROFILES, LADDER, RUN_BREAK_S, Carry, Ladder, RunPull, after, attach_between, collector, epoch, fit_outside,
    gap_check, gap_mana, opening, own_mana, ps, split_runs,
)

# The "protection" and "favor" ways add Blessing of Protection on yourself last, at a judgement's share.
PROTECTION_RULE = (ps.PROTECTION, 0.15, (ps.LAY_ON_HANDS, ps.DIVINE_SHIELD))
# Guardian's Favor at 2 of 2 ranks: Blessing of Protection's cooldown 1 min shorter per rank (docs/reference).
FAVOR_S = 120.0
# Cooldowns kept for bosses in the "saved" way.
SAVED = (ps.LAY_ON_HANDS, ps.DIVINE_SHIELD)
WAYS = ("recorded", "carried", "fresh", "saved", "protection", "favor")
# Cooldowns (seconds) whose readiness at boss pulls the report gives, for use effects saved for bosses.
BOSS_COOLDOWNS = (120, 180, 300, 480, 600, 900, 1200, 1800)


def way_setup(setup, way):
    """The setup a way plays: with Guardian's Favor's shorter Blessing of Protection cooldown in "favor"."""
    if way != "favor" or ps.PROTECTION not in setup.spells:
        return setup
    bop = setup.spells[ps.PROTECTION]
    return replace(setup, spells={**setup.spells,
                                  ps.PROTECTION: replace(bop, cooldown=max(0.0, bop.cooldown - FAVOR_S))})


def make_policy(pull, setup, orders, way):
    """The advice (switch_trials.Auto) under the way's emergency ladder."""
    base = st.Auto(policies_for(orders, setup, pull.encounter), LOW_HEALTH, SAVE_SHARE)
    rules = LADDER + ((PROTECTION_RULE,) if way in ("protection", "favor") else ())
    return Ladder(base, rules, SAVED if way == "saved" and not pull.boss else ())


def summary(pull, start, result):
    """One played pull: opening mana, measures, the defensive casts and which defensives were ready at its start."""
    return dict(mana_open=start.mana, mana_end=result.mana_end, seconds=result.seconds, threat=result.threat,
                taken=result.taken["melee"] + result.taken["other"],
                lowest=1.0 if result.lowest_share is None else result.lowest_share,
                died=result.died_at is not None,
                used={name: sum(1 for _, cast in result.casts if cast == name) for name in dt.DEFENSIVE},
                ready={name: (start.cooldowns.get(name, 0.0) <= 0
                              and not (name in ps.FORBEARANCE_SPELLS and start.forbearance_left > 0))
                       for name in dt.DEFENSIVE if name in pull.setup.spells})


def play_run(run, orders, way, runs, seed=0, outside=(0.0, 0.0)):
    """Per trial, the summary of each pull of the run played one of WAYS. "recorded" replays your casts with the
    carry; "fresh" opens every pull as recorded with every defensive ready. outside: as gap_mana."""
    out = []
    for k in range(runs):
        carry, pulls = None, []
        for i, pull in enumerate(run):
            recorded = way == "recorded"
            base = pull.recorded_start if recorded else pull.start
            start = base if way == "fresh" or carry is None else opening(pull, base, carry, outside)
            setup = way_setup(pull.setup, way)
            if recorded:
                sim = ps.Pull(setup, pull.recorded_encounter, start, None, pull.recorded, seed + k * len(run) + i)
            else:
                sim = ps.Pull(setup, pull.encounter, start, make_policy(pull, setup, orders, way), pull.casts,
                              seed + k * len(run) + i)
            result = sim.run()
            carry = after(pull, sim, result)
            pulls.append(summary(pull, start, result))
        out.append(pulls)
    return out


def boss_ready(starts, cooldowns=BOSS_COOLDOWNS):
    """{cooldown: share of boss pulls a use is ready on} when the use is spent on every boss pull it is ready for.
    starts: per run, the epoch seconds of its boss pulls."""
    out = {}
    for cd in cooldowns:
        ready = total = 0
        for times in starts:
            last = -math.inf
            for t in sorted(times):
                total += 1
                if t - last >= cd:
                    ready, last = ready + 1, t
        out[cd] = ready / total if total else None
    return out


def means(trials):
    """Per pull, the mean of each measure over trials."""
    n = len(trials)
    out = []
    for i in range(len(trials[0])):
        rows = [t[i] for t in trials]
        out.append(dict(
            {k: sum(r[k] for r in rows) / n for k in ("mana_open", "mana_end", "seconds", "threat", "taken",
                                                     "lowest")},
            died=sum(r["died"] for r in rows) / n,
            used={k: sum(r["used"][k] for r in rows) / n for k in rows[0]["used"]},
            ready={k: sum(r["ready"][k] for r in rows) / n for k in rows[0]["ready"]}))
    return out


def totals(trials, run):
    """Per trial: threat, damage taken, deaths, lowest health on boss pulls and defensive uses over the run."""
    out = []
    for t in trials:
        boss = [p["lowest"] for p, pull in zip(t, run) if pull.boss]
        out.append(dict(threat=sum(p["threat"] for p in t), taken=sum(p["taken"] for p in t),
                        deaths=sum(p["died"] for p in t), boss_lowest=min(boss) if boss else None,
                        used={k: sum(p["used"][k] for p in t) for k in t[0]["used"]}))
    return out


def run_row(run, orders, runs, seed=0, ways=WAYS):
    """The row file entry of one run."""
    gaps = gap_check(run)
    outside = fit_outside(run, gaps)
    fitted = gap_check(run, outside)
    pulls = [dict(stamp=p.stamp, index=p.index, boss=p.boss, seconds=p.seconds, mana_start=p.mana_start,
                  mana_end=p.mana_end, gap_mana=g[1] if g else None, gap_fitted=f[1] if f else None,
                  cap=p.setup.char["MANA"])
             for p, g, f in zip(run, gaps, fitted)]
    played = {}
    for way in ways:
        trials = play_run(run, orders, way, runs, seed, outside)
        played[way] = dict(pulls=means(trials), trials=totals(trials, run))
    return dict(zone=run[0].zone, start=run[0].stamp, pulls=pulls, ways=played, extra_mps=outside[1],
                extra_step=outside[0],
                boss_starts=[p.at for p in run if p.boss])


def log_runs(template, path, sessions, orders, runs, zones=None, seed=0):
    """Row entries for every dungeon run of one combat log."""
    from pipeline import recorded_encounters as lsr
    history = [r for s in sessions.values() for r in s["rows"]]
    zones = zones or {r["zone"] for r in history if r.get("zone")}
    keep: list[RunPull] = []
    lsr.log_rows(template, path, zones, sessions, 1, row_for=collector(history, keep))
    if not keep:
        return []
    attach_between(keep, own_mana(path, template.consts["character"]["guid"]))
    out = []
    for run in split_runs(keep):
        row = run_row(run, orders, runs, seed)
        row["log"] = Path(path).name
        out.append(row)
    return out


# ----- report -----

def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _paired(a, b):
    """Mean and standard error of a - b over paired trials."""
    d = [x - y for x, y in zip(a, b)]
    return statistics.mean(d), (statistics.stdev(d) / math.sqrt(len(d)) if len(d) > 1 else 0.0)


def mana_lines(rows):
    """The opening mana check: the gap model from the log's ending mana, and the whole carry with your casts."""
    yield "## Opening mana"
    yield ""
    yield ("Each pull after a run's first opens at the mana the carry gives it. Gap: from the log's mana at the end "
           "of the pull before, through gap_mana (regeneration, and your recorded spends and gains between the "
           "pulls such as seals, blessings and Cannibalize). Outside: the run's mana gained between pulls that "
           "neither explains, per second (fit_outside also fits an amount once per gap; a camp's Mana Well shows "
           "only so), and the gap error with both added. Carry: the whole chain with your recorded casts replayed "
           "and the outside gains added, so the simulated mana of every pull before feeds in. Mean error and mean "
           "absolute error in mana against the log's opening mana, on the pulls with both readings.")
    yield ""
    yield ("| Run | Pulls | Maximum mana | Gap, error | Gap, abs. error | Outside, mana/s | With it, error "
           "| With it, abs. error | Carry, error | Carry, abs. error |")
    yield "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
    fmt = lambda v: "-" if v is None else f"{v:+.0f}"
    for r in rows:
        carried = r["ways"].get("recorded", {}).get("pulls")
        gap, fitted, carry = [], [], []
        for i, p in enumerate(r["pulls"][1:], 1):
            if p["mana_start"] is None:
                continue
            if p["gap_mana"] is not None:
                gap.append(p["gap_mana"] - p["mana_start"])
                fitted.append(p["gap_fitted"] - p["mana_start"])
            if carried:
                carry.append(carried[i]["mana_open"] - p["mana_start"])
        if not gap and not carry:
            continue
        yield (f"| {r['zone']} {r['start'][:16]} | {len(gap)} / {len(carry)} | {r['pulls'][0]['cap']:.0f} "
               f"| {fmt(_mean(gap))} | {_mean([abs(v) for v in gap]) or 0:.0f} | {r['extra_mps']:.1f} "
               f"| {fmt(_mean(fitted))} | {_mean([abs(v) for v in fitted]) or 0:.0f} "
               f"| {fmt(_mean(carry))} | {_mean([abs(v) for v in carry]) or 0:.0f} |")


def _way_line(way, w, base, bosses):
    """One way of using defensive cooldowns compared with carrying them between pulls."""
    trials, pulls = w["trials"], w["pulls"]
    thr, thr_se = _paired([t["threat"] for t in trials], [t["threat"] for t in base])
    tak, tak_se = _paired([t["taken"] for t in trials], [t["taken"] for t in base])
    total_thr = _mean([t["threat"] for t in base])
    total_tak = _mean([t["taken"] for t in base])
    vs = (lambda d, se, tot: "-" if way == "carried" or not tot else
          f"{100 * d / tot:+.1f}% ± {200 * se / tot:.1f}")
    uses = {k: _mean([t["used"].get(k, 0) for t in trials]) for k in dt.DEFENSIVE}
    ready = _mean([pulls[i]["ready"].get(ps.LAY_ON_HANDS) for i in bosses])
    return (f"| {way} | {_mean([p['mana_open'] for p in pulls]):.0f}"
           f" | {_mean([t['threat'] for t in trials]):,.0f} | {vs(thr, thr_se, total_thr)}"
           f" | {_mean([t['taken'] for t in trials]):,.0f}"
           f" | {vs(tak, tak_se, total_tak)} | {100 * _mean([p['lowest'] for p in pulls]):.1f}"
           f" | {100 * (_mean([t['boss_lowest'] for t in trials]) or 1):.1f}"
           f" | {_mean([t['deaths'] for t in trials]):.2f} | {uses[ps.BULWARK]:.1f}"
           f" | {uses[ps.LAY_ON_HANDS]:.2f} | {uses[ps.DIVINE_SHIELD]:.2f} | {uses[ps.PROTECTION]:.2f}"
           f" | {'-' if ready is None else f'{ready:.0%}'} |")


def way_lines(rows):
    """The ways of playing each run, against the carried run."""
    yield "## Ways of playing the run"
    yield ""
    yield ("Every way plays the installed advice with the emergency ladder (Templar's Bulwark under 70% health, Lay "
           "on Hands under 25%, Divine Shield under 30% while Lay on Hands cools down), the healer as modeled and "
           "the same dice. carried: mana, cooldowns and Forbearance carry from pull to pull. fresh: each pull at "
           "its recorded mana with every defensive ready (the one-pull model). saved: carried, with Lay on Hands "
           "and Divine Shield kept for boss pulls. protection: carried, with Blessing of Protection under 15% "
           "while Lay on Hands and Divine Shield cool down. favor: protection with Guardian's Favor (Blessing of "
           f"Protection {FAVOR_S / 60:.0f} min shorter). Threat and damage taken are per run, with the change "
           "against carried ± two standard errors over paired trials. Lowest health is the run's mean over pulls "
           "and its lowest boss pull (points of maximum). Uses are per run; ready is the share of boss pulls Lay "
           "on Hands was ready for.")
    for r in rows:
        ways = r["ways"]
        if "carried" not in ways:
            continue
        base = ways["carried"]["trials"]
        bosses = [i for i, p in enumerate(r["pulls"]) if p["boss"]]
        yield ""
        yield f"### {r['zone']}, {r['start'][:16]}: {len(r['pulls'])} pulls, {len(bosses)} on bosses"
        yield ""
        yield ("| Way | Opening mana | Threat | vs carried | Damage taken | vs carried | Lowest, mean | Lowest, "
               "boss | Deaths | Bulwark | Lay on Hands | Divine Shield | Protection | LoH ready on bosses |")
        yield "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"
        for way in WAYS[1:]:
            if way not in ways:
                continue
            w = ways[way]
            yield _way_line(way, w, base, bosses)


def boss_lines(rows):
    """Readiness of a use saved for bosses, by cooldown, over the runs' boss pulls."""
    starts = [r["boss_starts"] for r in rows if r["boss_starts"]]
    shares = boss_ready(starts)
    yield "## Use effects saved for bosses"
    yield ""
    yield (f"A use effect spent on every boss pull it is ready for, over the {sum(len(s) for s in starts)} boss "
           f"pulls of {len(starts)} runs (a boss pulled again after a wipe counts again). The share of boss pulls "
           "it is ready on, by cooldown:")
    yield ""
    yield "| Cooldown | " + " | ".join(f"{cd / 60:g} min" for cd in shares) + " |"
    yield "|---|" + "---:|" * len(shares)
    yield "| Ready | " + " | ".join("-" if v is None else f"{v:.0%}" for v in shares.values()) + " |"


def report(rows):
    lines = ["# Whole dungeon runs", ""]
    for part in (mana_lines, way_lines, boss_lines):
        lines += list(part(rows))
        lines.append("")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    rx.add_arguments(parser, "Trials per run and way of playing")
    parser.add_argument("--zones", help="Comma-separated dungeons to play (default: every one in the history)")
    args = parser.parse_args()
    if args.inputs:
        parser.error("whole runs come from combat logs: use --template, --sv and --logs")
    if args.logs:
        if not (args.template and args.rotation_data) or len(args.rows) != 1:
            parser.error("--logs needs --template, --rotation-data and one --rows file")
        from pipeline import recorded_encounters as lsr
        consts, data, db = rx.load_export(args.template, args.sv)
        sessions = rx.history(args.history, consts)
        orders = rx.load_orders(args.rotation_data)
        zones = set(args.zones.split(",")) if args.zones else None
        template = lsr.Template(data, db, consts)
        rows = [r for path in args.logs for r in log_runs(template, path, sessions, orders, args.runs, zones)]
        rx.write_rows(args.rows[0], args.runs, rows)
        return
    rows = sorted((r for f in rx.read_files(args.rows) for r in f["rows"]), key=lambda r: r["start"])
    rx.emit(report(rows), args.out)


if __name__ == "__main__":
    main()
