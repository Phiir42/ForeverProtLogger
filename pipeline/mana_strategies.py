"""Mana strategies over whole dungeon runs: your casts, the installed advice, and the advice changed in how it spends
mana, when it changes to Seal of Wisdom and whether you drink, each played through every recorded run with the mana
carried from pull to pull (run_mana.Chain, anchored to the log's openings, the same dice for every strategy).

The advice plays the pulls where you did something, after your reaction time (play_disagreements.way_policies, the
"advice after your reaction" way); other pulls keep your casts. The strategies:

- Spend: the installed orders with no mana reserves (not even Holy Shield's cost before Consecration), so every
  ability goes out whenever the mana is there.
- Conserve N%: every ability but Holy Shield keeps N% of maximum mana after it is cast, so Holy Shield stays
  affordable (Holy Shield keeps its own reserve).
- Wisdom under N% (hold to M%): switch_trials.Bank around the advice: Seal of Wisdom and its Judgement on your target
  while mana is under N%, back to Seal of Fury after, or holding Seal of Wisdom up until mana reaches M%.
- Drinking to N%: a pull that would open under N% of maximum waits to drink up to it with the best vendor drink of
  its level (run_mana.VENDOR_DRINKS, Forever tooltips). The wait counts in the run's time. With --set drinking, part of the
  recorded gap before the pull is spent drinking first at no cost in time (run_mana.Drink.downtime).

Every strategy is compared with the advice as installed, paired over trials: survival cost (healer pools, lower is
better), mean lowest health, damage taken, threat, damage dealt, the run's time with drinking and threat per second
of that time. Writes inputs/auto/mana-strategies.md (aggregate figures, no names) and a JSON row file beside it.

  python pipeline/mana_strategies.py [--runs 10] [--zones "Maraudon,..."] [--out FILE]
"""
import argparse
import json
import math
import statistics
import time
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from model import pull_sim as ps
from pipeline import advice_trials as at
from pipeline import carried_runs as cr
from pipeline import fpl_common, fpl_sv
from pipeline import play_disagreements as pd
from pipeline import run_mana as rm
from pipeline import run_predictions as rp
from pipeline import switch_trials as st
from pipeline.live_encounters import LOW_HEALTH, SAVE_SHARE
from pipeline.replay_experiment import load_orders

WORK = rp.WORK
RUNS = 10
BASE = "advice"
YOURS = "your casts"
# (name, kind, parameter, drinking reserve): kind is yours, advice, spend, conserve (share kept after each ability
# but Holy Shield) or wisdom ((below, hold)); drinking None, the share of maximum a pull opens at least with, or
# (that share, share of the recorded gap spent drinking at no cost in time) as run_mana.Drink takes them.
STRATEGIES = (
    (YOURS, "yours", None, None),
    ("your casts, drinking to 40%", "yours", None, 0.4),
    (BASE, "advice", None, None),
    ("advice, drinking to 20%", "advice", None, 0.2),
    ("advice, drinking to 40%", "advice", None, 0.4),
    ("advice, drinking to 60%", "advice", None, 0.6),
    ("spend: no mana reserves", "spend", None, None),
    ("conserve 20% for Holy Shield", "conserve", 0.2, None),
    ("conserve 40% for Holy Shield", "conserve", 0.4, None),
    ("Wisdom under 20%", "wisdom", (0.2, None), None),
    ("Wisdom under 30%, hold to 50%", "wisdom", (0.3, 0.5), None),
    ("Wisdom under 50%, hold to 70%", "wisdom", (0.5, 0.7), None),
)
# --set drinking: the advice drinking to each line, with none, a fifth, half or all of the recorded gap between pulls
# spent drinking (Drink.downtime). The logs' sparse positions show you standing still about a sixth of a gap (median),
# but that is where you stood, not where you could sit, so the four bound it.
DOWNTIME = (0.0, 0.2, 0.5, 1.0)
LINES = (0.1, 0.2, 0.3, 0.4, 0.6, 1.0)
DRINKING = ((YOURS, "yours", None, None), (BASE, "advice", None, None)) + tuple(
    (f"advice, drinking to {line:.0%}, {share:.0%} of gaps still", "advice", None, (line, share))
    for share in DOWNTIME for line in LINES)
