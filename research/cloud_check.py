"""Read every use of Chained Essence of Eranikus (Cloud of Chained Essence) out of combat logs and print what each
use dealt: ticks and damage by enemy, crits, ticks at twice the base, and each enemy's distance from the cast spot.

Usage: python -m research.cloud_check LOG [LOG ...]

The use (spell 12766) creates an area trigger and summons "Eranikus the Chained" at the caster's position; enemies in
the area get the debuff 1300240, which ticks every 2 s and falls off a few seconds after they leave. The cast spot is
the caster's position in the use's advanced log fields. An enemy's distance comes from its position in any advanced
log line in the 20 s the cloud lasts (the position fields describe the line's info unit). Distances are between unit
centres, so they include the enemy's own size.
"""
import argparse
import math
import re
from collections import defaultdict

USE = "12766"
TICK = "1300240"
BASE = 140
LASTS = 20.0
SUMMON = "8506"    # Eranikus the Chained, the creature the use summons at the cast spot
# info GUID, owner GUID, health, max health, then ten numbers (attack power, spell power, armor, absorb, power type,
# power, max power, cost and two more), then x, y, map, facing, level
POSITION = re.compile(r",((?:Creature|Vehicle|Player)-[^,]+),[0-9A-Fa-f-]+,\d+,\d+,(?:-?\d+,){10}(-?\d+\.\d+),"
                      r"(-?\d+\.\d+),\d+,-?\d+\.\d+,")


def seconds(stamp):
    """Seconds since midnight from a log line's time ("12/19/2026 00:46:10.024-5")."""
    clock = stamp.split()[1].split("-")[0].split("+")[0]
    h, m, s = clock.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


def fields(line):
    """(seconds, event fields) of one log line, or None for a line without the two-space separator."""
    if "  " not in line:
        return None
    stamp, rest = line.rstrip("\n").split("  ", 1)
    return seconds(stamp), rest.split(",")


def read(lines):
    """The uses in these log lines: [{t, caster, x, y, ticks: [(t, enemy, name, amount, crit)], seen: {enemy:
    [(t, x, y, name)]}, died: {enemy: seconds after the use}}]."""
    uses = []
    for line in lines:
        got = fields(line)
        if not got:
            continue
        t, f = got
        if f[0] == "SPELL_CAST_SUCCESS" and len(f) > 10 and f[9] == USE:
            m = POSITION.search(line)
            uses.append(dict(t=t, caster=f[1], x=float(m.group(2)) if m else None,
                             y=float(m.group(3)) if m else None, ticks=[], seen=defaultdict(list), died={}))
            continue
        live = [u for u in uses if u["t"] <= t <= u["t"] + LASTS + 2]
        if not live:
            continue
        use = live[-1]
        if f[0] == "UNIT_DIED" and len(f) > 5:
            use["died"][f[5]] = t - use["t"]
        if f[0] == "SPELL_PERIODIC_DAMAGE" and f[9] == TICK and f[1] == use["caster"]:
            # the tail is level, amount, base, overkill, school, resisted, blocked, absorbed, critical, ...
            use["ticks"].append((t, f[5], f[6].strip('"'), int(f[-11]), f[-4] == "1"))
        for m in POSITION.finditer(line):
            name = re.search(re.escape(m.group(1)) + r',"([^"]*)"', line)
            use["seen"][m.group(1)].append((t, float(m.group(2)), float(m.group(3)), name.group(1) if name else ""))
    return uses


def report(uses):
    out = []
    for n, u in enumerate(uses, 1):
        total = sum(a for *_, a, _ in u["ticks"])
        crits = sum(c for *_, c in u["ticks"])
        doubled = {name for _, _, name, a, crit in u["ticks"] if a >= 2 * BASE * (1.5 if crit else 1) - 2}
        out.append(f"Use {n}: {len(u['ticks'])} ticks, {total} damage, {crits} crits, twice the base on: "
                   f"{', '.join(sorted(doubled)) or 'none'}")
        if u["x"] is None:
            continue
        hit = {e for _, e, *_ in u["ticks"]}
        for guid, pos in u["seen"].items():
            if not guid.startswith("Creature") or guid.split("-")[5] == SUMMON:
                continue
            near = min(math.hypot(x - u["x"], y - u["y"]) for _, x, y, _ in pos)
            ticks = sum(1 for _, e, *_ in u["ticks"] if e == guid)
            died = f", died {u['died'][guid]:.1f} s after the use" if guid in u["died"] else ""
            missed = "" if guid in hit else " (not hit)"
            out.append(f"  {pos[-1][3]}: nearest {near:.1f} yd, {ticks} ticks{missed}{died}")
    return "\n".join(out)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("logs", nargs="+")
    a = p.parse_args(argv)
    uses = []
    for path in a.logs:
        with open(path, encoding="utf-8", errors="replace") as fh:
            uses += read(fh)
    print(report(uses) or "No uses found.")


if __name__ == "__main__":
    main()
