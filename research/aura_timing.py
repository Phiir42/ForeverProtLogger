"""Measure time after an aura cast and the share of Retribution Aura damage left over a pull."""
import argparse
import bisect
from collections import defaultdict
import csv
import json
from pathlib import Path

from pipeline import fpl_logvalues, fpl_sv
from pipeline.combatlog_lines import ADV_N, parse_time, read_constants
from pipeline.rotation_cumulative import band_of, weigh

# The following successful casts bound the cooldown from above. A cast time or a player delay lengthens the gap.
AURAS = {"Retribution Aura", "Devotion Aura", "Concentration Aura", "Fire Resistance Aura",
         "Shadow Resistance Aura", "Frost Resistance Aura"}
FOLLOWING = AURAS | {"Holy Strike", "Holy Shield", "Consecration", "Exorcism", "Hammer of Wrath",
                     "Hammer of Justice", "Holy Shock", "Cleanse", "Purify", "Holy Wrath"}


def observations(files, guid):
    casts, hits = {}, []
    cast = f"SPELL_CAST_SUCCESS,{guid},".encode()
    damage = f"DAMAGE_SHIELD,{guid},".encode()
    for path in files:
        previous = None
        with path.open("rb") as stream:
            for line in stream:
                if cast not in line and not (damage in line and b'"Retribution Aura"' in line):
                    continue
                stamp, body = line.decode("utf8", "replace").split("  ", 1)
                row = next(csv.reader([body]))
                time = parse_time(stamp)
                spell = row[10]
                if row[0] == "DAMAGE_SHIELD":
                    # Nine common fields, three spell fields and the advanced block precede amount, base and overkill.
                    start = 12 + ADV_N
                    hits.append((time.timestamp(), int(row[start]) - max(0, int(row[start + 2]))))
                elif spell in FOLLOWING or spell.startswith(("Seal of ", "Blessing of ", "Greater Blessing of ")):
                    if previous and previous[1] in AURAS:
                        casts[previous] = (time - previous[0]).total_seconds()
                    previous = time, spell
    return casts, sorted(hits)


def cooldowns(casts, pulls, window):
    groups = defaultdict(list)
    for (time, _), gap in casts.items():
        stamp = time.timestamp()
        near = min(pulls, key=lambda p: abs(stamp - p["start"]))
        buffs = fpl_logvalues.pull_buff_ids(near)
        if buffs is not None and abs(stamp - near["start"]) <= window:
            # Warchief's Blessing, as in rotation_conditions.blessing_mp5 and rotation_observations.effective_gcd.
            groups[16609 in buffs].append(gap)
    for haste, values in sorted(groups.items()):
        expected = 1.5 / (1.15 if haste else 1)
        close = sum(abs(x - expected) <= .030 for x in values)  # recorded_encounters.weapon_timing tolerance
        print(f"Within {window}s, haste={haste}: {close}/{len(values)} near {expected:.3f}s, min {min(values):.3f}s")


def spread(rows, hits):
    groups = defaultdict(list)
    for weight, row in rows:
        # Native timestamps have millisecond precision. Adding a duration can leave t1 a fraction below a hit.
        a, b = round(row["t0"], 3), round(row["t1"], 3)
        block = hits[bisect.bisect_left(hits, (a,)):bisect.bisect_right(hits, (b, float("inf")))]
        if b <= a or not block:
            continue
        for band in (band_of(row), "all"):
            groups[band].append([(weight * amount, (t - a) / (b - a)) for t, amount in block])
    for band, pulls in sorted(groups.items()):
        events = [event for pull in pulls for event in pull]
        total = sum(value for value, _ in events)
        if total:
            shares = [100 * sum(v for v, t in events if t >= f) / total for f in (.25, .5, .75)]
            print(band, len(pulls), "pulls", len(events), "hits", *(round(x, 2) for x in shares))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--level", type=int, required=True)
    parser.add_argument("--history", type=Path, default=Path("inputs/auto/dungeon-history.json"))
    args = parser.parse_args()
    config = read_constants()
    files = list(Path(config["paths"]["combat_logs_dir"]).rglob("*WoWCombatLog*.txt"))
    casts, hits = observations(files, config["character"]["guid"])
    pulls = fpl_sv.recorded_pulls(fpl_sv.load_sv(config["paths"]["saved_variables"]))
    print(len(files), "logs", len(casts), "aura intervals", len(pulls), "saved pulls")
    if pulls:
        for window in (10, 30):  # Judgment about how long a nearby pull's initial buffs remain representative.
            cooldowns(casts, pulls, window)
    spread(weigh(json.loads(args.history.read_text(encoding="utf8"))["sessions"], args.level), hits)


if __name__ == "__main__":
    main()