SETS = dict(default=STRATEGIES, drinking=DRINKING)
# --drinks: vendor is the best vendor drink of each pull's level; carried stops at Moonberry Juice (level 35), the
# only drink the newest nine addon snapshots show in your bags.
TABLES = dict(vendor=rm.VENDOR_DRINKS, carried=tuple(d for d in rm.VENDOR_DRINKS if d[0] <= 35))
MEASURES = ("survival", "lowest", "taken", "threat", "dealt", "time", "wait", "low", "empty", "deaths")


def reserved(policies, kind, share, spells, top):
    """The advice's policies ({objective: Priority}, advice_trials.policies_for) with the reserves `kind` sets:
    spend clears them (Holy Shield's cost kept before Consecration and Exorcism included); conserve keeps share of
    `top` (maximum mana) after every ability but Holy Shield, or the order's own reserve where that is larger."""
    for policy in policies.values():
        if kind == "spend":
            policy.reserve = {}
            continue
        kept = dict(policy.reserve)
        for name, spell in spells.items():
            if name != ps.SHIELD and spell.family != ps.SHIELD:
                kept[name] = max(kept.get(name, 0.0), share * top)
        policy.reserve = kept
    return policies


def strategy_policy(kind, parameter, orders, case, reaction):
    """The policy a strategy plays one engaged pull with (after your reaction time)."""
    policies = at.policies_for(orders, case.setup, case.encounter)
    if kind in ("spend", "conserve"):
        policies = reserved(policies, kind, parameter, case.setup.spells, case.setup.char["MANA"])
    inner: ps.Priority = st.Auto(policies, LOW_HEALTH, SAVE_SHARE)
    if kind == "wisdom" and ps.WISDOM in case.setup.spells:  # a pull before you learned the seal plays the advice
        below, hold = parameter
        inner = st.Bank(inner, below, hold)
    return at.Delayed(inner, reaction)


def drink_for(drink, drinks=()):
    """The run_mana.Drink of a strategy's drinking entry (None for no drinking)."""
    if drink is None:
        return None
    line, downtime = drink if isinstance(drink, tuple) else (drink, 0.0)
    return rm.Drink(line, rm.DRINK, downtime, tuple(drinks))


def play_strategies(chain, orders, reaction, strategies=STRATEGIES, base=None, drinks=()):
    """{strategy name: per-trial totals (run_mana.totals)} over the chain's pulls. drinks: the drink table
    (run_mana.Drink.drinks) the drinking strategies use."""
    base = chain.play() if base is None else base
    engaged = [i for i, c in enumerate(chain.cases) if pd.engaged(c)]
    out = {}
    for name, kind, parameter, drink in strategies:
        drinking = drink_for(drink, drinks)
        if kind == "yours":
            played = base if drinking is None else chain.play(drink=drinking, anchor=base)
        else:
            policies = {i: strategy_policy(kind, parameter, orders, chain.cases[i], reaction) for i in engaged}
            played = chain.play(policies=policies, drink=drinking, anchor=base)
        out[name] = rm.totals(played, chain.cases)
    return out


def compare(played):
    """Per strategy: its mean totals and, against the installed advice, the paired mean difference and two
    standard errors of each measure, with threat per second of run time."""
    for trials in played.values():
        for t in trials:
            t["threat_per_s"] = t["threat"] / t["time"] if t["time"] else 0.0
    base = played[BASE]
    out = {}
    for name, trials in played.items():
        means = {k: rm.mean_of(trials, k) for k in MEASURES + ("threat_per_s",)}
        vs = {k: list(rm.paired(trials, base, k)) for k in MEASURES + ("threat_per_s",)}
        out[name] = dict(means=means, vs_advice=vs)
    return out


