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
import re
import statistics
import time
from collections import Counter, defaultdict
from dataclasses import replace
from pathlib import Path

if not __package__:  # run as a file (python pipeline/x.py): put the checkout root on the import path
    import _paths  # noqa: F401
from model import pull_sim as ps
from pipeline import forecast_accuracy, fpl_common, fpl_sv, mana_order
from pipeline import play_disagreements as pd
from pipeline import replay_mana
from pipeline import run_predictions as rp

WORK = rp.WORK
RUNS = 10
MODELED_KEYS = ("refund", "talent", "wisdom_seal", "wisdom_judged", "item")
PARTS = ("cost", "shield", "wisdom", "other_modeled", "recorded", "regen", "remainder")
SHIELD = "Shield Specialization"


class Payments:
    """What your casts paid in one run, measured where the log allows: mana_order.untied_costs gives the drop from a
    cast's reading to the next one within 0.1 s with nothing else between. The log's native cost is the spell's
    listed price before talent discounts (Benediction, Holy Conduit: 38 Bulwark drops were 90% of the native cost,
    docs/archive/validation/2026-12-13.md), so a cast is charged its measured drop for that spell ID and native
    cost where the run has at least MIN_SAMPLES of them, else its native cost times the ratio of drops to native
    costs over that spell's samples in the run, else times the ratio over every sample in the run, else its native
    cost."""
    MIN_SAMPLES = 2

    def __init__(self, traces):
        counts = mana_order.untied_costs(traces)
        self.exact: dict = {}
        by_spell: defaultdict[int, list[float]] = defaultdict(lambda: [0.0, 0.0])
        drops = natives = 0.0
        for (spell_id, native), seen in counts.items():
            n = sum(seen.values())
            total = sum(drop * k for drop, k in seen.items())
            if n >= self.MIN_SAMPLES:
                self.exact[spell_id, native] = statistics.median(seen.elements())
            by_spell[spell_id][0] += total
            by_spell[spell_id][1] += native * n
            drops, natives = drops + total, natives + native * n
        self.ratio = {k: d / c for k, (d, c) in by_spell.items() if c}
        self.overall = drops / natives if natives else None
        self.samples = {k: sum(v.values()) for k, v in counts.items()}

    def cost(self, cast):
        """(mana paid, how it was found: exact, spell, run or native)."""
        native, spell_id = cast["native_cost"], cast.get("spell_id")
        if (spell_id, native) in self.exact:
            return self.exact[spell_id, native], "exact"
        if spell_id in self.ratio:
            return native * self.ratio[spell_id], "spell"
        if self.overall is not None:
            return native * self.overall, "run"
        return native, "native"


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


