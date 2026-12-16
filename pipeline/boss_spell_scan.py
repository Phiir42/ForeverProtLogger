"""Scan combat logs for the spells creatures cast and the spell damage they dealt to the player: per NPC ID, the
units seen and their seconds in combat, and per spell its casts, the seconds to the first cast and between casts,
hits and misses on the player with the amounts before and after mitigation. boss_spell_build.py reads the scan
(inputs/auto/boss-spell-scan.json by default). A log already in the scan is skipped.
"""
import _paths  # noqa: F401
import argparse
import csv
import json
import os
from datetime import date
from pathlib import Path

import boss_spells as bs


def _stamp(head):
    day, clock = head.split(" ", 1)
    month, dom, year = day.split("/")
    hh, mm, rest = clock.split(":")
    return (date(int(year), int(month), int(dom)).toordinal() * 86400 + int(hh) * 3600 + int(mm) * 60
            + float(rest.split("-")[0].split("+")[0]))


def _npc(guid):
    parts = guid.split("-")
    return parts[5] if guid.startswith("Creature-") and len(parts) > 6 else None


def _spell_row(npcs, npc, row):
    rec = npcs.setdefault(npc, {"name": None, "units": 0, "life": 0.0, "spells": {}})
    return rec["spells"].setdefault(row[9], {
        "name": row[10], "school": row[11], "start": 0, "success": 0, "hits": 0, "amount": 0, "base": 0,
        "absorbed": 0, "blocked": 0, "resisted": 0, "crits": 0, "aoe": 0, "periodic": 0, "miss": {},
        "first": [], "gaps": [], "hit_list": []})


def _number(text):
    return int(text) if text not in ("nil", "") else 0


def scan_log(path, me, npcs):
    """Add one log's creature spells on the player (me, a GUID) to npcs. Advanced combat logging puts the hit
    amount 11 fields from the end of a damage line, then the amount before mitigation, overkill, school, resisted,
    blocked, absorbed and the critical flag; the last field is ST or AOE."""
    seen, last = {}, {}
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "Creature-" not in line:
                continue
            head, _, body = line.partition("  ")
            event = body[:body.find(",")]
            if not (event.startswith(("SPELL_", "RANGE_", "SWING_")) or event == "UNIT_DIED"):
                continue
            row = next(csv.reader([body.rstrip("\n")]))
            t = _stamp(head)
            for guid, name in ((row[1], row[2]), (row[5], row[6])):
                if _npc(guid):
                    unit = seen.setdefault(guid, [t, t, _npc(guid), name])
                    if event != "UNIT_DIED":
                        unit[1] = t
            npc = _npc(row[1])
            if not npc or len(row) < 13:
                continue
            if event in ("SPELL_CAST_START", "SPELL_CAST_SUCCESS"):
                s = _spell_row(npcs, npc, row)
                s["start" if event == "SPELL_CAST_START" else "success"] += 1
                if event == "SPELL_CAST_SUCCESS":
                    key = (row[1], row[9])
                    if key in last and t - last[key] < 120 and len(s["gaps"]) < 400:
                        s["gaps"].append(round(t - last[key], 2))
                    elif key not in last and len(s["first"]) < 200:
                        s["first"].append(round(t - seen[row[1]][0], 2))
                    last[key] = t
            elif row[5] == me and event in ("SPELL_DAMAGE", "SPELL_PERIODIC_DAMAGE", "RANGE_DAMAGE"):
                s = _spell_row(npcs, npc, row)
                amount, base = int(row[-11]), int(row[-10])
                s["hits"] += 1
                s["amount"] += amount
                s["base"] += base
                s["resisted"] += _number(row[-7])
                s["blocked"] += _number(row[-6])
                s["absorbed"] += _number(row[-5])
                s["crits"] += row[-4] == "1"
                s["aoe"] += row[-1] == "AOE"
                s["periodic"] += event == "SPELL_PERIODIC_DAMAGE"
                if len(s["hit_list"]) < 300:
                    s["hit_list"].append([amount, base])
            elif row[5] == me and event in ("SPELL_MISSED", "SPELL_PERIODIC_MISSED", "RANGE_MISSED"):
                s = _spell_row(npcs, npc, row)
                s["miss"][row[12]] = s["miss"].get(row[12], 0) + 1
    for first, end, npc, name in seen.values():
        rec = npcs.setdefault(npc, {"name": None, "units": 0, "life": 0.0, "spells": {}})
        rec.update(name=name, units=rec["units"] + 1, life=rec["life"] + end - first)


def scan(logs, me, out):
    data = json.loads(Path(out).read_text(encoding="utf-8")) if Path(out).exists() else {"logs": [], "npcs": {}}
    for path in logs:
        if os.path.basename(path) not in data["logs"]:
            scan_log(path, me, data["npcs"])
            data["logs"].append(os.path.basename(path))
    Path(out).parent.mkdir(parents=True, exist_ok=True)
    Path(out).write_text(json.dumps(data), encoding="utf-8")
    return data


def main(argv=None):
    p = argparse.ArgumentParser(description="Scan combat logs for the spell damage creatures dealt to the player.")
    p.add_argument("logs", nargs="+", help="combat logs to scan")
    p.add_argument("--player", required=True, help="the player's GUID in the logs")
    p.add_argument("--out", default=str(bs.SCAN), help="scan to write; logs already in it are skipped")
    args = p.parse_args(argv)
    scan(args.logs, args.player, args.out)


if __name__ == "__main__":
    main()