def run_row(cases, orders, changes, strategies=STRATEGIES, drinks=rm.VENDOR_DRINKS):
    plain = [c for c, _ in cases]
    chain = rm.Chain(plain, rm.links(plain, changes))
    played = play_strategies(chain, orders, pd.run_reaction(plain), strategies, drinks=drinks)
    return dict(pulls=len(plain), seconds=round(sum(c.trace["length"] for c in plain)), gaps=gap_seconds(chain),
                strategies=compare(played))


def gap_seconds(chain):
    """The recorded seconds from the end of each pull to the start of the next within a run (not across a break)."""
    links = chain.links
    return [round(links[i].at - links[i - 1].at - links[i - 1].seconds, 1)
            for i in range(1, len(links)) if i not in chain.first]


def rows(consts, sessions, trials=RUNS, zones=None, work=WORK, strategies=STRATEGIES, drinks=rm.VENDOR_DRINKS):
    db = fpl_sv.load_sv(consts["paths"]["saved_variables"])
    template, _ = rp.template(consts, db, work)
    orders = load_orders(work / "RotationData.lua")
    out = []
    for run in sorted(rp.finished_runs(sessions, time.time()), key=lambda r: r["end"]):
        if zones and run["zone"] not in zones:
            continue
        log = rp.log_for(consts, run["session"])
        if log is None:
            continue
        cases = pd.collect_cases(template, log, run["zone"], sessions, trials)
        if len(cases) < 2:
            continue
        row = run_row(cases, orders, cr.own_mana(log, consts["character"]["guid"]), strategies, drinks)
        out.append(dict(row, zone=run["zone"], session=run["session"][:10]))
        print(f"{run['zone']} {run['session'][:10]}: {row['pulls']} pulls", flush=True)
    return out


def overall(found):
    """Per strategy over every run: the summed difference from the advice of each measure with two standard errors
    (runs independent), the runs where its survival cost is lower and where its threat is higher."""
    names = list(found[0]["strategies"]) if found else []
    out = {}
    for name in names:
        entry: dict = {}
        for k in MEASURES:
            pairs = [r["strategies"][name]["vs_advice"][k] for r in found]
            pairs = [p for p in pairs if p[0] is not None]
            se = [p[1] for p in pairs if p[1] is not None and math.isfinite(p[1])]
            entry[k] = [sum(p[0] for p in pairs), math.sqrt(sum(s * s for s in se)) if se else None]
        base_threat = sum(r["strategies"][BASE]["means"]["threat"] for r in found)
        base_time = sum(r["strategies"][BASE]["means"]["time"] for r in found)
        mine_threat = sum(r["strategies"][name]["means"]["threat"] for r in found)
        mine_time = sum(r["strategies"][name]["means"]["time"] for r in found)
        entry["threat_pct"] = 100 * entry["threat"][0] / base_threat if base_threat else None
        entry["threat_per_s_pct"] = (100 * ((mine_threat / mine_time) / (base_threat / base_time) - 1)
                                     if base_time and mine_time and base_threat else None)
        entry["safer_runs"] = sum(1 for r in found if (r["strategies"][name]["vs_advice"]["survival"][0] or 0) < 0)
        entry["threat_runs"] = sum(1 for r in found if (r["strategies"][name]["vs_advice"]["threat"][0] or 0) > 0)
        out[name] = entry
    return out


def _cell(pair, fmt):
    if not pair or pair[0] is None:
        return "-"
    value, se = pair
    return format(value, fmt) + ("" if se is None else f" ± {format(se, fmt.lstrip('+'))}")