def log_ledger(case, payments=None):
    """The log's mana over the pull up to measure_point: opening, reading, costs paid (Payments; native costs
    without them), gains by spell, the gains the replay copies (replay_mana.recorded_mana_events) and the residual.
    None when no reading qualifies."""
    trace, setup = case.trace, case.setup
    point = measure_point(trace, setup.char["MANA"])
    if point is None or case.start.mana is None:
        return None
    at, end = point
    costs, unknown = 0.0, 0
    by_spell: defaultdict[str, list] = defaultdict(list)
    how: Counter = Counter()
    for c in trace["casts"]:
        if c["t"] > at:
            continue
        native = c.get("native_cost")
        if native is None:
            unknown += 1
            spell = setup.spells.get(c["name"])
            paid = spell.cost if spell else 0.0
            how["model"] += 1
        elif payments is None or native == 0:
            paid = native
            how["native"] += native > 0
        else:
            paid, found = payments.cost(c)
            how[found] += 1
        costs += paid
        by_spell[c["name"]].append(paid)
    gains: Counter = Counter()
    for e in trace["mana_changes"]:
        if e["t"] <= at:
            gains[e["name"]] += e["amount"]
    recorded = sum(amount for t, amount in replay_mana.recorded_mana_events(trace, setup) if t <= at)
    total = sum(gains.values())
    modeled = total - recorded
    shield = gains.get(SHIELD, 0.0)
    wisdom = sum(e["amount"] for e in trace["mana_changes"] if e["t"] <= at and e["name"] in (ps.WISDOM,
                 replay_mana.WISDOM_JUDGED)) - sum(a for t, a in _recorded_named(trace, setup, at,
                                                                             (ps.WISDOM, replay_mana.WISDOM_JUDGED)))
    strikes = [c["t"] for c in trace["casts"] if c["name"] == ps.STRIKE and c["t"] <= at]
    returns = [e["t"] for e in trace["mana_changes"] if e["name"] == SHIELD and e["t"] <= at]
    # A landed Holy Strike's return follows the cast within 60 ms in all 160 Alcaz strikes (pull_attacks).
    by_strike = sum(1 for t in returns if any(0 <= t - s <= 0.1 for s in strikes))
    swings = [e for e in trace.get("incoming", ()) if e["t"] <= at and str(e.get("event", "")).startswith("SWING")]
    blocks = sum(1 for e in swings if e.get("miss_type") == "BLOCK" or (e.get("blocked") or 0) > 0)
    counts = dict(returns=len(returns), strike_returns=by_strike, swings=len(swings), blocks=blocks)
    return dict(at=at, start=case.start.mana, end=end, costs=costs, unknown_costs=unknown, gains=dict(gains),
                recorded=recorded, modeled=modeled, shield=shield, wisdom=wisdom, counts=counts,
                cost_found=dict(how), residual=end - case.start.mana + costs - total,
                by_spell=dict(by_spell))


def _recorded_named(trace, setup, at, names):
    """The (t, amount) gains of `names` up to `at` that the replay copies from the log rather than models."""
    named = [(e["t"], e["amount"]) for e in trace["mana_changes"] if e["name"] in names and e["t"] <= at]
    copied = Counter(x for x in replay_mana.recorded_mana_events(trace, setup) if x[0] <= at)
    out = []
    for x in named:
        if copied[x] > 0:
            copied[x] -= 1
            out.append(x)
    return out


def sanctified_sources(trace, at):
    """Each logged Sanctified Judgement return up to `at`: (amount, the latest cast of yours within 1 s before it,
    seconds between them), and the pull's Judgement and Swift Judgement casts, to compare the return's trigger and
    rate with the replay's (pull_sim rolls it on a landed Judgement only)."""
    casts = sorted((c["t"], c["name"]) for c in trace["casts"] if c["t"] <= at)
    out = []
    for e in trace["mana_changes"]:
        if e["name"] != replay_mana.SANCTIFIED or e["t"] > at:
            continue
        before = [(t, name) for t, name in casts if 0 <= e["t"] - t <= 1.0]
        t, name = before[-1] if before else (None, None)
        out.append((e["amount"], name, None if t is None else round(e["t"] - t, 3)))
    judged = Counter(name for _, name in casts if name in (ps.JUDGE, ps.SWIFT))
    return dict(returns=out, judgements=dict(judged))


def sim_ledger(case, at, trials):
    """The replay's mana over the same seconds, means over trials: ending mana, costs paid, gains by kind, and per
    spell the casts made."""
    encounter = replace(case.encounter, max_seconds=at, replay_to_end=True)
    casts = ps.afford_casts([c for c in case.casts if c[0] <= at], case.setup, at)
    results = [ps.Pull(case.setup, encounter, case.start, None, casts, case.seed + k).run() for k in range(trials)]
    gained: Counter = Counter()
    made: Counter = Counter()
    strikes = 0.0
    issues: Counter = Counter()
    counts: Counter = Counter()
    refund = case.setup.values.get("SS_REFUND", 0.0) * case.setup.char["MANA"]
    for r in results:
        k = r.counts
        counts.update(returns=k.get("refunds", 0), strike_returns=k.get("strike_refunds", 0),
                      swings=k.get("swings_in", 0), blocks=k.get("block", 0))
        gained.update(r.mana_gained)
        made.update(name for _, name in r.casts)
        issues.update(f"{name}: {re.sub(r'[0-9.]+ ', '', why)}" for _, name, why in r.issues)
        # Shield Specialization's strike refunds share the talent kind with Sanctified Judgement's returns.
        strikes += min(r.mana_gained.get("talent", 0.0), r.counts.get("strike_refunds", 0) * refund)
    n = len(results)
    return dict(end=statistics.fmean(r.mana_end for r in results), paid=statistics.fmean(r.paid for r in results),
                gained={k: v / n for k, v in gained.items()}, made={k: v / n for k, v in made.items()},
                strikes=strikes / n, counts={key: v / n for key, v in counts.items()},
                issues={k: v / n for k, v in issues.items()})


