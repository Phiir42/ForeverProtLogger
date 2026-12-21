"""Where the replay's mana inside a pull leaves the log's: a ledger of each recorded pull against its replay.

For every replayable pull of each finished run whose combat log is on this PC, the pull is replayed with your recorded
casts and only what the mana pays for (pull_sim.afford_casts, as run_mana.Chain plays it) from its recorded opening
mana to the last mana reading the log confirms (`measure_point`). The log's ledger over the same seconds is its
opening, that reading, the costs your casts paid (their native costs) and the gains it logged by spell; what is left
(`residual`) is the regeneration plus any gain the log doesn't show and any cost it reports wrong. The replay's ledger
is its paid costs and its gains by kind. The difference in ending mana splits into costs, modeled returns (Shield
Specialization, Wisdom, talents and items, which the replay rolls), recorded gains (which the replay copies from the
log), regeneration and a remainder (mana lost at a full or empty bar). Per spell the cast counts and unit costs are
compared too. Writes inputs/auto/mana-error.md (aggregate figures, no names) and a JSON row file beside it.

  python pipeline/mana_error.py [--runs 10] [--zones "Maraudon,..."] [--out FILE]
"""
import argparse
import json
import statistics
import time
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from model import pull_sim as ps
from pipeline import forecast_accuracy, fpl_common, fpl_sv
from pipeline import play_disagreements as pd
from pipeline import replay_mana
from pipeline import run_predictions as rp

WORK = rp.WORK
RUNS = 10
MODELED_KEYS = ("refund", "talent", "wisdom_seal", "wisdom_judged", "item")
PARTS = ("cost", "modeled", "recorded", "regen", "remainder")


def measure_point(trace, cap):
    """(seconds, mana) of the last reading in the pull that forecast_accuracy.ending_mana accepts for the pull cut
    there: not a paid cast's own reading, no mana event after it, the maximum confirmed. None without one."""
    for reading in reversed(trace.get("mana_readings") or ()):
        at = reading["t"]
        window = {key: [e for e in trace.get(key, ()) if e["t"] <= at]
                  for key in ("mana_readings", "casts", "mana_changes")}
        mana, reason = forecast_accuracy.ending_mana(dict(window, length=at), cap)
        if reason is None and at > 0:
            return at, mana
    return None


def log_ledger(case):
    """The log's mana over the pull up to measure_point: opening, reading, costs paid, gains by spell, the gains
    the replay copies (replay_mana.recorded_mana_events) and the residual. None when no reading qualifies."""
    trace, setup = case.trace, case.setup
    point = measure_point(trace, setup.char["MANA"])
    if point is None or case.start.mana is None:
        return None
    at, end = point
    costs, unknown, by_spell = 0.0, 0, defaultdict(list)
    for c in trace["casts"]:
        if c["t"] > at:
            continue
        native = c.get("native_cost")
        if native is None:
            unknown += 1
            spell = setup.spells.get(c["name"])
            native = spell.cost if spell else 0.0
        costs += native
        by_spell[c["name"]].append(native)
    gains: Counter = Counter()
    for e in trace["mana_changes"]:
        if e["t"] <= at:
            gains[e["name"]] += e["amount"]
    recorded = sum(amount for t, amount in replay_mana.recorded_mana_events(trace, setup) if t <= at)
    total = sum(gains.values())
    return dict(at=at, start=case.start.mana, end=end, costs=costs, unknown_costs=unknown, gains=dict(gains),
                recorded=recorded, modeled=total - recorded, residual=end - case.start.mana + costs - total,
                by_spell=dict(by_spell))


def sim_ledger(case, at, trials):
    """The replay's mana over the same seconds, means over trials: ending mana, costs paid, gains by kind, and per
    spell the casts made."""
    encounter = replace(case.encounter, max_seconds=at, replay_to_end=True)
    casts = ps.afford_casts([c for c in case.casts if c[0] <= at], case.setup, at)
    results = [ps.Pull(case.setup, encounter, case.start, None, casts, case.seed + k).run() for k in range(trials)]
    gained: Counter = Counter()
    made: Counter = Counter()
    for r in results:
        gained.update(r.mana_gained)
        made.update(name for _, name in r.casts)
    n = len(results)
    return dict(end=statistics.fmean(r.mana_end for r in results), paid=statistics.fmean(r.paid for r in results),
                gained={k: v / n for k, v in gained.items()}, made={k: v / n for k, v in made.items()})


