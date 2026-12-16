"""Shares of pull time under a condition an item line names (a bleed or a stun on you), per pull band, from debuffs
in the combat logs joined to the dungeon history's pulls. condition_uptime.py is its command line (its docstring
describes the method); refresh_log() is the refresh's step."""
from collections import defaultdict
import json
from pathlib import Path

import debuff_lines
import fpl_common
from generated import write_atomic
from pull_bands import band_of

# Effect names of each condition. Bleeds: the physical damage-over-time effects of creatures (Wowhead's "Mechanic:
# Bleeding"); stuns: creature stuns and knockdowns, not roots (Frost Nova) or incapacitates (Gouge, Sap). Rend Flesh,
# Muscle Tear, Tendon Rip, Grievous Garrote and Rending Whirl are counted as bleeds by name from Chris's 12-16 logs;
# their tooltips are not checked yet.
CONDITIONS = {
    "bleed": {"Rend", "Deep Wound", "Deep Wounds", "Rupture", "Garrote", "Lacerate", "Gash", "Gore", "Rip", "Rake",
              "Puncture", "Puncture Armor", "Bleed", "Bleeding", "Bloodletting", "Hemorrhage", "Serrated Bite",
              "Savage Rend", "Rending Claws", "Wound", "Infected Wound", "Flay", "Impale", "Thrash", "Tear Flesh",
              "Shred", "Barbed Sting", "Bloody Bite", "Rending Strike", "Rend Flesh", "Muscle Tear", "Tendon Rip",
              "Grievous Garrote", "Rending Whirl"},
    "stun": {"Stun", "Bash", "Kidney Shot", "Cheap Shot", "War Stomp", "Knockdown", "Trample", "Charge Stun",
             "Concussion Blow", "Hammer of Justice", "Stomp", "Ground Stomp", "Head Crack", "Smite Stomp",
             "Pounce", "Ravage", "Crushing Blow", "Earthquake", "Fist of Ragnaros", "Boulder"},
}
OUT = Path(fpl_common.CONDITIONS)


def history_rows(path, min_level=0):
    """The dungeon history's pull rows at or above min_level, with their band."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    rows = [r for s in data["sessions"].values() for r in s["rows"]
            if r.get("t0") is not None and r.get("t1") and (r.get("level") or 0) >= min_level]
    return sorted(({**r, "band": band_of(r)} for r in rows), key=lambda r: r["t0"])


def _covered(intervals, t0, t1):
    """Seconds of [t0, t1] inside the union of the intervals."""
    spans = sorted((max(a, t0), min(b, t1)) for a, b in intervals if b > t0 and a < t1)
    total, end = 0.0, t0
    for a, b in spans:
        a = max(a, end)
        if b > a:
            total += b - a
            end = b
    return total


def measure(rows, effects):
    """(bands {condition: {band: share}}, seconds {band: pull seconds}, names [(name, seconds in pulls)])."""
    by_condition = {c: [(e["t"], e["end"] if e["end"] is not None else e["t"]) for e in effects
                        if e["on_me"] and e["name"] in names] for c, names in CONDITIONS.items()}
    every = [(e["t"], e["end"] if e["end"] is not None else e["t"], e["name"]) for e in effects if e["on_me"]]
    seconds, under = defaultdict(float), defaultdict(lambda: defaultdict(float))
    name_seconds = defaultdict(float)
    for r in rows:
        t0, t1 = r["t0"], r["t1"]
        seconds[r["band"]] += t1 - t0
        for c, spans in by_condition.items():
            under[c][r["band"]] += _covered(spans, t0, t1)
        for a, b, name in every:
            if b > t0 and a < t1:
                name_seconds[name] += min(b, t1) - max(a, t0)
    bands = {c: {b: round(under[c][b] / s, 5) for b, s in seconds.items() if s > 0} for c in CONDITIONS}
    names = sorted(name_seconds.items(), key=lambda kv: -kv[1])
    return bands, dict(seconds), names


MAX_AGE_S = 24 * 3600


def refresh_log(consts, root):
    """refresh() as lines for the refresh log."""
    try:
        return ["Updated conditions-on-you.json (bleeds and stuns on you per pull band)."] if refresh(consts,
            root) else []
    except (OSError, ValueError, KeyError, fpl_common.Stop) as exc:
        return [f"Could not measure bleeds and stuns on you. {exc}"]


def refresh(consts, root):
    """Measure every combat log against root's dungeon-history.json into root's conditions-on-you.json, at most once
    a day (the logs take minutes to read). Returns the data, or None when the file is fresh or there is no history."""
    import time
    import fpl_logs
    out, history = root / OUT.name, root / "dungeon-history.json"
    if not history.is_file() or (out.is_file() and time.time() - out.stat().st_mtime < MAX_AGE_S):
        return None
    rows = history_rows(history)
    effects = []
    for path in fpl_logs.find_logs(consts, None, 0, 4102444800):
        with open(path, encoding="utf-8", errors="replace") as fh:
            effects.extend(debuff_lines.scan(fh, consts["character"]["guid"])["effects"])
    data = summary(rows, effects)
    write_atomic(out, json.dumps(data, indent=1))
    return data


def summary(rows, effects):
    """The JSON condition_uptime.py writes, from the history rows and the debuffs."""
    bands, seconds, names = measure(rows, effects)
    return dict(pulls=len(rows), bands=bands, seconds={b: round(s, 1) for b, s in seconds.items()},
                effects=[(n, round(s, 1)) for n, s in names])