def pull_row(case, trials, payments=None):
    """One pull's two ledgers and the split of the ending difference (replay less log): PARTS, each the effect on
    the ending mana, so they add up to the difference. None when the log has no usable reading."""
    log = log_ledger(case, payments)
    if log is None:
        return None
    sim = sim_ledger(case, log["at"], trials)
    g = sim["gained"]
    modeled = sum(g.get(k, 0.0) for k in MODELED_KEYS)
    shield = g.get("refund", 0.0) + sim["strikes"]
    wisdom = g.get("wisdom_seal", 0.0) + g.get("wisdom_judged", 0.0)
    parts = dict(cost=log["costs"] - sim["paid"], shield=shield - log["shield"], wisdom=wisdom - log["wisdom"],
                 other_modeled=(modeled - shield - wisdom) - (log["modeled"] - log["shield"] - log["wisdom"]),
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
                unknown_costs=log["unknown_costs"], cost_found=log["cost_found"], gains=log["gains"],
                counts=dict(log=log["counts"], sim={k: round(v, 2) for k, v in sim["counts"].items()}),
                issues={k: round(v, 2) for k, v in sim["issues"].items()},
                sanctified=dict(sanctified_sources(case.trace, log["at"]),
                                rolled=round(g.get("talent", 0.0) - sim["strikes"], 1),
                                setup=list(case.setup.judgement_return)),
                auras=sorted({a["name"] for a in case.trace.get("aura_events", ()) if a.get("t", 0) <= log["at"]}
                             | {a["name"] for a in case.trace.get("carry_in", {}).get("auras", ())}),
                sim_gains={k: round(v, 1) for k, v in g.items() if v}, spells=spells)