def pull_row(case, trials):
    """One pull's two ledgers and the split of the ending difference (replay less log): PARTS, each the effect on
    the ending mana, so they add up to the difference. None when the log has no usable reading."""
    log = log_ledger(case)
    if log is None:
        return None
    sim = sim_ledger(case, log["at"], trials)
    g = sim["gained"]
    parts = dict(cost=log["costs"] - sim["paid"],
                 modeled=sum(g.get(k, 0.0) for k in MODELED_KEYS) - log["modeled"],
                 recorded=g.get("events", 0.0) - log["recorded"],
                 regen=g.get("regen", 0.0) - log["residual"])
    diff = sim["end"] - log["end"]
    parts["remainder"] = diff - sum(parts.values())
    spells = {}
    for name in set(log["by_spell"]) | set(sim["made"]):
        native = log["by_spell"].get(name, [])
        spell = case.setup.spells.get(name)
        spells[name] = dict(log=len(native), sim=sim["made"].get(name, 0.0), native=native,
                            modeled=spell.cost if spell else None)
    return dict(at=round(log["at"], 2), top=case.setup.char["MANA"], start=log["start"], log_end=log["end"],
                sim_end=round(sim["end"], 1), diff=round(diff, 1), parts={k: round(v, 1) for k, v in parts.items()},
                unknown_costs=log["unknown_costs"], gains=log["gains"],
                sim_gains={k: round(v, 1) for k, v in g.items() if v}, spells=spells)


def summary(rows):
    """Over pulls: count, mean and mean absolute ending difference, and per part its mean, mean absolute value
    and the share of the summed absolute parts it holds."""
    if not rows:
        return dict(pulls=0)
    parts: dict[str, dict] = {}
    out = dict(pulls=len(rows), diff=statistics.fmean(r["diff"] for r in rows),
               abs=statistics.fmean(abs(r["diff"]) for r in rows), parts=parts)
    total = sum(abs(r["parts"][p]) for r in rows for p in PARTS) or 1.0
    for p in PARTS:
        values = [r["parts"][p] for r in rows]
        parts[p] = dict(mean=statistics.fmean(values), abs=statistics.fmean(abs(v) for v in values),
                               share=sum(abs(v) for v in values) / total)
    return out


def spell_summary(rows):
    """Per spell over pulls: recorded and replayed casts, the median native cost the log reports and the model's."""
    log: Counter = Counter()
    sim: Counter = Counter()
    native: defaultdict[str, list] = defaultdict(list)
    modeled: dict = {}
    for r in rows:
        for name, s in r["spells"].items():
            log[name] += s["log"]
            sim[name] += s["sim"]
            native[name].extend(s["native"])
            if s["modeled"] is not None:
                modeled[name] = s["modeled"]
    return {name: dict(log=log[name], sim=round(sim[name], 1),
                       native=statistics.median(native[name]) if native[name] else None,
                       modeled=modeled.get(name)) for name in sorted(log.keys() | sim.keys())}


def gain_summary(rows):
    """Logged gains by spell and the replay's by kind, summed over pulls."""
    log: Counter = Counter()
    sim: Counter = Counter()
    for r in rows:
        log.update(r["gains"])
        sim.update(r["sim_gains"])
    return dict(log=dict(log), sim={k: round(v) for k, v in sim.items()})


