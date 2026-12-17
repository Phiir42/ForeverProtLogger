"""Shares of pull time under a condition an item line names (a bleed or a stun on you), per pull band, from debuffs
in the combat logs joined to the dungeon history's pulls. condition_uptime.py is its command line (its docstring
describes the method); refresh_log() is the refresh's step."""
from collections import defaultdict
import json
from pathlib import Path

from pipeline import debuff_lines
from pipeline import fpl_common
from pipeline.generated import write_atomic
from pipeline.pull_bands import band_of

# The Forever spell records mark the spell or its periodic effect as Bleeding.
# See archive validation/2026-12-16.md for the observed IDs and excluded debuffs.
BLEEDS = {11977: "Rend", 12054: "Rend", 13443: "Rend", 13445: "Rend", 1283423: "Rend",
          1309069: "Rend Flesh", 15976: "Puncture", 1271761: "Grievous Garrote", 1280011: "Rending Whirl"}
CONDITIONS = {
    "bleed": set(BLEEDS.values()),
    "stun": {"Stun", "Bash", "Kidney Shot", "Cheap Shot", "War Stomp", "Knockdown", "Trample", "Charge Stun",
             "Concussion Blow", "Hammer of Justice", "Stomp", "Ground Stomp", "Head Crack", "Smite Stomp",
             "Pounce", "Ravage", "Crushing Blow", "Earthquake", "Fist of Ragnaros", "Boulder"},
}
OUT = Path(fpl_common.CONDITIONS)


def history_rows(path, min_level=0):
    """The dungeon history's pull rows at or above min_level, with their band."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    from pipeline import rotation_cumulative as rc
    sessions = data["sessions"]
    # Any ceiling above the highest inferred character level scales every recorded weight equally.
    level = max((r.get("level") or 0 for s in sessions.values() for r in s["rows"]), default=0) + rc.ABOVE
    rows = [dict(r, band=band_of(r), weight=w) for w, r in rc.weigh(sessions, level)
            if r.get("t0") is not None and r.get("t1") and r["t1"] > r["t0"] and r["level"] >= min_level]
    return sorted(rows, key=lambda r: r["t0"])


def _bleed(effect):
    if effect.get("spell_id") is None:
        return effect["name"] in CONDITIONS["bleed"]
    return effect["spell_id"] in BLEEDS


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
                        if e["on_me"] and (_bleed(e) if c == "bleed" else e["name"] in names)]
                    for c, names in CONDITIONS.items()}
    every = [(e["t"], e["end"] if e["end"] is not None else e["t"], e["name"]) for e in effects if e["on_me"]]
    seconds: defaultdict[str, float] = defaultdict(float)
    under: defaultdict[str, defaultdict[str, float]] = defaultdict(lambda: defaultdict(float))
    name_seconds: defaultdict[str, float] = defaultdict(float)
    for r in rows:
        t0, t1 = r["t0"], r["t1"]
        weight = r.get("weight", 1.0)
        seconds[r["band"]] += weight * (t1 - t0)
        for c, spans in by_condition.items():
            under[c][r["band"]] += weight * _covered(spans, t0, t1)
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
    from pipeline import fpl_logs
    out, history = root / OUT.name, root / "dungeon-history.json"
    if not history.is_file():
        return None
    if out.is_file() and time.time() - out.stat().st_mtime < MAX_AGE_S:
        try:
            if "bleed_dps" in json.loads(out.read_text(encoding="utf8")):
                return None
        except ValueError:
            pass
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
    # Use only logged health loss from verified periodic effects. A Garrote opening hit is separate.
    ticks = [(e["t"] + delay, damage) for e in effects if e["on_me"] and e.get("spell_id") in BLEEDS
             for delay, damage in e.get("ticks", ()) if damage > 0]
    totals: defaultdict[str, float] = defaultdict(float)
    for r in rows:
        cost = sum(damage for t, damage in ticks if r["t0"] <= t <= r["t1"])
        totals[r["band"]] += r.get("weight", 1.) * cost
    dps = {b: round(totals[b] / s, 6) for b, s in seconds.items() if s > 0}
    return dict(pulls=len(rows), bands=bands, bleed_dps=dps, seconds={b: round(s, 1) for b, s in seconds.items()},
                effects=[(n, round(s, 1)) for n, s in names])
