#!/usr/bin/env python3
"""Line the addon's threat samples (0.3.0) up with the combat log.

    python scripts/threat_join.py                          # every pull with threat samples
    python scripts/threat_join.py --since 2026-12-12T20:00 --pull 31
    python scripts/threat_join.py --lag-scan               # how well the samples line up, by time shift
    python scripts/threat_join.py --csv threat.csv         # one row per interval, for your own analysis

For each pull that has threat samples and a combat log covering it, each change in your threat on your target is
shown beside what you did to that mob since the previous sample: damage by ability and school, misses, and what you
did that isn't aimed at a mob (heals, mana gains, buffs). Then, over all pulls, the intervals in which you did only
one kind of thing to the target give the threat change per point of damage for that ability.

The target of a sample is its marker's GUID. When the game hides it, the log can identify the mob you hit most with
single-target attacks while that target was set. The Righteous Fury check groups intervals by buff state.
"""
import argparse
import bisect
import collections
import csv
import json
import os
import statistics
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fpl_export as fe  # noqa: E402
import parse_combatlog as pc  # noqa: E402

FIELDS = ("tanking", "status", "scaled", "raw", "value")
DAMAGE_EVENTS = ("SWING_DAMAGE", "SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "DAMAGE_SHIELD", "RANGE_DAMAGE")
MISS_EVENTS = ("SWING_MISSED", "SPELL_MISSED", "SPELL_PERIODIC_MISSED", "DAMAGE_SHIELD_MISSED", "RANGE_MISSED")


# ---------------------------------------------------------------------------
# The addon's record
# ---------------------------------------------------------------------------
def _num(x):
    if x in ("nil", "?", ""):
        return None
    try:
        return float(x)
    except ValueError:
        return None


def parse_threat(rec):
    """A pull's `threat` record as {samples: [(t, values or None, serial)], targets: [(serial, t, guid, level)],
    reads, stored, stop}. values = {tanking, status, scaled, raw, value}; None = no values ("-")."""
    if not isinstance(rec, dict):
        return None
    samples, targets = [], []
    for item in (rec.get("samples") or "").split(";"):
        parts = item.split()
        if len(parts) == 3 and parts[1] == "-":
            samples.append((float(parts[0]), None, int(parts[2])))
        elif len(parts) == 7:
            samples.append((float(parts[0]), dict(zip(FIELDS, (_num(x) for x in parts[1:6]))), int(parts[6])))
    for item in (rec.get("targets") or "").split(";"):
        parts = item.split()
        if len(parts) == 4:
            guid = parts[2] if parts[2] not in ("-", "<secret>") else None
            targets.append((int(parts[0]), float(parts[1]), guid, _num(parts[3])))
    return dict(samples=samples, targets=targets, reads=rec.get("reads"), stored=rec.get("stored"),
                stop=rec.get("stop"), hidden_guid=any(x.split()[2:3] == ["<secret>"]
                                                      for x in (rec.get("targets") or "").split(";")))


# ---------------------------------------------------------------------------
# The log
# ---------------------------------------------------------------------------
def my_events(paths, me, t_from, t_to, watched_auras=()):
    """What you did, from the logs, as dicts sorted by time: epoch, ev, dst, ability, school, amount, kind.
    kind: damage | miss | heal | energize | cast | aura | player_aura | died."""
    out = []
    for path in paths:
        stats = dict(bad_lines=0, events=collections.Counter(), unexpected_layout=collections.Counter())
        for e in pc.iter_events(path, stats):
            t = e.ts.timestamp()
            if t < t_from or t > t_to:
                continue
            if e.ev == "UNIT_DIED":
                out.append(dict(epoch=t, ev=e.ev, dst=e.dst, ability="died", school=0, amount=0, kind="died"))
                continue
            if (e.dst == me and e.spell_name in watched_auras
                    and e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH", "SPELL_AURA_REMOVED")):
                out.append(dict(epoch=t, ev=e.ev, ability=e.spell_name, kind="player_aura"))
                continue
            if e.src != me:
                continue
            ability = e.spell_name or ("melee" if e.ev.startswith("SWING") else e.ev)
            school = e.school if e.school is not None else (1 if e.ev.startswith("SWING") else 0)
            if e.ev in DAMAGE_EVENTS:
                d = pc.damage_fields(e.sfx)
                out.append(dict(epoch=t, ev=e.ev, dst=e.dst, ability=ability, school=d["school"] or school,
                                amount=d["amount"] or 0, kind="damage", crit=d["crit"]))
            elif e.ev in MISS_EVENTS:
                out.append(dict(epoch=t, ev=e.ev, dst=e.dst, ability=ability, school=school, amount=0, kind="miss",
                                miss=(e.sfx[0] if e.sfx else "?")))
            elif e.ev in ("SPELL_HEAL", "SPELL_PERIODIC_HEAL"):
                amt = pc.num(e.sfx[0]) if e.sfx else 0
                over = pc.num(e.sfx[2]) if len(e.sfx) > 2 else 0
                out.append(dict(epoch=t, ev=e.ev, dst=e.dst, ability=ability, school=school, amount=amt - over,
                                kind="heal"))
            elif e.ev in ("SPELL_ENERGIZE", "SPELL_PERIODIC_ENERGIZE"):
                amt = pc.num(e.sfx[0]) if e.sfx else 0
                out.append(dict(epoch=t, ev=e.ev, dst=e.dst, ability=ability, school=school, amount=amt,
                                kind="energize"))
            elif e.ev == "SPELL_CAST_SUCCESS":
                out.append(dict(epoch=t, ev=e.ev, dst=e.dst, ability=ability, school=school, amount=0, kind="cast"))
            elif e.ev in ("SPELL_AURA_APPLIED", "SPELL_AURA_REFRESH") and e.dst and e.dst != me:
                out.append(dict(epoch=t, ev=e.ev, dst=e.dst, ability=ability, school=school, amount=0, kind="aura"))
    out.sort(key=lambda x: x["epoch"])
    return out


def event_time(event):
    return event["epoch"]


def infer_guid(events, t0, t1, single_target):
    """The mob you hit most with single-target attacks in [t0, t1) (epoch seconds), or None."""
    lo = bisect.bisect_left(events, t0, key=event_time)
    hi = bisect.bisect_left(events, t1, lo=lo, key=event_time)
    hits = collections.Counter(e["dst"] for e in events[lo:hi] if e["kind"] in ("damage", "miss")
                               and e["ability"] in single_target and e["dst"])
    most = hits.most_common(2)
    return most[0][0] if most and (len(most) == 1 or most[0][1] > most[1][1]) else None


# ---------------------------------------------------------------------------
# The join
# ---------------------------------------------------------------------------
def target_spans(pull, parsed, events, single_target, lag=0.0):
    """{serial: (guid, how, t_from, t_to)}: how = "marker" | "log" | None."""
    start, dur = pull["start"], float(pull.get("duration") or 0)
    marks = sorted(parsed["targets"])
    spans = {}
    for i, (serial, t, guid, _level) in enumerate(marks):
        t_next = marks[i + 1][1] if i + 1 < len(marks) else dur + 1.0
        if guid:
            spans[serial] = (guid, "marker", t, t_next)
        else:
            g = infer_guid(events, start + t + lag, start + t_next + lag, single_target)
            spans[serial] = (g, "log" if g else None, t, t_next)
    return spans


def intervals(pull, parsed, events, lag, single_target):
    """One row per pair of consecutive samples with values on the same target serial: the change in threat value and
    what you did in between (log time in (previous sample, this sample], shifted by `lag`). on_target: damage, misses and
    auras on the target's GUID, by ability. other: heals, mana gains and casts not aimed at the target, which spread
    threat over every mob. Auras on other mobs are left out."""
    start = pull["start"]
    spans = target_spans(pull, parsed, events, single_target, lag)
    rows = []
    prev = None
    for t, vals, serial in parsed["samples"]:
        if prev and vals is not None and prev[1] is not None and prev[2] == serial:
            guid = spans.get(serial, (None,))[0]
            lo, hi = start + prev[0] + lag, start + t + lag
            on, other, died = collections.OrderedDict(), collections.Counter(), False
            first = bisect.bisect_right(events, lo, key=event_time)
            last = bisect.bisect_right(events, hi, lo=first, key=event_time)
            for e in events[first:last]:
                if e["kind"] == "died":
                    died = died or (guid is not None and e["dst"] == guid)
                    continue
                if e["kind"] == "player_aura":
                    continue
                if guid is not None and e["dst"] == guid and e["kind"] in ("damage", "miss", "aura"):
                    key = e["ability"] + (" (miss)" if e["kind"] == "miss" else "")
                    a = on.setdefault(key, dict(n=0, amount=0, school=e["school"]))
                    a["n"] += 1
                    a["amount"] += e["amount"]
                elif e["kind"] in ("heal", "energize") or (e["kind"] == "cast" and e["dst"] != guid):
                    other[e["ability"] + " (" + e["kind"] + ")"] += 1     # threat spread over every mob
            v0, v1 = prev[1].get("value"), vals.get("value")
            rows.append(dict(pull=pull.get("id"), serial=serial, guid=guid, t0=prev[0], t1=t, v0=v0, v1=v1,
                             delta=(v1 - v0) if v0 is not None and v1 is not None else None,
                             tanking=vals.get("tanking"), on_target=on, other=dict(other), died=died))
        prev = (t, vals, serial)
    return rows, spans


def single_ability_ratios(rows):
    """Intervals where only one ability touched the target (no misses, nothing else of yours): the threat change
    per point of its damage. {ability: dict(n, ratios, total_delta, total_damage)}."""
    out = collections.defaultdict(lambda: dict(n=0, ratios=[], total_delta=0.0, total_damage=0.0))
    for r in rows:
        if r["delta"] is None or r["died"] or r["other"] or len(r["on_target"]) != 1:
            continue
        (name, a), = r["on_target"].items()
        if name.endswith("(miss)") or not a["amount"]:
            continue
        s = out[name]
        s["n"] += 1
        s["ratios"].append(r["delta"] / a["amount"])
        s["total_delta"] += r["delta"]
        s["total_damage"] += a["amount"]
    return out


def rf_tooltip(db, consts):
    """Righteous Fury's (all threat, Holy threat) bonuses from the latest complete snapshot's spellbook, or None."""
    done = [s for s in fe.snapshots(db) if s.get("complete") and s.get("spellbook")]
    sp = fe.spellbook(done[-1]).get(consts["names"]["righteous_fury"]) if done else None
    m = fe.RF_TEXT.search(fe.spell_text(sp)) if sp else None
    return (int(m.group(1)) / 100, int(m.group(2)) / 100) if m else None


def rf_state(pull, rows, events, lag, auras, buff_info, consts):
    """Group intervals by Righteous Fury and exclude changes or active Salvation."""
    names = fe.pull_buff_names(pull, buff_info, consts)
    active = None if names is None else names.intersection(auras)
    changes = [e for e in events if e["kind"] == "player_aura" and e["epoch"] >= pull["start"]]
    index = 0
    for row in rows:
        lo = pull["start"] + row["t0"] + lag
        hi = pull["start"] + row["t1"] + lag
        while index < len(changes) and changes[index]["epoch"] <= lo:
            e = changes[index]
            if active is not None:
                if e["ev"] == "SPELL_AURA_REMOVED":
                    active.discard(e["ability"])
                else:
                    active.add(e["ability"])
            index += 1
        if index < len(changes) and changes[index]["epoch"] <= hi:
            row["rf_state"] = "changed"
        elif active is None:
            row["rf_state"] = "unknown"
        elif active - {auras[0]}:
            row["rf_state"] = "salvation"
        else:
            row["rf_state"] = "up" if auras[0] in active else "down"


def rf_fit(rows, consts):
    """Threat per point of physical and of Holy damage, fitted together (least squares, no constant) over the intervals
    in which only white swings and Holy abilities without a threat modifier of their own touched the target (Seal of
    Fury procs on every white hit, so white swings alone are rare). None when there are too few intervals.
    {phys, holy, phys_se, holy_se, n}."""
    rc = consts["threat_join"]["rf_check"]
    phys_names, holy_names = set(rc["physical"]), set(rc["holy"])
    allowed_names = phys_names | holy_names
    pts = []
    for r in rows:
        if r["delta"] is None or r["delta"] < 0 or r["died"] or r["other"] or not r["on_target"]:
            continue
        names = set(r["on_target"])
        if not names <= allowed_names:
            continue
        P = sum(a["amount"] for n, a in r["on_target"].items() if n in phys_names)
        H = sum(a["amount"] for n, a in r["on_target"].items() if n in holy_names)
        if P or H:
            pts.append((P, H, r["delta"]))
    n = len(pts)
    if n < rc["min_intervals"]:
        return None
    spp = sum(P * P for P, H, d in pts)
    shh = sum(H * H for P, H, d in pts)
    sph = sum(P * H for P, H, d in pts)
    det = spp * shh - sph * sph
    if not spp or not shh or det <= 1e-9 * spp * shh:
        return None                         # no white-only or no Holy-only variation to tell them apart
    spd = sum(P * d for P, H, d in pts)
    shd = sum(H * d for P, H, d in pts)
    a, b = (shh * spd - sph * shd) / det, (spp * shd - sph * spd) / det
    rss = sum((d - a * P - b * H) ** 2 for P, H, d in pts)
    s2 = rss / (n - 2) if n > 2 else float("nan")
    return dict(phys=a, holy=b, phys_se=(s2 * shh / det) ** 0.5, holy_se=(s2 * spp / det) ** 0.5, n=n)


def rf_lines(fit, rf, *, active=True):
    """What the fit says about Righteous Fury, beside its tooltip (rf = (all, holy) or None)."""
    if not fit:
        return ["  too few intervals with only white swings and plain Holy damage on the target"]
    scale = 100 if fit["phys"] > 10 else 1       # the game may count threat in hundredths
    unit = " (assuming threat in hundredths)" if scale == 100 else ""
    physical = f"  physical {fit['phys']:.3f} +/- {fit['phys_se']:.3f} threat per damage over {fit['n']} intervals{unit}"
    if active:
        physical += f": a bonus to all threat of {fit['phys'] / scale - 1:.0%}"
        if rf:
            physical += f" (latest complete tooltip {rf[0]:.0%})"
    out = [physical]
    if fit["phys"]:
        r = fit["holy"] / fit["phys"]
        line = f"  Holy {fit['holy']:.3f} +/- {fit['holy_se']:.3f}, {r:.2f} x physical"
        if rf and active:
            a, h = rf
            line += (f": {(1 + a + h) / (1 + a):.2f} if its Holy bonus adds to the all-threat bonus (the model's "
                     f"RF='add'), {1 + h:.2f} if it multiplies (RF='mult')")
        out.append(line)
    return out


def lag_scan(pulls_data, lags, single_target):
    """For each time shift: of the threat changes, the share with something of yours on the target in the interval;
    of the intervals with no change, the share with nothing."""
    out = []
    for lag in lags:
        changed = hit = still = quiet = 0
        for pull, parsed, events in pulls_data:
            rows, _ = intervals(pull, parsed, events, lag, single_target)
            for r in rows:
                if r["delta"] is None:
                    continue
                if r["delta"] != 0:
                    changed += 1
                    hit += bool(r["on_target"])
                else:
                    still += 1
                    quiet += not r["on_target"]
        out.append(dict(lag=lag, changes=changed, changes_with_events=hit, no_change=still,
                        no_change_without_events=quiet))
    return out


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------
def fmt_events(on, other):
    parts = [f"{name} {a['amount']:g}" + (f" x{a['n']}" if a["n"] > 1 else "") + f" [{a['school']}]"
             for name, a in on.items()]
    if other:
        parts.append("also: " + ", ".join(f"{k}" + (f" x{n}" if n > 1 else "") for k, n in other.items()))
    return "; ".join(parts) if parts else "-"


def print_pull(pull, parsed, rows, spans, out):
    print(f"\npull #{pull.get('id')} {pull.get('date')}  {float(pull.get('duration') or 0):.1f} s  "
          f"{parsed['stored']} samples from {parsed['reads']} reads"
          + (f"  (sampling stopped: {parsed['stop']})" if parsed.get("stop") else ""), file=out)
    for serial, (guid, how, t0, _t1) in sorted(spans.items()):
        src = {"marker": "the addon's marker", "log": "the log: the mob you hit most", None: "unknown"}[how]
        print(f"  target {serial} from {t0:.2f} s: {guid or '?'} ({src})", file=out)
    print(f"  {'t':>7} {'threat':>9} {'change':>8}  what you did to the target since the last sample", file=out)
    by_t1 = {(r["serial"], r["t1"]): r for r in rows}
    for t, vals, serial in parsed["samples"]:
        r = by_t1.get((serial, t))
        if vals is None:
            print(f"  {t:7.2f} {'-':>9} {'':>8}  (no values: no target or no threat list)", file=out)
            continue
        v = vals.get("value")
        ch = f"{r['delta']:+g}" if r and r["delta"] is not None else ""
        what = (fmt_events(r["on_target"], r["other"]) + ("; the target died" if r["died"] else "")) if r else \
            ("(first sample on this target)")
        tank = "" if vals.get("tanking") else "  not tanking"
        print(f"  {t:7.2f} {('?' if v is None else f'{v:g}'):>9} {ch:>8}  {what}{tank}", file=out)


def print_summary(ratios, out):
    print("\nIntervals in which only one ability touched the target (nothing else of yours, no miss, no death):",
          file=out)
    if not ratios:
        print("  none", file=out)
        return
    print(f"  {'ability':28s} {'n':>4} {'threat per damage':>18} {'median':>8} {'sd':>7}", file=out)
    for name, s in sorted(ratios.items(), key=lambda kv: -kv[1]["n"]):
        tot = s["total_delta"] / s["total_damage"] if s["total_damage"] else float("nan")
        sd = statistics.stdev(s["ratios"]) if len(s["ratios"]) > 1 else float("nan")
        print(f"  {name:28s} {s['n']:4d} {tot:18.3f} {statistics.median(s['ratios']):8.3f} {sd:7.3f}", file=out)


def write_csv(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["pull", "serial", "guid", "t0", "t1", "threat0", "threat1", "change", "tanking", "died",
                    "on_target", "other", "rf_state"])
        for r in rows:
            w.writerow([r["pull"], r["serial"], r["guid"], f"{r['t0']:.3f}", f"{r['t1']:.3f}", r["v0"], r["v1"],
                        r["delta"], r["tanking"], r["died"], json.dumps(r["on_target"]), json.dumps(r["other"]),
                        r.get("rf_state")])


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def select(db, args):
    out = []
    t_since = fe.epoch_of(args.since) if args.since else None
    t_until = fe.epoch_of(args.until) if args.until else None
    for p in fe.as_list(db.get("pulls")):
        if not isinstance(p, dict) or not p.get("start") or not isinstance(p.get("threat"), dict):
            continue
        if args.pull and p.get("id") not in args.pull:
            continue
        if t_since is not None and p["start"] < t_since:
            continue
        if t_until is not None and p["start"] > t_until:
            continue
        out.append(p)
    return out


def run(db, consts, args, out=None, log_paths=None):
    out = out or sys.stdout
    tc = consts["threat_join"]
    me = consts["character"]["guid"]
    single = set(tc["single_target"])
    pulls = select(db, args)
    if not pulls:
        print("No pull with threat samples. ForeverProtLogger 0.3.0 and later record them. Use /reload after a pull to save.",
              file=out)
        return 1
    lag = args.lag if args.lag is not None else tc["lag_s"]
    lags = [lag]
    if args.lag_scan:
        lags.extend(tc["lag_scan"][:2])
    margin = tc["margin_s"] + max(abs(offset) for offset in lags)
    t_from = min(p["start"] for p in pulls) - margin
    t_to = max(p["start"] + float(p.get("duration") or 0) for p in pulls) + margin
    paths = log_paths if log_paths is not None else fe.find_logs(consts, args.logs, t_from, t_to)
    if not paths:
        print("No combat log covers these pulls.", file=out)
        return 1
    auras = (consts["names"]["righteous_fury"], "Blessing of Salvation", "Greater Blessing of Salvation")
    buff_info = db.get("buff_info") or {}
    events = my_events(paths, me, t_from, t_to, auras)
    data, all_rows = [], []
    for p in pulls:
        parsed = parse_threat(p["threat"])
        lo, hi = p["start"] - margin, p["start"] + float(p.get("duration") or 0) + margin
        first = bisect.bisect_left(events, lo, key=event_time)
        last = bisect.bisect_right(events, hi, lo=first, key=event_time)
        ev = events[first:last]
        if not any(e["kind"] not in ("died", "player_aura") for e in ev):
            print(f"\npull #{p.get('id')} {p.get('date')}: nothing of yours in the combat logs (logging off?)", file=out)
            continue
        data.append((p, parsed, ev))
        rows, spans = intervals(p, parsed, ev, lag, single)
        rf_state(p, rows, ev, lag, auras, buff_info, consts)
        all_rows += rows
        if not args.summary_only:
            print_pull(p, parsed, rows, spans, out)
    print(f"\n{len(data)} pull(s) with samples and log lines; time shift {lag:+.2f} s (log time minus sample time)",
          file=out)
    print_summary(single_ability_ratios(all_rows), out)
    print("\nRighteous Fury: white swings and plain Holy damage ("
          + ", ".join(consts["threat_join"]["rf_check"]["holy"]) + "), fitted together.", file=out)
    by_state = collections.defaultdict(list)
    for row in all_rows:
        by_state[row["rf_state"]].append(row)
    tooltip = rf_tooltip(db, consts)
    for state in ("up", "down"):
        if state == "up" or by_state[state]:
            print(f"  Righteous Fury {state}:", file=out)
            for line in rf_lines(rf_fit(by_state[state], consts), tooltip, active=state == "up"):
                print(line, file=out)
    for state, description in (("changed", "Righteous Fury or Salvation changed"), ("salvation", "Salvation was up"),
                               ("unknown", "starting buffs were unavailable")):
        if by_state[state]:
            print(f"  excluded {len(by_state[state])} interval(s) where {description}", file=out)
    if args.lag_scan:
        lo, hi, step = tc["lag_scan"]
        n = int(round((hi - lo) / step))
        print("\nTime shift scan: threat changes with something of yours on the target in their interval, and "
              "intervals without a change that had nothing:", file=out)
        for r in lag_scan(data, [round(lo + i * step, 3) for i in range(n + 1)], single):
            a = r["changes_with_events"] / r["changes"] if r["changes"] else float("nan")
            b = r["no_change_without_events"] / r["no_change"] if r["no_change"] else float("nan")
            print(f"  {r['lag']:+.2f} s: {r['changes_with_events']}/{r['changes']} changes ({a:.0%}), "
                  f"{r['no_change_without_events']}/{r['no_change']} quiet intervals ({b:.0%})", file=out)
    if args.csv:
        write_csv(args.csv, all_rows)
        print(f"wrote {args.csv}", file=out)
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--sv", help="SavedVariables file (default: paths.saved_variables in constants.yaml)")
    ap.add_argument("--since", help="pulls starting at or after this local time, e.g. 2026-12-12T20:00")
    ap.add_argument("--until", help="pulls starting at or before this local time")
    ap.add_argument("--pull", type=int, nargs="+", help="only these pull ids")
    ap.add_argument("--logs", nargs="+", help="combat log files (default: the ones that cover the pulls)")
    ap.add_argument("--lag", type=float, help="seconds added to sample times to meet log times (default in constants.yaml)")
    ap.add_argument("--lag-scan", action="store_true", help="how well the samples line up for a range of time shifts")
    ap.add_argument("--summary-only", action="store_true", help="only the summary, not every pull")
    ap.add_argument("--csv", help="write one row per interval to this file")
    ap.add_argument("--constants", help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    consts = fe.load_constants(args.constants)
    try:
        db = fe.load_sv(args.sv or consts["paths"]["saved_variables"])
        return run(db, consts, args)
    except fe.Stop as e:
        print(f"threat_join: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