def rows(consts, sessions, trials=RUNS, zones=None, work=WORK):
    db = fpl_sv.load_sv(consts["paths"]["saved_variables"])
    template, _ = rp.template(consts, db, work)
    out = []
    for run in sorted(rp.finished_runs(sessions, time.time()), key=lambda r: r["end"]):
        if zones and run["zone"] not in zones:
            continue
        log = rp.log_for(consts, run["session"])
        if log is None:
            continue
        cases = pd.collect_cases(template, log, run["zone"], sessions, trials)
        pulls = []
        for c, band in cases:
            p = pull_row(c, trials)
            if p is not None:
                pulls.append(dict(p, band=band))
        out.append(dict(zone=run["zone"], session=run["session"][:10], pulls=pulls, replayable=len(cases)))
        print(f"{run['zone']} {run['session'][:10]}: {len(pulls)} of {len(cases)} pulls", flush=True)
    return out


def _part_cells(s):
    return " | ".join(f"{s['parts'][p]['mean']:+.0f} ({s['parts'][p]['abs']:.0f}, {s['parts'][p]['share']:.0%})"
                      for p in PARTS)


def report(found):
    every = [p for r in found for p in r["pulls"]]
    lines = ["# Mana inside a pull: the replay against the log", "",
             "Each pull replayed with your casts and only what the mana pays for, from its recorded opening to the "
             "last confirmed mana reading. Differences are the replay less the log at that reading. Each part is its "
             "effect on the ending mana: mean (mean absolute, share of all absolute parts). Cost: the log's paid "
             "costs less the replay's. Modeled: the replay's Shield Specialization, Wisdom, talent and item returns "
             "less the log's. Recorded: gains the replay copies from the log (clipped at a full bar). Regeneration: "
             "the replay's regeneration less the log's residual (ending less opening plus costs less logged gains). "
             "Remainder: what the bar's limits took.", "",
             "| Run | Pulls (of replayable) | Ending difference | " + " | ".join(PARTS) + " |",
             "|---|---:|---:|" + "---:|" * len(PARTS)]
    for r in found + [dict(zone="All runs", session="", pulls=every, replayable=sum(x["replayable"] for x in found))]:
        s = summary(r["pulls"])
        if not s["pulls"]:
            continue
        lines.append(f"| {r['zone']} {r['session']} | {s['pulls']} ({r['replayable']}) | {s['diff']:+.0f} "
                     f"({s['abs']:.0f}) | {_part_cells(s)} |")
    bands = defaultdict(list)
    for p in every:
        bands[p.get("band")].append(p)
    lines += ["", "By band:", "", "| Band | Pulls | Ending difference | " + " | ".join(PARTS) + " |",
              "|---|---:|---:|" + "---:|" * len(PARTS)]
    for band, ps_ in sorted(bands.items(), key=lambda kv: str(kv[0])):
        s = summary(ps_)
        lines.append(f"| {band} | {s['pulls']} | {s['diff']:+.0f} ({s['abs']:.0f}) | {_part_cells(s)} |")
    lines += ["", "Per spell over every pull:", "", "| Spell | Logged casts | Replayed casts | Native cost (median) "
              "| Modeled cost |", "|---|---:|---:|---:|---:|"]
    for name, s in spell_summary(every).items():
        native = "-" if s["native"] is None else f"{s['native']:.0f}"
        modeled = "-" if s["modeled"] is None else f"{s['modeled']:.0f}"
        lines.append(f"| {name} | {s['log']} | {s['sim']:.1f} | {native} | {modeled} |")
    g = gain_summary(every)
    lines += ["", "Gains over every pull, logged by spell: " + ", ".join(f"{k} {v:.0f}" for k, v in
                                                                         sorted(g["log"].items())),
              "", "Replayed by kind: " + ", ".join(f"{k} {v:.0f}" for k, v in sorted(g["sim"].items())), ""]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=RUNS, help="trials per pull")
    ap.add_argument("--zones", help="comma-separated dungeons (default: every one)")
    ap.add_argument("--out", type=Path, default=WORK / "mana-error.md")
    args = ap.parse_args()
    consts = fpl_common.load_constants()
    sessions = json.loads((WORK / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
    found = rows(consts, sessions, args.runs, set(args.zones.split(",")) if args.zones else None)
    args.out.write_text(report(found), encoding="utf-8")
    args.out.with_suffix(".json").write_text(json.dumps(found, default=str), encoding="utf-8")
    print(f"wrote {args.out}")


if __name__ == "__main__":
    main()