def report(found):
    summed = overall(found)
    gaps = sorted(g for r in found for g in r.get("gaps", ()))
    gap_line = (f"Gaps between pulls within a run: {len(gaps)}, median {statistics.median(gaps):.0f} s, quartiles "
                f"{gaps[len(gaps) // 4]:.0f} and {gaps[3 * len(gaps) // 4]:.0f} s." if gaps else "")
    lines = ["# Mana strategies over whole runs", "", gap_line, "",
             f"{len(found)} runs, {sum(r['pulls'] for r in found)} pulls. Each strategy against the installed advice, "
             "summed over the runs (± two standard errors over paired trials, runs independent). Survival cost is "
             "in healer pools, lower is better; lowest health is the change in the mean per pull in points; time is "
             "the pulls plus drinking, at the rate of the drink table's best drink for each pull's level (Forever "
             "tooltips); a share of the gap before a pull spent drinking costs no time, and waiting to drink counts "
             "only the time added beyond it.", "",
             "| Strategy | Survival | Lowest health | Damage taken | Threat | Threat per second | Time (s) "
             "| Waiting to drink (s) | Openings under 30% | Runs safer | Runs more threat |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for name, e in summed.items():
        lowest = e["lowest"]
        lowest = [None if lowest[0] is None else 100 * lowest[0] / max(1, len(found)),
                  None if lowest[1] is None else 100 * lowest[1] / max(1, len(found))]
        threat = "-" if e["threat_pct"] is None else f"{e['threat_pct']:+.1f}%"
        per_s = "-" if e["threat_per_s_pct"] is None else f"{e['threat_per_s_pct']:+.1f}%"
        lines.append(f"| {name} | {_cell(e['survival'], '+.2f')} | {_cell(lowest, '+.2f')} pts "
                     f"| {_cell(e['taken'], '+,.0f')} | {threat} | {per_s} | {_cell(e['time'], '+.0f')} "
                     f"| {_cell(e['wait'], '+.0f')} | {_cell(e['low'], '+.1f')} | {e['safer_runs']} "
                     f"| {e['threat_runs']} |")
    lines += ["", "Lowest health is the per-run change averaged over runs. Per run (survival, then threat against "
              "the advice):", "", "| Run | Pulls | " + " | ".join(summed) + " |",
              "|---|---:|" + "---|" * len(summed)]
    for r in found:
        cells = []
        for name in summed:
            v = r["strategies"][name]["vs_advice"]
            base = r["strategies"][BASE]["means"]["threat"] or 1.0
            s = "-" if v["survival"][0] is None else f"{v['survival'][0]:+.2f}"
            cells.append(f"{s} / {100 * v['threat'][0] / base:+.1f}%")
        lines.append(f"| {r['zone']} {r['session']} | {r['pulls']} | " + " | ".join(cells) + " |")
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--runs", type=int, default=RUNS, help="trials per pull")
    ap.add_argument("--zones", help="comma-separated dungeons (default: every one)")
    ap.add_argument("--set", choices=sorted(SETS), default="default",
                    help="default: the mana strategies; drinking: drinking lines by the share of gaps spent still")
    ap.add_argument("--drinks", choices=sorted(TABLES), default="vendor",
                    help="vendor: the best vendor drink of each level; carried: up to Moonberry Juice")
    ap.add_argument("--work", type=Path, default=WORK, help="the inputs folder (default: this checkout's inputs/auto)")
    ap.add_argument("--out", type=Path, help="report file (default: mana-strategies.md in the inputs folder)")
    args = ap.parse_args()
    out = args.out or args.work / ("mana-strategies.md" if args.set == "default"
                                   else f"mana-{args.set}-{args.drinks}.md")
    consts = fpl_common.load_constants()
    sessions = json.loads((args.work / "dungeon-history.json").read_text(encoding="utf-8"))["sessions"]
    found = rows(consts, sessions, args.runs, set(args.zones.split(",")) if args.zones else None, args.work,
                 SETS[args.set], TABLES[args.drinks])
    out.write_text(report(found), encoding="utf-8")
    out.with_suffix(".json").write_text(json.dumps(found, default=str), encoding="utf-8")
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