def cost_check(cases, payments):
    """Per spell of the run's latest setup, at the highest native cost your casts of it showed (its current rank):
    the drops measured for it, the native cost, the measured payment and the model's cost."""
    if not cases:
        return {}
    setup = cases[-1][0].setup
    top: dict = {}
    for c, _ in cases:
        for cast in c.trace["casts"]:
            native, spell_id = cast.get("native_cost"), cast.get("spell_id")
            if native and cast["name"] in setup.spells and native >= top.get(cast["name"], (0, None))[0]:
                top[cast["name"]] = (native, spell_id)
    out = {}
    for name, (native, spell_id) in sorted(top.items()):
        n = payments.samples.get((spell_id, native), 0)
        measured, found = payments.cost(dict(native_cost=native, spell_id=spell_id))
        out[name] = dict(native=native, samples=n, measured=round(measured, 1), found=found,
                         modeled=round(setup.spells[name].cost, 1))
    return out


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
        payments = Payments([c.trace for c, _ in cases])
        pulls = []
        for c, band in cases:
            p = pull_row(c, trials, payments)
            if p is not None:
                pulls.append(dict(p, band=band))
        out.append(dict(zone=run["zone"], session=run["session"][:10], pulls=pulls, replayable=len(cases),
                        costs=cost_check(cases, payments)))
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
             "Costs: what the log's casts paid (measured drops, see Payments) less the replay's. Shield: the replay's "
             "Shield Specialization returns (blocks and strikes) less the log's. Wisdom: the replay's Seal and "
             "Judgement of Wisdom returns less the log's own ones. Other modeled: the rest of the replay's talent and "
             "item returns less the log's other modeled gains.", "",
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
    lines += ["", "Shield Specialization and the swings behind it, summed by band (log / replay mean). The replay's "
              "returns include its strike returns; a log return within 0.1 s of a Holy Strike counts as a strike "
              "return.", "", "| Band | Returns | Strike returns | Swings at you | Blocked swings |",
              "|---|---:|---:|---:|---:|"]
    for band, ps_ in sorted(bands.items(), key=lambda kv: str(kv[0])):
        cells = []
        for key in ("returns", "strike_returns", "swings", "blocks"):
            log_n = sum(p["counts"]["log"][key] for p in ps_ if "counts" in p)
            sim_n = sum(p["counts"]["sim"].get(key, 0) for p in ps_ if "counts" in p)
            cells.append(f"{log_n:.0f} / {sim_n:.0f}")
        lines.append(f"| {band} | " + " | ".join(cells) + " |")
    issues: Counter = Counter()
    for p in every:
        issues.update(p.get("issues", {}))
    lines += ["", "Replay issues summed over pulls (mean over trials), the 25 most frequent:", ""]
    lines += [f"- {k}: {v:.1f}" for k, v in issues.most_common(25)]
    trig: Counter = Counter()
    amounts: list = []
    judged: Counter = Counter()
    for p in every:
        sj = p.get("sanctified") or {}
        for amount, name, _ in sj.get("returns", ()):
            trig[name] += 1
            amounts.append(amount)
        if sj.get("returns"):
            judged.update(sj.get("judgements", {}))
    if amounts:
        median = statistics.median(amounts)
        after = ", ".join(f"{k} {v}" for k, v in trig.most_common())
        cast = ", ".join(f"{k} {v}" for k, v in sorted(judged.items()))
        lines += ["", f"Sanctified Judgement in the log: {len(amounts)} returns, median {median:.0f} mana, after: "
                  f"{after}; in those pulls you cast {cast}."]
    lines += ["", "Per spell over every pull:", "", "| Spell | Logged casts | Replayed casts | Native cost (median) "
              "| Modeled cost |", "|---|---:|---:|---:|---:|"]
    for name, s in spell_summary(every).items():
        native = "-" if s["native"] is None else f"{s['native']:.0f}"
        modeled = "-" if s["modeled"] is None else f"{s['modeled']:.0f}"
        lines.append(f"| {name} | {s['log']} | {s['sim']:.1f} | {native} | {modeled} |")
    how: Counter = Counter()
    for p in every:
        how.update(p.get("cost_found", {}))
    lines += ["", "How the log's costs were found (casts): " + ", ".join(f"{k} {v}" for k, v in sorted(how.items())),
              "", "Costs at each spell's current rank where the measured payment and the model differ by 3% or more "
              "(measured from at least 3 drops):", "",
              "| Run | Spell | Native | Drops | Measured | Modeled |", "|---|---|---:|---:|---:|---:|"]
    for r in found:
        for name, c in r.get("costs", {}).items():
            if c["samples"] >= 3 and c["measured"] and abs(c["modeled"] / c["measured"] - 1) >= 0.03:
                lines.append(f"| {r['zone']} {r['session']} | {name} | {c['native']:.0f} | {c['samples']} "
                             f"| {c['measured']:.0f} | {c['modeled']:.0f} |")
    worst = sorted(every, key=lambda p: -abs(p["parts"]["regen"]))[:15]
    lines += ["", "The 15 pulls with the largest regeneration part, with the auras the log tracked in them:", "",
              "| Band | Seconds | Maximum | Opening | Log end | Replay end | Regeneration part | Auras |",
              "|---|---:|---:|---:|---:|---:|---:|---|"]
    for p in worst:
        lines.append(f"| {p.get('band')} | {p['at']:.0f} | {p['top']:.0f} | {p['start']:.0f} | {p['log_end']:.0f} "
                     f"| {p['sim_end']:.0f} | {p['parts']['regen']:+.0f} | {', '.join(p.get('auras', ()))} |")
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
